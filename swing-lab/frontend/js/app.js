// Swing Lab – SPA-Einstieg: Hash-Router, globaler Zustand (Meta/Mandant/Branding).
import { api } from './api.js';
import { setActiveNav } from './ui.js';
import { renderHome } from './views/home.js';
import { renderNew } from './views/new.js';
import { renderAnalysis } from './views/analysis.js';
import { renderPlayers, renderPlayer } from './views/players.js';
import { renderSettings } from './views/settings.js';

export const state = { meta: null, cleanup: [] };

export function applyBranding(t) {
  document.documentElement.style.setProperty('--accent', t.accent_color);
  document.getElementById('brand-name').textContent = t.brand_name;
  document.title = `${t.brand_name} · Swing Lab`;
}

export async function loadMeta() {
  state.meta = await api.get('/meta');
  applyBranding(state.meta.tenant);
  const banner = document.getElementById('mock-banner');
  if (!state.meta.engines.mediapipe.available) {
    banner.hidden = false;
    banner.textContent = 'Hinweis: MediaPipe ist nicht verfügbar – Analysen laufen im MOCK-Modus (synthetischer Golfer). Siehe Einstellungen → Funktionsstatus.';
  } else banner.hidden = true;
  return state.meta;
}

const routes = [
  [/^#?\/?$/, 'home', (el) => renderHome(el)],
  [/^#\/new$/, 'new', (el) => renderNew(el)],
  [/^#\/analysis\/(\w+)$/, 'home', (el, m) => renderAnalysis(el, m[1])],
  [/^#\/players$/, 'players', (el) => renderPlayers(el)],
  [/^#\/players\/(\w+)$/, 'players', (el, m) => renderPlayer(el, m[1])],
  [/^#\/settings$/, 'settings', (el) => renderSettings(el)],
];

export function onLeave(fn) { state.cleanup.push(fn); }

async function router() {
  state.cleanup.splice(0).forEach((fn) => { try { fn(); } catch { /* */ } });
  const el = document.getElementById('app');
  const hash = location.hash || '#/';
  for (const [re, nav, fn] of routes) {
    const m = hash.match(re);
    if (m) {
      setActiveNav(nav);
      el.innerHTML = '<div class="loading">Lädt …</div>';
      try { await fn(el, m); } catch (e) {
        el.innerHTML = `<div class="err">Fehler: ${e.message}</div>`;
      }
      window.scrollTo(0, 0);
      return;
    }
  }
  location.hash = '#/';
}

(async () => {
  try { await loadMeta(); } catch (e) {
    document.getElementById('app').innerHTML = `<div class="err">Server nicht erreichbar: ${e.message}</div>`;
    return;
  }
  window.addEventListener('hashchange', router);
  router();
})();
