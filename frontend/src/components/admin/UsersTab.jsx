import { useState } from "react";
import { KeyRound, Loader2, Plus, Power, Trash2, Users } from "lucide-react";
import { Empty, btnGhost, btnPrimary, card, inputCls } from "../ui";
import { api, setKey } from "../../lib/api";
import { useApp } from "../../context/AppContext";
import { ErrorText, Field, KeyReveal, Modal } from "./shared";

const selectCls = `${inputCls} !py-1.5 !text-[13.5px]`;

function NewUserModal({ roles, departments, onClose, onCreated }) {
  const roleNames = Object.keys(roles);
  const [form, setForm] = useState({
    email: "", name: "", role: roleNames.includes("member") ? "member" : roleNames[0],
    department_id: departments[0]?.id ?? "",
  });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value });
  const needsDept = form.role !== "admin";

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const r = await api.admin.createUser({ ...form, department_id: form.department_id || null });
      onCreated({ user: r.user, key: r.api_key });
    } catch (e2) {
      setErr(e2.message);
      setBusy(false);
    }
  };

  return (
    <Modal title="Add user & create API key" onClose={onClose}>
      <form onSubmit={submit} className="space-y-3">
        <Field label="Full name"><input className={inputCls} value={form.name} onChange={set("name")} autoFocus /></Field>
        <Field label="Email"><input className={inputCls} type="email" value={form.email} onChange={set("email")} /></Field>
        <div className="grid grid-cols-2 gap-3">
          <Field label="Role">
            <select className={inputCls} value={form.role} onChange={set("role")}>
              {roleNames.map((r) => <option key={r} value={r}>{r}</option>)}
            </select>
          </Field>
          <Field label={needsDept ? "Department" : "Department (optional)"}>
            <select className={inputCls} value={form.department_id} onChange={set("department_id")}>
              {!needsDept && <option value="">All departments</option>}
              {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
          </Field>
        </div>
        <ErrorText>{err}</ErrorText>
        <button className={`${btnPrimary} w-full`}
          disabled={busy || !form.name.trim() || !form.email.trim() || (needsDept && !form.department_id)}>
          {busy ? <Loader2 size={16} className="animate-spin" /> : <KeyRound size={16} />} Create user & key
        </button>
      </form>
    </Modal>
  );
}

export default function UsersTab({ users, departments, roles, reload }) {
  const { user: me } = useApp();
  const [adding, setAdding] = useState(false);
  const [reveal, setReveal] = useState(null);
  const [busyId, setBusyId] = useState("");
  const [err, setErr] = useState("");

  const act = async (id, fn) => {
    setBusyId(id);
    setErr("");
    try {
      return await fn();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusyId("");
    }
  };

  const patch = (u, changes) => act(u.id, async () => { await api.admin.updateUser(u.id, changes); await reload(); });

  const rotate = (u) => {
    if (!window.confirm(`Generate a new key for ${u.name}? Their current key stops working immediately.`)) return;
    act(u.id, async () => {
      const r = await api.admin.rotateKey(u.id);
      if (u.email === me.email) setKey(r.api_key); // keep the admin signed in after rotating their own key
      setReveal({ user: r.user, key: r.api_key });
      await reload();
    });
  };

  const remove = (u) => {
    if (!window.confirm(`Delete ${u.name}? This cannot be undone. To keep their documents, deactivate instead.`)) return;
    act(u.id, async () => { await api.admin.deleteUser(u.id); await reload(); });
  };

  return (
    <div className="space-y-4">
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm text-muted">Each user signs in with their own API key. Their role and department decide what they can do and see.</p>
        <button className={`${btnPrimary} shrink-0`} onClick={() => setAdding(true)}><Plus size={16} /> Add user</button>
      </div>
      <ErrorText>{err}</ErrorText>

      {users.length === 0 ? (
        <Empty icon={Users} title="No users" />
      ) : (
        <div className={`${card} overflow-x-auto`}>
          <table className="w-full min-w-[820px] text-left text-[14px]">
            <thead className="border-b border-line text-[12px] uppercase tracking-wider text-muted">
              <tr><th className="px-5 py-3">User</th><th className="px-3 py-3">Role</th><th className="px-3 py-3">Department</th><th className="px-3 py-3">Status</th><th className="px-5 py-3 text-right">Actions</th></tr>
            </thead>
            <tbody className="divide-y divide-line">
              {users.map((u) => {
                const self = u.email === me.email;
                const busy = busyId === u.id;
                return (
                  <tr key={u.id} className={u.active ? "" : "opacity-60"}>
                    <td className="px-5 py-3">
                      <div className="font-semibold">{u.name}{self && <span className="ml-2 text-xs font-normal text-muted">(you)</span>}</div>
                      <div className="text-xs text-muted">{u.email}</div>
                    </td>
                    <td className="px-3 py-3">
                      <select className={selectCls} value={u.role} disabled={busy || self}
                        onChange={(e) => patch(u, { role: e.target.value })}>
                        {Object.keys(roles).map((r) => <option key={r} value={r}>{r}</option>)}
                      </select>
                    </td>
                    <td className="px-3 py-3">
                      <select className={selectCls} value={u.department_id ?? ""} disabled={busy}
                        onChange={(e) => patch(u, { department_id: e.target.value || null })}>
                        {u.role === "admin" && <option value="">All departments</option>}
                        {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
                      </select>
                    </td>
                    <td className="px-3 py-3">
                      <span className={`rounded-full px-2.5 py-1 text-xs font-medium ${u.active ? "bg-surface2 text-ink" : "bg-surface2 text-muted"}`}>
                        {u.active ? "Active" : "Deactivated"}
                      </span>
                    </td>
                    <td className="px-5 py-3">
                      <div className="flex justify-end gap-2">
                        <button className={btnGhost} onClick={() => rotate(u)} disabled={busy} title="Generate a new API key"><KeyRound size={15} /></button>
                        <button className={btnGhost} onClick={() => patch(u, { active: !u.active })} disabled={busy || self}
                          title={u.active ? "Deactivate (blocks sign-in)" : "Reactivate"}><Power size={15} /></button>
                        <button className={`${btnGhost} hover:!text-danger`} onClick={() => remove(u)} disabled={busy || self} title="Delete user"><Trash2 size={15} /></button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {adding && (
        <NewUserModal roles={roles} departments={departments} onClose={() => setAdding(false)}
          onCreated={async (info) => { setAdding(false); setReveal(info); await reload(); }} />
      )}
      {reveal && <KeyReveal info={reveal} onClose={() => setReveal(null)} />}
    </div>
  );
}