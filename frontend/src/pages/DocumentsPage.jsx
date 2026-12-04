import { useMemo, useState } from "react";
import { File, FileSpreadsheet, FileText, Image as ImageIcon, MessageSquare, Search, Trash2 } from "lucide-react";
import { Page, PageTitle, btnGhost, card, fmtDate, fmtSize, inputCls } from "../components/ui";
import { useApp } from "../context/AppContext";
import UploadPanel from "../components/UploadPanel";

const BADGE = {
  indexed: ["Indexed", "bg-ok"],
  processed_not_indexed: ["Not indexed", "bg-warn"],
  no_text_ocr_pending: ["Needs OCR", "bg-warn"],
  uploaded_vision_pending: ["Needs OCR", "bg-warn"],
  local: ["Local only", "bg-warn"],
};

const iconFor = (name) => {
  const ext = name.split(".").pop().toLowerCase();
  if (["xlsx", "csv"].includes(ext)) return FileSpreadsheet;
  if (["jpg", "jpeg", "png", "webp"].includes(ext)) return ImageIcon;
  if (["pdf", "docx", "txt"].includes(ext)) return FileText;
  return File;
};

export default function DocumentsPage({ navigate }) {
  // `documents` from the context already contains only the active workspace's documents
  const { documents, workspaces, activeWorkspaceId, removeDocument, newConversation } = useApp();
  const [q, setQ] = useState("");
  const wsName = workspaces.find((w) => w.id === activeWorkspaceId)?.name ?? "";

  const list = useMemo(
    () => documents.filter((d) => d.name.toLowerCase().includes(q.toLowerCase())),
    [documents, q]
  );

  const remove = (d) => {
    if (!window.confirm(`Delete "${d.name}"?`)) return;
    removeDocument(d.id);
  };

  // start a chat limited to this one document
  const ask = (d) => navigate(`chat/${newConversation(d.workspaceId, [d.id])}`);

  return (
    <Page>
      <PageTitle title="Documents" sub={`Files in ${wsName}. Other workspaces keep their own documents.`} />
      <UploadPanel />
      {documents.length > 0 && (<>
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <div className="relative min-w-[220px] flex-1">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-muted" />
          <input
            className={`${inputCls} pl-9`}
            placeholder="Search documents… / खोज्नुहोस्"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </div>
      </div>

      {list.length === 0 ? (
        <p className="py-10 text-center text-muted">No documents match your search.</p>
      ) : (
        <ul className={`${card} divide-y divide-line`}>
          {list.map((d) => {
            const Icon = iconFor(d.name);
            const [label, dot] = BADGE[d.status] ?? ["Processed", "bg-muted"];
            return (
              <li key={d.id} className="flex items-center gap-4 px-4 py-3.5">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-surface2 text-muted">
                  <Icon size={18} />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-[14.5px] font-semibold">{d.name}</p>
                  <p className="text-xs text-muted">
                    {fmtSize(d.size ?? 0)} · {fmtDate(d.uploadedAt)}
                  </p>
                </div>
                <span className="hidden items-center gap-1.5 rounded-full border border-line px-2.5 py-1 text-xs text-muted sm:inline-flex"><span className={`h-1.5 w-1.5 rounded-full ${dot}`} />{label}</span>
                <button className={btnGhost} onClick={() => ask(d)}>
                  <MessageSquare size={15} /> Ask
                </button>
                <button className={`${btnGhost} !px-2.5 hover:!text-danger`} onClick={() => remove(d)} aria-label="Delete">
                  <Trash2 size={16} />
                </button>
              </li>
            );
          })}
        </ul>
      )}
      </>)}
    </Page>
  );
}