import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { ConfirmModal } from "../components/ui";
import { devicesRes } from "../lib/resources";
import type { Device, ScanItem } from "../types";
import AccountsCard from "./devices/AccountsCard";

export default function Devices() {
  const devices: Device[] = devicesRes.use().data || [];
  const [scanned, setScanned] = useState<ScanItem[]>([]);
  const [scanning, setScanning] = useState(false);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [screenUrl, setScreenUrl] = useState<string | null>(null);
  const [calibratingKey, setCalibratingKey] = useState<string>("new_order_screen.buy_button");
  const [calibLog, setCalibLog] = useState<string>("");
  const [deviceProfile, setDeviceProfile] = useState<any>(null);
  const [savingProfile, setSavingProfile] = useState(false);
  const [calibratingKb, setCalibratingKb] = useState(false);
  const [testingKb, setTestingKb] = useState(false);
  const [kbMsg, setKbMsg] = useState("");
  const [isEditingKb, setIsEditingKb] = useState(false);
  const [aoaStatus, setAoaStatus] = useState<string>("");
  const [copiedOneLiner, setCopiedOneLiner] = useState(false);
  const [closing, setClosing] = useState(false);
  const [closeMsg, setCloseMsg] = useState("");
  const [screenLoading, setScreenLoading] = useState(false);
  const [screenError, setScreenError] = useState("");
  const [runningDiag, setRunningDiag] = useState(false);
  const [diagResult, setDiagResult] = useState<import("../types").DiagnosticResult | null>(null);
  const [showDiagModal, setShowDiagModal] = useState(false);
  const [askClose, setAskClose] = useState(false);
  const [askDelete, setAskDelete] = useState<Device | null>(null);

  const [hasAgentToken, setHasAgentToken] = useState(false);
  const [copyError, setCopyError] = useState("");

  useEffect(() => {
    api.getEnvironment().then((e) => setHasAgentToken(!!e.has_agent_token)).catch(() => setHasAgentToken(false));
  }, []);

  // The token never reaches the page state: the full command is fetched from the server only on copy.
  const maskedOneLinerCmd = `curl -sSL "${location.origin}/api/agent/install.sh?token=••••••••" | bash`;

  const copyOneLinerCmd = async () => {
    setCopyError("");
    try {
      const { command } = await api.getAgentCommand();
      await navigator.clipboard.writeText(command);
      setCopiedOneLiner(true);
      setTimeout(() => setCopiedOneLiner(false), 1800);
    } catch (e) {
      const status = (e as { status?: number })?.status;
      setCopyError(status === 409 ? "Ajan token'ı tanımlı değil (Ayarlar › Cihaz/Ajan)." : "Komut kopyalanamadı.");
    }
  };

  const handleClosePosition = async () => {
    if (selectedId === null) return;
    setAskClose(false);
    setClosing(true);
    setCloseMsg("Kapatma emri gönderiliyor...");
    try {
      const res = await api.closeDevicePosition(selectedId);
      setCloseMsg(`✓ ${res.message}`);
      setTimeout(refreshScreen, 1500);
    } catch (e: any) {
      setCloseMsg(`Hata: ${e?.message || e}`);
    } finally {
      setClosing(false);
    }
  };

  const handleRunDiagnostic = async () => {
    if (selectedId === null) return;
    setRunningDiag(true);
    setShowDiagModal(true);
    setDiagResult(null);
    try {
      const res = await api.runDeviceDiagnostic(selectedId);
      setDiagResult(res);
      setTimeout(refreshScreen, 1200);
    } catch (e: any) {
      setDiagResult({
        ok: false,
        device_id: selectedId,
        device_name: "Cihaz",
        total_duration_ms: 0,
        steps: [
          {
            step: 1,
            title: "Simülasyon Hatası",
            ok: false,
            duration_ms: 0,
            detail: e?.message || String(e),
          },
        ],
        message: e?.message || String(e),
      });
    } finally {
      setRunningDiag(false);
    }
  };

  const imgRef = useRef<HTMLImageElement>(null);

  // Device list comes from the shared resource (kept fresh by the devices_changed WS event).
  const load = () => {
    devicesRes.reload();
  };

  useEffect(() => {
    if (devices.length > 0 && selectedId === null) setSelectedId(devices[0].id);
  }, [devices, selectedId]);

  const loadProfile = (id: number) => {
    api.getDeviceProfile(id).then(setDeviceProfile).catch(() => {});
  };

  useEffect(() => {
    // The screenshot uses the phone (screencap), so it is taken only on "Kare Yakala", never automatically.
    if (selectedId !== null) {
      loadProfile(selectedId);
      setScreenUrl(null);
      setScreenError("");
    }
  }, [selectedId]);

  const handleSaveProfile = async () => {
    if (selectedId === null || !deviceProfile) return;
    setSavingProfile(true);
    setKbMsg("Profil kaydediliyor...");
    try {
      await api.updateDeviceProfile(selectedId, deviceProfile);
      setKbMsg("✓ Profil başarıyla kaydedildi.");
      setTimeout(() => setKbMsg(""), 3000);
    } catch (e: any) {
      setKbMsg(`Hata: ${e?.message || e}`);
    } finally {
      setSavingProfile(false);
    }
  };

  const handleAutoCalibrateKeyboard = async () => {
    if (selectedId === null) return;
    setCalibratingKb(true);
    setKbMsg("Telefonda klavye taranıyor ve öğreniliyor...");
    try {
      const res = await api.calibrateDeviceKeyboard(selectedId);
      setDeviceProfile(res.profile || res);
      setKbMsg("✓ Klavye tuşları ve yükseltilmiş butonlar başarıyla öğrenildi!");
      setTimeout(refreshScreen, 1000);
    } catch (e: any) {
      setKbMsg(`Hata: ${e?.message || e}`);
    } finally {
      setCalibratingKb(false);
    }
  };

  const handleTestKeypad = async () => {
    if (selectedId === null) return;
    setTestingKb(true);
    setKbMsg("Telefonda örnek değer (3550.00) tuşlanıyor...");
    try {
      await api.testDeviceKeypad(selectedId, "3550.00");
      setKbMsg("✓ Tuş takımı testi tamamlandı!");
      setTimeout(refreshScreen, 1200);
    } catch (e: any) {
      setKbMsg(`Hata: ${e?.message || e}`);
    } finally {
      setTestingKb(false);
    }
  };

  const handleScan = async () => {
    setScanning(true);
    try {
      const items = await api.scanDevices();
      setScanned(items);
    } finally {
      setScanning(false);
    }
  };

  const handleAdd = async (it: ScanItem) => {
    await api.addDevice({
      // Name from the scan data only (no hard-coded model names); it can be renamed later.
      name: [it.vendor !== "Unknown" ? it.vendor : "Android", it.serial ? `(${it.serial})` : ""].join(" ").trim(),
      serial: it.serial,
      usb_vid: it.usb_vid || "04e8",
      usb_pid: it.usb_pid || "6860",
    });
    load();
  };

  const refreshScreen = async () => {
    if (selectedId === null) return;
    setScreenLoading(true);
    setScreenError("");
    try {
      const res = await fetch(`/api/devices/${selectedId}/screenshot?t=${Date.now()}`);
      if (!res.ok) {
        const errJson = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
        throw new Error(errJson.detail || `Hata: HTTP ${res.status}`);
      }
      const blob = await res.blob();
      setScreenUrl(URL.createObjectURL(blob));
    } catch (e: any) {
      setScreenError(e?.message || String(e));
    } finally {
      setScreenLoading(false);
    }
  };

  const runAoaTest = async () => {
    if (selectedId === null) return;
    setAoaStatus("Test gönderiliyor...");
    try {
      const res = await api.testAoa(selectedId);
      setAoaStatus(`AOA v${res.aoa_version} OK (Merkeze dokunuldu)`);
      load();
    } catch (err: unknown) {
      setAoaStatus(`Hata: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  const handleImageClick = async (e: React.MouseEvent<HTMLImageElement>) => {
    if (!imgRef.current || selectedId === null) return;
    const rect = imgRef.current.getBoundingClientRect();
    const x = Math.round(((e.clientX - rect.left) / rect.width) * 720);
    const y = Math.round(((e.clientY - rect.top) / rect.height) * 1560);
    setCalibLog(`Kaydediliyor: ${calibratingKey} -> (${x}, ${y})...`);
    try {
      await api.calibrate(selectedId, calibratingKey, x, y);
      setCalibLog(`Kaydedildi: ${calibratingKey} -> (${x}, ${y})`);
    } catch (err: unknown) {
      setCalibLog(`Hata: ${err instanceof Error ? err.message : String(err)}`);
    }
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
      {/* Left: Device inventory and USB Scan */}
      <div className="lg:col-span-7 space-y-4">
        {/* Termux One-Liner Setup & APK Download Box */}
        <div className="p-3.5 bg-zinc-900/60 border border-emerald-500/30 rounded-lg space-y-2.5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
              <span className="text-xs font-semibold text-emerald-400">Telefon Ekleme (Termux Tek Satırlık Kod)</span>
            </div>
            <button
              onClick={copyOneLinerCmd}
              className="px-2.5 py-1 bg-emerald-600 hover:bg-emerald-500 text-zinc-950 text-[11px] font-bold rounded transition"
            >
              {copiedOneLiner ? "Kopyalandı! ✓" : "Tek Tık Kopyala"}
            </button>
          </div>
          <p className="text-[11px] text-zinc-400">
            Android telefonda Termux açıp bu komutu yapıştırın. Python, ADB, tünel ve arka plan koruması otomatik kurulup cihaz buraya bağlanır:
          </p>
          <pre className="text-[11px] text-emerald-400 font-mono bg-zinc-950 p-2 rounded border border-zinc-800 overflow-x-auto whitespace-pre-wrap break-all">
            {hasAgentToken ? maskedOneLinerCmd : "Ajan token'ı ayarlanmamış (Ayarlar › Cihaz/Ajan)."}
          </pre>
          {copyError && <p className="text-[11px] text-rose-400">{copyError}</p>}

          {/* Termux APK Download Bar */}
          <div className="pt-2 border-t border-zinc-800/80 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-1.5 text-[11px] text-zinc-400">
              <span className="text-zinc-500">📥 Telefonda Termux yok mu?</span>
            </div>
            <div className="flex items-center gap-2">
              <a
                href="https://github.com/termux/termux-app/releases/download/v0.118.3/termux-app_v0.118.3%2Bgithub-debug_universal.apk"
                target="_blank"
                rel="noreferrer"
                className="px-2.5 py-1 bg-zinc-800 hover:bg-zinc-700 text-cyan-400 text-[11px] font-semibold rounded border border-cyan-500/30 transition flex items-center gap-1"
                title="Doğrudan Evrensel APK İndir"
              >
                <span>📦 Termux APK Direkt İndir (Universal)</span>
              </a>
              <a
                href="https://f-droid.org/packages/com.termux/"
                target="_blank"
                rel="noreferrer"
                className="px-2.5 py-1 bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-[11px] font-medium rounded border border-zinc-700 transition"
              >
                <span>F-Droid</span>
              </a>
            </div>
          </div>
          <div className="text-[10px] text-amber-400/90 flex items-center gap-1">
            <span>⚠️</span>
            <span>Google Play Store sürümü paket yükleyemez; mutlaka yukarıdaki resmi GitHub veya F-Droid APK'sını kurun.</span>
          </div>
        </div>

        <div className="flex items-center justify-between pt-1">
          <div className="text-xs uppercase font-semibold text-zinc-400">Bağlı Cihaz Envanteri</div>
          <button
            onClick={handleScan}
            disabled={scanning}
            className="px-3 py-1.5 bg-zinc-800 hover:bg-zinc-700 text-xs font-medium rounded text-zinc-200 transition"
          >
            {scanning ? "Taranıyor..." : "USB & ADB Tara"}
          </button>
        </div>

        {/* Scan results if available */}
        {scanned.length > 0 && (
          <div className="p-3 bg-zinc-900/90 border border-emerald-500/30 rounded-lg space-y-2">
            <div className="text-xs font-semibold text-emerald-400">Yeni Bulunan USB Donanımları:</div>
            {scanned.map((it, i) => (
              <div key={i} className="flex items-center justify-between text-xs bg-zinc-800/40 p-2 rounded">
                <span className="mono text-zinc-300">
                  {it.vendor} ({it.usb_vid}:{it.usb_pid}) {it.serial ? `[${it.serial}]` : ""}
                </span>
                {it.registered ? (
                  <span className="text-[11px] text-emerald-400 font-medium px-2 py-0.5 bg-emerald-500/10 rounded border border-emerald-500/20">
                    ✓ Envanterde Kayıtlı
                  </span>
                ) : (
                  <button
                    onClick={() => handleAdd(it)}
                    className="px-2 py-1 bg-emerald-600 hover:bg-emerald-500 text-zinc-950 font-semibold rounded text-[11px]"
                  >
                    Sisteme Ekle
                  </button>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Devices list */}
        <div className="space-y-3">
          {devices.map((d) => (
            <div
              key={d.id}
              onClick={() => setSelectedId(d.id)}
              className={`p-4 rounded-lg border cursor-pointer transition ${
                selectedId === d.id
                  ? "bg-zinc-900 border-emerald-500/50 ring-1 ring-emerald-500/20"
                  : "bg-zinc-900/40 border-zinc-800 hover:border-zinc-700"
              }`}
            >
              <div className="flex items-center justify-between">
                <div>
                  <div className="font-semibold text-zinc-200 text-sm">{d.name}</div>
                  <div className="text-xs text-zinc-500 mono mt-0.5">
                    {d.serial || "seri yok"} · {d.screen_width}x{d.screen_height} · pil {d.battery !== null && d.battery !== undefined ? `%${d.battery}` : "—"} · kayıt{" "}
                    {d.created_at ? d.created_at.slice(0, 10) : "—"}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <span
                    className={`text-[10px] px-2 py-0.5 rounded font-semibold uppercase ${
                      d.status === "ready" ? "bg-emerald-500/10 text-emerald-400" : "bg-zinc-800 text-zinc-400"
                    }`}
                  >
                    {d.status === "ready" ? "hazır" : d.status === "offline" ? "çevrimdışı" : d.status}
                  </span>
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      setAskDelete(d);
                    }}
                    className="text-xs text-zinc-600 hover:text-rose-400 px-2 py-1"
                  >
                    Sil
                  </button>
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Right: Live Frame & Click-to-Calibrate */}
      <div className="lg:col-span-5 bg-zinc-900/40 border border-zinc-800 rounded-lg p-4 space-y-4">
        <div className="flex items-center justify-between">
          <div className="text-xs font-semibold text-zinc-400 uppercase">Ekran & Kalibrasyon</div>
          <div className="flex flex-wrap gap-1.5">
            <button
              onClick={handleRunDiagnostic}
              disabled={runningDiag}
              className="px-2.5 py-1 bg-emerald-600 hover:bg-emerald-500 text-xs font-bold text-zinc-950 rounded transition shadow-sm flex items-center gap-1"
              title="MT5 açma, sekmeler, form açma, lot yazma ve geri çıkış; emir göndermez"
            >
              <span>{runningDiag ? "⏳ Test ediliyor..." : "Uçtan uca test (emir göndermez)"}</span>
            </button>
            <button
              onClick={runAoaTest}
              className="px-2 py-1 bg-zinc-800 hover:bg-zinc-700 text-xs text-zinc-200 rounded"
              title="Cihaz bağlantısını ve dokunmatik yanıtını test et"
            >
              Test
            </button>
            <button
              onClick={refreshScreen}
              className="px-2.5 py-1 bg-cyan-600 hover:bg-cyan-500 text-xs font-semibold text-zinc-950 rounded"
              title="Telefondan anlık ekran görüntüsü çek"
            >
              Kare Yakala
            </button>
            <button
              onClick={() => setAskClose(true)}
              disabled={closing || selectedId === null}
              className="px-2.5 py-1 bg-rose-600 hover:bg-rose-500 text-xs font-bold text-white rounded transition shadow-sm"
              title="Telefondaki açık MT5 pozisyonunu kapat"
            >
              {closing ? "Kapatılıyor..." : "Pozisyon kapat…"}
            </button>
          </div>
        </div>

        {aoaStatus && <div className="text-xs mono text-emerald-400 bg-emerald-500/10 p-2 rounded">{aoaStatus}</div>}
        {closeMsg && <div className="text-xs mono text-amber-400 bg-amber-500/10 p-2 rounded">{closeMsg}</div>}

        {/* Live screenshot container with click listener */}
        <div className="relative aspect-[720/1560] max-h-[520px] mx-auto bg-black rounded border border-zinc-800 overflow-hidden flex items-center justify-center p-3">
          {screenLoading ? (
            <div className="text-xs text-cyan-400 font-mono animate-pulse flex items-center gap-2">
              <span className="w-2 h-2 rounded-full bg-cyan-400 animate-ping" />
              Telefondan ekran çekiliyor...
            </div>
          ) : screenError ? (
            <div className="text-xs text-rose-400 font-mono bg-rose-950/40 p-3 rounded border border-rose-900/60 max-w-sm text-center space-y-1">
              <div className="font-bold">⚠️ Ekran Alınamadı</div>
              <div className="text-[11px] text-zinc-300 break-words">{screenError}</div>
            </div>
          ) : screenUrl ? (
            <img
              ref={imgRef}
              src={screenUrl}
              alt="Live Screen"
              onClick={handleImageClick}
              className="w-full h-full object-contain cursor-crosshair select-none"
            />
          ) : (
            <div className="text-xs text-zinc-500 text-center px-4">
              "Kare Yakala" butonuna basarak telefon ekranını anlık çekin.
            </div>
          )}
        </div>

        {/* Calibration key selector */}
        <div className="space-y-2 pt-2 border-t border-zinc-800">
          <label className="text-[11px] text-zinc-500 uppercase font-medium">Tıklanan Noktayı Şuraya Ata:</label>
          <select
            value={calibratingKey}
            onChange={(e) => setCalibratingKey(e.target.value)}
            className="w-full bg-zinc-800 border border-zinc-700 text-xs rounded px-2.5 py-1.5 text-zinc-200"
          >
            <option value="new_order_screen.buy_button">Buy Butonu (buy_button - Normal)</option>
            <option value="new_order_screen.sell_button">Sell Butonu (sell_button - Normal)</option>
            <option value="new_order_screen.buy_button_raised">Buy Butonu (Klavye Açıkken / Kayan)</option>
            <option value="new_order_screen.sell_button_raised">Sell Butonu (Klavye Açıkken / Kayan)</option>
            <option value="new_order_screen.lot_field">Lot Alanı (lot_field)</option>
            <option value="new_order_screen.sl_field">SL Alanı (sl_field)</option>
            <option value="new_order_screen.tp_field">TP Alanı (tp_field)</option>
            <option value="keyboard_profile.key_next">Klavye: İleri Tuşu (key_next)</option>
            <option value="keyboard_profile.key_backspace">Klavye: Silme Tuşu (key_backspace)</option>
            <option value="keyboard_profile.key_hide">Klavye: Kapatma Tuşu (key_hide)</option>
            <option value="quotes_screen.first_row_center">Fiyatlar 1. Satır (first_row_center)</option>
            <option value="quotes_screen.context_menu.new_order">Yeni Emir Menüsü (context_menu.new_order)</option>
          </select>
          {calibLog && <div className="text-[11px] mono text-cyan-400">{calibLog}</div>}
        </div>
      </div>

      {/* Bottom: Sanal Klavye ve Giriş Profili Yönetimi */}
      <div className="lg:col-span-12 bg-zinc-900/60 border border-zinc-800 rounded-xl p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg bg-zinc-800 border border-zinc-700/80 flex items-center justify-center text-xl">
              ⌨️
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="text-sm font-bold text-zinc-100">Sanal Klavye & Giriş Profili</h3>
                <span className="text-[10px] px-2 py-0.5 rounded bg-cyan-950/80 text-cyan-400 border border-cyan-800/60 font-mono">
                  {deviceProfile?.device || "—"}
                </span>
                {deviceProfile?.keyboard_profile && (
                  <span className="text-[10px] px-2 py-0.5 rounded bg-emerald-950/60 text-emerald-400 border border-emerald-800/50 font-mono">
                    {Object.keys(deviceProfile.keyboard_profile).length} Tuş Tanımlı
                  </span>
                )}
              </div>
              <p className="text-xs text-zinc-400 mt-1">
                Farklı telefonların sanal klavyesini otomatik öğrenir, koordinatları cihaz profiline kaydeder ve klavye açıkken yukarı kayan buton konumlarını yönetir.
              </p>
            </div>
          </div>

          <button
            onClick={() => setIsEditingKb(!isEditingKb)}
            className={`px-3.5 py-1.5 text-xs font-bold rounded-lg border transition flex items-center gap-1.5 shadow ${
              isEditingKb
                ? "bg-zinc-800 hover:bg-zinc-700 text-zinc-300 border-zinc-700"
                : "bg-cyan-600 hover:bg-cyan-500 text-zinc-950 border-cyan-500"
            }`}
          >
            <span>{isEditingKb ? "✕ Düzenlemeyi Kapat" : "⚙️ Klavye Profilini Düzenle"}</span>
          </button>
        </div>

        {isEditingKb && (
          <div className="border-t border-zinc-800 pt-4 space-y-4 animate-fade-in">
            <div className="flex flex-wrap items-center justify-between gap-3 bg-zinc-950/40 p-3 rounded-lg border border-zinc-800/80">
              <span className="text-xs text-zinc-400">
                Profili otomatik öğrenmek için taramayı başlatabilir, tuşları test edebilir veya manuel koordinatları kaydedebilirsiniz.
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  onClick={handleAutoCalibrateKeyboard}
                  disabled={calibratingKb}
                  className="px-3 py-1.5 bg-cyan-600 hover:bg-cyan-500 text-zinc-950 font-bold text-xs rounded-lg transition shadow flex items-center gap-1.5"
                  title="Telefonda klavyeyi açıp tüm tuşları ve yukarı kayan butonları otomatik öğren"
                >
                  <span>{calibratingKb ? "⏳ Taranıyor..." : "🤖 Klavyeyi Otomatik Öğren / Tara"}</span>
                </button>
                <button
                  onClick={handleTestKeypad}
                  disabled={testingKb}
                  className="px-3 py-1.5 bg-zinc-800 hover:bg-zinc-700 text-zinc-200 font-semibold text-xs rounded-lg border border-zinc-700 transition"
                  title="Örnek bir rakamı (3550.00) telefonda tuşlayarak testi doğrula"
                >
                  <span>{testingKb ? "⏳ Tuşlanıyor..." : "⚡ Tuş Takımını Test Et"}</span>
                </button>
                <button
                  onClick={handleSaveProfile}
                  disabled={savingProfile}
                  className="px-3 py-1.5 bg-emerald-600 hover:bg-emerald-500 text-zinc-950 font-bold text-xs rounded-lg transition shadow"
                  title="Yapılan tüm manuel koordinat değişikliklerini kaydet"
                >
                  <span>{savingProfile ? "Kaydediliyor..." : "💾 Profili Kaydet"}</span>
                </button>
              </div>
            </div>

            {kbMsg && (
              <div className={`p-2.5 rounded-lg text-xs font-mono ${
                kbMsg.startsWith("✓") ? "bg-emerald-950/40 border border-emerald-500/40 text-emerald-300" :
                kbMsg.startsWith("Hata") ? "bg-rose-950/40 border border-rose-500/40 text-rose-300" :
                "bg-cyan-950/40 border border-cyan-500/40 text-cyan-300 animate-pulse"
              }`}>
                {kbMsg}
              </div>
            )}

            {/* 2 Kolon: Sol: Yeni Emir & Kayan Butonlar, Sağ: Sanal Tuş Takımı Haritası */}
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
              {/* Sol Kolon: Yeni Emir Butonları & Alanları */}
              <div className="bg-zinc-950/60 border border-zinc-800/80 rounded-xl p-4 space-y-3">
                <div className="text-xs font-bold text-zinc-300 uppercase tracking-wider flex items-center justify-between">
                  <span>📍 Form & Buton Koordinatları</span>
                  <span className="text-[10px] text-zinc-500 font-mono">Manuel Düzenlenebilir</span>
                </div>

                <div className="grid grid-cols-2 gap-3 text-xs font-mono">
                  <div className="bg-zinc-900/80 p-2.5 rounded-lg border border-zinc-800">
                    <span className="text-[10px] text-emerald-400 block font-sans font-semibold">BUY Butonu (Normal)</span>
                    <span className="text-zinc-200 text-xs">
                      X: {deviceProfile?.new_order_screen?.buy_button?.[0] ?? 540}, Y: {deviceProfile?.new_order_screen?.buy_button?.[1] ?? 1436}
                    </span>
                  </div>
                  <div className="bg-zinc-900/80 p-2.5 rounded-lg border border-emerald-500/30 bg-emerald-950/10">
                    <span className="text-[10px] text-emerald-300 block font-sans font-bold flex items-center gap-1">
                      <span>BUY (Klavye Açıkken / Kayan)</span>
                      <span className="text-[9px] px-1 py-0.2 rounded bg-emerald-500/20 text-emerald-300">Yükseltilmiş</span>
                    </span>
                    <span className="text-emerald-400 text-xs font-bold">
                      X: {deviceProfile?.new_order_screen?.buy_button_raised?.[0] ?? 540}, Y: {deviceProfile?.new_order_screen?.buy_button_raised?.[1] ?? 855}
                    </span>
                  </div>

                  <div className="bg-zinc-900/80 p-2.5 rounded-lg border border-zinc-800">
                    <span className="text-[10px] text-rose-400 block font-sans font-semibold">SELL Butonu (Normal)</span>
                    <span className="text-zinc-200 text-xs">
                      X: {deviceProfile?.new_order_screen?.sell_button?.[0] ?? 180}, Y: {deviceProfile?.new_order_screen?.sell_button?.[1] ?? 1436}
                    </span>
                  </div>
                  <div className="bg-zinc-900/80 p-2.5 rounded-lg border border-rose-500/30 bg-rose-950/10">
                    <span className="text-[10px] text-rose-300 block font-sans font-bold flex items-center gap-1">
                      <span>SELL (Klavye Açıkken / Kayan)</span>
                      <span className="text-[9px] px-1 py-0.2 rounded bg-rose-500/20 text-rose-300">Yükseltilmiş</span>
                    </span>
                    <span className="text-rose-400 text-xs font-bold">
                      X: {deviceProfile?.new_order_screen?.sell_button_raised?.[0] ?? 180}, Y: {deviceProfile?.new_order_screen?.sell_button_raised?.[1] ?? 855}
                    </span>
                  </div>

                  <div className="bg-zinc-900/80 p-2.5 rounded-lg border border-zinc-800">
                    <span className="text-[10px] text-amber-400 block font-sans font-semibold">Stop Loss Alanı (SL)</span>
                    <span className="text-zinc-200 text-xs">
                      X: {deviceProfile?.new_order_screen?.sl_field?.[0] ?? 187}, Y: {deviceProfile?.new_order_screen?.sl_field?.[1] ?? 482}
                    </span>
                  </div>
                  <div className="bg-zinc-900/80 p-2.5 rounded-lg border border-zinc-800">
                    <span className="text-[10px] text-emerald-400 block font-sans font-semibold">Take Profit Alanı (TP)</span>
                    <span className="text-zinc-200 text-xs">
                      X: {deviceProfile?.new_order_screen?.tp_field?.[0] ?? 534}, Y: {deviceProfile?.new_order_screen?.tp_field?.[1] ?? 483}
                    </span>
                  </div>
                </div>
                <p className="text-[11px] text-zinc-500">
                  💡 Yukarıdaki "Ekran & Kalibrasyon" panelinden bir tuş seçip canlı ekran görüntüsüne tıklayarak bu koordinatları manuel olarak da güncelleyebilirsiniz.
                </p>
              </div>

              {/* Sağ Kolon: Sanal Klavye Haritası */}
              <div className="bg-zinc-950/60 border border-zinc-800/80 rounded-xl p-4 space-y-3">
                <div className="text-xs font-bold text-zinc-300 uppercase tracking-wider flex items-center justify-between">
                  <span>⌨️ Öğrenilen Tuş Takımı Koordinatları</span>
                  <span className="text-[10px] text-cyan-400 font-mono">Otomatik / Manuel</span>
                </div>

                <div className="grid grid-cols-4 gap-2 text-center text-xs font-mono">
                  {[
                    { k: "key_1", label: "1" },
                    { k: "key_2", label: "2" },
                    { k: "key_3", label: "3" },
                    { k: "key_backspace", label: "⌫ Sil" },
                    { k: "key_4", label: "4" },
                    { k: "key_5", label: "5" },
                    { k: "key_6", label: "6" },
                    { k: "key_next", label: "İleri ➔" },
                    { k: "key_7", label: "7" },
                    { k: "key_8", label: "8" },
                    { k: "key_9", label: "9" },
                    { k: "key_hide", label: "⌵ Gizle" },
                    { k: "key_dot", label: "." },
                    { k: "key_0", label: "0" },
                  ].map(({ k, label }) => {
                    const pt = deviceProfile?.keyboard_profile?.[k];
                    return (
                      <div
                        key={k}
                        className="p-2 rounded bg-zinc-900 border border-zinc-800/90 hover:border-zinc-700 transition flex flex-col justify-between"
                      >
                        <span className="font-bold text-zinc-200 text-sm">{label}</span>
                        <span className="text-[10px] text-zinc-500 mt-1">
                          {pt ? `${pt[0]}, ${pt[1]}` : "-"}
                        </span>
                      </div>
                    );
                  })}
                </div>
                <p className="text-[11px] text-zinc-500">
                  Rakamlar doğrudan bu tuşlara dokunarak insansı hızla yazılır. SL yazıldıktan sonra "İleri" tuşuna basılarak TP kutusuna pürüzsüzce geçilir.
                </p>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Uçtan Uca Simülasyon Test Modalı */}
      {showDiagModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-sm animate-fade-in">
          <div className="w-full max-w-lg rounded-2xl bg-zinc-900 border border-zinc-700/80 p-5 shadow-2xl space-y-4">
            <div className="flex items-center justify-between border-b border-zinc-800 pb-3">
              <div className="flex items-center gap-2">
                <span className="text-lg">🤖</span>
                <div>
                  <h3 className="text-sm font-bold text-zinc-100">Uçtan uca otomasyon testi (emir göndermez)</h3>
                  <p className="text-[11px] text-zinc-400">Telefon üzerinde MT5 açma, form bulma, lot yazma ve güvenli çıkış</p>
                </div>
              </div>
              <button
                onClick={() => setShowDiagModal(false)}
                className="text-zinc-500 hover:text-zinc-300 p-1 text-sm font-mono"
              >
                ✕
              </button>
            </div>

            {/* Test progress indicator */}
            {runningDiag && (
              <div className="p-4 bg-emerald-950/20 border border-emerald-500/40 rounded-xl space-y-2 text-center">
                <div className="flex items-center justify-center gap-2 text-emerald-400 font-mono text-xs font-bold animate-pulse">
                  <span className="w-2.5 h-2.5 rounded-full bg-emerald-400 animate-ping" />
                  Telefonda otomasyon adımları canlı yürütülüyor...
                </div>
                <p className="text-[11px] text-zinc-400">
                  Lütfen telefonunuzun ekranına bakın; MT5 açılacak, sekmeler gezilecek ve lot kutusu test edilecektir.
                </p>
              </div>
            )}

            {/* Steps Results */}
            {diagResult && (
              <div className="space-y-3">
                <div
                  className={`p-3 rounded-xl border flex items-center justify-between text-xs font-mono font-bold ${
                    diagResult.ok
                      ? "bg-emerald-950/40 border-emerald-500/50 text-emerald-300"
                      : "bg-rose-950/40 border-rose-500/50 text-rose-300"
                  }`}
                >
                  <span>{diagResult.ok ? "✓ TÜM ADIMLAR BAŞARIYLA TAMAMLANDI" : "⚠️ TEST SIRASINDA HATA OLUŞTU"}</span>
                  <span className="text-[11px] text-zinc-400">{diagResult.total_duration_ms}ms</span>
                </div>

                <div className="space-y-1.5 max-h-[280px] overflow-y-auto pr-1">
                  {diagResult.steps.map((s) => (
                    <div
                      key={s.step}
                      className="p-2.5 rounded-lg bg-zinc-950 border border-zinc-800/80 flex items-start justify-between gap-3 text-xs"
                    >
                      <div className="flex items-start gap-2">
                        <span className={s.ok ? "text-emerald-400 font-bold" : "text-rose-400 font-bold"}>
                          {s.ok ? "✓" : "✕"}
                        </span>
                        <div>
                          <div className="font-semibold text-zinc-200">{s.title}</div>
                          <div className="text-[11px] text-zinc-400">{s.detail}</div>
                        </div>
                      </div>
                      <span className="text-[10px] font-mono text-zinc-500 whitespace-nowrap">{s.duration_ms}ms</span>
                    </div>
                  ))}
                </div>

                <div className="p-2.5 rounded-lg bg-zinc-950 border border-zinc-800 text-[11px] text-zinc-400 flex items-center justify-between">
                  <span>🛡️ Sıfır Risk Güvencesi:</span>
                  <span className="text-emerald-400 font-medium">BUY/SELL basılmadı, formdan güvenle çıkıldı.</span>
                </div>
              </div>
            )}

            <div className="pt-2 flex justify-end">
              <button
                onClick={() => setShowDiagModal(false)}
                className="px-4 py-1.5 bg-zinc-800 hover:bg-zinc-700 text-xs font-semibold text-zinc-200 rounded-lg transition"
              >
                Kapat
              </button>
            </div>
          </div>
        </div>
      )}
      <div className="lg:col-span-12">
        <AccountsCard />
      </div>

      {askClose && (
        <ConfirmModal
          title="Telefondaki pozisyon kapatılsın mı?"
          confirmText="Pozisyonu kapat"
          busy={closing}
          checkLabel="Gerçek hesapta işlem yapılacağını anlıyorum"
          onCancel={() => setAskClose(false)}
          onConfirm={handleClosePosition}
        >
          <p>Seçili telefonda MT5'teki açık pozisyon için kapatma komutu gönderilir. Belirli bir emri kapatmak için İşlemler › Canlı sekmesini kullanın.</p>
        </ConfirmModal>
      )}
      {askDelete && (
        <ConfirmModal
          title={`${askDelete.name} silinsin mi?`}
          confirmText="Sil"
          onCancel={() => setAskDelete(null)}
          onConfirm={() => {
            const id = askDelete.id;
            setAskDelete(null);
            if (selectedId === id) setSelectedId(null);
            api.deleteDevice(id).then(load).catch(() => load());
          }}
        >
          <p>Cihaz envanterden kaldırılır. Bağlı hesaplar ve emir geçmişi etkilenebilir.</p>
        </ConfirmModal>
      )}
    </div>
  );
}
