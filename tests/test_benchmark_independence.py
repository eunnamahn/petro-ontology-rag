"""Independence checks: gold values must be reproducible without the system under evaluation."""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from reference_handcalc import gold_value  # noqa: E402

from petropi.physics.executor import run  # noqa: E402
from petropi.schemas import ExtractedInput, QueryContext  # noqa: E402


def load(name):
    return [json.loads(x) for x in (ROOT / "benchmark" / name).read_text(encoding="utf-8").splitlines()
            if x.strip()]


PILOT = load("pilot_v0.jsonl")
TEXTBOOK = load("textbook_v1.jsonl")


@pytest.mark.parametrize("script", ["reference_handcalc", "pi_label_rules", "language_parity",
                                    "make_pilot_v0", "make_textbook_v1"])
def test_gold_is_computed_without_the_system_under_evaluation(script):
    """Labels, reference values and the generators import nothing from the package."""
    import ast
    tree = ast.parse((ROOT / "scripts" / f"{script}.py").read_text(encoding="utf-8"))
    mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    mods |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    assert not any(m.split(".")[0] in {"petropi", "pint", "rdflib", "owlready2"} for m in mods), mods


@pytest.mark.parametrize("it", [i for i in PILOT if i["gold_equation"]], ids=lambda i: i["qid"])
def test_rule_table_reference_matches_the_named_handcalc_function(it):
    """Two code paths of the independent gold: the labeller's bracket and the per-equation functions."""
    assert gold_value(it["gold_equation"], it["gold_inputs"]) == \
        pytest.approx(it["references"][0]["value"], rel=1e-5)


def test_textbook_set_composition():
    origins = [i["gold_origin"] for i in TEXTBOOK]
    assert len(TEXTBOOK) == 21
    assert origins.count("textbook_printed") == 7
    assert origins.count("independent_handcalc") == 9
    assert origins.count("scope_rule") == 5
    assert "system_generated" not in origins


@pytest.mark.parametrize("it", [i for i in TEXTBOOK if i["qid"].startswith("TB-P2-4")],
                         ids=lambda i: i["qid"])
def test_executor_against_independent_textbook_gold(it):
    """Single-equation textbook problems: the guarded executor should match the hand calculation."""
    inp = it["gold_inputs"]
    pi_inputs = [ExtractedInput(symbol=s, value=v, unit=u) for s, (v, u) in inp.items()
                 if s not in ("pe", "pwf")]
    j = run("EQ_PI_RADIAL_SS", pi_inputs, QueryContext(**it["gold_context"]))
    assert j.status == "computed"
    q = run("EQ_RATE_FROM_PI", [ExtractedInput(symbol="J", value=j.value, unit="STB/day/psi"),
                                ExtractedInput(symbol="pe", value=inp["pe"][0], unit="psi"),
                                ExtractedInput(symbol="pwf", value=inp["pwf"][0], unit="psi")])
    assert q.value == pytest.approx(it["gold_answer"]["value"], rel=it["gold_answer"]["rel_tol"])


def test_printed_answers_agree_with_handcalc_reference():
    """Sanity: the hand-calc reference reproduces the textbook's printed numbers."""
    from reference_handcalc import pi_steady_boundary
    q = pi_steady_boundary(8.2, 53, 1.7, 1.1, 2980, 0.328, 10) * (5651 - 4500)
    assert q == pytest.approx(100, rel=0.01)
