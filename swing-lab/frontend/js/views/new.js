import { api } from '../api.js';
import { state } from '../app.js';
import { html, raw, esc, bindSeg, cmToIn, cmToFtIn, toast } from '../ui.js';

export async function renderNew(el) {
  const players = await api.get('/players');
  const meta = state.meta;
  const mpOk = meta.engines.mediapipe.available;
  const opts = players.map((p) => `<option value="${esc(p.id)}" data-h="${p.height_cm}">${esc(p.name)} (${p.height_cm} cm)</option>`).join('');

  el.innerHTML = html`
    <div class="page-head"><div><h1>Neue Analyse</h1><small>Schritt 1 von 4 · Setup & Upload</small></div></div>
    <div class="steps"><span class="on">1 Setup</span><span>2 Tracking</span><span>3 Sichtprüfung</span><span>4 Ergebnis</span></div>
    <form id="f" class="grid grid-2">
      <div class="card">
        <h2>Spieler</h2>
        <label for="player">Wer schwingt?</label>
        <select id="player">${raw(opts)}<option value="__new">+ Neuer Spieler …</option></select>
        <div id="newp" hidden>
          <label for="pname">Name</label>
          <input type="text" id="pname" placeholder="z. B. Max Muster" autocomplete="off">
          <label>Schlaghand</label>
          <div class="seg" id="hand" data-value="right">
            <button class="on" data-value="right">Rechtshänder</button><button data-value="left">Linkshänder</button>
          </div>
        </div>
        <label for="height">Körpergröße <span class="hint">– zur Kalibrierung (Pixel → cm)</span></label>
        <input type="number" id="height" min="100" max="230" step="1" value="${players[0]?.height_cm ?? 180}" inputmode="numeric">
        <small id="hconv"></small>
      </div>

      <div class="card">
        <h2>Video</h2>
        <label class="file-drop" id="drop">
          <input type="file" id="file" accept="video/*,.mov,.mp4,.m4v">
          <div class="big">🎥</div>
          <div id="fname"><b>Video auswählen</b><br><small>iPhone: Mediathek oder direkt aufnehmen · Mac: MOV/MP4</small></div>
        </label>
        <label>Kamera-Perspektive</label>
        <div class="seg" id="persp" data-value="face_on">
          <button class="on" data-value="face_on">Face-On (frontal)</button>
          <button data-value="down_the_line">Down-the-Line</button>
        </div>
        <small class="hint">Face-On: Kamera schaut auf die Brust. Down-the-Line: Kamera hinter dem Spieler, Blick Richtung Ziel.</small>
        <details>
          <summary>So filmst du richtig (macht die Messung viel genauer)</summary>
          <ul class="film-tips">
            <li><b>Mindestens 60 Bilder pro Sekunde:</b> iPhone → Einstellungen → Kamera → Video aufnehmen → 1080p mit 60 fps. Dann ist der Schläger viel schärfer.</li>
            <li><b>Zeitlupe (Slo-Mo)</b> zeigt noch mehr Details, aber das iPhone spielt Anfang und Ende oft schneller ab. Dann stimmt der Tempo-Wert nicht. Stell in der Fotos-App vorher den ganzen Clip auf Zeitlupe.</li>
            <li><b>Stativ auf Handhöhe</b>, Kamera gerade halten, nicht mitschwenken.</li>
            <li><b>Down-the-Line:</b> 3 bis 4 m hinter dir, genau auf der Linie deiner Hände, parallel zum Ziel. Schon ein schräger Winkel täuscht Fehler vor.</li>
            <li><b>Face-On:</b> 3 bis 4 m vor dir, auf Höhe der Brustmitte.</li>
            <li><b>Platz lassen:</b> Auch oben muss der ganze Schläger im Bild bleiben.</li>
          </ul>
        </details>
        <label>Art des Videos</label>
        <div class="seg" id="mode" data-value="clip">
          <button class="on" data-value="clip">Einzel-Clip</button>
          <button data-value="range_session">Range-Session (viele Schwünge)</button>
        </div>
        <details>
          <summary>Erweitert</summary>
          <label for="step">Frame-Analyse: jedes n-te Frame <span class="hint">(kleiner = genauer, langsamer; Schlüsselphasen werden immer voll analysiert)</span></label>
          <select id="step">${raw([1, 2, 3, 4, 5, 6].map((n) => `<option value="${n}" ${n === meta.default_frame_step ? 'selected' : ''}>jedes ${n}. Frame${n === 3 ? ' (Standard)' : ''}</option>`).join(''))}</select>
          <label for="engine">Tracking-Engine</label>
          <select id="engine">
            <option value="auto">Automatisch ${mpOk ? '(MediaPipe)' : '(MediaPipe fehlt → Mock)'}</option>
            <option value="mediapipe" ${mpOk ? '' : 'disabled'}>MediaPipe Pose (echt)</option>
            <option value="mock">MOCK – synthetischer Golfer (Demo)</option>
          </select>
        </details>
      </div>
      <div class="card" style="grid-column: 1 / -1">
        <div class="row">
          <div class="spacer"><small>Tipp: Ganzer Körper inkl. Füße und Schläger im Bild, Kamera ruhig (Stativ), gutes Licht, Video startet vor dem Ausholen.</small></div>
          <button class="btn btn-primary" id="go" type="submit">Hochladen & Tracking starten</button>
        </div>
        <div id="up" hidden class="mt"><div class="progress"><div id="bar"></div></div><small id="uptxt">Upload …</small></div>
      </div>
    </form>`;

  bindSeg(el);
  const $ = (id) => el.querySelector(`#${id}`);
  const updConv = () => {
    const v = parseFloat($('height').value);
    $('hconv').textContent = v ? `= ${cmToIn(v).toFixed(1).replace('.', ',')} Zoll (${cmToFtIn(v)})` : '';
  };
  const sel = $('player');
  const syncPlayer = () => {
    const isNew = sel.value === '__new' || !players.length;
    $('newp').hidden = !isNew;
    if (!isNew) $('height').value = sel.selectedOptions[0].dataset.h;
    updConv();
  };
  if (!players.length) sel.value = '__new';
  sel.addEventListener('change', syncPlayer);
  $('height').addEventListener('input', updConv);
  syncPlayer();
  $('file').addEventListener('change', () => {
    const f = $('file').files[0];
    $('drop').classList.toggle('has', !!f);
    $('fname').innerHTML = f ? `<b>${esc(f.name)}</b><br><small>${(f.size / 1e6).toFixed(1)} MB</small>` : '<b>Video auswählen</b>';
  });

  $('f').addEventListener('submit', async (e) => {
    e.preventDefault();
    const file = $('file').files[0];
    if (!file) return toast('Bitte zuerst ein Video auswählen.');
    const height = parseFloat($('height').value);
    if (!(height >= 100 && height <= 230)) return toast('Körpergröße bitte in cm (100–230).');
    $('go').disabled = true;
    try {
      let playerId = sel.value;
      if (playerId === '__new' || !players.length) {
        const name = $('pname').value.trim();
        if (!name) { $('go').disabled = false; return toast('Bitte einen Namen eingeben.'); }
        const p = await api.post('/players', { name, height_cm: height, handedness: $('hand').dataset.value });
        playerId = p.id;
      }
      const fd = new FormData();
      fd.append('file', file);
      fd.append('player_id', playerId);
      fd.append('perspective', $('persp').dataset.value);
      fd.append('mode', $('mode').dataset.value);
      fd.append('frame_step', $('step').value);
      fd.append('engine', $('engine').value);
      fd.append('height_cm', String(height));
      $('up').hidden = false;
      const a = await api.upload('/analyses', fd, (p) => {
        $('bar').style.width = `${Math.round(p * 100)}%`;
        $('uptxt').textContent = p < 1 ? `Upload … ${Math.round(p * 100)} %` : 'Upload fertig – Tracking startet …';
      });
      location.hash = `#/analysis/${a.id}`;
    } catch (err) {
      toast(err.message, 5000);
      $('go').disabled = false;
    }
  });
}
