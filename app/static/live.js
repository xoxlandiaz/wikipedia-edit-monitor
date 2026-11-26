// Reloads the live part of the collection monitor every minute while the page is visible. The new part is HTML made by
// this server from the live database; it replaces the old one as parsed nodes, and no script in it is run.
(() => {
  const box = document.getElementById("live");
  if (!box) return;
  const state = document.getElementById("live-state"), button = document.getElementById("live-toggle");
  let paused = false, busy = false, held = false;
  const reading = () => box.contains(document.activeElement) && document.activeElement.matches(":focus-visible");
  const say = text => { if (state.textContent !== text) state.textContent = text; };
  const refresh = async () => {
    if (paused || busy || document.hidden) return;
    held = reading();
    if (held) {                                        // keyboard focus inside: do not move the reader
      say("Update held while you are inside the numbers; it follows when you leave them.");
      return;
    }
    busy = true;
    try {
      const reply = await fetch(box.dataset.src, { cache: "no-store", headers: { Accept: "text/html" }, signal: AbortSignal.timeout(30000) });
      if (!reply.ok) throw new Error(String(reply.status));
      const doc = new DOMParser().parseFromString(await reply.text(), "text/html");
      if (paused || reading()) return;
      const open = [...box.querySelectorAll("details[open]")].map(d => d.id).filter(Boolean);
      const scroll = [...box.querySelectorAll(".wrap")].map(w => w.scrollLeft);
      box.replaceChildren(...doc.body.childNodes);
      open.forEach(id => { const d = document.getElementById(id); if (d) d.open = true; });
      box.querySelectorAll(".wrap").forEach((w, i) => { if (scroll[i]) w.scrollLeft = scroll[i]; });
      say("");
    } catch (e) {
      if (!paused) say("The last update failed, so these numbers are older. Trying again in a minute.");
    } finally {
      busy = false;
    }
  };
  button.hidden = false;
  button.addEventListener("click", () => {
    paused = !paused;
    button.setAttribute("aria-pressed", String(paused));
    say(paused ? "Updates paused." : "");
    refresh();
  });
  setInterval(refresh, 1000 * Number(box.dataset.every || 60));
  document.addEventListener("visibilitychange", refresh);
  box.addEventListener("focusout", e => { if (held && !box.contains(e.relatedTarget)) setTimeout(refresh, 0); });
})();
