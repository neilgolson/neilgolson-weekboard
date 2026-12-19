// Hover or tap a cell for its details. Recent changes load on demand.
(() => {
  const g = document.getElementById('grid'), tip = document.getElementById('tip');
  if (!g || !tip) return;
  const cache = new Map();
  let cur = null;
  const place = ev => {
    const x = Math.min(ev.clientX + 12, innerWidth - 270), y = ev.clientY + 14;
    tip.style.left = x + 'px';
    tip.style.top = (y + tip.offsetHeight > innerHeight ? Math.max(4, ev.clientY - tip.offsetHeight - 8) : y) + 'px';
  };
  const render = el => {
    let h = el.dataset.t;
    const id = el.dataset.id;
    if (id && cache.has(id)) h += cache.get(id);
    tip.innerHTML = h;
  };
  const show = (ev, el) => {
    if (!el) { tip.style.display = 'none'; cur = null; return; }
    if (el !== cur) {
      cur = el; render(el);
      const id = el.dataset.id;
      if (id && !cache.has(id)) {
        cache.set(id, '');
        fetch(`/cell/${id}/events`).then(r => r.ok ? r.json() : []).then(evs => {
          const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
          cache.set(id, evs.length ? '<span class="ev">Last changes:<br>' +
            evs.map(e => `${esc(e.date)} · ${esc(e.field)} → ${esc(e.new_value)} (${esc(e.source)})`).join('<br>') + '</span>' : '');
          if (cur === el) render(el);
        }).catch(() => {});
      }
    }
    tip.style.display = 'block'; place(ev);
  };
  g.addEventListener('pointermove', ev => show(ev, ev.target.closest('[data-t]')));
  g.addEventListener('pointerleave', () => show(null, null));
  g.addEventListener('click', ev => { if (ev.target.closest('a')) return; show(ev, ev.target.closest('[data-t]')); });
})();
