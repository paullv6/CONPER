const state = {
  overview: null,
  targetId: "claude",
  extraDocIds: new Set(),
  lastCompiledText: "",
  lastDetectedText: "",
  selectedProposalId: null,
};

const TARGET_LABELS = {
  claude: "Claude",
  chatgpt: "ChatGPT",
  "chatgpt-custom-instructions": "Custom Inst.",
  gemini: "Gemini",
  mcp: "MCP",
};

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || res.statusText);
  }
  return res;
}

function setupNav() {
  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`view-${btn.dataset.view}`).classList.add("active");
      if (btn.dataset.view === "proposals") loadProposals();
      if (btn.dataset.view === "skills") loadSkills();
    });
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
  const grouped = state.overview.documents_by_folder;
  Object.entries(grouped).forEach(([folder, docs]) => {
    const group = document.createElement("div");
    group.className = "catalog-group";
    const title = document.createElement("div");
    title.className = "catalog-group-title";
    title.textContent = `${folder} (${docs.length})`;
    group.appendChild(title);

    docs.forEach((doc) => {
      const row = document.createElement("label");
      row.className = "catalog-item";
      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.checked = state.extraDocIds.has(doc.id);
      cb.addEventListener("change", () => {
        if (cb.checked) state.extraDocIds.add(doc.id);
        else state.extraDocIds.delete(doc.id);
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
  document.getElementById("pending-badge").textContent = state.overview.pending_proposals_count;
  document.getElementById("skills-badge").textContent = state.overview.skills_count;

  const sel = document.getElementById("profile-select");
  sel.innerHTML = "";
  state.overview.profiles.forEach((p) => {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = p.name;
    sel.appendChild(opt);
  });

  renderTargetTabs();
  renderCatalogTree();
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
}

setupNav();
wireEvents();
loadOverview();
