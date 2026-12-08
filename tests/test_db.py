from db import DB, format_duration

MIN = 60


def test_주차_시간_표시():
    assert format_duration(72 * MIN) == "1시간 12분"
    assert format_duration(5 * MIN + 30) == "5분"


def test_입출차_기록():
    db = DB(":memory:")
    db.record_enter("12가3456", "P1", 100)
    assert db.open_session("12가3456")["guided_spot"] == "P1"
    db.record_exit("12가3456", "P2", 700)
    assert db.open_session("12가3456") is None and db.open_sessions() == []
    row = db.recent_sessions()[0]
    assert (row["exit_spot"], row["exit_ts"]) == ("P2", 700) and "fee" not in row


def test_예약_등록과_삭제():
    db = DB(":memory:")
    db.add_reservation("123가4567"); db.add_reservation("123가4567")
    assert db.reservations() == ["123가4567"] and db.is_reserved("123가4567")
    assert db.remove_reservation("123가4567") and not db.is_reserved("123가4567")
    assert not db.remove_reservation("123가4567")


def test_이벤트_로그와_알림_필터():
    db = DB(":memory:")
    db.add_event("info", "입차", 1); db.add_event("violation", "무단 주차", 2)
    assert [e["message"] for e in db.events()] == ["무단 주차", "입차"]
    assert [e["kind"] for e in db.events(alerts_only=True)] == ["violation"]
