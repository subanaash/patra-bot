
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { isImage, makeThumbnail } from "../lib/files";
import { load, save } from "../lib/storage";
import { api, getKey } from "../lib/api";

const AppContext = createContext(null);

const uid = () =>
  typeof crypto !== "undefined" && crypto.randomUUID
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;

const DEFAULT_WORKSPACE = { id: "default", name: "My Workspace" };
const wsOf = (x) => x?.workspaceId || "default";
const DEFAULT_USER = { name: "", email: "", language: "en" };

const SYNC_MS = 25000;
const OUTBOX_KEY = "patra-outbox";
const REVS_KEY = "patra-sync-revs";
const INIT_KEY = "patra-sync-init";
const EMPTY_OUTBOX = { convs: [], workspaces: [], delConvs: [], delWorkspaces: [], activity: [] };

const settled = (c) =>
  c.messages.length > 0 &&
  !c.messages.some((m) => m.pending) &&
  c.messages[c.messages.length - 1].role !== "user";

const fromServer = (s) => ({
  id: s.id,
  title: s.title || "New chat",
  workspaceId: s.workspace_id,
  documentIds: s.document_ids || [],
  pinned: !!s.pinned,
  createdAt: s.created_at,
  messages: s.messages || [],
});

const sameItems = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);

const STATUS_NOTE = {
  processed_not_indexed: "Saved, but indexing failed",
  no_text_ocr_pending: "Saved, but no text was found",
  uploaded_vision_pending: "Saved, but the image could not be read",
};

export function AppProvider({ children }) {
  const [workspaces, setWsState] = useState(() => {
    const saved = load("patra-workspaces", null);
    return saved && saved.length ? saved : [DEFAULT_WORKSPACE];
  });

  const langSynced = useRef(null);
  const [meLoaded, setMeLoaded] = useState(false);
  const [langTry, setLangTry] = useState(0);

  const workspacesRef = useRef(workspaces);
  const setWorkspaces = useCallback((fn) => {
    const next = typeof fn === "function" ? fn(workspacesRef.current) : fn;
    workspacesRef.current = next;
    setWsState(next);
  }, []);

  const [allDocuments, setDocuments] = useState(() => load("patra-documents", []));
  const [conversations, setConvState] = useState(() =>
    load("patra-chats", []).map((c) => ({
      ...c,
      messages: c.messages.map((m) =>
        m.pending
          ? {
              ...m,
              pending: false,
              attachments: m.attachments?.map((a) =>
                a.status === "uploading"
                  ? { ...a, status: "error", note: "Upload interrupted" }
                  : a
              ),
            }
          : m
      ),
    }))
  );

  const convsRef = useRef(conversations);
  const setConversations = useCallback((fn) => {
    const next = typeof fn === "function" ? fn(convsRef.current) : fn;
    convsRef.current = next;
    setConvState(next);
  }, []);

  const [activeWorkspaceId, setActiveWorkspaceId] = useState(() =>
    load("patra-active-ws", "default")
  );
  const [user, setUser] = useState(() => ({
    ...DEFAULT_USER,
    ...load("patra-user", {}),
  }));
  const [allNotifications, setNotifications] = useState(() =>
    load("patra-notifications", [])
  );
  const [allActivity, setActState] = useState(() =>
    load("patra-activity", [])
  );

  const activityRef = useRef(allActivity);
  const setActivity = useCallback((fn) => {
    const next = typeof fn === "function" ? fn(activityRef.current) : fn;
    activityRef.current = next;
    setActState(next);
  }, []);

  const [allReports, setAllReports] = useState([]);
  const [reportsLoaded, setReportsLoaded] = useState(false);
  const [reportWs, setReportWs] = useState(() =>
    load("patra-report-ws", null)
  );

  const activeWsRef = useRef(activeWorkspaceId);
  activeWsRef.current = activeWorkspaceId;

  const docsRef = useRef(allDocuments);
  docsRef.current = allDocuments;

  // ---- synchronization engine ----

  const outboxRef = useRef({
    ...EMPTY_OUTBOX,
    ...load(OUTBOX_KEY, {}),
  });
  const revsRef = useRef({
    conversations: {},
    workspaces: {},
    ...load(REVS_KEY, {}),
  });
  const initDoneRef = useRef(!!load(INIT_KEY, false));
  const verRef = useRef({});
  const serverObjs = useRef(new WeakSet());
  const prevConvs = useRef(null);
  const flushTimer = useRef(null);
  const flushing = useRef(false);
  const flushAgain = useRef(false);
  const syncing = useRef(false);
  const engineRef = useRef(null);

  const saveSyncMeta = () => {
    save(OUTBOX_KEY, outboxRef.current);
    save(REVS_KEY, revsRef.current);
  };

  const queue = (kind, id) => {
    const ob = outboxRef.current;
    if (!ob[kind].includes(id)) ob[kind].push(id);
    saveSyncMeta();
  };

  const unqueue = (kind, id) => {
    outboxRef.current[kind] =
      outboxRef.current[kind].filter((x) => x !== id);
  };

  const scheduleFlush = () => {
    clearTimeout(flushTimer.current);
    flushTimer.current = setTimeout(
      () => engineRef.current?.flush(),
      800
    );
  };

  const flush = async () => {
    if (flushing.current) {
      flushAgain.current = true;
      return;
    }

    flushing.current = true;
    const ob = outboxRef.current;
    const revs = revsRef.current;

    try {
      for (const id of [...ob.delConvs]) {
        try {
          await api.sync.deleteConversation(id);
        } catch (e) {
          if (e.status !== 403 && e.status !== 404) throw e;
        }

        unqueue("delConvs", id);
        delete revs.conversations[id];
      }

      // Workspace changes use the authenticated workspace API directly.
      // Remove obsolete local-only workspace queues from older versions.
      ob.workspaces = [];
      ob.delWorkspaces = [];

      for (const id of [...ob.convs]) {
        const c = convsRef.current.find((x) => x.id === id);

        if (!c) {
          unqueue("convs", id);
          continue;
        }

        // Never sync legacy, missing, or inaccessible workspace IDs.
        if (
          !c.workspaceId ||
          c.workspaceId === "default" ||
          !workspacesRef.current.some((w) => w.id === c.workspaceId)
        ) {
          unqueue("convs", id);
          continue;
        }

        if (!settled(c)) continue;

        const ver = verRef.current[id] || 0;
        const res = await api.sync.saveConversation(c);

        revs.conversations[id] = Math.max(
          revs.conversations[id] || 0,
          res.rev
        );

        if ((verRef.current[id] || 0) === ver) {
          unqueue("convs", id);
        }
      }

      while (ob.activity.length) {
        const wanted = new Set(ob.activity);

        const items = activityRef.current
          .filter((a) => wanted.has(a.id))
          .slice(0, 500)
          .filter(
            (a) =>
              a.workspaceId &&
              a.workspaceId !== "default" &&
              workspacesRef.current.some((w) => w.id === a.workspaceId)
          )
          .map((a) => ({
            id: a.id,
            ts: a.ts,
            type: a.type,
            label: (a.label || "").slice(0, 200),
            workspace_id: a.workspaceId,
          }));

        if (items.length) {
          await api.sync.addActivity(items);
        }

        const sent = new Set(items.map((i) => i.id));

        ob.activity = ob.activity.filter(
          (id) =>
            !sent.has(id) &&
            activityRef.current.some((a) => a.id === id)
        );

        if (!items.length) break;
      }
    } catch {
      // Offline or server error: pending work remains queued.
    } finally {
      flushing.current = false;
      saveSyncMeta();

      if (flushAgain.current) {
        flushAgain.current = false;
        scheduleFlush();
      }
    }
  };

  const mergeWorkspaces = (serverList) => {
    // The server is authoritative. Never recreate local-only workspaces.
    const prev = workspacesRef.current;
    const next = (serverList || []).map((w) => ({
      id: w.id,
      name: w.name,
    }));

    const validIds = new Set(next.map((w) => w.id));

    outboxRef.current.workspaces = [];
    outboxRef.current.delWorkspaces = [];

    Object.keys(revsRef.current.workspaces || {}).forEach((id) => {
      if (!validIds.has(id)) {
        delete revsRef.current.workspaces[id];
      }
    });

    if (
      !sameItems(
        prev.map((w) => `${w.id}:${w.name}`),
        next.map((w) => `${w.id}:${w.name}`)
      )
    ) {
      setWorkspaces(next);
    }

    if (!validIds.has(activeWsRef.current)) {
      const nextActive = next[0]?.id || "";
      activeWsRef.current = nextActive;
      setActiveWorkspaceId(nextActive);
    }
  };

  const mergeConversations = (serverList) => {
    const ob = outboxRef.current;
    const revs = revsRef.current;
    const onServer = new Map(serverList.map((s) => [s.id, s]));
    const push = new Set(ob.convs);
    const del = new Set(ob.delConvs);
    const prev = convsRef.current;
    const next = [];
    const seen = new Set();

    for (const c of prev) {
      seen.add(c.id);
      if (del.has(c.id)) continue;

      // Preserve legacy local records. They are not synced and are not
      // displayed inside a valid server workspace.
      const s = onServer.get(c.id);

      if (!s) {
        if (revs.conversations[c.id] && !push.has(c.id)) {
          delete revs.conversations[c.id];
          continue;
        }

        next.push(c);
        continue;
      }

      if (
        push.has(c.id) ||
        s.rev <= (revs.conversations[c.id] || 0)
      ) {
        next.push(c);
        continue;
      }

      const fresh = fromServer(s);
      serverObjs.current.add(fresh);
      revs.conversations[c.id] = s.rev;
      next.push(fresh);
    }

    for (const s of serverList) {
      if (seen.has(s.id) || del.has(s.id)) continue;

      const fresh = fromServer(s);
      serverObjs.current.add(fresh);
      revs.conversations[s.id] = s.rev;
      next.push(fresh);
    }

    if (!sameItems(prev, next)) {
      setConversations(next);
    }
  };

  const mergeActivity = (serverList) => {
    const ob = outboxRef.current;
    const onServer = new Set(serverList.map((a) => a.id));
    const pending = new Set(ob.activity);
    const local = activityRef.current;
    const complete = serverList.length < 1000;
    const keep = [];

    for (const a of local) {
      if (onServer.has(a.id) || pending.has(a.id)) {
        keep.push(a);
        continue;
      }

      if (!initDoneRef.current) {
        keep.push(a);
        ob.activity.push(a.id);
        continue;
      }

      if (!complete) keep.push(a);
    }

    const known = new Set(keep.map((a) => a.id));

    const added = serverList
      .filter((s) => !known.has(s.id))
      .map((s) => ({
        id: s.id,
        ts: s.ts,
        type: s.type,
        label: s.label,
        workspaceId: s.workspace_id,
      }));

    if (added.length || keep.length !== local.length) {
      setActivity(
        [...keep, ...added]
          .sort((a, b) => b.ts - a.ts)
          .slice(0, 1000)
      );
    }
  };

  const syncNow = async () => {
    if (syncing.current) return;
    syncing.current = true;

    try {
      await flush();

      const state = await api.sync.state();

      mergeWorkspaces(state.workspaces || []);
      mergeConversations(state.conversations || []);
      mergeActivity(state.activity || []);

      if (!initDoneRef.current) {
        initDoneRef.current = true;
        save(INIT_KEY, true);
      }

      saveSyncMeta();
      scheduleFlush();
    } catch {
      // Try again on the next sync interval.
    } finally {
      syncing.current = false;
    }
  };

  const touchConv = (id) => {
    verRef.current[id] = (verRef.current[id] || 0) + 1;
    queue("convs", id);
    scheduleFlush();
  };

  engineRef.current = {
    flush,
    syncNow,
    touchConv,
    scheduleFlush,
  };

  // ---- persistence ----

  useEffect(() => save("patra-workspaces", workspaces), [workspaces]);
  useEffect(() => save("patra-documents", allDocuments), [allDocuments]);
  useEffect(() => save("patra-chats", conversations), [conversations]);
  useEffect(() => save("patra-active-ws", activeWorkspaceId), [activeWorkspaceId]);
  useEffect(() => save("patra-user", user), [user]);
  useEffect(() => save("patra-notifications", allNotifications), [allNotifications]);
  useEffect(() => save("patra-activity", allActivity), [allActivity]);
  useEffect(() => {
    if (reportWs) save("patra-report-ws", reportWs);
  }, [reportWs]);

  useEffect(() => {
    const prev = prevConvs.current;
    prevConvs.current = new Map(conversations.map((c) => [c.id, c]));

    conversations.forEach((c) => {
      const isNew = prev
        ? prev.get(c.id) !== c && !serverObjs.current.has(c)
        : !revsRef.current.conversations[c.id];

      if (
        isNew &&
        (c.messages.length > 0 || revsRef.current.conversations[c.id])
      ) {
        engineRef.current.touchConv(c.id);
      }
    });
  }, [conversations]);

  useEffect(() => {
    const run = () => {
      if (document.visibilityState === "visible") {
        engineRef.current.syncNow();
      }
    };

    run();

    const timer = setInterval(run, SYNC_MS);
    window.addEventListener("focus", run);
    window.addEventListener("online", run);

    return () => {
      clearInterval(timer);
      window.removeEventListener("focus", run);
      window.removeEventListener("online", run);
    };
  }, []);

  useEffect(() => {
    if (
      workspaces.length &&
      !workspaces.some((w) => w.id === activeWorkspaceId)
    ) {
      setActiveWorkspaceId(workspaces[0].id);
    }
  }, [workspaces, activeWorkspaceId]);

  // ---- startup data loading ----

  useEffect(() => {
    let cancelled = false;

    api
      .listDocuments()
      .then((serverDocs) => {
        if (cancelled) return;

        setDocuments((local) => {
          const localById = new Map(local.map((d) => [d.id, d]));

          return serverDocs
            .filter(
              (d) => d.workspaceId && d.workspaceId !== "default"
            )
            .map((d) => {
              const old = localById.get(d.id);

              return {
                ...old,
                ...d,
                workspaceId: d.workspaceId || old?.workspaceId || null,
              };
            });
        });
      })
      .catch(() => {
        // Backend offline: keep the locally saved list.
      });

    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    api
      .me(getKey())
      .then((me) => {
        setUser((u) => {
          const language = me.language || u.language;

          langSynced.current =
            me.language ||
            (u.language && u.language !== "en" ? "none" : "en");

          return {
            ...u,
            name: me.name,
            email: me.email,
            role: me.role,
            department: me.department,
            language,
          };
        });

        setMeLoaded(true);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    const lang = user.language;

    if (!meLoaded || !lang || lang === langSynced.current) return;

    let timer;

    api
      .setLanguage(lang)
      .then(() => {
        langSynced.current = lang;
      })
      .catch((e) => {
        console.warn("Could not save language:", e.message);

        if (e.status !== 400) {
          timer = setTimeout(() => setLangTry((n) => n + 1), 5000);
        }
      });

    return () => clearTimeout(timer);
  }, [user.language, meLoaded, langTry]);

  // ---- workspace management ----

  const addWorkspace = useCallback(async (name) => {
    const cleanName = (name || "").trim() || "Untitled workspace";

    const created = await api.sync.createWorkspace(cleanName);

    if (!created?.id) {
      throw new Error("The server did not return a workspace ID.");
    }

    const ws = {
      id: created.id,
      name: created.name || cleanName,
    };

    setWorkspaces((p) => [
      ...p.filter((w) => w.id !== ws.id),
      ws,
    ]);

    setActiveWorkspaceId(ws.id);
    activeWsRef.current = ws.id;

    return ws.id;
  }, [setWorkspaces]);

  const renameWorkspace = useCallback(async (id, name) => {
    const cleanName = (name || "").trim();
    if (!cleanName) return;

    if (!workspacesRef.current.some((w) => w.id === id)) {
      throw new Error("Workspace is not available in your account.");
    }

    const updated = await api.sync.renameWorkspace(id, cleanName);

    setWorkspaces((p) =>
      p.map((w) =>
        w.id === id
          ? { ...w, name: updated?.name || cleanName }
          : w
      )
    );
  }, [setWorkspaces]);

  const deleteWorkspace = useCallback(async (id, typedName) => {
    const current = workspacesRef.current;

    if (current.length <= 1) {
      throw new Error("You must keep at least one workspace.");
    }

    const workspace = current.find((w) => w.id === id);

    if (!workspace) {
      throw new Error("Workspace is not available in your account.");
    }

    if (typedName !== workspace.name) {
      throw new Error("The workspace name confirmation does not match.");
    }

    await api.sync.deleteWorkspace(id, typedName);

    const remaining = workspacesRef.current.filter((w) => w.id !== id);

    setWorkspaces(remaining);
    setDocuments((p) => p.filter((d) => wsOf(d) !== id));
    setConversations((p) => p.filter((c) => wsOf(c) !== id));
    setActivity((p) => p.filter((a) => wsOf(a) !== id));
    setNotifications((p) => p.filter((n) => wsOf(n) !== id));

    setReportWs((m) =>
      m
        ? Object.fromEntries(
            Object.entries(m).filter(([, ws]) => ws !== id)
          )
        : m
    );

    unqueue("workspaces", id);
    unqueue("delWorkspaces", id);
    delete revsRef.current.workspaces[id];

    if (activeWsRef.current === id) {
      const nextId = remaining[0]?.id || "";
      activeWsRef.current = nextId;
      setActiveWorkspaceId(nextId);
    }

    saveSyncMeta();
  }, [setWorkspaces, setActivity]);

  // ---- activity (dashboard) ----

  const logActivity = useCallback((type, label = "", workspaceId) => {
    const ws = workspaceId || activeWsRef.current;

    if (!ws || ws === "default") return;

    const entry = {
      id: uid(),
      ts: Date.now(),
      workspaceId: ws,
      type,
      label,
    };

    setActivity((p) => [entry, ...p].slice(0, 1000));
    queue("activity", entry.id);
    scheduleFlush();
  }, []);

  // ---- notifications ----

  const addNotification = useCallback((n) => {
    setNotifications((p) =>
      [
        {
          id: uid(),
          ts: Date.now(),
          read: false,
          workspaceId: activeWsRef.current,
          ...n,
        },
        ...p,
      ].slice(0, 100)
    );
  }, []);

  const markNotificationRead = useCallback((id) => {
    setNotifications((p) =>
      p.map((n) => (n.id === id ? { ...n, read: true } : n))
    );
  }, []);

  const markAllNotificationsRead = useCallback(() => {
    setNotifications((p) =>
      p.map((n) =>
        wsOf(n) === activeWsRef.current
          ? { ...n, read: true }
          : n
      )
    );
  }, []);

  const clearNotifications = useCallback(() => {
    setNotifications((p) =>
      p.filter((n) => wsOf(n) !== activeWsRef.current)
    );
  }, []);

  // ---- documents ----

  const addDocument = useCallback(
    (doc) => {
      const workspaceId = doc.workspaceId || activeWsRef.current;
      const id = doc.id ?? uid();

      setDocuments((p) => [
        {
          uploadedAt: new Date().toISOString(),
          status: "indexed",
          ...doc,
          id,
          workspaceId,
        },
        ...p.filter((d) => d.id !== id),
      ]);

      logActivity("upload", doc.name, workspaceId);

      const status = doc.status ?? "indexed";

      if (status === "indexed") {
        addNotification({
          type: "success",
          workspaceId,
          title: "Document ready",
          text: `${doc.name} is ready to search.`,
        });
      } else if (status === "local") {
        addNotification({
          type: "warning",
          workspaceId,
          title: "Saved in this browser only",
          text: `${doc.name} couldn't reach the server.`,
        });
      } else {
        addNotification({
          type: "warning",
          workspaceId,
          title: "Document saved, but not searchable",
          text: `${doc.name}: ${
            STATUS_NOTE[status] ?? "it could not be indexed."
          }`,
        });
      }
    },
    [addNotification, logActivity]
  );

  const removeDocument = useCallback((id) => {
    api.deleteDocument(id).catch(() => {});

    setDocuments((p) => p.filter((d) => d.id !== id));

    setConversations((p) =>
      p.map((c) =>
        c.documentIds?.includes(id)
          ? {
              ...c,
              documentIds: c.documentIds.filter((x) => x !== id),
            }
          : c
      )
    );
  }, []);

  // ---- conversations ----

  const newConversation = useCallback(
    (workspaceId, documentIds = []) => {
      const ws = workspaceId || activeWsRef.current;

      if (
        !ws ||
        ws === "default" ||
        !workspacesRef.current.some((w) => w.id === ws)
      ) {
        throw new Error(
          "Select an available workspace before starting a conversation."
        );
      }

      const blank = convsRef.current.find(
        (c) =>
          wsOf(c) === ws &&
          c.messages.length === 0 &&
          !c.documentIds?.length
      );

      if (blank && !documentIds.length) return blank.id;

      const conv = {
        id: uid(),
        title: "New chat",
        workspaceId: ws,
        documentIds,
        messages: [],
        createdAt: new Date().toISOString(),
      };

      setConversations((p) => [conv, ...p]);

      documentIds.forEach((id) => {
        const d = docsRef.current.find((x) => x.id === id);
        if (d) logActivity("open", d.name, wsOf(d));
      });

      return conv.id;
    },
    [logActivity]
  );

  const appendMessage = useCallback(
    (convId, message) => {
      const msg = {
        id: uid(),
        ts: Date.now(),
        ...message,
      };

      if (msg.role === "user") {
        const conv = convsRef.current.find((c) => c.id === convId);

        logActivity(
          "chat",
          (msg.text || "").slice(0, 60),
          conv ? wsOf(conv) : undefined
        );
      }

      setConversations((p) =>
        p.map((c) => {
          if (c.id !== convId) return c;

          const isFirstUser =
            msg.role === "user" &&
            !c.messages.some((m) => m.role === "user");

          const title = isFirstUser
            ? msg.text.slice(0, 48) +
              (msg.text.length > 48 ? "…" : "")
            : c.title;

          return {
            ...c,
            title,
            messages: [...c.messages, msg],
          };
        })
      );

      return msg.id;
    },
    [logActivity]
  );

  const updateMessage = useCallback((convId, msgId, patch) => {
    setConversations((p) =>
      p.map((c) =>
        c.id !== convId
          ? c
          : {
              ...c,
              messages: c.messages.map((m) =>
                m.id === msgId ? { ...m, ...patch } : m
              ),
            }
      )
    );
  }, []);

  const deleteConversation = useCallback((id) => {
    setConversations((p) => p.filter((c) => c.id !== id));

    unqueue("convs", id);
    queue("delConvs", id);
    scheduleFlush();
  }, []);

  const renameConversation = useCallback((id, title) => {
    const t = title.trim();
    if (!t) return;

    setConversations((p) =>
      p.map((c) => (c.id === id ? { ...c, title: t } : c))
    );
  }, []);

  const togglePin = useCallback((id) => {
    setConversations((p) =>
      p.map((c) =>
        c.id === id ? { ...c, pinned: !c.pinned } : c
      )
    );
  }, []);

  const attachDocuments = useCallback((convId, ids) => {
    if (!ids.length) return;

    setConversations((p) =>
      p.map((c) =>
        c.id !== convId
          ? c
          : {
              ...c,
              documentIds: [
                ...new Set([...(c.documentIds ?? []), ...ids]),
              ],
            }
      )
    );
  }, []);

  // ---- send message and upload attachments ----

  const sendMessage = useCallback(
    async (convId, text, files = [], workspaceId, libDocs = []) => {
      const content =
        text.trim() ||
        (files.length || libDocs.length
          ? "Please summarize the attached file(s)."
          : "");

      if (!content) return;

      const conv = convsRef.current.find((c) => c.id === convId);

      const effectiveWorkspaceId =
        workspaceId || conv?.workspaceId || activeWsRef.current;

      if (
        !effectiveWorkspaceId ||
        effectiveWorkspaceId === "default" ||
        !workspacesRef.current.some(
          (w) => w.id === effectiveWorkspaceId
        )
      ) {
        throw new Error(
          "Select an available workspace before sending a message."
        );
      }

      if (conv && conv.workspaceId !== effectiveWorkspaceId) {
        throw new Error(
          "This conversation belongs to a different workspace."
        );
      }

      workspaceId = effectiveWorkspaceId;

      const libAtt = libDocs.map((d) => ({
        name: d.name,
        size: d.size ?? 0,
        thumb: null,
        status: "ready",
        docId: d.id,
      }));

      if (libDocs.length) {
        attachDocuments(
          convId,
          libDocs.map((d) => d.id)
        );

        libDocs.forEach((d) =>
          logActivity("open", d.name, workspaceId)
        );
      }

      if (!files.length) {
        appendMessage(convId, {
          role: "user",
          text: content,
          ...(libAtt.length ? { attachments: libAtt } : {}),
        });

        return;
      }

      const msgId = uid();
      const thumbs = await Promise.all(
        files.map((f) => makeThumbnail(f))
      );

      const initial = files.map((f, i) => ({
        name: f.name,
        size: f.size,
        thumb: thumbs[i],
        isImage: isImage(f),
        status: "uploading",
      }));

      appendMessage(convId, {
        id: msgId,
        role: "user",
        text: content,
        attachments: [...libAtt, ...initial],
        pending: true,
      });

      const ids = [];

      const results = await Promise.all(
        files.map(async (file, i) => {
          try {
            const res = await api.uploadDocument(
              file,
              workspaceId
            );

            addDocument({
              id: res.id,
              name: file.name,
              size: file.size,
              workspaceId,
              status: res.status,
            });

            if (res.status === "indexed") {
              ids.push(res.id);

              return {
                ...initial[i],
                status: "ready",
                docId: res.id,
              };
            }

            return {
              ...initial[i],
              docId: res.id,
              status: "saved",
              note:
                STATUS_NOTE[res.status] ??
                "Saved, but not searchable",
            };
          } catch (e) {
            return {
              ...initial[i],
              status: "error",
              note: e.message,
            };
          }
        })
      );

      attachDocuments(convId, ids);

      updateMessage(convId, msgId, {
        attachments: [...libAtt, ...results],
        pending: false,
      });
    },
    [
      appendMessage,
      addDocument,
      attachDocuments,
      updateMessage,
      logActivity,
    ]
  );

  // ---- reports ----

  const refreshReports = useCallback(async () => {
    const list = await api.reports.list();
    const safe = Array.isArray(list) ? list : [];

    setAllReports(safe);
    setReportsLoaded(true);

    return safe;
  }, []);

  useEffect(() => {
    if (!reportsLoaded || reportWs !== null) return;

    // Do not assign reports without a workspace to an arbitrary workspace.
    setReportWs(
      Object.fromEntries(
        allReports
          .filter((r) => r.workspace_id)
          .map((r) => [r.id, r.workspace_id])
      )
    );
  }, [reportsLoaded, reportWs, allReports]);

  const claimReports = useCallback(
    async (workspaceId) => {
      let list;

      try {
        list = await refreshReports();
      } catch {
        return;
      }

      setReportWs((m) => {
        if (m === null) return m;

        let changed = false;
        const next = { ...m };

        list.forEach((r) => {
          if (!r.workspace_id && !next[r.id]) {
            next[r.id] = workspaceId;
            changed = true;
          }
        });

        return changed ? next : m;
      });
    },
    [refreshReports]
  );

  const reportWorkspaceOf = useCallback(
    (r) => r.workspace_id || reportWs?.[r.id] || null,
    [reportWs]
  );

  const reportInActiveWorkspace = useCallback(
    (r) =>
      reportWorkspaceOf(r) === activeWorkspaceId,
    [reportWorkspaceOf, activeWorkspaceId]
  );

  // ---- active workspace data ----

  const documents = useMemo(
    () =>
      allDocuments.filter(
        (d) => wsOf(d) === activeWorkspaceId
      ),
    [allDocuments, activeWorkspaceId]
  );

  const workspaceConversations = useMemo(
    () =>
      conversations.filter(
        (c) => wsOf(c) === activeWorkspaceId
      ),
    [conversations, activeWorkspaceId]
  );

  const activity = useMemo(
    () =>
      allActivity.filter(
        (a) => wsOf(a) === activeWorkspaceId
      ),
    [allActivity, activeWorkspaceId]
  );

  const notifications = useMemo(
    () =>
      allNotifications.filter(
        (n) => wsOf(n) === activeWorkspaceId
      ),
    [allNotifications, activeWorkspaceId]
  );

  const reports = useMemo(
    () =>
      reportWs === null
        ? []
        : allReports.filter(
            (r) =>
              reportWorkspaceOf(r) === activeWorkspaceId
          ),
    [
      allReports,
      reportWs,
      reportWorkspaceOf,
      activeWorkspaceId,
    ]
  );

  // ---- user ----

  const updateUser = useCallback(
    (patch) => setUser((u) => ({ ...u, ...patch })),
    []
  );

  const value = useMemo(
    () => ({
      user,
      setUser,
      updateUser,

      workspaces,
      activeWorkspaceId,
      setActiveWorkspaceId,
      addWorkspace,
      renameWorkspace,
      deleteWorkspace,

      documents,
      allDocuments,
      addDocument,
      removeDocument,

      conversations,
      workspaceConversations,
      newConversation,
      appendMessage,
      updateMessage,
      deleteConversation,
      renameConversation,
      togglePin,
      attachDocuments,
      sendMessage,

      notifications,
      addNotification,
      markNotificationRead,
      markAllNotificationsRead,
      clearNotifications,

      activity,
      logActivity,

      reports,
      reportsLoaded,
      refreshReports,
      claimReports,
      reportInActiveWorkspace,
    }),
    [
      user,
      updateUser,
      workspaces,
      activeWorkspaceId,
      addWorkspace,
      renameWorkspace,
      deleteWorkspace,
      documents,
      allDocuments,
      addDocument,
      removeDocument,
      conversations,
      workspaceConversations,
      newConversation,
      appendMessage,
      updateMessage,
      deleteConversation,
      renameConversation,
      togglePin,
      attachDocuments,
      sendMessage,
      notifications,
      addNotification,
      markNotificationRead,
      markAllNotificationsRead,
      clearNotifications,
      activity,
      logActivity,
      reports,
      reportsLoaded,
      refreshReports,
      claimReports,
      reportInActiveWorkspace,
    ]
  );

  return (
    <AppContext.Provider value={value}>
      {children}
    </AppContext.Provider>
  );
}

export function useApp() {
  const ctx = useContext(AppContext);

  if (!ctx) {
    throw new Error("useApp must be used inside <AppProvider>");
  }

  return ctx;
}
