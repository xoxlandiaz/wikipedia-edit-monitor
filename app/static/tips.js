// Tooltips repeat what the page also says in text or in labels for screen readers. Values are set as text, never as HTML.
(() => {
  const tip = document.createElement("div");
  tip.id = "tip"; tip.hidden = true; document.body.append(tip);
  const show = (el, x, y) => {
    tip.replaceChildren();
    el.dataset.tip.split("\n").forEach((line, i) => {
      const [cls, value, label] = line.split("\t");
      if (i === 0) { const b = document.createElement("b"); b.textContent = line; tip.append(b); return; }
      const row = document.createElement("div"), key = document.createElement("i"), strong = document.createElement("strong"), name = document.createElement("span");
      if (cls) { key.className = "b-" + cls; row.append(key); }
      strong.textContent = value; name.textContent = label || ""; row.append(strong, name); tip.append(row);
    });
    tip.hidden = false;
    const w = tip.offsetWidth, h = tip.offsetHeight;
    tip.style.left = Math.max(8, Math.min(x + 14, innerWidth - w - 8)) + "px";
    tip.style.top = (y + 18 + h > innerHeight ? Math.max(8, y - h - 12) : y + 18) + "px";
  };
  const find = e => e.target.closest && e.target.closest("[data-tip]");
  document.addEventListener("pointermove", e => { const el = find(e); el ? show(el, e.clientX, e.clientY) : (tip.hidden = true); });
  document.addEventListener("pointerleave", () => { tip.hidden = true; });
  document.addEventListener("focusin", e => { const el = find(e); if (el) { const r = el.getBoundingClientRect(); show(el, r.left + r.width / 2, r.bottom - 10); } });
  document.addEventListener("focusout", () => { tip.hidden = true; });
  document.addEventListener("keydown", e => { if (e.key === "Escape") tip.hidden = true; });
})();
