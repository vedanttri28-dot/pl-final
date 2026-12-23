// Every section heading (.sec in the app, .lp-sec on the home page) minimises and maximises what follows it, up to the next
// heading in the same column. The choice is kept in this browser. Runs in the page, so a click needs no server round trip.
(() => {
  if (window.__plFold) return;
  window.__plFold = true;
  const d = document, HEAD = '.sec, .lp-sec', ALL = '.pl-fold-all', SIDE = '.pl-side', BLOCK = '[data-testid="stVerticalBlock"]';
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem('pl_fold')) || {}; } catch (e) { /* private window: not remembered */ }
  const q = k => new URLSearchParams(location.search).get(k);
  const heads = () => [...d.querySelectorAll(HEAD)].filter(h => !h.closest('[data-stale="true"]'));
  const id = h => (q('page') || q('view') || 'first') + '|' + h.querySelector('h2,h3').textContent.trim();
  const shut = h => saved[id(h)] ?? h.classList.contains('shut0');
  const row = h => { let e = h; while (e && !(e.parentElement && e.parentElement.matches(BLOCK))) e = e.parentElement; return e; };
  const set = (e, k, v) => { if (e.getAttribute(k) !== v) e.setAttribute(k, v); };

  let tab = '';
  function showTab() {                                  // phones: the tabs slide sideways, so the open one is brought into view
    const on = d.querySelector('.st-key-pl_nav [data-testid="stBaseButton-primary"]');
    if (!on) return;
    const nav = on.closest('.st-key-pl_nav'), now = on.textContent + nav.scrollWidth + '/' + nav.clientWidth;   // again when the bar changes size
    if (now === tab) return;
    tab = now;
    nav.scrollLeft += on.getBoundingClientRect().left - nav.getBoundingClientRect().left - 60;
  }

  function apply() {
    showTab();
    const hide = new Set(), hs = heads();
    for (const h of hs) {
      const c = shut(h);
      h.classList.toggle('pl-shut', c);
      set(h, 'role', 'button'); set(h, 'tabindex', '0'); set(h, 'aria-expanded', String(!c));
      if (c) for (let n = row(h)?.nextElementSibling; n && !n.querySelector(HEAD); n = n.nextElementSibling) hide.add(n);
    }
    d.querySelectorAll('[data-pl-hide]').forEach(e => hide.has(e) || e.removeAttribute('data-pl-hide'));
    hide.forEach(e => e.hasAttribute('data-pl-hide') || e.setAttribute('data-pl-hide', ''));
    const word = hs.length && hs.every(shut) ? 'Maximise all' : 'Minimise all';
    d.querySelectorAll(ALL).forEach(b => {
      set(b, 'role', 'button'); set(b, 'tabindex', '0'); set(b, 'aria-label', word); set(b, 'data-sign', word[1] === 'i' ? '−' : '+');   // phones show the sign only
      if (b.textContent !== word) b.textContent = word;
    });
  }
  function keep(list, c) {
    list.forEach(h => { saved[id(h)] = c; });
    try { localStorage.setItem('pl_fold', JSON.stringify(saved)); } catch (e) { /* not remembered */ }
    apply();
    window.dispatchEvent(new Event('resize'));          // a chart opened from a closed section measures itself again
  }
  function act(e) {
    const t = e.target.closest?.(`${HEAD}, ${ALL}, ${SIDE}`);
    if (!t || e.target.closest('a, button, input')) return;
    if (e.type === 'keydown') { if (e.key !== 'Enter' && e.key !== ' ') return; e.preventDefault(); }
    if (t.matches(SIDE)) { d.querySelector('[data-testid="stExpandSidebarButton"]')?.click(); return; }   // phones: Streamlit's own button is in the header we hide
    if (t.matches(ALL)) { const hs = heads(); keep(hs, !hs.every(shut)); } else keep([t], !shut(t));
  }
  d.addEventListener('click', act);
  d.addEventListener('keydown', act);
  let due = 0;
  new MutationObserver(() => { due = due || requestAnimationFrame(() => { due = 0; apply(); }); })
    .observe(d.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-stale'] });
  apply();
})();
