const state = {
  overview: null,
  targetId: "claude",
  extraDocIds: new Set(),
  lastCompiledText: "",
  lastDetectedText: "",
  selectedProposalId: null,
  docFolderFilter: "all",
  docMode: "upload",
  selectedDocId: null,
  selectedDocIds: new Set(),
  selectedFiles: [],
};

const TARGET_LABELS = {
  claude: "Claude",
  chatgpt: "ChatGPT",
  "chatgpt-custom-instructions": "Custom Inst.",
  gemini: "Gemini",
  mcp: "MCP",
};

async function api(url, opts = {}) {
  const isForm = opts.body instanceof FormData;
  const headers = isForm
    ? { ...(opts.headers || {}) }
    : { "Content-Type": "application/json", ...(opts.headers || {}) };
  const res = await fetch(url, { ...opts, headers });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || res.statusText);
  }
  return res;
}

function switchView(viewName) {
  document.querySelectorAll(".nav-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === viewName);
  });
  document.querySelectorAll(".view").forEach((v) => {
    v.classList.toggle("active", v.id === `view-${viewName}`);
  });
  if (viewName === "documents") renderDocumentsView();
  if (viewName === "proposals") loadProposals();
  if (viewName === "skills") loadSkills();
}

function setupNav() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchView(btn.dataset.view));
  });
}

function compilePayload() {
  return {
    profile_id: document.getElementById("profile-select").value,
    target_id: state.targetId,
    lang: document.getElementById("lang-select").value || null,
    variant: document.getElementById("variant-input").value.trim() || null,
    max_sensitivity: document.getElementById("sensitivity-select").value || null,
    redact_pii: document.getElementById("redact-toggle").checked,
    ad_hoc_offer: document.getElementById("offer-text").value.trim() || null,
    extra_doc_ids: Array.from(state.extraDocIds),
  };
}

async function runCompile() {
  const payload = compilePayload();
  if (!payload.profile_id) return;
  const res = await api("/api/compile", { method: "POST", body: JSON.stringify(payload) });
  const data = await res.json();
  state.lastCompiledText = data.text;
  document.getElementById("compiled-preview").textContent = data.text;

  const limit = data.max_chars;
  const stats = limit
    ? `${data.char_count} / ${limit} caractères · ~${data.estimated_tokens} tokens`
    : `${data.char_count} caractères · ~${data.estimated_tokens} tokens`;
  document.getElementById("budget-stats").textContent = stats;
  document.getElementById("budget-flags").textContent = data.truncated ? "Tronqué au budget" : "";

  const fill = document.getElementById("budget-fill");
  fill.classList.remove("warn", "danger");
  if (limit) {
    const pct = Math.min(100, Math.round((data.char_count / limit) * 100));
    fill.style.width = `${pct}%`;
    if (data.truncated || pct >= 95) fill.classList.add("danger");
    else if (pct >= 75) fill.classList.add("warn");
  } else {
    fill.style.width = "20%";
  }
}

function renderTargetTabs() {
  const wrap = document.getElementById("target-tabs");
  wrap.innerHTML = "";
  const ids = Object.keys(state.overview.targets);
  ids.forEach((tid) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `target-tab ${tid === state.targetId ? "active" : ""}`;
    btn.textContent = TARGET_LABELS[tid] || tid;
    btn.addEventListener("click", () => {
      state.targetId = tid;
      const preset = state.overview.targets[tid];
      document.getElementById("redact-toggle").checked = Boolean(preset.redact_pii);
      renderTargetTabs();
      runCompile();
    });
    wrap.appendChild(btn);
  });
}

function renderCatalogTree() {
  const tree = document.getElementById("catalog-tree");
  tree.innerHTML = "";
  document.getElementById("clear-catalog-btn").classList.toggle("hidden", state.extraDocIds.size === 0);

  const grouped = state.overview.documents_by_folder;
  Object.entries(grouped).forEach(([folder, docs]) => {
    const group = document.createElement("div");
    group.className = "catalog-group";

    const head = document.createElement("div");
    head.className = "catalog-group-head";
    const title = document.createElement("span");
    title.className = "catalog-group-title";
    title.textContent = `${folder} (${docs.length})`;

    const allChecked = docs.length > 0 && docs.every((d) => state.extraDocIds.has(d.id));
    const toggleBtn = document.createElement("button");
    toggleBtn.type = "button";
    toggleBtn.className = "mini-link-btn";
    toggleBtn.textContent = allChecked ? "Aucun" : "Tout cocher";
    toggleBtn.addEventListener("click", () => {
      docs.forEach((d) => {
        if (allChecked) state.extraDocIds.delete(d.id);
        else state.extraDocIds.add(d.id);
      });
      renderCatalogTree();
      runCompile();
    });

    head.append(title, toggleBtn);
    group.appendChild(head);

    docs.forEach((doc) => {
      const row = document.createElement("label");
      row.className = "catalog-item";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = state.extraDocIds.has(doc.id);
      cb.addEventListener("change", () => {
        if (cb.checked) state.extraDocIds.add(doc.id);
        else state.extraDocIds.delete(doc.id);
        document.getElementById("clear-catalog-btn").classList.toggle("hidden", state.extraDocIds.size === 0);
        renderCatalogTree();
        runCompile();
      });

      const info = document.createElement("div");
      const idLine = document.createElement("div");
      idLine.className = "mono";
      idLine.textContent = doc.id;
      const sum = document.createElement("div");
      sum.className = "catalog-item-summary";
      sum.textContent = doc.summary;
      info.append(idLine, sum);
      row.append(cb, info);
      group.appendChild(row);
    });
    tree.appendChild(group);
  });
}

function setDocMode(mode) {
  state.docMode = mode;
  document.querySelectorAll("[data-doc-mode]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.docMode === mode);
  });
  ["upload", "create", "edit"].forEach((m) => {
    document.getElementById(`doc-panel-${m}`).classList.toggle("hidden", m !== mode);
  });
}

function populateFolderSelects() {
  const folders = state.overview.folders || ["."];
  ["upload-folder", "create-folder", "bulk-move-folder"].forEach((selId) => {
    const sel = document.getElementById(selId);
    if (!sel) return;
    const prev = sel.value;
    sel.innerHTML = "";
    folders.forEach((f) => {
      const opt = document.createElement("option");
      opt.value = f;
      opt.textContent = f === "." ? "(racine du vault)" : f;
      sel.appendChild(opt);
    });
    if (prev && folders.includes(prev)) sel.value = prev;
    else if (folders.includes("cours") && selId === "upload-folder") sel.value = "cours";
  });
}

function getVisibleDocs() {
  const grouped = state.overview.documents_by_folder;
  const visibleEntries = Object.entries(grouped).filter(
    ([folder]) => state.docFolderFilter === "all" || folder === state.docFolderFilter
  );
  return visibleEntries.flatMap(([, docs]) => docs);
}

function updateBulkToolbar(visibleDocs) {
  const count = state.selectedDocIds.size;
  document.getElementById("docs-selected-count").textContent =
    count <= 1 ? `${count} sélectionné` : `${count} sélectionnés`;
  document.getElementById("docs-bulk-actions").classList.toggle("hidden", count === 0);
  document.getElementById("bulk-delete-btn").textContent = `Supprimer (${count})`;

  const selectAllEl = document.getElementById("docs-select-all");
  selectAllEl.checked =
    visibleDocs.length > 0 && visibleDocs.every((d) => state.selectedDocIds.has(d.id));
  selectAllEl.indeterminate =
    count > 0 && !selectAllEl.checked && visibleDocs.some((d) => state.selectedDocIds.has(d.id));
}

function renderDocumentsView() {
  if (!state.overview) return;
  populateFolderSelects();

  const pills = document.getElementById("folder-pills");
  pills.innerHTML = "";
  const folderOptions = [
    { key: "all", label: "Tous" },
    ...(state.overview.folders || ["."]).map((f) => ({
      key: f === "." ? "racine" : f,
      label: f === "." ? "racine" : f,
    })),
  ];

  folderOptions.forEach(({ key, label }) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `folder-pill ${state.docFolderFilter === key ? "active" : ""}`;
    btn.textContent = label;
    btn.addEventListener("click", () => {
      state.docFolderFilter = key;
      if (key !== "all") {
        const mapped = key === "racine" ? "." : key;
        document.getElementById("upload-folder").value = mapped;
        document.getElementById("create-folder").value = mapped;
      }
      renderDocumentsView();
    });
    pills.appendChild(btn);
  });

  const visibleDocs = getVisibleDocs();
  // Drop selected IDs that no longer exist in vault
  const allValidIds = new Set(Object.values(state.overview.documents_by_folder).flat().map((d) => d.id));
  for (const id of Array.from(state.selectedDocIds)) {
    if (!allValidIds.has(id)) state.selectedDocIds.delete(id);
  }
  updateBulkToolbar(visibleDocs);

  const list = document.getElementById("docs-list");
  list.innerHTML = "";
  visibleDocs.forEach((doc) => {
    const row = document.createElement("div");
    row.className = "doc-row";

    const checkWrap = document.createElement("label");
    checkWrap.className = "doc-row-check";
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = state.selectedDocIds.has(doc.id);
    cb.ariaLabel = `Sélectionner ${doc.id}`;
    cb.addEventListener("change", () => {
      if (cb.checked) state.selectedDocIds.add(doc.id);
      else state.selectedDocIds.delete(doc.id);
      updateBulkToolbar(visibleDocs);
    });
    checkWrap.appendChild(cb);

    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `list-item ${doc.id === state.selectedDocId ? "active" : ""}`;
    btn.innerHTML =
      `<div><span class="doc-type-badge">${doc.file_type.toUpperCase()}</span><strong>${doc.title}</strong></div>` +
      `<div class="mono muted">${doc.id}</div>` +
      `<div class="muted">${doc.summary}</div>`;
    btn.addEventListener("click", () => openDocumentEditor(doc.id));

    row.append(checkWrap, btn);
    list.appendChild(row);
  });

  if (visibleDocs.length === 0) {
    list.innerHTML = '<p class="help-text">Aucun document dans ce dossier. Importe un PDF ou crée un fichier Markdown à droite.</p>';
  }
}

function renderUploadFileChips() {
  const wrap = document.getElementById("upload-file-chips");
  wrap.innerHTML = "";
  document.getElementById("dropzone-label").textContent = state.selectedFiles.length
    ? `${state.selectedFiles.length} fichier(s) prêt(s) à importer — clique ou glisse pour en ajouter d'autres`
    : "Glisse tes fichiers ici ou clique pour parcourir (.pdf, .md, .txt)";

  state.selectedFiles.forEach((file, idx) => {
    const chip = document.createElement("span");
    chip.className = "chip chip-remove";
    const nameSpan = document.createElement("span");
    nameSpan.textContent = file.name;
    const xBtn = document.createElement("button");
    xBtn.type = "button";
    xBtn.className = "chip-x";
    xBtn.textContent = "×";
    xBtn.ariaLabel = `Retirer ${file.name}`;
    xBtn.addEventListener("click", () => {
      state.selectedFiles.splice(idx, 1);
      renderUploadFileChips();
    });
    chip.append(nameSpan, xBtn);
    wrap.appendChild(chip);
  });
}

async function openDocumentEditor(docId) {
  state.selectedDocId = docId;
  const res = await api(`/api/documents/${encodeURI(docId)}`);
  const doc = await res.json();

  document.getElementById("tab-doc-edit").classList.remove("hidden");
  setDocMode("edit");

  document.getElementById("edit-doc-id").textContent = doc.id;
  document.getElementById("edit-title").value = doc.title || "";
  document.getElementById("edit-summary").value = doc.summary || "";
  document.getElementById("edit-lang").value = doc.lang || "";
  document.getElementById("edit-variant").value = doc.variant || "";
  document.getElementById("edit-sensitivity").value = doc.sensitivity || "standard";
  document.getElementById("edit-tags").value = (doc.tags || []).join(", ");
  document.getElementById("edit-doc-status").textContent = "";

  const isRoot = !doc.id.includes("/");
  document.getElementById("edit-meta-fields").classList.toggle("hidden", isRoot);

  if (doc.editable) {
    document.getElementById("edit-raw-wrap").classList.remove("hidden");
    document.getElementById("edit-pdf-wrap").classList.add("hidden");
    document.getElementById("edit-raw-text").value = doc.raw_text || "";
  } else {
    document.getElementById("edit-raw-wrap").classList.add("hidden");
    document.getElementById("edit-pdf-wrap").classList.remove("hidden");
    document.getElementById("edit-pdf-text").textContent = doc.extracted_text || "";
  }

  renderDocumentsView();
}

async function copyText(text, btn, defaultLabel) {
  if (!text) return;
  await navigator.clipboard.writeText(text);
  btn.textContent = "Copié";
  setTimeout(() => {
    btn.textContent = defaultLabel;
  }, 1500);
}

async function loadOverview() {
  const res = await api("/api/overview");
  state.overview = await res.json();
  document.getElementById("vault-path").textContent = state.overview.vault_path;
  document.getElementById("docs-badge").textContent = state.overview.documents_count ?? 0;
  document.getElementById("pending-badge").textContent = state.overview.pending_proposals_count;
  document.getElementById("skills-badge").textContent = state.overview.skills_count;

  const sel = document.getElementById("profile-select");
  const prevProfile = sel.value;
  sel.innerHTML = "";
  state.overview.profiles.forEach((p) => {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = p.name;
    sel.appendChild(opt);
  });
  if (prevProfile) sel.value = prevProfile;

  renderTargetTabs();
  renderCatalogTree();
  renderDocumentsView();
  await runCompile();
}

async function loadProposals() {
  const res = await api("/api/proposals");
  const data = await res.json();
  const list = document.getElementById("proposals-list");
  list.innerHTML = "";
  if (!data.proposals.length) {
    list.innerHTML = '<p class="help-text">Aucune proposition enregistrée.</p>';
    return;
  }
  data.proposals.forEach((p) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `list-item ${p.id === state.selectedProposalId ? "active" : ""}`;
    btn.innerHTML = `<div class="mono">${p.target_path} [${p.status}]</div><div class="muted">${p.rationale}</div>`;
    btn.addEventListener("click", () => inspectProposal(p.id));
    list.appendChild(btn);
  });
}

async function inspectProposal(id) {
  state.selectedProposalId = id;
  const res = await api(`/api/proposals/${encodeURIComponent(id)}/diff`);
  const data = await res.json();
  const p = data.proposal;
  document.getElementById("diff-title").textContent = `${p.action} — ${p.target_path} (${p.status})`;
  document.getElementById("diff-rationale").textContent = p.rationale;
  const actions = document.getElementById("diff-actions");
  actions.classList.toggle("hidden", p.status !== "pending");

  const viewer = document.getElementById("diff-viewer");
  viewer.innerHTML = "";
  data.diff.split("\n").forEach((line) => {
    const span = document.createElement("span");
    span.textContent = line;
    if (line.startsWith("+") && !line.startsWith("+++")) span.className = "diff-add";
    else if (line.startsWith("-") && !line.startsWith("---")) span.className = "diff-del";
    else span.style.display = "block";
    viewer.appendChild(span);
  });
  loadProposals();
}

async function loadSkills() {
  const res = await api("/api/skills");
  const data = await res.json();
  const list = document.getElementById("skills-list");
  list.innerHTML = "";
  data.skills.forEach((s) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "list-item";
    btn.innerHTML = `<strong>${s.name}</strong><div class="muted">${s.description}</div>`;
    btn.addEventListener("click", async () => {
      const detail = await (await api(`/api/skills/${encodeURIComponent(s.name)}`)).json();
      document.getElementById("skill-title").textContent = detail.name;
      document.getElementById("skill-desc").textContent = detail.description;
      document.getElementById("skill-body").textContent = detail.body;
    });
    list.appendChild(btn);
  });
}

function wireDocumentsEvents() {
  document.getElementById("goto-docs-btn").addEventListener("click", () => {
    switchView("documents");
    setDocMode("upload");
  });
  document.getElementById("open-upload-btn").addEventListener("click", () => setDocMode("upload"));
  document.getElementById("clear-catalog-btn").addEventListener("click", () => {
    state.extraDocIds.clear();
    renderCatalogTree();
    runCompile();
  });

  document.querySelectorAll("[data-doc-mode]").forEach((btn) => {
    btn.addEventListener("click", () => setDocMode(btn.dataset.docMode));
  });

  document.getElementById("docs-select-all").addEventListener("change", (e) => {
    const visibleDocs = getVisibleDocs();
    visibleDocs.forEach((d) => {
      if (e.target.checked) state.selectedDocIds.add(d.id);
      else state.selectedDocIds.delete(d.id);
    });
    renderDocumentsView();
  });

  document.getElementById("bulk-to-composer-btn").addEventListener("click", async () => {
    for (const id of state.selectedDocIds) {
      state.extraDocIds.add(id);
    }
    switchView("composer");
    renderCatalogTree();
    await runCompile();
  });

  document.getElementById("bulk-move-btn").addEventListener("click", async () => {
    const docIds = Array.from(state.selectedDocIds);
    const targetFolder = document.getElementById("bulk-move-folder").value;
    if (!docIds.length) return;
    const res = await api("/api/documents/move", {
      method: "POST",
      body: JSON.stringify({ doc_ids: docIds, target_folder: targetFolder }),
    });
    const data = await res.json();
    state.selectedDocIds.clear();
    document.getElementById("folder-status").textContent = `${data.moved.length} document(s) déplacé(s) vers ${targetFolder}.`;
    await loadOverview();
  });

  document.getElementById("bulk-delete-btn").addEventListener("click", async () => {
    const docIds = Array.from(state.selectedDocIds);
    if (!docIds.length) return;
    const res = await api("/api/documents/batch-delete", {
      method: "POST",
      body: JSON.stringify({ doc_ids: docIds }),
    });
    const data = await res.json();
    for (const id of data.deleted) {
      state.selectedDocIds.delete(id);
      state.extraDocIds.delete(id);
      if (state.selectedDocId === id) {
        state.selectedDocId = null;
        document.getElementById("tab-doc-edit").classList.add("hidden");
        setDocMode("upload");
      }
    }
    document.getElementById("folder-status").textContent = `${data.deleted.length} document(s) supprimé(s).`;
    await loadOverview();
  });

  document.getElementById("create-folder-btn").addEventListener("click", async () => {
    const input = document.getElementById("new-folder-name");
    const status = document.getElementById("folder-status");
    const name = input.value.trim();
    if (!name) return;
    try {
      await api("/api/folders", { method: "POST", body: JSON.stringify({ name }) });
      input.value = "";
      state.docFolderFilter = name;
      status.textContent = `Dossier '${name}' créé.`;
      await loadOverview();
    } catch (err) {
      status.textContent = err.message;
    }
  });

  const dropzone = document.getElementById("dropzone");
  const fileInput = document.getElementById("upload-file-input");
  const addFiles = (files) => {
    const existingKeys = new Set(state.selectedFiles.map((f) => `${f.name}:${f.size}`));
    for (const f of Array.from(files || [])) {
      const key = `${f.name}:${f.size}`;
      if (!existingKeys.has(key)) {
        state.selectedFiles.push(f);
        existingKeys.add(key);
      }
    }
    renderUploadFileChips();
  };

  dropzone.addEventListener("click", () => fileInput.click());
  fileInput.addEventListener("change", () => {
    addFiles(fileInput.files);
    fileInput.value = "";
  });
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    addFiles(e.dataTransfer.files);
  });

  document.getElementById("upload-submit-btn").addEventListener("click", async () => {
    const status = document.getElementById("upload-status");
    if (!state.selectedFiles.length) {
      status.textContent = "Sélectionne d'abord au moins un fichier.";
      return;
    }
    const folder = document.getElementById("upload-folder").value;
    const summary = document.getElementById("upload-summary").value.trim();
    const lang = document.getElementById("upload-lang").value;
    const variant = document.getElementById("upload-variant").value.trim();
    const sensitivity = document.getElementById("upload-sensitivity").value;
    const tags = document.getElementById("upload-tags").value.trim();

    try {
      const uploadedIds = [];
      for (const file of state.selectedFiles) {
        const fd = new FormData();
        fd.append("file", file);
        fd.append("folder", folder);
        fd.append("summary", summary);
        fd.append("lang", lang);
        fd.append("variant", variant);
        fd.append("sensitivity", sensitivity);
        fd.append("tags", tags);
        const res = await api("/api/documents/upload", { method: "POST", body: fd });
        const data = await res.json();
        uploadedIds.push(data.id);
      }
      state.selectedFiles = [];
      document.getElementById("upload-summary").value = "";
      renderUploadFileChips();
      status.textContent = `Importé (${uploadedIds.length}) : ${uploadedIds.join(", ")}`;
      await loadOverview();
      if (uploadedIds.length === 1) await openDocumentEditor(uploadedIds[0]);
    } catch (err) {
      status.textContent = err.message;
    }
  });

  document.getElementById("create-doc-submit-btn").addEventListener("click", async () => {
    const status = document.getElementById("create-doc-status");
    const folder = document.getElementById("create-folder").value;
    const filename = document.getElementById("create-filename").value.trim();
    if (!filename) {
      status.textContent = "Indique un nom de fichier.";
      return;
    }
    const tags = document
      .getElementById("create-tags")
      .value.split(",")
      .map((t) => t.trim())
      .filter(Boolean);

    try {
      const res = await api("/api/documents/create", {
        method: "POST",
        body: JSON.stringify({
          folder,
          filename,
          title: document.getElementById("create-title").value.trim(),
          summary: document.getElementById("create-summary").value.trim(),
          content: document.getElementById("create-content").value,
          lang: document.getElementById("create-lang").value || null,
          sensitivity: document.getElementById("create-sensitivity").value,
          tags,
        }),
      });
      const data = await res.json();
      status.textContent = `Créé : ${data.id}`;
      document.getElementById("create-filename").value = "";
      document.getElementById("create-title").value = "";
      document.getElementById("create-summary").value = "";
      document.getElementById("create-content").value = "";
      await loadOverview();
      await openDocumentEditor(data.id);
    } catch (err) {
      status.textContent = err.message;
    }
  });

  document.getElementById("edit-save-btn").addEventListener("click", async () => {
    if (!state.selectedDocId) return;
    const status = document.getElementById("edit-doc-status");
    const isEditable = !document.getElementById("edit-raw-wrap").classList.contains("hidden");
    const isRoot = !state.selectedDocId.includes("/");
    const payload = {};
    if (isEditable) {
      payload.raw_text = document.getElementById("edit-raw-text").value;
    }
    if (!isRoot) {
      payload.title = document.getElementById("edit-title").value.trim();
      payload.summary = document.getElementById("edit-summary").value.trim();
      payload.lang = document.getElementById("edit-lang").value;
      payload.variant = document.getElementById("edit-variant").value.trim();
      payload.sensitivity = document.getElementById("edit-sensitivity").value;
      payload.tags = document
        .getElementById("edit-tags")
        .value.split(",")
        .map((t) => t.trim())
        .filter(Boolean);
    }
    try {
      await api(`/api/documents/${encodeURI(state.selectedDocId)}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      status.textContent = "Document enregistré.";
      await loadOverview();
    } catch (err) {
      status.textContent = err.message;
    }
  });

  document.getElementById("edit-delete-btn").addEventListener("click", async () => {
    if (!state.selectedDocId) return;
    const targetId = state.selectedDocId;
    await api(`/api/documents/${encodeURI(targetId)}`, { method: "DELETE" });
    state.selectedDocId = null;
    state.selectedDocIds.delete(targetId);
    state.extraDocIds.delete(targetId);
    document.getElementById("tab-doc-edit").classList.add("hidden");
    setDocMode("upload");
    await loadOverview();
  });
}

function wireEvents() {
  ["profile-select", "lang-select", "sensitivity-select", "redact-toggle"].forEach((id) => {
    document.getElementById(id).addEventListener("change", runCompile);
  });
  ["variant-input", "offer-text"].forEach((id) => {
    document.getElementById(id).addEventListener("input", runCompile);
  });

  const copyBtn = document.getElementById("copy-bundle-btn");
  copyBtn.addEventListener("click", () => copyText(state.lastCompiledText, copyBtn, "Copier le contexte"));

  document.getElementById("export-zip-btn").addEventListener("click", async () => {
    const res = await api("/api/export-zip", { method: "POST", body: JSON.stringify(compilePayload()) });
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `conper-${compilePayload().profile_id}-${state.targetId}.zip`;
    a.click();
    URL.revokeObjectURL(url);
  });

  document.getElementById("save-offer-btn").addEventListener("click", async () => {
    const content = document.getElementById("offer-text").value.trim();
    const title = document.getElementById("offer-title").value.trim() || "offre-stage";
    if (!content) return;
    const res = await api("/api/save-offer", { method: "POST", body: JSON.stringify({ title, content }) });
    const data = await res.json();
    document.getElementById("offer-status").textContent = `Enregistrée dans ${data.path}`;
    await loadOverview();
  });

  const copyDetectedBtn = document.getElementById("copy-detected-btn");
  document.getElementById("detect-ids-btn").addEventListener("click", async () => {
    const text = document.getElementById("llm-reply-input").value;
    const res = await api("/api/detect-ids", {
      method: "POST",
      body: JSON.stringify({ text, target_id: state.targetId }),
    });
    const data = await res.json();
    state.lastDetectedText = data.formatted_text;
    const chips = document.getElementById("detected-list");
    chips.innerHTML = "";
    data.detected_ids.forEach((id) => {
      const span = document.createElement("span");
      span.className = "chip";
      span.textContent = id;
      chips.appendChild(span);
    });
    const prev = document.getElementById("detected-preview");
    prev.textContent = data.formatted_text || "Aucun ID du catalogue détecté dans ce texte.";
    prev.classList.remove("hidden");
    copyDetectedBtn.disabled = !data.formatted_text;
  });

  copyDetectedBtn.addEventListener("click", () =>
    copyText(state.lastDetectedText, copyDetectedBtn, "Copier les documents demandés")
  );

  document.getElementById("refresh-proposals-btn").addEventListener("click", loadProposals);
  document.getElementById("approve-proposal-btn").addEventListener("click", async () => {
    if (!state.selectedProposalId) return;
    await api(`/api/proposals/${encodeURIComponent(state.selectedProposalId)}/approve`, { method: "POST" });
    await loadOverview();
    await inspectProposal(state.selectedProposalId);
  });
  document.getElementById("reject-proposal-btn").addEventListener("click", async () => {
    if (!state.selectedProposalId) return;
    await api(`/api/proposals/${encodeURIComponent(state.selectedProposalId)}/reject`, { method: "POST" });
    await loadOverview();
    await inspectProposal(state.selectedProposalId);
  });

  document.querySelectorAll(".prompt-copy-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const data = await (await api(`/api/prompts/${btn.dataset.kind}`)).json();
      const prev = document.getElementById("prompt-preview");
      prev.textContent = data.prompt;
      prev.classList.remove("hidden");
      await copyText(data.prompt, btn, btn.textContent);
    });
  });

  wireDocumentsEvents();
}

setupNav();
wireEvents();
loadOverview();
