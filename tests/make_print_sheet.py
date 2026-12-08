"""번호판 인쇄용 A4 PDF 만들기.  실행: python3 tests/make_print_sheet.py [출력.pdf]

첫 장은 '시연 세트': 차 한 대에 번호판 하나씩, 어떤 차로 추정되는지 적어서 앞·뒤 2장씩 찍는다.
그다음 장부터는 OCR 확인용으로 크기별로 각 번호판을 2장씩(앞·뒤) 찍는다. 인쇄할 때 '실제 크기(100%)'로 출력할 것.
지역명 번호판(영업용, 노란 바탕)과 옛 초록 번호판은 글자가 작아서 폭 40mm 이상 권장.
전기차 번호판은 하늘색 바탕이라 컬러로 인쇄해야 바탕색으로 '전기차'를 구분한다.
한 장에 다 안 들어가면 다음 페이지로 넘긴다.
"""
import os
import sys

from PIL import Image, ImageDraw

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from make_plates import EV, OLD, find_font, make_plate  # noqa: E402

DPI = 300
MM = DPI / 25.4
# (제목, 번호판 목록, 두 줄인가, 폭 mm 목록)
SECTIONS = [
    ("일반", ["12가3456", "34나5678", "56다7890", "78라1234", "123가4567"], False, [25, 30, 40]),  # 123가4567 = P4 예약 대형차
    ("지역명 한 줄", ["경남12바3456", "서울34사5678"], False, [40, 50]),
    ("지역명 두 줄", ["경남12가3456", "서울34나5678"], True, [40, 50]),
    ("옛 초록 번호판", ["서울12가3456", "부산56다7890", "서울1가2345"], OLD, [40, 50]),
    ("전기차 (하늘색)", ["157나2468", "34더5678"], EV, [30, 40]),
]


# 시연 세트: (차량 추정 설명, 번호판, 형태). 장난감 차 한 대에 하나씩 앞·뒤로 붙인다
DEMO = [
    ("일반 승용차 ①", "12가3456", False),
    ("일반 승용차 ②", "34나5678", False),
    ("일반 승용차 ③", "56다7890", False),
    ("P4 예약 대형차 - 관리 화면에서 예약 등록", "123가4567", False),
    ("택시 - 노란 영업용 + '바' + 12(승용)", "서울12바3456", False),
    ("버스 - 노란 영업용 + '자' + 75(승합)", "경기75자1234", False),
    ("택배 화물차 - '배'", "경기85배1234", False),
    ("렌터카 - '하'", "12하3456", False),
    ("전기 승용차 - 하늘색 바탕 (컬러 인쇄)", "157나2468", EV),
]


def demo_page(size, label, x0, gap):
    """시연 세트 한 장: 설명 줄 + 같은 번호판 2장(앞·뒤)"""
    page = Image.new("RGB", size, "white")
    d = ImageDraw.Draw(page)
    d.text((x0, x0), "시연용 번호판 - '실제 크기(100%)', 컬러로 인쇄. 차 한 대에 앞·뒤 1장씩", font=label, fill="black")
    y = x0 + round(10 * MM)
    for caption, plate, two_line in DEMO:
        sample = make_plate(plate, two_line)
        w = round((45 if sample.width > 440 else 40) * MM)       # 지역명 번호판은 가로로 길어서 조금 크게
        h = round(w * sample.height / sample.width)
        d.text((x0, y), f"{caption}   [{plate}]", font=label, fill="black")
        y += round(5.5 * MM)
        img = sample.resize((w, h), Image.LANCZOS)
        for i in range(2):
            page.paste(img, (x0 + i * (w + gap), y))
        y += h + round(6 * MM)
    return page


def main(out):
    size = (round(210 * MM), round(297 * MM))
    label = find_font(round(3.2 * MM))
    x0, gap = round(12 * MM), round(4 * MM)
    pages = []

    def new_page():
        page = Image.new("RGB", size, "white")
        pages.append(page)
        ImageDraw.Draw(page).text((x0, x0), "번호판 인쇄용 - 반드시 '실제 크기(100%)'로 인쇄. 각 2장(앞/뒤)",
                                  font=label, fill="black")
        return page, x0 + round(9 * MM)

    pages.append(demo_page(size, label, x0, gap))
    page, y = new_page()
    for title, plates, two_line, widths in SECTIONS:
        for w_mm in widths:
            w = round(w_mm * MM)
            sample = make_plate(plates[0], two_line)
            h = round(w * sample.height / sample.width)
            per_row = max(1, (size[0] - 2 * x0 + gap) // (w + gap))
            rows = -(-len(plates) * 2 // per_row)
            if y + round(6 * MM) + rows * (h + gap) > size[1] - x0:      # 이 묶음이 안 들어가면 다음 장
                page, y = new_page()
            ImageDraw.Draw(page).text((x0, y), f"{title} · 폭 {w_mm}mm", font=label, fill="black")
            y += round(6 * MM)
            x = x0
            for plate in plates:
                img = make_plate(plate, two_line).resize((w, h), Image.LANCZOS)
                for _ in range(2):
                    if x + w > size[0] - x0:
                        x, y = x0, y + h + gap
                    page.paste(img, (x, y))
                    x += w + gap
            y += h + round(8 * MM)
    pages[0].save(out, resolution=DPI, save_all=True, append_images=pages[1:])
    print(f"저장: {out}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "번호판_인쇄용.pdf"))
