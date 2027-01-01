/* Élevation Mer — front MVP */
(function () {
  'use strict';

  var params = new URLSearchParams(location.search);
  var TILES = params.get('tiles') || 'tiles';
  // PNG 1x1 réellement transparent (vérifié par décodage : RGBA [0,0,0,0]).
  // Sert de tuile de remplacement pour les 404 (tuiles vides non générées,
  // tuiles hors zone de données) — ne doit JAMAIS être coloré, sinon des
  // carrés pleins apparaissent sur la carte.
  var BLANK = 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNgYGBgAAAABQABeqhXUAAAAABJRU5ErkJggg==';

  var state = {
    stats: null,
    levels: [],
    level: null,
    mode: 'connectivity',
    opacity: 0.75,
    layer: null
  };

  var map = L.map('map', {
    center: [46.6, 2.4],
    zoom: 6,
    minZoom: 4,
    maxZoom: 14,
    zoomControl: true
  });

  // Pane dédiée pour le calque de submersion : z-index 350 (au-dessus du
  // tilePane OSM à 200, en dessous des overlays à 400). Encapsule le calque
  // dans son propre contexte d'empilement -> OSM ne peut jamais le recouvrir,
  // quel que soit le zoom (sinon le calque disparaît au-delà de z12).
  map.createPane('flood');
  map.getPane('flood').style.zIndex = 350;

  L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19,
    attribution: ''
  }).addTo(map);

  function fmt(n) {
    return n.toLocaleString('fr-FR', { maximumFractionDigits: 0 });
  }

  function nearestLevel(v) {
    var best = state.levels[0], bestD = Infinity;
    state.levels.forEach(function (l) {
      var d = Math.abs(l - v);
      if (d < bestD) { bestD = d; best = l; }
    });
    return best;
  }

  function levelKey(mode, level) {
    return mode + '|' + (level % 1 === 0 ? level.toFixed(0) : level.toString());
  }

  function updateLayer() {
    if (state.layer) { map.removeLayer(state.layer); state.layer = null; }
    var url = TILES + '/' + state.mode + '/' + state.level + '/{z}/{x}/{y}.png';
    state.layer = L.tileLayer(url, {
      pane: 'flood',
      maxNativeZoom: 12,
      maxZoom: 14,
      opacity: state.opacity,
      errorTileUrl: BLANK,
      className: 'flood-tiles'
    }).addTo(map);
    updateStats();
  }

  function updateStats() {
    var line = document.getElementById('stats-line');
    var sub = document.getElementById('stats-sub');
    if (!state.stats) { line.textContent = 'Chargement…'; return; }
    var r = state.stats.results[levelKey(state.mode, state.level)];
    if (!r) { line.textContent = 'Données indisponibles pour ce niveau.'; sub.textContent = ''; return; }
    var km2 = r.flooded_france_km2;
    var total = state.stats.meta.france_km2;
    var pct = total > 0 ? (100 * km2 / total) : 0;
    line.innerHTML = '<strong>' + fmt(km2) + ' km²</strong> inondés';
    sub.textContent = 'soit ' + pct.toFixed(1).replace('.', ',') + ' % du territoire français couvert par les données (' +
      fmt(total) + ' km²) — mode ' + (state.mode === 'connectivity' ? 'connectivité' : 'baignoire') +
      ', +' + state.level + ' m.';
  }

  function setLevel(v, fromSlider) {
    var snapped = nearestLevel(v);
    var changed = snapped !== state.level;
    state.level = snapped;
    document.getElementById('level-slider').value = snapped;
    document.getElementById('level-input').value = snapped;
    var hint = document.getElementById('level-hint');
    if (Math.abs(v - snapped) > 1e-9) {
      hint.textContent = 'Niveau affiché : +' + snapped + ' m (niveaux précalculés : ' +
        state.levels.join(' · ') + ' m — le curseur s’aligne sur le plus proche).';
    } else {
      hint.textContent = 'Niveau affiché : +' + snapped + ' m.';
    }
    if (changed) updateLayer(); else updateStats();
  }

  function setMode(m) {
    if (m === state.mode) return;
    state.mode = m;
    updateLayer();
  }

  // --- init : charge stats.json, puis règle la vue et le niveau
  fetch(TILES + '/stats.json').then(function (r) { return r.json(); }).then(function (s) {
    state.stats = s;
    state.levels = s.meta.levels.slice().sort(function (a, b) { return a - b; });
    if (s.meta.center) {
      map.setView([s.meta.center[0], s.meta.center[1]], s.meta.zoom || 6);
    }
    var slider = document.getElementById('level-slider');
    slider.min = state.levels[0];
    slider.max = state.levels[state.levels.length - 1];
    setLevel(parseFloat(slider.value));
    updateLayer();
  }).catch(function (e) {
    document.getElementById('stats-line').textContent = 'stats.json introuvable (' + TILES + '/stats.json).';
    console.error(e);
  });

  document.getElementById('level-slider').addEventListener('input', function (e) {
    setLevel(parseFloat(e.target.value), true);
  });
  document.getElementById('level-input').addEventListener('change', function (e) {
    var v = parseFloat(e.target.value);
    if (isNaN(v)) return;
    v = Math.min(66, Math.max(0.5, v));
    setLevel(v);
  });
  document.querySelectorAll('input[name="mode"]').forEach(function (el) {
    el.addEventListener('change', function (e) { setMode(e.target.value); });
  });
  document.getElementById('opacity').addEventListener('input', function (e) {
    state.opacity = parseFloat(e.target.value);
    if (state.layer) state.layer.setOpacity(state.opacity);
  });
})();
