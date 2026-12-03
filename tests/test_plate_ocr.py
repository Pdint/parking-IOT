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
