import allocator as al

EMPTY = {"P1": False, "P2": False, "P3": False, "P4": False}


def occ(*spots):
    return {**EMPTY, **{s: True for s in spots}}


def test_일반차는_입구에서_가까운_칸부터():
    assert al.assign(False, EMPTY, set(), 0).spot == "P1"
    assert al.assign(False, occ("P1"), {"P1"}, 1).spot == "P2"
    assert al.assign(False, occ("P1", "P2"), {"P1", "P2"}, 2).spot == "P3"
    assert al.assign(False, occ("P2"), {"P2"}, 1).spot == "P1"


def test_아직_주차_전인_차의_자리는_건너뜀():
    # P1로 안내된 차가 아직 이동 중(센서는 비어 있음) → 다음 차는 P2
    assert al.assign(False, EMPTY, {"P1"}, 1).spot == "P2"


def test_안내와_다른_칸에_세운_경우_센서상_빈칸으로():
    # A: P1 안내 → P2 주차, B: P3 주차. 기록·센서를 합치면 후보가 없지만 P1은 실제로 비어 있다
    assert al.assign(False, occ("P2", "P3"), {"P1", "P3"}, 2).spot == "P1"


def test_예약차는_P4():
    assert al.assign(True, EMPTY, set(), 0).spot == "P4"
    assert al.assign(True, occ("P1", "P2", "P3"), {"P1", "P2", "P3"}, 3).spot == "P4"


def test_만차여도_일반차는_P4로_안_보냄():
    a = al.assign(False, occ("P1", "P2", "P3"), {"P1", "P2", "P3"}, 3)
    assert a.spot is None and a.reason == al.FULL
    # 센서는 아직 비어 있어도 3대가 이미 들어와 있으면 만차
    assert al.assign(False, EMPTY, {"P1", "P2", "P3"}, 3).spot is None


def test_예약석이_막히면_예약차는_빈_일반석으로():
    assert al.assign(True, occ("P4"), set(), 0).spot == "P1"
    assert al.assign(True, occ("P1", "P4"), {"P1"}, 1).spot == "P2"
    a = al.assign(True, occ("P1", "P2", "P3", "P4"), {"P1", "P2", "P3"}, 3)   # 정말 자리가 없을 때만 거절
    assert a.spot is None and a.reason == al.RESERVED_BUSY


def test_예약이_걸려_있으면_일반석_1칸을_비워_둔다():
    assert al.assign(False, occ("P1"), {"P1"}, 1, hold_one=True).spot == "P2"
    a = al.assign(False, occ("P1", "P2"), {"P1", "P2"}, 2, hold_one=True)     # 남은 P3는 예약 차량 몫
    assert a.spot is None and a.reason == al.FULL
    assert al.assign(False, occ("P1", "P2"), {"P1", "P2"}, 2).spot == "P3"   # 예약 없으면 그대로
    assert al.free_general(occ("P1"), 1, hold_one=True) == 1
    assert al.lcd1_text(occ("P1", "P2"), 2, hold_one=True)[0] == "FULL"


def test_무단_주차_판정():
    assert al.is_unauthorized_reserved("P4", None)
    assert not al.is_unauthorized_reserved("P4", "123가4567")
    assert not al.is_unauthorized_reserved("P1", None)


def test_LED_색():
    assert al.led_colors(occ("P2")) == {"P1": "green", "P2": "red", "P3": "green", "P4": "orange"}
    assert al.led_colors(EMPTY, van_expected=True)["P4"] == "green"
    assert al.led_colors(occ("P4"))["P4"] == "red"
    assert al.led_colors(occ("P4"), violation=True)["P4"] == "blink_red"


def test_LCD_문구():
    assert al.lcd1_text(occ("P1"), 1) == ("EMPTY 2/3", "VAN P4: RSVD")
    assert al.lcd1_text(EMPTY, 0, van_expected=True) == ("EMPTY 3/3", "VAN P4: OK")
    assert al.lcd1_text(occ("P1", "P2", "P3", "P4"), 3) == ("FULL", "VAN P4: IN USE")
    assert al.lcd1_text(EMPTY, 1)[0] == "EMPTY 2/3"          # 입차 후 이동 중인 차도 센다
    assert al.lcd2_welcome("P2") == ("WELCOME!", "GO TO P2")
    for text in (*al.lcd1_text(occ("P4"), 3), *al.LCD2_DUPLICATE):
        assert len(text) <= 16
