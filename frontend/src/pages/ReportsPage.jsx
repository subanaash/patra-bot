import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle, ArrowLeft, Check, ChevronRight, ClipboardList, Copy, Download, Loader2, MessageSquarePlus,
  Pencil, Printer, Search, Trash2, X,
} from "lucide-react";
import { Empty, Page, PageTitle, btnGhost, btnPrimary, card, inputCls } from "../components/ui";
import Markdown from "../components/Markdown";
import DataTable from "../components/DataTable";
import { useApp } from "../context/AppContext";
import { api } from "../lib/api";
import { downloadText, printMarkdown } from "../lib/export";
import { useT } from "../lib/i18n";

const KNOWN_KINDS = ["summary", "analysis", "comparison", "other"];
const kindLabel = (t, k) =>
  KNOWN_KINDS.includes(k) ? t(`rep.kind.${k}`) : k ? k[0].toUpperCase() + k.slice(1) : t("rep.kind.report");

const btnDanger =
  "inline-flex items-center gap-1.5 rounded-lg border border-danger/40 px-3 py-1.5 text-[13px] font-medium text-danger transition hover:bg-danger/10 disabled:opacity-50";
const iconBtn =
  "grid h-8 w-8 shrink-0 place-items-center rounded-lg text-muted transition hover:bg-surface2 hover:text-ink";

function ErrorBox({ message, onRetry }) {
  const { t } = useT();
  return (
    <div className="flex items-center gap-3 rounded-2xl border border-danger/30 px-4 py-3 text-[14px] text-danger">
      <AlertTriangle size={18} className="shrink-0" />
      <p className="flex-1">{message}</p>
      {onRetry && <button className={btnGhost} onClick={onRetry}>{t("common.tryAgain")}</button>}
    </div>
  );
}

function Skeleton() {
  const { t } = useT();
  return (
    <ul className={`${card} divide-y divide-line`} aria-busy="true" aria-label={t("rep.loadingAria")}>
      {[0, 1, 2, 3].map((i) => (
        <li key={i} className="flex items-center gap-4 px-4 py-4">
          <span className="h-10 w-10 animate-pulse rounded-xl bg-surface2" />
          <span className="flex-1 space-y-2">
            <span className="block h-3.5 w-1/2 animate-pulse rounded bg-surface2" />
            <span className="block h-3 w-1/4 animate-pulse rounded bg-surface2" />
          </span>
        </li>
      ))}
    </ul>
  );
}

/* ----------------------------- list ----------------------------- */
function ReportList({ navigate }) {
  // `reports` from the context already contains only the active workspace's reports
  const { newConversation, reports, reportsLoaded, refreshReports } = useApp();
  const { t, ago } = useT();
  const [error, setError] = useState("");
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("all");

  // rename / delete state (one row at a time)
  const [editingId, setEditingId] = useState(null);
  const [draft, setDraft] = useState("");
  const [confirmId, setConfirmId] = useState(null);
  const [busyId, setBusyId] = useState(null);
  const [actionError, setActionError] = useState("");

  const load = useCallback(() => {
    setError("");
    refreshReports().catch((e) => setError(e.message));
  }, [refreshReports]);
  useEffect(load, [load]);

  const kinds = useMemo(() => [...new Set((reports || []).map((r) => r.kind))], [reports]);
  const list = useMemo(
    () => (reports || []).filter((r) => (kind === "all" || r.kind === kind) && r.title.toLowerCase().includes(q.toLowerCase())),
    [reports, q, kind]
  );

  const startChat = () => navigate(`chat/${newConversation()}`);

  const startRename = (r) => {
    setConfirmId(null);
    setActionError("");
    setEditingId(r.id);
    setDraft(r.title);
  };

  const saveRename = async (r) => {
    const title = draft.trim();
    if (!title || title === r.title) { setEditingId(null); return; }
    setBusyId(r.id);
    setActionError("");
    try {
      await api.reports.update(r.id, { title });
      await refreshReports().catch(() => {});
      setEditingId(null);
    } catch (e) {
      setActionError(e.message);
    } finally {
      setBusyId(null);
    }
  };

  const remove = async (r) => {
    setBusyId(r.id);
    setActionError("");
    try {
      await api.reports.remove(r.id);
      await refreshReports().catch(() => {});
    } catch (e) {
      setActionError(e.message);
    } finally {
      setConfirmId(null);
      setBusyId(null);
    }
  };

  return (
    <Page>
      <PageTitle title={t("rep.title")} sub={t("rep.sub")} />
      {error ? (
        <ErrorBox message={t("rep.loadError", { msg: error })} onRetry={load} />
      ) : !reportsLoaded ? (
        <Skeleton />
      ) : reports.length === 0 ? (
        <Empty icon={ClipboardList} title={t("rep.empty.title")} text={t("rep.empty.text")}>
          <button className={btnPrimary} onClick={startChat}><MessageSquarePlus size={16} /> {t("rep.startChat")}</button>
        </Empty>
      ) : (
        <>
          <div className="mb-5 flex flex-wrap items-center gap-3">
            <div className="relative min-w-[220px] flex-1">
              <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
              <input className={`${inputCls} pl-9`} placeholder={t("rep.searchPh")} value={q}
                onChange={(e) => setQ(e.target.value)} aria-label={t("rep.searchAria")} />
            </div>
            {kinds.length > 1 && (
              <div className="flex flex-wrap gap-1.5" role="group" aria-label={t("rep.filterAria")}>
                {["all", ...kinds].map((k) => (
                  <button key={k} onClick={() => setKind(k)} aria-pressed={kind === k}
                    className={`rounded-full border px-3 py-1.5 text-[13px] transition ${
                      kind === k ? "border-ink/40 bg-surface2 font-medium" : "border-line text-muted hover:bg-surface2"}`}>
                    {k === "all" ? t("rep.all") : kindLabel(t, k)}
                  </button>
                ))}
              </div>
            )}
          </div>

          {actionError && <div className="mb-4"><ErrorBox message={actionError} /></div>}

          {list.length === 0 ? (
            <p className="py-10 text-center text-muted">{t("rep.noMatch")}</p>
          ) : (
            <ul className={`${card} divide-y divide-line`}>
              {list.map((r) => (
                <li key={r.id} className="flex items-center gap-1 pr-3">
                  {editingId === r.id ? (
                    <div className="flex min-w-0 flex-1 items-center gap-3 px-4 py-3">
                      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-surface2 text-muted"><ClipboardList size={18} /></span>
                      <input
                        className={`${inputCls} flex-1`}
                        value={draft}
                        maxLength={200}
                        autoFocus
                        aria-label={t("rep.titleAria")}
                        onChange={(e) => setDraft(e.target.value)}
                        onKeyDown={(e) => {
                          if (e.key === "Enter") saveRename(r);
                          if (e.key === "Escape") setEditingId(null);
                        }}
                      />
                      <button className={iconBtn} aria-label={t("rep.saveTitle")} disabled={busyId === r.id} onClick={() => saveRename(r)}>
                        {busyId === r.id ? <Loader2 size={16} className="animate-spin" /> : <Check size={16} />}
                      </button>
                      <button className={iconBtn} aria-label={t("common.cancel")} onClick={() => setEditingId(null)}><X size={16} /></button>
                    </div>
                  ) : confirmId === r.id ? (
                    <div className="flex min-w-0 flex-1 flex-wrap items-center gap-3 px-4 py-3">
                      <p className="min-w-0 flex-1 text-[14px]">{t("rep.confirmRow", { title: r.title })}</p>
                      <button className={btnGhost} onClick={() => setConfirmId(null)} disabled={busyId === r.id}>{t("common.cancel")}</button>
                      <button className={btnDanger} onClick={() => remove(r)} disabled={busyId === r.id}>
                        {busyId === r.id ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />} {t("common.delete")}
                      </button>
                    </div>
                  ) : (
                    <>
                      <button onClick={() => navigate(`reports/${r.id}`)}
                        className="flex min-w-0 flex-1 items-center gap-4 px-4 py-3.5 text-left transition hover:bg-surface2/60">
                        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-surface2 text-muted"><ClipboardList size={18} /></span>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-[14.5px] font-semibold">{r.title}</span>
                          <span className="text-xs text-muted">{kindLabel(t, r.kind)} · {ago(r.created_at)}</span>
                        </span>
                        <ChevronRight size={16} className="shrink-0 text-muted" />
                      </button>
                      <button className={iconBtn} aria-label={t("rep.renameAria", { title: r.title })} title={t("rep.rename")} onClick={() => startRename(r)}>
                        <Pencil size={15} />
                      </button>
                      <button className={`${iconBtn} hover:text-danger`} aria-label={t("rep.deleteAria", { title: r.title })} title={t("common.delete")}
                        onClick={() => { setEditingId(null); setActionError(""); setConfirmId(r.id); }}>
                        <Trash2 size={15} />
                      </button>
                    </>
                  )}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </Page>
  );
}

/* ---------------------------- detail ---------------------------- */
function ReportView({ id, navigate }) {
  const { reportInActiveWorkspace, refreshReports } = useApp();
  const { t, date } = useT();
  const [report, setReport] = useState(null);
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);
  const [note, setNote] = useState("");

  // edit / delete state
  const [editing, setEditing] = useState(false);
  const [titleDraft, setTitleDraft] = useState("");
  const [contentDraft, setContentDraft] = useState("");
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [actionError, setActionError] = useState("");

  const load = useCallback(() => {
    setError("");
    setReport(null);
    setEditing(false);
    setConfirmDelete(false);
    api.reports.get(id).then(setReport).catch((e) => setError(e.message));
  }, [id]);
  useEffect(load, [load]);

  const back = (
    <button className={`${btnGhost} mb-5`} onClick={() => navigate("reports")}><ArrowLeft size={15} /> {t("rep.allReports")}</button>
  );

  if (error) {
    const notFound = error === "Report not found.";
    return <Page>{back}<ErrorBox message={notFound ? t("rep.notFound") : error} onRetry={notFound ? null : load} /></Page>;
  }
  if (!report) return <Page>{back}<div className="grid place-items-center py-20 text-muted"><Loader2 className="animate-spin" /></div></Page>;

  if (!reportInActiveWorkspace(report)) {
    return <Page>{back}<ErrorBox message={t("rep.otherWs")} /></Page>;
  }

  const copy = async () => {
    try { await navigator.clipboard.writeText(`# ${report.title}\n\n${report.content}`); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch {}
  };
  const print = () => setNote(printMarkdown(report.title, report.content, report.data) ? "" : t("rep.popups"));

  const startEdit = () => {
    setActionError("");
    setConfirmDelete(false);
    setTitleDraft(report.title);
    setContentDraft(report.content);
    setEditing(true);
  };

  const saveEdit = async () => {
    const title = titleDraft.trim();
    if (!title) { setActionError(t("rep.titleEmpty")); return; }
    setSaving(true);
    setActionError("");
    try {
      const updated = await api.reports.update(id, { title, content: contentDraft });
      setReport(updated);
      setEditing(false);
      refreshReports().catch(() => {});
    } catch (e) {
      setActionError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const doDelete = async () => {
    setSaving(true);
    setActionError("");
    try {
      await api.reports.remove(id);
      refreshReports().catch(() => {});
      navigate("reports");
    } catch (e) {
      setActionError(e.message);
      setConfirmDelete(false);
      setSaving(false);
    }
  };

  const table = report.data?.columns?.length ? report.data : null;

  return (
    <Page>
      {back}
      <div className="mb-6 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          {editing ? (
            <input
              className={`${inputCls} text-[18px] font-semibold`}
              value={titleDraft}
              maxLength={200}
              aria-label={t("rep.titleAria")}
              onChange={(e) => setTitleDraft(e.target.value)}
            />
          ) : (
            <h1 className="text-[22px] font-semibold tracking-tight">{report.title}</h1>
          )}
          <p className="mt-1 text-[13.5px] text-muted">{kindLabel(t, report.kind)} · {date(report.created_at)}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {editing ? (
            <>
              <button className={btnGhost} onClick={() => setEditing(false)} disabled={saving}><X size={15} /> {t("common.cancel")}</button>
              <button className={btnPrimary} onClick={saveEdit} disabled={saving}>
                {saving ? <Loader2 size={15} className="animate-spin" /> : <Check size={15} />} {t("rep.saveChanges")}
              </button>
            </>
          ) : (
            <>
              <button className={btnGhost} onClick={copy}>{copied ? <Check size={15} /> : <Copy size={15} />} {copied ? t("common.copied") : t("common.copy")}</button>
              <button className={btnGhost} onClick={() => downloadText(report.title, `# ${report.title}\n\n${report.content}`)}><Download size={15} /> {t("common.download")}</button>
              <button className={btnGhost} onClick={print}><Printer size={15} /> {t("rep.print")}</button>
              <button className={btnGhost} onClick={startEdit}><Pencil size={15} /> {t("common.edit")}</button>
              <button className={btnDanger} onClick={() => { setActionError(""); setConfirmDelete(true); }}><Trash2 size={14} /> {t("common.delete")}</button>
            </>
          )}
        </div>
      </div>

      {note && <p className="mb-4 text-[13px] text-warn">{note}</p>}
      {actionError && <div className="mb-4"><ErrorBox message={actionError} /></div>}

      {confirmDelete && (
        <div className="mb-4 flex flex-wrap items-center gap-3 rounded-2xl border border-danger/30 px-4 py-3 text-[14px]">
          <p className="min-w-0 flex-1 text-danger">{t("rep.confirmDelete")}</p>
          <button className={btnGhost} onClick={() => setConfirmDelete(false)} disabled={saving}>{t("common.cancel")}</button>
          <button className={btnDanger} onClick={doDelete} disabled={saving}>
            {saving ? <Loader2 size={14} className="animate-spin" /> : <Trash2 size={14} />} {t("rep.yesDelete")}
          </button>
        </div>
      )}

      <article className={`${card} px-5 py-6 sm:px-8`}>
        {editing ? (
          <>
            <textarea
              className={`${inputCls} min-h-[380px] w-full resize-y font-mono text-[13.5px] leading-relaxed`}
              value={contentDraft}
              onChange={(e) => setContentDraft(e.target.value)}
              aria-label={t("rep.textAria")}
            />
            <p className="mt-2 text-[12.5px] text-muted">
              {t("rep.mdHint")}{table ? t("rep.tableNote") : ""}
            </p>
          </>
        ) : (
          <Markdown text={report.content} />
        )}
        {table && <DataTable columns={table.columns} rows={table.rows || []} title={report.title} />}
      </article>
    </Page>
  );
}

export default function ReportsPage({ reportId, navigate }) {
  return reportId ? <ReportView id={reportId} navigate={navigate} /> : <ReportList navigate={navigate} />;
}