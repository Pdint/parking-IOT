"""테스트용: 가짜 시계로 돌리는 SIM 주차장 (파이 #1 + 파이 #2 입구 노드)"""
import config
from db import DB
from entry_pi import EntryNode
from hardware import SimEntryHardware, SimMainHardware
from main_pi import Controller
from web import create_app


class Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class ClientHttp:
    """Flask 테스트 클라이언트를 파이 #2의 HTTP 클라이언트처럼 쓴다"""

    def __init__(self, client):
        self.client, self.fail = client, 0

    def post(self, path, data):
        if self.fail:
            self.fail -= 1
            raise ConnectionError("연결 거부")
        return self.client.post(path, json=data).get_json()

    def get(self, path):
        if self.fail:
            raise ConnectionError("연결 거부")
        return self.client.get(path).get_json()


class World:
    """hw = 파이 #1(센서 6·LED·차단봉 2), ehw = 파이 #2(입구 카메라·LCD), node = 파이 #2 프로그램"""

    def __init__(self):
        self.clock = Clock()
        self.hw = SimMainHardware(verbose=False)
        self.ehw = SimEntryHardware(verbose=False)
        self.db = DB(":memory:")
        self.c = Controller(self.hw, self.db, clock=self.clock)
        self.client = create_app(self.c).test_client()
        self.http = ClientHttp(self.client)
        self.logs, self.sleeps = [], []
        self.node = EntryNode(self.ehw, http=self.http, clock=self.clock,
                              sleep=self.sleeps.append, log=self.logs.append)

    def run(self, seconds, step=0.1):
        for _ in range(round(seconds / step)):
            self.clock.t += step
            self.c.tick()
            self.node.tick()

    def settle(self):
        self.run(config.DEBOUNCE_SEC + 0.2)

    def enter(self, plate):
        """입구 센서(파이 #1) + 촬영(파이 #2). 차단봉이 열리면 통과한다."""
        self.ehw.camera_source = plate
        self.hw.entry_state = True
        self.settle()
        self.run(0.4)                                  # 파이 #2가 촬영 요청을 가져가 찍을 때까지
        result = self.c.last_entry
        opened = self.hw.entry_is_open
        self.hw.entry_state = False
        self.run(config.GATE_CLOSE_DELAY + 0.5)       # 통과 후 차단봉이 닫힐 때까지
        return result, opened

    def exit(self, plate):
        """출차 센서 + 촬영(파이 #1). 차단봉이 열리면 통과한다."""
        self.hw.camera_source = plate
        self.hw.gate_state = True
        self.settle()
        result = self.c.last_exit
        opened = self.hw.gate_is_open
        self.hw.gate_state = False
        self.run(config.GATE_CLOSE_DELAY + 0.5)
        return result, opened

    def park(self, spot):
        self.hw.spot_state[spot] = True
        self.settle()

    def leave(self, spot):
        self.hw.spot_state[spot] = False
        self.settle()
