import { useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, Loader2, UploadCloud, XCircle } from "lucide-react";
import { card, fmtSize } from "../components/ui";
import { useApp } from "../context/AppContext";
import { api } from "../lib/api";
import { validate } from "../lib/files";

const MESSAGE = {
  indexed: "Uploaded and indexed",
  processed_not_indexed: "Saved, but indexing failed. Check the backend terminal (Gemini API key or quota?)",
  no_text_found: "Saved, but no readable text was found in this file",
};

const STATUS_ICON = {
  uploading: <Loader2 size={18} className="animate-spin text-muted" />,
  done: <CheckCircle2 size={18} className="text-ok" />,
  local: <AlertTriangle size={18} className="text-warn" />,
  error: <XCircle size={18} className="text-danger" />,
};

const capitalize = (s) => s.charAt(0).toUpperCase() + s.slice(1);

export default function UploadPanel() {
  const { workspaces, activeWorkspaceId, addDocument } = useApp();
  const wsId = activeWorkspaceId; // always upload into the workspace you are in
  const [items, setItems] = useState([]);
  const [drag, setDrag] = useState(false);
  const inputRef = useRef(null);

  const patch = (key, p) => setItems((l) => l.map((i) => (i.key === key ? { ...i, ...p } : i)));

  const handleFiles = (fileList) => {
    [...fileList].forEach(async (file) => {
      const key = `${file.name}-${Date.now()}-${Math.random()}`;
      const base = { key, name: file.name, size: file.size };
      const problem = validate(file);
      if (problem) return setItems((l) => [...l, { ...base, status: "error", message: capitalize(problem) }]);

      setItems((l) => [...l, { ...base, status: "uploading", message: "Uploading…" }]);
      try {
        const res = await api.uploadDocument(file, wsId);
        addDocument({ id: res.id, name: file.name, size: file.size, workspaceId: wsId, status: res.status });
        const text = MESSAGE[res.status] ?? "Uploaded";
        patch(key, {
          status: res.status === "indexed" ? "done" : "local",
          message: res.ocr_used ? `${text} (text read with OCR)` : text,
        });
      } catch (e) {
        if (e instanceof TypeError) {
          // server unreachable: keep a local-only record
          addDocument({ name: file.name, size: file.size, workspaceId: wsId, status: "local" });
          patch(key, { status: "local", message: "Backend not reachable. Saved in this browser only." });
        } else {
          patch(key, { status: "error", message: e.message });
        }
      }
    });
  };

  return (
    <div className="mb-6">
      <div
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); handleFiles(e.dataTransfer.files); }}
        role="button" tabIndex={0}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && inputRef.current?.click()}
        className={`flex cursor-pointer flex-col items-center gap-2.5 rounded-2xl border border-dashed px-6 py-9 text-center transition ${
          drag ? "border-ink/60 bg-surface2" : "border-line hover:bg-surface2"
        }`}
      >
        <span className="grid h-11 w-11 place-items-center rounded-full bg-surface2 text-muted"><UploadCloud size={20} /></span>
        <p className="text-[15px] font-semibold">Drop files here or click to upload</p>
        <p className="text-[13px] text-muted">PDF, Word, PowerPoint, Excel, images (OCR), text and more · up to 20 MB each</p>
        <input ref={inputRef} type="file" multiple hidden
          onChange={(e) => { handleFiles(e.target.files); e.target.value = ""; }} />
      </div>

      <p className="mt-3 text-right text-[13px] text-muted">
        Uploading to <span className="font-medium text-ink">{workspaces.find((w) => w.id === wsId)?.name}</span>
      </p>

      {items.length > 0 && (
        <ul className={`${card} mt-3 divide-y divide-line`}>
          {items.map((i) => (
            <li key={i.key} className="flex items-center gap-3 px-4 py-3">
              {STATUS_ICON[i.status]}
              <div className="min-w-0 flex-1">
                <p className="truncate text-[14.5px] font-medium">{i.name}</p>
                <p className="text-xs text-muted">{fmtSize(i.size)} · {i.message}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}