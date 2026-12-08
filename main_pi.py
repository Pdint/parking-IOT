"""파이 #1 메인: 적외선 센서 6개(칸 4·입구·출구), 2색 LED, 출구 카메라, DB, 웹 관리 화면.
입구 카메라, LCD 2개, 차단봉 서보 2개, 부저는 파이 #2(GrovePi, entry_pi.py)에 있다.
  입구 센서에 차가 오면 촬영 요청(self.capture)을 걸어 두고, 파이 #2가 0.3초마다 물어보다가
  찍어서 번호판을 보내면(/api/entry) 여기서 칸을 정하고 입구 차단봉을 '열라'고 정한다.
  차단봉을 열고 닫는 시점(Gate), LCD 문구(self.lcd), 부저를 울릴지(hw.beep)는 여기서 정하고,
  파이 #2가 같은 요청으로 가져가서 서보·LCD·부저에 반영한다.

실행:  python3 main_pi.py     (웹 관리 화면도 함께 뜬다. SIM 시연은 sim_console.py)
"""
import threading
import time

import allocator
import config
from arrival_tracker import ArrivalTracker, Move
from db import DB, format_duration
from hardware import CAR, ERROR, Gate, classify_mm, make_main_hardware
from parking_logic import ESTIMATED, UNKNOWN, ParkingManager
from plate_ocr import KINDS, guess_vehicle, kind_from_text, normalize, read_plate, same_plate, save_failed


class Debouncer:
    """센서 값이 hold초 이상 유지될 때만 반영한다"""

    def __init__(self, hold=None, initial=False):
        self.hold = config.DEBOUNCE_SEC if hold is None else hold
        self.stable = initial
        self._since = None

    def update(self, raw, now):
        """확정 값이 바뀌었으면 True"""
        if raw == self.stable:
            self._since = None
            return False
        if self._since is None:
            self._since = now
        if now - self._since >= self.hold:
            self.stable, self._since = raw, None
            return True
        return False


class Controller:
    def __init__(self, hw, db, clock=time.time, ocr=read_plate):
        self.hw, self.db, self.clock, self.ocr = hw, db, clock, ocr
        self.lock = threading.RLock()                 # 메인 루프와 웹 스레드가 함께 쓴다
        self.spot_sensors = {s: Debouncer() for s in config.SPOTS}
        self.entry_sensor = Debouncer()
        self.exit_sensor = Debouncer()
        self.sensor_errors = {}           # 센서 오류 중인 센서 → 잰 거리(mm)
        self.pm = ParkingManager(config.SPOTS, lambda s: self.spot_sensors[s].stable,
                                 window=config.EXIT_WINDOW_SEC)
        self.gate = Gate(hw.gate_open, hw.gate_close,                 # 출구 차단봉: 한 번에 한 대
                         delay=config.EXIT_GATE_CLOSE_DELAY, single_pass=True)
        self.entry_gate = Gate(hw.entry_open, hw.entry_close)         # 입구 차단봉
        self.arrivals = ArrivalTracker(config.PARK_TIMEOUT_SEC, config.RELOCATE_WINDOW_SEC)
        self.vans = set()                 # 예약 차량으로 입차한 번호판
        self.reserved_assigned = None     # 지금 예약석으로 안내돼 있는 번호판
        self.reserved_parked = False      # 그 차가 예약석에 들어간 적이 있나 (시간 초과로 예약을 풀지 판단)
        self.violation = False            # 예약석 무단 주차 중
        self.pending_entry = False        # OCR 실패 차량이 입구에서 기다리는 중
        self.capture = None               # 파이 #2에 건 입구 촬영 요청 {"seq", "since"}
        self._capture_seq = 0
        self.camera_seen = None           # 파이 #2가 마지막으로 물어본 시각
        self.last_entry = {"seq": 0}      # 마지막 입차 시도 결과 (SIM 콘솔/테스트용)
        self.last_exit = {"seq": 0}       # 마지막 출차 시도 결과
        self.lcd = {1: ("", ""), 2: allocator.LCD2_IDLE}   # 파이 #2의 LCD에 띄울 문구
        self._lcd2_until = None
        self._full_until = None
        self._restore()
        self._refresh_outputs(self.clock())

    # ── 재시작 시 DB의 미출차 기록 복원 ─────────────────────
    def _restore(self):
        for row in self.db.open_sessions():
            self.pm.on_enter(row["plate"], row["guided_spot"])
            if row["is_reserved"]:
                self.vans.add(row["plate"])
                if row["guided_spot"] == config.RESERVED_SPOT:
                    self.reserved_assigned = row["plate"]
                    self.reserved_parked = True   # 재시작 전 상황을 몰라서 시간 초과로 풀지 않는다

    # ── 상태 계산 ────────────────────────────────────
    def occupied(self):
        return {s: d.stable for s, d in self.spot_sensors.items()}

    def general_inside(self):
        return sum(1 for p in self.pm.records if p not in self.vans)

    def hold_for_reservation(self):
        """예약 차량이 아직 안 왔는데 예약석에 무단 주차가 있으면 일반석 1칸을 예약 차량 몫으로 남긴다.
        무단 주차 차가 나가거나(violation 해제) 예약 차량이 입차하면(예약 목록에서 빠짐) 풀린다."""
        return self.violation and bool(self.db.reservation_rows())

    def _van_expected(self):
        return (self.reserved_assigned is not None
                and not self.spot_sensors[config.RESERVED_SPOT].stable)

    def _lookup(self, plate):
        """기록에 있는 같은 차의 번호판. 지역명을 놓치고 읽은 경우도 한 대로 정해지면 찾아 준다."""
        if plate in self.pm.records:
            return plate
        found = [p for p in self.pm.records if same_plate(p, plate)]
        return found[0] if len(found) == 1 else None

    def _alert(self, kind, message, now):
        self.db.add_event(kind, message, now)

    # ── 메인 루프 한 바퀴 ───────────────────────────────
    def tick(self, now=None):
        now = self.clock() if now is None else now
        with self.lock:
            for spot, sensor in self.spot_sensors.items():
                if sensor.update(self._sense(spot, f"{spot} 칸", self.hw.read_spot_mm(spot), now), now):
                    self._on_spot_change(spot, sensor.stable, now)
            raw_entry = self._sense("entry", "입차", self.hw.read_entry_mm(), now)
            if self.entry_sensor.update(raw_entry, now):
                self._on_entry_sensor(self.entry_sensor.stable, now)
            self.entry_gate.update(now, raw_entry)
            self._check_capture_timeout(now)
            self._check_reservation_timeout(now)
            raw_gate = self._sense("exit", "출차", self.hw.read_gate_mm(), now)
            changed = self.exit_sensor.update(raw_gate, now)
            self.gate.update(now, raw_gate)
            arrived = changed and self.exit_sensor.stable     # 새 차가 출차 센서에 도착
            if self.gate.tailgate:                    # 앞차 바로 뒤에 붙어 온 차: 센서가 비지 않았어도 새 차로
                self.gate.tailgate = False
                arrived = True

        if arrived:
            self._exit_flow()                         # OCR이 느리므로 lock 밖에서
        with self.lock:
            self._refresh_outputs(self.clock())

    def run(self, interval=0.05):
        while True:
            self.tick()
            time.sleep(interval)

    def _sense(self, key, label, mm, now):
        """센서 거리 → 차가 있는가. 센서와 너무 가까운 물체는 센서 오류로 알리고 차로 치지 않는다."""
        state = classify_mm(mm)
        if state == ERROR:
            if key not in self.sensor_errors:
                self._alert("sensor", f"센서 오류: {label} 센서와 너무 가까운 물체({mm:.0f}mm) - 차로 보지 않음", now)
            self.sensor_errors[key] = mm
        elif self.sensor_errors.pop(key, None) is not None:
            self._alert("sensor", f"센서 정상: {label} 센서", now)
        return state == CAR

    def _on_spot_change(self, spot, occupied, now):
        if occupied and spot == config.RESERVED_SPOT and self.reserved_assigned:
            self.reserved_parked = True
        if not occupied:
            self.pm.on_spot_vacated(spot, now)
            self.arrivals.on_vacated(spot, now)
            if spot == config.RESERVED_SPOT:
                self.violation = False
            return
        if allocator.is_unauthorized_reserved(spot, self.reserved_assigned):
            self.violation = True
            self._alert("violation", f"예약석 무단 주차: {spot}에 안내하지 않은 차량", now)
            self.hw.beep(3)                            # 경고음 (파이 #2의 부저)
        for r in self.arrivals.on_occupied(spot, now):
            if isinstance(r, Move):
                self._apply_move(r, now)
            else:
                self._apply_arrival(r, now)

    # ── 예약 ─────────────────────────────────────────
    def reserve(self, plate, now=None):
        """예약석 예약. 예약은 한 번에 한 대만 받는다. 돌려주는 값: (성공?, 오류 문구)"""
        now = self.clock() if now is None else now
        with self.lock:
            rows = self.db.reservation_rows()
            if any(same_plate(r["plate"], plate) for r in rows):
                return True, None                          # 이미 예약한 같은 차
            if rows:
                return False, "이미 예약된 차량이 있어요. 그 예약이 끝나거나 삭제된 뒤에 다시 예약하세요"
            self.db.add_reservation(plate, now)
            self.db.add_event("info", f"{plate}: 예약석 예약", now)
            self._refresh_outputs(now)
            return True, None

    def cancel_reservation(self, plate, now=None):
        now = self.clock() if now is None else now
        with self.lock:
            removed = self.db.remove_reservation(plate)
            if removed:
                self.db.add_event("info", f"{plate}: 예약 삭제", now)
            return removed

    def _release_reservation(self, plate, why, now):
        """예약 차량이 예약석을 쓰지 않게 됐을 때: 예약 목록을 비우고 그 차는 일반 차로 본다"""
        for r in self.db.reservations():
            if same_plate(r, plate):
                self.db.remove_reservation(r)
        if self.reserved_assigned == plate:
            self.reserved_assigned = None
        if plate in self.vans:
            self.vans.discard(plate)
            self.db.clear_reserved_flag(plate)
        self.db.add_event("info", f"{plate}: {why} → 예약 해제 (다시 예약 가능)", now)

    def _check_reservation_timeout(self, now):
        """예약석으로 안내한 차가 PARK_TIMEOUT_SEC 안에 예약석에 서지 않으면 예약을 푼다"""
        plate = self.reserved_assigned
        if plate is None or self.reserved_parked or self.spot_sensors[config.RESERVED_SPOT].stable:
            return
        session = self.db.open_session(plate)
        if session and now - session["enter_ts"] > config.PARK_TIMEOUT_SEC:
            self._release_reservation(plate, "예약석으로 가지 않음", now)

    def _apply_arrival(self, r, now):
        """주차 시점 추정 결과를 기록에 반영 (안내와 다른 칸에 세운 경우)"""
        car = self.pm.records.get(r.plate)
        if car is None or r.as_guided:
            return
        if r.guided == config.RESERVED_SPOT and r.plate in self.vans and config.RESERVED_SPOT not in (
                [r.spot] if r.spot else r.candidates):
            self._release_reservation(r.plate, f"예약석 대신 {r.spot or ' 또는 '.join(r.candidates)}에 주차", now)
        if r.spot is None:
            car.spot, car.status, car.candidates = None, UNKNOWN, list(r.candidates)
            self._alert("correction", f"주차 감지: {r.plate} 안내 {r.guided} → "
                        f"{' 또는 '.join(r.candidates)} 중 하나 (확인 필요)", now)
            return
        self._set_spot(car, r.spot, f"주차 감지 보정: {r.plate} 안내 {r.guided} → 실제 {r.spot}", now)

    def _apply_move(self, m, now):
        """자리 옮김 추정: 기록상 src에 있던 차를 dst로"""
        cars = [c for c in self.pm.records.values() if c.spot == m.src]
        if len(cars) == 1:                           # 기록이 없거나 겹치면 건드리지 않는다
            self._set_spot(cars[0], m.dst, f"자리 옮김 감지: {cars[0].plate} {m.src} → {m.dst}", now)

    def _set_spot(self, car, spot, message, now):
        before = len(self.pm.logs)
        displaced = False
        for other in self.pm.records.values():       # 기록상 그 칸에 있던 차는 거기 있을 수 없다
            if other is not car and other.spot == spot:
                other.spot, other.status, displaced = None, UNKNOWN, True
        car.spot, car.status, car.candidates = spot, ESTIMATED, []
        self._alert("correction", message, now)
        if displaced:
            self.pm._reconcile()                     # 밀려난 기록은 기존 소거법으로 다시 맞춘다
            for line in self.pm.logs[before:]:
                self._alert("correction", line, now)

    def _refresh_outputs(self, now):
        occ = self.occupied()
        van_expected = self._van_expected()
        for spot, color in allocator.led_colors(occ, van_expected, self.violation).items():
            self.hw.set_led(spot, color)
        force_full = self._full_until is not None and now < self._full_until
        self.lcd[1] = allocator.lcd1_text(occ, self.general_inside(), van_expected, force_full,
                                          self.hold_for_reservation())
        if self._lcd2_until is not None and now >= self._lcd2_until and not self.pending_entry:
            self._lcd2_until = None
            self.lcd[2] = allocator.LCD2_IDLE

    def _show_lcd2(self, text, now):
        self.lcd[2] = tuple(text)
        self._lcd2_until = now + config.LCD_HOLD_SEC

    def lcd_lines(self):
        return {"lcd1": list(self.lcd[1]), "lcd2": list(self.lcd[2])}

    # ── 입차 (센서와 차단봉 타이밍은 여기, 카메라·LCD·서보는 파이 #2) ──────
    def _on_entry_sensor(self, car, now):
        if car:
            if self.entry_gate.is_open:
                if not self.entry_gate._seen_car:    # 관리 화면에서 열어 준 뒤 들어오는 차
                    return
                self.entry_gate.close()              # 앞차가 지나가고 닫히기 전에 다음 차가 옴
            self._capture_seq += 1
            self.capture = {"seq": self._capture_seq, "since": now}
            self.pending_entry = False
            self._show_lcd2(allocator.LCD2_READING, now)
        else:
            self.capture = None                      # 찍기 전에 떠남
            self.pending_entry = False               # 기다리던 차가 떠남

    def _check_capture_timeout(self, now):
        if self.capture and now - self.capture["since"] >= config.CAPTURE_TIMEOUT_SEC:
            self.capture = None
            self.pending_entry = True
            self._show_lcd2(allocator.LCD2_PLATE_ERROR, now)
            self._alert("ocr_fail", "입구 카메라(파이 #2) 응답 없음 - 관리 화면에서 번호판을 직접 입력하세요", now)

    def entry_request(self, plate, seq=None, now=None, kind=None):
        """파이 #2가 촬영 요청(seq)에 대한 번호판을 보낸다 (plate=None이면 인식 실패).
        돌려주는 값: ok/reason/spot, open(입구 차단봉을 열었나), lcd1/lcd2"""
        now = self.clock() if now is None else now
        plate = normalize(plate)
        with self.lock:
            if self.capture is None or (seq is not None and seq != self.capture["seq"]):
                return {"ok": False, "reason": "stale", "open": False, **self._to_entry_pi()}
            self.capture = None
            if plate is None:
                self.pending_entry = True
                self._show_lcd2(allocator.LCD2_PLATE_ERROR, now)
                self._alert("ocr_fail", "입차 번호판 인식 실패 - 관리 화면에서 번호판을 직접 입력하세요", now)
                r = self._entry_result(False, "ocr_fail")
            else:
                r = self.admit(plate, now, kind=kind)
            return {**r, "open": r["ok"], **self._to_entry_pi()}

    def gate_commands(self):
        """파이 #2의 서보가 따라야 할 차단봉 상태 (True = 열기)"""
        return {"entry": self.entry_gate.is_open, "exit": self.gate.is_open}

    def _to_entry_pi(self):
        """파이 #2에 보낼 것: LCD 문구, 차단봉 상태, 그동안 쌓인 부저 요청(가져가면 비운다)"""
        return {**self.lcd_lines(), "gates": self.gate_commands(), "beeps": self.hw.take_beeps()}

    def entry_sync(self, now=None):
        """파이 #2가 0.3초마다: 찍어야 할 촬영 요청(capture), LCD 문구, 차단봉 상태(gates), 부저(beeps)를 받아 간다"""
        now = self.clock() if now is None else now
        with self.lock:
            self.camera_seen = now
            self._refresh_outputs(now)
            return {"capture": self.capture["seq"] if self.capture else None, **self._to_entry_pi()}

    def entry_online(self, now=None):
        now = self.clock() if now is None else now
        return self.camera_seen is not None and now - self.camera_seen < 3 * config.SYNC_SEC + 1

    def _entry_result(self, ok, reason, plate=None, spot=None):
        self.last_entry = {"seq": self.last_entry["seq"] + 1, "ok": ok, "reason": reason,
                           "plate": plate, "spot": spot}
        return self.last_entry

    def admit(self, plate, now=None, kind=None):
        """번호판이 확인된 차를 입차 처리하고 입구 차단봉을 연다 (자동 인식 / 관리 화면 직접 입력 공통)"""
        now = self.clock() if now is None else now
        with self.lock:
            if any(same_plate(p, plate) for p in self.pm.records):   # 지역명을 놓친 같은 차일 수도 있다
                self._show_lcd2(allocator.LCD2_DUPLICATE, now)
                self._alert("ocr_fail", f"{plate}: 이미 입차 기록이 있는 번호판 (오인식 가능)", now)
                self.hw.beep(3)
                return self._entry_result(False, "duplicate", plate)
            reserved = self.db.is_reserved(plate)
            a = allocator.assign(reserved, self.occupied(),
                                 {c.spot for c in self.pm.records.values() if c.spot},
                                 self.general_inside(), self.hold_for_reservation())
            if a.spot is None:                        # 만차: 차단봉을 열지 않는다
                self._full_until = now + config.LCD_HOLD_SEC
                self._show_lcd2(allocator.LCD2_FULL, now)
                self.hw.beep(3)
                self.db.add_event("info", f"{plate}: 만차로 입차 거절 ({a.reason})", now)
                self._refresh_outputs(now)
                return self._entry_result(False, a.reason, plate)
            self.pm.on_enter(plate, a.spot)
            self.arrivals.on_enter(plate, a.spot, now)
            if kind not in KINDS:                     # 관리 화면 직접 입력 등 색을 모를 때는 글자로 짐작
                kind = kind_from_text(plate)
            vehicle = guess_vehicle(plate, kind)      # 번호판 글자 + 종류로 차량 추정 (예: 노란 '바' = 택시)
            self.db.record_enter(plate, a.spot, now, reserved, kind, vehicle)
            if reserved:
                for r in self.db.reservations():      # 예약자가 입차했으니 예약 목록에서 뺀다
                    if same_plate(r, plate):
                        self.db.remove_reservation(r)
                self.vans.add(plate)
                if a.spot == config.RESERVED_SPOT:
                    self.reserved_assigned = plate
                    self.reserved_parked = False
                else:                                 # 누가 예약석에 세워 둬서, 그 차가 안 쓴 일반석으로
                    self.db.add_event("info", f"{plate}: 예약석이 사용 중이라 {a.spot}(으)로 안내", now)
            self.pending_entry = False
            self.capture = None
            self._show_lcd2(allocator.lcd2_welcome(a.spot), now)
            self.entry_gate.open(now, car_present=self.entry_sensor.stable)   # 센서를 벗어나고 2초 뒤 닫힘
            self.hw.beep(1)
            self._refresh_outputs(now)
            return self._entry_result(True, "ok", plate, a.spot)

    # ── 출차 (이 파이의 출구 센서·카메라, 또는 관리 화면) ─────────
    def _exit_flow(self):
        plate = shot = None
        for _ in range(1 + config.OCR_RETRIES):       # 첫 촬영 + 재촬영
            shot = self.hw.capture()
            plate = self.ocr(shot)
            if plate:
                break
        if plate is None:
            saved = save_failed(shot, "exit")
            if saved:
                print(f"[main_pi] 출구 번호판 인식 실패 (사진: {saved})")
        r = self.handle_exit(plate)                   # 인식 실패도 넘겨서 관리 화면에 알림이 뜨게
        with self.lock:
            if r["open"]:
                self.gate.open(self.clock(), car_present=self.hw.read_gate())   # 센서를 벗어나고 2초 뒤 닫힘
            self.last_exit = {"seq": self.last_exit["seq"] + 1, "plate": plate, **r}
        return r

    def handle_exit(self, plate, now=None):
        now = self.clock() if now is None else now
        plate = normalize(plate)
        with self.lock:
            if plate is None:
                self._alert("ocr_fail", "출차 번호판 인식 실패 - 관리 화면에서 처리하세요", now)
                return {"open": False, "error": "plate_unreadable"}
            known = self._lookup(plate)
            if known is None:
                self._alert("unknown_exit", f"{plate}: 등록되지 않은 번호판이 출구에 있음", now)
                return {"open": False, "error": "unknown_plate"}
            if known != plate:
                self.db.add_event("info", f"출차 번호판 {plate} → 입차 기록 {known}로 처리", now)
                plate = known
            before = len(self.pm.logs)
            spot = self.pm.on_exit(plate, now)
            self.arrivals.on_exit(plate, spot)
            for line in self.pm.logs[before:]:
                self._alert("sensor" if "센서 확인" in line else "correction", line, now)
            self.db.record_exit(plate, spot, now)
            if plate in self.vans or self.reserved_assigned == plate:
                self._release_reservation(plate, "예약 차량 출차", now)   # 예약은 한 번 쓰면 끝
            self.vans.discard(plate)
            self.hw.beep(2)
            self._refresh_outputs(now)
            return {"open": True, "spot": spot}

    # ── 관리 화면용 ────────────────────────────────────
    def open_entry_gate(self):
        with self.lock:
            self.entry_gate.open(self.clock(), car_present=self.entry_sensor.stable)
            if config.ENTRY_SERVO_PI is None:          # 입구 서보가 없으면 부저로 '들어가세요'
                self.hw.beep(1)
            self.db.add_event("info", "입차 차단봉 수동 열기", self.clock())

    def open_exit_gate(self):
        with self.lock:
            self.gate.open(self.clock(), car_present=self.hw.read_gate())
            self.db.add_event("info", "출차 차단봉 수동 열기", self.clock())

    def _car_info(self, plate, now):
        session = self.db.open_session(plate)
        seconds = now - session["enter_ts"] if session else 0
        where = self.pm.find(plate)
        car = self.pm.records.get(plate)
        spot = car.spot if car else None
        # 이 차가 있을 수 있는 칸: 확정·추정이면 그 칸 하나, 미확정이면 후보 여러 개
        candidates = [spot] if spot else list(car.candidates if car else [])
        zone = ("예약석" if spot == config.RESERVED_SPOT else "일반 주차구역") if spot else "위치 확인 중"
        kind = (session or {}).get("plate_kind") or kind_from_text(plate)
        vehicle = (session or {}).get("vehicle_type") or guess_vehicle(plate, kind)
        return {"plate": plate, "kind": kind, "vehicle": vehicle, "where": where, "zone": zone,
                "guided": (session or {}).get("guided_spot"), "spot": spot,
                "status": car.status if car else None, "candidates": candidates,
                "seconds": int(seconds), "duration": format_duration(seconds),
                "text": f"{where} · {format_duration(seconds)}"}

    def find(self, query):
        """내 차 찾기. query는 뒷자리 숫자 4자리('3456') 또는 정규화된 차량 번호('12가3456').
        차량 번호는 지역명을 빼고 읽힌 경우도 같은 차로 찾는다(same_plate)."""
        now = self.clock()
        if query.isdigit():
            match = lambda p: p.endswith(query)                    # noqa: E731
        else:
            match = lambda p: same_plate(p, query)                  # noqa: E731
        with self.lock:
            return [self._car_info(p, now) for p in sorted(self.pm.records) if match(p)]

    def status(self):
        now = self.clock()
        with self.lock:
            occ = self.occupied()
            colors = allocator.led_colors(occ, self._van_expected(), self.violation)
            cars = [self._car_info(p, now) for p in sorted(self.pm.records)]
            return {
                "now": now,
                # 이용자 화면용이라 칸에 어떤 차가 있는지(번호판)는 넣지 않는다
                "spots": [{"name": s, "occupied": occ[s], "led": colors[s],
                           "reserved": s == config.RESERVED_SPOT,
                           "sensor_error": s in self.sensor_errors}
                          for s in config.SPOTS],
                "free": allocator.free_general(occ, self.general_inside(), self.hold_for_reservation()),
                "held_for_reservation": self.hold_for_reservation(),   # 무단 주차 때문에 일반석 1칸을 예약 차량 몫으로
                "total": len(config.GENERAL_SPOTS),
                "lcd1": list(self.lcd[1]),
                "lcd2": list(self.lcd[2]),
                "entry_gate_open": self.entry_gate.is_open,
                "exit_gate_open": self.gate.is_open,
                "entry_online": self.entry_online(now),
                "pending_entry": self.pending_entry,
                "entry_sensor_error": "entry" in self.sensor_errors,
                "exit_sensor_error": "exit" in self.sensor_errors,
                "violation": self.violation,
                "cars": cars,
                "recent": self.db.recent_sessions(10),
                "reservations": self.db.reservations(),
                "reservation_list": self.db.reservation_rows(),   # [{plate, created_ts}] 한 대까지
                "reserved_incoming": self._van_expected(),         # 예약 차량이 입차해서 예약석으로 오는 중
            }


class _QuietPolling:
    """파이 #2의 0.3초 동기화와 웹 화면 2초 갱신은 접속 로그에서 뺀다 (오류 응답은 그대로 보임)"""
    NOISY = ('"POST /api/entry/sync ', '"GET /api/status ')

    def filter(self, record):
        msg = record.getMessage()
        return not (any(n in msg for n in self.NOISY) and '" 200 ' in msg)


def main():
    import logging
    logging.getLogger("werkzeug").addFilter(_QuietPolling())
    from web import create_app
    hw = make_main_hardware()
    controller = Controller(hw, DB())
    app = create_app(controller)
    threading.Thread(target=lambda: app.run(host="0.0.0.0", port=config.MAIN_PI_PORT,
                                            threaded=True, use_reloader=False), daemon=True).start()
    print(f"[main_pi] {'SIM' if config.SIM else '실제'} 모드, 관리 화면: http://<이 파이 주소>:{config.MAIN_PI_PORT}")
    try:
        controller.run()
    except KeyboardInterrupt:
        pass
    finally:
        hw.gate_close()
        hw.entry_close()
        hw.close()


if __name__ == "__main__":
    main()
