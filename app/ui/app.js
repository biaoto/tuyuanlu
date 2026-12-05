/* 图源录 桌面端前端逻辑（对接 pywebview.api） */
const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const pct = (v) => (v == null ? "" : Math.round(v * 100) + "%");

const API = () => window.pywebview.api;

function showErr(msg) {
  const bar = document.getElementById("resultbar");
  if (bar) bar.innerHTML = `<span style="color:#ff8a80">${esc(msg)}</span>`;
  console.error(msg);
}

window.addEventListener("error", (e) => showErr("JS: " + e.message));
window.addEventListener("unhandledrejection", (e) => showErr("REJECT: " + (e.reason && e.reason.message ? e.reason.message : e.reason)));

const S = {
  page: "search",
  scope: "all",
  fmt: "全部",
  minScore: 0.8,
  view: "grid",
  results: [],
  query: null,        // dataURL
  queryPath: null,
  busy: false,
  active: -1,
  state: null,
};

const ICON = {
  open: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M14 4h6v6"/><path d="M20 4 10 14"/><path d="M19 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1h5"/></svg>`,
  folder: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>`,
  copy: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h8"/></svg>`,
  again: `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 4v7h-7"/></svg>`,
};

/* ---------------- 提示 ---------------- */
let tt;
function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(tt);
  tt = setTimeout(() => t.classList.remove("show"), 2000);
}

/* ---------------- 状态 ---------------- */
async function loadState() {
  try {
    const s = await API().state();
    S.state = s;
    renderSidebar(s);
    renderStats(s);
    renderSettings(s);
    API().ui_log(`state ok=${s.ok} vectors=${s.vectors} roots=${s.roots.length}`);
  } catch (e) {
    showErr("state 失败：" + (e && e.message ? e.message : e));
    try { API().ui_log("state FAIL " + e); } catch (_) { /* ignore */ }
  }
}

function renderSidebar(s) {
  const total = (s.ok || 0).toLocaleString();
  let html = `<div class="root-item ${S.scope === "all" ? "on" : ""}" data-scope="all">
      <svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>
      <span class="t">全部索引</span><span class="c">${total}</span></div>`;

  s.roots.forEach((r) => {
    html += `<div class="root-item ${S.scope === r.path ? "on" : ""}" data-scope="${esc(r.path)}" title="${esc(r.path)}">
      <svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>
      <span class="t">${esc(r.label)}</span><span class="c">${(r.indexed || 0).toLocaleString()}</span></div>`;
  });
  $("#rootsNav").innerHTML = html;
  $("#recentNav").innerHTML = "";
  $$(".side-hd").forEach((el) => {
    if (el.textContent.trim().startsWith("最近查询")) el.style.display = "none";
  });

  const cur = S.scope === "all" ? "全部索引" : S.scope;
  $("#scopePill").innerHTML = `范围 <b>${esc(cur)}</b> <span class="cnt">${(s.ok || 0).toLocaleString()}</span>`;
}

function renderStats(s) {
  $("#stText").textContent = `索引就绪 · ${(s.ok || 0).toLocaleString()} 个文件 · ${(s.vectors || 0).toLocaleString()} 条向量`;
  $("#stDot").className = s.pending > 0 ? "dot busy" : "dot";
  $("#footDot").className = s.pending > 0 ? "dot busy" : "dot";
  $("#footText").textContent = s.pending > 0 ? `待建库 ${s.pending.toLocaleString()}` : "索引就绪";
  $("#stClose").textContent = "关闭：" + ({ ask: "每次询问", tray: "最小化到托盘", quit: "直接退出" }[s.close_mode] || "每次询问");

  const rows = document.querySelectorAll(".side-foot .row");
  if (rows.length >= 3) {
    rows[1].innerHTML = `<b>${(s.ok || 0).toLocaleString()}</b> 个文件 · ${(s.vectors || 0).toLocaleString()} 条向量`;
    const mb = (s.db_mb || 0) + (s.vec_mb || 0);
    rows[2].innerHTML = `索引占用 <b>${mb.toFixed(0)} MB</b> · 待建 ${(s.pending || 0).toLocaleString()}`;
  }
}

/* ---------------- 浮动对比窗 ---------------- */
const FP_SIZES = [180, 240, 320, 440];

function ensureFloatPanel() {
  let el = document.getElementById("floatPreview");
  if (el) return el;
  el = document.createElement("div");
  el.id = "floatPreview";
  el.className = "float-preview hidden";
  el.innerHTML = `
    <div class="fp-bar">
      <span class="fp-title">对比</span>
      <button class="fp-size" title="切换大小">⤢</button>
      <button class="fp-close" title="关闭">✕</button>
    </div>
    <div class="fp-body"><img alt="对比图"></div>`;
  document.body.appendChild(el);

  el.querySelector(".fp-close").onclick = () => el.classList.add("hidden");
  el.querySelector(".fp-size").onclick = () => {
    const cur = parseFloat(el.style.width) || FP_SIZES[1];
    const i = Math.max(0, FP_SIZES.indexOf(cur));
    const next = FP_SIZES[(i + 1) % FP_SIZES.length];
    el.style.width = next + "px";
    clampFloat(el);
  };

  // 拖动
  const bar = el.querySelector(".fp-bar");
  let dragging = false, dx = 0, dy = 0;
  bar.addEventListener("pointerdown", (e) => {
    if (e.target.tagName === "BUTTON") return;
    dragging = true;
    bar.setPointerCapture(e.pointerId);
    const r = el.getBoundingClientRect();
    dx = e.clientX - r.left;
    dy = e.clientY - r.top;
    document.body.style.userSelect = "none";
  });
  bar.addEventListener("pointermove", (e) => {
    if (!dragging) return;
    el.style.left = Math.max(0, Math.min(window.innerWidth - el.offsetWidth, e.clientX - dx)) + "px";
    el.style.top = Math.max(0, Math.min(window.innerHeight - 30, e.clientY - dy)) + "px";
  });
  bar.addEventListener("pointerup", (e) => {
    dragging = false;
    try { bar.releasePointerCapture(e.pointerId); } catch (_) { /* ignore */ }
    document.body.style.userSelect = "";
  });
  return el;
}

function clampFloat(el) {
  const maxX = window.innerWidth - el.offsetWidth;
  const maxY = window.innerHeight - el.offsetHeight;
  el.style.left = Math.max(0, Math.min(parseFloat(el.style.left) || 0, maxX)) + "px";
  el.style.top = Math.max(0, Math.min(parseFloat(el.style.top) || 0, maxY)) + "px";
}

function showFloat(src, title) {
  if (!src) return;
  const el = ensureFloatPanel();
  if (!el.style.width) el.style.width = FP_SIZES[1] + "px";
  const img = el.querySelector("img");
  img.src = src;
  el.querySelector(".fp-title").textContent = title || "对比";
  el.classList.remove("hidden");
  if (!el.style.left) {
    el.style.left = Math.max(20, window.innerWidth - 300) + "px";
    el.style.top = "120px";
  }
  clampFloat(el);
}

function toggleFloat(src, title) {
  const el = ensureFloatPanel();
  const img = el.querySelector("img");
  if (!el.classList.contains("hidden") && img.src === src) {
    el.classList.add("hidden");
    return;
  }
  showFloat(src, title);
}

/* ---------------- 搜索 ---------------- */
function showQuery(dataUrl, path) {
  S.query = dataUrl;
  S.queryPath = path || null;
  const el = $("#qslot");
  el.classList.add("filled");
  el.innerHTML = `<img class="art" src="${dataUrl}" style="width:100%;height:100%;object-fit:cover;display:block"><span class="x" id="qclear">✕</span>`;
  $("#qtext").placeholder = "可再补充关键词缩小范围…";
}

function clearQuery() {
  S.query = null;
  S.queryPath = null;
  const el = $("#qslot");
  el.classList.remove("filled");
  el.innerHTML = `<span class="plus">+</span>`;
  $("#qtext").placeholder = "粘贴截图（Ctrl+V），或输入文件名 / 关键词…";
}

async function pasteFromClipboard() {
  const r = await API().grab_clipboard();
  if (r.error) {
    toast(r.error);
    return;
  }
  showQuery(r.url, r.path);
  runImageSearch(r.url);
}

/* 拖入 / 粘贴进来的文件：图片直接搜，PDF/PSD/AI 交给后端取图 */
async function handleFile(file) {
  if (!file) return;
  const isImg = (file.type || "").startsWith("image/")
    || /\.(jpe?g|png|webp|bmp|gif|tiff?)$/i.test(file.name || "");
  const reader = new FileReader();
  reader.onload = async () => {
    const dataUrl = String(reader.result || "");
    if (isImg) {
      showQuery(dataUrl, file.name);
      runImageSearch(dataUrl);
      return;
    }
    S.busy = true;
    renderResults();
    const r = await API().search_upload(file.name, dataUrl, S.scope, S.fmt, 60, S.minScore);
    S.busy = false;
    if (r.error) {
      toast(r.error);
      S.results = [];
      renderResults();
      return;
    }
    showQuery(r.query_url, file.name);
    S.results = r.results || [];
    S.lastMeta = { candidates: r.candidates, ms: r.ms, above: r.above };
    $("#stLat").textContent = `检索 ${r.ms} ms`;
    renderResults();
  };
  reader.readAsDataURL(file);
}

async function runImageSearch(dataUrl) {
  S.busy = true;
  S.active = -1;
  renderResults();
  const t0 = performance.now();
  const r = await API().search_image(dataUrl, S.scope, S.fmt, 60, S.minScore,
    ($("#qtext").value || "").trim());
  S.busy = false;
  if (r.error) {
    toast("搜索失败：" + r.error);
    S.results = [];
    renderResults();
    return;
  }
  S.results = r.results;
  S.lastMeta = { candidates: r.candidates, ms: r.ms, above: r.above,
                 wall: Math.round(performance.now() - t0) };
  $("#stLat").textContent = `检索 ${r.ms} ms`;
  renderResults();
}

async function runTextSearch() {
  const q = $("#qtext").value.trim();
  if (!q) return toast("输入点关键词，或直接粘贴截图");
  S.busy = true;
  renderResults();
  const r = await API().search_text(q, S.scope, S.fmt, 60);
  S.busy = false;
  S.results = r.results || [];
  S.lastMeta = { candidates: r.candidates, ms: 0, text: true };
  renderResults();
}

/* ---------------- 渲染 ---------------- */
function cardHTML(a, i) {
  const cls = a.score == null ? "" : a.score >= 0.86 ? "hi" : a.score >= 0.68 ? "mid" : "";
  const label = a.pages > 1 ? `${a.ext} · P${a.page + 1}` : a.ext;
  const mt = a.match
    ? `<div class="mt"><span class="mk">${esc(a.match.kind)}</span>${esc(a.match.snippet || "")}</div>`
    : "";
  return `<div class="card ${S.active === i ? "active" : ""}" data-i="${i}" title="${esc(a.path)}">
    <div class="media">
      <div class="thumb" data-path="${esc(a.path)}" data-page="${a.page}">
        <div class="ph" style="width:100%;height:100%;background:#12161c"></div>
        ${a.score != null ? `<span class="badge sim ${cls}">${pct(a.score)}</span>` : ""}
        <span class="badge fmt">${esc(label)}</span>
      </div>
      <div class="acts">
        <button data-act="open" title="打开">${ICON.open}</button>
        <button data-act="locate" title="打开所在文件夹">${ICON.folder}</button>
        <button data-act="copy" title="复制路径">${ICON.copy}</button>
        <button data-act="again" title="以此图再搜">${ICON.again}</button>
      </div>
    </div>
    <div class="meta">
      <div class="nm">${esc(a.name)}</div>
      <div class="pth">${esc(a.dir)}</div>
      ${mt}
    </div>
  </div>`;
}

function skeleton() {
  return '<div class="grid">' + Array.from({ length: 12 }, () =>
    `<div class="sk"><div class="s1"></div><div class="s2"></div><div class="s3"></div></div>`).join("") + "</div>";
}

function emptyState() {
  if (!S.query) {
    return `<div class="empty">
      <svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.3">
        <rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="9.5" r="1.8"/><path d="M3 17l5-5 4 4 3-3 6 6"/></svg>
      <div class="big">粘贴一张截图，找回它的源文件</div>
      <div class="sub">Ctrl+V 直接粘贴 · 支持图片、PDF、AI、PSD<br>按相似度排序，帮你把范围缩到几个候选</div>
    </div>`;
  }
  const narrowed = S.scope !== "all" || S.fmt !== "全部";
  const th = Math.round(S.minScore * 100);
  const why = th > 0
    ? `相似度阈值 ${th}% 把结果都滤掉了，试试调低`
    : (narrowed ? "范围或格式筛得太窄，可以放宽条件" : "可能这个位置还没建完索引");
  return `<div class="empty">
    <svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.3">
      <circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/><path d="M8 11h6"/></svg>
    <div class="big">这个范围内没有相近的文件</div>
    <div class="sub">${why}</div>
    ${(narrowed || th > 0) ? '<div style="margin-top:20px"><button class="mini-btn" id="btnWiden">放宽条件再看看</button></div>' : ""}
  </div>`;
}

function renderResults() {
  const box = $("#results");
  box.className = "results" + (S.view === "list" ? " list" : "");
  const bar = $("#resultbar");

  if (S.busy) {
    box.innerHTML = skeleton();
    bar.innerHTML = "<span>检索中…</span>";
    return;
  }
  if (!S.results.length) {
    box.innerHTML = emptyState();
    bar.innerHTML = "";
    return;
  }
  box.innerHTML = `<div class="grid">${S.results.map(cardHTML).join("")}</div>`;
  const m = S.lastMeta || {};
  const cur = S.scope === "all" ? "全部索引" : S.scope;
  const pctTh = Math.round(S.minScore * 100);
  if (m.text) {
    bar.innerHTML = `<span>关键词命中 <b>${S.results.length}</b> 个</span>
      <span style="color:#333a44">·</span><span>${esc(cur)}</span>
      <span style="color:#333a44">·</span><span>候选池 ${(m.candidates || 0).toLocaleString()}</span>
      <div class="r"><span>文件名 / 正文 / 图层名，支持中文子串</span></div>`;
  } else if (m.fused) {
    bar.innerHTML = `<span>图文融合 <b>${S.results.length}</b> 个候选</span>
      <span style="color:#333a44">·</span><span>${esc(cur)}</span>
      <span style="color:#333a44">·</span><span>视觉 60% + 文字 40%</span>
      <div class="r"><span>带「正文/图层」标记的是文字命中</span></div>`;
  } else {
    bar.innerHTML = `<span>找到 <b>${S.results.length}</b> 个候选</span>
      <span style="color:#333a44">·</span><span>${esc(cur)}</span>
      <span style="color:#333a44">·</span><span>相似度 ≥ ${pctTh}%（${(m.above || 0).toLocaleString()} 条达标）</span>
      <span style="color:#333a44">·</span><span>候选池 ${(m.candidates || 0).toLocaleString()}</span>
      <span style="color:#333a44">·</span><span>耗时 ${m.ms || 0} ms</span>
      <div class="r"><span>结果只做排序参考，双击打开确认</span></div>`;
  }
  loadThumbs();
}

function loadThumbs() {
  $$("#results .thumb").forEach(async (el) => {
    const p = el.dataset.path;
    const page = Number(el.dataset.page || 0);
    try {
      const r = await API().thumb(p, page);
      if (r && r.url) {
        const img = new Image();
        img.src = r.url;
        img.style.cssText = "width:100%;height:100%;object-fit:cover;display:block";
        el.insertBefore(img, el.firstChild);
        const ph = el.querySelector(".ph");
        if (ph) ph.remove();
      }
    } catch (e) { /* 忽略单张失败 */ }
  });
}

let scanTimer = null;

/* 文字索引的按钮与状态 */
function renderTextControls(tj, s) {
  const btn = $("#btnTextIndex");
  const el = $("#textIndexState");
  if (!btn || !el) return;
  const st = tj ? tj.state : "idle";
  if (st === "running") {
    btn.textContent = "暂停";
    btn.dataset.act = "pause";
    el.textContent = `建文字索引 ${tj.done.toLocaleString()} / ${tj.total.toLocaleString()} · ${tj.rate} 文件/s`;
  } else if (st === "paused") {
    btn.textContent = "继续";
    btn.dataset.act = "resume";
    el.textContent = `已暂停 · ${tj.done.toLocaleString()} / ${tj.total.toLocaleString()}`;
  } else {
    btn.textContent = "建文字索引";
    btn.dataset.act = "start";
    if (st === "done") el.textContent = `完成 · ${tj.with_text.toLocaleString()} 个文件有文字`;
    else if (st === "error") el.textContent = `出错：${tj.error}`;
    else {
      const done = (s && s.text_docs) || 0;
      const all = (s && s.ok) || 0;
      el.textContent = done === 0 ? "未建立" : `已建 ${done.toLocaleString()} / ${all.toLocaleString()}`;
    }
  }
}

/* 立刻拉一次两个任务的状态 */
async function pollJobs() {
  try {
    const ij = await API().index_status();
    renderScanControls(ij);
    const tj = await API().text_index_status();
    renderTextControls(tj, S.state || {});
    const active = ["running", "paused"].includes(ij.state)
      || ["running", "paused"].includes(tj.state);
    if (active) pollUntilActive();
    else loadState();
  } catch (e) { /* ignore */ }
}

async function pollScan() { await pollJobs(); }

/* 有任务在跑时每 1.5 秒刷新，全部结束就停 */
function pollUntilActive() {
  if (scanTimer) return;
  scanTimer = setInterval(async () => {
    try {
      const ij = await API().index_status();
      renderScanControls(ij);
      const tj = await API().text_index_status();
      renderTextControls(tj, S.state || {});
      const active = ["running", "paused"].includes(ij.state)
        || ["running", "paused"].includes(tj.state);
      if (!active) {
        clearInterval(scanTimer);
        scanTimer = null;
        loadState();
      }
    } catch (e) {
      clearInterval(scanTimer);
      scanTimer = null;
    }
  }, 1500);
}

/* ---------------- 设置页 ---------------- */
/* 把时间戳格式化成"多久以前"（按日历日判断今天/昨天，不是按 24 小时） */
function timeAgo(ts) {
  if (!ts) return "—";
  const t = Number(ts) * 1000;
  const diff = Date.now() / 1000 - Number(ts);
  if (diff < 60) return "刚刚";
  if (diff < 3600) return Math.floor(diff / 60) + " 分钟前";

  const d = new Date(t);
  const hm = String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const yesterday = new Date(today.getTime() - 86400000);
  if (d >= today) return "今天 " + hm;
  if (d >= yesterday) return "昨天 " + hm;
  const md = String(d.getMonth() + 1).padStart(2, "0") + "-" + String(d.getDate()).padStart(2, "0");
  return md + " " + hm;
}

function humanSize(bytes) {
  const n = Number(bytes) || 0;
  if (n <= 0) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let i = 0, v = n;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return (v >= 100 ? Math.round(v) : v.toFixed(1)) + " " + units[i];
}

function renderSettings(s) {
  if (!s) return;
  $("#idxSummary").textContent = `${s.roots.length} 个位置 · ${s.total.toLocaleString()} 个文件 · 已建 ${s.ok.toLocaleString()}`;
  const job = s.index_job || {};
  const running = job.state === "running";
  $("#rootsTable").innerHTML = s.roots.map((r) => {
    // 正在跑的任务：指定了根就只标那一行，全量任务则标还没建完的行
    const isActive = running && (job.root
      ? job.root.toLowerCase() === r.path.toLowerCase()
      : r.indexed < r.files);
    const anim = isActive ? '<span class="scan-anim" title="正在扫描"></span>' : "";
    // 状态改成进度条：只给视觉比例，不写百分比
    const ratio = r.files > 0 ? Math.min(1, r.indexed / r.files) : 0;
    const done = r.files > 0 && r.indexed >= r.files;
    const bar = `<span class="prog ${done ? "done" : ""}" title="已建 ${r.indexed.toLocaleString()} / ${r.files.toLocaleString()} 个文件">`
      + `<i style="width:${(ratio * 100).toFixed(1)}%"></i></span>`;
    return `
    <tr>
      <td class="p">${esc(r.path)}</td>
      <td class="num">${r.files.toLocaleString()}</td>
      <td class="num">${humanSize(r.bytes)}</td>
      <td class="num" title="${r.last_scan ? new Date(r.last_scan * 1000).toLocaleString() : "还没扫描过"}">${timeAgo(r.last_scan)}</td>
      <td class="status-cell">${bar}${anim}</td>
      <td class="ops"><button class="mini-btn" data-scan="${esc(r.path)}">扫描</button><button class="mini-btn danger" data-rm="${esc(r.path)}">移除</button></td>
    </tr>`;
  }).join("");
  $("#selCloseMode").value = s.close_mode || "ask";
  const st = $("#storeStats");
  if (st) {
    st.innerHTML = `
      <div class="row"><span class="k">向量索引</span><span class="v">${s.vectors.toLocaleString()} 条 · ${s.vec_mb} MB</span></div>
      <div class="row"><span class="k">元数据</span><span class="v">${s.db_mb} MB · SQLite</span></div>
      <div class="row"><span class="k">识别模型</span><span class="v">DINOv2 ViT-S/14 · ONNX · 84 MB</span></div>
      <div class="row"><span class="k">版本</span><span class="v">${s.version}</span></div>`;
  }
  const ip = $("#idxPath");
  if (ip && s.index_dir) ip.textContent = s.index_dir;
  syncSettingsControls(s.settings || s, s.roots);
  renderExcludes((s.settings || s).exclude);
  renderScanControls(s.index_job);
  renderTextControls(s.text_job, s);
  syncToggles(s.settings || s);
}

/* 开关与缩放下拉的回填 */
function syncToggles(cfg) {
  const find = (labelText) => Array.from(document.querySelectorAll(".row"))
    .find((r) => (r.querySelector(".k") || {}).textContent === labelText);
  const set = (labelText, v) => {
    const row = find(labelText);
    const cb = row && row.querySelector('input[type="checkbox"]');
    if (cb && cb.checked !== !!v) cb.checked = !!v;
  };
  set("空闲时建库", cfg.idle_index);
  set("开机自启", cfg.autostart);

  const zoomSel = Array.from(document.querySelectorAll("#pageSettings select"))
    .find((s) => s.textContent.includes("跟随系统"));
  if (zoomSel && cfg.ui_scale) {
    const opt = Array.from(zoomSel.options)
      .find((o) => parseInt(o.textContent, 10) === Number(cfg.ui_scale));
    if (opt && zoomSel.selectedIndex !== opt.index) zoomSel.selectedIndex = opt.index;
    const scale = Number(cfg.ui_scale);
    const want = scale === 100 ? "" : String(scale / 100);
    if ((document.body.style.zoom || "") !== want) document.body.style.zoom = want;
  }
}

/* 排除规则：由后端 settings.exclude 驱动 */
function renderExcludes(list) {
  const box = $("#excl");
  if (!box) return;
  const rules = list || [];
  box.innerHTML = rules.map((t) => `
      <span class="tagx">${esc(t)} <span class="x" data-rm="${esc(t)}">✕</span></span>`).join("")
    + `<span class="tagx" style="border-style:dashed;cursor:pointer" id="addExcl">+ 规则</span>`;
}

/* 把后端设置回填到控件上（避免每次打开都回到默认值） */
function optionMinutes(text) {
  const n = parseInt(String(text).replace(/\D/g, ""), 10) || 0;
  if (text.includes("小时")) return n * 60;
  if (text.includes("天")) return n * 1440;
  return n;
}

/* 扫描范围里只要有一块机械盘，量程就按机械盘给（限速是全局限速） */
function effectiveMedia(roots) {
  if (!roots || !roots.length) return "unknown";
  const medias = roots.map((r) => (r.disk && r.disk.media) || "unknown");
  if (medias.includes("hdd")) return "hdd";
  if (medias.includes("ssd")) return "ssd";
  return "unknown";
}

function syncSettingsControls(cfg, roots) {
  const rng = $("#rngSpeed");
  if (rng && cfg.limit_mbps != null) {
    const media = effectiveMedia(roots);
    const isSSD = media === "ssd";
    rng.min = isSSD ? 0 : 10;
    rng.max = isSSD ? 4000 : 300;
    rng.step = isSSD ? 100 : 10;
    rng.value = Math.min(cfg.limit_mbps, Number(rng.max));
    setSpeedLabel(Number(rng.value), media);
  }
  const sel = $("#selInterval");
  if (sel && cfg.interval_min != null) {
    const opt = Array.from(sel.options).find((o) => optionMinutes(o.textContent) === Number(cfg.interval_min));
    if (opt) sel.selectedIndex = opt.index;
  }
}

function setSpeedLabel(v, media) {
  const el = $("#speedText");
  if (!el) return;
  const hint = media === "ssd" ? "SSD · 可不限速" : media === "hdd" ? "机械盘 · 建议 ≤200" : "";
  el.textContent = v === 0 ? "不限速" : `${v} MB/s${hint ? "（" + hint + "）" : ""}`;
}

/* 扫描任务的按钮/进度显示 */
function renderScanControls(job) {
  const btn = $("#btnScanAll");
  if (!btn) return;
  const pause = $("#btnPauseScan");
  const stop = $("#btnStopScan");
  const txt = $("#scanText");
  const st = job ? job.state : "idle";
  const total = (job && job.total) || 0;
  const done = (job && job.done) || 0;
  const active = st === "running" || st === "paused";

  btn.disabled = active;
  if (pause) {
    pause.disabled = !active;
    pause.textContent = st === "paused" ? "继续" : "暂停";
    pause.dataset.act = st === "paused" ? "resume" : "pause";
  }
  if (stop) stop.disabled = !active;

  if (st === "running") {
    if (job.phase === "scan") {
      txt.textContent = `正在扫描目录… 已登记 ${(job.scanned || 0).toLocaleString()} 个文件`;
    } else {
      txt.textContent = `建库中 ${done.toLocaleString()} / ${total.toLocaleString()} · `
        + `${job.rate} 文件/s · ${(job.pages || 0).toLocaleString()} 页`;
    }
  } else if (st === "paused") {
    txt.textContent = `已暂停 · ${done.toLocaleString()} / ${total.toLocaleString()}，点「继续」接着跑`;
  } else if (st === "done") {
    txt.textContent = `扫描完成 · 本次处理 ${done.toLocaleString()} 个文件`;
  } else if (st === "error") {
    txt.textContent = `出错了：${job.error}`;
  } else {
    txt.textContent = "空闲时自动扫描，仅处理变更";
  }
  const dot = $("#stDot");
  if (dot) dot.className = "dot" + (st === "running" ? " busy" : "");
}

/* ---------------- 事件 ---------------- */
function bind() {
  $(".nav").addEventListener("click", (e) => {
    const b = e.target.closest("[data-page]");
    if (!b) return;
    setPage(b.dataset.page);
  });

  $("#rootsNav").addEventListener("click", (e) => {
    const it = e.target.closest("[data-scope]");
    if (!it) return;
    S.scope = it.dataset.scope;
    loadState();
    if (S.query) runImageSearch(S.query);
    else if (S.results.length) renderResults();
  });

  $("#btnPaste").onclick = pasteFromClipboard;
  $("#btnMin").onclick = () => {
    if (window.__isBrowserMode) return toast("浏览器窗口请用系统按钮最小化");
    API().minimize();
  };
  $("#btnClose").onclick = () => {
    const mode = (S.state && S.state.close_mode) || "ask";
    if (mode === "ask") {
      window.showCloseDialog();
      return;
    }
    if (window.__isBrowserMode) {
      S.allowClose = true;
      window.close();
      return;
    }
    API().close_action(mode);
  };

  // 直接点窗口右上角的 ✕（浏览器原生按钮）时的兜底：设成"每次询问"就拦一下
  window.addEventListener("beforeunload", (e) => {
    if (S.allowClose) return;
    const mode = (S.state && S.state.close_mode) || "ask";
    if (mode === "quit") return;
    e.preventDefault();
    e.returnValue = "";
    return "";
  });
  $("#btnSearch").onclick = () => (S.query ? runImageSearch(S.query) : runTextSearch());
  $("#btnClear").onclick = () => {
    clearQuery();
    $("#qtext").value = "";
    S.results = [];
    renderResults();
  };
  $("#qtext").addEventListener("keydown", (e) => {
    if (e.key === "Enter") runTextSearch();
  });
  $("#qslot").onclick = (e) => {
    if (e.target.id === "qclear") {
      $("#btnClear").click();
      return;
    }
    if (S.query) {
      toggleFloat(S.query, "查询图");
      return;
    }
    pasteFromClipboard();
  };

  $("#fmtSeg").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    S.fmt = b.dataset.fmt === "all" ? "全部" : b.dataset.fmt;
    $$("#fmtSeg button").forEach((x) => x.classList.toggle("on", x === b));
    if (S.query) runImageSearch(S.query);
    else if ($("#qtext").value.trim()) runTextSearch();
  });

  // 相似度阈值
  let simTimer;
  const simRange = $("#simRange");
  if (simRange) {
    simRange.value = Math.round(S.minScore * 100);
    $("#simVal").textContent = simRange.value + "%";
    simRange.addEventListener("input", (e) => {
      S.minScore = Number(e.target.value) / 100;
      $("#simVal").textContent = e.target.value + "%";
      clearTimeout(simTimer);
      simTimer = setTimeout(() => {
        if (S.query) runImageSearch(S.query);
      }, 220);
    });
  }

  $("#viewSeg").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    S.view = b.dataset.view;
    $$("#viewSeg button").forEach((x) => x.classList.toggle("on", x === b));
    renderResults();
  });

  $("#results").addEventListener("click", async (e) => {
    if (e.target.id === "btnWiden") {
      S.scope = "all";
      S.fmt = "全部";
      S.minScore = 0;
      const sr = $("#simRange");
      if (sr) { sr.value = 0; $("#simVal").textContent = "0%"; }
      $$("#fmtSeg button").forEach((x) => x.classList.toggle("on", x.dataset.fmt === "all"));
      loadState();
      if (S.query) runImageSearch(S.query);
      return;
    }
    const card = e.target.closest(".card");
    if (!card) return;
    const a = S.results[Number(card.dataset.i)];
    // 点缩略图 → 在浮动窗里放大对比
    if (e.target.closest(".thumb")) {
      const img = card.querySelector(".thumb img");
      if (img && img.src) {
        showFloat(img.src, a.name);
        return;
      }
    }
    const btn = e.target.closest("button");
    if (!btn) {
      toast("双击用默认程序打开：" + a.name);
      return;
    }
    const act = btn.dataset.act;
    if (act === "open") {
      const r = await API().open_file(a.path);
      if (r.error) toast("打开失败：" + r.error);
    } else if (act === "locate") {
      await API().reveal(a.path);
      toast("已在资源管理器中定位");
    } else if (act === "copy") {
      await API().copy_path(a.path);
      toast("已复制路径");
    } else if (act === "again") {
      const r = await API().thumb(a.path, a.page);
      if (r && r.url) {
        showQuery(r.url, a.path);
        runImageSearch(r.url);
        toast("已用这张图作为新的查询");
      }
    }
  });

  $("#results").addEventListener("dblclick", async (e) => {
    const card = e.target.closest(".card");
    if (!card) return;
    await API().open_file(S.results[Number(card.dataset.i)].path);
  });

  // 设置页
  let saveTimer;
  const saveSetting = (key, value) => {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => API().set_setting(key, value), 250);
  };

  $("#rngSpeed").addEventListener("input", (e) => {
    const v = Number(e.target.value);
    const roots = (S.state && S.state.roots) || [];
    setSpeedLabel(v, effectiveMedia(roots));
    saveSetting("limit_mbps", v);
  });
  $("#selInterval").addEventListener("change", (e) => {
    saveSetting("interval_min", optionMinutes(e.target.selectedOptions[0].textContent) || 15);
  });

  $("#selCloseMode").onchange = async (e) => {
    await API().set_close_mode(e.target.value);
    toast("关闭窗口时：" + e.target.selectedOptions[0].textContent);
    loadState();
  };
  // 索引目录：放在「索引位置」卡片里，紧跟在扫描按钮那一行下面
  if ($("#scanText") && !$("#newIdxPath")) {
    $("#scanText").closest(".row").insertAdjacentHTML("afterend", `
      <div class="row" style="border-top:1px solid rgba(255,255,255,.05);margin-top:6px;padding-top:12px">
        <span class="k">文字索引</span>
        <button class="mini-btn" id="btnTextIndex">建文字索引</button>
        <span class="v" id="textIndexState">未建立</span>
      </div>
      <div class="row">
        <span class="k">索引位置</span><span class="v" id="idxPath">—</span>
      </div>
      <div class="row">
        <input id="newIdxPath" placeholder="新目录，例如 D:\\图源录索引"
          style="flex:1;height:29px;background:#1b2129;border:1px solid #2f3641;border-radius:7px;color:#dfe5ec;padding:0 10px;font-family:inherit;font-size:11.5px;outline:none">
        <button class="mini-btn" id="btnMigrate">迁移到这里</button>
      </div>
      <div class="row">
        <button class="mini-btn" id="btnRebuild">重建索引</button>
        <button class="mini-btn" id="btnClean">清理缩略图缓存</button>
        <button class="mini-btn" id="btnOpenDir">打开索引目录</button>
      </div>`);

    $("#btnTextIndex").onclick = async () => {
      const btn = $("#btnTextIndex");
      const act = btn.dataset.act || "start";
      const r = act === "pause" ? await API().text_index_pause()
        : act === "resume" ? await API().text_index_resume()
          : await API().text_index_start(6);
      if (r && r.error) toast(r.error);
      pollJobs();
      pollUntilActive();
    };

    $("#btnClean").onclick = async () => {
      const r = await API().clear_thumbs();
      if (r && r.error) return toast(r.error);
      toast(`已清理 ${r.removed} 张缩略图缓存`);
    };
    $("#btnOpenDir").onclick = async () => {
      const r = await API().open_index_dir();
      if (r && r.error) return toast(r.error);
      toast("已打开 " + r.index_dir);
    };
    $("#btnRebuild").onclick = async () => {
      if (!window.confirm("重建索引会把所有文件重新排入待建库队列，\n期间搜索只能命中已重建的部分。\n\n要现在重建吗？")) return;
      const r = await API().rebuild_index();
      if (r && r.error) return toast(r.error);
      toast("已清空向量，点「立即扫描全部」开始重建");
      loadState();
    };
  }
  // 开关：按左侧标签文字找行，避免给 HTML 加一堆 id
  const bindSwitch = (labelText, key, after) => {
    const row = Array.from(document.querySelectorAll(".row"))
      .find((r) => (r.querySelector(".k") || {}).textContent === labelText);
    const cb = row && row.querySelector('input[type="checkbox"]');
    if (!cb) return;
    cb.onchange = async () => {
      const r = await API().set_setting(key, cb.checked);
      if (r && r.error) {
        cb.checked = !cb.checked;
        toast(r.error);
        return;
      }
      if (after) after(cb.checked);
    };
  };
  bindSwitch("空闲时建库", "idle_index");
  bindSwitch("开机自启", "autostart", (on) => toast(on ? "已加入开机启动" : "已取消开机启动"));

  // 界面缩放
  const zoomSel = Array.from(document.querySelectorAll("#pageSettings select"))
    .find((s) => s.textContent.includes("跟随系统"));
  if (zoomSel) {
    zoomSel.onchange = async () => {
      const v = parseInt(zoomSel.selectedOptions[0].textContent, 10);
      const scale = Number.isFinite(v) ? v : 100;
      document.body.style.zoom = scale === 100 ? "" : String(scale / 100);
      await API().set_setting("ui_scale", scale);
      toast(scale === 100 ? "界面缩放：默认" : `界面缩放：${scale}%`);
    };
  }

  $("#btnMigrate").onclick = async () => {
    const p = $("#newIdxPath").value.trim();
    if (!p) return toast("先填写目标目录");
    toast("正在迁移索引，请稍候…");
    const r = await API().change_index_dir(p, true);
    if (r && r.error) return toast(r.error);
    toast(`已迁移 ${r.copied_mb} MB → ${r.index_dir}`);
    $("#newIdxPath").value = "";
    loadState();
  };

  // 排除规则（规则来自后端设置，改动立即生效于下一次扫描）
  $("#excl").addEventListener("click", async (e) => {
    const current = (S.state && S.state.settings && S.state.settings.exclude) || [];
    if (e.target.id === "addExcl") {
      const v = window.prompt("要排除的目录名或通配符，例如 *.bak / 素材缓存");
      if (!v || !v.trim()) return;
      const list = Array.from(new Set([...current, v.trim()]));
      await API().set_setting("exclude", list);
      toast("已添加排除规则：" + v.trim());
      loadState();
      return;
    }
    const rm = e.target.dataset.rm;
    if (rm) {
      await API().set_setting("exclude", current.filter((x) => x !== rm));
      toast("已移除规则：" + rm);
      loadState();
    }
  });

  // 添加 / 移除索引位置
  const addRootFlow = async () => {
    const p = window.prompt("输入要索引的文件夹路径，例如 D:\\素材库", "");
    if (!p || !p.trim()) return;
    const r = await API().add_root(p.trim());
    if (r && r.error) return toast(r.error);
    toast("已添加：" + p.trim() + "，点「立即扫描全部」开始建库");
    loadState();
  };
  $("#btnAddRoot").onclick = addRootFlow;
  if ($("#btnAddRoot2")) $("#btnAddRoot2").onclick = addRootFlow;

  $("#rootsTable").addEventListener("click", async (e) => {
    if (e.target.dataset.rm) {
      const p = e.target.dataset.rm;
      if (!window.confirm(`从索引里移除这个位置？\n${p}\n\n只删索引记录，不动你的文件。`)) return;
      const r = await API().remove_root(p);
      if (r && r.error) return toast(r.error);
      toast("已移除索引位置（文件没动）");
      loadState();
    }
    if (e.target.dataset.scan) {
      const root = e.target.dataset.scan;
      const r = await API().index_start("normal", null, root);
      if (r && r.error) toast(r.error);
      else toast("只扫描：" + root);
      pollUntilActive();
    }
  });

  // 扫描控制：开始 / 暂停·继续 / 停止（三个按钮常驻，用禁用态表示可用性）
  const pauseBtn = document.createElement("button");
  pauseBtn.className = "mini-btn";
  pauseBtn.id = "btnPauseScan";
  pauseBtn.textContent = "暂停";
  pauseBtn.disabled = true;
  const stopBtn = document.createElement("button");
  stopBtn.className = "mini-btn";
  stopBtn.id = "btnStopScan";
  stopBtn.textContent = "停止";
  stopBtn.disabled = true;
  $("#btnScanAll").after(pauseBtn, stopBtn);

  $("#btnScanAll").onclick = async () => {
    const r = await API().index_start("normal", null);
    if (r && r.error) toast(r.error);
    pollScan();
    pollUntilActive();
  };

  pauseBtn.onclick = async () => {
    const act = pauseBtn.dataset.act || "pause";
    const r = act === "resume" ? await API().index_resume() : await API().index_pause();
    if (r && r.error) toast(r.error);
    pollScan();
    pollUntilActive();
  };

  stopBtn.onclick = async () => {
    const r = await API().index_stop();
    toast(r && r.error ? r.error : "已停止扫描");
    pollScan();
  };

  // 关闭弹窗
  $("#closeBackdrop").querySelectorAll(".opt").forEach((btn) => {
    btn.onclick = async () => {
      const act = btn.dataset.act;
      if (window.__isBrowserMode) {
        if ($("#chkRemember").checked) await API().set_close_mode(act);
        S.allowClose = true;
        try { await API().quit(); } catch (_) { /* 忽略 */ }
        window.close();
        return;
      }
      if ($("#chkRemember").checked) await API().set_close_mode(act);
      $("#closeBackdrop").classList.remove("show");
      await API().close_action(act);
    };
  });
  $("#dlgCancel").onclick = () => $("#closeBackdrop").classList.remove("show");

  // Ctrl+V：优先用浏览器粘贴事件（同时支持图片和文件），没有才走剪贴板接口
  document.addEventListener("paste", (e) => {
    const items = Array.from((e.clipboardData && e.clipboardData.items) || []);
    const fileItem = items.find((i) => i.kind === "file");
    if (!fileItem) return;
    e.preventDefault();
    const f = fileItem.getAsFile();
    if (f) handleFile(f);
  });

  // 拖拽文件进窗口
  const appEl = document.getElementById("app") || document.body;
  appEl.addEventListener("dragover", (e) => {
    e.preventDefault();
    appEl.classList.add("dragging");
  });
  appEl.addEventListener("dragleave", (e) => {
    if (!e.relatedTarget) appEl.classList.remove("dragging");
  });
  appEl.addEventListener("drop", (e) => {
    e.preventDefault();
    appEl.classList.remove("dragging");
    const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    if (f) handleFile(f);
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") $("#closeBackdrop").classList.remove("show");
  });
}

function setPage(p) {
  S.page = p;
  $("#pageSearch").classList.toggle("hidden", p !== "search");
  $("#pageSettings").classList.toggle("hidden", p !== "settings");
  $("#sideSearch").style.display = p === "search" ? "" : "none";
  $("#tbPage").textContent = p === "search" ? "搜索" : "索引与设置";
  $$(".nav-item").forEach((b) => b.classList.toggle("on", b.dataset.page === p));
  if (p === "settings") history.replaceState(null, "", "#settings");
  else history.replaceState(null, "", "#search");
}

window.showCloseDialog = () => {
  $("#closeBackdrop").classList.add("show");
};

/* 调试/自动化入口：由 run.py 在 TYL_AUTOPASTE=1 时调用 */
window.__autoPaste = () => pasteFromClipboard();

/* ---------------- 启动 ---------------- */
function boot() {
  bind();
  if (location.hash === "#settings") setTimeout(() => setPage("settings"), 300);
  // 屏蔽浏览器自带的交互：右键菜单、Ctrl+滚轮缩放、Ctrl+加减号
  document.addEventListener("contextmenu", (e) => e.preventDefault());
  window.addEventListener("wheel", (e) => {
    if (e.ctrlKey) e.preventDefault();
  }, { passive: false });
  document.addEventListener("keydown", (e) => {
    if (!e.ctrlKey) return;
    const k = e.key;
    if (k === "+" || k === "=" || k === "-" || k === "_" || k === "0") {
      e.preventDefault();
      if (k === "0") toast("界面缩放请用「设置 → 界面缩放」");
    }
  });
  if (window.__isBrowserMode) {
    // 浏览器窗口的最小化交给系统；关闭按钮保留自绘的，才能走"每次询问"
    const min = document.getElementById("btnMin");
    if (min) min.style.display = "none";
    // 没有托盘，"最小化到托盘"这个选项不该出现
    const sel = document.querySelector("#selCloseMode");
    if (sel) {
      const trayOpt = Array.from(sel.options).find((o) => o.value === "tray");
      if (trayOpt) trayOpt.remove();
      if (sel.value === "tray") sel.value = "ask";
    }
    const trayBtn = document.querySelector('#closeBackdrop .opt[data-act="tray"]');
    if (trayBtn) trayBtn.style.display = "none";
    const quitBtn = document.querySelector('#closeBackdrop .opt[data-act="quit"]');
    if (quitBtn) {
      quitBtn.textContent = "退出图源录";
      quitBtn.insertAdjacentHTML("beforeend", "<span>停止后台扫描；下次打开继续</span>");
    }
    const dlgText = document.querySelector("#closeBackdrop .dialog p");
    if (dlgText) dlgText.textContent = "关闭后后台建库也会停止。未完成的进度下次打开图源录会接着跑。";
  }
  renderResults();
  loadState();
  setInterval(loadState, 15000);
  // 首次打开时，若剪贴板里已有截图，直接搜一次
  setTimeout(async () => {
    try {
      const r = await API().grab_clipboard();
      if (r && r.url && !S.query) {
        showQuery(r.url, r.path);
        runImageSearch(r.url);
      }
    } catch (e) { /* 忽略 */ }
  }, 900);
}

if (window.pywebview && window.pywebview.api) boot();
else window.addEventListener("pywebviewready", boot);
