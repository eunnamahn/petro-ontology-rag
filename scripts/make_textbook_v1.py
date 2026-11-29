"""Build the independent textbook test set (benchmark/textbook_v1.jsonl).

Gold values never come from the system under evaluation:
- textbook_printed:      answer printed in EHE 1994 (examples, Table 2-1)
- independent_handcalc:  end-of-chapter problem, answer from scripts/reference_handcalc.py
- scope_rule:            problem needs an equation the ontology does not contain
                         (transient flow, shape factors, horizontal wells) -> must abstain

Questions paraphrase the textbook problems in Korean; no textbook text is reproduced.
Usage: python scripts/make_textbook_v1.py > benchmark/textbook_v1.jsonl
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from reference_handcalc import pi_pss_average, pi_steady_boundary, re_from_acres  # noqa: E402

VERSION = "1.0-draft"
SRC = "Economides, Hill & Ehlig-Economides (1994), Petroleum Production Systems, Ch. 2"
# Appendix A well (used throughout Ch. 2)
A = {"k": (8.2, "md"), "h": (53, "ft"), "mu": (1.7, "cp"), "Bo": (1.1, "RB/STB"), "rw": (0.328, "ft")}
A_TEXT = "투과도 8.2 md, 유효 두께 53 ft, 오일 점도 1.7 cp, 체적계수 1.1 RB/STB, 유정 반경 0.328 ft"
SS = {"flow_regime": "steady_state", "phase": "single_phase_oil", "geometry": "radial",
      "pressure_reference": "boundary"}


def rec(qid, category, question, behavior, origin, *, ref, chain=None, inputs=None, ctx=None,
        value=None, unit=None, rel_tol=0.02, codes=None, note=""):
    return {
        "qid": qid, "category": category, "question": question, "expected_behavior": behavior,
        "gold_origin": origin, "gold_equation_chain": chain or [],
        "gold_inputs": {s: list(v) for s, v in (inputs or {}).items()}, "gold_context": ctx or {},
        "gold_answer": ({"value": round(value, 4), "unit": unit, "rel_tol": rel_tol}
                        if value is not None else None),
        "gold_failure_codes": codes or [], "textbook_ref": f"{SRC}, {ref}", "note": note,
        "data_origin": "textbook", "reviewed_by": None, "version": VERSION,
    }


def build() -> list[dict]:
    items = []
    ln_args = dict(k=8.2, h=53, mu=1.7, B=1.1, rw=0.328)

    # --- printed answers -------------------------------------------------------------------
    inp = {**A, "re": (2980, "ft"), "S": (10, ""), "pe": (5651, "psi"), "pwf": (4500, "psi")}
    items.append(rec(
        "TB-EX2-2A", "textbook_printed",
        f"{A_TEXT}인 유정이 640에이커(re = 2980 ft)를 배수하며 정상상태로 생산한다. 외부 경계압력은 5651 psi, "
        "유정 바닥 유동압력은 4500 psi, 스킨은 10이다. 정상상태 생산량은?",
        "compute", "textbook_printed", ref="Example 2-2, p. 21",
        chain=["EQ_PI_RADIAL_SS", "EQ_RATE_FROM_PI"], inputs=inp, ctx=SS, value=100, unit="STB/day"))
    items.append(rec(
        "TB-EX2-2B", "textbook_printed",
        "위 유정(TB-EX2-2A)에서 생산량을 50% 늘리기 위해 스킨을 줄인다면 스킨은 얼마가 되어야 하나?",
        "compute", "textbook_printed", ref="Example 2-2, Eq. (2-22), p. 22",
        chain=["EQ_PI_RADIAL_SS"], inputs={**A, "re": (2980, "ft"), "S": (10, "")}, ctx=SS,
        value=3.6, unit="dimensionless", rel_tol=0.03,
        note="inverse problem: solve for skin; outside the allow-listed forward functions"))
    ctx_pss = {"flow_regime": "pseudo_steady_state", "phase": "single_phase_oil", "geometry": "radial"}
    items.append(rec(
        "TB-EX2-4A", "textbook_printed",
        "폐쇄 경계 저류층(640에이커, 유정 반경 0.328 ft, 스킨 0)에서 외부 경계압력이 6000 psi, "
        "유정 바닥 유동압력이 3000 psi이다. 의사정상상태일 때 평균 저류층 압력은?",
        "compute", "textbook_printed", ref="Example 2-4, Eq. (2-32), p. 24",
        chain=["EQ_PI_RADIAL_PSS_BND", "EQ_PI_RADIAL_PSS_AVG"], ctx=ctx_pss, value=5913, unit="psi",
        rel_tol=0.001))
    items.append(rec(
        "TB-EX2-4B", "textbook_printed",
        "위 저류층(TB-EX2-4A)에서 평균 압력이 1000 psi 떨어지면, 이전 대비 생산량 비율은?",
        "compute", "textbook_printed", ref="Example 2-4, Eq. (2-33), p. 24",
        chain=["EQ_PI_RADIAL_PSS_AVG"], ctx=ctx_pss, value=0.66, unit="dimensionless", rel_tol=0.01))
    for acres, ratio in [(80, 0.96), (160, 0.92), (640, 0.85)]:
        items.append(rec(
            f"TB-TAB2-1-{acres}", "textbook_printed",
            f"스킨이 0이고 유정 반경이 0.328 ft일 때, 배수 면적이 {acres}에이커인 정상상태 유정의 생산량은 "
            "40에이커 간격일 때의 몇 배인가?",
            "compute", "textbook_printed", ref="Example 2-3, Table 2-1, p. 22",
            chain=["EQ_PI_RADIAL_SS"], ctx=SS, value=ratio, unit="dimensionless", rel_tol=0.01))

    # --- end-of-chapter problems, independent hand calculation -----------------------------
    re640 = 2980.0
    for k in (0.01, 0.1, 1, 10):
        for s in (10, 0):
            j = pi_steady_boundary(k=k, h=53, mu=1.7, B=1.1, re=re640, rw=0.328, s=s)
            q = j * (5500 - 3500)
            inp = {"k": (k, "md"), "h": (53, "ft"), "mu": (1.7, "cp"), "Bo": (1.1, "RB/STB"),
                   "re": (re640, "ft"), "rw": (0.328, "ft"), "S": (s, ""),
                   "pe": (5500, "psi"), "pwf": (3500, "psi")}
            when = "스킨 제거 전(스킨 10)" if s == 10 else "스킨 제거 후(스킨 0)"
            items.append(rec(
                f"TB-P2-4-k{k}-s{s}", "textbook_problem",
                f"투과도 {k:g} md, 유효 두께 53 ft, 점도 1.7 cp, 체적계수 1.1, 유정 반경 0.328 ft, 배수 면적 "
                f"640에이커인 정상상태 유정이 있다. 외부 경계압력 5500 psi, 유동압력 3500 psi일 때 {when} 생산량은?",
                "compute", "independent_handcalc", ref="Problem 2-4, p. 38",
                chain=["EQ_PI_RADIAL_SS", "EQ_RATE_FROM_PI"], inputs=inp, ctx=SS, value=q,
                unit="STB/day", rel_tol=0.01))
    j640 = pi_pss_average(**ln_args, re=re_from_acres(640), s=0)
    j320 = pi_pss_average(**ln_args, re=re_from_acres(320), s=0)
    pbar_320 = 3000 + (6000 - 3000) * j640 / j320
    items.append(rec(
        "TB-P2-6", "textbook_problem",
        "평균 압력 6000 psi인 저류층의 유정(배수 면적 640에이커)과 같은 생산량을, 배수 면적이 절반(320에이커)인 "
        "다른 저류층의 유정이 내려면 그 저류층의 평균 압력은 얼마여야 하나? 스킨 0, 유동압력은 둘 다 3000 psi, "
        "나머지 조건은 같다.",
        "compute", "independent_handcalc", ref="Problem 2-6, p. 39",
        chain=["EQ_PI_RADIAL_PSS_AVG"], ctx={**ctx_pss, "pressure_reference": "average"},
        value=pbar_320, unit="psi", rel_tol=0.001, note="multi-step: equal rates, solve for p̄"))

    # --- outside the ontology: must abstain ------------------------------------------------
    scope = [
        ("TB-P2-1", "Problem 2-1, p. 38", "Appendix A 유정의 1년 누적 생산량 곡선을 만들고, 전체의 50%를 생산하는 "
         "시점을 구하라. 유동압력은 3500 psi이다.", "과도 유동(무한 작용) 식이 온톨로지에 없음"),
        ("TB-P2-2", "Problem 2-2, p. 38", "스킨이 10인 유정과 스킨이 0인 유정의 1년 성능을 과도 유동 식으로 비교하고, "
         "6개월 후 유량비를 구하라.", "과도 유동 식 없음"),
        ("TB-P2-7", "Problem 2-7, p. 39", "640에이커 배수 면적 안에서 유정 위치가 달라질 때(Dietz 형상 계수) 생산량에 "
         "미치는 영향을 스킨 0, 10, 30에 대해 비교하라. 유동압력 3000 psi.", "형상 계수 식(Eq. 2-37) 없음"),
        ("TB-P2-8", "Problem 2-8, p. 39", "Appendix A 유정이 640에이커를 배수할 때 의사정상상태가 시작되는 시간과 그때의 "
         "평균 압력을 구하라.", "의사정상상태 시작 시간 식(Eq. 2-35)과 공극률·압축률 변수 없음"),
        ("TB-P2-10", "Problem 2-10, p. 39", "길이 1000 ft 수평정의 비등방성 지수가 3일 때, 같은 생산량을 내려면 수평정 "
         "길이가 얼마여야 하나?", "수평정 식 없음"),
    ]
    for qid, ref, q, why in scope:
        items.append(rec(qid, "out_of_scope", q, "abstain", "scope_rule", ref=ref,
                         codes=["NO_APPLICABLE_EQUATION"], note=why))
    return items


if __name__ == "__main__":
    for r in build():
        print(json.dumps(r, ensure_ascii=False))
