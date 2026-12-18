/* BriefReady Frontend Workspace — Enterprise SaaS Interface */
"use strict";

const CATEGORY_DESCRIPTIONS = {
  "Objective & Business Goals": "Core product, platform, or business outcome requested.",
  "Target Users": "Who the product is for and what they need.",
  "Functional Requirements": "Specific capabilities, pages, platforms, and user roles.",
  "UI/UX": "Visual style, brand rules, accessibility, or reference examples.",
  "Technical & Integrations": "Stack, hosting, APIs, payment gateways, and third-party systems.",
  "Data, Security & Privacy": "Data handling, authentication, compliance, and privacy needs.",
  "Deliverables & Acceptance": "Concrete outputs, sign-off standards, and revisions.",
  "Timeline, Budget & Constraints": "Budget, deadline, and scope limits or exclusions.",
};

const CATEGORY_WHY_IT_MATTERS = {
  "Objective & Business Goals": "Anchors what is actually being built so effort is not wasted.",
  "Target Users": "Shapes UX flows, roles, and acceptance expectations.",
  "Functional Requirements": "Determines engineering scope, complexity, and estimate accuracy.",
  "UI/UX": "Prevents subjective design rework and misaligned visual direction.",
  "Technical & Integrations": "Affects architecture, third-party dependencies, and hosting.",
  "Data, Security & Privacy": "Protects user data and avoids late compliance surprises.",
  "Deliverables & Acceptance": "Defines content ownership, revisions, and what counts as done.",
  "Timeline, Budget & Constraints": "Sets hard delivery limits, budget bounds, and exclusions.",
};

const REQUEST_TIMEOUT_MS = 45000;
const COLD_START_HINT_MS = 3500;

let currentReview = null;
let lastReviewedText = "";
let samplesCache = [];
let activeFilter = "all";
let selectedFindingId = null;
let isSubmitting = false;

const userEditedFields = new Set();
const manualChecklistItems = [];
const checklistDoneState = new Map();
const clarifiedAnswers = new Map();
const clarificationHistory = [];
const resolvedFindingIds = new Set();
// Explicit ClarifyLoop lifecycle per question: Unanswered | Answered | Needs Review | Resolved.
// The backend stays stateless, so this map mirrors the last response client-side.
const clarificationStatuses = new Map();
// Answers already applied in this session. The backend is stateless, so each
// /api/clarify call replays the full set to keep the brief, radar, open items
// and remaining questions cumulative instead of losing earlier answers.
const submittedClarifications = new Map();

const reqInput = document.getElementById("requestInput");
const charCount = document.getElementById("charCount");
const reviewBtn = document.getElementById("reviewBtn");
const reviewSpinner = document.getElementById("reviewSpinner");
const reviewBtnText = document.getElementById("reviewBtnText");
const clearBtn = document.getElementById("clearBtn");
const useAiToggle = document.getElementById("useAiToggle");
const staleBanner = document.getElementById("staleBanner");
const errorBanner = document.getElementById("errorBanner");
const aiNoticeBanner = document.getElementById("aiNoticeBanner");
const originalViewer = document.getElementById("originalViewer");
const evidenceMatchStatus = document.getElementById("evidenceMatchStatus");
const evidenceInspector = document.getElementById("evidenceInspector");
const emptyState = document.getElementById("emptyState");
const loadingState = document.getElementById("loadingState");
const resultsContainer = document.getElementById("resultsContainer");
const toastBanner = document.getElementById("toastBanner");
const appHeader = document.querySelector(".app-header");

let toastTimer = null;

/* Keep sticky surfaces (tab strip) below the real header height, including the
   two-row mobile header. This prevents the header from swallowing tab clicks. */
function syncHeaderOffset() {
  if (!appHeader) return;
  const height = Math.ceil(appHeader.getBoundingClientRect().height);
  document.documentElement.style.setProperty("--header-actual-h", `${height}px`);
}

syncHeaderOffset();
window.addEventListener("resize", syncHeaderOffset);
if (typeof ResizeObserver !== "undefined" && appHeader) {
  new ResizeObserver(syncHeaderOffset).observe(appHeader);
}

/* Theme handling (stores UI theme preference only; never stores request data) */
function initTheme() {
  const saved = window.localStorage?.getItem("briefready_theme");
  const theme = saved === "dark" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", theme);
  updateThemeButton(theme);
}

function updateThemeButton(theme) {
  const icon = document.getElementById("themeIcon");
  if (icon) {
    icon.textContent = theme === "dark" ? "Light" : "Dark";
  }
  const btn = document.getElementById("themeToggleBtn");
  if (btn) {
    btn.setAttribute("aria-pressed", String(theme === "dark"));
    btn.setAttribute("aria-label", theme === "dark" ? "Switch to light theme" : "Switch to dark theme");
  }
  document.documentElement.style.colorScheme = theme;
}

document.getElementById("themeToggleBtn").addEventListener("click", () => {
  const current = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  const next = current === "dark" ? "light" : "dark";
  document.documentElement.setAttribute("data-theme", next);
  try {
    window.localStorage?.setItem("briefready_theme", next);
  } catch (_) {
    /* ignore storage restrictions */
  }
  updateThemeButton(next);
});

function showToast(message) {
  toastBanner.textContent = message;
  toastBanner.classList.remove("hidden");
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    toastBanner.classList.add("hidden");
  }, 2400);
}

/* Free Render instances can take 30-60 seconds to wake. Review and clarify get
   a longer timeout than health/samples; the slow callback shows cold-start
   guidance without changing the page layout. */
const REVIEW_TIMEOUT_MS = 120000;
const CLARIFY_TIMEOUT_MS = 90000;

function isTimeoutError(error) {
  return Boolean(error && error.name === "AbortError");
}

async function copyTextToClipboard(text, successMsg) {
  if (!text) return;
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      showToast(successMsg);
      return;
    }
  } catch (_) {
    /* fallback below */
  }
  const helper = document.createElement("textarea");
  helper.value = text;
  helper.setAttribute("readonly", "");
  helper.style.position = "fixed";
  helper.style.opacity = "0";
  document.body.appendChild(helper);
  helper.select();
  try {
    document.execCommand("copy");
    showToast(successMsg);
  } catch (_) {
    showToast("Copy unavailable in this browser.");
  }
  document.body.removeChild(helper);
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

async function fetchWithTimeout(url, options = {}, timeoutMs = REQUEST_TIMEOUT_MS, onSlow = null) {
  const controller = new AbortController();
  const slowTimer = onSlow ? setTimeout(onSlow, COLD_START_HINT_MS) : null;
  const timeoutTimer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } finally {
    if (slowTimer) clearTimeout(slowTimer);
    clearTimeout(timeoutTimer);
  }
}

async function loadSamplesIfNeeded() {
  if (samplesCache.length > 0) return samplesCache;
  try {
    const res = await fetchWithTimeout("/api/samples", {}, REQUEST_TIMEOUT_MS);
    if (res.ok) {
      const data = await res.json();
      samplesCache = data.samples || [];
    }
  } catch (_) {
    /* handled by caller */
  }
  return samplesCache;
}

function renderSampleChips(samples) {
  const bar = document.getElementById("sampleBar");
  if (!bar) return;
  bar.innerHTML = "";
  (samples || []).slice(0, 6).forEach((sample, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "btn-chip";
    btn.dataset.sample = String(idx);
    btn.textContent = sample.title || `Sample ${idx + 1}`;
    btn.addEventListener("click", () => {
      selectAndRunSample(Number(btn.dataset.sample));
    });
    bar.appendChild(btn);
  });
}

function setServiceStatus(state, label, showRetry = false) {
  const wrap = document.getElementById("serviceStatus");
  const text = document.getElementById("serviceStatusText");
  const retryBtn = document.getElementById("retryHealthBtn");
  if (wrap) wrap.setAttribute("data-state", state);
  if (text) text.textContent = label;
  if (retryBtn) retryBtn.classList.toggle("hidden", !showRetry);
}

async function checkServerHealth() {
  setServiceStatus("connecting", "Connecting…", false);
  try {
    const [healthRes, samplesRes] = await Promise.all([
      fetchWithTimeout(
        "/api/health",
        {},
        REQUEST_TIMEOUT_MS,
        () => setServiceStatus("connecting", "Waking Render server…", false)
      ),
      fetchWithTimeout("/api/samples", {}, REQUEST_TIMEOUT_MS),
    ]);
    if (healthRes.ok) {
      const h = await healthRes.json();
      document.getElementById("nlpStatusText").textContent =
        `Engine: ${h.nlp_engine} · AI ${h.ai_configured ? "configured" : "off (rules)"}`;
      const aiHint = document.getElementById("aiConfigHint");
      if (aiHint) {
        aiHint.textContent = h.ai_configured
          ? `Server-side (${h.ai_provider}) · requires review`
          : "No key configured · falls back to rules";
      }
      if (h.status === "ok") {
        setServiceStatus("ok", "All systems operational", false);
      } else {
        setServiceStatus("connecting", "Service degraded", true);
      }
    } else {
      setServiceStatus("offline", "API unavailable — retry", true);
    }
    if (samplesRes.ok) {
      const s = await samplesRes.json();
      samplesCache = s.samples || [];
      renderSampleChips(samplesCache);
    }
  } catch (error) {
    const timedOut = isTimeoutError(error);
    document.getElementById("nlpStatusText").textContent = timedOut
      ? "Engine: timed out waking server"
      : "Engine: offline";
    setServiceStatus(
      timedOut ? "pending" : "offline",
      timedOut ? "Server waking — retry" : "API unavailable — retry",
      true
    );
  }
}

document.getElementById("retryHealthBtn")?.addEventListener("click", checkServerHealth);

const serviceStatus = document.getElementById("serviceStatus");
if (serviceStatus) {
  serviceStatus.addEventListener("click", checkServerHealth);
  serviceStatus.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      checkServerHealth();
    }
  });
  serviceStatus.setAttribute("role", "button");
  serviceStatus.setAttribute("tabindex", "0");
  serviceStatus.setAttribute("title", "Click to retry the connection");
}

async function init() {
  initTheme();
  updateCharCounter();
  await checkServerHealth();
}

function updateCharCounter() {
  const len = reqInput.value.length;
  charCount.textContent = `${len.toLocaleString()} / 10,000`;
  charCount.classList.toggle("near-limit", len >= 9000);
}

reqInput.addEventListener("input", () => {
  updateCharCounter();
  if (currentReview && reqInput.value !== lastReviewedText) {
    staleBanner.classList.remove("hidden");
  } else {
    staleBanner.classList.add("hidden");
  }
});

reqInput.addEventListener("keydown", (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    runReview();
  }
});

async function selectAndRunSample(idx) {
  const samples = await loadSamplesIfNeeded();
  const sample = samples[idx];
  if (!sample) {
    showError("Sample request could not be loaded from /api/samples.");
    return;
  }
  document.querySelectorAll(".btn-chip").forEach((c) => {
    c.classList.toggle("active", Number(c.dataset.sample) === idx);
  });
  reqInput.value = sample.text;
  updateCharCounter();
  hideError();
  staleBanner.classList.add("hidden");
  await runReview();
}

function scrollToWorkspaceAndFocus() {
  const ws = document.getElementById("workspace");
  if (ws) ws.scrollIntoView({ behavior: "smooth", block: "start" });
  reqInput.focus({ preventScroll: true });
}

document.getElementById("heroAnalyzeBtn").addEventListener("click", scrollToWorkspaceAndFocus);
document.getElementById("navAnalyzeCta").addEventListener("click", (e) => {
  e.preventDefault();
  scrollToWorkspaceAndFocus();
});

document.getElementById("heroSampleBtn").addEventListener("click", async () => {
  document.getElementById("workspace")?.scrollIntoView({ behavior: "smooth", block: "start" });
  await selectAndRunSample(0);
});

clearBtn.addEventListener("click", () => {
  reqInput.value = "";
  updateCharCounter();
  currentReview = null;
  lastReviewedText = "";
  selectedFindingId = null;
  userEditedFields.clear();
  manualChecklistItems.length = 0;
  checklistDoneState.clear();
  clarifiedAnswers.clear();
  clarificationHistory.length = 0;
  resolvedFindingIds.clear();
  submittedClarifications.clear();
  clarificationStatuses.clear();
  activeFilter = "all";
  document.querySelectorAll(".filter-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.filter === "all");
  });
  renderClarifyHistory();
  document.querySelectorAll(".btn-chip").forEach((c) => c.classList.remove("active"));
  hideError();
  staleBanner.classList.add("hidden");
  aiNoticeBanner.classList.add("hidden");
  evidenceInspector.classList.add("hidden");
  evidenceMatchStatus.textContent = "Waiting for review";
  evidenceMatchStatus.className = "status-pill status-neutral";
  resetIntelligence();
  originalViewer.innerHTML = "";
  const ph = document.createElement("span");
  ph.className = "placeholder-text";
  ph.textContent = "Your untouched original request will appear here after analysis, locked against character offsets.";
  originalViewer.appendChild(ph);
  emptyState.classList.remove("hidden");
  loadingState.classList.add("hidden");
  resultsContainer.classList.add("hidden");
  reqInput.focus();
});

reviewBtn.addEventListener("click", runReview);

function setSubmittingState(loading) {
  isSubmitting = loading;
  reviewBtn.disabled = loading;
  reviewSpinner.classList.toggle("hidden", !loading);
  reviewBtnText.textContent = loading ? "Analysing…" : "Analyse Request";
  const loadingTitle = document.getElementById("loadingTitle");
  const loadingSub = document.getElementById("loadingSub");
  if (loadingTitle) loadingTitle.textContent = "Analysing request";
  if (loadingSub && loading) {
    loadingSub.textContent =
      "Matching evidence, scoring eight categories, and generating questions…";
  }
  if (loading) {
    emptyState.classList.add("hidden");
    resultsContainer.classList.add("hidden");
    loadingState.classList.remove("hidden");
  } else {
    loadingState.classList.add("hidden");
  }
}

async function runReview() {
  if (isSubmitting) return;
  hideError();
  staleBanner.classList.add("hidden");
  aiNoticeBanner.classList.add("hidden");

  const textVal = reqInput.value;
  if (!textVal.trim()) {
    showError("Project request cannot be empty.", "Paste a client request of at least 5 characters.");
    reqInput.focus();
    return;
  }

  userEditedFields.clear();
  manualChecklistItems.length = 0;
  checklistDoneState.clear();
  clarifiedAnswers.clear();
  clarificationHistory.length = 0;
  resolvedFindingIds.clear();
  submittedClarifications.clear();
  clarificationStatuses.clear();
  renderClarifyHistory();
  selectedFindingId = null;
  evidenceInspector.classList.add("hidden");

  setSubmittingState(true);

  try {
    const res = await fetchWithTimeout(
      "/api/review",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: textVal,
          use_ai: useAiToggle.checked,
        }),
      },
      REVIEW_TIMEOUT_MS,
      () => {
        const loadingTitle = document.getElementById("loadingTitle");
        const loadingSub = document.getElementById("loadingSub");
        if (loadingTitle) loadingTitle.textContent = "Waking analysis server…";
        if (loadingSub) {
          loadingSub.textContent =
            "Render free-tier cold start can take 30–60 seconds on the first request. Waiting for the server response…";
        }
        setServiceStatus("connecting", "Waking Render server…", false);
      }
    );

    let data = null;
    try {
      data = await res.json();
    } catch (_) {
      data = null;
    }

    if (!res.ok) {
      if (currentReview) {
        resultsContainer.classList.remove("hidden");
      } else {
        emptyState.classList.remove("hidden");
      }
      const isServerErr = res.status >= 500;
      showError(
        data?.message || `Request failed (HTTP ${res.status}).`,
        data?.detail || null,
        isServerErr ? runReview : null
      );
      return;
    }

    currentReview = data;
    lastReviewedText = textVal;
    setServiceStatus("ok", "All systems operational", false);
    renderAll(data);
  } catch (error) {
    if (currentReview) {
      resultsContainer.classList.remove("hidden");
    } else {
      emptyState.classList.remove("hidden");
    }
    if (isTimeoutError(error)) {
      setServiceStatus("pending", "Server waking — retry", true);
      showError(
        "The API took too long to respond.",
        "Free hosting can take 30–60 seconds to wake. Please retry.",
        runReview
      );
    } else {
      setServiceStatus("offline", "API unavailable — retry", true);
      showError(
        "Network error while contacting BriefReady API.",
        "Check your connection, then retry.",
        runReview
      );
    }
  } finally {
    setSubmittingState(false);
  }
}

function showError(msg, detail, onRetry = null) {
  errorBanner.innerHTML = "";
  const textSpan = document.createElement("span");
  textSpan.textContent = detail ? `${msg} (${detail})` : msg;
  errorBanner.appendChild(textSpan);
  if (typeof onRetry === "function") {
    const retryBtn = document.createElement("button");
    retryBtn.type = "button";
    retryBtn.className = "banner-retry";
    retryBtn.textContent = "Retry";
    retryBtn.addEventListener("click", () => {
      hideError();
      onRetry();
    });
    errorBanner.appendChild(retryBtn);
  }
  errorBanner.classList.remove("hidden");
}

function hideError() {
  errorBanner.classList.add("hidden");
  errorBanner.textContent = "";
}

function countContradictions(findings) {
  return (findings || []).filter(
    (f) =>
      /contradiction|conflict/i.test(f.title || "") ||
      (Array.isArray(f.additional_evidence) && f.additional_evidence.length > 0)
  ).length;
}

function updateIntelligence(review) {
  const findings = review.findings || [];
  const confirmed = findings.filter(
    (f) => f.label === "Confirmed" && f.polarity !== "excluded"
  ).length;
  const unclear = findings.filter(
    (f) => f.label === "Unclear" && !resolvedFindingIds.has(f.id)
  ).length;
  const missing = findings.filter(
    (f) => f.label === "Missing" && !resolvedFindingIds.has(f.id)
  ).length;
  const contradictions = countContradictions(findings);
  const evidenceCount = findings.filter((f) => f.evidence).length;
  const score = review.scope_radar?.overall_score ?? 0;

  const setText = (id, value) => {
    const el = document.getElementById(id);
    if (el) el.textContent = String(value);
  };

  setText("intelConfirmedValue", confirmed);
  setText("intelUnclearValue", unclear);
  setText("intelMissingValue", missing);
  setText("intelContradictionsValue", contradictions);
  setText("intelCoverageValue", `${score}% Coverage`);

  const coverageMeta = document.getElementById("intelCoverageMeta");
  if (coverageMeta) {
    coverageMeta.textContent = score >= 80 ? "Strong stated coverage" : "8 weighted categories";
  }

  const bar = document.getElementById("intelCoverageBar");
  if (bar) bar.style.width = `${score}%`;

  setText("intelEvidenceValue", "Source locked");
  const evidenceMeta = document.getElementById("intelEvidenceMeta");
  if (evidenceMeta) {
    evidenceMeta.textContent = `${evidenceCount} finding${evidenceCount === 1 ? "" : "s"} with exact evidence`;
  }
}

function resetIntelligence() {
  const setText = (id, value) => {
    const el = document.getElementById(id);
    if (el) el.textContent = String(value);
  };
  setText("intelEvidenceValue", "Waiting for review");
  setText("intelEvidenceMeta", "Exact-quote verification");
  setText("intelCoverageValue", "0% Coverage");
  setText("intelCoverageMeta", "8 weighted categories");
  setText("projectTypeText", "Project type: awaiting analysis");
  setText("intelConfirmedValue", 0);
  setText("intelUnclearValue", 0);
  setText("intelMissingValue", 0);
  setText("intelContradictionsValue", 0);
  const bar = document.getElementById("intelCoverageBar");
  if (bar) bar.style.width = "0%";
  const ring = document.getElementById("scoreRing");
  if (ring) ring.style.setProperty("--pct", "0");
}

function renderAll(data) {
  emptyState.classList.add("hidden");
  loadingState.classList.add("hidden");
  resultsContainer.classList.remove("hidden");

  if (data.metadata && data.metadata.ai_notice) {
    aiNoticeBanner.textContent = data.metadata.ai_notice;
    aiNoticeBanner.classList.remove("hidden");
    const isFallback = data.metadata.ai_status === "fallback_to_rules";
    aiNoticeBanner.classList.toggle("banner-warning", isFallback);
    aiNoticeBanner.classList.toggle("banner-info", !isFallback);
  } else {
    aiNoticeBanner.textContent = "";
    aiNoticeBanner.classList.add("hidden");
    aiNoticeBanner.classList.remove("banner-warning", "banner-info");
  }

  evidenceMatchStatus.textContent = "Source Locked";
  evidenceMatchStatus.className = "status-pill status-verified";

  updateIntelligence(data);
  const evidenceSpans = (data.findings || [])
    .flatMap((f) => [f.evidence, ...(f.additional_evidence || [])])
    .filter(Boolean);
  renderOriginalViewer(data.original_text, evidenceSpans, false);
  renderScopeRadar(data.scope_radar);
  renderFindings(data.findings, data.ai_suggestions || []);
  renderBrief(data.brief, data.findings);
  renderChecklist(data.checklist);
  renderChecklistAcceptance(data.brief);
  renderQuestions(data.questions);
}

/* Safe DOM-only rendering of untouched original_text with one or more exact [start, end] highlights */
function renderOriginalViewer(text, spans, scrollToFirst = true) {
  originalViewer.innerHTML = "";
  const validSpans = (spans || [])
    .filter((sp) => sp && typeof sp.start === "number" && typeof sp.end === "number" && sp.end > sp.start)
    .slice()
    .sort((a, b) => a.start - b.start);

  if (validSpans.length === 0) {
    originalViewer.textContent = text;
    return;
  }

  let cursor = 0;
  let firstMark = null;
  validSpans.forEach((sp) => {
    const start = Math.max(cursor, sp.start);
    const end = Math.min(text.length, sp.end);
    if (end <= start) return;
    if (start > cursor) {
      originalViewer.appendChild(document.createTextNode(text.slice(cursor, start)));
    }
    const mark = document.createElement("mark");
    mark.className = "evidence-hl";
    mark.textContent = text.slice(start, end);
    originalViewer.appendChild(mark);
    if (!firstMark) firstMark = mark;
    cursor = end;
  });

  if (cursor < text.length) {
    originalViewer.appendChild(document.createTextNode(text.slice(cursor)));
  }

  if (firstMark && scrollToFirst) {
    firstMark.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }
}

function inspectFinding(finding) {
  if (!currentReview) return;
  selectedFindingId = finding.id;

  const spans = [];
  if (finding.evidence) spans.push(finding.evidence);
  if (Array.isArray(finding.additional_evidence)) {
    finding.additional_evidence.forEach((sp) => spans.push(sp));
  }

  renderOriginalViewer(currentReview.original_text, spans);
  evidenceInspector.classList.remove("hidden");

  const labelEl = document.getElementById("inspectorLabel");
  labelEl.className = `badge badge-${finding.label}`;
  labelEl.textContent =
    finding.polarity === "excluded"
      ? `${finding.label} · Excluded`
      : finding.label;

  const offsetEl = document.getElementById("inspectorOffset");
  const quoteEl = document.getElementById("inspectorQuote");

  if (spans.length > 0) {
    const allMatch = spans.every(
      (sp) => currentReview.original_text.slice(sp.start, sp.end) === sp.quote
    );
    evidenceMatchStatus.textContent = allMatch ? "Exact Match Verified" : "Offset Warning";
    evidenceMatchStatus.className = `status-pill ${allMatch ? "status-verified" : "status-gap"}`;

    offsetEl.textContent = spans.map((sp) => `chars ${sp.start}–${sp.end}`).join(" · ");
    quoteEl.textContent = spans.map((sp) => `"${sp.quote}"`).join("   |   ");
  } else {
    evidenceMatchStatus.textContent = "Unstated Gap";
    evidenceMatchStatus.className = "status-pill status-gap";
    offsetEl.textContent = "No source quotation";
    quoteEl.textContent = "No matching phrase exists in the original request (Missing decision).";
  }

  const expl = finding.reason || finding.detail || finding.title;
  document.getElementById("inspectorExplanation").textContent = expl;

  let action = "Keep in confirmed project brief.";
  if (finding.label === "Unclear") {
    action = "Ask the client to clarify using the Client Questions tab.";
  } else if (finding.label === "Missing") {
    action = "Confirm this decision with the client or record via ClarifyLoop.";
  } else if (finding.polarity === "excluded") {
    action = "Preserve under Exclusions so it is not scoped as a deliverable.";
  } else if (finding.source === "ai_suggestion") {
    action = "Human review required before accepting into the brief.";
  }
  document.getElementById("inspectorAction").textContent = action;

  document.querySelectorAll("#findingsList .card, #aiSuggestionsList .card").forEach((el) => {
    el.classList.toggle("card-selected", el.dataset.fid === finding.id);
  });
}

function renderScopeRadar(radar) {
  document.getElementById("overallScoreBadge").textContent = `${radar.overall_score}%`;
  const fill = document.getElementById("overallProgressBar");
  fill.style.width = `${radar.overall_score}%`;
  document.getElementById("overallProgressWrap").setAttribute("aria-valuenow", String(radar.overall_score));

  const ring = document.getElementById("scoreRing");
  if (ring) ring.style.setProperty("--pct", String(radar.overall_score));

  const coverageValue = document.getElementById("intelCoverageValue");
  if (coverageValue) coverageValue.textContent = `${radar.overall_score}% Coverage`;
  const coverageBar = document.getElementById("intelCoverageBar");
  if (coverageBar) coverageBar.style.width = `${radar.overall_score}%`;
  const coverageMeta = document.getElementById("intelCoverageMeta");
  if (coverageMeta) {
    coverageMeta.textContent = radar.overall_score >= 80 ? "Strong stated coverage" : "8 weighted categories";
  }

  const gaps = radar.critical_gaps || [];
  document.getElementById("criticalGapsText").textContent = gaps.length
    ? `Critical gaps requiring attention: ${gaps.join(", ")}`
    : "All critical decision categories have stated coverage.";

  const projectType = document.getElementById("projectTypeText");
  if (projectType) {
    const label = radar.project_type_label || "Unspecified";
    const reason = radar.project_type_reason || "";
    projectType.textContent = reason
      ? `Detected project type: ${label}. ${reason}`
      : `Detected project type: ${label}.`;
  }

  const grid = document.getElementById("categoryGrid");
  grid.innerHTML = "";
  radar.categories.forEach((cat) => {
    const card = document.createElement("div");
    card.className = "cat-card";

    const top = document.createElement("div");
    top.className = "cat-card-top";

    const name = document.createElement("span");
    name.className = "cat-name";
    name.textContent = cat.category;

    const score = document.createElement("span");
    score.className = `cat-score cat-${cat.status}`;
    score.textContent = `${cat.score}% · ${cat.status.toUpperCase()}`;

    top.appendChild(name);
    top.appendChild(score);

    const meta = document.createElement("div");
    meta.className = "cat-meta";
    const desc = CATEGORY_DESCRIPTIONS[cat.category] || "";
    const excluded = cat.excluded_count || 0;
    const answered = cat.user_provided_count || 0;
    const excludedText = excluded > 0 ? `, ${excluded} excluded` : "";
    const answeredText = answered > 0 ? `, ${answered} user-provided` : "";
    const weightText = typeof cat.weight === "number" ? `Weight ${cat.weight}% · ` : "";
    meta.textContent = `${weightText}${desc} (${cat.confirmed_count} confirmed, ${cat.unclear_count} unclear, ${cat.missing_count} missing${answeredText}${excludedText})`;

    const why = document.createElement("div");
    why.className = "cat-why";
    why.textContent = `Why it matters: ${cat.why_it_matters || CATEGORY_WHY_IT_MATTERS[cat.category] || "Supports accurate scoping."}`;

    const note = document.createElement("div");
    note.className = `cat-note cat-note-${cat.status}`;
    note.textContent = cat.coverage_explanation || "";

    const bar = document.createElement("div");
    bar.className = `cat-bar cat-bar-${cat.status}`;
    const barFill = document.createElement("span");
    barFill.className = "cat-bar-fill";
    barFill.style.width = `${cat.score}%`;
    bar.appendChild(barFill);

    card.appendChild(top);
    card.appendChild(meta);
    card.appendChild(why);
    if (note.textContent) card.appendChild(note);
    card.appendChild(bar);
    grid.appendChild(card);
  });
}

function renderFindings(findings, aiSuggestions) {
  document.getElementById("findingsCount").textContent = findings.length;
  document.getElementById("filterCount-all").textContent = findings.length;
  document.getElementById("filterCount-Confirmed").textContent =
    findings.filter((f) => f.label === "Confirmed").length;
  document.getElementById("filterCount-Unclear").textContent =
    findings.filter((f) => f.label === "Unclear").length;
  document.getElementById("filterCount-Missing").textContent =
    findings.filter((f) => f.label === "Missing").length;

  const list = document.getElementById("findingsList");
  list.innerHTML = "";

  const filtered = activeFilter === "all"
    ? findings
    : findings.filter((f) => f.label === activeFilter);

  if (filtered.length === 0) {
    const empty = document.createElement("div");
    empty.className = "card";
    empty.textContent = `No ${activeFilter.toLowerCase()} findings in this request.`;
    list.appendChild(empty);
  } else {
    filtered.forEach((f) => list.appendChild(createFindingCard(f)));
  }

  const aiSec = document.getElementById("aiSuggestionsSection");
  const aiList = document.getElementById("aiSuggestionsList");
  aiList.innerHTML = "";
  if (aiSuggestions.length > 0) {
    aiSec.classList.remove("hidden");
    aiSuggestions.forEach((s) => aiList.appendChild(createFindingCard(s)));
  } else {
    aiSec.classList.add("hidden");
  }
}

function createFindingCard(f) {
  const card = document.createElement("div");
  card.className = `card card-clickable ${selectedFindingId === f.id ? "card-selected" : ""}`;
  card.dataset.fid = f.id;
  card.tabIndex = 0;
  card.setAttribute("role", "button");
  card.title = f.evidence
    ? "Click to inspect and highlight exact quotation in EvidenceLock"
    : "Click to inspect gap details";

  const onSelect = () => inspectFinding(f);
  card.addEventListener("click", onSelect);
  card.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onSelect();
    }
  });

  const top = document.createElement("div");
  top.className = "card-top";

  const titleWrap = document.createElement("div");
  titleWrap.className = "card-title-wrap";
  const catEl = document.createElement("span");
  catEl.className = "card-cat";
  catEl.textContent = f.category;
  const titleEl = document.createElement("span");
  titleEl.className = "card-title";
  titleEl.textContent = f.title;
  titleWrap.appendChild(catEl);
  titleWrap.appendChild(titleEl);

  const badges = document.createElement("div");
  badges.className = "card-badges";

  const labelBadge = document.createElement("span");
  labelBadge.className = `badge badge-${f.label}`;
  labelBadge.textContent = f.label;
  badges.appendChild(labelBadge);

  if (f.polarity === "excluded") {
    const exclBadge = document.createElement("span");
    exclBadge.className = "badge badge-excluded";
    exclBadge.textContent = "Excluded";
    badges.appendChild(exclBadge);
  } else if (f.polarity === "constraint") {
    const cBadge = document.createElement("span");
    cBadge.className = "badge badge-constraint";
    cBadge.textContent = "Constraint";
    badges.appendChild(cBadge);
  }

  if (f.source === "ai_suggestion") {
    const aiBadge = document.createElement("span");
    aiBadge.className = "badge badge-ai";
    aiBadge.textContent = "AI · Review";
    badges.appendChild(aiBadge);
  }
  if (resolvedFindingIds.has(f.id)) {
    const resBadge = document.createElement("span");
    resBadge.className = "badge badge-user";
    resBadge.textContent = "Clarified";
    badges.appendChild(resBadge);
  }

  top.appendChild(titleWrap);
  top.appendChild(badges);
  card.appendChild(top);

  const reasonText = f.reason || (f.label === "Missing" ? "Not stated in the client request." : f.detail);
  if (reasonText && (!f.evidence || reasonText !== f.evidence.quote)) {
    const reasonEl = document.createElement("p");
    reasonEl.className = "card-reason";
    reasonEl.textContent = reasonText;
    card.appendChild(reasonEl);
  }

  const allSpans = [];
  if (f.evidence) allSpans.push(f.evidence);
  if (Array.isArray(f.additional_evidence)) {
    f.additional_evidence.forEach((sp) => allSpans.push(sp));
  }

  if (allSpans.length > 0) {
    const qRow = document.createElement("div");
    qRow.className = "quote-row";
    allSpans.forEach((sp) => {
      const chip = document.createElement("span");
      chip.className = "quote-chip";
      chip.textContent = `"${sp.quote}" [${sp.start}:${sp.end}]`;
      qRow.appendChild(chip);
    });
    card.appendChild(qRow);
  }

  const hint = document.createElement("div");
  hint.className = "card-action-hint";
  hint.textContent = allSpans.length > 0
    ? "Highlight in EvidenceLock →"
    : "Action: Clarify with client →";
  card.appendChild(hint);

  return card;
}

function renderBrief(brief, findings = []) {
  const container = document.getElementById("briefFields");
  container.innerHTML = "";
  const schema = [
    ["objective", "Project Objective", brief.objective],
    ["target_users", "Target Users", brief.target_users],
    ["deliverables", "Confirmed Deliverables", (brief.deliverables || []).join("\n") || "To be confirmed"],
    ["functional_requirements", "Functional Requirements", (brief.functional_requirements || []).join("\n") || "To be confirmed"],
    ["ui_ux", "UI / UX", brief.ui_ux],
    ["technical_requirements", "Technical & Integrations", brief.technical_requirements],
    ["data_security", "Data, Security & Privacy", brief.data_security],
    ["exclusions", "Exclusions (Not Included)", (brief.exclusions || []).join("\n") || "None stated"],
    ["constraints", "Constraints", (brief.constraints || []).join("\n") || "None stated"],
    ["budget", "Budget", brief.budget],
    ["timeline", "Timeline", brief.timeline],
    ["content_and_responsibilities", "Content & Responsibilities", brief.content_and_responsibilities],
    ["acceptance_criteria", "Acceptance Criteria", brief.acceptance_criteria],
  ];

  schema.forEach(([key, labelText, val]) => {
    const wrap = document.createElement("div");
    wrap.className = "brief-field";

    const lbl = document.createElement("label");
    lbl.htmlFor = `brief_${key}`;
    const nameSpan = document.createElement("span");
    nameSpan.textContent = labelText;

    const badgesWrap = document.createElement("span");
    const sourceBadge = document.createElement("span");
    sourceBadge.id = `src_${key}`;
    sourceBadge.className = "badge badge-rules";
    sourceBadge.textContent = "from request";

    const tagSpan = document.createElement("span");
    tagSpan.id = `tag_${key}`;
    tagSpan.className = "badge badge-user hidden";
    tagSpan.textContent = "user-provided";

    badgesWrap.appendChild(sourceBadge);
    badgesWrap.appendChild(tagSpan);
    lbl.appendChild(nameSpan);
    lbl.appendChild(badgesWrap);

    const ta = document.createElement("textarea");
    ta.id = `brief_${key}`;
    ta.value = val;
    ta.addEventListener("input", () => {
      userEditedFields.add(key);
      tagSpan.classList.remove("hidden");
      sourceBadge.classList.add("hidden");
    });

    wrap.appendChild(lbl);
    wrap.appendChild(ta);
    container.appendChild(wrap);
  });

  renderOpenItems(brief.open_items || []);
  renderBriefContext(findings);
}

function renderBriefContext(findings) {
  const active = (findings || []).filter((f) => !resolvedFindingIds.has(f.id));

  const unclearList = document.getElementById("briefUnclearList");
  if (unclearList) {
    unclearList.innerHTML = "";
    const unclear = active.filter((f) => f.label === "Unclear");
    if (unclear.length === 0) {
      const li = document.createElement("li");
      li.className = "muted-xs";
      li.textContent = "No unclear requirements detected.";
      unclearList.appendChild(li);
    } else {
      unclear.forEach((f) => {
        const li = document.createElement("li");
        const category = document.createElement("strong");
        category.textContent = `${f.category}: `;
        const detail = document.createElement("span");
        detail.textContent = f.title;
        li.appendChild(category);
        li.appendChild(detail);
        if (f.evidence?.quote) {
          const quote = document.createElement("q");
          quote.textContent = f.evidence.quote;
          li.appendChild(document.createTextNode(" — "));
          li.appendChild(quote);
        }
        unclearList.appendChild(li);
      });
    }
  }

  const evidenceList = document.getElementById("briefEvidenceList");
  if (evidenceList) {
    evidenceList.innerHTML = "";
    const seen = new Set();
    active.forEach((f) => {
      [f.evidence, ...(f.additional_evidence || [])].forEach((span) => {
        if (!span || typeof span.start !== "number" || typeof span.end !== "number") return;
        const key = `${span.start}:${span.end}:${span.quote}`;
        if (seen.has(key)) return;
        seen.add(key);
        const li = document.createElement("li");
        const meta = document.createElement("span");
        meta.className = "evidence-meta";
        meta.textContent = `${f.category} · ${f.title}`;
        const quote = document.createElement("q");
        quote.textContent = span.quote;
        li.appendChild(meta);
        li.appendChild(quote);
        evidenceList.appendChild(li);
      });
    });
    if (seen.size === 0) {
      const li = document.createElement("li");
      li.className = "muted-xs";
      li.textContent = "No exact quotations available.";
      evidenceList.appendChild(li);
    }
  }
}

function renderChecklistAcceptance(brief) {
  const text = document.getElementById("checklistAcceptanceText");
  if (!text) return;
  const value = String(brief?.acceptance_criteria || "").trim();
  text.textContent =
    value && value !== "To be confirmed"
      ? value
      : "Not stated yet — confirm acceptance criteria with the client before sign-off.";
}

function renderOpenItems(items) {
  const openBox = document.getElementById("openItemsBox");
  const openList = document.getElementById("openItemsList");
  openList.innerHTML = "";
  if (items.length > 0) {
    openBox.classList.remove("hidden");
    items.forEach((item) => {
      const li = document.createElement("li");
      li.textContent = item;
      openList.appendChild(li);
    });
  } else {
    openBox.classList.add("hidden");
  }
}

function updateChecklistProgress(total) {
  let checked = 0;
  for (let i = 0; i < total; i++) {
    if (checklistDoneState.get(i)) checked += 1;
  }
  const prog = document.getElementById("checklistProgress");
  if (prog) {
    prog.textContent = total > 0 ? `${checked} of ${total} items checked` : "";
  }
}

function renderChecklist(items) {
  const ul = document.getElementById("checklistItems");
  ul.innerHTML = "";
  const all = [...items, ...manualChecklistItems];
  document.getElementById("checklistCount").textContent = all.length;

  if (all.length === 0) {
    const li = document.createElement("li");
    li.className = "muted-xs";
    li.textContent = "No confirmed positive deliverables detected yet.";
    ul.appendChild(li);
    updateChecklistProgress(0);
    return;
  }

  all.forEach((item, idx) => {
    const li = document.createElement("li");

    const left = document.createElement("label");
    left.className = "checklist-left";

    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = Boolean(checklistDoneState.get(idx));

    const span = document.createElement("span");
    span.textContent = item.task;
    if (cb.checked) span.classList.add("checklist-task-done");

    cb.addEventListener("change", () => {
      checklistDoneState.set(idx, cb.checked);
      span.classList.toggle("checklist-task-done", cb.checked);
      updateChecklistProgress(all.length);
    });

    left.appendChild(cb);
    left.appendChild(span);
    li.appendChild(left);

    const badge = document.createElement("span");
    if (item.source === "user_provided") {
      badge.className = "badge badge-user";
      badge.textContent = "user-provided";
    } else {
      badge.className = "badge badge-Confirmed";
      badge.textContent = item.evidence ? `[${item.evidence.start}:${item.evidence.end}]` : "verified";
    }
    li.appendChild(badge);

    ul.appendChild(li);
  });

  updateChecklistProgress(all.length);
}

function addManualChecklistItem() {
  const inp = document.getElementById("newChecklistInput");
  const errEl = document.getElementById("checklistError");
  const val = inp.value.trim();
  errEl.classList.add("hidden");
  errEl.textContent = "";

  if (!currentReview) return;
  if (!val) {
    errEl.textContent = "Enter a deliverable description before adding.";
    errEl.classList.remove("hidden");
    inp.focus();
    return;
  }
  manualChecklistItems.push({ task: val, source: "user_provided" });
  inp.value = "";
  renderChecklist(currentReview.checklist);
  showToast("Added manual checklist item [user-provided].");
}

document.getElementById("addChecklistBtn").addEventListener("click", addManualChecklistItem);
document.getElementById("newChecklistInput").addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    addManualChecklistItem();
  }
});

function renderQuestions(questions) {
  document.getElementById("questionsCount").textContent = questions.length;
  const list = document.getElementById("questionsList");
  list.innerHTML = "";

  if (questions.length === 0) {
    const empty = document.createElement("div");
    empty.className = "card";
    empty.textContent = "No open clarification questions generated for this request.";
    list.appendChild(empty);
    return;
  }

  questions.forEach((q) => {
    const card = document.createElement("div");
    card.className = `card ${q.priority === "High" ? "card-priority-high" : ""}`;

    const top = document.createElement("div");
    top.className = "card-top";

    const titleWrap = document.createElement("div");
    titleWrap.className = "card-title-wrap";
    const catEl = document.createElement("span");
    catEl.className = "card-cat";
    catEl.textContent = `${q.category} · Blocks: ${(q.blocks || []).join(", ") || "scope"}`;
    const titleEl = document.createElement("span");
    titleEl.className = "card-title";
    titleEl.textContent = q.question;
    titleWrap.appendChild(catEl);
    titleWrap.appendChild(titleEl);

    const badge = document.createElement("span");
    badge.className = `badge badge-${q.priority}`;
    badge.textContent = `${q.priority} Priority`;

    const status = clarificationStatusFor(q.id);
    const statusBadge = document.createElement("span");
    statusBadge.className = `badge badge-status badge-status-${statusClassName(status)}`;
    statusBadge.textContent = status;
    statusBadge.title = status === "Needs Review"
      ? "Recorded but not counted as confirmed coverage."
      : status === "Resolved"
        ? "Answered and linked to the brief."
        : "No client answer submitted yet.";

    top.appendChild(titleWrap);
    top.appendChild(badge);
    top.appendChild(statusBadge);
    card.appendChild(top);

    const why = document.createElement("p");
    why.className = "card-reason";
    why.textContent = `Why it matters: ${q.why_it_matters}`;
    card.appendChild(why);

    // ClarifyLoop
    const clarifyBox = document.createElement("div");
    clarifyBox.className = "clarify-box";

    const clarifyRow = document.createElement("div");
    clarifyRow.className = "clarify-row";

    const ansInput = document.createElement("input");
    ansInput.type = "text";
    ansInput.placeholder = "ClarifyLoop: enter client's answer...";
    ansInput.setAttribute("aria-label", `Client answer for: ${q.question}`);
    ansInput.maxLength = 2000;

    const applyBtn = document.createElement("button");
    applyBtn.type = "button";
    applyBtn.className = "btn btn-secondary btn-sm";
    applyBtn.textContent = "Apply Answer";

    const inlineErr = document.createElement("div");
    inlineErr.className = "inline-error hidden";
    inlineErr.setAttribute("role", "alert");

    const appliedBox = document.createElement("div");
    appliedBox.className = "clarify-applied hidden";

    const priorAnswer = clarifiedAnswers.get(q.id);
    if (priorAnswer) {
      ansInput.value = priorAnswer;
      showAppliedAnswerBox(appliedBox, priorAnswer, null, clarificationStatusFor(q.id));
      applyBtn.textContent = "Update Answer";
    }

    const submitClarify = () => applyClarification(q, ansInput, applyBtn, inlineErr, appliedBox);
    applyBtn.addEventListener("click", submitClarify);
    ansInput.addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        e.preventDefault();
        submitClarify();
      }
    });

    clarifyRow.appendChild(ansInput);
    clarifyRow.appendChild(applyBtn);
    clarifyBox.appendChild(clarifyRow);
    clarifyBox.appendChild(inlineErr);
    clarifyBox.appendChild(appliedBox);
    card.appendChild(clarifyBox);

    list.appendChild(card);
  });
}

function clarificationStatusFor(questionId) {
  return clarificationStatuses.get(questionId) || (clarifiedAnswers.has(questionId) ? "Answered" : "Unanswered");
}

function statusClassName(status) {
  return String(status || "Unanswered").toLowerCase().replace(/\s+/g, "-");
}

function getClarificationStatusRows() {
  const rows = [];
  const seen = new Set();
  submittedClarifications.forEach((item, qid) => {
    seen.add(qid);
    rows.push({
      question_id: qid,
      category: item.question_category || "Uncategorised",
      question: item.question_text || "",
      answer: item.client_answer || "",
      status: clarificationStatusFor(qid),
    });
  });
  ((currentReview && currentReview.questions) || []).forEach((q) => {
    if (seen.has(q.id)) return;
    rows.push({
      question_id: q.id,
      category: q.category,
      question: q.question,
      answer: "",
      status: clarificationStatusFor(q.id),
    });
  });
  return rows;
}

function showAppliedAnswerBox(box, answerText, change, status) {
  box.innerHTML = "";
  const needsReview = status === "Needs Review";
  const left = document.createElement("span");
  left.textContent = needsReview
    ? "Recorded for review — not counted as confirmed coverage"
    : change
      ? `Applied to brief (${change.brief_field}): "${answerText}"`
      : `Applied to brief: "${answerText}"`;
  const right = document.createElement("span");
  right.className = `badge ${needsReview ? "badge-status-needs-review" : "badge-user"}`;
  right.textContent = needsReview
    ? "Needs Review · original text untouched"
    : `${status || "Resolved"} · original text untouched`;
  box.appendChild(left);
  box.appendChild(right);
  box.classList.remove("hidden");
  box.classList.toggle("needs-review", needsReview);
}

function renderClarifyHistory() {
  const box = document.getElementById("clarifyHistoryBox");
  const list = document.getElementById("clarifyHistoryList");
  if (!box || !list) return;
  list.innerHTML = "";
  if (clarificationHistory.length === 0) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");
  clarificationHistory.forEach((entry) => {
    const delta = entry.scoreAfter - entry.scoreBefore;
    const sign = delta >= 0 ? "+" : "";

    const li = document.createElement("li");
    li.className = "history-item";

    const top = document.createElement("div");
    top.className = "history-item-top";

    const version = document.createElement("span");
    version.className = "history-version";
    version.textContent = `v${entry.version}`;

    const time = document.createElement("span");
    time.className = "history-time";
    time.textContent = entry.at;

    const deltaEl = document.createElement("span");
    deltaEl.className = "history-delta";
    deltaEl.textContent = `${sign}${delta} pts`;

    const status = entry.status || "Resolved";
    const statusEl = document.createElement("span");
    statusEl.className = `badge badge-status badge-status-${statusClassName(status)}`;
    statusEl.textContent = status;

    top.appendChild(version);
    top.appendChild(time);
    top.appendChild(deltaEl);
    top.appendChild(statusEl);

    const score = document.createElement("span");
    score.className = "history-score";
    score.textContent = `Coverage ${entry.scoreBefore}% → ${entry.scoreAfter}%`;

    li.appendChild(top);
    li.appendChild(score);

    if (entry.answer) {
      const answerEl = document.createElement("p");
      answerEl.className = "history-answer";
      answerEl.textContent = `Client answer (user-provided): "${entry.answer}"`;
      if (entry.question) answerEl.title = `Linked question: ${entry.question}`;
      li.appendChild(answerEl);
    }

    if ((entry.changes || []).length > 0) {
      const changes = document.createElement("ul");
      changes.className = "history-changes";
      entry.changes.forEach((c) => {
        const item = document.createElement("li");
        item.textContent = `${c.category} → ${c.brief_field}: "${c.after}"`;
        changes.appendChild(item);
      });
      li.appendChild(changes);
    }

    list.appendChild(li);
  });
}

async function applyClarification(q, ansInput, applyBtn, inlineErr, appliedBox) {
  inlineErr.classList.add("hidden");
  inlineErr.textContent = "";

  const answer = ansInput.value.trim();
  if (!currentReview) return;
  if (!answer) {
    inlineErr.textContent = "Please enter the client's answer before applying.";
    inlineErr.classList.remove("hidden");
    ansInput.focus();
    return;
  }

  applyBtn.disabled = true;
  applyBtn.textContent = "Re-evaluating...";

  const previousClarification = submittedClarifications.get(q.id) || null;
  submittedClarifications.set(q.id, {
    question_id: q.id,
    question_category: q.category,
    question_text: q.question,
    client_answer: answer,
  });

  try {
    const res = await fetchWithTimeout(
      "/api/clarify",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          original_text: currentReview.original_text,
          clarifications: Array.from(submittedClarifications.values()),
        }),
      },
      CLARIFY_TIMEOUT_MS,
      () => {
        applyBtn.textContent = "Waking server…";
      }
    );

    let data = null;
    try {
      data = await res.json();
    } catch (_) {
      data = null;
    }

    if (!res.ok) {
      if (previousClarification) submittedClarifications.set(q.id, previousClarification);
      else submittedClarifications.delete(q.id);
      inlineErr.textContent = data?.message || `Could not apply clarification (HTTP ${res.status}).`;
      inlineErr.classList.remove("hidden");
      applyBtn.disabled = false;
      applyBtn.textContent = clarifiedAnswers.has(q.id) ? "Update Answer" : "Apply Answer";
      return;
    }

    // The backend replays every session answer, so pick the change that
    // belongs to this question instead of assuming it is the first one.
    const change =
      (data.changes || []).find((c) => c.question_id === q.id) ||
      (data.changes || [])[data.changes.length - 1] ||
      null;
    const appliedEntry =
      (data.clarification_answers || []).find((a) => a.question_id === q.id) || null;
    const appliedStatus =
      (appliedEntry && appliedEntry.status === "needs_review") ||
      (change && change.accepted === false)
        ? "Needs Review"
        : "Resolved";
    clarificationStatuses.set(q.id, appliedStatus);
    const fieldKey = change ? change.brief_field : "constraints";
    const ta = document.getElementById(`brief_${fieldKey}`);
    const tag = document.getElementById(`tag_${fieldKey}`);
    const src = document.getElementById(`src_${fieldKey}`);
    const resolved = change ? change.after : answer;

    if (ta) {
      // Preserve a manual edit made in this session; otherwise trust the
      // server's re-evaluated field value.
      if (userEditedFields.has(fieldKey) && ta.value && ta.value !== (change?.before || "")) {
        if (!ta.value.toLowerCase().includes(answer.toLowerCase())) {
          ta.value = `${ta.value}\n${answer}`;
        }
      } else {
        ta.value = resolved;
      }
      if (appliedStatus !== "Needs Review") {
        userEditedFields.add(fieldKey);
      }
    }
    if (appliedStatus !== "Needs Review") {
      if (tag) tag.classList.remove("hidden");
      if (src) src.classList.add("hidden");
    }

    // Re-evaluate the brief, radar, open items, and remaining questions.
    const previousOverall = currentReview.scope_radar?.overall_score ?? 0;
    if (data.updated_brief) {
      currentReview.brief = data.updated_brief;
      renderOpenItems(data.updated_brief.open_items || []);
    }
    (data.resolved_finding_ids || []).forEach((id) => resolvedFindingIds.add(id));
    renderBriefContext(currentReview.findings || []);
    renderChecklistAcceptance(data.updated_brief || currentReview.brief);
    if (data.updated_scope_radar) {
      currentReview.scope_radar = data.updated_scope_radar;
      renderScopeRadar(currentReview.scope_radar);
    }
    updateIntelligence(currentReview);
    renderFindings(currentReview.findings || [], currentReview.ai_suggestions || []);
    if (data.remaining_questions) {
      currentReview.questions = data.remaining_questions;
    }

    clarifiedAnswers.set(q.id, answer);
    clarificationHistory.push({
      version: clarificationHistory.length + 1,
      at: new Date().toLocaleTimeString(),
      questionId: q.id,
      question: q.question,
      answer: answer,
      source: "user_provided",
      status: appliedStatus,
      changes: (data.changes || []).filter(
        (c) => !q.id || c.question_id === q.id
      ),
      resolved: data.resolved_categories || [],
      scoreBefore: previousOverall,
      scoreAfter: data.summary?.score_after ?? previousOverall,
    });
    renderClarifyHistory();
    showAppliedAnswerBox(appliedBox, answer, change, appliedStatus);

    const delta = (data.summary?.score_after ?? previousOverall) - previousOverall;
    const sign = delta >= 0 ? "+" : "";
    if (appliedStatus === "Needs Review") {
      showToast("Answer recorded for review — not counted as confirmed coverage.");
    } else {
      showToast(
        `Clarification resolved and linked (coverage ${sign}${delta}%). Original text untouched.`
      );
    }

    // Re-render questions so resolved categories disappear.
    renderQuestions(currentReview.questions);
  } catch (error) {
    if (previousClarification) submittedClarifications.set(q.id, previousClarification);
    else submittedClarifications.delete(q.id);
    inlineErr.textContent = isTimeoutError(error)
      ? "The API took too long to respond while re-evaluating. Please retry."
      : "Network error while contacting /api/clarify. Please retry.";
    inlineErr.classList.remove("hidden");
    applyBtn.disabled = false;
    applyBtn.textContent = clarifiedAnswers.has(q.id) ? "Update Answer" : "Apply Answer";
  }
}

/* Tab & Filter Switching */
const tabButtons = Array.from(document.querySelectorAll(".tab-btn"));

function activateTab(btn) {
  tabButtons.forEach((b) => {
    b.classList.remove("active");
    b.setAttribute("aria-selected", "false");
  });
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
  btn.classList.add("active");
  btn.setAttribute("aria-selected", "true");
  document.getElementById(`tab-${btn.dataset.tab}`).classList.remove("hidden");
}

tabButtons.forEach((btn, idx) => {
  btn.addEventListener("click", () => activateTab(btn));
  btn.addEventListener("keydown", (e) => {
    if (e.key === "ArrowRight") {
      e.preventDefault();
      const next = tabButtons[(idx + 1) % tabButtons.length];
      next.focus();
      activateTab(next);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      const prev = tabButtons[(idx - 1 + tabButtons.length) % tabButtons.length];
      prev.focus();
      activateTab(prev);
    }
  });
});

document.querySelectorAll(".filter-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    activeFilter = btn.dataset.filter;
    if (currentReview) {
      renderFindings(currentReview.findings, currentReview.ai_suggestions || []);
    }
  });
});

/* Structured Export Builders (TXT, Markdown, Print-ready PDF) */
const BRIEF_FIELDS_ORDER = [
  ["objective", "Project Objective"],
  ["target_users", "Target Users"],
  ["deliverables", "Confirmed Deliverables"],
  ["functional_requirements", "Functional Requirements"],
  ["ui_ux", "UI / UX"],
  ["technical_requirements", "Technical & Integrations"],
  ["data_security", "Data, Security & Privacy"],
  ["exclusions", "Exclusions (Not Included)"],
  ["constraints", "Constraints"],
  ["budget", "Budget"],
  ["timeline", "Timeline"],
  ["content_and_responsibilities", "Content & Responsibilities"],
  ["acceptance_criteria", "Acceptance Criteria"],
];

function getBriefFieldValue(key) {
  return document.getElementById(`brief_${key}`)?.value || "To be confirmed";
}

function buildPlainTextReport() {
  if (!currentReview) return "";
  const lines = [
    "BRIEFREADY PROJECT BRIEF",
    "========================",
    `Project Type: ${currentReview.scope_radar.project_type_label} (${currentReview.scope_radar.project_type})`,
    `ScopeRadar Coverage: ${currentReview.scope_radar.overall_score}%`,
    "",
    "ORIGINAL CLIENT REQUEST (VERBATIM — NEVER MODIFIED)",
    "--------------------------------------------------",
    currentReview.original_text,
    "",
    "SCOPERADAR CATEGORY COVERAGE (WEIGHTED)",
    "--------------------------------------",
  ];
  (currentReview.scope_radar.categories || []).forEach((c) => {
    const userTag = c.user_provided_count
      ? ` · ${c.user_provided_count} user-provided`
      : "";
    lines.push(`- ${c.category}: ${c.score}% (${c.status}, weight ${c.weight}%)${userTag}`);
  });
  if ((currentReview.scope_radar.critical_gaps || []).length) {
    lines.push("", `Critical gaps: ${currentReview.scope_radar.critical_gaps.join("; ")}`);
  }
  lines.push("", "PROJECT OVERVIEW & BRIEF", "------------------------");
  BRIEF_FIELDS_ORDER.forEach(([key, title]) => {
    const val = getBriefFieldValue(key);
    const tag = userEditedFields.has(key) ? " [user-provided]" : "";
    lines.push(`${title}${tag}:\n${val}\n`);
  });

  lines.push("CONFIRMED REQUIREMENTS & EVIDENCE QUOTATIONS", "--------------------------------------------");
  const confirmed = currentReview.findings.filter((f) => f.label === "Confirmed");
  if (confirmed.length === 0) {
    lines.push("None confirmed.\n");
  } else {
    confirmed.forEach((f) => {
      const q = f.evidence ? `"${f.evidence.quote}" [${f.evidence.start}:${f.evidence.end}]` : "";
      lines.push(`- [${f.category}] ${f.title} (${f.polarity}) — Evidence: ${q}`);
    });
    lines.push("");
  }

  lines.push("AMBIGUOUS / CONFLICTING STATEMENTS", "----------------------------------");
  const unclear = currentReview.findings.filter((f) => f.label === "Unclear");
  if (unclear.length === 0) {
    lines.push("None detected.\n");
  } else {
    unclear.forEach((f) => {
      const quotes = [f.evidence, ...(f.additional_evidence || [])]
        .filter(Boolean)
        .map((sp) => `"${sp.quote}" [${sp.start}:${sp.end}]`)
        .join(" vs. ");
      lines.push(`- [${f.category}] ${f.title} — ${f.detail} (Evidence: ${quotes})`);
    });
    lines.push("");
  }

  lines.push("MISSING DECISIONS", "-----------------");
  const missing = currentReview.findings.filter((f) => f.label === "Missing");
  if (missing.length === 0) {
    lines.push("None.\n");
  } else {
    missing.forEach((f) => lines.push(`- [${f.category}] ${f.title}`));
    lines.push("");
  }

  lines.push("OPEN ITEMS / UNRESOLVED DECISIONS (NOT CONFIRMED)", "-------------------------------------------------");
  const openItems = (currentReview.brief && currentReview.brief.open_items) || [];
  if (openItems.length === 0) {
    lines.push("None outstanding.\n");
  } else {
    openItems.forEach((item) => lines.push(`- [Not confirmed] ${item}`));
    lines.push("");
  }

  lines.push("CLIENT CLARIFICATION QUESTIONS (REMAINING)", "------------------------------------------");
  if (currentReview.questions.length === 0) {
    lines.push("None outstanding.\n");
  } else {
    currentReview.questions.forEach((q, idx) => {
      const status = clarificationStatusFor(q.id);
      const ans = clarifiedAnswers.get(q.id);
      lines.push(`${idx + 1}. [${q.priority}] [${status}] (${q.category}) ${q.question}`);
      if (ans) {
        lines.push(`   Answer [user-provided]: ${ans}`);
        if (status === "Needs Review") {
          lines.push("   Status: Needs Review — recorded but NOT counted as confirmed coverage.");
        }
      }
    });
    lines.push("");
  }

  lines.push("CLARIFICATION ANSWER STATUS", "---------------------------");
  const statusRows = getClarificationStatusRows();
  if (statusRows.length === 0) {
    lines.push("No answers submitted.\n");
  } else {
    statusRows.forEach((row) => {
      lines.push(`- [${row.status}] (${row.category}) ${row.question || "(question not recorded)"}`);
      if (row.answer) lines.push(`  Answer [user-provided]: ${row.answer}`);
      if (row.status === "Needs Review") {
        lines.push("  Not counted as confirmed coverage; human review required.");
      }
    });
    lines.push("");
  }

  lines.push("DEVELOPMENT CHECKLIST", "---------------------");
  const allChecklist = [...currentReview.checklist, ...manualChecklistItems];
  if (allChecklist.length === 0) {
    lines.push("No confirmed deliverables.");
  } else {
    allChecklist.forEach((item, idx) => {
      const done = checklistDoneState.get(idx) ? "x" : " ";
      const tag = item.source === "user_provided" ? " [user-provided]" : "";
      lines.push(`- [${done}] ${item.task}${tag}`);
    });
  }
  lines.push("");
  lines.push("AI SUGGESTIONS (AWAITING HUMAN REVIEW)", "--------------------------------------");
  const aiSuggestions = currentReview.ai_suggestions || [];
  if (aiSuggestions.length === 0) {
    lines.push("None.\n");
  } else {
    aiSuggestions.forEach((f) => {
      const q = f.evidence ? `"${f.evidence.quote}" [${f.evidence.start}:${f.evidence.end}]` : "";
      lines.push(`- [${f.category}] ${f.title} (${f.label}) — Evidence: ${q}`);
    });
    lines.push("");
  }

  lines.push("CLARIFYLOOP HISTORY", "-------------------");
  if (clarificationHistory.length === 0) {
    lines.push("No clarifications applied.\n");
  } else {
    clarificationHistory.forEach((entry) => {
      const delta = entry.scoreAfter - entry.scoreBefore;
      const sign = delta >= 0 ? "+" : "";
      const status = entry.status || "Resolved";
      lines.push(
        `v${entry.version} (${entry.at}) [${status}] Coverage ${entry.scoreBefore}% -> ${entry.scoreAfter}% (${sign}${delta})`
      );
      (entry.changes || []).forEach((c) => {
        const tag = status === "Needs Review" ? "[needs review — not confirmed]" : "[user-provided]";
        lines.push(`   - [${c.category}] ${c.brief_field}: "${c.after}" ${tag}`);
      });
    });
    lines.push("");
  }

  lines.push("ANALYSIS LIMITATIONS", "--------------------");
  lines.push(currentReview.metadata?.limits_notice || "Review findings before sending to a client.");
  return lines.join("\n");
}

function buildMarkdownReport() {
  if (!currentReview) return "";
  const lines = [
    "# BriefReady Project Brief",
    "",
    `> **Project Type:** ${currentReview.scope_radar.project_type_label} (${currentReview.scope_radar.project_type})`,
    `> **ScopeRadar Coverage:** ${currentReview.scope_radar.overall_score}%`,
    "",
    "## Original Client Request (verbatim — never modified)",
    "",
    "```text",
    currentReview.original_text,
    "```",
    "",
    "## ScopeRadar Category Coverage",
    "",
    "| Category | Score | Status | Weight |",
    "| --- | --- | --- | --- |",
  ];
  (currentReview.scope_radar.categories || []).forEach((c) => {
    lines.push(`| ${c.category} | ${c.score}% | ${c.status} | ${c.weight}% |`);
  });
  if ((currentReview.scope_radar.critical_gaps || []).length) {
    lines.push("", `**Critical gaps:** ${currentReview.scope_radar.critical_gaps.join("; ")}`);
  }
  lines.push("", "## Project Overview", "");
  BRIEF_FIELDS_ORDER.forEach(([key, title]) => {
    const val = getBriefFieldValue(key);
    const tag = userEditedFields.has(key) ? " `[user-provided]`" : "";
    lines.push(`### ${title}${tag}`, "", val, "");
  });

  lines.push("## Confirmed Requirements & Evidence Quotations", "");
  const confirmed = currentReview.findings.filter((f) => f.label === "Confirmed");
  if (confirmed.length === 0) {
    lines.push("_None confirmed._", "");
  } else {
    confirmed.forEach((f) => {
      const q = f.evidence ? `\`"${f.evidence.quote}"\` [${f.evidence.start}:${f.evidence.end}]` : "";
      lines.push(`- **${f.category}** — ${f.title} (${f.polarity}): ${q}`);
    });
    lines.push("");
  }

  lines.push("## Ambiguous & Conflicting Statements", "");
  const unclear = currentReview.findings.filter((f) => f.label === "Unclear");
  if (unclear.length === 0) {
    lines.push("_None detected._", "");
  } else {
    unclear.forEach((f) => {
      const quotes = [f.evidence, ...(f.additional_evidence || [])]
        .filter(Boolean)
        .map((sp) => `\`"${sp.quote}"\` [${sp.start}:${sp.end}]`)
        .join(" vs. ");
      lines.push(`- **${f.category}** — ${f.title}: ${f.detail} (${quotes})`);
    });
    lines.push("");
  }

  lines.push("## Missing Decisions", "");
  const missing = currentReview.findings.filter((f) => f.label === "Missing");
  if (missing.length === 0) {
    lines.push("_None._", "");
  } else {
    missing.forEach((f) => lines.push(`- **${f.category}** — ${f.title}`));
    lines.push("");
  }

  lines.push("## Open Items / Unresolved Decisions (Not Confirmed)", "");
  const openItems = (currentReview.brief && currentReview.brief.open_items) || [];
  if (openItems.length === 0) {
    lines.push("_None outstanding._", "");
  } else {
    openItems.forEach((item) => lines.push(`- **[Not confirmed]** ${item}`));
    lines.push("");
  }

  lines.push("## Client Questions (Remaining)", "");
  if (currentReview.questions.length === 0) {
    lines.push("_None outstanding._", "");
  } else {
    currentReview.questions.forEach((q, idx) => {
      const status = clarificationStatusFor(q.id);
      const ans = clarifiedAnswers.get(q.id);
      lines.push(`${idx + 1}. **[${q.priority}]** \`[${status}]\` (${q.category}) ${q.question}`);
      if (ans) {
        lines.push(`   - Answer \`[user-provided]\`: ${ans}`);
        if (status === "Needs Review") {
          lines.push("   - **Needs Review:** recorded but **not counted as confirmed coverage.**");
        }
      }
    });
    lines.push("");
  }

  lines.push("## Clarification Answer Status", "");
  const statusRows = getClarificationStatusRows();
  if (statusRows.length === 0) {
    lines.push("_No answers submitted._", "");
  } else {
    statusRows.forEach((row) => {
      lines.push(`- \`[${row.status}]\` **${row.category}** — ${row.question || "(question not recorded)"}`);
      if (row.answer) lines.push(`  - Answer \`[user-provided]\`: ${row.answer}`);
      if (row.status === "Needs Review") {
        lines.push("  - **Not counted as confirmed coverage;** human review required.");
      }
    });
    lines.push("");
  }

  lines.push("## Development Checklist", "");
  const allChecklist = [...currentReview.checklist, ...manualChecklistItems];
  if (allChecklist.length === 0) {
    lines.push("_No confirmed deliverables._", "");
  } else {
    allChecklist.forEach((item, idx) => {
      const done = checklistDoneState.get(idx) ? "x" : " ";
      const tag = item.source === "user_provided" ? " `[user-provided]`" : "";
      lines.push(`- [${done}] ${item.task}${tag}`);
    });
    lines.push("");
  }

  lines.push("## AI Suggestions (Awaiting Human Review)", "");
  const aiSuggestions = currentReview.ai_suggestions || [];
  if (aiSuggestions.length === 0) {
    lines.push("_None._", "");
  } else {
    aiSuggestions.forEach((f) => {
      const q = f.evidence ? `\`"${f.evidence.quote}"\` [${f.evidence.start}:${f.evidence.end}]` : "";
      lines.push(`- **${f.category}** — ${f.title} (${f.label}): ${q}`);
    });
    lines.push("");
  }

  lines.push("## ClarifyLoop History", "");
  if (clarificationHistory.length === 0) {
    lines.push("_No clarifications applied._", "");
  } else {
    clarificationHistory.forEach((entry) => {
      const delta = entry.scoreAfter - entry.scoreBefore;
      const sign = delta >= 0 ? "+" : "";
      const status = entry.status || "Resolved";
      lines.push(
        `- **v${entry.version}** (${entry.at}) \`[${status}]\` — Coverage ${entry.scoreBefore}% → ${entry.scoreAfter}% (${sign}${delta})`
      );
      (entry.changes || []).forEach((c) => {
        const tag = status === "Needs Review" ? "[needs review — not confirmed]" : "[user-provided]";
        lines.push(`  - [${c.category}] ${c.brief_field}: "${c.after}" \`${tag}\``);
      });
    });
    lines.push("");
  }

  lines.push("---", "", `**Analysis Limitations:** ${currentReview.metadata?.limits_notice || ""}`);
  return lines.join("\n");
}

function downloadTextFile(filename, content, mimeType) {
  const blob = new Blob([content], { type: mimeType });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function exportPdfReport() {
  if (!currentReview) return;
  const printWin = window.open("", "_blank", "width=900,height=750");
  if (!printWin) {
    showToast("Please allow pop-ups to export the formatted PDF brief.");
    return;
  }

  const confirmed = currentReview.findings.filter((f) => f.label === "Confirmed");
  const unclear = currentReview.findings.filter((f) => f.label === "Unclear");
  const missing = currentReview.findings.filter((f) => f.label === "Missing");
  const allChecklist = [...currentReview.checklist, ...manualChecklistItems];
  const originalRequestHtml = escapeHtml(currentReview.original_text || "").replace(/\n/g, "<br/>");
  const radarRows = (currentReview.scope_radar.categories || [])
    .map((c) => {
      const userTag = c.user_provided_count
        ? ` &middot; ${c.user_provided_count} user-provided`
        : "";
      return `<li><strong>${escapeHtml(c.category)}:</strong> ${c.score}% (${escapeHtml(c.status)}, weight ${c.weight}%)${userTag}</li>`;
    })
    .join("");
  const criticalGaps = (currentReview.scope_radar.critical_gaps || []).length
    ? `<p><strong>Critical gaps:</strong> ${escapeHtml(currentReview.scope_radar.critical_gaps.join("; "))}</p>`
    : "";
  const openItemRows = ((currentReview.brief && currentReview.brief.open_items) || []).length
    ? currentReview.brief.open_items
        .map((item) => `<li><span class="tag review-tag">Not confirmed</span> ${escapeHtml(item)}</li>`)
        .join("")
    : "<li>None outstanding.</li>";
  const statusRows = getClarificationStatusRows().length
    ? getClarificationStatusRows()
        .map((row) => {
          const ans = row.answer
            ? `<div class="ans">Answer <span class="tag">user-provided</span>: ${escapeHtml(row.answer)}</div>`
            : "";
          const note = row.status === "Needs Review"
            ? `<div class="ans review-note">Not counted as confirmed coverage; human review required.</div>`
            : "";
          return `<li><span class="status-tag status-${statusClassName(row.status)}">${escapeHtml(row.status)}</span> <strong>${escapeHtml(row.category)}</strong> &mdash; ${escapeHtml(row.question || "(question not recorded)")}${ans}${note}</li>`;
        })
        .join("")
    : "<li>No answers submitted.</li>";

  const briefRows = BRIEF_FIELDS_ORDER.map(([key, title]) => {
    const val = escapeHtml(getBriefFieldValue(key)).replace(/\n/g, "<br/>");
    const tag = userEditedFields.has(key) ? `<span class="tag">user-provided</span>` : "";
    return `<div class="field"><h3>${escapeHtml(title)} ${tag}</h3><p>${val}</p></div>`;
  }).join("");

  const confirmedRows = confirmed.length
    ? confirmed.map((f) => {
        const q = f.evidence ? `<code>"${escapeHtml(f.evidence.quote)}"</code> [${f.evidence.start}:${f.evidence.end}]` : "";
        return `<li><strong>${escapeHtml(f.category)}:</strong> ${escapeHtml(f.title)} (${escapeHtml(f.polarity)}) &mdash; ${q}</li>`;
      }).join("")
    : "<li>None confirmed.</li>";

  const unclearRows = unclear.length
    ? unclear.map((f) => {
        const quotes = [f.evidence, ...(f.additional_evidence || [])]
          .filter(Boolean)
          .map((sp) => `<code>"${escapeHtml(sp.quote)}"</code> [${sp.start}:${sp.end}]`)
          .join(" vs. ");
        return `<li><strong>${escapeHtml(f.category)}:</strong> ${escapeHtml(f.title)} &mdash; ${escapeHtml(f.detail)} (${quotes})</li>`;
      }).join("")
    : "<li>None detected.</li>";

  const missingRows = missing.length
    ? missing.map((f) => `<li><strong>${escapeHtml(f.category)}:</strong> ${escapeHtml(f.title)}</li>`).join("")
    : "<li>None.</li>";

  const questionRows = currentReview.questions.length
    ? currentReview.questions.map((q) => {
        const status = clarificationStatusFor(q.id);
        const ans = clarifiedAnswers.get(q.id);
        const ansHtml = ans
          ? `<div class="ans">Answer <span class="tag">user-provided</span>: ${escapeHtml(ans)}</div>`
          : "";
        const note = status === "Needs Review"
          ? `<div class="ans review-note">Needs Review &mdash; recorded but not counted as confirmed coverage.</div>`
          : "";
        return `<li><span class="status-tag status-${statusClassName(status)}">${escapeHtml(status)}</span> <strong>[${escapeHtml(q.priority)}]</strong> (${escapeHtml(q.category)}) ${escapeHtml(q.question)}${ansHtml}${note}</li>`;
      }).join("")
    : "<li>None outstanding.</li>";

  const checklistRows = allChecklist.length
    ? allChecklist.map((item, idx) => {
        const done = checklistDoneState.get(idx) ? "&#9745;" : "&#9744;";
        const tag = item.source === "user_provided" ? ` <span class="tag">user-provided</span>` : "";
        return `<li>${done} ${escapeHtml(item.task)}${tag}</li>`;
      }).join("")
    : "<li>No confirmed deliverables.</li>";

  const aiRows = (currentReview.ai_suggestions || []).length
    ? currentReview.ai_suggestions
        .map((f) => {
          const q = f.evidence ? `<code>"${escapeHtml(f.evidence.quote)}"</code> [${f.evidence.start}:${f.evidence.end}]` : "";
          return `<li><strong>${escapeHtml(f.category)}:</strong> ${escapeHtml(f.title)} (${escapeHtml(f.label)}) &mdash; ${q}</li>`;
        })
        .join("")
    : "<li>None.</li>";

  const historyRows = clarificationHistory.length
    ? clarificationHistory
        .map((entry) => {
          const delta = entry.scoreAfter - entry.scoreBefore;
          const sign = delta >= 0 ? "+" : "";
          const changes = (entry.changes || [])
            .map((c) => `${escapeHtml(c.category)} &rarr; ${escapeHtml(c.brief_field)}: "${escapeHtml(c.after)}"`)
            .join("; ");
          const status = entry.status || "Resolved";
          const note = status === "Needs Review"
            ? `<div class="ans review-note">Recorded but not counted as confirmed coverage.</div>`
            : "";
          return `<li><span class="status-tag status-${statusClassName(status)}">${escapeHtml(status)}</span> <strong>v${entry.version}</strong> (${escapeHtml(entry.at)}) &mdash; Coverage ${entry.scoreBefore}% &rarr; ${entry.scoreAfter}% (${sign}${delta})<div class="ans">${changes}</div>${note}</li>`;
        })
        .join("")
    : "<li>No clarifications applied.</li>";

  const html = `<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <title>BriefReady Project Brief</title>
  <style>
    body { font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; color: #172033; margin: 32px; line-height: 1.5; font-size: 13px; }
    .hdr { display: flex; justify-content: space-between; align-items: baseline; border-bottom: 2px solid #2563EB; padding-bottom: 10px; margin-bottom: 18px; }
    .hdr h1 { margin: 0; font-size: 20px; color: #172033; }
    .hdr span { font-size: 12px; color: #667085; }
    h2 { font-size: 14px; text-transform: uppercase; letter-spacing: 0.05em; color: #2563EB; margin: 20px 0 8px; border-bottom: 1px solid #E5EAF1; padding-bottom: 4px; }
    .field { margin-bottom: 10px; }
    .field h3 { margin: 0 0 3px; font-size: 13px; }
    .field p { margin: 0; color: #172033; }
    .tag { display: inline-block; font-size: 10px; font-weight: 700; background: #EFF6FF; color: #2563EB; border: 1px solid #BFDBFE; padding: 1px 6px; border-radius: 999px; }
    ul, ol { margin: 6px 0 12px; padding-left: 20px; }
    li { margin-bottom: 5px; }
    code { font-family: monospace; background: #F1F5F9; padding: 1px 4px; border-radius: 3px; }
    .ans { margin-top: 3px; color: #16845B; font-size: 12px; }
    .request { margin: 6px 0 12px; padding: 10px 12px; background: #F7F9FC; border: 1px solid #E5EAF1; border-radius: 6px; white-space: normal; }
    .status-tag { display: inline-block; font-size: 10px; font-weight: 700; padding: 1px 7px; border-radius: 999px; border: 1px solid #CBD5E1; background: #F8FAFC; color: #475569; }
    .status-answered { background: #EFF6FF; border-color: #BFDBFE; color: #1D4ED8; }
    .status-resolved { background: #ECFDF5; border-color: #A7F3D0; color: #047857; }
    .status-needs-review { background: #FFF7ED; border-color: #FED7AA; color: #B45309; }
    .review-note { color: #B45309; }
    .review-tag { background: #FFF7ED; border-color: #FED7AA; color: #B45309; }
    .limits { margin-top: 22px; padding: 10px 12px; background: #F7F9FC; border: 1px solid #E5EAF1; font-size: 11.5px; color: #667085; }
    @media print { body { margin: 18px; } }
  </style>
</head>
<body>
  <div class="hdr">
    <h1>BriefReady &mdash; Evidence-Backed Project Brief</h1>
    <span>Team QuadStack &middot; ${escapeHtml(currentReview.scope_radar.project_type_label)} &middot; ScopeRadar Coverage: ${currentReview.scope_radar.overall_score}%</span>
  </div>
  <h2>Original Client Request (verbatim &mdash; never modified)</h2>
  <div class="request">${originalRequestHtml}</div>
  <h2>ScopeRadar Category Coverage</h2>
  <ul>${radarRows}</ul>
  ${criticalGaps}
  <h2>Project Overview</h2>
  ${briefRows}
  <h2>Confirmed Requirements &amp; Evidence Quotations</h2>
  <ul>${confirmedRows}</ul>
  <h2>Ambiguous &amp; Conflicting Statements</h2>
  <ul>${unclearRows}</ul>
  <h2>Missing Decisions</h2>
  <ul>${missingRows}</ul>
  <h2>Open Items / Unresolved Decisions (Not Confirmed)</h2>
  <ul>${openItemRows}</ul>
  <h2>Client Questions (Remaining)</h2>
  <ol>${questionRows}</ol>
  <h2>Clarification Answer Status</h2>
  <ul>${statusRows}</ul>
  <h2>Development Checklist</h2>
  <ul style="list-style:none;padding-left:0;">${checklistRows}</ul>
  <h2>AI Suggestions (Awaiting Human Review)</h2>
  <ul>${aiRows}</ul>
  <h2>ClarifyLoop History</h2>
  <ul>${historyRows}</ul>
  <div class="limits"><strong>Analysis Limitations:</strong> ${escapeHtml(currentReview.metadata?.limits_notice || "")}</div>
</body>
</html>`;

  printWin.document.open();
  printWin.document.write(html);
  printWin.document.close();
  printWin.focus();
  setTimeout(() => printWin.print(), 250);
}

document.getElementById("copyBriefBtn").addEventListener("click", () => {
  copyTextToClipboard(buildPlainTextReport(), "Brief copied to clipboard.");
});

document.getElementById("exportTxtBtn").addEventListener("click", () => {
  if (!currentReview) return;
  downloadTextFile("briefready_brief.txt", buildPlainTextReport(), "text/plain;charset=utf-8");
  showToast("Exported briefready_brief.txt");
});

document.getElementById("exportMdBtn").addEventListener("click", () => {
  if (!currentReview) return;
  downloadTextFile("briefready_brief.md", buildMarkdownReport(), "text/markdown;charset=utf-8");
  showToast("Exported briefready_brief.md");
});

document.getElementById("exportPdfBtn").addEventListener("click", exportPdfReport);

document.getElementById("copyChecklistBtn").addEventListener("click", () => {
  if (!currentReview) return;
  const all = [...currentReview.checklist, ...manualChecklistItems];
  const txt = all
    .map((item, idx) => `- [${checklistDoneState.get(idx) ? "x" : " "}] ${item.task}${item.source === "user_provided" ? " [user-provided]" : ""}`)
    .join("\n");
  copyTextToClipboard(txt, "Checklist copied to clipboard.");
});

document.getElementById("copyQuestionsBtn").addEventListener("click", () => {
  if (!currentReview) return;
  const txt = currentReview.questions
    .map((q, idx) => `${idx + 1}. [${q.priority}] (${q.category}) ${q.question}`)
    .join("\n");
  copyTextToClipboard(txt, "Client questions copied to clipboard.");
});

init();
