import { startEvolution } from './evolution.js';
import { initialize, pose, buildBody, drawCourse, markWaypoints } from './scene.js';

const $ = id => document.getElementById(id);
const morphology = location.pathname !== '/r2d2';
let body, goal;
if (!morphology) {
  document.title = 'Softrobot · R2D2 Simulator';
  document.querySelector('.subtitle').textContent = 'R2D2 Simulator';
  $('switch').textContent = 'Evolution ↗';
  $('switch').href = '/';
  for (const id of ['lab', 'tabs', 'caption']) $(id).hidden = true;
  for (const id of ['remaining', 'score', 'modes', 'controls']) $(id).hidden = false;
} else {
  document.body.classList.add('morphology');
}
const paths = {
  pause: 'M8 5v14 M16 5v14', play: 'M6 4l13 8-13 8Z',
  reset: 'M3 4v6h6 M3 10a9 9 0 1 1 2 8',
  pad: 'M8 6h8q4 0 5 5l1 6q0 5-5 1l-2-2H9l-2 2q-5 4-5-1l1-6q1-5 5-5Z M6 11h4 M8 9v4 M15 12h.2 M18 10h.2',
  replay: 'M3 4v6h6 M3 10a9 9 0 1 1 2 8 M11 9l4 3-4 3Z',
  chart: 'M3 4v16h18 M7 14l4-5 4 3 6-7',
  expand: 'M3 9V3h6 M15 3h6v6 M21 15v6h-6 M9 21H3v-6',
  target: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M18 12a6 6 0 1 1-12 0 6 6 0 1 1 12 0 M13 12a1 1 0 1 1-2 0 1 1 0 1 1 2 0',
  camera: 'M3 7h4l2-3h6l2 3h4v13H3Z M16 13a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  top: 'M12 3 2 8l10 5 10-5Z M2 12l10 5 10-5 M2 16l10 5 10-5',
  minus: 'M5 12h14', plus: 'M5 12h14 M12 5v14',
  focus: 'M3 8V3h5 M16 3h5v5 M21 16v5h-5 M8 21H3v-5 M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0',
  pulse: 'M2 12h5l4-10 4 20 3-10h4',
  route: 'M7 6a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0 M7 6h11a3 3 0 0 1 0 6H6a3 3 0 0 0 0 6h11 M22 18a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0',
  move: 'M4 20 20 4 M12 4h8v8 M4 12v8h8',
  arrow: 'M12 20V4 M5 11l7-7 7 7',
};
function icon(name) {
  return `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor"
    stroke-width="${name === 'pause' ? 3.5 : 1.9}" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`;
}
document.querySelectorAll('[data-icon]').forEach(el => el.innerHTML = icon(el.dataset.icon));

const keys = new Map([...document.querySelectorAll('[data-key]')].map(b => [b.dataset.key, b]));
const held = key => keys.get(key).classList.contains('held');
function release() {
  keys.forEach(b => b.classList.remove('held'));
}
function press(key, down) {
  if (mode === 'manual' && !paused) keys.get(key).classList.toggle('held', down);
}
for (const [key, button] of keys) {
  button.onpointerdown = e => {
    e.preventDefault();
    button.setPointerCapture(e.pointerId);
    press(key, true);
  };
  button.onlostpointercapture = () => press(key, false);
  button.oncontextmenu = e => e.preventDefault();
}
window.onkeydown = window.onkeyup = e => {
  if (!keys.has(e.code) || e.target.tagName === 'INPUT' || mode !== 'manual') return;
  e.preventDefault();
  press(e.code, e.type === 'keydown');
};
window.onblur = release;

let hz, duration, wheels, experiment;
let mode = morphology ? 'body' : 'manual', paused = false, finished = false, ready = false;
let pendingReset = false, sentReset = false, busy = false, lastTime = 0;
let socket, setup, retry, watchdog, animation;
let retryDelay = 500;
const offline = 'Simulation disconnected. Retrying automatically…';
let idle = false;
const samples = new Array(101).fill(0);
let sampledAt = -1;

function graph(time, speed) {
  if (time - sampledAt < .099) return;
  sampledAt = time;
  samples.shift();
  samples.push(speed);
  const target = goal?.speed;
  const scale = 48 / Math.max(.4, target || 0, ...samples);
  $('speedTarget').setAttribute('d', target ? 'M0 ' + (55 - target * scale) + ' H280' : '');
  const path = samples.map((v, i) => `${i * 2.76},${55 - v * scale}`).join(' ');
  $('area').setAttribute('d', 'M0 55 L' + path + ' V55 Z');
  $('line').setAttribute('d', 'M' + path);
  $('tip').setAttribute('cy', 55 - speed * scale);
}

function updateStatus() {
  const stopped = paused || finished;
  $('status').textContent = !ready ? (setup ? 'Reconnecting' : 'Connecting') :
    finished ? 'Finished' : paused ? 'Paused' : 'Running';
  $('status').className = !ready ? '' : stopped ? 'paused' : 'live';
  $('pause').querySelector('i').innerHTML = icon(stopped ? 'play' : 'pause');
  const action = finished ? 'Restart' : paused ? 'Resume' : 'Pause';
  $('pause').querySelector('span').textContent = action;
  $('pause').setAttribute('aria-label', action);
  $('pause').disabled = $('reset').disabled = !ready || mode === 'train' || !!experiment;
  lastTime = performance.now();
  release();
}
function reset() {
  idle = false;
  pendingReset = true;
  finished = paused = false;
  if (morphology) {
    $('time').textContent = '00:00.0';
    $('liveGoal').hidden = true;
    if (!socket) connect();
  }
  updateStatus();
}
$('pause').onclick = () => {
  if (finished) return reset();
  paused = !paused;
  updateStatus();
};
$('reset').onclick = reset;

function message(text) {
  if (!text && !socket) text = offline;
  $('message').hidden = !text;
  $('message').textContent = text;
}

function changeMode(next) {
  experiment?.close();
  experiment = null;
  mode = next;
  wheels = null;
  for (const name of ['manual', 'replay', 'train']) {
    $(name).setAttribute('aria-pressed', name === mode);
  }
  message('');
  $('run').hidden = mode === 'manual';
  $('controls').hidden = !$('run').hidden;
  $('settings').hidden = mode !== 'train';
  $('details').hidden = !$('settings').hidden;
  $('runTitle').textContent = mode === 'train' ? 'Evolutionary training' : 'Replay';
  if (mode === 'manual') return reset();
  finished = false;
  paused = true;
  updateStatus();
}

function displayStats(values) {
  $('stats').replaceChildren();
  for (const [name, value] of Object.entries(values)) {
    const row = document.createElement('div');
    row.append(document.createElement('dt'), document.createElement('dd'));
    row.firstChild.textContent = name;
    row.lastChild.textContent = value;
    $('stats').append(row);
  }
}

function run(generations) {
  const job = new WebSocket(`ws://${location.host}/experiment/${generations}`);
  experiment = job;
  $('details').hidden = false;
  $('settings').hidden = true;
  $('cancel').hidden = !generations;
  $('progress').removeAttribute('value');
  $('info').textContent = generations ? 'Evaluating first generation…' : 'Evaluating saved population…';
  displayStats({});
  updateStatus();
  job.onmessage = e => {
    if (job !== experiment) return;
    const data = JSON.parse(e.data);
    if (data.error) {
      changeMode('manual');
      message(data.error);
    } else if (data.wheels) {
      changeMode('replay');
      wheels = data.wheels;
      $('progress').max = duration;
      $('progress').value = 0;
      $('info').textContent = data.demo ? 'Straight drive demo · Train to save a population.' : 'Best of latest population';
      displayStats({'Left wheels': wheels[0].toFixed(3) + ' rad/s', 'Right wheels': wheels[1].toFixed(3) + ' rad/s'});
      reset();
    } else {
      $('cancel').hidden = false;
      $('progress').max = generations;
      $('progress').value = data.generation;
      $('info').textContent = `Generation ${data.generation} of ${generations}`;
      displayStats({'Best fitness': data.best.toFixed(3), 'Mean fitness': data.avg.toFixed(3), 'Worst fitness': data.worst.toFixed(3)});
    }
  };
  job.onclose = () => {
    if (job === experiment) {
      changeMode('manual');
      message('Could not evaluate the population. Check the server log.');
    }
  };
}
$('manual').onclick = $('cancel').onclick = () => changeMode('manual');
$('train').onclick = () => { if (mode !== 'train') changeMode('train'); };
$('settings').onsubmit = e => {
  e.preventDefault();
  run($('generations').valueAsNumber);
};
$('replay').onclick = () => {
  if (mode === 'replay' && wheels) return reset();
  changeMode('replay');
  run(0);
};

async function setupViewer(data) {
  await initialize(data);
  if (morphology) {
    await startEvolution((selected, task) => {
      goal = task;
      body = selected;
      reset();
    }, message);
  }
}

function disconnect(ws) {
  if (ws !== socket) return;
  socket = null;
  clearTimeout(watchdog);
  cancelAnimationFrame(animation);
  ws.close();
  busy = false;
  ready = false;
  // A new physics connection has no episode. Keep the selected body and
  // goal, including any selection made while the server is unavailable.
  pendingReset = true;
  updateStatus();
  message(offline);
  retry = setTimeout(connect, retryDelay);
  retryDelay = Math.min(5000, retryDelay * 2);
}

function connect() {
  if (socket) return;
  clearTimeout(retry);
  const ws = socket = new WebSocket(`ws://${location.host}/${morphology ? 'body' : 'simulation'}`);
  ws.onclose = () => disconnect(ws);
  ws.onmessage = receive;
  watchdog = setTimeout(() => disconnect(ws), 10000);
}

async function receive(e) {
  const ws = e.target;
  if (ws !== socket) return;
  clearTimeout(watchdog);
  const data = JSON.parse(e.data);
  if (data.hz) {
    hz = data.hz;
    duration = data.duration;
    try {
      // Reuse the scene and experiment UI, including unsaved selections.
      setup ??= setupViewer(data);
      await setup;
    } catch (error) {
      console.error(error);
      message('Could not load the 3D view. Check WebGL 2 support and reload.');
      return;
    }
    if (ws !== socket) return;
    retryDelay = 500;
    if ($('message').textContent === offline) message('');
    ready = true;
    updateStatus();
    animation = requestAnimationFrame(frame);
    return;
  }
  busy = false;
  if (pendingReset) return;
  if (data.error) {
    paused = true;
    updateStatus();
    message(data.error);
    return;
  }
  if (sentReset) {
    if (morphology) {
      buildBody(data.shapes);
      drawCourse(goal.points, data.origin);
      $('liveGoal').hidden = goal.mode === 'distance';
      $('score').hidden = goal.mode === 'distance';
    }
    samples.fill(0);
    sampledAt = -1;
  }
  if (goal && goal.mode !== 'distance') {
    const m = data.metrics;
    markWaypoints(m.reached);
    $('liveScore').textContent = 'Score ' + m.fitness.toFixed(1) + ' / 100';
    $('routeStatus').textContent = goal.points ?
      `${m.reached}/${goal.points.length} reached · ${Math.floor(m.progress)}% · ${m.remaining.toFixed(2)} m left` : '';
    const degrees = x => Math.round((90 - x + 360) % 360) % 360 + '°';
    $('direction').textContent = goal.points ?
      `Navigation ${m.navigation.toFixed(1)} · Heading ${degrees(m.heading)}` +
      (m.desired === null ? ' · Finished' : ' → ' + degrees(m.desired)) : '';
    $('paceStatus').textContent = goal.speed ?
      `Pace ${data.time <= 1 ? 'warming up' : m.pace.toFixed(1)} · Target ${goal.speed} m/s` : '';
  }
  pose(data.poses, sentReset, data.center);
  idle = mode === 'manual' && data.metrics.speed < .0001 &&
    ![...keys.keys()].some(held);
  for (const name of ['path_distance', 'displacement', 'speed', 'distance_to_target', 'fitness']) {
    if (name in data.metrics) $(name).textContent = data.metrics[name].toFixed(2);
  }
  $('peak').textContent = data.peak.toFixed(2);
  const tenths = Math.floor(data.time * 10);
  $('time').textContent = String(Math.floor(tenths/600)).padStart(2, '0') + ':' +
    String(Math.floor(tenths/10)%60).padStart(2, '0') + '.' + tenths%10;
  graph(data.time, data.metrics.speed);
  if (morphology && data.finished) {
    finished = true;
    updateStatus();
  }
  if (mode === 'replay' && wheels) {
    $('progress').value = data.time;
    if (data.finished) {
      finished = true;
      updateStatus();
    }
  }
}

// Keep at most one frame in flight and carry fractional physics ticks forward.
function frame(now) {
  if (!ready) return;
  animation = requestAnimationFrame(frame);
  if (busy || paused || finished || document.hidden) return;
  if (socket.readyState !== WebSocket.OPEN) return disconnect(socket);
  const elapsed = Math.min(250, now - lastTime);
  const steps = Math.floor(elapsed * hz / 1000);
  if (!pendingReset && steps < 4) return;
  if (idle && !pendingReset && steps < 24 && ![...keys.keys()].some(held)) return;
  lastTime = pendingReset ? now : now - (elapsed - steps * 1000 / hz);
  busy = true;
  sentReset = pendingReset;
  pendingReset = false;
  const ws = socket;
  watchdog = setTimeout(() => disconnect(ws), 10000);
  socket.send(JSON.stringify({
    goal: sentReset ? goal : undefined, steps: sentReset ? 0 : steps, reset: sentReset, wheels, body: sentReset ? body : undefined,
    drive: held('ArrowUp') - held('ArrowDown'),
    turn: held('ArrowLeft') - held('ArrowRight'), grip: held('Space')
  }));
}
document.onvisibilitychange = () => {
  release();
  lastTime = performance.now();
  if (!document.hidden && !socket) connect();
};
connect();
