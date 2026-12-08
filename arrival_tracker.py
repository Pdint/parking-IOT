"""주차 시점 추정 (순수 로직): 칸 센서가 켜질 때 '누가 세웠는지'를 추정한다.

parking_logic.py의 사후 보정은 다른 차의 출차를 계기로만 일어난다.
여기서는 입차 후 아직 주차 전인 차(pending)와 새로 켜진 칸을 짝지어,
안내받지 않은 칸에 세운 경우를 주차 순간에 바로잡는다.

규칙
 1. 켜진 칸이 주차 전인 어떤 차의 안내 칸이면 → 그 차가 안내대로 세운 것으로 본다.
 2. 아니면 '주인 모르는 칸'으로 모아 두고,
    - 주차 전인 차 1대 + 주인 모르는 칸 1개 → 그 차의 자리로 추정
    - 주차 전인 차 N대(2 이상)가 모두 주인 모르는 칸에 세움 → 후보 목록만 남김(미확정)
 3. 주차 전인 차가 없는데 칸이 켜졌고, 직전(move_window초 안)에 꺼진 칸이 정확히 하나이며
    그 사이 출차가 없었으면 → 그 칸의 차가 자리를 옮긴 것으로 추정(Move)
 한계
 - 서로의 안내 칸에 바꿔 세운 경우는 규칙 1 때문에 여기서 알 수 없다(출차 때 사후 보정이 처리).
 - 주차 전인 차가 있을 때는 '옮긴 차'와 '새로 온 차'를 구분할 수 없어 규칙 1·2만 적용한다.
 - 출구로 가는 중인 차(칸은 비웠지만 아직 출차 전)가 있을 때 기록 없는 차가 세우면 규칙 3이 틀린다.
   이 경우 그 차가 출구에 도착할 때 사후 보정이 다시 바로잡는다.
"""
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Resolution:
    plate: str
    spot: Optional[str]                 # 추정한 칸. None이면 미확정
    guided: str                      # 입차 때 안내한 칸
    candidates: list = field(default_factory=list)

    @property
    def as_guided(self):
        return self.spot == self.guided


@dataclass
class Move:
    """이미 주차한 차가 src 칸에서 dst 칸으로 옮긴 것으로 추정"""
    src: str
    dst: str


class ArrivalTracker:
    def __init__(self, timeout=180, move_window=15):
        self.timeout = timeout       # 입차 후 이 시간 안에 주차하지 않으면 추정 대상에서 뺀다
        self.move_window = move_window   # 칸을 비우고 다른 칸에 설 때까지 최대 시간
        self.vacates = []            # [(칸, 시각)] 최근에 꺼졌고 아직 출차로 설명되지 않은 칸
        self.pending = {}            # 번호판 -> (안내 칸, 입차 시각)
        self.orphans = []            # 켜졌지만 주인을 모르는 칸

    def on_enter(self, plate, guided, now):
        self.pending[plate] = (guided, now)

    def on_exit(self, plate, spot=None):
        """spot: 그 차가 비운 것으로 처리된 칸 - 자리 옮김 후보에서 뺀다"""
        self.pending.pop(plate, None)
        self.vacates = [(s, t) for s, t in self.vacates if s != spot]

    def on_vacated(self, spot, now=None):
        if spot in self.orphans:
            self.orphans.remove(spot)
        if now is not None:
            self.vacates.append((spot, now))

    def on_occupied(self, spot, now):
        """칸 센서가 '없음 → 있음'. 새로 정해진 추정(Resolution / Move) 목록을 돌려준다."""
        self.pending = {p: v for p, v in self.pending.items() if now - v[1] <= self.timeout}
        self.vacates = [(s, t) for s, t in self.vacates if now - t <= self.move_window]
        came_back = any(s == spot for s, _ in self.vacates)      # 같은 칸에 다시 섬
        self.vacates = [(s, t) for s, t in self.vacates if s != spot]
        if not self.pending:
            self.orphans.clear()
            if not came_back and len(self.vacates) == 1:         # 규칙 3: 자리 옮김
                src = self.vacates.pop()[0]
                return [Move(src, spot)]
            return []
        out = []
        match = next((p for p, (g, _) in self.pending.items() if g == spot), None)
        if match:
            del self.pending[match]
            out.append(Resolution(match, spot, spot))
        else:
            self.orphans.append(spot)
        if len(self.pending) == 1 and len(self.orphans) == 1:
            (plate, (guided, _)), = self.pending.items()
            out.append(Resolution(plate, self.orphans[0], guided))
            self.pending, self.orphans = {}, []
        elif len(self.pending) >= 2 and len(self.orphans) == len(self.pending):
            out += [Resolution(p, None, g, list(self.orphans)) for p, (g, _) in self.pending.items()]
            self.pending, self.orphans = {}, []
        return out
