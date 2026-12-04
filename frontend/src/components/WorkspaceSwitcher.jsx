
import { useEffect, useRef, useState } from "react";
import { Check, ChevronsUpDown, Plus, Settings } from "lucide-react";
import { useApp } from "../context/AppContext";

// Compact workspace picker for the header.
export default function WorkspaceSwitcher({ onManage, onPicked }) {
  const {
    workspaces,
    activeWorkspaceId,
    setActiveWorkspaceId,
    addWorkspace,
  } = useApp();

  const [open, setOpen] = useState(false);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);
  const ref = useRef(null);

  const active =
    workspaces.find((w) => w.id === activeWorkspaceId) ??
    workspaces[0];

  const initial =
    (active?.name || "W").trim()[0]?.toUpperCase() || "W";

  useEffect(() => {
    if (!open) return;

    const away = (e) => {
      if (!ref.current?.contains(e.target)) {
        setOpen(false);
      }
    };

    const esc = (e) => {
      if (e.key === "Escape") setOpen(false);
    };

    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);

    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  // Reset the new-workspace field whenever the menu closes.
  useEffect(() => {
    if (!open) {
      setAdding(false);
      setName("");
      setCreating(false);
    }
  }, [open]);

  const pick = (id) => {
    setActiveWorkspaceId(id);
    setOpen(false);
    onPicked?.();
  };

  const create = async (e) => {
    e.preventDefault();

    const cleanName = name.trim();
    if (!cleanName || creating) return;

    try {
      setCreating(true);

      await addWorkspace(cleanName);

      setOpen(false);
      onPicked?.();
    } catch (error) {
      console.error("Workspace creation failed:", error);
      window.alert(
        `Could not create workspace: ${error.message}`
      );
    } finally {
      setCreating(false);
    }
  };

  const item =
    "flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-[13.5px] outline-none hover:bg-surface2 focus-visible:bg-surface2 disabled:cursor-not-allowed disabled:opacity-50";

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={`Workspace: ${active?.name ?? ""}`}
        title={`Workspace: ${active?.name ?? ""}`}
        className={`flex h-9 max-w-[200px] items-center gap-2 rounded-lg border border-line px-2.5 text-[13.5px] font-medium text-ink outline-none transition-colors hover:bg-surface2 focus-visible:bg-surface2 ${
          open ? "bg-surface2" : ""
        }`}
      >
        <span className="grid h-5 w-5 shrink-0 place-items-center rounded-md bg-ink/[0.08] text-[11px] font-semibold text-ink">
          {initial}
        </span>

        <span className="hidden min-w-0 flex-1 truncate sm:block">
          {active?.name}
        </span>

        <ChevronsUpDown
          size={14}
          className="hidden shrink-0 text-muted sm:block"
        />
      </button>

      {open && (
        <div className="absolute right-0 top-full z-40 mt-2 w-[232px] rounded-xl border border-line bg-surface p-1.5 text-ink shadow-[var(--shadow-pop)]">
          <p className="px-3 pb-1 pt-1.5 text-[11.5px] font-medium text-muted">
            Workspaces
          </p>

          <div
            role="listbox"
            aria-label="Workspaces"
            className="max-h-56 overflow-y-auto"
          >
            {workspaces.map((w) => {
              const selected = w.id === activeWorkspaceId;

              return (
                <button
                  key={w.id}
                  role="option"
                  aria-selected={selected}
                  className={item}
                  onClick={() => pick(w.id)}
                >
                  <span className="flex-1 truncate">
                    {w.name}
                  </span>

                  {selected && (
                    <Check size={14} className="shrink-0" />
                  )}
                </button>
              );
            })}
          </div>

          <div className="my-1 border-t border-line" />

          {adding ? (
            <form onSubmit={create} className="p-1.5">
              <input
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Escape") {
                    setAdding(false);
                  }
                }}
                placeholder="Workspace name…"
                disabled={creating}
                className="w-full rounded-md border border-ink/40 bg-surface px-2 py-1.5 text-[13.5px] outline-none"
              />

              <button
                type="submit"
                disabled={!name.trim() || creating}
                className={`${item} mt-1 justify-center bg-ink text-white hover:bg-ink/90`}
              >
                {creating ? "Creating…" : "Create workspace"}
              </button>

              <p className="mt-1 px-0.5 text-[11.5px] text-muted">
                Press Enter to create
              </p>
            </form>
          ) : (
            <button
              className={item}
              onClick={() => setAdding(true)}
            >
              <Plus size={15} />
              New workspace
            </button>
          )}

          <button
            className={item}
            onClick={() => {
              setOpen(false);
              onManage?.();
            }}
          >
            <Settings size={15} />
            Manage workspaces
          </button>
        </div>
      )}
    </div>
  );
}
