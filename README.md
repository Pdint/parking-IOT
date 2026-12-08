# 미니어처 주차장 관리 시스템

라즈베리파이 3 두 대(파이 #1 센서·LED·출구 카메라, 파이 #2 GrovePi + 입구 카메라·LCD·차단봉 서보·부저)로 동작하는 주차장 모형용 소프트웨어.
부품이 없어도 노트북에서 SIM 모드로 전체 흐름을 시연·테스트할 수 있다.
Python 3.9 이상에서 동작한다 (라즈베리파이 OS Bullseye 기본 파이썬 3.9에서 테스트 확인).

```
[파이 #1  main_pi.py + web.py]  센서 6개(칸 4·입구·출구), 2색 LED 4, 출구 카메라, 차단봉·부저 시점 결정
   입구 센서에 차 → 촬영 요청 ─┐
                               │  파이 #2가 0.3초마다 POST /api/entry/sync → {capture, lcd1, lcd2, gates, beeps}
[파이 #2  entry_pi.py]  GrovePi │  요청이 있으면 입구 카메라로 찍고 OCR → POST /api/entry {plate, seq}
   LCD1(GrovePi I2C)·LCD2(I2C 3번) ←┤  파이 #1이 칸 배정 → 입구 차단봉 '열기' 결정, LCD 문구 결정
   서보 2개·부저 ←────────────┘  gates = {entry, exit}, beeps = [횟수]: 파이 #2가 그대로 서보 2개·부저를 움직인다
[파이 #1]  출구 센서 → 출구 카메라 OCR → 위치 사후 보정 + DB → 출구 차단봉 '열기' 결정 (파이 #2의 360° 서보가 다음 동기화에 연다)
```

| 파일 | 역할 |
|---|---|
| `config.py` | 핀, 칸 목록, 예약석, T(30초), 파이 #1 주소, SIM 여부 |
| `parking_logic.py` | 위치 기록 + 출차 시 사후 보정 (기존 파일 그대로) |
| `arrival_tracker.py` | 주차 시점 추정: 칸 센서가 켜질 때 누가 세웠는지 추정 (순수 로직) |
| `allocator.py` | 빈칸 배정, LED 색, LCD 문구 (순수 로직) |
| `plate_ocr.py` | 사진 → 번호판 (OpenCV + Tesseract kor) |
| `hardware.py` | 센서·서보(180°/360°)·LED·LCD·부저·카메라, SIM/실제 구현(파이 #1 `MainHardware`, 파이 #2 `EntryHardware`), 차단기 타이밍 |
| `db.py` | SQLite: 입출차 기록, 예약, 이벤트 로그 |
| `main_pi.py` | 파이 #1 메인 루프(`Controller`): 센서·LED, 차단봉 2개를 언제 열고 닫을지, 입구 촬영 요청, 출구 |
| `web.py` | Flask 관리 화면 + API |
| `entry_pi.py` | 파이 #2 입구 카메라·LCD·차단봉 서보 노드 |
| `sim_console.py` | SIM 모드 키보드 조작 도구 |
| `tests/` | pytest, 테스트 번호판 이미지(`plates/`), 이미지 생성·정확도 스크립트 |

## 1. 노트북에서 SIM 실행

Python 3.9 이상.

```bash
pip install -r requirements.txt
```

```bash
python3 sim_console.py
```

브라우저에서 `http://localhost:5000` 을 열어 두고 콘솔에 입력한다. (`--quiet`: LED/LCD 출력 숨김, `--port 5001`: 포트 변경)

```
sim> enter 11가1111        입차 → P1 안내
sim> enter 22나2222        입차 → P2 안내
sim> park 11가1111 P2      안내와 다른 칸에 주차
sim> park 22나2222 P1
sim> leave 11가1111
sim> exit 11가1111         출차 → 22나2222가 "P1 (추정)"으로 보정됨
sim> status
```

그 밖에: `reserve 123가4567`(예약 등록 후 `enter`하면 P4 안내), `enter ???`(인식 실패 → 관리 화면에서 직접 입력),
`enter plate_01.png`(tests/plates 이미지를 실제 OCR로 인식 — Tesseract 필요), `cancel`, `wait 3`, `help`.

- 번호판 문자열만 쓰는 시연에는 OpenCV/Tesseract가 없어도 된다.
- 이미지 OCR까지 노트북에서 해 보려면 Tesseract와 한국어 데이터를 설치한다
  (우분투: `sudo apt install tesseract-ocr tesseract-ocr-kor`, 맥: `brew install tesseract tesseract-lang`,
  윈도우: UB Mannheim 설치 파일에서 Korean 선택).

### 테스트

```bash
python3 -m pytest
```

```bash
python3 tests/check_ocr_accuracy.py
```

`check_ocr_accuracy.py [폴더]`는 폴더 안 `labels.csv`(file,plate)의 이미지를 읽어 정확도를 출력한다.
파이 카메라로 찍은 실제 사진도 같은 형식으로 모아 확인할 수 있다. 테스트 이미지는 `python3 tests/make_plates.py`로 다시 만든다.

## 2. 배선표

BCM 번호 기준. 바꾸려면 `config.py`만 수정한다.

### 파이 #1 (센서·LED) - T-Cobbler

| 부품 | 부품 핀 | 파이 핀 |
|---|---|---|
| HW-006 적외선 센서 P1 / P2 / P3 / P4 | OUT | GPIO5 / GPIO6 / GPIO13 / GPIO19 |
| HW-006 입구 센서 / 출구 센서 | OUT | GPIO4 / GPIO26 |
| HW-006 공통 (6개) | VCC / GND | **3.3V** / GND |
| 2색 LED P1 (다리 3개) | 빨강 / 초록 | GPIO22 / GPIO23 |
| 2색 LED P2 | 빨강 / 초록 | GPIO12 / GPIO16 |
| 2색 LED P3 | 빨강 / 초록 | GPIO17 / GPIO27 |
| 2색 LED P4 | 빨강 / 초록 | GPIO24 / GPIO25 |
| 2색 LED 공통 | 가운데 다리 | 220~330Ω 저항 → GND (LED마다 1개. 공통 애노드면 3.3V + `LED_COMMON_ANODE = True`) |
| Pi Camera V2.1 (출구) | 리본 케이블 | CSI 포트 |

출구 서보는 파이 #2에 있다. 파이 #1에 다시 달려면 `config.py`에서 `EXIT_SERVO_PI = 1`, `PIN_EXIT_SERVO = 21`
(T-Cobbler GPIO21 줄, 빨강은 `5V0` 줄 빈 구멍에 바로)로 바꾸고 파이 #1에서 `--gates 1`로 확인한다.

LED 색: 초록 = 빈칸, 빨강 = 사용 중, 주황(빨강+초록) = 예약석 대기, 빨강 깜빡임 = 무단 주차.
다리 2개짜리 단색 LED를 쓰면 `PIN_LEDS`에 핀 하나만 적는다(켜짐 = 빈칸, 깜빡임으로 나머지 구분).
주황은 빨강을 약하게(`LED_ORANGE_RED = 0.3`) + 초록을 켜서 만든다. 빨강처럼 보이면 값을 낮춘다.
2색 LED는 다리 순서가 제품마다 달라서(보통 가운데가 공통) 코인 전지(CR2032)를 다리에 대 보고 먼저 어느 다리가 빨강인지 확인한다.

### 파이 #2 (GrovePi) - 입구 카메라 + LCD 2개 + 차단봉 서보 2개 + 부저

LCD는 **Grove LCD RGB Backlight** 2개다(글자 0x3E + 배경색 0x62, 주소를 못 바꾼다). 같은 버스에 둘 다 꽂으면 주소가 겹치므로
**LCD1은 GrovePi의 I2C 포트(1번 버스)**, **LCD2는 파이 쪽 노출 핀으로 만든 소프트웨어 I2C 3번 버스**에 꽂는다.
3번 버스는 `/boot/config.txt`의 `dtoverlay=i2c-gpio,bus=3,i2c_gpio_sda=5,i2c_gpio_scl=6,i2c_gpio_delay_us=2` 한 줄로 생긴다
(`bash scripts/install_pi.sh 2`가 넣어 준다. 넣은 뒤 재부팅). 1602 백팩 LCD로 바꾸면 `config.py`의 `LCD_TYPE = "pcf8574"`.
서보는 GrovePi에 꽂지 않는다(GrovePi 펌웨어에는 서보 기능이 없다). GrovePi는 파이 앞쪽 26핀(1~26번)만 덮고
그 핀을 위로 다시 올려 주므로, **전원은 GrovePi 위로 올라온 핀**, **신호는 GrovePi가 덮지 않은 파이 핀(27~40번)**에 암 점퍼로 꽂는다.
핀 번호는 물리 번호(헤더 1~40번)이고, 1번은 SD카드 쪽 끝 안쪽 줄이다.

| 부품 | 연결 |
|---|---|
| LCD1 (빈자리 수) | GrovePi I2C 포트 아무 곳 ← Grove 케이블 그대로 |
| LCD2 (안내 칸) | 그로브-암 점퍼 변환 케이블: 노랑 SCL → **31번 핀(GPIO6)**, 흰색 SDA → **29번 핀(GPIO5)**, 빨강 VCC·검정 GND → **GrovePi D4 포트**에 꽂은 그로브-암 케이블의 빨강·검정에 수-수 점퍼로 이어 준다(그 케이블의 노랑·흰색은 안 씀). 2·4번 5V 핀은 서보가 쓴다 |
| 입구 차단봉: 180° 서보 (SG90) 신호(주황) — 지금은 **서보 없음**(`ENTRY_SERVO_PI = None`): 입차 때 부저 1번으로 알림. 서보를 달면 `2`로 | **32번 핀 = GPIO12** (파이 쪽 노출 핀) |
| 입구 서보 전원(빨강) / GND(갈색) | **2번 핀 = 5V** / **6번 핀 = GND** (GrovePi 위로 올라온 핀) |
| 출구 차단봉: 360° 연속회전 서보 신호(주황) | **33번 핀 = GPIO13** (파이 쪽 노출 핀) |
| 출구 서보 전원(빨강) / GND(갈색) | **4번 핀 = 5V** (GrovePi 위) / **34번 핀 = GND** (파이 쪽) |
| Pi Camera V2.1 (입구) | CSI 포트 (GrovePi를 꽂은 채로 리본 케이블을 넣는다) |

GrovePi가 쓰는 핀(3·5번 I2C, 8·10번 시리얼, 19·21·23·24·26번 SPI)에는 아무것도 꽂지 않는다.

부저는 **Grove 부저 모듈**을 Grove 케이블로 GrovePi **D8 포트**에 꽂는다(`BUZZER_GROVE_PORT = 8`, 다른 D 포트면 그 번호).
GrovePi에 I2C로 '디지털 출력' 명령을 보내서 울리므로 GrovePi 라이브러리는 필요 없고 `smbus2`만 있으면 된다.
GrovePi(0x04)가 응답해야 울린다(`i2cdetect -y -r 1`에 `04`). GrovePi가 응답하지 않으면 부저를 파이 핀에 바로 연결할 수 있다:
노랑(SIG) → **36번 핀 = GPIO16**, 빨강 → 3.3V(17번) 또는 5V, 검정 → **39번 핀 = GND**, 그리고 `BUZZER_GPIO = 16`, `BUZZER_GROVE_PORT = None`.
울릴 때는 파이 #1이 정한다(입차 1번, 출차 2번, 만차·중복·예약석 무단 주차 3번). 파이 #2는 0.3초마다 받아서 울린다.
파이 #2에서 `python3 hardware.py --beep`으로 1·2·3번 울려 볼 수 있다.

서보 종류는 `ENTRY_SERVO_KIND` / `EXIT_SERVO_KIND`(`"angle"` = 180°, `"continuous"` = 360°)로 바꾼다.
360° 서보는 각도를 못 잡아서 '`SERVO360_SPEED` 속도로 `SERVO360_OPEN_SEC`초 돌리고 멈춤'으로 연다.
닫을 때는 반대로 같은 시간 돈다. 서보를 단 파이에서 `python3 hardware.py --gates 1`(파이 #1) 또는 `--gates 2`(파이 #2)로 열고 닫으며 차단봉이 딱 90° 움직이게 시간을 맞추고,
반대로 돌면 `SERVO360_DIRECTION = -1`. 돌린 시간으로 위치를 추정하므로 여러 번 쓰면 조금씩 틀어질 수 있다(손으로 맞춰 주면 됨).
360° 서보는 켤 때 닫혀 있다고 보므로 `entry_pi.py`를 켜기 전에 출구 차단봉 팔을 닫힌 자리에 맞춰 둔다.

LCD 문구, 촬영 시점, 차단봉을 열고 닫을 시점은 모두 파이 #1이 정한다(센서가 파이 #1에 있으므로).
파이 #2는 0.3초마다 물어봐서 찍고, 띄우고, 서보 2개를 그 상태로 맞추기만 한다(최대 0.3초 늦게 움직인다).
파이 #1과 `GATE_OFFLINE_CLOSE_SEC`(15초) 넘게 연결이 끊기면 파이 #2가 차단봉 2개를 스스로 닫는다.
출구 차단봉은 **한 번에 한 대만** 내보낸다: 차가 출구 센서를 벗어나면 `EXIT_GATE_CLOSE_DELAY`(0.5초) 뒤 닫고,
그 전에 뒤차가 센서에 붙어 오면 바로 닫은 다음 뒤차 번호판을 새로 확인해서 열어 준다(꼬리 물기 방지).
파이 #1과 연결이 끊기면 LCD1에 `CONNECTING...`이 뜨고, 입구 차가 `CAPTURE_TIMEOUT_SEC`(10초) 동안 기다리면
파이 #1이 관리 화면에 "입구 카메라 응답 없음"을 띄운다(번호판을 직접 입력하면 차단봉이 열림).

주의
- 칸·차단기 센서는 **HW-006 적외선 트래커 센서**(TCRT5000)다. **3.3V로 구동**한다(5V면 OUT도 5V가 되어 GPIO에 위험).
- 센서 면(검은 부품 두 개)은 **바닥과 같은 높이**로 박는다. 감지 거리가 몇 mm라 더 깊으면 차까지 닿지 않는다.
- 차 밑면이 검으면 적외선이 흡수돼 감지가 안 된다. 센서가 지나는 차 밑에 흰 종이테이프나 은박을 붙인다.
- 이 센서는 있다/없다만 알아서 '센서에 너무 가까운 물체(스케이트보드 등) = 센서 오류'는 가려낼 수 없다.
  VL6180X 거리 센서로 바꾸면 `SENSOR_TYPE = "distance"`로 이 기능이 켜진다(배선: XSHUT을 위 OUT 자리에, SDA/SCL은 파이 #1의 SDA1·SCL1,
  `pip install adafruit-circuitpython-vl6180x smbus2`). SIM에서는 `block P2 3`으로 미리 볼 수 있다.
- 감지 확인: 파이 #1에서 `python3 hardware.py --sensors` (센서 6개, 적외선 센서는 감지되면 20, 아니면 없음으로 표시)
- 서보 2개와 GrovePi·LCD가 모두 파이 #2의 5V를 쓴다. 어댑터는 5V 3A. 서보가 움직일 때 파이 #2가 재부팅되거나 LCD가 깜빡이면 서보 전원만 외부 5V로 옮기고 GND를 파이 #2와 묶는다.
- Grove RGB LCD는 주소를 못 바꾸므로 두 개를 같은 버스(GrovePi I2C 포트 두 곳 포함)에 꽂으면 안 된다. LCD2는 3번 버스로.
- LCD2를 파이 핀에 바로 꽂기 전에: LCD2만 5V·GND에 꽂은 상태(SDA/SCL은 빼고)에서 SDA·SCL 선과 GND 사이 전압을 재 본다. 3.3V 이하면 그대로, 5V 가까이 나오면 VCC를 1번 핀(3.3V)으로 옮긴다(글자가 흐리면 레벨 시프터).

## 3. 파이 설치 (Raspberry Pi OS Bookworm 기준)

**한 번에 설치 (추천)**: 저장소를 받은 폴더에서 파이 번호에 맞게 실행한다. apt 패키지, pigpiod, (파이 #2는) I2C,
`~/parking-venv` 가상환경과 `requirements-pi.txt`(pytesseract, RPLCD, smbus2, pytest)를 설치하고 마지막에 확인 결과를 보여 준다.
Bullseye에서도 동작하며, 설치하지 못한 apt 패키지는 이름을 알려 준다.

```bash
bash scripts/install_pi.sh 1
```

```bash
bash scripts/install_pi.sh 2
```

아래는 스크립트가 하는 일을 손으로 할 때의 명령이다.

두 파이 공통:

```bash
sudo apt update
```

```bash
sudo apt install -y python3-venv python3-flask python3-requests python3-opencv python3-numpy python3-gpiozero python3-pigpio pigpio python3-picamera2 tesseract-ocr tesseract-ocr-kor
```

```bash
sudo systemctl enable --now pigpiod
```

파이 #2만 추가(LCD, GrovePi I2C). GrovePi 전용 라이브러리는 설치하지 않아도 된다:

```bash
sudo apt install -y i2c-tools
```

```bash
sudo raspi-config nonint do_i2c 0
```

pip 패키지는 시스템 패키지를 볼 수 있는 가상환경에 설치한다:

```bash
python3 -m venv --system-site-packages ~/parking-venv
```

```bash
~/parking-venv/bin/pip install pytesseract RPLCD smbus2 pytest
```

## 4. 두 파이 네트워크 설정

1. 휴대폰 핫스팟을 켜고 두 파이를 같은 Wi-Fi에 연결한다 (`sudo raspi-config` → System Options → Wireless LAN).
2. 파이 #1에서 주소를 확인한다.

```bash
hostname -I
```

3. 파이 #2가 그 주소를 쓰도록 `config.py`의 `MAIN_PI_HOST`를 고치거나 실행할 때 환경변수로 준다.
   핫스팟은 주소가 바뀔 수 있으므로 호스트 이름(`<파이1 호스트이름>.local`)을 쓰면 편하다.
4. 파이 #2에서 연결을 확인한다.

```bash
curl http://<파이1 주소>:5000/api/status
```

## 5. 파이에서 실행

파이 #1 (센서·LED·출구 카메라, 웹):

```bash
cd parking && ~/parking-venv/bin/python main_pi.py
```

파이 #2 (GrovePi, 입구 카메라·LCD·차단봉 서보·부저):

```bash
cd parking && MAIN_PI_HOST=<파이1 주소> ~/parking-venv/bin/python entry_pi.py
```

관리 화면은 같은 핫스팟에 연결된 휴대폰에서 `http://<파이1 주소>:5000`.
화면은 위쪽 **이용자**(주차 현황, 내 차 찾기)와 아래쪽 **관리자**(주차 중인 차량·배정/후보 칸, 최근 입출차, 예약 목록, 수동 조작)로 나뉜다.
주차 현황은 가운데 섬의 2행 2열(위 P1 P2 / 아래 P3 P4, 가운데 LED 벽, 오른쪽 입구 → 왼쪽 출구)이고,
빈 칸은 기본 모양, 사용 중인 칸은 빨강으로만 표시한다(어떤 차인지는 이용자 화면에 보이지 않음).
예약석(P4)을 누르면 들어올 차의 번호를 받아 예약한다.
예약은 한 번에 **한 대만** 받는다(이미 있으면 거절, 예약 목록에 예약한 시각 표시). 예약자가 **입차하면 예약 목록에서 빠지고**
바로 다음 예약을 받을 수 있다. 입차한 예약자가 예약석 대신 다른 칸에 서거나 `PARK_TIMEOUT_SEC`(180초) 안에 예약석에 서지 않으면 일반 차로 센다.
예약자가 오기 전에 누가 예약석에 무단 주차하면(빨강 깜빡임 + 부저), 그 차가 나가거나 예약자가 올 때까지
**일반석 빈자리를 1 줄여서**(LCD1·웹에도 반영) 예약자가 들어갈 일반석 1칸을 남겨 둔다. 예약자는 예약석이 막혀 있으면 그 칸으로 안내한다.
파이에서도 `PARKING_SIM=1`을 주면 SIM으로 돈다(부품 연결 전 네트워크만 확인할 때 유용).

API: `GET /api/status`, `POST /api/entry/sync {}` → `{"capture", "lcd1", "lcd2", "gates": {"entry", "exit"}, "beeps": [횟수]}`,
`POST /api/entry {"plate", "seq"}` → `{"ok", "reason", "spot", "open", "lcd1", "lcd2", "gates", "beeps"}`,
`POST /api/reserve {"plate", "action": "add"|"remove"}`, 그 밖은 `web.py` 맨 위 설명 참고.

## 6. 실제 파이 체크리스트 (노트북에서 확인할 수 없는 부분)

코드의 `TODO(파이에서 확인)` 주석과 짝을 이룬다. 위에서부터 하나씩 확인한다.

- [ ] 파이 #2에서 `i2cdetect -y 1`에 0x3E·0x62(LCD1, 0x70도 보일 수 있음)와 GrovePi 0x04, `i2cdetect -y 3`에 0x3E·0x62(LCD2)가 보인다
- [ ] `python3 hardware.py --lcd`: LCD 2개에 문구가 차례로 뜨고 배경색이 바뀐다(만차·오류 빨강, 안내 초록, 대기 주황)
- [ ] `python3 hardware.py --sensors`로 센서마다 차를 올렸을 때만 감지되는지 확인 (반대면 `SENSOR_ACTIVE_LOW` 반전, 차 밑이 검으면 흰 테이프)
- [ ] 칸 센서 4개: 차를 올리면 관리 화면의 해당 칸이 빨강이 되고 그 칸 LED가 초록 → 빨강이 된다
- [ ] 파이 #2에서 `python3 hardware.py --gates 2`: 입구(180°)는 `SERVO_CLOSED_ANGLE` / `SERVO_OPEN_ANGLE`, 출구(360°)는 `SERVO360_OPEN_SEC` / `SERVO360_DIRECTION`이 차단봉 90°와 맞는다
- [ ] LED: 빈칸 초록, 사용 중 빨강, 예약석 대기 주황, 무단 주차 빨강 깜빡임 (빨강/초록이 반대면 `PIN_LEDS` 쌍 순서를 바꾼다, 아예 안 켜지면 `LED_COMMON_ANODE`)
- [ ] 파이 #2에서 `python3 hardware.py --beep`: Grove 부저(D8)가 1·2·3번 울린다. 안 울리면 `i2cdetect -y 1`에 0x04(GrovePi)가 보이는지, 포트 번호가 `BUZZER_GROVE_PORT`와 같은지
- [ ] 카메라: `rpicam-still -o test.jpg`로 번호판이 선명한지 (V2.1은 근접 초점이 안 맞을 수 있어 렌즈를 돌려 조정)
- [ ] 실제 촬영 사진 10장 이상으로 `tests/check_ocr_accuracy.py <폴더>` 정확도 확인, 파이 3에서의 인식 시간 측정
- [ ] 번호판 인쇄물: 흰 바탕 + 검은 테두리 + 굵은 글꼴 (윤곽 검출이 테두리 사각형에 의존한다)
- [ ] 입구 센서에 차를 올리면 LCD2에 `READING PLATE` → 파이 #2가 찍고 → LCD2에 칸이 뜨고 입구 차단봉이 열린다. 파이 #2를 끄면 10초 뒤 관리 화면에 '입구 카메라 응답 없음'
- [ ] `EXIT_WINDOW_SEC`(T=30초)이 모형에서 '칸을 떠나 출구까지' 걸리는 시간보다 넉넉한지

## 7. 자주 생기는 문제

| 증상 | 원인과 해결 |
|---|---|
| 360° 서보가 멈추지 않고 계속 돈다 | 신호를 끊으면 멈추는데 계속 돌면 서보 옆 중심 조절 나사를 돌려 맞춘다 |
| 서보가 가만히 있어도 떤다 | `pigpiod`가 꺼져 있으면 소프트웨어 PWM으로 동작한다 → `sudo systemctl enable --now pigpiod`. 전원 부족이면 외부 5V 사용. 코드는 이동 0.6초 뒤 신호를 끊는다 |
| 서보가 움직일 때 파이가 재부팅된다 | 서보 전원을 파이에서 뽑은 경우. 외부 5V + GND 공통 |
| 차단봉이 전혀 안 움직인다 | 파이 #2의 `entry_pi.py`가 실행 중인지(관리 화면에 파이 #2 연결 끊김 경고), 신호선이 파이 #2 32번(입구)·33번(출구) 핀인지, 서보 빨강이 5V(2번·4번 핀)인지 |
| 차를 올려도 감지가 안 된다 | 센서가 바닥보다 깊이 박혔거나 차 밑면이 검다 → 센서 면을 바닥 높이로, 차 밑에 흰 테이프. 3.3V 연결 확인 |
| 빈칸인데 차가 있다고 나온다 / 반대로 나온다 | `SENSOR_ACTIVE_LOW` 반전. 홈 벽이나 흰 바닥 반사면 센서 앞 홈 안쪽을 검게 칠한다 |
| 센서 값이 깜빡거린다 | 주변 조명(햇빛·백열등)의 적외선 간섭 → 가림막. `DEBOUNCE_SEC`을 늘린다 |
| LCD가 안 나온다 / 하나만 나온다 | `i2cdetect -y 1`(LCD1)·`i2cdetect -y 3`(LCD2). 3번 버스가 아예 없으면 `/boot/config.txt`의 `dtoverlay=i2c-gpio...` 줄과 재부팅 확인. LCD 두 개를 같은 버스에 꽂으면 둘 다 이상해진다 |
| LCD 배경만 켜지고 글자가 없다 | VCC가 3.3V면 글자가 흐리다 → 5V로 (위 전압 확인 참고) |
| 번호판을 못 읽는다 | 초점·조명·각도 확인, `tesseract --list-langs`에 `kor`이 있는지. 인식 실패 시 관리 화면에서 직접 입력 가능 |
| 파이 #2가 "연결할 수 없음" / LCD1에 `CONNECTING...` / 관리 화면에 "입구 카메라 응답 없음" | 같은 핫스팟인지, `MAIN_PI_HOST`가 맞는지, 파이 #1의 `main_pi.py`가 실행 중인지 |
| `ModuleNotFoundError: gpiozero` (노트북) | SIM이 꺼져 있다 → `PARKING_SIM=1` |

## 8. 동작 메모와 한계

- **번호판 종류(일반 / 영업용 / 전기차)는 바탕색으로 구분한다** (`plate_ocr.read_plate_info`).
  번호판 영역의 HSV 중간값으로 흰색·옛 초록 = 일반, 노랑 = 영업용, 하늘색 = 전기차. 색을 모르겠으면 글자로 짐작한다(바·사·아·자·배 = 영업용).
  파이 #2가 번호판과 함께 `kind`를 보내고, 입출차 기록(`sessions.plate_kind`)과 관리 화면(전기차·영업용 꼬리표), 내 차 찾기에 나온다.
  기준값은 `plate_ocr.PLATE_COLOR`. 실제 카메라 사진으로 `python3 plate_ocr.py --color 사진.jpg`를 돌려 H·S·V 값을 보고 맞춘다.
  전기차 번호판은 컬러로 인쇄해야 한다. SIM에서는 `12가3456/전기차`처럼 종류를 붙여 넣을 수 있다.
- **차량 추정** (`plate_ocr.guess_vehicle`): 번호판 글자와 종류로 차량을 짐작해 DB `sessions.vehicle_type`에 저장하고 관리 화면 꼬리표로 보여 준다.
  앞 숫자로 차종(두 자리 01~69 승용, 70~79 승합, 80~97 화물, 98~99 특수 / 세 자리 100~699 승용, 700~799 승합, 800~979 화물, 980~997 특수, 998~999 긴급),
  한글로 용도(아·바·사·자 + 노란 영업용 번호판 = 승용이면 **택시**, 승합이면 **버스** / 배 = 택배 화물차 / 하·허·호 = 렌터카),
  하늘색이면 앞에 '전기'(예: 전기 승용차, 전기 택시)를 붙인다. 번호판만으로 짐작한 것이라 '추정'이다.
- 번호판은 `12가3456`, `123가4567`과 지역명이 붙은 영업용(노란 바탕)을 받는다.
  한 줄형은 실제처럼 왼쪽에 지역명이 세로로 쌓여 있고(`경`/`남` + `12바 3456`), 두 줄형은 `경남 12` / `가 3456`.
  세로 지역명이 작아 못 읽으면 틀린 번호 대신 지역명을 뺀 번호(`12바3456`)를 내고,
  후보가 한 대뿐이면 입차 기록과 같은 차로 처리한다(지역명이 서로 다르면 다른 차).
  2004년 이전 옛 자가용 번호판(초록 바탕에 흰 글자, `서울 12` / `가 3456`)과 1996년 이전 한 자리 번호(`서울1가2345`)도 읽는다.
  어두운 바탕이면 이진화 뒤 색을 뒤집어 검은 글자로 만든 다음 OCR 한다.
  인쇄용 번호판: **`docs/번호판_인쇄용.pdf`**를 '실제 크기(100%)', 컬러로 인쇄한다. 첫 장은 시연 세트(일반 3대, P4 예약 대형차, 택시, 버스, 택배, 렌터카, 전기차 - 차 한 대에 앞·뒤 2장), 그다음 장은 OCR 확인용 크기별 번호판. 다시 만들 때는 `python3 tests/make_print_sheet.py` (일반 폭 30mm, 지역명·옛 번호판은 40mm 이상 권장).
- 빈자리 수는 "입차했지만 아직 주차 전인 차"도 자리를 차지한 것으로 센다(3대가 들어오면 센서가 비어 있어도 만차).
- LCD1 둘째 줄: `VAN P4: RSVD`(비어 있고 예약 차량 대기) / `OK`(예약 차량이 입차해 이동 중) / `IN USE`(사용 중).
- 위치 보정은 두 단계다.
  1. **주차 시점 추정**(`arrival_tracker.py`): 입차 후 아직 주차 전인 차가 1대일 때 안내하지 않은 칸의 센서가 켜지면
     그 칸으로 바로 고친다("P3 (추정)"). 여러 대가 동시에 엉뚱한 칸에 세우면 "P2 또는 P3 (확인 필요)"로 둔다.
  2. **출차 시 사후 보정**(`parking_logic.py`): 서로의 안내 칸에 바꿔 세운 경우는 주차 순간에는 알 수 없고, 한 대가 나갈 때 바로잡힌다.
  3. **자리 옮김 추정**(`arrival_tracker.py`): 주차 전인 차가 없는데 한 칸이 꺼지고 `RELOCATE_WINDOW_SEC`(15초) 안에
     다른 칸이 켜졌으며 그 사이 출차가 없었으면, 그 차가 옮긴 것으로 보고 기록을 따라 옮긴다.
- 추정이 틀릴 수 있는 경우(그래서 결과는 항상 "(추정)"으로 표시하고, 틀리면 출차 때 사후 보정이 다시 잡는다)
  - 주차 전인 차가 있는 동안 다른 차가 칸을 옮기면, 옮겨 간 칸을 주차 전인 차의 자리로 본다(둘을 구분할 수 없음).
  - 입차 기록이 없는 차가 세우면 주차 전인 차 또는 방금 칸을 떠난 차의 자리로 본다.
  - 입차 후 `PARK_TIMEOUT_SEC`(180초) 안에 주차하지 않은 차는 추정 대상에서 뺀다.
- 예약석 무단 주차는 "P4로 안내된 차가 없을 때 P4 센서가 켜짐"으로 판정한다. 예약 차량이 이동 중일 때 다른 차가 먼저 세우면 구분하지 못한다.
- 파이 #1을 재시작하면 DB의 미출차 기록을 안내한 칸 기준으로 복원한다(보정 상태는 복원하지 않음). 처음부터 시작하려면 `parking.db`를 지운다.
- 관리 화면에는 로그인이 없다. 시연용 핫스팟 안에서만 사용한다.

## 9. 3인 역할 분담 제안

| 담당 | 맡는 일 | 주로 보는 파일 |
|---|---|---|
| A. 하드웨어/배선 | 모형 제작, 배선, 센서 감도·서보 각도 조정, `hardware.py`의 Real* 확인, 6번 체크리스트 | `hardware.py`, `config.py` |
| B. 카메라·OCR·파이 #2 | 카메라 설치·초점, 번호판 인쇄, 실제 사진으로 정확도 측정·전처리 조정, 파이 #2 설정과 네트워크 | `plate_ocr.py`, `entry_pi.py`, `tests/plates/` |
| C. 로직·DB·웹·통합 | 배정·보정 규칙, 관리 화면, 테스트 유지, SIM 시연 시나리오 준비, 최종 통합 | `allocator.py`, `arrival_tracker.py`, `parking_logic.py`, `main_pi.py`, `db.py`, `web.py`, `sim_console.py` |

부품이 도착하기 전에는 A·B도 SIM으로 흐름을 익히고, 통합 때는 `PARKING_SIM=1`로 네트워크부터 확인한 뒤 부품을 하나씩 붙인다.
