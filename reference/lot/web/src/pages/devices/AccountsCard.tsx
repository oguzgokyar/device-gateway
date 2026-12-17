// MT5 accounts on the phone (moved here from Emirler): list, enable/disable, balance scan, delete, add.
import { useState } from "react";
import { api } from "../../api";
import { Badge, Btn, ConfirmModal, Empty, Loading, Row, Section, useToast } from "../../components/ui";
import { fmtTsiDateTime, fmtUsd } from "../../lib/format";
import { errText } from "../../lib/http";
import { accountsRes, devicesRes } from "../../lib/resources";
import type { Account } from "../../types";

const input = "w-full bg-zinc-950 border border-zinc-700 rounded-lg px-2.5 py-1.5 min-h-10 sm:min-h-0 text-xs text-zinc-100 font-mono focus:border-cyan-500";

function AddAccountForm({ onDone }: { onDone: () => void }) {
  const { data: devices } = devicesRes.use();
  const [deviceId, setDeviceId] = useState<number | "">("");
  const [label, setLabel] = useState("");
  const [login, setLogin] = useState("");
  const [server, setServer] = useState("");
  const [type, setType] = useState<"Demo" | "Real">("Demo");
  const [balance, setBalance] = useState("");
  const [maxLot, setMaxLot] = useState("0.10");
  const [maxOrders, setMaxOrders] = useState("5");
  const [maxLoss, setMaxLoss] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const dev = deviceId === "" ? devices?.[0]?.id : deviceId;
  const valid = !!dev && label.trim() && login.trim() && server.trim() && Number(maxLot) > 0 && Number(maxOrders) >= 1;

  const submit = async () => {
    if (!valid || !dev) return;
    setBusy(true);
    setErr(null);
    try {
      await api.addAccount({
        device_id: dev,
        label: label.trim(),
        login: login.trim(),
        server: server.trim(),
        account_type: type,
        balance: Number(balance) || 0,
        max_lot: Number(maxLot),
        daily_max_orders: Number(maxOrders),
        ...(maxLoss ? { daily_max_loss: Number(maxLoss) } : {}),
      });
      accountsRes.reload();
      onDone();
    } catch (e) {
      setErr(errText(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="bg-zinc-950 border border-zinc-800 rounded-lg p-3 space-y-2">
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2 text-[11px] text-zinc-400">
        <label className="space-y-1">
          <span>Cihaz</span>
          <select value={dev ?? ""} onChange={(e) => setDeviceId(Number(e.target.value))} className={input}>
            {(devices || []).map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
        </label>
        <label className="space-y-1">
          <span>Etiket</span>
          <input value={label} onChange={(e) => setLabel(e.target.value)} className={input} placeholder="ör. MT5 canlı hesap" />
        </label>
        <label className="space-y-1">
          <span>Hesap no (login)</span>
          <input value={login} onChange={(e) => setLogin(e.target.value)} className={input} />
        </label>
        <label className="space-y-1">
          <span>Sunucu</span>
          <input value={server} onChange={(e) => setServer(e.target.value)} className={input} />
        </label>
        <label className="space-y-1">
          <span>Tür</span>
          <select value={type} onChange={(e) => setType(e.target.value as "Demo" | "Real")} className={input}>
            <option value="Demo">Demo</option>
            <option value="Real">Real (gerçek para)</option>
          </select>
        </label>
        <label className="space-y-1">
          <span>Başlangıç bakiyesi (sonra “Bakiye tara”)</span>
          <input value={balance} onChange={(e) => setBalance(e.target.value)} inputMode="decimal" className={input} />
        </label>
        <label className="space-y-1">
          <span>Azami lot</span>
          <input value={maxLot} onChange={(e) => setMaxLot(e.target.value)} inputMode="decimal" className={input} />
        </label>
        <label className="space-y-1">
          <span>Günlük azami emir</span>
          <input value={maxOrders} onChange={(e) => setMaxOrders(e.target.value)} inputMode="numeric" className={input} />
        </label>
        <label className="space-y-1">
          <span>Günlük zarar limiti ($, boşsa sunucu varsayılanı)</span>
          <input value={maxLoss} onChange={(e) => setMaxLoss(e.target.value)} inputMode="decimal" className={input} />
        </label>
      </div>
      {err && <div className="text-[11px] text-rose-400 font-mono">{err}</div>}
      <div className="flex justify-end gap-2">
        <Btn onClick={onDone}>Vazgeç</Btn>
        <Btn kind="primary" onClick={submit} disabled={!valid || busy}>
          {busy ? "Ekleniyor..." : "Hesabı ekle"}
        </Btn>
      </div>
    </div>
  );
}

export default function AccountsCard() {
  const { data: accounts, error, reload } = accountsRes.use();
  const { data: devices } = devicesRes.use();
  const [adding, setAdding] = useState(false);
  const [ask, setAsk] = useState<{ kind: "delete" | "sync" | "toggle"; acc: Account } | null>(null);
  const [busy, setBusy] = useState(false);
  const [toast, showToast] = useToast();

  const run = async () => {
    if (!ask) return;
    setBusy(true);
    try {
      if (ask.kind === "delete") {
        await api.deleteAccount(ask.acc.id);
        showToast(`${ask.acc.label} silindi.`);
      } else if (ask.kind === "sync") {
        const a = await api.syncBalance(ask.acc.id);
        showToast(`Bakiye okundu: ${fmtUsd(a.balance)}`);
      } else {
        await api.toggleAccount(ask.acc.id, !ask.acc.enabled);
        showToast(`${ask.acc.label} ${ask.acc.enabled ? "devre dışı bırakıldı" : "etkinleştirildi"}.`);
      }
      setAsk(null);
      reload();
    } catch (e) {
      showToast(`İşlem başarısız: ${errText(e)}`, "err");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Section
      icon="🏦"
      title="MT5 hesapları"
      subtitle="Telefondaki MT5 hesapları ve emir sınırları. Bakiye, telefondan okunduğu anki değerdir."
      right={
        !adding && (
          <Btn onClick={() => setAdding(true)} disabled={!devices?.length}>
            + Hesap ekle
          </Btn>
        )
      }
    >
      {toast}
      {adding && <AddAccountForm onDone={() => setAdding(false)} />}
      {error && !accounts ? (
        <div className="text-[11px] text-rose-400 font-mono">Hesaplar alınamadı: {error}</div>
      ) : !accounts ? (
        <Loading />
      ) : accounts.length === 0 ? (
        <Empty>Kayıtlı hesap yok.</Empty>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          {accounts.map((a) => (
            <div key={a.id} className={`bg-zinc-950 border rounded-lg p-3 space-y-1 ${a.enabled ? "border-zinc-800" : "border-zinc-800 opacity-60"}`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-bold text-zinc-100">{a.label}</span>
                <span className="flex items-center gap-1.5">
                  <Badge tone={a.account_type === "Real" ? "rose" : "emerald"}>{a.account_type}</Badge>
                  <Badge tone={a.enabled ? "cyan" : "zinc"}>{a.enabled ? "etkin" : "devre dışı"}</Badge>
                </span>
              </div>
              <Row k="Hesap / sunucu" v={`${a.login} @ ${a.server}`} />
              <Row k="Cihaz" v={devices?.find((d) => d.id === a.device_id)?.name || `#${a.device_id}`} />
              <Row k="Bakiye (son okuma)" v={fmtUsd(a.balance)} />
              <Row k="Bugünkü emir" v={`${a.today_orders} / ${a.daily_max_orders}`} />
              <Row k="Azami lot · günlük zarar limiti" v={`${a.max_lot} · ${fmtUsd(a.daily_max_loss)}`} />
              <Row k="Eklendi" v={fmtTsiDateTime(a.created_at)} />
              <div className="flex flex-wrap gap-2 pt-1">
                <Btn onClick={() => setAsk({ kind: "sync", acc: a })}>Bakiye tara…</Btn>
                <Btn onClick={() => setAsk({ kind: "toggle", acc: a })}>{a.enabled ? "Devre dışı bırak" : "Etkinleştir"}</Btn>
                <Btn kind="danger" onClick={() => setAsk({ kind: "delete", acc: a })}>
                  Sil
                </Btn>
              </div>
            </div>
          ))}
        </div>
      )}

      {ask && (
        <ConfirmModal
          title={ask.kind === "delete" ? `${ask.acc.label} silinsin mi?` : ask.kind === "sync" ? "Bakiye telefondan okunsun mu?" : `${ask.acc.label} ${ask.acc.enabled ? "devre dışı bırakılsın" : "etkinleştirilsin"} mi?`}
          confirmText={ask.kind === "delete" ? "Sil" : ask.kind === "sync" ? "Tara" : "Onayla"}
          kind={ask.kind === "delete" ? "danger" : "warn"}
          busy={busy}
          onCancel={() => setAsk(null)}
          onConfirm={run}
        >
          {ask.kind === "delete" && <p>Hesap kaydı silinir; bu hesaba yeni emir gönderilemez.</p>}
          {ask.kind === "sync" && <p>Telefonda MT5 açılır ve bakiye ekrandan okunur (ekrana dokunur). Bu sırada telefon başka emir işleyemez.</p>}
          {ask.kind === "toggle" && <p>{ask.acc.enabled ? "Devre dışı hesaba emir gönderilmez." : "Hesap yeniden emir alabilir."}</p>}
        </ConfirmModal>
      )}
    </Section>
  );
}
