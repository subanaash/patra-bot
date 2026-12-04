import { useEffect, useState } from "react";
import { Building2, Check, Loader2, Pencil, Plus, Trash2, X } from "lucide-react";
import { Empty, btnGhost, btnPrimary, card, inputCls } from "../ui";
import { api } from "../../lib/api";
import { ErrorText } from "./shared";

export default function DepartmentsTab({ departments, reload }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [editing, setEditing] = useState(null); // { id, name }

  useEffect(() => { setErr(""); }, [editing]);

  const run = async (fn) => {
    setBusy(true);
    setErr("");
    try {
      await fn();
      await reload();
      return true;
    } catch (e) {
      setErr(e.message);
      return false;
    } finally {
      setBusy(false);
    }
  };

  const add = async (e) => {
    e.preventDefault();
    if (await run(() => api.admin.createDepartment(name))) setName("");
  };

  const remove = (d) => {
    if (window.confirm(`Delete the department "${d.name}"? This cannot be undone.`)) {
      run(() => api.admin.deleteDepartment(d.id));
    }
  };

  const saveName = async () => {
    if (await run(() => api.admin.renameDepartment(editing.id, editing.name))) setEditing(null);
  };

  return (
    <div className="space-y-4">
      <form onSubmit={add} className={`${card} flex flex-wrap items-end gap-3 p-4`}>
        <label className="min-w-[220px] flex-1 space-y-1.5">
          <span className="text-[13px] font-medium text-muted">New department</span>
          <input className={inputCls} placeholder="e.g. Finance" value={name} maxLength={100}
            onChange={(e) => setName(e.target.value)} />
        </label>
        <button className={btnPrimary} disabled={busy || !name.trim()}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : <Plus size={16} />} Add department
        </button>
      </form>
      <ErrorText>{err}</ErrorText>

      {departments.length === 0 ? (
        <Empty icon={Building2} title="No departments yet"
          text="Create a department, then add users to it. Each department only sees its own documents and data." />
      ) : (
        <div className={`${card} divide-y divide-line`}>
          {departments.map((d) => (
            <div key={d.id} className="flex flex-wrap items-center gap-3 px-5 py-3.5">
              {editing?.id === d.id ? (
                <input autoFocus className={`${inputCls} max-w-xs`} value={editing.name} maxLength={100}
                  onChange={(e) => setEditing({ ...editing, name: e.target.value })}
                  onKeyDown={(e) => { if (e.key === "Enter") saveName(); if (e.key === "Escape") setEditing(null); }} />
              ) : (
                <span className="min-w-0 flex-1 truncate text-[15px] font-semibold">{d.name}</span>
              )}
              <span className="text-[13px] text-muted">
                {d.user_count} user{d.user_count === 1 ? "" : "s"} · {d.document_count} document{d.document_count === 1 ? "" : "s"}
              </span>
              <div className="ml-auto flex gap-2">
                {editing?.id === d.id ? (
                  <>
                    <button className={btnGhost} onClick={saveName} disabled={busy} aria-label="Save name"><Check size={15} /></button>
                    <button className={btnGhost} onClick={() => setEditing(null)} aria-label="Cancel"><X size={15} /></button>
                  </>
                ) : (
                  <>
                    <button className={btnGhost} onClick={() => setEditing({ id: d.id, name: d.name })} aria-label="Rename"><Pencil size={15} /></button>
                    <button className={`${btnGhost} hover:!text-danger`} onClick={() => remove(d)} disabled={busy} aria-label="Delete"><Trash2 size={15} /></button>
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
      <p className="text-xs text-muted">A department can be deleted only when it has no users and no documents.</p>
    </div>
  );
}