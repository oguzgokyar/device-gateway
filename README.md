# device-gateway — Cihaz Köprüsü (başlangıç paketi)

Android telefonları (Termux + ADB) uzaktan yöneten, birden çok projenin (mumcu, lot, gelecekteki) **API ile kullanacağı bağımsız servis**.
Kaynak mimari: lot.atolyehanem.com (Sinyalci) cihaz yönetimi; eksikleri giderilmiş, uygulamadan bağımsız hale getirilmiş sürüm.

> Durum: **Faz 0 iskeleti** — sağlık ucu, protokol v1 şemaları, geliştirilmiş `AgentHub` (canlılık, tekrar bağlanma, son geçerlilik) ve testleri çalışır.
> Geri kalan her şey `docs/` altındaki plana göre yazılacak.

## Hızlı başlangıç (yerel)

Gereksinim: Python 3.11+ (3.12 önerilir), Node 20+ (yalnız panel için, Faz 2), Android telefon (Faz 1 canlı testi için).

```bash
cd device-gateway-starter
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
cp .env.example .env                                     # değerleri doldurun
pytest -q                                                # beklenen: tüm testler geçer
uvicorn gateway.main:app --reload --port 8600
curl http://127.0.0.1:8600/healthz                       # {"status":"ok",...}
```

Telefonu yerel geliştirme sunucusuna bağlamak (Faz 1'den sonra): telefon ve bilgisayar aynı ağda olmalı veya
`cloudflared tunnel --url http://127.0.0.1:8600` ile geçici bir https adresi alınmalı (ajan WSS ister).

## Klasörler
| Yol | İçerik |
|---|---|
| `gateway/` | Servis kodu (FastAPI). Şu an: `main.py`, `config.py`, `hub/protocol.py`, `hub/agent_hub.py` |
| `agent/` | Telefon ajanı (proto v1) — Faz 1'de lot ajanından uyarlanacak |
| `sdk/python/` | İstemci projelerin kullanacağı tek dosyalık SDK — Faz 3 |
| `tests/` | pytest |
| `docs/ARCHITECTURE.md` | Mimari, eksikler (E1–E10), kararlar, fazlar |
| `docs/PROTOCOL.md` | Telefon ↔ köprü protokolü v1 |
| `docs/API.md` | İstemci REST API sözleşmesi v1 |
| `docs/LOT_PORTING.md` | Lot'tan hangi dosya nereye, ne değişecek |
| `docs/ROADMAP.md` | Faz faz görev listesi + kabul ölçütleri |
| `reference/lot/` | Lot'tan **salt referans** kopyalar (değiştirmeyin; uyarlanmış hali `gateway/` altına yazılır) |
| `AGENTS.md` | Bu repoda çalışan yapay zekâ kod ajanları için kurallar |

## Önemli kurallar
- Köprü strateji/sinyal/risk hesabı **bilmez**; yalnız cihazda işi yapar, doğrular, raporlar.
- Gizli bilgi (token, API anahtarı, hesap) repoya girmez; `.env` git dışında.
- Telefon aynı anda **tek** sunucuya bağlı olmalı (lot veya köprü) — çift emir riski.
- Canlı emir (Faz 5) varsayılan **dry-run** ve ayrı onayla açılır.
