import React, { useEffect, useState } from "react";

type Tab = "devices" | "setup" | "screen" | "profiles" | "audit" | "settings";

async function api<T = any>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: "include",
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    ...init,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new Error(body?.detail?.message || body?.detail || `HTTP ${res.status}`);
  }
  return res.json();
}

function CmdBox({ text }: { text: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  return (
    <div className="cmd-box">
      <pre className="mono">{text}</pre>
      <button type="button" onClick={copy}>{copied ? "Kopyalandı" : "Kopyala"}</button>
    </div>
  );
}

export default function App() {
  const [auth, setAuth] = useState<{ configured: boolean; authenticated: boolean } | null>(null);
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [tab, setTab] = useState<Tab>("devices");

  const [devices, setDevices] = useState<any[]>([]);
  const [newSerial, setNewSerial] = useState("");
  const [newModel, setNewModel] = useState("Galaxy-A11");
  const [publicUrl, setPublicUrl] = useState(() => window.location.origin);
  const [sysSettings, setSysSettings] = useState<{ public_url: string; ws_url: string; global_kill_switch: boolean; allow_live_orders: boolean; skills: string[] } | null>(null);
  const [savedMsg, setSavedMsg] = useState("");
  const [setupDevice, setSetupDevice] = useState<{ serial: string; token: string } | null>(null);

  const [selected, setSelected] = useState("");
  const [shotUrl, setShotUrl] = useState("");
  const [profiles, setProfiles] = useState<any[]>([]);
  const [profSkill, setProfSkill] = useState("mt5");
  const [profJson, setProfJson] = useState("{}");
  const [audit, setAudit] = useState<any[]>([]);

  const loadAuth = async () => {
    const s = await api<{ configured: boolean; authenticated: boolean }>("/admin/auth/status");
    setAuth(s);
  };

  const loadDevices = async () => {
    const list = await api<any[]>("/admin/devices");
    setDevices(list);
    if (!selected && list.length > 0) setSelected(list[0].serial);
  };

  const loadProfiles = async () => setProfiles(await api<any[]>("/admin/profiles"));
  const loadAudit = async () => setAudit(await api<any[]>("/admin/audit?limit=100"));
  const loadSettings = async () => {
    const s = await api<any>("/admin/settings");
    setSysSettings(s);
    setPublicUrl(s.public_url);
  };

  useEffect(() => {
    loadAuth().catch((e) => setErr(e.message));
  }, []);

  useEffect(() => {
    if (!auth?.authenticated) return;
    loadDevices().catch(() => {});
    loadSettings().catch(() => {});
    if (tab === "profiles") loadProfiles().catch(() => {});
    if (tab === "audit") loadAudit().catch(() => {});
  }, [auth?.authenticated, tab]);

  const savePublicUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    setSavedMsg("");
    try {
      const s = await api<any>("/admin/settings", {
        method: "PUT",
        body: JSON.stringify({ public_url: publicUrl.trim() }),
      });
      setSysSettings(s);
      setPublicUrl(s.public_url);
      setSavedMsg("Ayar kaydedildi. Tüm kurulum betikleri ve WS adresleri güncellendi.");
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const toggleKillSwitch = async () => {
    if (!sysSettings) return;
    setErr("");
    try {
      await api("/admin/kill-switch", {
        method: "POST",
        body: JSON.stringify({ active: !sysSettings.global_kill_switch }),
      });
      await loadSettings();
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const submitAuth = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    try {
      await api(auth?.configured ? "/admin/auth/login" : "/admin/auth/setup", {
        method: "POST",
        body: JSON.stringify({ password }),
      });
      setPassword("");
      await loadAuth();
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const addDevice = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    try {
      const serial = newSerial.trim();
      const r = await api<any>("/admin/devices", {
        method: "POST",
        body: JSON.stringify({ serial, model: newModel.trim() || "Android" }),
      });
      setSetupDevice({ serial, token: r.token });
      setSelected(serial);
      setNewSerial("");
      setTab("setup");
      await loadDevices();
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const rotateToken = async (serial: string) => {
    setErr("");
    try {
      const r = await api<any>(`/admin/devices/${serial}/rotate-token`, { method: "POST" });
      setSetupDevice({ serial, token: r.token });
      setSelected(serial);
      setTab("setup");
      await loadDevices();
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const removeDevice = async (serial: string) => {
    await api(`/admin/devices/${serial}`, { method: "DELETE" });
    if (setupDevice?.serial === serial) setSetupDevice(null);
    await loadDevices();
  };

  const refreshShot = async () => {
    if (!selected) return;
    setErr("");
    const res = await fetch(`/admin/devices/${selected}/screenshot?t=${Date.now()}`, { credentials: "include" });
    if (!res.ok) {
      setErr("Ekran görüntüsü alınamadı (cihaz çevrimdışı olabilir)");
      return;
    }
    const blob = await res.blob();
    if (shotUrl) URL.revokeObjectURL(shotUrl);
    setShotUrl(URL.createObjectURL(blob));
  };

  const sendCmd = async (action: string, params: Record<string, any> = {}) => {
    if (!selected) return;
    setErr("");
    try {
      await api(`/admin/devices/${selected}/command`, {
        method: "POST",
        body: JSON.stringify({ action, params }),
      });
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const onScreenClick = async (e: React.MouseEvent<HTMLImageElement>) => {
    const img = e.currentTarget;
    const rect = img.getBoundingClientRect();
    const x = Math.round(((e.clientX - rect.left) / rect.width) * (img.naturalWidth || 720));
    const y = Math.round(((e.clientY - rect.top) / rect.height) * (img.naturalHeight || 1560));
    await sendCmd("TAP", { x, y });
    setTimeout(() => refreshShot().catch(() => {}), 350);
  };

  const saveProfile = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected) return;
    setErr("");
    try {
      const parsed = JSON.parse(profJson);
      await api(`/admin/profiles/${selected}/${profSkill.trim()}`, {
        method: "PUT",
        body: JSON.stringify({ data: parsed }),
      });
      await loadProfiles();
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  if (!auth) return <div className="wrap muted">Yükleniyor...</div>;

  if (!auth.authenticated) {
    return (
      <div className="wrap" style={{ maxWidth: 400, marginTop: 80 }}>
        <div className="card">
          <h2 style={{ marginTop: 0 }}>Cihaz Köprüsü</h2>
          <p className="muted">
            {auth.configured ? "Yönetici parolası ile giriş yapın." : "İlk kurulum: yönetici parolası belirleyin (en az 8 karakter)."}
          </p>
          <form onSubmit={submitAuth}>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Parola"
              autoFocus
            />
            <div style={{ marginTop: 10 }}>
              <button className="primary" type="submit" style={{ width: "100%" }}>
                {auth.configured ? "Giriş Yap" : "Parolayı Kaydet"}
              </button>
            </div>
            {err && <div className="err">{err}</div>}
          </form>
        </div>
      </div>
    );
  }

  const cleanBase = publicUrl.trim().replace(/\/+$/, "");
  const isLocalhost = cleanBase.includes("127.0.0.1") || cleanBase.includes("localhost");
  const installCmd = setupDevice
    ? `curl -sSL '${cleanBase}/admin/agent/install.sh?device=${encodeURIComponent(setupDevice.serial)}&token=${encodeURIComponent(setupDevice.token)}' | bash`
    : "";
  const setupStatus = setupDevice ? devices.find((d) => d.serial === setupDevice.serial) : null;

  return (
    <div className="wrap">
      <header>
        <strong>Cihaz Köprüsü</strong>
        <nav>
          {(["devices", "setup", "screen", "profiles", "audit", "settings"] as Tab[]).map((t) => (
            <button key={t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>
              {t === "devices"
                ? "Cihazlar"
                : t === "setup"
                  ? "Cihaz Kurulumu"
                  : t === "screen"
                    ? "Canlı Ekran"
                    : t === "profiles"
                      ? "Profiller"
                      : t === "audit"
                        ? "Denetim"
                        : "Ayarlar"}
            </button>
          ))}
          <button
            onClick={async () => {
              await api("/admin/auth/logout", { method: "POST" });
              await loadAuth();
            }}
          >
            Çıkış
          </button>
        </nav>
      </header>

      {err && <div className="card err">{err}</div>}

      {tab === "devices" && (
        <>
          <div className="card row" style={{ justifyContent: "space-between" }}>
            <span className="muted">Kayıtlı cihazlar ({devices.length})</span>
            <div className="row">
              <button className="primary" onClick={() => setTab("setup")}>+ Yeni Cihaz Kur</button>
              <button onClick={loadDevices}>Yenile</button>
            </div>
          </div>

          <div className="card">
            <table>
              <thead>
                <tr><th>Serial</th><th>Model</th><th>Durum</th><th>Pil</th><th>Ajan</th><th>Son Görülme</th><th>İşlem</th></tr>
              </thead>
              <tbody>
                {devices.length === 0 ? (
                  <tr><td colSpan={7} className="muted">Henüz cihaz yok. "Yeni Cihaz Kur" ile ilk telefonunuzu ekleyin.</td></tr>
                ) : (
                  devices.map((d) => (
                    <tr key={d.serial}>
                      <td className="mono">{d.serial}</td>
                      <td>{d.model}</td>
                      <td><span className={`badge ${d.online ? "on" : "off"}`}>{d.online ? "online" : "offline"}</span></td>
                      <td>{d.battery != null ? `%${d.battery}` : "—"}</td>
                      <td className="mono">{d.agent_version || "—"}</td>
                      <td className="mono muted">{d.last_seen || "—"}</td>
                      <td className="row">
                        <button onClick={() => { setSelected(d.serial); setTab("screen"); }}>Ekran</button>
                        <button onClick={() => rotateToken(d.serial)}>Kurulum / Token</button>
                        <button className="danger" onClick={() => removeDevice(d.serial)}>Sil</button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </>
      )}

      {tab === "setup" && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Android Cihaz Kurulumu (Termux + ADB)</h3>

          <div className="step">
            <h4>1. Cihaz Kaydı Oluştur</h4>
            <form className="row" onSubmit={addDevice}>
              <input style={{ maxWidth: 200 }} placeholder="serial (ör. galaxy_a11)" value={newSerial} onChange={(e) => setNewSerial(e.target.value)} required />
              <input style={{ maxWidth: 200 }} placeholder="model (ör. Galaxy-A11)" value={newModel} onChange={(e) => setNewModel(e.target.value)} />
              <button className="primary" type="submit">Cihaz Ekle & Komut Üret</button>
            </form>
            <div className="muted" style={{ marginTop: 6, fontSize: 12 }}>
              Mevcut bir cihazı yeniden kurmak için Cihazlar sekmesinden "Kurulum / Token" butonunu kullanabilirsiniz.
            </div>
          </div>

          <div className="step">
            <h4>2. Sunucu Adresi (Ayarlar'dan Yönetilir)</h4>
            <div className="row">
              <span className="mono">{cleanBase}</span>
              <button type="button" onClick={() => setTab("settings")}>URL'yi Değiştir</button>
            </div>
            {isLocalhost && (
              <div className="warn">
                Uyarı: Telefon 127.0.0.1 adresine erişemez. Ayarlar sekmesinden bilgisayarın yerel IP'sini veya VPS alan adınızı (ör. https://cihaz.atolyehanem.com) kaydedin.
              </div>
            )}
          </div>

          <div className="step">
            <h4>3. Gerekli Uygulama ve Araçlar (İndirme Bağlantıları)</h4>
            <div className="tools-grid">
              <div className="tool-item">
                <strong>Termux (Android — Zorunlu)</strong>
                <div className="muted">Telefon ajanını çalıştıran terminal. Google Play yerine F-Droid veya GitHub APK kurun.</div>
                <div style={{ marginTop: 4 }}>
                  <a href="https://f-droid.org/packages/com.termux/" target="_blank" rel="noreferrer">F-Droid</a>{" · "}
                  <a href="https://github.com/termux/termux-app/releases" target="_blank" rel="noreferrer">GitHub APK</a>
                </div>
              </div>
              <div className="tool-item">
                <strong>MetaTrader 5 (Android — MT5 Becerisi)</strong>
                <div className="muted">MT5 becerisini kullanacaksanız telefonda kurulu ve demo/hesaba giriş yapılmış olmalı.</div>
                <div style={{ marginTop: 4 }}>
                  <a href="https://play.google.com/store/apps/details?id=net.metaquotes.metatrader5" target="_blank" rel="noreferrer">Google Play</a>
                </div>
              </div>
              <div className="tool-item">
                <strong>Android Platform Tools / ADB (Opsiyonel)</strong>
                <div className="muted">Yalnız Android 10 veya USB ile <code>adb tcpip 5555</code> açmak için bilgisayarda gerekir.</div>
                <div style={{ marginTop: 4 }}>
                  <a href="https://developer.android.com/tools/releases/platform-tools" target="_blank" rel="noreferrer">Google Resmi İndirme</a>
                </div>
              </div>
              <div className="tool-item">
                <strong>Cloudflare Tunnel (Opsiyonel — Yerel Test)</strong>
                <div className="muted">VPS olmadan yerel bilgisayarı geçici HTTPS/WSS ile telefona açmak için.</div>
                <div style={{ marginTop: 4 }}>
                  <a href="https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/" target="_blank" rel="noreferrer">cloudflared İndir</a>
                </div>
              </div>
            </div>
          </div>

          <div className="step">
            <h4>4. Telefonda Yapılması Gereken Ayarlar (İlk Kurulum — Tek Seferlik)</h4>
            <ol className="guide-list">
              <li>
                <strong>Termux Kurulumu:</strong> Google Play sürümü eski olduğu için <strong>F-Droid</strong> veya GitHub Releases üzerinden güncel Termux APK'sını kurun.
              </li>
              <li>
                <strong>Geliştirici Seçeneklerini Açın:</strong> <em>Ayarlar → Telefon Hakkında → Yazılım Bilgileri → Yapım Numarası</em> üzerine <strong>7 kez</strong> dokunun.
              </li>
              <li>
                <strong>Hata Ayıklama (ADB) Açın:</strong> <em>Ayarlar → Geliştirici Seçenekleri</em> içinde <strong>USB Hata Ayıklama</strong> ve (Android 11+ ise) <strong>Kablosuz Hata Ayıklama</strong> seçeneklerini aktif edin.
              </li>
              <li>
                <strong>Pil ve Arka Plan Koruması (Önemli):</strong> Bağlantının uyku modunda kopmaması için <em>Ayarlar → Uygulamalar → Termux → Pil → <strong>Kısıtlanmamış</strong></em> seçin. Samsung cihazlarda <em>Pil → Arka Plan Kullanım Sınırları → Asla uyutulmayan uygulamalar</em> listesine <strong>Termux</strong> ve yöneteceğiniz uygulamayı (ör. <strong>MetaTrader 5</strong>) ekleyin.
              </li>
              <li>
                <strong>Ekran Kilidi:</strong> Uzaktan uyandırma (<code>WAKE</code>) çalışması için kilit türünü <strong>Yok</strong> veya <strong>Kaydır</strong> yapın; <em>Geliştirici Seçenekleri → Şarj olurken uyanık kal</em> seçeneğini açmanız önerilir.
              </li>
            </ol>

            <details className="guide" open>
              <summary>Yerel ADB Bağlantısı Nasıl Yapılır? (Android 11+ Kablosuz / Android 10 USB)</summary>
              <ol className="guide-list">
                <li>
                  <strong>Android 11+ (Bilgisayarsız — Kablosuz Hata Ayıklama):</strong> Termux'u ve <em>Kablosuz Hata Ayıklama</em> ekranını <strong>bölünmüş ekranda (split-screen)</strong> açın. <em>"Eşleme kodu ile cihaz eşle"</em>ye dokunup görünen port ve 6 haneli kodla Termux'ta eşleyin, ardından ana ekrandaki bağlantı portuyla bağlanın:
                  <CmdBox text="pkg install -y android-tools && adb pair 127.0.0.1:ESLESME_PORTU && adb connect 127.0.0.1:BAGLANTI_PORTU" />
                </li>
                <li>
                  <strong>Android 10 / Sabit 5555 Portu (Tek Seferlik USB):</strong> Telefonu USB ile bilgisayara bağlayıp bilgisayarda <code>adb tcpip 5555</code> çalıştırın. Kabloyu çıkardıktan sonra Termux'ta şu komutu verin:
                  <CmdBox text="pkg install -y android-tools && adb connect 127.0.0.1:5555" />
                </li>
                <li>
                  <strong>Doğrulama:</strong> Termux'ta <code>adb devices</code> çıktısında cihazın yanında <code>device</code> yazıyorsa telefon hazırdır.
                </li>
              </ol>
            </details>
          </div>

          <div className="step">
            <h4>5. Tek-Satır Kurulum Komutu (Termux'a Yapıştırın)</h4>
            {setupDevice ? (
              <>
                <div className="muted" style={{ fontSize: 12 }}>
                  Cihaz: <strong className="mono">{setupDevice.serial}</strong> (Token güvenliği nedeniyle bu komut yalnızca bu ekranda gösterilir)
                </div>
                <CmdBox text={installCmd} />
                <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>
                  İleride ajanı arka planda tekrar başlatmak için:
                </div>
                <CmdBox text="cd ~/dg_agent && nohup ./start.sh > agent.log 2>&1 &" />
              </>
            ) : (
              <div className="muted">Önce 1. adımdan yeni cihaz ekleyin veya mevcut bir cihaz için "Kurulum / Token" butonuna tıklayın.</div>
            )}
          </div>

          {setupDevice && (
            <div className="step" style={{ marginBottom: 0 }}>
              <h4>6. Bağlantı Doğrulama</h4>
              <div className="row">
                <span className={`badge ${setupStatus?.online ? "on" : "off"}`}>
                  {setupStatus?.online ? `Bağlandı (pil: ${setupStatus.battery ?? "?"}%)` : "Bağlantı bekleniyor..."}
                </span>
                <button onClick={loadDevices}>Bağlantıyı Kontrol Et</button>
                {setupStatus?.online && (
                  <button className="primary" onClick={() => { setSelected(setupDevice.serial); setTab("screen"); }}>
                    Canlı Ekrana Git
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {tab === "screen" && (
        <div className="card">
          <div className="row" style={{ marginBottom: 12 }}>
            <select style={{ maxWidth: 220 }} value={selected} onChange={(e) => setSelected(e.target.value)}>
              {devices.map((d) => <option key={d.serial} value={d.serial}>{d.serial} ({d.online ? "online" : "offline"})</option>)}
            </select>
            <button className="primary" onClick={refreshShot}>Ekranı Yenile</button>
            <button onClick={() => sendCmd("WAKE")}>Uyandır</button>
            <button onClick={() => sendCmd("KEY_HOME")}>Ana Ekran</button>
            <button onClick={() => sendCmd("KEY_BACK")}>Geri</button>
          </div>
          {shotUrl ? (
            <img src={shotUrl} alt="Cihaz ekranı" className="screen-img" onClick={onScreenClick} />
          ) : (
            <div className="muted">Görüntü almak için "Ekranı Yenile"ye tıklayın. Görüntü üzerine tıklayarak TAP gönderebilirsiniz.</div>
          )}
        </div>
      )}

      {tab === "profiles" && (
        <div className="card">
          <form onSubmit={saveProfile} style={{ marginBottom: 16 }}>
            <div className="row" style={{ marginBottom: 8 }}>
              <select style={{ maxWidth: 200 }} value={selected} onChange={(e) => setSelected(e.target.value)}>
                {devices.map((d) => <option key={d.serial} value={d.serial}>{d.serial}</option>)}
              </select>
              <input style={{ maxWidth: 180 }} value={profSkill} onChange={(e) => setProfSkill(e.target.value)} placeholder="beceri (mt5, ...)" />
              <button className="primary" type="submit">Profili Kaydet</button>
            </div>
            <textarea rows={6} className="mono" value={profJson} onChange={(e) => setProfJson(e.target.value)} />
          </form>
          <table>
            <thead><tr><th>Cihaz</th><th>Beceri</th><th>Güncelleme</th></tr></thead>
            <tbody>
              {profiles.map((p) => (
                <tr key={`${p.device_serial}-${p.skill_name}`} onClick={() => { setSelected(p.device_serial); setProfSkill(p.skill_name); setProfJson(JSON.stringify(p.data, null, 2)); }} style={{ cursor: "pointer" }}>
                  <td className="mono">{p.device_serial}</td>
                  <td className="mono">{p.skill_name}</td>
                  <td className="mono muted">{p.updated_at}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "audit" && (
        <div className="card">
          <div style={{ marginBottom: 10 }}><button onClick={loadAudit}>Yenile</button></div>
          <table>
            <thead><tr><th>Zaman</th><th>Aktör</th><th>Cihaz</th><th>İşlem</th><th>Sonuç</th><th>Süre</th></tr></thead>
            <tbody>
              {audit.map((a) => (
                <tr key={a.id}>
                  <td className="mono muted">{a.ts}</td>
                  <td className="mono">{a.actor}</td>
                  <td className="mono">{a.device_serial || "—"}</td>
                  <td className="mono">{a.action}</td>
                  <td><span className={`badge ${a.ok ? "on" : "off"}`}>{a.ok ? "ok" : a.error || "hata"}</span></td>
                  <td className="mono">{a.duration_ms != null ? `${a.duration_ms}ms` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {tab === "settings" && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Genel Ayarlar</h3>
          <form onSubmit={savePublicUrl} style={{ marginBottom: 18 }}>
            <label className="muted" style={{ display: "block", marginBottom: 6 }}>
              Kanonik Proje URL'si (VPS alan adı veya yerel IP — tüm kurulum betikleri, WSS bağlantısı ve güncelleme adresleri buradan üretilir)
            </label>
            <div className="row">
              <input
                style={{ maxWidth: 420 }}
                value={publicUrl}
                onChange={(e) => setPublicUrl(e.target.value)}
                placeholder="https://cihaz.atolyehanem.com"
                required
              />
              <button className="primary" type="submit">Kaydet</button>
            </div>
            {sysSettings && (
              <div className="muted mono" style={{ marginTop: 8 }}>
                Ajan WSS: {sysSettings.ws_url}<br />
                Ajan İndirme: {sysSettings.public_url}/agent/v1/phone_agent.py
              </div>
            )}
            {savedMsg && <div style={{ color: "var(--ok)", marginTop: 8 }}>{savedMsg}</div>}
          </form>

          <hr style={{ border: 0, borderTop: "1px solid var(--border)", margin: "16px 0" }} />

          <div className="row" style={{ justifyContent: "space-between" }}>
            <div>
              <strong>Global Acil Durdurma (Kill-Switch)</strong>
              <div className="muted" style={{ fontSize: 12 }}>Aktifken tüm istemci görevleri anında reddedilir.</div>
            </div>
            <button className={sysSettings?.global_kill_switch ? "danger" : ""} onClick={toggleKillSwitch}>
              {sysSettings?.global_kill_switch ? "AKTİF — Kapat" : "Pasif — Etkinleştir"}
            </button>
          </div>

          {sysSettings && (
            <div className="muted" style={{ marginTop: 16, fontSize: 12 }}>
              Kayıtlı beceriler: <span className="mono">{sysSettings.skills.join(", ")}</span> · Canlı emir modu:{" "}
              <strong className="mono">{sysSettings.allow_live_orders ? "AÇIK" : "KAPALI (dry-run)"}</strong>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
