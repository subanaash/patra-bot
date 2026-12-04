import { useState } from "react";
import { AlertTriangle, Check, Copy, X } from "lucide-react";
import { btnGhost, btnPrimary, card } from "../ui";

export function Modal({ title, onClose, children }) {
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-black/50 px-4 backdrop-blur-[2px]" onClick={onClose}>
      <div className={`${card} w-full max-w-md p-6`} onClick={(e) => e.stopPropagation()}>
        <div className="mb-4 flex items-center justify-between">
          <h2 className="text-[17px] font-semibold">{title}</h2>
          <button onClick={onClose} className="text-muted hover:text-ink" aria-label="Close"><X size={18} /></button>
        </div>
        {children}
      </div>
    </div>
  );
}

export function Field({ label, children }) {
  return (
    <label className="block space-y-1.5">
      <span className="text-[13px] font-medium text-muted">{label}</span>
      {children}
    </label>
  );
}

export const ErrorText = ({ children }) => (children ? <p className="text-sm text-danger">{children}</p> : null);

/** Shows a freshly issued API key. It is never shown again, because only its hash is stored. */
export function KeyReveal({ info, onClose }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(info.key);
      setCopied(true);
    } catch {
      /* the key is selectable, so it can still be copied by hand */
    }
  };
  return (
    <Modal title="API key created" onClose={onClose}>
      <p className="text-sm text-muted">
        Key for <span className="font-medium text-ink">{info.user.name}</span> ({info.user.email}). Send it to them
        securely.
      </p>
      <div className="mt-3 flex items-center gap-2 rounded-xl border border-line bg-surface2 p-3">
        <code className="min-w-0 flex-1 select-all break-all text-[13px]">{info.key}</code>
        <button onClick={copy} className={btnGhost} aria-label="Copy key">
          {copied ? <Check size={15} /> : <Copy size={15} />}
        </button>
      </div>
      <div className="mt-3 flex gap-2 rounded-xl border border-danger/30 p-3 text-[13px] text-danger">
        <AlertTriangle size={16} className="mt-0.5 shrink-0" />
        This key is shown only once. If it is lost, generate a new one — the old key then stops working.
      </div>
      <button className={`${btnPrimary} mt-4 w-full`} onClick={onClose}>I have saved it</button>
    </Modal>
  );
}