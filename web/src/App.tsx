import React, { useEffect, useState } from "react";

type Tab = "devices" | "screen" | "profiles" | "audit";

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

export default function App() {
  const [auth, setAuth] = useState<{ configured: boolean; authenticated: boolean } | null>(null);
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [tab, setTab] = useState<Tab>("devices");

  const [devices, setDevices] = useState<any[]>([]);
  const [newSerial, setNewSerial] = useState("");
  const [newModel, setNewModel] = useState("Galaxy-A11");
  const [installCmd, setInstallCmd] = useState("");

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

  useEffect(() => {
    loadAuth().catch((e) => setErr(e.message));
  }, []);

  useEffect(() => {
    if (!auth?.authenticated) return;
    loadDevices().catch(() => {});
    if (tab === "profiles") loadProfiles().catch(() => {});
    if (tab === "audit") loadAudit().catch(() => {});
  }, [auth?.authenticated, tab]);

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
      const r = await api<any>("/admin/devices", {
        method: "POST",
        body: JSON.stringify({ serial: newSerial.trim(), model: newModel.trim() || "Android" }),
      });
      setInstallCmd(r.install_command);
      setNewSerial("");
      await loadDevices();
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const rotateToken = async (serial: string) => {
    const r = await api<any>(`/admin/devices/${serial}/rotate-token`, { method: "POST" });
    setInstallCmd(r.install_command);
    await loadDevices();
  };

  const removeDevice = async (serial: string) => {
    await api(`/admin/devices/${serial}`, { method: "DELETE" });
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

  return (
    <div className="wrap">
      <header>
        <strong>Cihaz Köprüsü</strong>
        <nav>
          {(["devices", "screen", "profiles", "audit"] as Tab[]).map((t) => (
            <button key={t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>
              {t === "devices" ? "Cihazlar" : t === "screen" ? "Canlı Ekran" : t === "profiles" ? "Profiller" : "Denetim"}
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
          <div className="card">
            <form className="row" onSubmit={addDevice}>
              <input style={{ maxWidth: 200 }} placeholder="serial (ör. galaxy_a11)" value={newSerial} onChange={(e) => setNewSerial(e.target.value)} required />
              <input style={{ maxWidth: 200 }} placeholder="model" value={newModel} onChange={(e) => setNewModel(e.target.value)} />
              <button className="primary" type="submit">Cihaz Ekle</button>
              <button type="button" onClick={loadDevices}>Yenile</button>
            </form>
            {installCmd && (
              <div style={{ marginTop: 10 }}>
                <div className="muted">Tek-satır Termux kurulum komutu (yalnızca bir kez gösterilir):</div>
                <pre className="mono" style={{ overflowX: "auto", padding: 8, background: "#0b0d11", borderRadius: 6 }}>{installCmd}</pre>
              </div>
            )}
          </div>

          <div className="card">
            <table>
              <thead>
                <tr><th>Serial</th><th>Model</th><th>Durum</th><th>Pil</th><th>Ajan</th><th>Son Görülme</th><th>İşlem</th></tr>
              </thead>
              <tbody>
                {devices.map((d) => (
                  <tr key={d.serial}>
                    <td className="mono">{d.serial}</td>
                    <td>{d.model}</td>
                    <td><span className={`badge ${d.online ? "on" : "off"}`}>{d.online ? "online" : "offline"}</span></td>
                    <td>{d.battery != null ? `%${d.battery}` : "—"}</td>
                    <td className="mono">{d.agent_version || "—"}</td>
                    <td className="mono muted">{d.last_seen || "—"}</td>
                    <td className="row">
                      <button onClick={() => { setSelected(d.serial); setTab("screen"); }}>Ekran</button>
                      <button onClick={() => rotateToken(d.serial)}>Token Yenile</button>
                      <button className="danger" onClick={() => removeDevice(d.serial)}>Sil</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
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
    </div>
  );
}
