# device-gateway — Mimari (rev 1, 17.12.2026)

Durum: ÖNERİ / PLAN. Kod yazılmadı. Bulgular lot kodundan (`reference/lot/`, kaynak dal `asb-only`) ve Mumcu-v2'den (`5204425`) salt-okunur doğrulandı.

## 1. Talep (anlaşılan)
- Lot'taki cihaz yönetimi mumcu'ya kopyalanmayacak.
- Ayrı bir proje/araç: kendi reposu, kendi konteyneri, kendi alan adı. Telefonlar buna bağlanır; mumcu, lot ve ileride başka projeler buna **istemci** olarak API üzerinden bağlanır ("uç nokta aracı").
- Temel: lot'un mimarisi (Termux ajanı → ters WebSocket → sunucu hub → RPC komutları). Eksikler düzeltilir.

## 2. Lot mimarisinin değerlendirmesi (temel alınacak ve düzeltilecek)
Korunacak (çalışan, kanıtlanmış): Termux + ADB loopback ajanı, giden WSS bağlantısı (NAT/4.5G arkasında çalışır), `req_id` ile istek/yanıt eşleme,
komut seti (PING, WAKE, LAUNCH_MT5, TAP, SWIPE, LONG_PRESS, TYPE, CLEAR_AND_TYPE, DISMISS_KEYBOARD, KEYEVENT, KEY_BACK, KEY_HOME, SCREENCAP),
tek-satır kurulum (`install.sh`), cihaz profili (JSON koordinatlar) + şablon eşleme + OCR doğrulama, 8 adımlı deneme testi, kill-switch, dry-run, cihaz başına kilit.

Doğrulanmış eksikler (kod referanslı):
| # | Eksik | Kanıt | Sonuç |
|---|---|---|---|
| E1 | Tek ortak token, URL'de, `!=` ile karşılaştırma | `main.py:111`, `phone_agent.py:197` | Token loglara düşer; bir telefon iptal edilemez |
| E2 | Canlılık tespiti yok: ajan `ping_interval=None`, sunucuda `last_seen` okuyan kimse yok | `phone_agent.py:204`, `git grep last_seen` | Kopuk bağlantı "çevrimiçi" görünür; komut 20 sn bekleyip düşer |
| E3 | Aynı cihaz tekrar bağlanınca eski WS kapanmıyor, bekleyen istekler yetim | `agent_hub.register` | Yanıt yanlış/eski bağlantıya gidebilir |
| E4 | Komutların son geçerlilik süresi yok | `execute_order_async` | Kopma sonrası eski emir geç yürütülebilir (fiyat kaymış) |
| E5 | Cihaz sahipliği yok: her istemci her cihaza komut verebilir | tasarım | İki proje aynı telefona emir → **çift emir** |
| E6 | Bağlanınca sahte MT5 hesabı (`ACG-46K`, 46.250) oluşturuluyor | `main.py:133-146` | Yanlış veri |
| E7 | Cihaz eşleme `name in (device_id, model)` | `main.py:121` | Yanlış cihaza eşleşme |
| E8 | Cihaz yönetimi, uygulamanın emir/hesap tablolarına gömülü (26 referans) | `device_manager.py` 1363 satır | Başka projede kullanılamaz — bu talebin kök nedeni |
| E9 | Protokol sürümü / ajan sürümü / güncelleme yok | `phone_agent.py` | Ajan değişince eski telefonlar sessizce bozulur |
| E10 | Komut denetim kaydı (kim, ne zaman, hangi komut, sonuç) yok; yalnız serbest log | `db.add_log` | Sorun sonrası inceleme zor |

## 3. Önerilen mimari: üç katman, net sınırlar

```
 ┌──────────── İSTEMCİ PROJELER (mumcu, lot, gelecekteki) ────────────┐
 │  SDK (python, ~150 satır)  ──HTTPS REST──►  ◄──Webhook/WS olayları── │
 └───────────────────────────────┬────────────────────────────────────┘
                                 │  API anahtarı (proje başına, kapsamlı)
 ┌───────────────────── CİHAZ KÖPRÜSÜ (yeni servis) ──────────────────┐
 │ 1) Bağlantı katmanı   AgentHub: WSS /agent/v1/connect, heartbeat,   │
 │                       canlılık, yeniden bağlanma, cihaz token'ı     │
 │ 2) Cihaz katmanı      kayıt, durum, kilit/kiralama, ekran, profil,  │
 │                       komut kuyruğu (TTL), denetim kaydı            │
 │ 3) Beceri (skill)     "mt5" eklentisi: open_order, close_position,  │
 │    eklentileri        read_positions, read_balance, diagnostic      │
 │                       (profil+şablon+OCR). Yeni uygulama = yeni     │
 │                       eklenti; çekirdek değişmez                    │
 │ Yönetim paneli (UI)   cihazlar, ekran, kalibrasyon, kiralar, log    │
 └───────────────────────────────┬────────────────────────────────────┘
                                 │  giden WSS (NAT/4.5G uyumlu)
                       Android telefon: Termux + ajan + ADB loopback
```

Temel ilke: **Köprü strateji, sinyal, paper, risk hesabı bilmez.** Yalnız "bu cihazda bu işi yap, sonucu doğrula ve raporla".
Emir kararı, lot büyüklüğü, paper↔canlı eşleme istemci projede kalır. Köprü yalnız cihaz/hesap düzeyinde **son güvenlik limitlerini** uygular.

### 3.1 API sözleşmesi (istemci tarafı, `/v1`)
| Uç | Açıklama |
|---|---|
| `GET /v1/devices` | Kapsamdaki cihazlar: durum, pil, son görülme, kiracı, beceriler |
| `POST /v1/devices/{id}/lease` | Cihazı bu proje için kirala (TTL, yenilenebilir). Kirasız komut → 409 |
| `DELETE /v1/devices/{id}/lease` | Kirayı bırak |
| `POST /v1/devices/{id}/commands` | Düşük düzey komut (`tap`, `type`, `screencap`…) — yalnız `devices:control` kapsamı |
| `POST /v1/devices/{id}/tasks` | Yüksek düzey beceri görevi: `{"skill":"mt5","action":"open_order","params":{…},"idempotency_key":"…","expires_at":"…"}` → `202 {task_id}` |
| `GET /v1/tasks/{task_id}` | Durum: `queued → running → succeeded / failed / expired / rejected` + doğrulama kanıtı (OCR lot, fiyat, ekran görüntüsü kimliği) |
| `POST /v1/tasks/{task_id}/cancel` | Başlamamış görevi iptal |
| `GET /v1/devices/{id}/screenshot` | Anlık görüntü (yalnız `devices:view`) |
| `POST /v1/kill-switch` | Proje kapsamlı veya global acil durdurma |
| Olaylar | Webhook (HMAC imzalı, yeniden deneme) veya `WSS /v1/events`: `device.online/offline`, `task.updated`, `position.closed_by_broker` |

Neden asenkron görev (202 + durum): MT5 emri 10–40 sn sürer; HTTP isteğini bekletmek zaman aşımı ve çift gönderim doğurur.
`idempotency_key` aynı görevin iki kez yürütülmesini engeller (E4/E5).

### 3.2 Ajan protokolü v1 (telefon ↔ köprü)
- Bağlantı: `wss://<köprü>/agent/v1/connect` — token **ilk mesajda** `{"type":"hello","proto":1,"agent_version":"…","device_serial":"…","token":"…"}` (E1).
- Sunucu `ping` 20 sn, ajan `pong`; 45 sn sessizlik → `offline` + bekleyen görevler `failed: device_lost` (E2).
- Aynı cihazdan yeni bağlantı → eski bağlantı kapatılır, bekleyen istekler hata ile sonlanır (E3).
- Mesajlar: `cmd {id, action, params, deadline_ms}` → `result {id, ok, data|error, duration_ms}`; ajan `deadline` geçmiş komutu yürütmez (E4).
- `proto` uyumsuzsa köprü `upgrade_required` + yeni ajan indirme adresi döner (E9).
- Komut seti lot ile aynı (geriye uyum); ajan kodu lot'tan alınır, yalnız bağlantı/kimlik kısmı değişir.

### 3.3 Güvenlik modeli
- Cihaz token'ı: cihaz başına, DB'de sha256, `compare_digest`, panelden döndürülebilir/iptal edilebilir (E1).
- İstemci API anahtarı: proje başına, kapsamlar `devices:view`, `devices:control`, `tasks:mt5`, cihaz listesi ile sınırlı (E5).
- Kira (lease): bir cihaza aynı anda tek proje görev gönderebilir (E5 — çift emir engeli).
- Son limitler köprüde: hesap başına `max_lot`, günlük emir sayısı, piyasa kapalı/hafta sonu reddi, kill-switch. İstemci hatalı gönderse bile aşılmaz.
- Denetim kaydı: her komut/görev için kim (anahtar), ne, ne zaman, sonuç, kanıt (E10).
- Panel girişi: tek yönetici, oturum çerezi (lot `auth.py` deseni: scrypt + HMAC çerez).

### 3.4 Veri modeli (SQLite WAL, tek servis)
`devices` (serial UNIQUE, name, model, status, battery, last_seen, agent_version, token_hash, profile_id) ·
`device_profiles` (JSON koordinatlar + şablonlar) · `clients` (proje, api_key_hash, scopes, allowed_devices) ·
`leases` (device_id, client_id, expires_at) · `accounts` (device_id, login, server, max_lot, daily_max_orders — **otomatik/sahte hesap yok**, E6) ·
`tasks` (id, client_id, device_id, skill, action, params, idempotency_key UNIQUE(client,key), status, expires_at, result, evidence) ·
`audit_events`. Eşleme yalnız `serial` ile (E7).

### 3.5 Repo yapısı (öneri: `oguzgokyar/device-gateway`)
```
device-gateway/
  gateway/            FastAPI servis
    hub/              agent_hub.py, protocol.py (v1 mesaj şemaları), liveness.py
    devices/          registry.py, leases.py, tasks.py (kuyruk, TTL, idempotency), audit.py
    skills/           base.py (Skill arayüzü), mt5/ (executor, ocr_verifier, state_machine, profiles/, templates/)
    api/              v1 istemci uçları, admin uçları, webhooks.py
    security/         api_keys.py, device_tokens.py, admin_auth.py
    storage/          db.py (göç deseni), models.py
  agent/              phone_agent.py (proto v1), install.sh
  sdk/python/         device_gateway_client.py (tek dosya, httpx; mumcu/lot buna bağımlı olur)
  web/                yönetim paneli (React+Vite; lot Devices.tsx'ten uyarlanır)
  tests/              hub, protocol, leases, tasks, skills/mt5 (lot testleri uyarlanır)
  Dockerfile          python:3.12-slim + opencv-python-headless
```
Beceri arayüzü (çekirdek ↔ eklenti sınırı):
`class Skill: name; actions: dict[str, Schema]; async def run(ctx: DeviceContext, action, params) -> TaskResult`
`DeviceContext` = kiralı cihaz için `tap/type/screencap/...` + profil + iptal/süre kontrolü. MT5 dışında bir uygulama (ör. başka broker, WhatsApp) = yeni klasör.

### 3.6 Kaynak tüketimi (VPS 2 çekirdek / 3.6 GB, disk %88)
- Boşta: tek uvicorn işçisi, periyodik iş yalnız ping (20 sn) + kira süresi temizliği (60 sn). Hedef < 80 MB RAM, < %1 CPU (lot ölçümü: 78 MB / %0.2).
- OCR/şablon eşleme yalnız görev sırasında, `to_thread` içinde. İmaj ~400–500 MB (lot imajı 1.48 GB; TradingAgents/LLM bağımlılıkları yok).
- Görev kuyruğu bellek içi + SQLite kalıcılık; Redis/Celery YOK.

## 4. Lot ve mumcu ile ilişki
- **Mumcu:** Köprüye yalnız SDK ile bağlanır. Mumcu tarafında küçük bir adaptör: paper işlem açıldığında (opsiyonel, ayara bağlı) `tasks.create(open_order)`; sonuç olayını dinleyip kendi `trades` kaydına bağlar. Mumcu'ya cv2/ADB/telefon kodu girmez.
- **Lot:** Değişmez, kendi gömülü cihaz yönetimiyle çalışmaya devam eder. Telefon aynı anda yalnız BİR sunucuya bağlanır (çift emir riski).
  İleride (opsiyonel) lot da SDK'ya geçirilip gömülü `device_manager` kaldırılabilir.
- **Geçiş:** Köprü hazır ve doğrulanınca telefon ajanı köprüye yönlendirilir; lot'un `/ws/agent` ucu boşta kalır.

## 5. Fazlar (her faz ayrı onay + ayrı deploy)
| Faz | Teslim | Kabul ölçütü | Risk |
|---|---|---|---|
| 0 | Repo iskeleti, CI testleri, Coolify uygulaması (`cihaz.atolyehanem.com` veya sslip), boş panel + sağlık ucu | `/healthz` 200; diğer siteler değişmez | Yok |
| 1 | Bağlantı katmanı: protokol v1, cihaz token'ı, canlılık, yeniden bağlanma, panelde cihaz listesi | Test telefonu bağlanır; kablo/ağ kesilince ≤45 sn `offline`; yanlış token reddi | Düşük |
| 2 | Cihaz katmanı: düşük düzey komutlar, ekran görüntüsü, profil/kalibrasyon, denetim kaydı, admin paneli | Panelden tap/ekran çalışır; her komut denetimde | Düşük |
| 3 | İstemci API + SDK: API anahtarı, kapsam, kira, görev kuyruğu (TTL, idempotency), webhook | SDK ile `lease → screencap task → sonuç`; aynı key ikinci istek yeni görev açmaz; kirasız istek 409 | Düşük |
| 4 | `mt5` becerisi: deneme testi (8 adım), bakiye/pozisyon okuma, hesap limitleri, kill-switch — **emir yok** | Diagnostic 8/8; limit aşımı köprüde reddedilir | Orta |
| 5 | `mt5.open_order` / `close_position` (OCR doğrulamalı), varsayılan dry-run | Demo hesapta uçtan uca; dry-run'da dokunma yok; eşleşmeyen kapanışta dokunma yok | **Yüksek — ayrı onay** |
| 6 | Mumcu adaptörü (SDK), varsayılan kapalı | Mumcu paper davranışı birebir aynı (testler); ayar açıkken demo emir | Orta |

## 6. Kararlar (önerilen varsayılan ✅)
| # | Karar | Öneri | Gerekçe |
|---|---|---|---|
| K1 | Araç adı / repo | ✅ `device-gateway` (Türkçe panel adı "Cihaz Köprüsü") | Genel, uygulamadan bağımsız |
| K2 | Alan adı | ✅ `cihaz.atolyehanem.com` | DNS kaydını sizin eklemeniz gerekir; yoksa geçici sslip |
| K3 | Dil/çatı | ✅ Python FastAPI + React/Vite | Lot ajan/hub/OCR kodu doğrudan yeniden kullanılır; mumcu ile aynı yığın |
| K4 | Komut dağıtımı | ✅ Asenkron görev + webhook/WS olayı | MT5 emri 10–40 sn; senkron HTTP riskli |
| K5 | Çok kiracılık | ✅ Proje başına API anahtarı + cihaz kirası | Çift emir engeli |
| K6 | MT5 mantığı nerede | ✅ Köprüde "mt5" becerisi (eklenti) | Ekran/OCR bilgisi cihaza özgü; her projede tekrar yazılmaz |
| K7 | Risk/lot hesabı nerede | ✅ İstemci projede; köprüde yalnız son limitler | Köprü strateji bilmez |
| K8 | Lot'un geleceği | ✅ Şimdilik dokunma; köprü kanıtlanınca ayrı kararla SDK'ya geçiş | Çalışan sistemi riske atmamak |
| K9 | Lot'tan kod alımı | ✅ Ajan, hub, sürücü, OCR/şablon, profil, 8 adım testi uyarlanarak; `device_manager.py` tek parça alınmaz | E8 |
| K10 | Başlangıç kapsamı | ✅ Faz 0–3 (emir yok); Faz 4–6 ayrı onay | Önce altyapı kanıtı |


