import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Download, MoreHorizontal, Pencil, Pin, PinOff, Trash2 } from "lucide-react";
import { useApp } from "../context/AppContext";

const MENU_W = 192;

function exportChat(conv) {
  const lines = conv.messages.map(
    (m) => `${m.role === "user" ? "You" : "Patra Bot"}:\n${m.text}\n`
  );
  const blob = new Blob([`${conv.title}\n\n${lines.join("\n")}`], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${conv.title.replace(/[^\w\u0900-\u097F\- ]+/g, "").trim() || "chat"}.txt`;
  a.click();
  URL.revokeObjectURL(url);
}

function Menu({ conv, anchor, onClose, onRename }) {
  const { togglePin, deleteConversation } = useApp();
  const [confirming, setConfirming] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    const away = (e) => { if (!ref.current?.contains(e.target)) onClose(); };
    const esc = (e) => e.key === "Escape" && onClose();
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    window.addEventListener("resize", onClose);
    window.addEventListener("scroll", onClose, true);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
      window.removeEventListener("resize", onClose);
      window.removeEventListener("scroll", onClose, true);
    };
  }, [onClose]);

  const left = Math.max(8, Math.min(anchor.right - MENU_W, window.innerWidth - MENU_W - 8));
  const flip = anchor.bottom + 190 > window.innerHeight;
  const style = { left, [flip ? "bottom" : "top"]: flip ? window.innerHeight - anchor.top + 4 : anchor.bottom + 4, width: MENU_W };

  const item = "flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-[13.5px] hover:bg-surface2";

  return createPortal(
    <div ref={ref} style={style}
      className="fixed z-50 rounded-xl border border-line bg-surface p-1.5 text-ink shadow-[var(--shadow-pop)]">
      {confirming ? (
        <div className="p-2">
          <p className="mb-3 text-[13px]">Delete this chat?</p>
          <div className="flex gap-2">
            <button onClick={() => setConfirming(false)}
              className="flex-1 rounded-lg border border-line py-1.5 text-[13px] hover:bg-surface2">Cancel</button>
            <button onClick={() => { deleteConversation(conv.id); onClose(); }}
              className="flex-1 rounded-lg bg-danger py-1.5 text-[13px] text-white hover:opacity-90">Delete</button>
          </div>
        </div>
      ) : (
        <>
          <button className={item} onClick={() => { togglePin(conv.id); onClose(); }}>
            {conv.pinned ? <PinOff size={15} /> : <Pin size={15} />}
            {conv.pinned ? "Unpin chat" : "Pin chat"}
          </button>
          <button className={item} onClick={() => { onClose(); onRename(); }}>
            <Pencil size={15} /> Rename
          </button>
          <button className={item} onClick={() => { exportChat(conv); onClose(); }}>
            <Download size={15} /> Export chat
          </button>
          <div className="my-1 border-t border-line" />
          <button className={`${item} text-danger`} onClick={() => setConfirming(true)}>
            <Trash2 size={15} /> Delete
          </button>
        </>
      )}
    </div>,
    document.body
  );
}

function Row({ conv, active, navigate }) {
  const { renameConversation } = useApp();
  const [menu, setMenu] = useState(null); // anchor rect
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(conv.title);
  const btnRef = useRef(null);

  const commit = () => {
    renameConversation(conv.id, title);
    setEditing(false);
  };

  return (
    <div className={`group relative flex items-center rounded-lg ${active ? "bg-ink/[0.06]" : "hover:bg-ink/[0.04]"}`}>
      {editing ? (
        <input
          autoFocus
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          onFocus={(e) => e.target.select()}
          onBlur={commit}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit();
            if (e.key === "Escape") { setTitle(conv.title); setEditing(false); }
          }}
          className="mx-1 my-0.5 w-full rounded-md border border-ink/40 bg-surface px-2 py-1.5 text-[14px] outline-none"
        />
      ) : (
        <>
          <button onClick={() => navigate(`chat/${conv.id}`)}
            className="flex min-w-0 flex-1 items-center gap-2 px-3 py-2 text-left text-[13.5px] text-ink">
            {conv.pinned && <Pin size={12} className="shrink-0 text-muted" />}
            <span className="truncate">{conv.title}</span>
          </button>
          <button
            ref={btnRef}
            aria-label="Chat options"
            onClick={() => setMenu(btnRef.current.getBoundingClientRect())}
            className={`mr-1 grid h-7 w-7 shrink-0 place-items-center rounded-md text-muted hover:bg-line hover:text-ink focus:opacity-100 ${
              menu ? "opacity-100" : "opacity-60 md:opacity-0 md:group-hover:opacity-100"
            }`}
          >
            <MoreHorizontal size={16} />
          </button>
        </>
      )}
      {menu && (
        <Menu conv={conv} anchor={menu} onClose={() => setMenu(null)}
          onRename={() => { setTitle(conv.title); setEditing(true); }} />
      )}
    </div>
  );
}

// when the chat was last used: its newest message, or when it was created
const lastActive = (c) => {
  const last = c.messages?.[c.messages.length - 1];
  return last?.ts || Date.parse(c.createdAt) || 0;
};

export default function RecentChats({ conversations, activeId, navigate }) {
  // empty chats stay out of the list until the first message is sent
  const visible = conversations.filter((c) => c.messages?.length > 0);

  if (visible.length === 0) {
    return <p className="px-3 py-3 text-[13px] leading-relaxed text-muted">Your conversations will appear here.</p>;
  }

  // pinned chats first, then the most recently used
  const sorted = [...visible].sort(
    (a, b) => Number(!!b.pinned) - Number(!!a.pinned) || lastActive(b) - lastActive(a)
  );

  return (
    <div className="flex flex-col gap-0.5">
      {sorted.map((c) => (
        <Row key={c.id} conv={c} active={c.id === activeId} navigate={navigate} />
      ))}
    </div>
  );
}