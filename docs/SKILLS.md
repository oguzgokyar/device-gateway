# Yeni Mobil Uygulama Becerisi (Skill) Geliştirme Rehberi

Cihaz Köprüsü (`device-gateway`) çekirdeği hiçbir mobil uygulamayı tanımaz. Bugün `mt5`, yarın başka bir mobil uygulama (ör. başka bir broker, WhatsApp, Telegram, özel Android uygulaması) **çekirdeğe dokunmadan** 3 adımda eklenir.

## 1. Klasör ve `Skill` Sınıfı Oluştur

`gateway/skills/<uygulama_adi>/skill.py` dosyasını oluşturun:

```python
from pydantic import BaseModel
from gateway.skills.base import ActionSpec, DeviceContext, Skill, TaskResult

class SendMsgParams(BaseModel):
    recipient: str
    text: str

class OrnekAppSkill(Skill):
    name = "ornek_app"
    version = "1.0.0"
    package_name = "com.ornek.uygulama"
    description = "Örnek Android uygulama becerisi"
    actions = {
        "send_message": ActionSpec("send_message", SendMsgParams, "Mesaj gönder", timeout_s=30.0, supports_dry_run=True),
    }

    async def pre_check(self, ctx: DeviceContext, action: str, params: BaseModel):
        # Uygulamaya özel güvenlik kapıları (opsiyonel)
        return None

    async def run(self, ctx: DeviceContext, action: str, params: BaseModel) -> TaskResult:
        ctx.check_abort()
        if ctx.dry_run:
            return TaskResult(ok=True, data={"dry_run": True})
        prof = ctx.profile()  # (device_serial, "ornek_app") profili
        await ctx.driver.launch_app(self.package_name)
        # ... ctx.driver.tap / type_text / batch / screencap_bytes
        return TaskResult(ok=True, data={"sent": True})
```

## 2. `SkillRegistry`'ye Kaydet

`gateway/main.py` içinde tek satır ekleyin:

```python
skills.register(OrnekAppSkill())
```

## 3. Otomatik Kazanılan Özellikler (Sıfır Ek Kod)

- `GET /v1/skills` yeni beceriyi ve aksiyon JSON şemalarını otomatik yayınlar.
- `POST /v1/devices/{serial}/tasks` `{"skill": "ornek_app", "action": "send_message", ...}` isteklerini otomatik doğrular ve kuyruğa alır.
- API anahtarı kapsamı otomatik olarak `tasks:ornek_app` üzerinden denetlenir.
- Cihaz kirası (`lease`), `idempotency_key`, `expires_at`, `kill-switch`, `audit_events` ve `webhook` / `WSS /v1/events` otomatik çalışır.
- Koordinat profilleri `PUT /admin/profiles/{serial}/ornek_app` ile diğer uygulamalardan bağımsız saklanır.
- Paylaşımlı `gateway/devices/humanizer.py` ve `gateway/vision/matcher.py` doğrudan kullanılabilir.
