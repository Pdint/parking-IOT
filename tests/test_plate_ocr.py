import os
import shutil

import pytest

import config
from plate_ocr import PlateText, normalize, read_plate


@pytest.mark.parametrize("text, expected", [
    ("12가3456", "12가3456"), ("123가4567", "123가4567"), (" 12가 3456\n", "12가3456"),
    ("1가3456", None), ("1234가5678", None), ("12A3456", None), ("12가345", None),
    ("12가34567", None), ("", None), (None, None), ("|12가3456|", None),
    ("경남 12바 3456", "경남12바3456"), ("서울34나5678", "서울34나5678"),
    ("제주 78라1234", "제주78라1234"), ("경상12가3456", None), ("경남가3456", None),
    ("서울 1가 2345", "서울1가2345"), ("전남7로8899", "전남7로8899"),     # 1996년 이전 옛 번호판(지역명 + 한 자리)
])
def test_번호판_형식_검사(text, expected):
    assert normalize(text) == expected


def test_지역명_같은_차_판정():
    from plate_ocr import core, same_plate
    assert core("경남12바3456") == "12바3456" and core("12가3456") == "12가3456"
    assert same_plate("경남12바3456", "12바3456")          # OCR이 지역명을 놓친 경우
    assert same_plate("12바3456", "경남12바3456")
    assert not same_plate("경남12바3456", "서울12바3456")  # 지역명이 다르면 다른 차
    assert not same_plate("12가3456", "12가3457")
    assert not same_plate(None, "12가3456")


def test_SIM_문자열은_OCR_없이_형식만_검사():
    assert read_plate(PlateText("34나5678")) == "34나5678"
    assert read_plate(PlateText("???")) is None


needs_ocr = pytest.mark.skipif(
    shutil.which("tesseract") is None, reason="tesseract가 설치되지 않음")


@needs_ocr
def test_생성한_번호판_이미지_정확도():
    pytest.importorskip("cv2"); pytest.importorskip("pytesseract")
    from plate_ocr import check_accuracy
    correct, total, details = check_accuracy(config.PLATES_DIR, verbose=False)
    assert total >= 10
    assert correct / total >= 0.9, [d for d in details if not d[3]]


@needs_ocr
def test_번호판이_없는_사진은_None():
    np = pytest.importorskip("numpy"); pytest.importorskip("cv2"); pytest.importorskip("pytesseract")
    assert read_plate(np.full((360, 640, 3), 120, np.uint8)) is None


@needs_ocr
def test_SIM_카메라가_이미지_파일을_주면_실제_OCR을_거친다():
    pytest.importorskip("cv2"); pytest.importorskip("pytesseract")
    from hardware import SimMainHardware
    hw = SimMainHardware(verbose=False)
    hw.camera_source = "plate_01.png"
    assert hw.capture() == os.path.join(config.PLATES_DIR, "plate_01.png")
    assert read_plate(hw.capture()) == "12가3456"


@needs_ocr
@pytest.mark.parametrize("plate", ["경남12바3456", "서울34사5678", "부산70아1234"])
def test_작은_영업용_번호판도_틀린_번호를_내지_않는다(plate):
    """세로 지역명이 작게 찍혀 못 읽어도 '312바3456'처럼 틀리지 않고, 지역명 없는 번호로라도 맞게 읽는다"""
    np = pytest.importorskip("numpy"); cv2 = pytest.importorskip("cv2"); pytest.importorskip("pytesseract")
    from make_plates import make_plate
    from plate_ocr import same_plate
    for width_px in (140, 210, 280):                     # 카메라 15~20cm에서 폭 25~40mm 정도
        pl = cv2.cvtColor(np.array(make_plate(plate)), cv2.COLOR_RGB2BGR)
        h = int(width_px * pl.shape[0] / pl.shape[1])
        small = cv2.resize(pl, (width_px, h), interpolation=cv2.INTER_AREA)
        scene = np.full((720, 1280, 3), 110, np.uint8)
        y, x = (720 - h) // 2, (1280 - width_px) // 2
        scene[y:y + h, x:x + width_px] = small
        got = read_plate(cv2.GaussianBlur(scene, (3, 3), 0))
        assert got is None or same_plate(plate, got), (width_px, got)


@needs_ocr
@pytest.mark.parametrize("plate", ["서울12가3456", "부산56다7890", "서울1가2345"])
def test_옛_초록_번호판_흰_글자도_읽는다(plate):
    """2004년 이전 자가용: 초록 바탕에 흰 글자 두 줄. 크기를 줄여도 틀린 번호는 내지 않는다"""
    np = pytest.importorskip("numpy"); cv2 = pytest.importorskip("cv2"); pytest.importorskip("pytesseract")
    from make_plates import OLD, make_plate
    pl = cv2.cvtColor(np.array(make_plate(plate, OLD)), cv2.COLOR_RGB2BGR)
    results = []
    for width_px in (260, 350):                          # 카메라 15~20cm에서 폭 40~50mm 정도
        h = int(width_px * pl.shape[0] / pl.shape[1])
        scene = np.full((720, 1280, 3), 110, np.uint8)
        y, x = (720 - h) // 2, (1280 - width_px) // 2
        scene[y:y + h, x:x + width_px] = cv2.resize(pl, (width_px, h), interpolation=cv2.INTER_AREA)
        results.append(read_plate(cv2.GaussianBlur(scene, (3, 3), 0)))
    assert results == [plate, plate]


def test_글자로_짐작한_번호판_종류():
    from plate_ocr import kind_from_text
    assert kind_from_text("12가3456") == "일반"
    assert kind_from_text("34바5678") == "영업용" and kind_from_text("경남12사3456") == "영업용"
    assert kind_from_text("123배4567") == "영업용"
    assert kind_from_text("") == "일반"


def test_SIM_문자열에_종류를_붙일_수_있다():
    from plate_ocr import read_plate_info
    assert read_plate_info(PlateText("12가3456", "전기차"))["kind"] == "전기차"
    assert read_plate_info(PlateText("34바5678"))["kind"] == "영업용"      # 종류가 없으면 글자로
    assert read_plate_info(PlateText("???"))["kind"] is None


@pytest.mark.parametrize("bgr, color", [
    ((255, 255, 255), "white"), ((0, 204, 255), "yellow"), ((230, 180, 110), "blue"),
    ((64, 110, 34), "green"), ((40, 40, 40), None)])
def test_번호판_바탕색(bgr, color):
    np = pytest.importorskip("numpy"); pytest.importorskip("cv2")
    from plate_ocr import plate_color
    img = np.full((100, 300, 3), bgr, np.uint8)
    corners = np.array([[0, 0], [299, 0], [299, 99], [0, 99]], "float32")
    assert plate_color(img, corners) == color


@needs_ocr
def test_생성한_번호판_이미지의_종류_판별():
    pytest.importorskip("cv2"); pytest.importorskip("pytesseract")
    import csv
    from plate_ocr import read_plate_info
    with open(os.path.join(config.PLATES_DIR, "labels.csv"), encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert {r["kind"] for r in rows} == {"일반", "영업용", "전기차"}
    wrong = [(r["file"], r["kind"], info["kind"]) for r in rows
             if (info := read_plate_info(os.path.join(config.PLATES_DIR, r["file"])))["kind"] != r["kind"]]
    assert len(wrong) <= 1, wrong


@pytest.mark.parametrize("plate, kind, expected", [
    ("12바3456", "영업용", "택시"), ("경남12사3456", "영업용", "택시"), ("33아1234", "영업용", "택시"),
    ("75자1234", "영업용", "버스"), ("85바1234", "영업용", "영업용 화물차"),
    ("12바3456", "일반", "승용차"),                     # 아·바·사·자라도 노란 번호판이 아니면 택시로 보지 않는다
    ("12바3456", "전기차", "전기 택시"),
    ("123배4567", "영업용", "택배 화물차"), ("12하3456", "일반", "렌터카"), ("157허2468", "전기차", "전기 렌터카"),
    ("12가3456", "일반", "승용차"), ("157나2468", "전기차", "전기 승용차"), ("72가3456", "일반", "승합차"),
    ("85가1234", "일반", "화물차"), ("850가1234", "일반", "화물차"), ("99가1234", "일반", "특수차"),
    ("998가1234", "일반", "긴급차"), ("서울1가2345", "일반", "차량"),     # 한 자리 옛 번호판은 차종을 모른다
])
def test_번호판으로_차량_추정(plate, kind, expected):
    from plate_ocr import guess_vehicle
    assert guess_vehicle(plate, kind) == expected


def test_SIM_읽기_결과에_추정_차량이_있다():
    from plate_ocr import read_plate_info
    assert read_plate_info(PlateText("12바3456"))["vehicle"] == "택시"
    assert read_plate_info(PlateText("157나2468", "전기차"))["vehicle"] == "전기 승용차"


def test_인식_실패_사진은_정해진_장수만_남긴다(tmp_path):
    np = pytest.importorskip("numpy")
    pytest.importorskip("cv2")
    from plate_ocr import save_failed
    img = np.zeros((10, 20, 3), np.uint8)
    paths = [save_failed(img, f"t{i}", folder=str(tmp_path), keep=3) for i in range(5)]
    assert all(paths) and len(list(tmp_path.glob("*.jpg"))) == 3
    assert save_failed("12가3456", "sim", folder=str(tmp_path)) is None   # SIM 문자열은 저장 안 함


def test_영업용_글자면_색을_흰색으로_잘못_봐도_영업용():
    import plate_ocr as po
    assert po._kind("서울12바3456", "white") == "영업용"
    assert po._kind("12배3456", None) == "영업용"
    assert po._kind("12가3456", "yellow") == "영업용"       # 노란 번호판은 그대로 영업용
    assert po._kind("12가3456", "white") == "일반"
    assert po._kind("157나2468", "blue") == "전기차"


def test_지역명을_숫자로_읽은_영업용은_지역명_칸을_빼고_다시_읽는다(monkeypatch):
    import plate_ocr as po
    monkeypatch.setattr(po, "_drop_region_column", lambda b: b)
    monkeypatch.setattr(po, "_ocr", lambda b, two_line=False: "12바3456")
    assert po._fix_region_misread("812바3456", None) == "12바3456"     # '서울' → '8'
    assert po._fix_region_misread("123가4567", None) == "123가4567"    # 일반 세 자리 번호판은 그대로
    monkeypatch.setattr(po, "_ocr", lambda b, two_line=False: "")
    assert po._fix_region_misread("812바3456", None) == "812바3456"    # 다시 읽어도 안 되면 그대로
