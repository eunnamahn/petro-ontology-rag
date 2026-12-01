"""Demo screen for the guarded calculation.

    pip install -e ".[demo]"            # add ",agent" for the model view
    streamlit run src/petropi/demo/app.py

Three views. "Calculator" needs no model and no key: typed values go to ``solve``, the same function
the MCP server exposes, and the screen shows a number only when every check passed. "Ask in words"
puts a model in front of the same tools and is offered only when a key is set. "Equations" lists what
the ontology declares.

A hosted copy (Streamlit Community Cloud) installs ``requirements.txt`` from this directory and runs
this file from a checkout, without installing the package. For that case the ``src`` directory is put
on the import path below.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd
import streamlit as st

SRC = str(Path(__file__).resolve().parents[2])
if SRC not in sys.path:
    sys.path.insert(0, SRC)

from petropi.agent import tools as T  # noqa: E402
from petropi.demo import backend as B  # noqa: E402

UNIT_NAMES = {"stock_tank_barrel/day/psi": "STB/day/psi", "stock_tank_barrel/day": "STB/day"}
STATUS_NOTES = {
    "verified": "a person has checked the cited page",
    "tool_read": "the cited page was read by an AI tool and has not been confirmed by a person yet",
    "unverified": "the source is awaiting a check",
}
POLICIES = {
    "ask": "Ask for it (no number until it is stated)",
    "declare": "Use the declared default and say so",
}
FAILURE_CODES = re.compile(r"\b(MISSING_VAR|UNIT_MISMATCH|OUT_OF_RANGE|NONPHYSICAL|ASSUMPTION_VIOLATED|"
                           r"UNKNOWN_EQUATION|NO_APPLICABLE_EQUATION|SITUATION_NOT_STATED|CONFLICTING_INPUT)\b")
TARGETS = {"J": "J, productivity index", "q": "q, oil rate"}
HEADLINES = {
    "ASSUMPTION_VIOLATED": "The stated situation is outside what these equations are declared for.",
    "NO_APPLICABLE_EQUATION": "The stated situation is outside what these equations are declared for.",
    "UNIT_MISMATCH": "A stated unit does not fit its quantity.",
    "NONPHYSICAL": "The stated values are not physically consistent.",
    "MISSING_VAR": "A required value is missing.",
    "SITUATION_NOT_STATED": "The equation needs a situation that the question does not state.",
    "CONFLICTING_INPUT": "The same quantity is stated with two different values.",
}
QUESTION = ("A vertical oil well drains a radial reservoir under steady-state flow, with the pressure "
            "taken at the outer boundary. k = 50 md, h = 30 ft, mu = 1.2 cp, Bo = 1.25, re = 1000 ft, "
            "rw = 0.3 ft, skin = 2. What is the productivity index?")


def apply_example(example: B.Example) -> None:
    """Fill the form with an example and show its outcome at once."""
    st.session_state["example"] = example.title
    st.session_state["target"] = example.target
    st.session_state["values"] = example.values
    for axis in B.AXES:
        st.session_state[axis] = example.context.get(axis, "unknown")
    st.session_state["outcome"] = run_solve()


def on_example() -> None:
    apply_example(next(e for e in B.EXAMPLES if e.title == st.session_state["example"]))


def on_policy() -> None:
    """Show the same call under the other setting (not text that was typed but not yet submitted)."""
    outcome = st.session_state.get("outcome")
    if outcome and "result" in outcome:
        call = {**outcome["call"], "policy": st.session_state["policy"]}
        st.session_state["outcome"] = {"call": call, "result": T.solve(**call)}


def first_visit() -> None:
    """Start on the example and policy named in the address (?example=3&policy=declare), else the first."""
    asked = st.query_params.get("example", "")
    index = int(asked) if asked.isdecimal() and int(asked) < len(B.EXAMPLES) else 0
    policy = st.query_params.get("policy", "ask")
    st.session_state["policy"] = policy if policy in POLICIES else "ask"
    st.session_state["question"] = QUESTION
    apply_example(B.EXAMPLES[index])


def run_solve() -> dict[str, Any]:
    """Parse the typed values and call the checked tool. Nothing is computed if a line is unreadable."""
    values, problems = B.parse_values(st.session_state["values"])
    call = {"target": st.session_state["target"], "inputs": values,
            "context": {axis: st.session_state[axis] for axis in B.AXES},
            "policy": st.session_state["policy"]}
    if problems:
        return {"call": call, "problems": problems}
    return {"call": call, "result": T.solve(**call)}


def unit_name(unit: str | None) -> str:
    return UNIT_NAMES.get(unit or "", unit or "")


def show_outcome(outcome: dict[str, Any] | None) -> None:
    if outcome is None:
        st.info("Type values, then press **Check and compute**.")
        return
    call = outcome["call"]
    if "problems" in outcome:
        st.error("The values could not be read. Nothing was computed.")
        for problem in outcome["problems"]:
            st.markdown(f"- {problem}")
        return
    result = outcome["result"]
    if "error" in result:
        st.error(f"Nothing was computed. {result['error']}")
    elif result["status"] == "computed":
        show_value(call, result)
    elif result["status"] == "needs_input":
        st.warning(f"No number yet. {result['question_back']}")
        st.caption("Nothing is assumed for you under this setting. State it, or choose "
                   "“Use the declared default and say so” in the sidebar.")
    else:
        show_refusal(call, result)
    with st.expander("The call and the full result (what the MCP tool `solve` receives and returns)"):
        st.json({"tool": "solve", "arguments": call})
        st.json(result)


def show_value(call: dict[str, Any], result: dict[str, Any]) -> None:
    assumed = [f"{item['symbol']} = {item['value']:g} ({item['source']})"
               for item in result.get("assumed_inputs") or []]
    assumed += list((result.get("assumed_situation") or {}).values())
    cautions = result.get("cautions") or []
    st.success("Every check passed." if not assumed and not cautions
               else "Computed. Read the notes under the value before using it.")
    st.metric(TARGETS[call["target"]], f"{result['value']:.6g} {unit_name(result['unit'])}")
    for text in assumed:
        st.info(f"Assumed, because the question does not state it: {text}")
    for caution in cautions:
        st.warning(f"Caution: {caution}")
    source = result.get("source") or {}
    status = source.get("status", "unverified")
    label = T.describe_equation(result["equation"]).get("label", "")
    st.markdown(f"**Equation** `{result['equation']}` ({label})\n\n"
                f"**Source** {source.get('citation', 'none')}. "
                f"Status `{status}`: {STATUS_NOTES.get(status, '')}.")
    steps = [part for part in result["reason"].split(" | ")[1:]
             if not part.startswith(("caution:", "assumed "))]
    if steps:
        st.markdown("**How it was computed**\n\n" + "\n".join(f"- `{step}`" for step in steps))


def show_refusal(call: dict[str, Any], result: dict[str, Any]) -> None:
    codes = sorted(set(FAILURE_CODES.findall(result["reason"])))
    headline = HEADLINES.get(codes[0], "A check failed.") if len(codes) == 1 else \
        f"Checks failed: {', '.join(codes)}." if codes else "A check failed."
    st.error(f"No number. {headline}")
    st.markdown(f"**Reported reason** {result['reason']}")
    if "outside every equation" in result["reason"]:
        stated, context = {value["symbol"] for value in call["inputs"]}, call["context"]
        st.markdown("**Why none of the equations for this quantity can be used**")
        st.table(pd.DataFrame([{
            "Equation": c["eq_id"],
            "Situation conflict": "; ".join(f"{axis}: needs {c['requires'][axis]}, stated {context[axis]}"
                                            for axis in c["conflicts"]) or "none",
            "Inputs not stated": ", ".join(sorted(set(c["inputs"]) - stated)) or "none",
        } for c in T.find_equations(call["target"], context)["equations"]]).set_index("Equation"))
    elif result.get("source"):
        st.caption(f"Checked against {result['equation']}: {result['source']['citation']}")


def calculator(vocabulary: dict[str, Any]) -> None:
    left, right = st.columns([5, 6], gap="large")
    with left:
        st.selectbox("Example", [e.title for e in B.EXAMPLES], key="example", on_change=on_example)
        st.selectbox("Quantity to compute", vocabulary["computable_targets"], key="target",
                     format_func=lambda symbol: TARGETS.get(symbol, symbol))
        st.text_area("Stated values, one per line: symbol = number unit", key="values", height=230)
        names = B.english_names()
        st.caption("Symbols: " + ", ".join(f"{s} ({names[s]})" for s in sorted(names, key=str.lower)))
        first, second = st.columns(2)
        for column, axes in ((first, B.AXES[::2]), (second, B.AXES[1::2])):
            with column:
                for axis in axes:
                    st.selectbox(axis.replace("_", " ").capitalize(), vocabulary["axes"][axis], key=axis,
                                 format_func=lambda v: v.replace("_", " "))
        if st.button("Check and compute", type="primary", key="run"):
            st.session_state["outcome"] = run_solve()
    with right:
        show_outcome(st.session_state.get("outcome"))


def agent_view() -> None:
    st.caption("A model reads the question and chooses among the same tools. Code decides what may be "
               "shown: a value passed to a calculation must be a number you wrote or an earlier result, "
               "and the result line is written from the tool result, not by the model. This view is not "
               "part of the evaluation.")
    ready, missing = B.agent_ready()
    if not ready:
        st.info(f"This view is off. {missing}")
        st.caption("Every question in this view calls a paid model API, so a copy of the screen without "
                   "a key, such as a public one, leaves it off. The calculator and the equations need "
                   "no model and no key.")
        return
    st.text_area("Question", key="question", height=140)
    st.selectbox("Model", B.MODELS, key="model")
    st.caption("Each question calls a paid API with your key.")
    if st.button("Ask", type="primary", key="ask"):
        st.session_state.pop("agent_error", None)
        try:
            with st.spinner("Asking the model..."):
                st.session_state["agent_answer"] = B.ask_agent(
                    st.session_state["question"], st.session_state["policy"], st.session_state["model"])
        except Exception as error:  # the provider's client raises many kinds of errors; show any of them
            st.session_state.pop("agent_answer", None)
            st.session_state["agent_error"] = f"{type(error).__name__}: {error}"
    if st.session_state.get("agent_error"):
        st.error(f"The model call failed. {st.session_state['agent_error']}")
    answer = st.session_state.get("agent_answer")
    if answer:
        st.markdown("**Checked answer**")
        st.code(answer["text"], language=None)
        st.markdown("**Tool calls**")
        st.dataframe([{"Tool": step["tool"], "Outcome": step["outcome"]} for step in answer["trace"]],
                     hide_index=True)


def catalog(vocabulary: dict[str, Any]) -> None:
    st.caption("Read from the ontology files. The validator checks against the same declarations.")
    rows = []
    for target in vocabulary["computable_targets"]:
        for equation in T.find_equations(target)["equations"]:
            rows.append({
                "Equation": equation["eq_id"],
                "Computes": target,
                "Label": equation["label"],
                "Inputs": ", ".join(equation["inputs"]),
                "Requires": ", ".join(f"{k} = {v}" for k, v in equation["requires"].items()),
                "Source": equation["source"]["citation"],
                "Source status": equation["source"]["status"],
            })
    st.dataframe(rows, hide_index=True)
    st.dataframe([{"Symbol": v["symbol"], "Canonical unit": v["unit"], "Names": ", ".join(v["names"][1:])}
                  for v in vocabulary["variables"]], hide_index=True)


def main() -> None:
    st.set_page_config(page_title="Petro-Ontology-RAG demo", layout="wide")
    B.load_env()
    if "values" not in st.session_state:
        first_visit()
    vocabulary = T.list_vocabulary()

    st.sidebar.header("Petro-Ontology-RAG")
    st.sidebar.write("Six equations for the productivity index of a vertical oil well. An equation is "
                     "used only when the stated values, their units and the stated situation pass every "
                     "check. Otherwise no number is shown, and the screen says what failed or what it "
                     "needs to be told.")
    st.sidebar.radio("When the question leaves a value or the situation open", list(POLICIES),
                     key="policy", format_func=POLICIES.get, on_change=on_policy)
    st.sidebar.caption("Research prototype, not for engineering decisions. The cited textbook pages were "
                       "read by an AI tool and have not been confirmed by a person yet.")

    st.title("Applicability-checked calculation")
    tab_calculator, tab_agent, tab_catalog = st.tabs(["Calculator", "Ask in words (agent)", "Equations"])
    with tab_calculator:
        calculator(vocabulary)
    with tab_agent:
        agent_view()
    with tab_catalog:
        catalog(vocabulary)


if __name__ == "__main__":
    main()
