"""파이 #2 (GrovePi) 입구 카메라·LCD·차단봉·부저 노드: 파이 #1이 시키면 찍어서 번호판을 보내고,
LCD 2개를 띄우고, 이 파이에 달린 차단봉 서보(입구·출구)를 파이 #1이 정한 대로 열고 닫고, 부저를 울린다.

센서는 모두 파이 #1에 있다. 차단봉을 언제 열고 닫을지도 파이 #1이 정하고, 이 파이는 따르기만 한다.
(Grove RGB LCD1은 GrovePi I2C 포트, LCD2는 29·31번 핀 소프트웨어 I2C, 부저는 GrovePi D 포트, 카메라는 CSI 포트, 서보 신호는 GrovePi가 덮지 않은 파이 핀)

파이 #1과 주고받는 것 (HTTP, 같은 Wi-Fi, 이 파이가 먼저 묻는다)
  0.3초마다 POST /api/entry/sync {}
  받음       {"capture": 촬영 요청 번호 또는 null, "lcd1", "lcd2", "gates": {"entry": 열기?, "exit": 열기?},
              "beeps": [울릴 횟수, ...]}
  촬영 요청이 새로 오면 찍고 OCR → POST /api/entry {"plate": "12가3456" 또는 null, "seq": 요청 번호,
                                                     "kind": "일반" | "영업용" | "전기차" (번호판 바탕색)}
  받음       {"ok", "reason", "spot", "open", "lcd1", "lcd2", "gates", "beeps"}
  파이 #1과 GATE_OFFLINE_CLOSE_SEC초 넘게 연결이 끊기면 차단봉을 스스로 닫는다.
  (번호판을 읽는 동안에는 묻지 않으므로, 그동안 온 출구 차단봉 명령은 읽기가 끝난 뒤 반영된다)

실행:  MAIN_PI_HOST=<파이1 주소> python3 entry_pi.py
"""
import time

import allocator
import config
from hardware import make_entry_hardware
from plate_ocr import read_plate_info, save_failed

LCD_OFFLINE = ("CONNECTING...", "")          # 파이 #1과 연결이 안 될 때 LCD1
LCD_NO_SERVER = ("SERVER ERROR", "PLEASE WAIT")


class HttpClient:
    """파이 #1과 통신. 연결 실패 시 예외를 던진다."""

    def __init__(self, base_url=None):
        import requests
        self.base = base_url or f"http://{config.MAIN_PI_HOST}:{config.MAIN_PI_PORT}"
        self._s = requests.Session()
        self._s.trust_env = False            # 노트북의 프록시 설정이 내부망 요청을 가로채지 않게

    def post(self, path, data):
        r = self._s.post(self.base + path, json=data, timeout=config.HTTP_TIMEOUT)
        r.raise_for_status()
        return r.json()

    def get(self, path):
        r = self._s.get(self.base + path, timeout=config.HTTP_TIMEOUT)
        r.raise_for_status()
        return r.json()


class EntryNode:
    def __init__(self, hw, http=None, clock=time.time, sleep=time.sleep, ocr=read_plate_info,
                 log=print):
        self.hw, self.clock, self.sleep, self.ocr, self.log = hw, clock, sleep, ocr, log
        self.http = http or HttpClient()
        self.last_result = {"seq": 0}        # 마지막 입차 시도 결과 (SIM 콘솔/테스트용)
        self._done = None                    # 마지막으로 처리한 촬영 요청 번호
        self._next_sync = 0
        self._sync_failed = False
        self._last_ok = clock()             # 파이 #1과 마지막으로 연결된 시각
        hw.lcd1(*LCD_OFFLINE)
        hw.lcd2(*allocator.LCD2_IDLE)

    def tick(self, now=None):
        now = self.clock() if now is None else now
        if now >= self._next_sync:
            self._sync(now)

    def run(self, interval=0.05):
        while True:
            self.tick()
            time.sleep(interval)

    def _show(self, reply):
        if reply.get("lcd1"):
            self.hw.lcd1(*reply["lcd1"])
        if reply.get("lcd2"):
            self.hw.lcd2(*reply["lcd2"])
        gates = reply.get("gates")
        if isinstance(gates, dict):
            self.hw.set_gates(gates.get("entry", False), gates.get("exit", False))
        for n in reply.get("beeps") or []:
            if isinstance(n, int) and 0 < n <= 5:
                self.hw.beep(n)

    def _sync(self, now):
        self._next_sync = now + config.SYNC_SEC
        try:
            reply = self.http.post("/api/entry/sync", {})
        except Exception as e:          # noqa: BLE001 - 연결 거부, 시간 초과, 5xx 등
            if not self._sync_failed:   # 같은 오류를 계속 찍지 않는다
                self.log(f"[entry_pi] 파이 #1에 연결할 수 없음: {e}")
                self.hw.lcd1(*LCD_OFFLINE)
            self._sync_failed = True
            if now - self._last_ok >= config.GATE_OFFLINE_CLOSE_SEC:
                self.hw.set_gates(False, False)      # 명령을 못 받는 동안 열린 채로 두지 않는다
            return
        self._sync_failed = False
        self._last_ok = now
        self._show(reply)
        seq = reply.get("capture")
        if seq is not None and seq != self._done:
            self._done = seq
            self._capture_flow(seq)

    def _capture_flow(self, seq):
        plate = kind = shot = None
        for _ in range(1 + config.OCR_RETRIES):       # 첫 촬영 + 재촬영
            shot = self.hw.capture()
            r = self.ocr(shot)
            # read_plate_info → {"plate", "kind"} (번호판 종류는 바탕색으로), 문자열만 주는 ocr도 받는다
            plate, kind = (r.get("plate"), r.get("kind")) if isinstance(r, dict) else (r, None)
            if plate:
                break
        if plate is None:
            saved = save_failed(shot, "entry")
            self.log("[entry_pi] 번호판 인식 실패 → 파이 #1에 알림" + (f" (사진: {saved})" if saved else ""))
        # 인식에 실패해도 보내서 관리 화면에 알림이 뜨게 한다 (plate=None → 차단봉 안 열림)
        reply = self._post_with_retry("/api/entry", {"plate": plate, "seq": seq, "kind": kind})
        if reply is None:
            self.log(f"[entry_pi] 파이 #1 연결 실패 ({plate})")
            self.hw.lcd2(*LCD_NO_SERVER)
            reply = {"ok": False, "open": False, "reason": "no_connection"}
        else:
            self._show(reply)
            if reply.get("ok"):
                self.log(f"[entry_pi] {plate}({kind or '?'}) 입차 → {reply.get('spot')} 안내")
            else:
                self.log(f"[entry_pi] {plate} 입차 거절: {reply.get('reason')}")
        self.last_result = {"seq": self.last_result["seq"] + 1, "plate": plate, **reply}
        self._next_sync = self.clock() + config.SYNC_SEC

    def _post_with_retry(self, path, data):
        for attempt in range(1 + config.HTTP_RETRIES):     # 첫 시도 + 3번 재시도
            try:
                return self.http.post(path, data)
            except Exception as e:      # noqa: BLE001
                self.log(f"[entry_pi] 요청 실패 {attempt + 1}/{1 + config.HTTP_RETRIES}: {e}")
                if attempt < config.HTTP_RETRIES:
                    self.sleep(config.HTTP_RETRY_WAIT)
        return None


def main():
    hw = make_entry_hardware()
    node = EntryNode(hw)
    print(f"[entry_pi] {'SIM' if config.SIM else '실제'} 모드, 파이 #1 = {node.http.base}")
    try:
        node.run()
    except KeyboardInterrupt:
        pass
    finally:
        hw.close()                                   # 차단봉을 닫고 카메라를 끈다


if __name__ == "__main__":
    main()
