# Lot → device-gateway aktarım rehberi

`reference/lot/` altındaki dosyalar lot (Sinyalci, dal `asb-only`) kodunun **değiştirilmemiş** kopyalarıdır (yalnız `setup_agent.sh` içindeki token `<AGENT_TOKEN>` ile maskelendi).
Kural: referansı düzenleme; uyarlanmış hali `gateway/` veya `agent/` altına yaz, testleri `tests/` altına taşı.

| Lot dosyası (`reference/lot/…`) | Satır | Hedef | Ne değişir |
|---|---|---|---|
| `agent/phone_agent.py` | 251 | `agent/phone_agent.py` | Bağlantı: `hello` mesajı (token URL'den çıkar), `ping/pong`, `deadline_ms` kontrolü, `type:"cmd"/"result"` zarfı, `BATCH`, `LAUNCH_APP` (+`LAUNCH_MT5` takma adı), sürüm sabiti, `upgrade_required` işleme. `_execute_action` gövdesi aynen kalır. Geçici dosya adı `.sinyalci.png` → `.dg.png`. |
| `agent/setup_agent.sh` | 80 | `agent/install.sh` (sunucu şablonu) | Sabit `lot.atolyehanem.com` ve token kaldırılır; değerler sunucu tarafından enjekte edilir; `start.sh` artık `--serial` + `--token-file` ile çalışır (token dosyada, `chmod 600`). |
| `src/api/agent_hub.py` | 97 | `gateway/hub/agent_hub.py` | ✅ **Paket içinde yeniden yazıldı** (canlılık, yeniden bağlanmada eskiyi kapatma, bekleyenleri iptal, deadline). Testleri: `tests/test_agent_hub.py`. |
| `src/api/main_agent_ws_excerpt.py` (main.py:95-175) | 80 | `gateway/hub/ws_endpoint.py` | Token sorgu parametresi → `hello`; `compare_digest`; cihaz eşleme yalnız `serial`; **sahte MT5 hesabı oluşturma SİLİNİR** (E6); `devices_changed` → olay yayını. |
| `src/api/auth.py` | – | `gateway/security/admin_auth.py` | scrypt + HMAC çerez deseni aynen; `/agent/v1/` ve `/v1/` (Bearer) muafiyetleri. |
| `src/usb_trader/hardware/remote_agent_driver.py` | 105 | `gateway/devices/driver.py` | `send_command` imzası yeni hub'a göre; senkron sarmalayıcı `run_coroutine_threadsafe(...).result()` **yalnız worker thread'den** (olay döngüsünde çağrılırsa kilitlenir). |
| `src/usb_trader/vision/remote_agent_capture.py`, `capture.py` | 53 | `gateway/devices/capture.py` | Aynı. |
| `src/usb_trader/vision/{ocr_verifier,state_machine,template_matcher}.py` | – | `gateway/skills/mt5/vision/` | Aynen; `opencv-python-headless` + numpy. |
| `src/usb_trader/core/executor.py`, `circuit_breaker.py`, `humanizer/*`, `config.py` | 278+ | `gateway/skills/mt5/` | `TradeSignal` → görev `params`; risk/lot hesabı YOK (istemcide). |
| `profiles/galaxy_a11_mt5.json`, `templates/galaxy_a11/*.png` | – | `gateway/skills/mt5/profiles/`, `templates/` | Aynen; DB'de `device_profiles` olarak da saklanır. |
| `src/api/device_manager.py` | 1363 | **tek parça alınmaz** | Bölünür: `capture_screen`, `calibrate_keyboard_async`, `test_keypad_async`, `run_dry_run_diagnostics` (8 adım) → `skills/mt5/diagnostic.py`; `execute_order_async`, `close_position_async`, `sync_live_positions` → `skills/mt5/orders.py` (lot'un `orders/accounts/live_bridge/ASB` bağımlılıkları çıkarılır). USB/AOA (`scan_usb`, `test_aoa`, `AOAUSBDriver`) **alınmaz**. |
| `src/api/routes/devices.py` | 206 | `gateway/api/admin_devices.py` + `gateway/api/v1_devices.py` | Yönetim uçları ile istemci uçları ayrılır. |
| `src/api/routes/agent_setup.py` | 176 | `gateway/api/agent_setup.py` | Kanonik adres ayardan; token yalnız admin oturumunda. |
| `web/src/pages/Devices.tsx`, `devices/AccountsCard.tsx` | 987 | `web/src/pages/` | UI deseni referans; API istemcisi yeniden yazılır. |
| `tests/test_agent_hub.py`, `test_remote_agent_driver.py`, `test_executor.py`, `test_ocr_verifier.py`, `test_vision.py`, `test_circuit_breaker.py`, `test_humanizer.py` | – | `tests/` | Import yolları güncellenir. |

## Lot'ta bulunan, TAŞINMAYACAK davranışlar
1. Token URL'de + `!=` karşılaştırma (`main.py:111`).
2. Bağlanınca otomatik sahte hesap `ACG-46K` / 46250 (`main.py:133-146`).
3. `name in (device_id, model)` ile cihaz eşleme (`main.py:121`).
4. Ajan `ping_interval=None` + sunucuda canlılık yok.
5. Kapanışta "ilk satıra dokun" yedeği (skill notu) — eşleşme yoksa başarısız ol.

## Lot'un kendisi
Lot bu süreçte **değişmez**. Telefon geçişi: köprü Faz 2 kabulünden sonra, telefonda lot ajanı durdurulup köprü ajanı kurulur. Aynı anda ikisi çalışmaz.
