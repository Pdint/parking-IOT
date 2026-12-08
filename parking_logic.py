"""주차 위치 사후 보정 로직 (하드웨어와 분리된 순수 로직)

- 입차 때는 '안내한 칸'을 그대로 기록한다.
- 출차 때 '기록된 칸'과 '실제로 비워진 칸'을 비교하고,
  어긋나면 소거법으로 남은 차의 자리를 다시 맞춘다.
센서 값은 sensor_occupied(칸) 함수로 주입받으므로,
라즈베리파이 없이도 테스트할 수 있다.
"""
from dataclasses import dataclass, field
from typing import Optional

GUIDED = "안내"      # 입차 때 안내한 칸 (아직 검증 안 됨)
ESTIMATED = "추정"   # 사후 보정으로 정해진 칸
UNKNOWN = "미확정"   # 후보가 여러 개라 정하지 못함


@dataclass
class Car:
    plate: str
    spot: Optional[str]
    status: str = GUIDED
    candidates: list = field(default_factory=list)


class ParkingManager:
    def __init__(self, spots, sensor_occupied, window=30):
        self.spots = list(spots)              # 예: ["P1", "P2", "P3", "P4"]
        self.sensor_occupied = sensor_occupied
        self.window = window                  # T: 칸을 떠나 출구까지 최대 시간(초)
        self.records = {}                     # 번호판 -> Car
        self.vacated = []                     # [(칸, 시각)] 오래된 순
        self.logs = []

    # ── 입차: 안내한 칸으로 일단 기록 ──────────────────
    def on_enter(self, plate, guided_spot):
        self.records[plate] = Car(plate, guided_spot)

    # ── 이벤트 1: 칸 센서가 '차 있음 -> 없음' ─────────────
    def on_spot_vacated(self, spot, now):
        self.vacated.append((spot, now))

    # ── 이벤트 2: 출차 카메라가 번호판 인식 ───────────────
    def on_exit(self, plate, now):
        # 1) 오래된 비움 사건 버리기
        self.vacated = [(s, t) for s, t in self.vacated if now - t <= self.window]
        # 2) 기록된 칸
        R = self.records[plate].spot
        # 3) 실제로 비워진 칸 X 정하기
        spots = [s for s, _ in self.vacated]
        if R in spots:
            X = R
        elif spots:
            X = spots[0]                      # 가장 먼저 비워진 칸
        else:
            X = R
            self.logs.append(f"{plate}: 비움 감지 없음 - 센서 확인 필요")
        # 4) 사건 소비, 기록 삭제
        self.vacated = [(s, t) for s, t in self.vacated if s != X]
        del self.records[plate]
        # 5) 뒤바뀜 발견: 기록상 X에 있던 차는 거기 있을 수 없다
        if X != R:
            self.logs.append(f"{plate}: 기록 {R} / 실제 {X} 불일치")
            for car in self.records.values():
                if car.spot == X:
                    car.spot, car.status = None, UNKNOWN
        # 6) 소거법으로 다시 맞추기
        self._reconcile()
        return X

    def _reconcile(self):
        claimed = {c.spot for c in self.records.values() if c.spot}
        unclaimed = [s for s in self.spots if self.sensor_occupied(s) and s not in claimed]
        unknown = [c for c in self.records.values() if c.spot is None]
        if len(unknown) == 1 and len(unclaimed) == 1:
            car = unknown[0]
            car.spot, car.status, car.candidates = unclaimed[0], ESTIMATED, []
            self.logs.append(f"자동 보정: {car.plate} -> {car.spot}")
        else:
            for car in unknown:
                car.candidates = list(unclaimed)
            if unknown:
                self.logs.append("보정 불가: 관리자 확인 필요 "
                                 + ", ".join(f"{c.plate}{c.candidates}" for c in unknown))

    # ── 내 차 찾기 ────────────────────────────────
    def find(self, plate):
        car = self.records.get(plate)
        if car is None:
            return "주차 기록 없음"
        if car.spot is None:
            return " 또는 ".join(car.candidates) + " (확인 필요)" if car.candidates else "위치 미확정"
        return car.spot if car.status == GUIDED else f"{car.spot} (추정)"
