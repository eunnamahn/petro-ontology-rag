"""Build EquationSpec objects from the ontology, so the executor's rules come from the TTL files."""

from __future__ import annotations

from rdflib import RDF
from rdflib.namespace import PROV, RDFS, SKOS

from petropi.ontology.store import PETRO, OntologyStore
from petropi.schemas import Assumptions, DefaultAssumption, EquationSpec, VariableSpec

# Situation class -> (Assumptions field, value). The ontology is the source of truth; this map
# only translates class names into the validator's vocabulary.
SITUATION_TO_ASSUMPTION: dict[str, tuple[str, str]] = {
    "SteadyStateFlow": ("flow_regime", "steady_state"),
    "PseudoSteadyStateFlow": ("flow_regime", "pseudo_steady_state"),
    "TransientFlow": ("flow_regime", "transient"),
    "SinglePhaseOil": ("phase", "single_phase_oil"),
    "TwoPhaseFlow": ("phase", "two_phase"),
    "GasFlow": ("phase", "gas"),
    "RadialGeometry": ("geometry", "radial"),
    "LinearGeometry": ("geometry", "linear"),
    "BoundaryPressure": ("pressure_reference", "boundary"),
    "AveragePressure": ("pressure_reference", "average"),
    "MeasuredPressure": ("pressure_reference", "measured"),
}
ASSUMPTION_TO_SITUATION = {v: k for k, v in SITUATION_TO_ASSUMPTION.items()}


def _variable(store: OntologyStore, v) -> VariableSpec:
    g = store.graph
    sym = str(g.value(v, PETRO.symbol))
    lo, hi = g.value(v, PETRO.minValue), g.value(v, PETRO.maxValue)
    en = next((str(lab) for lab in g.objects(v, SKOS.prefLabel) if lab.language == "en"), sym)
    return VariableSpec(
        symbol=sym, name=en, iri=f"petro:{store.local(v)}",
        canonical_unit=str(g.value(v, PETRO.canonicalUnitPint)),
        screening_range=(float(lo), float(hi)) if lo is not None and hi is not None else None,
    )


def load_equations(store: OntologyStore) -> dict[str, EquationSpec]:
    g = store.graph
    specs: dict[str, EquationSpec] = {}
    for eq in g.subjects(RDF.type, PETRO.Equation):
        assumptions: dict[str, str] = {}
        for sit in g.objects(eq, PETRO.requiresSituation):
            field, value = SITUATION_TO_ASSUMPTION[store.local(sit)]
            if field in assumptions:
                raise ValueError(f"{eq} requires two situations on axis {field}")
            assumptions[field] = value
        label = next((str(lab) for lab in g.objects(eq, RDFS.label) if lab.language == "en"), "")
        src = g.value(eq, PROV.wasDerivedFrom)
        eq_id = store.local(eq)
        specs[eq_id] = EquationSpec(
            eq_id=eq_id, label=label,
            variables=sorted((_variable(store, v) for v in g.objects(eq, PETRO.hasInputVariable)),
                             key=lambda x: x.symbol),
            output=_variable(store, g.value(eq, PETRO.hasOutputVariable)),
            assumptions=Assumptions(**assumptions),
            source=str(g.value(src, RDFS.label)) if src is not None else "",
            implemented_by=str(g.value(eq, PETRO.implementedBy)),
        )
    return specs


def load_defaults(store: OntologyStore) -> list[DefaultAssumption]:
    """Default assumptions declared in the ontology, each with the source it cites."""
    g = store.graph
    out = []
    for d in sorted(g.subjects(RDF.type, PETRO.DefaultAssumption)):
        src = g.value(d, PROV.wasDerivedFrom)
        label = next((str(lab) for lab in g.objects(d, RDFS.label) if lab.language == "en"), "")
        var, sit = g.value(d, PETRO.defaultForVariable), g.value(d, PETRO.defaultSituation)
        axis, axis_value = SITUATION_TO_ASSUMPTION[store.local(sit)] if sit is not None else (None, None)
        out.append(DefaultAssumption(
            iri=f"petro:{store.local(d)}", label=label,
            source=str(g.value(src, RDFS.label)) if src is not None else "",
            symbol=str(g.value(var, PETRO.symbol)) if var is not None else None,
            value=float(g.value(d, PETRO.defaultValue)) if var is not None else None,
            axis=axis, axis_value=axis_value,
            premise=bool(getattr(g.value(d, PETRO.scopePremise), "toPython", lambda: False)())))
    return out
