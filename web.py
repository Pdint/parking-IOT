"""Flask 관리 화면 + 파이 #2(입구 카메라·LCD·차단봉 서보) API (파이 #1에서 실행, main_pi.py가 띄운다)

API
  GET  /api/status                         전체 상태
  POST /api/entry/sync {}                  파이 #2가 0.3초마다 → {"capture": 촬영 요청 번호|null, "lcd1", "lcd2", "gates", "beeps"}
  POST /api/entry    {"plate", "seq", "kind"}      파이 #2가 찍은 번호판 → {"ok", "reason", "spot", "open", "lcd1", "lcd2", "gates", "beeps"}
  POST /api/exit     {"plate": "12가3456"}  출차 처리(테스트·외부용) → {"open", "spot"}
  POST /api/reserve  {"plate": "...", "action": "add" | "remove"}   예약은 한 대만 (이미 있으면 409)
  GET  /api/find?q=12가3456 | q=3456       내 차 찾기 (차량 번호 전체 또는 뒷자리 4자리)
  POST /api/manual/enter {"plate"}         번호판 직접 입력 입차
  POST /api/manual/exit  {"plate"}         번호판 직접 입력 출차 (출차 차단봉도 연다)
  POST /api/manual/gate  {"gate": "entry" | "exit"}
"""
from flask import Flask, jsonify, request

from plate_ocr import normalize

# 주의: 로그인 기능이 없다. 수업 시연용 핫스팟 안에서만 쓸 것.


def create_app(controller):
    app = Flask(__name__)
    # 한글을 \uXXXX로 바꾸지 않게. Flask 2.2+는 app.json, 그 전(파이 Bullseye의 Flask 1.1)은 설정값
    if hasattr(app, "json") and hasattr(app.json, "ensure_ascii"):
        app.json.ensure_ascii = False
    else:
        app.config["JSON_AS_ASCII"] = False

    def body():
        return request.get_json(silent=True) or {}

    @app.route("/", methods=["GET"])
    def index():
        return PAGE

    @app.route("/api/status", methods=["GET"])
    def status():
        return jsonify(controller.status())

    @app.route("/api/exit", methods=["POST"])
    def exit_car():
        return jsonify(controller.handle_exit(body().get("plate")))

    @app.route("/api/entry", methods=["POST"])
    def entry_car():
        d = body()
        seq = d.get("seq")
        return jsonify(controller.entry_request(d.get("plate"), seq if isinstance(seq, int) else None,
                                                kind=d.get("kind")))

    @app.route("/api/entry/sync", methods=["POST"])
    def entry_sync():
        return jsonify(controller.entry_sync())

    @app.route("/api/reserve", methods=["POST"])
    def reserve():
        data = body()
        plate = normalize(data.get("plate"))
        if plate is None:
            return jsonify({"ok": False, "error": "번호판 형식이 아닙니다 (예: 123가4567)"}), 400
        if data.get("action", "add") == "remove":
            controller.cancel_reservation(plate)
        else:
            ok, error = controller.reserve(plate)
            if not ok:
                return jsonify({"ok": False, "error": error}), 409
        return jsonify({"ok": True, "reservations": controller.db.reservations()})

    @app.route("/api/find", methods=["GET"])
    def find():
        # q: 차량 번호 전체('12가 3456') 또는 뒷자리 4자리('3456'). last4=는 예전 주소 호환용
        q = "".join((request.args.get("q") or request.args.get("last4") or "").split())
        if q.isdigit() and len(q) == 4:
            return jsonify({"ok": True, "cars": controller.find(q)})
        plate = normalize(q)
        if plate is None:
            return jsonify({"ok": False, "error": "차량 번호(예: 12가3456) 또는 뒷자리 숫자 4자리를 입력하세요"}), 400
        return jsonify({"ok": True, "cars": controller.find(plate)})

    @app.route("/api/manual/enter", methods=["POST"])
    def manual_enter():
        plate = normalize(body().get("plate"))
        if plate is None:
            return jsonify({"ok": False, "error": "번호판 형식이 아닙니다 (예: 12가3456)"}), 400
        r = controller.admit(plate)
        return jsonify({"ok": r["ok"], "reason": r["reason"], "spot": r["spot"]})

    @app.route("/api/manual/exit", methods=["POST"])
    def manual_exit():
        plate = normalize(body().get("plate"))
        if plate is None:
            return jsonify({"ok": False, "error": "번호판 형식이 아닙니다 (예: 12가3456)"}), 400
        r = controller.handle_exit(plate)
        if r["open"]:
            controller.open_exit_gate()
        return jsonify({"ok": r["open"], **r})

    @app.route("/api/manual/gate", methods=["POST"])
    def manual_gate():
        gate = body().get("gate")
        if gate == "entry":
            controller.open_entry_gate()
        elif gate == "exit":
            controller.open_exit_gate()
        else:
            return jsonify({"ok": False, "error": "gate는 entry 또는 exit"}), 400
        return jsonify({"ok": True})

    return app


PAGE = """<!doctype html>
<html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>미니 주차장</title>
<style>
  :root { --bg:#f3f4f6; --card:#fff; --ink:#111827; --sub:#6b7280; --line:#e5e7eb;
          --red:#dc2626; --orange:#f59e0b; --blue:#2563eb; --lot:#e5e7eb; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--ink);
         font-family:system-ui,-apple-system,"Malgun Gothic","Noto Sans KR",sans-serif; }
  main { max-width:720px; margin:0 auto; padding:12px 16px 40px; }
  h1 { font-size:20px; margin:8px 0 12px; display:flex; justify-content:space-between; align-items:baseline; }
  h1 small { font-size:12px; color:var(--sub); font-weight:400; }
  h2 { font-size:15px; margin:0 0 10px; }
  .part { font-size:13px; color:var(--sub); font-weight:600; margin:22px 0 8px; display:flex; align-items:center; gap:8px; }
  .part::after { content:""; flex:1; border-top:1px solid #d1d5db; }
  section { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px; margin-bottom:12px; }
  /* 주차장 구조: 가운데 섬에 2행 2열, 칸은 가로로 길고 차는 좌우로 들어간다. 입구 오른쪽, 출구 왼쪽 */
  .lot { display:grid; grid-template-columns:28px minmax(0,1fr) 28px; gap:6px; align-items:center;
         background:var(--lot); border-radius:10px; padding:12px 6px; }
  .way { font-size:11px; color:var(--sub); text-align:center; line-height:1.3; }
  .way b { display:block; font-size:16px; }
  .island { display:grid; grid-template-columns:minmax(0,1fr) 6px minmax(0,1fr); gap:8px 0; }
  .wall { grid-column:2; grid-row:1 / span 2; background:#9ca3af; border-radius:3px; }
  .spot { min-height:76px; min-width:0; border-radius:8px; border:2px solid #9ca3af; background:#fff; color:var(--ink);
          display:flex; flex-direction:column; justify-content:center; align-items:center; gap:2px;
          margin:0 6px; padding:4px; text-align:center; }
  .spot b { font-size:22px; line-height:1.1; }
  .spot span { font-size:11px; color:var(--sub); }
  .spot.busy { background:var(--red); border-color:var(--red); color:#fff; }
  .spot.busy span { color:#fee2e2; }
  .spot.blink { background:var(--red); border-color:var(--red); color:#fff; animation:blink .6s steps(2,start) infinite; }
  .spot.blink span { color:#fff; }
  @keyframes blink { to { background:#7f1d1d; } }
  .spot.rsv { border-style:dashed; border-color:var(--orange); cursor:pointer; }
  .spot.rsv.busy { border-style:solid; border-color:var(--red); }
  .spot .warn { color:#fff; background:#c62828; border-radius:4px; padding:0 4px; }
  .free { font-size:26px; font-weight:700; margin:12px 0 0; }
  .free small { font-size:13px; color:var(--sub); font-weight:400; margin-left:6px; }
  .legend { display:flex; gap:12px; font-size:12px; color:var(--sub); margin-top:6px; flex-wrap:wrap; }
  .legend i { display:inline-block; width:12px; height:12px; border-radius:3px; vertical-align:-2px; margin-right:4px;
              border:2px solid #9ca3af; background:#fff; }
  .legend i.busy { background:var(--red); border-color:var(--red); }
  .legend i.rsv { border:2px dashed var(--orange); }
  .rsvbox { display:none; margin-top:12px; padding:12px; border:1px solid var(--orange); border-radius:10px; background:#fffbeb; }
  ul { list-style:none; margin:0; padding:0; }
  li { padding:7px 0; border-top:1px solid var(--line); font-size:14px; display:flex; gap:8px; justify-content:space-between; align-items:center; }
  li:first-child { border-top:0; }
  li time, .sub { color:var(--sub); font-size:12px; white-space:nowrap; }
  .empty { color:var(--sub); font-size:13px; }
  .row { display:flex; gap:8px; flex-wrap:wrap; }
  input { flex:1 1 130px; min-width:0; font-size:16px; padding:10px; border:1px solid var(--line); border-radius:8px; }
  button { font-size:15px; padding:10px 14px; border:0; border-radius:8px; background:var(--blue); color:#fff; }
  button.ghost { background:#e5e7eb; color:var(--ink); } button.small { padding:4px 10px; font-size:13px; }
  .msg { font-size:14px; margin-top:8px; min-height:1.2em; }
  .warn { color:#c62828; font-weight:600; }
  .result { font-size:17px; font-weight:600; }
  .where { font-size:13px; text-align:right; }
  .where b { color:var(--blue); }
  .kind { display:inline-block; font-size:11px; padding:1px 6px; border-radius:6px; margin-left:6px; vertical-align:1px;
          background:#f3f4f6; color:#374151; }
  .kind-ev { background:#dbeafe; color:#1e40af; } .kind-biz { background:#fef3c7; color:#92400e; }
</style></head><body><main>
<h1>미니 주차장 <small id="clock"></small></h1>

<div class="part">이용자</div>
<section><h2>주차 현황</h2>
  <div class="lot">
    <div class="way"><b>←</b>출구</div>
    <div class="island" id="spots"></div>
    <div class="way"><b>←</b>입구</div>
  </div>
  <div class="legend"><span><i></i>빈 칸</span><span><i class="busy"></i>사용 중</span>
    <span><i class="rsv"></i>예약석 (눌러서 예약)</span></div>
  <p class="free"><span id="free"></span><small>일반석 빈자리</small></p>
  <div class="sub" id="held" style="display:none;white-space:normal">예약석에 다른 차가 있어서, 곧 올 예약 차량을 위해 일반석 1칸을 남겨 둬요</div>
  <div class="rsvbox" id="rsvBox">
    <b id="rsvTitle">예약석 예약</b>
    <div class="sub" id="rsvHelp" style="margin:4px 0 8px;white-space:normal">들어올 차의 번호를 적으면 그 차가 오면 예약석으로 안내해요</div>
    <div class="row" id="rsvForm"><input id="rsvPlate" maxlength="20" placeholder="차량 번호 (예: 123가4567)"
        onkeydown="if(event.key==='Enter')reserve('add')">
      <button onclick="reserve('add')">예약</button></div>
    <button class="ghost small" style="margin-top:8px" onclick="closeRsv()">닫기</button>
    <div class="msg" id="rsvMsg"></div>
  </div>
</section>

<section><h2>내 차 찾기</h2>
  <div class="row"><input id="findQ" maxlength="20" placeholder="차량 번호 (예: 12가3456) 또는 뒷자리 4자리"
      onkeydown="if(event.key==='Enter')findCar()">
    <button onclick="findCar()">찾기</button></div>
  <div class="msg" id="findMsg"></div>
</section>

<div class="part">관리자</div>
<section><h2>주차 중인 차량</h2>
  <div class="msg warn" id="offline" style="display:none;margin-top:0">파이 #2(입구 카메라·LCD·차단봉·부저)와 연결이 끊겼어요. 전원·Wi-Fi·entry_pi.py를 확인하세요</div>
  <div class="msg warn" id="sensorErr" style="display:none;margin-top:0"></div>
  <ul id="cars"></ul>
</section>
<section><h2>최근 입출차</h2><ul id="recent"></ul></section>
<section><h2>예약 목록 (예약석 <span id="rsvSpot"></span>)</h2><ul id="rsv"></ul></section>
<section><h2>수동 조작</h2>
  <div class="msg warn" id="pending" style="display:none;margin-top:0">입구 차량의 번호판을 읽지 못했어요. 아래에 번호판을 입력하세요</div>
  <div class="row"><button class="ghost" onclick="gate('entry')">입차 차단봉 열기</button>
    <button class="ghost" onclick="gate('exit')">출차 차단봉 열기</button></div>
  <div class="row" style="margin-top:10px"><input id="manPlate" placeholder="번호판 직접 입력">
    <button onclick="manual('enter')">입차 처리</button><button onclick="manual('exit')">출차 처리</button></div>
  <div class="msg" id="manMsg"></div>
  <div class="sub" id="lcd" style="margin-top:6px"></div>
</section>
</main>
<script>
const $ = id => document.getElementById(id);
const hhmm = ts => new Date(ts * 1000).toLocaleTimeString('ko-KR', {hour12:false});
const REASON = {full:'만차입니다', reserved_busy:'예약석이 사용 중입니다', duplicate:'이미 입차된 번호판입니다',
                unknown_plate:'주차 기록이 없는 번호판입니다', plate_unreadable:'번호판 형식이 아닙니다'};
const KIND_CLS = {'전기차': 'kind kind-ev', '영업용': 'kind kind-biz', '일반': 'kind'};
let rsvSpot = 'P4', rsvTaken = null;           // rsvTaken: 지금 예약된 것 {plate, created_ts} (한 대만)

function el(tag, text, cls) { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }
function plateEl(plate, kind, vehicle, extra) {  // 번호판 + 추정 차량 꼬리표 (색은 번호판 종류)
  const s = el('span', plate + (extra || ''));
  const tag = vehicle || (kind !== '일반' ? kind : '');
  if (tag) s.append(el('span', tag, KIND_CLS[kind] || 'kind'));
  return s;
}
function fill(id, items, emptyText) {            // textContent만 써서 번호판 문자열을 안전하게 표시
  const box = $(id); box.replaceChildren();
  if (!items.length) box.append(el('li', emptyText, 'empty'));
  items.forEach(parts => { const li = el('li'); parts.forEach(p => li.append(p)); box.append(li); });
}
async function post(url, data) {
  const r = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
  return r.json();
}
function whereEl(c, occ) {                       // 이 차가 있을 칸: 배정한 칸 → 확정/추정 칸 또는 후보 칸들
  const d = el('div', null, 'where');
  if (c.guided) d.append('배정 ' + c.guided + ' · ');
  if (c.candidates.length === 1) {
    const spot = c.candidates[0];
    if (c.status === '추정') d.append('추정 ');
    else if (!occ[spot]) d.append('이동 중 → ');    // 안내만 받고 아직 칸에 안 들어감
    else d.append('위치 ');
    d.append(el('b', spot));
  } else if (c.candidates.length) {
    d.append('후보 '); d.append(el('b', c.candidates.join(' · '))); d.append(' (확인 필요)');
  } else d.append('위치 확인 중');
  d.append(el('div', c.duration, 'sub'));
  return d;
}
async function refresh() {
  let s;
  try { s = await (await fetch('/api/status')).json(); }
  catch (e) { $('clock').textContent = '연결 끊김'; return; }
  $('clock').textContent = hhmm(s.now);
  $('pending').style.display = s.pending_entry ? 'block' : 'none';
  const errs = [s.entry_sensor_error && '입차', s.exit_sensor_error && '출차'].filter(Boolean);
  $('sensorErr').textContent = errs.join('·') + ' 센서 오류: 센서와 너무 가까운 물체가 있어요 (차로 보지 않음)';
  $('sensorErr').style.display = errs.length ? 'block' : 'none';
  $('offline').style.display = s.entry_online ? 'none' : 'block';
  // 주차 현황: 빈 칸은 기본 모양, 사용 중이면 빨강. 어떤 차가 있는지는 보여주지 않는다
  const box = $('spots'); box.replaceChildren();
  s.spots.forEach((p, i) => {
    let cls = 'spot';
    if (p.reserved) { cls += ' rsv'; rsvSpot = p.name; }
    if (p.led === 'blink_red') cls += ' blink'; else if (p.occupied) cls += ' busy';
    const d = el('div', null, cls);
    d.style.gridRow = String(Math.floor(i / 2) + 1);
    d.style.gridColumn = i % 2 ? '3' : '1';
    d.append(el('b', p.name));
    if (p.occupied) d.append(el('span', '사용 중'));
    if (p.reserved) d.append(el('span', s.reserved_incoming ? '예약 차량 오는 중' : '예약석'));
    if (p.sensor_error) d.append(el('span', '센서 오류', 'warn'));
    if (p.reserved) d.onclick = openRsv;
    box.append(d);
  });
  const wall = el('div', null, 'wall'); box.append(wall);
  $('free').textContent = s.free + ' / ' + s.total;
  $('held').style.display = s.held_for_reservation ? 'block' : 'none';
  $('rsvSpot').textContent = rsvSpot;
  $('lcd').textContent = 'LCD1: ' + s.lcd1.join(' | ') + '  ·  LCD2: ' + s.lcd2.join(' | ');
  const occ = Object.fromEntries(s.spots.map(p => [p.name, p.occupied]));
  fill('cars', s.cars.map(c => [plateEl(c.plate, c.kind, c.vehicle), whereEl(c, occ)]), '주차 중인 차량 없음');
  fill('recent', s.recent.map(r => [
    plateEl(r.plate, r.plate_kind, r.vehicle_type, r.exit_ts ? ' 출차 ' + (r.exit_spot || '') : ' 입차 → ' + r.guided_spot),
    el('time', hhmm(r.exit_ts || r.enter_ts))]), '기록 없음');
  rsvTaken = s.reservation_list[0] || null;
  fill('rsv', s.reservation_list.map(r => {
    const b = el('button', '삭제', 'ghost small'); b.onclick = () => reserve('remove', r.plate);
    const left = el('span', r.plate); left.append(el('span', ' ' + hhmm(r.created_ts) + ' 예약', 'sub'));
    return [left, b]; }), '등록된 예약 차량 없음 (예약 가능)');
  if ($('rsvBox').style.display === 'block') showRsvState();
}
function showRsvState() {                        // 예약은 한 대만: 이미 있으면 입력칸을 숨긴다
  $('rsvForm').style.display = rsvTaken ? 'none' : 'flex';
  $('rsvHelp').textContent = rsvTaken
    ? '이미 예약된 차량이 있어요 (' + hhmm(rsvTaken.created_ts) + ' 예약). 그 차가 들어오면 다시 예약할 수 있어요'
    : '들어올 차의 번호를 적으면 그 차가 오면 예약석으로 안내해요';
}
function openRsv() {
  $('rsvTitle').textContent = rsvSpot + ' 예약석 예약';
  $('rsvBox').style.display = 'block'; $('rsvMsg').textContent = '';
  showRsvState(); if (!rsvTaken) $('rsvPlate').focus();
}
function closeRsv() { $('rsvBox').style.display = 'none'; }
async function findCar() {
  const box = $('findMsg'); box.replaceChildren();
  const r = await (await fetch('/api/find?q=' + encodeURIComponent($('findQ').value.trim()))).json();
  if (!r.ok) { box.textContent = r.error; return; }
  if (!r.cars.length) { box.textContent = '현재 주차 기록 없음'; return; }
  r.cars.forEach(c => { box.append(el('div', c.zone + ' · ' + c.where, 'result'),
                                   el('div', c.plate + ' · ' + (c.vehicle || c.kind) + ' · ' + c.duration, 'sub')); });
}
async function reserve(action, plate) {
  const r = await post('/api/reserve', {plate: plate || $('rsvPlate').value, action});
  if (!plate) {
    $('rsvMsg').textContent = r.ok ? $('rsvPlate').value.trim() + ' 예약 완료' : r.error;
    if (r.ok) $('rsvPlate').value = '';
  }
  refresh();
}
async function gate(which) {
  await post('/api/manual/gate', {gate: which});
  $('manMsg').textContent = (which === 'entry' ? '입차' : '출차') + ' 차단봉 열기 요청됨';
}
async function manual(kind) {
  const r = await post('/api/manual/' + kind, {plate: $('manPlate').value});
  if (r.ok) {
    $('manMsg').textContent = kind === 'enter' ? r.spot + '(으)로 안내, 차단봉 열림' : r.spot + ' 출차 처리';
    $('manPlate').value = '';
  } else $('manMsg').textContent = r.error && REASON[r.error] || REASON[r.reason] || r.error || '처리 실패';
  refresh();
}
refresh(); setInterval(refresh, 2000);          // 2초마다 자동 갱신
</script></body></html>
"""
