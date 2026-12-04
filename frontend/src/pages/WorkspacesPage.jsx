
import { useState } from "react";
import {
  Check,
  FolderOpen,
  Pencil,
  Plus,
  Trash2,
} from "lucide-react";

import {
  Page,
  PageTitle,
  btnGhost,
  btnPrimary,
  card,
  inputCls,
} from "../components/ui";

import { useApp } from "../context/AppContext";

export default function WorkspacesPage({ navigate }) {
  const {
    workspaces,
    allDocuments,
    conversations,
    activeWorkspaceId,
    setActiveWorkspaceId,
    addWorkspace,
    renameWorkspace,
    deleteWorkspace,
  } = useApp();

  const [name, setName] = useState("");
  const [editing, setEditing] = useState(null);
  const [editName, setEditName] = useState("");

  const [creating, setCreating] = useState(false);
  const [savingRename, setSavingRename] = useState(false);
  const [deletingId, setDeletingId] = useState(null);

  const create = async (e) => {
    e.preventDefault();

    const cleanName = name.trim();

    if (!cleanName || creating) return;

    try {
      setCreating(true);

      await addWorkspace(cleanName);

      setName("");
    } catch (error) {
      console.error("Workspace creation failed:", error);

      window.alert(
        `Could not create workspace: ${error.message}`
      );
    } finally {
      setCreating(false);
    }
  };

  const saveRename = async (workspace) => {
    const cleanName = editName.trim();

    if (!cleanName || cleanName === workspace.name) {
      setEditing(null);
      return;
    }

    if (savingRename) return;

    try {
      setSavingRename(true);

      await renameWorkspace(workspace.id, cleanName);

      setEditing(null);
    } catch (error) {
      console.error("Workspace rename failed:", error);

      window.alert(
        `Could not rename workspace: ${error.message}`
      );
    } finally {
      setSavingRename(false);
    }
  };

  const remove = async (workspace) => {
    if (workspaces.length <= 1) {
      window.alert("You must keep at least one workspace.");
      return;
    }

    const confirmation = window.prompt(
      `This will permanently delete "${workspace.name}" and its associated data.\n\nType the exact workspace name to confirm deletion:`
    );

    if (confirmation === null) return;

    if (confirmation !== workspace.name) {
      window.alert("The workspace name does not match.");
      return;
    }

    if (deletingId) return;

    try {
      setDeletingId(workspace.id);

      await deleteWorkspace(workspace.id, confirmation);
    } catch (error) {
      console.error("Workspace deletion failed:", error);

      window.alert(
        `Could not delete workspace: ${error.message}`
      );
    } finally {
      setDeletingId(null);
    }
  };

  return (
    <Page>
      <PageTitle
        title="Workspaces"
        sub="Group documents and chats by project, team or case."
      />

      <form
        onSubmit={create}
        className="mb-6 flex gap-3"
      >
        <input
          className={inputCls}
          placeholder="New workspace name… / कार्यक्षेत्रको नाम"
          value={name}
          onChange={(e) => setName(e.target.value)}
          disabled={creating}
        />

        <button
          type="submit"
          className={`${btnPrimary} shrink-0`}
          disabled={!name.trim() || creating}
        >
          <Plus size={16} />
          {creating ? "Creating…" : "Create"}
        </button>
      </form>

      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {workspaces.map((w) => {
          const active = w.id === activeWorkspaceId;

          const docs = allDocuments.filter(
            (d) => d.workspaceId === w.id
          ).length;

          const chats = conversations.filter(
            (c) => c.workspaceId === w.id
          ).length;

          return (
            <div
              key={w.id}
              className={`${card} flex flex-col gap-4 p-5 ${
                active ? "!border-ink/50" : ""
              }`}
            >
              <div className="flex items-start gap-3">
                <span
                  className={`grid h-10 w-10 shrink-0 place-items-center rounded-xl ${
                    active
                      ? "bg-brand text-on-brand"
                      : "bg-surface2 text-muted"
                  }`}
                >
                  <FolderOpen size={18} />
                </span>

                <div className="min-w-0 flex-1">
                  {editing === w.id ? (
                    <input
                      autoFocus
                      className={inputCls}
                      value={editName}
                      disabled={savingRename}
                      onChange={(e) =>
                        setEditName(e.target.value)
                      }
                      onBlur={() => saveRename(w)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.currentTarget.blur();
                        }

                        if (e.key === "Escape") {
                          setEditing(null);
                          setEditName("");
                        }
                      }}
                    />
                  ) : (
                    <p className="truncate text-[15.5px] font-semibold">
                      {w.name}
                    </p>
                  )}

                  <p className="text-xs text-muted">
                    {docs} documents · {chats} chats
                  </p>
                </div>

                {active && (
                  <span className="rounded-full border border-line px-2 py-0.5 text-[11px] font-medium text-muted">
                    Active
                  </span>
                )}
              </div>

              <div className="mt-auto flex flex-wrap gap-2">
                <button
                  type="button"
                  className={btnGhost}
                  onClick={() => {
                    setActiveWorkspaceId(w.id);
                    navigate("documents");
                  }}
                >
                  <Check size={15} />
                  Open
                </button>

                <button
                  type="button"
                  className={`${btnGhost} !px-2.5`}
                  disabled={savingRename || deletingId !== null}
                  onClick={() => {
                    setEditing(w.id);
                    setEditName(w.name);
                  }}
                  aria-label="Rename workspace"
                  title="Rename workspace"
                >
                  <Pencil size={15} />
                </button>

                <button
                  type="button"
                  className={`${btnGhost} !px-2.5 hover:!text-danger`}
                  disabled={
                    workspaces.length === 1 ||
                    deletingId !== null ||
                    savingRename
                  }
                  onClick={() => remove(w)}
                  aria-label="Delete workspace"
                  title="Delete workspace"
                >
                  {deletingId === w.id ? (
                    "Deleting…"
                  ) : (
                    <Trash2 size={15} />
                  )}
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </Page>
  );
}
