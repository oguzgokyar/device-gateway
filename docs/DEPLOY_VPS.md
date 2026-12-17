# VPS Kurulum ve GitHub'dan Güncelleme Rehberi

`device-gateway` tek konteyner, tek port (`8600`), sıfır ek servis (Redis/Celery yok) ve kalıcı `/data` volume ile düşük kaynaklı VPS'lerde (boşta `< 80 MB RAM`) çalışmak üzere tasarlanmıştır.

---

## Yöntem 1 — Coolify (Önerilen: GitHub Push → Otomatik Güncelleme)

1. Coolify'da **New Resource → Public/Private Git Repository** seçin ve GitHub reposunu bağlayın (`oguzgokyar/device-gateway`, dal: `master`).
2. **Build Pack:** `Dockerfile` (kök dizindeki `Dockerfile` hem React paneli hem FastAPI servisini derler).
3. **Port:** `8600` (Traefik otomatik HTTPS/WSS verir).
4. **Domain:** `https://cihaz.atolyehanem.com` (DNS A kaydı VPS IP'nize yönlü olmalı).
5. **Persistent Storage (Volume):**
   - Container Path: `/data` (SQLite veritabanı ve tüm ayarlar burada saklanır; güncellemelerde veri silinmez).
6. **Environment Variables:**
   - `DG_ENV=prod`
   - `DG_PUBLIC_URL=https://cihaz.atolyehanem.com`
   - `DG_ALLOW_LIVE_ORDERS=false` *(canlı emir açmak istediğinizde `true` yapın)*
7. **Auto Deploy** açıksa GitHub'a her `git push` yaptığınızda Coolify otomatik olarak yeni sürümü çeker ve günceller.

---

## Yöntem 2 — Saf Docker Compose + Tek Komutla Güncelleme

### İlk Kurulum (VPS SSH)

```bash
git clone https://github.com/oguzgokyar/device-gateway.git
cd device-gateway
cp .env.example .env
# .env içinde DG_PUBLIC_URL=https://cihaz.atolyehanem.com olarak düzenleyin
chmod +x scripts/update-vps.sh
./scripts/update-vps.sh
```

### GitHub'dan Güncelleme (Tek Komut)

Yeni bir sürüm GitHub'a yüklendiğinde VPS'te tek komut çalıştırmanız yeterlidir:

```bash
cd ~/device-gateway && ./scripts/update-vps.sh
```

Betik sırasıyla:
1. `git fetch && git pull --ff-only` ile GitHub'daki son sürümü çeker,
2. `./data` volume'una dokunmadan yeni imajı derleyip konteyneri günceller,
3. `/healthz` üzerinden yeni commit'in ayağa kalktığını doğrular ve eski boş Docker imajlarını temizler.

### Reverse Proxy (Nginx / Caddy / Traefik) Notu

WebSocket (`/agent/v1/connect` ve `/v1/events`) için reverse proxy'de `Upgrade` ve `Connection: upgrade` başlıklarının açık olduğundan emin olun. İlk girişte paneldeki **Ayarlar** sekmesinden kanonik alan adınızı (`https://cihaz.atolyehanem.com`) kaydederek tüm telefon kurulum betiklerinin aynı adresten üretilmesini garanti edebilirsiniz.
