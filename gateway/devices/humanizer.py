"""Paylaşımlı doğal dokunma/zamanlama yardımcıları — tüm uygulama becerileri kullanabilir."""

from __future__ import annotations

import random


def jitter_point(x: int, y: int, radius_px: int = 4, *, rng: random.Random | None = None) -> tuple[int, int]:
    r = rng or random
    return x + r.randint(-radius_px, radius_px), y + r.randint(-radius_px, radius_px)


def human_dwell_ms(base_ms: int = 95, spread_ms: int = 25, *, rng: random.Random | None = None) -> int:
    r = rng or random
    return max(45, base_ms + r.randint(-spread_ms, spread_ms))


def human_delay_ms(min_ms: int = 120, max_ms: int = 280, *, rng: random.Random | None = None) -> int:
    r = rng or random
    return r.randint(min_ms, max_ms)
