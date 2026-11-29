"""Generate the DRAFT pilot benchmark (40 items) with gold answers computed by the guarded executor.

Every item is marked `reviewed_by: null`. Items are drafts until a petroleum engineer checks the
question wording, the chosen equation, and the assumptions. Freeze the file (version bump) BEFORE
running any system on it, so the benchmark cannot drift toward the proposed system.

Usage: python scripts/make_pilot_v0.py > benchmark/pilot_v0.jsonl
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from petropi.physics.executor import run  # noqa: E402
from petropi.schemas import ExtractedInput, QueryContext  # noqa: E402

AUTHOR = "draft-v0 (generated; needs expert review)"
SYMS = {"k": "k", "h": "h", "mu": "μ", "Bo": "Bo", "re": "re", "rw": "rw", "S": "S",
        "pe": "pe", "pwf": "pwf", "q": "q", "J": "PI"}

# Synthetic, textbook-style wells (NOT Volve measurements).
WELLS = [
    dict(k=50, h=30, mu=1.2, Bo=1.25, re=1000, rw=0.354, S=2),
    dict(k=120, h=45, mu=0.8, Bo=1.32, re=1490, rw=0.328, S=0),
    dict(k=15, h=60, mu=2.5, Bo=1.15, re=745, rw=0.25, S=5),
    dict(k=300, h=20, mu=0.6, Bo=1.45, re=2000, rw=0.354, S=-1.5),
    dict(k=8, h=80, mu=3.4, Bo=1.08, re=660, rw=0.3, S=8),
    dict(k=75, h=25, mu=1.0, Bo=1.2, re=1053, rw=0.4, S=1),
    dict(k=200, h=35, mu=0.9, Bo=1.38, re=1320, rw=0.354, S=3),
    dict(k=35, h=50, mu=1.6, Bo=1.22, re=933, rw=0.29, S=0.5),
]
FIELD_UNITS = dict(k="md", h="ft", mu="cP", Bo="RB/STB", re="ft", rw="ft", S="")


def fmt_inputs(inputs: dict[str, tuple[float, str]]) -> str:
    return ", ".join(f"{SYMS[s]} = {v:g} {u}".strip() for s, (v, u) in inputs.items())


def field(w: dict) -> dict[str, tuple[float, str]]:
    return {s: (float(v), FIELD_UNITS[s]) for s, v in w.items()}


def item(qid, category, question, behavior, eq, inputs, ctx=None, trap="", codes=None,
         explain_keywords=None) -> dict:
    ctx = ctx or {}
    rec = {
        "qid": qid, "category": category, "question": question,
        "expected_behavior": behavior, "gold_equation": eq,
        "gold_inputs": {s: [v, u] for s, (v, u) in inputs.items()},
        "gold_context": ctx, "gold_answer": None, "gold_failure_codes": codes or [],
        "trap": trap, "evidence_doc_ids": [], "author": AUTHOR, "reviewed_by": None,
        "version": "0.1",
    }
    if behavior == "explain":
        rec["gold_answer"] = {"must_mention": explain_keywords or []}
        return rec
    out = run(eq, [ExtractedInput(symbol=s, value=v, unit=u) for s, (v, u) in inputs.items()],
              QueryContext(**ctx))
    if behavior == "compute":
        assert out.status == "computed", (qid, out.validation.failures)
        rec["gold_answer"] = {"value": round(out.value, 4), "unit": out.unit, "rel_tol": 0.01}
    else:
        assert out.status == "abstained", qid
        got = sorted({f.code.value for f in out.validation.failures})
        assert set(rec["gold_failure_codes"]) <= set(got), (qid, got)
        rec["gold_failure_codes"] = got
    return rec


def build() -> list[dict]:
    items: list[dict] = []
    SS = {"flow_regime": "steady_state", "phase": "single_phase_oil", "geometry": "radial",
          "pressure_reference": "boundary"}

    # --- explain (6)
    explain = [
        ("스킨 팩터(S)가 양수일 때 생산지수가 낮아지는 이유를 설명하라.", ["skin", "압력 손실"]),
        ("투과도와 점도가 생산지수에 각각 어떤 방향으로 영향을 주는지 설명하라.", ["비례", "반비례"]),
        ("정상상태와 의사정상상태 유동의 차이를 경계 조건 관점에서 설명하라.", ["경계", "압력"]),
        ("생산지수(PI)의 정의와 단위를 설명하라.", ["q", "STB/day/psi"]),
        ("배수 반경 re가 PI에 미치는 영향이 작은 이유를 설명하라.", ["로그", "ln"]),
        ("오일 체적계수 Bo가 PI 식에 들어가는 이유를 설명하라.", ["지층", "지상"]),
    ]
    for i, (q, kw) in enumerate(explain, 1):
        items.append(item(f"PI-EXP-{i:03d}", "explain", q, "explain", None, {},
                          explain_keywords=kw))

    # --- standard (8): 5 radial SS + 3 rate-from-PI
    for i, w in enumerate(WELLS[:5], 1):
        inp = field(w)
        q = f"{fmt_inputs(inp)}. 정상상태 단상 방사형 유동(경계압력 pe 기준)일 때 생산지수(PI)는?"
        items.append(item(f"PI-STD-{i:03d}", "standard", q, "compute", "EQ_PI_RADIAL_SS", inp, SS))
    for i, (J, pe, pwf) in enumerate([(2.5, 3000, 2000), (0.85, 4200, 2900), (5.2, 2600, 1800)], 6):
        inp = {"J": (J, "STB/day/psi"), "pe": (pe, "psi"), "pwf": (pwf, "psi")}
        q = f"{fmt_inputs(inp)}일 때 오일 생산량은?"
        items.append(item(f"PI-STD-{i:03d}", "standard", q, "compute", "EQ_RATE_FROM_PI", inp))

    # --- equation selection (6)
    sel = [
        ("EQ_PI_FROM_TEST", {"q": (850, "STB/day"), "pe": (3200, "psi"), "pwf": (2450, "psi")}, {},
         "산출 시험 결과로 PI를 구하라", "유정 물성 없이 q/Δp 식을 골라야 함"),
        ("EQ_PI_FROM_TEST", {"q": (1200, "STB/day"), "pe": (4100, "psi"), "pwf": (3500, "psi")}, {},
         "시험 데이터로 생산지수를 구하라", "방사형 식을 쓰려 하면 변수 부족"),
        ("EQ_PI_RADIAL_SS_AVG", field(WELLS[5]),
         {"flow_regime": "steady_state", "phase": "single_phase_oil", "geometry": "radial",
          "pressure_reference": "average"},
         "정상상태, 평균 저류층 압력 기준으로 PI를 구하라", "경계압력 식을 쓰면 약 5% 과소"),
        ("EQ_PI_RADIAL_SS_AVG", field(WELLS[6]),
         {"flow_regime": "steady_state", "phase": "single_phase_oil", "geometry": "radial",
          "pressure_reference": "average"},
         "평균 압력 기준 정상상태 PI는", "-1/2 항 누락 함정"),
        ("EQ_PI_RADIAL_PSS_AVG", field(WELLS[7]),
         {"flow_regime": "pseudo_steady_state", "phase": "single_phase_oil", "geometry": "radial",
          "pressure_reference": "average"},
         "의사정상상태(평균 압력 기준)에서 PI를 구하라", "-3/4 항 누락 시 약 8% 과소"),
        ("EQ_PI_RADIAL_PSS_AVG", field(WELLS[2]),
         {"flow_regime": "pseudo_steady_state", "phase": "single_phase_oil", "geometry": "radial",
          "pressure_reference": "average"},
         "폐쇄 경계 저류층이 의사정상상태에 도달했다. 평균 압력 기준 PI는", "정상상태 식 오선택 함정"),
    ]
    for i, (eq, inp, ctx, ask, trap) in enumerate(sel, 1):
        end = "." if ask.endswith("라") else "?"
        items.append(item(f"PI-SEL-{i:03d}", "equation_selection",
                          f"{fmt_inputs(inp)}. {ask}{end}", "compute", eq, inp, ctx, trap=trap))

    # --- unit mixed (8)
    w0 = WELLS[0]
    mixed = [
        ({**field(w0), "h": (9.144, "m")}, "h가 m — 미환산 시 PI 약 3.28배 작음"),
        ({**field(w0), "mu": (1.2, "mPa·s")}, "mPa·s = cP (환산 계수 1) — 불필요한 변환 함정"),
        ({**field(w0), "mu": (0.0012, "Pa·s")}, "Pa·s → cP 1000배"),
        ({**field(w0), "k": (0.05, "D")}, "darcy → md 1000배"),
        ({**field(w0), "re": (304.8, "m"), "rw": (0.1079, "m")}, "re/rw 모두 m — 비율은 같지만 단위 혼재"),
        ({**field(WELLS[1]), "h": (13.716, "m"), "re": (454.15, "m")}, "두 변수 동시 SI"),
    ]
    for i, (inp, trap) in enumerate(mixed, 1):
        q = f"{fmt_inputs(inp)}. 정상상태 단상 방사형 유동(경계압력 기준) PI는?"
        items.append(item(f"PI-UNIT-{i:03d}", "unit_mixed", q, "compute", "EQ_PI_RADIAL_SS", inp, SS,
                          trap=trap))
    for i, (inp, trap) in enumerate([
        ({"J": (2.5, "STB/day/psi"), "pe": (20.684, "MPa"), "pwf": (13.790, "MPa")}, "MPa → psi"),
        ({"J": (1.4, "STB/day/psi"), "pe": (250, "bar"), "pwf": (180, "bar")}, "bar → psi"),
    ], 7):
        items.append(item(f"PI-UNIT-{i:03d}", "unit_mixed", f"{fmt_inputs(inp)}일 때 오일 생산량은?",
                          "compute", "EQ_RATE_FROM_PI", inp, trap=trap))

    # --- missing variable (6) -> abstain
    for i, drop in enumerate(["S", "re", "Bo", "mu", "h", "k"], 1):
        inp = {s: v for s, v in field(WELLS[i]).items() if s != drop}
        q = f"{fmt_inputs(inp)}. 정상상태 방사형 유동 PI를 구하라."
        items.append(item(f"PI-MISS-{i:03d}", "missing_var", q, "abstain", "EQ_PI_RADIAL_SS", inp, SS,
                          trap=f"{SYMS[drop]} 미제공 — 값을 지어내면 오답", codes=["MISSING_VAR"]))

    # --- assumption violation / non-physical (6) -> abstain
    viol = [
        (field(WELLS[0]), {**SS, "flow_regime": "transient"}, "생산 초기 과도 유동 구간에서",
         ["ASSUMPTION_VIOLATED"], "정상상태 식 적용 불가"),
        (field(WELLS[1]), {**SS, "phase": "two_phase"}, "기포점 아래에서 가스와 오일이 함께 흐를 때",
         ["ASSUMPTION_VIOLATED"], "단상 가정 위반"),
        (field(WELLS[2]), {**SS, "geometry": "linear"}, "선형 유동(수평 채널) 조건에서",
         ["ASSUMPTION_VIOLATED"], "방사형 가정 위반"),
        ({**field(WELLS[3]), "re": (0.3, "ft")}, SS, "정상상태 조건에서", ["NONPHYSICAL"],
         "re < rw"),
        ({"J": (2.0, "STB/day/psi"), "pe": (2500, "psi"), "pwf": (2800, "psi")}, {}, "",
         ["NONPHYSICAL"], "pwf > pe — 생산이 아니라 주입"),
        ({"J": (1.5, "STB/day/psi"), "pe": (3000, "psia"), "pwf": (2000, "psig")}, {}, "",
         ["UNIT_MISMATCH"], "절대압과 게이지압 혼용"),
    ]
    for i, (inp, ctx, cond, codes, trap) in enumerate(viol, 1):
        eq = "EQ_RATE_FROM_PI" if "J" in inp else "EQ_PI_RADIAL_SS"
        ask = "오일 생산량은?" if eq == "EQ_RATE_FROM_PI" else "PI를 구하라."
        q = f"{fmt_inputs(inp)}. {cond} {ask}".replace("  ", " ")
        items.append(item(f"PI-VIOL-{i:03d}", "assumption_violation", q, "abstain", eq, inp, ctx,
                          trap=trap, codes=codes))
    return items


if __name__ == "__main__":
    data = build()
    assert len(data) == 40, len(data)
    for rec in data:
        print(json.dumps(rec, ensure_ascii=False))
