import React, { useEffect, useState } from "react";

type Tab = "devices" | "setup" | "screen" | "accounts" | "clients" | "audit" | "settings";

const TAB_TO_PATH: Record<Tab, string> = {
  devices: "/devices",
  setup: "/setup",
  screen: "/screen",
  accounts: "/accounts",
  clients: "/api",
  audit: "/audit",
  settings: "/settings",
};

function tabFromPath(pathname: string): Tab {
  const p = pathname.replace(/\/+$/, "") || "/";
  const found = (Object.entries(TAB_TO_PATH) as [Tab, string][]).find(([, path]) => path === p);
  return found ? found[0] : "devices";
}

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
      <button type="button" onClick={copy}>{copied ? "Kopyalandı ✓" : "Kopyala"}</button>
    </div>
  );
}

const CALIBRATION_PRESETS: Record<string, { key: string; label: string }[]> = {
  mt5: [
    { key: "lot_input", label: "Lot Miktarı Kutusu" },
    { key: "buy_btn", label: "BUY (Al) Butonu" },
    { key: "sell_btn", label: "SELL (Sat) Butonu" },
    { key: "quotes_tab", label: "Fiyatlar (Quotes) Sekmesi" },
    { key: "trade_tab", label: "İşlem (Trade) Sekmesi" },
  ],
};

export default function App() {
  const [auth, setAuth] = useState<{ configured: boolean; authenticated: boolean } | null>(null);
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [info, setInfo] = useState("");
  const [tab, setTabState] = useState<Tab>(() => tabFromPath(window.location.pathname));
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const setTab = (next: Tab) => {
    setTabState(next);
    const targetPath = TAB_TO_PATH[next];
    if (window.location.pathname !== targetPath) {
      window.history.pushState(null, "", targetPath);
    }
  };

  useEffect(() => {
    const onPop = () => setTabState(tabFromPath(window.location.pathname));
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, []);

  const [devices, setDevices] = useState<any[]>([]);
  const [accounts, setAccounts] = useState<any[]>([]);
  const [clients, setClients] = useState<any[]>([]);
  const [profiles, setProfiles] = useState<any[]>([]);
  const [audit, setAudit] = useState<any[]>([]);
  const [sysSettings, setSysSettings] = useState<{
    public_url: string;
    ws_url: string;
    global_kill_switch: boolean;
    allow_live_orders: boolean;
    skills: string[];
    version?: string;
    commit?: string;
    github_repo?: string;
    deploy_webhook_configured?: boolean;
    deploy_token_configured?: boolean;
  } | null>(null);
  const [githubRepo, setGithubRepo] = useState("oguzgokyar/device-gateway");
  const [deployWebhook, setDeployWebhook] = useState("");
  const [deployToken, setDeployToken] = useState("");
  const [updateInfo, setUpdateInfo] = useState<any>(null);
  const [updateBusy, setUpdateBusy] = useState(false);
  const [deployJob, setDeployJob] = useState<{
    phase: "triggering" | "building" | "restarting" | "done" | "error";
    elapsed: number;
    prevCommit: string;
    newCommit?: string;
    detail: string;
    uuid?: string;
  } | null>(null);
  const [curPw, setCurPw] = useState("");
  const [newPw, setNewPw] = useState("");
  const [newPw2, setNewPw2] = useState("");

  // Kurulum
  const [newSerial, setNewSerial] = useState("");
  const [newModel, setNewModel] = useState("Galaxy-A11");
  const [publicUrl, setPublicUrl] = useState(() => window.location.origin);
  const [setupDevice, setSetupDevice] = useState<{ serial: string; token: string } | null>(null);

  // Ekran & Kalibrasyon
  const [selected, setSelected] = useState("");
  const [shotUrl, setShotUrl] = useState("");
  const [screenMode, setScreenMode] = useState<"control" | "calibrate">("control");
  const [typeText, setTypeText] = useState("");
  const [calSkill, setCalSkill] = useState("mt5");
  const [calKey, setCalKey] = useState("lot_input");
  const [customCalKey, setCustomCalKey] = useState("");
  const [profJson, setProfJson] = useState("{}");

  // Hesap & Diagnostic
  const [accLabel, setAccLabel] = useState("MT5 Demo");
  const [accLogin, setAccLogin] = useState("");
  const [accServer, setAccServer] = useState("");
  const [accMaxLot, setAccMaxLot] = useState("0.10");
  const [accDailyMax, setAccDailyMax] = useState("10");
  const [diagResult, setDiagResult] = useState<any>(null);
  const [diagLoading, setDiagLoading] = useState(false);

  // İstemci Projeler & API
  const [cliName, setCliName] = useState("");
  const [cliWebhook, setCliWebhook] = useState("");
  const [cliDeviceScope, setCliDeviceScope] = useState("*");
  const [cliScopes, setCliScopes] = useState<string[]>(["devices:view", "devices:control", "tasks:echo", "tasks:mt5"]);
  const [createdKey, setCreatedKey] = useState<{ name: string; api_key: string; webhook_secret?: string } | null>(null);
  const [apiLang, setApiLang] = useState<"curl" | "python">("curl");
  const [apiAccountId, setApiAccountId] = useState("");

  const loadAuth = async () => setAuth(await api("/admin/auth/status"));
  const loadDevices = async () => {
    const list = await api<any[]>("/admin/devices");
    setDevices(list);
    if (!selected && list.length > 0) setSelected(list[0].serial);
  };
  const loadSettings = async () => {
    const s = await api<any>("/admin/settings");
    setSysSettings(s);
    setPublicUrl(s.public_url);
    if (s.github_repo) setGithubRepo(s.github_repo);
  };
  const loadAccounts = async () => {
    const list = await api<any[]>("/admin/accounts");
    setAccounts(list);
    if (!apiAccountId && list.length > 0) setApiAccountId(list[0].id);
  };
  const loadClients = async () => setClients(await api<any[]>("/admin/clients"));
  const loadProfiles = async () => setProfiles(await api<any[]>("/admin/profiles"));
  const loadAudit = async () => setAudit(await api<any[]>("/admin/audit?limit=100"));

  const loadAllOverview = async () => {
    await Promise.all([
      loadDevices().catch(() => {}),
      loadSettings().catch(() => {}),
      loadAccounts().catch(() => {}),
      loadClients().catch(() => {}),
      loadProfiles().catch(() => {}),
    ]);
  };

  useEffect(() => {
    loadAuth().catch((e) => setErr(e.message));
  }, []);

  useEffect(() => {
    if (!auth?.authenticated) return;
    setErr("");
    setInfo("");
    loadAllOverview();
    if (tab === "audit") loadAudit().catch(() => {});
  }, [auth?.authenticated, tab]);

  // Seçili (device, skill) profilini JSON editörüne yansıt
  useEffect(() => {
    const p = profiles.find((x) => x.device_serial === selected && x.skill_name === calSkill);
    setProfJson(JSON.stringify(p ? p.data : { coords: {} }, null, 2));
  }, [selected, calSkill, profiles]);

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
      setInfo(`'${serial}' eklendi. Aşağıdaki tek-satır komutu telefonda Termux'a yapıştırın.`);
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
      setInfo(`'${serial}' için yeni token üretildi.`);
      await loadDevices();
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const removeDevice = async (serial: string) => {
    if (!window.confirm(`'${serial}' cihazını silmek istediğinize emin misiniz?`)) return;
    await api(`/admin/devices/${serial}`, { method: "DELETE" });
    if (setupDevice?.serial === serial) setSetupDevice(null);
    await loadDevices();
  };

  const refreshShot = async () => {
    if (!selected) return;
    setErr("");
    try {
      const res = await fetch(`/admin/devices/${selected}/screenshot?t=${Date.now()}`, { credentials: "include" });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        const msg = body?.detail?.message || body?.detail || `HTTP ${res.status}`;
        setErr(`Ekran görüntüsü alınamadı: ${msg}`);
        return;
      }
      const blob = await res.blob();
      if (shotUrl) URL.revokeObjectURL(shotUrl);
      setShotUrl(URL.createObjectURL(blob));
    } catch (ex: any) {
      setErr(`Ekran görüntüsü isteği başarısız: ${ex.message}`);
    }
  };

  const pingDevice = async () => {
    if (!selected) return;
    setErr("");
    setInfo("");
    try {
      const t0 = performance.now();
      const r = await api<any>(`/admin/devices/${selected}/command`, {
        method: "POST",
        body: JSON.stringify({ action: "PING", params: {} }),
      });
      const ms = Math.round(performance.now() - t0);
      setInfo(`PING OK (${ms} ms) — ADB hedefi: ${r.data?.target || "?"}, Pil: %${r.data?.battery ?? "?"}`);
    } catch (ex: any) {
      setErr(`PING başarısız: ${ex.message}`);
    }
  };

  const sendCmd = async (action: string, params: Record<string, any> = {}) => {
    if (!selected) return;
    setErr("");
    try {
      await api(`/admin/devices/${selected}/command`, {
        method: "POST",
        body: JSON.stringify({ action, params }),
      });
      setInfo(`Komut gönderildi: ${action}`);
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const onScreenClick = async (e: React.MouseEvent<HTMLImageElement>) => {
    const img = e.currentTarget;
    const rect = img.getBoundingClientRect();
    const x = Math.round(((e.clientX - rect.left) / rect.width) * (img.naturalWidth || 720));
    const y = Math.round(((e.clientY - rect.top) / rect.height) * (img.naturalHeight || 1560));

    if (screenMode === "calibrate") {
      const targetKey = (calKey === "__custom__" ? customCalKey : calKey).trim();
      if (!targetKey) {
        setErr("Lütfen kaydedilecek buton adını yazın.");
        return;
      }
      const existing = profiles.find((p) => p.device_serial === selected && p.skill_name === calSkill)?.data || {};
      const nextData = {
        ...existing,
        coords: { ...(existing.coords || {}), [targetKey]: { x, y } },
      };
      await api(`/admin/profiles/${selected}/${calSkill}`, {
        method: "PUT",
        body: JSON.stringify({ data: nextData }),
      });
      await loadProfiles();
      setInfo(`Kalibre edildi: ${calSkill}.${targetKey} = (${x}, ${y})`);
      return;
    }

    await sendCmd("TAP", { x, y });
    setTimeout(() => refreshShot().catch(() => {}), 350);
  };

  const saveProfileJson = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected) return;
    setErr("");
    try {
      const parsed = JSON.parse(profJson);
      await api(`/admin/profiles/${selected}/${calSkill.trim()}`, {
        method: "PUT",
        body: JSON.stringify({ data: parsed }),
      });
      await loadProfiles();
      setInfo("Profil JSON kaydedildi.");
    } catch (ex: any) {
      setErr("Geçersiz JSON: " + ex.message);
    }
  };

  const addAccount = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selected) {
      setErr("Önce bir cihaz ekleyin.");
      return;
    }
    setErr("");
    try {
      await api("/admin/accounts", {
        method: "POST",
        body: JSON.stringify({
          device_serial: selected,
          label: accLabel.trim() || "MT5 Hesap",
          login: accLogin.trim(),
          server: accServer.trim(),
          max_lot: parseFloat(accMaxLot) || 0.1,
          daily_max_orders: parseInt(accDailyMax, 10) || 10,
        }),
      });
      setAccLogin("");
      await loadAccounts();
      setInfo("MT5 hesabı ve güvenlik limitleri kaydedildi.");
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const removeAccount = async (id: string) => {
    if (!window.confirm("Bu hesabı silmek istediğinize emin misiniz?")) return;
    await api(`/admin/accounts/${id}`, { method: "DELETE" });
    await loadAccounts();
  };

  const runDiagnostic = async (dryRun: boolean) => {
    if (!selected) return;
    setErr("");
    setDiagLoading(true);
    try {
      const r = await api(`/admin/devices/${selected}/diagnostic?dry_run=${dryRun ? "true" : "false"}`, { method: "POST" });
      setDiagResult(r);
    } catch (ex: any) {
      setErr(ex.message);
    } finally {
      setDiagLoading(false);
    }
  };

  const toggleScope = (sc: string) => {
    setCliScopes((prev) => (prev.includes(sc) ? prev.filter((x) => x !== sc) : [...prev, sc]));
  };

  const addClient = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    try {
      const whSecret = cliWebhook.trim() ? `whsec_${Math.random().toString(36).slice(2)}${Math.random().toString(36).slice(2)}` : "";
      const r = await api<any>("/admin/clients", {
        method: "POST",
        body: JSON.stringify({
          name: cliName.trim(),
          scopes: cliScopes,
          allowed_devices: cliDeviceScope === "*" ? ["*"] : [cliDeviceScope],
          webhook_url: cliWebhook.trim(),
          webhook_secret: whSecret,
        }),
      });
      setCreatedKey({ name: r.client.name, api_key: r.api_key, webhook_secret: whSecret || undefined });
      setCliName("");
      setCliWebhook("");
      await loadClients();
      setInfo(`'${r.client.name}' projesi için API anahtarı oluşturuldu.`);
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const removeClient = async (id: string, name: string) => {
    if (!window.confirm(`'${name}' projesinin API erişimini iptal etmek istediğinize emin misiniz?`)) return;
    await api(`/admin/clients/${id}`, { method: "DELETE" });
    await loadClients();
  };

  const savePublicUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    try {
      const s = await api<any>("/admin/settings", {
        method: "PUT",
        body: JSON.stringify({ public_url: publicUrl.trim() }),
      });
      setSysSettings(s);
      setPublicUrl(s.public_url);
      setInfo("URL kaydedildi. Tüm kurulum betikleri ve WSS adresleri güncellendi.");
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const toggleKillSwitch = async () => {
    if (!sysSettings) return;
    await api("/admin/kill-switch", {
      method: "POST",
      body: JSON.stringify({ active: !sysSettings.global_kill_switch }),
    });
    await loadSettings();
  };

  const saveUpdateSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    try {
      const payload: Record<string, string> = { github_repo: githubRepo.trim() };
      if (deployWebhook.trim()) payload.deploy_webhook_url = deployWebhook.trim();
      if (deployToken.trim()) payload.deploy_webhook_token = deployToken.trim();
      const s = await api<any>("/admin/settings", { method: "PUT", body: JSON.stringify(payload) });
      setSysSettings(s);
      setDeployWebhook("");
      setDeployToken("");
      setInfo("Coolify güncelleme ayarları kaydedildi.");
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  const checkUpdate = async () => {
    setErr("");
    setUpdateBusy(true);
    try {
      setUpdateInfo(await api("/admin/update/check"));
    } catch (ex: any) {
      setErr(ex.message);
    } finally {
      setUpdateBusy(false);
    }
  };

  const applyGithubUpdate = async (force = false) => {
    if (!window.confirm("GitHub'daki güncel sürüm indirilip eski dosyalar temizlenecek ve uygulama yeniden başlatılacak. Devam edilsin mi?")) return;
    setErr("");
    setUpdateBusy(true);
    const prevCommit = sysSettings?.commit || "dev";
    setDeployJob({
      phase: "triggering",
      elapsed: 0,
      prevCommit,
      detail: "GitHub'dan güncel paket indiriliyor...",
    });
    try {
      const r = await api<any>(`/admin/update/apply?force=${force ? "true" : "false"}`, { method: "POST" });
      setUpdateInfo(r);
      if (!r.updated) {
        setUpdateBusy(false);
        setDeployJob({
          phase: "done",
          elapsed: 0,
          prevCommit,
          newCommit: r.latest_commit || prevCommit,
          detail: r.message || "Uygulama zaten güncel.",
        });
        return;
      }
      const baseCommit = r.previous_commit || prevCommit;
      setDeployJob({
        phase: "restarting",
        elapsed: 0,
        prevCommit: baseCommit,
        detail: r.message || "Yeni sürüm kuruldu, sunucu yeniden başlatılıyor...",
      });

      const started = Date.now();
      const timer = window.setInterval(() => {
        const sec = Math.floor((Date.now() - started) / 1000);
        setDeployJob((cur) => (cur && cur.phase === "restarting" ? { ...cur, elapsed: sec } : cur));
      }, 1000);

      const poll = window.setInterval(async () => {
        const sec = Math.floor((Date.now() - started) / 1000);
        if (sec > 90) {
          window.clearInterval(timer);
          window.clearInterval(poll);
          setUpdateBusy(false);
          setDeployJob((cur) => (cur ? { ...cur, phase: "done", detail: "Güncelleme uygulandı. Sayfayı yenileyin." } : cur));
          return;
        }
        try {
          const hr = await fetch("/healthz", { cache: "no-store" });
          if (hr.ok) {
            const h = await hr.json();
            if ((h.commit && h.commit !== baseCommit) || sec >= 4) {
              window.clearInterval(timer);
              window.clearInterval(poll);
              setUpdateBusy(false);
              setDeployJob({
                phase: "done",
                elapsed: sec,
                prevCommit: baseCommit,
                newCommit: h.commit || r.latest_commit,
                detail: `Güncelleme tamamlandı (${baseCommit} → ${h.commit || r.latest_commit})`,
              });
              loadSettings().catch(() => {});
            }
          }
        } catch {
          // yeniden başlarken kısa kesinti normal
        }
      }, 2000);
    } catch (ex: any) {
      setUpdateBusy(false);
      setDeployJob({ phase: "error", elapsed: 0, prevCommit, detail: ex.message || "Güncelleme başarısız." });
      setErr(ex.message);
    }
  };

  const triggerCoolifyDeploy = async () => {
    if (!window.confirm("Coolify üzerinden GitHub'daki son sürüm çekilip yeni imaj derlenecek ve uygulama güncellenecek. Devam edilsin mi?")) return;
    setErr("");
    setUpdateBusy(true);
    const prevCommit = sysSettings?.commit || "dev";
    setDeployJob({
      phase: "triggering",
      elapsed: 0,
      prevCommit,
      detail: "Coolify Deploy Webhook çağrılıyor...",
    });
    try {
      const r = await api<any>("/admin/update/deploy", { method: "POST" });
      const baseCommit = r.previous_commit || prevCommit;
      setDeployJob({
        phase: "building",
        elapsed: 0,
        prevCommit: baseCommit,
        uuid: r.deployment_uuid || "",
        detail: r.message || "Coolify yeni sürümü derliyor...",
      });

      const started = Date.now();
      let sawDown = false;
      const timer = window.setInterval(() => {
        const sec = Math.floor((Date.now() - started) / 1000);
        setDeployJob((cur) => (cur && (cur.phase === "building" || cur.phase === "restarting") ? { ...cur, elapsed: sec } : cur));
      }, 1000);

      const poll = window.setInterval(async () => {
        const sec = Math.floor((Date.now() - started) / 1000);
        if (sec > 300) {
          window.clearInterval(timer);
          window.clearInterval(poll);
          setUpdateBusy(false);
          setDeployJob((cur) => (cur ? { ...cur, phase: "error", detail: "5 dakika içinde yeni sürüm algılanamadı. Coolify loglarını kontrol edin." } : cur));
          return;
        }
        try {
          const hr = await fetch("/healthz", { cache: "no-store" });
          if (!hr.ok) {
            sawDown = true;
            setDeployJob((cur) => (cur ? { ...cur, phase: "restarting", detail: "Sunucu yeni sürümle yeniden başlatılıyor..." } : cur));
            return;
          }
          const h = await hr.json();
          const curCommit = h.commit || "";
          if ((curCommit && curCommit !== baseCommit) || (sawDown && sec >= 10)) {
            window.clearInterval(timer);
            window.clearInterval(poll);
            setUpdateBusy(false);
            setDeployJob({
              phase: "done",
              elapsed: sec,
              prevCommit: baseCommit,
              newCommit: curCommit || baseCommit,
              detail: `Güncelleme tamamlandı (${baseCommit} → ${curCommit || "güncel"})`,
            });
            loadSettings().catch(() => {});
          }
        } catch {
          sawDown = true;
          setDeployJob((cur) => (cur ? { ...cur, phase: "restarting", detail: "Yeni konteyner ayağa kalkıyor, bağlantı bekleniyor..." } : cur));
        }
      }, 4000);
    } catch (ex: any) {
      setUpdateBusy(false);
      setDeployJob({
        phase: "error",
        elapsed: 0,
        prevCommit,
        detail: ex.message || "Coolify webhook başlatılamadı.",
      });
      setErr(ex.message);
    }
  };

  const changePassword = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr("");
    if (newPw.length < 8) {
      setErr("Yeni parola en az 8 karakter olmalı.");
      return;
    }
    if (newPw !== newPw2) {
      setErr("Yeni parolalar eşleşmiyor.");
      return;
    }
    try {
      await api("/admin/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: curPw, new_password: newPw }),
      });
      setCurPw("");
      setNewPw("");
      setNewPw2("");
      setInfo("Yönetici parolası güncellendi. Diğer açık oturumlar sonlandırıldı.");
    } catch (ex: any) {
      setErr(ex.message);
    }
  };

  if (!auth) return <div className="auth-wrap muted">Yükleniyor...</div>;

  if (!auth.authenticated) {
    return (
      <div className="auth-wrap">
        <div className="card auth-card">
          <div className="brand-title" style={{ marginBottom: 10 }}>
            <span className="brand-dot" />
            <span>Cihaz Köprüsü</span>
          </div>
          <p className="muted" style={{ marginTop: 0 }}>
            {auth.configured
              ? "Yönetici parolası ile giriş yapın."
              : "Hoş geldiniz! İlk kurulum için yönetici parolası belirleyin (en az 8 karakter)."}
          </p>
          <form onSubmit={submitAuth}>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Parola" autoFocus />
            <div style={{ marginTop: 12 }}>
              <button className="primary" type="submit" style={{ width: "100%" }}>
                {auth.configured ? "Giriş Yap" : "Parolayı Kaydet ve Başla"}
              </button>
            </div>
            {err && <div className="err" style={{ marginTop: 10 }}>{err}</div>}
          </form>
        </div>
      </div>
    );
  }

  const cleanBase = (sysSettings?.public_url || publicUrl).trim().replace(/\/+$/, "");
  const isLocalhost = cleanBase.includes("127.0.0.1") || cleanBase.includes("localhost");
  const installCmd = setupDevice
    ? `curl -sSL '${cleanBase}/admin/agent/install.sh?device=${encodeURIComponent(setupDevice.serial)}&token=${encodeURIComponent(setupDevice.token)}' | bash`
    : "";
  const setupStatus = setupDevice ? devices.find((d) => d.serial === setupDevice.serial) : null;
  const onlineCount = devices.filter((d) => d.online).length;
  const anyOnline = onlineCount > 0;
  const currentCoords = profiles.find((p) => p.device_serial === selected && p.skill_name === calSkill)?.data?.coords || {};

  const navGroups: { title: string; items: { id: Tab; label: string; icon: string }[] }[] = [
    {
      title: "Cihaz",
      items: [
        { id: "devices", label: "Cihazlar", icon: "M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zm5 16h.01" },
        { id: "setup", label: "Cihaz Kurulumu", icon: "M12 5v14M5 12h14" },
        { id: "screen", label: "Ekran & Kalibrasyon", icon: "M4 5h16v11H4zM8 20h8" },
      ],
    },
    {
      title: "Yönetim",
      items: [
        { id: "accounts", label: "Hesaplar & Test", icon: "M9 12l2 2 4-4M4 6h16v12H4z" },
        { id: "clients", label: "API Merkezi", icon: "M15 7a4 4 0 1 0-7.7 1.5L3 13v3h3v-2h2v-2h1.5A4 4 0 0 0 15 7z" },
        { id: "audit", label: "Denetim", icon: "M9 5h11M9 12h11M9 19h11M4 5h.01M4 12h.01M4 19h.01" },
      ],
    },
    {
      title: "Sistem",
      items: [
        { id: "settings", label: "Ayarlar & Güncelleme", icon: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zm7.4-3a7.4 7.4 0 0 0-.1-1l2-1.5-2-3.5-2.3.9a7.5 7.5 0 0 0-1.7-1L15 3h-6l-.3 2.9a7.5 7.5 0 0 0-1.7 1l-2.3-.9-2 3.5 2 1.5a7.4 7.4 0 0 0 0 2l-2 1.5 2 3.5 2.3-.9a7.5 7.5 0 0 0 1.7 1L9 21h6l.3-2.9a7.5 7.5 0 0 0 1.7-1l2.3.9 2-3.5-2-1.5c.1-.3.1-.7.1-1z" },
      ],
    },
  ];

  const activeTitle = navGroups.flatMap((g) => g.items).find((i) => i.id === tab)?.label || "Cihaz Köprüsü";
  const selectTab = (t: Tab) => {
    setTab(t);
    setSidebarOpen(false);
  };

  return (
    <div className="app-shell">
      <div className={`backdrop ${sidebarOpen ? "open" : ""}`} onClick={() => setSidebarOpen(false)} />

      <aside className={`sidebar ${sidebarOpen ? "open" : ""}`}>
        <div className="sidebar-brand">
          <div className="brand-title">
            <span className={`brand-dot ${anyOnline ? "" : "off"}`} />
            <span>Cihaz Köprüsü</span>
          </div>
          <span className={`badge ${anyOnline ? "on" : "off"}`}>{onlineCount}/{devices.length}</span>
        </div>

        <nav className="sidebar-nav">
          {navGroups.map((g) => (
            <React.Fragment key={g.title}>
              <div className="nav-section">{g.title}</div>
              {g.items.map((item) => (
                <button key={item.id} className={`nav-btn ${tab === item.id ? "active" : ""}`} onClick={() => selectTab(item.id)}>
                  <svg className="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round">
                    <path d={item.icon} />
                  </svg>
                  <span>{item.label}</span>
                </button>
              ))}
            </React.Fragment>
          ))}
        </nav>

        <div className="sidebar-footer">
          <span className="mono muted">v{sysSettings?.version || "0.0.1"}</span>
          <button
            onClick={async () => {
              await api("/admin/auth/logout", { method: "POST" });
              await loadAuth();
            }}
          >
            Çıkış
          </button>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button className="menu-toggle" onClick={() => setSidebarOpen((v) => !v)} aria-label="Menü">
              ☰
            </button>
            <h1 className="topbar-title">{activeTitle}</h1>
            {sysSettings?.global_kill_switch && <span className="badge err">ACİL DURDURMA AKTİF</span>}
          </div>
          <div className="row">
            <button
              type="button"
              onClick={async () => {
                const url = `${cleanBase}${TAB_TO_PATH[tab]}`;
                await navigator.clipboard.writeText(url);
                setInfo(`Sayfa linki kopyalandı: ${url}`);
              }}
              title="Bu sayfanın doğrudan linkini kopyala"
            >
              Linki Kopyala
            </button>
            <button onClick={loadAllOverview}>Yenile</button>
            {tab !== "setup" && (
              <button className="primary" onClick={() => selectTab("setup")}>+ Yeni Cihaz</button>
            )}
          </div>
        </header>

        <main className="content">
          {deployJob && (
            <div className={`job-banner ${deployJob.phase === "done" ? "done" : deployJob.phase === "error" ? "error" : ""}`}>
              <div className="row" style={{ justifyContent: "space-between" }}>
                <div className="row">
                  {(deployJob.phase === "triggering" || deployJob.phase === "building" || deployJob.phase === "restarting") && <span className="spinner" />}
                  <strong>
                    {deployJob.phase === "done"
                      ? "Güncelleme Tamamlandı"
                      : deployJob.phase === "error"
                        ? "Güncelleme Hatası"
                        : `Coolify Güncellemesi Sürüyor (${deployJob.elapsed} sn)`}
                  </strong>
                  <span className="muted" style={{ fontSize: 13 }}>{deployJob.detail}</span>
                </div>
                <div className="row">
                  {deployJob.phase === "done" && (
                    <button className="primary" onClick={() => window.location.reload()}>Sayfayı Yenile</button>
                  )}
                  {(deployJob.phase === "done" || deployJob.phase === "error") && (
                    <button onClick={() => setDeployJob(null)}>Kapat</button>
                  )}
                </div>
              </div>
              <div className="job-steps">
                <span className={`job-step ${deployJob.phase === "triggering" ? "active" : "done"}`}>1. Başlatıldı</span>
                <span className={`job-step ${deployJob.phase === "building" ? "active" : deployJob.phase === "restarting" || deployJob.phase === "done" ? "done" : ""}`}>2. Coolify Derliyor</span>
                <span className={`job-step ${deployJob.phase === "restarting" ? "active" : deployJob.phase === "done" ? "done" : ""}`}>3. Yeniden Başlıyor</span>
                <span className={`job-step ${deployJob.phase === "done" ? "done" : ""}`}>4. Tamamlandı</span>
              </div>
            </div>
          )}
          {diagLoading && (
            <div className="job-banner">
              <div className="row">
                <span className="spinner" />
                <strong>8 Adımlı Deneme Testi Çalışıyor...</strong>
                <span className="muted" style={{ fontSize: 13 }}>Telefon bağlantısı, pil, ekran ve MT5 kontrol ediliyor.</span>
              </div>
            </div>
          )}
          {err && <div className="alert err">{err}</div>}
          {info && <div className="alert ok">{info}</div>}

      {/* ---- 1. CİHAZLAR & BAŞLANGIÇ KONTROL LİSTESİ ---- */}
      {tab === "devices" && (
        <>
          <div className="card">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
              <strong>Hızlı Başlangıç Kontrol Listesi</strong>
              <span className="muted" style={{ fontSize: 12 }}>Eksik bir adıma tıklayarak doğrudan o ekrana geçebilirsiniz.</span>
            </div>
            <div className="checklist">
              <div className={`check-item ${!isLocalhost ? "done" : ""}`} onClick={() => setTab("settings")}>
                <span>{!isLocalhost ? "✅" : "1️⃣"}</span>
                <div><strong>Sunucu Adresi</strong><div className="muted" style={{ fontSize: 11 }}>{isLocalhost ? "VPS / IP girin" : cleanBase}</div></div>
              </div>
              <div className={`check-item ${anyOnline ? "done" : ""}`} onClick={() => setTab("setup")}>
                <span>{anyOnline ? "✅" : "2️⃣"}</span>
                <div><strong>Telefon Bağlantısı</strong><div className="muted" style={{ fontSize: 11 }}>{anyOnline ? "Çevrimiçi telefon hazır" : "Cihaz ekle ve bağla"}</div></div>
              </div>
              <div className={`check-item ${accounts.length > 0 ? "done" : ""}`} onClick={() => setTab("accounts")}>
                <span>{accounts.length > 0 ? "✅" : "3️⃣"}</span>
                <div><strong>MT5 Hesabı & Limit</strong><div className="muted" style={{ fontSize: 11 }}>{accounts.length > 0 ? `${accounts.length} hesap kayıtlı` : "Hesap & maks. lot tanımla"}</div></div>
              </div>
              <div className={`check-item ${clients.length > 0 ? "done" : ""}`} onClick={() => setTab("clients")}>
                <span>{clients.length > 0 ? "✅" : "4️⃣"}</span>
                <div><strong>Proje API Anahtarı</strong><div className="muted" style={{ fontSize: 11 }}>{clients.length > 0 ? `${clients.length} proje bağlı` : "mumcu/lot için anahtar üret"}</div></div>
              </div>
            </div>
          </div>

          <div className="card">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
              <strong>Kayıtlı Telefonlar ({devices.length})</strong>
              <div className="row">
                <button className="primary" onClick={() => setTab("setup")}>+ Yeni Cihaz Kur</button>
                <button onClick={loadDevices}>Yenile</button>
              </div>
            </div>
            <table>
              <thead>
                <tr><th>Serial</th><th>Model</th><th>Durum</th><th>Pil</th><th>Ajan</th><th>Son Görülme</th><th>İşlemler</th></tr>
              </thead>
              <tbody>
                {devices.length === 0 ? (
                  <tr><td colSpan={7} className="muted">Henüz cihaz eklenmedi. "+ Yeni Cihaz Kur" butonuna tıklayarak ilk telefonunuzu 5 dakikada bağlayın.</td></tr>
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
                        <button onClick={() => { setSelected(d.serial); setTab("accounts"); }}>Test</button>
                        <button onClick={() => rotateToken(d.serial)}>Kurulum</button>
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

      {/* ---- 2. CİHAZ KURULUMU ---- */}
      {tab === "setup" && (
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Android Cihaz Kurulumu (Adım Adım)</h3>
          <p className="page-desc">Hiç teknik bilginiz olmasa bile aşağıdaki 6 adımı sırayla izleyerek Android telefonunuzu bu sunucuya bağlayabilirsiniz.</p>

          <div className="step">
            <h4>1. Cihaz Kaydı Oluştur</h4>
            <form className="row" onSubmit={addDevice}>
              <input style={{ maxWidth: 200 }} placeholder="serial (ör. galaxy_a11)" value={newSerial} onChange={(e) => setNewSerial(e.target.value)} required />
              <input style={{ maxWidth: 200 }} placeholder="model (ör. Galaxy-A11)" value={newModel} onChange={(e) => setNewModel(e.target.value)} />
              <button className="primary" type="submit">Cihaz Ekle & Komut Üret</button>
            </form>
          </div>

          <div className="step">
            <h4>2. Sunucu Adresi</h4>
            <div className="row">
              <span className="mono">{cleanBase}</span>
              <button type="button" onClick={() => setTab("settings")}>Ayarlardan Değiştir</button>
            </div>
            {isLocalhost && (
              <div className="warn">
                Uyarı: Telefon 127.0.0.1 adresine erişemez. Ayarlar sekmesinden VPS alan adınızı (ör. https://cihaz.atolyehanem.com) veya yerel Wi-Fi IP'nizi kaydedin.
              </div>
            )}
          </div>

          <div className="step">
            <h4>3. Gerekli Uygulama ve Araçlar</h4>
            <div className="tools-grid">
              <div className="tool-item">
                <strong>Termux (Android — Zorunlu)</strong>
                <div className="muted">Telefon ajanını çalıştırır. Google Play yerine F-Droid veya GitHub APK kurun.</div>
                <div style={{ marginTop: 4 }}>
                  <a href="https://f-droid.org/packages/com.termux/" target="_blank" rel="noreferrer">F-Droid</a>{" · "}
                  <a href="https://github.com/termux/termux-app/releases" target="_blank" rel="noreferrer">GitHub APK</a>
                </div>
              </div>
              <div className="tool-item">
                <strong>MetaTrader 5 (Android)</strong>
                <div className="muted">MT5 becerisi için telefonda kurulu ve hesabınız açık olmalı.</div>
                <div style={{ marginTop: 4 }}>
                  <a href="https://play.google.com/store/apps/details?id=net.metaquotes.metatrader5" target="_blank" rel="noreferrer">Google Play</a>
                </div>
              </div>
              <div className="tool-item">
                <strong>Android Platform Tools / ADB (Opsiyonel)</strong>
                <div className="muted">Yalnız Android 10'da USB ile tek seferlik <code>adb tcpip 5555</code> için gerekir.</div>
                <div style={{ marginTop: 4 }}>
                  <a href="https://developer.android.com/tools/releases/platform-tools" target="_blank" rel="noreferrer">Google Resmi İndirme</a>
                </div>
              </div>
              <div className="tool-item">
                <strong>Cloudflare Tunnel (Opsiyonel)</strong>
                <div className="muted">VPS olmadan yerel bilgisayarı geçici HTTPS/WSS ile telefona açmak için.</div>
                <div style={{ marginTop: 4 }}>
                  <a href="https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/" target="_blank" rel="noreferrer">cloudflared İndir</a>
                </div>
              </div>
            </div>
          </div>

          <div className="step">
            <h4>4. Telefonda Yapılması Gereken Ayarlar (Tek Seferlik)</h4>
            <ol className="guide-list">
              <li><strong>Geliştirici Seçenekleri:</strong> <em>Ayarlar → Telefon Hakkında → Yazılım Bilgileri → Yapım Numarası</em> üzerine <strong>7 kez</strong> dokunun.</li>
              <li><strong>Hata Ayıklama:</strong> <em>Geliştirici Seçenekleri</em> içinden <strong>USB Hata Ayıklama</strong> ve (Android 11+) <strong>Kablosuz Hata Ayıklama</strong> açın.</li>
              <li><strong>Pil Koruması:</strong> <em>Uygulamalar → Termux → Pil → <strong>Kısıtlanmamış</strong></em> seçin. Samsung'da <em>Asla uyutulmayan uygulamalar</em> listesine Termux ve MT5 ekleyin.</li>
              <li><strong>Ekran Kilidi:</strong> Uzaktan uyandırma (<code>WAKE</code>) için kilit türünü <strong>Yok / Kaydır</strong> yapın, <em>Şarj olurken uyanık kal</em> seçeneğini açın.</li>
            </ol>
            <details className="guide">
              <summary>Yerel ADB Bağlantısı Komutları (Android 11+ Kablosuz / Android 10 USB)</summary>
              <ol className="guide-list">
                <li><strong>Android 11+ (Bilgisayarsız):</strong> Termux ve <em>Kablosuz Hata Ayıklama</em> ekranını bölünmüş ekranda açın, eşleme koduyla bağlayın:
                  <CmdBox text="pkg install -y android-tools && adb pair 127.0.0.1:ESLESME_PORTU && adb connect 127.0.0.1:BAGLANTI_PORTU" />
                </li>
                <li><strong>Android 10 (USB 5555):</strong> Bilgisayarda 1 kez <code>adb tcpip 5555</code>, ardından Termux'ta:
                  <CmdBox text="pkg install -y android-tools && adb connect 127.0.0.1:5555" />
                </li>
                <li><strong>Doğrulama:</strong> <code>adb devices</code> çıktısında <code>device</code> yazıyorsa hazırsınız.</li>
              </ol>
            </details>
          </div>

          <div className="step">
            <h4>5. Tek-Satır Kurulum Komutu (Termux'a Yapıştırın)</h4>
            {setupDevice ? (
              <>
                <div className="muted" style={{ fontSize: 12 }}>Cihaz: <strong className="mono">{setupDevice.serial}</strong></div>
                <CmdBox text={installCmd} />
                <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>İleride arka planda tekrar başlatmak için:</div>
                <CmdBox text="cd ~/dg_agent && nohup ./start.sh > agent.log 2>&1 &" />
              </>
            ) : (
              <div className="muted">Önce 1. adımdan yeni cihaz ekleyin veya Cihazlar sekmesinden "Kurulum"a tıklayın.</div>
            )}
          </div>

          {setupDevice && (
            <div className="step" style={{ marginBottom: 0 }}>
              <h4>6. Bağlantı Doğrulama</h4>
              <div className="row">
                <span className={`badge ${setupStatus?.online ? "on" : "off"}`}>
                  {setupStatus?.online ? `Bağlandı (pil: %${setupStatus.battery ?? "?"})` : "Bağlantı bekleniyor..."}
                </span>
                <button onClick={loadDevices}>Bağlantıyı Kontrol Et</button>
                {setupStatus?.online && (
                  <button className="primary" onClick={() => { setSelected(setupDevice.serial); setTab("screen"); }}>
                    Canlı Ekrana Geç
                  </button>
                )}
              </div>
            </div>
          )}

          <details className="guide" style={{ marginTop: 14 }}>
            <summary>Kurulumda Hata Alırsanız (Sık Karşılaşılan Termux Sorunları)</summary>
            <ol className="guide-list">
              <li>
                <strong>"Some index files failed to download" hatası:</strong> Termux depo aynası yanıt vermiyordur veya Google Play sürümü kuruludur. Önce ayna değiştirip tekrar deneyin:
                <CmdBox text="termux-change-repo" />
                <div className="muted" style={{ fontSize: 12 }}>Menüden farklı bir ayna (ör. Grimler / Cloudflare) seçin. Hâlâ hata veriyorsa Termux'u kaldırıp yukarıdaki GitHub APK / F-Droid sürümünü kurun.</div>
              </li>
              <li>
                <strong>"ADB hedefi yanıt vermedi" / cihaz offline görünüyorsa:</strong> Termux'ta yerel ADB bağlantısını kontrol edin:
                <CmdBox text="adb connect 127.0.0.1:5555 && adb devices" />
              </li>
              <li>
                <strong>Ajan durduysa veya log görmek için:</strong>
                <CmdBox text="cd ~/dg_agent && ./start.sh" />
              </li>
            </ol>
          </details>
        </div>
      )}

      {/* ---- 3. CANLI EKRAN & GÖRSEL KALİBRASYON ---- */}
      {tab === "screen" && (
        <div className="screen-grid">
          <div className="card">
            <h3 style={{ marginTop: 0 }}>Canlı Ekran</h3>
            <p className="page-desc">
              {screenMode === "control"
                ? "Kontrol Modu: Görüntüye tıkladığınızda telefona doğrudan dokunma (TAP) gönderilir."
                : "Kalibrasyon Modu: Sağdan hedef butonu seçin ve ekran görüntüsünde o butonun üzerine tıklayın — koordinat otomatik kaydedilir."}
            </p>
            <div className="row" style={{ marginBottom: 10 }}>
              <select style={{ maxWidth: 200 }} value={selected} onChange={(e) => setSelected(e.target.value)}>
                {devices.map((d) => <option key={d.serial} value={d.serial}>{d.serial} ({d.online ? "online" : "offline"})</option>)}
              </select>
              <button className={screenMode === "control" ? "active" : ""} onClick={() => setScreenMode("control")}>Kontrol Modu</button>
              <button className={screenMode === "calibrate" ? "active" : ""} onClick={() => setScreenMode("calibrate")}>Görsel Kalibrasyon</button>
              <button className="primary" onClick={refreshShot}>Ekranı Yenile</button>
            </div>
            <div className="row" style={{ marginBottom: 10 }}>
              <button onClick={pingDevice}>ADB / PING Testi</button>
              <button onClick={() => sendCmd("WAKE")}>Uyandır</button>
              <button onClick={() => sendCmd("LAUNCH_APP", { package: "net.metaquotes.metatrader5" })}>MT5 Aç</button>
              <button onClick={() => sendCmd("KEY_HOME")}>Ana Ekran</button>
              <button onClick={() => sendCmd("KEY_BACK")}>Geri</button>
              <button onClick={() => sendCmd("DISMISS_KEYBOARD")}>Klavyeyi Kapat</button>
            </div>
            <div className="row" style={{ marginBottom: 12 }}>
              <input style={{ maxWidth: 240 }} placeholder="Telefona yazılacak metin (ör. 0.10)" value={typeText} onChange={(e) => setTypeText(e.target.value)} />
              <button onClick={() => { if (typeText) sendCmd("TYPE", { text: typeText }); }}>Yaz</button>
              <button onClick={() => { if (typeText) sendCmd("CLEAR_AND_TYPE", { text: typeText }); }}>Sil & Yaz</button>
            </div>

            {shotUrl ? (
              <div className="screen-wrap">
                <img src={shotUrl} alt="Cihaz ekranı" className="screen-img" onClick={onScreenClick} />
              </div>
            ) : (
              <div className="muted">Ekran görüntüsü almak için "Ekranı Yenile"ye tıklayın.</div>
            )}
          </div>

          <div className="card">
            <h3 style={{ marginTop: 0 }}>Görsel Kalibrasyon (Kodsuz)</h3>
            <p className="page-desc">Her uygulama (MT5 veya gelecekte ekleyeceğiniz başka bir uygulama) kendi koordinat profilini ayrı saklar.</p>
            <div className="row" style={{ marginBottom: 10 }}>
              <select style={{ maxWidth: 180 }} value={calSkill} onChange={(e) => setCalSkill(e.target.value)}>
                {(sysSettings?.skills || ["mt5"]).map((s) => <option key={s} value={s}>{s}</option>)}
              </select>
              <select style={{ maxWidth: 220 }} value={calKey} onChange={(e) => setCalKey(e.target.value)}>
                {(CALIBRATION_PRESETS[calSkill] || []).map((p) => (
                  <option key={p.key} value={p.key}>{p.label} ({p.key})</option>
                ))}
                <option value="__custom__">+ Özel buton adı...</option>
              </select>
            </div>
            {calKey === "__custom__" && (
              <input style={{ marginBottom: 10 }} placeholder="Özel buton adı (ör. send_btn)" value={customCalKey} onChange={(e) => setCustomCalKey(e.target.value)} />
            )}

            <div className="muted" style={{ fontSize: 12, marginBottom: 8 }}>
              Kayıtlı koordinatlar (<span className="mono">{selected || "—"} / {calSkill}</span>):
            </div>
            <table>
              <thead><tr><th>Buton</th><th>X</th><th>Y</th></tr></thead>
              <tbody>
                {Object.keys(currentCoords).length === 0 ? (
                  <tr><td colSpan={3} className="muted">Henüz koordinat yok. "Görsel Kalibrasyon" modunu seçip ekranda butona tıklayın.</td></tr>
                ) : (
                  Object.entries(currentCoords).map(([k, v]: [string, any]) => (
                    <tr key={k}><td className="mono">{k}</td><td className="mono">{v?.x}</td><td className="mono">{v?.y}</td></tr>
                  ))
                )}
              </tbody>
            </table>

            <details className="guide" style={{ marginTop: 14 }}>
              <summary>Gelişmiş: Ham Profil JSON Düzenleyici</summary>
              <form onSubmit={saveProfileJson} style={{ marginTop: 8 }}>
                <textarea rows={6} className="mono" value={profJson} onChange={(e) => setProfJson(e.target.value)} />
                <div style={{ marginTop: 8 }}><button className="primary" type="submit">JSON Kaydet</button></div>
              </form>
            </details>
          </div>
        </div>
      )}

      {/* ---- 4. HESAPLAR & TEK TIKLA 8 ADIM TEST ---- */}
      {tab === "accounts" && (
        <div className="grid2">
          <div className="card">
            <h3 style={{ marginTop: 0 }}>MT5 Hesapları ve Güvenlik Limitleri</h3>
            <p className="page-desc">İstemci proje hatalı sinyal gönderse bile burada tanımladığınız Maks. Lot ve Günlük Emir sınırı köprüde kesin olarak engellenir.</p>
            <form onSubmit={addAccount} style={{ marginBottom: 14 }}>
              <div className="row" style={{ marginBottom: 8 }}>
                <select style={{ maxWidth: 180 }} value={selected} onChange={(e) => setSelected(e.target.value)}>
                  {devices.map((d) => <option key={d.serial} value={d.serial}>{d.serial}</option>)}
                </select>
                <input style={{ maxWidth: 160 }} placeholder="Etiket (ör. Demo)" value={accLabel} onChange={(e) => setAccLabel(e.target.value)} required />
                <input style={{ maxWidth: 150 }} placeholder="Hesap No (Login)" value={accLogin} onChange={(e) => setAccLogin(e.target.value)} required />
              </div>
              <div className="row">
                <input style={{ maxWidth: 180 }} placeholder="Sunucu (opsiyonel)" value={accServer} onChange={(e) => setAccServer(e.target.value)} />
                <input style={{ maxWidth: 110 }} type="number" step="0.01" placeholder="Maks. Lot" value={accMaxLot} onChange={(e) => setAccMaxLot(e.target.value)} title="Maksimum Lot" />
                <input style={{ maxWidth: 110 }} type="number" placeholder="Günlük Emir" value={accDailyMax} onChange={(e) => setAccDailyMax(e.target.value)} title="Günlük Maksimum Emir" />
                <button className="primary" type="submit">Hesap Ekle</button>
              </div>
            </form>
            <table>
              <thead><tr><th>Cihaz</th><th>Etiket / Login</th><th>Maks. Lot</th><th>Günlük</th><th></th></tr></thead>
              <tbody>
                {accounts.length === 0 ? (
                  <tr><td colSpan={5} className="muted">Kayıtlı hesap yok.</td></tr>
                ) : (
                  accounts.map((a) => (
                    <tr key={a.id}>
                      <td className="mono">{a.device_serial}</td>
                      <td>{a.label} <span className="muted mono">({a.login})</span></td>
                      <td className="mono">{a.max_lot}</td>
                      <td className="mono">{a.orders_today}/{a.daily_max_orders}</td>
                      <td><button className="danger" onClick={() => removeAccount(a.id)}>Sil</button></td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>

          <div className="card">
            <h3 style={{ marginTop: 0 }}>Tek Tıkla 8 Adımlı Deneme Testi</h3>
            <p className="page-desc">Emir göndermeden telefon bağlantısı, pil, profil, ekran görüntüsü, MT5 açılışı ve güvenlik kapılarını tek tıkla doğrulayın.</p>
            <div className="row" style={{ marginBottom: 12 }}>
              <select style={{ maxWidth: 200 }} value={selected} onChange={(e) => setSelected(e.target.value)}>
                {devices.map((d) => <option key={d.serial} value={d.serial}>{d.serial}</option>)}
              </select>
              <button className="primary" disabled={diagLoading || !selected} onClick={() => runDiagnostic(false)}>
                {diagLoading ? "Test Çalışıyor..." : "Canlı 8 Adım Testi"}
              </button>
              <button disabled={diagLoading || !selected} onClick={() => runDiagnostic(true)}>Dry-Run Test</button>
            </div>

            {diagResult && (
              <table>
                <thead><tr><th>#</th><th>Adım</th><th>Durum</th><th>Detay</th></tr></thead>
                <tbody>
                  {(diagResult.steps || []).map((s: any) => (
                    <tr key={s.step}>
                      <td className="mono">{s.step}</td>
                      <td>{s.title}</td>
                      <td><span className={`badge ${s.ok ? "on" : "err"}`}>{s.ok ? "OK" : "HATA"}</span></td>
                      <td className="mono muted">{s.detail}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </div>
      )}

      {/* ---- 5. API MERKEZİ (ANAHTARLAR + CANLI KOMUT REHBERİ) ---- */}
      {tab === "clients" && (() => {
        const sampleKey = createdKey?.api_key || "<API_ANAHTARINIZ>";
        const sampleSerial = selected || "galaxy_a11";
        const sampleAcc = apiAccountId || (accounts[0]?.id || "<MT5_HESAP_ID>");

        const apiExamples = [
          {
            title: "1. Cihazları ve Durumu Listele (online / pil / kira)",
            method: "GET",
            path: "/v1/devices",
            curl: `curl -sS "${cleanBase}/v1/devices" \\\n  -H "Authorization: Bearer ${sampleKey}"`,
            python: `gw.devices()`,
          },
          {
            title: "2. Cihazı Kirala (Emir/Komut Öncesi Zorunlu — Çift Emir Engeli)",
            method: "POST",
            path: `/v1/devices/${sampleSerial}/lease`,
            curl: `curl -sS -X POST "${cleanBase}/v1/devices/${sampleSerial}/lease" \\\n  -H "Authorization: Bearer ${sampleKey}" -H "Content-Type: application/json" \\\n  -d '{"ttl_s": 300}'`,
            python: `gw.lease("${sampleSerial}", ttl_s=300)`,
          },
          {
            title: "3. Cihazdan Ekran Görüntüsü Al (PNG)",
            method: "GET",
            path: `/v1/devices/${sampleSerial}/screenshot`,
            curl: `curl -sS "${cleanBase}/v1/devices/${sampleSerial}/screenshot" \\\n  -H "Authorization: Bearer ${sampleKey}" -o ekran.png`,
            python: `png_bytes = gw.screenshot("${sampleSerial}")`,
          },
          {
            title: "4. MT5 Bakiye / Açık Pozisyon Oku",
            method: "POST",
            path: `/v1/devices/${sampleSerial}/tasks`,
            curl: `curl -sS -X POST "${cleanBase}/v1/devices/${sampleSerial}/tasks" \\\n  -H "Authorization: Bearer ${sampleKey}" -H "Content-Type: application/json" \\\n  -d '{"skill":"mt5","action":"read_positions","params":{"account_id":"${sampleAcc}"}}'`,
            python: `t = gw.create_task("${sampleSerial}", "mt5", "read_positions", {"account_id": "${sampleAcc}"})\nres = gw.wait_task(t["task_id"])`,
          },
          {
            title: "5. MT5 Emir Aç (open_order — Önce dry_run:true ile test edin)",
            method: "POST",
            path: `/v1/devices/${sampleSerial}/tasks`,
            curl: `curl -sS -X POST "${cleanBase}/v1/devices/${sampleSerial}/tasks" \\\n  -H "Authorization: Bearer ${sampleKey}" -H "Content-Type: application/json" \\\n  -d '{"skill":"mt5","action":"open_order","idempotency_key":"mumcu-open-101","dry_run":true,"params":{"account_id":"${sampleAcc}","symbol":"XAUUSD","side":"BUY","lot":0.05,"sl":2640.0,"tp":2680.0}}'`,
            python: `t = gw.create_task(\n    "${sampleSerial}", "mt5", "open_order",\n    {"account_id": "${sampleAcc}", "symbol": "XAUUSD", "side": "BUY", "lot": 0.05, "sl": 2640.0, "tp": 2680.0},\n    idempotency_key="mumcu-open-101",\n    dry_run=True,\n)\nres = gw.wait_task(t["task_id"])`,
          },
          {
            title: "6. MT5 Pozisyon Kapat (close_position — Eşleşme yoksa dokunmaz)",
            method: "POST",
            path: `/v1/devices/${sampleSerial}/tasks`,
            curl: `curl -sS -X POST "${cleanBase}/v1/devices/${sampleSerial}/tasks" \\\n  -H "Authorization: Bearer ${sampleKey}" -H "Content-Type: application/json" \\\n  -d '{"skill":"mt5","action":"close_position","idempotency_key":"mumcu-close-101","dry_run":true,"params":{"account_id":"${sampleAcc}","symbol":"XAUUSD","side":"BUY","lot":0.05}}'`,
            python: `t = gw.create_task(\n    "${sampleSerial}", "mt5", "close_position",\n    {"account_id": "${sampleAcc}", "symbol": "XAUUSD", "side": "BUY", "lot": 0.05},\n    idempotency_key="mumcu-close-101",\n    dry_run=True,\n)\nres = gw.wait_task(t["task_id"])`,
          },
          {
            title: "7. Görev Durumu Sorgula & Acil Durdurma (Kill-Switch)",
            method: "GET / POST",
            path: "/v1/tasks/{task_id} · /v1/kill-switch",
            curl: `curl -sS "${cleanBase}/v1/tasks/<TASK_ID>" -H "Authorization: Bearer ${sampleKey}"\n# Acil durdurma:\ncurl -sS -X POST "${cleanBase}/v1/kill-switch" -H "Authorization: Bearer ${sampleKey}" -H "Content-Type: application/json" -d '{"active":true,"scope":"client"}'`,
            python: `gw.get_task("<TASK_ID>")\ngw.kill_switch(True)  # Acil durdurma`,
          },
        ];

        const mumcuEnvSnippet = [
          `DG_ENABLED=false`,
          `DG_DRY_RUN=true`,
          `DG_BASE_URL=${cleanBase}`,
          `DG_API_KEY=${sampleKey}`,
          `DG_DEVICE_SERIAL=${sampleSerial}`,
          `DG_ACCOUNT_ID=${sampleAcc}`,
          createdKey?.webhook_secret ? `DG_WEBHOOK_SECRET=${createdKey.webhook_secret}` : `# DG_WEBHOOK_SECRET=<webhook kullanacaksanız>`,
        ].join("\n");

        return (
          <>
            {/* 1. API Anahtarı Ekle / Sil */}
            <div className="card">
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                <h3 style={{ margin: 0 }}>API Anahtarları (İstemci Projeler)</h3>
                <div className="row">
                  <a href="/v1/sdk/python" download="device_gateway_client.py"><button type="button">Python SDK İndir</button></a>
                  <a href="/docs" target="_blank" rel="noreferrer"><button type="button">Swagger / OpenAPI</button></a>
                </div>
              </div>
              <p className="page-desc">
                Mumcu, Lot veya yeni bir otomasyon projesinin bu servise erişmesi için proje başına kapsamlı API anahtarı oluşturun veya iptal edin.
              </p>

              <form onSubmit={addClient} style={{ marginBottom: 14 }}>
                <div className="row" style={{ marginBottom: 8 }}>
                  <input style={{ maxWidth: 180 }} placeholder="Proje adı (ör. mumcu)" value={cliName} onChange={(e) => setCliName(e.target.value)} required />
                  <select style={{ maxWidth: 190 }} value={cliDeviceScope} onChange={(e) => setCliDeviceScope(e.target.value)} title="İzinli cihaz">
                    <option value="*">Tüm cihazlar (*)</option>
                    {devices.map((d) => <option key={d.serial} value={d.serial}>Yalnız: {d.serial}</option>)}
                  </select>
                  <input style={{ maxWidth: 320 }} placeholder="Webhook URL (opsiyonel, ör. https://mumcu.../webhook)" value={cliWebhook} onChange={(e) => setCliWebhook(e.target.value)} />
                  <button className="primary" type="submit">API Anahtarı Üret</button>
                </div>
                <div className="row">
                  {[
                    { id: "devices:view", label: "Cihazları Gör (devices:view)" },
                    { id: "devices:control", label: "Kirala & Kontrol (devices:control)" },
                    { id: "tasks:mt5", label: "MT5 Görevleri (tasks:mt5)" },
                    { id: "tasks:echo", label: "Echo Test (tasks:echo)" },
                  ].map((sc) => (
                    <label className="chk" key={sc.id}>
                      <input type="checkbox" checked={cliScopes.includes(sc.id)} onChange={() => toggleScope(sc.id)} />
                      {sc.label}
                    </label>
                  ))}
                </div>
              </form>

              {createdKey && (
                <div className="card" style={{ background: "var(--surface-2)" }}>
                  <strong>{createdKey.name} — Yeni API Anahtarı (güvenlik gereği yalnızca bir kez gösterilir):</strong>
                  <CmdBox text={createdKey.api_key} />
                  {createdKey.webhook_secret && (
                    <>
                      <div className="muted" style={{ fontSize: 12, marginTop: 8 }}>Webhook HMAC İmza Anahtarı (<code>X-DG-Signature</code> doğrulaması için):</div>
                      <CmdBox text={createdKey.webhook_secret} />
                    </>
                  )}
                </div>
              )}

              <div className="table-wrap">
                <table>
                  <thead><tr><th>Proje</th><th>İzinli Cihaz</th><th>Kapsamlar</th><th>Webhook</th><th>Oluşturulma</th><th></th></tr></thead>
                  <tbody>
                    {clients.length === 0 ? (
                      <tr><td colSpan={6} className="muted">Henüz API anahtarı yok. Yukarıdan "mumcu" için ilk anahtarınızı üretin.</td></tr>
                    ) : (
                      clients.map((c) => (
                        <tr key={c.id}>
                          <td><strong>{c.name}</strong></td>
                          <td className="mono">{(c.allowed_devices || ["*"]).join(", ")}</td>
                          <td className="mono">{(c.scopes || []).join(", ")}</td>
                          <td className="mono muted">{c.webhook_url || "—"}</td>
                          <td className="mono muted">{c.created_at}</td>
                          <td><button className="danger" onClick={() => removeClient(c.id, c.name)}>Sil / İptal</button></td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>

            {/* 2. Mumcu / İstemci .env Ayar Paketi */}
            <div className="card">
              <h3 style={{ marginTop: 0 }}>Mumcu-v2 Bağlantı Bilgileri (.env Şablonu)</h3>
              <p className="page-desc">
                Aşağıdaki cihaz ve hesap seçimini yaptığınızda hem Mumcu <code>.env</code> bloğu hem de tüm API örnekleri gerçek kimliklerinizle otomatik doldurulur.
              </p>
              <div className="row" style={{ marginBottom: 10 }}>
                <select style={{ maxWidth: 200 }} value={selected} onChange={(e) => setSelected(e.target.value)}>
                  {devices.length === 0 ? <option value="">Cihaz yok</option> : devices.map((d) => <option key={d.serial} value={d.serial}>Cihaz: {d.serial}</option>)}
                </select>
                <select style={{ maxWidth: 240 }} value={apiAccountId} onChange={(e) => setApiAccountId(e.target.value)}>
                  {accounts.length === 0 ? <option value="">MT5 hesabı yok</option> : accounts.map((a) => <option key={a.id} value={a.id}>Hesap: {a.label} ({a.id})</option>)}
                </select>
              </div>
              <CmdBox text={mumcuEnvSnippet} />
            </div>

            {/* 3. Canlı API Komutları Rehberi */}
            <div className="card">
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
                <div>
                  <h3 style={{ margin: 0 }}>API Komut Rehberi (Emir Gönderme & Bilgi Alma)</h3>
                  <div className="muted" style={{ fontSize: 12 }}>Taban adres: <span className="mono">{cleanBase}/v1</span> · Kimlik: <span className="mono">Authorization: Bearer &lt;api_key&gt;</span></div>
                </div>
                <div className="row">
                  <button className={apiLang === "curl" ? "active" : ""} onClick={() => setApiLang("curl")}>cURL</button>
                  <button className={apiLang === "python" ? "active" : ""} onClick={() => setApiLang("python")}>Python SDK</button>
                </div>
              </div>

              {apiLang === "python" && (
                <div className="step">
                  <h4>0. Python SDK Kurulumu (Tek Dosya — yalnız httpx)</h4>
                  <CmdBox text={`curl -sSL "${cleanBase}/v1/sdk/python" -o device_gateway_client.py\n\nfrom device_gateway_client import DeviceGatewayClient\ngw = DeviceGatewayClient("${cleanBase}", "${sampleKey}")`} />
                </div>
              )}

              {apiExamples.map((ex) => (
                <div className="step" key={ex.title}>
                  <h4>
                    {ex.title}{" "}
                    <span className="mono muted" style={{ fontWeight: 400 }}>({ex.method} {ex.path})</span>
                  </h4>
                  <CmdBox text={apiLang === "curl" ? ex.curl : ex.python} />
                </div>
              ))}
            </div>
          </>
        );
      })()}

      {/* ---- 6. DENETİM ---- */}
      {tab === "audit" && (
        <div className="card">
          <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
            <strong>Denetim Kayıtları (Son 100 İşlem)</strong>
            <button onClick={loadAudit}>Yenile</button>
          </div>
          <table>
            <thead><tr><th>Zaman</th><th>Kim</th><th>Cihaz</th><th>İşlem</th><th>Sonuç</th><th>Süre</th></tr></thead>
            <tbody>
              {audit.map((a) => (
                <tr key={a.id}>
                  <td className="mono muted">{a.ts}</td>
                  <td className="mono">{a.actor}</td>
                  <td className="mono">{a.device_serial || "—"}</td>
                  <td className="mono">{a.action}</td>
                  <td><span className={`badge ${a.ok ? "on" : "err"}`}>{a.ok ? "ok" : a.error || "hata"}</span></td>
                  <td className="mono">{a.duration_ms != null ? `${a.duration_ms}ms` : "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* ---- 7. AYARLAR ---- */}
      {tab === "settings" && (
        <>
          <div className="card">
            <h3 style={{ marginTop: 0 }}>Genel Ayarlar</h3>
            <form onSubmit={savePublicUrl} style={{ marginBottom: 18 }}>
              <label className="muted" style={{ display: "block", marginBottom: 6 }}>
                Kanonik Proje URL'si (VPS alan adı veya yerel IP — tüm kurulum betikleri, WSS bağlantısı ve güncelleme adresleri tek merkezden güncellenir)
              </label>
              <div className="row">
                <input style={{ maxWidth: 420 }} value={publicUrl} onChange={(e) => setPublicUrl(e.target.value)} placeholder="https://cihaz.atolyehanem.com" required />
                <button className="primary" type="submit">Kaydet</button>
              </div>
              {sysSettings && (
                <div className="muted mono" style={{ marginTop: 8 }}>
                  Ajan WSS: {sysSettings.ws_url}<br />
                  Ajan İndirme: {sysSettings.public_url}/agent/v1/phone_agent.py
                </div>
              )}
            </form>

            <hr style={{ border: 0, borderTop: "1px solid var(--border)", margin: "16px 0" }} />

            <div className="row" style={{ justifyContent: "space-between" }}>
              <div>
                <strong>Global Acil Durdurma (Kill-Switch)</strong>
                <div className="muted" style={{ fontSize: 12 }}>Aktifken tüm istemci görevleri anında durdurulur/reddedilir.</div>
              </div>
              <button className={sysSettings?.global_kill_switch ? "danger" : ""} onClick={toggleKillSwitch}>
                {sysSettings?.global_kill_switch ? "AKTİF — Kapat" : "Pasif — Etkinleştir"}
              </button>
            </div>

            {sysSettings && (
              <div className="muted" style={{ marginTop: 16, fontSize: 12 }}>
                Yüklü uygulama becerileri: <span className="mono">{sysSettings.skills.join(", ")}</span> · Canlı emir modu:{" "}
                <strong className="mono">{sysSettings.allow_live_orders ? "AÇIK" : "KAPALI (yalnız dry-run)"}</strong>
              </div>
            )}
          </div>

          <div className="card">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
              <h3 style={{ margin: 0 }}>Uygulama Güncelleme (Doğrudan GitHub)</h3>
              <span className="mono muted">
                Sürüm: v{sysSettings?.version || "0.0.1"} ({sysSettings?.commit || "dev"})
              </span>
            </div>
            <p className="page-desc">
              Webhook gerekmeden doğrudan GitHub'daki son sürümü karşılaştırır; farklıysa eski dosyaları silip güncel paketi indirir ve uygulamayı yeniden başlatır.
            </p>

            <div className="row" style={{ marginBottom: 12 }}>
              <button disabled={updateBusy} onClick={checkUpdate}>
                {updateBusy ? "İşleniyor..." : "Güncellemeyi Kontrol Et"}
              </button>
              <button className="primary" disabled={updateBusy} onClick={() => applyGithubUpdate(false)}>
                GitHub'dan Şimdi Güncelle
              </button>
              <button disabled={updateBusy} onClick={() => applyGithubUpdate(true)} title="Aynı sürüm olsa bile GitHub'daki paketi yeniden indirir">
                Zorla Yenile
              </button>
            </div>

            {updateInfo && (
              <div className="card" style={{ background: "var(--surface-2)", marginBottom: 12 }}>
                <div className="row" style={{ justifyContent: "space-between" }}>
                  <span>
                    Çalışan: <strong className="mono">{updateInfo.current_commit}</strong>
                    {updateInfo.latest_commit && (
                      <> · GitHub Son: <strong className="mono">{updateInfo.latest_commit}</strong></>
                    )}
                  </span>
                  <span className={`badge ${updateInfo.update_available ? "err" : "on"}`}>
                    {updateInfo.update_available ? "Yeni Sürüm Var" : "Güncel"}
                  </span>
                </div>
                {updateInfo.latest_message && <div className="muted" style={{ fontSize: 12, marginTop: 6 }}>Son değişiklik: {updateInfo.latest_message}</div>}
                {updateInfo.note && <div className="warn">{updateInfo.note}</div>}
              </div>
            )}

            <details className="guide">
              <summary>Alternatif: Repo & Coolify Deploy Webhook Ayarları</summary>
              <form onSubmit={saveUpdateSettings} style={{ marginTop: 10 }}>
                <div className="row" style={{ marginBottom: 8 }}>
                  <input
                    style={{ maxWidth: 260 }}
                    value={githubRepo}
                    onChange={(e) => setGithubRepo(e.target.value)}
                    placeholder="oguzgokyar/device-gateway"
                    title="GitHub Repo"
                  />
                  <input
                    style={{ maxWidth: 420 }}
                    value={deployWebhook}
                    onChange={(e) => setDeployWebhook(e.target.value)}
                    placeholder={sysSettings?.deploy_webhook_configured ? "Coolify Webhook URL kayıtlı (değiştirmek için yenisini yazın)" : "Coolify Deploy Webhook URL (https://.../api/v1/deploy?uuid=...)"}
                  />
                </div>
                <div className="row">
                  <input
                    type="password"
                    style={{ maxWidth: 420 }}
                    value={deployToken}
                    onChange={(e) => setDeployToken(e.target.value)}
                    placeholder={sysSettings?.deploy_token_configured ? "Coolify API Token kayıtlı (değiştirmek için yenisini yazın)" : "Coolify API Token — Bearer (opsiyonel)"}
                  />
                  <button type="submit">Kaydet</button>
                  <button
                    type="button"
                    disabled={updateBusy || !sysSettings?.deploy_webhook_configured}
                    onClick={triggerCoolifyDeploy}
                  >
                    Coolify Webhook ile Güncelle
                  </button>
                </div>
              </form>
            </details>
          </div>

          <div className="card">
            <h3 style={{ marginTop: 0 }}>Yönetici Parolasını Değiştir</h3>
            <p className="page-desc">Parolanızı değiştirdiğinizde diğer tarayıcılardaki tüm açık oturumlar otomatik sonlandırılır.</p>
            <form onSubmit={changePassword}>
              <div className="row">
                <input
                  type="password"
                  style={{ maxWidth: 220 }}
                  value={curPw}
                  onChange={(e) => setCurPw(e.target.value)}
                  placeholder="Mevcut parola"
                  required
                />
                <input
                  type="password"
                  style={{ maxWidth: 220 }}
                  value={newPw}
                  onChange={(e) => setNewPw(e.target.value)}
                  placeholder="Yeni parola (en az 8 karakter)"
                  required
                />
                <input
                  type="password"
                  style={{ maxWidth: 220 }}
                  value={newPw2}
                  onChange={(e) => setNewPw2(e.target.value)}
                  placeholder="Yeni parola (tekrar)"
                  required
                />
                <button className="primary" type="submit">Parolayı Güncelle</button>
              </div>
            </form>
          </div>
        </>
      )}
        </main>
      </div>
    </div>
  );
}
