import { useEffect, useRef, useState } from "react";
import { FileText, Loader2, X } from "lucide-react";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";

// Side panel that shows a cited passage inside its surrounding document text, so the user can verify it.
export default function SourceViewer({ source, onClose }) {
  const { t } = useT();
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const markRef = useRef(null);

  useEffect(() => {
    if (!source) return undefined;
    let alive = true;
    setData(null);
    setError("");
    api.passage(source.document_id, source.chunk_id)
      .then((d) => alive && setData(d))
      .catch((e) => alive && setError(e.message));
    return () => { alive = false; };
  }, [source]);

  useEffect(() => { markRef.current?.scrollIntoView({ block: "center" }); }, [data]);

  useEffect(() => {
    if (!source) return undefined;
    const onKey = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [source, onClose]);

  if (!source) return null;

  const page = data?.page || source.page;

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label={t("chat.source.title")}>
      <button aria-label={t("chat.source.close")} className="absolute inset-0 bg-black/30" onClick={onClose} />
      <aside className="rise relative flex h-full w-full max-w-[520px] flex-col border-l border-line bg-surface shadow-2xl">
        <header className="flex items-start gap-3 border-b border-line px-5 py-4">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-surface2 text-muted">
            <FileText size={16} strokeWidth={1.6} />
          </span>
          <div className="min-w-0 flex-1">
            <p className="truncate text-[14.5px] font-semibold">{data?.filename || source.filename}</p>
            <p className="text-[12.5px] text-muted">
              {t("chat.source.title")} [{source.n}]{page ? ` · ${t("chat.source.page", { n: page })}` : ""}
            </p>
          </div>
          <button
            aria-label={t("chat.source.close")}
            onClick={onClose}
            className="grid h-8 w-8 place-items-center rounded-lg text-muted hover:bg-surface2 hover:text-ink"
          >
            <X size={16} />
          </button>
        </header>

        <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4 text-[14px] leading-7">
          {!data && !error && (
            <p className="flex items-center gap-2 text-muted">
              <Loader2 size={14} className="animate-spin" />
              {t("chat.source.loading")}
            </p>
          )}
          {error && <p className="text-danger">{t("chat.source.error", { msg: error })}</p>}
          {data && (
            <p className="whitespace-pre-wrap break-words text-muted">
              {data.cut_before && "… "}
              {data.before}
              <mark ref={markRef} className="rounded bg-warn/25 px-0.5 text-ink">{data.match}</mark>
              {data.after}
              {data.cut_after && " …"}
            </p>
          )}
        </div>
      </aside>
    </div>
  );
}