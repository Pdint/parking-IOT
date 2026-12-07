"""테스트용 번호판 이미지 생성 (PIL).  실행: python3 tests/make_plates.py

tests/plates/plate_XX.png 와 정답 목록 labels.csv 를 만든다.
파일 이름에 한글을 쓰지 않는 이유: 운영체제마다 한글 파일 이름 처리(NFC/NFD)가 달라서.
이미 만들어 둔 이미지가 폴더에 들어 있으므로, 다시 만들 때만 한글 글꼴이 필요하다.
"""
import csv
import os
import random

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plates")
FONTS = [
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",          # 라즈베리파이 OS / 우분투: apt install fonts-nanum
    "C:/Windows/Fonts/malgunbd.ttf",                                # 윈도우
    "/System/Library/Fonts/Supplemental/AppleGothic.ttf",           # 맥
]

OLD = "old"                 # two_line 자리에 넣으면 옛 초록 번호판
EV = "ev"                   # two_line 자리에 넣으면 전기차 번호판 (하늘색 바탕, 한 줄)

# (번호판, 회전 각도, 밝기, 흐림, 잡음)  - 쉬운 것부터 조건이 나쁜 것까지
CASES = [
    ("12가3456", 0, 1.00, 0.0, 0), ("34나5678", 0, 1.00, 0.0, 0), ("56다7890", 2, 0.95, 0.0, 4),
    ("78라1234", -2, 0.90, 0.5, 4), ("90마2468", 3, 0.85, 0.5, 6), ("11거1357", -3, 1.00, 0.8, 6),
    ("123가4567", 0, 1.00, 0.0, 0), ("234너5678", 2, 0.90, 0.5, 4), ("345더6789", -2, 0.80, 0.8, 8),
    ("22버2222", 4, 0.75, 0.5, 8), ("33서0303", -4, 0.70, 1.0, 10), ("456호0915", 0, 0.65, 1.0, 10),
    # 지역명 번호판: 한 줄(영업용) / 두 줄(옛 번호판). 마지막 값 True = 두 줄
    ("경남12바3456", 0, 1.00, 0.0, 0), ("서울34사5678", 2, 0.90, 0.5, 4), ("부산70아1234", -2, 0.85, 0.5, 6),
    ("경기56자7890", 3, 0.80, 0.8, 8),
    ("경남12가3456", 0, 1.00, 0.0, 0, True), ("서울34나5678", 2, 0.90, 0.5, 4, True),
    ("대구56다7890", -2, 0.85, 0.5, 6, True), ("제주78라1234", 3, 0.80, 0.8, 8, True),
    # 옛 초록 번호판(2004년 이전 자가용): 초록 바탕 흰 글자. 한 자리 숫자는 1996년 이전
    ("서울12가3456", 0, 1.00, 0.0, 0, OLD), ("경남34나5678", 2, 0.90, 0.5, 4, OLD),
    ("부산56다7890", -2, 0.85, 0.5, 6, OLD), ("충북78마1234", 3, 0.80, 0.8, 8, OLD),
    ("서울1가2345", 0, 1.00, 0.0, 0, OLD), ("전남7로8899", -3, 0.85, 0.5, 6, OLD),
    # 전기차 번호판: 하늘색 바탕 검은 글자 (바탕색으로 '전기차'를 구분하는지 확인용)
    ("12가3456", 0, 1.00, 0.0, 0, EV), ("157나2468", 2, 0.90, 0.5, 4, EV),
    ("34더5678", -2, 0.80, 0.8, 8, EV),
]


def expected_kind(text, two_line=False):
    """정답 번호판 종류: 하늘색 = 전기차, 노랑(지역명이 있는 새 번호판) = 영업용, 흰색·옛 초록 = 일반"""
    if two_line == EV:
        return "전기차"
    if two_line != OLD and split_plate(text)[0]:
        return "영업용"
    return "일반"


def find_font(size):
    for path in FONTS:
        if os.path.isfile(path):
            return ImageFont.truetype(path, size)
    raise SystemExit("한글 글꼴을 찾지 못했습니다. FONTS 목록에 경로를 추가하세요.")


REGIONS = ("서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원",
           "충북", "충남", "전북", "전남", "경북", "경남", "제주")


def split_plate(text):
    """'경남12가3456' → ('경남', '12', '가', '3456'). 지역명이 없으면 첫 값은 ''."""
    region = next((r for r in REGIONS if text.startswith(r)), "")
    rest = text[len(region):]
    return region, rest[:-5], rest[-5], rest[-4:]


def _center(d, label, font, box, fill="black"):
    x0, y0, x1, y1 = box
    b = d.textbbox((0, 0), label, font=font)
    d.text((x0 + (x1 - x0 - (b[2] - b[0])) / 2 - b[0], y0 + (y1 - y0 - (b[3] - b[1])) / 2 - b[1]),
           label, font=font, fill=fill)


YELLOW = (255, 204, 0)      # 영업용 번호판 바탕
SKY = (110, 180, 230)       # 전기차 번호판 바탕 (하늘색)
GREEN = (34, 110, 64)       # 2004년 이전 옛 자가용 번호판 바탕 (흰 글자)


def make_plate(text, two_line=False):
    """번호판 그림. 지역명이 있으면 실제 영업용처럼 노란 바탕.
    일반:          흰 바탕 '12가 3456'
    지역명 한 줄:  왼쪽에 지역명을 세로로 쌓고('경' 위 '남' 아래) 오른쪽에 '12바 3456'
    지역명 두 줄:  윗줄 '경남 12', 아랫줄 '가 3456' (영업용)
    two_line=OLD: 2004년 이전 자가용 - 초록 바탕에 흰 글자, 윗줄 '서울 12'(1996년 이전은 '서울 1'), 아랫줄 '가 3456'"""
    region, num, letter, tail = split_plate(text)
    bg = YELLOW if region else "white"
    if two_line == EV:                        # 전기차: 일반 번호판과 같은 배치, 바탕만 하늘색
        bg, two_line = SKY, False
    if two_line:
        ink = "black"
        if two_line == OLD:
            bg, ink = GREEN, "white"
        w, h = 340, 170
        img = Image.new("RGB", (w, h), bg)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([2, 2, w - 3, h - 3], radius=10, outline=ink, width=5)
        _center(d, f"{region} {num}".strip(), find_font(52), (0, 8, w, 66), ink)
        _center(d, f"{letter} {tail}", find_font(84), (0, 66, w, h - 8), ink)
        return img
    w, h = 420, 100
    if not region:
        img = Image.new("RGB", (w, h), bg)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([2, 2, w - 3, h - 3], radius=10, outline="black", width=5)
        _center(d, f"{num}{letter} {tail}", find_font(66), (0, 0, w, h))
        return img
    w = 470
    img = Image.new("RGB", (w, h), bg)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([2, 2, w - 3, h - 3], radius=10, outline="black", width=5)
    small = find_font(36)
    _center(d, region[0], small, (14, 10, 64, 50))                 # 지역명 윗글자
    _center(d, region[1], small, (14, 50, 64, 90))                 # 지역명 아랫글자
    _center(d, f"{num}{letter} {tail}", find_font(66), (64, 0, w - 10, h))
    return img


def make_scene(text, angle, brightness, blur, noise, two_line=False, *, rng):
    """번호판을 '카메라가 찍은 장면'처럼: 회색 바닥 위에 놓고 기울기·조명·흐림·잡음을 준다"""
    scene = Image.new("RGB", (640, 420 if two_line else 360), (rng.randint(95, 125),) * 3)   # 두 줄은 키가 커서
    d = ImageDraw.Draw(scene)
    d.rectangle([60, 60, 580, 150], fill=(60, 70, 110))              # 차체(범퍼) 느낌의 색 면
    plate = make_plate(text, two_line).convert("RGBA").rotate(angle, expand=True, resample=Image.BICUBIC)
    scene.paste(plate, ((640 - plate.width) // 2, 170 + rng.randint(-10, 10)), plate)
    if blur:
        scene = scene.filter(ImageFilter.GaussianBlur(blur))
    px = scene.load()
    for y in range(scene.height):
        for x in range(scene.width):
            n = rng.randint(-noise, noise) if noise else 0
            px[x, y] = tuple(max(0, min(255, int(c * brightness) + n)) for c in px[x, y])
    return scene


def main():
    os.makedirs(OUT, exist_ok=True)
    rng = random.Random(2024)
    rows = []
    for i, (text, *opts) in enumerate(CASES, 1):
        name = f"plate_{i:02d}.png"
        make_scene(text, *opts, rng=rng).save(os.path.join(OUT, name))
        rows.append((name, text, expected_kind(text, *opts[4:5])))
    with open(os.path.join(OUT, "labels.csv"), "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows([("file", "plate", "kind"), *rows])
    print(f"{len(rows)}장 생성 → {OUT}")


if __name__ == "__main__":
    main()
