"""결함 기록부 — F1 화면과 답안 1-6(결함 유형 수·처리 규칙)의 원천."""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd


@dataclass
class DefectLog:
    rows: list[dict] = field(default_factory=list)

    def add(self, table: str, defect: str, count: int, rule: str, samples=None,
            kind: str = "결함") -> None:
        """count가 0이면 기록하지 않는다(발견된 결함만 유형으로 센다).

        kind: "결함"(데이터 오류) | "처리"(오류는 아니지만 규칙상 제외·변환한 것, 예: 취소 주문)
        """
        count = int(count)
        if count <= 0:
            return
        sample = ""
        if samples is not None:
            vals = list(pd.Series(samples).astype(str).unique()[:5])
            sample = ", ".join(vals)
        self.rows.append({"kind": kind, "table": table, "defect": defect, "count": count,
                          "rule": rule, "samples": sample})

    def to_frame(self) -> pd.DataFrame:
        cols = ["kind", "table", "defect", "count", "rule", "samples"]
        df = pd.DataFrame(self.rows, columns=cols)
        df.insert(0, "no", range(1, len(df) + 1))
        return df

    @property
    def n_types(self) -> int:
        """결함 유형 수(답안 1-6). '처리' 항목은 세지 않는다."""
        return sum(r["kind"] == "결함" for r in self.rows)
