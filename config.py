"""설정 모음: 핀, 칸, 네트워크. 값은 여기서만 바꾸면 된다.

환경변수로 덮어쓸 수 있는 것
  PARKING_SIM=1/0     SIM 모드 강제 (기본: 라즈베리파이가 아니면 SIM)
  MAIN_PI_HOST=...    파이 #1 주소 (파이 #2 카메라·LCD 노드에서 사용)
"""
import os


def _on_raspberry_pi():
    try:
        with open("/proc/device-tree/model") as f:
            return "Raspberry Pi" in f.read()
    except OSError:
        return False


def _env_flag(name, default):
    v = os.environ.get(name)
    return default if v is None else v.strip().lower() in ("1", "true", "yes", "on")


# ── 실행 모드 ─────────────────────────────────────────
SIM = _env_flag("PARKING_SIM", not _on_raspberry_pi())

# ── 주차칸 ───────────────────────────────────────────
GENERAL_SPOTS = ["P1", "P2", "P3"]        # 배정 순서 (가운데 2x2 배치: 위 P1 P2 / 아래 P3 P4)
RESERVED_SPOT = "P4"                      # 13인승 대형차 전용 예약석
SPOTS = GENERAL_SPOTS + [RESERVED_SPOT]

# ── 파이 #1 핀 (BCM 번호) : 적외선 센서 6 + 2색 LED 4 + 출구 카메라 ──
# 입구 차단봉 서보와 부저는 파이 #2에 있다 (아래 파이 #2 절). 파이 #1은 열고 닫을지·울릴지 정해서 보낸다.
PIN_SPOT_SENSORS = {"P1": 5, "P2": 6, "P3": 13, "P4": 19}
PIN_ENTRY_SENSOR = 4
PIN_EXIT_SENSOR = 26
# 차단봉 서보를 어느 파이에 달았나 (1 또는 2)와 그 파이의 BCM 핀. 옮기면 여기 두 줄만 바꾼다
EXIT_SERVO_PI = 2
PIN_EXIT_SERVO = 13                       # 파이 #2: 33번 핀 (빨강 → 4번 핀 5V, 갈색 → 34번 핀 GND)
# 출구 서보를 파이 #1에 달려면 EXIT_SERVO_PI = 1, PIN_EXIT_SERVO = 21 (T-Cobbler GPIO21 줄, 빨강 → 5V0 줄)
# 칸마다 2색 LED(다리 3개) 1개: (빨강 핀, 초록 핀)
# 초록 = 빈칸, 빨강 = 사용중, 주황(둘 다) = 예약석 대기, 빨강 깜빡 = 무단 주차
# 단색 LED 1개만 쓰면 {"P1": 17, ...}처럼 숫자 하나 (켜짐 = 빈칸, 깜빡임으로 나머지 구분)
PIN_LEDS = {"P1": (22, 23), "P2": (12, 16), "P3": (17, 27), "P4": (24, 25)}
# 가운데(공통) 다리를 GND에 꽂아서 켜지면 False(공통 캐소드), 3.3V에 꽂아야 켜지면 True(공통 애노드)
LED_COMMON_ANODE = False
# 주황일 때 빨강 밝기(0~1). 저항을 공통 다리에 1개만 달면 빨강이 세게 보여서 낮춰 둔다.
# 주황이 빨강처럼 보이면 더 낮추고, 노랑/초록처럼 보이면 올린다
LED_ORANGE_RED = 0.3

# ── 파이 #2 (GrovePi) : LCD 2 + 입구 카메라 + 차단봉 서보 2개(입구 180°, 출구 360°) + Grove 부저 ──
# 서보 신호는 GrovePi가 덮지 않고 남은 파이 핀(27~40번)에, 전원은 GrovePi 위로 올라온 핀에 꽂는다
#   입구: 신호 32번, 5V 2번, GND 6번 / 출구: 신호 33번, 5V 4번, GND 34번
# GrovePi가 쓰는 핀(3·5번 I2C, 8·10번 시리얼, 19·21·23·24·26번 SPI)은 피한다
# 입구 서보: None = 서보 없음 → 입구 차단봉이 '열릴' 때 부저로 알린다 (서보를 달면 2로)
ENTRY_SERVO_PI = None
PIN_ENTRY_SERVO = 12                      # 파이 #2: 32번 핀 (파이 쪽 노출 핀)
# 서보 종류: "angle" = 180° 서보(SG90, 각도로 열고 닫음) / "continuous" = 360° 연속회전 서보(시간으로)
ENTRY_SERVO_KIND = "angle"
EXIT_SERVO_KIND = "continuous"
# Grove 부저 모듈 연결: 둘 중 하나만 쓴다 (둘 다 None이면 부저 없음)
#   BUZZER_GPIO       = 파이 핀에 바로 연결 (노랑 SIG → 36번 핀 = GPIO16, 빨강 → 3.3V/5V, 검정 → 39번 GND)
#   BUZZER_GROVE_PORT = GrovePi D 포트 번호 (8 = D8). GrovePi(0x04)가 응답해야 울린다
BUZZER_GPIO = None
BUZZER_GROVE_PORT = 8
# 파이 #1과 이 시간 넘게 연결이 끊기면 파이 #2가 자기에게 달린 차단봉을 스스로 닫는다(초)
GATE_OFFLINE_CLOSE_SEC = 15.0
I2C_PORT = 1                              # GrovePi의 I2C 포트 = 파이 I2C 1번 버스 (GrovePi 자체는 0x04)
# LCD 종류: "grove_rgb" = Grove LCD RGB Backlight (글자 0x3E + 배경색 0x62, 주소 고정)
#           "pcf8574"   = 1602 I2C 백팩 LCD (0x27/0x26처럼 주소를 바꿀 수 있음)
LCD_TYPE = "grove_rgb"
# Grove RGB LCD는 주소를 못 바꿔서 두 개를 같은 버스에 꽂으면 충돌한다 → 버스를 나눈다
#   LCD1 = GrovePi I2C 포트 (1번 버스)
#   LCD2 = 파이 쪽 노출 핀으로 만든 소프트웨어 I2C 3번 버스 (29번 핀 GPIO5 = SDA, 31번 핀 GPIO6 = SCL)
#          전원은 GrovePi D4 포트에 꽂은 Grove-암 케이블의 빨강(5V)·검정(GND) (2·4번 5V 핀은 서보가 씀)
#          /boot/config.txt 에 dtoverlay=i2c-gpio,bus=3,i2c_gpio_sda=5,i2c_gpio_scl=6 (install_pi.sh 2가 넣어 줌)
LCD1_BUS = 1
LCD2_BUS = 3
LCD1_ADDR = 0x27                          # pcf8574일 때만: 입구 빈자리 수
LCD2_ADDR = 0x26                          # pcf8574일 때만: 입차 안내
LCD_RGB_BRIGHT = 1.0                      # Grove RGB 배경 밝기 (0~1, 눈부시면 낮춘다)
SYNC_SEC = 0.3                            # 파이 #2가 파이 #1에 촬영 요청·LCD 문구·차단봉 상태를 물어보는 주기
CAPTURE_TIMEOUT_SEC = 10                  # 입구 촬영을 요청하고 이 시간 안에 번호판이 안 오면 수동 처리

# ── 센서 / 서보 ───────────────────────────────────────
SENSOR_ACTIVE_LOW = False                 # 이 모형의 HW-006: 감지 시 HIGH (손 대면 차). 반대로 나오면 True
# 센서 종류: "distance" = VL6180X 거리 센서(mm를 잰다 → 너무 가까운 물체를 센서 오류로 거를 수 있음)
#            "ir"       = TCRT5000 적외선 센서(있다/없다만 알아서 거리 판별 불가)
SENSOR_TYPE = "ir"                        # 지금 쓰는 센서는 HW-006(적외선). VL6180X로 바꾸면 "distance"
# 아래는 "distance"일 때만 쓴다. 바닥 센서가 위를 보고 거리를 잰다 (센서 면은 판 밑면, 바닥보다 10mm 아래)
SENSOR_TOO_CLOSE_MM = 12                  # 이보다 가까우면 센서 오류: 바닥에 붙은 낮은 물체(스케이트보드 등)·센서를 덮은 손가락
SENSOR_CAR_MAX_MM = 45                    # TOO_CLOSE ~ 이 거리 = 차 밑면. 더 멀거나 안 잡히면 빈칸
# distance면 PIN_SPOT_SENSORS·PIN_ENTRY_SENSOR·PIN_EXIT_SENSOR가 각 센서의 XSHUT(켜기) 핀이 된다
SENSOR_I2C_ADDR = {"P1": 0x30, "P2": 0x31, "P3": 0x32, "P4": 0x33, "exit": 0x34, "entry": 0x35}   # VL6180X는 모두 0x29로 켜져서 하나씩 바꿔 준다
DEBOUNCE_SEC = 0.5                        # 센서 값이 이 시간 이상 유지돼야 반영
SERVO_CLOSED_ANGLE = 0
SERVO_OPEN_ANGLE = 90
# 360° 서보: 값(-1~1)이 클수록 빨리 돈다. OPEN_SEC 동안 돌려서 차단봉이 90° 올라가게 맞춘다
SERVO360_SPEED = 1.0
SERVO360_OPEN_SEC = 0.5
SERVO360_DIRECTION = 1                    # 열 때 반대로 돌면 -1
GATE_CLOSE_DELAY = 2.0                    # 차가 센서를 벗어난 뒤 닫기까지(초) - 입구
EXIT_GATE_CLOSE_DELAY = 0.5               # 출구: 차가 센서를 벗어나면 바로 닫아 뒤차가 따라 못 나가게
                                          # (앞차가 지나간 뒤 뒤차가 센서에 오면 이 시간과 상관없이 바로 닫힘)
GATE_TIMEOUT = 15.0                       # 열었는데 차가 안 오면 닫기(초)

# ── 로직 ─────────────────────────────────────────────
EXIT_WINDOW_SEC = 30                      # T: 칸을 떠나 출구까지 최대 시간(초)
# 카메라 해상도 (Pi Camera V2.1 = IMX219). 1640x1232 = 센서 전체 화각을 2x2로 묶은 모드(빠르고 노이즈 적음)
# 3280x2464 = 최대(번호판이 화면에서 작을 때 유리, 대신 촬영·인식이 느림). 1280x720은 위아래가 잘린다
CAMERA_SIZE = (1640, 1232)
OCR_RETRIES = 3                           # 첫 촬영 실패 후 다시 찍는 횟수
PARK_TIMEOUT_SEC = 180                    # 입차 후 주차까지 최대 시간(초) - 주차 시점 추정용
RELOCATE_WINDOW_SEC = 15                  # 칸을 비우고 다른 칸으로 옮겨 설 때까지 최대 시간(초)
LCD_HOLD_SEC = 8                          # 안내 문구 유지 시간


# ── 네트워크 ──────────────────────────────────────────
MAIN_PI_HOST = os.environ.get("MAIN_PI_HOST", "192.168.43.10")   # 파이 #1 주소
MAIN_PI_PORT = 5000
HTTP_RETRIES = 3                          # 첫 시도 실패 후 재시도 횟수
HTTP_TIMEOUT = 3
HTTP_RETRY_WAIT = 1.0

# ── 파일 ─────────────────────────────────────────────
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "parking.db")
OCR_FAIL_DIR = os.path.join(BASE_DIR, "ocr_fail")   # 번호판 인식에 실패한 사진을 남기는 곳 (None이면 안 남김)
PLATES_DIR = os.path.join(BASE_DIR, "tests", "plates")
