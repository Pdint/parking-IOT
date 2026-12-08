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


class _FakeBus:
    """smbus2.SMBus 흉내: 보낸 바이트를 기록한다."""
    log = []

    def __init__(self, bus):
        self.bus = bus

    def write_byte_data(self, addr, reg, val):
        _FakeBus.log.append((self.bus, addr, reg, val))

    def write_i2c_block_data(self, addr, reg, data):
        _FakeBus.log.append((self.bus, addr, reg, bytes(data).decode()))


def test_Grove_RGB_LCD는_버스를_나눠서_글자와_배경색을_보낸다(monkeypatch):
    import types
    import config
    monkeypatch.setitem(sys.modules, "smbus2", types.SimpleNamespace(SMBus=_FakeBus))
    monkeypatch.setattr(config, "LCD_TYPE", "grove_rgb")
    monkeypatch.setattr(config, "LCD_RGB_BRIGHT", 1.0)
    _FakeBus.log = []
    lcd1, lcd2 = hardware._RealLCD(1), hardware._RealLCD(2)
    lcd1.show("FULL", "VAN P4: IN USE")
    lcd2.show("WELCOME!", "GO TO P2")
    log = _FakeBus.log
    assert (config.LCD1_BUS, 0x3E, 0x40, "FULL".ljust(16)) in log
    assert (config.LCD1_BUS, 0x3E, 0x40, "VAN P4: IN USE".ljust(16)) in log
    assert (config.LCD2_BUS, 0x3E, 0x40, "GO TO P2".ljust(16)) in log
    assert (config.LCD1_BUS, 0x62, 0x04, 255) in log and (config.LCD1_BUS, 0x62, 0x03, 0) in log   # 만차 = 빨강
    assert (config.LCD2_BUS, 0x62, 0x03, 255) in log and (config.LCD2_BUS, 0x62, 0x04, 0) in log   # 안내 = 초록
    n = len(log)
    lcd2.show("WELCOME!", "GO TO P2")                 # 같은 문구는 다시 안 보낸다
    assert len(log) == n


def test_LCD가_없어도_멈추지_않는다(monkeypatch):
    import types
    import config

    class Dead(_FakeBus):
        def write_byte_data(self, *a):
            raise OSError(121, "Remote I/O error")
    monkeypatch.setitem(sys.modules, "smbus2", types.SimpleNamespace(SMBus=Dead))
    monkeypatch.setattr(config, "LCD_TYPE", "grove_rgb")
    lcd = hardware._RealLCD(2)
    lcd.show("PARKING SYSTEM", "")                    # 예외 없이 넘어간다
    lcd.show("WELCOME!", "GO TO P1")


def test_LCD_배경색_규칙():
    assert hardware.lcd_color(1, "FULL", "VAN P4: RSVD") == (255, 0, 0)
    assert hardware.lcd_color(1, "EMPTY 2/3", "VAN P4: RSVD") == (0, 255, 0)
    assert hardware.lcd_color(2, "PLATE ERROR", "") == (255, 0, 0)
    assert hardware.lcd_color(2, "PLEASE WAIT", "READING PLATE") == (255, 160, 0)
    assert hardware.lcd_color(2, "PARKING SYSTEM", "") == (0, 120, 255)


def test_출구_차단봉은_한_번에_한_대만_뒤차가_오면_바로_닫는다():
    calls = []
    g = Gate(lambda: calls.append("open"), lambda: calls.append("close"), delay=0.5, timeout=15, single_pass=True)
    g.open(0.0, car_present=True)                 # 앞차가 센서 위에서 번호판 확인 → 열림
    g.update(1.0, True)
    g.update(2.0, False)                          # 앞차가 센서를 벗어남
    g.update(2.2, True)                           # 0.5초가 되기 전에 뒤차가 센서에 옴
    assert not g.is_open and calls == ["open", "close"]


def test_출구_차단봉은_앞차가_지나가면_짧게_기다렸다_닫는다():
    g = Gate(lambda: None, lambda: None, delay=0.5, timeout=15, single_pass=True)
    g.open(0.0, car_present=True)
    g.update(1.0, False)
    g.update(1.4, False)
    assert g.is_open
    g.update(1.6, False)
    assert not g.is_open
