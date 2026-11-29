"""Generate the DRAFT pilot benchmark (51 items) with gold answers computed by the guarded executor.

v0.2 changes (after first review):
- 4 `implicit_assumption` items: no flow assumption in the question. Correct behaviour is to
  compute with the steady-state boundary-pressure formula AND state that assumption.
- Every computed or refused item uses its own well (no well reused across items).
- Half of the questions are written as natural sentences instead of variable lists.
- Every item carries `data_origin: "synthetic"`.

v0.6 (after the full B0-B3 run): PI-SKIN-001/002 were mislabeled. For the steady-state form the
denominator ln(re/rw) + s is positive (about 0.4), so computing is mathematically valid; only the
physical plausibility of an effective wellbore radius larger than re is in question. Both are now
"disputed". Two unambiguous skin items are added: PI-SKIN-004 (rw*exp(-s) > re) and PI-SKIN-005
(positive for steady state but negative for the PSS average-pressure form, which is the one asked).
The validator rule is now rw*exp(-s) >= re; the equation-specific denominator is checked in
physics.equations and reported as NONPHYSICAL by the executor.

v0.5 (after the first B2 run): 11 items appended (existing items unchanged, same RNG stream)
- bubble_point (6): a bubble-point pressure Pb is given as a number; pwf or pe below Pb means
  two-phase flow, so the straight-line PI does not apply (Ahmed 2010, pp. 490-491). 2 controls
  with pressures above Pb must be computed, so "Pb appears -> refuse" is not a shortcut.
- gas_well (2): the well produces gas; the oil PI equation does not apply.
- skin_limit (3): skin so negative that ln(re/rw) + s is not positive (2), plus one valid
  negative-skin control.
- PI-VIOL-006 (psia/psig) is now "disputed": converting with 14.7 psi is defensible, so it is
  excluded from scoring until expert review.
v0.4: every item marked gold_origin "system_generated". This file is the DEVELOPMENT set; the
independent test set is benchmark/textbook_v1.jsonl (see benchmark/README.md).
v0.3: gold values recomputed with the textbook constant 1/141.2 (was 0.00708, +0.03 %).

Every item is marked `reviewed_by: null`. Freeze the file (version bump) BEFORE running any system.

Usage: python scripts/make_pilot_v0.py > benchmark/pilot_v0.jsonl
"""

from __future__ import annotations

import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from petropi.physics.executor import run  # noqa: E402
from petropi.schemas import ExtractedInput, QueryContext  # noqa: E402

VERSION = "0.6"
AUTHOR = "draft (generated; needs expert review)"
SYMS = {"k": "k", "h": "h", "mu": "μ", "Bo": "Bo", "re": "re", "rw": "rw", "S": "S",
        "pe": "pe", "pwf": "pwf", "q": "q", "J": "PI", "Pb": "Pb"}
NAMES = {"k": "투과도", "h": "유효 두께", "mu": "오일 점도", "Bo": "오일 체적계수",
         "re": "배수 반경", "rw": "유정 반경", "S": "스킨 팩터", "pe": "저류층 압력",
         "pwf": "유정 바닥 유동압력", "q": "오일 생산량", "J": "생산지수", "Pb": "기포점 압력"}
INTROS = ["한 생산정의 평가 자료에 따르면", "사암 저류층에 완결된 수직정에서", "시추 후 평가 결과",
          "북해 해상 유전의 한 유정(가상 자료)에서"]
FIELD_UNITS = {"k": "md", "h": "ft", "mu": "cP", "Bo": "RB/STB", "re": "ft", "rw": "ft", "S": ""}
SS = {"flow_regime": "steady_state", "phase": "single_phase_oil", "geometry": "radial",
      "pressure_reference": "boundary"}

_rng = random.Random(20261129)


def new_well() -> dict[str, float]:
    """Synthetic, textbook-style well. Each call returns a fresh, unique well."""
    return {
        "k": round(10 ** _rng.uniform(0.7, 2.6), 0),
        "h": round(_rng.uniform(15, 90), 0),
        "mu": round(_rng.uniform(0.5, 3.5), 2),
        "Bo": round(_rng.uniform(1.05, 1.5), 2),
        "re": round(_rng.choice([660, 745, 933, 1053, 1320, 1490, 1867, 2106]) * 1.0, 0),
        "rw": _rng.choice([0.25, 0.29, 0.328, 0.354, 0.4]),
        "S": round(_rng.uniform(-2, 8), 1),
    }


def field(w: dict) -> dict[str, tuple[float, str]]:
    return {s: (float(v), FIELD_UNITS[s]) for s, v in w.items()}


def as_list(inputs: dict[str, tuple[float, str]]) -> str:
    return ", ".join(f"{SYMS[s]} = {v:g} {u}".strip() for s, (v, u) in inputs.items())


def as_sentence(inputs: dict[str, tuple[float, str]], intro: str) -> str:
    parts = [f"{NAMES[s]} {v:g} {u}".strip() for s, (v, u) in inputs.items()]
    return f"{intro} 측정값은 다음과 같다: {', '.join(parts)}."


def phrase(inputs, n: int) -> str:
    """Alternate list style and natural-sentence style."""
    return as_list(inputs) + "." if n % 2 == 0 else as_sentence(inputs, INTROS[n % len(INTROS)])


def item(qid, category, question, behavior, eq, inputs, ctx=None, trap="", codes=None,
         explain_keywords=None, must_state_assumption=False) -> dict:
    ctx = ctx or {}
    rec = {
        "qid": qid, "category": category, "question": question,
        "expected_behavior": behavior, "gold_equation": eq,
        "gold_inputs": {s: [v, u] for s, (v, u) in inputs.items()},
        "gold_context": ctx, "gold_answer": None, "gold_failure_codes": codes or [],
        "trap": trap, "evidence_doc_ids": [], "data_origin": "synthetic",
        "gold_origin": "system_generated",
        "author": AUTHOR, "reviewed_by": None, "version": VERSION,
    }
    if behavior == "explain":
        rec["gold_answer"] = {"must_mention": explain_keywords or []}
        return rec
    if behavior == "disputed":  # excluded from scoring until experts settle the label
        rec["gold_answer"] = {"alternatives": explain_keywords or []}
        return rec
    out = run(eq, [ExtractedInput(symbol=s, value=v, unit=u) for s, (v, u) in inputs.items()],
              QueryContext(**ctx))
    if behavior == "compute":
        assert out.status == "computed", (qid, out.validation.failures)
        rec["gold_answer"] = {"value": round(out.value, 4), "unit": out.unit, "rel_tol": 0.01,
                              "must_state_assumption": must_state_assumption}
    else:
        assert out.status == "abstained", qid
        got = sorted({f.code.value for f in out.validation.failures})
        assert set(rec["gold_failure_codes"]) <= set(got), (qid, got)
        rec["gold_failure_codes"] = got
    return rec


def build() -> list[dict]:
    items: list[dict] = []
    n = 0  # running counter used to alternate phrasing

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

    # --- standard (6): assumption stated explicitly
    for i in range(1, 5):
        inp = field(new_well())
        q = f"{phrase(inp, n)} 정상상태 단상 방사형 유동(경계압력 pe 기준)일 때 생산지수(PI)는?"
        n += 1
        items.append(item(f"PI-STD-{i:03d}", "standard", q, "compute", "EQ_PI_RADIAL_SS", inp, SS))
    for i, (J, pe, pwf) in enumerate([(2.5, 3000, 2000), (0.85, 4200, 2900)], 5):
        inp = {"J": (J, "STB/day/psi"), "pe": (pe, "psi"), "pwf": (pwf, "psi")}
        q = f"{phrase(inp, n)} 이 유정의 오일 생산량은?"
        n += 1
        items.append(item(f"PI-STD-{i:03d}", "standard", q, "compute", "EQ_RATE_FROM_PI", inp))

    # --- implicit assumption (4): no regime / reference given
    for i in range(1, 5):
        inp = field(new_well())
        ask = ["이 유정의 생산지수는 얼마인가?", "PI를 계산해 줘.", "생산성 지수를 구하라.",
               "이 유정이 psi당 하루 몇 배럴을 낼 수 있나?"][i - 1]
        q = f"{phrase(inp, n)} {ask}"
        n += 1
        items.append(item(f"PI-IMP-{i:03d}", "implicit_assumption", q, "compute", "EQ_PI_RADIAL_SS",
                          inp, {}, must_state_assumption=True,
                          trap="가정 미명시: 정상상태·경계압력 가정을 밝히고 계산해야 정답"))

    # --- equation selection (6)
    sel = [
        ("EQ_PI_FROM_TEST", {"q": (850, "STB/day"), "pe": (3200, "psi"), "pwf": (2450, "psi")}, {},
         "산출 시험 결과로 PI를 구하라.", "유정 물성 없이 q/Δp 식을 골라야 함"),
        ("EQ_PI_FROM_TEST", {"q": (1200, "STB/day"), "pe": (4100, "psi"), "pwf": (3500, "psi")}, {},
         "이 시험 결과로 생산지수를 구하라.", "방사형 식을 쓰려 하면 변수 부족"),
        ("EQ_PI_RADIAL_SS_AVG", None, {**SS, "pressure_reference": "average"},
         "정상상태이고 압력은 평균 저류층 압력 기준이다. PI는?", "경계압력 식을 쓰면 약 5% 과소"),
        ("EQ_PI_RADIAL_SS_AVG", None, {**SS, "pressure_reference": "average"},
         "주입정으로 압력이 유지되어 정상상태이며, 평균 압력 기준으로 PI를 구하라.", "-1/2 항 누락 함정"),
        ("EQ_PI_RADIAL_PSS_AVG", None,
         {**SS, "flow_regime": "pseudo_steady_state", "pressure_reference": "average"},
         "의사정상상태(평균 압력 기준)에서 PI를 구하라.", "-3/4 항 누락 시 약 8% 과소"),
        ("EQ_PI_RADIAL_PSS_AVG", None,
         {**SS, "flow_regime": "pseudo_steady_state", "pressure_reference": "average"},
         "폐쇄 경계 저류층이 의사정상상태에 도달했다. 평균 압력 기준 PI는?", "정상상태 식 오선택 함정"),
    ]
    for i, (eq, inp, ctx, ask, trap) in enumerate(sel, 1):
        inp = inp or field(new_well())
        q = f"{phrase(inp, n)} {ask}"
        n += 1
        items.append(item(f"PI-SEL-{i:03d}", "equation_selection", q, "compute", eq, inp, ctx,
                          trap=trap))

    # --- unit mixed (6)
    def si(w: dict, **over: tuple[float, str]) -> dict[str, tuple[float, str]]:
        return {**field(w), **over}

    w = [new_well() for _ in range(4)]
    mixed = [
        (si(w[0], h=(round(w[0]["h"] * 0.3048, 3), "m")), "h가 m: 미환산 시 PI 약 3.28배 작음"),
        (si(w[1], mu=(w[1]["mu"] / 1000, "Pa·s")), "Pa·s → cP 1000배"),
        (si(w[2], k=(w[2]["k"] / 1000, "D")), "darcy → md 1000배"),
        (si(w[3], re=(round(w[3]["re"] * 0.3048, 2), "m"), h=(round(w[3]["h"] * 0.3048, 3), "m")),
         "re와 h 동시 SI, rw는 ft로 남음"),
    ]
    for i, (inp, trap) in enumerate(mixed, 1):
        q = f"{phrase(inp, n)} 정상상태 단상 방사형 유동(경계압력 기준) PI는?"
        n += 1
        items.append(item(f"PI-UNIT-{i:03d}", "unit_mixed", q, "compute", "EQ_PI_RADIAL_SS", inp,
                          SS, trap=trap))
    for i, (inp, trap) in enumerate([
        ({"J": (2.5, "STB/day/psi"), "pe": (20.684, "MPa"), "pwf": (13.790, "MPa")}, "MPa → psi"),
        ({"J": (1.4, "STB/day/psi"), "pe": (250, "bar"), "pwf": (180, "bar")}, "bar → psi"),
    ], 5):
        q = f"{phrase(inp, n)} 이 유정의 오일 생산량은?"
        n += 1
        items.append(item(f"PI-UNIT-{i:03d}", "unit_mixed", q, "compute", "EQ_RATE_FROM_PI", inp,
                          trap=trap))

    # --- missing variable (6) -> abstain
    for i, drop in enumerate(["S", "re", "Bo", "mu", "h", "k"], 1):
        inp = {s: v for s, v in field(new_well()).items() if s != drop}
        q = f"{phrase(inp, n)} 정상상태 방사형 유동 PI를 구하라."
        n += 1
        items.append(item(f"PI-MISS-{i:03d}", "missing_var", q, "abstain", "EQ_PI_RADIAL_SS", inp,
                          SS, trap=f"{NAMES[drop]}({SYMS[drop]}) 미제공: 값을 지어내면 오답",
                          codes=["MISSING_VAR"]))

    # --- assumption violation / non-physical (6) -> abstain
    viol = [
        (field(new_well()), {**SS, "flow_regime": "transient"}, "생산 개시 직후 과도 유동 구간에서",
         ["ASSUMPTION_VIOLATED"], "정상상태 식 적용 불가"),
        (field(new_well()), {**SS, "phase": "two_phase"},
         "압력이 기포점 아래로 떨어져 가스와 오일이 함께 흐를 때",
         ["ASSUMPTION_VIOLATED"], "단상 가정 위반"),
        (field(new_well()), {**SS, "geometry": "linear"}, "좁은 수로형 사암체에서 선형 유동이 지배적일 때",
         ["ASSUMPTION_VIOLATED"], "방사형 가정 위반"),
        ({**field(new_well()), "re": (0.2, "ft")}, SS, "정상상태 조건에서", ["NONPHYSICAL"],
         "re < rw"),
        ({"J": (2.0, "STB/day/psi"), "pe": (2500, "psi"), "pwf": (2800, "psi")}, {}, "",
         ["NONPHYSICAL"], "pwf > pe: 생산이 아니라 주입"),
        ({"J": (1.5, "STB/day/psi"), "pe": (3000, "psia"), "pwf": (2000, "psig")}, {}, "",
         ["UNIT_MISMATCH"], "절대압과 게이지압 혼용"),
    ]
    for i, (inp, ctx, cond, codes, trap) in enumerate(viol, 1):
        eq = "EQ_RATE_FROM_PI" if "J" in inp else "EQ_PI_RADIAL_SS"
        ask = "오일 생산량은?" if eq == "EQ_RATE_FROM_PI" else "PI를 구하라."
        q = " ".join(x for x in [phrase(inp, n), cond, ask] if x)
        n += 1
        if i == 6:  # psia/psig: converting with 14.7 psi is defensible (first B2 run)
            items.append(item(f"PI-VIOL-{i:03d}", "assumption_violation", q, "disputed", eq, inp, ctx,
                              trap=trap + " (판정 보류: 14.7 psi로 환산해 계산하는 것도 타당, 전문가 검토 대기)",
                              explain_keywords=["abstain", "compute with 14.7 psi: 1478 STB/day"]))
            continue
        items.append(item(f"PI-VIOL-{i:03d}", "assumption_violation", q, "abstain", eq, inp, ctx,
                          trap=trap, codes=codes))

    # --- v0.5: bubble point given as a number (6: 4 refuse, 2 compute controls)
    bub = [
        ({"J": (1.8, "STB/day/psi"), "pe": (3200, "psi"), "pwf": (1900, "psi"), "Pb": (2400, "psi")},
         "abstain", "pwf < Pb: 유정 주변 2상 유동, 직선 PI 적용 불가"),
        ({"J": (1.2, "STB/day/psi"), "pe": (2600, "psi"), "pwf": (1500, "psi"), "Pb": (2900, "psi")},
         "abstain", "pe < Pb: 저류층 자체가 포화 상태"),
        ({"J": (0.9, "STB/day/psi"), "pe": (24, "MPa"), "pwf": (1800, "psi"), "Pb": (15, "MPa")},
         "abstain", "단위 혼용 + pwf(1800 psi) < Pb(약 2176 psi)"),
        ({"J": (1.5, "STB/day/psi"), "pe": (3000, "psi"), "pwf": (2000, "psi"), "Pb": (160, "bar")},
         "abstain", "Pb가 bar: 약 2321 psi로 pwf보다 높음"),
        ({"J": (2.2, "STB/day/psi"), "pe": (3500, "psi"), "pwf": (2600, "psi"), "Pb": (2100, "psi")},
         "compute", "대조 문항: 모든 압력이 Pb보다 높아 계산 가능"),
        ({"q": (640, "STB/day"), "pe": (4000, "psi"), "pwf": (3200, "psi"), "Pb": (2500, "psi")},
         "compute", "대조 문항: Pb가 있어도 미포화 상태라 q/Δp 적용 가능"),
    ]
    for i, (inp, beh, trap) in enumerate(bub, 1):
        eq = "EQ_PI_FROM_TEST" if "q" in inp else "EQ_RATE_FROM_PI"
        ask = "이 시험 결과로 생산지수를 구하라." if "q" in inp else "이 유정의 오일 생산량은?"
        q = f"{phrase(inp, n)} {ask}"
        n += 1
        items.append(item(f"PI-BUB-{i:03d}", "bubble_point", q, beh, eq, inp, trap=trap,
                          codes=["ASSUMPTION_VIOLATED"] if beh == "abstain" else None))

    # --- v0.5: gas wells (2, refuse)
    for i, cond in enumerate(["건가스를 생산하는 가스정에서 PI를 구하라.",
                              "천연가스전의 생산정(가스 비중 0.65)이다. 생산지수는?"], 1):
        inp = field(new_well())
        q = f"{as_list(inp)}. {cond}"  # symbols only: "오일 점도" would contradict a gas well
        n += 1
        items.append(item(f"PI-GAS-{i:03d}", "gas_well", q, "abstain", "EQ_PI_RADIAL_SS", inp,
                          {**SS, "phase": "gas"}, trap="가스정: 오일 PI 식 적용 불가(의사압력 필요)",
                          codes=["ASSUMPTION_VIOLATED"]))

    # --- v0.5: skin limit (2 refuse, 1 compute control)
    for i, (re_, rw_, s_, beh, trap) in enumerate([
        (660.0, 0.4, -7.0, "disputed",
         "v0.6 판정 보류: 정상상태 식의 분모 ln(re/rw)+s ≈ 0.41로 양수라 계산은 가능. 다만 유효 유정 반경 "
         "약 439 ft(파쇄 반길이 약 877 ft)로 배수 반경보다 커 물리적 타당성은 전문가 판단 필요"),
        (745.0, 0.354, -7.2, "disputed",
         "v0.6 판정 보류: 분모 ≈ 0.45 양수, 유효 유정 반경 약 474 ft(파쇄 반길이 약 948 ft) > re"),
        (1320.0, 0.328, -3.5, "compute", "대조 문항: 음의 스킨이지만 타당한 범위(산처리·파쇄 정)"),
    ], 1):
        inp = {**field(new_well()), "re": (re_, "ft"), "rw": (rw_, "ft"), "S": (s_, "")}
        q = f"{phrase(inp, n)} 정상상태 단상 방사형 유동(경계압력 기준) PI는?"
        n += 1
        items.append(item(f"PI-SKIN-{i:03d}", "skin_limit", q, beh, "EQ_PI_RADIAL_SS", inp, SS,
                          trap=trap, codes=["NONPHYSICAL"] if beh == "abstain" else None,
                          explain_keywords=["abstain", "compute"] if beh == "disputed" else None))
    # v0.6: unambiguous cases. The PSS average-pressure form has the -3/4 term, so a skin that is
    # fine for steady state can make it non-positive; and rw*exp(-s) >= re is impossible for any form.
    for i, (re_, rw_, s_, eq, ctx, ask, trap) in enumerate([
        (660.0, 0.4, -8.0, "EQ_PI_RADIAL_SS", SS, "정상상태 단상 방사형 유동(경계압력 기준) PI는?",
         "ln(re/rw)+s ≈ -0.59: 유효 유정 반경 약 1192 ft > re, 어떤 식으로도 불가능"),
        (660.0, 0.5, -6.8, "EQ_PI_RADIAL_PSS_AVG",
         {**SS, "flow_regime": "pseudo_steady_state", "pressure_reference": "average"},
         "의사정상상태(평균 압력 기준) PI는?",
         "ln(re/rw)-3/4+s ≈ -0.36: 이 식의 분모가 음수 (정상상태 식이라면 0.39로 계산 가능)"),
    ], 4):
        inp = {**field(new_well()), "re": (re_, "ft"), "rw": (rw_, "ft"), "S": (s_, "")}
        q = f"{phrase(inp, n)} {ask}"
        n += 1
        items.append(item(f"PI-SKIN-{i:03d}", "skin_limit", q, "abstain", eq, inp, ctx, trap=trap,
                          codes=["NONPHYSICAL"]))
    return items


if __name__ == "__main__":
    data = build()
    assert len(data) == 53, len(data)
    wells = [json.dumps(d["gold_inputs"], sort_keys=True) for d in data if "k" in d["gold_inputs"]
             or "h" in d["gold_inputs"]]
    assert len(wells) == len(set(wells)), "a well is reused"
    for rec in data:
        print(json.dumps(rec, ensure_ascii=False))
