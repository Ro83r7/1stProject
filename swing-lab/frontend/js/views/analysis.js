import { api } from '../api.js';
import { onLeave, state } from '../app.js';
import {
  html, raw, esc, toast, fmtDateTime, fmtMetric, PERSPECTIVE, MODE, RATING_TEXT, STATUS_TEXT, bindSeg, scoreBars, cmToIn,
} from '../ui.js';

const RUNNING = new Set(['tracking', 'evaluating', 'created']);
const EXPORTS = [
  { kind: 'coach_video', icon: '🎬', title: 'Coach-Video', desc: 'MP4 · 1080×1350 · gleiche Länge wie der Clip · Linien, Pfadkurve, Seitenpanel mit Live-Werten & Checks, Ergebnis-Flash.' },
  { kind: 'session_video', icon: '📈', title: 'Session-Video', desc: 'MP4 · Schwünge nummeriert, Ergebnis + Top-3-Werte je Schwung, laufender Session-Score, Summary-Screen am Ende.' },
  { kind: 'report_pdf', icon: '📄', title: 'Spieler-Report', desc: 'PDF · 1 Seite · Score, Pro-Vergleich, Session-Chart, 3 Standbilder, 2 Stärken, 1 Tipp, 3 Drills.' },
  { kind: 'positions', icon: '🖼️', title: 'Positions-Poster', desc: 'JPG · P1–P10 deines besten Schwungs auf einen Blick, mit Linien, Schaftebene und Schlägerkopf-Bahn.' },
];

export async function renderAnalysis(el, id) {
  let a = null;
  let tab = 'result';
  let mirror = false;
  let lastStatus = null;
  let timer = null;
  onLeave(() => clearInterval(timer));

  const load = async () => { a = await api.get(`/analyses/${id}`); return a; };
  const exportsRunning = () => (a.exports || []).some((e) => e.status === 'running' || e.status === 'queued');

  const poll = async () => {
    try {
      const prev = JSON.stringify((a.exports || []).map((e) => e.status));
      await load();
      if (a.status !== lastStatus) draw();
      else if (RUNNING.has(a.status)) drawProgress();
      else if (JSON.stringify(a.exports.map((e) => e.status)) !== prev || exportsRunning()) drawExports();
      if (!RUNNING.has(a.status) && !exportsRunning()) { clearInterval(timer); timer = null; }
    } catch (e) { /* weiter versuchen */ }
  };
  const ensurePolling = () => { if (!timer) timer = setInterval(poll, 1200); };

  function header() {
    const step = { tracking: 2, created: 2, awaiting_review: 3, evaluating: 4, done: 4, error: 0 }[a.status];
    const s = (n, t) => `<span class="${step > n ? 'done' : step === n ? 'on' : ''}">${n} ${t}</span>`;
    return html`
      <div class="page-head">
        <div>
          <h1>${a.player.name}</h1>
          <small>${fmtDateTime(a.created_at)} · ${a.video.filename} · ${PERSPECTIVE[a.video.perspective]} · ${MODE[a.mode]}</small>
        </div>
        <div class="row">
          ${raw(a.engine_used === 'mock' ? '<span class="badge mock">MOCK-Tracking</span>' : a.engine_used ? '<span class="badge live">MediaPipe</span>' : '')}
          <a class="btn btn-ghost btn-sm" href="#/players/${a.player.id}">Spieler-Historie</a>
        </div>
      </div>
      <div class="steps">${raw(s(1, 'Setup') + s(2, 'Tracking') + s(3, 'Sichtprüfung') + s(4, 'Ergebnis'))}</div>`;
  }

  function draw() {
    lastStatus = a.status;
    let body = '';
    if (RUNNING.has(a.status)) { body = progressCard(); ensurePolling(); }
    else if (a.status === 'awaiting_review') body = reviewView();
    else if (a.status === 'done') body = doneView();
    else if (a.status === 'error') body = errorView();
    el.innerHTML = header() + body;
    wire();
    if (exportsRunning()) ensurePolling();
  }

  function progressCard() {
    const j = a.job || {};
    const pct = Math.round((j.progress || 0) * 100);
    return html`<div class="card" id="prog">
      <h2>${STATUS_TEXT[a.status]} …</h2>
      <div class="progress"><div style="width:${pct}%"></div></div>
      <p class="muted">${j.message || 'Wartet …'} (${pct} %)</p>
      <small>Du kannst die Seite offen lassen – die Analyse läuft lokal auf deinem Mac.</small>
    </div>`;
  }
  function drawProgress() {
    const p = el.querySelector('#prog');
    if (p) p.outerHTML = progressCard();
  }

  function errorView() {
    return html`<div class="err"><b>Fehler:</b> ${a.error || (a.job && a.job.error) || 'Unbekannt'}</div>
      ${raw(retrackForm(true))}`;
  }

  // ---------------- Sichtprüfung ----------------
  function trackingInfo(t) {
    const c = t.calibration;
    const joints = Object.entries(t.joint_visibility || {}).map(([k, v]) =>
      `<span class="badge ${v > 0.75 ? 'green' : v > 0.5 ? 'yellow' : 'red'}">${esc(k)} ${Math.round(v * 100)}%</span>`).join(' ');
    const balls = Object.values(t.balls || {}).filter(Boolean).length;
    return html`
      <dl class="kv">
        <dt>Tracking</dt><dd>${t.engine_label}</dd>
        <dt>Schwünge erkannt</dt><dd>${t.segments.length}</dd>
        <dt>Frames</dt><dd>${t.analyzed_frames} analysiert (jedes ${t.frame_step}. + ${t.refined_frames} Feinanalyse) · Person in ${Math.round(t.detection_rate * 100)} %</dd>
        <dt>Video</dt><dd>${t.video.width}×${t.video.height} · ${Math.round(t.video.fps)} fps · ${t.video.duration_s} s</dd>
        <dt>Kalibrierung</dt><dd>${c.height_cm} cm = ${c.height_in.toFixed(1).replace('.', ',')} Zoll (${c.height_ft}) → Körper im Bild ≈ ${Math.round(c.body_height_px)} px, 1 cm ≈ ${c.px_per_cm.toFixed(2).replace('.', ',')} px ${raw(c.reliable ? '' : '<span class="badge red">unsicher</span>')}</dd>
        <dt>Methode</dt><dd class="muted" style="font-weight:400">${c.method}</dd>
        <dt>Schläger</dt><dd>${raw(clubInfo(t.club))}</dd>
        <dt>Ball</dt><dd>${balls ? `${balls} × in Ansprechposition gefunden` : 'nicht erkannt (optional)'} <span class="badge estimate">Heuristik</span></dd>
        <dt>Rechenzeit</dt><dd>${t.seconds} s</dd>
      </dl>
      <div class="mt">${raw(joints)}</div>`;
  }

  function clubInfo(c) {
    const s = c.shaft_tracking || {};
    if (s.seen_share != null && !s.fallback) {
      return `ShaftNet (neuronales Netz): im Schwung in ${Math.round(s.seen_share * 100)} % der Bilder gesehen, ${Math.round(s.gap_share * 100)} % kurz verdeckt und geschätzt (gestrichelt) <span class="badge live">gemessen</span>`;
    }
    return `${esc(s.method || c.method)} <span class="badge estimate">grobe Schätzung</span>`;
  }

  function stillsGrid(t) {
    if (!t.stills?.length) return '<p class="muted">Keine Standbilder.</p>';
    return `<div class="stills">${t.stills.map((s) => `
      <figure><a href="${api.url(`/analyses/${a.id}/stills/${s.file}`)}" target="_blank" rel="noopener">
        <img loading="lazy" src="${api.url(`/analyses/${a.id}/stills/${s.file}`)}&v=${a.updated_at}" alt="${esc(s.label)}"></a>
        <figcaption>${esc(s.label)}</figcaption></figure>`).join('')}</div>`;
  }

  function retrackForm(open = false) {
    const steps = [1, 2, 3, 4, 5, 6].map((n) => `<option value="${n}" ${n === a.frame_step ? 'selected' : ''}>jedes ${n}. Frame</option>`).join('');
    const mp = state.meta.engines.mediapipe.available;
    return html`<details class="card" ${raw(open ? 'open' : '')}>
      <summary>Einstellungen ändern & neu tracken</summary>
      <div class="grid grid-2">
        <div><label>Körpergröße (cm)</label><input type="number" id="r-h" value="${a.height_cm}" min="100" max="230">
          <small id="r-hc">= ${cmToIn(a.height_cm).toFixed(1).replace('.', ',')} Zoll</small></div>
        <div><label>Frame-Analyse</label><select id="r-step">${raw(steps)}</select></div>
        <div><label>Perspektive</label><div class="seg" id="r-p" data-value="${a.video.perspective}">
          <button data-value="face_on" class="${a.video.perspective === 'face_on' ? 'on' : ''}">Face-On</button>
          <button data-value="down_the_line" class="${a.video.perspective === 'down_the_line' ? 'on' : ''}">Down-the-Line</button></div></div>
        <div><label>Art</label><div class="seg" id="r-m" data-value="${a.mode}">
          <button data-value="clip" class="${a.mode === 'clip' ? 'on' : ''}">Einzel-Clip</button>
          <button data-value="range_session" class="${a.mode === 'range_session' ? 'on' : ''}">Range-Session</button></div></div>
        <div><label>Engine</label><select id="r-e">
          <option value="auto">Automatisch</option><option value="mediapipe" ${raw(mp ? '' : 'disabled')}>MediaPipe</option>
          <option value="mock" ${raw(a.engine_requested === 'mock' ? 'selected' : '')}>MOCK (Demo)</option></select></div>
      </div>
      <button class="btn btn-dark mt" id="retrack">Neu tracken</button>
    </details>`;
  }

  function reviewView() {
    const t = a.tracking;
    const warns = (t.warnings || []).map((w) => `<div class="warn">⚠️ ${esc(w)}</div>`).join('');
    const swings = t.segments.map((s) => {
      const e = s.events; const fps = t.video.fps;
      return `<li>Schwung ${s.index + 1}: Start ${(e.takeaway / fps).toFixed(2)} s · Top ${(e.top / fps).toFixed(2)} s · Treffmoment ${(e.impact / fps).toFixed(2)} s ${s.confidence < 1 ? '<span class="badge yellow">unsicher</span>' : ''}</li>`;
    }).join('');
    return html`
      ${raw(warns)}
      <div class="card">
        <div class="card-head"><h2>Sichtprüfung: Stimmen die Linien?</h2></div>
        <p>Schau dir die Kontrollbilder an: Sitzen die Punkte auf Schultern, Ellbogen, Handgelenken, Hüften, Knien und Knöcheln?
        Zeigt „Top“ wirklich den höchsten Punkt und „Treffmoment“ den Ball-Kontakt? Wenn ja → Bewertung starten.</p>
        <div class="row"><button class="btn btn-primary" id="eval" ${raw(t.segments.length ? '' : 'disabled')}>✓ Sieht gut aus – Bewertung starten</button></div>
      </div>
      <div class="card"><h2>Kontroll-Standbilder</h2>${raw(stillsGrid(t))}</div>
      <div class="grid grid-2">
        <div class="card"><h2>Tracking-Details</h2>${raw(trackingInfo(t))}</div>
        <div class="card"><h2>Erkannte Schwünge</h2><ul>${raw(swings || '<li>Keine</li>')}</ul>
          <video class="player" controls playsinline preload="metadata" src="${api.url(`/analyses/${a.id}/video`)}"></video></div>
      </div>
      ${raw(retrackForm())}`;
  }

  // ---------------- Ergebnis ----------------
  function defs() { return Object.fromEntries(a.results.metrics.map((m) => [m.id, m])); }

  function doneView() {
    const r = a.results; const s = r.session; const fb = r.feedback;
    const tabs = [['result', 'Ergebnis'], ['positions', 'Positionen'], ['numbers', 'Zahlen'], ['pro', 'Pro-Vergleich'], ['stills', 'Kontrollbilder'], ['video', 'Video'], ['export', 'Export']];
    return html`
      ${raw(r.is_mock ? '<div class="warn">⚠️ MOCK-Daten: Diese Werte stammen vom synthetischen Demo-Golfer, nicht aus deinem Video.</div>' : '')}
      <div class="card dark">
        <div class="hero">
          <div class="hero-score ${s.label}"><b>${s.score != null ? Math.round(s.score) : '–'}</b><span>${s.label}</span></div>
          <div>
            <div class="muted" style="color:#9aa3ad">Session-Score · ${s.swing_count} ${s.swing_count === 1 ? 'Schwung' : 'Schwünge'}</div>
            <h2 style="margin:4px 0 8px">${fb.fix?.text || ''}</h2>
            <small style="color:#9aa3ad">Good ${s.counts.Good} · Okay ${s.counts.Okay} · Poor ${s.counts.Poor} · Beste Serie ${s.best_streak}</small>
          </div>
        </div>
      </div>
      <div class="tabs">${raw(tabs.map(([k, t]) => `<button data-tab="${k}" class="${tab === k ? 'on' : ''}">${t}</button>`).join(''))}</div>
      <div id="tab">${raw(tabBody())}</div>`;
  }

  function tabBody() {
    switch (tab) {
      case 'positions': return positionsTab();
      case 'numbers': return numbersTab();
      case 'pro': return proTab();
      case 'stills': return `<div class="card"><h2>Kontrollbilder</h2>${stillsGrid(a.tracking)}</div>${retrackForm()}`;
      case 'video': return `<div class="card"><video class="player" controls playsinline preload="metadata" src="${api.url(`/analyses/${a.id}/video`)}"></video></div>`;
      case 'export': return '<div id="exports"></div>';
      default: return resultTab();
    }
  }

  function resultTab() {
    const fb = a.results.feedback;
    const strengths = fb.strengths.map((x) => `<p>✅ ${esc(x.text)}</p>`).join('');
    const drills = fb.drills.map((d, i) => `<div class="drill"><div><span class="n">${i + 1}</span><b>${esc(d.name)}</b></div>
      <p>${esc(d.how)}</p><div class="reps">🔁 ${esc(d.reps)}</div></div>`).join('');
    return html`
      <div class="grid grid-2">
        <div class="feedback-box good"><h3>Das kannst du schon richtig gut</h3>${raw(strengths)}</div>
        <div class="feedback-box fix"><h3>Dein wichtigster Tipp</h3><p><b>${fb.fix.text}</b></p></div>
      </div>
      <div class="card style-lines"><h3>Dein Stil im Vergleich zu den Profis</h3><p>${fb.style[0]}</p><p>${fb.style[1]}</p></div>
      <div class="card"><h3>Deine 3 Übungen für nächste Woche</h3><div class="grid grid-3">${raw(drills)}</div></div>
      <p class="muted"><small>${a.results.disclaimer}</small></p>`;
  }

  const POS_HINT = {
    P1: 'Rücken gerade, Arme hängen locker.', P2: 'Schläger parallel zum Boden und zur Ziellinie.',
    P3: 'Der vordere Arm ist waagerecht, der Schläger zeigt nach oben.', P4: 'Der Rücken zeigt zum Ziel, die Vorbeuge bleibt.',
    P5: 'Der Arm ist wieder waagerecht. Die Hüfte ist schon unterwegs zum Ziel.', P6: 'Schläger waagerecht, die Hände sind vor dem Schlägerkopf.',
    P7: 'Hüfte offen, Kopf ruhig.', P8: 'Beide Arme sind lang, der Körper dreht weiter.',
    P9: 'Die Brust zeigt zum Ziel.', P10: 'Du stehst ruhig auf dem vorderen Fuß.',
  };

  function positionsTab() {
    const list = a.results.position_stills || [];
    if (!list.length) return '<div class="card"><p class="muted">Für diese Analyse gibt es noch keine Positions-Bilder. Unter „Kontrollbilder“ neu tracken.</p></div>';
    const t0 = list[0].t;
    const missing = Object.keys(POS_HINT).filter((p) => !list.some((x) => x.p === p));
    const imgs = list.map((x) => `<figure><a href="${api.url(`/analyses/${a.id}/stills/${x.file}`)}" target="_blank" rel="noopener">
      <img loading="lazy" src="${api.url(`/analyses/${a.id}/stills/${x.file}`)}&v=${a.updated_at}" alt="${esc(x.p)} ${esc(x.label)}"></a>
      <figcaption><b>${esc(x.p)} · ${esc(x.label)}</b><br><small class="muted">${esc(x.part)} · ${(x.t - t0).toFixed(2).replace('.', ',')} s</small><br><small>${esc(POS_HINT[x.p])}</small>${x.club_hidden ? '<br><small class="muted">Schläger hier verdeckt oder nicht sicher erkannt, darum nicht eingezeichnet.</small>' : ''}</figcaption></figure>`).join('');
    return html`<div class="card"><div class="card-head"><h2>Dein Schwung in den Positionen P1 bis P10</h2></div>
      <p class="muted"><small>So sprechen Golflehrer über den Schwung. Unter jedem Bild steht, worauf du achten kannst.
      Gelb: Weg des Schlägerkopfs beim Ausholen. Orange: Weg nach unten und durch. Fein gestrichelt: Schaftebene vom Ansprechen.</small></p>
      <div class="stills">${raw(imgs)}</div>
      ${raw(missing.length ? `<p class="muted mt"><small>Nicht sicher zu sehen und deshalb weggelassen: ${missing.join(', ')}.</small></p>` : '')}</div>`;
  }

  function numbersTab() {
    const r = a.results; const d = defs();
    const cols = ['tempo_ratio', 'head_move', 'spine_angle', 'spine_change', 'knee_flex', 'hip_turn', 'shoulder_turn', 'backswing_s', 'downswing_s', 'hand_path', 'plane_p5', 'plane_impact', 'hip_shift', 'wrist_lag']
      .filter((c) => d[c] && r.swings.some((s) => s.values[c] != null));
    const head = cols.map((c) => `<th title="${esc(d[c].label)}">${esc(d[c].short)}</th>`).join('');
    const rows = r.swings.map((s) => {
      const cells = cols.map((c) => {
        const rt = s.ratings[c]?.rating;
        const pm = s.plus_minus?.[c];
        return `<td class="${rt ? 'c-' + rt : ''}">${esc(fmtMetric(d[c], s.values[c]))}${pm != null && s.values[c] != null ? `<br><small class="muted">± ${esc(pmText(d[c], pm))}</small>` : ''}</td>`;
      }).join('');
      const tag = s.is_best ? ' <span class="badge green">Bester</span>' : s.is_worst ? ' <span class="badge red">Schwächster</span>' : '';
      return `<tr class="${s.is_best ? 'best' : s.is_worst ? 'worst' : ''}"><td class="sticky"><b>#${s.index + 1}</b>${tag}</td>
        <td><span class="badge ${s.label}">${s.label} ${s.score != null ? Math.round(s.score) : ''}</span></td>${cells}</tr>`;
    }).join('');
    const chart = r.swings.length > 1 ? `<div class="card"><h3>Score pro Schwung</h3>${scoreBars(r.swings, { labels: r.swings.map((s) => '#' + (s.index + 1)) })}
      ${s2(r.session.first_vs_last)}</div>` : '';
    return html`
      <div class="summary-line">💡 ${r.feedback.main_difference}</div>
      <div class="card mt">
        <div class="table-wrap"><table><thead><tr><th class="sticky">Schwung</th><th>Ergebnis</th>${raw(head)}</tr></thead><tbody>${raw(rows)}</tbody></table></div>
        <small class="muted">1 Zeile pro Schwung · Farbe = Ampel gegen Pro-Bereich · grüner Rand = bester, roter Rand = schwächster Schwung.
        „±“ zeigt, wie stark der Wert schwankt, wenn man dasselbe Video noch einmal misst. Spalten ohne Farbe haben keinen gesicherten Pro-Bereich und zählen nicht zum Score.
        Drehwinkel aus nur einer Kamera sind Schätzungen.</small>
        ${raw([...new Set(r.swings.flatMap((s) => s.notes || []))].map((n) => `<p class="muted mt"><small>ℹ️ ${esc(n)}</small></p>`).join(''))}
      </div>${raw(chart)}`;
  }
  const pmText = (def, v) => { const n = Math.max(v, 0.5 * 10 ** -def.decimals); return `${n.toFixed(n < 1 ? Math.max(1, def.decimals) : def.decimals).replace('.', ',')}${def.unit === ':1' ? '' : def.unit === '°' ? '°' : ' ' + def.unit}`; };
  const s2 = (fl) => (fl && fl.first != null ? `<small>${esc(fl.label)}: Ø ${fl.first} → ${fl.last} (${fl.delta > 0 ? '+' : ''}${fl.delta})</small>` : '');

  function proTab() {
    const r = a.results; const d = defs(); const refs = r.references;
    const methods = r.swings[0]?.methods || {};
    const mkey = { tempo_ratio: 'tempo' };
    const rows = Object.entries(r.session_ratings).map(([mid, rt]) => {
      const ref = refs.metrics[mid];
      const src = (ref.sources || []).map((k) => refs.sources[k]?.title).filter(Boolean).join('; ');
      return `<tr><td><b>${esc(d[mid].label)}</b><br><small class="muted">${esc(d[mid].kid_text)}</small></td>
        <td><b>${esc(fmtMetric(d[mid], r.session_values[mid]))}</b></td>
        <td>${esc(fmtMetric(d[mid], ref.pro))}<br><small class="muted">grün ${esc(fmtMetric(d[mid], ref.green[0]))}–${esc(fmtMetric(d[mid], ref.green[1]))}</small></td>
        <td><span class="row" style="gap:6px"><span class="dot ${rt.rating}"></span>${RATING_TEXT[rt.rating]}</span></td>
        <td style="white-space:normal;min-width:200px"><small>${esc(methods[mkey[mid] || mid] || '')}</small></td>
        <td style="white-space:normal;min-width:240px"><small>${esc(src)}</small></td></tr>`;
    }).join('');
    const hand = r.handedness?.mirrored_for_reference
      ? `<div class="summary-line">🔁 ${esc(r.handedness.note)}</div>` : '';
    return html`
      ${raw(roleModelCard())}${raw(hand)}
      <div class="card">
        <div class="card-head"><h2>Vergleich mit guten Spielern / Pros</h2>
          <span class="badge ${refs.verified ? 'green' : 'local'}">${refs.provider} · v${refs.version}</span></div>
        <div class="style-lines"><p>${r.feedback.style[0]}</p><p>${r.feedback.style[1]}</p></div>
        <div class="table-wrap mt"><table><thead><tr><th>Messwert</th><th>Du (Median)</th><th>Pros</th><th>Ampel</th><th>Messmethode</th><th>Quelle</th></tr></thead>
        <tbody>${raw(rows)}</tbody></table></div>
        <p class="muted mt"><small>${refs.disclaimer} Live-Web-Recherche aktueller Referenzwerte: Phase 2 (Schnittstelle vorbereitet).</small></p>
      </div>`;
  }

  function roleModelCard() {
    const rm = a.role_model;
    if (!rm) return '';
    const p = rm.pro;
    const lines = rm.lines.map((ln) => `<div class="rm-line">
      ${ln.label ? `<div class="row" style="gap:8px"><span class="dot ${ln.rating || 'na'}"></span><b>${esc(ln.label)}: du ${esc(ln.you)}</b></div>` : ''}
      <div>${esc(p.name.split(' ').slice(-1)[0])}: ${esc(ln.pro_text)}</div>
      ${ln.you_vs_pro ? `<small class="muted">${esc(ln.you_vs_pro)}</small>` : ''}
      ${ln.source?.url ? `<small><a href="${esc(ln.source.url)}" target="_blank" rel="noopener">Quelle: ${esc(ln.source.title)}</a></small>`
        : ln.source?.title ? `<small class="muted">Quelle: ${esc(ln.source.title)}</small>` : ''}</div>`).join('');
    const alts = rm.alternatives.map((m) => `${esc(m.name)} ${m.match} %`).join(' · ');
    return html`<div class="card role-model">
      <div class="rm-head"><div class="rm-match">${rm.match}<small style="font-size:14px">%</small></div>
        <div><div class="muted"><small>${rm.chosen ? 'DEIN GEWÄHLTES VORBILD' : 'DEIN VORBILD NACH KÖRPERBAU'}</small></div>
        <h2 style="margin:2px 0">${p.name}</h2>
        <small class="muted">${p.height_cm} cm${p.weight_kg ? ` · ${p.weight_kg} kg` : ''} · ${p.handedness === 'left' ? 'Linkshänder' : 'Rechtshänder'}${p.verified ? '' : ' · Profil bitte prüfen'}</small></div></div>
      <p>${p.summary}</p>
      <small class="muted">Warum: ${rm.reasons.join(' · ')}</small>
      <div class="mt">${raw(lines)}</div>
      ${raw(rm.mirror_hint ? `<div class="summary-line mt">🪞 ${esc(rm.mirror_hint)}</div>` : '')}
      ${raw(rm.body_tips.map((t) => `<p class="mt"><small>📏 ${esc(t)}</small></p>`).join(''))}
      <small class="muted">Weitere passende Pros: ${raw(alts)} · Vorbild ändern unter Spieler → Profil.<br>${rm.note}</small>
    </div>`;
  }

  // ---------------- Exporte ----------------
  function drawExports() {
    const box = el.querySelector('#exports');
    if (!box) return;
    const lefty = a.player.handedness === 'left';
    box.innerHTML = `<label class="check-row"><input type="checkbox" id="mirror" ${mirror ? 'checked' : ''}>
      Gespiegelt exportieren ${lefty ? '(du erscheinst als Rechtshänder – ideal neben Pro-Videos)' : '(Linkshänder-Ansicht)'}</label>
      <div class="grid grid-3">${EXPORTS.map((x) => {
      const list = (a.exports || []).filter((e) => e.kind === x.kind && !!e.mirror === mirror);
      const last = list[list.length - 1];
      let status = '';
      if (last && (last.status === 'running' || last.status === 'queued')) {
        const p = Math.round((last.job?.progress || 0) * 100);
        status = `<div class="progress"><div style="width:${p}%"></div></div><small>${esc(last.job?.message || 'Läuft …')} (${p} %)</small>`;
      } else if (last && last.status === 'done') {
        const u = api.url(`/exports/${last.id}/file`);
        status = (x.kind === 'positions' ? `<img src="${u}" alt="Positions-Poster" style="width:100%;border-radius:12px">` : x.kind !== 'report_pdf' ? `<video class="player" controls playsinline preload="metadata" src="${u}"></video>` : '') +
          `<div class="row"><a class="btn btn-sm btn-dark" href="${u}" target="_blank" rel="noopener">Ansehen</a>
           <a class="btn btn-sm btn-ghost" href="${u}&download=1">Download</a></div>`;
      } else if (last && last.status === 'error') {
        status = `<div class="err">${esc(last.error || 'Fehler')}</div>`;
      }
      const busy = last && (last.status === 'running' || last.status === 'queued');
      return `<div class="card export-card"><div class="icon">${x.icon}</div><h3>${x.title}</h3><small>${x.desc}</small>
        ${status}<button class="btn ${last?.status === 'done' ? 'btn-ghost' : 'btn-primary'}" data-export="${x.kind}" ${busy ? 'disabled' : ''}>
        ${last?.status === 'done' ? 'Neu erstellen' : 'Erstellen'}</button></div>`;
    }).join('')}</div>
    <p class="muted"><small>Branding (Name, Farbe) aus Einstellungen: <b>${esc(state.meta.tenant.brand_name)}</b>. Videos sind H.264-MP4 – auf iPhone direkt abspielbar und teilbar.</small></p>`;
    box.querySelector('#mirror').addEventListener('change', (e) => { mirror = e.target.checked; drawExports(); });
    box.querySelectorAll('[data-export]').forEach((b) => b.addEventListener('click', async () => {
      b.disabled = true;
      try {
        await api.post(`/analyses/${a.id}/exports`, { kind: b.dataset.export, mirror });
        await load(); drawExports(); ensurePolling();
      } catch (e) { toast(e.message); b.disabled = false; }
    }));
  }

  // ---------------- Events ----------------
  function wire(root = el) {
    bindSeg(root);
    root.querySelector('#eval')?.addEventListener('click', async (e) => {
      e.target.disabled = true;
      try { await api.post(`/analyses/${a.id}/evaluate`); await load(); draw(); } catch (err) { toast(err.message); e.target.disabled = false; }
    });
    root.querySelector('#retrack')?.addEventListener('click', async (e) => {
      e.preventDefault();
      const body = {
        height_cm: parseFloat(el.querySelector('#r-h').value), frame_step: parseInt(el.querySelector('#r-step').value, 10),
        perspective: el.querySelector('#r-p').dataset.value, mode: el.querySelector('#r-m').dataset.value,
        engine: el.querySelector('#r-e').value,
      };
      try { await api.post(`/analyses/${a.id}/retrack`, body); await load(); draw(); } catch (err) { toast(err.message); }
    });
    root.querySelector('#r-h')?.addEventListener('input', (ev) => {
      const v = parseFloat(ev.target.value);
      el.querySelector('#r-hc').textContent = v ? `= ${cmToIn(v).toFixed(1).replace('.', ',')} Zoll` : '';
    });
    if (root !== el) return;
    el.querySelectorAll('[data-tab]').forEach((b) => b.addEventListener('click', () => {
      tab = b.dataset.tab;
      el.querySelectorAll('[data-tab]').forEach((x) => x.classList.toggle('on', x === b));
      const box = el.querySelector('#tab');
      box.innerHTML = tabBody();
      wire(box);
      if (tab === 'export') drawExports();
    }));
    if (tab === 'export') drawExports();
  }

  await load();
  draw();
}
