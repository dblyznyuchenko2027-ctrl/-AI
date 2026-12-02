"""Справжній OCR через tesseract. pytesseract і Pillow імпортуються лише тут і лише при виклику:
без них застосунок працює (OCR_ENGINE=off|mock). Сам tesseract — окрема програма в системі."""
from __future__ import annotations

import io
import time

from .base import OcrError, OcrResult

MAX_PIXELS = 25_000_000  # захист від «бомби» розпакування: 5 МБ PNG може бути величезним за пікселями


class TesseractOcr:
    name = "tesseract"

    def __init__(self, langs: str = "eng", timeout_s: float = 20.0):
        self.langs, self.timeout_s = langs, timeout_s

    def read(self, image: bytes, mime: str) -> OcrResult:
        try:
            import pytesseract
            from PIL import Image, ImageOps
        except ImportError as e:
            raise OcrError("unavailable", "потрібні pytesseract і Pillow") from e
        t0 = time.monotonic()
        try:
            img = Image.open(io.BytesIO(image))
            if img.width * img.height > MAX_PIXELS:
                raise OcrError("bad_image", f"{img.width}x{img.height}")
            img = ImageOps.autocontrast(ImageOps.exif_transpose(img).convert("L"))
            if img.width < 1000:  # дрібний друк на чеках: збільшення підвищує точність
                k = min(3, 1000 / img.width)
                img = img.resize((int(img.width * k), int(img.height * k)))
            text = pytesseract.image_to_string(img, lang=self.langs, config="--psm 6", timeout=self.timeout_s)
        except OcrError:
            raise
        except pytesseract.TesseractNotFoundError as e:
            raise OcrError("unavailable", "tesseract не встановлено") from e
        except RuntimeError as e:  # pytesseract кидає RuntimeError при таймауті
            raise OcrError("timeout", str(e)[:100]) from e
        except Exception as e:  # битий файл, немає мовних даних тощо
            raise OcrError("internal", type(e).__name__) from e
        return OcrResult(text=text, engine=self.name, latency_s=time.monotonic() - t0)
