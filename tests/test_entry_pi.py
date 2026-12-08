"""파이 #1(입구 센서·차단봉) ↔ 파이 #2(입구 카메라·LCD) 통신, 파이 #1 출구 흐름"""
import config
import pytest
from helpers import World


@pytest.fixture(autouse=True)
def _entry_servo_on_pi2(monkeypatch):
    """이 파일의 차단봉 테스트는 입구 서보가 파이 #2에 달린 구성으로 본다"""
    monkeypatch.setattr(config, "ENTRY_SERVO_PI", 2)


def arrive(w, plate, extra=0.4):
    """입구 센서에 차가 오고, 파이 #2가 촬영 요청을 가져가 찍을 때까지"""
    w.ehw.camera_source = plate
    w.hw.entry_state = True
    w.settle()
    w.run(extra)


def test_입구_센서가_촬영을_요청하고_파이2가_찍어_보내면_파이1이_차단봉을_연다():
    w = World()
    w.run(1.1)
    assert w.ehw.lcd[1] == ("EMPTY 3/3", "VAN P4: RSVD")   # 동기화로 받아 온 문구
    w.ehw.camera_source = "12가3456"
    w.hw.entry_state = True
    w.settle()
    assert w.c.capture is not None or w.c.last_entry["seq"] == 1
    w.run(0.4)
    assert w.c.capture is None and w.node.last_result["spot"] == "P1"
    assert w.hw.entry_is_open and w.c.status()["entry_gate_open"] and w.c.status()["entry_online"]
    assert w.ehw.lcd == {1: ("EMPTY 2/3", "VAN P4: RSVD"), 2: ("WELCOME!", "GO TO P1")}
    w.hw.entry_state = False
    w.run(config.GATE_CLOSE_DELAY + 0.2)
    assert not w.hw.entry_is_open
    w.run(config.LCD_HOLD_SEC)
    assert w.ehw.lcd[2] == ("PARKING SYSTEM", "")


def test_차가_지나가는_동안에는_다시_찍지_않는다():
    w = World()
    arrive(w, "12가3456")
    assert w.node.last_result["seq"] == 1
    w.run(1)
    assert w.node.last_result["seq"] == 1 and w.c.capture is None


def test_만차면_차단봉을_열지_않는다():
    w = World()
    for i in range(3):
        w.enter(f"1{i}가000{i}")
    arrive(w, "99하9999")
    assert not w.hw.entry_is_open and w.node.last_result["reason"] == "full"
    assert w.ehw.lcd[2] == ("SORRY", "FULL") and w.ehw.lcd[1][0] == "FULL"


def test_인식_실패_차가_떠나면_대기_표시가_풀린다():
    w = World()
    arrive(w, "???")
    assert w.c.pending_entry and w.node.last_result["reason"] == "ocr_fail"
    w.hw.entry_state = False
    w.settle()
    assert not w.c.pending_entry


def test_파이2가_꺼져_있으면_시간이_지나_수동_처리로_넘긴다():
    w = World()
    w.http.fail = 10 ** 6
    arrive(w, "12가3456", extra=config.CAPTURE_TIMEOUT_SEC + 0.2)
    assert not w.hw.entry_is_open and w.c.pending_entry and w.c.capture is None
    assert "응답 없음" in w.db.events(alerts_only=True)[0]["message"]
    assert w.ehw.lcd[1] == ("CONNECTING...", "")
    assert sum("연결할 수 없음" in l for l in w.logs) == 1   # 같은 오류를 계속 찍지 않는다
    r = w.c.admit("12가3456")                                # 관리 화면에서 직접 입력
    assert r["ok"] and w.hw.entry_is_open
    w.http.fail = 0
    w.run(0.5)
    assert w.ehw.lcd[1][0] == "EMPTY 2/3"


def test_번호판_전송_실패는_3번_재시도():
    w = World()
    orig, calls = w.http.post, []

    def flaky(path, data):
        if path == "/api/entry" and len(calls) < 2:
            calls.append(path)
            raise ConnectionError("연결 거부")
        return orig(path, data)
    w.http.post = flaky
    arrive(w, "12가3456")
    assert len(calls) == 2 and len(w.sleeps) == 2
    assert w.hw.entry_is_open and w.node.last_result["ok"]


def test_늦게_온_번호판은_무시한다():
    w = World()
    r = w.c.entry_request("12가3456", seq=5)
    assert r["reason"] == "stale" and not r["open"] and not w.hw.entry_is_open


def test_파이2가_끊기면_관리_화면에_표시():
    w = World()
    w.run(1.1)
    assert w.c.status()["entry_online"]
    w.http.fail = 10 ** 6
    w.run(5)
    assert not w.c.status()["entry_online"]


def test_관리_화면에서_입차_차단봉_수동_열기():
    w = World()
    w.c.open_entry_gate()
    assert w.hw.entry_is_open
    w.run(config.GATE_TIMEOUT + 1)
    assert not w.hw.entry_is_open


def test_출구는_파이1이_직접_찍고_확인_후_연다():
    w = World()
    w.enter("12가3456"); w.park("P1"); w.leave("P1")
    w.hw.camera_source = "12가3456"
    w.hw.gate_state = True
    w.settle()
    assert w.hw.gate_is_open and w.c.last_exit["spot"] == "P1" and "fee" not in w.c.last_exit
    assert "12가3456" not in w.c.pm.records and w.hw.beeps[-1] == 2
    w.hw.gate_state = False
    w.run(config.EXIT_GATE_CLOSE_DELAY - 0.2)
    assert w.hw.gate_is_open
    w.run(0.4)
    assert not w.hw.gate_is_open                          # 차가 지나가면 바로(0.5초) 닫힘


def test_출구에서_뒤차가_따라오면_바로_닫고_뒤차는_번호판_확인_후_다시_연다():
    w = World()
    w.enter("12가3456"); w.park("P1")
    w.enter("34나5678"); w.park("P2")
    w.leave("P1"); w.leave("P2")
    moves = []
    close, open_ = w.hw.gate_close, w.hw.gate_open
    w.hw.gate_close = lambda: (moves.append("닫힘"), close())
    w.hw.gate_open = lambda: (moves.append("열림"), open_())
    w.c.gate._close_fn, w.c.gate._open_fn = w.hw.gate_close, w.hw.gate_open
    w.hw.camera_source, w.hw.gate_state = "12가3456", True
    w.settle()
    assert moves == ["열림"]
    w.hw.gate_state = False                               # 앞차가 지나감
    w.run(0.2)
    w.hw.camera_source, w.hw.gate_state = "34나5678", True   # 0.5초 안에 뒤차가 센서에 (센서는 계속 '차 있음'처럼 보임)
    w.run(0.2)
    assert moves[:2] == ["열림", "닫힘"]                 # 따라 나가지 못하게 먼저 닫고
    assert w.c.last_exit["plate"] == "34나5678"           # 뒤차는 번호판을 새로 확인받아
    assert moves == ["열림", "닫힘", "열림"] and w.hw.gate_is_open   # 확인되면 다시 열림


def test_출구에서_등록되지_않은_번호판과_인식_실패는_열지_않고_알림():
    w = World()
    r, opened = w.exit("77사7777")
    assert not opened and r["error"] == "unknown_plate"
    r, opened = w.exit("???")
    assert not opened and r["error"] == "plate_unreadable"
    assert [e["kind"] for e in w.db.events(alerts_only=True)][:2] == ["ocr_fail", "unknown_exit"]


def test_앞차가_지나가고_닫히기_전에_온_다음_차도_찍는다():
    w = World()
    arrive(w, "12가3456")
    w.hw.entry_state = False
    w.settle()                                       # 차단봉은 아직 열려 있다 (2초 뒤 닫힘)
    assert w.hw.entry_is_open
    arrive(w, "34나5678")
    assert w.node.last_result["plate"] == "34나5678" and w.node.last_result["spot"] == "P2"


def test_입구_서보는_파이2가_파이1_명령을_따라_움직인다():
    w = World()
    arrive(w, "12가3456")
    assert w.hw.entry_is_open                             # 파이 #1이 열라고 정함
    assert w.ehw.entry_gate_open                          # 번호판 응답으로 파이 #2 서보가 바로 열림
    w.hw.entry_state = False
    w.run(config.GATE_CLOSE_DELAY + 0.5)
    assert not w.hw.entry_is_open and not w.ehw.entry_gate_open   # 다음 동기화에서 닫힘


def test_출구_서보는_파이1에서_바로_움직이고_파이2는_건드리지_않는다(monkeypatch):
    monkeypatch.setattr(config, "EXIT_SERVO_PI", 1)
    w = World()
    w.enter("12가3456"); w.park("P1"); w.leave("P1")
    w.hw.camera_source, w.hw.gate_state = "12가3456", True
    w.settle()                                            # 출구 OCR → 파이 #1의 출구 서보가 연다
    assert w.hw.gate_is_open
    w.run(config.SYNC_SEC + 0.1)
    assert not w.ehw.exit_gate_open                       # 파이 #2에는 출구 서보가 없다
    w.hw.gate_state = False
    w.run(config.GATE_CLOSE_DELAY + 0.5)
    assert not w.hw.gate_is_open


def test_관리_화면에서_연_입구_차단봉도_파이2가_연다():
    w = World()
    w.c.open_entry_gate()
    w.run(config.SYNC_SEC + 0.1)
    assert w.ehw.entry_gate_open
    w.run(config.GATE_TIMEOUT + 1)
    assert not w.ehw.entry_gate_open


def test_출구_서보는_파이2에_달려_있다():
    assert config.EXIT_SERVO_PI == 2 and config.PIN_EXIT_SERVO == 13


def test_출구_서보를_파이2에_달아도_동작한다(monkeypatch):
    monkeypatch.setattr(config, "EXIT_SERVO_PI", 2)
    w = World()
    w.c.open_exit_gate()
    w.run(config.SYNC_SEC + 0.1)
    assert w.ehw.exit_gate_open
    w.run(config.GATE_TIMEOUT + 1)
    assert not w.ehw.exit_gate_open


def test_파이1과_끊기면_파이2가_차단봉을_스스로_닫는다():
    w = World()
    w.c.open_entry_gate()
    w.run(config.SYNC_SEC + 0.1)
    assert w.ehw.entry_gate_open
    w.http.fail = 10 ** 6
    w.run(config.GATE_OFFLINE_CLOSE_SEC - 2)
    assert w.ehw.entry_gate_open                          # 잠깐 끊긴 동안은 그대로
    w.run(3)
    assert not w.ehw.entry_gate_open


def test_부저는_파이2가_파이1_요청대로_울린다():
    w = World()
    arrive(w, "12가3456")                                 # 입차 성공 → 1번
    assert w.hw.beeps == [1] and w.ehw.beeps == [1]
    w.hw.entry_state = False
    w.run(config.GATE_CLOSE_DELAY + 0.5)
    w.park("P1"); w.leave("P1")
    w.hw.camera_source, w.hw.gate_state = "12가3456", True
    w.settle()                                            # 출차 → 2번
    w.run(config.SYNC_SEC + 0.1)
    assert w.ehw.beeps == [1, 2]
    w.run(1)
    assert w.ehw.beeps == [1, 2]                          # 한 번 가져간 요청은 다시 울리지 않는다


def test_예약석_무단_주차는_파이2_부저_3번():
    w = World()
    w.park("P4")
    w.run(config.SYNC_SEC + 0.1)
    assert w.c.violation and w.ehw.beeps == [3]


def test_입구_서보가_없으면_입차할_때_부저로_알린다(monkeypatch):
    monkeypatch.setattr(config, "ENTRY_SERVO_PI", None)
    w = World()
    r, _ = w.enter("12가3456")
    assert r["ok"] and w.hw.beeps[-1] == 1                # 입차 = 부저 1번
    assert not w.ehw.entry_gate_open                       # 움직일 서보가 없다
    w.run(config.SYNC_SEC + 0.2)
    assert 1 in w.ehw.beeps                               # 파이 #2 부저가 실제로 울림
    w.hw.beeps.clear()
    w.c.open_entry_gate()                                 # 관리 화면 '입차 차단봉 열기'도 부저로
    assert w.hw.beeps == [1]
