const $ = (sel, root = document) => root.querySelector(sel);

const form = $("#hunt");
const urlsEl = $("#urls");
const wantEl = $("#want");
const pagesEl = $("#pages");
const depthEl = $("#depth");
const scoreEl = $("#score");
const scoreOut = $("#score-out");
const visionEl = $("#vision");
const runBtn = $("#run-btn");
const hint = $("#hint");

const runview = $("#runview");
const runState = $("#run-state");
const runWant = $("#run-want");
const runTime = $("#run-time");
const runCount = $("#run-count");
const bar = $("#bar");
const logEl = $("#log");

const resultsEl = $("#results");
const grid = $("#grid");
const emptyEl = $("#empty");
const qEl = $("#q");
const countEl = $("#count");
const reportLink = $("#report-link");

const recentEl = $("#recent");
const modeEl = $("#mode");
const modeText = $("#mode-text");
const toastEl = $("#toast");

let config = { ai: false, model: "", vision: true };
let activeId = null;
let activeJob = null;
let poll = null;
let items = [];

/* ---------- boot ---------- */

(async function boot() {
  try {
    config = await jget("/api/config");
  } catch (_) {
    /* keep defaults */
  }
  applyMode();
  const restored = restoreForm();
  if (!restored && !config.ai) {
    scoreEl.value = "25";
  }
  scoreOut.textContent = scoreEl.value;
  refreshRecent();

  const shared = location.hash.match(/job=([\w.-]+)/);
  if (shared) {
    try {
      openJob(await jget("/api/jobs/" + shared[1]));
    } catch (_) {
      /* stale link */
    }
  }
})();

function applyMode() {
  if (config.ai) {
    modeEl.classList.add("ai");
    modeText.textContent = `vision · ${config.model}${config.vision ? "" : " · text only"}`;
    hint.textContent = "";
  } else {
    modeEl.classList.remove("ai");
    modeText.textContent = "keyword mode";
    hint.textContent =
      "No API key, so ranking falls back to word overlap and will be noisy. Set TRAWL_API_KEY in .env for vision scoring.";
  }
}

/* ---------- form ---------- */

scoreEl.addEventListener("input", () => {
  scoreOut.textContent = scoreEl.value;
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const urls = parseUrls(urlsEl.value);
  const want = wantEl.value.trim();
  if (!urls.length) {
    toast("Add at least one site URL.");
    urlsEl.focus();
    return;
  }
  if (want.length < 3) {
    toast("Describe what you are hunting for.");
    wantEl.focus();
    return;
  }

  saveForm();
  runBtn.disabled = true;
  try {
    const res = await fetch("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        urls,
        want,
        max_pages: clamp(Number(pagesEl.value) || 20, 1, 100),
        depth: Number(depthEl.value),
        min_score: Number(scoreEl.value),
        vision: visionEl.checked,
        no_ai: !config.ai,
      }),
    });
    if (!res.ok) throw new Error((await res.text()).slice(0, 200));
    const { id } = await res.json();
    watch(id, want);
  } catch (err) {
    toast("Could not start: " + err.message);
  } finally {
    runBtn.disabled = false;
  }
});

document.addEventListener("keydown", (event) => {
  if (event.key === "/" && !resultsEl.hidden) {
    const tag = document.activeElement && document.activeElement.tagName;
    if (!/^(INPUT|TEXTAREA|SELECT)$/.test(tag)) {
      event.preventDefault();
      qEl.focus();
    }
  }
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
    event.preventDefault();
    form.requestSubmit();
  }
});

$("#new-hunt").addEventListener("click", () => {
  clearInterval(poll);
  activeId = null;
  activeJob = null;
  resultsEl.hidden = true;
  runview.hidden = true;
  document.body.classList.remove("viewing");
  history.replaceState(null, "", location.pathname);
  window.scrollTo({ top: 0, behavior: "smooth" });
  wantEl.focus();
});

for (const button of document.querySelectorAll("#examples button")) {
  button.addEventListener("click", () => {
    urlsEl.value = button.dataset.urls || "";
    wantEl.value = button.dataset.want || "";
    saveForm();
    wantEl.focus();
    toast("Loaded an example — press Run trawl.");
  });
}

/* ---------- job watching ---------- */

async function watch(id, want) {
  clearInterval(poll);
  activeId = id;
  document.body.classList.add("viewing");
  history.replaceState(null, "", "#job=" + id);
  resultsEl.hidden = true;
  runview.hidden = false;
  runview.classList.remove("done", "error");
  runview.classList.add("running");
  runState.textContent = "Crawling";
  runWant.textContent = want || "";
  logEl.textContent = "";
  bar.style.width = "3%";
  runCount.textContent = "starting";
  runTime.textContent = "0s";

  const step = async () => {
    let job;
    try {
      job = await jget("/api/jobs/" + id);
    } catch (_) {
      return;
    }
    activeJob = job;
    renderJob(job);
    if (job.status === "done") {
      clearInterval(poll);
      runview.classList.remove("running");
      runview.classList.add("done");
      runState.textContent = `Done · ${job.scored} scored`;
      bar.style.width = "100%";
      poll = null;
      loadResults(id);
    } else if (job.status === "error") {
      clearInterval(poll);
      runview.classList.remove("running");
      runview.classList.add("error");
      runState.textContent = "Failed";
      poll = null;
      refreshRecent();
    }
  };

  await step();
  if (activeId === id && !poll) poll = setInterval(step, 900);
}

function renderJob(job) {
  const lines = job.log || [];
  if (logEl.textContent !== lines.join("\n")) {
    const nearBottom = logEl.scrollTop + logEl.clientHeight >= logEl.scrollHeight - 48;
    logEl.textContent = lines.join("\n");
    if (nearBottom) logEl.scrollTop = logEl.scrollHeight;
  }

  if (job.status === "running" || job.status === "queued") {
    const scoring = lines.some((line) => line.startsWith("Scoring "));
    runState.textContent = scoring ? "Scoring" : "Crawling";
  }

  if (job.status !== "error") bar.style.width = progress(job, lines) + "%";
  runCount.textContent = counts(job, lines);

  const elapsed = (job.finished || Date.now() / 1000) - job.created;
  runTime.textContent = fmtTime(Math.max(0, elapsed) * 1000);
}

function progress(job, lines) {
  if (job.status === "done") return 100;
  let pct = 3;
  const scored = [...lines].reverse().find((line) => /scored\s+(\d+)\s*\/\s*(\d+)/.test(line));
  if (scored) {
    const m = scored.match(/scored\s+(\d+)\s*\/\s*(\d+)/);
    pct = 50 + 48 * (Number(m[1]) / Math.max(1, Number(m[2])));
  } else {
    const crawl = [...lines].reverse().find((line) => /\[(\d+)\/(\d+)\]/.test(line));
    if (crawl) {
      const m = crawl.match(/\[(\d+)\/(\d+)\]/);
      pct = 4 + 44 * (Number(m[1]) / Math.max(1, Number(m[2])));
    }
  }
  return Math.min(99, pct);
}

function counts(job, lines) {
  if (job.status === "done") return `${job.scored} scored`;
  const scored = [...lines].reverse().find((line) => /scored\s+(\d+)\s*\/\s*(\d+)/.test(line));
  if (scored) return scored.match(/scored\s+(\d+)\s*\/\s*(\d+)/)[0].replace("scored ", "");
  const crawl = [...lines].reverse().find((line) => /\[(\d+)\/(\d+)\]/.test(line));
  if (crawl) return `page ${crawl.match(/\[(\d+)\/(\d+)\]/)[0]}`;
  return "starting";
}

/* ---------- results ---------- */

async function loadResults(id) {
  let data;
  try {
    data = await jget(`/api/jobs/${id}/results`);
  } catch (err) {
    toast("Could not load results: " + err.message);
    return;
  }
  activeJob = data.job;
  items = data.items || [];

  // Keyword scores top out far below the AI default. If the chosen threshold
  // would hide the whole run, start at the best score instead of an empty page.
  let start = Number(data.job.min_score) || 0;
  const top = items.reduce((best, item) => Math.max(best, Number(item.score) || 0), 0);
  let lowered = false;
  if (items.length && !items.some((item) => Number(item.score) >= start)) {
    start = Math.max(0, Math.floor(top));
    lowered = true;
  }
  scoreEl.value = String(start);
  scoreOut.textContent = String(Math.round(start));
  reportLink.href = data.job.report_url || "#";
  renderGrid();
  resultsEl.hidden = false;
  document.body.classList.add("viewing");
  history.replaceState(null, "", "#job=" + id);
  refreshRecent();
  if (lowered) {
    toast(`Scores topped out at ${Math.round(top)} — min score set to ${start}.`);
  }
}

function renderGrid() {
  grid.textContent = "";
  for (const item of items) grid.append(card(item));
  qEl.value = "";
  applyFilters();
  if (items.length) resultsEl.scrollIntoView({ behavior: "smooth", block: "start" });
}

function card(item) {
  const score = Math.round(Number(item.score) || 0);
  const band = score >= 85 ? "hot" : score >= 70 ? "good" : score >= 55 ? "mid" : "low";
  const host = hostOf(item.url);
  const thumb = item.thumb_url;

  const shot = thumb
    ? mk(
        "a",
        { class: "shot", href: item.url, target: "_blank", rel: "noopener" },
        mk("img", { src: thumb, alt: item.title || "", loading: "lazy" })
      )
    : mk(
        "a",
        { class: "shot noimg", href: item.url, target: "_blank", rel: "noopener" },
        mk("span", { class: "nohost", text: host }),
        mk("span", { class: "noopen", text: "open link ↗" })
      );

  const tags = mk("div", { class: "tags" });
  for (const tag of (item.tags || []).slice(0, 6)) tags.append(mk("span", { class: "tag", text: tag }));

  const foot = mk(
    "div",
    { class: "card-foot" },
    mk("a", { class: "open", href: item.url, target: "_blank", rel: "noopener", text: "Open ↗" }),
    item.source_page && item.source_page !== item.url
      ? mk("a", {
          class: "src",
          href: item.source_page,
          target: "_blank",
          rel: "noopener",
          text: "found on " + hostOf(item.source_page),
        })
      : null
  );

  const el = mk(
    "article",
    { class: "card" },
    shot,
    mk(
      "div",
      { class: "card-body" },
      mk(
        "div",
        { class: "card-meta" },
        mk("span", { class: `score ${band}`, text: score ? String(score) : "–" }),
        mk("span", { class: "kind", text: item.kind === "image" ? "component" : item.kind }),
        mk("span", { class: "card-host", text: host })
      ),
      mk("h3", {}, mk("a", { href: item.url, target: "_blank", rel: "noopener", text: item.title || host })),
      mk("p", { class: "reason", text: item.reason || "" }),
      tags,
      foot
    )
  );
  el.dataset.score = String(score);
  el.dataset.text = `${item.title || ""} ${item.reason || ""} ${(item.tags || []).join(" ")}`.toLowerCase();
  return el;
}

function applyFilters() {
  const term = qEl.value.trim().toLowerCase();
  const min = Number(scoreEl.value);
  let shown = 0;
  for (const el of grid.children) {
    const ok = Number(el.dataset.score) >= min && (!term || el.dataset.text.includes(term));
    el.hidden = !ok;
    if (ok) shown += 1;
  }
  countEl.textContent = `${shown} of ${items.length}`;
  emptyEl.hidden = shown > 0;
  if (!shown) {
    emptyEl.innerHTML = items.length
      ? "<strong>Nothing at that score.</strong>Lower the min score, or filter less aggressively."
      : "<strong>Nothing scored.</strong>The site may have blocked the crawler — try another listing page, or run with --headful from the CLI.";
  }
}

qEl.addEventListener("input", applyFilters);
scoreEl.addEventListener("input", applyFilters);

/* ---------- recent runs ---------- */

async function refreshRecent() {
  try {
    const { jobs } = await jget("/api/jobs");
    renderRecent(jobs);
  } catch (_) {
    /* ignore */
  }
}

function renderRecent(jobs) {
  recentEl.textContent = "";
  if (!jobs || !jobs.length) {
    recentEl.append(mk("p", { class: "rail-empty", text: "No runs yet." }));
    return;
  }
  for (const job of jobs.slice(0, 14)) {
    const button = mk("button", { type: "button", title: job.want });
    button.append(mk("span", { text: truncate(job.want, 44) }));
    const meta =
      job.status === "done"
        ? job.matches
          ? `${job.matches} match${job.matches === 1 ? "" : "es"}`
          : `${job.scored} items`
        : job.status;
    button.append(mk("span", { class: "meta", text: meta }));
    button.addEventListener("click", () => openJob(job));
    recentEl.append(button);
  }
}

function openJob(job) {
  clearInterval(poll);
  poll = null;
  activeId = job.id;
  if (job.status === "done") {
    runview.hidden = true;
    resultsEl.hidden = true;
    loadResults(job.id);
  } else if (job.status === "running" || job.status === "queued") {
    watch(job.id, job.want);
  } else {
    toast("That run failed.");
  }
}

/* ---------- helpers ---------- */

async function jget(url) {
  const res = await fetch(url, { headers: { Accept: "application/json" } });
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json();
}

function mk(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "text") node.textContent = value;
    else if (key === "class") node.className = value;
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) {
    if (child === null || child === undefined) continue;
    node.append(child.nodeType ? child : document.createTextNode(String(child)));
  }
  return node;
}

function parseUrls(text) {
  const seen = new Set();
  const out = [];
  for (let raw of text.split(/[\n,]+/)) {
    raw = raw.trim();
    if (!raw) continue;
    if (!/^https?:\/\//i.test(raw)) raw = "https://" + raw;
    try {
      const url = new URL(raw);
      if (!url.hostname.includes(".")) continue;
      const key = url.href.replace(/\/$/, "");
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(url.href);
    } catch (_) {
      continue;
    }
  }
  return out;
}

function hostOf(url) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch (_) {
    return "";
  }
}

function fmtTime(ms) {
  const seconds = Math.round(ms / 1000);
  if (seconds < 60) return `${seconds}s`;
  return `${Math.floor(seconds / 60)}m ${String(seconds % 60).padStart(2, "0")}s`;
}

function truncate(text, max) {
  return text.length > max ? text.slice(0, max - 1) + "…" : text;
}

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value));
}

let toastTimer = null;
function toast(message) {
  toastEl.textContent = message;
  toastEl.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toastEl.hidden = true;
  }, 3600);
}

/* ---------- form persistence ---------- */

function saveForm() {
  try {
    localStorage.setItem(
      "trawl.form",
      JSON.stringify({
        urls: urlsEl.value,
        want: wantEl.value,
        pages: pagesEl.value,
        depth: depthEl.value,
        score: scoreEl.value,
        vision: visionEl.checked,
      })
    );
  } catch (_) {
    /* ignore */
  }
}

function restoreForm() {
  try {
    const saved = JSON.parse(localStorage.getItem("trawl.form") || "null");
    if (!saved) return false;
    urlsEl.value = saved.urls || "";
    wantEl.value = saved.want || "";
    if (saved.pages) pagesEl.value = saved.pages;
    if (saved.depth !== undefined) depthEl.value = String(saved.depth);
    if (saved.score !== undefined) scoreEl.value = saved.score;
    if (saved.vision !== undefined) visionEl.checked = Boolean(saved.vision);
    return Boolean(saved.urls || saved.want);
  } catch (_) {
    return false;
  }
}
