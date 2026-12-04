import { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Pin, Search, SquarePen, X } from "lucide-react";

const DAY = 864e5;
const ORDER = ["Today", "Yesterday", "Previous 7 days", "Previous 30 days", "Older"];

const lastTs = (c) => {
  const m = c.messages?.[c.messages.length - 1];
  return m?.ts || Date.parse(c.createdAt) || 0;
};

function bucket(ts) {
  const d = new Date();
  d.setHours(0, 0, 0, 0);
  const t = d.getTime();
  if (ts >= t) return "Today";
  if (ts >= t - DAY) return "Yesterday";
  if (ts >= t - 7 * DAY) return "Previous 7 days";
  if (ts >= t - 30 * DAY) return "Previous 30 days";
  return "Older";
}

function snippet(conv, q) {
  const lq = q.toLowerCase();
  for (const m of conv.messages || []) {
    const t = (m.text || "").replace(/\s+/g, " ");
    const i = t.toLowerCase().indexOf(lq);
    if (i >= 0) {
      const s = Math.max(0, i - 28);
      const e = Math.min(t.length, i + q.length + 64);
      return `${s > 0 ? "…" : ""}${t.slice(s, e)}${e < t.length ? "…" : ""}`;
    }
  }
  return null;
}

function Highlight({ text, q }) {
  if (!q) return text;
  const re = new RegExp(`(${q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi");
  return text.split(re).map((part, i) =>
    i % 2 ? <mark key={i} className="rounded-sm bg-ink/10 px-px font-medium text-ink">{part}</mark> : part
  );
}

export default function SearchModal({ open, onClose, conversations, onOpenChat, onNewChat }) {
  const [q, setQ] = useState("");
  const [index, setIndex] = useState(0);
  const listRef = useRef(null);
  const query = q.trim();

  useEffect(() => {
    if (open) { setQ(""); setIndex(0); }
  }, [open]);

  // Rows: optional "New chat" action, then matching chats (title matches first, then content matches)
  const { rows, groups } = useMemo(() => {
    const lq = query.toLowerCase();
    let list = conversations.map((c) => ({ c, ts: lastTs(c) }));
    if (lq) {
      list = list
        .map((x) => {
          const inTitle = x.c.title.toLowerCase().includes(lq);
          const snip = inTitle ? null : snippet(x.c, query);
          return inTitle || snip ? { ...x, inTitle, snip } : null;
        })
        .filter(Boolean)
        .sort((a, b) => Number(b.inTitle) - Number(a.inTitle) || b.ts - a.ts);
    } else {
      list.sort((a, b) => b.ts - a.ts);
    }
    list = list.slice(0, 40);

    const grouped = [];
    if (lq) {
      grouped.push({ label: `${list.length} result${list.length === 1 ? "" : "s"}`, items: list });
    } else {
      ORDER.forEach((label) => {
        const items = list.filter((x) => bucket(x.ts) === label);
        if (items.length) grouped.push({ label, items });
      });
    }
    const flat = [];
    if (!lq) flat.push({ kind: "new" });
    grouped.forEach((g) => g.items.forEach((x) => flat.push({ kind: "chat", ...x })));
    return { rows: flat, groups: grouped };
  }, [conversations, query]);

  useEffect(() => { setIndex(0); }, [query]);

  useEffect(() => {
    listRef.current?.querySelector(`[data-i="${index}"]`)?.scrollIntoView({ block: "nearest" });
  }, [index]);

  if (!open) return null;

  const choose = (row) => {
    if (!row) return;
    onClose();
    if (row.kind === "new") onNewChat();
    else onOpenChat(row.c.id);
  };

  const onKeyDown = (e) => {
    if (e.key === "Escape") { e.preventDefault(); onClose(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); setIndex((i) => Math.min(rows.length - 1, i + 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setIndex((i) => Math.max(0, i - 1)); }
    else if (e.key === "Enter") { e.preventDefault(); choose(rows[index]); }
  };

  const rowCls = (i) =>
    `flex w-full items-center gap-3 rounded-lg px-3 py-2.5 text-left ${i === index ? "bg-surface2" : ""}`;

  return createPortal(
    <div className="fixed inset-0 z-[60] flex items-start justify-center bg-black/40 px-4 pt-[12vh] backdrop-blur-[2px]"
      onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label="Search chats" onKeyDown={onKeyDown}
        className="flex max-h-[68vh] w-full max-w-[640px] flex-col overflow-hidden rounded-2xl border border-line bg-surface shadow-[var(--shadow-pop)]">
        <div className="flex items-center gap-3 border-b border-line px-4">
          <Search size={17} className="shrink-0 text-muted" />
          <input
            autoFocus value={q} onChange={(e) => setQ(e.target.value)}
            placeholder="Search chats…  / च्याट खोज्नुहोस्"
            className="h-14 min-w-0 flex-1 bg-transparent text-[15px] outline-none placeholder:text-muted"
          />
          {q && (
            <button onClick={() => setQ("")} aria-label="Clear search"
              className="grid h-7 w-7 place-items-center rounded-md text-muted hover:bg-surface2 hover:text-ink">
              <X size={15} />
            </button>
          )}
          <kbd className="hidden rounded-md border border-line px-1.5 py-0.5 text-[11px] text-muted sm:block">Esc</kbd>
        </div>

        <div ref={listRef} className="min-h-0 flex-1 overflow-y-auto p-2">
          {!query && (
            <div data-i={0}>
              <button onMouseEnter={() => setIndex(0)} onClick={() => choose(rows[0])} className={rowCls(0)}>
                <span className="grid h-8 w-8 shrink-0 place-items-center rounded-lg border border-line bg-surface">
                  <SquarePen size={15} />
                </span>
                <span className="text-[14px] font-medium">New chat</span>
              </button>
            </div>
          )}

          {groups.map((g) => (
            <div key={g.label} className="mt-1">
              <p className="px-3 pb-1 pt-2.5 text-[11.5px] font-medium text-muted">{g.label}</p>
              {g.items.map((x) => {
                const i = rows.findIndex((r) => r.kind === "chat" && r.c.id === x.c.id);
                return (
                  <div key={x.c.id} data-i={i}>
                    <button onMouseEnter={() => setIndex(i)} onClick={() => choose(rows[i])} className={rowCls(i)}>
                      <span className="min-w-0 flex-1">
                        <span className="flex items-center gap-1.5">
                          {x.c.pinned && <Pin size={12} className="shrink-0 text-muted" />}
                          <span className="truncate text-[14px]"><Highlight text={x.c.title} q={query} /></span>
                        </span>
                        {x.snip && (
                          <span className="mt-0.5 block truncate text-[12.5px] text-muted">
                            <Highlight text={x.snip} q={query} />
                          </span>
                        )}
                      </span>
                    </button>
                  </div>
                );
              })}
            </div>
          ))}

          {query && rows.length === 0 && (
            <div className="px-4 py-12 text-center">
              <p className="text-[14px] font-medium">No chats found</p>
              <p className="mt-1 text-[13px] text-muted">Try a different word or part of a question you asked.</p>
            </div>
          )}
          {!query && groups.length === 0 && (
            <p className="px-4 py-8 text-center text-[13px] text-muted">Your conversations will appear here.</p>
          )}
        </div>

        <div className="hidden items-center gap-4 border-t border-line px-4 py-2 text-[11.5px] text-muted sm:flex">
          <span><kbd className="font-sans">↑↓</kbd> to navigate</span>
          <span><kbd className="font-sans">Enter</kbd> to open</span>
          <span><kbd className="font-sans">Esc</kbd> to close</span>
        </div>
      </div>
    </div>,
    document.body
  );
}