"""원천 데이터 정제. 각 함수는 정제된 DataFrame을 돌려주고, 발견한 결함을 DefectLog에 남긴다."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import PACKAGING_ALIASES, PACKAGING_TYPES, T0, CleanPolicy
from .defects import DefectLog

_T0 = pd.Timestamp(T0)


# --------------------------------------------------------------------------- SKU
def clean_sku(raw: pd.DataFrame, policy: CleanPolicy, log: DefectLog) -> pd.DataFrame:
    s = raw.copy()
    s["updated_at"] = pd.to_datetime(s["updated_at"], errors="coerce")

    dup = s["sku_id"].duplicated(keep=False)
    log.add("sku", "sku_id 중복(구버전 행 공존)", s["sku_id"].duplicated().sum(),
            "updated_at이 최신인 행만 유지", s.loc[dup, "sku_id"])
    s = s.sort_values(["sku_id", "updated_at"]).drop_duplicates("sku_id", keep="last")

    # 포장형태 표기 통일
    raw_pkg = s["packaging_type"]
    pkg = raw_pkg.str.strip().str.upper().replace(PACKAGING_ALIASES)
    pkg = pkg.replace({k.upper(): v for k, v in PACKAGING_ALIASES.items()})
    changed = raw_pkg != pkg
    log.add("sku", "포장형태 표기 변형(대소문자·공백·한글·하이픈)", changed.sum(),
            "공백 제거·대문자화·한글명 매핑으로 7종 코드 통일", raw_pkg[changed])
    unknown = ~pkg.isin(PACKAGING_TYPES)
    log.add("sku", "포장형태 미상", unknown.sum(), "자동화 판정 불가(마스터결측)", raw_pkg[unknown])
    s["packaging_type"] = pkg.where(~unknown, "")

    # 치수
    dims = s[["length_mm", "width_mm", "height_mm"]].apply(pd.to_numeric, errors="coerce")
    miss = dims.isna().any(axis=1) | (dims <= 0).any(axis=1)
    log.add("sku", "치수 결측", miss.sum(), "치수 확인 불가 → 자동화 판정 불가(마스터결측)",
            s.loc[miss, "sku_id"])
    cm = (~miss) & (dims.max(axis=1) < policy.cm_max_dim_mm)
    log.add("sku", "치수 단위 오류(cm 입력 의심)", cm.sum(),
            f"최장변 < {policy.cm_max_dim_mm:g} mm 이면 ×10 (mm로 환산)", s.loc[cm, "sku_id"])
    dims[cm] = dims[cm] * 10
    srt = -np.sort(-dims.to_numpy(), axis=1)  # NaN은 뒤로
    s["d1"], s["d2"], s["d3"] = srt[:, 0], srt[:, 1], srt[:, 2]

    # 무게
    w = pd.to_numeric(s["weight_g"], errors="coerce")
    bad_w = w.isna() | (w <= 0)
    log.add("sku", "무게 0 또는 음수", bad_w.sum(), "무게 확인 불가 → 자동화 판정 불가(마스터결측)",
            s.loc[bad_w, "sku_id"])
    kg = (~bad_w) & (w < policy.kg_max_weight)
    log.add("sku", "무게 단위 오류(kg 입력 의심)", kg.sum(),
            f"0 < 무게 < {policy.kg_max_weight:g} 이면 ×1000 (g로 환산)", s.loc[kg, "sku_id"])
    w = w.where(~kg, w * 1000)
    s["weight_g"] = w.where(~bad_w)

    # 파손주의
    fr = s["fragile"].str.strip().str.upper()
    blank = ~fr.isin(["Y", "N"])
    log.add("sku", "파손주의 값 공란", blank.sum(),
            f"보수적으로 '{policy.fragile_blank_as}' 처리", s.loc[blank, "sku_id"])
    s["fragile"] = fr.where(~blank, policy.fragile_blank_as)

    s["master_ok"] = ~(miss | bad_w | unknown)
    s["promo_1111"] = s["promo_1111"].str.strip().str.upper().eq("Y")
    cols = ["sku_id", "category", "category_kr", "packaging_type", "d1", "d2", "d3",
            "weight_g", "fragile", "promo_1111", "master_ok", "updated_at"]
    return s[cols].reset_index(drop=True)


# --------------------------------------------------------------------------- 주문
def _parse_dt(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series.str.strip().str.replace("/", "-", regex=False), format="mixed")


def clean_orders(raw: pd.DataFrame, sku_ids: set, policy: CleanPolicy, log: DefectLog
                 ) -> tuple[pd.DataFrame, dict]:
    """주문 라인 정제. (정제 라인, 집계 정보)를 돌려준다. 취소 주문은 제외된다."""
    o = raw.copy()
    info = {"raw_lines": len(o), "raw_orders": o["order_id"].nunique()}

    dup = o.duplicated(["order_id", "line_no"])
    full_dup = o.duplicated()
    log.add("orders", "중복 라인(order_id+line_no 동일)", dup.sum(),
            f"첫 행만 유지 (그중 전 열 동일 {int(full_dup.sum())}건)", o.loc[dup, "order_id"])
    o = o[~dup]

    nonstd = ~o["order_dt"].str.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
    log.add("orders", "접수 일시 형식 혼재(YYYY/MM/DD HH:MM)", nonstd.sum(),
            "두 형식 모두 파싱해 표준 시각으로 통일(초 없는 형식은 :00)", o.loc[nonstd, "order_dt"])
    o["dt"] = _parse_dt(o["order_dt"])
    bad_dt = o["dt"].isna()
    log.add("orders", "접수 일시 파싱 불가", bad_dt.sum(), "해당 라인 제외", o.loc[bad_dt, "order_id"])
    o = o[~bad_dt]

    sku_n = o["sku_id"].str.strip().str.upper()
    fixed = sku_n != o["sku_id"]
    log.add("orders", "sku_id 표기 오류(공백·소문자)", fixed.sum(), "공백 제거·대문자화",
            o.loc[fixed, "sku_id"])
    o["sku_id"] = sku_n

    svc = o["service_type"].str.strip()
    nsvc = svc.eq("N배송")
    log.add("orders", "서비스 유형 표기 불일치(N배송 ↔ 문제지 K배송)", nsvc.sum(),
            "'K배송'으로 통일(표준 규칙에서는 서비스 유형 구분 없음)", kind="처리")
    o["service_type"] = svc.replace({"N배송": "K배송"})

    cancel_ids = set(o.loc[o["status"].str.strip() == "취소", "order_id"])
    cancelled = o["order_id"].isin(cancel_ids)
    info["cancelled_orders"] = int(o.loc[cancelled, "order_id"].nunique())
    log.add("orders", "취소 주문", info["cancelled_orders"],
            f"주문 단위 제외 ({int(cancelled.sum())}라인)", kind="처리")
    o = o[~cancelled]

    o["qty"] = pd.to_numeric(o["qty"], errors="coerce")
    zero = o["qty"].isna() | (o["qty"] <= 0)
    if policy.zero_qty == "drop_order":
        bad_orders = set(o.loc[zero, "order_id"])
        rule = "해당 주문 전체 제외"
        log.add("orders", "수량 0 이하 라인", zero.sum(), rule, o.loc[zero, "order_id"])
        o = o[~o["order_id"].isin(bad_orders)]
    else:
        n_orders_before = o["order_id"].nunique()
        log.add("orders", "수량 0 이하 라인", zero.sum(),
                "해당 라인만 제외(주문의 나머지 라인은 유지)", o.loc[zero, "order_id"])
        o = o[~zero]
        info["orders_lost_by_zero_qty"] = n_orders_before - o["order_id"].nunique()
    o["qty"] = o["qty"].astype(int)

    unreg = ~o["sku_id"].isin(sku_ids)
    log.add("orders", "SKU 마스터 미등록 상품", unreg.sum(),
            "주문은 유효 주문으로 집계하되 자동화 불가(SKU미등록)", o.loc[unreg, "sku_id"])

    o["line_no"] = pd.to_numeric(o["line_no"]).astype(int)
    o["t_s"] = (o["dt"] - _T0).dt.total_seconds().astype(int)
    o = o.sort_values(["dt", "order_id", "line_no"]).reset_index(drop=True)
    info["valid_orders"] = int(o["order_id"].nunique())
    info["valid_lines"] = len(o)
    cols = ["order_id", "line_no", "dt", "t_s", "sku_id", "qty", "service_type"]
    return o[cols], info


def expand_g35(lines: pd.DataFrame, g35_raw: pd.DataFrame, log: DefectLog) -> pd.DataFrame:
    """G35: 정제된 원 주문 라인을 복제해 추가한 주문 라인을 돌려준다(원 주문 + 복제 주문)."""
    g = g35_raw.copy()
    g["shift_sec"] = pd.to_numeric(g["shift_sec"]).astype(int)
    ok_src = g["src_order_id"].isin(set(lines["order_id"]))
    log.add("g35", "취소·제외된 원 주문의 복제 행", (~ok_src).sum(),
            "복제 주문도 원 주문과 같은 상태이므로 제외", g.loc[~ok_src, "src_order_id"], kind="처리")
    g = g[ok_src]
    rep = lines.merge(g, left_on="order_id", right_on="src_order_id")
    rep["order_id"] = rep["new_order_id"]
    rep["dt"] = rep["dt"] + pd.to_timedelta(rep["shift_sec"], unit="s")
    rep["t_s"] = rep["t_s"] + rep["shift_sec"]
    rep = rep[lines.columns]
    out = pd.concat([lines, rep], ignore_index=True)
    return out.sort_values(["dt", "order_id", "line_no"]).reset_index(drop=True)


# --------------------------------------------------------------------------- 빈·로케이션
def check_locations(loc_raw: pd.DataFrame, log: DefectLog) -> pd.DataFrame:
    L = loc_raw.copy()
    for c in ["aisle", "column", "level"]:
        L[c] = L[c].astype(int)
    for c in ["x_m", "y_m", "z_m"]:
        L[c] = L[c].astype(float)
    ex = (np.isclose(L["x_m"], 1.2 + (L["aisle"] - 1) * 2.4)
          & np.isclose(L["y_m"], 6.0 + (L["column"] - 1) * 0.7)
          & np.isclose(L["z_m"], 0.35 + (L["level"] - 1) * 0.5))
    log.add("locations", "좌표가 R3 공식과 불일치", (~ex).sum(), "R3 공식 좌표로 덮어씀",
            L.loc[~ex, "location_id"])
    L["x_m"] = 1.2 + (L["aisle"] - 1) * 2.4
    L["y_m"] = 6.0 + (L["column"] - 1) * 0.7
    L["z_m"] = 0.35 + (L["level"] - 1) * 0.5
    dup = L["location_id"].duplicated()
    log.add("locations", "로케이션 중복", dup.sum(), "첫 행 유지", L.loc[dup, "location_id"])
    return L[~dup].reset_index(drop=True)


def clean_bins(raw: pd.DataFrame, locations: pd.DataFrame, sku_ids: set,
               policy: CleanPolicy, log: DefectLog) -> pd.DataFrame:
    b = raw.copy()
    b["sku_id"] = b["sku_id"].str.strip().str.upper()
    b["qty_on_hand"] = pd.to_numeric(b["qty_on_hand"], errors="coerce")

    dupb = b["bin_id"].duplicated()
    log.add("bins", "bin_id 중복", dupb.sum(), "첫 행 유지", b.loc[dupb, "bin_id"])
    b = b[~dupb]

    nol = ~b["location_id"].isin(set(locations["location_id"]))
    log.add("bins", "존재하지 않는 로케이션", nol.sum(), "해당 빈 제외", b.loc[nol, "bin_id"])
    b = b[~nol]

    b = b.sort_values("bin_id")
    dupl = b["location_id"].duplicated(keep=policy.dup_location_keep)
    log.add("bins", "한 로케이션에 빈 2개(위치 중복)", dupl.sum(),
            "bin_id가 작은(원래) 빈만 유지, 나중 빈 제외",
            b.loc[b["location_id"].duplicated(keep=False), "location_id"])
    b = b[~dupl]

    unreg = ~b["sku_id"].isin(sku_ids)
    log.add("bins", "SKU 마스터 미등록 상품 보관", unreg.sum(), "해당 빈 제외", b.loc[unreg, "sku_id"])
    b = b[~unreg]

    empty = b["qty_on_hand"].isna() | (b["qty_on_hand"] <= 0)
    log.add("bins", "재고 0 이하 빈", empty.sum(), "R4에 따라 사용하지 않음(제외)",
            b.loc[empty, "bin_id"])
    b = b[~empty]
    b["qty_on_hand"] = b["qty_on_hand"].astype(int)

    b = b.merge(locations[["location_id", "aisle", "face", "column", "level", "x_m", "y_m", "z_m"]],
                on="location_id", how="left")
    return b.reset_index(drop=True)


# --------------------------------------------------------------------------- PoC
def clean_poc(raw: pd.DataFrame, sku: pd.DataFrame, policy: CleanPolicy, log: DefectLog
              ) -> pd.DataFrame:
    """PoC 시도 기록 정제. 행은 지우지 않고 use_rate / use_time 플래그로 표시한다."""
    p = raw.copy()
    for c in ["vision_s", "grasp_s", "transfer_s"]:
        p[c] = pd.to_numeric(p[c], errors="coerce")
    p["packaging_type"] = p["packaging_type"].str.strip().str.upper().replace(PACKAGING_ALIASES)

    # 결과 공란 복원
    blank = p["result"].str.strip() == ""
    p["result_final"] = p["result"].str.strip()
    if policy.poc_recover_blank_result:
        to_s = blank & p["transfer_s"].notna()
        to_f = blank & p["transfer_s"].isna() & (p["fail_mode"].str.strip() != "")
        p.loc[to_s, "result_final"] = "SUCCESS"
        p.loc[to_f, "result_final"] = "FAIL"
        log.add("poc", "결과(result) 공란 — 앱 동기화 오류(10/22 메모)", blank.sum(),
                f"이송시간 있으면 SUCCESS({int(to_s.sum())}), 실패유형 있으면 FAIL({int(to_f.sum())}), "
                "그 외 제외", p.loc[blank, "trial_id"])
    else:
        log.add("poc", "결과(result) 공란 — 앱 동기화 오류(10/22 메모)", blank.sum(),
                "성공률 추정에서 제외", p.loc[blank, "trial_id"])

    # 이상 구간
    excl = pd.Series(False, index=p.index)
    for d, t1, t2 in policy.poc_exclude_windows:
        w = (p["test_date"] == d) & (p["test_time"] >= t1) & (p["test_time"] < t2)
        log.add("poc", f"이상 구간 {d} {t1}~{t2} (조명 간섭, 시험 메모)", w.sum(),
                "성공률·시간 추정 모두에서 제외", p.loc[w, "trial_id"])
        excl |= w
    p["in_anomaly_window"] = excl

    # 시간 이상값
    g = p["grasp_s"]
    bad_t = g.isna() | (g < policy.poc_time_min_s) | (g > policy.poc_time_max_s)
    log.add("poc", "파지 시간 이상값(0 s 또는 수십 초)", (bad_t & ~excl).sum(),
            f"{policy.poc_time_min_s:g} s 미만·{policy.poc_time_max_s:g} s 초과는 시간 통계에서만 제외"
            "(성공 여부는 사용)", p.loc[bad_t, "trial_id"])
    bad_v = p["vision_s"].isna() | (p["vision_s"] < policy.poc_time_min_s) | (p["vision_s"] > policy.poc_time_max_s)
    log.add("poc", "비전 시간 이상값", (bad_v & ~excl).sum(), "시간 통계에서만 제외",
            p.loc[bad_v, "trial_id"])

    # 마스터 대조(정보)
    m = p.merge(sku[["sku_id", "packaging_type"]], on="sku_id", how="left", suffixes=("", "_m"))
    mis = m["packaging_type_m"].notna() & (m["packaging_type"] != m["packaging_type_m"])
    log.add("poc", "포장형태가 SKU 마스터와 불일치", mis.sum(), "PoC 기록 값을 사용",
            m.loc[mis, "sku_id"])

    p["use_rate"] = ~excl & p["result_final"].isin(["SUCCESS", "FAIL"])
    p["use_time"] = ~excl & ~bad_t & ~bad_v
    p["success"] = p["result_final"] == "SUCCESS"
    return p


def estimate_poc(p: pd.DataFrame) -> pd.DataFrame:
    """포장형태별 1회 시도 성공확률·평균 비전/파지 시간(②단계 S1 입력)."""
    r = p[p["use_rate"]].groupby("packaging_type").agg(
        trials=("success", "size"), successes=("success", "sum"), p_success=("success", "mean"))
    t = p[p["use_time"]].groupby("packaging_type").agg(
        vision_mean_s=("vision_s", "mean"), grasp_mean_s=("grasp_s", "mean"),
        transfer_mean_s=("transfer_s", "mean"), time_n=("grasp_s", "size"))
    fm = (p[p["use_rate"] & ~p["success"]].groupby(["packaging_type", "fail_mode"]).size()
          .unstack(fill_value=0).add_prefix("fail_"))
    out = r.join(t).join(fm).reindex(PACKAGING_TYPES).fillna(0)
    out["p_item_3tries"] = 1 - (1 - out["p_success"]) ** 3
    return out.reset_index()
