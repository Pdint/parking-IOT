import sys

import hardware
from hardware import Gate
from plate_ocr import PlateText, read_plate


def test_SIM은_실제_라이브러리를_import하지_않는다():
    hw = hardware.make_main_hardware(sim=True, verbose=False)
    hardware.make_entry_hardware(sim=True, verbose=False)
    assert isinstance(hw, hardware.SimMainHardware)
    for lib in ("gpiozero", "RPLCD", "picamera2", "smbus2", "pigpio"):
        assert lib not in sys.modules


def test_SIM과_실제의_메서드_이름이_같다():
    def public(cls):
        return {n for n in dir(cls) if not n.startswith("_") and callable(getattr(cls, n))}
    assert public(hardware.RealMainHardware) <= public(hardware.SimMainHardware)
    assert public(hardware.RealEntryHardware) <= public(hardware.SimEntryHardware)


def test_SIM_센서와_출력():
    hw = hardware.SimMainHardware(verbose=False)
    assert hw.read_spot("P1") is False and hw.read_gate() is False
    hw.spot_state["P1"] = True
    assert hw.read_spot("P1") is True
    hw.set_led("P1", "red"); hw.beep(3); hw.gate_open()
    assert hw.leds["P1"] == "red" and hw.beeps == [3] and hw.gate_is_open
    ehw = hardware.SimEntryHardware(verbose=False)
    ehw.lcd1("EMPTY 2/3", "VAN P4: RSVD")
    assert ehw.lcd[1] == ("EMPTY 2/3", "VAN P4: RSVD") and not hasattr(hw, "lcd1")
    assert any("LED P1 = red" in h for h in hw.history)


def test_SIM_카메라는_지정한_번호판을_돌려준다():
    hw = hardware.SimMainHardware(verbose=False)
    assert read_plate(hw.capture()) is None                 # 아무것도 안 정했으면 인식 실패
    hw.camera_source = "12가3456"
    shot = hw.capture()
    assert isinstance(shot, PlateText) and read_plate(shot) == "12가3456"
    hw.camera_source = "???"
    assert read_plate(hw.capture()) is None


def make_gate():
    calls = []
    return Gate(lambda: calls.append("open"), lambda: calls.append("close"), delay=2, timeout=15), calls


def test_차가_센서를_벗어나고_2초_뒤에_닫힌다():
    g, calls = make_gate()
    g.open(0)
    g.update(1, True); g.update(5, True)          # 차가 지나가는 중에는 계속 열림
    g.update(6, False); g.update(7.9, False)
    assert g.is_open
    g.update(8, False)
    assert not g.is_open and calls == ["open", "close"]


def test_차가_다시_감지되면_닫기_대기를_다시_시작():
    g, _ = make_gate()
    g.open(0); g.update(1, True); g.update(2, False); g.update(3, True); g.update(4, False)
    g.update(5.5, False)
    assert g.is_open
    g.update(6, False)
    assert not g.is_open


def test_차가_안_오면_타임아웃으로_닫힌다():
    g, calls = make_gate()
    g.open(0); g.update(14, False)
    assert g.is_open
    g.update(15, False)
    assert not g.is_open and calls == ["open", "close"]


def test_여는_순간_차가_센서_위에_있었으면_벗어난_뒤_2초에_닫힌다():
    g, _ = make_gate()
    g.open(0, car_present=True)
    g.update(0.1, False); g.update(2.0, False)       # 열자마자 지나가도 타임아웃(15초)까지 기다리지 않음
    assert g.is_open
    g.update(2.1, False)
    assert not g.is_open


def test_거리로_차_빈칸_센서오류를_나눈다():
    import config
    from hardware import CAR, EMPTY, ERROR, classify_mm
    assert classify_mm(None) == EMPTY
    assert classify_mm(config.SENSOR_CAR_MAX_MM + 1) == EMPTY
    assert classify_mm(config.SENSOR_TOO_CLOSE_MM - 1) == ERROR
    assert classify_mm(config.SENSOR_TOO_CLOSE_MM) == CAR
