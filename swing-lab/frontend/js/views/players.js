import { api } from '../api.js';
import { html, raw, esc, toast, bindSeg, cmToIn, cmToFtIn, scoreBars, fmtDate } from '../ui.js';
import { analysisItem } from './home.js';

function playerForm(p = {}) {
  const h = p.height_cm ?? 180;
  return html`
    <label for="pn">Name</label><input type="text" id="pn" value="${p.name || ''}" placeholder="Name">
    <label for="ph">Körpergröße (cm)</label><input type="number" id="ph" value="${h}" min="100" max="230" inputmode="numeric">
    <small id="phc">= ${cmToIn(h).toFixed(1).replace('.', ',')} Zoll (${cmToFtIn(h)})</small>
    <label>Schlaghand</label>
    <div class="seg" id="pha" data-value="${p.handedness || 'right'}">
      <button data-value="right" class="${(p.handedness || 'right') === 'right' ? 'on' : ''}">Rechtshänder</button>
      <button data-value="left" class="${p.handedness === 'left' ? 'on' : ''}">Linkshänder</button>
    </div>`;
}

function wireForm(el) {
  bindSeg(el);
  el.querySelector('#ph').addEventListener('input', (e) => {
    const v = parseFloat(e.target.value);
    el.querySelector('#phc').textContent = v ? `= ${cmToIn(v).toFixed(1).replace('.', ',')} Zoll (${cmToFtIn(v)})` : '';
  });
  return () => ({
    name: el.querySelector('#pn').value.trim(),
    height_cm: parseFloat(el.querySelector('#ph').value),
    handedness: el.querySelector('#pha').dataset.value,
  });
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
          <small>${p.height_cm} cm · ${p.height_in.toFixed(1).replace('.', ',')} Zoll (${p.height_ft}) · ${p.handedness === 'left' ? 'Linkshänder' : 'Rechtshänder'}</small></div>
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
  const [{ player: p, analyses: hist }, analyses] = await Promise.all([
    api.get(`/players/${id}/history`), api.get(`/analyses?player_id=${id}`)]);
  const done = hist.filter((h) => h.score != null);
  el.innerHTML = html`
    <div class="page-head"><div><h1>${p.name}</h1>
      <small>${p.height_cm} cm · ${p.height_in.toFixed(1).replace('.', ',')} Zoll (${p.height_ft}) · ${p.handedness === 'left' ? 'Linkshänder' : 'Rechtshänder'}</small></div>
      <a class="btn btn-primary" href="#/new">+ Neue Analyse</a></div>
    <div class="grid grid-2">
      <div class="card"><h2>Score-Verlauf</h2>
        ${raw(done.length ? scoreBars(done, { labels: done.map((d) => fmtDate(d.created_at)), height: 110 }) +
          `<small class="muted">${done.length} bewertete Analysen · zuletzt ${Math.round(done[done.length - 1].score)} (${esc(done[done.length - 1].label)})</small>`
          : '<p class="muted">Noch keine bewerteten Analysen.</p>')}
      </div>
      <form class="card" id="f"><h2>Profil bearbeiten</h2>${raw(playerForm(p))}
        <button class="btn btn-dark mt" type="submit">Speichern</button></form>
    </div>
    <h2 class="mt">Video-Historie</h2>
    ${raw(analyses.length ? `<div class="list">${analyses.map(analysisItem).join('')}</div>` : '<p class="muted">Noch keine Videos.</p>')}`;
  const get = wireForm(el);
  el.querySelector('#f').addEventListener('submit', async (e) => {
    e.preventDefault();
    try { await api.put(`/players/${id}`, get()); toast('Gespeichert'); renderPlayer(el, id); } catch (err) { toast(err.message); }
  });
}
