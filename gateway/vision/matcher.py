"""Paylaşımlı görsel doğrulama yardımcıları (opsiyonel OpenCV + numpy, to_thread uyumlu)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class MatchResult:
    found: bool
    confidence: float
    x: int = 0
    y: int = 0


def vision_available() -> bool:
    try:
        import cv2  # noqa: F401
        import numpy  # noqa: F401
        return True
    except ImportError:
        return False


def match_template_bytes(screen_png: bytes, template_path: str | Path, threshold: float = 0.80) -> MatchResult:
    """PNG ekran görüntüsü içinde şablon arar. OpenCV kurulu değilse RuntimeError fırlatır."""
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise RuntimeError("Vision eklentisi kurulu değil: pip install -e '.[vision]'") from exc

    arr = np.frombuffer(screen_png, dtype=np.uint8)
    screen = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    tpl = cv2.imread(str(template_path), cv2.IMREAD_GRAYSCALE)
    if screen is None or tpl is None:
        return MatchResult(found=False, confidence=0.0)

    res = cv2.matchTemplate(screen, tpl, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    h, w = tpl.shape[:2]
    cx, cy = int(max_loc[0] + w // 2), int(max_loc[1] + h // 2)
    return MatchResult(found=float(max_val) >= threshold, confidence=round(float(max_val), 4), x=cx, y=cy)


def is_valid_png(data: bytes) -> bool:
    return len(data) > 24 and data.startswith(b"\x89PNG\r\n\x1a\n")
