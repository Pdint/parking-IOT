"""SIM 콘솔 명령으로 전체 흐름 (실제 시계 사용 - 시간을 줄여서 돌린다)"""
import pytest

import config
from sim_console import SimWorld
from helpers import ClientHttp


@pytest.fixture
def world(monkeypatch):
    monkeypatch.setattr(config, "DEBOUNCE_SEC", 0.05)
    monkeypatch.setattr(config, "GATE_CLOSE_DELAY", 0.1)
    w = SimWorld(verbose=False, serve=False, http=None)
    w.entry_node.http = ClientHttp(w.app.test_client())
    yield w
    w.stop()


def test_입차_다른칸_주차_출차_보정(world):
    cmd = world.command
    assert cmd("enter 11가1111") == "11가1111 입차 → P1 안내"
    assert cmd("enter 22나2222") == "22나2222 입차 → P2 안내"
    assert "P2 주차" in cmd("park 11가1111 P2")
    assert "P1 주차" in cmd("park 22나2222 p1")
    assert "P2" in cmd("leave 11가1111")
    assert cmd("exit 11가1111") == "11가1111 출차: 비워진 칸 P2 · 요금 0원"
    out = cmd("status")
    assert "22나2222: P1 (추정)" in out and "자동 보정: 22나2222 -> P1" in out


def test_예약_만차_미등록_출차(world):
    cmd = world.command
    assert "123가4567" in cmd("reserve 123가4567")
    assert cmd("enter 123가4567") == "123가4567 입차 → P4 안내"
    for i in range(3):
        assert "안내" in cmd(f"enter 1{i}가000{i}")
    assert cmd("enter 99하9999") == "99하9999 입차 거절: full"
    assert cmd("exit 88허8888").startswith("출차 거절: unknown_plate")
    assert "명령" in cmd("park")


def test_인식_실패_후_관리_화면_직접_입력(world):
    assert "인식 실패" in world.command("enter ???")
    assert world.controller.pending_entry
    client = world.app.test_client()
    r = client.post("/api/manual/enter", json={"plate": "12가3456"}).get_json()
    assert r["ok"] and r["spot"] == "P1"


def test_block_명령으로_센서_오류를_흉내낸다(world):
    assert "P2" in world.command("block P2 3")
    assert "없음" in world.command("unblock P2")
