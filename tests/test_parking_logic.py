"""사후 보정 로직 시나리오 (기존 test_scenarios.py를 pytest로 옮김 + 추가 시나리오)"""
import pytest

from parking_logic import ParkingManager

SPOTS = ["P1", "P2", "P3", "P4"]


class Sim:
    """실제 주차 상황(actual)과 시스템 기록(records)을 따로 들고 비교하는 시뮬레이터"""

    def __init__(self):
        self.actual = {}                       # 번호판 -> 실제로 서 있는 칸
        self.pm = ParkingManager(SPOTS, lambda s: s in self.actual.values())
        self.now = 0

    def enter(self, plate, guided, parked):    # 안내한 칸 / 실제로 세운 칸
        self.pm.on_enter(plate, guided)
        self.actual[plate] = parked

    def leave_spot(self, plate, dt=1, sensor_ok=True):
        self.now += dt
        spot = self.actual.pop(plate)
        if sensor_ok:
            self.pm.on_spot_vacated(spot, self.now)

    def exit_gate(self, plate, dt=5):
        self.now += dt
        return self.pm.on_exit(plate, self.now)

    def wrong(self):
        """기록이 실제와 다른 차 목록"""
        return sorted(p for p, s in self.actual.items() if self.pm.records[p].spot != s)

    def view(self):
        return {p: self.pm.find(p) for p in sorted(self.pm.records)}


def test_01_정상_주차():
    s = Sim()
    s.enter("A", "P1", "P1"); s.enter("B", "P2", "P2")
    s.leave_spot("A"); s.exit_gate("A")
    assert s.wrong() == [] and s.view() == {"B": "P2"}
    assert s.pm.logs == []                     # 보정 없이 그대로


def test_02_두대_뒤바뀜():
    s = Sim()
    s.enter("A", "P1", "P2"); s.enter("B", "P2", "P1")
    assert s.wrong() == ["A", "B"]
    s.leave_spot("A"); s.exit_gate("A")
    assert s.wrong() == [] and s.view() == {"B": "P1 (추정)"}   # A 출차 즉시 B=P1로 보정
    s.leave_spot("B"); s.exit_gate("B")
    assert s.pm.records == {}


def test_03_세대_순환_섞임():
    s = Sim()
    s.enter("A", "P1", "P2"); s.enter("B", "P2", "P3"); s.enter("C", "P3", "P1")
    s.leave_spot("A"); s.exit_gate("A")
    # 한계: 센서만으로는 B가 P1인지 P3인지 구분할 수 없어 첫 추정은 틀릴 수 있다
    assert (s.view(), s.wrong()) == ({"B": "P1 (추정)", "C": "P3"}, ["B", "C"])
    s.leave_spot("B"); s.exit_gate("B")
    assert s.wrong() == [] and s.view() == {"C": "P1 (추정)"}   # 2대째 나가면 모두 바로잡힘
    s.leave_spot("C"); s.exit_gate("C")
    assert s.pm.records == {}


def test_04_세대_섞임과_정상_대형차():
    s = Sim()
    s.enter("A", "P1", "P2"); s.enter("B", "P2", "P3"); s.enter("C", "P3", "P1")
    s.enter("VAN", "P4", "P4")
    s.leave_spot("A"); s.exit_gate("A")
    s.leave_spot("B"); s.exit_gate("B")
    # 섞이지 않은 P4 기록은 끝까지 그대로
    assert s.wrong() == [] and s.view() == {"C": "P1 (추정)", "VAN": "P4"}


def test_05_동시_출차_기록_정상():
    s = Sim()
    s.enter("A", "P1", "P1"); s.enter("B", "P2", "P2"); s.enter("C", "P3", "P3")
    s.leave_spot("A"); s.leave_spot("B")           # 둘 다 칸을 떠난 뒤
    s.exit_gate("A"); s.exit_gate("B", dt=2)        # 차례로 출구 도착
    assert s.wrong() == [] and s.view() == {"C": "P3"} and s.pm.logs == []


def test_06_동시_출차_뒤바뀐_두대가_함께_나감():
    s = Sim()
    s.enter("A", "P1", "P2"); s.enter("B", "P2", "P1"); s.enter("C", "P3", "P3")
    s.leave_spot("A"); s.leave_spot("B")
    s.exit_gate("A"); s.exit_gate("B", dt=2)
    assert s.wrong() == [] and s.view() == {"C": "P3"}          # 남은 기록에 영향 없음


def test_07_동시_출차_뒤바뀐_차와_정상_차():
    s = Sim()
    s.enter("A", "P1", "P2"); s.enter("B", "P2", "P1"); s.enter("C", "P3", "P3")
    s.leave_spot("A"); s.leave_spot("C")
    s.exit_gate("A")
    assert s.view() == {"B": "P1 (추정)", "C": "P3"}
    s.exit_gate("C", dt=2)
    assert s.wrong() == [] and s.view() == {"B": "P1 (추정)"}


def test_08_동시_출차_떠난_순서와_출구_순서가_다름():
    s = Sim()
    s.enter("A", "P1", "P2"); s.enter("B", "P2", "P1"); s.enter("C", "P3", "P3")
    s.leave_spot("C"); s.leave_spot("A")            # C가 먼저 칸을 떠났지만
    s.exit_gate("A")                                # A가 먼저 출구에 도착
    s.exit_gate("C", dt=2)                          # 중간에 잠깐 어긋나도 C 출차 후 바로잡힘
    assert s.wrong() == [] and s.view() == {"B": "P1 (추정)"}


def test_09_센서가_비움을_놓침():
    s = Sim()
    s.enter("A", "P1", "P1"); s.enter("B", "P2", "P2")
    s.leave_spot("A", sensor_ok=False); s.exit_gate("A")
    assert s.wrong() == [] and s.view() == {"B": "P2"}          # 기록을 믿고 처리
    assert any("센서 확인 필요" in l for l in s.pm.logs)        # 관리자 로그 남김


def test_10_오래된_비움_사건은_무시():
    s = Sim()
    s.enter("A", "P1", "P1"); s.enter("B", "P2", "P2")
    s.pm.on_spot_vacated("P3", 0)                   # 한참 전의 무관한 사건
    s.now = 100
    s.leave_spot("B"); s.exit_gate("B")
    assert s.wrong() == [] and s.view() == {"A": "P1"}          # 시간 창(T=30초) 밖 사건은 버림


@pytest.mark.parametrize("leave_order", [("A", "B"), ("B", "A")])
@pytest.mark.parametrize("gate_order", [("A", "B"), ("B", "A")])
def test_11_세대_순환_섞임에서_AB_동시_출차(leave_order, gate_order):
    """추가: A→P2, B→P3, C→P1 상태에서 A·B가 함께 나가면 순서와 관계없이 C = P1 (추정)"""
    s = Sim()
    s.enter("A", "P1", "P2"); s.enter("B", "P2", "P3"); s.enter("C", "P3", "P1")
    for p in leave_order:
        s.leave_spot(p)
    s.exit_gate(gate_order[0]); s.exit_gate(gate_order[1], dt=2)
    assert s.wrong() == [] and s.view() == {"C": "P1 (추정)"}
