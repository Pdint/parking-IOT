import config
import pytest

from helpers import World


@pytest.fixture
def env():
    w = World()
    return w, w.client


def test_관리_화면_페이지(env):
    _, client = env
    r = client.get("/")
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "내 차 찾기" in html and "setInterval(refresh, 2000)" in html
    assert 'name="viewport"' in html
    assert html.index("주차 현황") < html.index("관리자") < html.index("주차 중인 차량")   # 이용자 위, 관리자 아래
    for gone in ("원'", "won(", "요금", ">알림<", "id=\"alerts\""):
        assert gone not in html


def test_status(env):
    w, client = env
    w.enter("12가3456"); w.park("P1")
    s = client.get("/api/status").get_json()
    assert s["free"] == 2 and s["total"] == 3
    assert [(p["name"], p["led"]) for p in s["spots"]] == [
        ("P1", "red"), ("P2", "green"), ("P3", "green"), ("P4", "orange")]
    assert "plates" not in s["spots"][0]                  # 칸에 어떤 차가 있는지는 이용자 화면에 안 보낸다
    assert [p["occupied"] for p in s["spots"]] == [True, False, False, False]
    car = s["cars"][0]
    assert car["text"] == "P1 · 0분" and "fee" not in car
    assert (car["guided"], car["spot"], car["candidates"]) == ("P1", "P1", ["P1"])
    assert s["recent"][0]["plate"] == "12가3456"
    assert "alerts" not in s and "demo_fee" not in s


def test_exit_API(env):
    w, client = env
    w.enter("12가3456"); w.park("P1"); w.leave("P1")
    r = client.post("/api/exit", json={"plate": "12가3456"}).get_json()
    assert r == {"open": True, "spot": "P1"}
    r = client.post("/api/exit", json={"plate": "12가3456"}).get_json()   # 이미 나간 차
    assert r["open"] is False
    assert w.db.events(alerts_only=True)[0]["kind"] == "unknown_exit"   # 기록은 남는다 (화면 알림만 없앰)
    assert client.post("/api/exit", json={}).get_json()["open"] is False


def test_보정_결과와_후보_칸이_차량_목록에_나온다(env):
    w, client = env
    w.enter("11가1111"); w.enter("22나2222")
    w.park("P2"); w.park("P1"); w.leave("P2")
    assert client.post("/api/exit", json={"plate": "11가1111"}).get_json()["spot"] == "P2"
    s = client.get("/api/status").get_json()
    car = s["cars"][0]
    assert car["where"] == "P1 (추정)" and (car["guided"], car["status"], car["candidates"]) == ("P2", "추정", ["P1"])
    found = client.get("/api/find?last4=2222").get_json()
    assert found["cars"][0]["text"] == "P1 (추정) · 0분"


def test_find_입력_검사(env):
    _, client = env
    assert client.get("/api/find?last4=12").status_code == 400
    assert client.get("/api/find?q=가나다").status_code == 400
    assert client.get("/api/find?q=").status_code == 400
    assert client.get("/api/find?last4=0000").get_json() == {"ok": True, "cars": []}
    assert client.get("/api/find?q=99하9999").get_json() == {"ok": True, "cars": []}


def test_find_차량_번호_전체로_찾기(env):
    w, client = env
    w.enter("12가3456"); w.park("P1")
    w.enter("78나3456"); w.park("P2")                 # 뒷자리가 같은 다른 차
    r = client.get("/api/find", query_string={"q": "12가 3456"}).get_json()
    assert [c["plate"] for c in r["cars"]] == ["12가3456"]
    assert r["cars"][0]["zone"] == "일반 주차구역" and r["cars"][0]["where"] == "P1"
    r = client.get("/api/find?q=3456").get_json()    # 뒷자리로는 둘 다 나온다
    assert [c["plate"] for c in r["cars"]] == ["12가3456", "78나3456"]
    r = client.get("/api/find", query_string={"q": "경남12가3456"}).get_json()   # 지역명만 더 붙은 같은 차
    assert [c["plate"] for c in r["cars"]] == ["12가3456"]
    r = client.get("/api/find", query_string={"q": "서울78나3456"}).get_json()
    assert [c["plate"] for c in r["cars"]] == ["78나3456"]


def test_find_예약석_차량은_예약석으로_표시(env):
    w, client = env
    client.post("/api/reserve", json={"plate": "123가4567"})
    w.enter("123가4567"); w.park("P4")
    c = client.get("/api/find", query_string={"q": "123가4567"}).get_json()["cars"][0]
    assert c["zone"] == "예약석" and c["where"] == "P4"


def test_reserve_API(env):
    w, client = env
    r = client.post("/api/reserve", json={"plate": "123가 4567"}).get_json()
    assert r == {"ok": True, "reservations": ["123가4567"]}
    assert w.enter("123가4567")[0]["spot"] == "P4"
    r = client.post("/api/reserve", json={"plate": "123가4567", "action": "remove"}).get_json()
    assert r["reservations"] == []
    assert client.post("/api/reserve", json={"plate": "<script>"}).status_code == 400


def test_수동_입차와_차단봉(env):
    w, client = env
    r = client.post("/api/manual/enter", json={"plate": "12가3456"}).get_json()
    assert r == {"ok": True, "reason": "ok", "spot": "P1"}
    assert w.hw.entry_is_open                        # 파이 #1이 바로 연다
    w.run(20)                                        # 차가 안 지나가도 타임아웃으로 닫힘
    assert not w.hw.entry_is_open
    assert client.post("/api/manual/gate", json={"gate": "entry"}).get_json()["ok"]
    assert w.hw.entry_is_open
    assert client.post("/api/manual/enter", json={"plate": "abc"}).status_code == 400
    assert client.post("/api/manual/gate", json={"gate": "x"}).status_code == 400


def test_sync는_촬영_요청과_LCD_문구를_준다(env):
    w, client = env
    r = client.post("/api/entry/sync", json={}).get_json()
    assert r["capture"] is None and r["lcd1"] == ["EMPTY 3/3", "VAN P4: RSVD"]
    w.hw.entry_state = True
    w.settle()
    assert w.c.capture is not None or w.c.last_entry["seq"] == 1


def test_entry_API(env):
    w, client = env
    w.node.tick = lambda *a, **k: None              # 파이 #2 대신 직접 보낸다
    w.hw.entry_state = True
    w.settle()
    seq = client.post("/api/entry/sync", json={}).get_json()["capture"]
    assert seq and client.post("/api/entry/sync", json={}).get_json()["lcd2"] == ["PLEASE WAIT", "READING PLATE"]
    r = client.post("/api/entry", json={"plate": "12가 3456", "seq": seq}).get_json()
    assert r["ok"] and r["open"] and r["spot"] == "P1" and r["lcd2"] == ["WELCOME!", "GO TO P1"]
    assert w.hw.entry_is_open
    w.hw.entry_state = False
    w.run(config.GATE_CLOSE_DELAY + 0.5)
    w.hw.entry_state = True
    w.settle()
    seq = client.post("/api/entry/sync", json={}).get_json()["capture"]
    r = client.post("/api/entry", json={"plate": None, "seq": seq}).get_json()
    assert not r["open"] and r["reason"] == "ocr_fail" and r["lcd2"] == ["PLATE ERROR", ""]
    assert w.c.status()["pending_entry"]
    r = client.post("/api/entry", json={"plate": "34나5678", "seq": seq}).get_json()
    assert r["reason"] == "stale"                   # 같은 요청에 두 번 답하면 무시


def test_출차_차단봉_수동_열기는_파이1이_바로_연다(env):
    w, client = env
    assert client.post("/api/manual/gate", json={"gate": "exit"}).get_json()["ok"]
    assert w.hw.gate_is_open


def test_수동_출차는_요금_계산_후_출차_차단봉을_연다(env):
    w, client = env
    w.enter("12가3456"); w.park("P1"); w.leave("P1")
    r = client.post("/api/manual/exit", json={"plate": "12가3456"}).get_json()
    assert r["ok"] and r["spot"] == "P1" and w.hw.gate_is_open


def test_예약은_한_대만_받고_예약_시각을_보여준다(env):
    w, client = env
    w.clock.t = 1000.0
    assert client.post("/api/reserve", json={"plate": "123가4567"}).get_json()["ok"]
    assert client.post("/api/reserve", json={"plate": "123가4567"}).get_json()["ok"]     # 같은 차는 그대로 OK
    r = client.post("/api/reserve", json={"plate": "45나6789"})
    assert r.status_code == 409 and "이미 예약된 차량" in r.get_json()["error"]
    s = client.get("/api/status").get_json()
    assert s["reservation_list"] == [{"plate": "123가4567", "created_ts": 1000.0}]
    client.post("/api/reserve", json={"plate": "123가4567", "action": "remove"})
    assert client.post("/api/reserve", json={"plate": "45나6789"}).get_json()["ok"]   # 지우면 다시 예약 가능


def test_예약_차량이_다른_칸에_서면_예약이_풀린다(env):
    w, client = env
    client.post("/api/reserve", json={"plate": "123가4567"})
    assert w.enter("123가4567")[0]["spot"] == "P4"
    assert client.get("/api/status").get_json()["reserved_incoming"]
    w.park("P2")                                      # 예약석 대신 일반석에
    s = client.get("/api/status").get_json()
    assert s["reservation_list"] == [] and w.c.reserved_assigned is None
    assert "123가4567" not in w.c.vans                # 이제 일반 차로 센다
    assert w.db.open_session("123가4567")["is_reserved"] == 0
    assert client.post("/api/reserve", json={"plate": "45나6789"}).get_json()["ok"]


def test_예약_차량이_시간_안에_예약석에_안_서면_예약이_풀린다(env):
    w, client = env
    client.post("/api/reserve", json={"plate": "123가4567"})
    w.enter("123가4567")
    w.run(5)
    assert w.c.reserved_assigned == "123가4567"                              # 아직 예약석으로 오는 중
    w.clock.t += config.PARK_TIMEOUT_SEC
    w.run(0.2)
    assert w.c.reserved_assigned is None and "123가4567" not in w.c.vans   # 일반 차로 바뀜


def test_예약_차량이_예약석을_쓰고_나가면_예약이_끝난다(env):
    w, client = env
    client.post("/api/reserve", json={"plate": "123가4567"})
    w.enter("123가4567"); w.park("P4")
    w.clock.t += config.PARK_TIMEOUT_SEC + 10
    w.run(0.2)
    assert w.c.reserved_assigned == "123가4567"                              # 예약석에 서 있으면 유지
    w.leave("P4")
    assert w.c.handle_exit("123가4567")["open"]
    assert w.c.reserved_assigned is None
    assert any("예약 차량 출차" in e["message"] for e in w.db.events())


def test_예약석에_일반_차가_서면_그_차가_안_쓴_일반석을_예약_차량에게(env):
    w, client = env
    client.post("/api/reserve", json={"plate": "123가4567"})
    assert client.get("/api/status").get_json()["free"] == 3     # 미리 비워 두지는 않는다
    w.enter("11가1111"); w.park("P1")
    assert w.enter("22나2222")[0]["spot"] == "P2"
    w.park("P4")                                                # P2를 받고 예약석에 마음대로 주차
    assert w.hw.leds["P4"] == "blink_red"
    w.enter("33다3333"); w.park("P3")                            # 일반석 마지막 칸
    r, opened = w.enter("44라4444")                             # 일반 차 3대가 들어와 있으니 일반 차는 만차
    assert r["ok"] is False and r["reason"] == "full" and not opened
    r, opened = w.enter("123가4567")
    assert r["ok"] and r["spot"] == "P2" and opened             # 22나가 안 쓴 P2를 예약 차량에게
    assert any("예약석이 사용 중이라 P2" in e["message"] for e in w.db.events())


def test_예약자가_입차하면_예약_목록에서_빠진다(env):
    w, client = env
    client.post("/api/reserve", json={"plate": "123가4567"})
    assert client.get("/api/status").get_json()["reservation_list"]
    r, opened = w.enter("123가4567")
    assert r["spot"] == "P4" and opened
    assert client.get("/api/status").get_json()["reservation_list"] == []
    assert client.post("/api/reserve", json={"plate": "45나6789"}).get_json()["ok"]   # 바로 다음 예약 가능


def test_예약자_오기_전에_무단_주차가_있으면_빈자리를_1칸_남긴다(env):
    w, client = env
    client.post("/api/reserve", json={"plate": "123가4567"})
    w.park("P4")                                                  # 기록에 없는 차가 예약석에 (무단 주차)
    s = client.get("/api/status").get_json()
    assert s["held_for_reservation"] and s["free"] == 2         # 3칸 중 1칸은 예약자 몫
    assert w.c.lcd[1][0] == "EMPTY 2/3"
    w.enter("11가1111"); w.park("P1")
    w.enter("22나2222"); w.park("P2")
    r, opened = w.enter("33다3333")                             # 마지막 1칸은 일반 차에게 안 줌
    assert r["ok"] is False and r["reason"] == "full" and not opened
    r, opened = w.enter("123가4567")
    assert r["ok"] and r["spot"] == "P3" and opened             # 예약자는 남겨 둔 P3로
    assert not client.get("/api/status").get_json()["held_for_reservation"]


def test_무단_주차_차가_나가면_남겨_둔_1칸도_풀린다(env):
    w, client = env
    client.post("/api/reserve", json={"plate": "123가4567"})
    w.park("P4")
    assert client.get("/api/status").get_json()["free"] == 2
    w.leave("P4")
    s = client.get("/api/status").get_json()
    assert not s["held_for_reservation"] and s["free"] == 3
