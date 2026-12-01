const API_BASE = window.API_BASE || 'http://127.0.0.1:5000';

const map = L.map('map').setView([-14.4100, 35.2200], 9);

L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution: '&copy; OpenStreetMap contributors'
}).addTo(map);

// Panes control what sits on top of what: coverage < dimmed outside area < flood zones < schools
map.createPane('coverage');
map.getPane('coverage').style.zIndex = 300;
map.createPane('mask');
map.getPane('mask').style.zIndex = 350;
map.getPane('mask').style.pointerEvents = 'none';

const coverageLayer = L.layerGroup().addTo(map);
const districtLayer = L.layerGroup().addTo(map);
const floodLayer = L.layerGroup().addTo(map);
const schoolLayer = L.layerGroup().addTo(map);
const nearestLayer = L.layerGroup().addTo(map);
const NEAREST_HINT = 'Click inside the Mangochi outline to find the nearest primary school.';
let districtBounds = null;

// ---- Colours (used by both the map and the legend, so they always match) ----
const SCHOOL_CLASSES = [
  { key: 'inside', color: '#b91c1c', label: 'Inside a flood area' },
  { key: 'within 500 m', color: '#d97706', label: 'Within 500 m of a flood area' },
  { key: 'within 1 km', color: '#eab308', label: 'Within 1 km of a flood area' },
  { key: 'over 1 km', color: '#2563eb', label: 'Over 1 km from a flood area' }
];

const COVERAGE_CLASSES = [
  { min: 30, color: '#0b6e69', label: '30% or more' },
  { min: 20, color: '#2f9e97', label: '20 to 30%' },
  { min: 10, color: '#7cc7c1', label: '10 to 20%' },
  { min: 0.1, color: '#c5e6e3', label: 'Under 10%' },
  { min: 0, color: '#f1f5f9', label: '0% (none within 3 km)' }
];

function schoolColor(flag) {
  const match = SCHOOL_CLASSES.find(c => c.key === flag);
  return match ? match.color : '#6b7280'; // grey = no flood distance calculated
}

function coverageColor(pct) {
  const match = COVERAGE_CLASSES.find(c => pct >= c.min);
  return match ? match.color : '#f1f5f9';
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
}

function formatDistance(metres) {
  return metres >= 1000 ? `${(metres / 1000).toFixed(1)} km` : `${Math.round(metres)} m`;
}

function swatch(color, round) {
  return `<span style="display:inline-block;width:14px;height:${round ? 14 : 10}px;` +
    `background:${color};border-radius:${round ? '50%' : '2px'};border:1px solid #64748b;` +
    `margin-right:8px;vertical-align:middle"></span>`;
}

function buildLegend() {
  const items = [
    ...SCHOOL_CLASSES.map(c => swatch(c.color, true) + escapeHtml(c.label)),
    swatch('#6b7280', true) + 'No flood distance (not a primary school)',
    swatch('rgba(239,68,68,.35)', false) + 'Modelled river flood area',
    '<div style="margin-top:8px"><strong>Share of area within 3 km of a primary school</strong></div>',
    ...COVERAGE_CLASSES.map(c => swatch(c.color, false) + escapeHtml(c.label)),
    '<small>Blank = no administrative area data</small>'
  ];
  document.getElementById('legend-items').innerHTML = items.map(html => `<div>${html}</div>`).join('');
}

// ---- Data layers ----
async function loadSchools(query = '') {
  const url = query ? `${API_BASE}/api/search?q=${encodeURIComponent(query)}` : `${API_BASE}/api/schools`;
  const schools = await fetch(url).then(response => response.json());
  schoolLayer.clearLayers();

  schools.forEach(school => {
    const marker = L.circleMarker([school.latitude, school.longitude], {
      radius: 8,
      color: '#ffffff',
      weight: 2,
      fillColor: schoolColor(school.exposure_flag),
      fillOpacity: 1,
      bubblingMouseEvents: false  // clicking a school should not also start a "nearest school" search
    });

    marker.on('click', () => showDetail(school));
    marker.bindTooltip(`${escapeHtml(school.school_name)} (${escapeHtml(school.exposure_flag || 'no flood data')})`);
    schoolLayer.addLayer(marker);
  });

  if (schools.length === 1) {
    map.setView([schools[0].latitude, schools[0].longitude], 12);
  }
}

async function loadFloodZones() {
  const geojson = await fetch(API_BASE + '/api/flood-zones').then(response => response.json());
  floodLayer.clearLayers();
  L.geoJSON(geojson, {
    style: { color:'#b91c1c', weight:1.5, fillColor:'#ef4444', fillOpacity:.3 },
    interactive: false
  }).addTo(floodLayer);
}

async function loadDistrict() {
  const geojson = await fetch(API_BASE + '/api/district').then(response => response.json());
  if (!geojson.features || !geojson.features.length) return;
  districtLayer.clearLayers();

  const outline = L.geoJSON(geojson, {
    style: { color:'#0f3a3d', weight:2.5, fill:false },
    interactive: false
  }).addTo(districtLayer);

  // Dim everything outside the district: a big rectangle with the district cut out of it
  const world = [[-85, -179], [-85, 179], [85, 179], [85, -179]];
  const holes = [];
  geojson.features.forEach(feature => {
    const polygons = feature.geometry.type === 'Polygon'
      ? [feature.geometry.coordinates]
      : feature.geometry.coordinates;
    polygons.forEach(polygon => holes.push(polygon[0].map(([lng, lat]) => [lat, lng])));
  });
  L.polygon([world, ...holes], {
    pane: 'mask', stroke: false, fillColor: '#0f172a', fillOpacity: 0.35, interactive: false
  }).addTo(districtLayer);

  const bounds = outline.getBounds();
  districtBounds = bounds;
  map.fitBounds(bounds);
  map.setMaxBounds(bounds.pad(0.3));
  map.setMinZoom(map.getBoundsZoom(bounds.pad(0.3)));  // stops zooming out to the whole region
}

async function loadCoverage() {
  const geojson = await fetch(API_BASE + '/api/coverage').then(response => response.json());
  coverageLayer.clearLayers();
  L.geoJSON(geojson, {
    pane: 'coverage',
    style: feature => ({
      color: '#64748b', weight: 1, dashArray: '3',
      fillColor: coverageColor(feature.properties.pct_area_within_3km), fillOpacity: 0.6
    }),
    interactive: false  // no hover text; clicks pass through to the "nearest school" search
  }).addTo(coverageLayer);
}

async function loadSummary() {
  const analysis = await fetch(API_BASE + '/api/analysis').then(response => response.json());
  const total = analysis.counts.reduce((sum, row) => sum + row.count, 0);
  document.getElementById('summary').innerHTML =
    analysis.counts.map(row =>
      `<div class="summary-row"><span>${swatch(schoolColor(row.exposure_flag), true)}${escapeHtml(row.exposure_flag)}</span><strong>${row.count}</strong></div>`
    ).join('') +
    `<p style="margin-top:8px"><small>${total} primary schools. ${escapeHtml(analysis.rule)}</small></p>`;

}

// ---- Click the map to find the nearest primary school ----
map.on('click', async event => {
  const { lat, lng } = event.latlng;
  const result = document.getElementById('route-result');
  nearestLayer.clearLayers();
  result.textContent = 'Searching...';

  try {
    const response = await fetch(`${API_BASE}/api/nearest?lat=${lat}&lon=${lng}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || `Request failed (${response.status})`);

    L.circleMarker([lat, lng], {
      radius: 6, color: '#ffffff', weight: 2, fillColor: '#0f172a', fillOpacity: 1, interactive: false
    }).addTo(nearestLayer);
    L.polyline([[lat, lng], [data.latitude, data.longitude]], {
      color: '#0f172a', weight: 3, dashArray: '6 6', interactive: false
    }).addTo(nearestLayer);
    result.innerHTML = `<strong>${escapeHtml(data.school)}</strong><br>${formatDistance(data.distance_km * 1000)} in a straight line from the point you clicked.`;
  } catch (error) {
    result.textContent = error.message;
  }
});

// ---- Clear: search box, nearest-school line and result, school details, and the view ----
function clearAll() {
  document.getElementById('search').value = '';
  nearestLayer.clearLayers();
  document.getElementById('route-result').textContent = NEAREST_HINT;
  document.getElementById('school-detail').classList.add('hidden');
  map.closePopup();
  loadSchools();
  if (districtBounds) map.fitBounds(districtBounds);
}

function showDetail(school) {
  const detail = document.getElementById('school-detail');
  const distance = school.distance_m == null ? 'Not calculated' : formatDistance(school.distance_m);
  detail.innerHTML = `
    <h3>${escapeHtml(school.school_name)}</h3>
    <p><strong>Level:</strong> ${escapeHtml(school.school_type)}</p>
    <p><strong>Area:</strong> ${escapeHtml(school.locality || 'Not in a mapped area')}</p>
    <p><strong>Flood class:</strong> ${escapeHtml(school.exposure_flag || 'Not calculated')}</p>
    <p><strong>Distance to nearest flood area:</strong> ${distance}</p>
    <p><small>${escapeHtml(school.description)}</small></p>`;
  detail.classList.remove('hidden');
}

// ---- Controls ----
document.getElementById('clear-button').addEventListener('click', clearAll);
document.getElementById('search-button').addEventListener('click', () => {
  loadSchools(document.getElementById('search').value.trim());
});
document.getElementById('search').addEventListener('keydown', event => {
  if (event.key === 'Enter') loadSchools(event.currentTarget.value.trim());
});
function bindToggle(id, layer) {
  document.getElementById(id).addEventListener('change', event => {
    event.target.checked ? map.addLayer(layer) : map.removeLayer(layer);
  });
}
bindToggle('schools-toggle', schoolLayer);
bindToggle('flood-toggle', floodLayer);
bindToggle('coverage-toggle', coverageLayer);

buildLegend();
loadSchools();
loadDistrict();
loadCoverage();
loadFloodZones();
loadSummary();