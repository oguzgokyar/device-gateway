# Ajan Protokolü v1 (telefon ↔ köprü)

Taşıma: tek WebSocket, **telefon başlatır** (giden bağlantı; NAT/4.5G uyumlu). Uç: `wss://<köprü>/agent/v1/connect`.
Tüm mesajlar JSON nesnesi, alan `type` zorunlu. Şemalar: `gateway/hub/protocol.py`.

## 1. El sıkışma
Bağlantıdan sonra ilk 10 sn içinde telefon `hello` göndermeli; aksi halde köprü `4401` ile kapatır.
```json
{"type":"hello","proto":1,"device_serial":"galaxy_a11","token":"<cihaz token>","agent_version":"1.0.0","model":"Galaxy-A11","battery":87}
```
Yanıt:
```json
{"type":"welcome","proto":1,"server_time":"2026-12-17T10:00:00Z","ping_interval_s":20}
```
Hata kapanış kodları: `4401` kimlik hatalı/zaman aşımı · `4409` aynı cihaz yeniden bağlandı (eski bağlantı kapatılır) · `4426` protokol eski (`upgrade_required`).
```json
{"type":"upgrade_required","min_proto":1,"agent_url":"https://<köprü>/agent/v1/phone_agent.py"}
```
> Lot'tan fark (E1): token URL'de değil, ilk mesajda; `compare_digest`; cihaz başına token.

## 2. Canlılık (E2)
- Köprü her `ping_interval_s` (20) saniyede `{"type":"ping","t":<unix ms>}` yollar; ajan aynı `t` ile `{"type":"pong","t":…}` döner.
- Ajan ayrıca 15 sn'de bir `{"type":"heartbeat","battery":87,"charging":true}` gönderebilir.
- Köprü **45 sn** hiçbir mesaj almazsa bağlantıyı kapatır, cihazı `offline` yapar, bekleyen komutları `device_lost` hatasıyla bitirir.

## 3. Komut / sonuç
Köprü → ajan:
```json
{"type":"cmd","id":"c-7f3a","action":"TAP","params":{"x":360,"y":1200,"dwell_ms":100},"deadline_ms":1765965612000}
```
Ajan → köprü:
```json
{"type":"result","id":"c-7f3a","ok":true,"data":{},"duration_ms":182}
{"type":"result","id":"c-7f3b","ok":false,"error":{"code":"deadline_passed","message":"…"}}
```
- `deadline_ms` (unix ms) geçmişse ajan komutu **yürütmez**, `deadline_passed` döner (E4).
- Ajan komutları **sırayla** yürütür (telefon tek ekran). Köprü de cihaz başına tek seferde bir görev çalıştırır.
- Bilinmeyen `id` taşıyan sonuç yok sayılır (geç gelen yanıt).

## 4. Komut seti (lot ile uyumlu)
| action | params | data |
|---|---|---|
| `PING` | – | `battery`, `target` |
| `WAKE` | – | – |
| `LAUNCH_APP` | `package` | `package` (lot: `LAUNCH_MT5`, takma ad olarak desteklenir) |
| `TAP` | `x, y, dwell_ms?` | – |
| `SWIPE` | `x1,y1,x2,y2,duration_ms?` | – |
| `LONG_PRESS` | `x, y, duration_ms?` | – |
| `TYPE` | `text` | – |
| `CLEAR_AND_TYPE` | `text` | – |
| `DISMISS_KEYBOARD` | – | – |
| `KEYEVENT` | `code` | – |
| `KEY_BACK`, `KEY_HOME` | – | – |
| `SCREENCAP` | `format?` (`png`) | `image_b64`, `format` |
| `BATCH` *(yeni)* | `steps: [{action, params}]` | tek RTT'de çok adım (4.5G gecikmesi) |

## 5. Olaylar (ajan → köprü, istenmeden)
`{"type":"event","name":"notification","data":{…}}` — ileride MT5 bildirimleri (TP/SL) için. v1'de opsiyonel.

## 6. Güvenlik notları
- `TYPE` metni ADB `input text` ile gider; boşluk/özel karakter kaçışı ajanda yapılır.
- Ajan yalnız 127.0.0.1 ADB'ye bağlanır; dosya/SMS erişimi yok.
