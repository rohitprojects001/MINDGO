// MINDGO frontend controller. All pages communicate with the Python API.
const API = window.MINDGO_API_BASE || "/api";
const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];
let currentFilter = "All";
let currentModalType = null;
let authClient = null;
let authSession = null;
let authMode = "signin";
let documentSearchTimeout = null;
const openDocumentResources = new Map();

window.addEventListener("pagehide", () => {
  for (const [url, timer] of openDocumentResources) {
    clearInterval(timer);
    clearTimeout(timer);
    URL.revokeObjectURL(url);
  }
  openDocumentResources.clear();
});

async function api(path, options = {}) {
  // One reusable fetch helper keeps API calls consistent.
  const headers = new Headers(options.headers || {});
  if (authSession?.access_token) headers.set("Authorization", `Bearer ${authSession.access_token}`);
  const response = await fetch(`${API}${path}`, {...options, headers});
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    if (response.status === 401 && authClient) {
      await authClient.auth.signOut();
      throw new Error("Your session expired. Please sign in again.");
    }
    throw new Error(body.detail || `Request failed (${response.status})`);
  }
  return response.json();
}
function toast(message, error = false) {
  const node = document.createElement("div");
  node.className = `toast ${error ? "error" : ""}`;
  node.textContent = message;
  $("#toast-region").appendChild(node);
  setTimeout(() => node.remove(), 3200);
}
function escapeHTML(value = "") {
  // Escape user-provided strings before placing them inside HTML.
  return String(value).replace(/[&<>"']/g, ch => ({
    "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
  }[ch]));
}
function formatFileSize(bytes) {
  if (bytes == null || !Number.isFinite(Number(bytes))) return "Original size unavailable";
  let size = Number(bytes);
  const units = ["B", "KB", "MB", "GB"];
  let unitIndex = 0;
  while (size >= 1024 && unitIndex < units.length - 1) {
    size /= 1024;
    unitIndex++;
  }
  return `${unitIndex === 0 ? size : size.toFixed(size < 10 ? 1 : 0)} ${units[unitIndex]}`;
}
function showAuth(message = "", isError = false) {
  authSession = null;
  $("#app-shell").hidden = true;
  $("#auth-screen").hidden = false;
  $("#logout-btn").hidden = true;
  const status = $("#auth-message");
  status.textContent = message;
  status.classList.toggle("error", isError);
}
function showWorkspace(session) {
  const wasHidden = $("#app-shell").hidden;
  authSession = session;
  $("#auth-screen").hidden = true;
  $("#app-shell").hidden = false;
  $("#logout-btn").hidden = false;
  const email = session.user.email || "Your account";
  $("#profile-name").textContent = email.split("@")[0];
  $("#profile-email").textContent = email;
  $("#logout-btn").textContent = email.charAt(0).toUpperCase();
  if (wasHidden) loadOverview();
}
function renderAuthMode() {
  const signUp = authMode === "signup";
  $("#auth-title").innerHTML = `${signUp ? "Create your account" : "Welcome back"}<span class="violet">.</span>`;
  $("#auth-submit").textContent = signUp ? "Create account" : "Sign in";
  $("#auth-mode-switch").textContent = signUp ? "Already have an account? Sign in" : "Create an account";
  $("#auth-description").textContent = signUp
    ? "Create a private workspace for your knowledge, projects, and ideas."
    : "Sign in to organize your knowledge, projects, and ideas.";
  $("#auth-password").autocomplete = signUp ? "new-password" : "current-password";
  $("#auth-message").textContent = "";
  $("#auth-message").classList.remove("error");
}
function applyDeploymentConfig(config) {
  if (!config.auth_enabled) return;
  const cloudStorage = config.storage_mode === "postgres";
  $("#workspace-mode").textContent = cloudStorage
    ? "Private cloud workspace"
    : "Private account · local database";
  $("#storage-title").textContent = cloudStorage ? "Cloud storage" : "Local storage";
  $("#storage-status").textContent = cloudStorage ? "Connected" : "Local only";
  $("#storage-note").textContent = cloudStorage
    ? "Saved to your private account."
    : "Sign-in is online; workspace data is stored on this server.";
  $("#system-location").textContent = cloudStorage ? "CLOUD" : "LOCAL";
  $("#system-note").textContent = cloudStorage
    ? "Workspace data is isolated by account in Postgres."
    : "Supabase handles sign-in; workspace data is stored in local SQLite.";
  $("#upload-storage-note").textContent = cloudStorage
    ? "Supported files up to 25 MB · Private account storage"
    : "Supported files up to 25 MB · Stored on this server";
  $("#settings-ai-description").textContent = config.ollama_enabled
    ? "The assistant uses document retrieval and the configured Ollama endpoint."
    : "The assistant answers from your indexed documents using retrieval.";
  $("#settings-ai-provider").textContent = config.ollama_enabled
    ? `Provider: Ollama · ${config.ollama_model || "configured model"}`
    : "Provider: Document retrieval";
  $("#settings-retrieval-engine").textContent = "Engine: TF-IDF with keyword fallback";
  $("#settings-privacy-description").textContent = cloudStorage
    ? "Workspace records are stored in Supabase Postgres and scoped to your account."
    : "Workspace records are stored in local SQLite and scoped to your Supabase account.";
  $("#settings-privacy-mode").textContent = cloudStorage
    ? "Mode: Private cloud account"
    : "Mode: Private account with local storage";
  if (!config.ollama_enabled) {
    $("#llm-status").textContent = "Not configured";
  }
}
async function loadSupabaseSdk() {
  if (window.supabase?.createClient) return;
  await new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = "https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2";
    script.onload = resolve;
    script.onerror = () => reject(new Error("Could not load the authentication client."));
    document.head.appendChild(script);
  });
}
async function initializeApp() {
  try {
    const response = await fetch(`${API}/config`);
    if (!response.ok) throw new Error(`Configuration request failed (${response.status}).`);
    const config = await response.json();
    if (!config.auth_enabled) {
      $("#auth-screen").hidden = true;
      $("#app-shell").hidden = false;
      $("#logout-btn").hidden = true;
      loadOverview();
      return;
    }

    applyDeploymentConfig(config);
    await loadSupabaseSdk();
    authClient = window.supabase.createClient(config.supabase_url, config.supabase_anon_key);
    const {data, error} = await authClient.auth.getSession();
    if (error) throw error;
    authClient.auth.onAuthStateChange((_event, session) => {
      if (session) showWorkspace(session);
      else showAuth();
    });
    if (data.session) showWorkspace(data.session);
    else showAuth();
  } catch (error) {
    showAuth(error.message || "Could not initialize the application.", true);
  }
}
$("#auth-mode-switch").addEventListener("click", () => {
  authMode = authMode === "signin" ? "signup" : "signin";
  renderAuthMode();
});
$("#auth-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (!authClient) return;
  const data = new FormData(event.currentTarget);
  const email = String(data.get("email") || "").trim();
  const password = String(data.get("password") || "");
  const submit = $("#auth-submit");
  submit.disabled = true;
  $("#auth-message").textContent = authMode === "signup" ? "Creating your account..." : "Signing in...";
  try {
    if (authMode === "signup") {
      const {data: result, error} = await authClient.auth.signUp({
        email,
        password,
        options: {emailRedirectTo: location.origin}
      });
      if (error) throw error;
      if (result.session) showWorkspace(result.session);
      else {
        authMode = "signin";
        renderAuthMode();
        $("#auth-message").textContent = "Account created. Check your email to confirm it, then sign in.";
      }
    } else {
      const {data: result, error} = await authClient.auth.signInWithPassword({email, password});
      if (error) throw error;
      showWorkspace(result.session);
    }
  } catch (error) {
    showAuth(error.message || "Authentication failed.", true);
  } finally {
    submit.disabled = false;
  }
});
$("#logout-btn").addEventListener("click", async () => {
  try {
    const {error} = await authClient?.auth.signOut() || {};
    if (error) throw error;
  } catch (error) {
    toast(error.message || "Sign out failed.", true);
  }
});
function navigate(page) {
  // Hide all pages, reveal the requested page and update active navigation.
  $$(".page").forEach(p => p.classList.toggle("active", p.id === `page-${page}`));
  $$(".nav-item").forEach(b => b.classList.toggle("active", b.dataset.page === page));
  const active = $(`.nav-item[data-page="${page}"]`);
  $("#crumb-current").textContent = active ? active.textContent.trim().replace(/[⌘◫✳▤▣☷▥⚙]/g, "").trim() : page;
  if (page === "dashboard") loadOverview();
  if (page === "knowledge") loadDocuments();
  if (page === "projects") loadProjects();
  if (page === "tasks") loadTasks();
  if (page === "workflows") loadWorkflows();
  if (page === "analytics") loadAnalytics();
}
$$(".nav-item").forEach(button => button.addEventListener("click", () => navigate(button.dataset.page)));
$$("[data-go]").forEach(button => button.addEventListener("click", () => navigate(button.dataset.go)));

async function loadOverview() {
  try {
    const data = await api("/overview");
    $("#stat-docs").textContent = data.documents;
    $("#stat-projects").textContent = data.projects;
    $("#stat-tasks").textContent = data.tasks - data.completed;
    $("#stat-rate").textContent = `${data.completion_rate}%`;
    renderOverviewCharts(data);
    $("#dashboard-tasks").innerHTML = data.recent_tasks.length ? data.recent_tasks.map(task => `
      <div class="mini-task ${task.status === "Completed" ? "done" : ""}">
        <button class="mini-check" data-complete="${task.id}" title="Mark completed">${task.status === "Completed" ? "✓" : ""}</button>
        <span>${escapeHTML(task.title)}</span><span class="priority ${escapeHTML(task.priority)}">${escapeHTML(task.priority)}</span>
      </div>`).join("") : '<div class="empty-state">No tasks yet.</div>';
    $$("[data-complete]").forEach(btn => btn.addEventListener("click", async () => {
      await api(`/tasks/${btn.dataset.complete}/complete`, {method:"PATCH"});
      toast("Task completed"); loadOverview();
    }));
    $("#api-status").textContent = "Connected to Python FastAPI";
  } catch (err) {
    $("#api-status").textContent = "API unavailable — start the backend";
    toast(err.message, true);
  }
}
function renderOverviewCharts(data) {
  const values = [
    {key:"documents", value:data.documents},
    {key:"projects", value:data.projects},
    {key:"open", value:data.tasks - data.completed},
    {key:"completed", value:data.completed}
  ];
  const maximum = Math.max(...values.map(item => item.value), 1);
  const chartHeight = 126;
  const chartBottom = 184;

  values.forEach(({key, value}) => {
    const height = value / maximum * chartHeight;
    const bar = $(`#activity-bar-${key}`);
    bar.setAttribute("y", chartBottom - height);
    bar.setAttribute("height", height);
    $(`#activity-value-${key}`).textContent = value;
    $(`#activity-value-${key}`).setAttribute("y", Math.max(45, chartBottom - height - 10));
  });
  [0, 1, 2, 3].forEach(index => {
    const fraction = index / 3;
    const y = chartBottom - fraction * chartHeight;
    const value = Math.round(maximum * fraction);
    $(`[data-chart-grid="${index}"]`).setAttribute("y1", y);
    $(`[data-chart-grid="${index}"]`).setAttribute("y2", y);
    $(`[data-chart-tick="${index}"]`).textContent = value;
    $(`[data-chart-tick="${index}"]`).setAttribute("y", y + 4);
  });

  const completionRate = Math.max(0, Math.min(100, data.completion_rate));
  $("#dashboard-donut").style.strokeDashoffset = 100 - completionRate;
  $("#dashboard-donut-value").textContent = `${completionRate}%`;
  $("#dashboard-done").textContent = data.completed;
  $("#dashboard-open").textContent = data.tasks - data.completed;
}
async function loadDocuments() {
  const query = $("#document-search").value.trim();
  const docs = await api(`/documents${query ? `?q=${encodeURIComponent(query)}` : ""}`);
  $("#document-count").textContent = query
    ? `${docs.length} matching document${docs.length === 1 ? "" : "s"}`
    : `${docs.length} documents indexed`;
  $("#document-grid").innerHTML = docs.length ? docs.map(doc => `
    <article class="doc-card"><div class="doc-icon">▤</div>
    <button class="doc-title" data-open-doc="${doc.id}">${escapeHTML(doc.filename)}</button>
    <small>${formatFileSize(doc.file_size)} · ${Number(doc.chars).toLocaleString()} characters · ${new Date(doc.created_at).toLocaleDateString()}</small>
    <div class="doc-actions"><small>Knowledge asset #${doc.id}</small>
    <div><button class="doc-open" data-open-doc="${doc.id}">Open</button><button class="doc-download" data-download-doc="${doc.id}" data-download-name="${escapeHTML(doc.filename)}">Download</button><button data-delete-doc="${doc.id}">Remove</button></div></div></article>`).join("") :
    `<div class="empty-state">${query ? `No uploaded documents match “${escapeHTML(query)}”.` : "No documents yet. Upload your first file to get started."}</div>`;
  $$("[data-open-doc]").forEach(button => button.addEventListener("click", () => openDocument(button.dataset.openDoc)));
  $$("[data-download-doc]").forEach(button => button.addEventListener("click", () => downloadDocument(
    button.dataset.downloadDoc,
    button.dataset.downloadName,
  )));
  $$("[data-delete-doc]").forEach(btn => btn.addEventListener("click", async () => {
    if (!confirm("Remove this document from your Knowledge Vault?")) return;
    await api(`/documents/${btn.dataset.deleteDoc}`, {method:"DELETE"});
    toast("Document removed"); loadDocuments(); loadOverview();
  }));
}
async function downloadDocument(docId, filename) {
  try {
    const headers = new Headers();
    if (authSession?.access_token) headers.set("Authorization", `Bearer ${authSession.access_token}`);
    const response = await fetch(`${API}/documents/${docId}/file?download=true`, {headers});
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Could not download document (${response.status}).`);
    }
    const objectUrl = URL.createObjectURL(await response.blob());
    const downloadName = response.headers.get("X-Original-File") === "false"
      ? `${filename}.txt`
      : filename;
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = downloadName;
    link.hidden = true;
    document.body.appendChild(link);
    link.click();
    link.remove();
    const timer = setTimeout(() => {
      openDocumentResources.delete(objectUrl);
      URL.revokeObjectURL(objectUrl);
    }, 60000);
    openDocumentResources.set(objectUrl, timer);
    toast(response.headers.get("X-Original-File") === "false"
      ? "Downloaded saved text. Re-upload the source file to download the original."
      : "Download started.");
  } catch (error) {
    toast(error.message || "Could not download this document.", true);
  }
}
async function openDocument(docId) {
  const tab = window.open("about:blank", "_blank");
  if (!tab) {
    toast("Allow pop-ups to open this document.", true);
    return;
  }
  let objectUrl;
  try {
    const headers = new Headers();
    if (authSession?.access_token) headers.set("Authorization", `Bearer ${authSession.access_token}`);
    const response = await fetch(`${API}/documents/${docId}/file`, {headers});
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      throw new Error(body.detail || `Could not open document (${response.status}).`);
    }
    let blob = await response.blob();
    if (response.headers.get("X-Original-File") === "false") {
      const savedText = escapeHTML(await blob.text());
      blob = new Blob([`<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Saved document text</title><style>body{margin:0;background:#101522;color:#e8edf7;font:16px/1.6 system-ui,sans-serif}.notice{padding:16px 24px;background:#42351b;color:#ffe7a3}pre{white-space:pre-wrap;overflow-wrap:anywhere;max-width:900px;margin:32px auto;padding:0 24px;font:inherit}</style><div class="notice">This older upload has no stored original file. The saved extracted text is shown below; re-upload the source file to open the original.</div><pre>${savedText || "No extracted text was saved for this document."}</pre></html>`], {type:"text/html"});
      toast("Showing saved text only. Re-upload this file to open the original.");
    }
    objectUrl = URL.createObjectURL(blob);
    tab.location.href = objectUrl;
    const timer = setInterval(() => {
      if (tab.closed) {
        clearInterval(timer);
        openDocumentResources.delete(objectUrl);
        URL.revokeObjectURL(objectUrl);
      }
    }, 1000);
    openDocumentResources.set(objectUrl, timer);
  } catch (error) {
    tab.close();
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    toast(error.message || "Could not open this document.", true);
  }
}
$("#document-search").addEventListener("input", () => {
  clearTimeout(documentSearchTimeout);
  documentSearchTimeout = setTimeout(loadDocuments, 180);
});
async function uploadFile(file) {
  if (!file) return;
  const form = new FormData();
  form.append("file", file);
  try {
    toast(`Uploading ${file.name}...`);
    const result = await api("/documents", {method:"POST", body:form});
    toast(result.message);
    loadDocuments(); loadOverview();
  } catch (err) { toast(err.message, true); }
}
$("#file-input").addEventListener("change", e => {
  [...e.target.files].forEach(uploadFile); e.target.value = "";
});
$("#browse-files").addEventListener("click", () => $("#file-input").click());
$("#drop-zone").addEventListener("dragover", e => {e.preventDefault(); $("#drop-zone").classList.add("dragover");});
$("#drop-zone").addEventListener("dragleave", () => $("#drop-zone").classList.remove("dragover"));
$("#drop-zone").addEventListener("drop", e => {
  e.preventDefault(); $("#drop-zone").classList.remove("dragover");
  [...e.dataTransfer.files].forEach(uploadFile);
});

function addMessage(role, text) {
  const row = document.createElement("div");
  row.className = `message ${role === "user" ? "user-message" : "assistant-message"}`;
  const avatar = role === "user" ? "R" : "✳";
  const name = role === "user" ? "You" : "MindGo";
  const body = document.createElement("div");
  body.className = "message-body";
  const heading = document.createElement("b"); heading.textContent = name;
  const paragraph = document.createElement("p"); paragraph.textContent = text;
  const time = document.createElement("small"); time.textContent = new Date().toLocaleTimeString([], {hour:"2-digit", minute:"2-digit"});
  body.append(heading, paragraph, time);
  const icon = document.createElement("div"); icon.className = "message-avatar"; icon.textContent = avatar;
  row.append(icon, body);
  $("#chat-messages").appendChild(row);
  $("#chat-messages").scrollTop = $("#chat-messages").scrollHeight;
}
$("#chat-form").addEventListener("submit", async e => {
  e.preventDefault();
  const input = $("#chat-input"), message = input.value.trim();
  if (!message) return;
  input.value = ""; addMessage("user", message);
  const wait = document.createElement("div"); wait.className = "message assistant-message";
  wait.innerHTML = '<div class="message-avatar">✳</div><div class="message-body"><b>MindGo</b><p>Searching your knowledge...</p></div>';
  $("#chat-messages").appendChild(wait);
  try {
    const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    const result = await api("/assistant", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({message, timezone})});
    wait.remove(); addMessage("assistant", result.answer);
    $("#source-list").innerHTML = result.sources.length ? result.sources.map(s => `
      <div class="source-item"><b>${escapeHTML(s.filename)}</b><small>Retrieval relevance · ${s.score}</small></div>`).join("") :
      '<div class="source-empty">No uploaded documents matched this question.</div>';
    $("#llm-status").textContent = result.mode;
  } catch (err) { wait.remove(); addMessage("assistant", `I couldn't complete that request: ${err.message}`); }
});
$("#chat-input").addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#chat-form").requestSubmit(); }
});

async function loadProjects() {
  const projects = await api("/projects");
  $("#project-total").textContent = projects.length;
  $("#project-grid").innerHTML = projects.length ? projects.map(p => `
    <article class="project-card"><div class="project-symbol">▣</div><h3>${escapeHTML(p.name)}</h3>
    <p>${escapeHTML(p.description || "No description added yet.")}</p><small>● ${escapeHTML(p.status)}</small></article>`).join("") :
    '<div class="empty-state">No projects yet. Create your first project.</div>';
}
async function loadTasks() {
  const tasks = await api("/tasks");
  const filtered = currentFilter === "All" ? tasks : tasks.filter(t => t.status === currentFilter);
  $("#task-table-body").innerHTML = filtered.length ? filtered.map(t => `
    <div class="task-row"><div class="task-title"><span>${t.status === "Completed" ? "☑" : "◯"}</span><b>${escapeHTML(t.title)}</b></div>
    <span class="task-project">${escapeHTML(t.project)}</span><span class="priority ${escapeHTML(t.priority)}">${escapeHTML(t.priority)}</span>
    <span class="status-pill ${t.status === "Completed" ? "Completed" : ""}">${escapeHTML(t.status)}</span>
    <div class="row-actions">${t.status !== "Completed" ? `<button data-task-done="${t.id}">Complete</button>` : ""}<button data-task-delete="${t.id}">Delete</button></div></div>`).join("") :
    '<div class="empty-state">No tasks in this view.</div>';
  $$("[data-task-done]").forEach(b => b.addEventListener("click", async () => {
    await api(`/tasks/${b.dataset.taskDone}/complete`, {method:"PATCH"}); toast("Task completed"); loadTasks(); loadOverview();
  }));
  $$("[data-task-delete]").forEach(b => b.addEventListener("click", async () => {
    await api(`/tasks/${b.dataset.taskDelete}`, {method:"DELETE"}); toast("Task deleted"); loadTasks(); loadOverview();
  }));
}
$$(".filter-tab").forEach(b => b.addEventListener("click", () => {
  currentFilter = b.dataset.filter;
  $$(".filter-tab").forEach(x => x.classList.toggle("active", x === b));
  loadTasks();
}));
async function loadWorkflows() {
  const items = await api("/workflows");
  $("#workflow-list").innerHTML = items.length ? items.map(w => `
    <div class="workflow-item"><div class="wf-icon">⌘</div><div><b>${escapeHTML(w.name)}</b><small>When: ${escapeHTML(w.trigger_name)} → Then: ${escapeHTML(w.action_name)}</small></div><span class="wf-state">● SAVED</span></div>`).join("") :
    '<div class="empty-state">No workflow recipes yet. Create one to define an automation.</div>';
}
async function loadAnalytics() {
  const data = await api("/overview");
  $("#an-docs").textContent = data.documents; $("#an-projects").textContent = data.projects;
  $("#an-done").textContent = data.completed; $("#an-rate").textContent = `${data.completion_rate}%`;
  $("#progress-label").textContent = `${data.completion_rate}%`;
  $("#progress-bar").style.width = `${data.completion_rate}%`;
}
$("#refresh-analytics").addEventListener("click", loadAnalytics);

function openModal(type) {
  currentModalType = type;
  const config = {
    task: {eyebrow:"TASK MANAGEMENT", title:"Create a task", submit:"Add task", fields:[
      ["title","Task name","text","e.g. Review project architecture"],
      ["project","Project","text","e.g. MINDGO Launch"],
      ["priority","Priority","select",["Low","Medium","High"]],
      ["due_date","Due date","date",""]
    ]},
    project: {eyebrow:"PROJECT SPACE", title:"Create a project", submit:"Create project", fields:[
      ["name","Project name","text","e.g. Research workspace"],
      ["description","Description","textarea","What is this project about?"]
    ]},
    workflow: {eyebrow:"WORKFLOW AUTOMATION", title:"Create workflow recipe", submit:"Save workflow", fields:[
      ["name","Workflow name","text","e.g. Weekly knowledge review"],
      ["trigger_name","When this happens","text","e.g. Every Monday"],
      ["action_name","Then do this","text","e.g. Create a weekly summary"]
    ]}
  }[type];
  $("#modal-eyebrow").textContent = config.eyebrow;
  $("#modal-title").textContent = config.title;
  $("#modal-submit").textContent = config.submit;
  $("#modal-fields").innerHTML = config.fields.map(([name,label,kind,placeholder]) => {
    let control = kind === "select"
      ? `<select name="${name}">${placeholder.map(x=>`<option>${x}</option>`).join("")}</select>`
      : kind === "textarea"
        ? `<textarea name="${name}" placeholder="${placeholder}"></textarea>`
        : `<input name="${name}" type="${kind}" placeholder="${placeholder}" ${name==="title"||name==="name"?"required":""}>`;
    return `<div class="modal-field"><label>${label}</label>${control}</div>`;
  }).join("");
  $("#modal-backdrop").classList.add("open");
}
function closeModal() { $("#modal-backdrop").classList.remove("open"); currentModalType = null; }
$("#modal-close").addEventListener("click", closeModal);
$("#modal-cancel").addEventListener("click", closeModal);
$("#modal-backdrop").addEventListener("click", e => {if(e.target.id==="modal-backdrop") closeModal();});
$("#new-task-btn").addEventListener("click", () => openModal("task"));
$("#new-project-btn").addEventListener("click", () => openModal("project"));
$("#new-workflow-btn").addEventListener("click", () => openModal("workflow"));
$("#modal-form").addEventListener("submit", async e => {
  e.preventDefault();
  const data = Object.fromEntries(new FormData(e.target).entries());
  try {
    if (currentModalType === "task") await api("/tasks", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
    if (currentModalType === "project") await api("/projects", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
    if (currentModalType === "workflow") await api("/workflows", {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
    closeModal(); e.target.reset(); toast("Saved successfully");
    loadOverview(); loadTasks(); loadProjects(); loadWorkflows();
  } catch(err) { toast(err.message, true); }
});

// Keyboard shortcuts: Cmd/Ctrl+K opens the assistant; Escape closes dialogs.
document.addEventListener("keydown", e => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {e.preventDefault(); navigate("assistant"); $("#chat-input").focus();}
  if (e.key === "Escape") closeModal();
});
$("#global-search").addEventListener("click", () => {navigate("assistant"); $("#chat-input").focus();});
$("#quick-note-btn").addEventListener("click", () => toast("Quick Notes module is planned for the next build stage."));
$("#shortcuts-btn").addEventListener("click", () => toast("Shortcut: Ctrl/⌘ + K opens Omni Assistant."));
// Load public configuration before choosing local or authenticated mode.
initializeApp();
