const el = id => document.getElementById(id);
const map = L.map('map', {preferCanvas: true}).setView([0, 0], 2);
const route = L.layerGroup().addTo(map);
const streets = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
  maxZoom: 19, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
});
const labels = {
  engine_rpm: 'Engine speed', vehicle_speed: 'OBD speed', coolant_temperature: 'Coolant',
  engine_oil_temperature: 'Oil temperature', fuel_level: 'Fuel level',
  control_module_voltage: 'Module voltage', engine_fuel_rate: 'Fuel rate', odometer: 'Odometer',
  engine_runtime: 'Engine runtime', ambient_temperature: 'Outside temperature',
  engine_fuel_rate_mass: 'Fuel rate (mass)'
};
const clock = seconds => new Date(Math.round(seconds) * 1000).toISOString().slice(11, 19);
const time = row => new Date(row.received_at).toLocaleTimeString();
const number = value => value.toLocaleString(undefined, {maximumFractionDigits: 2});
let records = [], points = [], series = {}, filtered = [], page = 0, marker, duration, selected;
const pageSize = 50;

function coordinate(value, direction) {
  const degrees = Math.floor(Number(value) / 100);
  return (degrees + (Number(value) - 100 * degrees) / 60) * ('SW'.includes(direction) ? -1 : 1);
}

function point(row) {
  if (!row.fix_valid || row.sentence_type !== 'RMC') return;
  const fields = row.nmea.split(',');
  if (!fields[3] || !fields[5] || !fields[7]) return;
  const lat = coordinate(fields[3], fields[4]);
  const lon = coordinate(fields[5], fields[6]);
  const value = Number(fields[7]) * 1.15078;
  if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180 && Number.isFinite(value)) {
    return {latlng: [lat, lon], value, elapsed_s: row.elapsed_s, row};
  }
}

function options(id, pairs) {
  el(id).replaceChildren(...pairs.map(([value, label]) => new Option(label, value)));
}

function line(parent, title, value) {
  const row = document.createElement('div');
  row.className = 'row';
  const label = document.createElement('span');
  const reading = document.createElement('b');
  label.textContent = title;
  reading.textContent = value;
  row.append(label, reading);
  el(parent).append(row);
}

function summary(bad) {
  const last = records.at(-1);
  duration = last.elapsed_s;
  let distance = 0, moving = 0, peak = 0;
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1], b = points[i], dt = b.elapsed_s - a.elapsed_s;
    peak = Math.max(peak, a.value, b.value);
    if (dt > 0 && dt <= 4) {
      distance += dt * (a.value + b.value) / 7200;
      if (a.value > 1 / 1.609344) moving += dt;
    }
  }
  el('time').textContent = new Date(records[0].received_at).toLocaleString() + ' – ' + time(last);
  el('stats').replaceChildren();
  for (const [title, value] of [
    ['Duration', clock(duration)], ['GPS distance', points.length > 1 ? distance.toFixed(2) + ' mi' : '—'],
    ['Moving time', points.length > 1 ? clock(moving) : '—'], ['Top GPS speed', points.length ? peak.toFixed(1) + ' mph' : '—']
  ]) {
    const card = document.createElement('div');
    card.className = 'stat';
    const reading = document.createElement('strong');
    reading.textContent = value;
    card.append(title, reading);
    el('stats').append(card);
  }
  const complete = last.event === 'capture_stopped' && ['requested', 'parked'].includes(last.reason);
  el('badge').textContent = complete ? 'Saved' : 'Interrupted';
  el('badge').className = complete ? '' : 'warn';
  el('health').replaceChildren();
  el('sensors').replaceChildren();
  const rmc = records.filter(r => r.sentence_type === 'RMC');
  line('health', 'GPS fixes', number(points.length) + ' / ' + number(rmc.length));
  const obd = records.filter(r => r.type === 'obd');
  const valid = obd.filter(r => r.value != null);
  line('health', 'OBD readings', number(valid.length) + ' / ' + number(obd.length));
  if (valid.length) line('health', 'Last valid OBD', clock(valid.at(-1).elapsed_s));
  const notes = [];
  if (bad) notes.push(bad + ' unreadable lines skipped.');
  if (valid.length && duration - valid.at(-1).elapsed_s > 20) {
    notes.push('GPS continued for ' + clock(duration - valid.at(-1).elapsed_s) + ' after the last OBD reading.');
  }
  if (notes.length) {
    const note = document.createElement('div');
    note.id = 'note';
    note.textContent = notes.join(' ');
    el('health').append(note);
  }
  for (const [key, rows] of Object.entries(series)) {
    if (key === 'gps') continue;
    const readings = rows.filter(r => r.value != null);
    const unit = rows[0].unit === 'C' ? '°C' : rows[0].unit;
    const value = readings.length ? number(readings.at(-1).value) + ' ' + unit : 'No data';
    line('sensors', labels[key] || key, value);
  }
  el('pointCount').textContent = number(points.length) + ' points';
}

function nearest(rows, seconds) {
  let low = 0, high = rows.length - 1;
  while (low < high) {
    const mid = Math.floor((low + high) / 2);
    if (rows[mid].elapsed_s < seconds) low = mid + 1;
    else high = mid;
  }
  const before = rows[low - 1];
  return before && seconds - before.elapsed_s < rows[low].elapsed_s - seconds ? before : rows[low];
}

function select(seconds) {
  selected = seconds;
  const fix = nearest(points, seconds);
  if (fix && Math.abs(fix.elapsed_s - seconds) <= 4) {
    marker.setLatLng(fix.latlng).setStyle({opacity: 1, fillOpacity: 1});
  } else if (marker) marker.setStyle({opacity: 0, fillOpacity: 0});
  const reading = nearest(series[el('metric').value], seconds);
  const value = reading && reading.value != null && Math.abs(reading.elapsed_s - seconds) <= 8
    ? number(reading.value) + ' ' + (reading.unit || 'mph') : 'No reading';
  el('cursor').textContent = clock(seconds) + '  ·  ' + value;
  draw();
}

function plotRoute() {
  route.clearLayers();
  marker = null;
  if (!points.length) return;
  const segments = [[]];
  for (const [i, fix] of points.entries()) {
    if (i && fix.elapsed_s - points[i - 1].elapsed_s > 4) segments.push([]);
    segments.at(-1).push(fix.latlng);
    L.circleMarker(fix.latlng, {radius: 2, stroke: false, fillColor: '#006f68', fillOpacity: .7, interactive: false}).addTo(route);
  }
  L.polyline(segments, {color: '#007e77', weight: 3, opacity: .85}).addTo(route);
  for (const [fix, color] of [[points[0], '#008578'], [points.at(-1), '#db643f']]) {
    L.circleMarker(fix.latlng, {radius: 7, color: 'white', weight: 2, fillColor: color, fillOpacity: 1}).addTo(route);
  }
  marker = L.circleMarker(points[0].latlng, {radius: 8, color: 'white', fillColor: '#2447a4', opacity: 0, fillOpacity: 0}).addTo(route);
  fit();
}

function fit() {
  if (points.length) map.fitBounds(points.map(p => p.latlng), {padding: [30, 30], maxZoom: 17});
}

function draw() {
  const canvas = el('chart'), width = canvas.clientWidth, height = canvas.clientHeight;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext('2d');
  ctx.scale(ratio, ratio);
  const rows = series[el('metric').value] || [];
  const maximum = rows.reduce((max, r) => Math.max(max, r.value || 0), 1);
  const x = t => 52 + t / Math.max(1, duration) * (width - 72);
  ctx.font = '12px system-ui';
  ctx.fillStyle = '#536b76';
  for (let i = 0; i <= 3; i++) {
    const y = 12 + i * (height - 38) / 3;
    ctx.fillText(number(maximum * (1 - i / 3)), 10, y + 4);
    ctx.fillRect(52, y, width - 72, 0.4);
  }
  ctx.fillText('00:00', 52, height - 6);
  ctx.textAlign = 'right';
  ctx.fillText(clock(duration || 0), width - 20, height - 6);
  ctx.beginPath();
  ctx.strokeStyle = '#007e77';
  ctx.lineWidth = 1.8;
  let previous;
  for (const r of rows) {
    if (r.value == null) { previous = undefined; continue; }
    const y = 12 + (1 - r.value / maximum) * (height - 38);
    if (previous == null || r.elapsed_s - previous > 20) ctx.moveTo(x(r.elapsed_s), y);
    else ctx.lineTo(x(r.elapsed_s), y);
    previous = r.elapsed_s;
  }
  ctx.stroke();
  if (selected != null) {
    ctx.fillStyle = '#2447a4';
    ctx.fillRect(x(selected), 8, 2, height - 30);
  }
}

function table() {
  const offset = page * pageSize;
  el('rows').replaceChildren();
  for (const row of filtered.slice(offset, offset + pageSize)) {
    const tr = document.createElement('tr');
    const value = row.nmea || (row.type === 'obd' ? (row.value ?? 'null') + ' ' + row.unit : JSON.stringify(row));
    for (const field of [row.elapsed_s.toFixed(3), time(row), row.type.toUpperCase(), row.metric || row.sentence_type || row.event, value]) {
      tr.insertCell().textContent = field;
    }
    tr.dataset.point = row.elapsed_s;
    tr.onclick = () => {
      el('rows').querySelector('.selected')?.classList.remove('selected');
      tr.classList.add('selected');
      select(row.elapsed_s);
    };
    el('rows').append(tr);
  }
  el('count').textContent = number(filtered.length);
  el('range').textContent = filtered.length ? (offset + 1) + '–' + Math.min(offset + pageSize, filtered.length) : 'No matches';
  el('prev').disabled = !page;
  el('next').disabled = offset + pageSize >= filtered.length;
}

function applyFilter() {
  const filter = el('filter').value, search = el('search').value.toLowerCase();
  filtered = records.filter(row => (!filter || row.type === filter || row.metric === filter)
    && (!search || JSON.stringify(row).toLowerCase().includes(search)));
  page = 0;
  table();
}

async function load() {
  const index = el('rides').value;
  const response = await fetch('/rides/' + index);
  if (!response.ok) throw new Error('Unable to read the ride file.');
  const data = await response.text();
  if (index !== el('rides').value) return;
  records = [];
  let bad = 0;
  for (const line of data.split('\n')) {
    if (!line.trim()) continue;
    try {
      const row = JSON.parse(line);
      if (!Number.isFinite(row.elapsed_s) || !row.type) throw new Error('Invalid row');
      records.push(row);
    } catch { bad++; }
  }
  if (!records.length) throw new Error('No readable records in this file.');
  points = records.map(point).filter(Boolean);
  series = {gps: points};
  for (const row of records) {
    if (row.type === 'obd') (series[row.metric] ??= []).push(row);
  }
  const metrics = Object.keys(series).slice(1).map(key => [key, labels[key] || key]);
  options('metric', [['gps', 'GPS speed (mph)'], ...metrics]);
  options('filter', [['', 'All records'], ['gps', 'GPS'], ['obd', 'OBD'], ['event', 'Events'], ...metrics]);
  el('search').value = '';
  selected = null;
  el('cursor').textContent = 'Select a point on the timeline or a table row to locate it on the route.';
  summary(bad);
  plotRoute();
  draw();
  applyFilter();
  el('error').hidden = true;
}

function fail(error) {
  el('error').hidden = false;
  el('error').textContent = error.message;
}

el('rides').onchange = () => load().catch(fail);
el('fit').onclick = fit;
el('streets').onclick = () => {
  if (map.hasLayer(streets)) {
    map.removeLayer(streets);
    el('streets').textContent = 'Show streets';
  } else if (confirm('Street tiles from OpenStreetMap reveal the approximate area you are viewing. Load them?')) {
    streets.addTo(map);
    el('streets').textContent = 'Hide streets';
  }
};
el('metric').onchange = () => selected == null ? draw() : select(selected);
el('chart').onclick = event => select(Math.max(0, Math.min(1, (event.offsetX - 52) / (el('chart').clientWidth - 72))) * duration);
el('filter').onchange = applyFilter;
el('search').oninput = applyFilter;
el('prev').onclick = () => { page--; table(); };
el('next').onclick = () => { page++; table(); };
window.addEventListener('resize', draw);
fetch('/rides').then(response => response.json()).then(result => {
  const files = Array.isArray(result) ? result : result.rides;
  if (Array.isArray(result)) document.querySelector('header a[href="/list"]').hidden = true;
  if (!files.length) {
    el('time').textContent = 'Waiting for the first uploaded ride.';
    el('rides').disabled = true;
    return;
  }
  options('rides', files.map((file, i) => [Array.isArray(result) ? i : file, 'Ride ' + (i + 1)]));
  const requested = new URLSearchParams(location.search).get('ride');
  el('rides').selectedIndex = files.includes(requested) ? files.indexOf(requested) : files.length - 1;
  return load();
}).catch(fail);
