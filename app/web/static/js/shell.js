// The console shell: the data status in the sidebar (asked after the page is shown, database only) and the
// menu on narrow screens.
(function () {
  const T = window.SHELL_TEXT || {};
  // every value that comes from the server (model names, LM Studio's error text, dates, counts) is escaped before it
  // goes into innerHTML; T holds the page's own translated texts
  const esc = value => String(value == null ? "" : value).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fill = (text, values) => String(text || "").replace(/%\((\w+)\)s/g, (m, k) => (k in values ? values[k] : m)).replace(/%%/g, "%");
  const day = iso => {
    if (!iso) return "";
    const d = new Date(iso);
    return d.toLocaleDateString(document.documentElement.lang || "en", { day: "numeric", month: "short" }) +
      (iso.length > 10 ? ", " + d.toLocaleTimeString(document.documentElement.lang || "en", { hour: "2-digit", minute: "2-digit" }) : "");
  };
  // the unread alerts, next to their link: from the same answer as the data status, then after each "Mark as read"
  function showUnread(count) {
    const badge = document.getElementById("nav-alerts");
    if (!badge || typeof count !== "number") return;
    badge.hidden = count < 1;
    badge.textContent = count > 99 ? "99+" : String(count);
    badge.title = fill(T.unreadAlerts, { count });
  }
  document.addEventListener("alerts-changed", e => showUnread((e.detail || {}).unread));
  const box = document.getElementById("side-status");
  if (box) {
    fetch("/api/status/summary").then(r => (r.ok ? r.json() : null)).catch(() => null).then(s => {
      if (!s) return;
      showUnread(s.unread_alerts);
      const ape = s.ape, rd = s.reddit || {};
      box.innerHTML = `
        <div class="row"><span class="dot ${ape ? "ok" : ""}"></span><span>${T.ape}<br>${ape ? fill(T.apeWhen, { when: esc(day(ape.fetched_at)), count: esc(ape.count) }) : T.apeNone}</span></div>
        <div class="row"><span class="dot ${rd.blocked ? "bad" : "ok"}"></span><span>${rd.mode === "arctic" ? T.redditArctic : rd.mode === "rss" ? T.reddit : T.redditApi}<br>${rd.blocked ? fill(T.redditBlocked, { when: esc(day(rd.last_post)) }) : fill(T.redditOk, { when: esc(day(rd.last_post)) })}</span></div>
        <div><div class="days" title="${esc(fill(T.covered, { covered: s.covered, days: (s.days || []).length }))}">${(s.days || []).map(d => `<i class="${d ? "on" : ""}"></i>`).join("")}</div>
        <div style="margin-top:6px">${fill(T.covered, { covered: esc(s.covered), days: (s.days || []).length })}</div></div>`;
    });
  }
  // The local model (LM Studio): its state, and the button that starts the server and loads the model
  const llm = document.getElementById("side-llm");
  let llmTimer = null;
  function renderLlm(s) {
    if (!llm || !s) return;
    const job = (s.job || {}).state, ready = s.server && s.loaded && s.loaded.length;
    let text, button = "";
    if (!s.cli) text = T.llmNoCli;
    else if (job === "server") text = `<span class="pulse"></span>${T.llmServer}`;
    else if (job === "loading") text = `<span class="pulse"></span>${fill(T.llmLoading, { model: esc(s.target) })}`;
    else if (ready && s.context_ok) {
      text = `<span class="dot ok"></span>${fill(T.llmReady, { model: esc(s.loaded[0]) + (s.context ? ` (${esc(s.context)})` : "") })}`;
      button = `<button class="btn ghost llm-btn" type="button" data-llm="stop" title="${T.llmStopTitle}">${T.llmStop}</button>`;
    } else if (ready) {  // loaded from the LM Studio window with a context too small for the reports
      text = `<span class="dot"></span>${fill(T.llmSmall, { ctx: esc(s.context), need: esc(s.context_needed) })}`;
      button = `<button class="btn llm-btn" type="button" data-llm="start">${fill(T.llmReload, { need: esc(s.context_needed) })}</button>`;
    } else {
      text = `<span class="dot"></span>${job === "error" ? fill(T.llmError, { error: esc((s.job || {}).message || "?") }) : T.llmOff}`;
      button = `<button class="btn llm-btn" type="button" data-llm="start">${T.llmStart}</button>`;
    }
    llm.innerHTML = `<div class="row">${text}</div>${button}`;
    document.dispatchEvent(new CustomEvent("lmstudio", { detail: s }));
    clearTimeout(llmTimer);
    if (job === "server" || job === "loading") llmTimer = setTimeout(pollLlm, 2500);
  }
  function pollLlm() { fetch("/api/lmstudio/status").then(r => (r.ok ? r.json() : null)).catch(() => null).then(renderLlm); }
  function llmAction(action) {
    return fetch("/api/lmstudio/" + action, { method: "POST" }).then(r => (r.ok ? r.json() : null)).catch(() => null).then(renderLlm);
  }
  window.invest2Llm = { start: () => llmAction("start"), stop: () => llmAction("stop"), refresh: pollLlm };
  if (llm) {
    llm.addEventListener("click", e => {
      const b = e.target.closest("[data-llm]");
      if (b) { b.disabled = true; llmAction(b.dataset.llm); }
    });
    pollLlm();
  }

  const side = document.getElementById("sidebar"), toggle = document.getElementById("menu-toggle");
  if (side && toggle) {
    toggle.addEventListener("click", () => {
      const open = side.classList.toggle("open");
      toggle.setAttribute("aria-expanded", open ? "true" : "false");
    });
  }
  // g + letter: go to a page (as the sidebar shows)
  let g = 0;
  document.addEventListener("keydown", e => {
    if (e.target.closest("input, textarea, select") || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "g") { g = Date.now(); return; }
    if (Date.now() - g > 900) return;
    const to = { r: "/", a: "/analiza", p: "/performance", w: "/watchlist", l: "/alerts" }[e.key];
    if (to) { g = 0; location.href = to; }
  });
})();
