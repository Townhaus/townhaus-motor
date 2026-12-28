const el = id => document.getElementById(id);
let rides = [];
let trash = false;

function fail(error) {
  el('error').hidden = false;
  el('error').textContent = error.message;
}

async function move(ride, button, date) {
  const action = ride.deleted ? 'restore' : 'delete';
  if (!ride.deleted && !confirm('Move the ride from ' + date + ' to Trash?')) return;
  button.disabled = true;
  try {
    const response = await fetch('/' + action + '/' + ride.name, {
      method: 'POST', headers: {'X-Ride-Action': '1'}
    });
    if (!response.ok) throw new Error('Unable to update this ride. Refresh and try again.');
    ride.deleted = !ride.deleted;
    render();
  } catch (error) {
    button.disabled = false;
    fail(error);
  }
}

function render() {
  el('error').hidden = true;
  el('trash').textContent = trash ? 'All rides' : 'Trash';
  document.querySelector('h1').textContent = trash ? 'Trash' : 'Rides';
  const visible = rides.filter(ride => ride.deleted === trash);
  el('empty').hidden = visible.length > 0;
  el('rows').replaceChildren();
  for (const ride of visible) {
    const row = el('rows').insertRow();
    const date = ride.start ? new Date(ride.start).toLocaleString() : ride.name;
    const link = document.createElement('a');
    link.href = '/?ride=' + encodeURIComponent(ride.name);
    link.textContent = date;
    row.insertCell().append(trash ? date : link);
    const duration = new Date(Math.round(ride.duration) * 1000).toISOString().slice(11, 19);
    const distance = ride.fixes > 1 ? ride.miles.toFixed(2) + ' mi' : '—';
    for (const value of [duration, distance, ride.fixes, ride.obd]) {
      row.insertCell().textContent = value;
    }
    const button = document.createElement('button');
    button.textContent = trash ? 'Restore' : 'Delete';
    button.dataset.action = button.textContent.toLowerCase();
    button.onclick = () => move(ride, button, date);
    row.insertCell().append(button);
  }
}

el('trash').onclick = () => {
  trash = !trash;
  render();
};

fetch('/library').then(response => {
  if (!response.ok) throw new Error('Unable to load rides.');
  return response.json();
}).then(data => {
  rides = data.rides;
  render();
}).catch(fail);
