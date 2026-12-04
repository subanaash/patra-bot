import { useEffect, useRef, useState } from "react";
import {
  ArrowUp, Plus, Camera, Check, ChevronLeft, ChevronRight, File as FileIcon, FileSpreadsheet,
  FileText, FolderOpen, Loader2, Mic, Monitor, Paperclip, Search, SlidersHorizontal, Sparkles, X,
} from "lucide-react";
import { useApp } from "../context/AppContext";
import { api } from "../lib/api";
import { canRecord, startRecording, useServerVoice } from "../lib/voice";
import { ALLOWED, IMAGE_EXT, MAX_FILES, extOf, isImage, validate } from "../lib/files";
import { fmtSize } from "./ui";

const iconFor = (name) => {
  const e = extOf(name);
  if ([".xlsx", ".xls", ".csv", ".tsv"].includes(e)) return FileSpreadsheet;
  if ([".pdf", ".docx", ".doc", ".txt", ".md"].includes(e)) return FileText;
  return FileIcon;
};

const SHEET_EXT = [".xlsx", ".xls", ".xlsm", ".csv", ".tsv", ".ods"];

// soft type colours so files are recognisable at a glance
const toneFor = (name) => {
  const e = extOf(name);
  if (SHEET_EXT.includes(e)) return "bg-emerald-500/12 text-emerald-600 dark:text-emerald-400";
  if (IMAGE_EXT.includes(e)) return "bg-violet-500/12 text-violet-600 dark:text-violet-400";
  if ([".pdf", ".doc", ".docx", ".rtf", ".odt", ".txt", ".md"].includes(e)) return "bg-sky-500/15 text-sky-700 dark:text-sky-300";
  return "bg-surface2 text-ink/70";
};

const LIB_TYPES = [
  { v: "all", s: "All" }, { v: "sheet", s: "Sheets" }, { v: "doc", s: "Documents" }, { v: "image", s: "Images" },
];
const typeOf = (name) =>
  SHEET_EXT.includes(extOf(name)) ? "sheet" : IMAGE_EXT.includes(extOf(name)) ? "image" : "doc";

const PROMPTS = [
  { en: "Summarize", ne: "सारांश", text: "Summarize this in a few clear points, starting with the main takeaway." },
  { en: "Key points", ne: "मुख्य बुँदा", text: "List the key points, most important first." },
  { en: "Explain simply", ne: "सजिलो भाषामा", text: "Explain this in very simple words, as if to someone new to the topic." },
  { en: "Extract dates & amounts", ne: "मिति र रकम", text: "Extract every date, name and amount as a table, with a short note on each." },
  { en: "Deadlines & actions", ne: "म्याद र काम", text: "List the deadlines and action items: what needs doing, who is responsible and when it is due." },
  { en: "Spot risks", ne: "जोखिम पहिचान", text: "Point out any risks, unusual terms or details I should double-check." },
  { en: "Make a checklist", ne: "चेकलिस्ट बनाउनुहोस्", text: "Turn this into a clear step-by-step checklist." },
  { en: "Draft a reply", ne: "जवाफ लेख्नुहोस्", text: "Draft a polite, professional reply to this." },
  { en: "Translate to Nepali", ne: "नेपालीमा अनुवाद", text: "Translate this into Nepali, keeping names, numbers and formatting unchanged." },
  { en: "Translate to English", ne: "अङ्ग्रेजीमा अनुवाद", text: "Translate this into English, keeping names, numbers and formatting unchanged." },
  { en: "Translate to Hindi", ne: "हिन्दीमा अनुवाद", text: "Translate this into Hindi, keeping names, numbers and formatting unchanged." },
];

const REPLY_LANGS = [
  { v: "auto", s: "Auto" }, { v: "English", s: "EN" }, { v: "Nepali", s: "ने" }, { v: "Hindi", s: "हि" },
];
const LENGTHS = [
  { v: "short", s: "Short", ins: "Keep the answer brief." },
  { v: "normal", s: "Normal" },
  { v: "detailed", s: "Detailed", ins: "Give a detailed answer." },
];
const REPLY_KEY = "patra.reply";

// Suggestions that depend on what is attached, instead of one fixed list
const byName = (n) => PROMPTS.find((p) => p.en === n);
function suggestFor(items) {
  const names = items.map((i) => i.file?.name ?? i.doc.name);
  const sheet = names.some((n) => SHEET_EXT.includes(extOf(n)));
  const img = names.some((n) => isImage({ name: n }));
  const out = [];
  if (items.length > 1) out.push({ en: "Compare these", ne: "तुलना गर्नुहोस्", text: "Compare these documents and list the key differences and anything that conflicts." });
  if (sheet) out.push(
    { en: "Totals & trends", ne: "जोड र प्रवृत्ति", text: "Give me the totals and any notable trends in this data." },
    { en: "Find outliers", ne: "असामान्य मान", text: "Find unusual, missing or inconsistent values in this data." },
    { en: "Summary table", ne: "सारांश तालिका", text: "Summarize this data as a compact table of the most important figures." }
  );
  if (img) out.push({ en: "Read the text", ne: "पाठ पढ्नुहोस्", text: "Read and transcribe all the text in this image, keeping the original layout." });
  if (!sheet) out.push(byName("Summarize"), byName("Key points"), byName("Deadlines & actions"));
  out.push(byName("Translate to Nepali"));
  return out.slice(0, 4);
}

const VOICE_LANGS = [
  { code: "en-US", short: "EN", label: "English" },
  { code: "ne-NP", short: "ने", label: "नेपाली" },
  { code: "hi-IN", short: "हि", label: "हिन्दी" },
];
const VOICE_KEY = "patra.voiceLang";

const isTouch =
  typeof window !== "undefined" && !!window.matchMedia?.("(pointer: coarse)").matches;

const canCapture =
  !isTouch && typeof navigator !== "undefined" && !!navigator.mediaDevices?.getDisplayMedia;

const SpeechRecognition =
  typeof window !== "undefined" ? window.SpeechRecognition || window.webkitSpeechRecognition : null;

// one line, 36px tall: the whole menu stays compact
const ROW =
  "flex h-9 w-full items-center gap-2.5 rounded-lg px-2.5 text-left text-[14px] hover:bg-surface2 focus-visible:bg-surface2 focus-visible:outline-none";

function Tile({ icon: Icon, tone }) {
  return (
    <span className={`grid h-6 w-6 shrink-0 place-items-center rounded-md ${tone || "bg-surface2 text-ink/70"}`}>
      <Icon size={14} strokeWidth={1.9} />
    </span>
  );
}

function MenuRow({ icon, tone, label, onClick, chevron, trailing }) {
  return (
    <button type="button" role="menuitem" data-row className={ROW} onClick={onClick}>
      <Tile icon={icon} tone={tone} />
      <span className="min-w-0 flex-1 truncate">{label}</span>
      {trailing}
      {chevron && <ChevronRight size={15} className="shrink-0 text-muted" />}
    </button>
  );
}

function Toggle({ label, hint, on, onChange }) {
  return (
    <button type="button" role="switch" aria-checked={on} onClick={() => onChange(!on)}
      className="flex w-full items-center gap-3 rounded-lg px-1 py-1 text-left">
      <span className="min-w-0 flex-1">
        <span className="block text-[13px]">{label}</span>
        <span className="block text-[11.5px] text-muted">{hint}</span>
      </span>
      <span className={`relative h-5 w-9 shrink-0 rounded-full transition-colors ${on ? "bg-brand" : "bg-line"}`}>
        <span className={`absolute top-0.5 h-4 w-4 rounded-full bg-surface shadow transition-all ${on ? "left-[18px]" : "left-0.5"}`} />
      </span>
    </button>
  );
}

function Seg({ label, value, onChange, options }) {
  return (
    <div className="flex items-center gap-2 px-1">
      <span className="w-14 shrink-0 text-[12px] text-muted">{label}</span>
      <div className="flex flex-1 rounded-lg bg-surface2 p-0.5">
        {options.map((o) => (
          <button type="button" key={o.v} onClick={() => onChange(o.v)}
            className={`flex-1 rounded-md py-1 text-[12px] transition ${value === o.v ? "bg-surface font-medium text-ink shadow-[var(--shadow)]" : "text-muted hover:text-ink"}`}>
            {o.s}
          </button>
        ))}
      </div>
    </div>
  );
}

const Label = ({ children }) => (
  <p className="px-2.5 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wide text-muted">{children}</p>
);

function SubHeader({ title, onBack, children }) {
  return (
    <div className="flex items-center gap-1.5 px-1 pb-1.5 pt-0.5">
      <button type="button" onClick={onBack} aria-label="Back"
        className="grid h-8 w-8 shrink-0 place-items-center rounded-lg text-muted hover:bg-surface2">
        <ChevronLeft size={17} />
      </button>
      {children ?? <span className="text-[13.5px] font-semibold">{title}</span>}
    </div>
  );
}

// the dictation language only a person chose by hand in the Answer settings (null = follow the app language)
const readSavedVoiceLang = () => {
  try {
    const saved = localStorage.getItem(VOICE_KEY);
    if (VOICE_LANGS.some((l) => l.code === saved)) return saved;
  } catch { /* storage can be blocked */ }
  return null;
};
const voiceLangFromApp = (appLang) => {
  const l = String(appLang || "en");
  return l.startsWith("ne") ? "ne-NP" : l.startsWith("hi") ? "hi-IN" : "en-US";
};

export default function ChatInput({ onSend, disabled, workspaceId, placeholder = "Ask anything about your documents…  / आफ्ना कागजातबारे सोध्नुहोस्", autoFocus }) {
  const { documents, activeWorkspaceId, user } = useApp();
  const showNe = String(user?.language || "en").startsWith("ne");
  const wsId = workspaceId ?? activeWorkspaceId;

  const [value, setValue] = useState("");
  const [items, setItems] = useState([]); // { id, file?, doc?, preview? }
  const [error, setError] = useState("");
  const [drag, setDrag] = useState(false);
  const [menu, setMenu] = useState(null); // null | main | library | prefs
  const [libQuery, setLibQuery] = useState("");
  const [libType, setLibType] = useState("all");
  const [listening, setListening] = useState(false);
  const [transcribing, setTranscribing] = useState(false); // server is turning the recording into text
  const serverVoice = useServerVoice();                        // null while checking, then true / false
  const [voicePref, setVoicePrefState] = useState(readSavedVoiceLang);
  const voiceLang = voicePref ?? voiceLangFromApp(user?.language); // follows the app language unless picked by hand
  const [slashIdx, setSlashIdx] = useState(0);
  const [menuQ, setMenuQ] = useState("");
  const [reply, setReply] = useState(() => {
    try { return { lang: "auto", len: "normal", src: "all", cite: false, ...JSON.parse(localStorage.getItem(REPLY_KEY) || "{}") }; }
    catch { return { lang: "auto", len: "normal", src: "all", cite: false }; }
  });

  const fileRef = useRef(null);
  const cameraRef = useRef(null);
  const inputRef = useRef(null);
  const wrapRef = useRef(null);
  const menuRef = useRef(null);
  const recRef = useRef(null);
  const srvRef = useRef(null); // { rec, lang } while recording for the server
  const valueRef = useRef(value);
  valueRef.current = value;
  const itemsRef = useRef(items);
  itemsRef.current = items;

  useEffect(() => { if (autoFocus) inputRef.current?.focus(); }, [autoFocus]);

  // changing the app language (e.g. to Nepali) makes dictation follow it again
  const firstLang = useRef(true);
  useEffect(() => {
    if (firstLang.current) { firstLang.current = false; return; }
    setVoicePrefState(null);
    try { localStorage.removeItem(VOICE_KEY); } catch { /* ignore */ }
  }, [user?.language]);

  useEffect(
    () => () => {
      itemsRef.current.forEach((i) => i.preview && URL.revokeObjectURL(i.preview));
      recRef.current?.abort?.();
      srvRef.current?.rec.cancel();
    },
    []
  );

  // grow the textarea with its content (also after a prompt or voice fills it in)
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 200) + "px";
  }, [value]);

  // close the menu on outside click / Esc
  useEffect(() => {
    if (!menu) return;
    const away = (e) => { if (!wrapRef.current?.contains(e.target)) setMenu(null); };
    const esc = (e) => e.key === "Escape" && setMenu(null);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [menu]);

  // keyboard: land on the first row when the menu opens
  useEffect(() => {
    if (menu === "main") { setMenuQ(""); menuRef.current?.querySelector("input")?.focus(); }
  }, [menu]);

  const onMenuKey = (e) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
    if (/^(INPUT|TEXTAREA)$/.test(e.target.tagName)) return;
    const rows = [...menuRef.current.querySelectorAll("[data-row]")];
    if (!rows.length) return;
    e.preventDefault();
    const at = rows.indexOf(document.activeElement);
    const next = e.key === "ArrowDown" ? (at + 1) % rows.length : (at - 1 + rows.length) % rows.length;
    rows[next].focus();
  };

  const setAll = (next) => { itemsRef.current = next; setItems(next); };

  const addFiles = (list) => {
    const next = [...itemsRef.current];
    const errors = [];
    for (const file of list) {
      const err = validate(file);
      if (err) { errors.push(`${file.name}: ${err}`); continue; }
      if (next.some((i) => i.file && i.file.name === file.name && i.file.size === file.size)) continue;
      if (next.length >= MAX_FILES) { errors.push(`Up to ${MAX_FILES} files at a time`); break; }
      next.push({
        id: `${file.name}-${file.size}-${Math.random()}`,
        file,
        preview: isImage(file) ? URL.createObjectURL(file) : null,
      });
    }
    setAll(next);
    setError(errors.join(" · "));
  };

  const toggleDoc = (doc) => {
    const cur = itemsRef.current;
    if (cur.some((i) => i.doc?.id === doc.id)) {
      setAll(cur.filter((i) => i.doc?.id !== doc.id));
    } else if (cur.length >= MAX_FILES) {
      setError(`Up to ${MAX_FILES} files at a time`);
    } else {
      setAll([...cur, { id: `lib-${doc.id}`, doc }]);
      setError("");
    }
  };

  const remove = (id) => {
    setAll(itemsRef.current.filter((i) => {
      if (i.id === id && i.preview) URL.revokeObjectURL(i.preview);
      return i.id !== id;
    }));
  };

  // ---- long pasted text becomes an attachment (like a file), short text stays in the box
  const PASTE_MIN = 800;
  const pasteAsFile = (text) => {
    const words = text.trim().split(/\s+/).length;
    addFiles([new File([text], `Pasted text (${words.toLocaleString()} words).txt`, { type: "text/plain" })]);
  };

  // ---- capture the screen (desktop): one frame becomes a PNG attachment
  const captureScreen = async () => {
    setMenu(null);
    let stream;
    try {
      stream = await navigator.mediaDevices.getDisplayMedia({ video: true });
      const video = document.createElement("video");
      video.srcObject = stream;
      video.muted = true;
      await video.play();
      await new Promise((r) => requestAnimationFrame(r));
      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext("2d").drawImage(video, 0, 0);
      const blob = await new Promise((r) => canvas.toBlob(r, "image/png"));
      if (blob) {
        const stamp = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }).replace(/[:\s]/g, "-");
        addFiles([new File([blob], `Screenshot ${stamp}.png`, { type: "image/png" })]);
      }
    } catch (e) {
      if (e?.name !== "NotAllowedError" && e?.name !== "AbortError") setError("Couldn't capture the screen.");
    } finally {
      stream?.getTracks().forEach((t) => t.stop());
    }
  };

  // ---- voice input ---------------------------------------------------
  // discard=true (used when sending) throws a server recording away instead of transcribing it
  const stopVoice = (discard = false) => {
    recRef.current?.stop?.();
    if (srvRef.current) {
      if (discard) { srvRef.current.rec.cancel(); srvRef.current = null; }
      else finishServerVoice();
    }
    setListening(false);
  };

  // Nepali (and any browser without live recognition) is recorded, then transcribed by the server (Gemini)
  const startServerVoice = async (lang) => {
    try {
      const rec = await startRecording({ onAutoStop: () => finishServerVoice() });
      srvRef.current = { rec, lang: lang.split("-")[0] };
      setError("");
      setListening(true);
    } catch (e) {
      setError(
        e?.name === "NotAllowedError" || e?.name === "SecurityError"
          ? "Microphone access was blocked."
          : "Could not start the microphone."
      );
    }
  };

  const finishServerVoice = async () => {
    const cur = srvRef.current;
    if (!cur) return;
    srvRef.current = null;
    setListening(false);
    setTranscribing(true);
    try {
      const wav = await cur.rec.stop();
      if (!wav) { setError("I didn't catch that. Please try again."); return; }
      const { text } = await api.speech.transcribe(wav, cur.lang);
      if (!text) { setError("I couldn't hear any speech. Please try again."); return; }
      setError("");
      setValue((v) => (v ? v.replace(/\s+$/, "") + " " : "") + text);
      inputRef.current?.focus();
    } catch (e) {
      setError(e?.message || "Voice input failed. Please try again.");
    } finally {
      setTranscribing(false);
    }
  };

  const startVoice = (lang = voiceLang) => {
    setMenu(null);
    const serverOk = canRecord && serverVoice !== false;
    if (serverOk && (lang === "ne-NP" || !SpeechRecognition)) {
      startServerVoice(lang);
      return;
    }
    if (lang === "ne-NP" && serverVoice === false) {
      setError("Nepali voice needs the backend's /api/speech route. Restart the backend with the new files, then reload this page.");
      return;
    }
    if (!SpeechRecognition) {
      setError("Voice input isn't supported in this browser. Please use Chrome, Edge or Safari.");
      return;
    }
    const base = valueRef.current;
    const rec = new SpeechRecognition();
    rec.lang = lang;
    rec.interimResults = true;
    rec.continuous = true;
    rec.onresult = (e) => {
      let text = "";
      for (let i = 0; i < e.results.length; i++) text += e.results[i][0].transcript;
      setValue((base ? base + " " : "") + text);
    };
    rec.onerror = (e) => {
      if (e.error !== "no-speech" && e.error !== "aborted") {
        setError(e.error === "not-allowed" ? "Microphone access was blocked." : `Voice input error: ${e.error}`);
      }
      setListening(false);
    };
    rec.onend = () => setListening(false);
    recRef.current = rec;
    setError("");
    try { rec.start(); setListening(true); } catch { setListening(false); }
  };

  const toggleVoice = () => (transcribing ? null : listening ? stopVoice() : startVoice());

  const setVoicePref = (code) => {
    setVoicePrefState(code);
    try { localStorage.setItem(VOICE_KEY, code); } catch { /* ignore */ }
  };
  const voice = VOICE_LANGS.find((l) => l.code === voiceLang) ?? VOICE_LANGS[0];

  // ---- reply settings (language + length), remembered ---------------------
  const setReplyPref = (patch) => {
    const next = { ...reply, ...patch };
    setReply(next);
    try { localStorage.setItem(REPLY_KEY, JSON.stringify(next)); } catch { /* ignore */ }
  };
  const replyActive = reply.lang !== "auto" || reply.len !== "normal" || reply.src !== "all" || reply.cite;
  const replyLabel = [
    reply.lang !== "auto" ? REPLY_LANGS.find((l) => l.v === reply.lang)?.s : null,
    reply.len !== "normal" ? LENGTHS.find((l) => l.v === reply.len)?.s : null,
    reply.src !== "all" ? "Attached" : null,
    reply.cite ? "Cited" : null,
  ].filter(Boolean).join(" · ");
  const withStyle = (t) => {
    if (!t) return t;
    const parts = [t];
    if (reply.lang !== "auto") parts.push(`Reply in ${reply.lang}.`);
    const ins = LENGTHS.find((l) => l.v === reply.len)?.ins;
    if (ins) parts.push(ins);
    if (reply.src === "attached" && itemsRef.current.length) parts.push("Answer only from the attached documents.");
    if (reply.cite) parts.push("Cite the document name and page for each claim.");
    return parts.join(" ");
  };

  // ---- send ----------------------------------------------------------
  const doSend = (text) => {
    const cur = itemsRef.current;
    if (disabled || (!text && cur.length === 0)) return;
    stopVoice(true);
    onSend?.(withStyle(text), cur.filter((i) => i.file).map((i) => i.file), cur.filter((i) => i.doc).map((i) => i.doc));
    cur.forEach((i) => i.preview && URL.revokeObjectURL(i.preview));
    setAll([]);
    setValue("");
    setError("");
    setMenu(null);
  };

  const submit = (e) => {
    e.preventDefault();
    doSend(value.trim());
  };

  const pick = (e) => {
    addFiles([...e.target.files]);
    e.target.value = "";
  };

  // ---- "/" commands: type / in the box to pick a prompt -----------------
  const slashQuery = value.startsWith("/") && !/\s/.test(value) ? value.slice(1).toLowerCase() : null;
  const slashList = slashQuery === null ? [] : PROMPTS.filter((p) => p.en.toLowerCase().includes(slashQuery)).slice(0, 5);
  useEffect(() => setSlashIdx(0), [slashQuery]);
  const applyPrompt = (p) => { setValue(p.text); inputRef.current?.focus(); };

  const libraryAll = documents.filter((d) => d.workspaceId === wsId && d.status === "indexed");
  const libraryDocs = libraryAll.filter(
    (d) => d.name.toLowerCase().includes(libQuery.toLowerCase()) && (libType === "all" || typeOf(d.name) === libType)
  );
  const pickedCount = items.filter((i) => i.doc).length;
  const recent = [...libraryAll]
    .sort((a, b) => new Date(b.createdAt || b.uploadedAt || 0) - new Date(a.createdAt || a.uploadedAt || 0))
    .slice(0, 3);

  const actions = [
    { icon: Paperclip, label: "Upload from device", run: () => { setMenu(null); fileRef.current?.click(); } },
    // "capture" only opens a camera on touch devices; on desktop it is the same as Upload
    ...(isTouch ? [{ icon: Camera, label: "Scan with camera", run: () => { setMenu(null); cameraRef.current?.click(); } }] : []),
    ...(canCapture ? [{ icon: Monitor, label: "Capture screen", run: captureScreen }] : []),
    { icon: FolderOpen, label: "Choose from library", chevron: true, run: () => { setLibQuery(""); setLibType("all"); setMenu("library"); } },
  ];
  const q = menuQ.trim().toLowerCase();
  const hitActions = actions.filter((a) => a.label.toLowerCase().includes(q));
  const hitDocs = libraryAll.filter((d) => d.name.toLowerCase().includes(q)).slice(0, 5);
  const hitPrompts = PROMPTS.filter((p) => p.en.toLowerCase().includes(q) || p.text.toLowerCase().includes(q)).slice(0, 3);
  const suggestions = suggestFor(items);

  const canSend = !disabled && (value.trim() || items.length > 0);

  return (
    <form
      ref={wrapRef}
      onSubmit={submit}
      onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setDrag(false); }}
      onDrop={(e) => { e.preventDefault(); setDrag(false); addFiles([...e.dataTransfer.files]); }}
      className={`composer relative rounded-3xl ${drag ? "composer-drag" : ""}`}
    >
      {drag && (
        <div className="pointer-events-none absolute inset-0 z-40 grid place-items-center rounded-3xl bg-surface/90 text-[14px] font-medium">
          Drop to attach
        </div>
      )}

      {/* ---------------- attach menu ---------------- */}
      {menu && (
        <div ref={menuRef} onKeyDown={onMenuKey} role="menu" aria-label="Add to chat"
          className={`pop absolute bottom-full left-0 z-30 mb-2 max-h-[70vh] overflow-y-auto rounded-2xl border border-line bg-surface p-1.5 shadow-[var(--shadow-pop)] ${menu === "main" ? "w-[min(264px,92vw)]" : menu === "prefs" ? "w-[min(310px,92vw)]" : "w-[min(330px,92vw)]"}`}>
          {menu === "main" && (
            <>
              <div className="mb-1 flex items-center gap-2 rounded-lg border border-transparent bg-surface2 px-2.5 py-1.5 focus-within:border-line focus-within:bg-surface">
                <Search size={15} className="shrink-0 text-muted" />
                <input value={menuQ} onChange={(e) => setMenuQ(e.target.value)}
                  placeholder="Search files, actions or prompts"
                  onKeyDown={(e) => {
                    if (e.key === "ArrowDown") { e.preventDefault(); menuRef.current.querySelector("[data-row]")?.focus(); }
                    else if (e.key === "Enter") { e.preventDefault(); menuRef.current.querySelector("[data-row]")?.click(); }
                  }}
                  className="w-full bg-transparent text-[13.5px] outline-none placeholder:text-muted" />
              </div>

              {q ? (
                <>
                  {hitActions.map((a) => <MenuRow key={a.label} icon={a.icon} label={a.label} onClick={a.run} />)}
                  {hitDocs.map((d) => {
                    const on = items.some((i) => i.doc?.id === d.id);
                    return (
                      <MenuRow key={d.id} icon={iconFor(d.name)} tone={toneFor(d.name)} label={d.name} onClick={() => toggleDoc(d)}
                        trailing={on && <Check size={15} className="shrink-0 text-ink" />} />
                    );
                  })}
                  {hitPrompts.map((p) => (
                    <MenuRow key={p.en} icon={Sparkles} label={showNe ? p.ne : p.en} onClick={() => { applyPrompt(p); setMenu(null); }} />
                  ))}
                  {!hitActions.length && !hitDocs.length && !hitPrompts.length && (
                    <p className="px-3 py-5 text-center text-[13px] text-muted">No results</p>
                  )}
                </>
              ) : (
                <>
                  {actions.map((a) => (
                    <MenuRow key={a.label} icon={a.icon} label={a.label} chevron={a.chevron} onClick={a.run} />
                  ))}

                  {recent.length > 0 && (
                    <>
                      <Label>Recently used</Label>
                      {recent.map((d) => {
                        const on = items.some((i) => i.doc?.id === d.id);
                        return (
                          <MenuRow key={d.id} icon={iconFor(d.name)} tone={toneFor(d.name)} label={d.name} onClick={() => toggleDoc(d)}
                            trailing={on && <Check size={15} className="shrink-0 text-ink" />} />
                        );
                      })}
                    </>
                  )}
                </>
              )}
            </>
          )}

          {menu === "prefs" && (
            <div className="space-y-2.5 p-1.5">
              <p className="px-1 text-[13px] font-semibold">How should I answer?</p>
              <Seg label="Language" value={reply.lang} options={REPLY_LANGS} onChange={(v) => setReplyPref({ lang: v })} />
              <Seg label="Length" value={reply.len} options={LENGTHS} onChange={(v) => setReplyPref({ len: v })} />
              <Seg label="Sources" value={reply.src} onChange={(v) => setReplyPref({ src: v })}
                options={[{ v: "all", s: "All documents" }, { v: "attached", s: "Attached only" }]} />
              <Seg label="Dictation" value={voiceLang} onChange={setVoicePref}
                options={VOICE_LANGS.map((l) => ({ v: l.code, s: l.label }))} />
              <div className="border-t border-line pt-1.5">
                <Toggle label="Show citations" hint="Mention the document and page for each point"
                  on={reply.cite} onChange={(v) => setReplyPref({ cite: v })} />
              </div>
              {replyActive && (
                <button type="button" onClick={() => setReplyPref({ lang: "auto", len: "normal", src: "all", cite: false })}
                  className="w-full rounded-lg py-1.5 text-[12.5px] text-muted hover:bg-surface2 hover:text-ink">
                  Reset to default
                </button>
              )}
            </div>
          )}

          {menu === "library" && (
            <div>
              <SubHeader onBack={() => setMenu("main")}>
                <div className="flex flex-1 items-center gap-2 rounded-lg border border-transparent bg-surface2 px-2.5 py-1.5 focus-within:border-line focus-within:bg-surface">
                  <Search size={14} className="text-muted" />
                  <input autoFocus value={libQuery} onChange={(e) => setLibQuery(e.target.value)}
                    placeholder="Search your documents"
                    className="w-full bg-transparent text-[13.5px] outline-none placeholder:text-muted" />
                </div>
              </SubHeader>
              {libraryAll.length > 0 && (
                <div className="flex gap-1 px-1.5 pb-1.5">
                  {LIB_TYPES.map((t) => (
                    <button type="button" key={t.v} onClick={() => setLibType(t.v)}
                      className={`rounded-full px-2.5 py-1 text-[12px] transition ${libType === t.v ? "bg-brand text-on-brand" : "bg-surface2 text-muted hover:text-ink"}`}>
                      {t.s}
                    </button>
                  ))}
                </div>
              )}
              <div className="max-h-64 overflow-y-auto">
                {libraryDocs.length === 0 ? (
                  <p className="px-4 py-6 text-center text-[13px] text-muted">
                    {libraryAll.length ? "No documents match your search" : "No documents yet. Upload one to get started."}
                  </p>
                ) : (
                  libraryDocs.map((d) => {
                    const Icon = iconFor(d.name);
                    const on = items.some((i) => i.doc?.id === d.id);
                    return (
                      <button type="button" key={d.id} className={ROW} onClick={() => toggleDoc(d)}>
                        <Tile icon={Icon} tone={toneFor(d.name)} />
                        <span className="min-w-0 flex-1 truncate">{d.name}</span>
                        <span className="shrink-0 text-[11.5px] text-muted">{fmtSize(d.size ?? 0)}</span>
                        {on && <Check size={15} className="shrink-0 text-ink" />}
                      </button>
                    );
                  })
                )}
              </div>
              {pickedCount > 0 && (
                <div className="mt-1.5 flex items-center justify-between border-t border-line px-2.5 pt-2">
                  <span className="text-[12.5px] text-muted">{pickedCount} selected</span>
                  <button type="button" onClick={() => setMenu(null)}
                    className="rounded-lg bg-brand px-3 py-1 text-[12.5px] font-medium text-on-brand hover:opacity-85">
                    Done
                  </button>
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {/* ---------------- "/" prompt picker ---------------- */}
      {slashList.length > 0 && !menu && (
        <div className="pop absolute bottom-full left-0 z-30 mb-2 w-[min(264px,92vw)] rounded-2xl border border-line bg-surface p-1.5 shadow-[var(--shadow-pop)]">
          {slashList.map((p, i) => (
            <button type="button" key={p.en}
              className={`${ROW} ${i === slashIdx ? "bg-surface2" : ""}`}
              onMouseEnter={() => setSlashIdx(i)}
              onMouseDown={(e) => { e.preventDefault(); applyPrompt(p); }}>
              <Tile icon={Sparkles} />
              <span className="min-w-0 flex-1 truncate">{showNe ? p.ne : p.en}</span>
            </button>
          ))}
        </div>
      )}

      {/* ---------------- previews ---------------- */}
      {items.length > 0 && (
        <div className="flex flex-wrap gap-2 px-3 pt-3">
          {items.map((i) => {
            const name = i.file?.name ?? i.doc.name;
            if (i.preview) {
              return (
                <div key={i.id} className="group relative h-14 w-14 overflow-hidden rounded-xl border border-line">
                  <img src={i.preview} alt={name} className="h-full w-full object-cover" />
                  <button type="button" onClick={() => remove(i.id)} aria-label={`Remove ${name}`}
                    className="absolute right-0.5 top-0.5 grid h-5 w-5 place-items-center rounded-full bg-black/60 text-white opacity-90 hover:opacity-100">
                    <X size={11} />
                  </button>
                </div>
              );
            }
            const Icon = iconFor(name);
            return (
              <div key={i.id} className="flex h-9 items-center gap-2 rounded-full border border-line bg-surface2 pl-1.5 pr-1">
                <Tile icon={Icon} tone={toneFor(name)} />
                <span className="max-w-[150px] truncate text-[13px]">{name}</span>
                <button type="button" onClick={() => remove(i.id)} aria-label={`Remove ${name}`}
                  className="grid h-6 w-6 place-items-center rounded-full text-muted hover:bg-line hover:text-ink">
                  <X size={12} />
                </button>
              </div>
            );
          })}
        </div>
      )}

      {/* ---------------- input row ---------------- */}
      <div className="px-4 pt-3">
        <textarea
          ref={inputRef}
          rows={1}
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (slashList.length) {
              if (e.key === "ArrowDown") { e.preventDefault(); setSlashIdx((i) => (i + 1) % slashList.length); return; }
              if (e.key === "ArrowUp") { e.preventDefault(); setSlashIdx((i) => (i - 1 + slashList.length) % slashList.length); return; }
              if ((e.key === "Enter" || e.key === "Tab") && !e.nativeEvent.isComposing) {
                e.preventDefault();
                applyPrompt(slashList[slashIdx]);
                return;
              }
            }
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              e.currentTarget.form?.requestSubmit();
            }
          }}
          onPaste={(e) => {
            const files = [...e.clipboardData.files];
            if (files.length) { e.preventDefault(); addFiles(files); return; }
            const text = e.clipboardData.getData("text/plain");
            if (text.length > PASTE_MIN) { e.preventDefault(); pasteAsFile(text); }
          }}
          placeholder={
            transcribing
              ? "Writing down what you said…"
              : listening
              ? `Listening in ${voice.label}…`
              : items.length
              ? "Ask about these files, or tap a suggestion"
              : placeholder
          }
          className="block max-h-[200px] w-full resize-none bg-transparent text-[15.5px] leading-6 text-ink outline-none placeholder:text-muted"
        />
      </div>

      {/* smart suggestions: only when files are attached and nothing is typed */}
      {items.length > 0 && !value && (
        <div className="flex flex-wrap gap-1.5 px-3.5 pt-1.5">
          {suggestions.map((p) => (
            <button type="button" key={p.en} onClick={() => doSend(p.text)} disabled={disabled}
              className="chip rounded-full px-3 py-1 text-[12.5px] text-ink/80 disabled:opacity-40">
              {showNe ? p.ne : p.en}
            </button>
          ))}
        </div>
      )}

      <div className="flex items-center gap-1 px-2.5 pb-2.5 pt-1.5">
        <button type="button" onClick={() => setMenu((m) => (m ? null : "main"))}
          title="Add" aria-label="Add" aria-expanded={!!menu}
          className={`grid h-9 w-9 place-items-center rounded-full text-muted transition hover:bg-surface2 hover:text-ink ${menu ? "bg-surface2 text-ink" : ""}`}>
          <Plus size={20} className={`transition-transform ${menu === "main" ? "rotate-45" : ""}`} />
        </button>
        <button type="button" onClick={() => setMenu((m) => (m === "prefs" ? null : "prefs"))}
          title="Answer settings: language, length, sources" aria-label="Answer settings" aria-expanded={menu === "prefs"}
          className={`inline-flex h-9 items-center gap-1.5 rounded-full px-2.5 text-[12.5px] transition hover:bg-surface2 hover:text-ink ${menu === "prefs" ? "bg-surface2" : ""} ${replyActive ? "text-ink" : "text-muted"}`}>
          <SlidersHorizontal size={16} />
          {replyActive && <span className="max-w-[160px] truncate">{replyLabel}</span>}
        </button>
        <div className="flex-1" />
        <button type="button" onClick={toggleVoice} disabled={transcribing}
          title={transcribing ? "Transcribing…" : listening ? "Stop" : `Voice · ${voice.label}`} aria-label={listening ? "Stop voice input" : "Voice input"}
          className={`mr-0.5 grid h-9 place-items-center rounded-full transition ${listening ? "gap-1.5 bg-surface2 px-3 text-ink" : "w-9 text-muted hover:bg-surface2 hover:text-ink"}`}>
          {transcribing ? (
            <Loader2 size={18} className="animate-spin" />
          ) : listening ? (
            <span className="wave" aria-hidden="true"><i /><i /><i /><i /></span>
          ) : (
            <Mic size={18} />
          )}
        </button>
        <button
          type="submit"
          disabled={!canSend}
          className="send-btn grid h-9 w-9 place-items-center rounded-full transition hover:brightness-110 disabled:opacity-25 disabled:shadow-none"
          aria-label="Send"
        >
          <ArrowUp size={18} />
        </button>
      </div>

      {error && <p className="px-4 pb-3 text-xs text-danger">{error}</p>}

      <input ref={fileRef} type="file" multiple hidden accept={ALLOWED.join(",")} onChange={pick} />
      <input ref={cameraRef} type="file" hidden accept="image/*" capture="environment" onChange={pick} />
    </form>
  );
}