# Yol haritası — fazlar ve görevler

Her faz: kendi dalı → testler yeşil → `docs/` güncel → etiket (`v0.N.0`). Canlı emir (Faz 5) ayrı onay.

## Faz 0 — İskelet ✅
- [x] `pyproject.toml`, `gateway/main.py` (`/healthz`), `gateway/config.py` (env)
- [x] `gateway/hub/protocol.py` (v1 mesaj şemaları, pydantic)
- [x] `gateway/hub/agent_hub.py` (RPC, canlılık, yeniden bağlanma, deadline) + `tests/test_agent_hub.py`, `tests/test_protocol.py`, `tests/test_health.py`
- [x] Git repo + ilk commit: `git init && git add . && git commit -m "chore: starter"`
- [x] `Dockerfile` hazır (Coolify deploy aşamasında kullanılır)

## Faz 1 — Bağlantı katmanı ✅
- [x] `gateway/storage/db.py`: SQLite WAL, `CREATE TABLE IF NOT EXISTS` + `PRAGMA table_info` göç deseni; tablolar `devices`, `audit_events`
- [x] `gateway/security/device_tokens.py`: `new_token() -> (plain, sha256)`, `verify(plain, hash)` (`compare_digest`)
- [x] `gateway/hub/ws_endpoint.py`: `WS /agent/v1/connect` → `hello` doğrulama (10 sn), `welcome`, ping döngüsü, `AgentHub.attach/detach`, DB durum güncelleme
- [x] `gateway/hub/liveness.py`: tek arka plan görevi — 20 sn ping, 45 sn sessiz → `hub.drop(serial,"device_lost")`
- [x] `agent/phone_agent.py` proto v1 (bkz. `LOT_PORTING.md`)
- [x] `agent/install.sh` şablonu + `GET /admin/agent/install.sh`
- [x] Testler: yanlış token → 4401; 10 sn sessiz → kapanış; ikinci bağlantı → eski 4409; ping cevapsız → offline; `TestClient.websocket_connect` ile uçtan uca
- Kabul: gerçek telefon bağlanır; Wi-Fi/veri kapatılınca ≤45 sn `offline`; tekrar açılınca otomatik geri gelir.

## Faz 2 — Cihaz katmanı + panel ✅
- [x] Düşük düzey komutlar `gateway/devices/driver.py` (async + thread-güvenli senkron sarmalayıcı)
- [x] Ekran görüntüsü ucu, çoklu uygulama profil CRUD (`(device_serial, skill_name)`), kalibrasyon
- [x] Denetim kaydı: her komut `audit_events(actor, device, action, params_redacted, ok, ms)`
- [x] Yönetici girişi (`security/admin_auth.py`, scrypt + HMAC çerez)
- [x] `web/` React+Vite panel: Cihazlar, Ekran (canlı görüntü + dokun), Profil, Denetim
- Kabul: panelden dokunma/ekran çalışır; her komut denetimde görünür.

## Faz 3 — İstemci API + SDK ✅
- [x] `clients` tablosu, API anahtarı (sha256), kapsamlar, izinli cihazlar
- [x] `leases` (TTL, yenileme, süre dolunca olay)
- [x] `tasks` kuyruğu: cihaz başına seri yürütücü, `expires_at`, `UNIQUE(client_id, idempotency_key)`, kalıcılık (yeniden başlatmada `running` → `failed: restart`)
- [x] Webhook gönderici (HMAC, 3 deneme) + `WSS /v1/events`
- [x] `sdk/python/device_gateway_client.py` (httpx; `devices()`, `lease()`, `create_task()`, `wait_task()`, `verify_webhook()`)
- [x] Yerleşik test becerisi `skills/echo` (cihazsız uçtan uca test için) + `SkillRegistry` (`/v1/skills`)
- Kabul: SDK ile `lease → task(echo/screencap) → sonuç`; aynı idempotency key tek görev; kirasız 409; başka projenin kirası 409.

## Faz 4 — MT5 becerisi (emir YOK) ✅
- [x] `skills/base.py` (`Skill`, `DeviceContext`, `TaskResult`) + `skills/registry.py`
- [x] Paylaşımlı `gateway/vision/matcher.py`, `gateway/devices/humanizer.py` ve `skills/mt5/`: `diagnostic` (8 adım), `read_balance`, `read_positions`
- [x] `accounts` tablosu + limitler; kill-switch; piyasa takvimi (hafta sonu reddi)
- Kabul: demo hesapta diagnostic 8/8; limit aşımı köprüde `rejected`.

## Faz 5 — MT5 emir (varsayılan dry-run, `DG_ALLOW_LIVE_ORDERS` korumalı) ✅
- [x] `open_order` / `close_position` (varsayılan canlı emir kapalı `live_orders_disabled`; eşleşmeyen kapanışta `position_not_found`, asla ilk satıra dokunma yok)
- [x] Yeni mobil uygulama ekleme rehberi (`docs/SKILLS.md`) + çoklu uygulama modülerlik testi
- Kabul: dry-run'da sıfır dokunma; canlı test demo hesapta ayrıca doğrulanır.

## Faz 6 — İstemci entegrasyonları
- [ ] Mumcu-v2 adaptörü (SDK; `PaperAutopilotEngine._open_paper_trade` / `_try_close_trade_at_price` sonrası opsiyonel kanca, varsayılan kapalı)
- [ ] (Opsiyonel) Lot'un SDK'ya geçişi

## Deploy (Faz 1 sonu)
Coolify Dockerfile uygulaması, port 8600 iç, kalıcı volume `/data`, alan adı `cihaz.atolyehanem.com` (DNS sizde), Traefik label ile.
Sunucu sınırı: boşta < 80 MB RAM, < %1 CPU; Redis/Celery yok.
