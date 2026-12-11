// K-AFC 1호 — 상세 운영 시나리오 정밀 3D 시뮬레이션 + 3D 스카다 (Three.js)
// 입력: window.PLANT (webapp/plant3d.py — 빠른 모델의 개체별 이벤트 궤적)
// 흐름: 트럭 → 팔레트 AMR 하역 → 디팔레타이저 → 케이스 컨베이어 → 소분 셀(디캡·피스피킹) → AGV 위 블루 토트 → 랙
//       랙 → AGV 블루 토트 → 포장 셀(피스피킹 로봇 → 오토배거 폴리백, 무인) → 폴리백 출고 컨베이어
//       → 로봇 팔레타이저(권역별 팔레트) → 랩핑 → 팔레트 AMR 상차 → 출차
//       (P.flow === "tote"이면 이전 흐름: 레드 토트 순환 라인 → 작업자 포장대 박스 포장)
// 좌표(m): X = 동, Z = 북(랙 안쪽 +), Y = 높이
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { CSS2DRenderer, CSS2DObject } from "three/addons/renderers/CSS2DRenderer.js";
import { RoundedBoxGeometry } from "three/addons/geometries/RoundedBoxGeometry.js";

const P = window.PLANT, TR = P.tr;
const W0 = P.window[0], W1 = P.window[1];
const NS = P.stations.length, NC = P.chargers, NR = P.n_rb;
const ZT = k => (P.zones[k] || {}).type;
const BAG = P.flow === "bag";                                // 폴리백 무인 포장(피스피킹 로봇 + 오토배거)

// =============================================================== 배치 상수
const LANE = 3.0, WLANE = -2.6, CH_Z = 5.1;
const RED_Z = -4.0, SPUR_Z = -3.0, RET_Z = -5.2, LOOP_W = -2.0, LOOP_E = 52.5, CONV_Y = 0.85, LOW_Y = 0.42;
const STK_X = -4.8;                                       // 레드 토트 버퍼(스태커)
const COL_Z = -23.4, OUT_Z = -24.6, BUF_Z = -25.8, ARM_Z = -26.9, PAL_Z = -28.6, OUT_E = 94.6, OUT_W = -2;
const SIM0 = P.sim0 ?? W0;
// 폴리백 포장 셀: 셀 x + 0.45에 오토배거, 폴리백은 남쪽 출고 컨베이어(z = BAG_Z)로 떨어져 동쪽 끝(BAG_E)에서 남행 → 집하
const BAG_Z = RED_Z, BAG_E = 52.5, BAG_W = LOOP_W - 1.6, BGZ = -3.0, bgX = x => x + 0.45;
const SOUTH = -40.2, NORTH = 97.4, WEST = -34, EAST = 96;
const stationX = i => 1.2 + 2.4 * Math.floor((i + 0.5) * 20 / Math.max(NS, 1));
const portPos = (i, p) => [stationX(i) + (p ? 0.6 : -0.6), -0.95];
const chargerX = c => 0.8 + 1.6 * Math.floor((c + 0.5) * 30 / Math.max(NC, 1));
// 포장대
const ND = BAG ? 0 : Math.min(P.pack_desks, 80), NPL = BAG ? 0 : Math.max(1, Math.ceil(ND / 20));
const PLX = j => 57 + j * 8;                               // 포장 라인 간격 8 m(양쪽 반출 컨베이어 포함 폭 6.8 m)
const desk = k => { const j = Math.floor(k / 20), side = (k % 20) < 10 ? -1 : 1, idx = k % 10;
  return { j, side, x: PLX(j) + side * 1.5, z: -7.0 - idx * 1.6, wx: PLX(j) + side * 2.45, tx: PLX(j) + side * 3.4 }; };
// 수작업 라인
// 수작업 포장: 양면 작업 라인 — 가운데 반출 컨베이어 1줄, 양쪽 작업대 10대씩(라인당 20대), 라인 간격 6 m
// 반출 컨베이어는 출고 집하선(COL_Z)으로 바로 합류 — 공간보다 많으면 일부만 표시(라벨에 실제 대수)
const NAX0 = BAG ? 57.6 : 57 + (NPL - 1) * 8 + 6.6, NA_PER = 20, NA_LP = 6.0, NA_PITCH = 1.6;
const NALINES = Math.max(1, Math.min(Math.ceil(P.na_stations / NA_PER), Math.floor((EAST - 3 - NAX0) / NA_LP) + 1));
const NNA = Math.min(P.na_stations, NALINES * NA_PER);
const naLine = i => Math.floor(i / NA_PER), naSide = i => (i % NA_PER) % 2 ? 1 : -1;
const naTX = c => NAX0 + c * NA_LP;                                     // 라인 c의 반출 컨베이어 x
const naPos = i => [naTX(naLine(i)) + naSide(i) * 1.0, -5 - Math.floor((i % NA_PER) / 2) * NA_PITCH];
const NACOL = Math.min(NALINES, Math.ceil(NNA / NA_PER));
// 팔레타이징
const NP = Math.max(1, P.n_pal || P.zones.sortation.units), R_ROUTES = P.routes;
const TOTE = !!P.tote_flow, TCAP = P.tote_capacity || 10, TPP = P.totes_per_pallet || 20;   // 권역 출고 토트 흐름
const cellX = k => NP <= 1 ? 45 : 10 + k * (78 / (NP - 1));
const routesOf = k => { const a = []; for (let r = 0; r < R_ROUTES; r++) if (r % NP === k) a.push(r); return a; };
const palSpot = r => { const k = r % NP, rs = routesOf(k), j = rs.indexOf(r), m = rs.length;
  if (TOTE) return [cellX(k) + (j - (m - 1) / 2) * 1.4, PAL_Z - 0.2];               // 로봇 1대 뒤로 권역 팔레트 m개
  if (m === 3) return [[cellX(k) - 1.75, PAL_Z + 0.35], [cellX(k), PAL_Z - 0.45], [cellX(k) + 1.75, PAL_Z + 0.35]][j];   // 로봇 1대 + 팔레트 3개(좌·뒤·우 부채꼴)
  return [cellX(k) + (j - (m - 1) / 2) * 1.5, PAL_Z]; };
// 권역 출고 토트 자리: 소터 본선(OUT_Z) 바로 아래 토트 랙 — 폴리백이 분기 슈트로 떨어진다
const toteSpot = r => { const k = r % NP, rs = routesOf(k), j = rs.indexOf(r), m = rs.length; return [cellX(k) + (j - (m - 1) / 2) * 0.95, 0.62, BUF_Z + 0.05]; };
const loadH = n => TOTE ? Math.min(1.6, Math.ceil(n / 4) * 0.32) : Math.min(1.5, n / P.cage_capacity * 1.5);
// 피크 모듈: 셀 k < NPK는 피크 시간대에 2번째 로봇(B) + 투입 컨베이어가 가동 — 로봇 A는 서쪽, B는 동쪽으로 벌려 선다
const NPK = Math.min(NP, P.pal_peak || 0), PK_H = P.pal_peak_hours || [9, 23];
const inPeak = t => { const h = (t % 86400) / 3600, [a, b] = PK_H; return a <= b ? h >= a && h < b : h >= a || h < b; };
const armX = (k, s = 0) => k < NPK ? cellX(k) + (s ? 1.3 : -1.2) : cellX(k);
const CSP = NP <= 1 ? 20 : 78 / (NP - 1);                  // 셀 간격 — 버퍼가 이웃 셀 컨베이어와 겹치지 않게
const BUFL = k => Math.max(1.6, Math.min(6, armX(k) - 3.6, CSP - (NPK ? 2.9 : 1.8)));
const BR_X0 = 6, BR_X1 = 46, BR_ROWS = [-10.0, -14.2, -18.4], BR_LV = 6, BR_IN_X = 48.0, BR_OUT_X = 2.4, BR_EDGE_Z = -21.4;
const BR_LIN = 47.0, BR_LOUT = 4.9, BR_SZ = 0.55, brY = l => 0.42 + l * 0.45;   // 행마다 동쪽 투입 리프트 · 서쪽 반출 리프트, 가운데 셔틀 통로
const NW = Math.max(1, P.wrappers);
const wrapX = w => NW <= 1 ? 45 : 22 + w * (46 / (NW - 1));
const WRAP_Z = -32.6;
const D_OUT = Math.max(1, P.out_docks), D_IN = Math.max(1, P.in_docks);
const outDockX = d => D_OUT <= 1 ? 45 : 8 + d * (76 / (D_OUT - 1));
const inDockZ = d => D_IN <= 1 ? 36 : 10 + d * (52 / (D_IN - 1));
// 입고 처리
const L = Math.max(1, P.depal_lines), NDC = P.zones.decant.units;
const depalZ = l => L <= 1 ? 36 : 18 + l * (36 / (L - 1));
const cellOf = g => { const l = g % L, j = Math.floor(g / L), side = j % 2 ? 1 : -1;
  const cx = -17 + Math.floor(j / 2) * 3.6; return { l, j, side, x: cx, z: depalZ(l), az: depalZ(l) + side * 1.25, pz: depalZ(l) + side * 2.6 }; };
const routeOf = i => (i * 2654435761) % R_ROUTES;

// =============================================================== 렌더러·장면
const host = document.getElementById("view");
const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: "high-performance" });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(host.clientWidth, host.clientHeight);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.05;
renderer.outputColorSpace = THREE.SRGBColorSpace;
host.appendChild(renderer.domElement);
const labelR = new CSS2DRenderer();
labelR.setSize(host.clientWidth, host.clientHeight);
labelR.domElement.className = "labels";
host.appendChild(labelR.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0xc5cfd9);
scene.fog = new THREE.Fog(0xc5cfd9, 220, 520);
const pmrem = new THREE.PMREMGenerator(renderer);
scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
const camera = new THREE.PerspectiveCamera(42, host.clientWidth / host.clientHeight, 0.1, 1500);
const controls = new OrbitControls(camera, labelR.domElement);
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI * 0.495;
scene.add(new THREE.HemisphereLight(0xffffff, 0x5a6470, 0.6));
const sun = new THREE.DirectionalLight(0xffffff, 1.55);
sun.position.set(80, 150, -70); sun.castShadow = true;
sun.shadow.mapSize.set(4096, 4096);
Object.assign(sun.shadow.camera, { left: -110, right: 110, top: 110, bottom: -110, near: 10, far: 450 });
sun.shadow.bias = -0.0004;
sun.target.position.set(30, 0, 25); scene.add(sun, sun.target);

// =============================================================== 재질·기본 도형
const mat = (color, rough = 0.6, metal = 0.1, extra = {}) => new THREE.MeshStandardMaterial({ color, roughness: rough, metalness: metal, ...extra });
const M = {
  floor: mat(0x9ea4aa, 0.9, 0), asphalt: mat(0x3d4249, 0.95, 0), wall: mat(0xe6e9ec, 0.7, 0.05),
  steelBlue: mat(0x2f5d8a, 0.45, 0.6), steelOrange: mat(0xe0761b, 0.45, 0.5), galv: mat(0xb8bec4, 0.35, 0.8),
  dark: mat(0x2b2f35, 0.6, 0.4), robot: mat(0xf1f2f4, 0.35, 0.25), robotDark: mat(0x30343a, 0.5, 0.3),
  blue: mat(0x1f5fbf, 0.5, 0.05), red: mat(0xd62c2c, 0.5, 0.05), bin: mat(0x2f6fb5, 0.6, 0.05),
  armBody: mat(0xf08a24, 0.4, 0.35), armJoint: mat(0x3a3f45, 0.45, 0.6), palArm: mat(0xf2c230, 0.4, 0.35),
  convFrame: mat(0x6c757d, 0.5, 0.6), roller: mat(0xc0c6cc, 0.3, 0.9), belt: mat(0x23272c, 0.8, 0.1),
  trailer: mat(0xf2f3f5, 0.5, 0.2), cab: mat(0x1f5fa8, 0.35, 0.4), tire: mat(0x15171a, 0.9, 0),
  pallet: mat(0xb8874f, 0.85, 0), carton: mat(0xc9a06b, 0.8, 0), cartonDark: mat(0xa7804f, 0.85, 0),
  amr: mat(0xf28c28, 0.45, 0.3), forklift: mat(0xf2b705, 0.4, 0.3), film: mat(0xdfe9f2, 0.15, 0.0, { transparent: true, opacity: 0.55 }),
  vest: mat(0xf5d60a, 0.7, 0), skin: mat(0xe0b694, 0.8, 0), pants: mat(0x2e3a4f, 0.8, 0), helmet: mat(0xffffff, 0.4, 0.1),
  table: mat(0x8d99a6, 0.5, 0.5), tableTop: mat(0xd8dde2, 0.6, 0.1), lineY: mat(0xf2c230, 0.6, 0), lineW: mat(0xf5f5f5, 0.6, 0),
  glass: mat(0xbfd9ef, 0.1, 0.1, { transparent: true, opacity: 0.22 }), fence: mat(0xf2c230, 0.5, 0.3, { transparent: true, opacity: 0.35 }),
  wrapper: mat(0x5b6b7c, 0.4, 0.6), baler: mat(0x4b6a4f, 0.5, 0.4),
  poly: mat(0xe3e8ee, 0.32, 0.0), polyOpen: mat(0xeef2f6, 0.25, 0.0, { transparent: true, opacity: 0.72, side: THREE.DoubleSide }),
  bagger: mat(0x34526e, 0.45, 0.45), polyLoad: mat(0xd7dde4, 0.5, 0.0), oTote: mat(0x2f8f83, 0.55, 0.05), oToteDark: mat(0x1f5f58, 0.6, 0.05),
};
const lampMat = c => new THREE.MeshStandardMaterial({ color: c, emissive: c, emissiveIntensity: 0.05, roughness: 0.3 });
const FAIL_MAT = lampMat(0xef4444);
function box(w, h, d, m, x, y, z, parent = scene, cast = true) {
  const o = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m); o.position.set(x, y, z); o.castShadow = cast; o.receiveShadow = true; parent.add(o); return o; }
function rbox(w, h, d, m, x, y, z, parent = scene, r = 0.04) {
  const o = new THREE.Mesh(new RoundedBoxGeometry(w, h, d, 3, r), m); o.position.set(x, y, z); o.castShadow = true; o.receiveShadow = true; parent.add(o); return o; }
function cyl(r, h, m, x, y, z, parent = scene, seg = 16) {
  const o = new THREE.Mesh(new THREE.CylinderGeometry(r, r, h, seg), m); o.position.set(x, y, z); o.castShadow = true; o.receiveShadow = true; parent.add(o); return o; }
function label(text, x, y, z, cls = "") {
  const d = document.createElement("div"); d.className = "tag " + cls; d.textContent = text;
  const o = new CSS2DObject(d); o.position.set(x, y, z); scene.add(o); return o; }
const stripe = (x, z, w, d, m = M.lineY) => { const s = new THREE.Mesh(new THREE.PlaneGeometry(w, d), m); s.rotation.x = -Math.PI / 2; s.position.set(x, 0.012, z); scene.add(s); };
const tagAll = (g, data) => g.traverse(o => { o.userData = { ...o.userData, ...data }; });

// =============================================================== 건물
const ground = new THREE.Mesh(new THREE.PlaneGeometry(700, 700), M.asphalt);
ground.rotation.x = -Math.PI / 2; ground.position.set(30, -0.02, 25); ground.receiveShadow = true; scene.add(ground);
const floor = new THREE.Mesh(new THREE.PlaneGeometry(EAST - WEST, NORTH - SOUTH), M.floor);
floor.rotation.x = -Math.PI / 2; floor.position.set((EAST + WEST) / 2, 0, (NORTH + SOUTH) / 2); floor.receiveShadow = true; scene.add(floor);
const walls = new THREE.Group(); scene.add(walls);
box(EAST - WEST, 14, 0.3, M.wall, (EAST + WEST) / 2, 7, NORTH, walls);
box(0.3, 14, NORTH - SOUTH, M.wall, EAST, 7, (NORTH + SOUTH) / 2, walls);
box(EAST - WEST, 1.0, 0.3, M.wall, (EAST + WEST) / 2, 0.5, SOUTH, walls);
box(0.3, 1.0, NORTH - SOUTH, M.wall, WEST, 0.5, (NORTH + SOUTH) / 2, walls);
for (let x = WEST; x <= EAST; x += 13) for (const z of [SOUTH, NORTH]) box(0.45, 14, 0.45, M.galv, x, 7, z, walls);
for (let z = SOUTH; z <= NORTH; z += 13.7) for (const x of [WEST, EAST]) box(0.45, 14, 0.45, M.galv, x, 7, z, walls);
stripe(25.3, 3.05, 57.4, 2.6, mat(0x8c939a, 0.9, 0)); stripe(WLANE, 35, 1.6, 64, mat(0x8c939a, 0.9, 0));
stripe(25.3, 1.75, 57.4, 0.08); stripe(25.3, 4.35, 57.4, 0.08);                       // AGV 주행로(동행 z2.2 / 서행 z3.9)
for (let x = -3; x < 54; x += 1.2) { stripe(x, 2.62, 0.6, 0.05); stripe(x, 3.48, 0.6, 0.05); }   // 대기 포켓 띠(점선)
stripe(45, -34.5, 92, 0.12); stripe(45, -21.5, 92, 0.12); stripe(-6.5, 36, 0.12, 60);
for (let x = 0; x <= 92; x += 2) stripe(x, -33.2, 0.6, 0.12, M.lineW);

// =============================================================== ③ 보관 랙
(function buildRack() {
  const faces = []; for (let a = 0; a < 20; a++) for (const s of [-1, 1]) faces.push(1.2 + 2.4 * a + s * 0.78);
  const o = new THREE.Object3D(); let k = 0;
  const ups = new THREE.InstancedMesh(new THREE.BoxGeometry(0.08, 11.3, 0.08), M.steelBlue, faces.length * 26);
  for (const fx of faces) for (let c = 0; c <= 25; c++) { o.position.set(fx, 5.65, 5.8 + c * 3.5); o.updateMatrix(); ups.setMatrixAt(k++, o.matrix); }
  ups.castShadow = true; ups.receiveShadow = true; scene.add(ups);
  const beams = new THREE.InstancedMesh(new THREE.BoxGeometry(0.06, 0.06, 87.6), M.steelOrange, faces.length * 22); k = 0;
  for (const fx of faces) for (let l = 0; l < 22; l++) { o.position.set(fx, 0.84 + l * 0.48, 49.6); o.updateMatrix(); beams.setMatrixAt(k++, o.matrix); }   // 1단(바닥~0.85 m)은 로봇 하부 통로
  scene.add(beams);
  const bins = new THREE.InstancedMesh(new THREE.BoxGeometry(0.5, 0.3, 0.6), M.bin, 20 * 2 * 125 * 22); k = 0;
  const col = new THREE.Color(), pal = [0x1f5fbf, 0x2a6ccc, 0x1c56ad, 0x2563c4];
  for (let a = 0; a < 20; a++) for (const s of [-1, 1]) for (let c = 0; c < 125; c++) for (let l = 0; l < 22; l++) {
    const h = Math.sin((a * 131 + c * 17 + l * 7 + (s + 1) * 3) * 12.9898) * 43758.5453; if (h - Math.floor(h) > 0.81) continue;
    o.position.set(1.2 + 2.4 * a + s * 0.95, 1.02 + l * 0.48, 6.0 + c * 0.7); o.updateMatrix();
    bins.setMatrixAt(k, o.matrix); bins.setColorAt(k, col.set(pal[(a + c + l) % 4])); k++; }
  bins.count = k; bins.receiveShadow = true; scene.add(bins); window.__bins = bins;
  for (let c = 0; c < 25; c++) stripe(24, 7.55 + 3.5 * c, 47.6, 0.06, M.lineY);          // 1단 하부 횡단로(기둥 열 사이)
  for (let a = 0; a < 20; a++) stripe(1.2 + 2.4 * a, 49.6, 0.06, 87.6, M.lineY);          // 통로 중앙 주행선
})();
label("③ 보관 — 등반형 랙 20통로 × 125열 × 22단 · 1단 하부 로봇 통로 · 블루 토트 110,000", 24, 13, 50, "zone");

// =============================================================== 공통 설비 모델
function stackLight(parent, x, y, z) {
  const g = new THREE.Group(); g.position.set(x, y, z); parent.add(g);
  cyl(0.025, 0.5, M.galv, 0, 0.25, 0, g, 8);
  return [lampMat(0xef4444), lampMat(0xf59e0b), lampMat(0x22c55e)].map((m, i) => cyl(0.07, 0.12, m, 0, 0.56 + (2 - i) * 0.13, 0, g, 12));
}
function setLamp(L_, lvl, t) {
  L_.forEach((m, i) => { const on = (lvl === 0 && i === 2) || (lvl === 1 && i === 1) || (lvl === 2 && i === 0);
    m.material.emissiveIntensity = on ? (lvl === 2 ? 1.2 + 0.8 * Math.sin(t * 6) : 1.4) : 0.04; });
}
function makeArm(parent, bodyMat = M.armBody, s = 1) {
  const base = new THREE.Group(); base.scale.setScalar(s); parent.add(base);
  cyl(0.28, 0.9, M.armJoint, 0, 0.45, 0, base, 20);
  const turret = new THREE.Group(); turret.position.y = 0.9; base.add(turret);
  cyl(0.24, 0.25, bodyMat, 0, 0.12, 0, turret, 20);
  const sh = new THREE.Group(); sh.position.y = 0.25; turret.add(sh);
  cyl(0.13, 0.3, M.armJoint, 0, 0, 0, sh).rotation.z = Math.PI / 2;
  rbox(0.17, 0.85, 0.17, bodyMat, 0, 0.425, 0, sh, 0.05);
  const el = new THREE.Group(); el.position.y = 0.85; sh.add(el);
  cyl(0.1, 0.24, M.armJoint, 0, 0, 0, el).rotation.z = Math.PI / 2;
  rbox(0.13, 0.75, 0.13, bodyMat, 0, 0.375, 0, el, 0.04);
  const wr = new THREE.Group(); wr.position.y = 0.75; el.add(wr);
  cyl(0.06, 0.12, M.armJoint, 0, 0.06, 0, wr);
  cyl(0.035, 0.13, M.galv, 0, 0.18, 0, wr, 10);
  const cup = cyl(0.07, 0.03, M.robotDark, 0, 0.25, 0, wr, 12);
  const item = box(0.16, 0.1, 0.12, M.carton, 0, 0.32, 0, wr); item.visible = false;
  return { base, turret, sh, el, wr, item, cup, s, bx: 0, bz: 0 };
}
const L1 = 0.85, L2 = 0.75, GRIP = 0.31;
function armTo(a, target) {
  const dx = target[0] - a.bx, dz = target[2] - a.bz;
  a.turret.rotation.y = Math.atan2(dx, dz);
  const r = Math.hypot(dx, dz) / a.s, y = target[1] / a.s + GRIP - 1.15;
  const D = Math.min(Math.hypot(r, y), L1 + L2 - 0.02), phi = Math.atan2(r, y);
  const cosI = (L1 * L1 + L2 * L2 - D * D) / (2 * L1 * L2);
  const bend = Math.PI - Math.acos(Math.max(-1, Math.min(1, cosI)));
  const a1 = phi - Math.atan2(L2 * Math.sin(bend), L1 + L2 * Math.cos(bend));
  a.sh.rotation.x = a1; a.el.rotation.x = bend; a.wr.rotation.x = Math.PI - (a1 + bend);
}
function placeArm(parent, x, z, bodyMat, s = 1) { const g = new THREE.Group(); g.position.set(x, 0, z); parent.add(g);
  const a = makeArm(g, bodyMat, s); a.bx = x; a.bz = z; return a; }
function personMesh(parent = scene) {
  const g = new THREE.Group(); parent.add(g);
  for (const s of [-1, 1]) box(0.14, 0.8, 0.16, M.pants, s * 0.1, 0.4, 0, g);
  rbox(0.42, 0.62, 0.26, M.vest, 0, 1.12, 0, g, 0.06);
  const mk = s => { const a = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.6, 0.12), M.vest); a.geometry.translate(0, -0.27, 0); a.position.set(s * 0.27, 1.4, 0); a.castShadow = true; g.add(a); return a; };
  const armL = mk(-1), armR = mk(1);
  const head = new THREE.Mesh(new THREE.SphereGeometry(0.13, 16, 12), M.skin); head.position.y = 1.58; head.castShadow = true; g.add(head);
  const hat = new THREE.Mesh(new THREE.SphereGeometry(0.145, 16, 8, 0, Math.PI * 2, 0, Math.PI / 2), M.helmet); hat.position.y = 1.62; g.add(hat);
  g.userData = { armL, armR }; return g;
}
function workAnim(p, working, t, ph = 0) { const s = Math.sin(t * 4 + ph);
  p.userData.armL.rotation.x = working ? -1.0 + 0.45 * s : 0.05 * s; p.userData.armR.rotation.x = working ? -1.0 - 0.45 * s : -0.05 * s; }
function conveyor(pts, y = CONV_Y, w = 0.7, kind = "roller", legs = true) {
  const grp = new THREE.Group(); scene.add(grp);
  for (let i = 1; i < pts.length; i++) {
    const [x1, z1] = pts[i - 1], [x2, z2] = pts[i];
    const len = Math.hypot(x2 - x1, z2 - z1); if (len < 0.01) continue;
    const g = new THREE.Group(); g.position.set((x1 + x2) / 2, 0, (z1 + z2) / 2); g.rotation.y = Math.atan2(x2 - x1, z2 - z1); grp.add(g);
    box(w + 0.12, 0.14, len + w, M.convFrame, 0, y - 0.09, 0, g);
    for (const s of [-1, 1]) box(0.05, 0.1, len + w, M.galv, s * (w / 2 + 0.06), y + 0.04, 0, g);
    if (legs) { const n = Math.floor(len / 1.8); for (let k = 0; k <= n; k++) for (const s of [-1, 1]) box(0.06, y - 0.15, 0.06, M.galv, s * w / 2, (y - 0.15) / 2, -len / 2 + k * 1.8, g); }
    if (kind === "belt") box(w, 0.02, len + w - 0.05, M.belt, 0, y, 0, g);
    else { const rg = new THREE.CylinderGeometry(0.04, 0.04, w, 10); rg.rotateZ(Math.PI / 2);
      const nr = Math.floor(len / 0.22); const im = new THREE.InstancedMesh(rg, M.roller, nr); const o = new THREE.Object3D();
      for (let k = 0; k < nr; k++) { o.position.set(0, y - 0.01, -len / 2 + k * 0.22 + 0.11); o.updateMatrix(); im.setMatrixAt(k, o.matrix); } g.add(im); }
  }
  return grp;
}
function polyLen(pts) { let s = 0; for (let i = 1; i < pts.length; i++) s += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1], pts[i][2] - pts[i - 1][2]); return s; }
function alongPts(pts, f) {
  const tot = polyLen(pts); if (tot < 1e-6) return pts[0]; let d = Math.max(0, Math.min(1, f)) * tot;
  for (let i = 1; i < pts.length; i++) { const a = pts[i - 1], b = pts[i]; const l = Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]);
    if (d <= l || i === pts.length - 1) { const u = l > 0 ? Math.min(1, d / l) : 1; return [a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u, a[2] + (b[2] - a[2]) * u]; } d -= l; }
  return pts[pts.length - 1];
}
const lerp3 = (a, b, f) => [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f, a[2] + (b[2] - a[2]) * f];
const ease = f => f < 0.5 ? 2 * f * f : 1 - Math.pow(-2 * f + 2, 2) / 2;
const clamp01 = f => Math.max(0, Math.min(1, f));
function findSeg(arr, t, key = 0) { let lo = 0, hi = arr.length - 1, ans = -1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (arr[m][key] <= t) { ans = m; lo = m + 1; } else hi = m - 1; } return ans; }
function shiftDay(t) { const h = (t % 86400) / 3600; return h >= 8 && h < 20; }

// =============================================================== 충전기
const chargers = [];
for (let c = 0; c < NC; c++) { const g = new THREE.Group(); g.position.set(51.0, 0, 8 + 1.6 * c); g.rotation.y = -Math.PI / 2; scene.add(g);
  box(0.9, 0.06, 0.9, M.dark, 0, 0.03, 0, g); rbox(0.25, 1.0, 0.18, M.robotDark, 0, 0.5, 0.45, g);
  const led = box(0.12, 0.12, 0.04, lampMat(0x22c55e), 0, 0.85, 0.36, g, false); tagAll(g, { kind: "charger", id: c }); chargers.push({ g, led }); }

// =============================================================== ④ 피킹 셀 + 레드 토트 순환 라인(분기 스퍼·드롭 슈트)
const PICK_WORKER = ZT("packing") === "pick_worker";
const stations = [];
const itemMat = () => mat(0xffffff, 0.55, 0.05);
const stName = i => BAG ? `PB-${String(i + 1).padStart(2, "0")} · ${P.stations[i].bag}` : `PK-${String(i + 1).padStart(2, "0")}`;
// 폴리백 크기(폭·두께·길이 m) — bag 규격 S 300×400 · M 380×500 · L 460×600 mm
const BAG_SC = [[0.30, 0.07, 0.40], [0.38, 0.10, 0.50], [0.46, 0.14, 0.60]];
const FUNNEL = x => [bgX(x), 1.62, BGZ];                       // 로봇이 상품을 떨어뜨리는 투입구
function autoBagger(g, x, bag) {                               // 오토배거(롤 폴리백 · 실링 · 송장 인쇄) — 아래 유리창으로 채워지는 폴리백이 보인다
  const bx = bgX(x), sz = BAG_SC["SML".indexOf(bag)] || BAG_SC[1];
  box(0.9, 0.06, 0.84, M.dark, bx, 0.03, BGZ, g);
  for (const dx of [-0.42, 0.42]) for (const dz of [-0.38, 0.38]) box(0.06, 1.0, 0.06, M.bagger, bx + dx, 0.5, BGZ + dz, g);
  box(0.9, 0.42, 0.84, M.bagger, bx, 1.2, BGZ, g);                                  // 실링·인쇄 헤드
  box(0.5, 0.06, 0.3, mat(0x111827, 0.3, 0.2), bx - 0.1, 1.43, BGZ + 0.3, g, false);     // 송장 프린터
  const fn = new THREE.Mesh(new THREE.CylinderGeometry(0.26, 0.13, 0.24, 20, 1, true), M.galv); fn.position.set(bx, 1.52, BGZ); fn.material.side = THREE.DoubleSide; g.add(fn);
  const roll = cyl(0.17, 0.62, M.polyLoad, bx, 1.6, BGZ - 0.32, g, 20); roll.rotation.z = Math.PI / 2;
  for (const dz of [-0.42, 0.42]) box(0.9, 0.95, 0.02, M.glass, bx, 0.5, BGZ + dz, g, false);
  const plate = box(0.5, 0.03, 0.62, M.galv, bx, 0.55, BGZ - 0.62, g); plate.rotation.x = -0.45;     // 배출 슈트 → 출고 컨베이어
  const open = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), M.polyOpen); open.visible = false; g.add(open);
  label(`오토배거 ${bag}`, bx, 2.05, BGZ, "mini");
  return { bx, sz, open };
}
for (let i = 0; i < NS; i++) {
  const x = stationX(i), g = new THREE.Group(); scene.add(g);
  box(2.3, 0.08, 1.4, M.dark, x, 0.04, -0.95, g);
  for (const sx of [-1.15, 1.15]) box(0.08, 2.4, 0.08, M.galv, x + sx, 1.2, -0.25, g);
  box(2.38, 0.08, 0.08, M.galv, x, 2.4, -0.25, g);
  box(2.3, 0.35, 0.05, M.steelBlue, x, 2.2, -0.25, g);
  for (const sx of [-1.25, 1.25]) box(0.05, 1.8, 2.2, M.fence, x + sx, 0.9, -1.75, g, false);
  let gate = null, bagr = null;
  if (BAG) bagr = autoBagger(g, x, P.stations[i].bag);
  else {   // 분기 스퍼(레드 토트 정지 위치) + 드롭 슈트
  conveyor([[x - 1.2, RED_Z], [x - 0.6, SPUR_Z], [x + 0.6, SPUR_Z], [x + 1.2, RED_Z]], CONV_Y, 0.5, "roller");
  const ch = new THREE.Group(); ch.position.set(x + 0.42, 1.36, -2.62); ch.rotation.x = 0.35; g.add(ch);
  box(0.36, 0.03, 0.62, M.galv, 0, 0, 0, ch); for (const s of [-1, 1]) box(0.02, 0.1, 0.62, M.galv, s * 0.18, 0.05, 0, ch);
  for (const s of [-1, 1]) box(0.03, 1.33, 0.03, M.galv, x + 0.42 + s * 0.16, 0.66, -2.35, g);
  gate = box(0.34, 0.12, 0.02, M.steelOrange, x + 0.42, 1.27, -2.93, g, false); }
  let arm = null, worker = null;
  if (PICK_WORKER) { worker = personMesh(g); worker.position.set(x, 0, -2.05); }
  else { box(0.7, 0.12, 0.7, M.dark, x, 0.06, -2.05, g); arm = placeArm(g, x - 0.15, -2.0, M.armBody, 1.0); arm.item.material = itemMat(); arm.item.scale.set(1.25, 1.3, 1.25); }
  const lamp = stackLight(g, x + 1.0, 2.4, -0.25);
  const lab = label(stName(i), x, 3.2, -1.2, "eq");
  tagAll(g, { kind: "station", id: i });
  stations.push({ g, x, arm, worker, lamp, lab, gate, bagr, picks: [], busy: false });
}
// 순환 본선(동행) · 스태커 · 반송선
const DESK_E = PLX(Math.max(0, NPL - 1));
if (BAG) {
  conveyor([[BAG_W, BAG_Z], [BAG_E, BAG_Z], [BAG_E, COL_Z]], CONV_Y, 0.6, "belt");
  label("④ 포장 셀 — AGV 블루 토트 → 피스피킹 로봇 → 오토배거(폴리백 실링·송장) → 폴리백 출고 컨베이어 (무인)", 24, 4.8, -4.6, "zone");
  label("폴리백 출고 컨베이어", BAG_E + 1.2, 2.0, -12, "mini");
} else {
conveyor([[LOOP_W - 1.6, RED_Z], [DESK_E, RED_Z]], CONV_Y, 0.6, "roller");
conveyor([[DESK_E, RET_Z], [LOOP_E + 1.2, RET_Z]], LOW_Y, 0.6, "belt", false);
conveyor([[LOOP_E + 1.2, RET_Z], [LOOP_E - 0.6, RET_Z]], (LOW_Y + CONV_Y) / 2, 0.6, "belt");
conveyor([[LOOP_E - 0.6, RET_Z], [LOOP_W - 1.6, RET_Z]], CONV_Y, 0.6, "belt");
conveyor([[LOOP_E - 2.2, RED_Z], [LOOP_E - 1.0, RET_Z]], CONV_Y, 0.5, "roller");      // 재순환 턴
(function stacker() { const g = new THREE.Group(); scene.add(g);
  box(2.2, 0.1, 2.6, M.dark, STK_X, 0.05, (RED_Z + RET_Z) / 2, g);
  for (const sx of [-1, 1]) for (const sz of [-1, 1]) box(0.08, 3.0, 0.08, M.galv, STK_X + sx * 1.05, 1.5, (RED_Z + RET_Z) / 2 + sz * 1.25, g);
  box(2.2, 0.08, 2.6, M.galv, STK_X, 3.0, (RED_Z + RET_Z) / 2, g);
  for (let c = 0; c < 2; c++) for (let h = 0; h < 7; h++) rbox(0.5, 0.3, 0.38, M.red, STK_X - 0.4 + c * 0.8, 0.3 + h * 0.31, (RED_Z + RET_Z) / 2, g, 0.03);
  box(2.2, 3.0, 0.03, M.glass, STK_X, 1.5, (RED_Z + RET_Z) / 2 - 1.3, g, false);
  label("레드 토트 스태커", STK_X, 3.5, (RED_Z + RET_Z) / 2, "mini"); })();
label("④ 피킹 셀 — AGV 블루 토트 → 피스피킹 → 드롭 슈트 → 레드 토트(주문 합포장)", 24, 4.8, -4.6, "zone");
}

// =============================================================== ④' 포장대
const desks = [];
for (let j = 0; j < NPL; j++) {
  const x = PLX(j);
  conveyor([[x, RED_Z], [x, -22.2]], CONV_Y, 0.6, "roller");
  conveyor([[x, -22.2], [x, RET_Z]], LOW_Y, 0.55, "belt", false);
  for (const s of [-1, 1]) conveyor([[x + s * 3.4, -6.4], [x + s * 3.4, COL_Z]], CONV_Y, 0.55, "belt");
}
for (let k = 0; k < ND; k++) {
  const d = desk(k), g = new THREE.Group(); scene.add(g);
  box(1.2, 0.06, 1.3, M.tableTop, d.x, 0.92, d.z, g);
  for (const [dx, dz] of [[-0.5, -0.55], [0.5, -0.55], [-0.5, 0.55], [0.5, 0.55]]) box(0.06, 0.9, 0.06, M.table, d.x + dx, 0.45, d.z + dz, g);
  box(0.05, 0.5, 0.05, M.table, d.x + d.side * 0.55, 1.2, d.z + 0.4, g);
  box(0.04, 0.32, 0.48, mat(0x111827, 0.3, 0.2), d.x + d.side * 0.55, 1.55, d.z + 0.4, g);
  for (let b = 0; b < 3; b++) box(0.32, 0.04, 0.42, M.cartonDark, d.x + d.side * 0.3, 0.97 + b * 0.04, d.z - 0.42, g);
  const w = personMesh(g); w.position.set(d.wx, 0, d.z); w.rotation.y = d.side > 0 ? -Math.PI / 2 : Math.PI / 2; w.visible = false;
  const bx = box(0.34, 0.24, 0.28, M.carton, d.x + d.side * 0.05, 1.07, d.z - 0.15, g); bx.visible = false;
  const it = box(0.16, 0.12, 0.14, itemMat(), d.x + d.side * 0.3, 1.01, d.z + 0.1, g); it.visible = false;
  tagAll(g, { kind: "desk", id: k });
  desks.push({ ...d, g, w, bx, it, recs: [], busy: false });
  if (k % 10 === 0) label(`포장대 ${k + 1}–${Math.min(k + 10, ND)}`, d.x, 2.4, d.z - 7.5, "mini");
}
if (!BAG) label("④' 포장대 — 작업자 검수 · 박스 포장", PLX(0) + 6, 4.5, -4.6, "zone");
const naTables = [];
for (let i = 0; i < NNA; i++) { const [x, z] = naPos(i), sd = naSide(i);
  box(0.9, 0.06, 1.4, M.tableTop, x, 0.92, z); box(0.8, 0.88, 1.3, M.table, x, 0.44, z);
  const it = BAG ? box(0.5, 0.1, 0.38, M.poly, x, 1.0, z) : box(0.3, 0.25, 0.35, M.carton, x, 1.08, z); it.visible = false;
  const rot = sd > 0 ? -Math.PI / 2 : Math.PI / 2;                     // 작업자는 바깥쪽에서 컨베이어를 향해 작업
  const w = personMesh(); w.position.set(x + sd * 0.85, 0, z); w.rotation.y = rot; w.visible = false; naTables.push({ x, z, it, w, rot }); }
for (let c = 0; c < NACOL; c++) conveyor([[naTX(c), -4.2], [naTX(c), COL_Z]], CONV_Y, 0.45, "belt");
if (NNA && BAG) {          // 예외 처리 구역: 울타리·바닥색으로 무인 구역과 분리
  const zMin = Math.min(...[...Array(NNA).keys()].map(i => naPos(i)[1]));
  const x0 = naTX(0) - 2.6, x1 = naTX(NACOL - 1) + 2.6, z1 = -3.3, z0 = zMin - 1.3;
  stripe((x0 + x1) / 2, (z0 + z1) / 2, x1 - x0, z1 - z0, mat(0xf3e3c3, 0.9, 0));
  for (const [cx, cz, w, d] of [[(x0 + x1) / 2, z1, x1 - x0, 0.05], [(x0 + x1) / 2, z0, x1 - x0, 0.05], [x0, (z0 + z1) / 2, 0.05, z1 - z0]])
    box(w, 1.4, d, M.fence, cx, 0.7, cz, scene, false);
  label(`④'' 예외 처리 구역 — 자동화 불가 주문(파손주의·3 kg 초과·대형)만 수작업 폴리백 포장 ${P.na_stations}대` + (NNA < P.na_stations ? ` (${NNA}대 표시)` : ""), (x0 + x1) / 2, 3.5, z1 - 0.4, "zone");
} else if (NNA) label(`④'' 수작업 포장 ${P.na_stations}대` + (NNA < P.na_stations ? ` (${NNA}대 표시)` : ""), NAX0 + 3, 3.5, -3.5, "zone");

// =============================================================== ⑤ 출고 컨베이어(집하 → 본선) · 버퍼 · 팔레타이징 · 랩핑
conveyor([[OUT_E, COL_Z], [BR_IN_X, COL_Z], [BR_IN_X, BR_EDGE_Z]], CONV_Y, 0.7, "roller");          // 집하 → 버퍼 투입
conveyor([[BR_OUT_X, BR_EDGE_Z], [BR_OUT_X, OUT_Z], [OUT_E, OUT_Z]], CONV_Y, 0.7, "roller");          // 버퍼 반출 → 출고 본선
// 출고 박스 버퍼 랙(멀티 레벨 셔틀 버퍼) — 처리 못 한 박스가 쌓이고 풀리는 곳
// 집하 컨베이어 → 투입 스파인(x=48, 북행) → 행별 투입 리프트(승강) → 층별 셔틀(가운데 통로) → 양옆 선반 칸
// 꺼낼 때: 셔틀 → 행별 반출 리프트(하강) → 반출 스파인(x=2.4, 남행) → 출고 본선
const brSlots = [], brLift = [], brShut = [];
(function boxBuffer() {
  const g = new THREE.Group(); scene.add(g);
  conveyor([[BR_IN_X, BR_EDGE_Z], [BR_IN_X, BR_ROWS[0]]], CONV_Y, 0.7, "roller");          // 투입 스파인
  conveyor([[BR_OUT_X, BR_ROWS[0]], [BR_OUT_X, BR_EDGE_Z]], CONV_Y, 0.7, "roller");        // 반출 스파인
  BR_ROWS.forEach((zc, ri) => {
    for (let x = BR_X0; x <= BR_X1 + 0.01; x += 2.5) for (const s of [-1, 1]) box(0.07, 3.0, 0.07, M.steelBlue, x, 1.5, zc + s * 0.82, g);
    for (let l = 0; l < BR_LV; l++) { for (const s of [-1, 1]) box(BR_X1 - BR_X0, 0.04, 0.5, M.steelOrange, (BR_X0 + BR_X1) / 2, brY(l) - 0.02, zc + s * BR_SZ, g, false);
      for (const s of [-1, 1]) box(BR_X1 - BR_X0 + 2.2, 0.03, 0.04, M.galv, (BR_X0 + BR_X1) / 2 + 0.5, brY(l) - 0.06, zc + s * 0.22, g, false);   // 셔틀 레일
      for (const s of [-1, 1]) for (let x = BR_X0 + 0.35; x < BR_X1 - 0.2; x += 0.6) brSlots.push([x, brY(l), zc + s * BR_SZ, ri, l]); }
    for (const [lx, sx] of [[BR_LIN, BR_IN_X], [BR_LOUT, BR_OUT_X]]) {                  // 리프트 타워 + 스파인 연결 이송대
      for (const dz of [-0.45, 0.45]) box(0.1, 3.3, 0.1, M.wrapper, lx + 0.4, 1.65, zc + dz, g);
      box(Math.abs(sx - lx) + 0.3, 0.06, 0.6, M.galv, (sx + lx) / 2, CONV_Y - 0.05, zc, g, false);
      const car = box(0.72, 0.06, 0.66, M.dark, lx, CONV_Y, zc, g); brLift.push({ car, x: lx, z: zc, ri, out: lx === BR_LOUT, iv: [] }); }
    for (let l = 0; l < BR_LV; l++) { const sh = box(0.62, 0.08, 0.5, M.robotDark, BR_X1, brY(l) - 0.02, zc, g); brShut.push({ sh, ri, l, z: zc, iv: [] }); }
  });
  label("투입 리프트", BR_LIN, 3.6, BR_ROWS[1], "mini"); label("반출 리프트", BR_LOUT, 3.6, BR_ROWS[1], "mini");
  let sd = 12345; const rnd = () => (sd = (sd * 16807) % 2147483647) / 2147483647;
  for (let i = brSlots.length - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); [brSlots[i], brSlots[j]] = [brSlots[j], brSlots[i]]; }
})();
const brLabel = label(BAG ? "출고 폴리백 버퍼" : "출고 박스 버퍼", (BR_X0 + BR_X1) / 2, 4.2, BR_ROWS[0] + 1.2, "zone");
const PAL_WORKER = ZT("sortation") === "pal_worker";
const pcells = [];
for (let k = 0; k < NP; k++) {
  const cx = cellX(k), g = new THREE.Group(); scene.add(g);
  const bl = BUFL(k), xa = armX(k, 0), pk = k < NPK;
  if (TOTE) {                                                                      // 분기 슈트 + 권역 출고 토트 랙
    const rs0 = routesOf(k), w = rs0.length * 0.95 + 0.3;
    box(w, 0.08, 0.62, M.galv, cx, 0.5, BUF_Z + 0.05, g); for (const s of [-1, 1]) box(0.06, 0.5, 0.5, M.galv, cx + s * (w / 2 - 0.05), 0.25, BUF_Z + 0.05, g);
    for (const r of rs0) { const [tx, , tz] = toteSpot(r);
      const ch = box(0.5, 0.03, 0.75, M.galv, tx, CONV_Y - 0.12, (OUT_Z + tz) / 2 - 0.05, g); ch.rotation.x = 0.55;
      box(0.6, 0.04, 0.4, M.oToteDark, tx, 0.56, tz, g);
      for (const [dx, dz, ww, dd] of [[0, -0.19, 0.6, 0.03], [0, 0.19, 0.6, 0.03], [-0.29, 0, 0.03, 0.4], [0.29, 0, 0.03, 0.4]]) box(ww, 0.3, dd, M.oTote, tx + dx, 0.71, tz + dz, g);
      label(`R${r + 1}`, tx, 1.15, tz + 0.1, "mini"); }
  } else {
  conveyor([[xa - bl - 0.9, OUT_Z], [xa - bl, BUF_Z], [xa - 0.2, BUF_Z]], CONV_Y, 0.6, "roller");
  box(0.08, 0.3, 0.7, M.steelOrange, xa + 0.05, CONV_Y + 0.15, BUF_Z, g);          // 버퍼 끝 스토퍼
  }
  box(0.9, 0.15, 0.9, M.dark, xa, 0.075, ARM_Z, g);
  let arm = null, worker = null, armB = null, lampB = null, labB = null;
  const mkPalArm = x => { const a = placeArm(g, x, ARM_Z, M.palArm, 1.75); a.item.material = TOTE ? M.oTote : BAG ? M.poly : M.carton; if (TOTE) a.item.scale.set(2.14, 1.83, 1.9); else if (BAG) a.item.scale.set(2.4, 0.9, 3.4); else a.item.scale.set(1.45, 1.6, 1.6); a.cup.scale.set(2.2, 1, 2.2); return a; };
  if (PAL_WORKER) { worker = personMesh(g); worker.position.set(xa, 0, ARM_Z); worker.rotation.y = Math.PI; }
  else arm = mkPalArm(xa);
  if (pk && !PAL_WORKER) { const xb = armX(k, 1);                                  // 피크 모듈: 투입 컨베이어 B + 로봇 B + 스테이션
    conveyor([[cx - 0.6, OUT_Z], [cx + 0.2, BUF_Z], [xb - 0.2, BUF_Z]], CONV_Y, 0.6, "roller");
    box(0.08, 0.3, 0.7, M.steelOrange, xb + 0.05, CONV_Y + 0.15, BUF_Z, g);
    box(0.9, 0.15, 0.9, M.dark, xb, 0.075, ARM_Z, g); armB = mkPalArm(xb);
    lampB = stackLight(g, xb + 0.55, 0.15, ARM_Z + 0.45);
    labB = label(`PAL-${String(k + 1).padStart(2, "0")}B · 피크 ${PK_H[0]}–${PK_H[1]}시`, xb, 3.4, ARM_Z, "mini"); }
  const rs = routesOf(k), half = Math.min(Math.max(pk ? 2.4 : 1.6, rs.length * (TOTE ? 0.7 : 0.8) + 0.4), (NP > 1 ? 78 / (NP - 1) : 9) / 2 - 0.15);
  for (const s of [-1, 1]) box(0.05, 2.0, 4.3, M.fence, cx + s * half, 1.0, -28.45, g, false);
  box(half * 2, 2.0, 0.05, M.fence, cx, 1.0, -30.6, g, false);
  for (const r of rs) { const [px, pz] = palSpot(r); box(1.25, 0.02, 1.05, mat(0x334155, 0.9, 0), px, 0.012, pz, g, false); label(`R${r + 1}`, px, 0.35, pz + 0.75, "mini"); }
  const lamp = stackLight(g, cx + half - 0.1, 2.0, -26.4);
  const lab = label(TOTE ? `PAL-${String(k + 1).padStart(2, "0")} · 토트 팔레타이저 · R${rs[0] + 1}~R${rs[rs.length - 1] + 1}` : `PAL-${String(k + 1).padStart(2, "0")}`, cx, 3.8, ARM_Z, "eq");
  tagAll(g, { kind: "pal", id: k });
  pcells.push({ g, cx, xa, arm, worker, lamp, lab, armB, lampB, labB, busy: false });
}
const wrappers = [];
for (let w = 0; w < NW; w++) { const x = wrapX(w), g = new THREE.Group(); scene.add(g);
  cyl(1.0, 0.08, M.dark, x, 0.04, WRAP_Z, g, 32); box(0.35, 2.6, 0.35, M.wrapper, x + 1.4, 1.3, WRAP_Z, g);
  const car = box(0.3, 0.5, 0.25, M.galv, x + 1.2, 0.6, WRAP_Z, g); cyl(0.08, 0.45, M.film, x + 1.05, 0.6, WRAP_Z, g);
  const lamp = stackLight(g, x + 1.4, 2.6, WRAP_Z); label(`WRAP-${w + 1}`, x, 3.2, WRAP_Z, "mini"); wrappers.push({ x, car, lamp, busy: false }); }
label(TOTE ? "⑤ 출고 처리 — 폴리백 소터 → 권역 출고 토트 → 토트 팔레타이징 · 랩핑" : "⑤ 출고 처리 — 출고 컨베이어 · 셀 버퍼 · 로봇 팔레타이징(권역별) · 랩핑", 45, 5.0, -24.5, "zone");

// =============================================================== ⑥ 출고 도크 · 트럭
const trailerOut = M.trailer.clone(); trailerOut.transparent = true; trailerOut.opacity = 0.38; trailerOut.depthWrite = false;
function truck(parent, see = false) {        // see: 출고 트럭 — 적재칸을 반투명으로 그려 실린 팔레트가 보이게
  const g = new THREE.Group(); parent.add(g);
  rbox(2.5, 2.8, 12, see ? trailerOut : M.trailer, 0, 2.0, -6.5, g, 0.06); box(2.5, 0.25, 12, M.dark, 0, 0.55, -6.5, g);
  for (const z of [-10.5, -11.8]) for (const s of [-1, 1]) cyl(0.45, 0.35, M.tire, s * 1.05, 0.45, z, g, 18).rotation.z = Math.PI / 2;
  rbox(2.5, 2.5, 2.4, M.cab, 0, 1.65, -14.0, g, 0.12); box(2.3, 0.9, 0.05, M.glass, 0, 2.25, -15.22, g, false);
  for (const s of [-1, 1]) cyl(0.5, 0.35, M.tire, s * 1.05, 0.5, -14.3, g, 18).rotation.z = Math.PI / 2;
  return { g };
}
const outDocks = [];
for (let d = 0; d < D_OUT; d++) { const x = outDockX(d);
  box(3.0, 0.05, 2.4, M.dark, x, 0.03, SOUTH + 1.3); box(3.4, 3.6, 0.3, M.galv, x, 4.6, SOUTH);
  const door = box(3.0, 3.0, 0.08, mat(0x9aa4ae, 0.5, 0.6), x, 2.6, SOUTH - 0.05); door.visible = false;
  const tg = new THREE.Group(); tg.position.set(x, 0, SOUTH - 0.4); scene.add(tg); truck(tg, true);
  const lamp = stackLight(scene, x + 1.8, 1.0, SOUTH + 0.6); label(`OB-D${d + 1}`, x, 3.0, SOUTH + 1.0, "eq");
  outDocks.push({ x, tg, door, lamp }); }
label("⑥ 출고 — 팔레트 AMR 상차 · 출차", 45, 6, SOUTH - 3, "zone");

// =============================================================== ① 입고 도크 · ② 디팔레타이저 · 소분 셀
const inDocks = [];
for (let d = 0; d < D_IN; d++) { const z = inDockZ(d);
  box(2.4, 0.05, 3.0, M.dark, WEST + 1.3, 0.03, z); box(0.3, 3.6, 3.4, M.galv, WEST, 4.6, z);
  const tg = new THREE.Group(); tg.position.set(WEST - 0.4, 0, z); tg.rotation.y = Math.PI / 2; scene.add(tg); truck(tg);
  const lamp = stackLight(scene, WEST + 0.6, 1.0, z + 1.8); label(`IB-D${d + 1}`, WEST + 1.5, 3.0, z, "eq");
  inDocks.push({ z, tg, lamp }); }
label("① 입고 — 트럭 · 팔레트 AMR 하역", WEST + 7, 6, inDockZ(D_IN - 1) + 6, "zone");
const DEC_WORKER = ZT("decant") === "worker_cell";
const depals = [];
for (let l = 0; l < L; l++) { const z = depalZ(l), g = new THREE.Group(); scene.add(g);
  box(1.4, 0.1, 1.4, M.dark, -23.6, 0.05, z, g);
  box(0.9, 0.15, 0.9, M.dark, -21.6, 0.075, z + 1.4, g);
  const arm = placeArm(g, -21.6, z + 1.4, M.palArm, 1.6);
  for (const s of [-1, 1]) box(3.6, 2.0, 0.05, M.fence, -22.6, 1.0, z + s * 2.6 + 0.4, g, false);
  const lamp = stackLight(g, -20.6, 2.0, z + 2.2); label(`DEPAL-${l + 1}`, -22.4, 3.6, z + 1.2, "eq");
  conveyor([[-20.4, z], [-5.4, z]], CONV_Y, 0.6, "roller");
  tagAll(g, { kind: "depal", id: l });
  depals.push({ z, arm, lamp, busy: false }); }
const DIS_Y = 2.9;
for (let l = 0; l < L; l++) { const z = depalZ(l); conveyor([[-5.4, z], [-4.6, z]], CONV_Y, 0.7, "roller");
  box(0.7, DIS_Y - CONV_Y, 0.7, M.convFrame, -4.6, (DIS_Y + CONV_Y) / 2, z); }
conveyor([[-4.6, depalZ(0)], [-4.6, 72]], DIS_Y, 0.6, "belt", false);
for (let z = depalZ(0); z <= 72; z += 4) for (const s of [-1, 1]) box(0.06, DIS_Y - 0.15, 0.06, M.galv, -4.6 + s * 0.3, (DIS_Y - 0.15) / 2, z);
box(2.4, 2.4, 2.4, M.baler, -4.6, 1.2, 74.5); label("빈 케이스 배출 (상부 라인 → 압축기)", -4.6, 3.4, 74.5, "mini");
const cells = [];
for (let g_ = 0; g_ < NDC; g_++) { const c = cellOf(g_), g = new THREE.Group(); scene.add(g);
  box(1.1, 0.06, 1.1, M.dark, c.x, 0.03, c.pz, g);
  let arm = null, worker = null;
  if (DEC_WORKER) { worker = personMesh(g); worker.position.set(c.x, 0, c.az); worker.rotation.y = c.side > 0 ? Math.PI : 0; }
  else { box(0.7, 0.12, 0.7, M.dark, c.x, 0.06, c.az, g); arm = placeArm(g, c.x, c.az, M.armBody, 1.0); }
  box(0.05, 1.6, 2.6, M.fence, c.x - 1.2, 0.8, c.z + c.side * 1.6, g, false);
  box(0.55, 0.05, 0.5, M.tableTop, c.x, 0.86, c.z + c.side * 0.65, g); box(0.5, 0.84, 0.06, M.table, c.x, 0.42, c.z + c.side * 0.85, g);
  const lamp = stackLight(g, c.x + 1.0, 1.6, c.az);
  label(`DC-${String(g_ + 1).padStart(2, "0")}`, c.x, 2.4, c.pz, "mini");
  tagAll(g, { kind: "cell", id: g_ });
  cells.push({ ...c, g, arm, worker, lamp, busy: false }); }
label("② 입고 처리 — 디팔레타이징 → 디캡·피스피킹 → AGV 블루 토트", -14, 5.0, depalZ(0) - 4.5, "zone");

// =============================================================== 이동 개체 (인스턴스)
const rbBody = new THREE.InstancedMesh(new RoundedBoxGeometry(0.62, 0.42, 0.66, 2, 0.05), M.robot, NR);
const rbBase = new THREE.InstancedMesh(new THREE.BoxGeometry(0.66, 0.12, 0.7), M.robotDark, NR);
const rbTote = new THREE.InstancedMesh(new RoundedBoxGeometry(0.5, 0.3, 0.6, 2, 0.03), M.blue, NR);
const rbLed = new THREE.InstancedMesh(new THREE.BoxGeometry(0.5, 0.05, 0.02), new THREE.MeshBasicMaterial({ color: 0xffffff }), NR);
for (const im of [rbBody, rbBase, rbTote]) { im.castShadow = true; im.receiveShadow = true; scene.add(im); }
scene.add(rbLed);
const LED = { fetch: 0x3b82f6, to_cell: 0xa855f7, cellwait: 0xd946ef, store: 0x8b5cf6, queue: 0xf59e0b, dock: 0x22c55e, ret: 0x06b6d4, charge: 0x94a3b8, chq: 0xef4444, idle: 0xe5e7eb };
const KN = { fetch: "반출(피킹 셀로)", to_cell: "소분셀 이동(빈 토트)", cellwait: "소분셀 토트 채움", store: "적치(채운 토트)",
  queue: "피킹셀 대기", dock: "도킹(피킹 중)", ret: "반납", charge: "충전", chq: "충전대기", idle: "유휴" };
const MAXI = 4000;
const redIM = new THREE.InstancedMesh(new RoundedBoxGeometry(0.5, 0.3, 0.38, 2, 0.03), M.red, 1500); redIM.castShadow = true; scene.add(redIM);
const boxIM = new THREE.InstancedMesh(BAG ? new RoundedBoxGeometry(1, 1, 1, 2, 0.3) : new THREE.BoxGeometry(1, 1, 1), BAG ? M.poly : M.carton, MAXI); boxIM.castShadow = true; scene.add(boxIM);
const caseIM = new THREE.InstancedMesh(new THREE.BoxGeometry(0.42, 0.32, 0.34), M.carton, 600); caseIM.castShadow = true; scene.add(caseIM);
const palIM = new THREE.InstancedMesh(new THREE.BoxGeometry(1.2, 0.14, 1.0), M.pallet, 400); palIM.castShadow = true; scene.add(palIM);
const loadIM = new THREE.InstancedMesh(new THREE.BoxGeometry(1.0, 1, 0.9), TOTE ? M.oTote : BAG ? M.polyLoad : M.carton, 400); loadIM.castShadow = true; scene.add(loadIM);
const filmIM = new THREE.InstancedMesh(new THREE.BoxGeometry(1.06, 1, 0.96), M.film, 300); scene.add(filmIM);
const amrIM = new THREE.InstancedMesh(new RoundedBoxGeometry(1.25, 0.28, 1.05, 2, 0.06), M.amr, 200); amrIM.castShadow = true; scene.add(amrIM);
for (const im of [rbBody, rbBase, rbTote, rbLed, redIM, boxIM, caseIM, palIM, loadIM, filmIM, amrIM]) im.frustumCulled = false;
const tmp = new THREE.Object3D(), col = new THREE.Color();
function put(im, k, x, y, z, sx = 1, sy = 1, sz = 1, ry = 0) { if (k >= im.instanceMatrix.count) return; tmp.position.set(x, y, z); tmp.rotation.set(0, ry, 0); tmp.scale.set(sx, sy, sz); tmp.updateMatrix(); im.setMatrixAt(k, tmp.matrix); }
function done(im, n) { im.count = Math.min(n, im.instanceMatrix.count); im.instanceMatrix.needsUpdate = true; if (im.instanceColor) im.instanceColor.needsUpdate = true; }
function forkliftMesh() { const g = new THREE.Group(); scene.add(g);
  rbox(1.1, 0.9, 1.8, M.forklift, 0, 0.65, 0, g, 0.08); box(1.0, 0.08, 1.2, M.dark, 0, 2.1, 0.1, g);
  for (const s of [-1, 1]) box(0.06, 2.2, 0.06, M.dark, s * 0.4, 1.1, 1.0, g);
  for (const s of [-1, 1]) box(0.1, 0.05, 1.1, M.dark, s * 0.3, 0.12, 1.55, g);
  const drv = personMesh(g); drv.position.set(0, 0.6, -0.2); return g; }
const FORK_IN = ZT("inbound") === "forklift", FORK_OUT = ZT("shipping") === "forklift";
const forkPool = []; for (let i = 0; i < 30; i++) { const f = forkliftMesh(); f.visible = false; forkPool.push(f); }
let amrN = 0, palN = 0, loadN = 0, filmN = 0, forkN = 0, boxN2 = 0;
const boxIM2 = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), M.poly, 64); scene.add(boxIM2);   // 출고 토트 안 폴리백(채움)
function carrier(x, z, ry, fork) {   // 팔레트 운반체(AMR 또는 지게차) — 팔레트 바닥 높이 반환
  if (fork) { if (forkN < forkPool.length) { const f = forkPool[forkN++]; f.visible = true; f.position.set(x - Math.sin(ry) * 1.5, 0, z - Math.cos(ry) * 1.5); f.rotation.y = ry; } return 0.2; }
  put(amrIM, amrN++, x, 0.16, z, 1, 1, 1, ry); return 0.3;
}
function pallet(x, y, z, h, wrapped = false, ry = 0) {
  put(palIM, palN++, x, y + 0.07, z, 1, 1, 1, ry);
  if (h > 0.02) { put(loadIM, loadN++, x, y + 0.14 + h / 2, z, 1, h, 1, ry); if (wrapped) put(filmIM, filmN++, x, y + 0.14 + h / 2, z, 1, h + 0.04, 1, ry); }
}

// =============================================================== 궤적 준비
const byKind = k => TR[k] || [];
const pools = {}; for (const p of byKind("pool")) (pools[p[2]] = pools[p[2]] || []).push(p);
for (const k in pools) pools[k].sort((a, b) => a[0] - b[0]);
const poolsLike = pre => Object.keys(pools).filter(k => k.startsWith(pre)).sort();
const byTag = name => { const m = new Map(); for (const p of pools[name] || []) m.set(p[4], p); return m; };
const rseg = Array.from({ length: NR }, () => []);
for (const s of byKind("r")) if (rseg[s[2]]) rseg[s[2]].push(s);
rseg.forEach(a => a.sort((p, q) => p[0] - q[0]));
const rInit = P.tr_init.length ? P.tr_init : Array.from({ length: NR }, (_, r) => [1, r % NS, 0, 0]);
for (const p of byKind("pick")) if (stations[p[2]]) stations[p[2]].picks.push(p);
stations.forEach(s => s.picks.sort((a, b) => a[0] - b[0]));
const packRec = byTag("포장대");
for (const p of pools["포장대"] || []) if (desks[p[3]]) desks[p[3]].recs.push(p);
// --- 박스
const BOX_EQ_ = [1, 1.5, 2.5];
const palRec = new Map(); for (const k of poolsLike("팔레타이저")) for (const p of pools[k]) palRec.set(p[4], p);
const chuteRec = new Map(); for (const c of byKind("chute")) chuteRec.set(c[2], c);
const routeOfO = o => chuteRec.has(o) ? chuteRec.get(o)[3] : routeOf(o);
// 토트 흐름: 분류 슈트 작업(주문별), 출고 토트 마감(otote), 팔레트 적층(tplace)
const chuteP = new Map(); for (const k of poolsLike("분류 슈트")) for (const p of pools[k]) chuteP.set(p[4], p);
const toteInfo = new Map(); for (const o of byKind("otote")) toteInfo.set(o[2], { t: o[0], route: o[3], n: o[5], eq: o[6], pid: o[7] });
const toteFillByRoute = Array.from({ length: R_ROUTES }, () => []);       // [t, toteId, 누적 S 환산]
if (TOTE) { const cum = new Map(); for (const c of byKind("chute").slice().sort((a, b) => a[0] - b[0])) { const a = toteFillByRoute[c[3]]; if (!a) continue;
  const v = (cum.get(c[4]) || 0) + (BOX_EQ_[c[5]] || 1); cum.set(c[4], v); a.push([c[0], c[4], v]); } }
const tplaceByRoute = Array.from({ length: R_ROUTES }, () => []); for (const c of byKind("tplace")) if (tplaceByRoute[c[3]]) tplaceByRoute[c[3]].push(c);
tplaceByRoute.forEach(a => a.sort((p, q) => p[0] - q[0]));
const BOX_SC = BAG ? BAG_SC : [[0.34, 0.22, 0.28], [0.42, 0.28, 0.34], [0.54, 0.36, 0.42]];
// --- 팔레트
const cageClose = new Map(); for (const c of byKind("cage")) cageClose.set(c[2], c);
const wrapRec = byTag("케이지 이송"), loadRec = byTag("상차");
const chutesByRoute = Array.from({ length: R_ROUTES }, () => []);
for (const c of byKind("chute")) if (chutesByRoute[c[3]]) chutesByRoute[c[3]].push(c);
chutesByRoute.forEach(a => a.sort((p, q) => p[0] - q[0]));
const closed = [...cageClose.values()].map(c => ({ id: c[2], route: c[3], tc: c[0], eq: c[5], wr: wrapRec.get(c[2]), ld: loadRec.get(c[2]) }));
for (const [id, p] of wrapRec) if (!cageClose.has(id)) closed.push({ id, route: -1, tc: p[0] - 30, eq: P.cage_capacity, wr: p, ld: loadRec.get(id) });
for (const [id, p] of loadRec) if (!cageClose.has(id) && !wrapRec.has(id)) closed.push({ id, route: -1, tc: p[0] - 300, eq: P.cage_capacity, wr: null, ld: p });
// 출고 트럭: 도크별로 상차된 팔레트를 트럭(TRUCK_CAP 팔레트)에 순서대로 싣고, 다 차면(또는 다음 출차분이 오면) 바로 출차한다.
// 다음 트럭은 앞 트럭이 빠진 뒤 도크에 붙는다 — 트럭이 없는 동안 상차는 잠시 늦춰 보여 준다(dl).
const TRUCK_CAP = 12, TRUCK_SWAP = 90;
const nextDep = t => { for (const d of P.departures) if (d >= t) return d; return t + 6 * 3600; };
const outTrucks = [];                                   // { dk, arr, dep, list }
(function planTrucks() {
  const byDock = new Map();
  for (const c of closed) { if (!c.ld) continue; c.dk = (c.route >= 0 ? c.route : (c.id % R_ROUTES)) % D_OUT;
    if (!byDock.has(c.dk)) byDock.set(c.dk, []); byDock.get(c.dk).push(c); }
  for (const [dk, a] of byDock) { a.sort((p, q) => p.ld[0] - q.ld[0]); let tr = null, prevDep = -1e18;
    const close = (nextC) => { const last = tr.list[tr.list.length - 1].dl[1];
      tr.dep = tr.list.length >= TRUCK_CAP || nextC ? last + 40 : Math.max(last + 40, tr.wave); prevDep = tr.dep; tr = null; };
    for (let i = 0; i < a.length; i++) { const c = a[i], wave = nextDep(c.ld[1]);
      if (tr && (tr.list.length >= TRUCK_CAP || wave !== tr.wave)) close(c);
      if (!tr) { tr = { dk, arr: Math.max(prevDep + TRUCK_SWAP, c.ld[0] - 240), dep: 0, wave, list: [] }; outTrucks.push(tr); }
      const d0 = Math.max(c.ld[0], tr.arr + 20); c.dl = [d0, d0 + Math.max(20, c.ld[1] - c.ld[0])]; c.truck = tr; c.slot = tr.list.length; tr.list.push(c); }
    if (tr) close(null); }
})();
const BOX_EQ = [1, 1.5, 2.5];
// --- 입고
const trucksIn = byKind("truck").map(t => ({ id: t[2], dock: t[3], n: t[4], t: t[0] }));
const palletsIn = new Map(byKind("pallet").map(p => [p[2], { dock: p[3], truck: p[4], t: p[0] }]));
const unloadRec = byTag("하역");
const depalRecs = {}; for (const k of poolsLike("디팔레타이저")) for (const p of pools[k]) (depalRecs[p[4]] = depalRecs[p[4]] || []).push(p);
for (const k in depalRecs) depalRecs[k].sort((a, b) => a[0] - b[0]);
const pidSet = new Set([...palletsIn.keys(), ...unloadRec.keys(), ...Object.keys(depalRecs).map(Number)]);
const inPallets = [...pidSet].sort((a, b) => a - b).map(pid => { const pi = palletsIn.get(pid); const u = unloadRec.get(pid); const ds = depalRecs[pid] || [];
  const complete = u ? ds.length >= P.cases_per_pallet : ds.length > 0;
  return { pid, line: pid % L, dock: pi ? pi.dock : (u ? 0 : 0), tArr: pi ? pi.t : null, truck: pi ? pi.truck : -1, u, ds,
    tEnd: complete ? ds[ds.length - 1][0] : W1 + 1 }; });
const truckEnd = new Map(); for (const p of inPallets) if (p.truck >= 0) truckEnd.set(p.truck, Math.max(truckEnd.get(p.truck) || 0, p.u ? p.u[0] + (p.u[1] - p.u[0]) * 0.45 : W1 + 1));
const caseRecs = []; for (const k of poolsLike("소분 셀 라인")) { const l = +k.replace("소분 셀 라인", "") - 1; for (const p of pools[k]) caseRecs.push({ l, s: p[0], e: p[1], cell: l + p[3] * L, tin: p[5] }); }
caseRecs.sort((a, b) => a.tin - b.tin);
const cellBusy = Array.from({ length: NDC }, () => []); for (const c of caseRecs) if (cellBusy[c.cell]) cellBusy[c.cell].push(c);
cellBusy.forEach(a => a.sort((p, q) => p.s - q.s));

// =============================================================== 컨베이어 축적 마이크로 시뮬레이션
// 토트·박스·케이스는 레인(폴리라인) 위 1차원 위치로 움직이며 앞 개체와 최소 간격을 유지한다(추월·겹침 없음).
// 합류는 합류점 앞뒤가 비었을 때만, 정지·분기·출발은 모델의 처리 시각(피킹 완료·포장 시작/종료·팔레타이징)에 맞춘다.
const LANES = [];
class Lane {
  constructor(pts, v, gap) { this.id = LANES.length; LANES.push(this); this.pts = pts; this.v = v; this.gap = gap; this.items = [];
    this.cum = [0]; for (let i = 1; i < pts.length; i++) this.cum.push(this.cum[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1], pts[i][2] - pts[i - 1][2]));
    this.len = this.cum[this.cum.length - 1]; }
  seg(d) { const c = this.cum; let i = 1; while (i < c.length - 1 && c[i] < d) i++; return i; }
  pos(d) { const p = this.pts; if (d <= 0) return p[0]; if (d >= this.len) return p[p.length - 1];
    const i = this.seg(d), c = this.cum; return lerp3(p[i - 1], p[i], (d - c[i - 1]) / Math.max(1e-9, c[i] - c[i - 1])); }
  dir(d) { const p = this.pts, i = this.seg(d); return Math.atan2(p[i][0] - p[i - 1][0], p[i][2] - p[i - 1][2]); }
  at(x, z) { let best = 0, bd = 1e18; for (let i = 1; i < this.pts.length; i++) { const a = this.pts[i - 1], b = this.pts[i];
      const dx = b[0] - a[0], dz = b[2] - a[2], L2 = dx * dx + dz * dz || 1e-9; const u = clamp01(((x - a[0]) * dx + (z - a[2]) * dz) / L2);
      const e = Math.hypot(a[0] + dx * u - x, a[2] + dz * u - z); if (e < bd - 1e-9) { bd = e; best = this.cum[i - 1] + u * (this.cum[i] - this.cum[i - 1]); } }
    return best; }
  free(d0, gap = this.gap, self = null) { for (const o of this.items) if (o !== self && Math.abs(o.d - d0) < gap) return false; return true; }
}
// 이동 개체: 레인 구간(lane,d0,d1) 또는 레인 밖 이동(off) 구간의 연속. 레인 위에서는 앞 개체(진행 방향 기준)를 추월하지 못한다.
const DT = 0.25, V_OFF = 1.0, FORCE_AFTER = 25;
const items = [], OFFS = new Set();
const untilOf = (leg, it) => typeof leg.until === "function" ? leg.until(it) : (leg.until ?? -1e18);
function mkItem(kind, tReady, legs, extra = {}) { const it = { kind, tReady, legs, k: -1, lane: null, d: 0, vel: -1, p: null, offEnd: 0, arr: -1, kill: false, blockT: -1, reqK: -1,
    kt: [], kc: [], ka: [], kb: [], kz: [], st: [], tote: [], tFirst: 1e18, tLast: -1e18, done: false, ...extra }; items.push(it); return it; }
function kf(it, t, code, a, b = 0, z = 0) { it.kt.push(t); it.kc.push(code); it.ka.push(a); it.kb.push(b); it.kz.push(z);
  if (code !== -2) { it.tFirst = Math.min(it.tFirst, t); it.tLast = Math.max(it.tLast, t); } }
function leaveLane(it, t) { const a = it.lane.items; a.splice(a.indexOf(it), 1); kf(it, t, it.lane.id, it.d); const p = it.lane.pos(it.d); it.lane = null; return p; }
function finish(it, t) { if (it.lane) leaveLane(it, t); else if (it.p) kf(it, t, -1, ...it.p);
  kf(it, t, -2, 0); it.done = true; OFFS.delete(it); if (it.onDone) it.onDone(it, t); }
function enterLeg(it, t, force = false) {            // 다음 구간 진입 시도 → 성공 여부
  const nx = it.legs[it.k + 1];
  if (!nx) { finish(it, t); return true; }
  if (nx.req && it.reqK !== it.k + 1) { it.reqK = it.k + 1; nx.req(it, t); }
  if (!force && nx.check && !nx.check(it, t)) return fail(it, t);
  if (nx.lane) {
    const same = it.lane === nx.lane && Math.abs(it.d - nx.d0) < 0.05;
    if (!same) {
      if (!force && !nx.lane.free(nx.d0, nx.lane.gap, it)) return fail(it, t);
      const cur = it.legs[it.k]; if (cur && cur.onLeave) cur.onLeave(it, t);
      if (it.lane) leaveLane(it, t); else if (it.p) kf(it, t, -1, ...it.p);
      it.lane = nx.lane; it.d = nx.d0; nx.lane.items.push(it); kf(it, t, it.lane.id, it.d); it.vel = -1; it.p = null; OFFS.delete(it);
    } else { const cur = it.legs[it.k]; if (cur && cur.onLeave) cur.onLeave(it, t); }
  } else {                           // 레인 밖 위치(포장대·소분 테이블·스태커·포트·랙 승강)
    const cur = it.legs[it.k]; if (cur && cur.onLeave) cur.onLeave(it, t);
    let from = it.p; if (it.lane) from = leaveLane(it, t);
    if (nx.hide) { if (from) kf(it, t, -1, ...from); kf(it, t, -2, 0); it.p = null; it.offEnd = t; }
    else { from = from || nx.off; kf(it, t, -1, ...from); const dur = Math.hypot(nx.off[0] - from[0], nx.off[1] - from[1], nx.off[2] - from[2]) / (nx.v || V_OFF);
      kf(it, t + dur, -1, ...nx.off); it.p = nx.off; it.offEnd = t + dur + (nx.hold || 0); }
    OFFS.add(it);
  }
  if (nx.onEnter) nx.onEnter(it, t);
  if (nx.kind) it.st.push([t, nx.kind]);
  if (nx.tote !== undefined) it.tote.push([t + (nx.toteDelay || 0), nx.tote]);
  it.k++; it.arr = -1; it.blockT = -1; return true;
}
function fail(it, t) { if (it.blockT < 0) it.blockT = t; return false; }
function tryNext(it, t) { if (enterLeg(it, t)) return true; const nx = it.legs[it.k + 1]; if (nx && nx.noForce) return false; if (it.blockT >= 0 && t - it.blockT > FORCE_AFTER) return enterLeg(it, t, true); return false; }
function stepLane(lane, t) {
  const a = lane.items; if (!a.length) return;
  const s = a.slice().sort((p, q) => p.d - q.d), n = s.length;
  const order = []; for (let i = n - 1; i >= 0; i--) if (s[i].legs[s[i].k].d1 >= s[i].legs[s[i].k].d0) order.push(i);
  for (let i = 0; i < n; i++) if (s[i].legs[s[i].k].d1 < s[i].legs[s[i].k].d0) order.push(i);
  for (const i of order) {
    const it = s[i]; if (it.lane !== lane || it.ghost) continue;
    const leg = it.legs[it.k], dir = leg.d1 >= leg.d0 ? 1 : -1;
    let lead = null; for (let j = i + dir; j >= 0 && j < n; j += dir) if (s[j].lane === lane) { lead = s[j]; break; }
    const v = lane.v * (leg.due !== undefined && t > leg.due ? 1.5 : 1);
    let nd;
    if (dir > 0) { let lim = leg.d1; if (lead) lim = Math.min(lim, lead.d - lane.gap); nd = Math.max(it.d, Math.min(it.d + v * DT, lim)); }
    else { let lim = leg.d1; if (lead) lim = Math.max(lim, lead.d + lane.gap); nd = Math.min(it.d, Math.max(it.d - v * DT, lim)); }
    const vel = (nd - it.d) / DT;
    if (Math.abs(vel - it.vel) > 1e-4) { kf(it, t, lane.id, it.d); it.vel = vel; }
    it.d = nd;
    const atEnd = dir > 0 ? it.d >= leg.d1 - 1e-6 : it.d <= leg.d1 + 1e-6;
    if (!atEnd && !(leg.anyExit && t + DT >= untilOf(leg, it))) continue;
    if (atEnd && it.arr < 0) { it.arr = t + DT; if (leg.onArrive) leg.onArrive(it, it.arr); }
    if (it.kill) { finish(it, t + DT); continue; }
    if (leg.until === Infinity) continue;
    if (t + DT >= untilOf(leg, it) && (!atEnd || t + DT >= it.arr + (leg.dwell || 0))) tryNext(it, t + DT);
  }
}
function runFlow(events) {
  const pend = items.filter(it => it.tReady < W1).sort((a, b) => a.tReady - b.tReady); let pi = 0, ei = 0;
  const waiting = []; events.sort((a, b) => a.t - b.t);
  for (let t = SIM0; t <= W1 + 1; t += DT) {
    while (pi < pend.length && pend[pi].tReady <= t) { const it = pend[pi++]; it.p = it.p0 || null; waiting.push(it); }
    while (ei < events.length && events[ei].t <= t) events[ei++].fn(t);
    for (let w = 0; w < waiting.length; w++) { const it = waiting[w]; if (tryNext(it, t)) { waiting.splice(w, 1); w--; } }
    for (const lane of LANES) stepLane(lane, t);
    for (const it of [...OFFS]) { if (it.done || it.lane) { OFFS.delete(it); continue; }
      const leg = it.legs[it.k]; if (t >= it.offEnd && t >= untilOf(leg, it)) tryNext(it, t); }
  }
  for (const it of items) { if (it.lane) kf(it, W1 + 2, it.lane.id, it.d); else if (it.p && !it.done) kf(it, W1 + 2, -1, ...it.p); }
}
function itemPos(it, t) {
  if (t < it.tFirst || t > it.tLast) return null;
  const kt = it.kt; let lo = 0, hi = kt.length - 1, i = -1; while (lo <= hi) { const m = (lo + hi) >> 1; if (kt[m] <= t) { i = m; lo = m + 1; } else hi = m - 1; }
  if (i < 0) return null; const c = it.kc[i]; if (c === -2) return null;
  const j = i + 1 < kt.length && it.kc[i + 1] === c ? i + 1 : -1;
  const u = j > 0 ? clamp01((t - kt[i]) / Math.max(1e-6, kt[j] - kt[i])) : 0;
  if (c >= 0) { const d = j > 0 ? it.ka[i] + (it.ka[j] - it.ka[i]) * u : it.ka[i]; const ln = LANES[c], p = ln.pos(d); return [p[0], p[1], p[2], ln.dir(d)]; }
  const p0 = [it.ka[i], it.kb[i], it.kz[i]]; return j < 0 ? [...p0, Math.PI / 2] : [...lerp3(p0, [it.ka[j], it.kb[j], it.kz[j]], u), Math.PI / 2];
}
const lastAt = (arr, t, def) => { let lo = 0, hi = arr.length - 1, a = -1; while (lo <= hi) { const m = (lo + hi) >> 1; if (arr[m][0] <= t) { a = m; lo = m + 1; } else hi = m - 1; } return a < 0 ? def : arr[a][1]; };

// ---------------------------------------------------------------- 레인 정의
const MAIN = new Lane([[LOOP_W - 1.6, 1.0, RED_Z], [DESK_E, 1.0, RED_Z]], 1.5, 0.62);
const dMain = x => x - (LOOP_W - 1.6);
const SP = stations.map(st => new Lane([[st.x - 1.2, 1.0, RED_Z], [st.x - 0.6, 1.0, SPUR_Z], [st.x + 0.6, 1.0, SPUR_Z], [st.x + 1.2, 1.0, RED_Z]], 0.8, 0.6));
const SP_PICK = SP.map((ln, i) => ln.at(stations[i].x + 0.42, SPUR_Z));
const DROP = [...Array(NPL).keys()].map(j => new Lane([[PLX(j), 1.0, RED_Z], [PLX(j), 1.0, -22.2]], 1.0, 0.62));
const RETD = [...Array(NPL).keys()].map(j => new Lane([[PLX(j), LOW_Y + 0.15, -22.2], [PLX(j), LOW_Y + 0.15, RET_Z]], 1.0, 0.62));
const RET = new Lane([[DESK_E, LOW_Y + 0.15, RET_Z], [LOOP_E + 1.2, LOW_Y + 0.15, RET_Z], [LOOP_E - 0.6, 1.0, RET_Z], [LOOP_W - 1.6, 1.0, RET_Z]], 1.5, 0.62);
const TURN = new Lane([[LOOP_E - 2.2, 1.0, RED_Z], [LOOP_E - 1.0, 1.0, RET_Z]], 0.8, 0.62);
const RET_TURN = RET.at(LOOP_E - 1.0, RET_Z);
const CY = CONV_Y + 0.02;
const TK = [...Array(NPL).keys()].map(j => [-1, 1].map(s => new Lane([[PLX(j) + s * 3.4, CY, -6.4], [PLX(j) + s * 3.4, CY, COL_Z]], 0.9, 0.6)));
const TKN = [...Array(NNA ? NACOL : 0).keys()].map(c => new Lane([[naTX(c), CY, -4.2], [naTX(c), CY, COL_Z]], 0.9, 0.6));
const COL = new Lane([[OUT_E, CY, COL_Z], [BR_IN_X, CY, COL_Z], [BR_IN_X, CY, BR_EDGE_Z]], 1.2, 0.6);
const BAGL = new Lane([[BAG_W, CY, BAG_Z], [BAG_E, CY, BAG_Z], [BAG_E, CY, COL_Z]], 1.5, 0.55);   // 폴리백 출고 컨베이어
const OUT = new Lane([[BR_OUT_X, CY, BR_EDGE_Z], [BR_OUT_X, CY, OUT_Z], [OUT_E, CY, OUT_Z]], 1.2, 0.6);
const BUF = pcells.map((c, k) => new Lane([[c.xa - BUFL(k) - 0.9, CY, OUT_Z], [c.xa - BUFL(k), CY, BUF_Z], [c.xa - 0.2, CY, BUF_Z]], 0.9, 0.6));
const BUF_END = BUF.map(ln => ln.len - 0.3);
const BUF2 = pcells.map((c, k) => k < NPK ? new Lane([[c.cx - 0.6, CY, OUT_Z], [c.cx + 0.2, CY, BUF_Z], [armX(k, 1) - 0.2, CY, BUF_Z]], 0.9, 0.6) : null);
const BUF2_END = BUF2.map(ln => ln ? ln.len - 0.3 : 0);
const CL = [...Array(L).keys()].map(l => new Lane([[-20.2, CY, depalZ(l)], [-4.6, CY, depalZ(l)], [-4.6, DIS_Y + 0.02, depalZ(l)]], 0.6, 0.46));
const DIS = new Lane([[-4.6, DIS_Y + 0.02, depalZ(0)], [-4.6, DIS_Y + 0.02, 72.5]], 0.6, 0.46);

// ---------------------------------------------------------------- 레드 토트(주문) 경로
const orders = new Map();
const O_ = i => { if (!orders.has(i)) orders.set(i, { order: i, picks: [], toPack: null }); return orders.get(i); };
for (const p of byKind("pick")) if (p[6] !== undefined) O_(p[6]).picks.push(p);
for (const r of byKind("red")) if (r[4] === "to_pack") O_(r[2]).toPack = r;
for (const p of pools["포장대"] || []) O_(p[4]);
const chuteItems = stations.map(() => []);     // 슈트 대기 상품 {ready, order, visit}
const pickVisit = new Map();                    // pick 레코드 → 방문 정보
const reds = [];
for (const o of orders.values()) {
  if (BAG) break;                                // 폴리백 흐름: 레드 토트 없음
  const pack = packRec.get(o.order) || null, dsk = pack ? desks[pack[3]] : null, j = dsk ? dsk.j : o.order % NPL;
  const vs = new Map();
  for (const p of o.picks) { const s = p[2]; if (!vs.has(s)) vs.set(s, { s, x: stations[s].x, start: p[0], ready: p[1], arrive: -1, picks: [] });
    const v = vs.get(s); v.start = Math.min(v.start, p[0]); v.ready = Math.max(v.ready, p[1]); v.picks.push(p); pickVisit.set(p, v); }
  const visits = [...vs.values()].sort((a, b) => a.ready - b.ready);
  for (const v of visits) for (const p of v.picks) chuteItems[v.s].push({ ready: p[1], v, order: o.order });
  // 순회(trip) 구성: 동쪽 순서로 이어 갈 수 있는 방문은 한 번에, 아니면 스태커로 돌아가 대기 후 재투입
  const legs = []; let tReady = null, d = 0, i = 0;
  while (i < visits.length) {
    const trip = [visits[i]]; let tcur = visits[i].ready + 1.2, lastx = visits[i].x; i++;
    while (i < visits.length && visits[i].x > lastx + 2.5 && visits[i].ready <= tcur + (visits[i].x - lastx) / MAIN.v + 45) {
      tcur = Math.max(tcur + (visits[i].x - lastx) / MAIN.v, visits[i].ready) + 1.2; lastx = visits[i].x; trip.push(visits[i]); i++; }
    const rel = trip[0].ready - (dMain(trip[0].x) + 3) / MAIN.v - 8;
    if (tReady === null) tReady = rel; else legs.push({ hide: true, until: rel });
    d = 0;
    for (const v of trip) {
      legs.push({ lane: MAIN, d0: d, d1: dMain(v.x - 1.2) });
      legs.push({ lane: SP[v.s], d0: 0, d1: SP_PICK[v.s], until: v.ready + 1.2, dwell: 1.2, onArrive: (it, t) => { v.arrive = t; } });
      legs.push({ lane: SP[v.s], d0: SP_PICK[v.s], d1: SP[v.s].len });
      d = dMain(v.x + 1.2);
    }
    if (i < visits.length) { legs.push({ lane: MAIN, d0: d, d1: dMain(LOOP_E - 2.2) }); legs.push({ lane: TURN, d0: 0, d1: TURN.len });
      legs.push({ lane: RET, d0: RET_TURN, d1: RET.len }); }
  }
  legs.push({ lane: MAIN, d0: d, d1: dMain(PLX(j)) });
  if (dsk) {
    legs.push({ lane: DROP[j], d0: 0, d1: RED_Z - dsk.z, until: pack[0] });
    legs.push({ off: [dsk.x - dsk.side * 0.25, 1.1, dsk.z + 0.2], until: pack[1], v: 1.5 });
    legs.push({ lane: RETD[j], d0: dsk.z + 22.2, d1: RETD[j].len });
    legs.push({ lane: RET, d0: DESK_E - PLX(j), d1: RET.len });
  } else legs.push({ lane: DROP[j], d0: 0, d1: DROP[j].len, until: Infinity });
  if (tReady === null) { if (o.toPack) tReady = o.toPack[0]; else if (pack) tReady = pack[0] - 120; else continue; }
  reds.push(mkItem("red", Math.max(SIM0, tReady), legs, { order: o.order, dsk, pack }));
}
for (const a of chuteItems) a.sort((p, q) => p.ready - q.ready);
// ---------------------------------------------------------------- 출고 박스 경로 (포장대 → 집하 → 버퍼 랙 → 본선 → 셀 버퍼 → 팔레타이저)
const boxItems = [];
function boxPicked(it, t) { const S = it.slot; if (S && S.occ === it) { S.occ = null; S.free = t + PICK_CLEAR; } }
const sizeOf = o => chuteRec.has(o) ? Math.min(2, Math.max(0, chuteRec.get(o)[5] ?? 1)) : 1;
const palPickT = p => p[0] + 0.3 * (p[1] - p[0]);
// 팔레타이저 집기 위치: 스토퍼 앞 한 칸만 쓴다. 맨 앞에 도착한 박스가 다음 집기 시각에 집히고(모델 집기 시각 순서대로),
// 로봇이 들어 올린 뒤 자리가 비면 0.9 m 뒤에서 기다리던 다음 박스가 들어온다.
const PICK_IDX = 0.9, PICK_CLEAR = 1.0;
const pickSlot = new Map();
function slotOf(k, b) { const key = k * 2 + b; if (!pickSlot.has(key)) {
    const recs = (pools[`팔레타이저${k + 1}`] || []).filter(p => (p[3] === 1 ? 1 : 0) === b && palPickT(p) >= SIM0 - 60).map(palPickT).sort((x, y) => x - y);
    pickSlot.set(key, { q: recs, qi: 0, occ: null, free: -1e18 }); }
  return pickSlot.get(key); }
function outLegs(order, k) {
  if (TOTE) { const cr = chuteP.get(order); if (!cr) return [{ hide: true, until: Infinity }];
    const [tx, , tz] = toteSpot(routeOfO(order)), dS = OUT.at(tx, OUT_Z), rel = cr[0] - dS / OUT.v - 6;
    return [{ hide: true, until: rel }, { lane: OUT, d0: 0, d1: dS }, { off: [tx, 0.95, tz], v: 1.2, until: cr[1] }]; }
  const pr = palRec.get(order); if (!pr) return [{ hide: true, until: Infinity }];
  const B = pr[3] === 1 && BUF2[k], bl = B ? BUF2[k] : BUF[k], be = B ? BUF2_END[k] : BUF_END[k];   // 슬롯 1 = 피크 로봇 B
  const S = slotOf(k, B ? 1 : 0);
  const dOut = OUT.at(bl.pts[0][0], OUT_Z);
  const tp = palPickT(pr), rel = tp - (dOut / OUT.v + bl.len / bl.v) - 12;
  return [{ hide: true, until: rel }, { lane: OUT, d0: 0, d1: dOut }, { lane: bl, d0: 0, d1: be - PICK_IDX },
    { lane: bl, d0: be - PICK_IDX, d1: be, noForce: true, check: (it, t) => !S.occ && t >= S.free, onEnter: it => { S.occ = it; it.slot = S; },
      onArrive: (it, t) => { const q = S.qi < S.q.length ? S.q[S.qi++] : t; it.tPick = Math.max(q, t + 0.3); }, until: it => it.tPick ?? Infinity }];
}
const bagOrders = new Set();
for (const b of byKind("bag")) {
  const [tb, , order, src, size, slot] = b; bagOrders.add(order);
  const route = routeOfO(order), k = route % NP, sz = Math.min(2, Math.max(0, size));
  let p0, off, tk, d0, tx;
  if (BAG && src >= 0 && stations[src]) { const bx = bgX(stations[src].x); p0 = [bx, 0.5, BGZ - 0.2];
    boxItems.push(mkItem("box", tb, [{ off: [bx, CY, BAG_Z], v: 0.7 }, { lane: BAGL, d0: BAGL.at(bx, BAG_Z), d1: BAGL.len },
      { lane: COL, d0: COL.at(BAG_E, COL_Z), d1: COL.len }, ...outLegs(order, k)], { p0, sz, cell: k, route, onDone: boxPicked })); continue; }
  if (src === -2 && desks[slot]) { const dk = desks[slot]; p0 = [dk.x + dk.side * 0.05, 0.95, dk.z - 0.15]; tx = dk.tx; off = [tx, CY, dk.z];
    tk = TK[dk.j][dk.side > 0 ? 1 : 0]; d0 = -6.4 - dk.z; }
  else { if (!TKN.length) continue; const sl = Math.max(0, slot) % NNA, [x, z] = naPos(sl), c = naLine(sl); p0 = [x, 0.95, z]; tx = naTX(c); off = [tx, CY, z]; tk = TKN[c]; d0 = -4.2 - z; }
  const legs = [{ off, v: 0.8 }, { lane: tk, d0, d1: tk.len }, { lane: COL, d0: COL.at(tx, COL_Z), d1: COL.len }, ...outLegs(order, k)];
  boxItems.push(mkItem("box", tb, legs, { p0, sz, cell: k, route, onDone: boxPicked }));
}
for (const [order, pr] of (TOTE ? chuteP : palRec)) { if (bagOrders.has(order)) continue;          // 재생 구간 이전에 포장되어 버퍼에 쌓여 있던 박스
  const route = routeOfO(order), k = route % NP; boxItems.push(mkItem("box", SIM0, outLegs(order, k), { sz: sizeOf(order), cell: k, route, onDone: boxPicked })); }
const palEvents = [];
// ---------------------------------------------------------------- 입고 케이스 경로
const caseItems = [];
for (const c of caseRecs) { const cell = cells[c.cell]; if (!cell) continue; const ln = CL[c.l], z = depalZ(c.l), dc = cell.x + 20.2;
  caseItems.push(mkItem("case", c.tin, [
    { lane: ln, d0: 0.2, d1: 1.6, until: c.s }, { lane: ln, d0: 1.6, d1: dc },
    { off: [cell.x, CY + 0.02, z + cell.side * 0.65], until: c.e, v: 0.8 },
    { lane: ln, d0: dc, d1: ln.len }, { lane: DIS, d0: z - depalZ(0), d1: DIS.len }], { tOpen: c.s + 3, c })); }
const _t0 = performance.now();
runFlow(palEvents);
console.log(`flow sim ${items.length} items ${(performance.now() - _t0).toFixed(0)} ms`);
for (const v of new Set(pickVisit.values())) if (v.arrive < 0) v.arrive = 1e18;
// ---- 버퍼 랙 안 동선: 숨김(집하 끝) ~ 출고 본선 진입 사이를 투입 스파인·리프트·셔틀·칸·반출로 채운다
const V_SP = 1.2, V_LIFT = 1.5, V_SH = 2.5;
(function bufferTimeline() {
  const ev = [];
  for (const it of boxItems) { let tin = null, tout = null, seenCol = false, hid = it.kc[0] === -2;
    for (let i = 0; i < it.kt.length; i++) { const c = it.kc[i];
      if (c === COL.id) seenCol = true; else if (c === -2 && seenCol && tin === null) tin = it.kt[i];
      else if (c === OUT.id && tout === null) { tout = it.kt[i]; break; } }
    if (tin === null && hid && tout !== null && !it.p0) tin = SIM0 - 1e6;             // 재생 전부터 버퍼에 있던 박스
    if (tin === null || tout === null || tout <= tin) continue;
    it.br = { tin, tout }; ev.push([tin, 1, it], [tout, 0, it]); }
  ev.sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const free = brSlots.map((_, i) => brSlots.length - 1 - i);
  for (const [t, k, it] of ev) { if (k) { if (!free.length) { it.br = null; continue; } it.br.slot = free.pop(); }
    else if (it.br && it.br.slot !== undefined) free.push(it.br.slot); }
  for (const it of boxItems) { const b = it.br; if (!b || b.slot === undefined) { it.br = null; continue; }
    const [sx, sy, sz, ri, l] = brSlots[b.slot], zr = BR_ROWS[ri];
    const inP = [[BR_IN_X, CY, BR_EDGE_Z], [BR_IN_X, CY, zr], [BR_LIN, CY, zr], [BR_LIN, sy, zr], [sx, sy, zr], [sx, sy, sz]];
    const outP = [[sx, sy, sz], [sx, sy, zr], [BR_LOUT, sy, zr], [BR_LOUT, CY, zr], [BR_OUT_X, CY, zr], [BR_OUT_X, CY, BR_EDGE_Z]];
    const vIn = [V_SP, 1.0, V_LIFT, V_SH, 0.6], vOut = [0.6, V_SH, V_LIFT, 1.0, V_SP];
    const dur = (P_, V) => P_.slice(1).map((q, i) => Math.hypot(q[0] - P_[i][0], q[1] - P_[i][1], q[2] - P_[i][2]) / V[i]);
    let dIn = dur(inP, vIn), dOut = dur(outP, vOut); const tot = dIn.reduce((a, c) => a + c, 0) + dOut.reduce((a, c) => a + c, 0);
    const sc = Math.min(1, (b.tout - b.tin) / tot); dIn = dIn.map(d => d * sc); dOut = dOut.map(d => d * sc);
    const tl = []; let t = b.tin; inP.forEach((q, i) => { tl.push([t, q]); if (i < dIn.length) t += dIn[i]; });
    let u = b.tout - dOut.reduce((a, c) => a + c, 0); outP.forEach((q, i) => { tl.push([u, q]); if (i < dOut.length) u += dOut[i]; });
    b.tl = tl;
    const L_in = brLift[ri * 2], L_out = brLift[ri * 2 + 1], S = brShut[ri * BR_LV + l];
    if (b.tin > SIM0 - 1e5) { L_in.iv.push([tl[2][0], tl[3][0], CY, sy]); L_in.iv.push([tl[3][0], tl[3][0] + (sy - CY) / V_LIFT, sy, CY]);
      S.iv.push([tl[3][0], tl[3][0], null, BR_LIN]); S.iv.push([tl[3][0], tl[4][0], BR_LIN, sx]); }
    S.iv.push([tl[6][0], tl[6][0], null, sx]); S.iv.push([tl[6][0], tl[7][0], sx, sx]); S.iv.push([tl[7][0], tl[8][0], sx, BR_LOUT]);
    L_out.iv.push([tl[8][0] - (sy - CY) / V_LIFT, tl[8][0], CY, sy]); L_out.iv.push([tl[8][0], tl[9][0], sy, CY]); }
  for (const o of [...brLift, ...brShut]) o.iv.sort((a, b) => a[1] - b[1] || a[0] - b[0]);
  for (const S of brShut) { let px = BR_X1, pe = -1e18; for (const v of S.iv) {   // 빈 셔틀: 직전 위치에서 다음 작업 위치로 미리 이동
      if (v[2] === null) { const d = Math.abs(v[3] - px) / V_SH; v[0] = Math.max(pe, v[1] - d); v[2] = px; } px = v[3]; pe = v[1]; }
    S.iv.sort((a, b) => a[0] - b[0]); }
  for (const L_ of brLift) L_.iv.sort((a, b) => a[0] - b[0]);
})();
function brPos(it, t) { const tl = it.br.tl; let i = 0; while (i + 1 < tl.length && tl[i + 1][0] <= t) i++;
  if (i + 1 >= tl.length) return tl[tl.length - 1][1]; const [t0, a] = tl[i], [t1, b] = tl[i + 1]; return t1 > t0 ? lerp3(a, b, clamp01((t - t0) / (t1 - t0))) : b; }
function ivAt(iv, t, def) { let lo = 0, hi = iv.length - 1, k = -1; while (lo <= hi) { const m = (lo + hi) >> 1; if (iv[m][0] <= t) { k = m; lo = m + 1; } else hi = m - 1; }
  if (k < 0) return def; const [a, b, v0, v1] = iv[k]; if (t >= b) return v1; const s0 = v0 ?? v1; return s0 + (v1 - s0) * clamp01((t - a) / Math.max(1e-6, b - a)); }
const byFirst = a => a.filter(it => it.tFirst < 1e17 || it.br).sort((p, q) => (p.br ? Math.min(p.tFirst, p.br.tin) : p.tFirst) - (q.br ? Math.min(q.tFirst, q.br.tin) : q.tFirst));
const redsV = byFirst(reds), boxesV = byFirst(boxItems), casesV = byFirst(caseItems);
window.__flow = { LANES, reds, boxItems, caseItems, itemPos, MAIN, RET, SP, DROP, OUT, BUF, TK };
// =============================================================== 보관 로봇(AGV) — 모델 시각표 주행 + 추월·통과 금지
// 전면 주행로: 동행 차선(z=2.2, +x) · 서행 차선(z=3.9, −x), 차선 변경은 고정 교차로에서만. 랙 안: 통로 가운데 1차선 + 1단 하부 횡단로(일방 격자).
// 피킹 셀 앞 3열 뱀형 대기열, 포트 아래 퇴장로. 각 로봇은 모델 구간 시각에 맞춘 경로를 따라가되,
// 진행 방향 앞(폭 0.7 m × 0.8 m) 안에 다른 로봇이 있으면 0.85 m 뒤에서 멈춰 기다린다(추월·통과 불가). 합류는 상대를 정면에 둔 쪽이 양보하고,
// 서로 막는 고리(교착)는 고리 안 최소 번호 로봇을 먼저 보낸다. 늦어진 로봇은 최대 3.2 m/s로 따라잡는다 → 정체가 생기고 풀린다.
// 랙에 올라간 로봇은 통로 위에 있어 아래로 다른 로봇이 지나갈 수 있다(등반형).
const XW = -3.4, XE = 54.0, EBZ = 2.2, WBZ = 3.9, MZ = 4.6, V_NOM = 2.0, V_CAP = 3.2, R_SAFE = 0.78, LIFT_H = 2, Y_MIN = 0.85;   // 랙 최저 등반 높이: 토트 실은 바닥 로봇 위
const ax = a => 1.2 + 2.4 * a;
// ---- 랙 내부 주행망(스카이팟 방식): 로봇은 통로 한가운데 1차선으로 다니고, 목적 열에서 양쪽 랙 기둥을 잡고 수직으로 오르내린다.
// 랙 1단은 비워 둔 하부 통로 — 기둥 열 사이(z = 7.55 + 3.5c)를 가로질러 이웃 통로로 바로 넘어간다.
// 일방 격자: 짝수 통로 북행(+z) · 홀수 통로 남행(−z), 짝수 횡단로 동행(+x) · 홀수 횡단로 서행(−x). 진입은 짝수 통로 입구, 진출은 홀수 통로 입구.
const NA = 20, NCR = 25, zc = c => 7.55 + 3.5 * c, NG = NA * NCR + NA;
const gid = (a, c) => a * NCR + c, MID = a => NA * NCR + a;
const gpos = n => n >= NA * NCR ? [ax(n - NA * NCR), 0, MZ] : [ax(Math.floor(n / NCR)), 0, zc(n % NCR)];
const GD = new Float32Array(NG * NG).fill(1e9), GN = new Int16Array(NG * NG).fill(-1);
(function buildGrid() {
  const adj = Array.from({ length: NG }, () => []); const E = (u, v) => { const a = gpos(u), b = gpos(v); adj[u].push([v, Math.hypot(a[0] - b[0], a[2] - b[2])]); };
  for (let a = 0; a < NA; a++) { const north = a % 2 === 0;
    for (let c = 0; c + 1 < NCR; c++) north ? E(gid(a, c), gid(a, c + 1)) : E(gid(a, c + 1), gid(a, c));
    north ? E(MID(a), gid(a, 0)) : E(gid(a, 0), MID(a)); }
  for (let c = 0; c < NCR; c++) for (let a = 0; a + 1 < NA; a++) c % 2 === 0 ? E(gid(a, c), gid(a + 1, c)) : E(gid(a + 1, c), gid(a, c));
  for (let s0 = 0; s0 < NG; s0++) {             // 출발점마다 다익스트라 → 거리·다음 마디
    const D = GD.subarray(s0 * NG, s0 * NG + NG), F = new Int16Array(NG).fill(-1), done = new Uint8Array(NG); D[s0] = 0;
    const h = [[0, s0]]; const push = e => { h.push(e); let i = h.length - 1; while (i) { const j = (i - 1) >> 1; if (h[j][0] <= h[i][0]) break; [h[i], h[j]] = [h[j], h[i]]; i = j; } };
    const pop = () => { const t = h[0], l = h.pop(); if (h.length) { h[0] = l; let i = 0; for (;;) { const a = 2 * i + 1, b = a + 1; let m = i;
      if (a < h.length && h[a][0] < h[m][0]) m = a; if (b < h.length && h[b][0] < h[m][0]) m = b; if (m === i) break; [h[i], h[m]] = [h[m], h[i]]; i = m; } } return t; };
    while (h.length) { const [d, u] = pop(); if (done[u]) continue; done[u] = 1;
      for (const [v, w] of adj[u]) if (d + w < D[v] - 1e-9) { D[v] = d + w; F[v] = u === s0 ? v : F[u]; push([D[v], v]); } }
    GN.set(F, s0 * NG); }
})();
const gdist = (u, v) => GD[u * NG + v];
function gridGo(pts, u, v) { let n = u, g = 0; PT(pts, ...gpos(n)); while (n !== v && g++ < 200) { n = GN[n * NG + v]; if (n < 0) break; PT(pts, ...gpos(n)); } }
const upNode = (a, z) => { if (a % 2 === 0) { let c = -1; for (let k = 0; k < NCR; k++) if (zc(k) < z - 0.05) c = k; return c < 0 ? MID(a) : gid(a, c); }
  for (let k = 0; k < NCR; k++) if (zc(k) > z + 0.05) return gid(a, k); return gid(a, NCR - 1); };
const downNode = (a, z) => { if (a % 2 === 0) { for (let k = 0; k < NCR; k++) if (zc(k) > z + 0.05) return gid(a, k); return gid(a, NCR - 1); }
  let c = -1; for (let k = 0; k < NCR; k++) if (zc(k) < z - 0.05) c = k; return c < 0 ? MID(a) : gid(a, c); };
const slotZ = d => { let z = MZ + d; for (let k = 0; k < NCR; k++) if (Math.abs(z - zc(k)) < 0.3) z = zc(k) + 0.35; return Math.min(z, zc(NCR - 1) - 0.4); };
// 피킹 셀 대기열: 3열 뱀형(약 11대) — 동행 차선에서 0.85 m 떨어져 본선을 막지 않는다
const qlPts = s => { const x = stations[s].x; return [[x + 1.4, 0, 1.35], [x - 1.8, 0, 1.35], [x - 1.8, 0, 0.6], [x + 1.4, 0, 0.6], [x + 1.4, 0, -0.15], [x, 0, -0.15]]; };
const QLEN = 9.3;
const EXX = (s, p) => stations[s].x + (p ? 2.2 : -1.8);
const CHG_X = 51.0, chgZ = c => 8 + 1.6 * c;
const zOut = g => cells[g].z + cells[g].side * 3.6;
const clampX = x => Math.max(XW + 0.5, Math.min(XE - 0.5, x));
const LZ = ln => ln === "EB" ? EBZ : WBZ;
function PT(pts, x, y, z) { const l = pts[pts.length - 1]; if (!l || Math.abs(l[0] - x) + Math.abs(l[1] - y) + Math.abs(l[2] - z) > 1e-6) pts.push([x, y, z]); }
// 차선 교차로(크로스오버): 동행→서행은 x=2.4k, 서행→동행은 x=2.4k+1.6 — 대각선끼리 X자로 엇갈리지 않는다
const CX_E = x => Math.ceil(x / 2.4 - 1e-9) * 2.4, CX_W = x => Math.floor((x - 1.6) / 2.4 + 1e-9) * 2.4 + 1.6;
function swapAt(pts, cur, lim) {
  if (cur.ln === "EB") { let xb = CX_E(Math.max(cur.x, lim)); if (xb > XE - 1.3) xb = Math.max(cur.x, XE - 1.3); PT(pts, xb, 0, EBZ); PT(pts, xb + 0.8, 0, WBZ); return { ln: "WB", x: xb + 0.8 }; }
  let xb = CX_W(Math.min(cur.x, lim)); if (xb < XW + 1.3) xb = Math.min(cur.x, XW + 1.3); PT(pts, xb, 0, WBZ); PT(pts, xb - 0.8, 0, EBZ); return { ln: "EB", x: xb - 0.8 };
}
function goLane(pts, cur, ln2, x2, depth = 0) {
  x2 = clampX(x2);
  if (cur.ln === ln2 && (ln2 === "EB" ? x2 >= cur.x - 1e-6 : x2 <= cur.x + 1e-6) || depth > 3) { PT(pts, x2, 0, LZ(ln2)); return { ln: ln2, x: x2 }; }
  const lim = cur.ln !== ln2 ? (cur.ln === "EB" ? x2 - 0.8 : x2 + 0.8) : cur.x;
  return goLane(pts, swapAt(pts, cur, lim), ln2, x2, depth + 1);
}
function descend(pts, n) { const x = ax(n.a), z = slotZ(n.d); PT(pts, x, n.y, z); PT(pts, x, 0, z); return downNode(n.a, z); }
function leave(pts, n, tx) {                     // 현재 위치(노드)에서 주행로로 나간다
  if (n.t === "ais") { const u = descend(pts, n); let bo = 1, bc = 1e18;          // 하부 통로로 목적지에 가까운 남행 통로 입구까지
    for (let o = 1; o < NA; o += 2) { const c = gdist(u, MID(o)) + Math.abs(ax(o) - 0.8 - tx) * 1.2; if (c < bc) { bc = c; bo = o; } }
    gridGo(pts, u, MID(bo)); const x = ax(bo) - 0.8; PT(pts, x, 0, WBZ); return { ln: "WB", x }; }   // 남행 통로 입구 → 서행 차선 합류
  if (n.t === "port" || n.t === "q") { const p = n.p ?? 1, xe = stations[n.s].x + 2.2, pp = portPos(n.s, p);   // 포트 아래 퇴장로 → 동쪽(대기열 입구 하류)에서 합류
    if (n.t === "port") { PT(pts, pp[0], 0, pp[1]); PT(pts, pp[0], 0, -1.75); } PT(pts, xe, 0, -1.75); PT(pts, xe, 0, 1.45);
    PT(pts, xe + 0.8, 0, EBZ); return { ln: "EB", x: xe + 0.8 }; }
  if (n.t === "cell") { const c = cells[n.g], zo = zOut(n.g); PT(pts, c.x, 0, c.pz); PT(pts, c.x, 0, zo); PT(pts, -3.0, 0, zo); PT(pts, -3.0, 0, MZ); PT(pts, -3.0, 0, WBZ); return { ln: "WB", x: -3.0 }; }
  if (n.t === "chg") { PT(pts, CHG_X, 0, chgZ(n.c)); PT(pts, 53.6, 0, chgZ(n.c)); PT(pts, 53.0, 0, WBZ); return { ln: "WB", x: 53.0 }; }
  PT(pts, 24, 0, EBZ); return { ln: "EB", x: 24 };
}
function climb(pts, a, d, y) { const z = slotZ(d); PT(pts, ax(a), 0, z); PT(pts, ax(a), y, z); }   // 통로 가운데서 양쪽 랙을 잡고 오른다
function intoAisle(pts, cur, a, d, y, f) { const v = upNode(a, slotZ(d)); let be = 0, bc = 1e18;   // 주행로 → 북행 통로 입구 → 하부 통로 → 목적 통로
  for (let e = 0; e < NA; e += 2) { const fx = ax(e) + 0.8, c = gdist(MID(e), v) + (cur.ln === "WB" && cur.x >= fx ? cur.x - fx : Math.abs(cur.x - fx) + 4); if (c < bc) { bc = c; be = e; } }
  goLane(pts, cur, "WB", ax(be) + 0.8); gridGo(pts, MID(be), v); climb(pts, a, d, y);
}
function toSlot(pts, n, a, d, y, f) {           // 어디서든 랙 위치로: 랙 안이면 하부 통로로 바로 간다
  if (n.t === "ais") { const u = descend(pts, n), z = slotZ(d), v = upNode(a, z);
    const same = n.a === a && (a % 2 === 0 ? z > slotZ(n.d) && downNode(a, slotZ(n.d)) === downNode(a, z) : z < slotZ(n.d) && downNode(a, slotZ(n.d)) === downNode(a, z));
    if (!same) { gridGo(pts, u === v ? u : u, v); } climb(pts, a, d, y); return; }
  const c = leave(pts, n, ax(a)); intoAisle(pts, c, a, d, y, f);
}
function intoQueue(pts, cur, s) { const q = qlPts(s), xq = q[0][0];
  goLane(pts, cur, "EB", xq - 0.9);
  for (const p of q) PT(pts, ...p);
}
function intoCell(pts, cur, g) { const c = cells[g], zo = zOut(g); goLane(pts, cur, "WB", -1.4); PT(pts, -2.2, 0, MZ); PT(pts, -2.2, 0, zo); PT(pts, c.x, 0, zo); PT(pts, c.x, 0, c.pz); }
function intoCharger(pts, cur, c) { goLane(pts, cur, "EB", 51.8); PT(pts, 52.6, 0, chgZ(c)); PT(pts, CHG_X, 0, chgZ(c)); }
const plen = pts => { let L = 0; for (let i = 1; i < pts.length; i++) L += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1], pts[i][2] - pts[i - 1][2]); return L; };
let _sd = 99991; const rnd = () => (_sd = (_sd * 16807) % 2147483647) / 2147483647;
// 모델 구간 시간 안에 경로가 V_NOM 정도로 주행되도록 통로 깊이를 고른다
function planAisleTrip(buildFn, nearX, D, k, yModel) {
  const a0 = Math.round((nearX - 1.2) / 2.4), a = Math.max(0, Math.min(19, a0 + Math.floor(rnd() * 5) - 2)), f = rnd() < 0.5 ? -1 : 1;
  const want = V_NOM * Math.max(1, D - LIFT_H), L0 = plen(buildFn(a, 1.4, Y_MIN, f));
  const y = Math.round((Math.max(Y_MIN, Math.min(Math.max(Y_MIN, yModel ?? Y_MIN), (want - L0) * 0.25 + Y_MIN)) - 0.35) / 0.5) * 0.5 + 0.35;
  let bd = 1.4, be = 1e18, bp = null;                      // 경로 길이가 모델 구간 시간에 맞는 깊이를 고른다
  for (let d = 1.4 + rnd() * 2.1; d <= 86; d += 2.8) { const pt = buildFn(a, d, y, f), e = Math.abs(plen(pt) - want); if (e < be) { be = e; bd = d; bp = pt; } }
  return { a, d: bd, y, f, pts: bp };
}
// ---- 로봇별 경로(점열)·희망 시각표(t → 누적거리 S)·상태(S 구간)
const RB = [];
const initQ = stations.map(() => []), initDock = new Map();
for (let r = 0; r < NR; r++) { const sg = rseg[r].filter(s => s[1] > SIM0), f0 = sg[0]; if (!f0) continue;
  if ((f0[3] === "dock" && f0[0] <= SIM0) || (f0[3] === "ret" && f0[0] >= SIM0 && (rInit[r] || [])[0] === 1)) initDock.set(r, [f0[4] % NS, f0[5] ? 1 : 0]);
  else if (f0[3] === "queue" || f0[3] === "dock") initQ[f0[4] % NS].push(r); }
for (let r = 0; r < NR; r++) {
  const segs = rseg[r].filter(s => s[1] > SIM0), ri = rInit[r] || [1, r % NS, 0, 0];
  let node, tote0 = false;
  if (initDock.has(r)) { const [s, p] = initDock.get(r); node = { t: "port", s, p }; tote0 = true; }
  else if (initQ.some(a => a.includes(r))) { node = { t: "q0", s: initQ.findIndex(a => a.includes(r)) }; tote0 = true; }
  else if (ri[0] === 0) node = { t: "ais", a: Math.max(0, Math.min(19, Math.round((ri[1] - 1.2) / 2.4))), d: Math.max(1.4, ri[2] - MZ), y: Math.max(Y_MIN, ri[3] || 0), f: ri[4] ? 1 : -1 };
  else if (ri[0] === 2 && NC) node = { t: "chg", c: ri[1] % NC };
  else if (ri[0] === 3 && NDC) node = { t: "cell", g: ri[1] % NDC };
  else node = { t: "ais", a: r % 20, d: 1.4 + ((r * 7) % 80), y: Y_MIN, f: 1 };
  const pts = [], des = [], stS = [], toS = [[0, tote0]];
  if (node.t === "ais") PT(pts, ax(node.a), node.y, slotZ(node.d));
  else if (node.t === "port") { const pp = portPos(node.s, node.p); PT(pts, pp[0], 0, pp[1]); }
  else if (node.t === "q0") { const q = qlPts(node.s), k = initQ[node.s].indexOf(r); let rem = Math.max(0, QLEN - 0.85 * k), i = q.length - 1;
    while (i > 0) { const L = Math.hypot(q[i][0] - q[i - 1][0], q[i][2] - q[i - 1][2]); if (rem <= L) break; rem -= L; i--; }
    const u = i > 0 ? rem / Math.hypot(q[i][0] - q[i - 1][0], q[i][2] - q[i - 1][2]) : 0, a0 = q[i], b0 = q[Math.max(0, i - 1)];
    PT(pts, a0[0] + (b0[0] - a0[0]) * u, 0, a0[2] + (b0[2] - a0[2]) * u); for (let j = i; j < q.length; j++) PT(pts, ...q[j]); node = { t: "q", s: node.s }; }
  else if (node.t === "chg") PT(pts, CHG_X, 0, chgZ(node.c));
  else { const c = cells[node.g]; PT(pts, c.x, 0, c.pz); }
  let S = 0; des.push([Math.min(SIM0, segs.length ? segs[0][0] : SIM0) - 1, 0]);
  if (pts.length > 1) { S = plen(pts); des.push([SIM0 + 4, S]); }            // 시작 시 대기열에 선 로봇: 앞으로 당겨 선다 stS.push([0, "idle"]);
  const addTrip = (np, t0, t1, kind, toteAt, toteVal) => {   // np: 새 점들(첫 점은 현재 위치와 같을 수 있음)
    const base = pts.length; for (const p of np) PT(pts, ...p);
    const L = plen(pts.slice(base - 1)); stS.push([S, kind]);
    if (toteAt !== undefined) toS.push([S + toteAt, toteVal]);
    des.push([t0, S]); S += L; des.push([Math.max(t0 + 0.5, t1), S]);
  };
  const hereOf = () => pts[pts.length - 1];
  for (let i = 0; i < segs.length; i++) {
    const s = segs[i], k = s[3], t0 = s[0], D = s[1] - t0;
    if (k === "fetch") { const st = s[6] % NS, xs = stations[st].x, n0 = node;
      const build = (a, d, y, f) => { const p = [hereOf()]; toSlot(p, n0, a, d, y, f); return p; };
      const tr = planAisleTrip((a, d, y, f) => { const p = build(a, d, y, f); const c = leave(p, { t: "ais", a, d, y, f }, xs + 1.1); intoQueue(p, c, st); return p; }, xs, D, 2, s[5] && s[5][3]);
      const up = plen(build(tr.a, tr.d, tr.y, tr.f));
      addTrip(tr.pts, t0, s[1], "fetch", up, true); node = { t: "q", s: st };
    } else if (k === "queue") { stS.push([S, "queue"]); }
    else if (k === "dock") { const st = s[4] % NS, p = s[5] ? 1 : 0, pp = portPos(st, p);
      if (node.t !== "q" || node.s !== st) { if (!(node.t === "port" && node.s === st)) { const np = [hereOf()]; const c = leave(np, node, stations[st].x); intoQueue(np, c, st); addTrip(np, t0, t0 + Math.min(20, D * 0.6), "queue"); } }
      addTrip([hereOf(), [pp[0], 0, pp[1]]], t0, Math.min(s[1], t0 + 3), "dock", 0, true); node = { t: "port", s: st, p };
    } else if (k === "ret") { const st = node.s ?? s[4] % NS, xs = stations[st].x, n0 = node.t === "port" || node.t === "q" ? { t: "port", s: st, p: node.p ?? (s[5] ? 1 : 0) } : node;
      const tr = planAisleTrip((a, d, y, f) => { const p = [hereOf()]; toSlot(p, n0, a, d, y, f); return p; }, xs, D, 1, s[6] && s[6][3]);
      addTrip(tr.pts, t0, s[1], "ret", plen(tr.pts), false); node = { t: "ais", a: tr.a, d: tr.d, y: tr.y, f: tr.f };
    } else if (k === "to_cell") { if (!NDC) continue; const g = s[5] % NDC, np = [hereOf()]; const c = leave(np, node, -5); intoCell(np, c, g);
      addTrip(np, t0, s[1], "to_cell", 0, true); node = { t: "cell", g };
    } else if (k === "cellwait") { stS.push([S, "cellwait"]); }
    else if (k === "store") { const n0 = node;
      const tr = planAisleTrip((a, d, y, f) => { const p = [hereOf()]; toSlot(p, n0, a, d, y, f); return p; }, 3.6, D, 1, s[5] && s[5][3]);
      addTrip(tr.pts, t0, s[1], "store", plen(tr.pts), false); node = { t: "ais", a: tr.a, d: tr.d, y: tr.y, f: tr.f };
    } else if (k === "charge" || k === "chq") { if (!NC) continue; const c = s[5] % NC; if (node.t === "chg" && node.c === c) { stS.push([S, "charge"]); continue; }
      const np = [hereOf()]; const cur = leave(np, node, XE); intoCharger(np, cur, c); if (k === "chq") np.pop();
      addTrip(np, t0, t0 + Math.min(30, D * 0.5), k); node = k === "chq" ? { t: "chg", c, wait: true } : { t: "chg", c };
    }
    if (k === "ret" || k === "store") stS.push([S, "idle"]);
  }
  // 누적거리 배열
  const X = [], Y = [], Z = [], SS = [0]; for (let i = 0; i < pts.length; i++) { X.push(pts[i][0]); Y.push(pts[i][1]); Z.push(pts[i][2]);
    if (i) SS.push(SS[i - 1] + Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1], pts[i][2] - pts[i - 1][2])); }
  // 희망 시각표는 시간 단조로 정리
  for (let i = 1; i < des.length; i++) if (des[i][0] < des[i - 1][0]) des[i][0] = des[i - 1][0];
  const R0 = { r, X, Y, Z, SS, des, stS, toS, tote0, sa: 0, kt: [], ks: [], vel: -1, blk: -1, p: [X[0], Y[0], Z[0]] };
  R0.sa = desAt(R0, SIM0); R0.p = rbPosAt(R0, R0.sa); RB.push(R0);
}
function rbPosAt(R, s) { const SS = R.SS; if (s <= 0 || SS.length < 2) return [R.X[0], R.Y[0], R.Z[0]];
  const n = SS.length; if (s >= SS[n - 1]) return [R.X[n - 1], R.Y[n - 1], R.Z[n - 1]];
  let lo = 1, hi = n - 1; while (lo < hi) { const m = (lo + hi) >> 1; if (SS[m] < s) lo = m + 1; else hi = m; }
  const u = (s - SS[lo - 1]) / Math.max(1e-9, SS[lo] - SS[lo - 1]); return [R.X[lo - 1] + (R.X[lo] - R.X[lo - 1]) * u, R.Y[lo - 1] + (R.Y[lo] - R.Y[lo - 1]) * u, R.Z[lo - 1] + (R.Z[lo] - R.Z[lo - 1]) * u]; }
function desAt(R, t) { const d = R.des; let lo = 0, hi = d.length - 1, i = 0; while (lo <= hi) { const m = (lo + hi) >> 1; if (d[m][0] <= t) { i = m; lo = m + 1; } else hi = m - 1; }
  if (i + 1 >= d.length) return d[d.length - 1][1]; const [t0, s0] = d[i], [t1, s1] = d[i + 1]; return t1 > t0 ? s0 + (s1 - s0) * Math.min(1, (t - t0) / (t1 - t0)) : s1; }
// ---- 주행 시뮬레이션(격자 해시로 근접 로봇만 검사)
const AGV = { ghost: 0, blocked: 0, lag: [] };
const _ta = performance.now();
(function runAgv() {
  const cell = 1.0, grid = new Map(), gk = (x, z) => Math.floor(x / cell) * 4096 + Math.floor(z / cell) + 2048;
  const put = R => { const k = gk(R.p[0], R.p[2]); R.gk = k; let a = grid.get(k); if (!a) grid.set(k, a = []); a.push(R); };
  const del = R => { const a = grid.get(R.gk); if (a) a.splice(a.indexOf(R), 1); };
  RB.forEach(put);
  // 진행 방향 앞 직사각형(폭 0.7 m, 길이 이동거리+0.8 m) 안의 바닥 로봇 → 막힘. 서로 막으면 상대를 더 정면에 둔 쪽(합류하는 쪽)이 양보
  const blocker = (R, q, L) => { if (L < 1e-6 || q[1] > 0.5) return null; const hx = (q[0] - R.p[0]) / L, hz = (q[2] - R.p[2]) / L;
    const cx = Math.floor(R.p[0] / cell), cz = Math.floor(R.p[2] / cell); let best = null, bl = 1e9;
    for (let dx = -2; dx <= 2; dx++) for (let dz = -2; dz <= 2; dz++) { const a = grid.get((cx + dx) * 4096 + cz + dz + 2048); if (!a) continue;
      for (const O of a) { if (O === R || O.p[1] > 0.5) continue;
        const rx = O.p[0] - R.p[0], rz = O.p[2] - R.p[2], lon = rx * hx + rz * hz, lat = Math.abs(rx * hz - rz * hx);
        if (!(lon > 0.05 && lon < L + 0.8 && lat < 0.7)) continue;
        const h2 = O.hd; if (h2 && O.want) { const lon2 = -rx * h2[0] - rz * h2[1], lat2 = Math.abs(-rx * h2[1] + rz * h2[0]);
          if (lon2 > 0.05 && lon2 < 1.3 && lat2 < 0.7 && (lat > lat2 + 1e-3 || (Math.abs(lat - lat2) <= 1e-3 && R.r < O.r))) continue; }
        if (lon < bl) { bl = lon; best = O; } } }
    return best; };
  for (let t = SIM0; t <= W1 + 1; t += DT) {
    for (const R of RB) { const sd = desAt(R, t), gap = sd - R.sa; R.gap = gap; R.want = gap > 1e-4; R.by = null; R.step = 0;
      if (R.want) { R.step = Math.min(gap, V_CAP * DT);
        R.q = rbPosAt(R, R.sa + R.step); const hx = R.q[0] - R.p[0], hz = R.q[2] - R.p[2], L = Math.hypot(hx, hz);
        R.L = L; R.hd = L > 1e-6 ? [hx / L, hz / L] : null; } else R.hd = null; }
    for (const R of RB) if (R.want && R.hd) R.by = blocker(R, R.q, R.L);
    for (const R of RB) { R.free = false; if (!R.by) continue; let c = R, n = 0, minR = R;   // 막힘 고리(교착) → 고리 안 최소 번호 로봇을 먼저 보낸다
      while (c.by && n < 400) { c = c.by; n++; if (c.r < minR.r) minR = c; if (c === R) break; }
      if (c === R && minR === R) { R.free = true; AGV.ghost++; } }
    // 앞 로봇부터 순서대로 이동(막는 쪽 먼저) — 뒤 로봇은 갱신된 앞 로봇 위치 0.85 m 뒤까지 따라붙는다
    const order = [], mark = new Set();
    const visit = R => { if (mark.has(R)) return; mark.add(R); if (R.by && !R.free) visit(R.by); order.push(R); };
    for (const R of RB) visit(R);
    for (const R of order) {
      let step = 0;
      if (R.want && R.hd) { step = R.step;
        if (!R.free) { let O = blocker(R, R.q, R.L);
          if (O) { const lon = (O.p[0] - R.p[0]) * R.hd[0] + (O.p[2] - R.p[2]) * R.hd[1]; step = Math.min(step, lon - 0.85);
            if (step > 0.02) { const q2 = rbPosAt(R, R.sa + step); if (blocker(R, q2, Math.hypot(q2[0] - R.p[0], q2[2] - R.p[2]))) step = 0; } else step = 0; } } }
      else if (R.want) step = R.step;                       // 제자리 수직 이동(승강)
      if (R.want && step <= 0) AGV.blocked++;
      if (R.gap > 30 && (t - SIM0) % 30 < DT) AGV.lag.push([t, R.gap]);
      const vel = Math.max(0, step) / DT;
      if (Math.abs(vel - R.vel) > 1e-3) { R.kt.push(t); R.ks.push(R.sa); R.vel = vel; }
      if (step > 0) { del(R); R.sa += step; R.p = rbPosAt(R, R.sa); put(R); }
    }
  }
  for (const R of RB) { R.kt.push(W1 + 2); R.ks.push(R.sa); }
})();
console.log(`agv sim ${RB.length} robots ${(performance.now() - _ta).toFixed(0)} ms, deadlock breaks ${AGV.ghost}`);
function rbActS(R, t) { const kt = R.kt; let lo = 0, hi = kt.length - 1, i = 0; while (lo <= hi) { const m = (lo + hi) >> 1; if (kt[m] <= t) { i = m; lo = m + 1; } else hi = m - 1; }
  if (t <= kt[0]) return R.ks[0]; if (i + 1 >= kt.length) return R.ks[kt.length - 1];
  return R.ks[i] + (R.ks[i + 1] - R.ks[i]) * Math.min(1, (t - kt[i]) / Math.max(1e-6, kt[i + 1] - kt[i])); }
const atS = (arr, s, def) => { let a = def; for (const e of arr) { if (e[0] <= s + 1e-6) a = e[1]; else break; } return a; };

window.__agv = { RB, AGV, rbPosAt, rbActS };


const robotState = new Array(NR).fill("idle");
function setRobot(r, p, tote, st) {
  const y = p[1]; tmp.rotation.set(0, 0, 0); tmp.scale.set(1, 1, 1);
  if (y > 0.04) tmp.scale.set(2.35, 1, 1);                         // 등반 중: 양쪽 랙 기둥을 잡는 폭으로 펼침
  tmp.position.set(p[0], y + 0.06, p[2]); tmp.updateMatrix(); rbBase.setMatrixAt(r, tmp.matrix); tmp.scale.set(1, 1, 1);
  tmp.position.set(p[0], y + 0.33, p[2]); tmp.updateMatrix(); rbBody.setMatrixAt(r, tmp.matrix);
  tmp.position.set(p[0], y + 0.4, p[2] - 0.34); tmp.updateMatrix(); rbLed.setMatrixAt(r, tmp.matrix);
  rbLed.setColorAt(r, col.set(LED[st] || 0xffffff));
  if (tote) tmp.position.set(p[0], y + 0.69, p[2]); else tmp.position.set(0, -100, 0);
  tmp.updateMatrix(); rbTote.setMatrixAt(r, tmp.matrix);
}
function updateRobots(t) {
  const qCount = new Array(NS).fill(0);
  for (const R of RB) { const s = rbActS(R, t), p = rbPosAt(R, s);
    let st = atS(R.stS, s, "idle"); const moving = R.vel !== 0;
    if (st === "fetch" && Math.abs(p[2] - 0.3) < 1.3 && p[2] < 1.6) st = "queue";
    robotState[R.r] = st; setRobot(R.r, p, atS(R.toS, s, R.tote0), st);
    if (st === "queue") for (let i = 0; i < NS; i++) if (Math.abs(stations[i].x - p[0]) < 1.6) { qCount[i]++; break; } }
  for (const im of [rbBody, rbBase, rbTote, rbLed]) im.instanceMatrix.needsUpdate = true; rbLed.instanceColor.needsUpdate = true;
  return qCount;
}

// =============================================================== 피킹 셀(블루 → 드롭 슈트 → 레드)
const itemIM = new THREE.InstancedMesh(new THREE.BoxGeometry(0.16, 0.12, 0.14), mat(0xffffff, 0.55, 0.05), 800);
itemIM.castShadow = true; itemIM.frustumCulled = false; scene.add(itemIM);
const PCOL = [0xe11d48, 0x16a34a, 0xf59e0b, 0x0ea5e9, 0x9333ea, 0xf97316, 0x14b8a6, 0xfacc15, 0x64748b, 0xec4899];
const itemColor = o => PCOL[((o * 2654435761) >>> 0) % PCOL.length];
const chuteTop = x => [x + 0.42, 1.5, -2.36], chuteOut = x => [x + 0.42, 1.27, -2.86];
// 오토배거: 주문 첫 피킹부터 실링까지 투입구 아래 폴리백이 열려 있고 상품 수만큼 부푼다 → 실링(4.5 s) → 배출
const bagRecs = stations.map(() => []), bagOf = new Map();
if (BAG) { const first = new Map(), cnt = new Map();
  for (const st of stations) for (const p of st.picks) { const o = p[6]; if (!first.has(o) || p[0] < first.get(o)) first.set(o, p[0]);
    if (p[4]) cnt.set(o, (cnt.get(o) || 0) + 1); p.cum = cnt.get(o) || 0; }          // p.cum: 이 피킹까지 담긴 상품 수
  for (const b of byKind("bag")) { const [tb, , o, src] = b; if (!(src >= 0 && bagRecs[src])) continue;
    const r = { t0: first.has(o) ? first.get(o) : tb - 30, tb, o, n: Math.max(1, cnt.get(o) || 1) }; bagRecs[src].push(r); bagOf.set(o, r); }
  bagRecs.forEach(a => a.sort((p, q) => p.tb - q.tb)); }
const BAG_CYC = 4.5;
function bagCell(st, si, t, n) {
  const B = st.bagr, a = bagRecs[si], pk = st.picks; let cur = null, sealing = false;
  for (let k = Math.max(0, findSeg(a, t - BAG_CYC, "tb")); k < a.length; k++) { const r = a[k]; if (r.tb - BAG_CYC > t) break; if (r.tb > t) { cur = r; sealing = true; break; } }
  const i = findSeg(pk, t);
  if (!cur && i >= 0) { const r = bagOf.get(pk[i][6]); if (r && r.tb > t) cur = r; }
  if (!cur) B.open.visible = false;
  else { const sz = B.sz; B.open.visible = true;
    if (sealing) { const u = clamp01((t - (cur.tb - BAG_CYC)) / BAG_CYC); B.open.scale.set(sz[0], sz[1] * 1.4 + 0.25 * (1 - u), sz[2]); B.open.position.set(B.bx, 0.92 - 0.5 * u, BGZ); }
    else { const got = i >= 0 && pk[i][6] === cur.o ? (pk[i][1] <= t ? pk[i].cum : pk[i].cum - (pk[i][4] ? 1 : 0)) : 0;
      const h = 0.32 + 0.3 * Math.min(1, got / cur.n); B.open.scale.set(sz[0] * 0.9, h, sz[2] * 0.7); B.open.position.set(B.bx, 1.0 - h / 2, BGZ); } }
  for (let k = Math.max(0, i - 2); k < pk.length; k++) { const p = pk[k]; if (p[1] > t) break; if (!p[4] || t > p[1] + 0.5) continue;   // 놓은 상품이 투입구로 떨어지는 0.5 s
    const u = (t - p[1]) / 0.5, q = FUNNEL(st.x); col.set(itemColor(p[6] ?? 0)); itemIM.setColorAt(n, col); put(itemIM, n++, q[0], q[1] - 0.7 * u * u, q[2]); }
  return n;
}
function updatePickCells(t) {
  let n = 0;
  stations.forEach((st, si) => {
    const a = st.picks, i = findSeg(a, t), home = [st.x - 0.15, 1.75, -2.5];
    // 슈트 대기 상품 · 레드 토트로 낙하
    let q = 0, gateOpen = false;
    if (BAG) n = bagCell(st, si, t, n);
    else for (const ci of chuteItems[si]) { if (ci.ready > t) break; const drop = Math.max(ci.ready, ci.v.arrive);
      if (t >= drop + 1.0) continue; let p;
      if (t < drop) { if (q >= 4) { q++; continue; } p = lerp3(chuteOut(st.x), chuteTop(st.x), q * 0.28); q++; }
      else { gateOpen = true; const f = (t - drop) / 1.0; p = lerp3(chuteOut(st.x), [st.x + 0.42, 1.05, SPUR_Z], f * f); }
      col.set(itemColor(ci.order)); itemIM.setColorAt(n, col); put(itemIM, n++, p[0], p[1] + 0.06, p[2]); }
    if (st.gate) st.gate.position.y = gateOpen ? 1.42 : 1.27; st.qChute = q;
    if (i < 0 || t >= a[i][1]) { st.busy = false; if (st.arm) { armTo(st.arm, home); st.arm.item.visible = false; } if (st.worker) workAnim(st.worker, false, t); return; }
    const p = a[i]; st.busy = true; const f = (t - p[0]) / Math.max(0.01, p[1] - p[0]);
    if (st.worker) { workAnim(st.worker, true, t, st.x); return; }
    const pp = portPos(p[2], p[3]);
    const above = [pp[0], 1.35, pp[1]], inTote = [pp[0], 0.82, pp[1]], over = BAG ? [bgX(st.x), 1.95, BGZ + 0.05] : [st.x + 0.42, 1.75, -2.36], rel = BAG ? FUNNEL(st.x) : chuteTop(st.x);
    let tg;
    if (f < 0.25) tg = lerp3(home, above, ease(f / 0.25)); else if (f < 0.4) tg = lerp3(above, inTote, ease((f - 0.25) / 0.15));
    else if (f < 0.52) tg = lerp3(inTote, above, ease((f - 0.4) / 0.12)); else if (f < 0.78) tg = lerp3(above, over, ease((f - 0.52) / 0.26));
    else if (f < 0.9) tg = lerp3(over, [rel[0], rel[1] + 0.12, rel[2]], ease((f - 0.78) / 0.12)); else tg = lerp3(rel, home, ease((f - 0.9) / 0.1));
    armTo(st.arm, tg); st.arm.item.visible = f > 0.38 && f < 0.92; st.arm.item.material.color.set(itemColor(p[6] ?? 0));
  });
  done(itemIM, n);
}
// 화면 겹침 방지: 같은 자리(분기·합류점, 스태커 투입구)에 겹친 개체는 먼저 들어온 하나만 그린다.
// 흐름 계산(모델 시각)은 그대로 두고 표시만 정리 — 겹친 동안 뒤 개체는 앞 개체에 가려진 것으로 본다.
const occ = { m: new Map(), clear() { this.m.clear(); },
  hit(x, y, z, r) { const cx = Math.floor(x), cz = Math.floor(z);
    for (let a = -1; a <= 1; a++) for (let b = -1; b <= 1; b++) { const l = this.m.get((cx + a) * 4096 + (cz + b)); if (!l) continue;
      for (const q of l) if (Math.abs(q[1] - y) < 0.25 && Math.hypot(q[0] - x, q[2] - z) < r) return true; }
    return false; },
  add(x, y, z) { const k = Math.floor(x) * 4096 + Math.floor(z); let l = this.m.get(k); if (!l) this.m.set(k, l = []); l.push([x, y, z]); } };
function updateReds(t) { let n = 0; occ.clear();
  for (const it of redsV) { if (it.tFirst > t) break; const p = itemPos(it, t); if (!p) continue;
    if (occ.hit(p[0], p[1], p[2], 0.46)) continue; occ.add(p[0], p[1], p[2]);
    put(redIM, n++, p[0], p[1], p[2], 1, 1, 1, p[3] - Math.PI / 2); }
  done(redIM, n); }
// 작업자 동작: 작업 기록(시작~끝) 안의 진행률로 단계별 자세 — 토트에서 꺼내기 → 스캔·검수 → 박스 접기 → 상품 넣고 테이핑 → 컨베이어로 밀기
const wHash = k => { const h = Math.sin(k * 91.7 + 3.1) * 43758.5453; return h - Math.floor(h); };
function poseWorker(w, f, on, t, k, baseRy) {
  const A = w.userData, sp = 0.8 + 0.5 * wHash(k), ph = wHash(k + 7) * 6.28;
  let l = 0.04 * Math.sin(t * 1.3 + ph), r = -0.04 * Math.sin(t * 1.3 + ph), lz = 0, rz = 0, turn = 0.25 * Math.sin(t * 0.21 * sp + ph) * (wHash(k + 3) > 0.6 ? 1 : 0.2), lean = 0;
  if (on) { const s = x => Math.sin(t * x * sp + ph);
    if (f < 0.12) { const u = f / 0.12; turn = 0.55 * u; r = -1.3 * u; l = -0.2 * u; lean = 0.18 * u; }                       // 레드 토트 쪽으로 돌아 상품 집기
    else if (f < 0.45) { turn = 0.55 * (1 - (f - 0.12) / 0.33); r = -0.95 + 0.12 * s(9); l = -0.85 + 0.08 * s(7); lz = 0.15; rz = -0.15; }   // 스캔·검수
    else if (f < 0.6) { turn = -0.5; r = -1.0 + 0.35 * s(11); l = -1.0 - 0.35 * s(11); lean = 0.12; }                       // 박스 집어 접기
    else if (f < 0.85) { turn = 0; r = -1.15 + 0.1 * s(5); l = -0.7; rz = -0.35 * Math.sin((f - 0.6) / 0.25 * 9.4); lean = 0.15; }       // 넣고 테이핑
    else { const u = (f - 0.85) / 0.15; turn = -0.25 * u; r = -1.45 * Math.sin(Math.PI * Math.min(1, u * 1.2)); l = r; lean = 0.22 * Math.sin(Math.PI * u); } }   // 컨베이어로 밀기
  A.armL.rotation.set(l, 0, lz); A.armR.rotation.set(r, 0, rz); w.rotation.set(lean * 0.4, baseRy + turn, 0);
}
const naRecs = (() => { const m = []; for (const r of pools["수작업 라인"] || []) (m[r[3]] = m[r[3]] || []).push(r); return m; })();
function updateDesks(t) {
  const act = Math.min(ND, shiftDay(t) ? P.pack_staff_day : P.pack_staff_night);
  desks.forEach((d, k) => { d.w.visible = k < act; const i = findSeg(d.recs, t); const on = i >= 0 && t < d.recs[i][1]; d.busy = on;
    const f = on ? (t - d.recs[i][0]) / (d.recs[i][1] - d.recs[i][0]) : 0;
    poseWorker(d.w, f, on, t, k, d.side > 0 ? -Math.PI / 2 : Math.PI / 2);
    d.it.visible = on && f > 0.08 && f < 0.6; if (d.it.visible) d.it.material.color.set(itemColor(d.recs[i][4]));
    d.bx.visible = on && f >= 0.45; if (d.bx.visible) d.bx.position.x = d.x + d.side * (0.05 - (f > 0.85 ? (f - 0.85) / 0.15 * 0.5 : 0)) ; });
  const naAct = Math.min(NNA, shiftDay(t) ? P.na_staff_day : P.na_staff_night);
  naTables.forEach((n, i) => { n.w.visible = i < naAct; const rs = naRecs[i] || []; const j = findSeg(rs, t), on = j >= 0 && t < rs[j][1];
    const f = on ? (t - rs[j][0]) / (rs[j][1] - rs[j][0]) : 0; n.it.visible = on && f > 0.4; poseWorker(n.w, f, on, t, i + 500, n.rot); });
}
const palFill = new Map();
function updateBoxes(t) {
  let n = 0, nb = 0; occ.clear();
  for (const it of boxesV) { if ((it.br ? Math.min(it.tFirst, it.br.tin) : it.tFirst) > t) break; if (n >= MAXI) break;
    let p = itemPos(it, t), sc = BOX_SC[it.sz];
    if (!p && it.br && t >= it.br.tin && t < it.br.tout) { const q = brPos(it, t); p = [q[0], q[1], q[2], Math.PI / 2]; nb++; sc = BOX_SC[Math.min(it.sz, 1)]; }
    if (!p) continue;
    if (!(it.br && t >= it.br.tin && t < it.br.tout)) { if (occ.hit(p[0], p[1], p[2], 0.38)) continue; occ.add(p[0], p[1], p[2]); }
    put(boxIM, n++, p[0], p[1] + sc[1] / 2, p[2], sc[0], sc[1], sc[2], p[3] - Math.PI / 2); }
  done(boxIM, n);
  for (const L_ of brLift) L_.car.position.y = ivAt(L_.iv, t, CY) - 0.04;
  for (const S of brShut) S.sh.position.x = ivAt(S.iv, t, BR_X1);
  brLabel.element.textContent = BAG ? `출고 폴리백 버퍼 ${nb.toLocaleString()}개` : `출고 박스 버퍼 ${nb.toLocaleString()}박스`;
}
function totesAt(r, t) {         // 권역 r 출고 토트 현재 채움(S 환산), 현재 팔레트 적층 토트 수
  let f = 0, n = 0; const a = toteFillByRoute[r], i = lastIdx(a, t);
  if (i >= 0) { const ti = toteInfo.get(a[i][1]); f = ti && ti.t <= t ? 0 : a[i][2]; }
  const b = tplaceByRoute[r], j = lastIdx(b, t);
  if (j >= 0) { const cl = cageClose.get(b[j][4]); n = cl && cl[0] <= t ? 0 : b[j][5]; }
  return [f, n]; }
function lastIdx(arr, t) { let lo = 0, hi = arr.length - 1, a = -1; while (lo <= hi) { const m = (lo + hi) >> 1; if (arr[m][0] <= t) { a = m; lo = m + 1; } else hi = m - 1; } return a; }
const toteFill = new Map();
function updatePallets(t) {
  if (TOTE) for (let r = 0; r < R_ROUTES; r++) { const [f, n] = totesAt(r, t); toteFill.set(r, f); palFill.set(r, n);
    const [px, pz] = palSpot(r); pallet(px, 0, pz, loadH(n));
    const [tx, , tz] = toteSpot(r); if (f > 0) put(boxIM2, boxN2++, tx, 0.6 + Math.min(0.26, f / TCAP * 0.26) / 2, tz, 0.54, Math.min(0.26, f / TCAP * 0.26), 0.34, 0); }
  for (let r = 0; r < (TOTE ? 0 : R_ROUTES); r++) { const a = chutesByRoute[r]; let eq = 0, cur = null;
    for (const c of a) { if (c[0] > t) break; if (cur !== c[4]) { cur = c[4]; eq = 0; } eq += BOX_EQ[c[5]] || 1; }
    const cl = cur !== null ? cageClose.get(cur) : null; if (cl && cl[0] <= t) eq = 0;
    palFill.set(r, eq); const [px, pz] = palSpot(r); pallet(px, 0, pz, Math.min(1.5, eq / P.cage_capacity * 1.5)); }
  const stageN = new Array(D_OUT).fill(0), wrapBusy = new Array(NW).fill(false);
  for (const c of closed) {
    if (t < c.tc) continue;
    if (c.dl && t >= c.dl[1]) {             // 트럭 적재칸(앞쪽부터 2열) — 트럭과 함께 출차
      const tr = c.truck, off = truckOff(tr, t); if (off > 70) continue;
      const dx = outDockX(tr.dk), row = Math.floor(c.slot / 2), side = c.slot % 2 ? 0.62 : -0.62;
      pallet(dx + side, 0.68, SOUTH - 12.0 + row * 1.25 - off, loadH(c.eq), true); continue; }
    if (!c.dl && c.ld && t >= c.ld[1]) continue;
    const LD = c.dl || c.ld;
    const h = loadH(c.eq); const r = c.route >= 0 ? c.route : (c.id % R_ROUTES);
    const [px, pz] = palSpot(r), outP = [px, 0, pz - 1.9]; const dk = r % D_OUT, dx = outDockX(dk);
    const wi = c.wr ? Math.max(0, c.wr[3]) % NW : 0, wx = wrapX(wi);
    const stg = [dx + ((stageN[dk] % 2) ? 0.7 : -0.7), 0, -35.4 - Math.floor(stageN[dk] / 2) * 1.3];
    let p, wrapped = false, carry = false, ry = 0;
    if (!c.wr || t < c.wr[0]) { p = outP; if (!c.wr && LD && t >= LD[0] - 120) { p = lerp3(outP, stg, clamp01((t - (LD[0] - 120)) / 60)); carry = true; } }
    else if (t < c.wr[1]) { const f = (t - c.wr[0]) / Math.max(1, c.wr[1] - c.wr[0]);
      if (f < 0.3) { p = lerp3(outP, [wx, 0, WRAP_Z], ease(f / 0.3)); carry = true; } else { p = [wx, 0.08, WRAP_Z]; wrapped = f > 0.6; ry = (f - 0.3) * 30; wrapBusy[wi] = true; } }
    else if (!LD || t < LD[0]) { wrapped = true; const f = (t - c.wr[1]) / 40; p = f < 1 ? lerp3([wx, 0, WRAP_Z], stg, ease(f)) : stg; carry = f < 1; stageN[dk]++; }
    else { wrapped = true; const f = (t - LD[0]) / Math.max(1, LD[1] - LD[0]);
      const row = c.slot !== undefined ? Math.floor(c.slot / 2) : 4, side = c.slot % 2 ? 0.62 : -0.62, inZ = SOUTH - 12.0 + row * 1.25;
      p = alongPts([stg, [dx, 0, SOUTH + 1.5], [dx, 0.55, SOUTH - 1.2], [dx + side, 0.55, inZ]], f); carry = true; }
    let y = p[1]; if (carry) y += carrier(p[0], p[2], Math.PI, FORK_OUT);
    pallet(p[0], y, p[2], h, wrapped, ry);
  }
  wrappers.forEach((w, i) => { w.busy = wrapBusy[i]; w.car.position.y = w.busy ? 0.6 + 0.5 * (1 + Math.sin(t * 2)) : 0.6; });
}
const palRecs = pcells.map((c, k) => { const r = pools[`팔레타이저${k + 1}`] || []; return [r.filter(p => p[3] !== 1), r.filter(p => p[3] === 1)]; });
window.__pal = { palRecs, closed, deps: P.departures, W0, W1, D_OUT, outTrucks };
function palArm(a, recs, t, k, bp) {             // 버퍼 끝 박스 집기 → 들어 올려 → 권역 팔레트 위 → 내려놓기 → 복귀
  const i = findSeg(recs, t), on = i >= 0 && t < recs[i][1], home = [a.bx + 0.3, 2.7, -27.2];
  if (!on) { armTo(a, home); a.item.visible = false; return false; }
  const p = recs[i], f = (t - p[0]) / (p[1] - p[0]); const ti = TOTE ? toteInfo.get(p[4]) : null; const r = ti ? ti.route : routeOfO(p[4]); const [px, pz] = palSpot(r);
  const hh = 0.3 + loadH(palFill.get(r) || 0); if (ti) { const ts = toteSpot(r); bp = [ts[0], 0.62, ts[2]]; }
  const pick = [bp[0], (TOTE ? 0.95 : CY + 0.36), bp[2]], lift = [bp[0], 2.1, bp[2] - 0.4], over = [px, hh + 0.9, pz], drop = [px, hh + 0.32, pz];
  armTo(a, f < 0.3 ? lerp3(home, pick, ease(f / 0.3)) : f < 0.42 ? lerp3(pick, lift, ease((f - 0.3) / 0.12))
    : f < 0.72 ? lerp3(lift, over, ease((f - 0.42) / 0.3)) : f < 0.86 ? lerp3(over, drop, ease((f - 0.72) / 0.14)) : lerp3(drop, home, ease((f - 0.86) / 0.14)));
  a.item.visible = f > 0.3 && f < 0.86; return true;
}
function updatePalCells(t) {
  const peak = inPeak(t);
  pcells.forEach((c, k) => { const [ra, rb] = palRecs[k];
    if (c.worker) { const i = findSeg(ra, t), on = i >= 0 && t < ra[i][1]; c.busy = on; workAnim(c.worker, on, t, k); return; }
    c.busy = palArm(c.arm, ra, t, k, TOTE ? [c.cx, 0.6, BUF_Z] : BUF[k].pos(BUF_END[k]));
    if (c.armB) { const onB = palArm(c.armB, rb, t, k, BUF2[k].pos(BUF2_END[k])); c.busy = c.busy || onB;
      setLamp(c.lampB, peak ? 0 : 1, t); c.labB.element.style.opacity = peak ? 1 : 0.45; } });
}
// =============================================================== 입고 · 소분
function updateInbound(t) {
  inDocks.forEach(d => { d.tg.visible = false; });
  for (const tr of trucksIn) { const end = truckEnd.get(tr.id) ?? W1 + 1; const d = inDocks[tr.dock]; if (!d) continue;
    if (t >= tr.t - 40 && t < end + 40) { d.tg.visible = true; d.tg.position.x = WEST - 0.4 - (t < tr.t ? (tr.t - t) * 0.6 : (t > end ? (t - end) * 0.6 : 0)); } }
  const qN = new Array(L).fill(0), inTruck = new Map();
  for (const p of inPallets) {
    if (p.tArr !== null && t < p.tArr) continue;
    const dz = inDockZ(p.dock); let pos, carry = false, h = 1.2;
    if (p.u && t < p.u[0]) { const k = inTruck.get(p.dock) || 0; inTruck.set(p.dock, k + 1); if (k > 11) continue; pos = [WEST - 1.6 - (k % 6) * 1.6, 0.55, dz + (k < 6 ? -0.6 : 0.6)]; }
    else if (p.u && t < p.u[1]) { const f = (t - p.u[0]) / (p.u[1] - p.u[0]); const infeed = [-23.6, 0, depalZ(p.line)];
      if (f < 0.35) { pos = [WEST - 1.6, 0.55, dz]; const ap = lerp3([-27, 0, dz - 3], [WEST + 1.0, 0, dz], ease(f / 0.35)); carrier(ap[0], ap[2], -Math.PI / 2, FORK_IN); }
      else { pos = alongPts([[WEST - 1.0, 0, dz], [-27.5, 0, dz], [-27.5, 0, depalZ(p.line)], infeed], ease((f - 0.35) / 0.65)); carry = true; } }
    else { if (t >= p.tEnd) continue;
      const doneN = p.ds.filter(x => x[0] <= t).length; const left = p.u ? P.cases_per_pallet - doneN : p.ds.filter(x => x[0] > t).length;
      if (left <= 0) continue; h = 1.2 * left / P.cases_per_pallet; const q = qN[p.line]++; if (q > 5) continue;
      pos = q === 0 ? [-23.6, 0, depalZ(p.line)] : [-26.0 - (q - 1) * 1.4, 0, depalZ(p.line) - 1.6]; }
    let y = pos[1]; if (carry) y += carrier(pos[0], pos[2], -Math.PI / 2, FORK_IN);
    pallet(pos[0], y, pos[2], h);
  }
  depals.forEach((d, l) => { const recs = pools[`디팔레타이저${l + 1}`] || []; const i = findSeg(recs, t); const on = i >= 0 && t < recs[i][1]; d.busy = on;
    const home = [-21.6, 2.2, d.z + 0.3];
    if (!on) { armTo(d.arm, home); d.arm.item.visible = false; return; }
    const f = (t - recs[i][0]) / (recs[i][1] - recs[i][0]); const pk = [-23.6 + ((i % 3) - 1) * 0.3, 1.35, d.z + ((i % 2) - 0.5) * 0.3], dp = [-20.1, 1.3, d.z];
    armTo(d.arm, f < 0.4 ? lerp3(home, pk, ease(f / 0.4)) : f < 0.85 ? lerp3(pk, dp, ease((f - 0.4) / 0.45)) : lerp3(dp, home, (f - 0.85) / 0.15));
    d.arm.item.visible = f > 0.4 && f < 0.85; d.arm.item.scale.set(1.6, 2.0, 1.75); });
  let n = 0;
  for (const it of casesV) { if (it.tFirst > t) break; if (n >= 600) break; const p = itemPos(it, t); if (!p) continue;
    const open = t >= it.tOpen; put(caseIM, n++, p[0], p[1] + (open ? 0.13 : 0.16), p[2], 1, open ? 0.8 : 1, 1, p[3] - Math.PI / 2); }
  done(caseIM, n);
  cells.forEach((c, g) => { const a = cellBusy[g]; let on = null; const i = findSeg(a.map(x => [x.s]), t); if (i >= 0 && t < a[i].e) on = a[i];
    c.busy = !!on;
    if (c.worker) { workAnim(c.worker, c.busy, t, g); return; }
    const home = [c.x, 1.8, c.az]; if (!on || t < on.s + 4) { armTo(c.arm, home); c.arm.item.visible = false; return; }
    const f = ((t - on.s - 4) % 4.0) / 4.0; const pk = [c.x, 1.02, c.z + c.side * 0.65], up = [c.x, 1.45, (c.z + c.side * 0.65 + c.pz) / 2], tt = [c.x, 0.88, c.pz];
    armTo(c.arm, f < 0.3 ? lerp3(home, pk, ease(f / 0.3)) : f < 0.5 ? lerp3(pk, up, ease((f - 0.3) / 0.2)) : f < 0.75 ? lerp3(up, tt, ease((f - 0.5) / 0.25)) : lerp3(tt, home, (f - 0.75) / 0.25));
    c.arm.item.visible = f > 0.3 && f < 0.75; });
}
function truckOff(tr, t) { if (t < tr.arr) return Math.min(80, (tr.arr - t) * 1.2); if (t > tr.dep) return 0.35 * (t - tr.dep) ** 2; return 0; }
const trucksByDock = [...Array(D_OUT).keys()].map(dk => outTrucks.filter(x => x.dk === dk).sort((a, b) => a.arr - b.arr));
function updateTrucksOut(t) {
  outDocks.forEach((d, dk) => { let off = 1e9, docked = false;
    for (const tr of trucksByDock[dk]) { if (t < tr.arr - 60) break; if (t > tr.dep + 20) continue;
      off = truckOff(tr, t); docked = t >= tr.arr && t <= tr.dep; break; }
    const present = off < 70; d.tg.visible = present; d.tg.position.z = SOUTH - 0.4 - (present ? off : 0); d.door.visible = !docked;
    setLamp(d.lamp, docked ? 0 : 1, t); });
}

// =============================================================== 스카다
const ZN = P.labels;
const snapAt = t => { const s = P.snaps; let lo = 0, hi = s.length - 1, a = 0; while (lo <= hi) { const m = (lo + hi) >> 1; if (s[m].t <= t) { a = m; lo = m + 1; } else hi = m - 1; } return s[a]; };
const NORM = { inbound: 10, decant: 300, storage: 60, packing: 300, pack_desk: 100, na_line: 150, sortation: 300, shipping: 60 };
function zoneLevel(s, z) { const u = s.u[z] || [0, 0], q = s.q[z] ?? 0;
  if (u[1] === 0 && q > 0) return 2; if (q > NORM[z]) return 2; if (q > NORM[z] * 0.3 || (u[1] && u[0] / u[1] > 0.97 && q > 0)) return 1; return 0; }
const alarms = []; const curL = {}, run = {};
for (const s of P.snaps) { if (s.t < W0 - 4 * 3600 || s.t > W1) continue;
  for (const z of P.keys) { const l = zoneLevel(s, z);
    if (!run[z] || run[z].l !== l) run[z] = { l, n: 0 }; run[z].n++;
    if (run[z].n === 5 && curL[z] !== l) { if (curL[z] !== undefined) alarms.push({ t: s.t, z, l, msg: l === 0 ? `${ZN[z]} 정상 복귀` :
        `${ZN[z]} ${l === 2 ? "병목 경보" : "주의"} — 대기 ${s.q[z] ?? 0} ${P.unit[z] || ""}, 가동 ${(s.u[z] || [0, 0])[0]}/${(s.u[z] || [0, 0])[1]}` }); curL[z] = l; } } }
function fmt(t) { const d = new Date(Date.UTC(2026, 10, 9) + t * 1000); const p = v => String(v).padStart(2, "0");
  return `${p(d.getUTCMonth() + 1)}/${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}:${p(d.getUTCSeconds())}`; }
let focus = P.focus || "all", now = Math.max(W0, P.start || W0);
const FOCUS_KEYS = { all: P.keys, inbound: ["inbound"], decant: ["decant"], storage: ["storage"], packing: ["packing", "pack_desk", "na_line"],
  pack_desk: ["pack_desk"], na_line: ["na_line"], sortation: ["sortation"], shipping: ["shipping"] };
function spark(z) { const s = P.snaps.filter(x => x.t >= W0 - 7200 && x.t <= W1 + 1800); if (s.length < 2) return "";
  const vals = s.map(x => x.q[z] ?? 0), mx = Math.max(1, ...vals), w = 220, h = 34;
  const pts = vals.map((v, i) => `${(i / (vals.length - 1)) * w},${h - (v / mx) * h}`).join(" "); const cx = ((now - s[0].t) / (s[s.length - 1].t - s[0].t)) * w;
  return `<svg width="${w}" height="${h + 2}"><polyline fill="none" stroke="#38bdf8" stroke-width="1.5" points="${pts}"/><line x1="${cx}" x2="${cx}" y1="0" y2="${h}" stroke="#f43f5e"/></svg><div class="sub">대기 추세 (최대 ${mx})</div>`; }
const chip = (txt, c) => `<span class="chip" style="border-color:${c}">${txt}</span>`;
const THR = {}; for (const z in (P.thr || {})) { const m = new Map(); for (const k in P.thr[z]) m.set(+k, P.thr[z][k]); THR[z] = m; }
const thrHour = (z, t) => { const m = THR[z]; if (!m) return null; const m1 = Math.floor(t / 60); let n = 0; for (let k = m1 - 59; k <= m1; k++) n += m.get(k) || 0; return n; };
function updateScada(t, qCount) {
  const s = snapAt(t), zs = FOCUS_KEYS[focus] || P.keys;
  let h = `<div class="clock">${fmt(t)}</div>`;
  for (const z of zs) { const l = zoneLevel(s, z), u = s.u[z] || [0, 0], q = s.q[z] ?? 0;
    h += `<div class="card"><div class="ct"><i class="lp l${l}"></i>${ZN[z]}<b>${u[1] ? Math.round(100 * u[0] / u[1]) : 0}%</b></div>
      <div class="bar"><i class="l${l}" style="width:${u[1] ? Math.min(100, 100 * u[0] / u[1]) : 0}%"></i></div>
      <div class="sub">가동 ${u[0]}/${u[1]} · 대기 ${q} ${P.unit[z] || ""}</div>
      <div class="sub">처리 <b style="color:#e2e8f0">${(thrHour(z, t) ?? 0).toLocaleString()}</b> ${(P.thr_unit || {})[z] || ""}/시간 · ${(P.equip || {})[z] || ""}</div>${focus !== "all" ? spark(z) : ""}</div>`; }
  if (["all", "storage", "decant", "packing"].includes(focus)) { const c = {}; robotState.forEach(x => c[x] = (c[x] || 0) + 1);
    h += `<div class="card"><div class="ct">보관 로봇(AGV) ${NR}대</div><div class="sub">` + Object.keys(LED).map(k => chip(`${KN[k]} ${c[k] || 0}`, "#" + LED[k].toString(16).padStart(6, "0"))).join("") + "</div></div>"; }
  if (focus === "packing") { h += `<div class="card"><div class="ct">${BAG ? "포장 셀 (피스피킹 + 오토배거)" : `피킹 셀 · 레드 토트 여유 ${s.red ?? "-"} / ${P.red_totes}`}</div><table>` + stations.map((st, i) =>
      `<tr><td>${stName(i)}</td><td class="${st.busy ? "ok" : "warn"}">${st.busy ? "피킹" : "토트 대기"}</td><td>AGV 대기 ${qCount[i]}</td></tr>`).join("") + "</table></div>"; }
  if (focus === "sortation" || focus === "shipping") { h += `<div class="card"><div class="ct">권역 ${TOTE ? "토트 · " : ""}팔레트 적재</div><table>` + [...Array(R_ROUTES).keys()].map(r => { const f = palFill.get(r) || 0, cap = TOTE ? TPP : P.cage_capacity;
      return `<tr><td>R${r + 1} · PAL-${r % NP + 1}</td>${TOTE ? `<td>토트 ${Math.round(100 * (toteFill.get(r) || 0) / TCAP)}%</td>` : ""}<td><div class="bar"><i class="l0" style="width:${Math.min(100, 100 * f / cap)}%"></i></div></td><td>${Math.round(f)}/${cap}${TOTE ? "토트" : ""}</td></tr>`; }).join("") + "</table></div>"; }
  if (focus === "decant") { h += `<div class="card"><div class="ct">소분 셀</div><table>` + cells.map((c, g) => `<tr><td>DC-${String(g + 1).padStart(2, "0")} · 라인 ${c.l + 1}</td><td class="${c.busy ? "ok" : "warn"}">${c.busy ? "피킹 중" : "대기"}</td></tr>`).join("") + "</table></div>"; }
  const al = alarms.filter(a => a.t <= t && (focus === "all" || zs.includes(a.z))).slice(-8).reverse();
  h += `<div class="card"><div class="ct">경보 이력</div>` + (al.length ? al.map(a => `<div class="al l${a.l}">${fmt(a.t).slice(6, 11)} ${a.msg}</div>`).join("") : `<div class="sub">없음</div>`) + "</div>";
  document.getElementById("scada").innerHTML = h;
  stations.forEach((st, i) => { const lv = !st.busy && qCount[i] === 0 ? 1 : (qCount[i] > 5 ? 2 : 0); setLamp(st.lamp, lv, t);
    st.lab.element.textContent = `${stName(i)} · AGV 대기 ${qCount[i]}`; st.lab.element.className = "tag eq " + (lv === 2 ? "bad" : lv === 1 ? "warn" : ""); });
  const lv = z => zoneLevel(s, z);
  pcells.forEach(c => setLamp(c.lamp, c.busy ? lv("sortation") : 1, t)); wrappers.forEach(w => setLamp(w.lamp, w.busy ? 0 : 1, t));
  depals.forEach(d => setLamp(d.lamp, d.busy ? lv("decant") : 1, t)); cells.forEach(c => setLamp(c.lamp, c.busy ? 0 : 1, t));
  outDocks.forEach(d => setLamp(d.lamp, d.tg.visible ? lv("shipping") : 1, t)); inDocks.forEach(d => setLamp(d.lamp, d.tg.visible ? lv("inbound") : 1, t));
  chargers.forEach((c, i) => { c.led.material.emissiveIntensity = 0.6 + 0.4 * Math.sin(t * 2 + i); });
}

// =============================================================== 선택(클릭)
const ray = new THREE.Raycaster(), mouse = new THREE.Vector2();
labelR.domElement.addEventListener("click", ev => {
  const rc = renderer.domElement.getBoundingClientRect();
  mouse.set(((ev.clientX - rc.left) / rc.width) * 2 - 1, -((ev.clientY - rc.top) / rc.height) * 2 + 1); ray.setFromCamera(mouse, camera);
  const targets = [rbBody, ...stations.map(s => s.g), ...chargers.map(c => c.g), ...desks.map(d => d.g), ...pcells.map(c => c.g), ...cells.map(c => c.g)];
  const hits = ray.intersectObjects(targets, true); const info = document.getElementById("info");
  if (!hits.length) { info.style.display = "none"; return; }
  const h = hits[0]; let html = "";
  if (h.object === rbBody) { const r = h.instanceId, a = rseg[r], i = findSeg(a, now), s = i >= 0 ? a[i] : null, on = s && now < s[1];
    html = `<b>보관 로봇(AGV) RB-${String(r + 1).padStart(3, "0")}</b><br>상태: ${on ? KN[s[3]] : "유휴"}` + (on ? `<br>구간 ${fmt(s[0]).slice(6)} → ${fmt(s[1]).slice(6)}` : "")
      + `<br>재생 구간 작업: 반출 ${a.filter(x => x[3] === "fetch").length} · 입고 적치 ${a.filter(x => x[3] === "store").length}`; }
  else { const u = h.object.userData;
    if (u.kind === "station") { const st = stations[u.id]; const rec = st.picks.filter(p => p[1] <= now && p[1] > now - 600);
      html = `<b>${BAG ? "포장 셀" : "피킹 셀"} ${stName(u.id)}</b> (${PICK_WORKER ? "작업자" : BAG ? `피스피킹 로봇 + 오토배거 ${P.stations[u.id].bag}` : "피스피킹 로봇"})<br>`
        + (BAG ? `최근 10분 폴리백 ${bagRecs[u.id].filter(b => b.tb <= now && b.tb > now - 600).length}개<br>` : "") + `상태: ${st.busy ? "피킹 중" : "토트 대기"}<br>최근 10분 피킹 ${rec.length}회 · 실패 ${rec.filter(p => p[4] === 0).length}회<br>환산 UPH ${rec.filter(p => p[4] === 1).length * 6}`; }
    else if (u.kind === "charger") html = `<b>충전기 CH-${String(u.id + 1).padStart(2, "0")}</b><br>충전 중 ${rseg.reduce((n, a) => { const i = findSeg(a, now); return n + (i >= 0 && now < a[i][1] && a[i][3] === "charge" && a[i][5] === u.id ? 1 : 0); }, 0)}대`;
    else if (u.kind === "desk") { const d = desks[u.id]; const rec = d.recs.filter(p => p[1] <= now && p[1] > now - 600);
      html = `<b>포장대 ${u.id + 1}</b><br>상태: ${d.busy ? "검수·박스 포장 중" : "대기"}<br>최근 10분 포장 ${rec.length}건`; }
    else if (u.kind === "pal") { const recs = pools[`팔레타이저${u.id + 1}`] || []; const rec = recs.filter(p => p[1] <= now && p[1] > now - 600);
      html = `<b>팔레타이저 PAL-${String(u.id + 1).padStart(2, "0")}</b><br>담당 권역 ${routesOf(u.id).map(r => "R" + (r + 1)).join(", ")}<br>최근 10분 적재 ${rec.length}${TOTE ? "토트" : BAG ? "폴리백" : "박스"}`; }
    else if (u.kind === "cell") { const c = cells[u.id]; const rec = cellBusy[u.id].filter(p => p.e <= now && p.e > now - 600);
      html = `<b>소분 셀 DC-${String(u.id + 1).padStart(2, "0")}</b> (라인 ${c.l + 1})<br>상태: ${c.busy ? "디캡·피스피킹 중" : "대기"}<br>최근 10분 처리 ${rec.length}케이스 (${rec.length * P.units_per_case}개)`; } }
  info.innerHTML = html; info.style.display = html ? "block" : "none";
});

// =============================================================== 카메라
const VIEWS = {
  all: [[-75, 105, -125], [32, 0, 22]], inbound: [[-6, 18, 30], [-30, 0, 46]], decant: [[-1, 10, depalZ(0) - 11], [-14, 0.5, depalZ(0) + 2]],
  storage: [[13.2, 6.5, 0.5], [13.2, 3.5, 26]], packing: [[22, 7, -12], [18, 1, -1.5]], pack_desk: [[50, 14, -28], [64, 0, -12]],
  na_line: [[76, 12, -28], [85, 0, -12]], sortation: [[30, 12, -14], [40, 0, -27]], shipping: [[45, 22, -66], [45, 0, -36]],
};
let camAnim = null;
function setView(k) { if (k in FOCUS_KEYS) focus = k; const v = VIEWS[k] || VIEWS.all;
  camAnim = { p0: camera.position.clone(), t0: controls.target.clone(), p1: new THREE.Vector3(...v[0]), t1: new THREE.Vector3(...v[1]), s: performance.now() };
  document.getElementById("cam").value = k; }
const camSel = document.getElementById("cam");
const CAMS = { all: "센터 전체", inbound: ZN.inbound, decant: ZN.decant, storage: ZN.storage, packing: BAG ? "④ 포장 셀" : "④ 피킹 셀", ...(BAG ? {} : { pack_desk: ZN.pack_desk }), na_line: ZN.na_line, sortation: ZN.sortation, shipping: ZN.shipping };
camSel.innerHTML = Object.entries(CAMS).map(([k, v]) => `<option value="${k}">${v}</option>`).join("");
camSel.onchange = e => setView(e.target.value);
camera.position.set(...(VIEWS[focus] || VIEWS.all)[0]); controls.target.set(...(VIEWS[focus] || VIEWS.all)[1]);

// =============================================================== 재생 루프
let playing = true, lastMs = null;
const slider = document.getElementById("sl"); slider.min = W0; slider.max = W1; slider.step = 1;
slider.oninput = () => { now = +slider.value; };
document.getElementById("play").onclick = () => { playing = !playing; document.getElementById("play").textContent = playing ? "⏸" : "▶"; };
document.getElementById("lbl").onchange = e => { labelR.domElement.style.display = e.target.checked ? "" : "none"; };
document.getElementById("wall").onchange = e => { walls.visible = e.target.checked; };
document.getElementById("bins").onchange = e => { window.__bins.visible = e.target.checked; };
const wrapEl = document.getElementById("wrap");
if (host.clientWidth < 760) wrapEl.classList.add("noscada");
document.getElementById("sctg").onclick = () => wrapEl.classList.toggle("noscada");
let hud = 0;
function frame(ms) {
  requestAnimationFrame(frame);
  if (lastMs !== null && playing) { now += (ms - lastMs) / 1000 * (+document.getElementById("spd").value); if (now > W1) now = W0; }
  lastMs = ms;
  if (tour) tourFrame();
  else if (camAnim) { const f = Math.min(1, (performance.now() - camAnim.s) / 1200), e = ease(f);
    camera.position.lerpVectors(camAnim.p0, camAnim.p1, e); controls.target.lerpVectors(camAnim.t0, camAnim.t1, e); if (f >= 1) camAnim = null; }
  controls.update();
  amrN = palN = loadN = filmN = forkN = boxN2 = 0;
  const qCount = updateRobots(now);
  updatePickCells(now); updateReds(now); updateDesks(now);
  updatePallets(now); updateBoxes(now); updatePalCells(now);
  updateInbound(now); updateTrucksOut(now);
  done(amrIM, amrN); done(palIM, palN); done(loadIM, loadN); done(filmIM, filmN); done(boxIM2, boxN2);
  window.__st = { amrN, palN, loadN, forkN, now, nIn: inPallets.length, nBox: boxIM.count, nRed: redIM.count, nCase: caseIM.count };
  for (let k = forkN; k < forkPool.length; k++) forkPool[k].visible = false;
  if (++hud % 6 === 0) { updateScada(now, qCount); slider.value = now; document.getElementById("clk").textContent = fmt(now); }
  renderer.render(scene, camera); labelR.render(scene, camera);
}
window.addEventListener("resize", () => { renderer.setSize(host.clientWidth, host.clientHeight); labelR.setSize(host.clientWidth, host.clientHeight);
  camera.aspect = host.clientWidth / host.clientHeight; camera.updateProjectionMatrix(); });

// =============================================================== 카메라 투어 (시연 영상용)
const T0 = trucksIn.find(x => x.t >= W0 && x.t < W1 - 300);
const tdz = inDockZ(T0 ? T0.dock : D_IN - 1), dz0 = depalZ(0), pk1 = Math.min(1, NP - 1), pcx = cellX(pk1), wx0 = wrapX(0), px0 = PLX(0);
const TD = outTrucks.filter(x => x.dep >= W0 + 240 && x.dep < W1 - 150 && x.list.length >= TRUCK_CAP).sort((a, b) => a.dep - b.dep)[0]
  || outTrucks.filter(x => x.dep >= W0 && x.dep < W1).sort((a, b) => a.dep - b.dep)[0];
const tdx = TD ? outDockX(TD.dk) : 45;
const bagN = b => P.stations.filter(x => x.bag === b).length;
const nb = (v, u = "") => `<b style="color:#f8fafc">${v}${u}</b>`;
const TOUR = [
  { n: "개요", title: "K-AFC 1호 — 24시간 무인 풀필먼트 센터", dur: 9, spd: 5,
    p: [[-85, 100, -125], [125, 95, -100]], t: [[32, 0, 25], [32, 0, 25]],
    body: `입고 → 소분 → 보관 → 피킹 → 포장 → 팔레타이징 → 출고까지 하나의 시뮬레이션 궤적으로 재생. 화면의 모든 로봇·토트·${BAG ? "폴리백" : "박스"}·팔레트는 모델이 계산한 개별 이벤트.` },
  { n: "① 입고", title: "트럭 도착 · 팔레트 AMR 하역", dur: 10, spd: 5, at: T0 ? T0.t - 20 : null,
    p: [[-18, 10, tdz - 16], [-21, 7, tdz - 8]], t: [[-32, 1, tdz], [-31, 1, tdz]],
    body: `입고 도크 ${nb(D_IN)}곳. 팔레트 AMR이 트럭에서 팔레트를 빼내 디팔레타이저 앞 투입 위치에 하역.` },
  { n: "② 입고 처리", title: "로봇 디팔레타이징 → 케이스 컨베이어", dur: 9, spd: 2,
    p: [[-15, 5.5, dz0 - 8], [-18, 4.5, dz0 - 5.5]], t: [[-22, 1.2, dz0 + 1], [-21, 1.2, dz0 + 1]],
    body: `디팔레타이저 ${nb(L)}라인. 로봇이 팔레트에서 케이스를 한 개씩 내려 소분 셀로 투입.` },
  { n: "② 입고 처리", title: "디캡 · 피스피킹 → AGV 위 블루 토트", dur: 10, spd: 2,
    p: [[-8, 4.5, dz0 - 7], [-15, 4, dz0 - 6]], t: [[-13, 0.8, dz0 + 1], [-17, 0.8, dz0 + 1]],
    body: `소분 셀 ${nb(NDC)}곳. 로봇이 케이스 윗면을 제거하고 상품을 낱개로 집어 AGV 위 블루 토트에 적입. 토트가 ${nb(P.units_per_bin)}개 차면 AGV가 랙으로 적치 출발.` },
  { n: "② 입고 처리", title: "빈 케이스 분리 배출 (상부 라인)", dur: 8, spd: 5,
    p: [[-12, 7, dz0 - 4], [-13, 8, 58]], t: [[-4.6, 2.9, dz0 + 10], [-4.6, 1.5, 74.5]],
    body: `소분이 끝난 빈 케이스는 상부 배출 컨베이어를 타고 압축기로 분리 배출. AGV 주행로와 동선 분리.` },
  { n: "③ 보관", title: "큐브형 랙 — 보관 로봇(AGV) 통로 주행", dur: 10, spd: 5,
    p: [[13.2, 3.2, 0.5], [13.2, 3.2, 42]], t: [[13.2, 2.6, 20], [13.2, 2.6, 75]],
    body: `20통로 × 125열 × 22단, 블루 토트 약 11만 개. 보관 로봇 ${nb(NR)}대가 반출·반납·적치·충전을 반복. 로봇 LED 색은 현재 작업 상태.` },
  ...(BAG ? [
  { n: "④ 포장", title: "블루 토트 → 피스피킹 로봇 → 오토배거 폴리백", dur: 12, spd: 2,
    p: [[5, 5.2, -8.8], [17, 5.2, -8.8]], t: [[6, 0.8, -2.4], [18, 0.8, -2.4]],
    body: `포장 셀 ${nb(NS)}곳 (폴리백 S ${nb(bagN("S"))} · M ${nb(bagN("M"))} · L ${nb(bagN("L"))}). AGV가 블루 토트를 셀에 도킹하면 피스피킹 로봇이 주문 상품을 집어 오토배거의 폴리백에 바로 투입. 주문 상품이 다 담기면 실링·송장 부착(4.5초) 후 출고 컨베이어로 배출 — 작업자 없음.` },
  { n: "④ 포장 → 출고", title: "폴리백 출고 컨베이어 → 집하", dur: 9, spd: 5,
    p: [[34, 13, -15], [NAX0 + 15, 17, -21]], t: [[44, 0.5, -4], [NAX0 + 1, 0.5, -12]],
    body: `셀마다 나온 폴리백은 출고 컨베이어 한 줄로 합류해 ⑤ 출고 처리로 이동. 로봇 취급 한계를 넘는 자동화 불가 주문(파손주의·3 kg 초과·대형)만 울타리로 분리한 예외 처리 구역에서 작업자가 폴리백으로 포장 — 양면 작업 라인(작업대 ${nb(P.na_stations)}대, 반출 컨베이어로 집하선 직결).` },
  ] : [
  { n: "④ 피킹", title: "블루 토트 → 피스피킹 → 레드 토트", dur: 11, spd: 2,
    p: [[6, 4.2, -8.5], [22, 4.2, -8.5]], t: [[6, 1, -1.5], [22, 1, -1.5]],
    body: `피킹 셀 ${nb(NS)}곳. AGV가 블루 토트를 셀에 도킹하면 로봇이 주문 상품만 꺼내 주문별 레드 토트에 적입. 한 주문의 레드 토트는 순환 라인을 돌며 여러 셀에서 상품 수령(합포장).` },
  { n: "④ 피킹 → 포장", title: "레드 토트 순환 라인 → 포장대 공급", dur: 9, spd: 5,
    p: [[40, 9, -12], [px0 - 4, 10, -16]], t: [[52, 1, -4], [px0, 0.5, -10]],
    body: `주문 상품이 모두 담긴 레드 토트는 포장대 라인으로 분기. 동시 순환 레드 토트는 ${nb(P.red_totes)}개로 제한, 빈 토트는 하부 반송 라인으로 복귀.` },
  { n: "④' 포장", title: "작업자 검수 · 박스 포장", dur: 10, spd: 2,
    p: [[px0 - 7, 3.6, -8], [px0 - 6, 3.2, -17]], t: [[px0, 1, -10], [px0, 1, -16]],
    body: `포장대 ${nb(P.pack_desks)}곳 (주간 ${nb(P.pack_staff_day)}명 · 야간 ${nb(P.pack_staff_night)}명). 작업자가 레드 토트 상품을 검수하고 박스에 포장해 출고 컨베이어로 투입.` },
  ]),
  { n: "⑤ 출고 처리", title: TOTE ? "소터 → 권역 출고 토트 → 토트 팔레타이징" : "출고 컨베이어 → 로봇 팔레타이징 (권역별)", dur: 11, spd: 2,
    p: [[pcx - 7, 5.5, -19], [pcx + 7, 5.5, -19.5]], t: [[pcx, 1, -26], [pcx, 1, -26]],
    body: TOTE ? `폴리백은 소터 본선에서 분기 슈트로 떨어져 배송 권역 ${nb(R_ROUTES)}개의 출고 토트에 적입. 토트가 차거나 출차 마감 시 토트 팔레타이저 ${nb(NP)}대(1대당 권역 팔레트 ${nb(Math.round(R_ROUTES / NP))}개)가 토트를 층당 4개 × 5단으로 적층.`
      : `팔레타이저 ${nb(NP)}대가 배송 권역 ${nb(R_ROUTES)}개별 팔레트에 ${BAG ? "폴리백" : "박스"}을 적재. 팔레트 높이는 실제 적재량에 비례.` },
  { n: "⑤ 출고 처리", title: "랩핑 · 출고 대기", dur: 8, spd: 5,
    p: [[wx0 - 9, 6, -25], [wx0 + 7, 6, -26]], t: [[wx0, 1, -32], [wx0 + 4, 1, -33]],
    body: `적재가 끝난 팔레트는 AMR이 자동 랩핑기(${nb(NW)}대)로 옮겨 필름을 감은 뒤 출고 도크로 이송.` },
  { n: "⑥ 출고", title: "팔레트 AMR 상차 → 트럭 만차 출차", dur: 11, spd: 10, at: TD ? TD.dep - 40 : null,
    p: [[tdx + 24, 17, SOUTH - 26], [tdx + 18, 15, SOUTH - 34]], t: [[tdx - 2, 0.5, SOUTH - 8], [tdx - 2, 0.5, SOUTH - 14]],
    body: `출고 도크 ${nb(D_OUT)}곳. 랩핑이 끝난 팔레트는 AMR이 바로 도크의 트럭에 상차. 트럭에 ${nb(TRUCK_CAP)}팔레트가 차면 출차, 다음 트럭 접안.` },
  { n: "3D 스카다", title: "구역별 가동률 · 대기 · 경보 실시간 감시", dur: 10, spd: 5, scada: true,
    p: [[-70, 85, -105], [-40, 95, -120]], t: [[30, 0, 25], [30, 0, 25]],
    body: `오른쪽 패널에서 구역별 가동률·대기량·경보 이력을, 설비 경광등으로 정상/주의/병목 상태 확인. 왼쪽 메뉴에서 설비 수 ±1 변경 시 즉시 재시뮬레이션.` },
];
let tour = null;
const tourBtn = document.getElementById("tour"), cap = document.getElementById("tourcap");
function tourStep(i) {
  const st = TOUR[i]; tour.i = i; tour.s = performance.now(); camAnim = null;
  tour.c0 = camera.position.clone(); tour.g0 = controls.target.clone();
  if (st.at != null) now = Math.max(W0, Math.min(W1, st.at));
  document.getElementById("spd").value = String(st.spd);
  wrapEl.classList.toggle("noscada", !st.scada);
  cap.querySelector(".tn").textContent = `${st.n} · ${i + 1} / ${TOUR.length}`;
  cap.querySelector(".tt").textContent = st.title; cap.querySelector(".tb").innerHTML = st.body;
}
function startTour() { tour = { scada: wrapEl.classList.contains("noscada"), spd: document.getElementById("spd").value, lbl: labelR.domElement.style.display };
  playing = true; document.getElementById("play").textContent = "⏸"; labelR.domElement.style.display = "none";
  cap.style.display = "block"; tourBtn.classList.add("on"); tourBtn.textContent = "■ 투어 종료"; tourStep(0); }
function stopTour() { if (!tour) return; wrapEl.classList.toggle("noscada", tour.scada); document.getElementById("spd").value = tour.spd;
  labelR.domElement.style.display = tour.lbl; cap.style.display = "none"; tourBtn.classList.remove("on"); tourBtn.textContent = "🎬 투어"; tour = null; }
tourBtn.onclick = () => (tour ? stopTour() : startTour());
labelR.domElement.addEventListener("pointerdown", () => stopTour());
window.addEventListener("keydown", e => { if (e.key === "Escape") stopTour(); });
function tourFrame() {
  const st = TOUR[tour.i], e = (performance.now() - tour.s) / 1000, u = Math.min(1, e / st.dur);
  const v = a => new THREE.Vector3(...a), pp = v(st.p[0]).lerp(v(st.p[1]), u), tt = v(st.t[0]).lerp(v(st.t[1]), u);
  const b = ease(Math.min(1, e / 1.6));
  camera.position.copy(tour.c0).lerp(pp, b); controls.target.copy(tour.g0).lerp(tt, b);
  cap.querySelector(".tp i").style.width = `${u * 100}%`;
  if (u >= 1) { if (tour.i + 1 < TOUR.length) tourStep(tour.i + 1); else stopTour(); }
}
if (focus !== "all") setView(focus);
document.getElementById("loading").style.display = "none";
requestAnimationFrame(frame);
