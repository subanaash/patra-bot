
const BASE = `${(import.meta.env.VITE_API_URL || "").replace(/\/$/, "")}/api`;
const KEY = "patra-key";

export const getKey = () => {
  try {
    return localStorage.getItem(KEY) || "";
  } catch {
    return "";
  }
};

export const setKey = (k) => {
  try {
    localStorage.setItem(KEY, k);
  } catch {}
};

const clearKey = () => {
  try {
    localStorage.removeItem(KEY);
  } catch {}
};

async function request(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const key = getKey();

  if (key && !headers.Authorization) {
    headers.Authorization = `Bearer ${key}`;
  }

  const res = await fetch(`${BASE}${path}`, {
    ...options,
    headers,
  });

  if (res.status === 401) {
    clearKey();
    window.dispatchEvent(new Event("patra-unauthorized"));
  }

  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;

    try {
      const body = await res.json();

      if (body.detail) {
        detail =
          typeof body.detail === "string"
            ? body.detail
            : JSON.stringify(body.detail);
      }
    } catch {}

    console.warn(
      "API error",
      options.method || "GET",
      path,
      detail
    );

    const err = new Error(detail);
    err.status = res.status;
    throw err;
  }

  if (res.status === 204) {
    return null;
  }

  return res.json();
}

const json = (body) => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const send = (method, body) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  async uploadDocument(file, workspaceId) {
    if (!workspaceId || workspaceId === "default") {
      throw new Error("A valid workspace must be selected before uploading.");
    }

    const fd = new FormData();
    fd.append("file", file);
    fd.append("workspace_id", workspaceId);

    const r = await request("/documents/upload", {
      method: "POST",
      body: fd,
    });

    return {
      id: r.document_id,
      status: r.status,
      chunks: r.chunk_count ?? 0,
      error: r.index_error ?? null,
    };
  },
    actions: {
    approve: (id) => request(`/actions/${encodeURIComponent(id)}/approve`, { method: "POST" }),
    reject: (id) => request(`/actions/${encodeURIComponent(id)}/reject`, { method: "POST" }),
  },
  passage: (documentId, chunkId) =>
    
    request(`/documents/${encodeURIComponent(documentId)}/passage?chunk_id=${encodeURIComponent(chunkId)}`),

  me: (key) =>
    request("/auth/me", {
      headers: { Authorization: `Bearer ${key}` },
    }),

  setLanguage: (language) =>
    request("/auth/language", send("PUT", { language })),

  signOut() {
    clearKey();
    window.dispatchEvent(new Event("patra-unauthorized"));
  },

  async listDocuments() {
    const r = await request("/documents");

    return (r.documents ?? []).map((d) => ({
      id: d.document_id,
      name: d.filename,
      size: d.size,
      workspaceId: d.workspace_id,
      status: d.status,
      uploadedAt: d.uploaded_at,
    }));
  },

  deleteDocument: (id) =>
    request(`/documents/${encodeURIComponent(id)}`, {
      method: "DELETE",
    }),

  deleteDocument: (id) => request(`/documents/${id}`, { method: "DELETE" }),
  passage: (documentId, chunkId) =>
    request(`/documents/${encodeURIComponent(documentId)}/passage?chunk_id=${encodeURIComponent(chunkId)}`),  

  async chat(
    message,
    {
      workspaceId,
      conversationId,
      documentIds,
      imageDocumentIds,
      history,
      mode,
      language,
    }
  ) {
    if (!workspaceId || workspaceId === "default") {
      throw new Error("A valid workspace must be selected before chatting.");
    }

    const r = await request(
      "/chat",
      json({
        message,
        workspace_id: workspaceId,
        conversation_id: conversationId,
        document_ids: documentIds ?? [],
        image_document_ids: imageDocumentIds ?? [],
        history,
        mode,
        language: language ?? null,
      })
    );

    return {
      answer: r.response ?? "",
      sources: r.sources ?? [],
      table: r.table ?? null,
            images: r.images ?? [],
      actions: r.actions ?? [],
    };
  },

  async imageBlob(id) {
    const res = await fetch(
      `${BASE}/images/${encodeURIComponent(id)}`,
      {
        headers: {
          Authorization: `Bearer ${getKey()}`,
        },
      }
    );

    if (!res.ok) {
      throw new Error(`${res.status} ${res.statusText}`);
    }

    return res.blob();
  },

  async translate(text, source, target) {
    const r = await request(
      "/translate",
      json({ text, source, target })
    );

    return r.translation ?? "";
  },
    // ---- Nepali voice (server side speech-to-text and text-to-speech) ----
  speech: {
    status: () => request("/speech/status"),
    // blob: a WAV recording; lang: "ne" | "hi" | "en"
    transcribe(blob, lang) {
      const fd = new FormData();
      fd.append("audio", blob, "voice.wav");
      fd.append("lang", lang);
      return request("/speech/transcribe", { method: "POST", body: fd });
    },
    // returns a WAV Blob of the text read aloud
    async speak(text, lang) {
      const res = await fetch(`${BASE}/speech/speak`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${getKey()}` },
        body: JSON.stringify({ text, lang }),
      });
      if (!res.ok) {
        let detail = `${res.status} ${res.statusText}`;
        try { detail = (await res.json()).detail || detail; } catch { /* not JSON */ }
        throw new Error(detail);
      }
      return res.blob();
    },
  },
  async uploadedImageBlob(id) {
    const res = await fetch(
      `${BASE}/images/uploaded/${encodeURIComponent(id)}`,
      {
        headers: {
          Authorization: `Bearer ${getKey()}`,
        },
      }
    );

    if (!res.ok) {
      throw new Error(`${res.status} ${res.statusText}`);
    }

    return res.blob();
  },

  listImages: (workspaceId) =>
    request(
      `/images?workspace_id=${encodeURIComponent(workspaceId)}`
    ).then((r) => r.images ?? []),

  // kind: "uploaded" or "generated"
  renameImage: (kind, id, label) =>
    request(
      `/images/${kind === "uploaded" ? "uploaded/" : ""}${encodeURIComponent(id)}`,
      send("PATCH", { label })
    ),

  deleteImage: (kind, id) =>
    request(
      `/images/${kind === "uploaded" ? "uploaded/" : ""}${encodeURIComponent(id)}`,
      { method: "DELETE" }
    ),

  async compare(docIdA, docIdB) {
    const r = await request(
      "/compare",
      json({
        document_a: docIdA,
        document_b: docIdB,
      })
    );

    return {
      summary: r.summary ?? "",
      differences: r.differences ?? [],
    };
  },

  // ---- workspaces, conversations and activity ----
  sync: {
    state: () => request("/state"),

    // Workspace management
    listWorkspaces: () =>
      request("/workspaces").then((r) => r.workspaces ?? []),

    createWorkspace: (name, departmentId = null) =>
      request(
        "/workspaces",
        json({
          name: name.trim(),
          ...(departmentId
            ? { department_id: departmentId }
            : {}),
        })
      ),

    getWorkspace: (id) =>
      request(`/workspaces/${encodeURIComponent(id)}`),

    renameWorkspace: (id, name) =>
      request(
        `/workspaces/${encodeURIComponent(id)}`,
        send("PATCH", { name: name.trim() })
      ),

    deleteWorkspace: (id, confirmName) =>
      request(
        `/workspaces/${encodeURIComponent(id)}?confirm_name=${encodeURIComponent(confirmName)}`,
        { method: "DELETE" }
      ),

    // Conversation management
    saveConversation: (c) => {
      if (!c.workspaceId || c.workspaceId === "default") {
        throw new Error(
          "Cannot save conversation: it does not have a valid workspace ID."
        );
      }

      return request(
        `/conversations/${encodeURIComponent(c.id)}`,
        send("PUT", {
          workspace_id: c.workspaceId,
          title: c.title || "New chat",
          pinned: !!c.pinned,
          document_ids: c.documentIds ?? [],
          messages: (c.messages ?? []).map((m) =>
            m.attachments
              ? {
                  ...m,
                  attachments: m.attachments.map(
                    ({ thumb, ...attachment }) => attachment
                  ),
                }
              : m
          ),
        })
      );
    },

    deleteConversation: (id) =>
      request(
        `/conversations/${encodeURIComponent(id)}`,
        { method: "DELETE" }
      ),

    addActivity: (items) =>
      request("/activity", send("POST", { items })),
  },

  // ---- reports saved by the agent ----
  reports: {
    list: () =>
      request("/reports").then((r) => r.reports),

    get: (id) =>
      request(`/reports/${encodeURIComponent(id)}`),

    update: (id, patch) =>
      request(
        `/reports/${encodeURIComponent(id)}`,
        send("PATCH", patch)
      ),

    remove: (id) =>
      request(
        `/reports/${encodeURIComponent(id)}`,
        { method: "DELETE" }
      ),
  },

  // ---- admin ----
  admin: {
    roles: () =>
      request("/admin/roles").then((r) => r.roles),

    departments: () =>
      request("/admin/departments").then((r) => r.departments),

    createDepartment: (name) =>
      request("/admin/departments", send("POST", { name })),

    renameDepartment: (id, name) =>
      request(
        `/admin/departments/${id}`,
        send("PATCH", { name })
      ),

    deleteDepartment: (id) =>
      request(`/admin/departments/${id}`, {
        method: "DELETE",
      }),

    users: () =>
      request("/admin/users").then((r) => r.users),

    createUser: (body) =>
      request("/admin/users", send("POST", body)),

    updateUser: (id, patch) =>
      request(
        `/admin/users/${id}`,
        send("PATCH", patch)
      ).then((r) => r.user),

    rotateKey: (id) =>
      request(`/admin/users/${id}/rotate-key`, {
        method: "POST",
      }),

    deleteUser: (id) =>
      request(`/admin/users/${id}`, {
        method: "DELETE",
      }),

    organization: () =>
      request("/organization"),

    saveOrganization: (body) =>
      request("/organization", send("PUT", body)),
  },
};
