"""MT5 son güvenlik limitleri — istemci hatalı gönderse bile köprüde reddedilir."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional


def is_forex_market_closed(now_utc: Optional[datetime] = None) -> bool:
    """Forex/MT5 hafta sonu kapalı saatleri (Cuma 22:00 UTC → Pazar 22:00 UTC)."""
    dt = now_utc or datetime.now(timezone.utc)
    wd = dt.weekday()  # 0=Pzt ... 4=Cum, 5=Cmt, 6=Paz
    if wd == 5:
        return True
    if wd == 4 and dt.hour >= 22:
        return True
    if wd == 6 and dt.hour < 22:
        return True
    return False


def check_order_limits(
    account: Optional[dict[str, Any]],
    *,
    device_serial: str,
    lot: float,
    dry_run: bool,
    allow_live_orders: bool,
    now_utc: Optional[datetime] = None,
) -> Optional[tuple[str, str]]:
    """Emir öncesi köprü son güvenlik kapıları. Sorun varsa (code, message) döner."""
    if not dry_run and not allow_live_orders:
        return ("live_orders_disabled", "Canlı emir kapalı (DG_ALLOW_LIVE_ORDERS=true veya dry_run=true gerekli)")

    if account is None:
        return ("account_not_found", "MT5 hesabı kayıtlı değil")
    if account["device_serial"] != device_serial:
        return ("account_device_mismatch", "Hesap bu cihaza ait değil")
    if not account["enabled"]:
        return ("account_disabled", "Hesap devre dışı")
    if lot <= 0:
        return ("invalid_lot", "Lot pozitif olmalı")
    if lot > float(account["max_lot"]):
        return ("max_lot_exceeded", f"Lot ({lot}) hesap üst sınırını ({account['max_lot']}) aşıyor")

    dt = now_utc or datetime.now(timezone.utc)
    today = dt.strftime("%Y-%m-%d")
    orders_today = int(account["orders_today"]) if account.get("orders_date") == today else 0
    if orders_today >= int(account["daily_max_orders"]):
        return ("daily_max_orders_exceeded", f"Günlük emir limiti ({account['daily_max_orders']}) doldu")

    if not dry_run and is_forex_market_closed(dt):
        return ("market_closed", "Piyasa kapalı (hafta sonu)")

    return None
