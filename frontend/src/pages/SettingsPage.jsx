import { Moon, Sun } from "lucide-react";
import { Page, PageTitle, btnGhost, card, inputCls } from "../components/ui";
import { useApp } from "../context/AppContext";
import { api } from "../lib/api";

export default function SettingsPage({ theme, setTheme, lang, onLang, navigate }) {
  const { user, setUser, workspaces, activeWorkspaceId, setActiveWorkspaceId } = useApp();

  const clearAll = () => {
    if (!window.confirm("Delete all workspaces, documents and chats stored in this browser?")) return;
    Object.keys(localStorage).filter((k) => k.startsWith("patra-") && k !== "patra-theme").forEach((k) => localStorage.removeItem(k));
    window.location.hash = "/home";
    window.location.reload();
  };

  const row = (label, children) => (
    <div className="flex flex-wrap items-center justify-between gap-3 px-5 py-4">
      <span className="text-[14.5px] font-medium">{label}</span>
      <div className="w-full sm:w-64">{children}</div>
    </div>
  );

  return (
    <Page>
      <PageTitle title="Settings" sub="Preferences and account." />
      <div className={`${card} divide-y divide-line`}>
        {row("Display name", <input className={inputCls} value={user.name} onChange={(e) => setUser({ ...user, name: e.target.value })} />)}
        {row("Theme",
          <div className="flex gap-2">
            {[["light", Sun, "Light"], ["dark", Moon, "Dark"]].map(([id, Icon, label]) => (
              <button key={id} onClick={() => setTheme(id)}
                className={`${btnGhost} flex-1 ${theme === id ? "!border-ink/50 bg-surface2" : "text-muted"}`}>
                <Icon size={15} /> {label}
              </button>
            ))}
          </div>
        )}
        {row("Language",
          <select className={inputCls} value={lang} onChange={(e) => onLang(e.target.value)}>
            <option value="en">English</option><option value="ne">नेपाली</option><option value="hi">हिन्दी</option>
          </select>
        )}
        {row("Default workspace",
          <select className={inputCls} value={activeWorkspaceId} onChange={(e) => setActiveWorkspaceId(e.target.value)}>
            {workspaces.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
        )}
        {row("Workspaces",
          <button className={`${btnGhost} w-full`} onClick={() => navigate("workspaces")}>Manage workspaces</button>
        )}
      </div>

      <div className={`${card} mt-6 flex items-center justify-between gap-4 px-5 py-4`}>
        <div>
          <p className="text-[14.5px] font-medium">Clear local data</p>
          <p className="text-xs text-muted">Removes workspaces, documents and chats saved in this browser.</p>
        </div>
        <button className={`${btnGhost} text-danger`} onClick={clearAll}>Clear data</button>
      </div>

      <div className={`${card} mt-6 flex items-center justify-between gap-4 px-5 py-4`}>
        <div>
          <p className="text-[14.5px] font-medium">Sign out</p>
          <p className="text-xs text-muted">Use a different API key.</p>
        </div>
        <button className={btnGhost} onClick={() => api.signOut()}>Sign out</button>
      </div>
    </Page>
  );
}