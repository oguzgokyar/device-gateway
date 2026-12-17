# AGENTS.md — device-gateway

Bu repoda çalışan yapay zekâ kod ajanları (Claude Code, Codex, Cursor, Hermes) için bağlayıcı kurallar. Yanıt dili: Türkçe.

## Önce oku
`docs/ARCHITECTURE.md` (neden), `docs/PROTOCOL.md` + `docs/API.md` (sözleşmeler), `docs/ROADMAP.md` (sıradaki iş), `docs/LOT_PORTING.md` (lot'tan ne alınır).

## Sınırlar (değişmez)
- Köprü strateji/sinyal/paper/risk/lot hesabı **bilmez**. Bunlar istemci projede kalır. Köprüde yalnız cihaz/hesap düzeyi son limitler.
- Çekirdek (`gateway/hub`, `gateway/devices`, `gateway/api`) uygulamaya özel bilgi içermez. MT5'e özgü her şey `gateway/skills/mt5/` altında.
- `reference/lot/` salt referanstır; düzenleme, import etme. Uyarlanmış kodu `gateway/` altına yaz.
- Gizli bilgi (token, API anahtarı, hesap no, şifre) koda/teste/loga yazılmaz. Token'lar DB'de yalnız sha256.
- Senkron köprü (`run_coroutine_threadsafe(...).result()`) yalnız worker thread'den; olay döngüsünde asla.
- Yeni periyodik arka plan döngüsü ekleme (izinli tek döngü: liveness). Redis/Celery/ek servis yok.
- Kapanış/emir işlemlerinde "ilk satıra dokun" gibi yedek davranış yok: eşleşme yoksa başarısız ol.

## Çalışma şekli
- TDD: önce başarısız test, sonra kod. Her görev sonunda `pytest -q` yeşil.
- Protokol/API değişikliği önce ilgili `docs/*.md` dosyasında, sonra kodda.
- Her faz bitiminde `docs/ROADMAP.md` kutucuklarını güncelle.
- Commit mesajı: `feat(hub): …`, `fix(api): …`, `docs: …`.

## Komutlar
```bash
pip install -e ".[dev]"            # Faz 4+: pip install -e ".[dev,vision]"
pytest -q
uvicorn gateway.main:app --reload --port 8600
```
