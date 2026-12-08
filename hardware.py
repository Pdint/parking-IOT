"""센서·서보·LED·LCD·부저·카메라 제어.

make_main_hardware() / make_entry_hardware()가 config.SIM에 따라
가짜(Sim*) 또는 실제(Real*) 구현을 돌려준다. 두 구현의 메서드 이름은 같다.
실제 모드 라이브러리(gpiozero, RPLCD, picamera2)는 Real* 클래스 안에서만
import하므로 노트북(SIM)에서는 설치할 필요가 없다.

파이 #1 (센서·LED):  read_spot(칸) set_led(칸, 색) beep(횟수)
                    read_entry() entry_open() entry_close()  = 입구 센서, 입구 차단봉 열기/닫기 명령
                    read_gate()  gate_open()  gate_close()   = 출구 센서, 출구 차단봉 열기/닫기 명령
                    capture() = 출구 카메라, close()
    *_open/*_close는 '열어야 한다/닫아야 한다'는 명령을 기록하고, 서보가 이 파이에 달려 있으면
    (config.ENTRY_SERVO_PI / EXIT_SERVO_PI == 1) 바로 돌린다. beep은 '울려야 한다'는 요청만 기록한다.
    파이 #2에 달린 서보와 부저는 파이 #2가 0.3초마다 받아 간다
    (main_pi.Controller.entry_sync의 "gates"와 "beeps", take_beeps()).
파이 #2 (GrovePi, 입구 카메라·LCD·차단봉 서보·부저):  lcd1(줄1, 줄2) lcd2(줄1, 줄2)
                    set_gates(입구 열기?, 출구 열기?)  beep(횟수)  capture()=입구 카메라 close()
"""
import os
import threading

import config
from plate_ocr import PlateText


# ══ 차단기 타이밍 (SIM/실제 공통, 순수 로직) ═══════════════════
class Gate:
    """차단봉을 열고, 차가 센서를 벗어난 뒤 delay초가 지나면 닫는다.

    update(now, car_present)를 주기적으로 불러 준다.
    열었는데 차가 끝내 센서에 나타나지 않으면 timeout초 뒤 닫는다.
    single_pass=True면 한 번 열 때 한 대만: 앞차가 센서를 벗어난 뒤 뒤차가 센서에 오면 바로 닫는다
    (뒤차는 번호판을 다시 확인받고 열린다 - 꼬리 물기 방지).
    """

    def __init__(self, open_fn, close_fn, delay=None, timeout=None, single_pass=False):
        self._open_fn, self._close_fn = open_fn, close_fn
        self.single_pass = single_pass
        self.tailgate = False                 # 뒤차 때문에 닫았음 (그 차의 번호판을 새로 확인해야 함)
        self.delay = config.GATE_CLOSE_DELAY if delay is None else delay
        self.timeout = config.GATE_TIMEOUT if timeout is None else timeout
        self.is_open = False
        self._opened_at = self._clear_since = None
        self._seen_car = False

    def open(self, now, car_present=False):
        """car_present: 여는 순간 차가 이미 센서 위에 있는가"""
        if not self.is_open:
            self._open_fn()
        self.is_open, self._opened_at = True, now
        self._seen_car, self._clear_since = car_present, None

    def close(self):
        if self.is_open:
            self._close_fn()
        self.is_open = False

    def update(self, now, car_present):
        if not self.is_open:
            return
        if car_present:
            if self.single_pass and self._seen_car and self._clear_since is not None:
                self.close()                              # 앞차가 지나간 뒤 온 뒤차: 바로 내린다
                self.tailgate = True
                return
            self._seen_car, self._clear_since = True, None
        elif self._seen_car:
            if self._clear_since is None:
                self._clear_since = now
            if now - self._clear_since >= self.delay:
                self.close()
        elif now - self._opened_at >= self.timeout:
            self.close()


# ══ 부저 요청 (파이 #1 → 파이 #2) ═══════════════════════════════
class _BeepQueue:
    """파이 #1이 울려 달라고 한 횟수를 모아 두었다가 파이 #2가 가져간다.
    파이 #2가 오래 끊겨 있다가 붙어도 지난 소리를 한꺼번에 울리지 않게 STALE_SEC보다 오래된 요청은 버린다."""
    STALE_SEC = 3.0

    def __init__(self):
        import time
        self._now, self._items, self._lock = time.monotonic, [], threading.Lock()

    def add(self, times):
        with self._lock:
            self._items.append((self._now(), times))

    def take(self):
        with self._lock:
            now = self._now()
            out = [n for t, n in self._items if now - t <= self.STALE_SEC]
            self._items = []
            return out


# ══ 센서 거리 판정 ═══════════════════════════════════════
CAR, EMPTY, ERROR = "car", "empty", "error"
SIM_CAR_MM = 20                          # SIM: 차가 있을 때 센서가 재는 거리


def classify_mm(mm):
    """바닥 센서가 잰 거리(mm, 안 잡히면 None) → 차 / 빈칸 / 센서 오류.
    센서와 너무 가까운 물체(바닥에 붙은 낮은 물체, 센서를 덮은 손가락 등)는 차가 아니라 오류로 본다."""
    if mm is None or mm > config.SENSOR_CAR_MAX_MM:
        return EMPTY
    if mm < config.SENSOR_TOO_CLOSE_MM:
        return ERROR
    return CAR


# ══ SIM 구현 ════════════════════════════════════════════
class _SimBase:
    def __init__(self, name, verbose=True):
        self.name, self.verbose = name, verbose
        self.camera_source = None        # 번호판 문자열 또는 이미지 파일 이름/경로
        self.history = []                # 콘솔에 찍은 출력 (테스트용)

    def _say(self, msg):
        self.history.append(msg)
        if self.verbose:
            print(f"  [SIM {self.name}] {msg}")

    def capture(self):
        """지정한 번호판 문자열(PlateText) 또는 tests/plates/의 이미지를 돌려준다"""
        src = self.camera_source
        if not src:
            return PlateText("")
        if "/" in src and not os.path.isfile(src):       # '12가3456/전기차' = 번호판 + 종류
            text, kind = src.split("/", 1)
            return PlateText(text, kind.strip())
        path = src if os.path.isfile(src) else os.path.join(config.PLATES_DIR, src)
        if os.path.isfile(path):
            return path                  # plate_ocr.read_plate가 파일을 읽는다
        return PlateText(src)

    def close(self):
        pass


class SimMainHardware(_SimBase):
    def __init__(self, verbose=True):
        super().__init__("파이1", verbose)
        self.spot_state = {s: False for s in config.SPOTS}   # 칸 센서: 차가 있는가
        self.spot_mm = {}                                     # 칸 → 거리(mm). 정하면 spot_state 대신 사용
        self.leds = {s: "off" for s in config.SPOTS}
        self.beeps = []                  # 부저 요청 기록 (실제 소리는 파이 #2 SimEntryHardware.beeps)
        self._beep_queue = _BeepQueue()
        # 출구 (gate_*) / 입구 (entry_*): 센서에 차가 있는가, 정하면 그 거리(mm)를 잰 것으로,
        # 차단봉 명령(열어야 하는가). 실제 서보는 파이 #2(SimEntryHardware.entry_gate_open 등)가 따라 움직인다
        self.gate_state, self.gate_mm, self.gate_is_open = False, None, False
        self.entry_state, self.entry_mm, self.entry_is_open = False, None, False

    @staticmethod
    def _mm(mm, state):
        if mm is not None:
            return mm
        return SIM_CAR_MM if state else None

    def read_gate_mm(self):
        return self._mm(self.gate_mm, self.gate_state)

    def read_gate(self):
        return classify_mm(self.read_gate_mm()) == CAR

    def gate_open(self):
        self.gate_is_open = True
        self._say("출구 차단봉 열기 명령")

    def gate_close(self):
        self.gate_is_open = False
        self._say("출구 차단봉 닫기 명령")

    def read_entry_mm(self):
        return self._mm(self.entry_mm, self.entry_state)

    def read_entry(self):
        return classify_mm(self.read_entry_mm()) == CAR

    def entry_open(self):
        self.entry_is_open = True
        self._say("입구 차단봉 열기 명령")

    def entry_close(self):
        self.entry_is_open = False
        self._say("입구 차단봉 닫기 명령")

    def read_spot_mm(self, spot):
        if spot in self.spot_mm:
            return self.spot_mm[spot]
        return SIM_CAR_MM if self.spot_state[spot] else None

    def read_spot(self, spot):
        return classify_mm(self.read_spot_mm(spot)) == CAR

    def set_led(self, spot, color):
        if self.leds[spot] != color:
            self.leds[spot] = color
            self._say(f"LED {spot} = {color}")

    def beep(self, times=1):
        self.beeps.append(times)
        self._beep_queue.add(times)
        self._say(f"부저 {times}회 요청")

    def take_beeps(self):
        return self._beep_queue.take()



class SimEntryHardware(_SimBase):
    def __init__(self, verbose=True):
        super().__init__("파이2", verbose)
        self.lcd = {1: ("", ""), 2: ("", "")}
        self.entry_gate_open = self.exit_gate_open = False     # 이 파이에 달린 서보의 실제 상태
        self.beeps = []                                        # 실제로 울린 부저 (횟수)

    def beep(self, times=1):
        self.beeps.append(times)
        self._say(f"부저 {times}회")

    def set_gates(self, entry, exit_):
        """파이 #2에 달린 서보만 움직인다 (파이 #1에 달린 서보는 SimMainHardware의 *_is_open이 실제 상태)"""
        for name, attr, want, pi in (("입구", "entry_gate_open", entry, config.ENTRY_SERVO_PI),
                                     ("출구", "exit_gate_open", exit_, config.EXIT_SERVO_PI)):
            if pi != 2:
                continue
            if getattr(self, attr) != bool(want):
                setattr(self, attr, bool(want))
                self._say(f"{name} 차단봉 {'열림' if want else '닫힘'}")

    def _lcd(self, n, line1, line2):
        if self.lcd[n] != (line1, line2):
            self.lcd[n] = (line1, line2)
            self._say(f"LCD{n} [{line1:<16}|{line2:<16}]")

    def lcd1(self, line1, line2=""):
        self._lcd(1, line1, line2)

    def lcd2(self, line1, line2=""):
        self._lcd(2, line1, line2)


# ══ 실제 구현 (라즈베리파이 전용) ══════════════════════════════
# TODO(파이에서 확인): 아래 Real* 클래스는 노트북에서 실행해 볼 수 없다.
#   README의 '실제 파이 체크리스트' 순서대로 부품별로 확인할 것.
def _pigpio_factory():
    """서보 떨림 방지용 pigpio 핀 팩토리. pigpiod가 꺼져 있으면 기본 팩토리로 대체."""
    try:
        from gpiozero.pins.pigpio import PiGPIOFactory
        return PiGPIOFactory()
    except Exception as e:      # noqa: BLE001 - 데몬 미실행 등
        print(f"[hardware] pigpio 사용 불가({e}) → 소프트웨어 PWM 사용(서보가 떨릴 수 있음). "
              "'sudo systemctl enable --now pigpiod' 확인")
        return None


class _RealSensor:
    """TCRT5000 디지털 출력(DO). 감지 시 LOW가 기본, config.SENSOR_ACTIVE_LOW로 반전."""

    def __init__(self, pin):
        from gpiozero import DigitalInputDevice
        self._dev = DigitalInputDevice(pin, pull_up=None, active_state=True)

    def detected(self):
        high = bool(self._dev.value)
        return (not high) if config.SENSOR_ACTIVE_LOW else high

    def distance(self):
        """TCRT5000은 거리를 못 잰다: 감지되면 '차 거리'로, 아니면 None. (센서 오류 판별 불가)"""
        return SIM_CAR_MM if self.detected() else None


class _RealDistanceSensor:
    """VL6180X 거리 센서 (I2C, 0~100mm). 칸마다 하나씩 판 밑면에서 위를 본다.
    모든 VL6180X는 0x29 주소로 켜지므로 XSHUT 핀으로 하나씩 켜면서 주소를 바꿔 준다.
    TODO(파이에서 확인): pip install adafruit-circuitpython-vl6180x smbus2"""

    def __init__(self, i2c, address):
        import adafruit_vl6180x
        self._dev = adafruit_vl6180x.VL6180X(i2c, address=address)

    def distance(self):
        mm = self._dev.range
        return mm if self._dev.range_status == 0 else None     # 0이 아니면 '아무것도 안 잡힘'(또는 범위 밖)


def _make_sensors(names_pins):
    """{이름: 핀} → {이름: 센서}. distance면 XSHUT 핀으로 하나씩 켜며 주소를 0x29 → SENSOR_I2C_ADDR로 바꾼다."""
    if config.SENSOR_TYPE != "distance":
        return {n: _RealSensor(p) for n, p in names_pins.items()}
    import time
    import board
    import busio
    from gpiozero import DigitalOutputDevice
    from smbus2 import SMBus, i2c_msg
    xshut = {n: DigitalOutputDevice(p, initial_value=False) for n, p in names_pins.items()}   # 모두 끔
    time.sleep(0.05)
    with SMBus(config.I2C_PORT) as bus:
        for n in names_pins:
            xshut[n].on()                                   # 하나만 켜면 0x29에 나타남
            time.sleep(0.01)
            addr = config.SENSOR_I2C_ADDR[n]
            bus.i2c_rdwr(i2c_msg.write(0x29, [0x02, 0x12, addr]))   # 레지스터 0x0212 = 새 I2C 주소
    i2c = busio.I2C(board.SCL, board.SDA)
    sensors = {n: _RealDistanceSensor(i2c, config.SENSOR_I2C_ADDR[n]) for n in names_pins}
    for n, dev in sensors.items():
        dev._xshut = xshut[n]                               # 핀 객체가 사라지면 센서가 꺼지므로 붙잡아 둔다
    return sensors


class _RealServo:
    def __init__(self, pin):
        from gpiozero import AngularServo
        # TODO(파이에서 확인): SG-90 펄스 폭(0.5~2.4ms)과 열림/닫힘 각도를 실제 차단봉에 맞게 조정
        self._servo = AngularServo(pin, min_angle=0, max_angle=180,
                                   min_pulse_width=0.0005, max_pulse_width=0.0024,
                                   pin_factory=_pigpio_factory())
        self._timer = None
        self.move(config.SERVO_CLOSED_ANGLE)

    def move(self, angle):
        if self._timer:
            self._timer.cancel()
        self._servo.angle = angle
        # 도착한 뒤 신호를 끊어 떨림과 발열을 줄인다
        self._timer = threading.Timer(0.6, self._servo.detach)
        self._timer.daemon = True
        self._timer.start()


class _RealContinuousServo:
    """360° 연속회전 서보: 각도를 못 잡고 '도는 속도'만 정한다.
    열기 = 정해진 시간만큼 한쪽으로 돌리고 멈춤, 닫기 = 반대로 같은 시간.
    중간에 반대 명령이 오면 지금까지 돈 만큼만 되돌린다.
    TODO(파이에서 확인): SERVO360_SPEED / SERVO360_OPEN_SEC / SERVO360_DIRECTION을 차단봉이 90° 도는 값으로"""

    def __init__(self, pin, clock=None):
        from gpiozero import Servo
        import time
        self._clock = clock or time.monotonic
        self._servo = Servo(pin, pin_factory=_pigpio_factory())
        self._servo.detach()                 # 신호가 없으면 연속회전 서보는 멈춘다
        self._timer = None
        self._pos = 0.0                      # 0 = 닫힘, OPEN_SEC = 열림 (돈 시간으로 추정)
        self._moving = None                  # (시작 시각, 방향 +1/-1, 시작 위치)

    def _update_pos(self):
        if self._moving:
            t0, d, p0 = self._moving
            self._pos = min(max(p0 + d * (self._clock() - t0), 0.0), config.SERVO360_OPEN_SEC)

    def _stop(self):
        self._update_pos()
        self._moving = None
        self._servo.detach()

    def turn_to(self, opened):
        if self._timer:
            self._timer.cancel()
        self._update_pos()
        target = config.SERVO360_OPEN_SEC if opened else 0.0
        d = 1 if target > self._pos else -1
        seconds = abs(target - self._pos)
        if seconds < 0.02:
            self._stop()
            return
        self._moving = (self._clock(), d, self._pos)
        self._servo.value = d * config.SERVO360_DIRECTION * config.SERVO360_SPEED
        self._timer = threading.Timer(seconds, self._stop)
        self._timer.daemon = True
        self._timer.start()


class _RealGateServo:
    """차단봉 서보: kind = "angle"(180° SG90, 각도로) / "continuous"(360°, 시간으로)"""

    def __init__(self, pin, kind):
        self.kind = kind
        self._dev = _RealContinuousServo(pin) if kind == "continuous" else _RealServo(pin)

    def open(self):
        if self.kind == "continuous":
            self._dev.turn_to(True)
        else:
            self._dev.move(config.SERVO_OPEN_ANGLE)

    def close(self):
        if self.kind == "continuous":
            self._dev.turn_to(False)
        else:
            self._dev.move(config.SERVO_CLOSED_ANGLE)


def lcd_color(n, line1, line2=""):
    """Grove RGB LCD 배경색 (R, G, B). 오류·만차 = 빨강, 안내 = 초록, 평소 = 흰색/파랑."""
    text = f"{line1} {line2}".upper()
    if "ERROR" in text or "SORRY" in text or (n == 1 and line1.upper().startswith("FULL")):
        return (255, 0, 0)
    if "WELCOME" in text or (n == 1 and line1.upper().startswith("EMPTY")):
        return (0, 255, 0)
    if "WAIT" in text or "CONNECTING" in text:
        return (255, 160, 0)
    return (255, 255, 255) if n == 1 else (0, 120, 255)


class _GroveRgbLCD:
    """Grove LCD RGB Backlight (v4): 글자 칩 0x3E + 배경색 칩(PCA9633) 0x62. smbus2로 직접 보낸다."""
    TEXT, RGB = 0x3E, 0x62

    def __init__(self, n, bus):
        import time
        from smbus2 import SMBus
        self.n, self._bus_no = n, bus
        self._bus = SMBus(bus)
        for cmd in (0x28, 0x0C, 0x01, 0x06):          # 2줄 / 화면 켬·커서 끔 / 지우기 / 왼→오른쪽
            self._cmd(cmd)
            time.sleep(0.005 if cmd != 0x01 else 0.05)
        try:
            self._bus.write_byte_data(self.RGB, 0x00, 0x00)   # MODE1: 정상 동작
            self._bus.write_byte_data(self.RGB, 0x01, 0x00)   # MODE2
            self._bus.write_byte_data(self.RGB, 0x08, 0xAA)   # LED 출력 = PWM으로 제어
            self._has_rgb = True
        except OSError:
            self._has_rgb = False                             # 배경색 칩이 없는 모델(글자만)
        self._color = None

    def _cmd(self, c):
        self._bus.write_byte_data(self.TEXT, 0x80, c)

    def color(self, rgb):
        if not self._has_rgb or rgb == self._color:
            return
        k = max(0.0, min(1.0, config.LCD_RGB_BRIGHT))
        r, g, b = (int(v * k) for v in rgb)
        self._bus.write_byte_data(self.RGB, 0x04, r)
        self._bus.write_byte_data(self.RGB, 0x03, g)
        self._bus.write_byte_data(self.RGB, 0x02, b)
        self._color = rgb

    def write(self, line1, line2):
        for addr, text in ((0x80, line1), (0xC0, line2)):
            self._cmd(addr)                                   # 줄 맨 앞으로
            data = [ord(ch) if 32 <= ord(ch) < 127 else ord("?") for ch in text.ljust(16)[:16]]
            self._bus.write_i2c_block_data(self.TEXT, 0x40, data)


class _Pcf8574LCD:
    def __init__(self, n, address):
        from RPLCD.i2c import CharLCD
        self.n = n
        self._lcd = CharLCD("PCF8574", address, port=config.I2C_PORT, cols=16, rows=2)
        self._lcd.clear()

    def color(self, rgb):
        pass

    def write(self, line1, line2):
        for row, text in enumerate((line1, line2)):
            self._lcd.cursor_pos = (row, 0)
            self._lcd.write_string(text.ljust(16)[:16])


class _RealLCD:
    """LCD 하나. 없거나 끊겨도 나머지는 동작하게 오류는 출력만 하고, 다음 쓰기에 다시 연결해 본다."""

    def __init__(self, n):
        self.n, self._dev, self._shown = n, None, None
        self._open()

    def _where(self):
        if config.LCD_TYPE == "grove_rgb":
            bus = config.LCD1_BUS if self.n == 1 else config.LCD2_BUS
            return f"{bus}번 버스 0x3E/0x62 ('i2cdetect -y {bus}')"
        addr = config.LCD1_ADDR if self.n == 1 else config.LCD2_ADDR
        return f"0x{addr:02x} ('i2cdetect -y {config.I2C_PORT}')"

    def _open(self):
        try:
            if config.LCD_TYPE == "grove_rgb":
                self._dev = _GroveRgbLCD(self.n, config.LCD1_BUS if self.n == 1 else config.LCD2_BUS)
            else:
                self._dev = _Pcf8574LCD(self.n, config.LCD1_ADDR if self.n == 1 else config.LCD2_ADDR)
        except Exception as e:      # noqa: BLE001 - LCD가 없어도 나머지는 동작하게
            self._dev = None
            print(f"[hardware] LCD{self.n} 초기화 실패: {e} - {self._where()}")

    def show(self, line1, line2=""):
        if self._shown == (line1, line2):
            return
        if self._dev is None:
            self._open()
            if self._dev is None:
                self._shown = (line1, line2)          # 같은 문구로 계속 재시도하지 않게
                return
        try:
            self._dev.color(lcd_color(self.n, line1, line2))
            self._dev.write(line1, line2)
            self._shown = (line1, line2)
        except OSError as e:
            print(f"[hardware] LCD{self.n} 쓰기 실패: {e} - {self._where()}")
            self._dev = None


class _GroveBuzzer:
    """GrovePi D 포트에 꽂은 Grove 부저 모듈.
    GrovePi(I2C 0x04)에 '디지털 출력' 명령을 보낸다 (공식 grovepi.py와 같은 프로토콜:
    명령 바이트 뒤에 [포트, 값, 0]. 5 = 핀 모드, 2 = 디지털 쓰기).
    GrovePi 라이브러리를 설치하지 않아도 되게 smbus2로 직접 보낸다."""
    ADDR, PIN_MODE, DIGITAL_WRITE = 0x04, 5, 2

    def __init__(self, port):
        from smbus2 import SMBus
        self._bus, self._port, self._lock = SMBus(config.I2C_PORT), port, threading.Lock()
        self._send(self.PIN_MODE, 1)          # 출력
        self._send(self.DIGITAL_WRITE, 0)

    def _send(self, cmd, value):
        import time
        for _ in range(3):
            try:
                self._bus.write_i2c_block_data(self.ADDR, cmd, [self._port, value, 0])
                time.sleep(0.005)
                try:
                    self._bus.read_byte(self.ADDR)   # GrovePi가 돌려주는 확인 바이트를 비운다
                except OSError:
                    pass
                return
            except OSError:
                time.sleep(0.005)

    def beep(self, times):
        import time

        def run():
            with self._lock:                  # 겹쳐 오면 차례로 울린다
                for _ in range(times):
                    self._send(self.DIGITAL_WRITE, 1)
                    time.sleep(0.12)
                    self._send(self.DIGITAL_WRITE, 0)
                    time.sleep(0.12)
        threading.Thread(target=run, daemon=True).start()

    def close(self):
        self._send(self.DIGITAL_WRITE, 0)
        self._bus.close()


class _GpioBuzzer:
    """Grove 부저 모듈을 파이 핀에 바로 연결 (모듈에 트랜지스터가 있어서 GPIO로 바로 켤 수 있다)"""

    def __init__(self, pin):
        from gpiozero import Buzzer
        self._dev = Buzzer(pin)

    def beep(self, times):
        self._dev.beep(on_time=0.12, off_time=0.12, n=times, background=True)

    def close(self):
        self._dev.off()
        self._dev.close()


class _RealCamera:
    def __init__(self, size=None):
        from picamera2 import Picamera2
        self._cam = Picamera2()
        # picamera2의 "RGB888"은 메모리상 BGR 순서라 OpenCV에 그대로 넘길 수 있다
        # 초점: V2.1은 먼 곳에 맞춰져 나와서 미니어처 거리(약 11cm)는 렌즈를 돌려 맞춰야 한다
        size = tuple(size or getattr(config, "CAMERA_SIZE", (1640, 1232)))
        # 센서 전체 화각을 쓰는 모드로 고정한다 (1920x1080 같은 모드는 가운데만 잘라서 화면이 좁아진다)
        full = (3280, 2464) if size[0] > 1640 or size[1] > 1232 else (1640, 1232)
        try:
            cfg = self._cam.create_still_configuration(main={"size": size, "format": "RGB888"},
                                                       raw={"size": full})
            self._cam.configure(cfg)
        except Exception:  # noqa: BLE001 - 다른 카메라 모듈이면 기본 모드로
            self._cam.configure(self._cam.create_still_configuration(
                main={"size": size, "format": "RGB888"}))
        self._cam.start()
        try:                                              # 디지털 줌 없이 센서 전체
            self._cam.set_controls({"ScalerCrop": self._cam.camera_properties["ScalerCropMaximum"]})
        except Exception:  # noqa: BLE001
            pass

    def capture(self):
        return self._cam.capture_array()

    def close(self):
        self._cam.stop()


class _RealLeds:
    """칸별 LED. (빨강, 초록) 쌍이면 2색 LED(또는 LED 2개), 핀이 숫자 하나면 단색 LED 1개.
    2색: 초록 = 빈칸, 빨강 = 사용중, 주황(둘 다) = 예약석 대기, 빨강 깜빡 = 무단 주차
    LED 1개: 켜짐 = 빈칸(초록), 꺼짐 = 사용중(빨강), 천천히 깜빡 = 예약석 대기(주황), 빠르게 깜빡 = 무단 주차"""

    def __init__(self, pins):
        from gpiozero import LED, PWMLED
        high = not getattr(config, "LED_COMMON_ANODE", False)
        self._leds = {}
        for s, pin in pins.items():
            if isinstance(pin, tuple):       # 빨강은 밝기 조절(주황 맞추기)이 되게 PWMLED
                self._leds[s] = (PWMLED(pin[0], active_high=high), LED(pin[1], active_high=high))
            else:
                self._leds[s] = (LED(pin, active_high=high),)
        self._state = {}

    def set(self, spot, color):
        if self._state.get(spot) == color:
            return
        self._state[spot] = color
        leds = self._leds[spot]
        for led in leds:
            led.off()
        if len(leds) == 1:
            led = leds[0]
            if color == "green":
                led.on()
            elif color == "orange":
                led.blink(on_time=1.0, off_time=1.0)
            elif color == "blink_red":
                led.blink(on_time=0.15, off_time=0.15)
            return
        red, green = leds
        if color == "blink_red":
            red.blink(on_time=0.3, off_time=0.3)
        else:
            if color == "red":
                red.on()
            if color == "orange":                    # 주황 = 약한 빨강 + 초록
                red.value = getattr(config, "LED_ORANGE_RED", 0.3)
            if color in ("green", "orange"):
                green.on()


class RealMainHardware:
    """파이 #1: 칸 센서 4 + 입구 센서 + 출구 센서, 2색 LED 4, 출구 카메라.
    차단봉 서보와 부저는 파이 #2에 있어서 entry_*/gate_*/beep은 요청만 기록한다(파이 #2가 받아 간다)."""

    def __init__(self, camera=True):
        sensors = _make_sensors({**config.PIN_SPOT_SENSORS, "entry": config.PIN_ENTRY_SENSOR,
                                 "exit": config.PIN_EXIT_SENSOR})
        self._spots = {s: sensors[s] for s in config.SPOTS}
        self._entry_sensor, self._exit_sensor = sensors["entry"], sensors["exit"]
        self.entry_is_open = self.gate_is_open = False    # 차단봉 명령 (파이 #2 서보는 파이 #2가 받아 감)
        self._entry_servo = (_RealGateServo(config.PIN_ENTRY_SERVO, config.ENTRY_SERVO_KIND)
                             if config.ENTRY_SERVO_PI == 1 else None)
        self._exit_servo = (_RealGateServo(config.PIN_EXIT_SERVO, config.EXIT_SERVO_KIND)
                            if config.EXIT_SERVO_PI == 1 else None)
        self._leds = _RealLeds(config.PIN_LEDS)
        self._beep_queue = _BeepQueue()
        self._camera = _RealCamera() if camera else None

    def read_spot_mm(self, spot):
        return self._spots[spot].distance()

    def read_spot(self, spot):
        return classify_mm(self.read_spot_mm(spot)) == CAR

    def read_gate_mm(self):
        return self._exit_sensor.distance()

    def read_gate(self):
        return classify_mm(self.read_gate_mm()) == CAR

    def gate_open(self):
        if self._exit_servo and not self.gate_is_open:
            self._exit_servo.open()
        self.gate_is_open = True

    def gate_close(self):
        if self._exit_servo and self.gate_is_open:
            self._exit_servo.close()
        self.gate_is_open = False

    def read_entry_mm(self):
        return self._entry_sensor.distance()

    def read_entry(self):
        return classify_mm(self.read_entry_mm()) == CAR

    def entry_open(self):
        if self._entry_servo and not self.entry_is_open:
            self._entry_servo.open()
        self.entry_is_open = True

    def entry_close(self):
        if self._entry_servo and self.entry_is_open:
            self._entry_servo.close()
        self.entry_is_open = False

    def set_led(self, spot, color):
        self._leds.set(spot, color)

    def beep(self, times=1):
        self._beep_queue.add(times)

    def take_beeps(self):
        return self._beep_queue.take()

    def capture(self):
        return self._camera.capture()

    def close(self):
        self.gate_close()
        self.entry_close()
        if self._camera:
            self._camera.close()


class RealEntryHardware:
    """파이 #2 (GrovePi): Grove RGB LCD 2개(LCD1 = GrovePi I2C 포트, LCD2 = 소프트웨어 I2C 3번 버스) + 입구 카메라 + 차단봉 서보(이 파이에 단 것) + Grove 부저(D 포트).
    서보 신호는 GrovePi가 덮지 않은 파이 핀(config.PIN_ENTRY_SERVO 등)에 꽂는다."""

    def __init__(self, camera=True):
        self._lcd1, self._lcd2 = _RealLCD(1), _RealLCD(2)
        self._entry_servo = (_RealGateServo(config.PIN_ENTRY_SERVO, config.ENTRY_SERVO_KIND)
                             if config.ENTRY_SERVO_PI == 2 else None)
        self._exit_servo = (_RealGateServo(config.PIN_EXIT_SERVO, config.EXIT_SERVO_KIND)
                            if config.EXIT_SERVO_PI == 2 else None)
        self.entry_gate_open = self.exit_gate_open = False   # 켤 때는 닫힌 상태로 본다
        self._buzzer = None
        try:
            if getattr(config, "BUZZER_GPIO", None) is not None:
                self._buzzer = _GpioBuzzer(config.BUZZER_GPIO)
            elif config.BUZZER_GROVE_PORT is not None:
                self._buzzer = _GroveBuzzer(config.BUZZER_GROVE_PORT)
        except Exception as e:      # noqa: BLE001 - 부저가 없어도 나머지는 동작하게
            print(f"[hardware] 부저 초기화 실패: {e}")
        self._camera = _RealCamera() if camera else None

    def beep(self, times=1):
        if self._buzzer:
            self._buzzer.beep(times)

    def set_gates(self, entry, exit_):
        for servo, attr, want in ((self._entry_servo, "entry_gate_open", entry),
                                  (self._exit_servo, "exit_gate_open", exit_)):
            if servo is None:                 # 이 차단봉은 파이 #1에 달려 있다
                continue
            want = bool(want)
            if getattr(self, attr) != want:
                setattr(self, attr, want)
                if want:
                    servo.open()
                else:
                    servo.close()

    def lcd1(self, line1, line2=""):
        self._lcd1.show(line1, line2)

    def lcd2(self, line1, line2=""):
        self._lcd2.show(line1, line2)

    def capture(self):
        return self._camera.capture()

    def close(self):
        self.set_gates(False, False)
        if self._buzzer:
            self._buzzer.close()
        if self._camera:
            self._camera.close()


def make_main_hardware(sim=None, verbose=True):
    sim = config.SIM if sim is None else sim
    return SimMainHardware(verbose) if sim else RealMainHardware()


def make_entry_hardware(sim=None, verbose=True):
    sim = config.SIM if sim is None else sim
    return SimEntryHardware(verbose) if sim else RealEntryHardware()


if __name__ == "__main__":
    # 파이 #1에서: python3 hardware.py --sensors  → 센서 6개를 0.5초마다 찍는다
    #              python3 hardware.py --leds     → LED 4개: 칸마다 빨강·초록 하나씩, 그다음 전체 색 바꾸기
    # python3 hardware.py --gates   → 이 파이에 달린 차단봉을 열고 닫아 본다 (각도·360° 시간 맞추기)
    #   파이 #2: --gates 2 (입구 180° + 출구 360°), 하나만: --gates 2 entry / --gates 2 exit. 숫자를 안 주면 2
    #              python3 hardware.py --beep     → 부저를 1번, 2번, 3번 울려 본다
    #              python3 hardware.py --lcd      → LCD 2개에 실제 문구를 차례로 띄워 본다 (배경색도)
    import sys
    import time
    if "--sensors" in sys.argv:
        hw = RealMainHardware(camera=False) if not config.SIM else SimMainHardware()   # 카메라 없이도 확인
        label = {CAR: "차", EMPTY: "빈칸", ERROR: "오류"}
        if config.SENSOR_TYPE == "ir" and not config.SIM:
            print("적외선 센서: 가까이 물체가 있으면 '차'. 손을 대도 '빈칸'이면 config.py SENSOR_ACTIVE_LOW를 반대로,\n"
                  "아무것도 없는데 '차'면 센서 모듈 가변저항(감도)을 줄인다. 괄호 안은 핀 전압 (L = 0V, H = 3.3V)")
            devs = {**{s: hw._spots[s] for s in config.SPOTS}, "입구": hw._entry_sensor, "출구": hw._exit_sensor}
        try:
            while True:
                if config.SENSOR_TYPE == "ir" and not config.SIM:
                    print("  ".join(f"{k}={'차' if d.detected() else '빈칸'}({'H' if d._dev.value else 'L'})"
                                    for k, d in devs.items()))
                else:
                    vals = {**{s: hw.read_spot_mm(s) for s in config.SPOTS},
                            "입구": hw.read_entry_mm(), "출구": hw.read_gate_mm()}
                    print("  ".join(f"{k}={'-' if v is None else f'{v:.0f}mm'}({label[classify_mm(v)]})"
                                    for k, v in vals.items()))
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
    elif "--leds" in sys.argv:
        hw = RealMainHardware(camera=False) if not config.SIM else SimMainHardware()
        names = {"green": "초록 (빈칸)", "red": "빨강 (사용 중)", "orange": "주황 (예약석 대기)",
                 "blink_red": "빨강 깜빡임 (무단 주차)", "off": "끔"}
        try:
            print("① 칸마다 하나씩: 그 칸만 빨강 → 초록. 다른 칸이 켜지면 배선이 바뀐 것")
            for spot in config.SPOTS:
                for color in ("red", "green"):
                    print(f"   {spot} {names[color]}  (핀 {config.PIN_LEDS[spot]})")
                    for s in config.SPOTS:
                        hw.set_led(s, color if s == spot else "off")
                    time.sleep(1.5)
            print("② 4개 전부 같은 색")
            for color in ("green", "red", "orange", "blink_red"):
                print(f"   전체 {names[color]}")
                for s in config.SPOTS:
                    hw.set_led(s, color)
                time.sleep(3)
        except KeyboardInterrupt:
            pass
        finally:
            for s in config.SPOTS:
                hw.set_led(s, "off")
            hw.close()
    elif "--gates" in sys.argv:
        pi = 1 if "1" in sys.argv[sys.argv.index("--gates") + 1:] else 2
        gates = [name for name, p in (("입구", config.ENTRY_SERVO_PI), ("출구", config.EXIT_SERVO_PI)) if p == pi]
        only = {"entry": "입구", "exit": "출구"}
        pick = [only[a] for a in sys.argv if a in only]
        gates = [g for g in gates if not pick or g in pick]
        print(f"파이 #{pi}에 달린 차단봉: {', '.join(gates) or '없음'}")
        print(f"  읽은 설정 파일: {config.__file__}")
        print(f"  입구 {config.ENTRY_SERVO_KIND} 핀 GPIO{config.PIN_ENTRY_SERVO} 각도 {config.SERVO_CLOSED_ANGLE}→{config.SERVO_OPEN_ANGLE}")
        print(f"  출구 {config.EXIT_SERVO_KIND} 핀 GPIO{config.PIN_EXIT_SERVO} "
              f"SPEED={config.SERVO360_SPEED} OPEN_SEC={config.SERVO360_OPEN_SEC} DIRECTION={config.SERVO360_DIRECTION}")
        if pi == 1:
            hw = RealMainHardware(camera=False) if not config.SIM else SimMainHardware()
            ops = {"입구": (hw.entry_open, hw.entry_close), "출구": (hw.gate_open, hw.gate_close)}
        else:
            hw = RealEntryHardware(camera=False) if not config.SIM else SimEntryHardware()
            ops = {"입구": (lambda: hw.set_gates(True, False), lambda: hw.set_gates(False, False)),
                   "출구": (lambda: hw.set_gates(False, True), lambda: hw.set_gates(False, False))}
        for name in gates:
            op, cl = ops[name]
            wait = max(2.0, config.SERVO360_OPEN_SEC + 1.0)
            print(f"{name} 차단봉 열기"); op(); time.sleep(wait)
            print(f"{name} 차단봉 닫기"); cl(); time.sleep(wait)
        hw.close()
    elif "--beep" in sys.argv:
        hw = RealEntryHardware(camera=False) if not config.SIM else SimEntryHardware()
        for n in (1, 2, 3):
            print(f"부저 {n}번"); hw.beep(n); time.sleep(1.5)
        hw.close()
    elif "--snap" in sys.argv:
        # 실제 입출차 때와 같은 설정으로 한 장 찍어 저장 → plate_ocr.py --debug 로 원인 찾기
        import cv2
        # python3 hardware.py --snap 파일.jpg [3280x2464] → 해상도를 바꿔 찍어 비교할 수 있다
        args = sys.argv[sys.argv.index("--snap") + 1:]
        path = next((a for a in args if a.lower().endswith((".jpg", ".png"))), "snap.jpg")
        size = next((tuple(int(v) for v in a.lower().split("x")) for a in args
                     if "x" in a and a.lower().replace("x", "").isdigit()), None)
        cam = _RealCamera(size)
        time.sleep(1.5)                                   # 노출·화이트밸런스가 자리 잡을 때까지
        img = cam.capture()
        cam.close()
        cv2.imwrite(path, img)
        print(f"저장: {path} ({img.shape[1]}x{img.shape[0]}) → python3 plate_ocr.py --debug {path}")
    elif "--lcd" in sys.argv:
        if config.SIM:
            hw = SimEntryHardware()
            lcds = {1: lambda a, b: hw.lcd1(a, b), 2: lambda a, b: hw.lcd2(a, b)}
        else:
            real = {n: _RealLCD(n) for n in (1, 2)}
            lcds = {n: real[n].show for n in (1, 2)}
        print(f"LCD 종류 {config.LCD_TYPE}: LCD1 = {config.LCD1_BUS}번 버스, LCD2 = {config.LCD2_BUS}번 버스")
        demo = [("LCD1 TEST", "BUS OK", "LCD2 TEST", "BUS OK"),
                ("EMPTY 2/3", "VAN P4: RSVD", "PARKING SYSTEM", ""),
                ("EMPTY 2/3", "VAN P4: RSVD", "PLEASE WAIT", "READING PLATE"),
                ("EMPTY 1/3", "VAN P4: RSVD", "WELCOME!", "GO TO P2"),
                ("FULL", "VAN P4: IN USE", "SORRY", "FULL"),
                ("EMPTY 1/3", "VAN P4: OK", "PLATE ERROR", "")]
        try:
            for a1, b1, a2, b2 in demo:
                print(f"   LCD1 [{a1:<16}|{b1:<16}]  LCD2 [{a2:<16}|{b2:<16}]")
                lcds[1](a1, b1); lcds[2](a2, b2)
                time.sleep(3)
        except KeyboardInterrupt:
            pass
    else:
        print("사용법 (파이 #1): python3 hardware.py --sensors   센서 6개 확인\n"
              "                 python3 hardware.py --leds      LED 4개 확인\n"
              "       (파이 #2): python3 hardware.py --gates 2   차단봉 2개(입구 180°, 출구 360°) 열고 닫기\n"
              "                  python3 hardware.py --gates 2 exit   출구만 (entry = 입구만)\n"
              "                  python3 hardware.py --beep      Grove 부저 울리기\n"
              "                  python3 hardware.py --lcd       LCD 2개 문구·배경색 확인")
