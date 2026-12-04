import { useState } from "react";
import { Check, X, Mail, CalendarDays, Loader2 } from "lucide-react";
import { api } from "../lib/api";

const LABEL = {
  pending: "Waiting for your approval",
  executed: "Done",
  rejected: "Rejected",
  failed: "Failed",
  expired: "Expired",
};

function Details({ a }) {
  const p = a.payload || {};
  if (a.kind === "send_email") {
    return (
      <div className="mt-2 space-y-1 text-[13px]">
        <div><span className="text-muted">To:</span> {(p.to || []).join(", ")}</div>
        {p.cc?.length > 0 && <div><span className="text-muted">Cc:</span> {p.cc.join(", ")}</div>}
        <div><span className="text-muted">Subject:</span> {p.subject}</div>
        <pre className="mt-1 whitespace-pre-wrap rounded-lg bg-surface p-2 font-sans text-[13px]">{p.body}</pre>
      </div>
    );
  }
  return (
    <div className="mt-2 space-y-1 text-[13px]">
      <div><span className="text-muted">Title:</span> {p.title}</div>
      <div><span className="text-muted">Start:</span> {String(p.start || "").replace("T", " ")}</div>
      <div><span className="text-muted">End:</span> {String(p.end || "").replace("T", " ")} ({p.timezone})</div>
      {p.attendees?.length > 0 && <div><span className="text-muted">Guests:</span> {p.attendees.join(", ")}</div>}
      {p.location && <div><span className="text-muted">Place:</span> {p.location}</div>}
    </div>
  );
}

function Card({ action, onChange }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const Icon = action.kind === "send_email" ? Mail : CalendarDays;

  const decide = async (kind) => {
    setBusy(true);
    setError("");
    try {
      const updated = await api.actions[kind](action.id);
      onChange({ ...action, status: updated.status, error: updated.error, result: updated.result });
    } catch (e) {
      setError(e.message || "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mt-3 max-w-xl rounded-2xl border border-line p-3">
      <div className="flex items-center gap-2 text-[13px] font-medium">
        <Icon size={15} />
        <span className="min-w-0 flex-1 truncate">{action.summary}</span>
        <span className="shrink-0 text-muted">{LABEL[action.status] || action.status}</span>
      </div>
      <Details a={action} />
      {action.status === "failed" && action.error && (
        <p className="mt-2 text-[13px] text-danger">{action.error}</p>
      )}
      {error && <p className="mt-2 text-[13px] text-danger">{error}</p>}
      {action.status === "pending" && (
        <div className="mt-3 flex gap-2">
          <button
            disabled={busy}
            onClick={() => decide("approve")}
            className="flex items-center gap-1 rounded-lg bg-black px-3 py-1.5 text-[13px] text-white disabled:opacity-50"
          >
            {busy ? <Loader2 size={14} className="animate-spin" /> : <Check size={14} />}
            Approve
          </button>
          <button
            disabled={busy}
            onClick={() => decide("reject")}
            className="flex items-center gap-1 rounded-lg border border-line px-3 py-1.5 text-[13px] disabled:opacity-50"
          >
            <X size={14} /> Reject
          </button>
        </div>
      )}
    </div>
  );
}

export default function ActionCards({ actions, onChange }) {
  if (!actions?.length) return null;
  return (
    <div>
      {actions.map((a, i) => (
        <Card
          key={a.id}
          action={a}
          onChange={(next) => onChange(actions.map((x, j) => (j === i ? next : x)))}
        />
      ))}
    </div>
  );
}