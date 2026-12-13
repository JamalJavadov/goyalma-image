/* GöyAlma Image interface */
"use strict";

const qs = new URLSearchParams(location.search);
const TOKEN = (location.hash || "").slice(1) || sessionStorage.getItem("t") || "";
sessionStorage.setItem("t", TOKEN);
if (location.hash) history.replaceState(null, "", location.pathname + location.search);
const PLATFORM = qs.get("platform") || (navigator.platform.toLowerCase().includes("mac") ? "mac" : "win");
document.documentElement.classList.add("platform-" + PLATFORM);
const MOD = PLATFORM === "mac" ? "⌘" : "Ctrl";

const $ = (id) => document.getElementById(id);
const el = (tag, cls, html) => { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; };
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const api = {
  async get(path) {
    const r = await fetch(path, { headers: { "X-Token": TOKEN }, cache: "no-store" });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw apiError(r, j);
    return j;
  },
  async post(path, body) {
    const r = await fetch(path, { method: "POST", cache: "no-store",
      headers: { "X-Token": TOKEN, "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw apiError(r, j);
    return j;
  },
};
function apiError(r, j) {
  const e = new Error(j.error || r.statusText);
  e.status = r.status; e.gone = !!j.gone || r.status === 410;
  return e;
}
const imgUrl = (item, name, download) =>
  `/api/image?item=${encodeURIComponent(item)}&name=${encodeURIComponent(name)}&t=${encodeURIComponent(TOKEN)}${download ? "&download=1" : ""}`;

const MODES = [
  { id: "high", name: "Yüksək keyfiyyət", desc: "Ən çox detal" },
  { id: "normal", name: "Normal", desc: "Keyfiyyət və sürət balansı" },
  { id: "fast", name: "Sürətli", desc: "Ən tez nəticə, kiçik ölçü" },
];
const modeName = (id) => (MODES.find((m) => m.id === id) || MODES[1]).name;
const IDEAS = [
  "Winter evening on Baku boulevard, illuminated Maiden Tower, light snow falling, cinematic photograph, warm lantern light",
  "A cozy reading nook by a rainy window, warm lamp light, plants, soft morning haze, photorealistic, 35mm",
  "Stained-glass shebeke windows of the Shaki Khan's Palace, sunlight passing through coloured glass, detailed architecture photo",
  "Futuristic electric car parked on a mountain road at sunrise, dramatic clouds, glossy reflections, product photography",
  "A little white cat sleeping on a red Azerbaijani carpet, soft window light, close-up, detailed fur",
  "A minimalist poster of a blue apple on a deep navy background, soft studio light, high detail, clean composition",
  "Sunset over the Caspian Sea, a small wooden boat, calm waves, golden light, wide landscape photograph",
  "Isometric 3D illustration of a tiny modern office on a floating island, pastel colors, soft shadows",
];

let state = null, settings = null, items = [], selected = null; // selected = {item, name}
let pollTimer = null, saveTimer = null, lastHistoryRev = null, lastJob = null, lastPreviewRev = -1, ideaIx = 0;

/* ------------------------------------------------------------ helpers */
let toastTimer;
function toast(msg, isError) {
  const t = $("toast");
  t.textContent = msg; t.className = "toast" + (isError ? " error" : "");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.add("hidden"), isError ? 6000 : 3200);
}
const fmtEta = (s) => {
  if (s == null) return "";
  if (s < 60) return `≈ ${Math.max(5, Math.round(s / 5) * 5)} san. qalıb`;
  const m = Math.round(s / 60);
  return `≈ ${m} dəq. qalıb`;
};
const fmtDur = (s) => {
  if (s == null || !isFinite(s)) return "";
  if (s < 60) return `≈ ${Math.max(5, Math.round(s / 5) * 5)} san`;
  const m = Math.floor(s / 60), r = Math.round((s - m * 60) / 10) * 10;
  return r && r < 60 ? `≈ ${m} dəq ${r} san` : `≈ ${r >= 60 ? m + 1 : m} dəq`;
};
const fmtGB = (b) => `${(b / 1e9).toFixed(1)} GB`;
const fmtDate = (s) => {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T_](\d{2}):?(\d{2})/.exec(s || "");
  return m ? `${m[3]}.${m[2]}.${m[1]} ${m[4]}:${m[5]}` : "";
};
const show = (id, on) => $(id).classList.toggle("hidden", !on);
const running = () => !!(state && state.job && state.job.status === "running");

/* ------------------------------------------------------------ state loop */
async function refresh() {
  try {
    state = await api.get("/api/state");
  } catch (e) {
    clearTimeout(pollTimer); pollTimer = setTimeout(refresh, 1500); return;
  }
  if (!settings) {
    settings = state.settings;
    $("prompt").value = settings.draft || "";
    $("seed").value = settings.seed >= 0 ? settings.seed : "";
    $("countVal").textContent = settings.count || 1;
    $("charCount").textContent = $("prompt").value.length;
    checkLang();
  }
  $("app").classList.remove("booting");
  renderChrome();
  const setup = state.setup;
  const welcome = state.welcome;
  const inSetup = !state.ready || setup.state === "running" || (setup.state === "failed" && !state.ready);
  if (inSetup) {
    show("setupView", true); show("welcomeView", false); show("studioView", false);
    renderSetup();
  } else if (welcome.state === "done" && !welcome.acknowledged) {
    show("setupView", false); show("welcomeView", true); show("studioView", false);
    renderWelcome();
  } else {
    show("setupView", false); show("welcomeView", false); show("studioView", true);
    renderStudio();
    if (state.history_rev !== lastHistoryRev) await loadHistory();
  }
  const fast = setup.state === "running" || running();
  clearTimeout(pollTimer); pollTimer = setTimeout(refresh, fast ? 500 : 2000);
}

function renderChrome() {
  const hw = state.hardware;
  const chip = $("deviceChip");
  chip.classList.toggle("ready", state.ready && !running());
  chip.classList.toggle("busy", running() || state.setup.state === "running");
  $("deviceText").textContent = hw.accelerator_label || "Bu kompüter";
  if (state.update) {
    show("updateBanner", true);
    $("updateText").textContent = `Yeni versiya var: ${state.update.version}. ${state.update.notes || ""}`;
  } else show("updateBanner", false);
}

/* ------------------------------------------------------------ setup */
function renderSetup() {
  const hw = state.hardware, s = state.setup;
  const grid = $("hwGrid");
  const pkgTotal = s.model_total;
  grid.innerHTML = "";
  [["Sistem", `${hw.os} ${hw.os_version || ""}`.trim()], ["Şəkil çəkən", hw.accelerator_label],
   ["Yaddaş (RAM)", hw.ram_gb ? `${hw.ram_gb} GB` : "—"], ["Boş disk", `${hw.free_disk_gb} GB`]].forEach(([k, v]) => {
    const d = el("div", "hw"); d.append(el("div", "k", esc(k)), el("div", "v", esc(v))); d.title = v; grid.append(d);
  });
  const warn = [];
  if (!hw.supported) warn.push(hw.unsupported_reason);
  if (hw.accelerator === "cpu") warn.push("Bu kompüterdə uyğun ekran kartı tapılmadı, şəkillər prosessorda çəkiləcək. İşləyəcək, amma bir şəkil bir neçə dəqiqə çəkə bilər.");
  if (hw.low_ram) warn.push("Kompüterin yaddaşı azdır (8 GB-dan az). Proqram işləyəcək, amma «Sürətli» rejim tövsiyə olunur.");
  $("hwWarn").textContent = warn.join("\n\n"); show("hwWarn", warn.length > 0);

  const pct = Math.round(s.overall * 100);
  $("overallPct").textContent = `${pct}%`;
  $("overallFill").style.width = `${pct}%`;
  $("overallLabel").textContent = { idle: "Quraşdırmaya hazırdır", running: "Quraşdırılır…", done: "Hazırdır",
    failed: "Quraşdırma alınmadı", cancelled: "Dayandırıldı" }[s.state] || "";
  let sub = `Yüklənəcək: şəkil modeli ≈${fmtGB(pkgTotal)}. Sürətli internet ilə adətən 10–30 dəqiqə. Bağlantı kəsilsə, yükləmə qaldığı yerdən davam edir.`;
  if (s.state === "running" && s.eta_seconds != null) sub = `Model yüklənir · ${fmtEta(s.eta_seconds)}`;
  $("overallSub").textContent = sub;

  const list = $("steps");
  list.innerHTML = "";
  s.steps.forEach((st) => {
    const li = el("li", `step ${st.status}`);
    const showBar = st.status === "running" && st.progress > 0 && st.progress < 1;
    li.innerHTML = `<span class="icon"></span><div><div class="t">${esc(st.title)}</div>` +
      `${st.detail ? `<div class="d">${esc(st.detail)}</div>` : ""}` +
      `${showBar ? `<div class="bar"><div class="fill" style="width:${Math.round(st.progress * 100)}%"></div></div>` : ""}</div>` +
      `<span class="pct">${st.status === "running" && st.progress > 0 ? Math.round(st.progress * 100) + "%" : ""}</span>`;
    list.append(li);
  });
  $("setupError").textContent = s.error || ""; show("setupError", !!s.error);
  const busy = s.state === "running";
  show("setupCancel", busy);
  show("setupStart", !busy);
  $("setupStart").disabled = !hw.supported;
  $("setupStart").textContent = s.state === "failed" || s.state === "cancelled" ? "Yenidən cəhd et" :
    (s.model_bytes > 0 ? "Davam et" : "Quraşdırmanı başlat");
}

/* ------------------------------------------------------------ first image */
let welcomeShown = false;
function renderWelcome() {
  const w = state.welcome;
  if (!welcomeShown) {
    $("welcomeImg").src = `/api/welcome-image?t=${encodeURIComponent(TOKEN)}&r=${Date.now()}`;
    welcomeShown = true;
  }
  $("welcomeLead").textContent = `Proqram bu şəkli kompüterinizdə ${fmtDur(w.seconds)} ərzində çəkdi (model yaddaşa ilk dəfə yükləndi). ` +
    "Növbəti şəkillər daha tez alınır.";
  const est = state.perf.estimates[w.recommended]["1:1"];
  $("welcomeRec").textContent = `Bu kompüter üçün tövsiyə olunan rejim: «${modeName(w.recommended)}». ` +
    `Bir şəkil təxminən ${fmtDur(est)} çəkəcək.`;
}

/* ------------------------------------------------------------ studio */
function renderStudio() {
  const job = state.job;
  // aspect + mode pickers
  const aspects = $("aspects");
  if (!aspects.childElementCount) {
    state.aspects.forEach((a) => {
      const [x, y] = a.split(":").map(Number);
      const k = 18 / Math.max(x, y);
      const b = el("button", "aspect", `<i style="width:${Math.round(x * k)}px;height:${Math.round(y * k)}px"></i>${a}`);
      b.dataset.a = a;
      b.onclick = () => { settings.aspect = a; saveSettings(); renderStudio(); };
      aspects.append(b);
    });
  }
  [...aspects.children].forEach((b) => b.classList.toggle("on", b.dataset.a === settings.aspect));
  const modes = $("modes");
  modes.innerHTML = "";
  MODES.forEach((m) => {
    const [w, h] = state.modes[m.id].sides[settings.aspect];
    const est = state.perf.estimates[m.id][settings.aspect];
    const b = el("button", "mode" + (settings.quality === m.id ? " on" : ""));
    b.innerHTML = `<div class="mode-name">${m.name}${state.perf.recommended === m.id ? ' <span class="badge">Tövsiyə</span>' : ""}</div>` +
      `<div class="mode-eta">${fmtDur(est)}</div><div class="mode-desc">${w}×${h} · ${m.desc}</div>`;
    b.onclick = () => { settings.quality = m.id; saveSettings(); renderStudio(); };
    modes.append(b);
  });

  const isRunning = running();
  show("generateBtn", !isRunning); show("cancelBtn", isRunning);
  $("prompt").disabled = false;
  const count = settings.count || 1;
  const est = state.perf.estimates[settings.quality][settings.aspect] * count +
    (state.engine.loaded ? 0 : 20);
  $("goHint").textContent = isRunning ? "" : `${count > 1 ? count + " şəkil · " : ""}${fmtDur(est)}` +
    (state.engine.loaded ? "" : " (ilk şəkil modeli yaddaşa yükləyir)");
  $("shortcut").textContent = `${MOD} + Enter`;

  // progress / preview on the stage
  if (job && job.status === "running") {
    show("stageProgress", true); show("stageError", false); show("stageEmpty", false);
    $("spStage").textContent = job.stage;
    $("spEta").textContent = job.eta_seconds != null ? fmtEta(job.eta_seconds) : "";
    $("spFill").style.width = `${Math.round(job.progress * 100)}%`;
    if (job.preview_rev !== lastPreviewRev && job.preview_rev > 0) {
      lastPreviewRev = job.preview_rev;
      const img = $("stageImg");
      const pre = new Image();
      pre.onload = () => { img.src = pre.src; img.classList.add("preview"); show("stageImg", true); };
      pre.src = `/api/preview?t=${encodeURIComponent(TOKEN)}&r=${job.preview_rev}`;
    }
    show("detail", false);
  } else {
    show("stageProgress", false);
  }
  if (job && lastJob && lastJob.status === "running" && job.status !== "running") jobFinished(job);
  lastJob = job;
}

function jobFinished(job) {
  lastPreviewRev = -1;
  $("stageImg").classList.remove("preview");
  if (job.status === "done") {
    selected = { item: job.id, name: (job.images && job.images[0]) || "image-1.png" };
    lastHistoryRev = null;
  } else if (job.status === "failed") {
    $("stageError").textContent = job.error || "Şəkil çəkilmədi.";
    show("stageError", true);
    if (!selected) { show("stageImg", false); show("stageEmpty", true); }
    else showSelected();
  } else if (job.status === "cancelled") {
    toast("Dayandırıldı");
    if (job.images && job.images.length) { selected = { item: job.id, name: job.images[0] }; lastHistoryRev = null; }
    else if (selected) showSelected(); else { show("stageImg", false); show("stageEmpty", true); }
  }
}

async function loadHistory() {
  try {
    const r = await api.get("/api/history");
    items = r.items;
    lastHistoryRev = state.history_rev;
  } catch (e) { return; }
  if (selected && !items.some((i) => i.id === selected.item && i.images.includes(selected.name))) selected = null;
  if (!selected && items.length && !running()) selected = { item: items[0].id, name: items[0].images[0] };
  renderGallery();
  if (!running()) showSelected();
}

function renderGallery() {
  const g = $("gallery");
  g.innerHTML = "";
  let n = 0;
  items.forEach((it) => it.images.forEach((name) => {
    n++;
    const b = el("button", "thumb");
    b.style.setProperty("--ar", it.width && it.height ? `${it.width} / ${it.height}` : "1");
    b.title = it.prompt;
    const img = el("img"); img.loading = "lazy"; img.alt = ""; img.src = imgUrl(it.id, name);
    b.append(img);
    b.classList.toggle("on", !!selected && selected.item === it.id && selected.name === name);
    b.onclick = () => { selected = { item: it.id, name }; show("stageError", false); renderGallery(); showSelected(); };
    g.append(b);
  }));
  if (!n) g.append(el("div", "empty", "Çəkdiyiniz şəkillər burada görünəcək. Hamısı «Sənədlər» qovluğunda saxlanılır."));
  $("galleryCount").textContent = n ? `${n} şəkil` : "";
}

function current() {
  if (!selected) return null;
  return items.find((i) => i.id === selected.item) || null;
}

function showSelected() {
  const it = current();
  const img = $("stageImg");
  if (!it) {
    if (!running()) { show("stageImg", false); show("stageEmpty", true); }
    show("detail", false);
    return;
  }
  img.classList.remove("preview");
  img.src = imgUrl(it.id, selected.name);
  show("stageImg", true); show("stageEmpty", false);
  $("detailPrompt").textContent = it.prompt;
  const idx = it.images.indexOf(selected.name);
  const seed = it.seeds && it.seeds[idx];
  $("detailMeta").textContent = [fmtDate(it.created), it.width && `${it.width}×${it.height}`, modeName(it.mode),
    seed != null && `toxum ${seed}`, it.seconds && fmtDur(it.seconds / Math.max(1, it.images.length))].filter(Boolean).join(" · ");
  $("dReveal").textContent = PLATFORM === "mac" ? "Finder-də göstər" : "Qovluqda göstər";
  show("detail", true);
}

/* ------------------------------------------------------------ actions */
function saveSettings() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(() => api.post("/api/settings", {
    quality: settings.quality, aspect: settings.aspect, count: settings.count, seed: settings.seed, draft: $("prompt").value,
  }).catch(() => {}), 300);
}

async function generate() {
  if (running()) return;
  const prompt = $("prompt").value.trim();
  if (prompt.length < 3) { toast("Şəkli bir neçə sözlə təsvir edin.", true); $("prompt").focus(); return; }
  const seedText = $("seed").value.trim();
  const seed = /^\d+$/.test(seedText) ? Math.min(+seedText, 2147483646) : -1;
  settings.seed = seed;
  saveSettings();
  show("stageError", false);
  try {
    await api.post("/api/generate", { prompt, quality: settings.quality, aspect: settings.aspect, count: settings.count, seed });
    lastPreviewRev = -1;
    lastJob = { status: "running" };
    await refresh();
  } catch (e) { toast(e.message, true); }
}

function bind() {
  $("setupStart").onclick = () => api.post("/api/setup/start").then(refresh).catch((e) => toast(e.message, true));
  $("setupCancel").onclick = () => api.post("/api/setup/cancel").then(refresh);
  $("logsBtn").onclick = $("aboutLogs").onclick = () => api.post("/api/open-logs");
  $("welcomeGo").onclick = async () => {
    await api.post("/api/welcome/ack");
    settings = null; // reload the recommended mode
    await refresh();
  };
  $("folderBtn").onclick = () => api.post("/api/open-output");
  $("aboutBtn").onclick = () => {
    if (!state) return;
    const hw = state.hardware;
    $("aboutVersion").textContent = state.version;
    $("aboutHw").textContent = `${hw.os} ${hw.os_version || ""} · ${hw.accelerator_label} · RAM ${hw.ram_gb} GB` +
      (state.package ? ` · model: ${state.package}` : "") + (state.engine.variant ? ` · mühərrik: ${state.engine.variant}` : "");
    $("aboutOut").textContent = state.output_dir;
    show("aboutModal", true);
  };
  $("aboutClose").onclick = () => show("aboutModal", false);
  $("aboutModal").onclick = (e) => { if (e.target === $("aboutModal")) show("aboutModal", false); };
  $("aboutSite").onclick = () => api.post("/api/open-url", { url: "https://www.itsgoyalma.com" });
  $("updateBtn").onclick = () => state && state.update && api.post("/api/open-url", { url: state.update.url });

  $("prompt").addEventListener("input", () => { $("charCount").textContent = $("prompt").value.length; checkLang(); saveSettings(); });
  $("prompt").addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); generate(); }
  });
  $("ideaBtn").onclick = () => { $("prompt").value = IDEAS[ideaIx++ % IDEAS.length]; $("charCount").textContent = $("prompt").value.length; checkLang(); saveSettings(); };
  $("clearBtn").onclick = () => { $("prompt").value = ""; $("charCount").textContent = 0; checkLang(); saveSettings(); $("prompt").focus(); };
  $("countMinus").onclick = () => { settings.count = Math.max(1, (settings.count || 1) - 1); $("countVal").textContent = settings.count; saveSettings(); renderStudio(); };
  $("countPlus").onclick = () => { settings.count = Math.min(4, (settings.count || 1) + 1); $("countVal").textContent = settings.count; saveSettings(); renderStudio(); };
  $("seed").addEventListener("input", () => { $("seed").value = $("seed").value.replace(/\D/g, "").slice(0, 10); });
  $("seedRandom").onclick = () => { $("seed").value = ""; settings.seed = -1; saveSettings(); toast("Hər dəfə təsadüfi toxum istifadə olunacaq"); };
  $("generateBtn").onclick = generate;
  $("cancelBtn").onclick = () => api.post("/api/cancel").then(refresh);

  $("dSave").onclick = () => {
    if (!selected) return;
    const a = el("a"); a.href = imgUrl(selected.item, selected.name, true); a.download = ""; document.body.append(a); a.click(); a.remove();
  };
  $("dOpen").onclick = () => selected && api.post("/api/open-image", selected).catch(onGone);
  $("dReveal").onclick = () => selected && api.post("/api/reveal", selected).catch(onGone);
  $("dReuse").onclick = () => {
    const it = current(); if (!it) return;
    $("prompt").value = it.prompt; $("charCount").textContent = it.prompt.length; checkLang();
    if (it.aspect) settings.aspect = it.aspect;
    if (it.mode) settings.quality = it.mode;
    const idx = it.images.indexOf(selected.name);
    if (it.seeds && it.seeds[idx] != null) $("seed").value = it.seeds[idx];
    saveSettings(); renderStudio(); $("prompt").focus();
    toast("Təsvir və parametrlər yerinə qoyuldu");
  };
  $("dDelete").onclick = async () => {
    const it = current(); if (!it) return;
    const many = it.images.length > 1;
    if (!confirm(many ? `Bu dəfə çəkilmiş ${it.images.length} şəklin hamısı kompüterdən silinsin?` : "Bu şəkil kompüterdən silinsin?")) return;
    try { await api.post("/api/delete", { item: it.id }); } catch (e) { toast(e.message, true); }
    selected = null; lastHistoryRev = null; refresh();
  };
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") show("aboutModal", false); });
  setInterval(() => api.post("/api/ping").catch(() => {}), 5000);
  api.post("/api/ping").catch(() => {});
}
const AZ_RE = /[əğışçöüƏĞİŞÇÖÜ]/;
function checkLang() { show("langWarn", AZ_RE.test($("prompt").value)); }
function onGone(e) { if (e.gone) { selected = null; lastHistoryRev = null; refresh(); } toast(e.message, true); }

bind();
refresh();
