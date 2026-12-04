import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle, ArrowRight, Calculator, Calendar, Check, CheckCircle2, ChevronDown, Copy, File as FileIcon,
  FileText, FolderPlus, Loader2, Mail, MessageSquare, RefreshCw, Square, ThumbsDown, ThumbsUp,
  Upload, Volume2,
} from "lucide-react";
import ChatInput from "../components/ChatInput";
import DataTable from "../components/DataTable";
import GeneratedImages from "../components/GeneratedImages";
import ActionCards from "../components/ActionCards";
import Markdown from "../components/Markdown";
import { Empty, btnPrimary, fmtSize } from "../components/ui";
import { useApp } from "../context/AppContext";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";
import { speakServer, useServerVoice } from "../lib/voice";

function StatusIcon({ status }) {
  if (status === "uploading") return <Loader2 size={13} className="animate-spin text-muted" />;
  if (status === "ready") return <CheckCircle2 size={13} className="text-ok" />;
  return <AlertTriangle size={13} className="text-warn" />;
}

function Attachment({ a }) {
  return a.thumb ? (
    <div className="relative h-20 w-20 overflow-hidden rounded-xl border border-line" title={a.note || a.name}>
      <img src={a.thumb} alt={a.name} className="h-full w-full object-cover" />
      <span className="absolute bottom-1 right-1 grid h-5 w-5 place-items-center rounded-full bg-surface/90">
        <StatusIcon status={a.status} />
      </span>
    </div>
  ) : (
    <div className="flex items-center gap-2.5 rounded-xl border border-line bg-surface px-3 py-2" title={a.note || a.name}>
      <span className="grid h-8 w-8 place-items-center rounded-lg bg-surface2 text-muted"><FileIcon size={15} /></span>
      <div className="min-w-0">
        <p className="max-w-[170px] truncate text-[13px] font-medium">{a.name}</p>
        <p className="max-w-[170px] truncate text-[11.5px] text-muted">{a.note || fmtSize(a.size)}</p>
      </div>
      <StatusIcon status={a.status} />
    </div>
  );
}

const sourceLabel = (s) =>
  typeof s === "string" ? s : s?.filename || s?.document || s?.name || s?.title || s?.source || null;

// Only the pictures attached to the message being answered (the last one), never older ones in the chat.
const imageDocIds = (messages) => {
  const last = messages[messages.length - 1];
  if (!last || last.role !== "user") return [];
  return (last.attachments || [])
    .filter((a) => a.docId && (a.isImage || /\.(png|jpe?g|webp|gif|bmp|tiff?|heic|heif)$/i.test(a.name || "")))
    .map((a) => a.docId);
};
function Sources({ sources }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const labels = [...new Set((sources || []).map(sourceLabel).filter(Boolean))];
  if (!labels.length) return null;
  return (
    <div className="mt-4">
      <button
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
        className="inline-flex items-center gap-1.5 rounded-full border border-line/80 px-3 py-1 text-[12.5px] text-muted transition duration-150 hover:border-ink/25 hover:bg-surface2 hover:text-ink"
      >
        <FileText size={13} strokeWidth={1.6} />
        {t("chat.sources")} · {labels.length}
        <ChevronDown size={13} strokeWidth={1.6} className={`transition-transform duration-150 ${open ? "rotate-180" : ""}`} />
      </button>
      {open && (
        <ul className="rise mt-2 flex flex-col gap-1 rounded-2xl border border-line/80 bg-surface p-1.5">
          {labels.map((l) => (
            <li key={l} className="flex items-center gap-2.5 rounded-xl px-2.5 py-1.5 text-[13px] text-muted">
              <FileText size={14} strokeWidth={1.6} className="shrink-0" />
              <span className="truncate">{l}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// ---------- read aloud (browser voice, free) ----------

const LOCALE = { ne: "ne-NP", hi: "hi-IN", en: "en-US" };

// preferred voice names per language (boy voices first), only used if the device has them
const PREFERRED = {
  ne: ["Sagar"],
  hi: ["Madhur", "Hemant"],
  en: ["Guy", "David", "Daniel", "Google UK English Male"],
};

// removes markdown symbols so the voice doesn't read "star star" or "pipe"
const plainText = (s = "") =>
  s
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/\*([^*]+)\*/g, "$1")
    .replace(/^#{1,6}\s+/gm, "")
    .replace(/^\s*[-*•]\s+/gm, "")
    .replace(/\|/g, " ")
    .replace(/-{3,}/g, " ")
    .replace(/[ \t]+/g, " ")
    .trim();

// which language is this text really written in? (Devanagari = Nepali/Hindi, otherwise English)
// the menu language decides between Nepali and Hindi
function speechLang(text, menuLang) {
  const dev = (text.match(/[\u0900-\u097F]/g) || []).length;
  const letters = text.replace(/[\s\d\p{P}\p{S}]/gu, "").length || 1;
  if (dev / letters > 0.3) return menuLang === "hi" ? "hi" : "ne";
  return "en";
}

// loads the device's voices (they arrive a moment after the page opens)
function useVoices() {
  const [voices, setVoices] = useState([]);
  useEffect(() => {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) return undefined;
    const synth = window.speechSynthesis;
    const load = () => setVoices(synth.getVoices());
    load();
    synth.addEventListener("voiceschanged", load);
    return () => synth.removeEventListener("voiceschanged", load);
  }, []);
  return voices;
}

// best voice for a language code. Nepali falls back to a Hindi voice (same script) if the device has no Nepali one.
// To disable that fallback, change ["ne", "hi"] to ["ne"].
function findVoice(voices, code) {
  const wanted = code === "ne" ? ["ne", "hi"] : [code];
  for (const p of wanted) {
    const list = voices.filter((v) => v.lang.toLowerCase().replace("_", "-").startsWith(p));
    if (!list.length) continue;
    const names = PREFERRED[p] || [];
    return (
      list.find((v) => names.some((n) => v.name.includes(n))) ||
      list.find((v) => /natural|online/i.test(v.name)) ||
      list[0]
    );
  }
  return null;
}

// Small dark label that appears above an icon on hover (like Claude)
function Tip({ label, children }) {
  return (
    <span className="group/tip relative inline-flex">
      {children}
      <span
        role="tooltip"
        className="pointer-events-none absolute bottom-full left-1/2 z-20 mb-1.5 -translate-x-1/2 whitespace-nowrap rounded-md bg-brand px-2 py-1 text-[11.5px] font-medium text-on-brand opacity-0 shadow-lg transition duration-150 group-hover/tip:opacity-100 group-hover/tip:delay-300 [@media(hover:none)]:hidden"
      >
        {label}
      </span>
    </span>
  );
}

const iconBtn =
  "grid h-8 w-8 place-items-center rounded-lg text-muted transition duration-150 hover:bg-surface2 hover:text-ink disabled:pointer-events-none disabled:opacity-40";

// Quiet icon row under each answer: copy, good, bad, read aloud, retry
function Actions({ text, last, onRetry, retryDisabled, canSpeak, speaking, onSpeak }) {
  const { t } = useT();
  const [done, setDone] = useState(false);
  const [vote, setVote] = useState(null);
  const pinned = last || speaking;
  return (
    <div
      className={`-ml-2 mt-3 flex items-center gap-0.5 transition duration-150 group-hover/msg:translate-y-0 group-hover/msg:opacity-100 group-focus-within/msg:translate-y-0 group-focus-within/msg:opacity-100 [@media(hover:none)]:opacity-100 ${
        pinned ? "opacity-100" : "-translate-y-0.5 opacity-0"
      }`}
    >
      <Tip label={done ? t("common.copied") : t("common.copy")}>
        <button
          aria-label={t("common.copy")}
          className={iconBtn}
          onClick={async () => {
            try { await navigator.clipboard.writeText(text); setDone(true); setTimeout(() => setDone(false), 1500); } catch {}
          }}
        >
          {done ? <Check size={16} strokeWidth={1.6} /> : <Copy size={16} strokeWidth={1.6} />}
        </button>
      </Tip>

      <Tip label="Good response">
        <button
          aria-label="Good response"
          className={`${iconBtn} ${vote === "up" ? "!text-ink" : ""}`}
          onClick={() => setVote(vote === "up" ? null : "up")}
        >
          <ThumbsUp size={16} strokeWidth={1.6} fill={vote === "up" ? "currentColor" : "none"} />
        </button>
      </Tip>

      <Tip label="Bad response">
        <button
          aria-label="Bad response"
          className={`${iconBtn} ${vote === "down" ? "!text-ink" : ""}`}
          onClick={() => setVote(vote === "down" ? null : "down")}
        >
          <ThumbsDown size={16} strokeWidth={1.6} fill={vote === "down" ? "currentColor" : "none"} />
        </button>
      </Tip>

      {canSpeak && (
        <Tip label={speaking ? "Stop" : "Read aloud"}>
          <button
            aria-label={speaking ? "Stop reading" : "Read aloud"}
            className={`${iconBtn} ${speaking ? "!text-ink" : ""}`}
            onClick={onSpeak}
          >
            {speaking ? <Square size={14} strokeWidth={1.6} fill="currentColor" /> : <Volume2 size={16} strokeWidth={1.6} />}
          </button>
        </Tip>
      )}

      {last && (
        <Tip label="Retry">
          <button aria-label="Retry" className={iconBtn} onClick={onRetry} disabled={retryDisabled}>
            <RefreshCw size={16} strokeWidth={1.6} />
          </button>
        </Tip>
      )}
    </div>
  );
}

function Typing({ label }) {
  return (
    <div className="flex items-center gap-2 text-[14px] text-muted" role="status">
      <span className="flex gap-1" aria-hidden>
        <span className="typing-dot h-1.5 w-1.5 rounded-full bg-muted" />
        <span className="typing-dot h-1.5 w-1.5 rounded-full bg-muted" />
        <span className="typing-dot h-1.5 w-1.5 rounded-full bg-muted" />
      </span>
      {label}
    </div>
  );
}

export default function ChatPage({ chatId, navigate }) {
  const { user, conversations, allDocuments, appendMessage, updateMessage, sendMessage, claimReports } = useApp();
  const { t, lang } = useT();
  const conv = conversations.find((c) => c.id === chatId);
  const [busy, setBusy] = useState(false);
  const [retryingId, setRetryingId] = useState(null);
  const [speakingId, setSpeakingId] = useState(null);
  const asked = useRef(new Set());
  const endRef = useRef(null);
  const voices = useVoices();
  const serverVoice = useServerVoice();  // Gemini voice from the backend (reads Nepali even if the device has no Nepali voice)
  const stopServerRef = useRef(null);

  // stops the device voice and the server voice
  const stopSpeaking = () => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
    stopServerRef.current?.();
    stopServerRef.current = null;
  };

  // documents of THIS chat's workspace only (never another workspace's)
  const convWs = conv?.workspaceId || "default";
  const wsDocs = allDocuments.filter((d) => conv && (d.workspaceId || "default") === convWs && d.status === "indexed");
  const scopeDocs = conv?.documentIds?.length ? wsDocs.filter((d) => conv.documentIds.includes(d.id)) : [];
  const canSearch = wsDocs.length > 0;

  // Starter prompts (3 only): about the documents when the workspace has some, otherwise general work tasks
  const suggestions = canSearch
    ? [
        { icon: FileText, text: t("chat.sugDoc1") },
        { icon: Calendar, text: t("chat.sugDoc2") },
        { icon: AlertTriangle, text: t("chat.sugDoc3") },
      ]
    : [
        { icon: Mail, text: t("chat.sug1") },
        { icon: Calculator, text: t("chat.sug2") },
        { icon: FileText, text: t("chat.sug3") },
      ];
  const uploading = !!conv?.messages.some((m) => m.pending);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [conv?.messages.length, busy, uploading, retryingId]);

  // stop talking when leaving the chat or changing the language
  useEffect(() => {
    return stopSpeaking;
  }, [chatId]);

  useEffect(() => {
    stopSpeaking();
    setSpeakingId(null);
  }, [lang]);

  // reads with the voices installed on this device
  const speakOnDevice = (m, text, code, voice) => {
    const synth = window.speechSynthesis;
    // read sentence by sentence (long text can otherwise stop halfway in Chrome)
    const parts = (text.match(/[^.।?!\n]+[.।?!]?/g) || [text]).map((p) => p.trim()).filter(Boolean);
    parts.forEach((part, i) => {
      const u = new SpeechSynthesisUtterance(part);
      u.lang = voice?.lang || LOCALE[code];
      if (voice) u.voice = voice;
      if (i === parts.length - 1) {
        const stop = () => setSpeakingId((id) => (id === m.id ? null : id));
        u.onend = stop;
        u.onerror = stop;
      }
      synth.speak(u);
    });
  };

  const speak = (m) => {
    if (speakingId === m.id) {
      stopSpeaking();
      setSpeakingId(null);
      return;
    }
    stopSpeaking();

    const text = plainText(m.text);
    const code = speechLang(text, lang);
    const voice = findVoice(voices, code);
    // a device voice in exactly this language (a Hindi voice standing in for Nepali does not count)
    const exact = !!voice && voice.lang.toLowerCase().replace("_", "-").startsWith(code);

    setSpeakingId(m.id);
    if (serverVoice && !exact) {
      // Gemini reads Nepali / Hindi / English; if it fails, fall back to whatever the device has
      const done = () => setSpeakingId((id) => (id === m.id ? null : id));
      stopServerRef.current = speakServer(text, code, {
        onEnd: done,
        onError: () => {
          stopServerRef.current = null;
          if (voice) speakOnDevice(m, text, code, voice);
          else done();
        },
      });
      return;
    }
    speakOnDevice(m, text, code, voice);
  };

  // one place that talks to the backend, used by both the normal answer and Retry
  const askBackend = (text, history, imageDocumentIds = []) =>
    api.chat(text, {
      workspaceId: convWs,
      conversationId: conv.id,
      // nothing picked: search all documents of this workspace, so other workspaces can never leak in
      documentIds: conv.documentIds?.length ? conv.documentIds : wsDocs.map((d) => d.id),
      imageDocumentIds,
      history,
      mode: canSearch ? "auto" : "general",
      language: lang, // the bot answers in the language picked in the menu
    });

  // answer the last user message once its files (if any) are uploaded
  useEffect(() => {
    if (!conv) return;
    const last = conv.messages[conv.messages.length - 1];
    if (!last || last.role !== "user" || last.pending || asked.current.has(last.id)) return;
    asked.current.add(last.id);
    setBusy(true);
    const history = conv.messages.slice(0, -1).map(({ role, text }) => ({ role, content: text }));
    askBackend(last.text, history, imageDocIds(conv.messages))
      .then((r) => {
                appendMessage(conv.id, { role: "assistant", text: r.answer, table: r.table, sources: r.sources, images: r.images, actions: r.actions });

        claimReports(convWs); // a report saved by this answer belongs to this workspace
      })
      .catch((e) =>
        appendMessage(conv.id, {
          role: "assistant",
          error: true,
          text: t("chat.error", { msg: e.message }),
        })
      )
      .finally(() => setBusy(false));
  }, [conv, appendMessage, claimReports, canSearch]);

  // Retry: ask the same question again (in the current menu language) and replace that answer in place
  const retry = (m) => {
    const idx = conv.messages.findIndex((x) => x.id === m.id);
    const userMsg = conv.messages[idx - 1];
    if (!userMsg || userMsg.role !== "user") return;
    if (speakingId === m.id) {
      stopSpeaking();
      setSpeakingId(null);
    }
    const history = conv.messages.slice(0, idx - 1).map(({ role, text }) => ({ role, content: text }));
    setRetryingId(m.id);
    askBackend(userMsg.text, history, imageDocIds(conv.messages.slice(0, idx)))
      .then((r) => {
        updateMessage(conv.id, m.id, { text: r.answer, table: r.table, sources: r.sources, images: r.images, actions: r.actions, error: false });
        claimReports(convWs);
      })
      .catch((e) =>
        updateMessage(conv.id, m.id, { error: true, text: t("chat.error", { msg: e.message }) })
      )
      .finally(() => setRetryingId(null));
  };

  if (!conv) {
    return (
      <div className="mx-auto w-full max-w-xl px-6 py-16">
        <Empty icon={MessageSquare} title={t("chat.notFound.title")} text={t("chat.notFound.text")}>
          <button className={btnPrimary} onClick={() => navigate("home")}>{t("chat.backDash")}</button>
        </Empty>
      </div>
    );
  }

  const isEmpty = conv.messages.length === 0;

  const userName = user?.name?.split(" ")[0];
  const send = (text, files, libDocs) => sendMessage(conv.id, text, files, convWs, libDocs);

  const scopeBanner = scopeDocs.length > 0 && (
    <div className="flex flex-wrap items-center justify-center gap-2 border-b border-line/70 px-4 py-2 text-[12.5px] text-muted">
      <span>{t("chat.chattingWith")}</span>
      {scopeDocs.map((d) => (
        <span key={d.id} className="inline-flex max-w-[220px] items-center gap-1.5 rounded-full border border-line bg-surface px-2.5 py-0.5 text-ink">
          <FileText size={12} className="shrink-0 text-muted" /> <span className="truncate">{d.name}</span>
        </span>
      ))}
    </div>
  );

  // ---- brand-new chat: greeting, shortcuts, then suggestions ABOVE the composer ----
  if (isEmpty) {
    const shortcuts = [
      { icon: FolderPlus, title: t("ws.new"), sub: t("chat.newWs.sub"), to: "workspaces" },
      { icon: Upload, title: t("chat.upload.title"), sub: t("chat.upload.sub"), to: "documents" },
    ];
    return (
      <div className="flex min-h-0 flex-1 flex-col">
        {scopeBanner}
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="flex min-h-full flex-col items-center justify-center px-5 py-10 text-center sm:px-8">

            {/* hero: greeting, name, tagline */}
            <div className="relative flex flex-col items-center">
              <span className="rise-slow relative inline-flex items-center gap-2 rounded-full border border-line bg-surface px-3.5 py-1.5 text-[13px] text-muted shadow-[var(--shadow)]" style={{ "--d": "0.05s" }}>
                <span className="h-1.5 w-1.5 rounded-full bg-ok" />
                नमस्ते{userName ? `, ${userName}` : ""}
              </span>

              <h1 className="wordmark rise-slow relative mt-6 text-[56px] leading-[1.02] sm:text-[88px]" style={{ "--d": "0.1s" }}>
                Patra Bot
              </h1>
              <p className="rise-slow relative mt-6 font-deva-serif text-[19px] font-semibold text-ink sm:text-[23px]" style={{ "--d": "0.15s" }}>
                तपाईंको ज्ञान। जोडिएको। बुझिएको।
              </p>
              <p className="rise-slow relative mt-2 text-[15.5px] tracking-[0.01em] text-muted sm:text-[17px]" style={{ "--d": "0.2s" }}>
                Your knowledge. Connected. Understood.
              </p>
            </div>

            <div className="rise-slow relative mt-10 grid w-full max-w-[580px] gap-3 sm:grid-cols-2" style={{ "--d": "0.25s" }}>
              {shortcuts.map(({ icon: Icon, title, sub, to }) => (
                <button key={to} onClick={() => navigate(to)}
                  className="action-card group flex items-center gap-3.5 rounded-2xl px-4 py-3.5 text-left">
                  <span className="well grid h-11 w-11 shrink-0 place-items-center rounded-xl"><Icon size={19} strokeWidth={1.7} /></span>
                  <span className="min-w-0 flex-1 leading-tight">
                    <span className="block text-[14.5px] font-semibold">{title}</span>
                    <span className="mt-0.5 block truncate text-[12.5px] text-muted">{sub}</span>
                  </span>
                  <ArrowRight size={16} className="text-muted transition group-hover:translate-x-0.5 group-hover:text-ink" />
                </button>
              ))}
            </div>

            <div className="rise-slow relative mt-8 w-full max-w-[720px] text-left" style={{ "--d": "0.3s" }}>
              {/* 3 small pill suggestions, placed above the composer */}
              <div className="mb-4 flex flex-wrap justify-center gap-2">
                {suggestions.map(({ icon: Icon, text }) => (
                  <button key={text} onClick={() => sendMessage(conv.id, text, [], convWs)}
                    className="chip inline-flex max-w-full items-center gap-2 rounded-full px-3.5 py-1.5 text-left text-[13px] leading-snug text-ink/80">
                    <Icon size={14} strokeWidth={1.7} className="shrink-0 text-brand" />
                    <span className="truncate">{text}</span>
                  </button>
                ))}
              </div>

              <div className="rounded-3xl shadow-[0_18px_40px_-24px_rgba(15,25,56,0.35)]">
                <ChatInput autoFocus placeholder={t("chat.placeholder")} disabled={busy || uploading} onSend={send} />
              </div>
              <p className="mt-5 text-center text-[12px] text-muted">{t("chat.disclaimer")}</p>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const lastId = conv.messages[conv.messages.length - 1]?.id;

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {scopeBanner}

      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex w-full max-w-3xl flex-col gap-8 px-4 py-8 sm:px-6">
          {conv.messages.map((m) =>
            m.role === "user" ? (
              <div key={m.id} className="rise flex flex-col items-end gap-2">
                {m.attachments?.length > 0 && (
                  <div className="flex max-w-[85%] flex-wrap justify-end gap-2">
                    {m.attachments.map((a, i) => <Attachment key={i} a={a} />)}
                  </div>
                )}
                <div className="max-w-[85%] rounded-3xl bg-surface2 px-4 py-2.5">
                  <p className="whitespace-pre-wrap break-words text-[15px] leading-7">{m.text}</p>
                </div>
              </div>
            ) : retryingId === m.id ? (
              <div key={m.id}>
                <Typing label={t("chat.thinking")} />
              </div>
            ) : (
              <div key={m.id} className="group/msg rise min-w-0">
                {m.error ? (
                  <div className="rounded-xl border border-danger/30 px-4 py-3 text-[14px] text-danger">
                    <p className="whitespace-pre-wrap">{m.text}</p>
                  </div>
                ) : (
                  <Markdown text={m.text} />
                )}
                {m.table?.columns?.length > 0 && <DataTable columns={m.table.columns} rows={m.table.rows} />}
                {m.images?.length > 0 && <GeneratedImages images={m.images} />}
                {m.actions?.length > 0 && (
                  <ActionCards actions={m.actions} onChange={(next) => updateMessage(conv.id, m.id, { actions: next })} />
                )}
                {!m.error && <Sources sources={m.sources} />}
                <Actions
                  text={m.text}
                  last={m.id === lastId}
                  onRetry={() => retry(m)}
                  retryDisabled={busy || uploading || !!retryingId}
                  canSpeak={!m.error && (!!serverVoice || !!findVoice(voices, speechLang(plainText(m.text), lang)))}
                  speaking={speakingId === m.id}
                  onSpeak={() => speak(m)}
                />
              </div>
            )
          )}

          {(busy || uploading) && <Typing label={uploading ? t("chat.reading") : t("chat.thinking")} />}
          <div ref={endRef} />
        </div>
      </div>

      <div className="mx-auto w-full max-w-3xl shrink-0 px-4 pb-3 sm:px-6">
        <ChatInput
          autoFocus
          placeholder={t("chat.placeholder")}
          disabled={busy || uploading}
          onSend={send}
        />
        <p className="mt-2.5 text-center text-[12px] text-muted">
          {t("chat.disclaimer")}
        </p>
      </div>
    </div>
  );
}