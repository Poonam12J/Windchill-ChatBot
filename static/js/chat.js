// ============================================================
//  Windchill Assistant — Chat Frontend (chat.js)
// ============================================================

"use strict";

/* ── State ── */
let allQuestions  = [];   // full list fetched from /api/questions
let isLoading     = false;

/* ── Bootstrap ── */
document.addEventListener("DOMContentLoaded", () => {
    addWelcomeMessage();
    loadQuestions();
    checkStatus();
    document.getElementById("chatInput").focus();
});

// ============================================================
//  API helpers
// ============================================================

async function loadQuestions() {
    try {
        const res   = await fetch("/api/questions");
        allQuestions = await res.json();
        renderQuestions(allQuestions);

        const n = allQuestions.length;
        document.getElementById("qpCount").textContent = n;
        document.getElementById("qaBadge").textContent = `${n} Q&As`;
    } catch (e) {
        console.error("Failed to load questions:", e);
    }
}

async function checkStatus() {
    const dot   = document.getElementById("statusDot");
    const label = document.getElementById("statusLabel");

    dot.className   = "status-dot loading";
    label.textContent = "Checking…";

    try {
        const res  = await fetch("/api/status");
        const data = await res.json();

        if (data.ollama && data.ollama.running) {
            dot.className     = "status-dot online";
            label.textContent = data.ollama.target_model_ready
                ? "AI Ready"
                : "Ollama running — model not pulled";
        } else {
            dot.className     = "status-dot offline";
            label.textContent = "AI Offline";
        }
    } catch {
        dot.className     = "status-dot offline";
        label.textContent = "Server unreachable";
    }
}

async function submitQuestion(questionText, questionId) {
    if (isLoading) return;
    isLoading = true;

    const sendBtn = document.getElementById("sendBtn");
    sendBtn.disabled = true;

    if (questionText) addUserMessage(questionText);

    const typingId = addTypingIndicator();

    const body = questionId
        ? { id: questionId }
        : { question: questionText };

    try {
        const res  = await fetch("/api/ask", {
            method:  "POST",
            headers: { "Content-Type": "application/json" },
            body:    JSON.stringify(body),
        });
        const data = await res.json();
        removeTypingIndicator(typingId);
        addBotMessage(data);
    } catch {
        removeTypingIndicator(typingId);
        addBotMessage({
            source: "error",
            answer: "⚠️ Could not reach the server. Please try again.",
            images: [],
        });
    } finally {
        isLoading        = false;
        sendBtn.disabled = false;
        document.getElementById("chatInput").focus();
    }
}

// ============================================================
//  Questions panel
// ============================================================

function renderQuestions(questions) {
    const list = document.getElementById("questionList");
    list.innerHTML = "";

    if (!questions.length) {
        list.innerHTML = '<li class="no-results">No questions available.</li>';
        return;
    }

    // Group by source_doc
    const groups = {};
    questions.forEach(q => {
        const doc = q.source_doc || "General";
        if (!groups[doc]) groups[doc] = [];
        groups[doc].push(q);
    });

    Object.entries(groups).forEach(([docName, qs]) => {
        // Section header
        const header = document.createElement("li");
        header.className  = "q-group-header";
        header.dataset.group = docName;
        header.textContent = docName;
        list.appendChild(header);

        qs.forEach(q => {
            const li = document.createElement("li");
            li.className  = "question-item";
            li.dataset.id    = q.id;
            li.dataset.group = docName;
            li.innerHTML  = `
                <span class="q-num">${q.id}</span>
                <span class="q-text">${esc(q.question)}</span>
            `;
            li.addEventListener("click", () => onQuestionClick(q));
            list.appendChild(li);
        });
    });
}

function filterQuestions(raw) {
    const query = raw.toLowerCase().trim();
    const items   = document.querySelectorAll("#questionList .question-item");
    const headers = document.querySelectorAll("#questionList .q-group-header");
    let   visible = 0;

    items.forEach(item => {
        const text = item.querySelector(".q-text").textContent.toLowerCase();
        const show = !query || text.includes(query);
        item.classList.toggle("hidden", !show);
        if (show) visible++;
    });

    // Hide a group header when all its questions are hidden
    headers.forEach(header => {
        const group = header.dataset.group;
        const groupItems = document.querySelectorAll(
            `#questionList .question-item[data-group="${CSS.escape(group)}"]`
        );
        const anyVisible = Array.from(groupItems).some(el => !el.classList.contains("hidden"));
        header.classList.toggle("hidden", !anyVisible);
    });

    // Show/hide "no results" message
    let noEl = document.querySelector("#questionList .no-results");
    if (visible === 0 && !noEl) {
        const li = document.createElement("li");
        li.className   = "no-results";
        li.textContent = "No matching questions.";
        document.getElementById("questionList").appendChild(li);
    } else if (visible > 0 && noEl) {
        noEl.remove();
    }
}

function onQuestionClick(q) {
    // Highlight selected question
    document.querySelectorAll(".question-item")
            .forEach(el => el.classList.remove("active"));

    const item = document.querySelector(`.question-item[data-id="${q.id}"]`);
    if (item) item.classList.add("active");

    // Show question as user message then fetch answer by ID
    submitQuestion(q.question, q.id);
}

// ============================================================
//  Chat messages
// ============================================================

function addWelcomeMessage() {
    const chat = document.getElementById("chatMessages");
    const div  = document.createElement("div");
    div.className = "message bot-message";
    div.innerHTML = `
        <div class="msg-avatar">W</div>
        <div class="msg-body">
            <div class="msg-bubble">
                <p><strong>👋 Welcome to Windchill Assistant!</strong></p>
                <p>I can help you with Windchill Query.
                   Here's how to get started:</p>
                <ul>
                    <li>📋 <strong>Click any question</strong> in the left panel for an instant answer</li>
                    <li>✏️ <strong>Type your own question</strong> in the box below — answers are matched
                        against the Windchill SOPs and training material (QRCs, training decks)</li>
                </ul>
                <p>If your question isn't covered in the documentation,
                   I'll use AI to help you.</p>
            </div>
        </div>
    `;
    chat.appendChild(div);
}

function addUserMessage(text) {
    const chat = document.getElementById("chatMessages");
    const div  = document.createElement("div");
    div.className = "message user-message";
    div.innerHTML = `
        <div class="msg-avatar">You</div>
        <div class="msg-body">
            <div class="msg-bubble">${esc(text)}</div>
        </div>
    `;
    chat.appendChild(div);
    scrollBottom();
}

function addBotMessage(data) {
    const chat = document.getElementById("chatMessages");
    const div  = document.createElement("div");
    div.className = "message bot-message";

    const answerHtml = formatAnswer(data.answer || "");
    const imagesHtml = buildImagesHtml(data.images || []);

    let sourceHtml = "";
    if (data.source === "document") {
        const conf = data.confidence ? ` · ${data.confidence}% match` : "";
        sourceHtml = `<div class="msg-source from-doc">📄 From documentation${conf}</div>`;
        if (data.matched_question) {
            sourceHtml += `<div class="msg-source matched">${esc(data.matched_question)}</div>`;
        }
    } else if (data.source === "knowledge_base") {
        const conf = data.confidence ? ` · ${data.confidence}% match` : "";
        sourceHtml = `<div class="msg-source from-doc">📚 From Windchill training material${conf}</div>`;
        if (data.matched_question) {
            sourceHtml += `<div class="msg-source matched">${esc(data.matched_question)}</div>`;
        }
        if (data.kb_source) {
            sourceHtml += `<div class="msg-source kb-file">${kbSourceLink(data.kb_source)}</div>`;
        }
    } else if (data.source === "ollama") {
        sourceHtml = `<div class="msg-source from-ai">🤖 AI-generated answer (Ollama llama3.2)</div>`;
    }
    if (data.related && data.related.length) {
        sourceHtml += `<div class="msg-related"><div class="msg-related-title">Related training material</div>
            <ul>${data.related.map(r => `<li>${kbSourceLink(r)}</li>`).join("")}</ul></div>`;
    }

    div.innerHTML = `
        <div class="msg-avatar">W</div>
        <div class="msg-body">
            <div class="msg-bubble">${answerHtml}${imagesHtml}</div>
            ${sourceHtml}
        </div>
    `;
    chat.appendChild(div);
    scrollBottom();
}

function addTypingIndicator() {
    const chat = document.getElementById("chatMessages");
    const id   = `typing-${Date.now()}`;
    const div  = document.createElement("div");
    div.id        = id;
    div.className = "message bot-message typing-indicator";
    div.innerHTML = `
        <div class="msg-avatar">W</div>
        <div class="msg-body">
            <div class="msg-bubble">
                <div class="t-dot"></div>
                <div class="t-dot"></div>
                <div class="t-dot"></div>
            </div>
        </div>
    `;
    chat.appendChild(div);
    scrollBottom();
    return id;
}

function removeTypingIndicator(id) {
    const el = document.getElementById(id);
    if (el) el.remove();
}

// ============================================================
//  Helpers
// ============================================================

function formatAnswer(text) {
    if (!text) return "<p>No answer available.</p>";
    return text
        .split(/\n+/)
        .filter(p => p.trim())
        .map(p => `<p>${esc(p)}</p>`)
        .join("");
}

function kbSourceLink(s) {
    const label = `${s.title}${s.section ? " — " + s.section : ""} (${s.loc})`;
    return `<a href="${esc(s.url)}" title="${esc(s.file)}" download>📎 ${esc(label)}</a>`;
}

function buildImagesHtml(images) {
    if (!images || !images.length) return "";
    const html = images
        .map(img => {
            const src = img.startsWith("/") ? img : `/images/${encodeURIComponent(img)}`;
            return `
                <div class="msg-img-wrap" onclick="openLightbox('${src}')">
                    <img class="msg-img" src="${src}" alt="Screenshot" loading="lazy" />
                </div>
            `;
        })
        .join("");
    return `<div class="msg-images">${html}</div>`;
}

function scrollBottom() {
    const chat = document.getElementById("chatMessages");
    // Small delay so the DOM finishes painting before we scroll
    requestAnimationFrame(() => {
        chat.scrollTop = chat.scrollHeight;
    });
}

/** Minimal HTML escaping to prevent XSS from doc content */
function esc(str) {
    return String(str)
        .replace(/&/g,  "&amp;")
        .replace(/</g,  "&lt;")
        .replace(/>/g,  "&gt;")
        .replace(/"/g,  "&quot;")
        .replace(/'/g,  "&#39;");
}

// ============================================================
//  Input handlers
// ============================================================

function handleInputKeydown(event) {
    if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        handleSend();
    }
}

function handleSend() {
    const input = document.getElementById("chatInput");
    const text  = input.value.trim();
    if (!text || isLoading) return;

    input.value = "";

    // Clear active question highlight since user is typing freely
    document.querySelectorAll(".question-item")
            .forEach(el => el.classList.remove("active"));

    submitQuestion(text, null);
}

// ============================================================
//  Lightbox
// ============================================================

function openLightbox(src) {
    const lb = document.createElement("div");
    lb.className = "lightbox";
    lb.innerHTML = `
        <span class="lb-close" onclick="closeLightbox(event)">&#x2715;</span>
        <img src="${src}" alt="Screenshot" />
    `;
    lb.addEventListener("click", e => {
        if (e.target === lb) closeLightbox(e);
    });
    document.body.appendChild(lb);
}

function closeLightbox(e) {
    if (e) e.stopPropagation();
    const lb = document.querySelector(".lightbox");
    if (lb) lb.remove();
}

document.addEventListener("keydown", e => {
    if (e.key === "Escape") closeLightbox(null);
});

// ============================================================
//  Tab Switching
// ============================================================

function switchTab(tab) {
    document.querySelectorAll(".tab-btn").forEach(b =>
        b.classList.toggle("active", b.dataset.tab === tab)
    );
    document.querySelectorAll(".tab-pane").forEach(p =>
        p.classList.toggle("active", p.id === `pane-${tab}`)
    );
    if (tab === "parts") {
        document.getElementById("partInput").focus();
    } else if (tab === "docs") {
        document.getElementById("docInput").focus();
    } else if (tab === "clogs") {
        document.getElementById("clogsInput").focus();
    }
}

// ============================================================
//  Part Search
// ============================================================

const partHistory = [];
let _partView = "Design";   // active view filter

function setPartView(view) {
    _partView = view;
    document.querySelectorAll(".part-view-btn").forEach(b => b.classList.remove("active"));
    document.getElementById(`view${view}`)?.classList.add("active");
    if (document.getElementById("partInput")?.value.trim()) searchPart();
}

async function searchPart() {
    const input = document.getElementById("partInput");
    const q     = input.value.trim();
    if (!q) return;

    const btn  = document.getElementById("partSearchBtn");
    const area = document.getElementById("partResultsArea");

    btn.disabled  = true;
    area.innerHTML = `<div class="wc-loading"><div class="wc-spinner"></div> Searching Windchill for <strong>${esc(q)}</strong> <span class="part-view-tag">${esc(_partView)}</span>…</div>`;

    try {
        const res  = await fetch(`/api/parts/search?q=${encodeURIComponent(q)}&view=${encodeURIComponent(_partView)}`);
        const data = await res.json();
        renderPartResults(data, q);
        addToHistory("partHistory", q, () => { input.value = q; searchPart(); });
    } catch {
        area.innerHTML = `<div class="wc-error">⚠️ Could not reach the server. Please try again.</div>`;
    } finally {
        btn.disabled = false;
    }
}

function renderPartResults(data, query) {
    const area = document.getElementById("partResultsArea");

    if (data.error) {
        area.innerHTML = `<div class="wc-error">⚠️ ${esc(data.error)}</div>`;
        return;
    }

    const parts = data.value || [];
    if (!parts.length) {
        area.innerHTML = `<div class="wc-empty">No parts found for <strong>${esc(query)}</strong>.</div>`;
        return;
    }

    area.innerHTML = parts.map(p => buildPartCard(p)).join("");

    // Auto-load AML for every Design part card
    parts.forEach(p => {
        const id = p.ID || p.Id || p.id || "";
        const isSupplier = (p._type === "ManufacturerPart" || _partView === "Supplier");
        if (id && !isSupplier) _loadPartAml(id);
    });
}

// Format a Windchill ISO timestamp as "DD-Mon-YYYY HH:MM UTC"
function _fmtWcDate(v) {
    if (!v) return "";
    const d = new Date(v);
    if (isNaN(d.getTime())) return String(v);
    const months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
    const p = n => String(n).padStart(2, "0");
    return `${p(d.getUTCDate())}-${months[d.getUTCMonth()]}-${d.getUTCFullYear()} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())} UTC`;
}

function buildPartCard(p) {
    const id    = esc(p.ID || p.Id || p.id || "");
    const num   = esc(p.Number   || "—");
    const name  = esc(p.Name     || "—");
    const state = esc(p.State    || "");
    const rev   = esc(p.Revision || "");
    const ver   = esc(p.Version  || "");
    const view  = typeof (p.View || "") === "string"
                    ? (p.View || _partView || "")
                    : (_partView || "");
    const isSupplier = (p._type === "ManufacturerPart" || _partView === "Supplier");

    const identity  = esc(p.Identity || "");
    const status    = esc(p.CheckoutState || p.WorkInProgressState || "");
    const createdBy = esc(p.CreatedBy || "");
    const createdOn = esc(_fmtWcDate(p.CreatedOn));
    const modBy     = esc(p.ModifiedBy || "");
    const modOn     = esc(_fmtWcDate(p.LastModified));

    const detailRows = [
        ["Status", status],
        ["State", state],
        ["Revision", rev],
        ["Version", ver],
        ["Maturity", esc(p.Maturity || "")],
        ["Source", esc(p.Source || "")],
        ["Created By", createdBy],
        ["Created On", createdOn],
        ["Modified By", modBy],
        ["Last Modified", modOn],
    ].filter(([, v]) => v);
    const detailsHtml = detailRows.length
        ? `<div class="part-details">${detailRows.map(([k, v]) =>
            `<div class="part-detail"><span class="pd-label">${k}</span><span class="pd-value">${v}</span></div>`).join("")}</div>`
        : "";

    return `
    <div class="part-card">
        <div class="part-card-head">
            <span class="part-number">${num}</span>
            ${view  ? `<span class="part-view-tag${isSupplier ? " supplier" : ""}">${view}</span>` : ""}
            ${state ? `<span class="part-state">${state}</span>` : ""}
        </div>
        <div class="part-name">${name}</div>
        ${identity ? `<div class="part-identity">${identity}</div>` : ""}
        <div class="part-meta">
            ${rev  ? `<span>📌 Rev ${rev}</span>`  : ""}
            ${ver  ? `<span>🔢 Ver ${ver}</span>`  : ""}
            ${id   ? `<span>🆔 ${id}</span>`       : ""}
        </div>
        ${detailsHtml}
        ${!isSupplier ? `<div class="part-aml-area" id="aml-${id}"><div class="part-aml-loading"><span class="wc-spinner" style="width:10px;height:10px;border-width:2px"></span> Loading manufacturers…</div></div>` : ""}
        <div class="part-actions">
            <button class="part-action-btn" onclick="loadPartDocuments('${id}', '${num}', this)">📄 Documents</button>
            <button class="part-action-btn" onclick="loadPartBOM('${id}', '${num}', this)">🧩 BOM</button>
            <button class="part-action-btn" onclick="loadWhereUsed('${id}', '${num}', this)">🔗 Where Used</button>
            <button class="part-action-btn" onclick="loadPartVersions('${id}', '${num}', this)">🕘 Versions</button>
        </div>
        <div id="sub-${id}" class="part-sub-area"></div>
    </div>`;
}

// Auto-load AML data for a Design part card
async function _loadPartAml(partId) {
    const area = document.getElementById(`aml-${partId}`);
    if (!area) return;
    try {
        const res  = await fetch(`/api/parts/${encodeURIComponent(partId)}/aml`);
        const data = await res.json();
        area.innerHTML = _buildAmlSection(data);
    } catch {
        area.innerHTML = "";   // silent fail — AML is supplementary
    }
}

function _buildAmlSection(data) {
    if (data.error) {
        return `<div class="part-aml-section"><div class="part-aml-header">AML / AVL</div>
                <div class="aml-note">⚠️ ${esc(data.error)}</div></div>`;
    }

    const items   = data.value || [];
    const source  = data.source || "";
    const ctx     = data.sourcing_context || {};
    const approved = data.approved_manufacturers_raw || "";
    const note    = data.note || "";

    const rows = items.map(m => {
        const mfgName    = m.Manufacturer                  || "—";
        const mfgNum     = m.ManufacturerPartNumber         || "";
        const mfgStatus  = m.ManufacturerPartSourcingStatus || "";
        const vndStatus  = m.VendorPartSourcingStatus       || "";
        const state      = m.State                          || "";

        const statusText = mfgStatus || vndStatus || "";
        const badgeClass = statusText.toLowerCase().includes("preferred") ? "aml-preferred"
                         : statusText.toLowerCase().includes("approved")  ? "aml-approved"
                         : statusText ? "aml-other" : "";

        return `
        <div class="aml-row">
            <span class="aml-mfg-name">🏭 ${esc(mfgName)}</span>
            ${mfgNum    ? `<span class="aml-mfg-num">${esc(mfgNum)}</span>` : ""}
            ${statusText && badgeClass ? `<span class="aml-status-badge ${badgeClass}">${esc(statusText)}</span>` : ""}
            ${state     ? `<span class="aml-usage">${esc(state)}</span>` : ""}
        </div>`;
    }).join("");

    const ctxRows = [
        ["Source", source],
        ["Sourcing Status", ctx.SourcingStatus],
        ["Sourcing Context", ctx.Name],
        ["Organization", ctx.Organization],
        ["Approved Manufacturers", approved],
    ].filter(([, v]) => v);
    const ctxHtml = ctxRows.length
        ? `<div class="aml-context">${ctxRows.map(([k, v]) =>
            `<div class="aml-ctx-row"><span class="aml-ctx-label">${k}</span><span class="aml-ctx-value">${esc(String(v))}</span></div>`).join("")}</div>`
        : "";

    const emptyMsg = items.length ? "" :
        `<div class="aml-note">ℹ️ No AML/AVL records available for this part via the gateway API.${note ? " " + esc(note) : ""}</div>`;

    return `
    <div class="part-aml-section">
        <div class="part-aml-header">AML / AVL${items.length ? ` (${items.length})` : ""}</div>
        ${ctxHtml}
        ${rows}
        ${emptyMsg}
    </div>`;
}

async function _loadPartSub(partId, label, endpoint, btn) {
    const subArea = document.getElementById(`sub-${partId}`);
    if (!subArea) return;

    // toggle off if already showing same section
    if (subArea.dataset.active === label) {
        subArea.innerHTML  = "";
        subArea.dataset.active = "";
        return;
    }

    btn.disabled  = true;
    subArea.innerHTML = `<div class="wc-loading" style="padding:10px 0"><div class="wc-spinner"></div> Loading ${label}…</div>`;

    try {
        const res  = await fetch(endpoint);
        const data = await res.json();
        subArea.innerHTML = buildSubResult(label, data);
        subArea.dataset.active = label;
    } catch {
        subArea.innerHTML = `<div class="wc-error">⚠️ Failed to load ${label}.</div>`;
    } finally {
        btn.disabled = false;
    }
}

function loadPartDocuments(id, num, btn) {
    _loadPartSub(id, "Documents", `/api/parts/${encodeURIComponent(id)}/documents`, btn);
}
function loadPartBOM(id, num, btn) {
    _loadPartSub(id, "BOM", `/api/parts/${encodeURIComponent(id)}/bom`, btn);
}
function loadWhereUsed(id, num, btn) {
    _loadPartSub(id, "Where Used", `/api/parts/${encodeURIComponent(id)}/where-used`, btn);
}
function loadPartVersions(id, num, btn) {
    _loadPartSub(id, "Versions", `/api/parts/${encodeURIComponent(id)}/versions`, btn);
}

function buildSubResult(label, data) {
    if (data.error) return `<div class="wc-error" style="margin-top:10px">⚠️ ${esc(data.error)}</div>`;

    if (label === "Documents") return buildDocumentsResult(data);

    const rows = data.value || [];
    if (!rows.length) return `<div class="sub-result"><div class="sub-result-title">${esc(label)}</div><div class="wc-empty" style="padding:8px 0">No ${label.toLowerCase()} found.</div></div>`;

    // Pick meaningful columns based on label
    const colMap = {
        "Documents":  ["Number", "Name", "Type"],
        "BOM":        ["FindNumber", "LineNumber", "Quantity", "Unit"],
        "Where Used": ["System"],
        "Versions":   ["Number", "Name", "Version", "State"],
    };
    const cols = colMap[label] || Object.keys(rows[0]).filter(k => !k.startsWith("_")).slice(0, 4);

    const thead = `<tr>${cols.map(c => `<th>${esc(c)}</th>`).join("")}</tr>`;
    const tbody = rows.map(r =>
        `<tr>${cols.map(c => `<td>${esc(String(r[c] ?? ""))}</td>`).join("")}</tr>`
    ).join("");

    return `
    <div class="sub-result">
        <div class="sub-result-title">${esc(label)} (${rows.length})</div>
        <table class="sub-table"><thead>${thead}</thead><tbody>${tbody}</tbody></table>
    </div>`;
}

// Render part-linked documents as detailed cards (reuses the doc-search card).
function buildDocumentsResult(data) {
    const rows = data.value || [];
    if (!rows.length) {
        return `<div class="sub-result"><div class="sub-result-title">Documents</div>
                <div class="wc-empty" style="padding:8px 0">No documents found.</div></div>`;
    }
    const cards = rows.map(d => buildDocCard(d)).join("");
    return `<div class="sub-result"><div class="sub-result-title">Documents (${rows.length})</div>${cards}</div>`;
}

// ============================================================
//  Document Search — shows metadata card then download
// ============================================================

function setDocMode(mode) {
    document.getElementById("docModeSingle").style.display = mode === "single" ? "" : "none";
    document.getElementById("docModeBulk").style.display   = mode === "bulk"   ? "" : "none";
    document.getElementById("modeSingle").classList.toggle("active", mode === "single");
    document.getElementById("modeBulk").classList.toggle("active",   mode === "bulk");
    document.getElementById("docResultsArea").innerHTML =
        `<div class="wc-placeholder"><div class="wc-placeholder-icon">📄</div>
         <p>${mode === "bulk"
             ? "Paste document numbers above (one per line) and click <strong>Check All Status</strong>."
             : "Enter a document number on the left to retrieve it from Windchill."}</p></div>`;
}

async function searchDocument() {
    const input = document.getElementById("docInput");
    const q     = input.value.trim();
    if (!q) return;

    const btn  = document.getElementById("docSearchBtn");
    const area = document.getElementById("docResultsArea");

    btn.disabled   = true;
    area.innerHTML = `<div class="wc-loading"><div class="wc-spinner"></div> Searching <strong>${esc(q)}</strong> in Windchill…</div>`;

    try {
        const res  = await fetch(`/api/documents/search?q=${encodeURIComponent(q)}`);
        const data = await res.json();

        if (data.error) {
            area.innerHTML = `<div class="wc-error">⚠️ ${esc(data.error)}</div>`;
            return;
        }

        const docs = data.value || [];
        if (docs.length === 0) {
            area.innerHTML = `<div class="wc-error">No documents found for <strong>${esc(q)}</strong></div>`;
            return;
        }

        area.innerHTML = `
            <div class="doc-results-header">${docs.length} document${docs.length > 1 ? "s" : ""} found</div>
            ${docs.map(d => buildDocCard(d)).join("")}`;

        // Async-upgrade all Windchill links to direct URLs
        docs.forEach(d => _afterBuildCard(d.Number || d.number || ""));

        addToHistory("docHistory", q, () => { input.value = q; searchDocument(); });
    } catch {
        area.innerHTML = `<div class="wc-error">⚠️ Could not reach the server. Please try again.</div>`;
    } finally {
        btn.disabled = false;
    }
}

// ============================================================
//  Bulk Document Status Check
// ============================================================

async function checkBulkStatus() {
    const textarea = document.getElementById("docBulkInput");
    const area     = document.getElementById("docResultsArea");
    const btn      = document.getElementById("docBulkBtn");

    const numbers = textarea.value.split(/[\n,;]+/)
        .map(s => s.trim()).filter(Boolean);

    if (numbers.length === 0) return;
    if (numbers.length > 20) {
        area.innerHTML = `<div class="wc-error">⚠️ Maximum 20 documents per batch. You entered ${numbers.length}.</div>`;
        return;
    }

    btn.disabled   = true;
    area.innerHTML = `<div class="wc-loading"><div class="wc-spinner"></div>
        Checking <strong>${numbers.length}</strong> documents in parallel… Please wait.</div>`;

    try {
        const res  = await fetch("/api/documents/batch", {
            method:  "POST",
            headers: { "Content-Type": "application/json" },
            body:    JSON.stringify({ numbers }),
        });
        const data = await res.json();

        if (data.error) {
            area.innerHTML = `<div class="wc-error">⚠️ ${esc(data.error)}</div>`;
            return;
        }

        const docs = data.value || [];
        area.innerHTML = buildStatusTable(docs, numbers);
        // Async-upgrade all Windchill links to direct URLs
        docs.forEach(d => { if (!d._error) _afterBuildCard(d.Number || ""); });
    } catch {
        area.innerHTML = `<div class="wc-error">⚠️ Could not reach the server. Please try again.</div>`;
    } finally {
        btn.disabled = false;
    }
}

function buildStatusTable(docs, requested) {
    const rows = docs.map(d => {
        const num   = d.Number  || "";
        const name  = d.Name    || d.DocumentName || "—";
        const state = d.State   || d.LifecycleState || "";
        const ver   = d.Version || "";
        const mod   = d.LastModified || "";
        const err   = d._error  || "";

        if (err) {
            return `<tr>
                <td><code>${esc(num)}</code></td>
                <td colspan="3" style="color:#c0392b">⚠️ ${esc(err)}</td>
                <td></td>
            </tr>`;
        }

        const displayState = state ? _mapState(state) : "";
        const stateClass  = displayState ? _docStateClass(displayState) : "state-default";
        const stateBadge  = displayState
            ? `<span class="doc-state-badge ${stateClass}">${esc(displayState)}</span>`
            : `<span class="doc-state-badge state-default" title="Status not available via Basic Auth">—</span>`;

        const wcSearchUrl = `https://www.windchill.plm.philips.com/Windchill/app/#ptc1/tcomp/search?wd=${encodeURIComponent(num)}`;
        return `<tr>
            <td><code class="batch-num">${esc(num)}</code></td>
            <td class="batch-name">${esc(name)}</td>
            <td>${ver ? `<span class="doc-version">rev ${esc(ver)}</span>` : "—"}</td>
            <td>${stateBadge}</td>
            <td class="batch-date">${esc(mod || "—")}</td>
            <td class="batch-actions">
                <button class="batch-dl-btn" onclick="downloadDoc('${esc(num)}',this)" title="Download">⬇️</button>
                <button class="batch-dl-btn" onclick="summarizeDoc('${esc(num)}',this)" title="Summarize">📋</button>
                <a  class="batch-dl-btn batch-wc-link"
                    id="wc-link-${esc(num)}"
                    href="${wcSearchUrl}"
                    target="_blank"
                    rel="noopener noreferrer"
                    title="Open in Windchill">🔗</a>
            </td>
        </tr>`;
    });

    return `
    <div class="batch-header">${docs.length} document${docs.length !== 1 ? "s" : ""} checked</div>
    <div class="batch-table-wrap">
        <table class="batch-table">
            <thead>
                <tr>
                    <th>Number</th>
                    <th>Name</th>
                    <th>Version</th>
                    <th>Status</th>
                    <th>Last Modified</th>
                    <th>Actions</th>
                </tr>
            </thead>
            <tbody>${rows.join("")}</tbody>
        </table>
    </div>
    ${docs.map(d => d._error ? "" :
        `<div class="doc-summary-area" id="sum-${esc(d.Number||"")}" style="display:none"></div>`
    ).join("")}`;
}

function buildDocCard(d) {
    const num      = d.Number      || d.number      || "";
    const name     = d.Name        || d.name        || "";
    const title    = d.Title       || d.title       || "";
    const docName  = d.DocumentName || "";
    const desc     = d.Description || d.description || "";
    const state    = d.State       || d.LifecycleState || d.state || "";
    const primary  = d.PrimaryContent || d.primaryContent || "";
    const approvalDate = d.ApprovalDate || "";
    const createdOn    = _fmtWcDate(d.CreatedOn    || d.CreateTimestamp  || d.createdOn    || "");
    const lastModified = _fmtWcDate(d.LastModified  || d.ModifyTimestamp  || d.lastModified || "");
    const createdBy    = d.CreatedBy  || d.Creator  || d.creator  || "";
    const modifiedBy   = d.ModifiedBy || d.Modifier || d.modifier || "";
    const version      = d.Version   || d.version   || "";
    const iteration    = d.Iteration || d.iteration || "";
    const versionStr   = version || [iteration].filter(Boolean).join(".");
    const fromSynthetic   = d._source === "synthetic";
    const fromDownloadSvc = d._source === "download_service";

    const displayState = state ? _mapState(state) : null;
    const stateClass    = displayState ? _docStateClass(displayState) : "";

    // Windchill link — default to search URL; resolveWindchillLink() upgrades it
    const wcSearchUrl = `https://www.windchill.plm.philips.com/Windchill/app/#ptc1/tcomp/search?wd=${encodeURIComponent(num)}`;

    // Build metadata rows — skip empty fields
    const rows = [];
    if (name)         rows.push(["Name",            name]);
    if (d.Type)       rows.push(["Type",            d.Type]);
    if (docName && docName !== name) rows.push(["Document Name",  docName]);
    if (title)        rows.push(["Title",            title]);
    if (desc)         rows.push(["Description",      desc]);
    if (primary)      rows.push(["Primary Content",  primary]);
    if (approvalDate) rows.push(["Approval Date",    approvalDate]);
    if (createdBy)    rows.push(["Created By",        createdBy]);
    if (modifiedBy)   rows.push(["Modified By",       modifiedBy]);
    if (createdOn)    rows.push(["Created On",         createdOn]);
    if (lastModified) rows.push(["Last Modified",      lastModified]);

    const metaGrid = rows.length
        ? rows.map(([label, val]) => `
            <span class="doc-meta-label">${esc(label)}</span>
            <span class="doc-meta-value">${esc(val)}</span>`).join("")
        : `<span class="doc-meta-label" style="grid-column:1/-1;color:#aaa;font-style:italic">
               Metadata requires Windchill SSO login. Click Download to fetch the file directly.
           </span>`;

    return `
    <div class="doc-card">
        <div class="doc-card-header">
            <span class="doc-card-icon">📄</span>
            <div class="doc-card-title">
                <div class="doc-card-name" title="${esc(name || num)}">${esc(name || num)}</div>
                <div class="doc-card-num">${esc(num)}${versionStr ? `&nbsp;<span class="doc-version">rev ${esc(versionStr)}</span>` : ""}</div>
            </div>
            ${displayState ? `<span class="doc-state-badge ${stateClass}">${esc(displayState)}</span>` : ""}
        </div>
        <div class="doc-card-body">
            <div class="doc-meta-grid">${metaGrid}</div>
        </div>
        <div class="doc-card-footer">
            <button class="doc-dl-btn" onclick="downloadDoc('${esc(d.ID || num)}', this)">
                ⬇️ Download
            </button>
            <button class="doc-sum-btn" onclick="summarizeDoc('${esc(num)}', this)">
                📋 Summarize
            </button>
            <a  class="doc-wc-link"
                id="wc-link-${esc(num)}"
                href="${wcSearchUrl}"
                target="_blank"
                rel="noopener noreferrer"
                title="Open in Windchill">
                🔗 View in Windchill
            </a>
        </div>
        <div class="doc-summary-area" id="sum-${esc(num)}" style="display:none"></div>
    </div>`;
}

// Upgrade the href asynchronously after the card is in the DOM
function _afterBuildCard(num) {
    setTimeout(() => resolveWindchillLink(num), 0);
}

function _fmtWcDate(val) {
    if (!val) return "";
    const m = String(val).match(/\/Date\((\d+)\)\//);
    if (m) return new Date(parseInt(m[1])).toLocaleDateString("en-GB", { day:"2-digit", month:"short", year:"numeric" });
    if (/^\d{4}-\d{2}-\d{2}T/.test(String(val))) return new Date(val).toLocaleDateString("en-GB", { day:"2-digit", month:"short", year:"numeric" });
    return String(val);
}

function _mapState(state) {
    // Map known docx Status values → Windchill lifecycle labels.
    // Falls back to the raw value so nothing is ever hidden.
    const map = {
        "approved":    "Released",
        "active":      "Released",
        "released":    "Released",
        "draft":       "In Work",
        "in work":     "In Work",
        "in progress": "In Work",
        "in review":   "In Review",
        "reviewed":    "Reviewed",
        "canceled":    "Canceled",
        "cancelled":   "Canceled",
        "obsolete":    "Canceled",
    };
    const key = String(state).toLowerCase().trim();
    return map[key] || String(state).trim();   // show raw value when unmapped
}

function _docStateClass(state) {
    const s = String(state).toLowerCase();
    if (s.includes("releas") || s.includes("active") || s.includes("approv")) return "state-released";
    if (s.includes("work")   || s.includes("draft")  || s.includes("progress")) return "state-in-work";
    if (s.includes("review") || s.includes("implement")) return "state-in-review";
    if (s.includes("cancel") || s.includes("obsol"))  return "state-canceled";
    return "state-default";
}

async function downloadDoc(num, btn) {
    const origText = btn ? btn.innerHTML : "";
    if (btn) { btn.disabled = true; btn.innerHTML = "⏳ Downloading…"; }

    try {
        const res = await fetch("/api/documents/fetch", {
            method:  "POST",
            headers: { "Content-Type": "application/json" },
            body:    JSON.stringify({ number: num }),
        });

        if (res.ok) {
            const blob = await res.blob();
            const cd   = res.headers.get("Content-Disposition") || "";
            const filename = cd.includes("filename=")
                ? cd.split("filename=")[1].replace(/"/g, "").trim()
                : `${num}.bin`;

            const url = URL.createObjectURL(blob);
            const a   = document.createElement("a");
            a.href     = url;
            a.download = filename;
            a.click();
            URL.revokeObjectURL(url);

            if (btn) {
                btn.innerHTML = `✅ Downloaded (${esc(filename)})`;
                setTimeout(() => { btn.disabled = false; btn.innerHTML = origText; }, 4000);
            }
        } else {
            const data = await res.json();
            if (btn) {
                btn.innerHTML = "❌ Failed";
                setTimeout(() => { btn.disabled = false; btn.innerHTML = origText; }, 3000);
            }
            alert(`Download failed: ${data.error || "Unknown error"}`);
        }
    } catch {
        if (btn) {
            btn.innerHTML = "❌ Error";
            setTimeout(() => { btn.disabled = false; btn.innerHTML = origText; }, 3000);
        }
        alert("Could not reach the server. Please try again.");
    }
}

// ============================================================
//  Document Summarization
// ============================================================

async function summarizeDoc(num, btn) {
    const area     = document.getElementById(`sum-${num}`);
    const origText = btn ? btn.innerHTML : "";

    if (!area) return;

    // Toggle: if summary already shown, hide it
    if (area.style.display !== "none" && area.innerHTML) {
        area.style.display = "none";
        if (btn) btn.innerHTML = "📋 Summarize";
        return;
    }

    if (btn) { btn.disabled = true; btn.innerHTML = "⏳ Reading…"; }
    area.style.display = "block";
    area.innerHTML = `
        <div class="doc-sum-loading">
            <div class="wc-spinner"></div>
            Downloading &amp; reading <strong>${esc(num)}</strong>… This may take a moment.
        </div>`;

    try {
        const res  = await fetch("/api/documents/summarize", {
            method:  "POST",
            headers: { "Content-Type": "application/json" },
            body:    JSON.stringify({ number: num }),
        });
        const raw = await res.text();
        let data = null;
        try {
            data = raw ? JSON.parse(raw) : {};
        } catch {
            data = { error: raw ? `Unexpected server response: ${raw.slice(0, 220)}` : "Empty server response" };
        }

        if (!res.ok || data.error) {
            area.innerHTML = `<div class="doc-sum-error">⚠️ ${esc(data.error || "Unknown error")}</div>`;
            if (btn) { btn.disabled = false; btn.innerHTML = origText; }
            return;
        }

        // Render formatted summary
        const summaryText = String(data.summary || "");
        const summaryHtml = summaryText
            .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
            .replace(/\*\*(.*?)\*\*/g, "<strong>$1</strong>")
            .replace(/\n{2,}/g, "</p><p>")
            .replace(/\n/g, "<br>");

        area.innerHTML = `
            <div class="doc-sum-header">
                📋 AI Summary — <span class="doc-sum-file">${esc(data.filename)}</span>
                <span class="doc-sum-note">Generated by llama3.2</span>
            </div>
            <div class="doc-sum-body"><p>${summaryHtml}</p></div>`;

        if (btn) { btn.disabled = false; btn.innerHTML = "📋 Hide Summary"; }
    } catch (err) {
        const msg = err && err.message ? err.message : "Could not reach the server. Please try again.";
        area.innerHTML = `<div class="doc-sum-error">⚠️ ${esc(msg)}</div>`;
        if (btn) { btn.disabled = false; btn.innerHTML = origText; }
    }
}

// ============================================================
//  Windchill direct-link resolver
// ============================================================

/**
 * Resolve the best Windchill URL for a document number, then update the
 * <a> link element in the card.
 *
 * Resolution (backend handles):
 *   1. OID registry (persisted)  → direct infoPage URL
 *   2. DocumentDownloadService   → auto-extracted OID URL
 *   3. Windchill search URL      → always works as fallback
 */
async function resolveWindchillLink(num) {
    const link = document.getElementById(`wc-link-${num}`);
    if (!link) return;

    try {
        const res  = await fetch(`/api/documents/windchill-url?q=${encodeURIComponent(num)}`);
        const data = await res.json();
        if (data.url) {
            link.href = data.url;
            if (data.type === "direct") {
                link.title = "Open directly in Windchill";
                link.classList.add("wc-link-direct");
            }
        }
    } catch {
        // keep the default search-URL href already set in buildDocCard
    }
}

// ============================================================
//  Search History helper
// ============================================================

function addToHistory(containerId, value, clickFn) {
    const container = document.getElementById(containerId);
    if (!container) return;

    // Avoid duplicates
    const existing = [...container.querySelectorAll(".wc-history-item")]
                         .find(el => el.textContent === value);
    if (existing) return;

    const item = document.createElement("div");
    item.className   = "wc-history-item";
    item.textContent = value;
    item.addEventListener("click", clickFn);

    container.insertBefore(item, container.firstChild);
    // Keep max 8 items
    while (container.children.length > 8) container.removeChild(container.lastChild);
}

// ============================================================
//  CLOGS Code Search
// ============================================================

let _clogsDebounce = null;

function onClogsInput() {
    clearTimeout(_clogsDebounce);
    _clogsDebounce = setTimeout(searchClogs, 350);
}

async function searchClogs() {
    const input = document.getElementById("clogsInput");
    const q     = input.value.trim();
    if (!q) return;

    const btn  = document.getElementById("clogsSearchBtn");
    const area = document.getElementById("clogsResultsArea");

    btn.disabled   = true;
    area.innerHTML = `<div class="wc-loading"><div class="wc-spinner"></div> Searching CLOGS codes for <strong>${esc(q)}</strong>…</div>`;

    try {
        const res  = await fetch(`/api/clogs/search?q=${encodeURIComponent(q)}`);
        const data = await res.json();

        if (data.error) {
            area.innerHTML = `<div class="wc-error">⚠️ ${esc(data.error)}</div>`;
            return;
        }

        renderClogsResults(data, q);
        addToHistory("clogsHistory", q, () => { input.value = q; searchClogs(); });
    } catch {
        area.innerHTML = `<div class="wc-error">⚠️ Could not reach the server. Please try again.</div>`;
    } finally {
        btn.disabled = false;
    }
}

function renderClogsResults(data, query) {
    const area    = document.getElementById("clogsResultsArea");
    const results = data.value || [];
    const total   = data.total || results.length;

    if (!results.length) {
        area.innerHTML = `<div class="wc-empty">No CLOGS codes found for <strong>${esc(query)}</strong>.</div>`;
        return;
    }

    const truncNote = total > results.length
        ? `<div class="clogs-truncnote">Showing first ${results.length} of ${total} matches — narrow your search for more precise results.</div>`
        : "";

    const rows = results.map(r => `
        <tr>
            <td><span class="clogs-code">${esc(r.code)}</span></td>
            <td class="clogs-desc">${esc(r.description)}</td>
            <td class="clogs-leaf">${esc(r.leaf_node)}</td>
            <td class="clogs-section">${esc(r.section)}</td>
            <td>
                <button class="clogs-copy-btn" onclick="clogsCopy('${esc(r.code)}', this)" title="Copy code">📋</button>
            </td>
        </tr>`).join("");

    area.innerHTML = `
        <div class="clogs-results-header">${total} result${total !== 1 ? "s" : ""} for <strong>${esc(query)}</strong></div>
        ${truncNote}
        <div class="clogs-table-wrap">
            <table class="clogs-table">
                <thead>
                    <tr>
                        <th>CLOGS Code</th>
                        <th>Description</th>
                        <th>Classification (Leaf Node)</th>
                        <th>Section</th>
                        <th></th>
                    </tr>
                </thead>
                <tbody>${rows}</tbody>
            </table>
        </div>`;
}

function clogsCopy(code, btn) {
    navigator.clipboard.writeText(code).then(() => {
        const orig = btn.textContent;
        btn.textContent = "✅";
        setTimeout(() => { btn.textContent = orig; }, 1500);
    }).catch(() => {
        btn.title = code;
    });
}
