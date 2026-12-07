"""SIM 모드 통합 흐름: 입차 → (다른 칸) 주차 → 출차 → 보정"""
import config
from helpers import World


def test_입차하면_안내하고_차단봉을_열었다가_2초_뒤_닫는다():
    w = World()
    assert w.c.lcd[1] == ("EMPTY 3/3", "VAN P4: RSVD")
    assert w.hw.leds == {"P1": "green", "P2": "green", "P3": "green", "P4": "orange"}
    w.ehw.camera_source = "12가3456"
    w.hw.entry_state = True
    w.run(0.3)
    assert not w.hw.entry_is_open                    # 디바운스(0.5초) 전에는 반응하지 않음
    w.run(0.4)
    assert w.hw.entry_is_open and w.hw.beeps == [1]
    assert w.ehw.lcd[2] == ("WELCOME!", "GO TO P1")   # 파이 #2 LCD에 바로 뜬다
    assert w.c.lcd[2] == ("WELCOME!", "GO TO P1")
    assert w.c.lcd[1][0] == "EMPTY 2/3"
    assert w.c.pm.find("12가3456") == "P1"
    w.hw.entry_state = False
    w.run(1.8)
    assert w.hw.entry_is_open
    w.run(0.4)
    assert not w.hw.entry_is_open
    assert w.ehw.lcd[1][0] == "EMPTY 2/3"
    assert w.db.open_session("12가3456")["guided_spot"] == "P1"


def test_칸_센서는_디바운스_후_LED에_반영된다():
    w = World()
    w.hw.spot_state["P2"] = True
    w.run(0.3)
    assert w.hw.leds["P2"] == "green"
    w.hw.spot_state["P2"] = False                    # 0.5초 못 채운 깜빡임은 무시
    w.run(1)
    assert w.hw.leds["P2"] == "green"
    w.park("P2")
    assert w.hw.leds["P2"] == "red" and w.c.lcd[1][0] == "EMPTY 2/3"


def test_만차면_차단봉을_열지_않고_부저_3회():
    w = World()
    for i, spot in enumerate(["P1", "P2", "P3"]):
        result, opened = w.enter(f"1{i}가000{i}")
        assert opened and result["spot"] == spot
        w.park(spot)
    assert w.c.lcd[1] == ("FULL", "VAN P4: RSVD")
    w.hw.beeps.clear()
    result, opened = w.enter("99하9999")
    assert not opened and result["reason"] == "full" and w.hw.beeps == [3]
    assert "99하9999" not in w.c.pm.records
    assert w.hw.leds["P4"] == "orange"               # 일반차는 P4로 안내하지 않는다


def test_예약_차량은_P4로_안내하고_LED가_초록이_된다():
    w = World()
    w.db.add_reservation("123가4567")
    result, opened = w.enter("123가4567")
    assert opened and result["spot"] == "P4"
    assert w.c.lcd[2] == ("WELCOME!", "GO TO P4")
    assert w.hw.leds["P4"] == "green" and w.c.lcd[1] == ("EMPTY 3/3", "VAN P4: OK")
    w.park("P4")
    assert w.hw.leds["P4"] == "red" and not w.c.violation
    assert w.c.lcd[1] == ("EMPTY 3/3", "VAN P4: IN USE")
    w.leave("P4")
    assert w.c.handle_exit("123가4567")["spot"] == "P4"
    assert w.hw.leds["P4"] == "orange"


def test_예약석_무단_주차는_빨강_깜빡임과_알림():
    w = World()
    w.enter("12가3456")                              # P1로 안내된 일반차가
    w.park("P4")                                     # 예약석에 세움
    assert w.hw.leds["P4"] == "blink_red" and w.c.violation
    assert any(e["kind"] == "violation" for e in w.db.events())
    w.leave("P4")
    assert w.hw.leds["P4"] == "orange" and not w.c.violation


def test_OCR_실패는_3번_다시_찍고_알림_후_직접_입력으로_입차():
    w = World()
    shots = []
    w.node.ocr = lambda shot: shots.append(shot) or None
    w.hw.entry_state = True
    w.settle()
    assert len(shots) == 1 + config.OCR_RETRIES
    assert w.ehw.lcd[2] == ("PLATE ERROR", "") and not w.hw.entry_is_open
    assert w.c.pending_entry and w.c.status()["pending_entry"]
    assert any(e["kind"] == "ocr_fail" for e in w.db.events())
    result = w.c.admit("34나5678")                   # 관리 화면에서 직접 입력
    assert result["ok"] and not w.c.pending_entry
    w.run(1.1)                                       # 파이 #2가 다음 동기화 때 연다
    assert w.hw.entry_is_open and w.ehw.lcd[2] == ("WELCOME!", "GO TO P1")


def test_이미_입차한_번호판은_다시_받지_않는다():
    w = World()
    w.enter("12가3456")
    result, opened = w.enter("12가3456")
    assert not opened and result["reason"] == "duplicate"


def test_뒤바뀐_주차는_출차_때_보정된다():
    w = World()
    assert w.enter("11가1111")[0]["spot"] == "P1"
    assert w.enter("22나2222")[0]["spot"] == "P2"    # 앞차가 아직 주차 전이어도 P1은 건너뜀
    w.park("P2"); w.park("P1")                       # 서로 바꿔 세움 (11가→P2, 22나→P1)
    assert w.c.pm.find("22나2222") == "P2"           # 아직은 틀린 기록
    w.leave("P2")
    w.run(3)
    r = w.c.handle_exit("11가1111")
    assert r == {"open": True, "fee": 0, "spot": "P2"}
    assert w.hw.beeps[-1] == 2
    assert w.c.pm.find("22나2222") == "P1 (추정)"
    assert w.c.find("2222")[0]["text"] == "P1 (추정) · 0분 · 0원"
    assert "correction" in [e["kind"] for e in w.db.events()]
    row = w.db.recent_sessions(1)[0]
    assert row["plate"] == "11가1111" and row["exit_spot"] == "P2" and row["guided_spot"] == "P1"
    assert w.hw.leds == {"P1": "red", "P2": "green", "P3": "green", "P4": "orange"}


def test_세대_순환_섞임에서_두대_출차_후_남은_차_보정():
    w = World()
    for plate in ("11가1111", "22나2222", "33다3333"):
        w.enter(plate)                               # 안내: P1, P2, P3
    for spot in ("P2", "P3", "P1"):
        w.park(spot)                                 # 실제: 11가→P2, 22나→P3, 33다→P1
    w.leave("P2"); w.leave("P3")
    w.c.handle_exit("22나2222"); w.c.handle_exit("11가1111")
    assert w.c.pm.find("33다3333") == "P1 (추정)"


def test_안내받지_않은_빈칸에_세우면_주차_순간에_보정된다():
    w = World()
    w.enter("11가1111")                              # 안내 P1
    w.park("P3")                                     # 실제 P3
    assert w.c.pm.find("11가1111") == "P3 (추정)"
    assert any("주차 감지 보정" in e["message"] for e in w.db.events(alerts_only=True))
    assert w.enter("22나2222")[0]["spot"] == "P1"    # 실제로 빈 P1을 다시 안내할 수 있다
    w.park("P1")
    assert w.c.pm.find("22나2222") == "P1"
    w.leave("P3")
    assert w.c.handle_exit("11가1111")["spot"] == "P3"
    assert not any("불일치" in e["message"] for e in w.db.events())   # 출차 때는 이미 맞는 기록


def test_두대가_모두_엉뚱한_칸에_세우면_후보를_보여주고_출차_때_확정():
    w = World()
    w.db.add_reservation("123가4567")
    w.enter("11가1111"); w.enter("123가4567")        # 안내 P1, P4
    w.park("P2"); w.park("P3")                       # 누가 어느 칸인지 알 수 없다
    assert w.c.pm.find("11가1111") == "P2 또는 P3 (확인 필요)"
    assert w.c.pm.find("123가4567") == "P2 또는 P3 (확인 필요)"
    w.leave("P3")
    assert w.c.handle_exit("123가4567")["spot"] == "P3"
    assert w.c.pm.find("11가1111") == "P2 (추정)"


def test_한_대는_안내대로_다른_한_대는_빈칸에():
    w = World()
    w.enter("11가1111"); w.enter("22나2222")         # 안내 P1, P2
    w.park("P3"); w.park("P2")                       # P2가 켜지면 22나, 남은 11가는 P3
    assert w.c.pm.find("22나2222") == "P2" and w.c.pm.find("11가1111") == "P3 (추정)"


def test_주차한_차가_칸을_옮기면_기록도_따라간다():
    w = World()
    w.enter("11가1111"); w.park("P1")
    w.enter("22나2222"); w.park("P2")
    w.leave("P1"); w.park("P3")                      # 11가가 P1 → P3로 옮김
    assert w.c.pm.find("11가1111") == "P3 (추정)" and w.c.pm.find("22나2222") == "P2"
    assert any("자리 옮김 감지: 11가1111 P1 → P3" in e["message"] for e in w.db.events())
    assert w.c.lcd[1][0] == "EMPTY 1/3"
    w.run(40)
    w.leave("P3")
    assert w.c.handle_exit("11가1111")["spot"] == "P3"
    assert not any("불일치" in e["message"] for e in w.db.events())


def test_출차하러_칸을_떠난_것은_자리_옮김으로_보지_않는다():
    w = World()
    w.enter("11가1111"); w.park("P1")
    w.leave("P1")
    assert w.c.handle_exit("11가1111")["spot"] == "P1"
    w.enter("22나2222"); w.park("P2")                # 안내 P1, 실제 P2 - 새로 온 차로 처리
    assert w.c.pm.find("22나2222") == "P2 (추정)"
    assert not any("자리 옮김" in e["message"] for e in w.db.events())


def test_지역명_번호판_입출차와_지역명을_놓친_출차_인식():
    w = World()
    assert w.enter("경남12바3456")[0]["spot"] == "P1"
    w.park("P1"); w.leave("P1")
    r = w.c.handle_exit("12바3456")                      # 출구 OCR이 '경남'을 놓침
    assert r["open"] and r["spot"] == "P1"
    assert "경남12바3456" not in w.c.pm.records
    assert w.db.open_session("경남12바3456") is None     # 입차 기록이 정상적으로 닫힘
    assert any("입차 기록 경남12바3456" in e["message"] for e in w.db.events())


def test_지역명이_다르면_다른_차():
    w = World()
    w.enter("경남12바3456")
    assert w.c.handle_exit("서울12바3456")["error"] == "unknown_plate"
    assert w.enter("서울12바3456")[0]["ok"]              # 지역명이 다르면 다른 차로 입차
    # 지역명 없이 읽힌 번호는 '지역명을 놓친 같은 차'일 수 있어 이미 입차한 것으로 본다
    assert w.enter("12바3456")[0]["reason"] == "duplicate"
    # 출구에서 지역명 없이 읽혔는데 후보가 둘이면 고르지 않는다
    assert w.c.handle_exit("12바3456")["error"] == "unknown_plate"
    assert w.c.handle_exit("서울12바3456")["open"]


def test_예약은_지역명을_놓쳐_읽어도_인정():
    w = World()
    w.db.add_reservation("경기70아1234")
    assert w.enter("70아1234")[0]["spot"] == "P4"


def test_등록되지_않은_번호판_출차는_열지_않고_알림():
    w = World()
    assert w.c.handle_exit("77사7777") == {"open": False, "error": "unknown_plate"}
    assert w.c.handle_exit("") == {"open": False, "error": "plate_unreadable"}
    assert [e["kind"] for e in w.db.events()] == ["ocr_fail", "unknown_exit"]


def test_요금은_입차_시각부터_계산():
    w = World()
    w.enter("12가3456"); w.park("P1")
    w.clock.t += 31 * 60                             # 31분 주차 → 10분 무료 + 3단위
    w.leave("P1")
    assert w.c.handle_exit("12가3456")["fee"] == 1500


def test_재시작하면_DB의_미출차_기록을_복원한다():
    from main_pi import Controller
    w = World()
    w.db.add_reservation("123가4567")
    w.enter("12가3456"); w.enter("123가4567")
    c2 = Controller(w.hw, w.db, clock=w.clock)
    assert c2.pm.find("12가3456") == "P1" and c2.pm.find("123가4567") == "P4"
    assert c2.reserved_assigned == "123가4567" and c2.general_inside() == 1


def test_센서와_너무_가까운_물체는_센서_오류로_보고_차로_잡지_않는다():
    """스케이트보드처럼 바닥에 붙은 낮은 물체·손가락이 센서를 덮으면 차가 아니다"""
    w = World()
    w.hw.spot_mm["P2"] = config.SENSOR_TOO_CLOSE_MM - 5
    w.settle()
    assert w.c.occupied()["P2"] is False
    spot = next(s for s in w.c.status()["spots"] if s["name"] == "P2")
    assert spot["sensor_error"]
    assert any("센서 오류" in e["message"] for e in w.db.events())
    del w.hw.spot_mm["P2"]                          # 물체를 치우면 정상으로 돌아옴
    w.settle()
    assert not next(s for s in w.c.status()["spots"] if s["name"] == "P2")["sensor_error"]
    assert any("센서 정상" in e["message"] for e in w.db.events())


def test_입차_센서도_너무_가까운_물체로는_입차를_시작하지_않는다():
    w = World()
    w.ehw.camera_source = "12가3456"
    w.hw.entry_mm = config.SENSOR_TOO_CLOSE_MM - 5
    w.run(1.5)
    assert w.c.last_entry["seq"] == 0 and not w.hw.entry_is_open
    assert w.c.status()["entry_sensor_error"]       # 파이 #2가 동기화 때 알려 준다
    w.hw.entry_mm = None
    w.run(1.5)
    assert not w.c.status()["entry_sensor_error"]


def test_출차_센서도_너무_가까운_물체로는_출차를_시작하지_않는다():
    w = World()
    w.hw.camera_source = "12가3456"
    w.hw.gate_mm = config.SENSOR_TOO_CLOSE_MM - 5
    w.settle()
    assert w.c.last_exit["seq"] == 0 and not w.hw.gate_is_open
    assert w.c.status()["exit_sensor_error"]


def test_차_밑면_거리면_차로_잡는다():
    w = World()
    w.hw.spot_mm["P1"] = (config.SENSOR_TOO_CLOSE_MM + config.SENSOR_CAR_MAX_MM) / 2
    w.settle()
    assert w.c.occupied()["P1"] is True


def test_번호판_종류가_입차_기록과_관리_화면에_남는다():
    w = World()
    w.enter("12가3456/전기차"); w.park("P1")
    w.enter("34바5678"); w.park("P2")                     # 종류를 모르면 글자(영업용 한글)로
    cars = {c["plate"]: c["kind"] for c in w.c.status()["cars"]}
    assert cars == {"12가3456": "전기차", "34바5678": "영업용"}
    assert w.c.admit("56다7890")["ok"]                    # 관리 화면 직접 입력 → 일반
    kinds = {r["plate"]: r["plate_kind"] for r in w.db.recent_sessions()}
    assert kinds == {"12가3456": "전기차", "34바5678": "영업용", "56다7890": "일반"}
    vehicles = {r["plate"]: r["vehicle_type"] for r in w.db.recent_sessions()}
    assert vehicles == {"12가3456": "전기 승용차", "34바5678": "택시", "56다7890": "승용차"}
    assert {c["plate"]: c["vehicle"] for c in w.c.status()["cars"]}["34바5678"] == "택시"


def test_예전_DB_파일에도_번호판_종류_칸을_추가한다(tmp_path):
    import sqlite3
    from db import DB
    path = str(tmp_path / "old.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, plate TEXT NOT NULL, "
                "guided_spot TEXT, exit_spot TEXT, is_reserved INTEGER DEFAULT 0, enter_ts REAL NOT NULL, "
                "exit_ts REAL, fee INTEGER)")
    con.execute("INSERT INTO sessions (plate, guided_spot, enter_ts) VALUES ('12가3456', 'P1', 1)")
    con.commit(); con.close()
    db = DB(path)
    db.record_enter("34나5678", "P2", 2, kind="전기차", vehicle="전기 승용차")
    assert [r["plate_kind"] for r in db.open_sessions()] == [None, "전기차"]
    assert [r["vehicle_type"] for r in db.open_sessions()] == [None, "전기 승용차"]
