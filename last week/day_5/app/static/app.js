"use strict";

const $ = (sel) => document.querySelector(sel);
const statusEl = $("#status");
const resultsEl = $("#results");
const refineEl = $("#refine");
const loaderEl = $("#loader");

function setStatus(msg, kind = "") {
  statusEl.className = "status " + kind;
  statusEl.textContent = msg || "";
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

function formToPayload() {
  const f = $("#trip-form");
  const g = (n) => (f.elements[n] ? f.elements[n].value.trim() : "");
  const activities = [...f.querySelectorAll('input[name="activity_types"]:checked')].map((c) => c.value);
  const form = {
    origin: g("origin"), destination: g("destination"),
    start_date: g("start_date"), end_date: g("end_date"),
    travelers: g("travelers"), budget_tier: g("budget_tier"),
    budget_amount_usd: g("budget_amount_usd"), activity_types: activities,
    flight_priority: g("flight_priority"), hotel_priority: g("hotel_priority"),
    place_priority: g("place_priority"), pace: g("pace"), dietary: g("dietary"),
  };
  return { request: g("notes"), form };
}

async function postJSON(url, body) {
  const r = await fetch(url, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const text = await r.text();
  try {
    return text ? JSON.parse(text) : { status: "error", message: "Empty response from server." };
  } catch {
    // Server returned non-JSON (e.g. a raw 500 error page) — surface it cleanly.
    return {
      status: "error",
      message: r.ok
        ? "Unexpected response from the server. Please try again."
        : `The planner hit a server error (${r.status}). Please try again.`,
    };
  }
}

/* ------------------------------------------------------------ quick-start */

function isoDate(d) {
  const z = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return z.toISOString().slice(0, 10);
}
function daysFromNow(n) {
  const d = new Date();
  d.setDate(d.getDate() + (n || 0));
  return isoDate(d);
}

const PRESETS = [
  { emoji: "🕌", label: "Istanbul weekend", origin: "Almaty", destination: "Istanbul",
    startOffset: 30, endOffset: 33, travelers: 2, budget_tier: "mid", budget_amount_usd: 1500,
    activities: ["history_culture", "food_nightlife"], flight_priority: "balanced",
    hotel_priority: "central", place_priority: "balanced", pace: "balanced",
    notes: "love street food and a rooftop view" },
  { emoji: "🍜", label: "Tokyo food trip", origin: "Almaty", destination: "Tokyo",
    startOffset: 45, endOffset: 51, travelers: 2, budget_tier: "comfort", budget_amount_usd: 3000,
    activities: ["food_nightlife", "history_culture"], flight_priority: "balanced",
    hotel_priority: "best_rated", place_priority: "max_places", pace: "packed",
    notes: "ramen, sushi, and a day trip" },
  { emoji: "🌴", label: "Dubai luxury", origin: "Almaty", destination: "Dubai",
    startOffset: 21, endOffset: 25, travelers: 2, budget_tier: "luxury", budget_amount_usd: 4000,
    activities: ["relaxation_wellness", "shopping"], flight_priority: "fastest",
    hotel_priority: "best_rated", place_priority: "near_hotel", pace: "relaxed",
    notes: "beach, fine dining, desert safari" },
  { emoji: "🏝️", label: "Bali nature escape", origin: "Almaty", destination: "Bali",
    startOffset: 60, endOffset: 68, travelers: 2, budget_tier: "budget", budget_amount_usd: 1800,
    activities: ["nature_outdoors", "relaxation_wellness"], flight_priority: "cheapest",
    hotel_priority: "by_region", place_priority: "nature_only", pace: "balanced",
    dietary: "vegetarian", notes: "waterfalls, rice terraces, yoga" },
];

function fillForm(p) {
  const f = $("#trip-form");
  const set = (n, v) => { if (f.elements[n] != null && v != null) f.elements[n].value = v; };
  set("origin", p.origin);
  set("destination", p.destination);
  set("start_date", daysFromNow(p.startOffset));
  set("end_date", daysFromNow(p.endOffset));
  set("travelers", p.travelers);
  set("budget_tier", p.budget_tier);
  set("budget_amount_usd", p.budget_amount_usd);
  set("pace", p.pace);
  set("flight_priority", p.flight_priority);
  set("hotel_priority", p.hotel_priority);
  set("place_priority", p.place_priority);
  set("dietary", p.dietary || "");
  set("notes", p.notes || "");
  const wanted = new Set(p.activities || []);
  f.querySelectorAll('input[name="activity_types"]').forEach((cb) => { cb.checked = wanted.has(cb.value); });
  const btn = $("#plan-btn");
  btn.scrollIntoView({ behavior: "smooth", block: "center" });
  btn.focus();
}

function renderExamples() {
  const box = $("#examples");
  if (!box) return;
  box.innerHTML = PRESETS.map((p, i) =>
    `<button type="button" class="example" data-i="${i}"><span class="ex-emoji">${p.emoji}</span>${esc(p.label)}</button>`).join("");
  box.addEventListener("click", (e) => {
    const b = e.target.closest(".example");
    if (b) fillForm(PRESETS[+b.dataset.i]);
  });
}

/* -------------------------------------------------- multi-agent loader UX */

const PLAN_AGENTS = [
  { ic: "✈️", label: "Flights" },
  { ic: "🏨", label: "Stays" },
  { ic: "🗺️", label: "Activities" },
  { ic: "🧭", label: "Logistics" },
];

function tipsFor(dest) {
  const d = dest || "your destination";
  return [
    "Comparing real airline routes and fares…",
    "Scanning neighbourhoods and stays that fit your budget…",
    "Shortlisting iconic sights and a few hidden gems…",
    "Checking weather, safety and visa notes…",
    `Every price will show in ${d}'s currency, USD and KZT.`,
    "Tip: after planning, just ask “make it cheaper” to refine it.",
  ];
}

// The /api/plan call is a single blocking request, so the agent stages are an
// approximate, representative animation of the real specialist pipeline. The
// last stage stays "working" and the bar caps at ~92% until the response lands.
function makePlanLoader(dest) {
  loaderEl.hidden = false;
  loaderEl.innerHTML = `
    <div class="loader-head"><span class="spin"></span>
      <span>Planning your trip${dest ? " to " + esc(dest) : ""}…</span></div>
    <ul class="agents">${PLAN_AGENTS.map((a) => `
      <li class="agent">
        <span class="agent-dot"></span>
        <span class="agent-ic">${a.ic}</span>
        <span class="agent-label">${a.label}</span>
        <span class="agent-state">queued</span>
      </li>`).join("")}</ul>
    <div class="bar"><div class="bar-fill"></div></div>
    <div class="loader-tip">💡 <span class="tip-text"></span></div>`;

  const rows = [...loaderEl.querySelectorAll(".agent")];
  const fill = loaderEl.querySelector(".bar-fill");
  const tipEl = loaderEl.querySelector(".tip-text");
  const timeouts = [];
  let progress = 0, target = 10, stopped = false;

  const setState = (i, state) => {
    const row = rows[i];
    if (!row) return;
    const st = row.querySelector(".agent-state");
    row.classList.remove("is-working", "is-done");
    if (state === "working") { row.classList.add("is-working"); st.textContent = "working…"; }
    else if (state === "done") { row.classList.add("is-done"); st.textContent = "done ✓"; }
    else { st.textContent = "queued"; }
  };

  setState(0, "working");
  [
    { t: 9000, done: 0, work: 1, tgt: 36 },
    { t: 20000, done: 1, work: 2, tgt: 60 },
    { t: 33000, done: 2, work: 3, tgt: 84 },
  ].forEach((s) => {
    timeouts.push(setTimeout(() => {
      if (stopped) return;
      setState(s.done, "done");
      setState(s.work, "working");
      target = s.tgt;
    }, s.t));
  });

  const barTimer = setInterval(() => {
    if (stopped) return;
    const cap = Math.min(target, 92);
    progress += (cap - progress) * 0.08;
    fill.style.width = progress.toFixed(1) + "%";
  }, 220);

  const tips = tipsFor(dest);
  let ti = 0;
  tipEl.textContent = tips[0];
  const tipTimer = setInterval(() => {
    ti = (ti + 1) % tips.length;
    tipEl.style.opacity = "0";
    setTimeout(() => { tipEl.textContent = tips[ti]; tipEl.style.opacity = "1"; }, 350);
  }, 5000);

  const clearAll = () => { stopped = true; timeouts.forEach(clearTimeout); clearInterval(barTimer); clearInterval(tipTimer); };

  return {
    finish() {
      clearAll();
      rows.forEach((_, i) => setState(i, "done"));
      fill.style.width = "100%";
      const head = loaderEl.querySelector(".loader-head");
      if (head) head.innerHTML = `<span style="color:var(--accent-2);font-weight:800">✓</span> <span>Your trip is ready</span>`;
      return new Promise((res) => setTimeout(res, 500));
    },
    stop() { clearAll(); loaderEl.hidden = true; loaderEl.innerHTML = ""; },
  };
}

/* --------------------------------------------------------------- planning */

$("#trip-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const btn = $("#plan-btn");
  const dest = ($("#trip-form").elements["destination"].value || "").trim();
  btn.disabled = true;
  setStatus("");
  resultsEl.hidden = true;
  refineEl.hidden = true;
  const loader = makePlanLoader(dest);
  try {
    const data = await postJSON("/api/plan", formToPayload());
    if (data.status === "ok") {
      await loader.finish();
      loader.stop();
      renderItinerary(data.view);
      refineEl.hidden = false;
    } else {
      loader.stop();
      if (data.status === "blocked") setStatus(data.message, "err");
      else if (data.status === "need_more") setStatus("I need a little more to plan well: " + data.questions.join(" "), "warn");
      else setStatus(data.message || "Something went wrong.", "err");
    }
  } catch (err) {
    loader.stop();
    setStatus("Request failed: " + err, "err");
  } finally {
    btn.disabled = false;
  }
});

/* ----------------------------------------------------------------- refine */

function refineStatusEl() {
  let el = $("#refine-status");
  if (!el) {
    el = document.createElement("div");
    el.id = "refine-status";
    el.className = "status";
    $("#refine").appendChild(el);
  }
  return el;
}

function makeRefineLoader() {
  const el = refineStatusEl();
  el.className = "status";
  el.innerHTML = `<span class="spin" style="display:inline-block;vertical-align:-3px;margin-right:8px"></span><span class="tip-text">Updating your plan…</span>`;
  const tips = ["Re-checking flights and stays…", "Rebalancing the budget…", "Adjusting the day-by-day plan…"];
  let i = 0;
  const t = el.querySelector(".tip-text");
  const timer = setInterval(() => { i = (i + 1) % tips.length; t.textContent = tips[i]; }, 4000);
  return {
    stop() { clearInterval(timer); el.textContent = ""; el.className = "status"; },
    error(msg) { clearInterval(timer); el.className = "status err"; el.textContent = msg; },
  };
}

$("#refine-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const input = $("#refine-input");
  const btn = $("#refine-form button");
  const instruction = input.value.trim();
  if (!instruction || btn.disabled) return;

  const label = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Updating…";
  input.disabled = true;
  const rloader = makeRefineLoader();
  try {
    const data = await postJSON("/api/refine", { instruction });
    if (data.status === "ok") {
      input.value = "";
      rloader.stop();
      renderItinerary(data.view);
    } else {
      rloader.error(data.message || "Could not refine.");
    }
  } catch (err) {
    rloader.error("Request failed: " + err);
  } finally {
    btn.disabled = false;
    btn.textContent = label;
    input.disabled = false;
  }
});

/* ------------------------------------------------------------ card render */

function tags(items) {
  return (items || []).map((t) => `<span class="tag">${esc(t)}</span>`).join("");
}

function flightCard(f, i) {
  const num = f.flight_number ? ` <span class="sub">(${esc(f.flight_number)})</span>` : "";
  return `<div class="card">
    <h4>${i + 1}. ${esc(f.airline)}${num}</h4>
    <div class="sub">${esc(f.route)} · ${esc(f.stops)}${f.duration ? " · " + esc(f.duration) : ""}</div>
    <div class="sub">Depart: ${esc(f.depart)}</div>
    <div class="sub">Arrive: ${esc(f.arrive)}</div>
    <div class="sub">${esc(f.cabin)}${f.baggage ? " · " + esc(f.baggage) : ""}</div>
    <div class="price">${esc(f.price)}</div>
    <a class="book" href="${esc(f.booking_url)}" target="_blank" rel="noopener">Book / compare ✈️</a>
  </div>`;
}

function hotelCard(h, i) {
  const addons = (h.additional_services || []).map((a) =>
    `<li>${esc(a.label)} — ${esc(a.price)} <span class="sub">(${esc(a.covers)})</span></li>`).join("");
  return `<div class="card">
    ${h.image_url ? `<img src="${esc(h.image_url)}" alt="${esc(h.name)}" loading="lazy" onerror="this.style.display='none'"/>` : ""}
    <h4>${i + 1}. ${esc(h.name)} <span class="sub">(${esc(h.rating)})</span></h4>
    <div class="sub"><b>${esc(h.region)}</b> — ${esc(h.region_description)}</div>
    <div class="price">${esc(h.per_night)} / night → ${esc(h.total)} for ${esc(h.nights)} nights</div>
    ${h.summary ? `<div class="sub">${esc(h.summary)}</div>` : ""}
    ${h.facilities && h.facilities.length ? `<div class="tags">${tags(h.facilities)}</div>` : ""}
    ${h.included_services && h.included_services.length ? `<div class="sub">Included: ${esc(h.included_services.join(", "))}</div>` : ""}
    ${addons ? `<ul class="addons">${addons}</ul>` : ""}
    <a class="book" href="${esc(h.booking_url)}" target="_blank" rel="noopener">Book 🏨</a>
  </div>`;
}

function placeCard(p) {
  return `<div class="card">
    ${p.image_url ? `<img src="${esc(p.image_url)}" alt="${esc(p.name)}" loading="lazy" onerror="this.style.display='none'"/>` : ""}
    <h4>${esc(p.name)}</h4>
    <div class="sub">${esc(p.category)}${p.area ? " · " + esc(p.area) : ""} · ${esc(p.cost)}</div>
    <div class="sub">${esc(p.description)}</div>
    ${p.why_recommended ? `<div class="sub">Why: ${esc(p.why_recommended)}</div>` : ""}
    <div style="margin-top:6px">
      ${p.map_url ? `<a class="maplink" href="${esc(p.map_url)}" target="_blank" rel="noopener">📍 Map</a>` : ""}
      ${p.info_url ? ` · <a class="maplink" href="${esc(p.info_url)}" target="_blank" rel="noopener">ℹ️ Info</a>` : ""}
    </div>
  </div>`;
}

function upscaleWiki(url) {
  // Wikimedia thumbnail URLs embed the render width as ".../<N>px-<file>"; bump it up so
  // the hero isn't a soft ~330px thumbnail stretched across a wide banner.
  return url && url.includes("/thumb/") ? url.replace(/\/\d+px-/, "/1280px-") : url;
}

async function destinationImage(dest) {
  // A representative photo of the destination city itself (Wikipedia lead image) —
  // far better than reusing a random activity/hotel photo from the payload.
  if (!dest) return "";
  try {
    const r = await fetch("https://en.wikipedia.org/api/rest_v1/page/summary/" + encodeURIComponent(dest));
    if (!r.ok) return "";
    const j = await r.json();
    const thumb = j.thumbnail && j.thumbnail.source;
    const orig = j.originalimage && j.originalimage.source;
    return upscaleWiki(thumb) || orig || "";
  } catch {
    return "";
  }
}

function setHeroImage(hero, url) {
  if (!hero || !url) return;
  const clean = url.replace(/["\\]/g, "");
  const pre = new Image(); // only replace the gradient once the photo actually loads
  pre.onload = () => {
    hero.classList.add("has-img");
    hero.style.backgroundImage = `url("${clean}")`;
  };
  pre.src = clean;
}

function renderItinerary(v) {
  const flights = v.flights.map(flightCard).join("");
  const hotels = v.accommodation.map(hotelCard).join("");
  const planned = v.planned_activities.map(placeCard).join("");
  const optional = v.optional_places.map(placeCard).join("");
  const days = v.daily_plan.map((d) =>
    `<div class="day"><h4>Day ${d.day} — ${esc(d.date)}</h4><ul>${d.items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul></div>`).join("");
  const budgetRows = v.budget.lines.map((l) =>
    `<tr><td>${esc(l.label)}</td><td>${esc(l.price)}</td><td class="sub">${esc(l.covers)}</td></tr>`).join("");

  const nav = `<nav class="result-nav">
    <a href="#sec-flights">✈️ Flights</a>
    <a href="#sec-stays">🏨 Stays</a>
    <a href="#sec-activities">🗺️ Activities</a>
    <a href="#sec-days">📅 Days</a>
    <a href="#sec-budget">💰 Budget</a>
    <a href="#sec-info">ℹ️ Info</a>
    <span class="nav-sep" aria-hidden="true"></span>
    <button type="button" class="nav-pdf" id="print-btn">🖨 Save as PDF</button>
  </nav>`;

  resultsEl.hidden = false;
  resultsEl.className = "results reveal";
  resultsEl.innerHTML = `
    <div class="trip-hero" data-hero>
      <div class="trip-hero-inner">
        <h2>${esc(v.origin)} → ${esc(v.destination)}</h2>
        <div class="meta">${esc(v.start_date)} → ${esc(v.end_date)} · ${esc(v.nights)} nights · ${esc(v.travelers)} traveller(s) · prices in ${esc(v.dest_currency)} / USD / ${esc(v.home_currency)}</div>
        <div class="echo">${esc(v.preferences_echo)}</div>
      </div>
    </div>
    <p class="trip-summary">${esc(v.summary)}</p>
    ${nav}

    <h3 class="section-title" id="sec-flights">✈️ Flights</h3><div class="cards">${flights}</div>
    <h3 class="section-title" id="sec-stays">🏨 Stays</h3><div class="cards">${hotels}</div>
    <h3 class="section-title" id="sec-activities">🗺️ Planned activities</h3><div class="cards">${planned}</div>
    <h3 class="section-title">🔄 Optional places (swap-ins)</h3><div class="cards">${optional}</div>
    <h3 class="section-title" id="sec-days">📅 Day-by-day</h3>${days}
    <h3 class="section-title" id="sec-budget">💰 Budget</h3>
    <table><thead><tr><th>Item</th><th>Cost</th><th>Covers</th></tr></thead>
      <tbody>${budgetRows}
        <tr><td><b>Total</b></td><td><b>${esc(v.budget.total)}</b></td><td class="sub">per person ${esc(v.budget.per_person)}</td></tr>
      </tbody></table>
    <p class="sub">${esc(v.budget.notes)}</p>

    <h3 class="section-title" id="sec-info">ℹ️ Know before you go</h3>
    <div class="kv"><b>Weather:</b> ${esc(v.weather_summary)}</div>
    <div class="kv"><b>Safety:</b> ${esc(v.safety_summary)}</div>
    <div class="kv"><b>Country:</b> ${esc(v.country_facts)}</div>
    <div class="kv"><b>Visa &amp; policies:</b> ${esc(v.visa_and_policy_notes)}</div>
    <h3 class="section-title">🧳 Packing</h3>
    <div class="tags">${tags(v.packing_suggestions)}</div>
  `;

  // Upgrade the gradient hero with a representative destination photo (async; if it fails
  // or Wikipedia has none, the clean gradient stays).
  const hero = resultsEl.querySelector("[data-hero]");
  destinationImage(v.destination).then((url) => setHeroImage(hero, url));

  enhanceResults();
  resultsEl.scrollIntoView({ behavior: "smooth", block: "start" });
}

const NAV_IDS = ["sec-flights", "sec-stays", "sec-activities", "sec-days", "sec-budget", "sec-info"];
let navSpyLockUntil = 0; // briefly ignore the scroll-spy right after a click

// Scroll-spy: the "current" section is the last one whose title has passed a line just
// below the sticky nav. Cheap (a handful of getBoundingClientRect calls, rAF-throttled).
function updateActiveNav() {
  const nav = document.querySelector(".result-nav");
  if (!nav || performance.now() < navSpyLockUntil) return;
  const line = 120;
  let current = NAV_IDS[0];
  for (const id of NAV_IDS) {
    const el = document.getElementById(id);
    if (el && el.getBoundingClientRect().top <= line) current = id;
  }
  nav.querySelectorAll("a").forEach((a) =>
    a.classList.toggle("active", a.getAttribute("href") === "#" + current));
}

let navSpyTicking = false;
window.addEventListener("scroll", () => {
  if (navSpyTicking) return;
  navSpyTicking = true;
  requestAnimationFrame(() => { updateActiveNav(); navSpyTicking = false; });
}, { passive: true });

function enhanceResults() {
  const printBtn = $("#print-btn");
  if (printBtn) printBtn.addEventListener("click", () => window.print());

  const nav = resultsEl.querySelector(".result-nav");
  if (!nav) return;
  const links = [...nav.querySelectorAll("a")];
  links.forEach((a) => a.addEventListener("click", () => {
    // Highlight instantly on click and hold it through the smooth-scroll.
    links.forEach((l) => l.classList.remove("active"));
    a.classList.add("active");
    navSpyLockUntil = performance.now() + 700;
  }));
  updateActiveNav();
}

/* -------------------------------------------------------------------- init */
renderExamples();
