// Dashboard motion layer: tab indicator, slide direction, count-up numbers,
// card spotlight, magnetic primary buttons. Installed once per page load;
// everything is CSS transitions (interruptible) and off under reduced motion.
(() => {
  if (window.__plfx) return;
  window.__plfx = 1;
  const doc = document;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const CARDS = ".glass,.feature,.mv,.tp5,.mblock,.mod";

  // Spotlight: the card under the pointer gets --mx/--my for its radial glow.
  doc.addEventListener("pointermove", (e) => {
    const c = e.target.closest && e.target.closest(CARDS);
    if (!c) return;
    const r = c.getBoundingClientRect();
    c.style.setProperty("--mx", `${e.clientX - r.left}px`);
    c.style.setProperty("--my", `${e.clientY - r.top}px`);
  }, { passive: true });

  // Magnetic primary buttons: lean a few px toward the pointer, spring back on leave.
  if (!reduce) {
    const PRIMARY = '.stButton button[data-testid="stBaseButton-primary"]:not(.st-key-pl_nav button)';
    doc.addEventListener("pointermove", (e) => {
      const b = e.target.closest && e.target.closest(PRIMARY);
      if (!b || b.closest(".st-key-pl_nav")) return;
      const r = b.getBoundingClientRect();
      const dx = (e.clientX - (r.left + r.width / 2)) / (r.width / 2);
      const dy = (e.clientY - (r.top + r.height / 2)) / (r.height / 2);
      b.style.transform = `translate(${(dx * 4).toFixed(1)}px, ${(dy * 3).toFixed(1)}px)`;
      b.dataset.mag = "1";
    }, { passive: true });
    doc.addEventListener("pointerout", (e) => {
      const b = e.target.closest && e.target.closest('[data-mag="1"]');
      if (b && !b.contains(e.relatedTarget)) { b.style.transform = ""; delete b.dataset.mag; }
    }, { passive: true });
  }

  // Sliding tab indicator + slide the page in from the side of the tab clicked.
  function tabs() {
    const nav = doc.querySelector(".st-key-pl_nav");
    if (!nav) return;
    let bar = nav.querySelector(":scope > .pl-ind");
    if (!bar) { bar = doc.createElement("i"); bar.className = "pl-ind"; nav.appendChild(bar); }
    const btns = [...nav.querySelectorAll("button")];
    const act = nav.querySelector('button[data-testid="stBaseButton-primary"]');
    if (!act) return;
    const nr = nav.getBoundingClientRect(), ar = act.getBoundingClientRect();
    bar.style.transform = `translate(${ar.left - nr.left}px, ${ar.bottom - nr.top - 2}px) scaleX(${ar.width})`;
    const idx = btns.indexOf(act);
    const last = sessionStorage.getItem("pl_tab");
    sessionStorage.setItem("pl_tab", String(idx));
    if (reduce || last === null || +last === idx) return;
    const main = doc.querySelector('[data-testid="stMainBlockContainer"]');
    if (!main) return;
    main.classList.remove("pl-slide-l", "pl-slide-r");
    void main.offsetWidth;
    main.classList.add(idx > +last ? "pl-slide-r" : "pl-slide-l");
    setTimeout(() => main.classList.remove("pl-slide-l", "pl-slide-r"), 480);
  }

  // Count-up: a number animates the first time it appears in this tab session.
  const seen = new Set();
  const NUM = /^([^\d+\-−]*)([+\-−]?)(\d[\d,]*(?:\.\d+)?)(.*)$/s;
  function countUps() {
    doc.querySelectorAll(".kpi .v, .mod-v, .ft-urg b, .us b, .mh-chk b").forEach((el) => {
      if (el.dataset.cu || el.children.length) return;
      el.dataset.cu = "1";
      const t = el.textContent.trim();
      const m = t.match(NUM);
      if (reduce || !m || seen.has(t)) { seen.add(t); return; }
      seen.add(t);
      const raw = m[3], target = parseFloat(raw.replace(/,/g, ""));
      if (!isFinite(target) || target === 0) return;
      const dec = (raw.split(".")[1] || "").length, comma = raw.includes(",");
      const fmt = (v) => {
        let s = v.toFixed(dec);
        if (comma) s = Number(s).toLocaleString("en-IN", { minimumFractionDigits: dec, maximumFractionDigits: dec });
        return m[1] + m[2] + s + m[4];
      };
      const t0 = performance.now(), D = 650;
      const step = (now) => {
        const p = Math.min(1, (now - t0) / D);
        el.textContent = p < 1 ? fmt(target * (1 - Math.pow(1 - p, 3))) : t;
        if (p < 1) requestAnimationFrame(step);
      };
      requestAnimationFrame(step);
    });
  }

  // Debounced: wait until the page stops changing for 120ms, so measuring the tab bar
  // never forces a layout while Streamlit and Plotly are still drawing.
  let timer = 0;
  const tick = () => {
    clearTimeout(timer);
    timer = setTimeout(() => requestAnimationFrame(() => { tabs(); countUps(); }), 120);
  };
  new MutationObserver(tick).observe(doc.body, { childList: true, subtree: true });
  addEventListener("resize", tick, { passive: true });
  tick();
})();
