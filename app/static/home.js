// The home page: titles of edits received in the last seconds appear around the globe, and two charts count the edits
// per minute. All values come from this server's JSON and are set as text, never as HTML.
(() => {
  const home = document.getElementById("home");
  if (!home) return;
  const stage = document.getElementById("stage"), globe = document.getElementById("globe"), pulseRing = document.getElementById("globe-pulse");
  const state = document.getElementById("home-state"), button = document.getElementById("home-toggle");
  const latest = document.getElementById("latest"), stopped = document.getElementById("home-stopped");
  const every = 1000 * Number(home.dataset.every || 3), chartsEvery = 1000 * Number(home.dataset.chartsEvery || 15);
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const NAMES = { enwiki: "English", ruwiki: "Russian" };
  const SHOWN_MAX = 22, WAITING_MAX = 40, LATEST_MAX = 15, FIRST = 12;
  let paused = false, busy = false, since = null, fresh = false, shown = 0, full = 0, skipped = 0;
  let feedError = false, chartError = false;
  const seen = new Set(), waiting = [], held = [];

  // One status line, made from every state at once, so that no message wipes out another.
  const tell = () => {
    const text = [paused && "Paused: no new titles until you resume.",
      feedError && "The last update failed, so no new titles arrive. Trying again.",
      chartError && "The last update of the charts failed, so they are older. Trying again."].filter(Boolean).join(" ");
    if (state.textContent !== text) state.textContent = text;
  };
  const editUrl = e => home.dataset.edit.replace("WIKI", encodeURIComponent(e.wiki)).replace(/0$/, String(e.rev_id));
  const bytes = d => d === null ? "size unknown" : (d > 0 ? "+" : "") + d.toLocaleString("en") + " bytes";
  const utc = ts => new Date(ts * 1000).toISOString().slice(11, 19) + " UTC";
  const describe = e => `${NAMES[e.wiki]} Wikipedia, ${e.bot ? "bot" : "human"} edit${e.new_page ? ", new page" : ""}, ${bytes(e.delta)}`;
  const kind = e => e.bot ? "bot" : e.wiki;
  const getJson = async url => {             // gives up after 15 s, so that one stuck request does not stop the page
    const stop = new AbortController(), timer = setTimeout(() => stop.abort(), 15000);
    try {
      const reply = await fetch(url, { cache: "no-store", signal: stop.signal });
      if (!reply.ok) throw new Error(String(reply.status));
      return await reply.json();
    } finally {
      clearTimeout(timer);
    }
  };

  // --- the list that does not move: held while keyboard focus is inside it --------------------------------------------
  const addToList = e => {
    if (latest.contains(document.activeElement)) { held.push(e); if (held.length > LATEST_MAX) held.shift(); return; }
    const li = document.createElement("li"), a = document.createElement("a"), small = document.createElement("small");
    a.href = editUrl(e); a.textContent = e.title; a.className = "w-text-" + kind(e);
    small.textContent = ` ${utc(e.received_ts)} · ${describe(e)}`;
    li.append(a, small);
    latest.prepend(li);
    while (latest.children.length > LATEST_MAX) latest.lastElementChild.remove();
  };
  latest.addEventListener("focusout", ev => {
    if (latest.contains(ev.relatedTarget)) return;
    setTimeout(() => held.splice(0).slice(-LATEST_MAX).forEach(addToList), 0);
  });

  // --- titles around the globe ---------------------------------------------------------------------------------------
  const overlaps = (a, b, pad = 6) => a.left < b.right + pad && b.left < a.right + pad && a.top < b.bottom + pad && b.top < a.bottom + pad;
  const place = el => {          // measured without the animation, with room for its upward drift
    const box = stage.getBoundingClientRect(), round = globe.getBoundingClientRect();
    const others = [...stage.querySelectorAll(".flash:not(.placing)")].map(o => {    // with room for their drift too
      const r = o.getBoundingClientRect();
      return { left: r.left, right: r.right, top: r.top - r.height / 2, bottom: r.bottom };
    });
    const core = { left: round.left + 8, right: round.right - 8, top: round.top + 8, bottom: round.bottom - 8 };
    for (let i = 0; i < 14; i++) {
      const angle = Math.random() * 2 * Math.PI, reach = 0.5 + Math.random() * 0.45;
      el.style.left = (50 + 50 * reach * Math.cos(angle)) + "%";
      el.style.top = (50 + 50 * reach * Math.sin(angle)) + "%";
      const r = el.getBoundingClientRect(), drift = r.height / 2;
      const span = { left: r.left, right: r.right, top: r.top - drift, bottom: r.bottom + drift / 2 };
      const inside = span.left >= box.left + 4 && span.right <= box.right - 4 && span.top >= box.top + 4 && span.bottom <= box.bottom - 4;
      if (inside && !overlaps(span, core, 0) && !others.some(o => overlaps(span, o))) return true;
    }
    return false;
  };
  const flash = e => {
    const a = document.createElement("a");
    a.href = editUrl(e); a.textContent = e.title; a.tabIndex = -1;          // the list below is the keyboard way in
    a.className = `flash placing w-text-${kind(e)}${e.bot ? " bot" : ""}${e.new_page ? " new" : ""}`;
    a.style.fontSize = (0.82 + Math.min(0.55, Math.log10(Math.abs(e.delta ?? 0) + 1) / 7)).toFixed(2) + "rem";
    a.dataset.tip = `${e.title}\nw-${kind(e)}\t${NAMES[e.wiki]}\tWikipedia, ${e.bot ? "bot" : "human"}, ${utc(e.received_ts)}\n\t${bytes(e.delta)}\t${e.new_page ? "new page" : ""}`;
    stage.append(a);
    if (!place(a)) { a.remove(); full++; return; }
    a.classList.remove("placing");
    a.addEventListener("animationend", () => a.remove());
    pulseRing.classList.remove("beat"); void pulseRing.getBoundingClientRect(); pulseRing.classList.add("beat");
  };
  const note = () => {
    const parts = ["since you opened it"];
    if (full) parts.push(`${full.toLocaleString("en")} only in the list, the globe was full`);
    if (skipped) parts.push(`${skipped.toLocaleString("en")} skipped to keep up`);
    document.getElementById("t-shown-note").textContent = parts.join("; ");
  };
  const show = e => {
    shown++;
    document.getElementById("t-shown").textContent = shown.toLocaleString("en");
    addToList(e);
    if (!still.matches) {
      if (stage.querySelectorAll(".flash").length < SHOWN_MAX) flash(e); else full++;
    }
    note();
  };

  // Edits of one request are shown spread over the time until the next one, in the order of receipt.
  const next = () => {
    if (!paused && !document.hidden && waiting.length) show(waiting.shift());
    setTimeout(next, waiting.length ? Math.max(120, Math.min(1500, every / waiting.length)) : 250);
  };

  // After a pause or a hidden tab, start again from the last few edits instead of showing old ones as new.
  const restart = () => { since = null; waiting.length = 0; };
  const recent = async () => {
    if (paused || document.hidden) { fresh = true; return; }
    if (busy) return;
    if (fresh) { restart(); fresh = false; }
    busy = true;
    try {
      const first = since === null;
      const url = first ? home.dataset.recent : `${home.dataset.recent}?since=${since - 5}`;    // 5 s overlap: late commits
      const data = await getJson(url);
      if (paused || document.hidden) return;
      const unseen = data.edits.filter(e => !seen.has(`${e.wiki}:${e.rev_id}`));
      unseen.forEach(e => seen.add(`${e.wiki}:${e.rev_id}`));
      waiting.push(...(first ? unseen.slice(-FIRST) : unseen));        // on opening: the last few, not a flood
      since = Math.max(since ?? data.now - 5, ...data.edits.map(e => e.received_ts));
      if (seen.size > 5000) { const keep = [...seen].slice(-2000); seen.clear(); keep.forEach(k => seen.add(k)); }
      if (waiting.length > WAITING_MAX) { skipped += waiting.length - WAITING_MAX; waiting.splice(0, waiting.length - WAITING_MAX); note(); }
      document.getElementById("stage-count").textContent = data.edits.length ? "" : "No edit in the last seconds.";
      feedError = false;
    } catch (err) {
      feedError = fresh = true;           // after a failure, start again rather than show old edits as new
    } finally {
      busy = false;
      tell();
    }
  };

  // --- charts of edits per minute: the chart and the table body are replaced, the rest stays --------------------------
  const SVG = "http://www.w3.org/2000/svg";
  const W = 520, H = 170, LEFT = 40, RIGHT = 10, TOP = 12, BOTTOM = 26;
  const make = (tag, attrs, text) => {
    const el = document.createElementNS(SVG, tag);
    Object.entries(attrs).forEach(([k, v]) => el.setAttribute(k, v));
    if (text !== undefined) el.textContent = text;
    return el;
  };
  const niceTop = v => {                    // 1, 2 or 5 times a power of ten; whole-number ticks
    v = Math.max(v, 1);
    const p = 10 ** Math.floor(Math.log10(v));
    const top = [1, 2, 5, 10].map(f => f * p).find(t => t >= v);
    return { top, step: top <= 5 ? 1 : (top / p === 2 ? top / 4 : top / 5) };
  };
  const hhmm = ts => new Date(ts * 1000).toISOString().slice(11, 16);
  const parts = figure => {
    if (!figure.querySelector("details")) {
      const empty = document.createElement("p"), details = document.createElement("details"), summary = document.createElement("summary");
      const wrap = document.createElement("div"), table = document.createElement("table"), head = table.createTHead().insertRow();
      empty.className = "note"; empty.textContent = "No edit in this period."; empty.hidden = true;
      details.className = "numbers"; summary.textContent = "Numbers of this chart"; wrap.className = "wrap";
      ["minute (UTC)", "human", "bot"].forEach(h => { const th = document.createElement("th"); th.scope = "col"; th.textContent = h; head.append(th); });
      table.createTBody(); wrap.append(table); details.append(summary, wrap);
      figure.append(empty, details);
    }
    return { empty: figure.querySelector("p.note"), details: figure.querySelector("details"), body: figure.querySelector("tbody") };
  };
  const chart = (figure, wiki, rows) => {
    const total = rows.reduce((s, r) => s + r.human + r.bot, 0), { empty, details, body } = parts(figure);
    figure.querySelector("figcaption").textContent = `${NAMES[wiki]} Wikipedia: ${total.toLocaleString("en")} edits`;
    figure.querySelector("svg")?.remove();
    empty.hidden = Boolean(total); details.hidden = !total;
    if (!total) return;
    const { top, step } = niceTop(Math.max(...rows.map(r => r.human + r.bot)));
    const y = v => H - BOTTOM - (H - BOTTOM - TOP) * v / top, band = (W - LEFT - RIGHT) / rows.length;
    const svg = make("svg", { class: "chart live", viewBox: `0 0 ${W} ${H}`, role: "img",
      "aria-label": `Stacked bars of human and bot edits per minute, ${wiki}; the numbers are in the table under the chart` });
    for (let v = 0; v <= top; v += step) {
      svg.append(make("line", { class: v ? "grid" : "base", x1: LEFT, x2: W - RIGHT, y1: y(v), y2: y(v) }));
      svg.append(make("text", { class: "tick", x: LEFT - 6, y: y(v) + 4, "text-anchor": "end" }, String(v)));
    }
    rows.forEach((r, i) => {
      const x = LEFT + i * band + 1, w = Math.max(1, band - 2);
      if (r.human) svg.append(make("rect", { class: "f-human", x, y: y(r.human), width: w, height: y(0) - y(r.human) }));
      if (r.bot) svg.append(make("rect", { class: "f-bot", x, y: y(r.human + r.bot), width: w, height: Math.max(0, y(r.human) - y(r.human + r.bot) - 1) }));
      if (i % 15 === 0) svg.append(make("text", { x: x + w / 2, y: H - BOTTOM + 17, "text-anchor": "middle" }, hhmm(r.minute)));
      svg.append(make("rect", { class: "hit", x: LEFT + i * band, y: TOP, width: band, height: H - BOTTOM - TOP,
        "data-tip": `${hhmm(r.minute)} UTC\nhuman\t${r.human}\thuman edits\nbot\t${r.bot}\tbot edits` }));
    });
    figure.insertBefore(svg, empty);
    const rowsOut = [...rows].reverse().map(r => {
      const tr = document.createElement("tr"), th = document.createElement("th");
      th.scope = "row"; th.textContent = hhmm(r.minute); tr.append(th);
      tr.insertCell().textContent = r.human; tr.insertCell().textContent = r.bot;
      return tr;
    });
    body.replaceChildren(...rowsOut);
  };
  const perWiki = (values, text) => Object.keys(values).map(w => text(w)).join(" · ");
  const pulse = async () => {
    if (document.hidden) return;
    try {
      const data = await getJson(home.dataset.pulse);
      const last = {}, hour = {}, bots = {};
      for (const [wiki, rows] of Object.entries(data.minutes)) {
        chart(document.getElementById("pulse-" + wiki), wiki, rows);
        const end = rows[rows.length - 1] || { human: 0, bot: 0 };
        last[wiki] = end.human + end.bot;
        hour[wiki] = rows.reduce((s, r) => s + r.human + r.bot, 0);
        bots[wiki] = rows.reduce((s, r) => s + r.bot, 0);
      }
      // each wiki its own number: the two are never added up
      document.getElementById("t-last").textContent = perWiki(last, w => last[w].toLocaleString("en"));
      document.getElementById("t-hour").textContent = perWiki(hour, w => hour[w].toLocaleString("en"));
      document.getElementById("t-bots").textContent = perWiki(hour, w => hour[w] ? (100 * bots[w] / hour[w]).toFixed(1) + " %" : "-");
      stopped.hidden = data.collector_running;
      chartError = false;
    } catch (err) {
      chartError = true;
    }
    tell();
  };

  button.hidden = false;
  button.addEventListener("click", () => {
    paused = !paused;
    button.setAttribute("aria-pressed", String(paused));
    button.textContent = paused ? "Resume" : "Pause";
    stage.classList.toggle("paused", paused);
    if (paused) fresh = true;
    tell();
    if (!paused) recent();
  });
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) fresh = true; else { recent(); pulse(); }
  });
  recent(); pulse(); next();
  setInterval(recent, every);
  setInterval(pulse, chartsEvery);
})();
