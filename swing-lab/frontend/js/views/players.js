import { api } from '../api.js';
import { html, raw, esc, toast, bindSeg, cmToIn, cmToFtIn, scoreBars, fmtDate } from '../ui.js';
import { analysisItem } from './home.js';

const BUILDS = [['slim', 'schlank'], ['slim_athletic', 'schlank-athletisch'], ['athletic', 'athletisch'], ['strong', 'kräftig']];
const handText = (p) => (p.handedness === 'left' ? 'Linkshänder' : 'Rechtshänder');
const buildText = (p) => (BUILDS.find(([k]) => k === p.build) || [null, ''])[1];

function playerForm(p = {}, pros = null) {
  const h = p.height_cm ?? 180;
  const roleSel = pros ? html`
    <label for="prm">Pro-Vorbild</label>
    <select id="prm"><option value="">Automatisch: bester Körperbau-Match</option>
      ${raw(pros.map((m) => `<option value="${esc(m.id)}" ${p.role_model === m.id ? 'selected' : ''}>${esc(m.name)} – ${m.match} %${m.handedness === 'left' ? ' (Linkshänder)' : ''}</option>`).join(''))}
    </select>` : '';
  return html`
    <label for="pn">Name</label><input type="text" id="pn" value="${p.name || ''}" placeholder="Name">
    <label for="ph">Körpergröße (cm)</label><input type="number" id="ph" value="${h}" min="100" max="230" inputmode="numeric">
    <small id="phc">= ${cmToIn(h).toFixed(1).replace('.', ',')} Zoll (${cmToFtIn(h)})</small>
    <label>Schlaghand</label>
    <div class="seg" id="pha" data-value="${p.handedness || 'right'}">
      <button data-value="right" class="${(p.handedness || 'right') === 'right' ? 'on' : ''}">Rechtshänder</button>
      <button data-value="left" class="${p.handedness === 'left' ? 'on' : ''}">Linkshänder</button>
    </div>
    <small>Linkshänder werden für Messung & Pro-Vergleich automatisch gespiegelt (Rechtshänder-Norm).</small>
    <label>Statur <small class="muted">(für den Pro-Vergleich nach Körperbau)</small></label>
    <div class="seg seg-wrap" id="pb" data-value="${p.build || ''}">
      ${raw(BUILDS.map(([k, t]) => `<button data-value="${k}" class="${p.build === k ? 'on' : ''}">${t}</button>`).join(''))}
    </div>
    <label for="pw">Spannweite (cm, optional)</label>
    <input type="number" id="pw" value="${p.wingspan_cm ?? ''}" min="100" max="250" inputmode="numeric" placeholder="Fingerspitze zu Fingerspitze">
    <small id="pwc"></small>
    ${raw(roleSel)}`;
}

function wireForm(el) {
  bindSeg(el);
  const ape = () => {
    const h = parseFloat(el.querySelector('#ph').value); const w = parseFloat(el.querySelector('#pw').value);
    el.querySelector('#pwc').textContent = h && w
      ? `Spannweite ÷ Größe = ${(w / h).toFixed(2).replace('.', ',')} → ${w / h >= 1.02 ? 'lange Arme' : 'normale Armlänge'}` : '';
  };
  el.querySelector('#ph').addEventListener('input', (e) => {
    const v = parseFloat(e.target.value);
    el.querySelector('#phc').textContent = v ? `= ${cmToIn(v).toFixed(1).replace('.', ',')} Zoll (${cmToFtIn(v)})` : '';
    ape();
  });
  el.querySelector('#pw').addEventListener('input', ape);
  ape();
  return () => {
    const w = parseFloat(el.querySelector('#pw').value);
    return {
      name: el.querySelector('#pn').value.trim(),
      height_cm: parseFloat(el.querySelector('#ph').value),
      handedness: el.querySelector('#pha').dataset.value,
      build: el.querySelector('#pb').dataset.value || '',
      wingspan_cm: Number.isFinite(w) ? w : null,
      role_model: el.querySelector('#prm')?.value || '',
    };
  };
}

function prosCard(pros) {
  if (!pros.length) return '';
  return html`<div class="card"><h2>Pro-Vorbilder für deinen Körperbau</h2>
    <div class="list">${raw(pros.slice(0, 5).map((m) => html`
      <div class="list-item static"><div class="score-chip ${m.match >= 80 ? 'Good' : m.match >= 60 ? 'Okay' : 'Poor'}">${m.match}</div>
        <div class="li-main"><strong>${m.name}</strong> <small class="muted">${m.height_cm} cm · ${m.build} · ${m.handedness === 'left' ? 'Linkshänder' : 'Rechtshänder'}${m.verified ? '' : ' · Profil bitte prüfen'}</small>
        <small>${m.summary}</small><small class="muted">${m.reasons.join(' · ')}</small></div></div>`).join(''))}</div>
    <small class="muted">Match % aus Größe, Statur und Armlänge. Die Schlaghand zählt nicht – gespiegelt wird automatisch.</small></div>`;
}

export async function renderPlayers(el) {
  const players = await api.get('/players');
  el.innerHTML = html`
    <div class="page-head"><div><h1>Spieler</h1><small>Pro Spieler: Größe für die Kalibrierung, Video-Historie & Score-Verlauf.</small></div></div>
    <div class="grid grid-2">
      <div>${raw(players.length ? players.map((p) => html`
        <a class="list-item" href="#/players/${p.id}">
          <div class="score-chip">${p.name.slice(0, 1).toUpperCase()}</div>
          <div class="li-main"><strong>${p.name}</strong>
          <small>${p.height_cm} cm · ${p.height_in.toFixed(1).replace('.', ',')} Zoll (${p.height_ft}) · ${handText(p)}${p.build ? ' · ' + buildText(p) : ''}</small></div>
        </a>`).join('') : '<div class="empty"><div class="big">🏌️</div><p>Noch keine Spieler.</p></div>')}</div>
      <form class="card" id="f"><h2>Neuer Spieler</h2>${raw(playerForm())}
        <button class="btn btn-primary mt" type="submit">Anlegen</button></form>
    </div>`;
  const get = wireForm(el);
  el.querySelector('#f').addEventListener('submit', async (e) => {
    e.preventDefault();
    const b = get();
    if (!b.name) return toast('Bitte Namen eingeben');
    try { await api.post('/players', b); toast('Spieler angelegt'); renderPlayers(el); } catch (err) { toast(err.message); }
  });
}

export async function renderPlayer(el, id) {
  const [{ player: p, analyses: hist }, analyses, prosRes] = await Promise.all([
    api.get(`/players/${id}/history`), api.get(`/analyses?player_id=${id}`), api.get(`/players/${id}/pros`)]);
  const pros = prosRes.matches;
  const done = hist.filter((h) => h.score != null);
  el.innerHTML = html`
    <div class="page-head"><div><h1>${p.name}</h1>
      <small>${p.height_cm} cm · ${p.height_in.toFixed(1).replace('.', ',')} Zoll (${p.height_ft}) · ${handText(p)}${p.build ? ' · ' + buildText(p) : ''}${p.wingspan_cm ? ` · Spannweite ${p.wingspan_cm} cm` : ''}</small></div>
      <a class="btn btn-primary" href="#/new">+ Neue Analyse</a></div>
    <div class="grid grid-2">
      <div class="card"><h2>Score-Verlauf</h2>
        ${raw(done.length ? scoreBars(done, { labels: done.map((d) => fmtDate(d.created_at)), height: 110 }) +
          `<small class="muted">${done.length} bewertete Analysen · zuletzt ${Math.round(done[done.length - 1].score)} (${esc(done[done.length - 1].label)})</small>`
          : '<p class="muted">Noch keine bewerteten Analysen.</p>')}
      </div>
      <form class="card" id="f"><h2>Profil bearbeiten</h2>${raw(playerForm(p, pros))}
        <button class="btn btn-dark mt" type="submit">Speichern</button></form>
    </div>
    ${raw(prosCard(pros))}
    <h2 class="mt">Video-Historie</h2>
    ${raw(analyses.length ? `<div class="list">${analyses.map(analysisItem).join('')}</div>` : '<p class="muted">Noch keine Videos.</p>')}`;
  const get = wireForm(el);
  el.querySelector('#f').addEventListener('submit', async (e) => {
    e.preventDefault();
    try { await api.put(`/players/${id}`, get()); toast('Gespeichert'); renderPlayer(el, id); } catch (err) { toast(err.message); }
  });
}
