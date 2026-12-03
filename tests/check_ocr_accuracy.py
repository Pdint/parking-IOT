"""번호판 인식 정확도 확인.  실행: python3 tests/check_ocr_accuracy.py [폴더]

폴더(기본 tests/plates)에는 이미지와 labels.csv(file,plate)가 있어야 한다.
파이 카메라로 찍은 실제 사진을 별도 폴더에 모아 같은 방식으로 확인할 수 있다.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from plate_ocr import check_accuracy  # noqa: E402

if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    correct, total, _ = check_accuracy(sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "plates"))
    raise SystemExit(0 if correct == total else 1)
