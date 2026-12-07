"""번호판 인쇄용 A4 PDF 만들기.  실행: python3 tests/make_print_sheet.py [출력.pdf]

크기별로 각 번호판을 2장씩(앞·뒤) 찍는다. 인쇄할 때 '실제 크기(100%)'로 출력할 것.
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
    main(sys.argv[1] if len(sys.argv) > 1 else "plates_print.pdf")
