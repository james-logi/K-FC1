"""리스크 레지스터 생성 (F7 백엔드, 답안 6-3).

각 리스크를 '기준 실행 ↔ 스트레스 실행(↔ 대응 실행)'의 KPI 차이로 정량화한다.
정량 영향은 모두 out/runs/<실행>/kpi.json에서 읽은 시스템 산출값이다.

python -m kafc.sim.risk [risks.json]   → out/compare/risk_register.csv / .md
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

from ..config import ROOT
from .stats import RUNS_DIR

COMPARE_DIR = ROOT / "out" / "compare"
DEFAULT_SPEC = ROOT / "alternatives" / "risks.json"


def load_kpi(name: str) -> dict:
    return json.loads((RUNS_DIR / name / "kpi.json").read_text(encoding="utf-8"))


def w4_slack_min(k: dict, day: str = "11/11") -> float | None:
    """W4 마감(익일 03:30) 대비 해당일 접수 주문의 최종 완료 여유(분). 음수면 지연."""
    last = k["days"].get(day, {}).get("last_done")
    if not last:
        return None
    t = pd.Timestamp(f"2026/{last}")
    dl = pd.Timestamp(f"2026/{day}") + pd.Timedelta(hours=27.5)
    return round((dl - t).total_seconds() / 60, 0)


def metrics(k: dict) -> dict:
    d = k["days"]
    s2 = k.get("s2", {})
    ns = s2.get("4-3_night_stop_station_hours", {})
    return {
        "주간 정시출고율(%)": k["on_time_pct_week"],
        "11/11 정시출고율(%)": d.get("11/11", {}).get("on_time_pct"),
        "11/11 W4 정시출고율(%)": d.get("11/11", {}).get("W4_on_time_pct"),
        "11/12 정시출고율(%)": d.get("11/12", {}).get("on_time_pct"),
        "W4 마감 여유(분)": w4_slack_min(k),
        "지연 주문(건)": k["late_orders"],
        "예외 주문(건/일)": s2.get("4-4_exceptions_per_day"),
        "인적 개입(건/일)": s2.get("4-4_interventions_per_day"),
        "야간 인적 개입(건/일)": s2.get("night_interventions_per_day"),
        "야간 정지 롤+잼(스테이션·시간)": round((ns.get("롤") or 0) + (ns.get("잼") or 0), 1),
        "피크 실효 UPH": k["peak_window_1111"]["station_effective_uph"],
        "CAPEX(억)": k["capex"]["capex"],
        "OPEX(억/년)": k["opex"]["opex"],
    }


def _fmt_change(m0: dict, m1: dict, keys: list[str]) -> str:
    parts = []
    for key in keys:
        a, b = m0.get(key), m1.get(key)
        if a is None or b is None:
            continue
        parts.append(f"{key} {a:g} → {b:g}")
    return "; ".join(parts)


def build_register(spec: dict) -> pd.DataFrame:
    rows = []
    for i, r in enumerate(spec["risks"], 1):
        m_base = metrics(load_kpi(r["base_run"]))
        m_stress = metrics(load_kpi(r["stress_run"]))
        row = {
            "순위": i, "리스크": r["risk"], "발생 조건": r["condition"],
            "정량 영향(시뮬레이션)": _fmt_change(m_base, m_stress, r["impact_keys"]),
            "조기 경보 지표": r["early_warning"], "대응 방안": r["response"],
            "대응 효과(시뮬레이션)": "",
            "근거 실행": f"{r['base_run']} → {r['stress_run']}",
        }
        if r.get("response_run"):
            m_resp = metrics(load_kpi(r["response_run"]))
            row["대응 효과(시뮬레이션)"] = _fmt_change(m_stress, m_resp, r["impact_keys"])
            row["근거 실행"] += f" → {r['response_run']}"
        rows.append(row)
    return pd.DataFrame(rows)


def to_markdown(df: pd.DataFrame) -> str:
    lines = ["# 리스크 레지스터 (Top 5)", "",
             "정량 영향·대응 효과는 모두 시뮬레이션 산출값(out/runs/<실행>/kpi.json).", ""]
    for _, r in df.iterrows():
        lines += [f"## {r['순위']}. {r['리스크']}", "",
                  f"- **발생 조건**: {r['발생 조건']}",
                  f"- **정량 영향**: {r['정량 영향(시뮬레이션)']}",
                  f"- **조기 경보 지표**: {r['조기 경보 지표']}",
                  f"- **대응 방안**: {r['대응 방안']}"]
        if r["대응 효과(시뮬레이션)"]:
            lines.append(f"- **대응 효과**: {r['대응 효과(시뮬레이션)']}")
        lines += [f"- 근거 실행: `{r['근거 실행']}`", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    argv = argv if argv is not None else sys.argv[1:]
    spec_path = Path(argv[0]) if argv else DEFAULT_SPEC
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    df = build_register(spec)
    COMPARE_DIR.mkdir(parents=True, exist_ok=True)
    df.to_csv(COMPARE_DIR / "risk_register.csv", index=False, encoding="utf-8-sig")
    md = to_markdown(df)
    (COMPARE_DIR / "risk_register.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
