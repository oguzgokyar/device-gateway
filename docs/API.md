# İstemci API v1 (projeler → köprü)

Taban: `https://<köprü>/v1`. Kimlik: `Authorization: Bearer <api_key>` (proje başına; DB'de sha256).
Kapsamlar: `devices:view`, `devices:control`, `tasks:<skill>` (ör. `tasks:mt5`). Anahtar ayrıca izinli cihaz listesiyle sınırlanır.
Hata gövdesi: `{"error":{"code":"…","message":"…"}}`.

## Cihazlar
| Yöntem | Yol | Kapsam | Not |
|---|---|---|---|
| GET | `/devices` | view | `[{id, serial, name, status: online/offline/busy, battery, last_seen, agent_version, lease: {client, expires_at}|null, skills: ["mt5"]}]` |
| GET | `/devices/{id}` | view | tek cihaz |
| GET | `/devices/{id}/screenshot` | view | `image/png` |
| POST | `/devices/{id}/lease` | control | `{"ttl_s":300}` → `200 {lease_id, expires_at}`; başka proje kiralamışsa `409 lease_conflict` |
| POST | `/devices/{id}/lease/renew` | control | |
| DELETE | `/devices/{id}/lease` | control | |
| POST | `/devices/{id}/commands` | control | düşük düzey tek komut (protokol §4), **kira gerekir**, senkron (≤20 sn) |

## Görevler (yüksek düzey, asenkron)
| Yöntem | Yol | Not |
|---|---|---|
| POST | `/devices/{id}/tasks` | `{"skill":"mt5","action":"open_order","params":{…},"idempotency_key":"mumcu-trade-812","expires_at":"2026-12-17T10:05:00Z"}` → `202 {task_id, status:"queued"}`. Aynı `(client, idempotency_key)` → mevcut görev döner (yeni görev açılmaz). |
| GET | `/tasks/{task_id}` | `{task_id, status, skill, action, created_at, started_at, finished_at, result, error, evidence:[{kind:"screenshot", id}]}` |
| POST | `/tasks/{task_id}/cancel` | yalnız `queued` |
| GET | `/tasks?device_id=&status=&limit=` | liste |

Durumlar: `queued → running → succeeded | failed | expired | rejected | cancelled`.
`rejected` = güvenlik kapısı (kill-switch, limit, piyasa kapalı, dry-run değil vb.) — `error.code` nedeni söyler.

## MT5 becerisi (Faz 4–5)
| action | params | result |
|---|---|---|
| `diagnostic` | – | 8 adım `[{step, title, ok, ms, detail}]` (emir göndermez) |
| `read_balance` | `account_id` | `{balance, equity, free_margin}` |
| `read_positions` | `account_id` | `[{symbol, side, lot, open_price, pnl}]` |
| `open_order` | `account_id, symbol, side, lot, sl?, tp?, max_slippage_pips?` | `{fill_price, ocr_lot, latency_ms}` |
| `close_position` | `account_id, symbol, side, lot` | `{close_price}` — eşleşme yoksa `failed: position_not_found` (asla "ilk satır") |

Köprüdeki son limitler (istemciden bağımsız): `max_lot`, `daily_max_orders`, kill-switch, piyasa kapalı/hafta sonu, `dry_run` (açıkken cihaza dokunmaz, `succeeded` + `dry_run:true`).

## Olaylar
- Webhook: istemci kaydında `webhook_url` + `webhook_secret`. Başlık `X-DG-Signature: sha256=<HMAC(body)>`, `X-DG-Event`. 3 deneme (1, 5, 30 sn).
- Alternatif: `WSS /v1/events` (Bearer başlığı ile).
- Olay adları: `device.online`, `device.offline`, `device.battery_low`, `lease.expired`, `task.updated`, `position.closed_by_broker`.

## Acil durdurma
`POST /v1/kill-switch {"active":true,"scope":"client"|"global"}` — `global` yalnız admin. Aktifken yeni görevler `rejected: kill_switch`, çalışan görev bir sonraki adımda durur.

## Yönetim (panel) — `/admin/*`
Oturum çerezi ile (tek yönetici). Cihaz ekle/sil, token üret/döndür, profil/kalibrasyon, istemci (API anahtarı) yönetimi, denetim kaydı.
`GET /admin/agent/install.sh?device=<serial>` → token gömülü tek satır kurulum (yalnız yöneticiye gösterilir).
