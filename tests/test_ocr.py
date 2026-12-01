"""Етап 3: OCR як окремий рушій з контрактом. Підставний — завжди; справжній tesseract — якщо встановлено."""
import shutil
from pathlib import Path

import pytest

from app.config import Settings
from app.ocr import build_ocr
from app.ocr.amounts import find_amounts
from app.ocr.base import OcrError
from app.ocr.mock import MockOcr

IMAGES = Path(__file__).resolve().parent.parent / "eval" / "images"


def test_mock_modes():
    assert "112,50" in MockOcr("ok").read(b"x", "image/png").text
    assert "121,50" in MockOcr("mismatch").read(b"x", "image/png").text
    assert MockOcr("empty").read(b"x", "image/png").text == ""
    with pytest.raises(OcrError) as e:
        MockOcr("error").read(b"x", "image/png")
    assert e.value.kind == "unavailable"


def test_build_ocr_by_config():
    assert build_ocr(Settings(ocr_engine="off")) is None          # off → етап 2 без змін
    assert build_ocr(Settings(ocr_engine="mock", ocr_mock_mode="empty")).mode == "empty"
    with pytest.raises(ValueError):
        build_ocr(Settings(ocr_engine="щось"))


def test_tesseract_garbage_bytes_is_controlled_error():
    pytest.importorskip("pytesseract")
    from app.ocr.tesseract import TesseractOcr
    with pytest.raises(OcrError):                                  # не файл-зображення → OcrError, а не виняток Pillow
        TesseractOcr().read(b"not an image", "image/png")


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract не встановлено")
def test_tesseract_reads_total_from_real_receipt():
    pytest.importorskip("pytesseract")
    from app.ocr.tesseract import TesseractOcr
    res = TesseractOcr("eng", 30).read((IMAGES / "ichiban_idr.jpg").read_bytes(), "image/jpeg")
    amounts = find_amounts(res.text)
    # цифри читаються навіть там, де літери кирилиці/дрібний шрифт — саме тому OCR використовуємо для звірки сум
    assert any(abs(a - 257565) < 1 for a in amounts)
