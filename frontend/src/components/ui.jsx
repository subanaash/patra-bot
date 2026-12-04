export const card = "rounded-2xl border border-line bg-surface shadow-[var(--shadow)]";
export const inputCls =
  "w-full rounded-xl border border-line bg-surface px-3.5 py-2.5 text-[14.5px] text-ink outline-none transition placeholder:text-muted focus:border-ink/40";
export const btnPrimary =
  "inline-flex items-center justify-center gap-2 rounded-xl bg-brand px-4 py-2.5 text-[14px] font-medium text-on-brand transition hover:opacity-85 disabled:opacity-40 disabled:cursor-not-allowed";
export const btnGhost =
  "inline-flex items-center justify-center gap-2 rounded-xl border border-line bg-surface px-3.5 py-2 text-[14px] font-medium text-ink transition hover:bg-surface2 disabled:opacity-40 disabled:cursor-not-allowed";

export function Page({ children, wide }) {
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className={`mx-auto w-full px-4 py-6 sm:px-8 sm:py-8 ${wide ? "max-w-6xl" : "max-w-5xl"}`}>{children}</div>
    </div>
  );
}

export function PageTitle({ title, sub, children }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-[22px] font-semibold tracking-tight">{title}</h1>
        {sub && <p className="mt-1 text-[14px] text-muted">{sub}</p>}
      </div>
      {children && <div className="flex items-center gap-2">{children}</div>}
    </div>
  );
}

export function Empty({ icon: Icon, title, text, children }) {
  return (
    <div className="flex flex-col items-center gap-2 rounded-2xl border border-dashed border-line px-6 py-14 text-center">
      <span className="grid h-11 w-11 place-items-center rounded-full bg-surface2 text-muted">
        <Icon size={20} />
      </span>
      <h3 className="mt-1 text-[16px] font-semibold">{title}</h3>
      {text && <p className="max-w-sm text-[14px] text-muted">{text}</p>}
      {children && <div className="mt-3">{children}</div>}
    </div>
  );
}

export const fmtSize = (b) =>
  b < 1024 ? `${b} B` : b < 1048576 ? `${(b / 1024).toFixed(1)} KB` : `${(b / 1048576).toFixed(1)} MB`;

export const fmtDate = (t) =>
  new Date(t).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });

export function timeAgo(ts) {
  const s = Math.max(0, Math.floor((Date.now() - new Date(ts).getTime()) / 1000));
  if (s < 60) return "Just now";
  const m = Math.floor(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} hr ago`;
  const d = Math.floor(h / 24);
  return d < 7 ? `${d} d ago` : fmtDate(ts);
}