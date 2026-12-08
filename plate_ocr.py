"""사진 → 번호판 문자열 (OpenCV 전처리 + Tesseract kor)

cv2 / pytesseract는 실제로 이미지를 읽을 때만 import한다.
(SIM에서 번호판 문자열만 쓰면 설치하지 않아도 된다)
"""
import re

# 지역명이 붙은 번호판(영업용 '경남 12바 3456', 옛 번호판 '서울 12 / 가 3456')도 받는다
REGIONS = ("서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원",
           "충북", "충남", "전북", "전남", "경북", "경남", "제주")
_REGION_ALT = "|".join(REGIONS)
# 지금 번호판 '12가3456'·'123가4567', 지역명 번호판 '경남12가3456',
# 1996년 이전 옛 번호판은 지역명 + 한 자리 숫자 '서울1가2345' (지역명 없이 한 자리는 없음)
PLATE_RE = re.compile(r"^(?:(?:" + _REGION_ALT + r")?\d{2,3}|(?:" + _REGION_ALT + r")\d)[가-힣]\d{4}$")
_REGION_PREFIX = re.compile(r"^(?:" + "|".join(REGIONS) + ")")

# 실제 번호판에 쓰이는 한글만 허용하면 '너'를 '녀'로 읽는 식의 오인식이 줄어든다
PLATE_HANGUL = "가나다라마거너더러머버서어저고노도로모보소오조구누두루무부수우주하허호배바사아자"
REGION_HANGUL = "".join(sorted(set("".join(REGIONS))))

# 번호판 후보로 볼 최소 크기(화면 면적 대비). 미니어처 번호판은 화면에서 작게 찍히므로 낮게 잡는다.
# 1280x720 기준 0.2% ≈ 폭 100px짜리 번호판. 오검출 후보는 OCR + 정규식에서 걸러진다.
MIN_PLATE_AREA = 0.002
REGION_COLUMN = (0.06, 0.18)  # 영업용 한 줄 번호판에서 지역명 칸과 숫자 사이 경계가 있는 범위(잘라낸 이미지 폭 기준)
TWO_LINE_MAX_RATIO = 3.0      # 가로/세로 비가 이보다 작으면 두 줄 번호판으로 읽는다


class PlateText(str):
    """SIM 카메라가 '사진 대신' 돌려주는 번호판 문자열. kind = 번호판 종류(일반/영업용/전기차), 모르면 None"""

    def __new__(cls, text, kind=None):
        obj = super().__new__(cls, text)
        obj.kind = kind
        return obj


# ── 번호판 종류 (바탕색) ──────────────────────────────────
KIND_NORMAL, KIND_BUSINESS, KIND_EV = "일반", "영업용", "전기차"
KINDS = (KIND_NORMAL, KIND_BUSINESS, KIND_EV)
# 바탕색 → 종류. 흰색 = 일반, 노랑 = 영업용(택시·버스·택배), 하늘색 = 전기차, 초록 = 2004년 이전 옛 자가용(일반)
COLOR_KIND = {"white": KIND_NORMAL, "green": KIND_NORMAL, "yellow": KIND_BUSINESS, "blue": KIND_EV}
BUSINESS_LETTERS = "바사아자배"          # 영업용 번호판에만 쓰는 한글 (색을 못 볼 때 보조로 쓴다)


def kind_from_text(plate):
    """글자만 보고 짐작한 종류: 영업용 한글이면 영업용, 아니면 일반 (전기차는 글자로 알 수 없다)"""
    plate = core(plate or "")
    return KIND_BUSINESS if len(plate) >= 5 and plate[-5] in BUSINESS_LETTERS else KIND_NORMAL


# ── 차량 추정 (번호판 글자 + 종류) ──────────────────────────
# 앞 숫자로 차종: 두 자리(2004~) 01~69 승용, 70~79 승합, 80~97 화물, 98~99 특수
#                세 자리(2019~) 100~699 승용, 700~799 승합, 800~979 화물, 980~997 특수, 998~999 긴급
# 한글로 용도: 아·바·사·자 = 운수사업용(택시·버스), 배 = 택배, 하·허·호 = 렌터카
VEHICLE_CLASS_2 = ((1, 69, "승용"), (70, 79, "승합"), (80, 97, "화물"), (98, 99, "특수"))
VEHICLE_CLASS_3 = ((100, 699, "승용"), (700, 799, "승합"), (800, 979, "화물"), (980, 997, "특수"),
                   (998, 999, "긴급"))
TRANSIT_LETTERS = "아바사자"
RENTAL_LETTERS = "하허호"


def vehicle_class(plate):
    """앞 숫자로 본 차종: 승용 / 승합 / 화물 / 특수 / 긴급, 모르면 None (한 자리 옛 번호판 등)"""
    p = core(plate or "")
    if len(p) < 7:
        return None
    num = p[:-5]
    if not num.isdigit():
        return None
    table = {2: VEHICLE_CLASS_2, 3: VEHICLE_CLASS_3}.get(len(num), ())
    return next((name for lo, hi, name in table if lo <= int(num) <= hi), None)


def guess_vehicle(plate, kind=None):
    """번호판으로 차량을 추정한다 (예: '택시', '버스', '택배 화물차', '렌터카', '전기 승용차', '화물차').
    kind = 번호판 종류(바탕색). 아·바·사·자는 노란 영업용 번호판일 때만 택시·버스로 본다."""
    p = core(plate or "")
    if len(p) < 6:
        return None
    letter, cls = p[-5], vehicle_class(plate)
    base = {"승용": "승용차", "승합": "승합차", "화물": "화물차", "특수": "특수차", "긴급": "긴급차"}.get(cls, "차량")
    ev = "전기 " if kind == KIND_EV else ""
    if letter in TRANSIT_LETTERS and kind in (KIND_BUSINESS, KIND_EV):
        transit = {"승용": "택시", "승합": "버스", "화물": "영업용 화물차"}.get(cls, "영업용 차량")
        return ev + transit
    if letter == "배":
        return ev + "택배 화물차"
    if letter in RENTAL_LETTERS:
        return ev + "렌터카"
    return ev + base


def plate_color(img, corners):
    """번호판 바탕색: white / yellow / blue / green / None(모르겠음).
    번호판 영역 픽셀의 HSV 중간값으로 본다(바탕이 글자보다 넓으므로 중간값은 바탕색).
    OpenCV의 색상(H)은 0~180: 노랑 ≈ 25, 초록 ≈ 60, 하늘색 ≈ 100."""
    import cv2
    import numpy as np
    mask = np.zeros(img.shape[:2], np.uint8)
    cv2.fillConvexPoly(mask, corners.astype(np.int32), 255)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hue, sat, val = (float(np.median(hsv[..., i][mask > 0])) for i in range(3))
    if sat < PLATE_COLOR["min_sat"]:
        return "white" if val >= PLATE_COLOR["white_min_val"] else None
    for name in ("yellow", "green", "blue"):
        lo, hi = PLATE_COLOR[name]
        if lo <= hue <= hi:
            return name
    return None


# 바탕색 판별 기준 (실제 카메라·조명에서 python3 plate_ocr.py --color 사진.jpg 로 값을 보고 맞춘다)
PLATE_COLOR = {"min_sat": 60, "white_min_val": 90,
               "yellow": (15, 40), "green": (41, 84), "blue": (85, 130)}


def normalize(text):
    """공백을 없애고 번호판 형식에 맞으면 그 문자열, 아니면 None"""
    if not text:
        return None
    t = re.sub(r"\s+", "", str(text))
    return t if PLATE_RE.match(t) else None


def core(plate):
    """지역명을 뗀 번호판 ('경남12가3456' → '12가3456')"""
    return _REGION_PREFIX.sub("", plate or "")


def same_plate(a, b):
    """같은 차인가. 한쪽에서 OCR이 지역명을 놓친 경우도 같은 차로 본다(지역명이 서로 다르면 다른 차)."""
    if not a or not b:
        return False
    if a == b:
        return True
    return core(a) == core(b) and (core(a) == a or core(b) == b)


def _load(source):
    import cv2
    if isinstance(source, str):
        img = cv2.imread(source)
        if img is None:
            raise FileNotFoundError(f"이미지를 읽을 수 없음: {source}")
        return img
    return source


def _order_corners(pts):
    """네 꼭짓점을 좌상, 우상, 우하, 좌하 순으로"""
    import numpy as np
    pts = pts.reshape(4, 2).astype("float32")
    s, d = pts.sum(axis=1), np.diff(pts, axis=1).ravel()
    return np.array([pts[s.argmin()], pts[d.argmin()], pts[s.argmax()], pts[d.argmax()]], "float32")


def find_plate_regions(img, max_regions=3):
    """흑백 → 블러 → 엣지 → 사각형 윤곽. 번호판 후보(네 꼭짓점)를 가능성 높은 순으로 돌려준다."""
    import cv2
    import numpy as np
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = cv2.Canny(blur, 50, 150)
    # 색 차이로도 가장자리를 찾는다: 테두리 없는 노란·하늘색 번호판은 흰 차와 흑백 밝기가 비슷해서
    # 흑백만 보면 번호판 경계가 안 잡힌다. 채도(S)는 흰 차 ≈ 0, 노랑·하늘색은 높아서 경계가 뚜렷하다
    sat = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2HSV)[..., 1], (5, 5), 0)
    edges |= cv2.Canny(sat, 40, 120)
    edges = cv2.dilate(edges, np.ones((3, 3), np.uint8))           # 끊어진 테두리 잇기
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    min_area = img.shape[0] * img.shape[1] * MIN_PLATE_AREA
    found = []
    for c in sorted(contours, key=cv2.contourArea, reverse=True)[:60]:
        if cv2.contourArea(c) < min_area:
            break
        quad = cv2.approxPolyDP(c, 0.03 * cv2.arcLength(c, True), True)
        if len(quad) != 4 or not cv2.isContourConvex(quad):
            continue
        corners = _order_corners(quad)
        w = np.linalg.norm(corners[1] - corners[0])
        h = np.linalg.norm(corners[3] - corners[0])
        if h < 10 or not 2.0 <= w / h <= 7.0:                       # 번호판은 가로로 긴 사각형
            continue
        mask = np.zeros(gray.shape, np.uint8)
        cv2.fillConvexPoly(mask, corners.astype(np.int32), 255)
        brightness = cv2.mean(gray, mask)[0]                        # 번호판 바탕은 밝다
        if any(np.abs(corners - f[1]).max() < 15 for f in found):   # 같은 사각형의 안/바깥 윤곽
            continue
        found.append((brightness, corners))
    def contains_other(c):                  # 차 뒷면처럼 안에 다른 후보(번호판)를 품은 큰 사각형
        poly = c.astype(np.float32).reshape(-1, 1, 2)
        return any(o is not c and all(cv2.pointPolygonTest(poly, (float(x), float(y)), False) >= 0
                                      for x, y in o) for _, o in found)
    # 안쪽(번호판)을 먼저, 그다음 밝은 순. 흰 차 뒷면을 먼저 읽으면 바탕색이 흰색으로 잡힌다
    found.sort(key=lambda f: (contains_other(f[1]), -f[0]))
    return [c for _, c in found[:max_regions]]


def crop_and_binarize(img, corners=None, height=120, margin_y=0.12):
    """후보 영역을 반듯하게 펴서 잘라 확대하고 이진화(Otsu). corners가 없으면 전체 이미지."""
    import cv2
    import numpy as np
    if corners is not None:
        w = int(max(np.linalg.norm(corners[1] - corners[0]), np.linalg.norm(corners[2] - corners[3])))
        h = int(max(np.linalg.norm(corners[3] - corners[0]), np.linalg.norm(corners[2] - corners[1])))
        dst = np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], "float32")
        img = cv2.warpPerspective(img, cv2.getPerspectiveTransform(corners, dst), (w, h))
        mx, my = int(w * 0.04), int(h * margin_y)                    # 테두리 선이 '1'로 읽히지 않게 잘라냄
        img = img[my:h - my, mx:w - mx]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    scale = height / gray.shape[0]
    gray = cv2.resize(gray, None, fx=scale, fy=scale,
                      interpolation=cv2.INTER_CUBIC if scale > 1 else cv2.INTER_AREA)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if (binary < 128).mean() > 0.5:        # 옛 초록 번호판: 어두운 바탕에 흰 글자 → 뒤집어 검은 글자로
        binary = 255 - binary
    return cv2.copyMakeBorder(binary, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)


def _ocr(binary, two_line=False):
    import pytesseract
    # --psm 7: 한 줄짜리 글자 / --psm 6: 여러 줄 덩어리 (두 줄 번호판)
    psm = 6 if two_line else 7
    whitelist = "0123456789" + PLATE_HANGUL + REGION_HANGUL
    text = pytesseract.image_to_string(
        binary, lang="kor", config=f"--psm {psm} --oem 1 -c tessedit_char_whitelist={whitelist}")
    return "".join(text.split())          # 두 줄이면 윗줄 + 아랫줄을 이어 붙인다


def _ocr_two_lines(binary):
    """두 줄 번호판: 글자가 가장 적은 가로줄에서 위/아래로 나눠 각각 한 줄로 읽는다"""
    import cv2
    import numpy as np
    h = binary.shape[0]
    ink = (binary < 128).sum(axis=1)
    lo, hi = int(h * 0.25), int(h * 0.6)
    cut = lo + int(np.argmin(ink[lo:hi]))
    def pad(part):
        return cv2.copyMakeBorder(part, 20, 20, 0, 0, cv2.BORDER_CONSTANT, value=255)

    return _ocr(pad(binary[:cut])) + _ocr(pad(binary[cut:]))


def _runs(mask, min_gap=1):
    """True 구간 [(시작, 끝)] - 사이 빈칸이 min_gap보다 짧으면 한 구간으로 본다"""
    runs, start, last = [], None, None
    for i, on in enumerate(mask):
        if not on:
            continue
        if start is None:
            start = i
        elif i - last > min_gap:
            runs.append((start, last))
            start = i
        last = i
    if start is not None:
        runs.append((start, last))
    return runs


def _ocr_vertical_region(binary):
    """영업용 한 줄 번호판: 왼쪽에 지역명이 세로로 쌓여 있으면('경' 위 '남' 아래) 따로 읽는다.
    맨 왼쪽 글자 덩어리가 가운데 빈 줄로 위아래 두 덩어리로 나뉠 때만 지역명으로 본다(숫자는 안 나뉜다).
    그런 모양이 없으면 None. 있으면 '경남12바3456', 지역명을 못 읽었으면 지역명을 뺀 '12바3456'
    (통째로 다시 읽으면 세로 글자를 숫자로 읽어 '312바3456'처럼 틀리므로 그렇게 하지 않는다)."""
    import numpy as np
    ink = binary < 128
    h = binary.shape[0]
    cols = _runs(ink.any(axis=0), min_gap=max(6, h // 15))
    if len(cols) < 2:
        return None
    x0, x1 = cols[0]
    profile = ink[:, x0:x1 + 1].sum(axis=1)                   # 줄마다 잉크 양
    ys = np.where(profile > 0)[0]
    y0, y1 = int(ys[0]), int(ys[-1])
    lo, hi = y0 + int(0.3 * (y1 - y0)), y0 + int(0.7 * (y1 - y0))
    if hi <= lo:
        return None
    cut = lo + int(np.argmin(profile[lo:hi + 1]))
    # 가운데에 잉크가 거의 없는 줄이 있어야 '위아래 두 글자'다 (흐려서 붙은 경우도 잡도록 완전히 빌 필요는 없다)
    if profile[cut] > 0.2 * profile.max():
        return None
    rest = binary[:, cols[1][0] - 4:]
    rest_rows = _runs((rest < 128).any(axis=1))
    text_h = rest_rows[-1][1] - rest_rows[0][0] + 1          # 오른쪽 큰 글자의 높이
    # 위·아래 글자를 큰 글자 높이로 키워 옆으로 나란히 붙이면 '경남12바3456' 한 줄이 된다
    line = _side_by_side([binary[y0:cut, x0:x1 + 1], binary[cut:y1 + 1, x0:x1 + 1], rest], text_h)
    text = _ocr(line)
    if text[:2] in REGIONS and normalize(text):
        return text
    return _ocr(rest)


def _side_by_side(parts, text_h):
    import cv2
    import numpy as np
    out = []
    for part in parts:
        ys = np.where((part < 128).any(axis=1))[0]
        part = part[ys[0]:ys[-1] + 1]
        scale = text_h / part.shape[0]
        part = cv2.resize(part, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        _, part = cv2.threshold(part, 127, 255, cv2.THRESH_BINARY)
        out += [part, np.full((part.shape[0], max(6, text_h // 6)), 255, np.uint8)]
    line = np.hstack(out)
    return cv2.copyMakeBorder(line, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)


def _drop_region_column(binary):
    """지역명 칸과 숫자 사이(잉크가 가장 적은 세로줄)에서 잘라 오른쪽만 남긴다"""
    import numpy as np
    w = binary.shape[1]
    lo, hi = int(w * REGION_COLUMN[0]), int(w * REGION_COLUMN[1])
    cut = lo + int(np.argmin((binary[:, lo:hi] < 128).sum(axis=0)))
    return binary[:, cut:]


def _is_yellow(img, corners):
    """번호판 바탕이 노란색인가 (영업용)"""
    return plate_color(img, corners) == "yellow"


def _is_two_line(corners):
    import numpy as np
    w = np.linalg.norm(corners[1] - corners[0])
    h = np.linalg.norm(corners[3] - corners[0])
    return w / h < TWO_LINE_MAX_RATIO


def read_plate(source):
    """source: PlateText(SIM) / 이미지 경로 / BGR numpy 이미지 → 번호판 또는 None"""
    return read_plate_info(source)["plate"]


def read_plate_info(source):
    """번호판과 종류를 함께 읽는다 → {"plate": 번호판 또는 None, "kind": 일반/영업용/전기차 또는 None,
    "color", "vehicle": 추정 차량(택시·버스·렌터카·전기 승용차 등)}
    종류는 번호판 바탕색으로 정하고, 색을 모르겠으면 글자(영업용 한글)로 짐작한다."""
    if isinstance(source, PlateText):
        plate = normalize(source)
        kind = source.kind if source.kind in KINDS else (kind_from_text(plate) if plate else None)
        return {"plate": plate, "kind": kind if plate else None, "color": None,
                "vehicle": guess_vehicle(plate, kind) if plate else None}
    img = _load(source)
    plate, corners = _read_plate_img(img)
    if plate is None:
        return {"plate": None, "kind": None, "color": None, "vehicle": None}
    color = plate_color(img, corners)
    kind = _kind(plate, color)
    return {"plate": plate, "kind": kind, "color": color, "vehicle": guess_vehicle(plate, kind)}


def _whole_image_corners(img):
    """번호판 테두리를 못 찾았을 때: 화면 전체(번호판이 화면을 꽉 채운 경우)를 후보로"""
    import numpy as np
    h, w = img.shape[:2]
    return np.array([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]], "float32")


def _kind(plate, color):
    """번호판 종류: 하늘색이면 전기차. 바·사·아·자·배는 영업용 번호판에만 있으니 색이 흰색으로 잡혀도 영업용.
    나머지는 색으로, 색을 모르면 글자로."""
    if color == "blue":
        return KIND_EV
    if kind_from_text(plate) == KIND_BUSINESS:
        return KIND_BUSINESS
    return COLOR_KIND.get(color) or KIND_NORMAL


def _fix_region_misread(plate, binary):
    """영업용 한 줄 번호판의 작은 지역명('서울')을 숫자로 읽어 '812바3456'처럼 앞에 숫자가 붙은 경우:
    지역명 칸을 잘라내고 다시 읽어 두 자리로 나오면 그걸 쓴다."""
    c = core(plate)
    if kind_from_text(plate) != KIND_BUSINESS or len(c) != 8:     # 세 자리 + 한글 + 네 자리
        return plate
    retry = normalize(_ocr(_drop_region_column(binary)))
    return retry if retry and len(core(retry)) == 7 and core(retry)[-5:] == c[-5:] else plate


def _read_plate_img(img):
    """이미지에서 번호판을 찾아 읽는다 → (번호판, 그 영역의 네 꼭짓점) 또는 (None, None)
    사각형 후보를 먼저 읽고, 하나도 못 읽으면 화면 전체를 한 번 더 읽어 본다."""
    for corners in find_plate_regions(img) + [_whole_image_corners(img)]:
        two = _is_two_line(corners)
        for mode in (two, not two):                       # 짐작한 형태로 먼저, 안 되면 반대로
            if mode:
                binary = crop_and_binarize(img, corners, height=220, margin_y=0.05)
                texts = (f(binary) for f in (_ocr_two_lines, lambda b: _ocr(b, two_line=True)))
            else:
                binary = crop_and_binarize(img, corners)
                # 세로 지역명이 있으면 그 결과만 쓴다: 그냥 읽으면 '경남'을 숫자로 읽어 '312바3456'처럼 틀린다
                vertical = _ocr_vertical_region(binary)
                if vertical is not None:
                    texts = (vertical,)
                elif _is_yellow(img, corners):
                    # 영업용인데 지역명이 너무 작아 못 찾음 → 지역명 칸을 잘라내고 나머지만 읽는다
                    texts = (_ocr(_drop_region_column(binary)),)
                else:
                    texts = (_ocr(binary),)
            for text in texts:
                plate = normalize(text)
                if plate:
                    if not mode:
                        plate = _fix_region_misread(plate, binary)
                    return plate, corners
    return None, None


def save_failed(img, tag, folder=None, keep=30):
    """인식에 실패한 사진을 남긴다 (원인 찾기용). folder 기본값: config.OCR_FAIL_DIR. 오래된 것부터 지워 keep장만."""
    import glob
    import os
    import time
    try:
        import cv2
        import config
        folder = folder or config.OCR_FAIL_DIR
        if folder is None or not hasattr(img, "shape"):
            return None
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, f"{time.strftime('%m%d_%H%M%S')}_{tag}.jpg")
        cv2.imwrite(path, img)
        for old in sorted(glob.glob(os.path.join(folder, "*.jpg")))[:-keep]:
            os.remove(old)
        return path
    except Exception as e:  # noqa: BLE001 - 저장 실패가 입출차를 막으면 안 된다
        print(f"[plate_ocr] 실패 사진 저장 못 함: {e}")
        return None


def debug(path, out_dir=None):
    """python3 plate_ocr.py --debug 사진.jpg → 어디서 실패하는지 단계별로 보여 주고 중간 그림을 저장한다"""
    import os
    import cv2
    import numpy as np
    img = _load(path)
    out_dir = out_dir or os.path.splitext(path)[0] + "_debug"
    os.makedirs(out_dir, exist_ok=True)
    h, w = img.shape[:2]
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    sharp = cv2.Laplacian(gray, cv2.CV_64F).var()
    print(f"사진 {w}x{h}, 밝기 {gray.mean():.0f}/255, 선명도 {sharp:.0f} "
          f"({'흐림 - 렌즈를 돌려 초점을 맞춰' if sharp < 60 else '괜찮음'})")
    edges = cv2.dilate(cv2.Canny(cv2.GaussianBlur(gray, (5, 5), 0), 50, 150), np.ones((3, 3), np.uint8))
    cv2.imwrite(os.path.join(out_dir, "1_edges.png"), edges)
    regions = find_plate_regions(img)
    marked = img.copy()
    for i, c in enumerate(regions):
        cv2.polylines(marked, [c.astype(np.int32)], True, (0, 0, 255), 3)
        cv2.putText(marked, str(i + 1), tuple(int(v) for v in c[0]), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 255), 3)
    cv2.imwrite(os.path.join(out_dir, "2_regions.jpg"), marked)
    if not regions:
        print("번호판 사각형 후보 0개 → 테두리를 못 찾음 (1_edges.png에서 번호판 테두리가 끊겼는지 봐)")
        print("  - 번호판에 검은 테두리가 있는지, 배경과 색이 구분되는지, 화면에서 너무 작지 않은지")
    for i, c in enumerate(regions + [_whole_image_corners(img)]):
        name = f"후보 {i + 1}" if i < len(regions) else "화면 전체"
        cw = np.linalg.norm(c[1] - c[0]); ch = np.linalg.norm(c[3] - c[0])
        for two in (False, True):
            b = crop_and_binarize(img, c, height=220, margin_y=0.05) if two else crop_and_binarize(img, c)
            f = os.path.join(out_dir, f"3_{i + 1}_{'two' if two else 'one'}_binary.png")
            cv2.imwrite(f, b)
            try:
                raw = _ocr(b, two_line=two)
            except Exception as e:  # noqa: BLE001
                raw = f"(tesseract 오류: {e})"
            print(f"{name} {cw:.0f}x{ch:.0f}px {'두 줄' if two else '한 줄'}: 읽은 글자 {raw!r} → {normalize(raw) or '번호판 형식 아님'}")
    print("최종 결과:", read_plate_info(img))
    print(f"중간 그림: {out_dir}/ (2_regions.jpg = 찾은 후보, 3_*_binary.png = 글자 읽기 직전 흑백)")


def check_accuracy(folder, verbose=True):
    """folder/labels.csv (file,plate) 의 이미지를 읽어 (맞은 수, 전체, 상세)를 돌려준다"""
    import csv
    import os
    import time
    with open(os.path.join(folder, "labels.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    details, correct = [], 0
    for row in rows:
        t = time.time()
        got = read_plate(os.path.join(folder, row["file"]))
        ok = got == row["plate"]
        correct += ok
        details.append((row["file"], row["plate"], got, ok))
        if verbose:
            print(f"[{'O' if ok else 'X'}] {row['file']}  정답 {row['plate']}  "
                  f"인식 {got or '실패'}  ({time.time() - t:.2f}초)")
    if verbose:
        print(f"\n정확도 {correct}/{len(rows)} = {correct / max(1, len(rows)):.0%}")
    return correct, len(rows), details


if __name__ == "__main__":
    import os
    import sys
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "tests", "plates")
    if "--debug" in sys.argv:              # python3 plate_ocr.py --debug 사진.jpg → 단계별 원인 찾기
        debug(sys.argv[sys.argv.index("--debug") + 1])
    elif "--color" in sys.argv:              # python3 plate_ocr.py --color 사진.jpg → 번호판 영역 HSV 값 (기준 맞추기용)
        import cv2
        import numpy as np
        img = _load(sys.argv[-1])
        for corners in find_plate_regions(img):
            mask = np.zeros(img.shape[:2], np.uint8)
            cv2.fillConvexPoly(mask, corners.astype(np.int32), 255)
            hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
            h, s_, v = (int(np.median(hsv[..., i][mask > 0])) for i in range(3))
            print(f"후보 영역 H={h} S={s_} V={v} → {plate_color(img, corners)}")
    elif os.path.isdir(target):
        check_accuracy(target)              # python3 plate_ocr.py [폴더]
    else:
        print(read_plate_info(target))      # python3 plate_ocr.py 사진.jpg
