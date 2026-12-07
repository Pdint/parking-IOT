"""Flask 관리 화면 + 파이 #2(입구 카메라·LCD·차단봉 서보) API (파이 #1에서 실행, main_pi.py가 띄운다)

API
  GET  /api/status                         전체 상태
  POST /api/entry/sync {}                  파이 #2가 0.3초마다 → {"capture": 촬영 요청 번호|null, "lcd1", "lcd2", "gates", "beeps"}
  POST /api/entry    {"plate", "seq", "kind"}      파이 #2가 찍은 번호판 → {"ok", "reason", "spot", "open", "lcd1", "lcd2", "gates", "beeps"}
  POST /api/exit     {"plate": "12가3456"}  출차 처리(테스트·외부용) → {"open", "fee", "spot"}
  POST /api/reserve  {"plate": "...", "action": "add" | "remove"}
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
    app.json.ensure_ascii = False

    def body():
        return request.get_json(silent=True) or {}

    @app.get("/")
    def index():
        return PAGE

    @app.get("/api/status")
    def status():
        return jsonify(controller.status())

    @app.post("/api/exit")
    def exit_car():
        return jsonify(controller.handle_exit(body().get("plate")))

    @app.post("/api/entry")
    def entry_car():
        d = body()
        seq = d.get("seq")
        return jsonify(controller.entry_request(d.get("plate"), seq if isinstance(seq, int) else None,
                                                kind=d.get("kind")))

    @app.post("/api/entry/sync")
    def entry_sync():
        return jsonify(controller.entry_sync())

    @app.post("/api/reserve")
    def reserve():
        data = body()
        plate = normalize(data.get("plate"))
        if plate is None:
            return jsonify({"ok": False, "error": "번호판 형식이 아닙니다 (예: 123가4567)"}), 400
        if data.get("action", "add") == "remove":
            controller.db.remove_reservation(plate)
        else:
            controller.db.add_reservation(plate)
        return jsonify({"ok": True, "reservations": controller.db.reservations()})

    @app.get("/api/find")
    def find():
        # q: 차량 번호 전체('12가 3456') 또는 뒷자리 4자리('3456'). last4=는 예전 주소 호환용
        q = "".join((request.args.get("q") or request.args.get("last4") or "").split())
        if q.isdigit() and len(q) == 4:
            return jsonify({"ok": True, "cars": controller.find(q)})
        plate = normalize(q)
        if plate is None:
            return jsonify({"ok": False, "error": "차량 번호(예: 12가3456) 또는 뒷자리 숫자 4자리를 입력하세요"}), 400
        return jsonify({"ok": True, "cars": controller.find(plate)})

    @app.post("/api/manual/enter")
    def manual_enter():
        plate = normalize(body().get("plate"))
        if plate is None:
            return jsonify({"ok": False, "error": "번호판 형식이 아닙니다 (예: 12가3456)"}), 400
        r = controller.admit(plate)
        return jsonify({"ok": r["ok"], "reason": r["reason"], "spot": r["spot"]})

    @app.post("/api/manual/exit")
    def manual_exit():
        plate = normalize(body().get("plate"))
        if plate is None:
            return jsonify({"ok": False, "error": "번호판 형식이 아닙니다 (예: 12가3456)"}), 400
        r = controller.handle_exit(plate)
        if r["open"]:
            controller.open_exit_gate()
        return jsonify({"ok": r["open"], **r})

    @app.post("/api/manual/gate")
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
<title>미니 주차장 관리</title>
<style>
  :root { --bg:#f3f4f6; --card:#fff; --ink:#111827; --sub:#6b7280; --line:#e5e7eb;
          --green:#16a34a; --red:#dc2626; --orange:#f59e0b; --blue:#2563eb; }
  * { box-sizing:border-box; }
  body { margin:0; background:var(--bg); color:var(--ink);
         font-family:system-ui,-apple-system,"Malgun Gothic","Noto Sans KR",sans-serif; }
  main { max-width:720px; margin:0 auto; padding:12px 16px 40px; }
  h1 { font-size:20px; margin:8px 0 12px; display:flex; justify-content:space-between; align-items:baseline; }
  h1 small { font-size:12px; color:var(--sub); font-weight:400; }
  h2 { font-size:15px; margin:0 0 10px; }
  section { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:14px; margin-bottom:12px; }
  .spots { display:grid; grid-template-columns:repeat(4,1fr); gap:8px; }
  .spot { border-radius:10px; padding:10px 4px; text-align:center; color:#fff; min-height:86px; }
  .spot b { display:block; font-size:20px; }
  .spot span { display:block; font-size:11px; opacity:.95; word-break:keep-all; }
  .green { background:var(--green); } .red { background:var(--red); } .orange { background:var(--orange); }
  .blink_red { background:var(--red); animation:blink .6s steps(2,start) infinite; }
  @keyframes blink { to { background:#7f1d1d; } }
  .free { font-size:28px; font-weight:700; margin:10px 0 0; }
  .free small { display:block; font-size:12px; color:var(--sub); font-weight:400; }
  ul { list-style:none; margin:0; padding:0; }
  li { padding:7px 0; border-top:1px solid var(--line); font-size:14px; display:flex; gap:8px; justify-content:space-between; }
  li:first-child { border-top:0; }
  li time, .sub { color:var(--sub); font-size:12px; white-space:nowrap; }
  .alert li { color:#991b1b; } .empty { color:var(--sub); font-size:13px; }
  .banner { background:#fef3c7; border:1px solid var(--orange); border-radius:10px; padding:10px; margin-bottom:12px; font-size:14px; display:none; }
  .row { display:flex; gap:8px; flex-wrap:wrap; }
  input { flex:1 1 130px; min-width:0; font-size:16px; padding:10px; border:1px solid var(--line); border-radius:8px; }
  button { font-size:15px; padding:10px 14px; border:0; border-radius:8px; background:var(--blue); color:#fff; }
  button.ghost { background:#e5e7eb; color:var(--ink); } button.small { padding:4px 10px; font-size:13px; }
  .msg { font-size:14px; margin-top:8px; min-height:1.2em; }
  .warn { color:#c62828; font-weight:600; }
  .spot .warn { color:#fff; background:#c62828; border-radius:4px; margin-top:4px; opacity:1; }
  .result { font-size:17px; font-weight:600; }
  .kind { display:inline-block; font-size:11px; padding:1px 6px; border-radius:6px; margin-left:6px; vertical-align:1px; }
  .kind { background:#f3f4f6; color:#374151; }
  .kind-ev { background:#dbeafe; color:#1e40af; } .kind-biz { background:#fef3c7; color:#92400e; }
</style></head><body><main>
<h1>미니 주차장 관리 <small id="clock"></small></h1>
<div class="banner" id="pending">입구에 번호판을 읽지 못한 차량이 기다리고 있습니다. 아래 '수동 조작'에서 번호판을 입력하세요.</div>

<section><h2>주차 현황</h2>
  <div class="spots" id="spots"></div>
  <div class="msg warn" id="sensorErr" style="display:none"></div>
  <div class="msg warn" id="offline" style="display:none">입구 카메라·LCD·차단봉·부저(파이 #2)와 연결이 끊겼어요 - 차단봉이 움직이지 않아요. 파이 #2 전원·Wi-Fi·entry_pi.py 실행을 확인하세요</div>
  <p class="free"><span id="free"></span><small id="lcd"></small><small id="lcd2"></small></p>
</section>

<section><h2>내 차 찾기</h2>
  <div class="row"><input id="findQ" maxlength="20" placeholder="차량 번호 (예: 12가3456) 또는 뒷자리 4자리"
      onkeydown="if(event.key==='Enter')findCar()">
    <button onclick="findCar()">찾기</button></div>
  <div class="msg" id="findMsg"></div>
</section>

<section class="alert"><h2>알림</h2><ul id="alerts"></ul></section>
<section><h2>주차 중인 차량</h2><ul id="cars"></ul></section>
<section><h2>최근 입출차</h2><ul id="recent"></ul></section>

<section><h2>예약 관리 (대형차 P4)</h2>
  <div class="row"><input id="rsvPlate" placeholder="예: 123가4567"><button onclick="reserve('add')">등록</button></div>
  <div class="msg" id="rsvMsg"></div><ul id="rsv"></ul>
</section>

<section><h2>수동 조작</h2>
  <div class="row"><button class="ghost" onclick="gate('entry')">입차 차단봉 열기</button>
    <button class="ghost" onclick="gate('exit')">출차 차단봉 열기</button></div>
  <div class="row" style="margin-top:10px"><input id="manPlate" placeholder="번호판 직접 입력">
    <button onclick="manual('enter')">입차 처리</button><button onclick="manual('exit')">출차 처리</button></div>
  <div class="msg" id="manMsg"></div>
</section>
</main>
<script>
const $ = id => document.getElementById(id);
const won = n => n.toLocaleString('ko-KR') + '원';
const hhmm = ts => new Date(ts * 1000).toLocaleTimeString('ko-KR', {hour12:false});
const LED = {green:'빈칸', red:'사용중', orange:'예약 대기', blink_red:'무단 주차'};
const REASON = {full:'만차입니다', reserved_busy:'예약석이 사용 중입니다', duplicate:'이미 입차된 번호판입니다',
                unknown_plate:'주차 기록이 없는 번호판입니다', plate_unreadable:'번호판 형식이 아닙니다'};

const KIND_CLS = {'전기차': 'kind kind-ev', '영업용': 'kind kind-biz', '일반': 'kind'};
function plateEl(plate, kind, vehicle, extra) {  // 번호판 + 추정 차량 꼬리표 (색은 번호판 종류)
  const s = el('span', plate + (extra || ''));
  const tag = vehicle || (kind !== '일반' ? kind : '');
  if (tag) s.append(el('span', tag, KIND_CLS[kind] || 'kind'));
  return s;
}
function el(tag, text, cls) { const e = document.createElement(tag); if (text != null) e.textContent = text; if (cls) e.className = cls; return e; }
function fill(id, items, emptyText) {            // textContent만 써서 번호판 문자열을 안전하게 표시
  const box = $(id); box.replaceChildren();
  if (!items.length) box.append(el('li', emptyText, 'empty'));
  items.forEach(parts => { const li = el('li'); parts.forEach(p => li.append(p)); box.append(li); });
}
async function post(url, data) {
  const r = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data)});
  return r.json();
}
async function refresh() {
  let s;
  try { s = await (await fetch('/api/status')).json(); }
  catch (e) { $('clock').textContent = '연결 끊김'; return; }
  $('clock').textContent = hhmm(s.now) + (s.demo_fee ? ' · 요금 데모 배율' : '');
  $('pending').style.display = s.pending_entry ? 'block' : 'none';
  const errs = [s.entry_sensor_error && '입차', s.exit_sensor_error && '출차'].filter(Boolean);
  $('sensorErr').textContent = errs.join('·') + ' 센서 오류: 센서와 너무 가까운 물체가 있어요 (차로 보지 않음)';
  $('sensorErr').style.display = errs.length ? 'block' : 'none';
  $('offline').style.display = s.entry_online ? 'none' : 'block';
  const spots = $('spots'); spots.replaceChildren();
  s.spots.forEach(p => {
    const d = el('div', null, 'spot ' + p.led);
    d.append(el('b', p.name), el('span', LED[p.led] + (p.reserved ? ' · 대형' : '')),
             el('span', p.plates.join(', ') || '-'));
    if (p.sensor_error) d.append(el('span', '센서 오류', 'warn'));
    spots.append(d);
  });
  $('free').textContent = '빈자리 ' + s.free + ' / ' + s.total;
  $('lcd').textContent = 'LCD1: ' + s.lcd1.join(' | ');
  $('lcd2').textContent = 'LCD2: ' + s.lcd2.join(' | ');
  fill('alerts', s.alerts.map(a => [el('span', a.message), el('time', hhmm(a.ts))]), '알림 없음');
  fill('cars', s.cars.map(c => [plateEl(c.plate, c.kind, c.vehicle), el('span', c.text, 'sub')]), '주차 중인 차량 없음');
  fill('recent', s.recent.map(r => [
    plateEl(r.plate, r.plate_kind, r.vehicle_type, r.exit_ts ? ' 출차 ' + (r.exit_spot || '') + ' · ' + won(r.fee || 0) : ' 입차 → ' + r.guided_spot),
    el('time', hhmm(r.exit_ts || r.enter_ts))]), '기록 없음');
  fill('rsv', s.reservations.map(p => {
    const b = el('button', '삭제', 'ghost small'); b.onclick = () => reserve('remove', p);
    return [el('span', p), b]; }), '등록된 예약 차량 없음');
}
async function findCar() {
  const box = $('findMsg'); box.replaceChildren();
  const r = await (await fetch('/api/find?q=' + encodeURIComponent($('findQ').value.trim()))).json();
  if (!r.ok) { box.textContent = r.error; return; }
  if (!r.cars.length) { box.textContent = '현재 주차 기록 없음'; return; }
  r.cars.forEach(c => { box.append(el('div', c.zone + ' · ' + c.where, 'result'),
                                   el('div', c.plate + ' · ' + (c.vehicle || c.kind) + ' · ' + c.duration + ' · ' + won(c.fee), 'sub')); });
}
async function reserve(action, plate) {
  const r = await post('/api/reserve', {plate: plate || $('rsvPlate').value, action});
  $('rsvMsg').textContent = r.ok ? '' : r.error;
  if (r.ok && !plate) $('rsvPlate').value = '';
  refresh();
}
async function gate(which) {
  await post('/api/manual/gate', {gate: which});
  $('manMsg').textContent = (which === 'entry' ? '입차' : '출차') + ' 차단봉 열기 요청됨';
}
async function manual(kind) {
  const r = await post('/api/manual/' + kind, {plate: $('manPlate').value});
  if (r.ok) {
    $('manMsg').textContent = kind === 'enter' ? r.spot + '(으)로 안내, 차단봉 열림'
                                               : r.spot + ' 출차 처리 · ' + won(r.fee);
    $('manPlate').value = '';
  } else $('manMsg').textContent = r.error && REASON[r.error] || REASON[r.reason] || r.error || '처리 실패';
  refresh();
}
refresh(); setInterval(refresh, 2000);          // 2초마다 자동 갱신
</script></body></html>
"""
