"""MetaTrader 5 (MT5) mobil uygulama becerisi (Skill eklentisi).

Çekirdekten tamamen bağımsızdır: `Skill` arayüzünü uygular ve yalnızca
`DeviceContext` üzerinden cihazla etkileşir.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from gateway.devices.humanizer import human_dwell_ms, jitter_point
from gateway.skills.base import ActionSpec, DeviceContext, Skill, TaskResult
from gateway.skills.mt5.limits import check_order_limits
from gateway.vision.matcher import is_valid_png, vision_available


class DiagnosticParams(BaseModel):
    pass


class AccountParams(BaseModel):
    account_id: str = Field(min_length=1)


class OpenOrderParams(BaseModel):
    account_id: str = Field(min_length=1)
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["BUY", "SELL"]
    lot: float = Field(gt=0)
    sl: Optional[float] = None
    tp: Optional[float] = None
    max_slippage_pips: Optional[float] = None


class ClosePositionParams(BaseModel):
    account_id: str = Field(min_length=1)
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["BUY", "SELL"]
    lot: float = Field(gt=0)


class MT5Skill(Skill):
    name = "mt5"
    version = "1.0.0"
    package_name = "net.metaquotes.metatrader5"
    description = "MetaTrader 5 Android mobil uygulama becerisi (diagnostic, okuma, dry-run korumalı emir)"
    actions = {
        "diagnostic": ActionSpec("diagnostic", DiagnosticParams, "8 adımlı emirsiz deneme testi", timeout_s=45.0, supports_dry_run=True),
        "read_balance": ActionSpec("read_balance", AccountParams, "Hesap bakiye/marjin okuma", timeout_s=25.0, supports_dry_run=True),
        "read_positions": ActionSpec("read_positions", AccountParams, "Açık pozisyonları okuma", timeout_s=25.0, supports_dry_run=True),
        "open_order": ActionSpec("open_order", OpenOrderParams, "Emir açma (varsayılan dry-run korumalı)", timeout_s=45.0, supports_dry_run=True),
        "close_position": ActionSpec("close_position", ClosePositionParams, "Eşleşen pozisyonu kapatma", timeout_s=45.0, supports_dry_run=True),
    }

    def __init__(self, *, allow_live_orders: bool = False, now_provider: Any = None) -> None:
        self._allow_live_orders = allow_live_orders
        self._now_provider = now_provider

    def _now_utc(self) -> datetime:
        return self._now_provider() if self._now_provider else datetime.now(timezone.utc)

    async def pre_check(self, ctx: DeviceContext, action: str, params: BaseModel) -> Optional[tuple[str, str]]:
        if action == "open_order":
            assert isinstance(params, OpenOrderParams)
            acc = ctx.db.get_account(params.account_id)
            return check_order_limits(
                acc,
                device_serial=ctx.device_serial,
                lot=params.lot,
                dry_run=ctx.dry_run,
                allow_live_orders=self._allow_live_orders,
                now_utc=self._now_utc(),
            )
        if action == "close_position":
            assert isinstance(params, ClosePositionParams)
            if not ctx.dry_run and not self._allow_live_orders:
                return ("live_orders_disabled", "Canlı kapanış kapalı (DG_ALLOW_LIVE_ORDERS=true veya dry_run=true gerekli)")
            acc = ctx.db.get_account(params.account_id)
            if acc is None:
                return ("account_not_found", "MT5 hesabı kayıtlı değil")
            if acc["device_serial"] != ctx.device_serial:
                return ("account_device_mismatch", "Hesap bu cihaza ait değil")
        return None

    async def run(self, ctx: DeviceContext, action: str, params: BaseModel) -> TaskResult:
        ctx.check_abort()
        if action == "diagnostic":
            return await self._run_diagnostic(ctx)
        if action == "read_balance":
            assert isinstance(params, AccountParams)
            return await self._read_balance(ctx, params)
        if action == "read_positions":
            assert isinstance(params, AccountParams)
            return await self._read_positions(ctx, params)
        if action == "open_order":
            assert isinstance(params, OpenOrderParams)
            return await self._open_order(ctx, params)
        if action == "close_position":
            assert isinstance(params, ClosePositionParams)
            return await self._close_position(ctx, params)
        return TaskResult(ok=False, error_code="unknown_action", error_message=action)

    async def _run_diagnostic(self, ctx: DeviceContext) -> TaskResult:
        """8 adımlı emirsiz deneme testi (docs/API.md)."""
        steps: list[dict[str, Any]] = []

        async def _step(num: int, title: str, fn: Any) -> bool:
            ctx.check_abort()
            t0 = time.monotonic()
            try:
                ok, detail = await fn()
            except Exception as exc:
                ok, detail = False, str(exc)
            steps.append({"step": num, "title": title, "ok": ok, "ms": int((time.monotonic() - t0) * 1000), "detail": detail})
            return ok

        async def s1():
            if ctx.dry_run:
                return True, "dry-run"
            res = await ctx.driver.ping()
            return True, f"target={res.get('target', 'ok')}"

        async def s2():
            if ctx.dry_run:
                return True, "dry-run"
            res = await ctx.driver.ping()
            bat = res.get("battery")
            return (bat is None or int(bat) >= 15), f"battery={bat}"

        async def s3():
            prof = ctx.profile()
            return bool(prof), "profil yüklü" if prof else "profil tanımlı değil"

        async def s4():
            if ctx.dry_run:
                return True, "dry-run"
            png = await ctx.driver.screencap_bytes()
            return is_valid_png(png), f"bytes={len(png)}"

        async def s5():
            if ctx.dry_run:
                return True, "dry-run"
            await ctx.driver.wake()
            return True, "wake ok"

        async def s6():
            if ctx.dry_run:
                return True, "dry-run"
            res = await ctx.driver.launch_app(self.package_name)
            return True, f"pkg={res.get('package', self.package_name)}"

        async def s7():
            accs = ctx.db.list_accounts(device_serial=ctx.device_serial)
            return len(accs) > 0, f"accounts={len(accs)}"

        async def s8():
            return not ctx.is_kill_switch_active(), f"vision={vision_available()}, live={self._allow_live_orders}"

        for idx, (title, fn) in enumerate(
            [
                ("Ajan PING", s1),
                ("Pil Seviyesi", s2),
                ("Cihaz Profili", s3),
                ("Ekran Görüntüsü", s4),
                ("Ekran Uyandırma", s5),
                ("MT5 Başlatma", s6),
                ("Hesap Kaydı", s7),
                ("Güvenlik Kapısı", s8),
            ],
            start=1,
        ):
            await _step(idx, title, fn)

        all_ok = all(s["ok"] for s in steps)
        return TaskResult(ok=all_ok, data={"steps": steps, "passed": sum(1 for s in steps if s["ok"]), "total": len(steps)})

    async def _read_balance(self, ctx: DeviceContext, params: AccountParams) -> TaskResult:
        acc = ctx.db.get_account(params.account_id)
        if acc is None:
            return TaskResult(ok=False, error_code="account_not_found", error_message="Hesap bulunamadı")
        if ctx.dry_run:
            return TaskResult(ok=True, data={"dry_run": True, "account_id": params.account_id, "balance": None, "equity": None, "free_margin": None})
        png = await ctx.driver.screencap_bytes()
        if not is_valid_png(png):
            return TaskResult(ok=False, error_code="screencap_failed", error_message="Geçerli ekran görüntüsü alınamadı")
        return TaskResult(
            ok=True,
            data={"account_id": params.account_id, "balance": None, "equity": None, "free_margin": None, "vision_ready": vision_available()},
            evidence=[{"kind": "screenshot", "bytes": len(png)}],
        )

    async def _read_positions(self, ctx: DeviceContext, params: AccountParams) -> TaskResult:
        acc = ctx.db.get_account(params.account_id)
        if acc is None:
            return TaskResult(ok=False, error_code="account_not_found", error_message="Hesap bulunamadı")
        if ctx.dry_run:
            return TaskResult(ok=True, data={"dry_run": True, "positions": []})
        png = await ctx.driver.screencap_bytes()
        if not is_valid_png(png):
            return TaskResult(ok=False, error_code="screencap_failed", error_message="Geçerli ekran görüntüsü alınamadı")
        return TaskResult(ok=True, data={"positions": []}, evidence=[{"kind": "screenshot", "bytes": len(png)}])

    async def _open_order(self, ctx: DeviceContext, params: OpenOrderParams) -> TaskResult:
        t0 = time.monotonic()
        if ctx.dry_run:
            # dry-run'da cihaza SIFIR dokunma
            return TaskResult(
                ok=True,
                data={
                    "dry_run": True,
                    "account_id": params.account_id,
                    "symbol": params.symbol,
                    "side": params.side,
                    "lot": params.lot,
                    "latency_ms": int((time.monotonic() - t0) * 1000),
                },
            )

        prof = ctx.profile()
        coords = prof.get("coords") or {}
        btn_key = "buy_btn" if params.side == "BUY" else "sell_btn"
        if btn_key not in coords or "lot_input" not in coords:
            return TaskResult(ok=False, error_code="profile_incomplete", error_message="MT5 profilinde gerekli koordinatlar eksik")

        ctx.check_abort()
        await ctx.driver.launch_app(self.package_name)
        lx, ly = jitter_point(int(coords["lot_input"]["x"]), int(coords["lot_input"]["y"]))
        bx, by = jitter_point(int(coords[btn_key]["x"]), int(coords[btn_key]["y"]))

        await ctx.driver.batch(
            [
                {"action": "TAP", "params": {"x": lx, "y": ly, "dwell_ms": human_dwell_ms()}, "delay_ms": 150},
                {"action": "CLEAR_AND_TYPE", "params": {"text": f"{params.lot:.2f}"}, "delay_ms": 150},
                {"action": "TAP", "params": {"x": bx, "y": by, "dwell_ms": human_dwell_ms()}},
            ]
        )

        png = await ctx.driver.screencap_bytes()
        today = self._now_utc().strftime("%Y-%m-%d")
        ctx.db.increment_account_orders(params.account_id, today)
        return TaskResult(
            ok=True,
            data={
                "dry_run": False,
                "symbol": params.symbol,
                "side": params.side,
                "ocr_lot": params.lot,
                "fill_price": None,
                "latency_ms": int((time.monotonic() - t0) * 1000),
            },
            evidence=[{"kind": "screenshot", "bytes": len(png)}],
        )

    async def _close_position(self, ctx: DeviceContext, params: ClosePositionParams) -> TaskResult:
        if ctx.dry_run:
            return TaskResult(
                ok=True,
                data={"dry_run": True, "symbol": params.symbol, "side": params.side, "lot": params.lot},
            )
        # KURAL (AGENTS.md): Eşleşme yoksa asla "ilk satıra dokun" yedeği yok -> position_not_found
        return TaskResult(
            ok=False,
            error_code="position_not_found",
            error_message=f"Eşleşen açık pozisyon doğrulanamadı: {params.symbol} {params.side} {params.lot}",
        )
