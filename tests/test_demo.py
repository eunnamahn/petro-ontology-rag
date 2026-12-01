"""The demo screen. First what sits behind it (reading typed values, the examples), then the screen
itself for each kind of outcome, run without a browser through Streamlit's AppTest."""

import os
from pathlib import Path
from typing import Any

import pytest

from petropi.agent import tools as T
from petropi.demo import backend as B

APP = str(Path(__file__).resolve().parents[1] / "src" / "petropi" / "demo" / "app.py")
STEADY = {"flow_regime": "steady_state", "pressure_reference": "boundary"}
WELL = [{"symbol": s, "value": v, "unit": u} for s, v, u in [
    ("k", 50.0, "md"), ("h", 30.0, "ft"), ("mu", 1.2, "cp"), ("Bo", 1.25, ""), ("re", 1000.0, "ft"),
    ("rw", 0.3, "ft"), ("S", 2.0, "")]]


def shown(value: float) -> str:
    return f"{value:.6g}"


def shown_value(title: str) -> str:
    """The value of an example as the screen writes it."""
    return shown(B.run_example(title)["result"]["value"])


J_ALL = shown(T.solve("J", WELL, STEADY)["value"])
J_NO_SKIN = shown(T.solve("J", WELL[:-1], STEADY, "declare")["value"])


# --- behind the screen ---------------------------------------------------------------------------

def test_values_are_read_line_by_line():
    typed = "k = 50 md\n  h=30ft   # net pay\n\n# a note\nBo = 1.25\nS = -2.5e0\nT = 60°F\n"
    values, problems = B.parse_values(typed)
    assert problems == []
    assert values == [
        {"symbol": "k", "value": 50.0, "unit": "md"}, {"symbol": "h", "value": 30.0, "unit": "ft"},
        {"symbol": "Bo", "value": 1.25, "unit": ""}, {"symbol": "S", "value": -2.5, "unit": ""},
        {"symbol": "T", "value": 60.0, "unit": "°F"}]


@pytest.mark.parametrize("line", ["mu = 1,2 cp", "re = 1,000 ft", "rw 0.3 ft", "k = fifty md", "= 3 md",
                                  "k = 2*25 md", "k == 50 md"])
def test_a_line_that_is_not_symbol_number_unit_is_reported_not_guessed(line):
    values, problems = B.parse_values(f"h = 30 ft\n{line}\n")
    assert values == [{"symbol": "h", "value": 30.0, "unit": "ft"}]
    assert problems == [f"line 2: cannot read {line!r} (write: symbol = number unit)"]


def test_the_examples_read_cleanly_and_show_every_kind_of_outcome():
    outcome = {}
    for example in B.EXAMPLES:
        values, problems = B.parse_values(example.values)
        assert problems == [] and set(example.context) <= set(B.AXES)
        outcome[example.title] = tuple(T.solve(example.target, values, example.context, policy)["status"]
                                       for policy in ("ask", "declare"))
    assert set(outcome.values()) == {("computed", "computed"), ("needs_input", "computed"),
                                     ("refused", "refused")}
    assert outcome["Skin factor not stated"] == ("needs_input", "computed")
    assert outcome["Transient flow"] == ("refused", "refused")
    assert len({e.title for e in B.EXAMPLES}) == len(B.EXAMPLES)


def test_variable_names_come_from_the_ontology():
    names = B.english_names()
    assert set(names) == set(T.SYMBOLS)
    assert names["Pb"] == "bubble-point pressure" and names["k"] == "permeability"


def test_env_file_fills_only_what_is_not_set(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text('# comment\nPETRO_DEMO_A="from file"\nPETRO_DEMO_B=from file\n',
                                   encoding="utf-8")
    monkeypatch.delenv("PETRO_DEMO_A", raising=False)
    monkeypatch.setenv("PETRO_DEMO_B", "already set")
    B.load_env(tmp_path / ".env")
    assert (os.environ["PETRO_DEMO_A"], os.environ["PETRO_DEMO_B"]) == ("from file", "already set")
    monkeypatch.delenv("PETRO_DEMO_A")
    B.load_env(tmp_path / "missing.env")


@pytest.mark.parametrize("reader", ["demo", "agent"])
def test_env_file_saved_with_a_byte_order_mark_is_read(tmp_path, monkeypatch, reader):
    """Some Windows editors put a byte-order mark first. It must not become part of the first name."""
    if reader == "agent":
        pytest.importorskip("langgraph")
        from petropi.agent.ask import load_env
    else:
        load_env = B.load_env
    (tmp_path / ".env").write_bytes(b"\xef\xbb\xbf" + b"PETRO_DEMO_BOM=value\n")
    monkeypatch.delenv("PETRO_DEMO_BOM", raising=False)
    load_env(tmp_path / ".env")
    assert os.environ.pop("PETRO_DEMO_BOM") == "value"


def test_agent_view_says_what_is_missing(monkeypatch):
    pytest.importorskip("langgraph")
    pytest.importorskip("langchain_anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    ready, missing = B.agent_ready()
    assert not ready and "ANTHROPIC_API_KEY is not set" in missing
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
    assert B.agent_ready() == (True, "")



def test_the_hosted_requirements_are_the_declared_dependencies():
    """A hosted copy installs demo/requirements.txt alone. It has to name the package's own dependencies
    and the demo extra, each pinned inside the declared range. The agent packages stay out, so the
    model view is off there."""
    import tomllib

    from packaging.requirements import Requirement

    root = Path(APP).parents[3]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    declared = {r.name: r for r in map(Requirement, [*project["dependencies"],
                                                    *project["optional-dependencies"]["demo"]])}
    lines = (Path(APP).parent / "requirements.txt").read_text(encoding="utf-8").splitlines()
    pinned = {r.name: r for r in map(Requirement, filter(None, (x.split("#")[0].strip() for x in lines)))}
    assert sorted(pinned) == sorted(declared)
    for name, requirement in pinned.items():
        (pin,) = requirement.specifier
        assert pin.operator == "==" and declared[name].specifier.contains(pin.version), name
    agent = {Requirement(r).name for r in project["optional-dependencies"]["agent"]}
    assert not agent & set(pinned)


# --- the screen ----------------------------------------------------------------------------------

@pytest.fixture()
def screen(monkeypatch):
    """Start the app as a fresh visitor. No .env is read and no key is set: no test can reach a paid API."""
    pytest.importorskip("streamlit")
    from streamlit.testing.v1 import AppTest

    monkeypatch.setattr(B, "load_env", lambda path=None: None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    def start(**query: str) -> Any:
        app = AppTest.from_file(APP, default_timeout=60)
        for key, value in query.items():
            app.query_params[key] = value
        return check(app.run())

    return start


def check(app: Any) -> Any:
    assert not app.exception, [e.value for e in app.exception]
    return app


def values_of(elements: Any) -> list[str]:
    return [e.value for e in elements]


def test_first_visit_shows_the_first_example_computed(screen):
    app = screen()
    assert values_of(app.success) == ["Every check passed."]
    assert values_of(app.metric) == [f"{J_ALL} STB/day/psi"]
    assert app.metric[0].label == "J, productivity index"
    assert any("EQ_PI_RADIAL_SS" in m and "tool_read" in m and "Eq. (2-19), p. 21" in m
               for m in values_of(app.markdown))
    assert not app.error and not app.warning


def test_a_missing_value_is_asked_for_and_no_number_is_shown(screen):
    app = screen()
    check(app.selectbox(key="example").select("Skin factor not stated").run())
    assert values_of(app.warning) == ["No number yet. Please state: S (skin factor)."]
    assert not app.metric and not app.success


def test_with_the_declare_setting_the_default_is_used_and_named(screen):
    app = screen()
    check(app.selectbox(key="example").select("Skin factor not stated").run())
    check(app.radio(key="policy").set_value("declare").run())
    assert values_of(app.metric) == [f"{J_NO_SKIN} STB/day/psi"]
    assert values_of(app.success) == ["Computed. Read the notes under the value before using it."]
    (note,) = [i for i in values_of(app.info) if i.startswith("Assumed")]
    assert note.startswith("Assumed, because the question does not state it: S = 0 (EHE 1994")
    check(app.radio(key="policy").set_value("ask").run())
    assert not app.metric and len(app.warning) == 1


def test_a_situation_outside_every_equation_is_refused_with_the_reason_per_equation(screen):
    app = screen()
    check(app.selectbox(key="example").select("Transient flow").run())
    assert values_of(app.error) == [
        "No number. The stated situation is outside what these equations are declared for."]
    assert not app.metric and not app.success
    # the reported reason names one equation only, so the screen points at the table instead
    assert not any(m.startswith("**Reported reason**") for m in values_of(app.markdown))
    assert ("None of the equations for this quantity can be used with what is stated. "
            "The table below says why for each one.") in values_of(app.caption)
    (table,) = values_of(app.table)
    rows = {equation: (row["Declared for"], row["With what is stated"])
            for equation, row in table.iterrows()}
    assert rows["EQ_PI_RADIAL_SS"] == ("steady state, single phase oil, radial, boundary pressure",
                                       "requires flow regime = steady state, question states transient")
    assert rows["EQ_PI_FROM_TEST"] == (
        "single phase oil",
        "missing reservoir pressure (pe); missing bottomhole flowing pressure (pwf); missing oil rate (q)")
    assert len(rows) == 5 and not any(verdict.startswith("passes") for _, verdict in rows.values())


def test_the_choice_of_equation_is_shown_for_a_computed_value_too(screen):
    app = screen()
    (table,) = values_of(app.table)
    verdicts = table["With what is stated"].to_dict()
    assert verdicts["EQ_PI_RADIAL_SS"] == "passes every check (used)"
    assert list(verdicts)[0] == "EQ_PI_RADIAL_SS"  # the equation that was used is the first row
    assert sum(v.startswith("passes") for v in verdicts.values()) == 1 and len(verdicts) == 5
    assert any(c.startswith("5 equations in the ontology compute this quantity.") and "and 1 passes." in c
               for c in values_of(app.caption))


def test_an_unstated_situation_is_not_read_as_passing(screen):
    app = screen()
    check(app.selectbox(key="example").select("Flow regime and pressure reference not stated").run())
    (table,) = values_of(app.table)
    verdicts = table["With what is stated"].to_dict()
    assert not any(v.startswith("passes") for v in verdicts.values())
    assert verdicts["EQ_PI_RADIAL_SS"] == ("requires flow regime = steady state, which the question does not "
                                          "state; requires pressure reference = boundary, which the question "
                                          "does not state")
    check(app.selectbox(key="example").select("Rate from a productivity index").run())
    assert ("1 equation in the ontology computes this quantity. It is checked against what you stated, "
            "and it passes.") in values_of(app.caption)


@pytest.mark.parametrize("example,stated,added", [
    ("Skin factor not stated", "missing skin factor (S)", "S = 0"),
    ("Flow regime and pressure reference not stated",
     "requires flow regime = steady state, which the question does not state; requires pressure "
     "reference = boundary, which the question does not state",
     "steady-state flow, pressure at the outer boundary"),
])
def test_a_declared_default_is_named_where_the_equation_was_chosen(screen, example, stated, added):
    app = screen()
    check(app.selectbox(key="example").select(example).run())
    check(app.radio(key="policy").set_value("declare").run())
    assert len(app.metric) == 1
    (table,) = values_of(app.table)
    (used,) = [(equation, row["With what is stated"]) for equation, row in table.iterrows()
               if row["With what is stated"].endswith("(used)")]
    default = f"the declared default ({added})"
    # the row says what the check returns for what was stated, and never that a missing value passed
    assert used == ("EQ_PI_RADIAL_SS", f"{B.PASSES} (used)" if stated == B.PASSES else
                    f"{stated}; with {default} added: {B.PASSES} (used)")
    assert any(c.endswith(f" With {default} added, only EQ_PI_RADIAL_SS passes, and it is the one used.")
               for c in values_of(app.caption))


def test_the_decision_rows_are_what_the_tools_return():
    for example in B.EXAMPLES:
        for policy in ("ask", "declare"):
            outcome = B.run_example(example.title, policy)
            call, result = outcome["call"], outcome["result"]
            chosen = B.decision(call, result)
            listed = T.find_equations(call["target"], call["context"])["equations"]
            assert sorted(row["Equation"] for row in chosen["rows"]) == sorted(e["eq_id"] for e in listed)
            for row in chosen["rows"]:
                assert set(row) == {"Equation", "Declared for", "With what is stated"}
                passed = T.check_applicability(row["Equation"], call["inputs"], call["context"])["passed"]
                assert row["With what is stated"].startswith(B.PASSES) == passed
            used = [row["Equation"] for row in chosen["rows"]
                    if row["With what is stated"].endswith("(used)")]
            assert used == ([result["equation"]] if result["status"] == "computed" else [])
            assert chosen["rows"][0]["Equation"] == result["equation"] or result["status"] != "computed"


@pytest.mark.parametrize("typed", [
    "", "k = 50 md\nk = 60 md\nh = 30 ft", "T = 60 degF\nk = 50 md", "k = 50 furlongs\nh = 30 ft",
    "k = -50 md\nh = 30 ft\nmu = 1.2 cp\nBo = 1.25\nre = 1000 ft\nrw = 0 ft\nS = 2",
    "pe = 3000 psig\npwf = 2200 psia\nq = 560 STB/day", "J = 0.7 STB/day/psi\npe = 3000 psi",
])
def test_the_choice_of_equation_can_be_listed_for_any_typed_values(typed):
    values, _ = B.parse_values(typed)
    for target in ("J", "q"):
        for stated in ({}, STEADY, {"flow_regime": "transient"}, {"phase": "two_phase"}):
            for policy in ("ask", "declare"):
                call = {"target": target, "inputs": values, "policy": policy,
                        "context": {axis: stated.get(axis, "unknown") for axis in B.AXES}}
                result = T.solve(**call)
                if "error" in result:  # the screen prints the error and lists nothing
                    continue
                chosen = B.decision(call, result)
                assert chosen["rows"] and chosen["summary"].endswith(".")
                assert (result["status"] == "computed") == any(
                    row["With what is stated"].endswith("(used)") for row in chosen["rows"])


def test_the_first_screen_sets_two_questions_with_the_same_numbers_side_by_side(screen):
    app = screen()
    shown = values_of(app.markdown)
    question_a = next(m for m in shown if m.startswith("**Question A**"))
    question_b = next(m for m in shown if m.startswith("**Question B"))
    assert question_b.replace("Question B, with a bubble point", "Question A") == \
        question_a.replace(". What is", ", Pb = 2500 psi. What is")
    rate = shown[shown.index(question_a) + 1]
    assert rate == f"### {shown_value('Rate from a productivity index')} STB/day"
    assert shown[shown.index(question_b) + 1] == "### No number"
    captions = values_of(app.caption)
    assert ("Check that failed: EQ_RATE_FROM_PI requires phase = single phase oil, a stated pressure is "
            "below the bubble point Pb (two phase).") in captions
    # the one sentence the screen says of this example in its own words holds for the example
    assert B.CONTRAST == ("Rate from a productivity index", "Flowing pressure below the bubble point")
    call = B.run_example(B.CONTRAST[1])["call"]
    stated = {value["symbol"]: value["value"] for value in call["inputs"]}
    assert stated["pwf"] < stated["Pb"] and B.BELOW_BUBBLE_POINT in captions
    derived = T.check_applicability("EQ_RATE_FROM_PI", call["inputs"], call["context"])["conversions"]
    assert derived == ["phase derived from Pb: two_phase"]
    # the scene shows no number of its own: the value on the left is the one the checked tool returns
    assert len(app.metric) == 1 and not app.error


def test_each_example_is_listed_with_what_it_ends_in(screen):
    app = screen()
    options = app.selectbox(key="example").options
    assert options[0] == "Steady state, every input stated  ·  computed"
    assert {o.rsplit("  ·  ", 1)[1] for o in options} == {"computed", "asks back", "refused"}
    for example in B.EXAMPLES:
        values, _ = B.parse_values(example.values)
        outcome = T.solve(example.target, values, example.context)["status"]
        assert B.example_outcomes()[example.title] == outcome


@pytest.mark.parametrize("example,headline", [
    ("Thickness given in psi", "No number. A stated unit does not fit its quantity."),
    ("Drainage radius inside the wellbore", "No number. The stated values are not physically consistent."),
    ("Flowing pressure below the bubble point",
     "No number. The stated situation is outside what these equations are declared for."),
])
def test_a_failed_check_gives_no_number(screen, example, headline):
    app = screen()
    check(app.selectbox(key="example").select(example).run())
    assert values_of(app.error) == [headline]
    assert not app.metric and not app.success
    assert any(m.startswith("**Reported reason** refused by") for m in values_of(app.markdown))


def test_a_value_outside_the_usual_range_is_computed_with_a_caution(screen):
    app = screen()
    check(app.selectbox(key="example").select("Permeability outside the usual range").run())
    assert len(app.metric) == 1
    assert values_of(app.success) == ["Computed. Read the notes under the value before using it."]
    (caution,) = values_of(app.warning)
    assert caution.startswith("Caution: k = 5e+05 millidarcy is outside the usual range")


def test_typed_values_are_used_only_after_the_button(screen):
    app = screen()
    without_skin = "\n".join(f"{v['symbol']} = {v['value']} {v['unit']}" for v in WELL[:-1]) + "\nS = 0\n"
    check(app.text_area(key="values").set_value(without_skin).run())
    assert values_of(app.metric) == [f"{J_ALL} STB/day/psi"]  # still the outcome of the earlier values
    check(app.button(key="run").click().run())
    assert values_of(app.metric) == [f"{J_NO_SKIN} STB/day/psi"]
    assert values_of(app.success) == ["Every check passed."]  # S = 0 was stated, not assumed


def test_changing_the_setting_reruns_the_shown_call_not_unsubmitted_text(screen):
    app = screen()
    check(app.selectbox(key="example").select("Skin factor not stated").run())
    check(app.text_area(key="values").set_value("k = fifty md").run())
    check(app.radio(key="policy").set_value("declare").run())
    assert values_of(app.metric) == [f"{J_NO_SKIN} STB/day/psi"] and not app.error


def test_unit_conversion_is_shown_as_a_step(screen):
    app = screen()
    check(app.selectbox(key="example").select("Same well, thickness in metres").run())
    assert values_of(app.metric) == [f"{J_ALL} STB/day/psi"]
    assert any("h: 9.144 m -> 30 foot" in m for m in values_of(app.markdown))


@pytest.mark.parametrize("text,message", [
    ("k = fifty md", "The values could not be read. Nothing was computed."),
    ("kk = 3 md", "Nothing was computed. BAD_ARGUMENTS: unknown symbols ['kk']"),
    ("k = 50 md\nk = 60 md", "Nothing was computed. BAD_ARGUMENTS"),
])
def test_input_that_cannot_be_used_computes_nothing(screen, text, message):
    app = screen()
    check(app.text_area(key="values").set_value(text).run())
    check(app.button(key="run").click().run())
    assert len(app.error) == 1 and app.error[0].value.startswith(message)
    assert not app.metric and not app.success


def test_the_address_can_name_an_example_and_the_setting(screen):
    assert values_of(screen(example="8").metric) == ["560 STB/day"]
    assert values_of(screen(example="99").metric) == [f"{J_ALL} STB/day/psi"]
    assert values_of(screen(example="x", policy="x").metric) == [f"{J_ALL} STB/day/psi"]
    app = screen(example="3", policy="declare")
    assert values_of(app.metric) == [f"{J_ALL} STB/day/psi"]
    assumed = [i for i in values_of(app.info) if i.startswith("Assumed")]
    # two declared defaults, and the two scope premises that the example leaves open
    assert len(assumed) == 4 and any("steady-state flow" in a for a in assumed)
    assert any("single-phase oil (the scope of the catalog)" in a for a in assumed)


def test_the_equations_view_lists_what_the_ontology_declares(screen):
    app = screen()
    catalog = next(d.value for d in app.dataframe if "Source status" in d.value.columns)
    assert sorted(catalog["Equation"]) == sorted(
        e["eq_id"] for t in T.TARGETS for e in T.find_equations(t)["equations"])
    assert len(catalog) == 6 and set(catalog["Source status"]) == {"tool_read"}
    variables = next(d.value for d in app.dataframe if "Canonical unit" in d.value.columns)
    assert sorted(variables["Symbol"]) == sorted(T.SYMBOLS)


def test_without_a_key_the_agent_view_is_off(screen):
    app = screen()
    # the reason is the missing key or, where the agent packages are not installed, those
    assert any(i.startswith("This view is off. ") for i in values_of(app.info))
    assert "ask" not in [b.key for b in app.button]


def test_recorded_runs_are_replayed_without_a_key(screen):
    from petropi.demo import recorded as R

    document = R.load_runs()
    if not document["runs"]:
        pytest.skip("nothing has been recorded yet")
    models = list(dict.fromkeys(run["model"] for run in document["runs"]))
    app = screen()
    assert any(m == "**Recorded runs**" for m in values_of(app.markdown))
    assert any("Looking at them calls no model." in c for c in values_of(app.caption))
    choice = app.selectbox(key="recorded")
    assert len(choice.options) == len(R.QUESTIONS)
    # it opens on the conversation of two turns: a value left out, then stated
    assert choice.value == R.FIRST_SHOWN == "no_skin"
    assert len(app.chat_message) == 4 * len(models)

    def recorded_answers(question):
        return [turn["answer"] for run in R.runs_of(document, question) for turn in run["turns"]]

    def model_texts(page):
        """The texts shown in the answers, without the tool-call lines above them."""
        return [m for message in page.chat_message if message.name == "assistant"
                for m in values_of(message.markdown) if not m.startswith("Tool call `")]

    # what code wrote is shown as it is stored, and apart from the model's own text
    assert values_of(app.code) == [R.parts(a)[0] for a in recorded_answers("no_skin") if R.parts(a)[0]]
    assert model_texts(app) == [R.parts(a)[1].replace("$", "\\$") for a in recorded_answers("no_skin")
                                if R.parts(a)[1]]
    calls = [m for m in values_of(app.markdown) if m.startswith("Tool call `")]
    assert len(calls) == sum(len(a["trace"]) for a in recorded_answers("no_skin"))
    assert all(c.split("`")[1] in {tool.__name__ for tool in T.TOOLS} for c in calls)

    check(app.selectbox(key="recorded").select("stated").run())  # one question and one answer per model
    assert len(app.chat_message) == 2 * len(models)

    check(app.selectbox(key="recorded").select("explain").run())  # no calculation: the model's text only
    assert not app.code and model_texts(app) == [a["text"].replace("$", "\\$")
                                                 for a in recorded_answers("explain")]
    assert sum(c.startswith("The model's own text. No calculation was run") for c in values_of(app.caption)) \
        == len(models)

    withheld = next(run["id"] for run in document["runs"]
                    if any(turn["answer"]["withheld_numbers"] for turn in run["turns"]))
    check(app.selectbox(key="recorded").select(withheld).run())
    notes = [c for c in values_of(app.caption) if c.startswith("Rule at work: the model's own text held")]
    numbers = [a["withheld_numbers"] for a in recorded_answers(withheld) if a["withheld_numbers"]]
    assert len(notes) == len(numbers) and all(f"({', '.join(n)})" in note
                                              for n, note in zip(numbers, notes, strict=True))
    assert "ask" not in [b.key for b in app.button]  # still no way to call a model from this copy


def test_agent_view_shows_the_checked_answer_and_the_tool_calls(screen, monkeypatch):
    pytest.importorskip("langgraph")
    from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
    from langchain_core.messages import AIMessage

    class Scripted(FakeMessagesListChatModel):
        def bind_tools(self, tools: Any, **kwargs: Any):
            return self

    asked = []

    def model(name: str) -> Any:
        asked.append(name)
        call = {"name": "solve", "args": {"target": "J", "inputs": WELL, "context": STEADY}, "id": "c1"}
        return Scripted(responses=[AIMessage("", tool_calls=[call]),
                                   AIMessage("The productivity index follows from the steady-state form.")])

    monkeypatch.setattr(B, "agent_ready", lambda: (True, ""))
    monkeypatch.setattr(B, "make_model", model)
    app = screen()
    check(app.button(key="ask").click().run())
    assert asked == [B.MODELS[0]]
    text = values_of(app.code)[0]  # the live answer; the recorded runs come after it
    assert text.splitlines()[0] == f"J = {J_ALL} stock_tank_barrel/day/psi"
    assert "The productivity index follows from the steady-state form." in text
    trace = next(d.value for d in app.dataframe if "Outcome" in d.value.columns)
    assert list(trace["Tool"]) == ["solve"]


def test_agent_view_reports_a_failed_model_call(screen, monkeypatch):
    def broken(name: str) -> Any:
        raise RuntimeError("no network")

    monkeypatch.setattr(B, "agent_ready", lambda: (True, ""))
    monkeypatch.setattr(B, "make_model", broken)
    monkeypatch.setattr(B, "ask_agent", lambda question, policy, model: B.make_model(model))
    app = screen()
    check(app.button(key="ask").click().run())
    assert values_of(app.error) == ["The model call failed. RuntimeError: no network"]
