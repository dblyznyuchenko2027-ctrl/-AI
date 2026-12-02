from __future__ import annotations

from .mock import MockOcr


def build_ocr(s):
    """Режим — змінна OCR_ENGINE. None означає «OCR вимкнено»: сценарій працює як на етапі 2."""
    if s.ocr_engine == "off":
        return None
    if s.ocr_engine == "mock":
        return MockOcr(s.ocr_mock_mode)
    if s.ocr_engine == "tesseract":
        from .tesseract import TesseractOcr
        return TesseractOcr(s.ocr_langs, s.ocr_timeout_s)
    raise ValueError(f"Невідомий OCR_ENGINE: {s.ocr_engine}")
