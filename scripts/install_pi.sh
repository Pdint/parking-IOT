#!/usr/bin/env bash
# 라즈베리파이 설치 스크립트 (Raspberry Pi OS Bullseye / Bookworm)
#
#   파이 #1 (센서·LED·출구 카메라·웹):     bash scripts/install_pi.sh 1
#   파이 #2 (GrovePi·LCD·서보·부저·입구 카메라): bash scripts/install_pi.sh 2
#
# 하는 일
#   1. apt 패키지 설치 (없는 패키지는 건너뛰고 알려 준다)
#   2. pigpiod 켜기 (서보 떨림 방지)
#   3. I2C 켜기 (파이 #2만, LCD·GrovePi)
#   4. ~/parking-venv 가상환경을 만들고 requirements-pi.txt 설치
#   5. 설치 확인
set -u
ROLE="${1:-}"
if [[ "$ROLE" != "1" && "$ROLE" != "2" ]]; then
  echo "사용법: bash scripts/install_pi.sh 1   (파이 #1)"
  echo "        bash scripts/install_pi.sh 2   (파이 #2)"
  exit 1
fi
cd "$(dirname "$0")/.."
VENV="$HOME/parking-venv"

echo "== 1. apt 패키지 설치 (파이 #$ROLE) =="
sudo apt update
COMMON="git python3-venv python3-pip python3-flask python3-requests python3-numpy python3-opencv \
python3-gpiozero python3-rpi.gpio python3-picamera2 tesseract-ocr tesseract-ocr-kor i2c-tools pigpio python3-pigpio"
MISSING=()
for pkg in $COMMON; do
  if ! sudo apt install -y "$pkg" >/dev/null 2>&1; then
    MISSING+=("$pkg")
  fi
done
if (( ${#MISSING[@]} )); then
  echo "!! 설치하지 못한 패키지: ${MISSING[*]}"
  echo "   (OS 버전에 따라 이름이 다를 수 있다. 결과를 조원에게 알려 줄 것)"
fi

echo "== 2. pigpiod 켜기 =="
if command -v pigpiod >/dev/null 2>&1; then
  sudo systemctl enable --now pigpiod && echo "pigpiod 켜짐"
else
  echo "pigpiod 없음 → 서보는 소프트웨어 PWM으로 동작 (조금 떨 수 있음)"
fi

if [[ "$ROLE" == "2" ]]; then
  echo "== 3. I2C 켜기 (LCD·GrovePi) =="
  sudo raspi-config nonint do_i2c 0 && echo "I2C 켜짐 (처음 켰다면 재부팅 필요: sudo reboot)"
  # LCD2용 소프트웨어 I2C 3번 버스: 29번 핀(GPIO5) = SDA, 31번 핀(GPIO6) = SCL
  BOOTCFG=/boot/config.txt; [[ -f /boot/firmware/config.txt ]] && BOOTCFG=/boot/firmware/config.txt
  if ! grep -q "^dtoverlay=i2c-gpio,bus=3" "$BOOTCFG"; then
    echo "dtoverlay=i2c-gpio,bus=3,i2c_gpio_sda=5,i2c_gpio_scl=6,i2c_gpio_delay_us=2" | sudo tee -a "$BOOTCFG" >/dev/null
    echo "I2C 3번 버스(LCD2) 추가됨 → 재부팅 필요: sudo reboot"
  else
    echo "I2C 3번 버스(LCD2) 이미 있음"
  fi
fi

echo "== 4. 가상환경 + pip 패키지 =="
if [[ ! -d "$VENV" ]]; then
  python3 -m venv --system-site-packages "$VENV"
fi
"$VENV/bin/pip" install --upgrade pip >/dev/null
"$VENV/bin/pip" install -r requirements-pi.txt

echo "== 5. 확인 =="
"$VENV/bin/python" - <<'PY'
import importlib
mods = ["flask", "requests", "numpy", "cv2", "gpiozero", "pytesseract", "RPLCD", "smbus2", "picamera2"]
for m in mods:
    try:
        importlib.import_module(m)
        print(f"  OK   {m}")
    except Exception as e:  # noqa: BLE001
        print(f"  없음 {m}  ({type(e).__name__}: {e})")
PY
if command -v tesseract >/dev/null 2>&1; then
  tesseract --list-langs 2>/dev/null | grep -q '^kor$' && echo "  OK   tesseract kor" || echo "  없음 tesseract 한국어(kor)"
fi

echo
echo "끝. 실행은 가상환경의 파이썬으로:"
if [[ "$ROLE" == "1" ]]; then
  echo "  $VENV/bin/python hardware.py --sensors     # 센서 확인"
  echo "  $VENV/bin/python main_pi.py                # 메인 프로그램 + 웹"
else
  echo "  $VENV/bin/python hardware.py --gates       # 서보 확인"
  echo "  $VENV/bin/python hardware.py --beep        # 부저 확인"
  echo "  MAIN_PI_HOST=<파이1 IP> $VENV/bin/python entry_pi.py"
fi
