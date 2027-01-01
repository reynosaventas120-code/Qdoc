// ==================== THEME & NAVIGATION ====================
const htmlEl = document.documentElement;
const btnTheme = document.getElementById("btn-theme");
const themeIcon = document.getElementById("theme-icon");
const themeLabel = document.getElementById("theme-label");

function applyTheme(theme) {
  htmlEl.setAttribute("data-theme", theme);
  localStorage.setItem("qdoc_theme", theme);
  if (theme === "dark") {
    themeIcon.textContent = "☀️";
    themeLabel.textContent = "Claro";
  } else {
    themeIcon.textContent = "🌙";
    themeLabel.textContent = "Oscuro";
  }
}

applyTheme(localStorage.getItem("qdoc_theme") || "light");
btnTheme.addEventListener("click", () => {
  const next = htmlEl.getAttribute("data-theme") === "dark" ? "light" : "dark";
  applyTheme(next);
});

const views = {
  home: document.getElementById("view-home"),
  editor: document.getElementById("view-editor"),
  merge: document.getElementById("view-merge"),
  organize: document.getElementById("view-organize"),
  compress: document.getElementById("view-compress"),
  images: document.getElementById("view-images"),
  word: document.getElementById("view-word"),
  security: document.getElementById("view-security"),
  voice: document.getElementById("view-voice"),
  summarize: document.getElementById("view-summarize"),
  translate: document.getElementById("view-translate"),
};

let openSignAfterUpload = false;

const navMoreBtn = document.getElementById("btn-nav-more");
const navMoreMenu = document.getElementById("nav-more-menu");

function closeNavMore() {
  if (navMoreMenu) navMoreMenu.classList.add("hidden");
}

if (navMoreBtn) {
  navMoreBtn.addEventListener("click", (e) => {
    e.stopPropagation();
    navMoreMenu.classList.toggle("hidden");
  });
  window.addEventListener("click", closeNavMore);
}

function switchView(viewName) {
  closeNavMore();
  if (viewName === "sign") {
    switchView("editor");
    if (state.docId) {
      openSignModal();
    } else {
      openSignAfterUpload = true;
      showToast("Sube tu PDF y se abrirá el panel para dibujar tu firma.");
    }
    return;
  }
  Object.entries(views).forEach(([k, el]) => {
    el.classList.toggle("hidden", k !== viewName);
  });
  const moreViews = new Set(["summarize", "translate", "organize", "images", "security"]);
  document.querySelectorAll(".nav-pill[data-view]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.view === viewName);
  });
  if (navMoreBtn) navMoreBtn.classList.toggle("active", moreViews.has(viewName));
}

document.getElementById("nav-home-brand").addEventListener("click", () => switchView("home"));
document.querySelectorAll(".nav-pill[data-view], .dropdown-item[data-view]").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.view));
});
document.querySelectorAll("[data-goto]").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.goto));
});

// ==================== GLOBAL HELPERS ====================
const statusBar = document.getElementById("status-bar");
const statusText = document.getElementById("status-text");
const toastEl = document.getElementById("toast");

let toastTimer = null;
function showToast(msg) {
  toastEl.textContent = msg;
  toastEl.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toastEl.classList.add("hidden"), 3400);
}

function setBusy(busy, message = "Procesando...") {
  statusText.textContent = message;
  statusBar.classList.toggle("hidden", !busy);
  const disable = busy || !state.docId;
  btnOcrPage.disabled = disable;
  btnOcrAll.disabled = disable;
  btnAddText.disabled = disable;
  lblAddImg.classList.toggle("disabled-label", disable);
  btnCoverArea.disabled = disable;
  btnSignPdf.disabled = disable;
  btnExportPdf.disabled = disable;
  btnExportTxt.disabled = disable;
  btnZoomIn.disabled = disable;
  btnZoomOut.disabled = disable;
  updateHistoryButtons();
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// ==================== EDITOR + OCR + SIGNATURE STATE ====================
const state = {
  docId: null,
  filename: "",
  pages: [],
  currentPage: 1,
  zoom: 1.25,
  blocksByPage: {},
  signaturesByPage: {},
  ocrDonePages: new Set(),
  selectedBlockId: null,
  addingText: false,
  coveringArea: false,
  showBoxes: true,
  fonts: [],
  undoStack: [],
  redoStack: [],
};

function getCssFont(family) {
  const legacy = {
    sans: "Arial, Helvetica, sans-serif",
    serif: "'Times New Roman', Times, serif",
    mono: "'Courier New', Courier, monospace",
  };
  if (legacy[family]) return legacy[family];
  const fam = (family || "Arial").replace(/"/g, "");
  return `"${fam}", Arial, sans-serif`;
}

const pdfInput = document.getElementById("pdf-input");
const dropzone = document.getElementById("dropzone");
const emptyState = document.getElementById("empty-state");
const workspace = document.getElementById("workspace");
const docNameEl = document.getElementById("doc-name");
const thumbsList = document.getElementById("thumbs-list");
const pageCounter = document.getElementById("page-counter");
const canvasViewport = document.getElementById("canvas-viewport");
const pageStage = document.getElementById("page-stage");
const pageImage = document.getElementById("page-image");
const overlayLayer = document.getElementById("overlay-layer");

const btnOcrPage = document.getElementById("btn-ocr-page");
const btnOcrAll = document.getElementById("btn-ocr-all");
const btnAddText = document.getElementById("btn-add-text");
const lblAddImg = document.getElementById("lbl-add-img");
const editorImgInput = document.getElementById("editor-img-input");
const btnCoverArea = document.getElementById("btn-cover-area");
const btnSignPdf = document.getElementById("btn-sign-pdf");
const btnUndo = document.getElementById("btn-undo");
const btnRedo = document.getElementById("btn-redo");
const btnZoomIn = document.getElementById("btn-zoom-in");
const btnZoomOut = document.getElementById("btn-zoom-out");
const zoomLabel = document.getElementById("zoom-label");
const toggleBoxes = document.getElementById("toggle-boxes");
const btnExportTxt = document.getElementById("btn-export-txt");
const btnExportPdf = document.getElementById("btn-export-pdf");
const optSearchable = document.getElementById("opt-searchable");

const inspectorTitle = document.getElementById("inspector-title");
const blockBadge = document.getElementById("block-badge");
const inspectorEmpty = document.getElementById("inspector-empty");
const inspectorEditor = document.getElementById("inspector-editor");
const blocksCount = document.getElementById("blocks-count");
const blockSearch = document.getElementById("block-search");
const blocksList = document.getElementById("blocks-list");

const edText = document.getElementById("ed-text");
const edFontSearch = document.getElementById("ed-font-search");
const edFont = document.getElementById("ed-font");
const fontCountEl = document.getElementById("font-count");
const edSize = document.getElementById("ed-size");
const edBold = document.getElementById("ed-bold");
const edItalic = document.getElementById("ed-italic");
const edColor = document.getElementById("ed-color");
const edBg = document.getElementById("ed-bg");
const edTransparent = document.getElementById("ed-transparent");
const edMeta = document.getElementById("ed-meta");
const btnRestoreBlock = document.getElementById("btn-restore-block");
const btnDeleteBlock = document.getElementById("btn-delete-block");
const btnDeselect = document.getElementById("btn-deselect");

async function loadSystemFonts() {
  try {
    const res = await fetch("/api/fonts");
    if (!res.ok) return;
    const data = await res.json();
    state.fonts = data.fonts || [];
    fontCountEl.textContent = String(state.fonts.length);
    populateFontSelect("");
  } catch (_) {}
}

function populateFontSelect(filterText, ensureSelected = null) {
  const q = (filterText || "").trim().toLowerCase();
  const list = q ? state.fonts.filter((f) => f.family.toLowerCase().includes(q)) : state.fonts;
  edFont.innerHTML = "";
  const seen = new Set();
  list.forEach((f) => {
    const opt = document.createElement("option");
    opt.value = f.family;
    opt.textContent = f.family;
    opt.style.fontFamily = getCssFont(f.family);
    edFont.appendChild(opt);
    seen.add(f.family);
  });
  if (ensureSelected && !seen.has(ensureSelected)) {
    const opt = document.createElement("option");
    opt.value = ensureSelected;
    opt.textContent = ensureSelected;
    edFont.prepend(opt);
  }
  if (ensureSelected) edFont.value = ensureSelected;
}

edFontSearch.addEventListener("input", () => {
  const b = getSelectedBlock();
  populateFontSelect(edFontSearch.value, b ? b.font_family : null);
});
loadSystemFonts();

function getPageBlocks(pageNum = state.currentPage) {
  const key = String(pageNum);
  if (!state.blocksByPage[key]) state.blocksByPage[key] = [];
  return state.blocksByPage[key];
}

function getPageSignatures(pageNum = state.currentPage) {
  const key = String(pageNum);
  if (!state.signaturesByPage[key]) state.signaturesByPage[key] = [];
  return state.signaturesByPage[key];
}

function getSelectedBlock() {
  if (!state.selectedBlockId) return null;
  return getPageBlocks().find((b) => b.id === state.selectedBlockId) || null;
}

pdfInput.addEventListener("change", (e) => {
  if (e.target.files?.[0]) {
    uploadPdf(e.target.files[0]);
    e.target.value = "";
  }
});

dropzone.addEventListener("dragover", (e) => { e.preventDefault(); dropzone.classList.add("dragover"); });
dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  dropzone.classList.remove("dragover");
  if (e.dataTransfer.files?.[0]) uploadPdf(e.dataTransfer.files[0]);
});

async function uploadPdf(file) {
  setBusy(true, `Subiendo "${file.name}"...`);
  try {
    const fd = new FormData();
    fd.append("file", file);
    const res = await fetch("/api/upload", { method: "POST", body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "No se pudo subir el PDF");
    }
    const data = await res.json();
    state.docId = data.doc_id;
    state.filename = data.filename;
    state.pages = data.pages;
    state.currentPage = 1;
    state.blocksByPage = {};
    state.signaturesByPage = {};
    state.ocrDonePages = new Set();
    state.selectedBlockId = null;
    state.undoStack = [];
    state.redoStack = [];
    updateHistoryButtons();

    docNameEl.textContent = data.filename;
    pageCounter.textContent = String(data.page_count);
    emptyState.classList.add("hidden");
    workspace.classList.remove("hidden");

    renderThumbnails();
    await loadPage(1);

    if (openSignAfterUpload) {
      openSignAfterUpload = false;
      openSignModal();
    } else if (state.pages[0] && !state.pages[0].has_native_text) {
      showToast("PDF escaneado detectado. Pulsa 'OCR Página' o 'OCR Todo' para editar el texto.");
    } else {
      showToast(`Documento cargado (${data.page_count} pág.).`);
    }
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
}

function renderThumbnails() {
  thumbsList.innerHTML = "";
  state.pages.forEach((p) => {
    const item = document.createElement("div");
    item.className = "thumb-item" + (p.page === state.currentPage ? " active" : "");
    item.dataset.page = p.page;
    item.innerHTML = `
      <img src="/api/doc/${state.docId}/page/${p.page}/image?dpi=45" alt="Página ${p.page}" loading="lazy" />
      <div class="thumb-meta"><span>Pág. ${p.page}</span></div>
    `;
    item.addEventListener("click", () => loadPage(p.page));
    thumbsList.appendChild(item);
  });
  updateThumbnailBadges();
}

function updateThumbnailBadges() {
  thumbsList.querySelectorAll(".thumb-item").forEach((el) => {
    const p = Number(el.dataset.page);
    el.classList.toggle("active", p === state.currentPage);
    const editedCount =
      getPageBlocks(p).filter((b) => b.edited || b.is_new || b.deleted).length +
      getPageSignatures(p).length;
    const meta = el.querySelector(".thumb-meta");
    const badgeHtml = editedCount
      ? `<span class="thumb-dot">${editedCount} edit.</span>`
      : state.ocrDonePages.has(p)
      ? `<span class="thumb-dot">OCR</span>`
      : "";
    meta.innerHTML = `<span>Pág. ${p}</span>${badgeHtml}`;
  });
}

async function loadPage(pageNum) {
  state.currentPage = pageNum;
  state.selectedBlockId = null;
  setAddingText(false);
  setCoveringArea(false);

  const pageInfo = state.pages[pageNum - 1];
  if (!pageInfo) return;

  updateStageSize();
  pageImage.src = `/api/doc/${state.docId}/page/${pageNum}/image?dpi=150`;

  const key = String(pageNum);
  if (!state.blocksByPage[key] && pageInfo.has_native_text) {
    try {
      const res = await fetch(`/api/doc/${state.docId}/page/${pageNum}/native-text`);
      if (res.ok) {
        const data = await res.json();
        state.blocksByPage[key] = data.blocks || [];
      }
    } catch (_) {}
  }

  renderOverlay();
  renderInspector();
  updateThumbnailBadges();
}

function updateStageSize() {
  const pageInfo = state.pages[state.currentPage - 1];
  if (!pageInfo) return;
  pageStage.style.width = `${Math.round(pageInfo.width * state.zoom)}px`;
  pageStage.style.height = `${Math.round(pageInfo.height * state.zoom)}px`;
  zoomLabel.textContent = `${Math.round((state.zoom / 1.25) * 100)}%`;
}

// OCR
btnOcrPage.addEventListener("click", () => state.docId && runOcrForPage(state.currentPage));
btnOcrAll.addEventListener("click", async () => {
  if (!state.docId) return;
  for (let i = 1; i <= state.pages.length; i++) {
    setBusy(true, `Ejecutando OCR en página ${i} de ${state.pages.length}...`);
    try {
      const res = await fetch(`/api/doc/${state.docId}/page/${i}/ocr?dpi=200`, { method: "POST" });
      if (!res.ok) throw new Error("Error en OCR");
      const data = await res.json();
      mergeOcrBlocks(i, data.blocks || []);
      state.ocrDonePages.add(i);
    } catch (err) {
      showToast(`Error en página ${i}: ${err.message}`);
      break;
    }
  }
  setBusy(false);
  renderOverlay();
  renderInspector();
  updateThumbnailBadges();
  showToast("OCR completado en todo el documento.");
});

async function runOcrForPage(pageNum) {
  setBusy(true, `Ejecutando OCR local en página ${pageNum}...`);
  try {
    const res = await fetch(`/api/doc/${state.docId}/page/${pageNum}/ocr?dpi=200`, { method: "POST" });
    if (!res.ok) throw new Error("Falló el OCR");
    const data = await res.json();
    mergeOcrBlocks(pageNum, data.blocks || []);
    state.ocrDonePages.add(pageNum);
    renderOverlay();
    renderInspector();
    updateThumbnailBadges();
    showToast(`OCR listo: ${data.blocks.length} bloques detectados.`);
  } catch (err) {
    showToast(`Error OCR: ${err.message}`);
  } finally {
    setBusy(false);
  }
}

function mergeOcrBlocks(pageNum, newBlocks) {
  const existing = getPageBlocks(pageNum);
  const custom = existing.filter((b) => b.is_new);
  const nativeBlocks = existing.filter((b) => b.source === "native");
  if (!nativeBlocks.length) {
    state.blocksByPage[String(pageNum)] = [...newBlocks, ...custom];
    return;
  }
  const overlapsNative = (ocrB) => {
    const area = Math.max(1, (ocrB.x1 - ocrB.x0) * (ocrB.y1 - ocrB.y0));
    return nativeBlocks.some((nat) => {
      const ix0 = Math.max(ocrB.x0, nat.x0);
      const iy0 = Math.max(ocrB.y0, nat.y0);
      const ix1 = Math.min(ocrB.x1, nat.x1);
      const iy1 = Math.min(ocrB.y1, nat.y1);
      if (ix1 <= ix0 || iy1 <= iy0) return false;
      return ((ix1 - ix0) * (iy1 - iy0)) / area > 0.35;
    });
  };
  const extraOcr = newBlocks.filter((b) => !overlapsNative(b));
  state.blocksByPage[String(pageNum)] = [...nativeBlocks, ...extraOcr, ...custom];
}

// Overlay Rendering (Blocks + Signatures)
function renderOverlay() {
  overlayLayer.innerHTML = "";
  overlayLayer.classList.toggle("show-boxes", state.showBoxes);
  const z = state.zoom;

  getPageBlocks().forEach((b) => {
    if (!b.is_new && (b.edited || b.deleted) && b.bg_color && b.bg_color !== "transparent") {
      const pad = 2.0;
      const mask = document.createElement("div");
      mask.className = "orig-mask";
      mask.style.left = `${(b.orig_x0 - pad) * z}px`;
      mask.style.top = `${(b.orig_y0 - pad) * z}px`;
      mask.style.width = `${Math.max(18, (b.orig_x1 - b.orig_x0 + pad * 2) * z)}px`;
      mask.style.height = `${Math.max(14, (b.orig_y1 - b.orig_y0 + pad * 2) * z)}px`;
      mask.style.backgroundColor = b.bg_color;
      overlayLayer.appendChild(mask);
    }

    const el = document.createElement("div");
    el.className = "text-block";
    if (b.id === state.selectedBlockId) el.classList.add("selected");
    if (b.edited) el.classList.add("edited");
    if (b.is_new) el.classList.add("is-new");
    if (b.deleted) el.classList.add("deleted");

    el.style.left = `${b.x0 * z}px`;
    el.style.top = `${b.y0 * z}px`;
    el.style.width = `${Math.max(18, (b.x1 - b.x0) * z)}px`;
    el.style.minHeight = `${Math.max(14, (b.y1 - b.y0) * z)}px`;
    el.style.zIndex = b.id === state.selectedBlockId ? "20" : "5";

    if (b.deleted) {
      el.style.backgroundColor = b.bg_color && b.bg_color !== "transparent" ? b.bg_color : "#ffffff";
    } else if (b.edited || b.is_new) {
      if (b.bg_color && b.bg_color !== "transparent") el.style.backgroundColor = b.bg_color;
      const content = document.createElement("div");
      content.className = "text-block-content";
      content.textContent = b.text;
      content.style.fontFamily = getCssFont(b.font_family);
      content.style.fontSize = `${b.font_size * z}px`;
      content.style.fontWeight = b.bold ? "700" : "400";
      content.style.fontStyle = b.italic ? "italic" : "normal";
      content.style.color = b.color || "#111111";
      el.appendChild(content);
    } else {
      el.title = `${b.text}\n(Clic para editar, doble clic para editar aquí)`;
    }

    const handle = document.createElement("div");
    handle.className = "resize-handle";
    handle.addEventListener("mousedown", (e) => startResize(e, b));
    el.appendChild(handle);

    el.addEventListener("mousedown", (e) => {
      if (e.target === handle || el.classList.contains("inline-editing") || state.coveringArea) return;
      e.stopPropagation();
      selectBlock(b.id);
      startDrag(e, b);
    });

    el.addEventListener("dblclick", (e) => {
      e.stopPropagation();
      if (!b.deleted) startInlineEdit(el, b);
    });

    overlayLayer.appendChild(el);
  });

  // Render Signatures
  getPageSignatures().forEach((sig) => {
    const el = document.createElement("div");
    el.className = "sig-box";
    el.style.left = `${sig.x0 * z}px`;
    el.style.top = `${sig.y0 * z}px`;
    el.style.width = `${(sig.x1 - sig.x0) * z}px`;
    el.style.height = `${(sig.y1 - sig.y0) * z}px`;

    const img = document.createElement("img");
    img.src = sig.data_url;
    el.appendChild(img);

    const delBtn = document.createElement("button");
    delBtn.className = "sig-del";
    delBtn.textContent = "✕";
    delBtn.title = "Eliminar firma";
    delBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      pushHistory();
      const arr = getPageSignatures();
      const idx = arr.findIndex((s) => s.id === sig.id);
      if (idx >= 0) arr.splice(idx, 1);
      renderOverlay();
      updateThumbnailBadges();
    });
    el.appendChild(delBtn);

    const handle = document.createElement("div");
    handle.className = "resize-handle";
    handle.addEventListener("mousedown", (e) => startResize(e, sig, false));
    el.appendChild(handle);

    el.addEventListener("mousedown", (e) => {
      if (e.target === handle || e.target === delBtn) return;
      e.stopPropagation();
      startDrag(e, sig, false);
    });

    overlayLayer.appendChild(el);
  });
}

function startInlineEdit(el, block) {
  el.classList.add("inline-editing");
  el.innerHTML = "";
  el.style.backgroundColor = block.bg_color && block.bg_color !== "transparent" ? block.bg_color : "#ffffff";

  const content = document.createElement("div");
  content.className = "text-block-content";
  content.contentEditable = "true";
  content.textContent = block.text;
  content.style.fontFamily = getCssFont(block.font_family);
  content.style.fontSize = `${block.font_size * state.zoom}px`;
  content.style.fontWeight = block.bold ? "700" : "400";
  content.style.fontStyle = block.italic ? "italic" : "normal";
  content.style.color = block.color || "#111111";
  el.appendChild(content);

  content.focus();
  document.execCommand("selectAll", false, null);
  content.addEventListener("input", () => {
    block.text = content.innerText;
    block.edited = true;
    edText.value = block.text;
  });
  content.addEventListener("blur", () => {
    el.classList.remove("inline-editing");
    renderOverlay();
    renderInspector();
    updateThumbnailBadges();
  });
}

function startDrag(e, obj, isBlock = true) {
  const startX = e.clientX;
  const startY = e.clientY;
  const init = { x0: obj.x0, y0: obj.y0, x1: obj.x1, y1: obj.y1 };
  let moved = false;

  function onMove(ev) {
    if (!moved && (Math.abs(ev.clientX - startX) > 6 || Math.abs(ev.clientY - startY) > 6)) {
      moved = true;
      pushHistory();
    }
    if (!moved) return;
    const dx = (ev.clientX - startX) / state.zoom;
    const dy = (ev.clientY - startY) / state.zoom;
    obj.x0 = Math.round((init.x0 + dx) * 10) / 10;
    obj.y0 = Math.round((init.y0 + dy) * 10) / 10;
    obj.x1 = Math.round((init.x1 + dx) * 10) / 10;
    obj.y1 = Math.round((init.y1 + dy) * 10) / 10;
    if (isBlock) obj.edited = true;
    renderOverlay();
  }
  function onUp() {
    window.removeEventListener("mousemove", onMove);
    window.removeEventListener("mouseup", onUp);
    if (moved && isBlock) {
      renderInspector();
      updateThumbnailBadges();
    }
  }
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
}

function startResize(e, obj, isBlock = true) {
  e.stopPropagation();
  pushHistory();
  const startX = e.clientX;
  const startY = e.clientY;
  const initX1 = obj.x1;
  const initY1 = obj.y1;

  function onMove(ev) {
    obj.x1 = Math.max(obj.x0 + 24, Math.round((initX1 + (ev.clientX - startX) / state.zoom) * 10) / 10);
    obj.y1 = Math.max(obj.y0 + 14, Math.round((initY1 + (ev.clientY - startY) / state.zoom) * 10) / 10);
    if (isBlock) obj.edited = true;
    renderOverlay();
  }
  function onUp() {
    window.removeEventListener("mousemove", onMove);
    window.removeEventListener("mouseup", onUp);
    if (isBlock) {
      renderInspector();
      updateThumbnailBadges();
    }
  }
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
}

function setAddingText(active) {
  state.addingText = active;
  if (active) setCoveringArea(false);
  btnAddText.classList.toggle("active", active);
  canvasViewport.classList.toggle("adding-text", active);
}

function setCoveringArea(active) {
  state.coveringArea = active;
  if (active) {
    state.addingText = false;
    btnAddText.classList.remove("active");
    canvasViewport.classList.remove("adding-text");
  }
  btnCoverArea.classList.toggle("active", active);
  canvasViewport.classList.toggle("covering-area", active);
}

btnAddText.addEventListener("click", () => {
  setAddingText(!state.addingText);
  if (state.addingText) showToast("Haz clic en la página para colocar texto nuevo.");
});

btnCoverArea.addEventListener("click", () => {
  setCoveringArea(!state.coveringArea);
  if (state.coveringArea) showToast("Arrastra un recuadro sobre cualquier logo, imagen o texto para borrarlo.");
});

overlayLayer.addEventListener("mousedown", (e) => {
  if (!state.coveringArea) return;
  e.preventDefault();
  e.stopPropagation();

  const rect = overlayLayer.getBoundingClientRect();
  const startPxX = e.clientX - rect.left;
  const startPxY = e.clientY - rect.top;
  const selBox = document.createElement("div");
  selBox.className = "draw-selection-box";
  overlayLayer.appendChild(selBox);

  let curPxX = startPxX;
  let curPxY = startPxY;
  function onMove(ev) {
    curPxX = Math.max(0, Math.min(rect.width, ev.clientX - rect.left));
    curPxY = Math.max(0, Math.min(rect.height, ev.clientY - rect.top));
    selBox.style.left = `${Math.min(startPxX, curPxX)}px`;
    selBox.style.top = `${Math.min(startPxY, curPxY)}px`;
    selBox.style.width = `${Math.abs(curPxX - startPxX)}px`;
    selBox.style.height = `${Math.abs(curPxY - startPxY)}px`;
  }
  function onUp() {
    window.removeEventListener("mousemove", onMove);
    window.removeEventListener("mouseup", onUp);
    selBox.remove();
    const x0 = Math.min(startPxX, curPxX) / state.zoom;
    const y0 = Math.min(startPxY, curPxY) / state.zoom;
    const x1 = Math.max(startPxX, curPxX) / state.zoom;
    const y1 = Math.max(startPxY, curPxY) / state.zoom;
    if (x1 - x0 < 8 || y1 - y0 < 8) return;

    const coverBlock = {
      id: `cover_${Date.now()}`,
      page: state.currentPage,
      text: "",
      original_text: "",
      x0: Math.round(x0 * 10) / 10,
      y0: Math.round(y0 * 10) / 10,
      x1: Math.round(x1 * 10) / 10,
      y1: Math.round(y1 * 10) / 10,
      orig_x0: x0, orig_y0: y0, orig_x1: x1, orig_y1: y1,
      font_size: Math.max(10, Math.min(28, Math.round((y1 - y0) * 0.55))),
      font_family: "Arial",
      bold: false, italic: false,
      color: "#111111",
      bg_color: "#ffffff",
      confidence: 1.0,
      source: "new",
      edited: true, deleted: false, is_new: true,
    };
    pushHistory();
    getPageBlocks().push(coverBlock);
    setCoveringArea(false);
    selectBlock(coverBlock.id);
    updateThumbnailBadges();
    showToast("Zona cubierta. Déjalo vacío para borrar o escribe texto encima.");
  }
  window.addEventListener("mousemove", onMove);
  window.addEventListener("mouseup", onUp);
});

overlayLayer.addEventListener("click", (e) => {
  if (state.addingText) {
    const rect = overlayLayer.getBoundingClientRect();
    const x = (e.clientX - rect.left) / state.zoom;
    const y = (e.clientY - rect.top) / state.zoom;
    const newBlock = {
      id: `new_${Date.now()}`,
      page: state.currentPage,
      text: "Nuevo texto",
      original_text: "",
      x0: Math.round(x * 10) / 10,
      y0: Math.round(y * 10) / 10,
      x1: Math.round((x + 150) * 10) / 10,
      y1: Math.round((y + 24) * 10) / 10,
      orig_x0: x, orig_y0: y, orig_x1: x + 150, orig_y1: y + 24,
      font_size: 13,
      font_family: "Arial",
      bold: false, italic: false,
      color: "#111111",
      bg_color: "transparent",
      confidence: 1.0,
      source: "new",
      edited: true, deleted: false, is_new: true,
    };
    pushHistory();
    getPageBlocks().push(newBlock);
    setAddingText(false);
    selectBlock(newBlock.id);
    updateThumbnailBadges();
    edText.focus();
    edText.select();
    return;
  }
  if (e.target === overlayLayer) selectBlock(null);
});

// Inspector
function selectBlock(blockId) {
  state.selectedBlockId = blockId;
  renderOverlay();
  renderInspector();
}

function renderInspector() {
  const b = getSelectedBlock();
  if (!b) {
    inspectorTitle.textContent = "Inspector";
    blockBadge.classList.add("hidden");
    inspectorEditor.classList.add("hidden");
    inspectorEmpty.classList.remove("hidden");
    renderBlocksList();
    return;
  }
  inspectorTitle.textContent = "Editar bloque";
  blockBadge.classList.remove("hidden");
  blockBadge.textContent = b.source === "ocr" ? `OCR ${Math.round((b.confidence || 0) * 100)}%` : b.source === "native" ? "PDF Nativo" : "Nuevo";
  inspectorEmpty.classList.add("hidden");
  inspectorEditor.classList.remove("hidden");

  edText.value = b.text;
  edFontSearch.value = "";
  populateFontSelect("", b.font_family || "Arial");
  edSize.value = b.font_size || 12;
  edBold.classList.toggle("active", Boolean(b.bold));
  edItalic.classList.toggle("active", Boolean(b.italic));
  edColor.value = b.color || "#111111";

  const isTransp = !b.bg_color || b.bg_color === "transparent";
  edTransparent.checked = isTransp;
  edBg.value = isTransp ? "#ffffff" : b.bg_color;
  edBg.disabled = isTransp;

  const origFontNote = b.original_font ? ` · Fuente original: ${b.original_font}` : "";
  edMeta.textContent = b.deleted
    ? "Bloque marcado para borrarse (se cubrirá con el color de fondo)."
    : `Pos: (${Math.round(b.x0)}, ${Math.round(b.y0)}) · ${Math.round(b.x1 - b.x0)}×${Math.round(b.y1 - b.y0)} pt${origFontNote}`;

  btnRestoreBlock.disabled = b.is_new || (!b.edited && !b.deleted);
  btnDeleteBlock.textContent = b.deleted ? "Restaurar" : "Eliminar";
}

function renderBlocksList() {
  const blocks = getPageBlocks();
  const q = (blockSearch.value || "").trim().toLowerCase();
  const filtered = q ? blocks.filter((b) => b.text.toLowerCase().includes(q)) : blocks;
  blocksCount.textContent = String(blocks.length);
  blocksList.innerHTML = "";
  if (!filtered.length) {
    blocksList.innerHTML = `<div class="muted" style="font-size:12px; padding:8px 2px;">${
      blocks.length ? "Sin coincidencias." : "Aún no hay bloques. Pulsa 'OCR Página' o '+ Texto'."
    }</div>`;
    return;
  }
  filtered.forEach((b) => {
    const item = document.createElement("div");
    item.className = "block-list-item";
    const tag = b.deleted ? `<span class="tag tag-deleted">Borrado</span>` : b.edited || b.is_new ? `<span class="tag tag-edited">Editado</span>` : "";
    item.innerHTML = `<span class="preview"></span>${tag}`;
    item.querySelector(".preview").textContent = b.text || "(vacío)";
    item.addEventListener("click", () => selectBlock(b.id));
    blocksList.appendChild(item);
  });
}

blockSearch.addEventListener("input", renderBlocksList);
edText.addEventListener("focus", () => pushHistory());
edText.addEventListener("input", () => {
  const b = getSelectedBlock();
  if (!b) return;
  b.text = edText.value; b.edited = true; b.deleted = false;
  renderOverlay(); updateThumbnailBadges();
});
edFont.addEventListener("change", () => {
  const b = getSelectedBlock();
  if (!b) return;
  pushHistory();
  b.font_family = edFont.value; b.edited = true;
  renderOverlay();
});
edBold.addEventListener("click", () => {
  const b = getSelectedBlock();
  if (!b) return;
  pushHistory();
  b.bold = !b.bold; b.edited = true;
  edBold.classList.toggle("active", b.bold);
  renderOverlay();
});
edItalic.addEventListener("click", () => {
  const b = getSelectedBlock();
  if (!b) return;
  pushHistory();
  b.italic = !b.italic; b.edited = true;
  edItalic.classList.toggle("active", b.italic);
  renderOverlay();
});
edSize.addEventListener("input", () => {
  const b = getSelectedBlock();
  if (!b) return;
  const val = parseFloat(edSize.value);
  if (!isNaN(val) && val >= 6 && val <= 72) { b.font_size = val; b.edited = true; renderOverlay(); }
});
edColor.addEventListener("input", () => {
  const b = getSelectedBlock();
  if (!b) return;
  b.color = edColor.value; b.edited = true; renderOverlay();
});
edBg.addEventListener("input", () => {
  const b = getSelectedBlock();
  if (!b) return;
  b.bg_color = edBg.value; b.edited = true; renderOverlay();
});
edTransparent.addEventListener("change", () => {
  const b = getSelectedBlock();
  if (!b) return;
  pushHistory();
  b.bg_color = edTransparent.checked ? "transparent" : (edBg.value || "#ffffff");
  edBg.disabled = edTransparent.checked;
  b.edited = true;
  renderOverlay();
});
btnRestoreBlock.addEventListener("click", () => {
  const b = getSelectedBlock();
  if (!b || b.is_new) return;
  pushHistory();
  b.text = b.original_text; b.x0 = b.orig_x0; b.y0 = b.orig_y0; b.x1 = b.orig_x1; b.y1 = b.orig_y1;
  b.edited = false; b.deleted = false;
  renderOverlay(); renderInspector(); updateThumbnailBadges();
});
btnDeleteBlock.addEventListener("click", () => {
  const b = getSelectedBlock();
  if (!b) return;
  pushHistory();
  if (b.is_new) {
    const arr = getPageBlocks();
    const idx = arr.findIndex((x) => x.id === b.id);
    if (idx >= 0) arr.splice(idx, 1);
    selectBlock(null);
  } else {
    b.deleted = !b.deleted;
    renderOverlay(); renderInspector();
  }
  updateThumbnailBadges();
});
btnDeselect.addEventListener("click", () => selectBlock(null));

btnZoomIn.addEventListener("click", () => { state.zoom = Math.min(2.75, state.zoom + 0.2); updateStageSize(); renderOverlay(); });
btnZoomOut.addEventListener("click", () => { state.zoom = Math.max(0.65, state.zoom - 0.2); updateStageSize(); renderOverlay(); });
toggleBoxes.addEventListener("change", () => { state.showBoxes = toggleBoxes.checked; overlayLayer.classList.toggle("show-boxes", state.showBoxes); });

btnExportTxt.addEventListener("click", () => {
  if (!state.docId) return;
  const parts = [];
  for (let i = 1; i <= state.pages.length; i++) {
    const blocks = getPageBlocks(i).filter((b) => !b.deleted && b.text.trim());
    if (blocks.length) parts.push(`--- Página ${i} ---\n` + blocks.map((b) => b.text).join("\n"));
  }
  if (!parts.length) return showToast("No hay texto detectado aún. Ejecuta OCR primero.");
  downloadBlob(new Blob([parts.join("\n\n")], { type: "text/plain;charset=utf-8" }), state.filename.replace(/\.pdf$/i, "") + "_ocr.txt");
});

btnExportPdf.addEventListener("click", async () => {
  if (!state.docId) return;
  setBusy(true, "Generando PDF editado...");
  try {
    const res = await fetch(`/api/doc/${state.docId}/export`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        blocks_by_page: state.blocksByPage,
        signatures_by_page: state.signaturesByPage,
        make_searchable: optSearchable.checked,
        filename: state.filename,
      }),
    });
    if (!res.ok) throw new Error("No se pudo exportar el PDF");
    const blob = await res.blob();
    const outName = state.filename.replace(/\.pdf$/i, "") + "_editado.pdf";
    downloadBlob(blob, outName);
    showToast(`PDF guardado como "${outName}"`);
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

// ==================== SIGNATURE PAD MODAL ====================
const signModal = document.getElementById("sign-modal");
const sigCanvas = document.getElementById("sig-canvas");
const sigCtx = sigCanvas.getContext("2d");
let sigDrawing = false;
let sigInk = "#111827";
let sigHasStrokes = false;

function clearSigCanvas() {
  sigCtx.clearRect(0, 0, sigCanvas.width, sigCanvas.height);
  sigHasStrokes = false;
}

function openSignModal() {
  clearSigCanvas();
  signModal.classList.remove("hidden");
}
function closeSignModal() {
  signModal.classList.add("hidden");
}

btnSignPdf.addEventListener("click", openSignModal);
document.getElementById("btn-close-sign").addEventListener("click", closeSignModal);
document.getElementById("btn-cancel-sig").addEventListener("click", closeSignModal);
document.getElementById("btn-clear-sig").addEventListener("click", clearSigCanvas);

document.querySelectorAll(".ink-dot").forEach((dot) => {
  dot.addEventListener("click", () => {
    document.querySelectorAll(".ink-dot").forEach((d) => d.classList.remove("active"));
    dot.classList.add("active");
    sigInk = dot.dataset.ink;
  });
});

function getSigPos(e) {
  const rect = sigCanvas.getBoundingClientRect();
  const pt = e.touches ? e.touches[0] : e;
  return {
    x: (pt.clientX - rect.left) * (sigCanvas.width / rect.width),
    y: (pt.clientY - rect.top) * (sigCanvas.height / rect.height),
  };
}

function startSig(e) {
  e.preventDefault();
  sigDrawing = true;
  sigHasStrokes = true;
  const p = getSigPos(e);
  sigCtx.beginPath();
  sigCtx.moveTo(p.x, p.y);
  sigCtx.strokeStyle = sigInk;
  sigCtx.lineWidth = 3;
  sigCtx.lineCap = "round";
  sigCtx.lineJoin = "round";
}
function moveSig(e) {
  if (!sigDrawing) return;
  e.preventDefault();
  const p = getSigPos(e);
  sigCtx.lineTo(p.x, p.y);
  sigCtx.stroke();
}
function endSig() { sigDrawing = false; }

sigCanvas.addEventListener("mousedown", startSig);
sigCanvas.addEventListener("mousemove", moveSig);
window.addEventListener("mouseup", endSig);
sigCanvas.addEventListener("touchstart", startSig, { passive: false });
sigCanvas.addEventListener("touchmove", moveSig, { passive: false });
window.addEventListener("touchend", endSig);

document.getElementById("btn-apply-sig").addEventListener("click", () => {
  if (!sigHasStrokes) return showToast("Dibuja tu firma primero.");
  const dataUrl = sigCanvas.toDataURL("image/png");
  const pageInfo = state.pages[state.currentPage - 1];
  const cx = pageInfo ? pageInfo.width / 2 - 80 : 120;
  const cy = pageInfo ? pageInfo.height / 2 - 30 : 200;
  pushHistory();
  getPageSignatures().push({
    id: `sig_${Date.now()}`,
    x0: Math.max(20, Math.round(cx)),
    y0: Math.max(20, Math.round(cy)),
    x1: Math.max(180, Math.round(cx + 160)),
    y1: Math.max(80, Math.round(cy + 62)),
    data_url: dataUrl,
  });
  closeSignModal();
  renderOverlay();
  updateThumbnailBadges();
  showToast("Firma agregada. Arrástrala y cambia su tamaño donde necesites.");
});

// ==================== UNDO / REDO & INSERT IMAGE ====================
function snapshotState() {
  return JSON.stringify({
    blocksByPage: state.blocksByPage,
    signaturesByPage: state.signaturesByPage,
  });
}

function pushHistory() {
  if (!state.docId) return;
  const snap = snapshotState();
  if (state.undoStack[state.undoStack.length - 1] === snap) return;
  state.undoStack.push(snap);
  if (state.undoStack.length > 40) state.undoStack.shift();
  state.redoStack = [];
  updateHistoryButtons();
}

function updateHistoryButtons() {
  if (!btnUndo || !btnRedo) return;
  btnUndo.disabled = !state.docId || state.undoStack.length === 0;
  btnRedo.disabled = !state.docId || state.redoStack.length === 0;
}

function restoreSnapshot(snap) {
  const parsed = JSON.parse(snap);
  state.blocksByPage = parsed.blocksByPage || {};
  state.signaturesByPage = parsed.signaturesByPage || {};
  state.selectedBlockId = null;
  renderOverlay();
  renderInspector();
  updateThumbnailBadges();
  updateHistoryButtons();
}

function undo() {
  if (!state.undoStack.length) return;
  state.redoStack.push(snapshotState());
  restoreSnapshot(state.undoStack.pop());
  showToast("Cambio deshecho");
}

function redo() {
  if (!state.redoStack.length) return;
  state.undoStack.push(snapshotState());
  restoreSnapshot(state.redoStack.pop());
  showToast("Cambio rehecho");
}

btnUndo.addEventListener("click", undo);
btnRedo.addEventListener("click", redo);

window.addEventListener("keydown", (e) => {
  if (views.editor.classList.contains("hidden") || !state.docId) return;
  const tag = (document.activeElement?.tagName || "").toLowerCase();
  const isTyping = tag === "input" || tag === "textarea" || document.activeElement?.isContentEditable;
  if (isTyping) return;
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
    e.preventDefault();
    if (e.shiftKey) redo();
    else undo();
  } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") {
    e.preventDefault();
    redo();
  }
});

editorImgInput.addEventListener("change", (e) => {
  const file = e.target.files?.[0];
  e.target.value = "";
  if (!file || !state.docId) return;
  const reader = new FileReader();
  reader.onload = () => {
    const dataUrl = reader.result;
    const probe = new Image();
    probe.onload = () => {
      const pageInfo = state.pages[state.currentPage - 1];
      const maxW = 180;
      const ratio = probe.height / Math.max(1, probe.width);
      const w = Math.min(maxW, probe.width);
      const h = Math.max(24, Math.round(w * ratio));
      const x0 = pageInfo ? Math.max(20, Math.round(pageInfo.width / 2 - w / 2)) : 80;
      const y0 = pageInfo ? Math.max(20, Math.round(pageInfo.height / 2 - h / 2)) : 120;
      pushHistory();
      getPageSignatures().push({
        id: `img_${Date.now()}`,
        x0,
        y0,
        x1: x0 + Math.round(w),
        y1: y0 + h,
        data_url: dataUrl,
      });
      renderOverlay();
      updateThumbnailBadges();
      showToast("Imagen insertada. Arrástrala o ajusta su tamaño desde la esquina.");
    };
    probe.src = dataUrl;
  };
  reader.readAsDataURL(file);
});

// ==================== TOOL: UNIR PDF ====================
let mergeFiles = [];
const mergeInput = document.getElementById("merge-input");
const mergeList = document.getElementById("merge-list");
const btnRunMerge = document.getElementById("btn-run-merge");

mergeInput.addEventListener("change", (e) => {
  mergeFiles.push(...Array.from(e.target.files || []));
  e.target.value = "";
  renderMergeList();
});

function renderMergeList() {
  mergeList.innerHTML = "";
  btnRunMerge.disabled = mergeFiles.length < 2;
  mergeFiles.forEach((f, idx) => {
    const row = document.createElement("div");
    row.className = "file-row";
    row.innerHTML = `
      <span><strong>${idx + 1}.</strong> ${f.name} <span class="muted">(${formatBytes(f.size)})</span></span>
      <div class="file-row-actions">
        <button class="btn-icon" data-act="up" ${idx === 0 ? "disabled" : ""}>↑</button>
        <button class="btn-icon" data-act="down" ${idx === mergeFiles.length - 1 ? "disabled" : ""}>↓</button>
        <button class="btn-icon" data-act="del">✕</button>
      </div>
    `;
    row.querySelector('[data-act="up"]').addEventListener("click", () => {
      [mergeFiles[idx - 1], mergeFiles[idx]] = [mergeFiles[idx], mergeFiles[idx - 1]];
      renderMergeList();
    });
    row.querySelector('[data-act="down"]').addEventListener("click", () => {
      [mergeFiles[idx + 1], mergeFiles[idx]] = [mergeFiles[idx], mergeFiles[idx + 1]];
      renderMergeList();
    });
    row.querySelector('[data-act="del"]').addEventListener("click", () => {
      mergeFiles.splice(idx, 1);
      renderMergeList();
    });
    mergeList.appendChild(row);
  });
}

btnRunMerge.addEventListener("click", async () => {
  setBusy(true, "Uniendo archivos PDF...");
  try {
    const fd = new FormData();
    mergeFiles.forEach((f) => fd.append("files", f));
    const res = await fetch("/api/tools/merge", { method: "POST", body: fd });
    if (!res.ok) throw new Error("Error al unir PDFs");
    downloadBlob(await res.blob(), "pdfs_unidos.pdf");
    showToast("¡PDFs unidos correctamente!");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

// ==================== TOOL: ORGANIZAR / DIVIDIR / ROTAR ====================
let orgState = { docId: null, filename: "", totalPages: 0, pages: [] };
const orgInput = document.getElementById("org-input");
const orgFilename = document.getElementById("org-filename");
const orgGrid = document.getElementById("org-grid");
const orgRangeInput = document.getElementById("org-range");
const btnOrgRange = document.getElementById("btn-org-range");
const btnOrgReset = document.getElementById("btn-org-reset");
const btnRunOrg = document.getElementById("btn-run-org");

orgInput.addEventListener("change", async (e) => {
  const file = e.target.files?.[0];
  e.target.value = "";
  if (!file) return;
  setBusy(true, `Cargando páginas de "${file.name}"...`);
  try {
    const fd = new FormData();
    fd.append("file", file);
    const res = await fetch("/api/upload", { method: "POST", body: fd });
    if (!res.ok) throw new Error("No se pudo cargar el PDF");
    const data = await res.json();
    orgState = {
      docId: data.doc_id,
      filename: data.filename,
      totalPages: data.page_count,
      pages: data.pages.map((p) => ({ page: p.page, rotation: 0 })),
    };
    orgFilename.textContent = `${data.filename} (${data.page_count} págs.)`;
    orgRangeInput.disabled = false;
    btnOrgRange.disabled = false;
    btnOrgReset.disabled = false;
    orgRangeInput.value = "";
    renderOrgGrid();
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

btnOrgRange.addEventListener("click", () => {
  if (!orgState.docId) return;
  const raw = (orgRangeInput.value || "").trim();
  if (!raw) return showToast("Escribe un rango, ej: 1-3, 5");
  const picked = [];
  for (const part of raw.split(",")) {
    const seg = part.trim();
    if (!seg) continue;
    if (seg.includes("-")) {
      const [aStr, bStr] = seg.split("-");
      const a = parseInt(aStr, 10);
      const b = parseInt(bStr, 10);
      if (!isNaN(a) && !isNaN(b)) {
        const step = a <= b ? 1 : -1;
        for (let n = a; step > 0 ? n <= b : n >= b; n += step) {
          if (n >= 1 && n <= orgState.totalPages) picked.push({ page: n, rotation: 0 });
        }
      }
    } else {
      const n = parseInt(seg, 10);
      if (!isNaN(n) && n >= 1 && n <= orgState.totalPages) picked.push({ page: n, rotation: 0 });
    }
  }
  if (!picked.length) return showToast(`Rango inválido. El PDF tiene ${orgState.totalPages} páginas.`);
  orgState.pages = picked;
  renderOrgGrid();
  showToast(`Se seleccionaron ${picked.length} página(s).`);
});

btnOrgReset.addEventListener("click", () => {
  if (!orgState.docId) return;
  orgState.pages = Array.from({ length: orgState.totalPages }, (_, i) => ({ page: i + 1, rotation: 0 }));
  orgRangeInput.value = "";
  renderOrgGrid();
});

function renderOrgGrid() {
  orgGrid.innerHTML = "";
  btnRunOrg.disabled = orgState.pages.length === 0;
  orgState.pages.forEach((p, idx) => {
    const card = document.createElement("div");
    card.className = "org-card";
    card.innerHTML = `
      <img src="/api/doc/${orgState.docId}/page/${p.page}/image?dpi=60" style="transform: rotate(${p.rotation}deg)" loading="lazy" />
      <span style="font-size:12px; font-weight:700;">Pág. ${p.page} ${p.rotation ? `(${p.rotation}°)` : ""}</span>
      <div class="org-card-actions">
        <button class="btn-icon" data-a="left" title="Mover izquierda" ${idx === 0 ? "disabled" : ""}>←</button>
        <button class="btn-icon" data-a="rot" title="Rotar 90°">↻</button>
        <button class="btn-icon" data-a="right" title="Mover derecha" ${idx === orgState.pages.length - 1 ? "disabled" : ""}>→</button>
        <button class="btn-icon" data-a="del" title="Eliminar página">✕</button>
      </div>
    `;
    card.querySelector('[data-a="left"]').addEventListener("click", () => {
      [orgState.pages[idx - 1], orgState.pages[idx]] = [orgState.pages[idx], orgState.pages[idx - 1]];
      renderOrgGrid();
    });
    card.querySelector('[data-a="right"]').addEventListener("click", () => {
      [orgState.pages[idx + 1], orgState.pages[idx]] = [orgState.pages[idx], orgState.pages[idx + 1]];
      renderOrgGrid();
    });
    card.querySelector('[data-a="rot"]').addEventListener("click", () => {
      p.rotation = (p.rotation + 90) % 360;
      renderOrgGrid();
    });
    card.querySelector('[data-a="del"]').addEventListener("click", () => {
      orgState.pages.splice(idx, 1);
      renderOrgGrid();
    });
    orgGrid.appendChild(card);
  });
}

btnRunOrg.addEventListener("click", async () => {
  if (!orgState.docId || !orgState.pages.length) return;
  setBusy(true, "Generando PDF organizado...");
  try {
    const res = await fetch(`/api/tools/organize/${orgState.docId}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pages: orgState.pages, filename: orgState.filename }),
    });
    if (!res.ok) throw new Error("Error al guardar PDF");
    downloadBlob(await res.blob(), orgState.filename.replace(/\.pdf$/i, "") + "_organizado.pdf");
    showToast("¡PDF organizado descargado!");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

// ==================== TOOL: COMPRIMIR PDF ====================
let compressFile = null;
const compressInput = document.getElementById("compress-input");
const compressFilename = document.getElementById("compress-filename");
const compressResult = document.getElementById("compress-result");
const btnRunCompress = document.getElementById("btn-run-compress");

compressInput.addEventListener("change", (e) => {
  compressFile = e.target.files?.[0] || null;
  e.target.value = "";
  compressResult.classList.add("hidden");
  if (compressFile) {
    compressFilename.textContent = `${compressFile.name} (${formatBytes(compressFile.size)})`;
    btnRunCompress.disabled = false;
  }
});

btnRunCompress.addEventListener("click", async () => {
  if (!compressFile) return;
  const level = document.querySelector('input[name="compress-level"]:checked')?.value || "medium";
  setBusy(true, "Comprimiendo PDF...");
  try {
    const fd = new FormData();
    fd.append("file", compressFile);
    fd.append("level", level);
    const res = await fetch("/api/tools/compress", { method: "POST", body: fd });
    if (!res.ok) throw new Error("Error al comprimir");
    const orig = Number(res.headers.get("X-Original-Size") || compressFile.size);
    const comp = Number(res.headers.get("X-Compressed-Size") || 0);
    const pct = res.headers.get("X-Saved-Percent") || "0";
    downloadBlob(await res.blob(), compressFile.name.replace(/\.pdf$/i, "") + "_comprimido.pdf");
    compressResult.textContent = `Reducido un ${pct}%: de ${formatBytes(orig)} → ${formatBytes(comp)}`;
    compressResult.classList.remove("hidden");
    showToast("¡PDF comprimido y descargado!");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

// ==================== TOOL: IMÁGENES <-> PDF ====================
document.querySelectorAll(".seg-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".seg-tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    const mode = tab.dataset.imgtab;
    document.getElementById("panel-img-to-pdf").classList.toggle("hidden", mode !== "to-pdf");
    document.getElementById("panel-pdf-to-img").classList.toggle("hidden", mode !== "from-pdf");
  });
});

let imgFiles = [];
const img2pdfInput = document.getElementById("img2pdf-input");
const img2pdfList = document.getElementById("img2pdf-list");
const btnRunImg2Pdf = document.getElementById("btn-run-img2pdf");

img2pdfInput.addEventListener("change", (e) => {
  imgFiles.push(...Array.from(e.target.files || []));
  e.target.value = "";
  renderImgList();
});

function renderImgList() {
  img2pdfList.innerHTML = "";
  btnRunImg2Pdf.disabled = imgFiles.length === 0;
  imgFiles.forEach((f, idx) => {
    const row = document.createElement("div");
    row.className = "file-row";
    row.innerHTML = `<span>${idx + 1}. ${f.name}</span><button class="btn-icon">✕</button>`;
    row.querySelector("button").addEventListener("click", () => { imgFiles.splice(idx, 1); renderImgList(); });
    img2pdfList.appendChild(row);
  });
}

btnRunImg2Pdf.addEventListener("click", async () => {
  setBusy(true, "Creando PDF desde imágenes...");
  try {
    const fd = new FormData();
    imgFiles.forEach((f) => fd.append("files", f));
    const res = await fetch("/api/tools/images-to-pdf", { method: "POST", body: fd });
    if (!res.ok) throw new Error("Error al convertir imágenes");
    downloadBlob(await res.blob(), "imagenes_a_pdf.pdf");
    showToast("¡PDF creado desde tus imágenes!");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

let pdf2ImgFile = null;
const pdf2ImgInput = document.getElementById("pdf2img-input");
const btnRunPdf2Img = document.getElementById("btn-run-pdf2img");

pdf2ImgInput.addEventListener("change", (e) => {
  pdf2ImgFile = e.target.files?.[0] || null;
  e.target.value = "";
  if (pdf2ImgFile) {
    document.getElementById("pdf2img-filename").textContent = `${pdf2ImgFile.name} (${formatBytes(pdf2ImgFile.size)})`;
    btnRunPdf2Img.disabled = false;
  }
});

btnRunPdf2Img.addEventListener("click", async () => {
  if (!pdf2ImgFile) return;
  setBusy(true, "Exportando páginas como imágenes...");
  try {
    const fd = new FormData();
    fd.append("file", pdf2ImgFile);
    fd.append("fmt", document.getElementById("pdf2img-fmt").value);
    fd.append("dpi", document.getElementById("pdf2img-dpi").value);
    const res = await fetch("/api/tools/pdf-to-images", { method: "POST", body: fd });
    if (!res.ok) throw new Error("Error al extraer imágenes");
    downloadBlob(await res.blob(), pdf2ImgFile.name.replace(/\.pdf$/i, "") + "_imagenes.zip");
    showToast("¡Imágenes descargadas en .ZIP!");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

// ==================== TOOL: PDF A WORD ====================
let wordFile = null;
const wordInput = document.getElementById("word-input");
const btnRunWord = document.getElementById("btn-run-word");

wordInput.addEventListener("change", (e) => {
  wordFile = e.target.files?.[0] || null;
  e.target.value = "";
  if (wordFile) {
    document.getElementById("word-filename").textContent = `${wordFile.name} (${formatBytes(wordFile.size)})`;
    btnRunWord.disabled = false;
  }
});

btnRunWord.addEventListener("click", async () => {
  if (!wordFile) return;
  setBusy(true, "Convirtiendo PDF a Word (.docx)...");
  try {
    const fd = new FormData();
    fd.append("file", wordFile);
    fd.append("use_ocr", document.getElementById("word-use-ocr").checked ? "true" : "false");
    const res = await fetch("/api/tools/pdf-to-word", { method: "POST", body: fd });
    if (!res.ok) throw new Error("Error al convertir a Word");
    downloadBlob(await res.blob(), wordFile.name.replace(/\.pdf$/i, "") + ".docx");
    showToast("¡Archivo Word (.docx) descargado!");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

// ==================== PRIVACIDAD & TÉRMINOS ====================
const legalModal = document.getElementById("legal-modal");
const legalTitle = document.getElementById("legal-title");
const legalBody = document.getElementById("legal-body");

function openLegal(type) {
  if (type === "privacy") {
    legalTitle.textContent = "Política de Privacidad";
    legalBody.innerHTML = `
      <p><strong>Tus documentos son privados.</strong> Todos los archivos PDF e imágenes que subes a QDoc se procesan únicamente para realizar la edición, OCR o conversión que solicitaste.</p>
      <p><strong>Eliminación automática:</strong> los archivos temporales se borran automáticamente del servidor a los 30 minutos y nunca se venden ni comparten con terceros.</p>
      <p><strong>Preferencias locales:</strong> solo guardamos tu tema elegido (claro u oscuro) en el navegador.</p>
    `;
  } else {
    legalTitle.textContent = "Términos de Uso";
    legalBody.innerHTML = `
      <p>QDoc ofrece herramientas gratuitas de edición, OCR y transformación de PDFs con un límite de 25 MB por archivo para garantizar la velocidad del servicio.</p>
      <p>El usuario es responsable del contenido de los documentos que procesa y declara contar con los derechos necesarios para editarlos o convertirlos.</p>
    `;
  }
  legalModal.classList.remove("hidden");
}

document.getElementById("btn-open-privacy").addEventListener("click", () => openLegal("privacy"));
document.getElementById("btn-open-terms").addEventListener("click", () => openLegal("terms"));
document.getElementById("btn-close-legal").addEventListener("click", () => legalModal.classList.add("hidden"));
document.getElementById("btn-ok-legal").addEventListener("click", () => legalModal.classList.add("hidden"));

// ==================== TOOL: PROTEGER / DESBLOQUEAR PDF ====================
let secMode = "protect";
let secFile = null;
const secInput = document.getElementById("sec-input");
const secFilename = document.getElementById("sec-filename");
const secPassword = document.getElementById("sec-password");
const secPwLabel = document.getElementById("sec-pw-label");
const btnRunSec = document.getElementById("btn-run-sec");

document.querySelectorAll("[data-sectab]").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll("[data-sectab]").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    secMode = tab.dataset.sectab;
    secPwLabel.textContent = secMode === "protect" ? "Nueva contraseña para el PDF" : "Contraseña actual del PDF";
    btnRunSec.textContent = secMode === "protect" ? "Proteger y descargar PDF" : "Desbloquear y descargar PDF";
  });
});

secInput.addEventListener("change", (e) => {
  secFile = e.target.files?.[0] || null;
  e.target.value = "";
  if (secFile) {
    secFilename.textContent = `${secFile.name} (${formatBytes(secFile.size)})`;
    btnRunSec.disabled = false;
  }
});

btnRunSec.addEventListener("click", async () => {
  if (!secFile) return;
  const pw = secPassword.value.trim();
  if (secMode === "protect" && !pw) return showToast("Escribe una contraseña para proteger el PDF.");
  setBusy(true, secMode === "protect" ? "Cifrando PDF (AES-256)..." : "Desbloqueando PDF...");
  try {
    const fd = new FormData();
    fd.append("file", secFile);
    fd.append("password", pw);
    const endpoint = secMode === "protect" ? "/api/tools/protect" : "/api/tools/unlock";
    const res = await fetch(endpoint, { method: "POST", body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "No se pudo procesar el PDF");
    }
    const suffix = secMode === "protect" ? "_protegido.pdf" : "_desbloqueado.pdf";
    downloadBlob(await res.blob(), secFile.name.replace(/\.pdf$/i, "") + suffix);
    secPassword.value = "";
    showToast(secMode === "protect" ? "¡PDF protegido con contraseña!" : "¡Contraseña eliminada correctamente!");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

// ==================== FEEDBACK / SUGERENCIAS ====================
const fbModal = document.getElementById("feedback-modal");
const fbCategory = document.getElementById("fb-category");
const fbMessage = document.getElementById("fb-message");
const fbContact = document.getElementById("fb-contact");
let fbRating = 5;

function setFbStars(val) {
  fbRating = val;
  document.querySelectorAll("#fb-stars .star-btn").forEach((b) => {
    b.classList.toggle("active", Number(b.dataset.star) <= val);
  });
}

document.querySelectorAll("#fb-stars .star-btn").forEach((b) => {
  b.addEventListener("click", () => setFbStars(Number(b.dataset.star)));
});

document.getElementById("btn-open-feedback").addEventListener("click", () => {
  fbMessage.value = "";
  fbContact.value = "";
  setFbStars(5);
  fbModal.classList.remove("hidden");
});
document.getElementById("btn-close-fb").addEventListener("click", () => fbModal.classList.add("hidden"));
document.getElementById("btn-cancel-fb").addEventListener("click", () => fbModal.classList.add("hidden"));

document.getElementById("btn-send-fb").addEventListener("click", async () => {
  const msg = fbMessage.value.trim();
  if (msg.length < 3) return showToast("Escribe tu sugerencia primero.");
  const activeView = Object.entries(views).find(([, el]) => !el.classList.contains("hidden"))?.[0] || "home";
  try {
    const res = await fetch("/api/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        category: fbCategory.value,
        rating: fbRating,
        message: msg,
        contact: fbContact.value.trim(),
        current_view: activeView,
      }),
    });
    if (!res.ok) throw new Error("No se pudo enviar");
    fbModal.classList.add("hidden");
    showToast("¡Gracias! Tu sugerencia fue guardada para mejorar QDoc.");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  }
});

// ==================== DICTADO POR VOZ EN EDITOR ====================
const btnDictate = document.getElementById("btn-dictate");
const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
let recognition = null;
let isDictating = false;

if (btnDictate) {
  btnDictate.addEventListener("click", () => {
    if (!SpeechRec) {
      return showToast("Tu navegador no soporta dictado por voz (usa Chrome o Edge).");
    }
    const b = getSelectedBlock();
    if (!b) return;
    if (isDictating && recognition) {
      recognition.stop();
      return;
    }
    recognition = new SpeechRec();
    recognition.lang = "es-MX";
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;
    isDictating = true;
    btnDictate.classList.add("active");
    btnDictate.textContent = "⏹️ Escuchando...";
    pushHistory();

    recognition.onresult = (ev) => {
      const spoken = ev.results?.[0]?.[0]?.transcript || "";
      if (spoken) {
        const cur = getSelectedBlock();
        if (cur) {
          cur.text = cur.text ? `${cur.text} ${spoken}` : spoken;
          cur.edited = true;
          edText.value = cur.text;
          renderOverlay();
          updateThumbnailBadges();
        }
      }
    };
    recognition.onerror = () => showToast("No se pudo escuchar el micrófono.");
    recognition.onend = () => {
      isDictating = false;
      btnDictate.classList.remove("active");
      btnDictate.textContent = "🎙️ Dictar";
    };
    recognition.start();
  });
}

// ==================== TOOL: MODO VOZ (LECTOR SINCRONIZADO + MP3) ====================
let voiceFile = null;
const voiceReader = {
  docId: null,
  filename: "",
  audioUrl: "",
  pages: [],
  segments: [],
  currentPageIdx: 0,
  activeIdx: -1,
  activeWordIdx: -1,
  scale: 1.18,
  zoomMult: 1.0,
  autoFollow: true,
  manualScrollUntil: 0,
  rafId: null,
};

const HL_THEMES = {
  yellow: { line: "rgba(250, 204, 21, 0.24)", word: "rgba(250, 204, 21, 0.65)", border: "rgba(234, 179, 8, 0.65)" },
  green: { line: "rgba(52, 211, 153, 0.22)", word: "rgba(52, 211, 153, 0.60)", border: "rgba(16, 185, 129, 0.65)" },
  cyan: { line: "rgba(56, 189, 248, 0.22)", word: "rgba(56, 189, 248, 0.60)", border: "rgba(14, 165, 233, 0.65)" },
  pink: { line: "rgba(244, 114, 182, 0.22)", word: "rgba(244, 114, 182, 0.58)", border: "rgba(236, 72, 153, 0.65)" },
};

const voiceInput = document.getElementById("voice-input");
const voiceFilename = document.getElementById("voice-filename");
const btnRunVoice = document.getElementById("btn-run-voice");
const voiceReaderPanel = document.getElementById("voice-reader-panel");
const voiceAudio = document.getElementById("voice-audio");
const voicePageLabel = document.getElementById("voice-page-label");
const voiceCaptionBar = document.getElementById("voice-caption-bar");
const voiceBookStage = document.getElementById("voice-book-stage");
const voicePageImg = document.getElementById("voice-page-img");
const voiceHighlightLayer = document.getElementById("voice-highlight-layer");
const btnDownloadMp3 = document.getElementById("btn-download-mp3");
const btnVPagePrev = document.getElementById("btn-vpage-prev");
const btnVPageNext = document.getElementById("btn-vpage-next");
const btnVAutoFollow = document.getElementById("btn-vautofollow");
const voiceStartPageInput = document.getElementById("voice-start-page");

if (btnVAutoFollow) {
  btnVAutoFollow.addEventListener("click", () => {
    voiceReader.autoFollow = !voiceReader.autoFollow;
    voiceReader.manualScrollUntil = 0;
    btnVAutoFollow.classList.toggle("active", voiceReader.autoFollow);
    showToast(voiceReader.autoFollow ? "Auto-seguimiento activado" : "Scroll libre activado");
  });
}

// Pause auto-scroll for 8 seconds whenever the user manually scrolls up/down
const pauseAutoFollowBriefly = () => {
  if (!views.voice.classList.contains("hidden") && !voiceReaderPanel.classList.contains("hidden")) {
    voiceReader.manualScrollUntil = Date.now() + 8000;
  }
};
views.voice.addEventListener("wheel", pauseAutoFollowBriefly, { passive: true });
views.voice.addEventListener("touchmove", pauseAutoFollowBriefly, { passive: true });
const voiceEndPageInput = document.getElementById("voice-end-page");
let voiceWordHlEl = null;

document.querySelectorAll(".hl-dot").forEach((dot) => {
  dot.addEventListener("click", () => {
    document.querySelectorAll(".hl-dot").forEach((d) => d.classList.remove("active"));
    dot.classList.add("active");
    const theme = HL_THEMES[dot.dataset.hl] || HL_THEMES.yellow;
    voiceReaderPanel.style.setProperty("--hl-line", theme.line);
    voiceReaderPanel.style.setProperty("--hl-word", theme.word);
    voiceReaderPanel.style.setProperty("--hl-border", theme.border);
  });
});

document.getElementById("btn-vseek-back").addEventListener("click", () => {
  voiceAudio.currentTime = Math.max(0, voiceAudio.currentTime - 10);
  syncVoiceHighlight();
});
document.getElementById("btn-vseek-fwd").addEventListener("click", () => {
  voiceAudio.currentTime = Math.min(voiceAudio.duration || 99999, voiceAudio.currentTime + 10);
  syncVoiceHighlight();
});
document.getElementById("btn-vzoom-in").addEventListener("click", () => {
  voiceReader.zoomMult = Math.min(1.65, voiceReader.zoomMult + 0.15);
  renderVoicePageByIdx(voiceReader.currentPageIdx);
});
document.getElementById("btn-vzoom-out").addEventListener("click", () => {
  voiceReader.zoomMult = Math.max(0.65, voiceReader.zoomMult - 0.15);
  renderVoicePageByIdx(voiceReader.currentPageIdx);
});

window.addEventListener("keydown", (e) => {
  if (views.voice.classList.contains("hidden") || voiceReaderPanel.classList.contains("hidden")) return;
  const tag = (document.activeElement?.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") return;
  if (e.code === "Space") {
    e.preventDefault();
    if (voiceAudio.paused) voiceAudio.play().catch(() => {});
    else voiceAudio.pause();
  }
});

// 3D Mascot Avatar elements & Web Audio lip-sync analyzer
const avCard = document.getElementById("voice-avatar-card");
const avWrap = document.getElementById("av-3d-wrap");
const avImgTalk = document.getElementById("av-img-talk");
const avNameEl = document.getElementById("av-name");
const avStateLbl = document.getElementById("av-state-lbl");
const avEqBars = document.querySelectorAll("#av-eq span");

let avAudioCtx = null;
let avAnalyser = null;
let avDataArr = null;

function ensureVoiceAnalyser() {
  if (avAnalyser) {
    if (avAudioCtx && avAudioCtx.state === "suspended") avAudioCtx.resume().catch(() => {});
    return;
  }
  try {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return;
    avAudioCtx = new AudioCtx();
    const src = avAudioCtx.createMediaElementSource(voiceAudio);
    avAnalyser = avAudioCtx.createAnalyser();
    avAnalyser.fftSize = 64;
    src.connect(avAnalyser);
    avAnalyser.connect(avAudioCtx.destination);
    avDataArr = new Uint8Array(avAnalyser.frequencyBinCount);
  } catch (_) {}
}

function updateAvatarAppearance(voiceKey) {
  if (!avNameEl) return;
  const names = {
    es_mx_mujer: "QDoc · Voz MX (M)",
    es_mx_hombre: "QDoc · Voz MX (H)",
    es_es_mujer: "QDoc · Voz ES",
    en_us_mujer: "QDoc · Voice EN",
  };
  avNameEl.textContent = names[voiceKey] || "QDoc · Lector 3D";
}

function animateAvatarFrame(isPlaying) {
  if (!avWrap || !avImgTalk) return;
  if (!isPlaying) {
    avImgTalk.style.opacity = "0";
    avWrap.style.transform = "scale(1) rotate(0deg)";
    avEqBars.forEach((bar) => (bar.style.height = "3px"));
    if (avCard) avCard.classList.remove("reading");
    if (avStateLbl) avStateLbl.textContent = "En pausa";
    return;
  }

  if (avCard) avCard.classList.add("reading");
  if (avStateLbl) avStateLbl.textContent = "Leyendo libro...";

  const now = performance.now() / 1000;
  let energy = 0.35 + 0.45 * Math.abs(Math.sin(now * 10));
  if (avAnalyser && avDataArr) {
    avAnalyser.getByteFrequencyData(avDataArr);
    let sum = 0;
    for (let i = 1; i < 12; i++) sum += avDataArr[i];
    energy = Math.min(1, sum / (11 * 110));
  }

  // Smooth real-time lip-sync crossfade between closed & open 3D mascot mouth
  const talkOpacity = energy > 0.16 ? Math.min(1, (energy - 0.12) * 1.9) : 0;
  avImgTalk.style.opacity = talkOpacity.toFixed(2);

  // Subtle expressive 3D breathing + gentle reading tilt
  const tilt = (Math.sin(now * 2.4) * 2.2).toFixed(2);
  const scale = (1.0 + energy * 0.035).toFixed(3);
  avWrap.style.transform = `scale(${scale}) rotate(${tilt}deg)`;

  // Equalizer bars
  avEqBars.forEach((bar, i) => {
    const h = Math.max(3, Math.min(12, Math.round(3 + energy * (7 + (i % 2) * 4) * (0.7 + 0.3 * Math.sin(now * 14 + i)))));
    bar.style.height = `${h}px`;
  });
}

voiceInput.addEventListener("change", (e) => {
  voiceFile = e.target.files?.[0] || null;
  e.target.value = "";
  if (voiceFile) {
    voiceFilename.textContent = `${voiceFile.name} (${formatBytes(voiceFile.size)})`;
    btnRunVoice.disabled = false;
  }
});

function renderVoicePageByIdx(idx) {
  if (!voiceReader.docId || !voiceReader.pages.length) return;
  const clampedIdx = Math.max(0, Math.min(voiceReader.pages.length - 1, idx));
  voiceReader.currentPageIdx = clampedIdx;
  const pInfo = voiceReader.pages[clampedIdx];
  const pageNum = pInfo.page;

  const maxW = Math.min(760, window.innerWidth - 80);
  const baseScale = Math.min(1.35, maxW / Math.max(1, pInfo.width));
  const scale = baseScale * voiceReader.zoomMult;
  voiceReader.scale = scale;

  voiceBookStage.style.width = `${Math.round(pInfo.width * scale)}px`;
  voiceBookStage.style.height = `${Math.round(pInfo.height * scale)}px`;
  voicePageImg.src = `/api/doc/${voiceReader.docId}/page/${pageNum}/image?dpi=150`;
  voicePageLabel.textContent = `Pág. ${pageNum} (${clampedIdx + 1}/${voiceReader.pages.length})`;
  btnVPagePrev.disabled = clampedIdx <= 0;
  btnVPageNext.disabled = clampedIdx >= voiceReader.pages.length - 1;

  voiceHighlightLayer.innerHTML = "";
  voiceWordHlEl = document.createElement("div");
  voiceWordHlEl.className = "voice-word-hl hidden";
  voiceHighlightLayer.appendChild(voiceWordHlEl);

  voiceReader.segments.forEach((seg, sIdx) => {
    if (seg.page !== pageNum) return;
    const box = document.createElement("div");
    box.className = "voice-seg-box" + (sIdx === voiceReader.activeIdx ? " speaking" : "");
    box.dataset.idx = String(sIdx);
    const pad = 2.0;
    box.style.left = `${(seg.x0 - pad) * scale}px`;
    box.style.top = `${(seg.y0 - pad) * scale}px`;
    box.style.width = `${Math.max(14, (seg.x1 - seg.x0 + pad * 2) * scale)}px`;
    box.style.height = `${Math.max(12, (seg.y1 - seg.y0 + pad * 2) * scale)}px`;
    box.title = "Clic para escuchar desde esta línea";
    box.addEventListener("click", () => {
      voiceAudio.currentTime = seg.start;
      voiceAudio.play().catch(() => {});
      syncVoiceHighlight();
    });
    voiceHighlightLayer.appendChild(box);
  });
}

function syncVoiceHighlight() {
  if (!voiceReader.segments.length) return;
  const t = voiceAudio.currentTime;

  let foundIdx = -1;
  for (let i = 0; i < voiceReader.segments.length; i++) {
    const s = voiceReader.segments[i];
    if (t >= s.start - 0.05 && t <= s.end + 0.12) {
      foundIdx = i;
      break;
    }
    if (t >= s.start) foundIdx = i;
  }

  if (foundIdx >= 0) {
    const seg = voiceReader.segments[foundIdx];
    if (foundIdx !== voiceReader.activeIdx) {
      voiceReader.activeIdx = foundIdx;
      voiceCaptionBar.textContent = seg.text;

      const targetPageIdx = voiceReader.pages.findIndex((p) => p.page === seg.page);
      if (targetPageIdx >= 0 && targetPageIdx !== voiceReader.currentPageIdx) {
        renderVoicePageByIdx(targetPageIdx);
      }

      voiceHighlightLayer.querySelectorAll(".voice-seg-box").forEach((el) => {
        const isCur = Number(el.dataset.idx) === foundIdx;
        el.classList.toggle("speaking", isCur);
        if (isCur && voiceReader.autoFollow && Date.now() > voiceReader.manualScrollUntil) {
          el.scrollIntoView({ behavior: "smooth", block: "nearest" });
        }
      });
    }

    // Word-by-word highlight inside the active line
    const words = seg.words || [];
    if (words.length && voiceWordHlEl && voiceReader.pages[voiceReader.currentPageIdx]?.page === seg.page) {
      let wIdx = 0;
      for (let j = 0; j < words.length; j++) {
        if (t >= words[j].start - 0.03) wIdx = j;
        else break;
      }
      const w = words[wIdx];
      const sc = voiceReader.scale;
      voiceWordHlEl.classList.remove("hidden");
      voiceWordHlEl.style.left = `${(w.x0 - 1.5) * sc}px`;
      voiceWordHlEl.style.top = `${(w.y0 - 1.5) * sc}px`;
      voiceWordHlEl.style.width = `${Math.max(10, (w.x1 - w.x0 + 3) * sc)}px`;
      voiceWordHlEl.style.height = `${Math.max(10, (w.y1 - w.y0 + 3) * sc)}px`;
    }
  }
}

function voiceTick() {
  if (!voiceAudio.paused && !voiceAudio.ended) {
    syncVoiceHighlight();
    animateAvatarFrame(true);
    voiceReader.rafId = requestAnimationFrame(voiceTick);
  } else {
    animateAvatarFrame(false);
  }
}

voiceAudio.addEventListener("play", () => {
  ensureVoiceAnalyser();
  cancelAnimationFrame(voiceReader.rafId);
  voiceTick();
});
voiceAudio.addEventListener("timeupdate", syncVoiceHighlight);
voiceAudio.addEventListener("seeked", syncVoiceHighlight);
voiceAudio.addEventListener("pause", () => {
  cancelAnimationFrame(voiceReader.rafId);
  animateAvatarFrame(false);
});
voiceAudio.addEventListener("ended", () => {
  cancelAnimationFrame(voiceReader.rafId);
  animateAvatarFrame(false);
});

btnVPagePrev.addEventListener("click", () => renderVoicePageByIdx(voiceReader.currentPageIdx - 1));
btnVPageNext.addEventListener("click", () => renderVoicePageByIdx(voiceReader.currentPageIdx + 1));

btnRunVoice.addEventListener("click", async () => {
  if (!voiceFile) return;
  setBusy(true, "Abriendo libro y sincronizando voz palabra por palabra...");
  try {
    const fd = new FormData();
    fd.append("file", voiceFile);
    fd.append("voice", document.getElementById("voice-speaker").value);
    fd.append("rate", document.getElementById("voice-rate").value);
    fd.append("use_ocr", document.getElementById("voice-use-ocr").checked ? "true" : "false");
    fd.append("start_page", voiceStartPageInput.value || "1");
    fd.append("end_page", voiceEndPageInput.value || "10");
    const res = await fetch("/api/tools/pdf-to-audio-reader", { method: "POST", body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "No se pudo generar la lectura");
    }
    const data = await res.json();
    voiceReader.docId = data.doc_id;
    voiceReader.filename = data.filename;
    voiceReader.audioUrl = data.audio_url;
    voiceReader.pages = data.pages || [];
    voiceReader.segments = data.segments || [];
    voiceReader.activeIdx = -1;
    voiceReader.zoomMult = 1.0;

    voiceAudio.src = data.audio_url;
    updateAvatarAppearance(document.getElementById("voice-speaker").value);
    animateAvatarFrame(false);
    voiceReaderPanel.classList.remove("hidden");
    renderVoicePageByIdx(0);
    voiceReaderPanel.scrollIntoView({ behavior: "smooth", block: "start" });
    voiceAudio.play().catch(() => {});
    showToast(`¡Libro abierto! Leyendo ${voiceReader.pages.length} pág. (de ${data.total_pdf_pages}) palabra por palabra.`);
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

btnDownloadMp3.addEventListener("click", () => {
  if (!voiceReader.audioUrl) return;
  const a = document.createElement("a");
  a.href = voiceReader.audioUrl;
  a.download = (voiceReader.filename || "libro").replace(/\.pdf$/i, "") + "_audio.mp3";
  document.body.appendChild(a);
  a.click();
  a.remove();
});

// ==================== TOOL: RESUMIR PDF ====================
let sumFile = null;
let lastSummaryText = "";
const sumInput = document.getElementById("sum-input");
const sumFilename = document.getElementById("sum-filename");
const btnRunSum = document.getElementById("btn-run-sum");
const sumOutput = document.getElementById("sum-output");
const sumStats = document.getElementById("sum-stats");
const sumList = document.getElementById("sum-list");

sumInput.addEventListener("change", (e) => {
  sumFile = e.target.files?.[0] || null;
  e.target.value = "";
  sumOutput.classList.add("hidden");
  if (sumFile) {
    sumFilename.textContent = `${sumFile.name} (${formatBytes(sumFile.size)})`;
    btnRunSum.disabled = false;
  }
});

btnRunSum.addEventListener("click", async () => {
  if (!sumFile) return;
  setBusy(true, "Analizando PDF y extrayendo puntos clave...");
  try {
    const fd = new FormData();
    fd.append("file", sumFile);
    fd.append("num_points", document.getElementById("sum-points").value);
    fd.append("use_ocr", document.getElementById("sum-use-ocr").checked ? "true" : "false");
    const res = await fetch("/api/tools/summarize", { method: "POST", body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "No se pudo resumir el PDF");
    }
    const data = await res.json();
    sumStats.textContent = `${data.word_count} palabras analizadas · Lectura estimada: ${data.reading_minutes} min`;
    sumList.innerHTML = "";
    const pts = data.points || [];
    pts.forEach((pt) => {
      const li = document.createElement("li");
      li.textContent = pt;
      sumList.appendChild(li);
    });
    lastSummaryText = pts.map((p) => `• ${p}`).join("\n");
    sumOutput.classList.remove("hidden");
    showToast("¡Resumen generado!");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

document.getElementById("btn-copy-sum").addEventListener("click", () => {
  if (!lastSummaryText) return;
  navigator.clipboard?.writeText(lastSummaryText).then(() => showToast("Resumen copiado al portapapeles"));
});

// ==================== TOOL: TRADUCIR PDF ====================
let trFile = null;
let lastTrDownloadUrl = "";
let lastTrFilename = "traducido.docx";
const trInput = document.getElementById("tr-input");
const trFilename = document.getElementById("tr-filename");
const btnRunTr = document.getElementById("btn-run-tr");
const trOutput = document.getElementById("tr-output");
const trPreview = document.getElementById("tr-preview");

trInput.addEventListener("change", (e) => {
  trFile = e.target.files?.[0] || null;
  e.target.value = "";
  trOutput.classList.add("hidden");
  if (trFile) {
    trFilename.textContent = `${trFile.name} (${formatBytes(trFile.size)})`;
    btnRunTr.disabled = false;
  }
});

btnRunTr.addEventListener("click", async () => {
  if (!trFile) return;
  setBusy(true, "Traduciendo documento... (puede tardar unos segundos)");
  try {
    const fd = new FormData();
    fd.append("file", trFile);
    fd.append("target_lang", document.getElementById("tr-lang").value);
    fd.append("use_ocr", document.getElementById("tr-use-ocr").checked ? "true" : "false");
    const res = await fetch("/api/tools/translate", { method: "POST", body: fd });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail || "No se pudo traducir el PDF");
    }
    const data = await res.json();
    trPreview.value = data.translated_text || "";
    lastTrDownloadUrl = data.download_url || "";
    lastTrFilename = data.filename || "traducido.docx";
    trOutput.classList.remove("hidden");
    showToast("¡Traducción lista! Puedes copiarla o descargarla en Word.");
  } catch (err) {
    showToast(`Error: ${err.message}`);
  } finally {
    setBusy(false);
  }
});

document.getElementById("btn-copy-tr").addEventListener("click", () => {
  if (!trPreview.value) return;
  navigator.clipboard?.writeText(trPreview.value).then(() => showToast("Traducción copiada al portapapeles"));
});

document.getElementById("btn-dl-tr").addEventListener("click", () => {
  if (!lastTrDownloadUrl) return;
  const a = document.createElement("a");
  a.href = lastTrDownloadUrl;
  a.download = lastTrFilename;
  document.body.appendChild(a);
  a.click();
  a.remove();
});

// ==================== RELOJ CUENTA REGRESIVA AÑO NUEVO 2027 ====================
(function initNewYearCountdown() {
  const banner = document.getElementById("ny-banner");
  const titleEl = document.getElementById("ny-title");
  const clockEl = document.getElementById("ny-clock");
  const dEl = document.getElementById("ny-days");
  const hEl = document.getElementById("ny-hours");
  const mEl = document.getElementById("ny-mins");
  const sEl = document.getElementById("ny-secs");
  const closeBtn = document.getElementById("ny-close");
  const confCanvas = document.getElementById("ny-confetti");
  if (!banner || !dEl) return;

  closeBtn?.addEventListener("click", () => banner.classList.add("hidden"));

  const target = new Date(2027, 0, 1, 0, 0, 0).getTime();
  let celebrated = false;

  function launchConfetti() {
    if (!confCanvas) return;
    confCanvas.classList.remove("hidden");
    confCanvas.width = window.innerWidth;
    confCanvas.height = window.innerHeight;
    const ctx = confCanvas.getContext("2d");
    const colors = ["#4f46e5", "#06b6d4", "#f59e0b", "#10b981", "#f43f5e", "#a855f7"];
    const pieces = Array.from({ length: 140 }, () => ({
      x: Math.random() * confCanvas.width,
      y: -20 - Math.random() * confCanvas.height * 0.6,
      w: 7 + Math.random() * 7,
      h: 4 + Math.random() * 5,
      vy: 2.5 + Math.random() * 4.5,
      vx: (Math.random() - 0.5) * 3,
      rot: Math.random() * Math.PI * 2,
      vrot: (Math.random() - 0.5) * 0.2,
      col: colors[Math.floor(Math.random() * colors.length)],
    }));

    const start = performance.now();
    function step(now) {
      ctx.clearRect(0, 0, confCanvas.width, confCanvas.height);
      pieces.forEach((p) => {
        p.x += p.vx;
        p.y += p.vy;
        p.rot += p.vrot;
        ctx.save();
        ctx.translate(p.x, p.y);
        ctx.rotate(p.rot);
        ctx.fillStyle = p.col;
        ctx.fillRect(-p.w / 2, -p.h / 2, p.w, p.h);
        ctx.restore();
      });
      if (now - start < 7000) requestAnimationFrame(step);
      else confCanvas.classList.add("hidden");
    }
    requestAnimationFrame(step);
  }

  function tick() {
    const diff = target - Date.now();
    if (diff <= 0) {
      titleEl.textContent = "🎉 ¡FELIZ AÑO NUEVO 2027! 🥂✨ Gracias por usar QDoc";
      clockEl.classList.add("hidden");
      if (!celebrated) {
        celebrated = true;
        launchConfetti();
      }
      return;
    }
    const secTotal = Math.floor(diff / 1000);
    const days = Math.floor(secTotal / 86400);
    const hours = Math.floor((secTotal % 86400) / 3600);
    const mins = Math.floor((secTotal % 3600) / 60);
    const secs = secTotal % 60;

    dEl.textContent = String(days).padStart(2, "0");
    hEl.textContent = String(hours).padStart(2, "0");
    mEl.textContent = String(mins).padStart(2, "0");
    sEl.textContent = String(secs).padStart(2, "0");
  }

  tick();
  setInterval(tick, 1000);
})();
