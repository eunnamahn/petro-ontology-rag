"""The OWL reasoner and the Python validator must agree on every assumption conflict."""

import json
from pathlib import Path

import pytest

from petropi.ontology.reasoner import conflicting_axes
from petropi.ontology.store import OntologyStore
from petropi.physics.catalog import CATALOG
from petropi.physics.validator import _assumption_checks
from petropi.schemas import Assumptions, QueryContext

pytestmark = pytest.mark.slow  # starts a Java reasoner per check

STORE = OntologyStore()
AXIS_VALUES = {
    "flow_regime": ["steady_state", "pseudo_steady_state", "transient"],
    "phase": ["single_phase_oil", "two_phase", "gas"],
    "geometry": ["radial", "linear"],
    "pressure_reference": ["boundary", "average", "measured"],
}
SINGLE_AXIS_CASES = [(eq, {axis: v}) for eq in CATALOG for axis, vals in AXIS_VALUES.items()
                     for v in vals]
BENCH = Path(__file__).resolve().parents[1] / "benchmark" / "pilot_v0.jsonl"
BENCH_CASES = [(d["gold_equation"], d["gold_context"]) for d in
               map(json.loads, BENCH.read_text(encoding="utf-8").splitlines())
               if d["gold_equation"]]


def python_axes(eq_id: str, ctx: dict) -> list[str]:
    return sorted(f.symbol for f in _assumption_checks(CATALOG[eq_id], QueryContext(**ctx)))


@pytest.mark.parametrize("eq_id,ctx", SINGLE_AXIS_CASES, ids=lambda x: str(x))
def test_reasoner_agrees_with_validator_single_axis(eq_id, ctx):
    assert sorted(conflicting_axes(eq_id, Assumptions(**ctx), STORE)) == python_axes(eq_id, ctx)


@pytest.mark.parametrize("eq_id,ctx", BENCH_CASES, ids=lambda x: str(x))
def test_reasoner_agrees_with_validator_on_benchmark(eq_id, ctx):
    assert sorted(conflicting_axes(eq_id, Assumptions(**ctx), STORE)) == python_axes(eq_id, ctx)


def test_reasoner_names_several_culprits_at_once():
    stated = Assumptions(flow_regime="transient", phase="two_phase")
    assert sorted(conflicting_axes("EQ_PI_RADIAL_SS", stated, STORE)) == ["flow_regime", "phase"]
