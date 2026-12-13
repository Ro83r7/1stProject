import { api } from '../api.js';
import { html, raw, fmtDateTime, STATUS_TEXT, PERSPECTIVE, MODE } from '../ui.js';

export function analysisItem(a) {
  const score = a.session_score != null ? Math.round(a.session_score) : (a.status === 'done' ? '–' : '…');
  const statusBadge = a.status === 'done'
    ? html`<span class="badge ${a.session_label}">${a.session_label}</span>`
    : html`<span class="badge ${a.status === 'error' ? 'red' : a.status === 'awaiting_review' ? 'yellow' : ''}">${STATUS_TEXT[a.status] || a.status}</span>`;
  return html`
    <a class="list-item" href="#/analysis/${a.id}">
      <div class="score-chip ${a.session_label}">${score}</div>
      <div class="li-main">
        <strong>${a.player.name} · ${a.video.filename || 'Video'}</strong>
        <small>${fmtDateTime(a.created_at)} · ${PERSPECTIVE[a.video.perspective]} · ${MODE[a.mode]} · ${a.swing_count} ${a.swing_count === 1 ? 'Schwung' : 'Schwünge'}</small>
      </div>
      ${raw(statusBadge)}
      ${raw(a.engine_used === 'mock' ? '<span class="badge mock">MOCK</span>' : '')}
    </a>`;
}

export async function renderHome(el) {
  const [analyses, players] = await Promise.all([api.get('/analyses?limit=50'), api.get('/players')]);
  el.innerHTML = html`
    <div class="page-head">
      <div><h1>Analysen</h1><small>Golfschwung hochladen, prüfen, bewerten, exportieren.</small></div>
      <a class="btn btn-primary" href="#/new">+ Neue Analyse</a>
    </div>
    ${raw(players.length === 0 ? html`
      <div class="card">
        <h2>Willkommen bei Swing Lab 👋</h2>
        <p>So geht's: <b>1.</b> Spieler mit Körpergröße anlegen · <b>2.</b> Video hochladen ·
        <b>3.</b> Kontrollbilder prüfen · <b>4.</b> Ergebnis, Coach-Video & PDF-Report.</p>
        <a class="btn btn-primary" href="#/new">Los geht's</a>
      </div>` : '')}
    ${raw(analyses.length ? `<div class="list">${analyses.map(analysisItem).join('')}</div>` : html`
      <div class="empty"><div class="big">⛳️</div><p>Noch keine Analysen.</p></div>`)}
  `;
}
