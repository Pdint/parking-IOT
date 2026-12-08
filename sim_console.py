"""SIM 모드 키보드 조작 도구 - 부품 없이 노트북에서 전체 흐름을 시연한다.

실행:  python3 sim_console.py            (관리 화면: http://localhost:5000)
       python3 sim_console.py --quiet    (LED/LCD 출력 줄을 숨김)

한 프로세스 안에 파이 #1(센서·LED·차단봉 + 웹 서버)과 파이 #2(입구 카메라·LCD)를 함께 띄운다.
파이 #2는 실제와 똑같이 HTTP로 파이 #1에 촬영 요청을 물어보고, 찍은 번호판을 보내고, LCD 문구를 받아 온다.
"""
import argparse
import logging
import threading
import time

import config
from db import DB
from entry_pi import EntryNode, HttpClient
from hardware import SimEntryHardware, SimMainHardware
from main_pi import Controller
from plate_ocr import normalize
from web import create_app

HELP = """명령
  enter 12가3456       입차 센서 + 해당 번호판 촬영   (enter ??? = 인식 실패, enter plate_01.png = 이미지 OCR)
  park 12가3456 P3     그 차가 P3에 주차 (안내와 다른 칸도 가능)
  leave 12가3456       그 차가 칸을 떠남
  exit 12가3456        출차 센서 + 번호판 인식
  cancel               입구에서 기다리던 차가 돌아감
  reserve 123가4567    예약 차량 등록        unreserve 123가4567   삭제
  block P2 3           P2 센서 바로 위(3mm)에 물체 → 센서 오류 (block entry 3 / block exit 3도 가능)
  unblock P2           그 물체를 치움
  status               칸·LED·LCD·기록 상태
  wait 3               3초 기다림            help / quit"""


class SimWorld:
    def __init__(self, verbose=True, serve=True, port=None, db_path=":memory:", http=None):
        self.main_hw = SimMainHardware(verbose)
        self.entry_hw = SimEntryHardware(verbose)
        self.db = DB(db_path)
        self.controller = Controller(self.main_hw, self.db)
        self.app = create_app(self.controller)
        self.port = port or config.MAIN_PI_PORT
        if serve:
            logging.getLogger("werkzeug").setLevel(logging.ERROR)   # 2초마다 찍히는 요청 로그 숨김
            threading.Thread(target=lambda: self.app.run(
                host="0.0.0.0", port=self.port, threaded=True, use_reloader=False), daemon=True).start()
            http = HttpClient(f"http://127.0.0.1:{self.port}")
        self.entry_node = EntryNode(self.entry_hw, http=http,
                                    log=print if verbose else (lambda *_: None))
        self.actual = {}                     # 번호판 -> 실제로 서 있는 칸 (시뮬레이터만 아는 진실)
        self._stop = threading.Event()
        for target in (self.controller.tick, self.entry_node.tick):
            threading.Thread(target=self._loop, args=(target,), daemon=True).start()

    def _loop(self, tick):
        while not self._stop.is_set():
            tick()
            time.sleep(0.02)

    def stop(self):
        self._stop.set()

    @staticmethod
    def _wait(cond, timeout):
        end = time.time() + timeout
        while not cond():
            if time.time() >= end:
                return False
            time.sleep(0.02)
        return True

    def _settle(self):
        time.sleep(config.DEBOUNCE_SEC + 0.15)       # 디바운스가 끝날 때까지

    def _pass_gate(self, gate="gate", timeout=0.0):
        """차단봉이 열리면 잠시 뒤 센서를 벗어난다. gate = "gate"(출구) / "entry"(입구)"""
        hw = self.main_hw
        if self._wait(lambda: getattr(hw, f"{gate}_is_open"), timeout):
            time.sleep(0.2)
        setattr(hw, f"{gate}_state", False)
        self._settle()                               # 센서가 '없음'으로 확정될 때까지

    # ── 명령 ─────────────────────────────────────────
    def enter(self, source):
        node, hw = self.entry_node, self.main_hw
        if hw.entry_state:
            return "입구에 이미 차가 기다리고 있습니다 (관리 화면에서 번호판 입력 또는 cancel)"
        seq = node.last_result["seq"]
        self.entry_hw.camera_source, hw.entry_state = source, True
        if not self._wait(lambda: node.last_result["seq"] != seq or self.controller.pending_entry,
                          config.DEBOUNCE_SEC + config.CAPTURE_TIMEOUT_SEC + 5):
            hw.entry_state = False
            return "응답 없음"
        r = node.last_result if node.last_result["seq"] != seq else {"ok": False, "reason": "ocr_fail"}
        if r.get("reason") == "no_connection":
            hw.entry_state = False
            self._settle()
            return "파이 #1 연결 실패 → 차단봉 닫힘"
        if r["ok"]:
            self._pass_gate("entry")
            return f"{r['plate']} 입차 → {r['spot']} 안내"
        if r["reason"] == "ocr_fail":
            # 차는 입구에서 대기. 관리 화면에서 번호판을 넣으면 차단봉이 열리고 통과한다
            threading.Thread(target=self._pass_gate, args=("entry", 120), daemon=True).start()
            return "번호판 인식 실패 → 관리 화면 '수동 조작'에서 번호판을 입력하세요 (포기: cancel)"
        self._pass_gate("entry")
        return f"{r['plate']} 입차 거절: {r['reason']}"

    def cancel(self):
        self.main_hw.entry_state = False
        self._settle()
        return "입구의 차가 돌아갔습니다"

    def park(self, plate, spot):
        spot = spot.upper()
        if spot not in config.SPOTS:
            return f"칸은 {', '.join(config.SPOTS)} 중 하나"
        if spot in self.actual.values():
            return f"{spot}에는 이미 차가 있습니다"
        if plate in self.actual:
            return f"{plate}는 이미 {self.actual[plate]}에 있습니다 (leave 먼저)"
        self.actual[plate] = spot
        self.main_hw.spot_state[spot] = True
        self._settle()
        note = "" if plate in self.controller.pm.records else " (입차 기록이 없는 차)"
        return f"{plate} → {spot} 주차{note}"

    def leave(self, plate):
        if plate not in self.actual:
            return f"{plate}는 주차된 차가 아닙니다"
        spot = self.actual.pop(plate)
        self.main_hw.spot_state[spot] = False
        self._settle()
        return f"{plate}가 {spot}을(를) 떠남"

    def exit(self, source):
        c, hw = self.controller, self.main_hw
        note = ""
        if source in self.actual:
            note = f" (주의: 아직 {self.actual[source]}에 서 있음 - 센서가 비움을 놓친 상황처럼 처리됨)"
        seq = c.last_exit["seq"]
        hw.camera_source, hw.gate_state = source, True
        if not self._wait(lambda: c.last_exit["seq"] != seq, config.DEBOUNCE_SEC + 15):
            hw.gate_state = False
            return "응답 없음"
        r = c.last_exit
        self._pass_gate("gate")
        if r.get("open"):
            return f"{r['plate']} 출차: 비워진 칸 {r['spot']}{note}"
        return f"출차 거절: {r.get('error')} → 관리 화면에 알림{note}"

    def status(self):
        s = self.controller.status()
        lines = ["칸   센서   LED         기록(시스템)        실제"]
        real = {v: k for k, v in self.actual.items()}
        by_spot = {}                                  # 웹 status에는 칸별 번호판이 없어서 기록에서 직접 모은다
        for plate, car in self.controller.pm.records.items():
            if car.spot:
                by_spot.setdefault(car.spot, []).append(plate)
        for p in s["spots"]:
            lines.append(f"{p['name']}   {'있음' if p['occupied'] else '없음'}   {p['led']:<10}  "
                         f"{', '.join(by_spot.get(p['name'], [])) or '-':<18}  {real.get(p['name'], '-')}")
        for n in (1, 2):
            a, b = self.entry_hw.lcd[n]
            lines.append(f"LCD{n} [{a:<16}|{b:<16}]")
        entry = (self.entry_hw.entry_gate_open if config.ENTRY_SERVO_PI == 2 else self.main_hw.entry_is_open)
        exit_ = (self.entry_hw.exit_gate_open if config.EXIT_SERVO_PI == 2 else self.main_hw.gate_is_open)
        where = "서보 없음, 부저" if config.ENTRY_SERVO_PI is None else f"파이 #{config.ENTRY_SERVO_PI}"
        lines.append(f"차단봉  입구({where}) {'열림' if entry else '닫힘'} / "
                     f"출구(파이 #{config.EXIT_SERVO_PI}) {'열림' if exit_ else '닫힘'}")
        for c in s["cars"]:
            lines.append(f"  {c['plate']}: {c['text']}")
        if s["reservations"]:
            lines.append("예약: " + ", ".join(s["reservations"]))
        for a in self.db.events(5, alerts_only=True):
            lines.append(f"  ! {a['message']}")
        return "\n".join(lines)

    def reserve(self, plate, remove=False):
        p = normalize(plate)
        if p is None:
            return "번호판 형식이 아닙니다 (예: 123가4567)"
        if remove:
            self.db.remove_reservation(p)
        else:
            ok, error = self.controller.reserve(p)
            if not ok:
                return error
        return "예약 목록: " + (", ".join(self.db.reservations()) or "없음")

    def block(self, where, mm):
        """센서 바로 위에 낮은 물체를 올려놓거나(mm) 치운다(None)"""
        where = where.upper() if where.upper() in config.SPOTS else where.lower()
        if where in config.SPOTS:
            if mm is None:
                self.main_hw.spot_mm.pop(where, None)
            else:
                self.main_hw.spot_mm[where] = mm
        elif where == "entry":
            self.main_hw.entry_mm = mm
        elif where == "exit":
            self.main_hw.gate_mm = mm
        else:
            raise ValueError(where)
        self._settle()
        errors = self.controller.sensor_errors
        return "센서 오류: " + (", ".join(errors) if errors else "없음")

    def command(self, line):
        parts = line.split()
        if not parts:
            return ""
        cmd, args = parts[0].lower(), parts[1:]
        try:
            if cmd == "enter" and len(args) == 1:
                return self.enter(args[0])
            if cmd == "park" and len(args) == 2:
                return self.park(*args)
            if cmd == "leave" and len(args) == 1:
                return self.leave(args[0])
            if cmd == "exit" and len(args) == 1:
                return self.exit(args[0])
            if cmd == "cancel":
                return self.cancel()
            if cmd in ("reserve", "unreserve") and len(args) == 1:
                return self.reserve(args[0], remove=cmd == "unreserve")
            if cmd == "block" and len(args) in (1, 2):
                return self.block(args[0], float(args[1]) if len(args) == 2 else 3.0)
            if cmd == "unblock" and len(args) == 1:
                return self.block(args[0], None)
            if cmd == "status":
                return self.status()
            if cmd == "wait" and len(args) == 1:
                time.sleep(float(args[0]))
                return ""
        except ValueError as e:
            return f"잘못된 값: {e}"
        return HELP


def main():
    ap = argparse.ArgumentParser(description="미니어처 주차장 SIM 콘솔")
    ap.add_argument("--quiet", action="store_true", help="LED/LCD/부저 출력 줄 숨김")
    ap.add_argument("--port", type=int, default=config.MAIN_PI_PORT)
    ap.add_argument("--db", default=":memory:", help="기록을 남길 SQLite 파일 (기본: 메모리)")
    args = ap.parse_args()
    world = SimWorld(verbose=not args.quiet, port=args.port, db_path=args.db)
    time.sleep(0.5)
    print(f"\n관리 화면: http://localhost:{args.port}   (같은 Wi-Fi의 휴대폰: http://<노트북 주소>:{args.port})")
    print(HELP)
    while True:
        try:
            line = input("\nsim> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if line in ("quit", "exit", "q"):
            break
        out = world.command(line)
        if out:
            print(out)
    world.stop()


if __name__ == "__main__":
    main()
