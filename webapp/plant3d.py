"""정밀 3D 시뮬레이션 + 3D 스카다 화면 생성.

빠른 모델(kafc.fc.model)을 '궤적 기록 구간'과 함께 실행하고, 기록된 개체별 이벤트
(로봇 구간·로봇팔 피킹·bag·케이지·팔레트·설비 슬롯 작업)를 static/plant3d.js가 연속 재생한다.
"""
from __future__ import annotations

import json
from pathlib import Path

from kafc.fc.catalog import TYPES, ZONE_NAMES, ZONE_UNIT, CenterCfg
from kafc.fc.model import THR_KEYS, CenterSim

# 스카다 영역 → 처리량 공정 키
THR_ZONE = {"inbound": "inbound", "decant": "decant", "storage": "storage", "packing": "picking", "pack_desk": "pack_desk",
            "na_line": "na_line", "sortation": "sortation", "shipping": "shipping"}


def equip_text(cfg: CenterCfg) -> dict:
    u = lambda k: cfg.zone(k).units
    pk = f" + 피크 {cfg.pal_peak}({cfg.pal_peak_hours[0]}–{cfg.pal_peak_hours[1]}시)" if cfg.pal_peak else ""
    return {"inbound": f"AMR {u('inbound')} · 도크 {cfg.in_docks}", "decant": f"디팔 {cfg.depal_lines} · 소분 셀 {u('decant')}",
            "storage": f"로봇 {u('storage')} · 충전기 {cfg.chargers}",
            "packing": (f"포장 셀 {u('packing')} (S{cfg.station_bags[:u('packing')].count('S')}/M{cfg.station_bags[:u('packing')].count('M')}/"
                        f"L{cfg.station_bags[:u('packing')].count('L')}) · WIP {cfg.wip}") if TYPES["packing"][cfg.zone("packing").type].get("bag")
                       else f"피킹 셀 {u('packing')}",
            "pack_desk": f"포장대 {cfg.pack_desks}", "na_line": f"수작업대 {cfg.na_stations if cfg.na_line else 0}",
            "sortation": (f"소터 → 권역 토트 {cfg.routes} · 토트 팔레타이저 {u('sortation')} · 랩핑 {cfg.cage_movers}"
                          if "tote_s" in TYPES["sortation"][cfg.zone("sortation").type] else f"팔레타이저 {u('sortation')}{pk} · 랩핑 {cfg.cage_movers}"), "shipping": f"AMR {u('shipping')} · 도크 {cfg.out_docks}"}

JS = Path(__file__).parent / "static" / "plant3d.js"
KEYS = ["inbound", "decant", "storage", "packing", "pack_desk", "na_line", "sortation", "shipping"]
LABELS = {**ZONE_NAMES, "packing": "④ 피킹 (블루→레드 토트)", "pack_desk": "④' 포장대 (검수·박스)",
          "na_line": "④'' 수작업 포장", "sortation": "⑤ 출고 처리·팔레타이징"}
UNIT = {**ZONE_UNIT, "na_line": "주문", "pack_desk": "토트"}
BAG_KEYS = [k for k in KEYS if k != "pack_desk"]
BAG_LABELS = {**LABELS, "packing": "④ 포장 (피스피킹 + 오토배거)", "na_line": "④'' 예외 처리 (자동화 불가 · 수작업)",
              "sortation": "⑤ 출고 처리 (소터 · 권역 토트 · 팔레타이징)"}


def payload(sim: CenterSim, cfg: CenterCfg, focus: str = "all", start: float | None = None, warm: float = 0) -> dict:
    z = {}
    for k in ["inbound", "decant", "storage", "packing", "sortation", "shipping"]:
        zc = cfg.zone(k)
        z[k] = {"type": zc.type, "units": zc.units, "staff_per": TYPES[k][zc.type].get("staff", 0),
                "staff_day": zc.staff_day, "staff_night": zc.staff_night}
    sim0, w1 = sim.tw
    w0 = sim0 + warm
    snaps = []
    for s in sim.snap:
        if w0 - 4 * 3600 <= s["t"] <= w1 + 3600:
            b = s["busy"]
            snaps.append({"t": s["t"], "q": s["q"],
                          "u": {"inbound": b["inbound"], "decant": b["decant"], "storage": b["storage"],
                                "packing": b["packing"], "pack_desk": b["pack_desk"], "na_line": b["na"],
                                "sortation": b["sortation"], "shipping": b["shipping"]}, "red": s.get("red_free", 0)})
    return {
        "flow": sim.flow, "window": [w0, w1], "sim0": sim0, "start": start or w0, "focus": focus,
        "pack_desks": cfg.pack_desks, "pack_staff_day": cfg.pack_staff_day, "pack_staff_night": cfg.pack_staff_night,
        "depal_lines": cfg.depal_lines, "in_docks": cfg.in_docks, "out_docks": cfg.out_docks, "red_totes": cfg.red_totes,
        "units_per_bin": cfg.units_per_bin, "units_per_case": cfg.units_per_case, "wrappers": cfg.cage_movers,
        "tote_transit_s": cfg.tote_transit_s, "box_conveyor_s": cfg.box_conveyor_s,
        "tr": sim.tr, "tr_init": sim.tr_init,
        "stations": [{"bag": "SML"[s.bag]} for s in sim.st], "n_rb": sim.n_rb, "n_pal": len(sim.pals),
        "pal_peak": cfg.pal_peak if sim.pals else 0, "pal_peak_hours": list(cfg.pal_peak_hours),
        "chargers": cfg.chargers if TYPES["storage"][cfg.zone("storage").type].get("battery") else 0,
        "routes": cfg.routes, "cage_capacity": cfg.cage_capacity, "tote_flow": bool(getattr(sim, "totepal", False)),
        "tote_capacity": cfg.tote_capacity, "totes_per_pallet": cfg.totes_per_pallet, "cases_per_pallet": cfg.cases_per_pallet,
        "zones": z, "na_stations": cfg.na_stations if cfg.na_line else 0,
        "na_staff_day": cfg.na_staff_day, "na_staff_night": cfg.na_staff_night,
        "departures": [d for d in sim.departures if w0 - 86400 < d < w1 + 86400], "dock_open_min": cfg.dock_open_min,
        "labels": BAG_LABELS if sim.flow == "bag" else LABELS, "keys": BAG_KEYS if sim.flow == "bag" else KEYS, "unit": UNIT, "snaps": snaps, "equip": equip_text(cfg),
        "thr_unit": {z: THR_KEYS[k][1] for z, k in THR_ZONE.items()},
        "thr": {z: {str(m): n for (k, m), n in sim.thr.items() if k == pk and w0 - 7200 <= m * 60 <= w1 + 600}
                for z, pk in THR_ZONE.items()},
    }


CSS = """
*{box-sizing:border-box} body{margin:0;font-family:'Pretendard','Malgun Gothic',system-ui,sans-serif;background:#0f172a;color:#e2e8f0}
#wrap{position:relative;width:100%;height:100vh;min-height:640px}
#tourcap{position:absolute;left:50%;top:14px;transform:translateX(-50%);width:min(620px,80%);display:none;z-index:8;
 background:rgba(15,23,42,.86);border:1px solid #38bdf8;border-radius:12px;padding:10px 16px 8px;box-shadow:0 6px 24px rgba(0,0,0,.35)}
#tourcap .tn{font-size:11px;color:#38bdf8;letter-spacing:.08em}
#tourcap .tt{font-size:19px;font-weight:700;color:#f8fafc;margin:2px 0 3px}
#tourcap .tb{font-size:13px;color:#cbd5e1;line-height:1.45}
#tourcap .tp{height:3px;background:#1e293b;border-radius:2px;margin-top:8px;overflow:hidden}
#tourcap .tp i{display:block;height:100%;width:0;background:#38bdf8}
#bar button#tour.on{background:#dc2626}
#wrap.noscada #scada{display:none} #wrap.noscada #bar{right:10px}
#view{position:absolute;inset:0}
.labels{position:absolute;inset:0}
#bar{position:absolute;left:10px;right:300px;bottom:10px;display:flex;gap:8px;align-items:center;background:rgba(15,23,42,.82);
 padding:6px 10px;border-radius:10px;font-size:12px;z-index:5;backdrop-filter:blur(4px)}
#bar button{background:#2563eb;color:#fff;border:0;border-radius:6px;padding:4px 10px;font-size:14px;cursor:pointer}
#bar select{background:#1e293b;color:#e2e8f0;border:1px solid #334155;border-radius:6px;padding:2px 4px}
#bar input[type=range]{flex:1;accent-color:#38bdf8}
#clk{font-variant-numeric:tabular-nums;font-weight:700;color:#7dd3fc;min-width:110px}
#scada{position:absolute;top:10px;right:10px;bottom:10px;width:280px;overflow:auto;background:rgba(15,23,42,.86);border-radius:10px;
 padding:8px;font-size:12px;z-index:5;backdrop-filter:blur(4px)}
#scada .clock{font-size:18px;font-weight:700;color:#7dd3fc;margin-bottom:6px;font-variant-numeric:tabular-nums}
.card{background:#1e293b;border:1px solid #334155;border-radius:8px;padding:6px 8px;margin-bottom:6px}
.ct{display:flex;align-items:center;gap:6px;font-weight:600} .ct b{margin-left:auto;color:#f8fafc}
.lp{display:inline-block;width:10px;height:10px;border-radius:50%} .lp.l0,.bar .l0{background:#22c55e} .lp.l1,.bar .l1{background:#f59e0b} .lp.l2,.bar .l2{background:#ef4444}
.bar{height:5px;background:#334155;border-radius:3px;overflow:hidden;margin:4px 0} .bar i{display:block;height:100%}
.sub{color:#94a3b8;font-size:11px} .chip{display:inline-block;border:1px solid;border-radius:10px;padding:0 6px;margin:2px 2px 0 0;font-size:11px}
table{width:100%;border-collapse:collapse;font-size:11px} td{padding:1px 2px;border-bottom:1px solid #334155}
td.ok{color:#22c55e} td.warn{color:#f59e0b}
.al{font-size:11px;padding:2px 0;border-bottom:1px dashed #334155} .al.l2{color:#fca5a5} .al.l1{color:#fcd34d} .al.l0{color:#86efac}
.tag{font-size:10px;background:rgba(15,23,42,.78);color:#e2e8f0;padding:1px 5px;border-radius:4px;white-space:nowrap;border:1px solid #475569}
.tag.zone{font-size:12px;font-weight:700;background:rgba(37,99,235,.85);border-color:#60a5fa}
.tag.mini{font-size:9px;padding:0 3px} .tag.warn{border-color:#f59e0b;color:#fde68a} .tag.bad{border-color:#ef4444;color:#fecaca;background:rgba(127,29,29,.85)}
#info{position:absolute;left:10px;top:10px;max-width:300px;background:rgba(15,23,42,.9);border:1px solid #38bdf8;border-radius:8px;padding:8px 10px;
 font-size:12px;display:none;z-index:6}
#loading{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;font-size:16px;color:#94a3b8;z-index:9;background:#0f172a}
#legend{position:absolute;left:10px;bottom:52px;font-size:11px;background:rgba(15,23,42,.75);padding:4px 8px;border-radius:8px;z-index:5}
#legend i{display:inline-block;width:9px;height:9px;border-radius:2px;margin:0 3px 0 8px;vertical-align:-1px}
"""

BODY = """
<div id="wrap">
 <div id="view"></div>
 <div id="loading">3D 장면 구성 중… (랙 11만 칸 · 셀 · 컨베이어 · 차량 모델 생성)</div>
 <div id="info"></div>
 <div id="legend">AGV LED
  <i style="background:#3b82f6"></i>반출 <i style="background:#f59e0b"></i>셀 대기 <i style="background:#22c55e"></i>도킹
  <i style="background:#06b6d4"></i>반납 <i style="background:#a855f7"></i>소분셀 이동 <i style="background:#d946ef"></i>토트 채움
  <i style="background:#8b5cf6"></i>적치 <i style="background:#94a3b8"></i>충전
  &nbsp;|&nbsp; <i style="background:#1f5fbf"></i>블루 토트(재고) <i style="background:#d62c2c"></i>레드 토트(주문) <i style="background:#c9a06b"></i>박스·케이스 <i style="background:#f28c28"></i>팔레트 AMR
 </div>
 <div id="bar">
  <button id="play">⏸</button>
  <select id="spd"><option value="1">1×</option><option value="2">2×</option><option value="5" selected>5×</option><option value="10">10×</option><option value="30">30×</option><option value="60">60×</option></select>
  <input id="sl" type="range">
  <span id="clk"></span>
  <select id="cam"></select>
  <label><input id="lbl" type="checkbox" checked>라벨</label>
  <label><input id="wall" type="checkbox" checked>벽</label>
  <label><input id="bins" type="checkbox" checked>빈</label>
  <button id="sctg" title="스카다 패널 열기/닫기">스카다</button>
  <button id="tour" title="공정 순서대로 자동 카메라 투어 (화면 클릭·Esc로 종료)">투어</button>
 </div>
 <div id="tourcap"><div class="tn"></div><div class="tt"></div><div class="tb"></div><div class="tp"><i></i></div></div>
 <div id="scada"></div>
</div>
"""


def to_html(data: dict) -> str:
    js = JS.read_text(encoding="utf-8")
    body = BODY
    if data.get("flow") == "bag":
        body = body.replace('<i style="background:#d62c2c"></i>레드 토트(주문) <i style="background:#c9a06b"></i>박스·케이스',
                            '<i style="background:#e3e8ee"></i>폴리백(주문) <i style="background:#2f8f83"></i>출고 토트(권역) <i style="background:#c9a06b"></i>입고 케이스')
    return (f"<style>{CSS}</style>{body}"
            '<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js",'
            '"three/addons/":"https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"}}</script>'
            f"<script>window.PLANT={json.dumps(data, ensure_ascii=False, separators=(',', ':'))};</script>"
            f'<script type="module">{js}</script>')
