"""F4 레이아웃 애니메이션 프레임 생성.

실행 로그(tasks / charge_log / robot_fault_log / arm_log parquet)에서 지정 구간의 로봇 위치·상태와
스테이션 로봇팔 상태를 일정 간격(dt)으로 샘플링한다. 이동 경로는 '통로 → 전면 주행로(y=3 m) → 통로'의
ㄱ자 경로를 구간 시간에 비례해 보간한다(R3 이동시간은 엔진이 이미 반영, 여기서는 위치 표시용).
"""
from __future__ import annotations

import bisect
import json
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "K-AFC_데이터패키지"
T0 = pd.Timestamp("2026-11-09 00:00:00")
LANE_Y = 3.0          # 전면 주행로(표시용)
QUEUE_Y = 2.2         # 스테이션 대기열 시작
PORT_Y = 0.9          # 도킹 포트
CHARGER_Y = -2.5      # 충전기(표시용으로 스테이션 앞쪽에 그림)

# 로봇 상태 코드(프런트엔드 범례와 동일)
TO_BIN, CARRY, QUEUE, DOCK, RETURN, TO_CHG, CHARGE, FAULT, IDLE = range(9)
STATE_NAMES = ["빈으로 이동", "스테이션으로 운반", "스테이션 대기", "도킹(피킹 중)", "빈 반납",
               "충전기로 이동", "충전", "고장", "유휴"]


def station_x(slot: str) -> float:
    return 1.2 + (int(slot[1:]) - 1) * 2.4


def charger_x(slot: str) -> float:
    return 0.8 + (int(slot[1:]) - 1) * 1.6


@lru_cache(maxsize=1)
def bin_xy() -> pd.DataFrame:
    b = pd.read_csv(DATA / "bins_inventory.csv", dtype=str, encoding="utf-8-sig",
                    usecols=["bin_id", "location_id"])
    loc = pd.read_csv(DATA / "locations.csv", encoding="utf-8-sig", usecols=["location_id", "x_m", "y_m"])
    b["location_id"] = b["location_id"].str.strip()
    return b.merge(loc, on="location_id", how="left").set_index("bin_id")[["x_m", "y_m"]]


def has_log(run_dir: Path) -> bool:
    return all((run_dir / f"{n}.parquet").exists() for n in ("tasks", "arm_log", "charge_log"))


@lru_cache(maxsize=4)
def _load(run_dir: str):
    rd = Path(run_dir)
    tasks = pd.read_parquet(rd / "tasks.parquet")
    xy = bin_xy()
    tasks = tasks.join(xy, on="bin_id")
    tasks["x_m"] = tasks["x_m"].fillna(24.0)
    tasks["y_m"] = tasks["y_m"].fillna(50.0)
    tasks["sx"] = tasks["station"].map(station_x)
    tasks = tasks.sort_values(["robot", "t_assign"]).reset_index(drop=True)
    # 직전 작업의 반납 위치 = 이번 작업의 출발 위치
    tasks["px"] = tasks.groupby("robot")["x_m"].shift().fillna(tasks["sx"])
    tasks["py"] = tasks.groupby("robot")["y_m"].shift().fillna(LANE_Y)
    ch = pd.read_parquet(rd / "charge_log.parquet")
    ch["cx"] = ch["charger"].map(charger_x)
    fl = pd.read_parquet(rd / "robot_fault_log.parquet") if (rd / "robot_fault_log.parquet").exists() \
        else pd.DataFrame(columns=["robot", "recovery", "t_start", "t_end"])
    arm = pd.read_parquet(rd / "arm_log.parquet").sort_values("t")
    cfg = json.loads((rd / "config.json").read_text(encoding="utf-8"))
    return tasks, ch, fl, arm, cfg


def _path_point(x0, y0, x1, y1, f):
    """ㄱ자 경로(통로→주행로→통로)에서 진행률 f 위치."""
    if abs(x0 - x1) < 1e-6:
        return x0, y0 + (y1 - y0) * f
    a, b, c = abs(y0 - LANE_Y), abs(x1 - x0), abs(y1 - LANE_Y)
    tot = a + b + c
    d = f * tot
    if d <= a:
        return x0, y0 + (LANE_Y - y0) * (d / a if a else 1)
    d -= a
    if d <= b:
        return x0 + (x1 - x0) * (d / b if b else 1), LANE_Y
    d -= b
    return x1, LANE_Y + (y1 - LANE_Y) * (d / c if c else 1)


def build_frames(run_dir: Path, t_start: float, duration: float = 600.0, dt: float = 2.0) -> dict:
    tasks, ch, fl, arm, cfg = _load(str(run_dir))
    t_end = t_start + duration
    n_rb = int(cfg["n_robots"]) + int(cfg.get("rented_robots", 0))
    times = np.arange(t_start, t_end + 1e-9, dt)

    # ---- 로봇별 구간(segment) 목록: (시작, 끝, 상태, x0, y0, x1, y1)
    lo = t_start - 7200
    tw = tasks[(tasks["t_end"] > lo) & (tasks["t_assign"] < t_end)]
    segs: dict[int, list] = {r: [] for r in range(n_rb)}
    for r in tw.itertuples(index=False):
        s = segs.setdefault(int(r.robot), [])
        s.append((r.t_assign, r.t_at_bin, TO_BIN, r.px, r.py, r.x_m, r.y_m))
        s.append((r.t_at_bin, r.t_at_station, CARRY, r.x_m, r.y_m, r.sx, QUEUE_Y))
        s.append((r.t_at_station, r.t_dock, QUEUE, r.sx, QUEUE_Y, r.sx, QUEUE_Y))
        s.append((r.t_dock, r.t_undock, DOCK, r.sx, PORT_Y, r.sx, PORT_Y))
        s.append((r.t_undock, r.t_end, RETURN, r.sx, PORT_Y, r.x_m, r.y_m))
    cw = ch[(ch["t_arrive"] > lo) & (ch["t_leave"] < t_end)]
    for r in cw.itertuples(index=False):
        segs.setdefault(int(r.robot), []).append((r.t_leave, r.t_arrive, TO_CHG, None, None, r.cx, CHARGER_Y))
    for rb, s in segs.items():
        s.sort(key=lambda z: z[0])
        # 충전 이동의 출발점 = 직전 구간의 끝 / 충전 도착 후 다음 작업까지 = 충전
        fixed, last = [], (station_x("P01"), LANE_Y)
        for i, z in enumerate(s):
            if z[2] == TO_CHG:
                z = (z[0], z[1], TO_CHG, last[0], last[1], z[5], z[6])
                nxt = s[i + 1][0] if i + 1 < len(s) else t_end + 1
                fixed.append(z)
                if nxt > z[1]:
                    fixed.append((z[1], nxt, CHARGE, z[5], z[6], z[5], z[6]))
            else:
                fixed.append(z)
            last = (z[5], z[6])
        segs[rb] = fixed
    faults: dict[int, list] = {}
    for r in fl[(fl["t_end"].fillna(np.inf) > t_start) & (fl["t_start"] < t_end)].itertuples(index=False):
        faults.setdefault(int(r.robot), []).append((r.t_start, r.t_end if r.t_end == r.t_end else np.inf))

    rframes = np.zeros((len(times), n_rb, 3), dtype=np.float32)
    for rb in range(n_rb):
        s = segs.get(rb, [])
        starts = [z[0] for z in s]
        home = (1.2 + (rb % 20) * 2.4, 6.0 + (rb // 20) * 0.7)   # 로그 이전 위치(표시용)
        for k, t in enumerate(times):
            i = bisect.bisect_right(starts, t) - 1
            if i >= 0 and t < s[i][1]:
                t0, t1, st, x0, y0, x1, y1 = s[i]
                f = 0.0 if t1 <= t0 else (t - t0) / (t1 - t0)
                x, y = _path_point(x0, y0, x1, y1, f)
            elif i >= 0:
                x, y, st = s[i][5], s[i][6], IDLE
            else:
                (x, y), st = home, IDLE
            if any(a <= t < b for a, b in faults.get(rb, [])):
                st = FAULT
            rframes[k, rb] = (x, y, st)

    # 같은 스테이션 대기 로봇은 줄 세우기
    for k in range(len(times)):
        q = np.where(rframes[k, :, 2] == QUEUE)[0]
        if len(q):
            xs = rframes[k, q, 0]
            for sx in np.unique(xs):
                idx = q[xs == sx]
                rframes[k, idx, 1] = QUEUE_Y + np.arange(len(idx)) * 0.55

    # ---- 스테이션 로봇팔 상태(0 가동, 1 공급대기, 2 bag대기, 3 정지)
    slots = sorted(cfg["stations"], key=lambda s: int(s[1:]))
    arm_states = np.ones((len(times), len(slots)), dtype=np.int8)
    for j, sl in enumerate(slots):
        a = arm[arm["station"] == sl]
        ts, ss = a["t"].to_numpy(), a["state"].to_numpy()
        idx = np.searchsorted(ts, times, side="right") - 1
        arm_states[:, j] = np.where(idx >= 0, ss[np.clip(idx, 0, None)], 1)
    queue_n = np.zeros((len(times), len(slots)), dtype=np.int16)
    for j, sl in enumerate(slots):
        queue_n[:, j] = ((rframes[:, :, 2] == QUEUE) & (np.abs(rframes[:, :, 0] - station_x(sl)) < 0.01)).sum(1)

    return {
        "t0": float(t_start), "dt": float(dt),
        "clock0": (T0 + pd.Timedelta(seconds=float(t_start))).strftime("%Y-%m-%d %H:%M:%S"),
        "layout": {
            "stations": [{"slot": s, "x": station_x(s), "bag": cfg["stations"][s]} for s in slots],
            "chargers": [{"slot": c, "x": charger_x(c)} for c in cfg["chargers"]],
            "aisles": [1.2 + i * 2.4 for i in range(20)], "rack_y": [6.0, 92.8],
            "charger_y": CHARGER_Y, "lane_y": LANE_Y,
        },
        "states": STATE_NAMES,
        "robots": np.round(rframes, 1).reshape(len(times), -1).tolist(),
        "arm": arm_states.tolist(), "queue": queue_n.tolist(),
    }


HTML = r"""
<div id="wrap" style="font-family:system-ui,'Malgun Gothic',sans-serif;color:#222">
 <div style="display:flex;gap:8px;align-items:center;margin-bottom:6px;flex-wrap:wrap">
  <button id="play">▶ 재생</button>
  <label>배속 <select id="spd"><option>1</option><option>5</option><option selected>20</option><option>60</option><option>120</option></select>×</label>
  <input id="sl" type="range" min="0" value="0" style="flex:1;min-width:200px">
  <b id="clk" style="font-variant-numeric:tabular-nums"></b>
 </div>
 <canvas id="cv" width="1040" height="560" style="border:1px solid #ccc;background:#fafafa;width:100%"></canvas>
 <div id="lg" style="font-size:12px;margin-top:4px;display:flex;gap:12px;flex-wrap:wrap"></div>
</div>
<script>
const D = __DATA__;
const RC = ["#4e79a7","#f28e2b","#edc948","#59a14f","#76b7b2","#b07aa1","#9c755f","#e15759","#bab0ac"];
const AC = ["#59a14f","#edc948","#f28e2b","#e15759"], AN = ["가동","공급대기","bag대기","정지"];
const BC = {S:"#a0cbe8", M:"#ffbe7d", L:"#d4a6c8"};
const cv = document.getElementById("cv"), g = cv.getContext("2d");
const n = D.robots.length, sl = document.getElementById("sl"); sl.max = n - 1;
const M = 24, sc = (cv.width - 2*M) / 100;             // y(0~96m) → 가로, x(0~48m) → 세로
const X = y => M + (y + 4) * sc, Y = x => M + x * sc;
let k = 0, playing = false, last = null;
function clock(i){ const t = new Date(D.clock0.replace(" ","T")); t.setSeconds(t.getSeconds() + i*D.dt);
  const p = v => String(v).padStart(2,"0"); return `${p(t.getMonth()+1)}/${p(t.getDate())} ${p(t.getHours())}:${p(t.getMinutes())}:${p(t.getSeconds())}`; }
function draw(){
  g.clearRect(0,0,cv.width,cv.height); const L = D.layout;
  g.fillStyle = "#e8e8e8"; for (const a of L.aisles) g.fillRect(X(L.rack_y[0]), Y(a)-0.45*sc, (L.rack_y[1]-L.rack_y[0])*sc, 0.9*sc);
  g.strokeStyle = "#ccc"; g.setLineDash([4,4]); g.beginPath(); g.moveTo(X(L.lane_y), Y(0)); g.lineTo(X(L.lane_y), Y(48)); g.stroke(); g.setLineDash([]);
  g.font = "10px sans-serif";
  for (const c of L.chargers){ g.fillStyle="#666"; g.fillRect(X(L.charger_y)-4, Y(c.x)-3, 8, 6); }
  L.stations.forEach((s, j) => {
    const st = D.arm[k][j]; g.fillStyle = BC[s.bag]; g.fillRect(X(-1)-2, Y(s.x)-0.9*sc, 1.8*sc+4, 1.8*sc);
    g.strokeStyle = AC[st]; g.lineWidth = 3; g.strokeRect(X(-1)-2, Y(s.x)-0.9*sc, 1.8*sc+4, 1.8*sc); g.lineWidth = 1;
    g.fillStyle = "#222"; g.fillText(`${s.slot} ${s.bag} q${D.queue[k][j]}`, X(-1)-2, Y(s.x)-0.9*sc-2);
  });
  const r = D.robots[k];
  for (let i = 0; i < r.length; i += 3){ g.fillStyle = RC[r[i+2]]; g.beginPath(); g.arc(X(r[i+1]), Y(r[i]), 3, 0, 7); g.fill(); }
  document.getElementById("clk").textContent = clock(k); sl.value = k;
}
function legend(){
  const cnt = Array(9).fill(0); const r = D.robots[k]; for (let i = 2; i < r.length; i += 3) cnt[r[i]]++;
  document.getElementById("lg").innerHTML = D.states.map((s,i)=>`<span><i style="display:inline-block;width:10px;height:10px;border-radius:5px;background:${RC[i]}"></i> ${s} ${cnt[i]}</span>`).join("")
   + " | 로봇팔: " + AN.map((s,i)=>`<span style="border:2px solid ${AC[i]};padding:0 3px">${s}</span>`).join(" ");
}
function tick(ts){ if (!playing) return; if (last !== null){ const adv = (ts-last)/1000 * (+document.getElementById("spd").value) / D.dt;
  acc += adv; const s = Math.floor(acc); if (s > 0){ acc -= s; k = Math.min(n-1, k+s); draw(); legend(); if (k === n-1) playing = false; } }
  last = ts; requestAnimationFrame(tick); }
let acc = 0;
document.getElementById("play").onclick = () => { playing = !playing; last = null; document.getElementById("play").textContent = playing ? "⏸ 정지" : "▶ 재생"; if (playing) requestAnimationFrame(tick); };
sl.oninput = () => { k = +sl.value; draw(); legend(); };
draw(); legend();
</script>
"""


def to_html(frames: dict) -> str:
    return HTML.replace("__DATA__", json.dumps(frames, ensure_ascii=False, separators=(",", ":")))
