import { useState } from "react";
import { KeyRound, Loader2 } from "lucide-react";
import Logo from "../components/Logo";
import { btnPrimary, inputCls } from "../components/ui";
import { api, setKey } from "../lib/api";

export default function LoginPage({ onDone }) {
  const [key, setKeyText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const submit = async (e) => {
    e.preventDefault();
    setBusy(true);
    setErr("");
    try {
      const me = await api.me(key.trim());
      // a different person on the same browser must not see the previous person's cached chats
      const prev = localStorage.getItem("patra-last-user");
      if (prev && prev !== me.id) {
        Object.keys(localStorage).filter((k) => k.startsWith("patra-") && k !== "patra-theme").forEach((k) => localStorage.removeItem(k));
      }
      localStorage.setItem("patra-last-user", me.id);
      localStorage.setItem("patra-user", JSON.stringify({ name: me.name, email: me.email, role: me.role, department: me.department, language: "en" }));
      setKey(key.trim());
      onDone();
    } catch (e2) {
      setErr(e2.message || "Could not sign in.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="grid h-full place-items-center bg-bg px-6">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex flex-col items-center text-center">
          <span className="mb-4 text-ink">
            <Logo size={52} />
          </span>
          <h1 className="text-[24px] font-semibold tracking-tight">Welcome to Patra Bot</h1>
          <p className="mt-1.5 text-[14.5px] text-muted">Sign in with the API key your admin gave you.</p>
        </div>
        <form onSubmit={submit} className="space-y-3">
          <label className="block">
            <span className="sr-only">API key</span>
            <input
              className={inputCls}
              type="password"
              placeholder="patra_…"
              value={key}
              onChange={(e) => setKeyText(e.target.value)}
              autoFocus
              autoComplete="current-password"
            />
          </label>
          {err && <p role="alert" className="text-[13.5px] text-danger">{err}</p>}
          <button className={`${btnPrimary} w-full py-3`} disabled={busy || !key.trim()}>
            {busy ? <Loader2 size={16} className="animate-spin" /> : <KeyRound size={16} />} Continue
          </button>
        </form>
        <p className="mt-8 text-center text-[12px] text-muted">Smart. Simple. For Nepal.</p>
      </div>
    </div>
  );
}