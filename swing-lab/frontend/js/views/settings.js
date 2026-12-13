import { api, tenant } from '../api.js';
import { state, loadMeta, applyBranding } from '../app.js';
import { html, raw, esc, toast } from '../ui.js';

const STATUS = { live: 'Läuft lokal', estimate: 'Schätzung', local: 'Lokal konfiguriert', planned: 'Phase 2' };

export async function renderSettings(el) {
  const [tenants, refs] = await Promise.all([api.get('/tenants'), api.get('/references/golf')]);
  const m = state.meta;
  const t = m.tenant;
  const eng = m.engines;
  el.innerHTML = html`
    <div class="page-head"><div><h1>Einstellungen</h1><small>Branding, Organisation, Funktionsstatus & Referenzwerte.</small></div></div>
    <div class="grid grid-2">
      <form class="card" id="brand">
        <h2>Branding</h2>
        <small>Erscheint in App, Coach-/Session-Videos und im PDF-Footer.</small>
        <label for="bn">Brand-Name</label><input type="text" id="bn" value="${t.brand_name}">
        <label for="on">Name der Organisation</label><input type="text" id="on" value="${t.name}">
        <label for="ac">Akzentfarbe</label>
        <div class="row"><input type="color" id="ac" value="${t.accent_color}"><code id="acv">${t.accent_color}</code></div>
        <button class="btn btn-primary mt" type="submit" ${raw(m.user.role === 'owner' ? '' : 'disabled')}>Speichern</button>
      </form>

      <div class="card">
        <h2>Organisation (Mandant)</h2>
        <small>Jeder Mandant (Club / Coach) hat getrennte Spieler, Videos, Ergebnisse und eigenes Branding.</small>
        <label for="ts">Aktiver Mandant</label>
        <select id="ts">${raw(tenants.map((x) => `<option value="${esc(x.slug)}" ${x.slug === t.slug ? 'selected' : ''}>${esc(x.name)} · ${esc(x.brand_name)} (${esc(x.role)})</option>`).join(''))}</select>
        <details><summary>Neuen Mandanten anlegen</summary>
          <label for="nt">Name</label><input type="text" id="nt" placeholder="z. B. Golfclub Musterstadt">
          <label for="nb">Brand-Name</label><input type="text" id="nb" placeholder="z. B. GC Musterstadt Academy">
          <button class="btn btn-dark mt" id="ntb">Anlegen & wechseln</button>
        </details>
        <p class="mt"><small>Rolle: <b>${m.user.role}</b> · Login & Rollen-Verwaltung: Phase 2 (Auth-Schnittstelle vorbereitet).</small></p>
      </div>

      <div class="card">
        <h2>Funktionsstatus (was ist echt, was ist Mock?)</h2>
        <dl class="kv">
          <dt>Pose-Tracking</dt><dd>${raw(eng.mediapipe.available ? '<span class="badge live">MediaPipe aktiv</span>' : '<span class="badge mock">MOCK aktiv</span>')}
            <br><small class="muted" style="font-weight:400">${eng.mediapipe.reason}</small></dd>
          <dt>Video-Encoder</dt><dd><small>${m.ffmpeg.split('/').pop()}</small></dd>
          <dt>Version</dt><dd>${m.version}</dd>
        </dl>
        <ul class="list mt">${raw(m.features.map((f) => `<li class="row" style="padding:6px 0;border-bottom:1px solid var(--line)">
          <span class="badge ${f.status}">${STATUS[f.status]}</span><b style="font-size:.9rem">${esc(f.name)}</b>
          <small class="muted" style="flex-basis:100%">${esc(f.note)}</small></li>`).join(''))}</ul>
      </div>

      <div class="card">
        <h2>Sportarten</h2>
        <ul>${raw(m.sports.map((s) => `<li>${esc(s.name)} ${s.available ? '<span class="badge live">aktiv</span>' : '<span class="badge planned">Phase 2</span>'}</li>`).join(''))}</ul>
        <h2 class="mt">Pro-Referenzwerte (Golf)</h2>
        <small>${esc(refs.provider)} · Version ${esc(refs.version)} · ${refs.verified ? 'verifiziert' : 'Richtwerte, bitte prüfen'}</small>
        <div class="table-wrap mt"><table><thead><tr><th>Messwert</th><th>Pro</th><th>Grün</th><th>Gelb</th></tr></thead><tbody>
        ${raw(Object.entries(refs.metrics).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${v.pro}</td><td>${v.green.join('–')}</td><td>${v.yellow.join('–')}</td></tr>`).join(''))}
        </tbody></table></div>
        <details><summary>Werte für diesen Mandanten überschreiben (JSON)</summary>
          <small>Nur geänderte Kennzahlen angeben, z. B. <code>{"metrics": {"head_move": {"green": [0, 8]}}}</code></small>
          <textarea id="refjson">{\n  "metrics": {}\n}</textarea>
          <button class="btn btn-dark mt" id="refsave">Speichern</button>
        </details>
        <h3 class="mt">Quellen</h3>
        <ul>${raw(Object.values(refs.sources).map((s) => `<li><small><b>${esc(s.title)}</b> – ${esc(s.note)}</small></li>`).join(''))}</ul>
      </div>
    </div>`;

  el.querySelector('#ac').addEventListener('input', (e) => {
    el.querySelector('#acv').textContent = e.target.value;
    document.documentElement.style.setProperty('--accent', e.target.value);
  });
  el.querySelector('#brand').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const nt = await api.put('/tenant', { brand_name: el.querySelector('#bn').value.trim(), name: el.querySelector('#on').value.trim(), accent_color: el.querySelector('#ac').value });
      state.meta.tenant = nt; applyBranding(nt); toast('Branding gespeichert');
    } catch (err) { toast(err.message); }
  });
  el.querySelector('#ts').addEventListener('change', async (e) => {
    tenant.set(e.target.value); await loadMeta(); toast(`Mandant: ${state.meta.tenant.name}`); renderSettings(el);
  });
  el.querySelector('#ntb').addEventListener('click', async (e) => {
    e.preventDefault();
    const name = el.querySelector('#nt').value.trim();
    const brand = el.querySelector('#nb').value.trim() || name;
    if (!name) return toast('Bitte einen Namen eingeben');
    try {
      const nt = await api.post('/tenants', { name, brand_name: brand, accent_color: '#2E86DE' });
      tenant.set(nt.slug); await loadMeta(); toast(`Mandant „${nt.name}“ angelegt`); renderSettings(el);
    } catch (err) { toast(err.message); }
  });
  el.querySelector('#refsave').addEventListener('click', async (e) => {
    e.preventDefault();
    try {
      const body = JSON.parse(el.querySelector('#refjson').value);
      await api.put('/references/golf', body); toast('Referenzwerte gespeichert'); renderSettings(el);
    } catch (err) { toast(`Fehler: ${err.message}`); }
  });
}
