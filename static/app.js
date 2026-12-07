/* BriefReady Frontend Workspace (Aditya Deshmukh) */
let currentReview = null;
let samplesCache = [];
let activeFilter = "all";
const userEditedFields = new Set();
const manualChecklistItems = [];

const reqInput = document.getElementById("requestInput");
const charCount = document.getElementById("charCount");
const reviewBtn = document.getElementById("reviewBtn");
const clearBtn = document.getElementById("clearBtn");
const useAiToggle = document.getElementById("useAiToggle");
const errorBanner = document.getElementById("errorBanner");
const aiNoticeBanner = document.getElementById("aiNoticeBanner");
const originalViewer = document.getElementById("originalViewer");
const emptyState = document.getElementById("emptyState");
const resultsContainer = document.getElementById("resultsContainer");

async function init() {
  try {
    const [healthRes, samplesRes] = await Promise.all([
      fetch("/api/health"),
      fetch("/api/samples"),
    ]);
    if (healthRes.ok) {
      const h = await healthRes.json();
      document.getElementById("nlpStatusText").textContent =
        `Engine: ${h.nlp_engine} | AI configured: ${h.ai_configured ? "Yes" : "No (rule fallback)"}`;
    }
    if (samplesRes.ok) {
      const s = await samplesRes.json();
      samplesCache = s.samples || [];
    }
  } catch (e) {
    document.getElementById("nlpStatusText").textContent = "Engine: offline";
  }
}

reqInput.addEventListener("input", () => {
  charCount.textContent = `${reqInput.value.length} / 10,000`;
});

document.querySelectorAll(".btn-chip").forEach((btn) => {
  btn.addEventListener("click", () => {
    const idx = Number(btn.dataset.sample);
    if (samplesCache[idx]) {
      reqInput.value = samplesCache[idx].text;
      charCount.textContent = `${reqInput.value.length} / 10,000`;
      hideError();
    }
  });
});

clearBtn.addEventListener("click", () => {
  reqInput.value = "";
  charCount.textContent = "0 / 10,000";
  currentReview = null;
  userEditedFields.clear();
  manualChecklistItems.length = 0;
  hideError();
  aiNoticeBanner.classList.add("hidden");
  originalViewer.textContent = "Your original request will appear here unchanged after review.";
  emptyState.classList.remove("hidden");
  resultsContainer.classList.add("hidden");
});

reviewBtn.addEventListener("click", runReview);

async function runReview() {
  hideError();
  aiNoticeBanner.classList.add("hidden");
  userEditedFields.clear();
  manualChecklistItems.length = 0;

  try {
    const res = await fetch("/api/review", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        text: reqInput.value,
        use_ai: useAiToggle.checked,
      }),
    });
    const data = await res.json();
    if (!res.ok) {
      showError(data.message || "Could not review request.", data.detail);
      return;
    }
    currentReview = data;
    renderAll(data);
  } catch (err) {
    showError("Network error while contacting BriefReady API.");
  }
}

function showError(msg, detail) {
  errorBanner.textContent = detail ? `${msg} (${detail})` : msg;
  errorBanner.classList.remove("hidden");
}

function hideError() {
  errorBanner.classList.add("hidden");
  errorBanner.textContent = "";
}

function renderAll(data) {
  emptyState.classList.add("hidden");
  resultsContainer.classList.remove("hidden");

  if (data.metadata && data.metadata.ai_notice) {
    aiNoticeBanner.textContent = data.metadata.ai_notice;
    aiNoticeBanner.classList.remove("hidden");
  }

  renderOriginalViewer(data.original_text, null);
  renderScopeRadar(data.scope_radar);
  renderFindings(data.findings, data.ai_suggestions || []);
  renderBrief(data.brief);
  renderChecklist(data.checklist);
  renderQuestions(data.questions);
}

/* Safe DOM-only rendering of untouched original_text with optional exact [start, end] highlight */
function renderOriginalViewer(text, span) {
  originalViewer.innerHTML = "";
  if (!span) {
    originalViewer.textContent = text;
    return;
  }
  const before = document.createTextNode(text.slice(0, span.start));
  const mark = document.createElement("mark");
  mark.className = "evidence-hl";
  mark.textContent = text.slice(span.start, span.end);
  const after = document.createTextNode(text.slice(span.end));

  originalViewer.appendChild(before);
  originalViewer.appendChild(mark);
  originalViewer.appendChild(after);
  mark.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function renderScopeRadar(radar) {
  document.getElementById("overallScoreBadge").textContent = `${radar.overall_score}%`;
  document.getElementById("overallProgressBar").style.width = `${radar.overall_score}%`;
  const gaps = radar.critical_gaps || [];
  document.getElementById("criticalGapsText").textContent = gaps.length
    ? `Critical gaps: ${gaps.join(", ")}`
    : "No critical scope gaps detected.";

  const pills = document.getElementById("categoryPills");
  pills.innerHTML = "";
  radar.categories.forEach((cat) => {
    const el = document.createElement("span");
    el.className = `cat-pill cat-${cat.status}`;
    el.textContent = `${cat.category}: ${cat.status.toUpperCase()}`;
    pills.appendChild(el);
  });
}

function renderFindings(findings, aiSuggestions) {
  document.getElementById("findingsCount").textContent = findings.length;
  const list = document.getElementById("findingsList");
  list.innerHTML = "";

  const filtered = activeFilter === "all"
    ? findings
    : findings.filter((f) => f.label === activeFilter);

  filtered.forEach((f) => {
    list.appendChild(createFindingCard(f));
  });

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
  card.className = `card ${f.evidence ? "card-clickable" : ""}`;
  if (f.evidence) {
    card.tabIndex = 0;
    card.title = "Click to highlight exact quote in original text";
    const onSelect = () => renderOriginalViewer(currentReview.original_text, f.evidence);
    card.addEventListener("click", onSelect);
    card.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onSelect(); }
    });
  }

  const top = document.createElement("div");
  top.className = "card-top";

  const title = document.createElement("strong");
  title.textContent = `${f.category} — ${f.title}`;

  const badges = document.createElement("div");
  const labelBadge = document.createElement("span");
  labelBadge.className = `badge badge-${f.label}`;
  labelBadge.textContent = f.label;
  badges.appendChild(labelBadge);

  if (f.polarity === "excluded") {
    const exclBadge = document.createElement("span");
    exclBadge.className = "badge badge-excluded";
    exclBadge.style.marginLeft = "0.3rem";
    exclBadge.textContent = "Excluded";
    badges.appendChild(exclBadge);
  }

  top.appendChild(title);
  top.appendChild(badges);
  card.appendChild(top);

  if (f.evidence) {
    const q = document.createElement("div");
    q.className = "quote-chip";
    q.textContent = `Quote: "${f.evidence.quote}" [${f.evidence.start}:${f.evidence.end}]`;
    card.appendChild(q);
  } else {
    const detail = document.createElement("div");
    detail.className = "muted";
    detail.textContent = f.detail;
    card.appendChild(detail);
  }
  return card;
}

function renderBrief(brief) {
  const container = document.getElementById("briefFields");
  container.innerHTML = "";
  const schema = [
    ["objective", "Project Objective", brief.objective],
    ["deliverables", "Confirmed Deliverables", (brief.deliverables || []).join("\n") || "To be confirmed"],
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

    const tagSpan = document.createElement("span");
    tagSpan.id = `tag_${key}`;
    tagSpan.className = "badge badge-user hidden";
    tagSpan.textContent = "user-provided";

    lbl.appendChild(nameSpan);
    lbl.appendChild(tagSpan);

    const ta = document.createElement("textarea");
    ta.id = `brief_${key}`;
    ta.value = val;
    ta.addEventListener("input", () => {
      userEditedFields.add(key);
      tagSpan.classList.remove("hidden");
    });

    wrap.appendChild(lbl);
    wrap.appendChild(ta);
    container.appendChild(wrap);
  });
}

function renderChecklist(items) {
  const ul = document.getElementById("checklistItems");
  ul.innerHTML = "";
  const all = [...items, ...manualChecklistItems];
  document.getElementById("checklistCount").textContent = all.length;

  if (all.length === 0) {
    const li = document.createElement("li");
    li.className = "muted";
    li.textContent = "No confirmed deliverables yet.";
    ul.appendChild(li);
    return;
  }

  all.forEach((item) => {
    const li = document.createElement("li");
    const cb = document.createElement("input");
    cb.type = "checkbox";
    const span = document.createElement("span");
    span.textContent = item.task;
    li.appendChild(cb);
    li.appendChild(span);

    if (item.source === "user_provided") {
      const b = document.createElement("span");
      b.className = "badge badge-user";
      b.textContent = "user-provided";
      li.appendChild(b);
    }
    ul.appendChild(li);
  });
}

document.getElementById("addChecklistBtn").addEventListener("click", () => {
  const inp = document.getElementById("newChecklistInput");
  const val = inp.value.trim();
  if (!val || !currentReview) return;
  manualChecklistItems.push({ task: val, source: "user_provided" });
  inp.value = "";
  renderChecklist(currentReview.checklist);
});

function renderQuestions(questions) {
  document.getElementById("questionsCount").textContent = questions.length;
  const list = document.getElementById("questionsList");
  list.innerHTML = "";

  questions.forEach((q) => {
    const card = document.createElement("div");
    card.className = "card";

    const top = document.createElement("div");
    top.className = "card-top";
    const title = document.createElement("strong");
    title.textContent = q.question;
    const badge = document.createElement("span");
    badge.className = `badge badge-${q.priority}`;
    badge.textContent = `${q.priority} Priority`;
    top.appendChild(title);
    top.appendChild(badge);
    card.appendChild(top);

    const why = document.createElement("div");
    why.className = "muted";
    why.textContent = `${q.category} · Blocks: ${(q.blocks || []).join(", ")} — ${q.why_it_matters}`;
    card.appendChild(why);

    // ClarifyLoop Lite
    const clarifyRow = document.createElement("div");
    clarifyRow.className = "clarify-row";
    const ansInput = document.createElement("input");
    ansInput.type = "text";
    ansInput.placeholder = "ClarifyLoop: enter client's answer...";
    const applyBtn = document.createElement("button");
    applyBtn.type = "button";
    applyBtn.className = "btn-secondary btn-sm";
    applyBtn.textContent = "Apply";
    applyBtn.addEventListener("click", () => applyClarification(q, ansInput, applyBtn));

    clarifyRow.appendChild(ansInput);
    clarifyRow.appendChild(applyBtn);
    card.appendChild(clarifyRow);

    list.appendChild(card);
  });
}

async function applyClarification(q, ansInput, applyBtn) {
  const answer = ansInput.value.trim();
  if (!answer || !currentReview) return;
  const res = await fetch("/api/clarify", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      original_text: currentReview.original_text,
      question_category: q.category,
      question_text: q.question,
      client_answer: answer,
    }),
  });
  if (!res.ok) return;
  const catMap = {
    "Budget": "budget",
    "Timeline": "timeline",
    "Content & Responsibilities": "content_and_responsibilities",
    "Acceptance Criteria": "acceptance_criteria",
    "Project Type & Objective": "objective",
    "Features & Scope": "deliverables",
    "Design & References": "constraints",
  };
  const fieldKey = catMap[q.category] || "constraints";
  const ta = document.getElementById(`brief_${fieldKey}`);
  const tag = document.getElementById(`tag_${fieldKey}`);
  if (ta) {
    ta.value = ta.value === "To be confirmed" || ta.value === "None stated"
      ? answer
      : `${ta.value}\n${answer}`;
    userEditedFields.add(fieldKey);
  }
  if (tag) tag.classList.remove("hidden");
  applyBtn.textContent = "Applied";
  applyBtn.disabled = true;
}

/* Tab & filter switching */
document.querySelectorAll(".tab-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab-btn").forEach((b) => {
      b.classList.remove("active");
      b.setAttribute("aria-selected", "false");
    });
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.add("hidden"));
    btn.classList.add("active");
    btn.setAttribute("aria-selected", "true");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.remove("hidden");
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

/* Plain-text export & copy helpers */
function buildPlainTextBrief() {
  if (!currentReview) return "";
  const lines = ["BRIEFREADY PROJECT BRIEF", "========================", ""];
  const labels = [
    ["objective", "Objective"],
    ["deliverables", "Deliverables"],
    ["exclusions", "Exclusions"],
    ["constraints", "Constraints"],
    ["budget", "Budget"],
    ["timeline", "Timeline"],
    ["content_and_responsibilities", "Content & Responsibilities"],
    ["acceptance_criteria", "Acceptance Criteria"],
  ];
  labels.forEach(([key, title]) => {
    const val = document.getElementById(`brief_${key}`)?.value || "To be confirmed";
    const tag = userEditedFields.has(key) ? " [user-provided]" : "";
    lines.push(`${title}${tag}:\n${val}\n`);
  });
  return lines.join("\n");
}

document.getElementById("copyBriefBtn").addEventListener("click", () => {
  navigator.clipboard?.writeText(buildPlainTextBrief());
});

document.getElementById("exportTxtBtn").addEventListener("click", () => {
  const blob = new Blob([buildPlainTextBrief()], { type: "text/plain;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = "briefready_brief.txt";
  a.click();
});

document.getElementById("copyChecklistBtn").addEventListener("click", () => {
  if (!currentReview) return;
  const all = [...currentReview.checklist, ...manualChecklistItems];
  const txt = all
    .map((item) => `- [ ] ${item.task}${item.source === "user_provided" ? " [user-provided]" : ""}`)
    .join("\n");
  navigator.clipboard?.writeText(txt);
});

document.getElementById("copyQuestionsBtn").addEventListener("click", () => {
  if (!currentReview) return;
  const txt = currentReview.questions
    .map((q, idx) => `${idx + 1}. [${q.priority}] ${q.question}`)
    .join("\n");
  navigator.clipboard?.writeText(txt);
});

init();
