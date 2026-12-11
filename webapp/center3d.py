"""센터 3D 뷰(Three.js) + 2D 스카다 패널 — 빠른 모델 스냅샷(1분 간격) 재생.

로봇·케이지 위치는 상태별 대수와 스테이션별 대기 수로 배치한 표시용 위치다(개별 궤적 아님).
Three.js는 jsDelivr CDN에서 불러온다(인터넷 연결 필요).
"""
from __future__ import annotations

import json

from kafc.fc.catalog import TYPES, ZONE_NAMES, CenterCfg
from kafc.fc.model import T0, CenterSim

ZKEYS = ["inbound", "decant", "storage", "packing", "na_line", "sortation", "shipping"]
ZLABEL = {**ZONE_NAMES, "na_line": "④' 수작업 포장(자동화 불가)"}


def frames(sim: CenterSim, cfg: CenterCfg, step: int = 1) -> dict:
    snaps = sim.snap[::step]
    out = []
    for s in snaps:
        b = s["busy"]
        out.append({
            "t": s["t"], "rb": s["rb"], "st": s["st"], "q": s["q"],
            "u": {"inbound": b["inbound"], "decant": b["decant"], "storage": b["storage"], "packing": b["packing"],
                  "na_line": b["na"], "sortation": b["sortation"], "shipping": b["shipping"], "mover": b["mover"]},
            "put_q": s["put_q"], "pick_q": s["pick_q"], "staged": s["staged"], "open": s["open_cages"],
        })
    z = {k: cfg.zone(k) for k in ["inbound", "decant", "storage", "packing", "sortation", "shipping"]}
    eq = {k: f"{TYPES[k][v.type]['name']} × {v.units}" for k, v in z.items()}
    eq["na_line"] = f"수작업 포장대 × {cfg.na_stations}" if cfg.na_line else "없음"
    # 큐 길이 경보 기준(처리 단위 수): 대략 30분 처리량
    return {
        "t0": T0.strftime("%Y-%m-%dT%H:%M:%S"), "frames": out, "eq": eq, "labels": ZLABEL, "keys": ZKEYS,
        "stations": [{"bag": "SML"[s.bag]} for s in sim.st], "n_rb": sim.n_rb,
        "chargers": cfg.chargers, "docks_in": z["inbound"].units, "docks_out": z["shipping"].units,
        "decant": z["decant"].units, "sorters": z["sortation"].units, "na": cfg.na_stations if cfg.na_line else 0,
    }


HTML = r"""
<style>
 body{margin:0;font-family:system-ui,'Malgun Gothic',sans-serif;font-size:12px;color:#1f2937}
 #top{display:flex;gap:8px;align-items:center;padding:4px 0;flex-wrap:wrap}
 #main{display:flex;flex-direction:column;gap:6px}
 #view{position:relative;width:100%;height:520px;border:1px solid #d1d5db;border-radius:6px;overflow:hidden;background:#eef2f6}
 #scada{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:6px}
 .z{border:1px solid #d1d5db;border-radius:6px;padding:5px 8px;background:#fff;cursor:pointer}
 .z.sel{outline:2px solid #2563eb}
 .z h4{margin:0 0 2px 0;font-size:12.5px;display:flex;justify-content:space-between}
 .lamp{display:inline-block;width:11px;height:11px;border-radius:6px;margin-right:4px;vertical-align:-1px}
 .bar{height:6px;background:#e5e7eb;border-radius:3px;overflow:hidden;margin:3px 0}
 .bar i{display:block;height:100%}
 .eq{color:#6b7280;font-size:11px}
 .arrow{text-align:center;color:#9ca3af;line-height:8px;margin:-2px 0 2px}
 #clk{font-weight:700;font-variant-numeric:tabular-nums;font-size:14px}
 #hud{position:absolute;left:8px;top:6px;background:rgba(255,255,255,.85);padding:4px 8px;border-radius:6px}
 #det{grid-column:1/-1;border-top:1px solid #e5e7eb;padding-top:4px}
 #det table{display:inline-table;margin-right:16px;vertical-align:top}
 table{border-collapse:collapse} td,th{padding:1px 6px;border-bottom:1px solid #f1f5f9;text-align:right}
</style>
<div id="top">
 <button id="play">▶ 재생</button>
 <label>배속 <select id="spd"><option value="1">1분/초</option><option value="5" selected>5분/초</option><option value="15">15분/초</option><option value="60">1시간/초</option></select></label>
 <input id="sl" type="range" min="0" value="0" style="flex:1;min-width:220px">
 <span id="clk"></span>
 <label>시점 <select id="cam"><option value="all">센터 전체</option></select></label>
</div>
<div id="main">
 <div id="view"><div id="hud"></div></div>
 <div id="scada"></div>
</div>
<script type="importmap">{"imports":{"three":"https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.js","three/addons/":"https://cdn.jsdelivr.net/npm/three@0.160.0/examples/jsm/"}}</script>
<script type="module">
import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
const D = __DATA__;
const F = D.frames, N = F.length;
const sl = document.getElementById("sl"); sl.max = N - 1;
let k = 0; if (D.start_idx) k = D.start_idx;
// ---------------------------------------------------------------- 3D 장면
const view = document.getElementById("view");
const R = new THREE.WebGLRenderer({antialias:true}); R.setPixelRatio(window.devicePixelRatio);
R.setSize(view.clientWidth, view.clientHeight); view.appendChild(R.domElement);
const S = new THREE.Scene(); S.background = new THREE.Color(0xeef2f6);
const cam = new THREE.PerspectiveCamera(45, view.clientWidth/view.clientHeight, 1, 2000);
const ctl = new OrbitControls(cam, R.domElement); ctl.enableDamping = true;
S.add(new THREE.HemisphereLight(0xffffff, 0x8899aa, 1.1));
const dl = new THREE.DirectionalLight(0xffffff, 0.9); dl.position.set(60, 120, 40); S.add(dl);
const M = c => new THREE.MeshLambertMaterial({color:c});
const box = (w,h,d,c,x,y,z,op) => { const m = new THREE.Mesh(new THREE.BoxGeometry(w,h,d), op? new THREE.MeshLambertMaterial({color:c,transparent:true,opacity:op}) : M(c)); m.position.set(x,y,z); S.add(m); return m; };
// 영역 배치(m): 보관 그리드 = 실제 좌표(통로 x 1.2~46.8 → X 30~76, 깊이 y 6~93 → Z 6~93)
const ZP = { inbound:{x:-22,z:45,w:14,d:60}, decant:{x:2,z:45,w:26,d:60}, storage:{x:54,z:50,w:50,d:90},
  packing:{x:54,z:-4,w:50,d:8}, na_line:{x:98,z:-4,w:26,d:20}, sortation:{x:66,z:-20,w:74,d:14}, shipping:{x:66,z:-38,w:74,d:12} };
const plates = {};
for (const [key,p] of Object.entries(ZP)) {
  const m = box(p.w, 0.2, p.d, 0xdfe6ee, p.x, 0, p.z); plates[key] = m;
  const opt = document.createElement("option"); opt.value = key; opt.textContent = D.labels[key]; document.getElementById("cam").appendChild(opt);
}
box(170, 0.05, 160, 0xf8fafc, 40, -0.1, 25);
// 랙(통로 20개)
for (let a = 0; a < 20; a++) box(1.6, 11, 87, 0x94a3b8, 30 + 1.2 + a*2.4, 5.5, 49.4, 0.18);
// 포장 스테이션
const ST = D.stations.map((s, i) => { const x = 30 + 1.2 + (i*48/Math.max(D.stations.length,1)) + 1.2;
  const m = box(1.8, 1.4, 1.6, 0x9ca3af, x, 0.8, -3); const tag = {S:0xa0cbe8,M:0xffbe7d,L:0xd4a6c8}[s.bag];
  box(1.8, 0.15, 1.6, tag, x, 1.6, -3); return {m, x}; });
// 충전기, 입고 도크, 소분, 소터, 출고 도크, 수작업 라인
for (let c = 0; c < D.chargers; c++) box(0.8, 0.6, 0.8, 0x4b5563, 30 + 1 + c*(48/Math.max(D.chargers,1)), 0.3, -7.5);
const DIN = [...Array(D.docks_in)].map((_, i) => box(3, 2.5, 4, 0x64748b, -27, 1.25, 20 + i*(50/Math.max(D.docks_in,1))));
const DEC = [...Array(D.decant)].map((_, i) => box(2.2, 1, 2.2, 0x9ca3af, -6 + (i%4)*5.5, 0.5, 22 + Math.floor(i/4)*7));
const SORT = [...Array(D.sorters)].map((_, i) => box(30, 1.2, 2.5, 0x9ca3af, 50 + (i%2)*34, 0.6, -18 - Math.floor(i/2)*4));
const DOUT = [...Array(D.docks_out)].map((_, i) => box(3.2, 2.6, 2, 0x64748b, 32 + i*(70/Math.max(D.docks_out,1)), 1.3, -44));
const TRK = DOUT.map(d => { const t = box(2.8, 3, 9, 0xf8fafc, d.position.x, 1.6, -50); t.visible = false; return t; });
const NA = [...Array(Math.min(D.na, 60))].map((_, i) => box(1.4, 0.9, 1, 0x9ca3af, 87 + (i%10)*2.3, 0.45, -11 + Math.floor(i/10)*3));
// 대기열 더미(높이 = 대기량)
const pile = (x,z,c) => box(4, 1, 4, c, x, 0.5, z);
const PILE = { inbound: pile(-16,45,0xb45309), decant: pile(14,45,0xa16207), storage: pile(26,4,0x7c3aed),
  packing: pile(24,-4,0x2563eb), na_line: pile(112,-4,0x0891b2), sortation: pile(24,-20,0xdb2777), shipping: pile(24,-38,0x059669) };
// 로봇(인스턴스)
const RC = {idle:0x9ca3af, fetch:0x2563eb, put:0x7c3aed, queue:0xf59e0b, dock:0x16a34a, return:0x0ea5e9, charge:0x6b7280};
const rgeo = new THREE.BoxGeometry(0.7, 0.5, 0.7);
const robots = new THREE.InstancedMesh(rgeo, new THREE.MeshLambertMaterial(), D.n_rb); S.add(robots);
const rnd = i => { const x = Math.sin(i*12.9898)*43758.5453; return x - Math.floor(x); };
const tmp = new THREE.Object3D(), col = new THREE.Color();
function placeRobots(f) {
  let i = 0; const order = ["dock","queue","fetch","put","return","charge","idle"];
  const qn = f.st.map(s => s[1]); const dockN = f.st.map(() => 0); const queueN = f.st.map(() => 0);
  for (const s of order) { const n = f.rb[s] || 0;
    for (let j = 0; j < n && i < D.n_rb; j++, i++) { let x, y = 11.4, z;
      if (s === "dock") { let si = j % ST.length; x = ST[si].x + ((dockN[si]++)%2 ? 0.5 : -0.5); y = 0.6; z = -1.5; }
      else if (s === "queue") { let si = 0, best = -1; for (let q = 0; q < qn.length; q++) if (qn[q] - queueN[q] > best) { best = qn[q] - queueN[q]; si = q; }
        x = ST[si].x; y = 0.6; z = 0.2 + (queueN[si]++) * 0.9; }
      else if (s === "charge") { x = 30 + 1 + (j % Math.max(D.chargers,1)) * (48/Math.max(D.chargers,1)); y = 0.6; z = -6.5 + Math.floor(j / Math.max(D.chargers,1)) * 0.8; }
      else if (s === "idle") { x = 31 + (j % 40) * 1.15; z = 92 - Math.floor(j/40) * 1.2; }
      else { x = 31 + rnd(i + k*0.0001 + 7) * 46; z = 7 + rnd(i*3 + 1 + Math.floor(k/3)) * 84; if (s === "put") x = 31 + rnd(i) * 6; }
      tmp.position.set(x, y, z); tmp.updateMatrix(); robots.setMatrixAt(i, tmp.matrix); robots.setColorAt(i, col.set(RC[s])); } }
  for (; i < D.n_rb; i++) { tmp.position.set(0, -50, 0); tmp.updateMatrix(); robots.setMatrixAt(i, tmp.matrix); }
  robots.instanceMatrix.needsUpdate = true; if (robots.instanceColor) robots.instanceColor.needsUpdate = true;
}
// ---------------------------------------------------------------- 상태 판정
const NORM = {inbound:10, decant:200, storage:60, packing:300, na_line:150, sortation:500, shipping:80};
function zstate(f, key) {
  const u = f.u[key] || [0,0], q = f.q[key] ?? 0;
  const util = u[1] ? u[0]/u[1] : (q > 0 ? 1 : 0);
  const lvl = (u[1] === 0 && q > 0) ? 2 : (q > NORM[key] ? 2 : (q > NORM[key]*0.3 || util > 0.9 ? 1 : 0));
  return {util, q, lvl, busy:u[0], srv:u[1]};
}
const LC = ["#16a34a","#f59e0b","#dc2626"], LH = [0xbbf7d0, 0xfde68a, 0xfecaca];
function fmt(t) { const d = new Date(new Date(D.t0).getTime() + t*1000); const p = v => String(v).padStart(2,"0");
  return `${p(d.getMonth()+1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`; }
let sel = "all";
function scada(f) {
  const keys = D.keys; let h = "";
  keys.forEach((key, idx) => { const s = zstate(f, key);
    const qtxt = key === "storage" ? `출고 대기 ${f.pick_q} · 적치 대기 ${f.put_q}` : (key === "shipping" ? `상차 대기 ${s.q} (도크 대기 케이지 ${f.staged})` : `대기 ${s.q}`);
    const srvtxt = key === "storage" ? `가동 ${s.busy}/${s.srv}대` : `가동 ${s.busy}/${s.srv}`;
    h += `<div class="z ${sel===key?'sel':''}" data-k="${key}"><h4><span><i class="lamp" style="background:${LC[s.lvl]}"></i>${D.labels[key]}</span><span>${(s.util*100).toFixed(0)}%</span></h4>
      <div class="bar"><i style="width:${Math.min(100,s.util*100)}%;background:${LC[s.lvl]}"></i></div>
      <div>${srvtxt} · ${qtxt}</div><div class="eq">${D.eq[key] || ""}</div></div>`;
  });
  h += `<div id="det">${detail(f)}</div>`;
  const el = document.getElementById("scada"); el.innerHTML = h;
  el.querySelectorAll(".z").forEach(d => d.onclick = () => { setCam(d.dataset.k); document.getElementById("cam").value = d.dataset.k; });
}
function detail(f) {
  if (sel === "packing") { const nm = ["가동","공급대기","포트대기","비가동"];
    return "<b>스테이션별</b><table><tr><th>#</th><th>bag</th><th>상태</th><th>대기 로봇</th><th>WIP</th></tr>" +
      f.st.map((s,i) => `<tr><td>${i+1}</td><td>${D.stations[i].bag}</td><td style="color:${["#16a34a","#f59e0b","#ea580c","#6b7280"][s[0]]}">${nm[s[0]]}</td><td>${s[1]}</td><td>${s[2]}</td></tr>`).join("") + "</table>"; }
  if (sel === "storage" || sel === "all") { const nm = {fetch:"반출 이동",put:"입고 적치",queue:"스테이션 대기",dock:"도킹",return:"반납",charge:"충전",idle:"유휴"};
    return "<b>보관 로봇 상태</b><table>" + Object.entries(nm).map(([k2,v]) => `<tr><td style="text-align:left"><i class="lamp" style="background:#${RC[k2].toString(16).padStart(6,"0")}"></i>${v}</td><td>${f.rb[k2]||0}</td></tr>`).join("") + "</table>"; }
  if (sel === "sortation" || sel === "shipping") return `<b>출고</b> 열린 케이지 ${f.open} · 도크 대기 케이지 ${f.staged} · 이송 ${f.u.mover[0]}/${f.u.mover[1]}`;
  return "";
}
const CAMS = { all:[40,150,-120, 40,0,25] };
for (const [key,p] of Object.entries(ZP)) CAMS[key] = [p.x, Math.max(p.w,p.d)*0.9+10, p.z - Math.max(p.w,p.d)*0.9 - 10, p.x, 0, p.z];
function setCam(key) { sel = key; const c = CAMS[key]; cam.position.set(c[0],c[1],c[2]); ctl.target.set(c[3],c[4],c[5]); ctl.update(); draw(); }
document.getElementById("cam").onchange = e => setCam(e.target.value);
function draw() {
  const f = F[k];
  for (const key of D.keys) { const s = zstate(f, key); plates[key].material.color.setHex(LH[s.lvl]);
    const hgt = Math.min(14, 0.2 + 12 * s.q / (NORM[key] * 2)); PILE[key].scale.y = hgt; PILE[key].position.y = hgt/2; }
  f.st.forEach((s, i) => ST[i].m.material.color.setHex([0x16a34a,0xf59e0b,0xea580c,0x6b7280][s[0]]));
  const ui = f.u.inbound; DIN.forEach((m,i) => m.material.color.setHex(i < ui[0] ? 0x16a34a : (i < ui[1] ? 0x94a3b8 : 0x4b5563)));
  const ud = f.u.decant; DEC.forEach((m,i) => m.material.color.setHex(i < ud[0] ? 0x16a34a : (i < ud[1] ? 0x94a3b8 : 0x4b5563)));
  const us = f.u.sortation; SORT.forEach((m,i) => m.material.color.setHex(i < us[0] ? 0x16a34a : (i < us[1] ? 0x94a3b8 : 0x4b5563)));
  const uo = f.u.shipping; DOUT.forEach((m,i) => { m.material.color.setHex(i < uo[0] ? 0x16a34a : (i < uo[1] ? 0x94a3b8 : 0x4b5563)); TRK[i].visible = i < uo[0] || (f.staged > 0 && i < uo[1]); });
  const un = f.u.na_line; NA.forEach((m,i) => m.material.color.setHex(i < un[0] ? 0x16a34a : (i < un[1] ? 0x94a3b8 : 0x4b5563)));
  placeRobots(f);
  document.getElementById("clk").textContent = fmt(f.t); sl.value = k;
  document.getElementById("hud").innerHTML = `<b>${fmt(f.t)}</b> · 로봇 ${D.n_rb}대 · 판 색 = 영역 상태(초록 정상 / 노랑 주의 / 빨강 병목) · 기둥 = 대기량`;
  scada(f);
}
let playing = false, last = null, acc = 0;
function loop(ts) { requestAnimationFrame(loop); ctl.update();
  if (playing && last !== null) { acc += (ts - last)/1000 * (+document.getElementById("spd").value);
    const s = Math.floor(acc); if (s > 0) { acc -= s; k = Math.min(N-1, k+s); draw(); if (k === N-1) playing = false; } }
  last = ts; R.render(S, cam); }
document.getElementById("play").onclick = () => { playing = !playing; document.getElementById("play").textContent = playing ? "⏸ 정지" : "▶ 재생"; };
sl.oninput = () => { k = +sl.value; draw(); };
window.addEventListener("resize", () => { R.setSize(view.clientWidth, view.clientHeight); cam.aspect = view.clientWidth/view.clientHeight; cam.updateProjectionMatrix(); });
setCam(D.focus || "all"); requestAnimationFrame(loop);
</script>
"""


def to_html(data: dict, start_t: float | None = None, focus: str = "all") -> str:
    if start_t is not None:
        idx = next((i for i, f in enumerate(data["frames"]) if f["t"] >= start_t), 0)
        data = {**data, "start_idx": idx}
    data = {**data, "focus": focus}
    return HTML.replace("__DATA__", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
