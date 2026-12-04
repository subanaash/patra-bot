import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUp, Check, Image as ImageIcon, Loader2, MessageSquare, Pencil, Search, Sparkles, Trash2, Upload } from "lucide-react";
import { GeneratedImage } from "../components/GeneratedImages";
import { useApp } from "../context/AppContext";
import { api } from "../lib/api";
import { isImage, validate } from "../lib/files";
import { useT } from "../lib/i18n";

const RATIOS = [
  { id: "1:1", w: 12, h: 12 },
  { id: "16:9", w: 16, h: 9 },
  { id: "9:16", w: 9, h: 16 },
  { id: "4:3", w: 14, h: 10.5 },
];

const iconBtn =
  "grid h-7 w-7 shrink-0 place-items-center rounded-lg text-muted transition hover:bg-surface2 hover:text-ink";
// shown on hover (always visible on touch screens)
const reveal = "opacity-0 transition group-hover/cap:opacity-100 focus-visible:opacity-100 [@media(hover:none)]:opacity-100";

// a plain label (not a button): marks pictures that were uploaded rather than created
const Badge = () => {
  const { t } = useT();
  return (
    <span className="pointer-events-none absolute left-2 top-2 rounded-md bg-surface/90 px-2 py-0.5 text-[11px] font-medium text-ink shadow-[var(--shadow)] backdrop-blur">
      {t("images.uploaded")}
    </span>
  );
};

/** Old uploads (from before originals were kept) only exist as a small preview in this browser. */
function LegacyThumb({ a }) {
  return (
    <div className="relative aspect-square w-full overflow-hidden rounded-2xl border border-line bg-surface2">
      {a.thumb && <img src={a.thumb} alt={a.name} loading="lazy" className="h-full w-full object-cover" />}
      <Badge />
    </div>
  );
}

/** Your image library: every image uploaded in chats + every image the assistant created. */
export default function ImagesPage({ onSend, navigate }) {
  const { workspaceConversations, activeWorkspaceId, addDocument, removeDocument, updateMessage } = useApp();
  const { t } = useT();
  const [prompt, setPrompt] = useState("");
  const [ratio, setRatio] = useState("1:1");
  const [tab, setTab] = useState("all"); // all | generated | uploaded
  const [query, setQuery] = useState("");
  const [remote, setRemote] = useState(null); // null = still loading

  // uploading pictures straight into the library
  const fileRef = useRef(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0); // bump to reload the list from the server

  // rename / delete: one image at a time
  const [editingKey, setEditingKey] = useState(null);
  const editingRef = useRef(null); // guards against saving twice (Enter, then blur)
  const [draft, setDraft] = useState("");
  const [confirmKey, setConfirmKey] = useState(null);
  const [busyKey, setBusyKey] = useState(null);
  const [actionError, setActionError] = useState(null); // { key, msg }

  // what the chats hold: links an image back to its chat, and finds old uploads that only have a thumbnail
  const local = useMemo(() => {
    const chatOf = new Map();
    const legacy = [];
    for (const c of workspaceConversations) {
      for (const m of c.messages || []) {
        for (const im of m.images || []) if (!chatOf.has(`g-${im.id}`)) chatOf.set(`g-${im.id}`, c.id);
        for (const a of m.attachments || []) {
          if (!(a.isImage || a.thumb)) continue;
          if (a.docId && !chatOf.has(`d-${a.docId}`)) chatOf.set(`d-${a.docId}`, c.id);
          legacy.push({ a, chatId: c.id, msgId: m.id });
        }
      }
    }
    return { chatOf, legacy };
  }, [workspaceConversations]);

  // reload the library from the server whenever the workspace changes or a new image lands in a chat
  const signal = local.chatOf.size + local.legacy.length;
  useEffect(() => {
    let alive = true;
    api
      .listImages(activeWorkspaceId)
      .then((rows) => alive && setRemote(rows))
      .catch(() => alive && setRemote((r) => r ?? []));
    return () => { alive = false; };
  }, [activeWorkspaceId, signal, reloadKey]);

  const items = useMemo(() => {
    const out = [];
    const known = new Set();
    for (const r of remote || []) {
      const uploaded = r.kind === "uploaded";
      if (uploaded && r.document_id) known.add(r.document_id);
      out.push({
        kind: r.kind,
        key: `${r.kind}-${r.id}`,
        id: r.id,
        documentId: r.document_id,
        caption: r.label || "",
        image: { id: r.id, uploaded, ...(uploaded ? { filename: r.label } : { prompt: r.label }) },
        chatId: local.chatOf.get(uploaded ? `d-${r.document_id}` : `g-${r.id}`),
      });
    }
    local.legacy.forEach(({ a, chatId, msgId }, i) => {
      if (a.docId && known.has(a.docId)) return;
      out.push({ kind: "uploaded", key: `legacy-${a.docId || "x"}-${i}`, caption: a.name || "", legacy: a, chatId, msgId });
    });
    return out;
  }, [remote, local]);

  const counts = {
    all: items.length,
    generated: items.filter((i) => i.kind === "generated").length,
    uploaded: items.filter((i) => i.kind === "uploaded").length,
  };
  const q = query.trim().toLowerCase();
  const shown = items.filter(
    (i) => (tab === "all" || i.kind === tab) && (!q || i.caption.toLowerCase().includes(q))
  );

  const sameRow = (it) => (r) => r.id === it.id && r.kind === it.kind;

  // old uploads live only in the chat message that holds them: change the attachment there
  const patchAttachments = (it, fn) => {
    const msg = workspaceConversations.find((c) => c.id === it.chatId)?.messages.find((m) => m.id === it.msgId);
    if (msg) updateMessage(it.chatId, it.msgId, { attachments: fn(msg.attachments || []) });
  };

  const startRename = (it) => {
    setConfirmKey(null);
    setActionError(null);
    editingRef.current = it.key;
    setEditingKey(it.key);
    setDraft(it.caption);
  };

  const stopRename = () => { editingRef.current = null; setEditingKey(null); };

  const saveRename = async (it) => {
    if (editingRef.current !== it.key) return;
    stopRename();
    const label = draft.trim();
    if (!label || label === it.caption) return;
    if (it.legacy) {
      patchAttachments(it, (list) => list.map((x) => (x === it.legacy ? { ...x, name: label } : x)));
      return;
    }
    setBusyKey(it.key);
    setActionError(null);
    try {
      await api.renameImage(it.kind, it.id, label);
      setRemote((rows) => rows.map((r) => (sameRow(it)(r) ? { ...r, label } : r)));
    } catch {
      setActionError({ key: it.key, msg: t("images.actionFailed") });
    } finally {
      setBusyKey(null);
    }
  };

  // an uploaded picture also lives inside the chat message it was sent in.
  // If that copy stays, the page shows it again as an "old upload" right after you delete it.
  const stripFromChats = (docId) => {
    if (!docId) return;
    for (const c of workspaceConversations) {
      for (const m of c.messages || []) {
        if ((m.attachments || []).some((a) => a.docId === docId)) {
          updateMessage(c.id, m.id, { attachments: m.attachments.filter((a) => a.docId !== docId) });
        }
      }
    }
  };

  const ignore404 = async (fn) => {
    try { await fn(); } catch (e) { if (e.status !== 404) throw e; }
  };

  const remove = async (it) => {
    if (it.legacy) {
      patchAttachments(it, (list) => list.filter((x) => x !== it.legacy));
      if (it.legacy.docId) {
        removeDocument(it.legacy.docId);
        stripFromChats(it.legacy.docId);
      }
      setConfirmKey(null);
      return;
    }
    setBusyKey(it.key);
    setActionError(null);
    try {
      if (it.kind === "uploaded") {
        // delete on the server first and wait for it, so the picture cannot come back on the next reload
        if (it.documentId) await ignore404(() => api.deleteDocument(it.documentId));
        await ignore404(() => api.deleteImage("uploaded", it.id));
        if (it.documentId) {
          removeDocument(it.documentId);
          stripFromChats(it.documentId);
        }
      } else {
        await api.deleteImage(it.kind, it.id);
      }
      setRemote((rows) => (rows || []).filter((r) => !sameRow(it)(r)));
      setConfirmKey(null);
    } catch {
      setActionError({ key: it.key, msg: t("images.actionFailed") });
    } finally {
      setBusyKey(null);
    }
  };

  const uploadFiles = async (fileList) => {
    const files = [...fileList];
    if (!files.length) return;
    setUploadError(null);
    setUploading(true);
    const problems = [];
    for (const file of files) {
      const problem = !isImage(file) ? t("images.notImage") : validate(file);
      if (problem) {
        problems.push(`${file.name}: ${problem}`);
        continue;
      }
      try {
        // the same route chat uploads use: it keeps the original picture in the Images library
        const res = await api.uploadDocument(file, activeWorkspaceId);
        addDocument({ id: res.id, name: file.name, size: file.size, workspaceId: activeWorkspaceId, status: res.status });
      } catch (e) {
        problems.push(`${file.name}: ${e.message}`);
      }
    }
    if (problems.length) setUploadError(problems.join(" · "));
    if (tab === "generated") setTab("all"); // otherwise the new pictures would be hidden by the filter
    setReloadKey((k) => k + 1);
    setUploading(false);
  };

  const create = () => {
    const text = prompt.trim();
    if (!text) return;
    // an ordinary chat message: the assistant sees an image request and makes the image
    onSend(`Create an image: ${text}. Aspect ratio ${ratio}.`);
  };

  const TABS = [
    { id: "all", label: t("images.all") },
    { id: "generated", label: t("images.generated") },
    { id: "uploaded", label: t("images.uploaded") },
  ];

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      {/* ---------- top: library (scrolls) ---------- */}
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col px-4 pb-6 pt-8 sm:px-6">
          <h1 className="text-xl font-semibold tracking-tight">{t("nav.images")}</h1>

          <div className="mb-5 mt-4 flex flex-wrap items-center gap-2">
            <div className="flex flex-wrap gap-1.5" role="tablist">
              {TABS.map((x) => {
                const on = tab === x.id;
                return (
                  <button
                    key={x.id}
                    role="tab"
                    aria-selected={on}
                    onClick={() => setTab(x.id)}
                    className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-[13px] transition ${
                      on ? "border-ink bg-surface2 font-medium text-ink" : "border-line text-muted hover:border-ink/30 hover:text-ink"
                    }`}
                  >
                    {x.label}
                    <span className="text-[11.5px] text-muted">{counts[x.id]}</span>
                  </button>
                );
              })}
            </div>
            <label className="ml-auto flex w-full items-center gap-2 rounded-full border border-line bg-surface px-3 py-1.5 sm:w-56">
              <Search size={14} className="shrink-0 text-muted" />
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t("nav.search")}
                className="w-full bg-transparent text-[13px] outline-none placeholder:text-muted"
              />
            </label>
            <button
              type="button"
              onClick={() => fileRef.current?.click()}
              disabled={uploading}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-brand px-3.5 py-1.5 text-[13px] font-medium text-on-brand transition hover:opacity-85 disabled:opacity-60"
            >
              {uploading ? <Loader2 size={14} className="animate-spin" /> : <Upload size={14} />}
              {uploading ? t("images.uploading") : t("images.upload")}
            </button>
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              multiple
              hidden
              onChange={(e) => { uploadFiles(e.target.files); e.target.value = ""; }}
            />
          </div>
          {uploadError && (
            <p role="alert" className="-mt-3 mb-4 text-[12.5px] text-danger">
              {t("images.uploadFailed")} {uploadError}
            </p>
          )}

          {remote === null && items.length === 0 ? (
            <div className="grid flex-1 place-items-center" role="status">
              <Loader2 size={22} className="animate-spin text-muted" />
            </div>
          ) : shown.length === 0 ? (
            <div className="grid flex-1 place-items-center">
              <div className="flex w-full flex-col items-center gap-3 rounded-3xl border border-dashed border-line bg-surface/40 px-6 py-16 text-center">
                <span className="grid h-12 w-12 place-items-center rounded-2xl bg-surface2 text-muted">
                  <ImageIcon size={22} strokeWidth={1.6} />
                </span>
                <p className="text-[14px] text-muted">
                  {tab === "all" && !q ? t("images.empty") : t("images.noneFilter")}
                </p>
              </div>
            </div>
          ) : (
            <div className="grid grid-cols-2 gap-4 sm:grid-cols-3">
              {shown.map((it) => (
                <div key={it.key} className="min-w-0">
                  {it.legacy ? (
                    <LegacyThumb a={it.legacy} />
                  ) : (
                    <div className="relative">
                      <GeneratedImage image={it.image} fill />
                      {it.kind === "uploaded" && <Badge />}
                    </div>
                  )}
                  {editingKey === it.key ? (
                    <form
                      onSubmit={(e) => { e.preventDefault(); saveRename(it); }}
                      className="mt-1.5 flex items-center gap-1"
                    >
                      <input
                        autoFocus
                        value={draft}
                        maxLength={120}
                        onChange={(e) => setDraft(e.target.value)}
                        onFocus={(e) => e.target.select()}
                        onBlur={() => saveRename(it)}
                        onKeyDown={(e) => { if (e.key === "Escape") stopRename(); }}
                        aria-label={t("images.renameAria", { name: it.caption })}
                        className="min-w-0 flex-1 rounded-lg border border-line bg-surface px-2 py-1 text-[12.5px] text-ink outline-none focus:border-ink/40"
                      />
                      <button type="submit" onMouseDown={(e) => e.preventDefault()} className={iconBtn} aria-label={t("common.edit")}>
                        <Check size={15} />
                      </button>
                    </form>
                  ) : confirmKey === it.key ? (
                    <div className="mt-1.5 rounded-xl border border-line bg-surface2/60 p-2.5">
                      <p className="text-[12.5px] leading-snug">
                        {t("images.confirmDelete", { name: it.caption || t("images.untitled") })}
                      </p>
                      <div className="mt-2 flex justify-end gap-2">
                        <button onClick={() => setConfirmKey(null)} disabled={busyKey === it.key}
                          className="rounded-lg px-2.5 py-1 text-[12.5px] text-muted hover:bg-surface hover:text-ink">
                          {t("common.cancel")}
                        </button>
                        <button onClick={() => remove(it)} disabled={busyKey === it.key}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-danger px-2.5 py-1 text-[12.5px] font-medium text-white hover:opacity-90 disabled:opacity-60">
                          {busyKey === it.key ? <Loader2 size={13} className="animate-spin" /> : <Trash2 size={13} />}
                          {t("common.delete")}
                        </button>
                      </div>
                    </div>
                  ) : (
                    <div className="group/cap mt-1 flex items-center gap-0.5">
                      <p className={`min-w-0 flex-1 truncate text-[12.5px] ${it.caption ? "text-ink" : "text-muted"}`} title={it.caption}>
                        {it.caption || t("images.untitled")}
                      </p>
                      <button className={`${iconBtn} ${reveal}`} onClick={() => startRename(it)}
                        aria-label={t("images.renameAria", { name: it.caption || t("images.untitled") })} title={t("images.rename")}>
                        <Pencil size={14} />
                      </button>
                      <button className={`${iconBtn} ${reveal} hover:text-danger`}
                        onClick={() => { stopRename(); setActionError(null); setConfirmKey(it.key); }}
                        aria-label={t("images.deleteAria", { name: it.caption || t("images.untitled") })} title={t("common.delete")}>
                        <Trash2 size={14} />
                      </button>
                    </div>
                  )}
                  {actionError?.key === it.key && <p className="mt-1 text-[12px] text-danger">{actionError.msg}</p>}
                  {it.chatId && (
                    <button
                      onClick={() => navigate(`chat/${it.chatId}`)}
                      className="mt-1 inline-flex items-center gap-1.5 text-[12.5px] text-muted transition hover:text-ink"
                    >
                      <MessageSquare size={13} strokeWidth={1.7} />
                      {t("images.openChat")}
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* ---------- bottom: create an image (pinned) ---------- */}
      <div className="mx-auto w-full max-w-3xl shrink-0 px-4 pb-4 pt-2 sm:px-6">
        <div className="rounded-3xl border border-line bg-surface shadow-[var(--shadow)] transition focus-within:border-ink/30">
          <textarea
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault();
                create();
              }
            }}
            rows={2}
            autoFocus
            placeholder={t("images.placeholder")}
            className="block max-h-[200px] w-full resize-none bg-transparent px-5 pt-4 text-[15.5px] leading-6 text-ink outline-none placeholder:text-muted"
          />
          <div className="flex items-center justify-between gap-3 px-3 pb-3 pt-2">
            <div className="flex flex-wrap items-center gap-1.5" role="radiogroup" aria-label="Aspect ratio">
              <Sparkles size={15} className="mr-1 hidden text-muted sm:block" />
              {RATIOS.map((r) => {
                const on = ratio === r.id;
                return (
                  <button
                    key={r.id}
                    type="button"
                    role="radio"
                    aria-checked={on}
                    onClick={() => setRatio(r.id)}
                    className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-[12.5px] transition ${
                      on ? "border-ink bg-surface2 font-medium text-ink" : "border-line text-muted hover:border-ink/30 hover:text-ink"
                    }`}
                  >
                    <span style={{ width: r.w, height: r.h }} className={`rounded-[3px] border ${on ? "border-ink" : "border-current"}`} />
                    {r.id}
                  </button>
                );
              })}
            </div>
            <button
              type="button"
              onClick={create}
              disabled={!prompt.trim()}
              aria-label={t("images.create")}
              title={t("images.create")}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-brand text-on-brand transition hover:opacity-85 disabled:opacity-25"
            >
              <ArrowUp size={18} />
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}