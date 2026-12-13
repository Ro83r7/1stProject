// Kleine UI-Helfer (kein Framework nötig).
export const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[c]));

export function html(strings, ...vals) {
  return strings.reduce((acc, s, i) => {
    let v = i < vals.length ? vals[i] : '';
    if (Array.isArray(v)) v = v.join('');
    else if (v && typeof v === 'object' && '__raw' in v) v = v.__raw;
    else if (i < vals.length) v = esc(v);
    return acc + s + v;
  }, '');
}
export const raw = (s) => ({ __raw: s });

export function toast(msg, ms = 2600) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(t._timer);
  t._timer = setTimeout(() => { t.hidden = true; }, ms);
}

export const fmtDate = (ts) => new Date(ts * 1000).toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit', year: 'numeric' });
export const fmtDateTime = (ts) => new Date(ts * 1000).toLocaleString('de-DE', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' });
export const cmToIn = (cm) => (cm / 2.54);
export function cmToFtIn(cm) {
  const t = cm / 2.54; let ft = Math.floor(t / 12); let inch = Math.round(t - ft * 12);
  if (inch === 12) { ft += 1; inch = 0; }
  return `${ft}'${inch}"`;
}

export function fmtMetric(def, v) {
  if (v === null || v === undefined || Number.isNaN(v)) return '–';
  const s = Number(v).toFixed(def?.decimals ?? 0).replace('.', ',');
  if (!def) return s;
  return (def.unit === '°' || def.unit === ':1') ? `${s}${def.unit}` : `${s} ${def.unit}`;
}

export const STATUS_TEXT = {
  created: 'Angelegt', tracking: 'Tracking läuft', awaiting_review: 'Sichtprüfung', evaluating: 'Bewertung läuft',
  done: 'Fertig', error: 'Fehler',
};
export const PERSPECTIVE = { face_on: 'Face-On', down_the_line: 'Down-the-Line', other: 'Andere' };
export const MODE = { clip: 'Einzel-Clip', range_session: 'Range-Session' };
export const RATING_TEXT = { green: 'Super', yellow: 'Fast', red: 'Üben', na: '–' };

export function setActiveNav(name) {
  document.querySelectorAll('[data-nav]').forEach((a) => a.classList.toggle('active', a.dataset.nav === name));
}

export function bindSeg(root) {
  root.querySelectorAll('.seg').forEach((seg) => {
    seg.addEventListener('click', (e) => {
      const b = e.target.closest('button');
      if (!b) return;
      e.preventDefault();
      seg.querySelectorAll('button').forEach((x) => x.classList.toggle('on', x === b));
      seg.dataset.value = b.dataset.value;
      seg.dispatchEvent(new CustomEvent('change', { detail: b.dataset.value }));
    });
  });
}

export function scoreBars(values, { height = 90, labels } = {}) {
  // kleines SVG-Balkendiagramm (Scores 0–100)
  const n = values.length || 1;
  const w = Math.max(240, n * 18);
  const bw = w / n;
  const col = { Good: '#2ecc71', Okay: '#f1c40f', Poor: '#e74c3c' };
  const bars = values.map((v, i) => {
    const h = Math.max(2, (height - 14) * (v.score || 0) / 100);
    return `<rect x="${i * bw + bw * 0.15}" y="${height - h}" width="${bw * 0.7}" height="${h}" rx="3" fill="${col[v.label] || '#c4cad1'}"><title>${labels ? labels[i] : '#' + (i + 1)}: ${v.score ?? '–'}</title></rect>`;
  }).join('');
  return `<div class="chart"><svg viewBox="0 0 ${w} ${height}" preserveAspectRatio="none" style="height:${height}px">${bars}<line x1="0" x2="${w}" y1="${height - 0.5}" y2="${height - 0.5}" stroke="#c4cad1"/></svg></div>`;
}
