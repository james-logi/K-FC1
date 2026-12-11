"""설비 1대씩 추가로 병목 해소 (탐욕 탐색).

매 단계: 시뮬레이션 → 보고일의 영역별 총 대기(대기 분 × 건수)가 가장 큰 영역 → 그 영역 설비 +1 → 반복.
목표(포장 정시율·출고 정시율) 달성 또는 최대 단계에서 멈춘다.
"""
from __future__ import annotations

import copy

import pandas as pd

from .catalog import CAGE_MOVERS, TYPES, CenterCfg, ZoneCfg, capex_center, staff_cost
from .model import simulate, ts

# 조정 손잡이: 대기 로그의 영역 이름 → 설비 이름
KNOBS = {
    "inbound": "하역 AMR·지게차", "depal": "디팔레타이저", "decant": "소분 셀", "storage": "보관 로봇(AGV)",
    "chargers": "충전기", "packing": "포장 셀", "pack_desk": "포장대(작업자)", "na_line": "예외 처리 수작업대",
    "sortation": "팔레타이저", "pal_peak": "팔레타이징 피크 모듈", "cage_mover": "랩핑기", "shipping": "상차 AMR·지게차",
}


def add_unit(cfg: CenterCfg, knob: str, n: int = 1) -> CenterCfg:
    c = copy.deepcopy(cfg)
    if knob in ("inbound", "decant", "storage", "packing", "sortation", "shipping"):
        z = c.zone(knob)
        per = TYPES[knob][z.type].get("staff", 0)
        # 유인 설비는 대당 필요 인원을 주·야간 모두 함께 늘린다(설비만 늘리면 가동되지 않으므로)
        z = ZoneCfg(z.type, max(0, z.units + n), max(0.0, z.staff_day + per * n), max(0.0, z.staff_night + per * n))
        c.zones[knob] = z
        if knob == "packing" and n > 0:
            for _ in range(n):                       # 늘린 셀마다 가장 부족한 bag 크기를 하나씩
                c.station_bags = c.station_bags + _next_bag(c)
        c.station_bags = c.station_bags[: z.units]
    elif knob == "pack_desk":
        c.pack_desks = max(0, c.pack_desks + n)
        c.pack_staff_day = max(0, c.pack_staff_day + n)
        c.pack_staff_night = max(0, c.pack_staff_night + n)
    elif knob == "depal":
        c.depal_lines = max(1, c.depal_lines + n)
    elif knob == "na_line":
        c.na_stations += n
        c.na_staff_day += n
        c.na_staff_night += n
    elif knob == "cage_mover":
        c.cage_movers += n
        if CAGE_MOVERS[c.cage_mover]["staff"]:
            c.cage_movers_staff_night += n
    elif knob == "chargers":
        c.chargers = max(0, c.chargers + n)
    elif knob == "pal_peak":
        c.pal_peak = max(0, min(c.zone("sortation").units, c.pal_peak + n))
    return c


def _next_bag(c: CenterCfg) -> str:
    """주문 bag 구성비(S 49/M 31/L 19) 대비 스테이션이 가장 부족한 크기. L은 상품 수가 많아 가중."""
    need = {"S": 0.40, "M": 0.30, "L": 0.30}
    have = {b: c.station_bags.count(b) / max(len(c.station_bags), 1) for b in "SML"}
    return max("SML", key=lambda b: need[b] - have[b])


def zone_delay(res: dict, day_only: bool = True) -> pd.Series:
    """영역별 총 대기(주문·작업 × 분). 보고일 0시~익일 6시 구간."""
    hw = res["hour_wait"]
    if hw.empty:
        return pd.Series(dtype=float)
    d0 = ts(f"{res['report_day']} 00:00") / 3600
    h = hw[(hw["hour"] >= d0) & (hw["hour"] < d0 + 30)] if day_only else hw
    return (h["wait_min"] * h["jobs"]).groupby(h["zone"]).sum().sort_values(ascending=False)


def late_count(res: dict) -> int:
    """평가일 지연 = 포장 마감 초과(자동) + 예정 출차 미상차(전체) 주문 수."""
    a, n = res["auto_orders"], res["orders"] if res.get("ship_on_time_pct_na") is not None else res["auto_orders"]
    return int(round(a * (100 - (res["pack_on_time_pct"] or 0)) / 100 + n * (100 - (res["ship_on_time_pct_all"] or 0)) / 100))


def _eval(args):
    cfg_dict, knob = args
    from .catalog import CenterCfg as _C
    cfg = _C.from_dict(cfg_dict)
    if knob:
        cfg = add_unit(cfg, knob)
    _, r = simulate(cfg)
    return knob, late_count(r), r["pack_on_time_pct"], r["ship_on_time_pct_all"], r["last_bag"], capex_center(cfg)["total"]


def try_each(cfg: CenterCfg, knobs=None, workers: int = 8) -> pd.DataFrame:
    """각 설비를 1대씩 추가했을 때의 효과(병렬 실행)."""
    from concurrent.futures import ProcessPoolExecutor
    knobs = list(knobs or KNOBS)
    jobs = [(cfg.to_dict(), None)] + [(cfg.to_dict(), k) for k in knobs]
    with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as ex:
        out = list(ex.map(_eval, jobs))
    base = out[0]
    rows = []
    for knob, late, pk, sh, last, cx in out[1:]:
        rows.append({"knob": knob, "설비 +1": KNOBS[knob], "지연 주문": late, "지연 감소": base[1] - late,
                     "포장 정시율": pk, "출고 정시율": sh, "최종 bag": last, "CAPEX 증가": round(cx - base[5], 2)})
    df = pd.DataFrame(rows).sort_values(["지연 감소", "CAPEX 증가"], ascending=[False, True])
    df.attrs["base_late"] = base[1]
    return df


def auto_fix_trial(cfg: CenterCfg, target: float = 99.5, max_steps: int = 15, progress=None,
                   exclude: tuple = ()) -> pd.DataFrame:
    """매 단계 모든 후보(+1)를 시험해 지연을 가장 많이 줄이는 설비를 채택."""
    rows = []
    cur = copy.deepcopy(cfg)
    knobs = [k for k in KNOBS if k not in exclude]
    for step in range(max_steps + 1):
        _, r = simulate(cur)
        cx = capex_center(cur)
        ok = (r["pack_on_time_pct"] or 0) >= target and (r["ship_on_time_pct_all"] or 0) >= target
        row = {"단계": step, "추가 설비": rows[-1]["다음 추가"] if rows else "(시작)",
               "포장 정시율": r["pack_on_time_pct"], "출고 정시율": r["ship_on_time_pct_all"],
               "지연 주문": late_count(r), "최종 bag": r["last_bag"], "CAPEX": cx["total"], "R11 CAPEX": cx["r11_scope"],
               "인건비": staff_cost(cur), "다음 추가": "-", "_knob": None, "_cfg": cur}
        if not ok:
            tr = try_each(cur, knobs)
            best = tr.iloc[0]
            if best["지연 감소"] > 0:
                row["다음 추가"], row["_knob"] = best["설비 +1"], best["knob"]
        rows.append(row)
        if progress:
            progress(step, row)
        if ok or row["_knob"] is None:
            break
        cur = add_unit(cur, row["_knob"])
    return pd.DataFrame(rows)


def auto_fix(cfg: CenterCfg, target: float = 99.5, max_steps: int = 25, progress=None,
             exclude: tuple = ()) -> pd.DataFrame:
    rows = []
    cur = copy.deepcopy(cfg)
    for step in range(max_steps + 1):
        sim, r = simulate(cur)
        dl = zone_delay(r)
        dl = dl[[z for z in dl.index if z not in exclude]]
        cx = capex_center(cur)
        ok = (r["pack_on_time_pct"] or 0) >= target and (r["ship_on_time_pct_all"] or 0) >= target
        top = dl.index[0] if len(dl) and dl.iloc[0] > 0 else None
        rows.append({"단계": step, "추가 설비": rows[-1]["다음 추가"] if rows else "(시작)",
                     "포장 정시율": r["pack_on_time_pct"], "출고 정시율": r["ship_on_time_pct_all"],
                     "최종 bag": r["last_bag"], "최대 대기 영역": top or "-",
                     "총 대기(만 주문·분)": round(float(dl.iloc[0]) / 1e4, 1) if top else 0,
                     "CAPEX": cx["total"], "R11 CAPEX": cx["r11_scope"], "인건비": staff_cost(cur),
                     "다음 추가": KNOBS.get(top, "-") if (top and not ok) else "-", "_knob": top, "_cfg": cur})
        if progress:
            progress(step, rows[-1])
        if ok or not top:
            break
        cur = add_unit(cur, top)
    return pd.DataFrame(rows)


# =========================================================================== 목표 가동률(기본 80%) 기준 설비 산정
# 가동률 100%는 대기열이 무한히 길어지는 지점이므로, 평가일 시간대별 평균 가동률의 최댓값이 목표 이하가 되도록 늘린다.
UTIL_KNOB = {"inbound": "inbound", "depal": "depal", "decant": "decant", "storage": "storage", "chargers": "chargers",
             "packing": "packing", "pack_desk": "pack_desk", "na": "na_line", "sortation": "sortation", "chute": "sortation",
             "mover": "cage_mover", "shipping": "shipping"}
UTIL_NAME = {"inbound": "하역 AMR", "depal": "디팔레타이저", "decant": "소분 셀", "storage": "보관 로봇(AGV)", "chargers": "충전기",
             "packing": "포장 셀(로봇팔)", "pack_desk": "포장대(작업자)", "na": "예외 처리 수작업대", "sortation": "팔레타이저", "chute": "분류 슈트",
             "mover": "랩핑기", "shipping": "상차 AMR"}


def knob_units(cfg: CenterCfg, kb: str) -> int:
    v = {"chargers": cfg.chargers, "na_line": cfg.na_stations, "cage_mover": cfg.cage_movers,
         "pack_desk": cfg.pack_desks, "depal": cfg.depal_lines, "pal_peak": cfg.pal_peak}.get(kb)
    return cfg.zone(kb).units if v is None else v


def hourly_util(res: dict) -> pd.DataFrame:
    """평가일 0시~익일 6시, 시간대별 평균 가동률(%) — 행: 시(hour), 열: 자원."""
    s = res["snaps"]
    d0 = ts(f"{res['report_day']} 00:00")
    s = s[(s["t"] >= d0) & (s["t"] < d0 + 30 * 3600)]
    u = s.filter(like="u_").groupby((s["t"] // 3600).astype(int)).mean()
    u.columns = [c[2:] for c in u.columns]
    cols = [c for c in UTIL_KNOB if c in u.columns]
    if res.get("flow") == "bag":                 # 폴리백 무인 셀: 작업자 포장대 없음
        cols = [c for c in cols if c != "pack_desk"]
    return u[cols]


def peak_util(res: dict) -> dict:
    return hourly_util(res).max().round(1).to_dict()


def size_to_util(cfg: CenterCfg, target: float = 80.0, max_iter: int = 10, progress=None) -> tuple[CenterCfg, pd.DataFrame]:
    """시간대별 최대 가동률이 target(%) 이하가 될 때까지, 넘는 자원마다 필요한 만큼(비례) 설비를 늘린다."""
    import math
    cur, rows = copy.deepcopy(cfg), []
    for it in range(max_iter + 1):
        _, r = simulate(cur)
        pu = peak_util(r)
        over = {k: v for k, v in pu.items() if v > target + 0.05}
        add = {}
        for k, v in over.items():
            kb = UTIL_KNOB[k]
            if kb == "sortation" and cur.pal_peak < cur.zone("sortation").units and "box_s" in TYPES["sortation"][cur.zone("sortation").type]:
                kb = "pal_peak"                                  # 팔레타이징은 피크 모듈을 먼저 채운다
            n0 = max(1, knob_units(cur, UTIL_KNOB[k]))
            n = max(1, min(math.ceil(n0 * v / target) - n0, math.ceil(n0 * 0.5)))
            add[kb] = add.get(kb, 0) + n
        cx = capex_center(cur)
        row = {"단계": it, "포장 정시율": r["pack_on_time_pct"], "출고 정시율": r["ship_on_time_pct_all"],
               "CAPEX": cx["total"], "인건비": staff_cost(cur),
               **{f"{UTIL_NAME[k]} %": v for k, v in pu.items()},
               "추가": ", ".join(f"{KNOBS.get(k, k)} +{n}" for k, n in add.items()) or "-", "_cfg": copy.deepcopy(cur)}
        rows.append(row)
        if progress:
            progress(it, row)
        if not add:
            break
        for kb, n in add.items():
            cur = add_unit(cur, kb, n)
    return cur, pd.DataFrame(rows)
