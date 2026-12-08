"""빈칸 배정, LED 색, LCD 문구 결정 (순수 로직 - 하드웨어/DB를 모른다)"""
from dataclasses import dataclass
from typing import Optional

import config

GREEN, RED, ORANGE, BLINK_RED = "green", "red", "orange", "blink_red"

OK, FULL, RESERVED_BUSY = "ok", "full", "reserved_busy"


@dataclass
class Assignment:
    spot: Optional[str]
    reason: str = OK


def assign(is_reserved, occupied, claimed, general_inside, hold_one=False):
    """입차 차량에게 안내할 칸을 정한다.

    is_reserved     예약 목록에 있는 번호판인가
    occupied        {칸: 센서가 '차 있음'인가}
    claimed         이미 다른 차에게 안내(기록)된 칸들 - 아직 주차 전인 차의 자리도 지킨다
    general_inside  현재 주차장 안에 있는 일반 차량 수
    hold_one        예약 차량이 아직 안 왔는데 누가 예약석에 무단 주차 중이면 True:
                    일반석 1칸을 남겨 둬서 예약 차량이 어딘가에는 들어갈 수 있게 한다

    예약석에 일반 차가 마음대로 서 있으면 예약 차량은 일반석으로 보낸다. 일반 차는 들어올 때
    일반석 하나를 배정받으므로, 그 차가 예약석에 섰다면 배정받은 일반석이 비어 있다(자리를 맞바꾸는 셈).
    """
    if is_reserved:
        r = config.RESERVED_SPOT
        if not occupied.get(r) and r not in claimed:
            return Assignment(r)
        for s in config.GENERAL_SPOTS:             # 예약석이 막혔으면 빈 일반석으로
            if not occupied.get(s) and s not in claimed:
                return Assignment(s)
        for s in config.GENERAL_SPOTS:             # 예약석에 선 차가 배정받고 안 쓴 칸: 기록보다 센서를 믿는다
            if not occupied.get(s):
                return Assignment(s)
        return Assignment(None, RESERVED_BUSY)

    # 일반 차량은 일반석이 꽉 차도 절대 예약석으로 보내지 않는다
    if general_inside >= len(config.GENERAL_SPOTS):
        return Assignment(None, FULL)
    if hold_one and sum(1 for s in config.GENERAL_SPOTS
                        if not occupied.get(s) and s not in claimed) <= 1:
        return Assignment(None, FULL)              # 남은 1칸은 예약 차량 몫
    for s in config.GENERAL_SPOTS:                 # 입구에서 가까운 순
        if not occupied.get(s) and s not in claimed:
            return Assignment(s)
    # 누군가 안내와 다른 칸에 세워 '센서 빈칸'과 '기록 빈칸'이 어긋난 경우: 센서를 믿는다
    for s in config.GENERAL_SPOTS:
        if not occupied.get(s):
            return Assignment(s)
    return Assignment(None, FULL)


def free_general(occupied, general_inside, hold_one=False):
    """일반 차가 쓸 수 있는 일반석 빈자리 수. 입차했지만 아직 주차 전인 차도 자리를 차지한 것으로 센다.
    hold_one(예약석 무단 주차 + 예약 차량 대기)이면 예약 차량 몫으로 1칸을 뺀다."""
    total = len(config.GENERAL_SPOTS)
    by_sensor = sum(1 for s in config.GENERAL_SPOTS if occupied.get(s))
    free = total - max(by_sensor, general_inside)
    if hold_one:
        free = min(free, total - by_sensor - 1)
    return max(0, free)


def is_unauthorized_reserved(spot, reserved_assigned_plate):
    """예약석에 차가 섰는데, 예약석으로 안내된 차가 없으면 무단 주차"""
    return spot == config.RESERVED_SPOT and reserved_assigned_plate is None


def led_colors(occupied, van_expected=False, violation=False):
    """칸별 LED 색. 빈칸=초록, 사용중=빨강, 예약석 대기=주황, 무단 주차=빨강 깜빡임"""
    colors = {s: RED if occupied.get(s) else GREEN for s in config.GENERAL_SPOTS}
    r = config.RESERVED_SPOT
    if occupied.get(r):
        colors[r] = BLINK_RED if violation else RED
    else:
        colors[r] = GREEN if van_expected else ORANGE   # 예약 차량이 입차 인식되면 초록
    return colors


def lcd1_text(occupied, general_inside, van_expected=False, force_full=False, hold_one=False):
    """입구 LCD1: 빈자리 수(일반석 기준) / 예약석 상태"""
    free = free_general(occupied, general_inside, hold_one)
    line1 = "FULL" if force_full or free == 0 else f"EMPTY {free}/{len(config.GENERAL_SPOTS)}"
    r = config.RESERVED_SPOT
    if occupied.get(r):
        state = "IN USE"
    else:
        state = "OK" if van_expected else "RSVD"
    return line1, f"VAN {r}: {state}"


def lcd2_welcome(spot):
    return "WELCOME!", f"GO TO {spot}"


LCD2_IDLE = ("PARKING SYSTEM", "")
LCD2_PLATE_ERROR = ("PLATE ERROR", "")
LCD2_READING = ("PLEASE WAIT", "READING PLATE")
LCD2_DUPLICATE = ("PLATE ERROR", "ALREADY INSIDE")
LCD2_FULL = ("SORRY", "FULL")
