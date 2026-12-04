import { useEffect, useRef, useState } from "react";
import {
  Check, ChevronDown, ClipboardList, FileText, Globe, Image as ImageIcon, LayoutDashboard, Languages, LogOut, Moon,
  PanelLeftClose, PanelLeftOpen, Search, Settings, ShieldCheck, SquarePen, Sun, X,
} from "lucide-react";
import Logo from "./Logo";
import RecentChats from "./RecentChats";
import SearchModal from "./SearchModal";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";

// Keep this list short: every extra tab makes the sidebar harder to scan.
const MAIN_NAV = [
  { id: "home", icon: LayoutDashboard, tk: "nav.dashboard" },
  { id: "documents", icon: FileText, tk: "nav.documents" },
  { id: "reports", icon: ClipboardList, tk: "nav.reports" },
  { id: "translate", icon: Languages, tk: "nav.translate" },
];
const ADMIN_NAV = [{ id: "admin", icon: ShieldCheck, tk: "nav.admin" }];
const KNOWN_ROLES = ["admin", "manager", "member", "viewer"];
// language names are always shown in their own language, so people can find theirs
const LANGS = [
  { id: "en", label: "English" },
  { id: "ne", label: "नेपाली" },
  { id: "hi", label: "हिन्दी" },
];
const isMac = typeof navigator !== "undefined" && /mac/i.test(navigator.platform || "");

const initials = (name = "") =>
  name.split(" ").filter(Boolean).map((p) => p[0]).join("").slice(0, 2).toUpperCase() || "U";

function UserMenu({ collapsed, user, theme, onToggleTheme, lang, onLang, onNavigate, closeMobile }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return;
    const away = (e) => { if (!ref.current?.contains(e.target)) setOpen(false); };
    const esc = (e) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  const item = "flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-[13.5px] hover:bg-surface2";
  const roleLabel = KNOWN_ROLES.includes(user.role) ? t(`role.${user.role}`) : user.role || t("role.member");

  return (
    <div ref={ref} className="relative border-t border-line p-2">
      {open && (
        <div className="absolute bottom-full left-2 z-40 mb-1 w-[236px] rounded-xl border border-line bg-surface p-1.5 shadow-[var(--shadow-pop)]">
          <div className="px-3 pb-2 pt-1.5">
            <p className="truncate text-[13.5px] font-medium">{user.name || t("menu.user")}</p>
            <p className="truncate text-[12px] text-muted">{user.email}</p>
          </div>
          <div className="my-1 border-t border-line" />
          <button className={item} onClick={() => { setOpen(false); closeMobile(); onNavigate("settings"); }}>
            <Settings size={15} /> {t("menu.settings")}
          </button>
          <button className={item} onClick={onToggleTheme}>
            {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
            {theme === "dark" ? t("menu.lightMode") : t("menu.darkMode")}
          </button>
          <div className="my-1 border-t border-line" />
          <p className="flex items-center gap-2 px-3 pb-1 pt-1.5 text-[11.5px] font-medium text-muted">
            <Globe size={13} /> {t("menu.language")}
          </p>
          {LANGS.map((l) => (
            <button key={l.id} className={item} onClick={() => onLang(l.id)}>
              <span className="flex-1">{l.label}</span>
              {lang === l.id && <Check size={14} />}
            </button>
          ))}
          <div className="my-1 border-t border-line" />
          <button className={item} onClick={() => api.signOut()}>
            <LogOut size={15} /> {t("menu.signOut")}
          </button>
        </div>
      )}
      <button
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        className={`flex w-full items-center gap-2.5 rounded-xl p-2 text-left transition hover:bg-surface2 ${collapsed ? "justify-center" : ""}`}
      >
        <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-brand text-[12px] font-semibold text-on-brand">
          {initials(user.name)}
        </span>
        {!collapsed && (
          <span className="min-w-0 flex-1 leading-tight">
            <span className="block truncate text-[13.5px] font-medium">{user.name || t("menu.user")}</span>
            <span className="block truncate text-[12px] capitalize text-muted">{roleLabel}</span>
          </span>
        )}
      </button>
    </div>
  );
}

export default function Sidebar({
  active, onNavigate, collapsed, onToggle, mobileOpen, onCloseMobile,
  theme, onToggleTheme, lang, onLang, user, recents = [], badges = {},
}) {
  const { t } = useT();
  const [searchOpen, setSearchOpen] = useState(false);
  const [recentsOpen, setRecentsOpen] = useState(() => {
    try { return localStorage.getItem("patra-recents-open") !== "0"; } catch { return true; }
  });
  const toggleRecents = () =>
    setRecentsOpen((o) => {
      try { localStorage.setItem("patra-recents-open", o ? "0" : "1"); } catch {}
      return !o;
    });

  const activeChatId = typeof active === "string" && active.startsWith("chat/") ? active.slice(5) : null;
  // on a phone the drawer is always full-width, so "collapsed" only applies from md up
  const narrow = collapsed;
  const hide = narrow ? "md:hidden" : "";

  const go = (id) => { onCloseMobile(); onNavigate(id); };

  // Ctrl/Cmd + K opens search from anywhere
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  // Esc closes the mobile drawer
  useEffect(() => {
    if (!mobileOpen) return;
    const onKey = (e) => e.key === "Escape" && onCloseMobile();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileOpen, onCloseMobile]);

  const row = (on) =>
    `group flex w-full items-center gap-3 rounded-lg px-3 py-[7px] text-left text-[13.5px] transition-colors ${
      on ? "bg-surface2 font-medium text-ink" : "text-ink hover:bg-surface2/70"
    } ${narrow ? "md:justify-center md:px-0" : ""}`;

  const navItem = ({ id, icon: Icon, tk }) => {
    const label = t(tk);
    const on = active === id || (id === "documents" && active === "upload");
    const count = badges[id] || 0;
    return (
      <button key={id} onClick={() => go(id)} title={label} aria-current={on ? "page" : undefined}
        aria-label={count > 0 ? t("nav.newCount", { label, n: count }) : label} className={row(on)}>
        <span className="relative shrink-0">
          <Icon size={17} strokeWidth={on ? 2 : 1.75} />
          {count > 0 && (
            <span className={`absolute -right-0.5 -top-0.5 hidden h-2 w-2 rounded-full bg-sky ring-2 ring-sidebar ${narrow ? "md:block" : ""}`} />
          )}
        </span>
        <span className={`flex-1 ${hide}`}>{label}</span>
        {count > 0 && (
          <span className={`rounded-full bg-brand px-1.5 text-[10.5px] font-semibold leading-[18px] text-on-brand ${hide}`}>
            {count > 9 ? "9+" : count}
          </span>
        )}
      </button>
    );
  };

  return (
    <>
      {mobileOpen && (
        <div className="fixed inset-0 z-40 bg-black/40 md:hidden" onClick={onCloseMobile} aria-hidden />
      )}
      <aside
        aria-label={t("nav.sidebarAria")}
        className={`fixed inset-y-0 left-0 z-50 flex w-[280px] shrink-0 flex-col sidebar-grey border-r border-line bg-sidebar transition-transform duration-200 md:static md:translate-x-0 md:transition-[width] ${
          mobileOpen ? "translate-x-0" : "-translate-x-full"
        } ${narrow ? "md:w-[68px]" : "md:w-[256px]"}`}
      >
        {/* Brand + collapse */}
        <div className={`flex h-14 items-center gap-2.5 px-4 ${narrow ? "md:justify-center md:px-0" : ""}`}>
          <span className="grid h-8 w-8 shrink-0 place-items-center text-ink">
            <Logo size={28} />
          </span>
          <span className={`flex-1 text-[15.5px] font-semibold tracking-tight ${hide}`}>Patra Bot</span>
          <button
            onClick={onToggle}
            aria-label={collapsed ? t("nav.expand") : t("nav.collapse")}
            className={`hidden h-8 w-8 place-items-center rounded-lg text-muted hover:bg-surface2 hover:text-ink md:grid ${hide}`}
          >
            <PanelLeftClose size={17} />
          </button>
          <button onClick={onCloseMobile} aria-label={t("nav.closeMenu")}
            className="grid h-8 w-8 place-items-center rounded-lg text-muted hover:bg-surface2 md:hidden">
            <X size={18} />
          </button>
        </div>
        {narrow && (
          <button onClick={onToggle} aria-label={t("nav.expand")} title={t("nav.expand")}
            className="mx-auto mb-1 hidden h-9 w-9 place-items-center rounded-lg text-muted hover:bg-surface2 hover:text-ink md:grid">
            <PanelLeftOpen size={17} />
          </button>
        )}

        {/* Quick actions */}
        <div className="space-y-1 px-3 pt-2">
          <button onClick={() => go("chat")} title={t("nav.newChat")} className={row(false)}>
            <SquarePen size={17} strokeWidth={1.75} className="shrink-0" />
            <span className={`flex-1 ${hide}`}>{t("nav.newChat")}</span>
          </button>
          <button onClick={() => setSearchOpen(true)} title={t("nav.searchChats")} className={row(false)}>
            <Search size={17} strokeWidth={1.75} className="shrink-0" />
            <span className={`flex-1 ${hide}`}>{t("nav.search")}</span>
            <kbd className={`rounded border border-line px-1.5 text-[10.5px] font-sans text-muted ${narrow ? "md:hidden" : ""}`}>
              {isMac ? "⌘K" : "Ctrl K"}
            </kbd>
          </button>
          <button onClick={() => go("images")} title={t("nav.images")} aria-current={active === "images" ? "page" : undefined} className={row(active === "images")}>
  <ImageIcon size={17} strokeWidth={active === "images" ? 2 : 1.75} className="shrink-0" />
  <span className={`flex-1 ${hide}`}>{t("nav.images")}</span>
</button>
        </div>

        {/* Navigation */}
        <nav className="space-y-0.5 px-3 pt-3" aria-label={t("nav.mainAria")}>
          {MAIN_NAV.map(navItem)}
          {user.role === "admin" && ADMIN_NAV.map(navItem)}
        </nav>

        {/* Recents */}
        <div className={`flex min-h-0 flex-1 flex-col px-3 ${hide}`}>
          <button
            onClick={toggleRecents}
            aria-expanded={recentsOpen}
            className="group flex w-full items-center gap-1 px-3 pb-1.5 pt-5 text-left text-[13px] font-medium text-ink"
          >
            {t("nav.recents")}
            <ChevronDown
              size={13}
              className={`transition ${recentsOpen ? "opacity-0 group-hover:opacity-100" : "-rotate-90 opacity-100"}`}
            />
          </button>
          {recentsOpen && (
            <div className="min-h-0 flex-1 overflow-y-auto pb-2">
              <RecentChats conversations={recents} activeId={activeChatId} navigate={go} />
            </div>
          )}
        </div>
        {narrow && <div className="hidden flex-1 md:block" />}

        <UserMenu collapsed={narrow} user={user} theme={theme} onToggleTheme={onToggleTheme}
          lang={lang} onLang={onLang} onNavigate={onNavigate} closeMobile={onCloseMobile} />
      </aside>

      <SearchModal
        open={searchOpen}
        onClose={() => setSearchOpen(false)}
        conversations={recents}
        onOpenChat={(id) => go(`chat/${id}`)}
        onNewChat={() => go("chat")}
      />
    </>
  );
}