const API_BASE = window.API_BASE || 'http://127.0.0.1:5000';

const map = L.map('map').setView([-14.4100, 35.2200], 9);

L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
  attribution: '&copy; OpenStreetMap contributors'
}).addTo(map);

const schoolLayer = L.layerGroup().addTo(map);
const floodLayer = L.layerGroup().addTo(map);
const routeLayer = L.layerGroup().addTo(map);
let villageRecords = [];

function schoolColor(flag) {
  if (flag === 'inside mapped zone') return '#b91c1c';
  if (flag === 'within selected distance') return '#d97706';
  return '#2563eb';
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>'"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[c]));
}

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
      fillOpacity: 1
    });

    marker.on('click', () => showDetail(school));
    marker.bindTooltip(escapeHtml(school.school_name));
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
    style: { color:'#b91c1c', weight:2, fillColor:'#ef4444', fillOpacity:.22 },
    onEachFeature(feature, layer) {
      const p = feature.properties;
      layer.bindPopup(`<strong>${escapeHtml(p.zone_name)}</strong><br>${escapeHtml(p.risk_class)}<br><small>${escapeHtml(p.source)}</small>`);
    }
  }).addTo(floodLayer);
}

async function loadSummary() {
  const analysis = await fetch(API_BASE + '/api/analysis').then(response => response.json());
  const container = document.getElementById('summary');
  if (analysis.near_distance_m != null) {
    document.getElementById('near-distance').textContent = `${analysis.near_distance_m / 1000} km`;
  }
  container.innerHTML = analysis.counts.map(row =>
    `<div class="summary-row"><span>${escapeHtml(row.exposure_flag)}</span><strong>${row.count}</strong></div>`
  ).join('') + `<p style="margin-top:8px"><small>${escapeHtml(analysis.rule)}</small></p>`;
}

async function loadVillageOptions() {
  const result = document.getElementById('route-result');
  try {
    const response = await fetch(API_BASE + '/api/villages');
    if (!response.ok) throw new Error(`Village data request failed (${response.status})`);
    const data = await response.json();
    villageRecords = data.villages;
    document.getElementById('village-options').innerHTML = villageRecords
      .map(village => `<option value="${escapeHtml(village.village_name)}"></option>`)
      .join('');
    result.textContent = data.available
      ? `${villageRecords.length} villages available. Select or type a village name.`
      : 'Village routes are not prepared. Run the data preparation command in the README.';
  } catch (error) {
    result.textContent = error.message;
  }
}

async function findVillageRoute() {
  const input = document.getElementById('village-search');
  const result = document.getElementById('route-result');
  const query = input.value.trim().toLocaleLowerCase();
  const village = villageRecords.find(
    record => record.village_name.toLocaleLowerCase() === query
  );
  routeLayer.clearLayers();

  if (!village) {
    result.textContent = 'Choose a village from the suggestions.';
    return;
  }

  try {
    const response = await fetch(`${API_BASE}/api/villages/${village.village_id}/route`);
    const route = await response.json();
    if (!response.ok) throw new Error(route.error || `Route request failed (${response.status})`);
    if (!route.route) {
      const distance = route.distance_m >= 1000
        ? `${(route.distance_m / 1000).toFixed(1)} km`
        : `${Math.round(route.distance_m)} m`;
      result.innerHTML = `<strong>${escapeHtml(route.nearest_school_name)}</strong><br>${distance} straight-line distance from ${escapeHtml(route.village_name)}.<br>No connected mapped-road route was found.`;
      return;
    }

    const line = L.geoJSON(route.route, {
      style: { color:'#087f76', weight:5, opacity:.9 }
    }).addTo(routeLayer);
    const coordinates = route.route.coordinates;
    L.circleMarker([coordinates[0][1], coordinates[0][0]], {
      radius:7, color:'#ffffff', weight:2, fillColor:'#d97706', fillOpacity:1
    }).bindPopup(`Village: ${escapeHtml(route.village_name)}`).addTo(routeLayer);
    L.circleMarker([coordinates[coordinates.length - 1][1], coordinates[coordinates.length - 1][0]], {
      radius:8, color:'#ffffff', weight:2, fillColor:'#087f76', fillOpacity:1
    }).bindPopup(`Nearest mapped school: ${escapeHtml(route.nearest_school_name)}`).addTo(routeLayer);
    map.fitBounds(line.getBounds(), { padding:[30,30] });

    const distance = route.distance_m >= 1000
      ? `${(route.distance_m / 1000).toFixed(1)} km`
      : `${Math.round(route.distance_m)} m`;
    result.innerHTML = `<strong>${escapeHtml(route.nearest_school_name)}</strong><br>${distance} by mapped-road distance from ${escapeHtml(route.village_name)}.`;
  } catch (error) {
    result.textContent = error.message;
  }
}

function showDetail(school) {
  const detail = document.getElementById('school-detail');
  const distance = school.distance_m == null ? 'Not calculated' : `${Math.round(school.distance_m).toLocaleString()} m`;
  detail.innerHTML = `
    <h3>${escapeHtml(school.school_name)}</h3>
    <p><strong>Type:</strong> ${escapeHtml(school.school_type)}</p>
    <p><strong>Locality:</strong> ${escapeHtml(school.locality)}</p>
    <p><strong>Exposure:</strong> ${escapeHtml(school.exposure_flag)}</p>
    <p><strong>Nearest-zone distance:</strong> ${distance}</p>
    <p><small>${escapeHtml(school.description)}</small></p>`;
  detail.classList.remove('hidden');
}

async function refresh() {
  await fetch(API_BASE + '/api/refresh-analysis', { method:'POST' });
  await Promise.all([loadSchools(), loadFloodZones(), loadSummary()]);
}

document.getElementById('search-button').addEventListener('click', () => {
  loadSchools(document.getElementById('search').value.trim());
});
document.getElementById('search').addEventListener('keydown', event => {
  if (event.key === 'Enter') loadSchools(event.currentTarget.value.trim());
});
document.getElementById('route-button').addEventListener('click', findVillageRoute);
document.getElementById('village-search').addEventListener('keydown', event => {
  if (event.key === 'Enter') findVillageRoute();
});
document.getElementById('schools-toggle').addEventListener('change', event => {
  event.target.checked ? map.addLayer(schoolLayer) : map.removeLayer(schoolLayer);
});
document.getElementById('flood-toggle').addEventListener('change', event => {
  event.target.checked ? map.addLayer(floodLayer) : map.removeLayer(floodLayer);
});
document.getElementById('refresh-button').addEventListener('click', refresh);

loadSchools();
loadFloodZones();
loadSummary();
loadVillageOptions();
