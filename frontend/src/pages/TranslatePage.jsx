import { useState } from "react";
import { ArrowLeftRight, Copy, Languages, Loader2 } from "lucide-react";
import { Page, PageTitle, btnGhost, btnPrimary, card, inputCls } from "../components/ui";
import { api } from "../lib/api";
import { useApp } from "../context/AppContext";

const LANGS = [
  { id: "en", label: "English" },
  { id: "ne", label: "नेपाली" },
  { id: "hi", label: "हिन्दी" },
];

export default function TranslatePage() {
  const { logActivity } = useApp();
  const [src, setSrc] = useState("en");
  const [tgt, setTgt] = useState("ne");
  const [text, setText] = useState("");
  const [out, setOut] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const swap = () => { setSrc(tgt); setTgt(src); setText(out); setOut(text); };

  const run = async () => {
    if (!text.trim()) return;
    setBusy(true); setErr("");
    try {
      setOut(await api.translate(text, src, tgt));
      logActivity("translate", `${LANGS.find((l) => l.id === src)?.label} → ${LANGS.find((l) => l.id === tgt)?.label}`);
    } catch (e) {
      setOut("");
      setErr(`Translation service isn't connected yet (${e.message}). Add POST /api/translate to the backend.`);
    } finally {
      setBusy(false);
    }
  };

  const sel = (value, onChange) => (
    <select className={`${inputCls} !w-36 sm:!w-40`} value={value} onChange={(e) => onChange(e.target.value)}>
      {LANGS.map((l) => <option key={l.id} value={l.id}>{l.label}</option>)}
    </select>
  );

  return (
    <Page>
      <PageTitle title="Translate" sub="Between English, Nepali and Hindi." />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        {sel(src, setSrc)}
        <button className={`${btnGhost} !px-2.5`} onClick={swap} aria-label="Swap languages"><ArrowLeftRight size={16} /></button>
        {sel(tgt, setTgt)}
        <button className={`${btnPrimary} ml-auto`} onClick={run} disabled={busy || !text.trim()}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : <Languages size={16} />} Translate
        </button>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div className={`${card} p-3`}>
          <textarea className="h-72 w-full resize-none bg-transparent p-2 text-[15px] outline-none placeholder:text-muted"
            placeholder="Enter text…  / यहाँ लेख्नुहोस्" value={text} onChange={(e) => setText(e.target.value)} />
          <p className="px-2 text-right text-xs text-muted">{text.length} characters</p>
        </div>
        <div className={`${card} flex flex-col p-3`}>
          <div className="h-72 overflow-y-auto whitespace-pre-wrap p-2 text-[15px]">
            {out || <span className="text-muted">Translation appears here…</span>}
          </div>
          <div className="flex justify-end px-2">
            <button className={btnGhost} disabled={!out} onClick={() => navigator.clipboard?.writeText(out)}><Copy size={14} /> Copy</button>
          </div>
        </div>
      </div>

      {err && <p className="mt-4 rounded-xl border border-danger/30 px-4 py-3 text-sm text-danger">{err}</p>}
    </Page>
  );
}