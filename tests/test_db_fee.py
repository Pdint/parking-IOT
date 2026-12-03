import pytest

from db import DB, calc_fee, format_duration

MIN = 60


@pytest.mark.parametrize("minutes, fee", [
    (0, 0), (9, 0), (10, 0),            # 기본 10분 무료
    (10.01, 500), (20, 500),            # 이후 10분당 500원 (올림)
    (20.5, 1000), (30, 1000), (72, 3500),
])
def test_요금_계산(minutes, fee):
    assert calc_fee(minutes * MIN, scale=1) == fee


def test_데모_배율은_1분을_10분처럼_계산():
    assert calc_fee(1 * MIN, scale=10) == 0          # 1분 → 10분: 무료
    assert calc_fee(2 * MIN, scale=10) == 500        # 2분 → 20분
    assert calc_fee(7 * MIN, scale=10) == 3000       # 7분 → 70분


def test_요금_규칙은_config에서_바꿀_수_있다(monkeypatch):
    import config
    monkeypatch.setattr(config, "FEE_FREE_MIN", 0)
    monkeypatch.setattr(config, "FEE_PER_UNIT", 1000)
    assert calc_fee(15 * MIN, scale=1) == 2000


def test_주차_시간_표시():
    assert format_duration(72 * MIN) == "1시간 12분"
    assert format_duration(5 * MIN + 30) == "5분"


def test_입출차_기록():
    db = DB(":memory:")
    db.record_enter("12가3456", "P1", 100)
    assert db.open_session("12가3456")["guided_spot"] == "P1"
    db.record_exit("12가3456", "P2", 700, 500)
    assert db.open_session("12가3456") is None and db.open_sessions() == []
    row = db.recent_sessions()[0]
    assert (row["exit_spot"], row["fee"], row["exit_ts"]) == ("P2", 500, 700)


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
