import { useEffect, useId, useMemo, useRef, useState } from "react";
import {
  Activity, ArrowRight, ArrowUp, ClipboardList, Columns2, Eye, File as FileIcon, FileSpreadsheet, FileText,
  HardDrive, Image as ImageIcon, Languages, MessageSquare, Sparkles, TrendingDown, TrendingUp, Upload,
} from "lucide-react";
import { card, fmtSize } from "../components/ui";
import { useApp } from "../context/AppContext";
import { useT } from "../lib/i18n";

const DAYS = 14;
const WEEK = 7 * 864e5;
const dayKey = (d) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;

const kindOf = (name = "") => {
  const ext = name.split(".").pop().toLowerCase();
  if (ext === "pdf") return "PDF";
  if (ext === "docx") return "Word";
  if (["xlsx", "csv"].includes(ext)) return "Sheets";
  if (["jpg", "jpeg", "png", "webp"].includes(ext)) return "Images";
  return "Text";
};
const ICON_BY_KIND = { PDF: FileText, Word: FileText, Sheets: FileSpreadsheet, Images: ImageIcon, Text: FileIcon };
// black + light blues + greys only, so it matches the rest of the app in light and dark mode
const KIND_COLORS = [
  "var(--brand)",
  "var(--blue)",
  "var(--blue-soft)",
  "color-mix(in srgb, var(--text) 35%, transparent)",
  "var(--border)",
];

const METRIC_IDS = ["open", "upload", "chat"];

const ACTIVITY_ICONS = {
  open: Eye,
  upload: Upload,
  chat: MessageSquare,
  translate: Languages,
  compare: Columns2,
};

/** Smooth curve through points (horizontal tangents, so it never overshoots). */
const smooth = (pts) => {
  if (pts.length < 2) return "";
  let d = `M${pts[0][0]},${pts[0][1]}`;
  for (let i = 0; i < pts.length - 1; i++) {
    const [x0, y0] = pts[i];
    const [x1, y1] = pts[i + 1];
    const cx = (x0 + x1) / 2;
    d += ` C${cx},${y0} ${cx},${y1} ${x1},${y1}`;
  }
  return d;
};

/** Number that counts up to its value (skipped when the user prefers reduced motion). */
function CountUp({ value }) {
  const [shown, setShown] = useState(0);
  const from = useRef(0);
  useEffect(() => {
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setShown(value);
      from.current = value;
      return undefined;
    }
    const start = performance.now();
    const a = from.current;
    let raf;
    const tick = (now) => {
      const p = Math.min(1, (now - start) / 700);
      const eased = 1 - Math.pow(1 - p, 3);
      const v = Math.round(a + (value - a) * eased);
      setShown(v);
      from.current = v;
      if (p < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value]);
  return <>{shown}</>;
}

/** "+3" / "−2" chip comparing this week with the week before. */
function Delta({ cur, prev }) {
  const { t } = useT();
  if (!cur && !prev) return null;
  const diff = cur - prev;
  const up = diff >= 0;
  const Icon = up ? TrendingUp : TrendingDown;
  return (
    <span
      title={t("home.vsWeek")}
      className={`inline-flex shrink-0 items-center gap-1 rounded-full bg-surface2 px-2 py-0.5 text-[11.5px] font-medium tabular-nums ${
        up ? "text-ok" : "text-muted"
      }`}
    >
      <Icon size={12} />
      {up ? "+" : "−"}{Math.abs(diff)}
      <span className="sr-only"> {t("home.vsWeek")}</span>
    </span>
  );
}

/** Tiny trend line that runs edge to edge at the bottom of a stat card. */
function Spark({ values }) {
  const gid = useId().replace(/:/g, "");
  const W = 100, H = 40;
  const n = values.length;
  const max = Math.max(...values);
  const flat = max === 0;
  const pts = values.map((v, i) => [(i / (n - 1)) * W, flat ? H - 2 : H - 3 - (v / max) * (H - 10)]);
  const line = smooth(pts);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="h-full w-full" aria-hidden="true">
      <defs>
        <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" style={{ stopColor: "var(--blue)", stopOpacity: 0.5 }} />
          <stop offset="100%" style={{ stopColor: "var(--blue)", stopOpacity: 0 }} />
        </linearGradient>
      </defs>
      {!flat && <path d={`${line} L${W},${H} L0,${H} Z`} fill={`url(#${gid})`} />}
      <path
        d={line}
        fill="none"
        stroke={flat ? "var(--border)" : "var(--brand)"}
        strokeWidth="1.6"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  );
}

function Stat({ label, value, note, icon: Icon, delta, delay = 0, children }) {
  return (
    <div
      className={`${card} rise group relative flex flex-col overflow-hidden pt-5 transition duration-200 hover:-translate-y-0.5 hover:shadow-[var(--shadow-pop)]`}
      style={{ animationDelay: `${delay}ms` }}
    >
      <div className="flex items-start justify-between gap-2 px-5">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-surface2 text-ink transition duration-200 group-hover:bg-brand group-hover:text-on-brand">
            <Icon size={17} />
          </span>
          <p className="truncate text-[13px] font-medium text-muted">{label}</p>
        </div>
        {delta}
      </div>
      <p className="mt-4 px-5 text-[34px] font-semibold leading-none tracking-tight tabular-nums">
        {typeof value === "number" ? <CountUp value={value} /> : value}
      </p>
      <p className="mt-2 px-5 text-[12.5px] text-muted">{note}</p>
      <div className="mt-4 h-12">{children}</div>
    </div>
  );
}

function Panel({ title, sub, action, children, className = "", delay = 0 }) {
  return (
    <section className={`${card} rise flex flex-col ${className}`} style={{ animationDelay: `${delay}ms` }}>
      <div className="flex flex-wrap items-start justify-between gap-3 px-5 pb-1 pt-5">
        <div className="min-w-0">
          <h2 className="text-[15px] font-semibold tracking-tight">{title}</h2>
          {sub && <p className="mt-0.5 text-[12.5px] text-muted">{sub}</p>}
        </div>
        {action}
      </div>
      {children}
    </section>
  );
}

function Segmented({ options, value, onChange, label }) {
  return (
    <div className="flex shrink-0 rounded-xl border border-line bg-tint p-0.5" role="tablist" aria-label={label}>
      {options.map(([id, text]) => (
        <button
          key={id}
          role="tab"
          aria-selected={value === id}
          onClick={() => onChange(id)}
          className={`rounded-[10px] px-3 py-1 text-[12.5px] transition ${
            value === id ? "bg-brand font-medium text-on-brand shadow-[var(--shadow)]" : "text-muted hover:text-ink"
          }`}
        >
          {text}
        </button>
      ))}
    </div>
  );
}

/** Smooth area chart with a hover read-out. */
function AreaChart({ series, label, delta }) {
  const { t } = useT();
  const gid = useId().replace(/:/g, "");
  const [hover, setHover] = useState(null);
  const n = series.length;
  const max = Math.max(1, ...series.map((s) => s.value));
  const total = series.reduce((a, s) => a + s.value, 0);
  const top = Math.max(2, Math.ceil(max / 2) * 2);
  const W = 600, H = 200;
  const xs = (i) => ((i + 0.5) / n) * W; // centred in its day column so it lines up with the date labels
  const ys = (v) => H - (v / top) * H;
  const pts = series.map((s, i) => [xs(i), ys(s.value)]);
  const line = smooth(pts);
  const area = `${line} L${xs(n - 1)},${H} L${xs(0)},${H} Z`;
  const last = n - 1;
  const idx = hover ?? last;
  const leftPct = ((idx + 0.5) / n) * 100;
  const topPct = (1 - series[idx].value / top) * 100;
  const shift = hover === null ? "-50%" : idx < 2 ? "-10%" : idx > n - 3 ? "-90%" : "-50%";

  const move = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    const i = Math.floor(((e.clientX - r.left) / r.width) * n);
    setHover(Math.max(0, Math.min(n - 1, i)));
  };

  return (
    <div className="px-5 pb-5 pt-3" role="img" aria-label={t("home.chartAria", { metric: label, days: DAYS, total })}>
      <div className="mb-5 flex flex-wrap items-center gap-x-3 gap-y-1">
        <span className="text-[34px] font-semibold leading-none tracking-tight tabular-nums">
          <CountUp value={total} />
        </span>
        <span className="text-[13px] text-muted">{t("home.total")}</span>
        {delta}
      </div>

      <div className="relative ml-7 h-52" onMouseMove={move} onMouseLeave={() => setHover(null)}>
        {[1, 0.5, 0].map((f) => (
          <div key={f} className="pointer-events-none absolute inset-x-0" style={{ bottom: `${f * 100}%` }}>
            <span className="absolute -left-7 w-5 -translate-y-1/2 text-right text-[10.5px] tabular-nums text-muted">
              {Math.round(top * f)}
            </span>
            <span className={`block border-t ${f === 0 ? "border-solid border-line" : "border-dashed border-line"}`} />
          </div>
        ))}

        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="absolute inset-0 h-full w-full overflow-visible" aria-hidden="true">
          <defs>
            <linearGradient id={gid} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" style={{ stopColor: "var(--blue)", stopOpacity: 0.6 }} />
              <stop offset="100%" style={{ stopColor: "var(--blue)", stopOpacity: 0 }} />
            </linearGradient>
          </defs>
          {total > 0 && <path d={area} fill={`url(#${gid})`} />}
          <path
            d={line}
            fill="none"
            stroke={total > 0 ? "var(--brand)" : "var(--blue-soft)"}
            strokeWidth="2.2"
            strokeLinecap="round"
            strokeLinejoin="round"
            vectorEffect="non-scaling-stroke"
          />
        </svg>

        {total > 0 && (
          <>
            {hover !== null && (
              <span className="pointer-events-none absolute inset-y-0 w-px bg-line" style={{ left: `${leftPct}%` }} />
            )}
            <span
              className="pointer-events-none absolute h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface bg-brand shadow-[var(--shadow-pop)]"
              style={{ left: `${leftPct}%`, top: `${topPct}%` }}
            />
            {hover !== null && (
              <div
                className="pointer-events-none absolute z-10 whitespace-nowrap rounded-lg bg-brand px-2.5 py-1.5 text-[12px] text-on-brand shadow-[var(--shadow-pop)]"
                style={{ left: `${leftPct}%`, top: `calc(${topPct}% - 14px)`, transform: `translate(${shift}, -100%)` }}
              >
                <span className="font-semibold tabular-nums">{series[idx].value}</span> · {series[idx].full}
              </div>
            )}
          </>
        )}

        {total === 0 && (
          <div className="pointer-events-none absolute inset-0 grid place-items-center">
            <span className="rounded-full border border-sky-soft bg-surface px-3 py-1 text-[12px] text-muted shadow-[var(--shadow)]">
              {t("home.noActivityChart")}
            </span>
          </div>
        )}
      </div>

      <div className="ml-7 mt-2.5 flex">
        {series.map((s, i) => (
          <span
            key={i}
            className={`flex-1 text-center text-[10.5px] ${i === last ? "font-semibold text-ink" : "text-muted"} ${
              i % 2 && i !== last ? "max-sm:invisible" : ""
            }`}
          >
            {s.short}
          </span>
        ))}
      </div>
    </div>
  );
}

/** Ring chart of the document mix. */
function Donut({ data, total }) {
  const R = 44;
  const C = 2 * Math.PI * R;
  let acc = 0;
  return (
    <div className="relative mx-auto h-40 w-40 shrink-0">
      <svg viewBox="0 0 120 120" className="h-full w-full -rotate-90" aria-hidden="true">
        <circle cx="60" cy="60" r={R} fill="none" stroke="var(--border)" strokeWidth="13" opacity="0.5" />
        {data.map(([k, n], i) => {
          const len = (n / total) * C;
          const seg = Math.max(0, len - (data.length > 1 ? 3 : 0));
          const el = (
            <circle
              key={k}
              cx="60"
              cy="60"
              r={R}
              fill="none"
              stroke={KIND_COLORS[i % KIND_COLORS.length]}
              strokeWidth="13"
              strokeDasharray={`${seg} ${C - seg}`}
              strokeDashoffset={-acc}
            />
          );
          acc += len;
          return el;
        })}
      </svg>
    </div>
  );
}

export default function HomePage({ userName, onSend, onNavigate }) {
  const { documents, workspaceConversations: conversations, activity, workspaces, activeWorkspaceId, newConversation } = useApp();
  const { t, tn, ago, locale } = useT();
  const [metric, setMetric] = useState("open");
  const [tab, setTab] = useState("recent");
  const [q, setQ] = useState("");

  const stats = useMemo(() => {
    const now = Date.now();
    const opens = activity.filter((a) => a.type === "open");
    const msgs = conversations.reduce((n, c) => n + c.messages.filter((m) => m.role === "user").length, 0);
    // a chat only counts once you have actually sent a message in it
    const chats = conversations.filter((c) => c.messages.some((m) => m.role === "user")).length;
    const bytes = documents.reduce((n, d) => n + (d.size || 0), 0);

    // per-day buckets for the charts
    const today = new Date();
    const days = Array.from({ length: DAYS }, (_, i) => {
      const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() - (DAYS - 1 - i));
      return {
        key: dayKey(d),
        short: d.toLocaleDateString(locale, { day: "numeric" }),
        full: d.toLocaleDateString(locale, { month: "short", day: "numeric" }),
        open: 0, upload: 0, chat: 0,
      };
    });
    const byKey = new Map(days.map((d) => [d.key, d]));
    activity.forEach((a) => {
      const d = byKey.get(dayKey(new Date(a.ts)));
      if (d && d[a.type] !== undefined) d[a.type] += 1;
    });

    // this week vs the week before
    const inRange = (type, from, to) => activity.filter((a) => a.type === type && a.ts > from && a.ts <= to).length;
    const delta = Object.fromEntries(
      METRIC_IDS.map((id) => [id, { cur: inRange(id, now - WEEK, now), prev: inRange(id, now - 2 * WEEK, now - WEEK) }])
    );

    // most-opened documents
    const counts = new Map();
    opens.forEach((a) => counts.set(a.label, (counts.get(a.label) || 0) + 1));
    const top = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 5);

    // file types
    const kinds = new Map();
    documents.forEach((d) => kinds.set(kindOf(d.name), (kinds.get(kindOf(d.name)) || 0) + 1));
    const kindList = [...kinds.entries()].sort((a, b) => b[1] - a[1]);

    return {
      opens: opens.length,
      opensWeek: delta.open.cur,
      uploadsWeek: delta.upload.cur,
      msgs, chats, bytes, days, top, kindList, delta,
      indexed: documents.filter((d) => d.status === "indexed").length,
    };
  }, [activity, conversations, documents, locale]);

  const metricLabel = (id) => t(`home.metric.${id}`);
  const series = stats.days.map((d) => ({ value: d[metric], short: d.short, full: d.full }));
  const spark = (id) => stats.days.map((d) => d[id]);
  const recentDocs = documents.slice(0, 5);
  const ask = (d) => onNavigate(`chat/${newConversation(d.workspaceId, [d.id])}`);
  const wsName = (id) => workspaces.find((w) => w.id === id)?.name ?? "—";
  const activeWs = workspaces.find((w) => w.id === activeWorkspaceId)?.name;

  const submit = (e) => {
    e.preventDefault();
    const text = q.trim();
    if (!text) return;
    onSend?.(text);
    setQ("");
  };

  const SHORTCUTS = [
    { icon: FileText, label: t("nav.documents"), to: "documents" },
    { icon: ImageIcon, label: t("nav.images"), to: "images" },
    { icon: Languages, label: t("nav.translate"), to: "translate" },
    { icon: ClipboardList, label: t("nav.reports"), to: "reports" },
  ];

  return (
    <div className="page-bg min-h-0 flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-6xl px-4 pb-12 pt-6 sm:px-8 sm:pt-8">
        {/* ================= HERO ================= */}
        <section
          className="relative overflow-hidden rounded-3xl border border-line p-6 sm:p-10"
          style={{ background: "linear-gradient(135deg, var(--surface) 0%, var(--tint) 55%, var(--surface-2) 100%)" }}
        >
          <div aria-hidden="true" className="pointer-events-none absolute -right-20 -top-24 h-80 w-80 rounded-full bg-sky/30 blur-3xl" />
          <div aria-hidden="true" className="pointer-events-none absolute -bottom-32 left-1/3 h-72 w-72 rounded-full bg-sky-soft/40 blur-3xl" />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 opacity-40 [background-image:radial-gradient(var(--border)_1px,transparent_1px)] [background-size:22px_22px] [mask-image:linear-gradient(to_bottom_left,black,transparent_65%)]"
          />

          <div className="relative">
            <div className="flex flex-wrap items-center gap-2">
              <span className="inline-flex items-center gap-2 rounded-full border border-line bg-surface/80 px-3 py-1 text-[12.5px] font-medium backdrop-blur">
                <span className="relative flex h-2 w-2">
                  <span className="absolute inline-flex h-full w-full animate-ping rounded-full bg-sky opacity-70" />
                  <span className="relative inline-flex h-2 w-2 rounded-full bg-brand" />
                </span>
                {new Date().toLocaleDateString(locale, { weekday: "long", month: "long", day: "numeric" })}
              </span>
              {activeWs && (
                <span className="inline-flex items-center rounded-full border border-line bg-surface/80 px-3 py-1 text-[12.5px] text-muted backdrop-blur">
                  {activeWs}
                </span>
              )}
            </div>

            <h1 className="mt-5 text-[34px] leading-[1.1] tracking-tight sm:text-[46px]">
              <span className="font-deva font-medium">नमस्ते</span>
              {userName ? (
                <>
                  <span className="font-deva font-medium">, </span>
                  <span className="font-display">{userName}</span>
                </>
              ) : null}
            </h1>
            <p className="mt-2 max-w-xl text-[14.5px] text-muted sm:text-[15.5px]">{t("home.subtitle")}</p>

            {/* ask box: starts a new chat right from the dashboard */}
            <form
              onSubmit={submit}
              className="mt-7 flex max-w-2xl items-center gap-2 rounded-2xl border border-line bg-surface p-2 pl-4 shadow-[0_14px_40px_-16px_rgba(10,10,10,0.25)] transition focus-within:border-ink/30"
            >
              <Sparkles size={18} className="shrink-0 text-muted" />
              <input
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder={t("chat.placeholder")}
                className="min-w-0 flex-1 bg-transparent py-2 text-[15px] text-ink outline-none placeholder:text-muted"
              />
              <button
                type="submit"
                disabled={!q.trim()}
                aria-label="Send"
                className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-brand text-on-brand transition hover:opacity-85 disabled:opacity-25"
              >
                <ArrowUp size={18} />
              </button>
            </form>

            <div className="mt-4 flex flex-wrap gap-2">
              {SHORTCUTS.map(({ icon: Icon, label, to }) => (
                <button
                  key={to}
                  onClick={() => onNavigate(to)}
                  className="inline-flex items-center gap-2 rounded-full border border-line bg-surface/80 px-3.5 py-1.5 text-[13px] font-medium backdrop-blur transition hover:-translate-y-0.5 hover:border-ink/30 hover:bg-surface"
                >
                  <Icon size={15} className="text-muted" />
                  {label}
                </button>
              ))}
            </div>
          </div>
        </section>

        {/* ================= KPI CARDS ================= */}
        <div className="mt-4 grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat
            icon={Eye}
            label={t("home.stat.opened")}
            value={stats.opens}
            note={t("home.stat.openedNote", { n: stats.opensWeek })}
            delta={<Delta {...stats.delta.open} />}
            delay={40}
          >
            <Spark values={spark("open")} />
          </Stat>
          <Stat
            icon={FileText}
            label={t("home.stat.docs")}
            value={documents.length}
            note={t("home.stat.docsNote", { ready: stats.indexed, fresh: stats.uploadsWeek })}
            delta={<Delta {...stats.delta.upload} />}
            delay={80}
          >
            <Spark values={spark("upload")} />
          </Stat>
          <Stat
            icon={MessageSquare}
            label={t("home.stat.convs")}
            value={stats.chats}
            note={t("home.stat.convsNote", { n: stats.msgs })}
            delta={<Delta {...stats.delta.chat} />}
            delay={120}
          >
            <Spark values={spark("chat")} />
          </Stat>
          <Stat
            icon={HardDrive}
            label={t("home.stat.storage")}
            value={fmtSize(stats.bytes)}
            note={tn("home.stat.storageNote", workspaces.length)}
            delay={160}
          >
            <div className="flex h-full items-end px-5 pb-5">
              <div className="flex h-2 w-full gap-1 overflow-hidden rounded-full">
                {stats.kindList.length === 0 ? (
                  <span className="h-full w-full rounded-full bg-surface2" />
                ) : (
                  stats.kindList.map(([k, n], i) => (
                    <span
                      key={k}
                      className="h-full rounded-full"
                      style={{ width: `${(n / documents.length) * 100}%`, background: KIND_COLORS[i % KIND_COLORS.length] }}
                    />
                  ))
                )}
              </div>
            </div>
          </Stat>
        </div>

        {/* ================= CHART + FILE MIX ================= */}
        <div className="mt-3 grid gap-3 lg:grid-cols-3">
          <Panel
            className="lg:col-span-2"
            delay={200}
            title={t("home.chartTitle", { metric: metricLabel(metric), days: DAYS })}
            action={
              <Segmented
                label={t("home.metricAria")}
                value={metric}
                onChange={setMetric}
                options={METRIC_IDS.map((id) => [id, metricLabel(id)])}
              />
            }
          >
            <AreaChart series={series} label={metricLabel(metric)} delta={<Delta {...stats.delta[metric]} />} />
          </Panel>

          <Panel title={t("home.fileTypes")} delay={240}>
            <div className="flex flex-1 flex-col px-5 pb-5 pt-3">
              {stats.kindList.length === 0 ? (
                <div className="my-auto flex flex-col items-center gap-3 py-8 text-center">
                  <span className="grid h-11 w-11 place-items-center rounded-2xl bg-surface2 text-muted">
                    <FileText size={20} />
                  </span>
                  <p className="text-[13.5px] text-muted">{t("home.fileTypesEmpty")}</p>
                </div>
              ) : (
                <>
                  <div className="relative">
                    <Donut data={stats.kindList} total={documents.length} />
                    <div className="pointer-events-none absolute inset-0 grid place-items-center text-center">
                      <div>
                        <p className="text-[28px] font-semibold leading-none tabular-nums">{documents.length}</p>
                        <p className="mt-1 text-[11.5px] text-muted">{t("home.stat.docs")}</p>
                      </div>
                    </div>
                  </div>
                  <ul className="mt-5 space-y-2.5">
                    {stats.kindList.map(([k, n], i) => (
                      <li key={k} className="flex items-center gap-2.5 text-[13.5px]">
                        <span className="h-2.5 w-2.5 rounded-full" style={{ background: KIND_COLORS[i % KIND_COLORS.length] }} />
                        <span className="flex-1">{t(`kind.${k}`)}</span>
                        <span className="tabular-nums text-muted">{Math.round((n / documents.length) * 100)}%</span>
                        <span className="w-5 text-right font-semibold tabular-nums">{n}</span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </div>
          </Panel>
        </div>

        {/* ================= DOCUMENTS + ACTIVITY ================= */}
        <div className="mt-3 grid gap-3 lg:grid-cols-3">
          <Panel
            className="lg:col-span-2"
            delay={280}
            title={t("home.yourDocs")}
            action={
              <div className="flex items-center gap-2">
                <Segmented
                  label={t("home.yourDocs")}
                  value={tab}
                  onChange={setTab}
                  options={[["recent", t("home.recent")], ["top", t("home.mostOpened")]]}
                />
                <button
                  onClick={() => onNavigate("documents")}
                  className="inline-flex items-center gap-1 rounded-lg px-2 py-1 text-[12.5px] text-muted transition hover:text-ink"
                >
                  {t("home.viewAll")} <ArrowRight size={13} />
                </button>
              </div>
            }
          >
            {tab === "recent" ? (
              recentDocs.length === 0 ? (
                <div className="flex flex-col items-center gap-3 px-5 pb-10 pt-8 text-center">
                  <span className="grid h-12 w-12 place-items-center rounded-2xl bg-surface2 text-muted">
                    <Upload size={21} />
                  </span>
                  <p className="text-[14px] text-muted">{t("home.noDocs")}</p>
                  <button
                    onClick={() => onNavigate("documents")}
                    className="inline-flex items-center gap-2 rounded-xl bg-brand px-4 py-2 text-[13.5px] font-medium text-on-brand transition hover:opacity-85"
                  >
                    <Upload size={15} /> {t("home.uploadFirst")}
                  </button>
                </div>
              ) : (
                <ul className="mt-3 divide-y divide-line">
                  {recentDocs.map((d) => {
                    const kind = kindOf(d.name);
                    const Icon = ICON_BY_KIND[kind];
                    return (
                      <li key={d.id} className="group flex items-center gap-3.5 px-5 py-3.5 transition hover:bg-tint">
                        <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-surface2 text-ink">
                          <Icon size={18} />
                        </span>
                        <div className="min-w-0 flex-1">
                          <p className="truncate text-[14px] font-medium">{d.name}</p>
                          <p className="truncate text-[12.5px] text-muted">
                            {wsName(d.workspaceId)} · {fmtSize(d.size ?? 0)} · {ago(d.uploadedAt)}
                          </p>
                        </div>
                        <span className="hidden rounded-md bg-surface2 px-2 py-0.5 text-[11.5px] font-medium text-muted sm:inline">
                          {t(`kind.${kind}`)}
                        </span>
                        <button
                          onClick={() => ask(d)}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-line px-3 py-1.5 text-[13px] font-medium transition hover:border-brand hover:bg-brand hover:text-on-brand"
                        >
                          <MessageSquare size={14} /> {t("home.ask")}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )
            ) : stats.top.length === 0 ? (
              <p className="px-5 pb-10 pt-8 text-center text-[14px] text-muted">{t("home.topEmpty")}</p>
            ) : (
              <ul className="mt-3 divide-y divide-line">
                {stats.top.map(([name, n], i) => {
                  const Icon = ICON_BY_KIND[kindOf(name)];
                  return (
                    <li key={name} className="flex items-center gap-3.5 px-5 py-3.5 transition hover:bg-tint">
                      <span className="w-4 text-[13px] font-semibold tabular-nums text-muted">{i + 1}</span>
                      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-surface2 text-ink">
                        <Icon size={18} />
                      </span>
                      <p className="min-w-0 flex-1 truncate text-[14px] font-medium">{name}</p>
                      <div className="hidden h-1.5 w-28 overflow-hidden rounded-full bg-surface2 sm:block">
                        <div className="h-full rounded-full bg-sky" style={{ width: `${(n / stats.top[0][1]) * 100}%` }} />
                      </div>
                      <span className="w-20 text-right text-[13px] tabular-nums text-muted">{tn("home.opens", n)}</span>
                    </li>
                  );
                })}
              </ul>
            )}
          </Panel>

          <Panel title={t("home.recentActivity")} delay={320}>
            {activity.length === 0 ? (
              <div className="flex flex-col items-center gap-3 px-5 pb-10 pt-8 text-center">
                <span className="grid h-12 w-12 place-items-center rounded-2xl bg-surface2 text-muted">
                  <Activity size={20} />
                </span>
                <p className="text-[14px] text-muted">{t("home.noActivity")}</p>
              </div>
            ) : (
              <ul className="relative px-5 pb-4 pt-3">
                <span aria-hidden="true" className="absolute bottom-8 left-[33px] top-8 w-px bg-line" />
                {activity.slice(0, 8).map((a) => {
                  const type = ACTIVITY_ICONS[a.type] ? a.type : "chat";
                  const Icon = ACTIVITY_ICONS[type];
                  return (
                    <li key={a.id} className="relative flex items-start gap-3 py-2.5">
                      <span className="relative z-10 grid h-7 w-7 shrink-0 place-items-center rounded-full border border-line bg-surface text-ink">
                        <Icon size={13} />
                      </span>
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-[13.5px]">
                          <span className="text-muted">{t(`act.${type}`)}</span> {a.label || "—"}
                        </p>
                        <p className="text-[12px] text-muted">{ago(a.ts)}</p>
                      </div>
                    </li>
                  );
                })}
              </ul>
            )}
          </Panel>
        </div>
      </div>
    </div>
  );
}