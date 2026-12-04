import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Bell, CheckCircle2, Info, Menu, Moon, Sun } from "lucide-react";
import { useApp } from "../context/AppContext";
import { useT } from "../lib/i18n";
import WorkspaceSwitcher from "./WorkspaceSwitcher";

const ICONS = {
  success: { Icon: CheckCircle2, cls: "text-ok" },
  warning: { Icon: AlertTriangle, cls: "text-warn" },
  error: { Icon: AlertTriangle, cls: "text-danger" },
  info: { Icon: Info, cls: "text-muted" },
};

function NotificationBell({ btn }) {
  const { notifications, markNotificationRead, markAllNotificationsRead, clearNotifications } = useApp();
  const { t, ago } = useT();
  const [open, setOpen] = useState(false);
  const ref = useRef(null);
  const unread = notifications.filter((n) => !n.read).length;

  useEffect(() => {
    if (!open) return;
    const onDown = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div ref={ref} className="relative">
      <button
        className={`${btn} relative`}
        onClick={() => setOpen((o) => !o)}
        aria-label={unread ? t("notif.ariaUnread", { n: unread }) : t("notif.title")}
        aria-expanded={open}
      >
        <Bell size={18} />
        {unread > 0 && (
          <span className="absolute right-2 top-2 h-2 w-2 rounded-full bg-ink ring-2 ring-bg" />
        )}
      </button>

      {open && (
        <div className="absolute right-0 z-30 mt-2 w-[min(340px,calc(100vw-2rem))] overflow-hidden rounded-2xl border border-line bg-surface shadow-[var(--shadow-pop)]">
          <div className="flex items-center justify-between border-b border-line px-4 py-3">
            <span className="text-[14px] font-semibold">{t("notif.title")}</span>
            {notifications.length > 0 && (
              <div className="flex gap-3 text-[12.5px]">
                {unread > 0 && (
                  <button onClick={markAllNotificationsRead} className="text-ink hover:underline">{t("notif.markAll")}</button>
                )}
                <button onClick={clearNotifications} className="text-muted hover:text-ink">{t("notif.clear")}</button>
              </div>
            )}
          </div>

          {notifications.length === 0 ? (
            <p className="px-4 py-10 text-center text-[13.5px] text-muted">{t("notif.empty")}</p>
          ) : (
            <ul className="max-h-[360px] overflow-y-auto">
              {notifications.slice(0, 10).map((n) => {
                const { Icon, cls } = ICONS[n.type] ?? ICONS.info;
                return (
                  <li key={n.id}>
                    <button
                      onClick={() => markNotificationRead(n.id)}
                      className="flex w-full items-start gap-3 px-4 py-3 text-left hover:bg-surface2"
                    >
                      <Icon size={18} className={`mt-0.5 shrink-0 ${cls}`} />
                      <span className="min-w-0 flex-1">
                        <span className={`block text-[13.5px] ${n.read ? "font-medium" : "font-semibold"}`}>{n.title}</span>
                        <span className="block break-words text-[13px] text-muted">{n.text}</span>
                        <span className="mt-0.5 block text-[12px] text-muted">{ago(n.ts)}</span>
                      </span>
                      {!n.read && <span className="mt-1.5 h-2 w-2 shrink-0 rounded-full bg-ink" aria-label={t("notif.unread")} />}
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

export default function Header({ title, subtitle, onMenu, theme, onToggleTheme, onManageWorkspaces }) {
  const { t } = useT();
  const btn = "grid h-9 w-9 place-items-center rounded-lg text-muted transition hover:bg-surface2 hover:text-ink";
  return (
    <header className="relative z-40 flex h-14 shrink-0 items-center gap-2 border-b border-line/60 bg-bg/70 px-3 backdrop-blur-md sm:px-5">
      <button className={`${btn} md:hidden`} onClick={onMenu} aria-label={t("hdr.openMenu")}>
        <Menu size={19} />
      </button>
      <div className="min-w-0 flex-1 leading-tight">
        <h1 className="truncate text-[15px] font-semibold">{title}</h1>
        {subtitle && <p className="hidden truncate text-[12px] text-muted sm:block">{subtitle}</p>}
      </div>
      <WorkspaceSwitcher onManage={onManageWorkspaces} />
      {onToggleTheme && (
        <button
          className={btn}
          onClick={onToggleTheme}
          aria-label={theme === "dark" ? t("hdr.toLight") : t("hdr.toDark")}
          title={theme === "dark" ? t("menu.lightMode") : t("menu.darkMode")}
        >
          {theme === "dark" ? <Sun size={18} /> : <Moon size={18} />}
        </button>
      )}
      <NotificationBell btn={btn} />
    </header>
  );
}