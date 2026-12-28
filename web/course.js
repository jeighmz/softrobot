const $ = id => document.getElementById(id);
const presets = {
  Straight: [[0, 2], [0, 4]],
  'L-turn': [[0, 2], [2, 2]],
  Zigzag: [[0, 2], [2, 2], [2, 4], [4, 4]],
  Square: [[0, 2], [2, 2], [2, 0], [0, 0]],
};
const key = 'softrobot.courses.v1';
const origin = [0, 0];
const distance = ([x,y], [a,b]) => Math.hypot(x-a, y-b);
const edges = points => points.map((p,i) => distance(p, points[i-1] || origin));
const modes = {distance:'Distance', navigation:'Navigation', speed:'Constant speed', combined:'Navigation + speed'};

function lengthLabel(points, speed) {
  const length = edges(points).reduce((a,b) => a+b, 0);
  return length.toFixed(2) + ' m' + (speed ? ' · ' + (length / speed).toFixed(1) + ' s at target speed' : '');
}

export function describe(goal) {
  const parts = [modes[goal.mode]];
  if (goal.speed) parts.push(goal.speed + ' m/s');
  if (goal.points) parts.push(lengthLabel(goal.points, goal.speed));
  return parts.join(' · ');
}

export function setupCourse(preview) {
  const course = $('course'), map = $('map'), editor = $('editor');
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(key)) || {}; } catch { /* local storage unavailable */ }
  const courses = new Map([...Object.entries(presets), ...Object.entries(saved)]);
  function options(name) {
    course.replaceChildren(...Array.from(courses.keys(), n => new Option(n, n)));
    course.value = name;
  }
  options('L-turn');
  function goal() {
    const mode = $('objective').value;
    const result = {mode};
    if (['navigation','combined'].includes(mode)) result.points = courses.get(course.value);
    if (['speed','combined'].includes(mode)) result.speed = $('pace').valueAsNumber;
    return result;
  }
  function update() {
    const task = goal();
    $('speedField').hidden = $('pace').disabled = !('speed' in task);
    $('courseField').hidden = !task.points;
    if (!$('pace').checkValidity()) return;
    $('courseLength').textContent = task.points ? lengthLabel(task.points, task.speed) : '';
    preview(task);
  }
  for (const id of ['objective','pace','course']) $(id).onchange = update;

  let draft, extent, moving, start;
  const xy = p => [p[0]*extent,-p[1]*extent];
  function draw() {
    const [sx,sy] = xy(origin);
    const vertices = [origin,...draft].map(p => xy(p).join(',')).join(' ');
    map.innerHTML = `<defs><pattern id="grid" patternUnits="userSpaceOnUse" width="${extent}" height="${extent}">
        <path d="M0 ${extent} V0 H${extent}" stroke="#b9cbe4" stroke-width="1.5" fill="none"/></pattern></defs>
      <rect x="-240" y="-240" width="480" height="480" fill="url(#grid)"/>
      <path d="M-240 0H240 M0 -240V240" stroke="#96aacc"/>
      <polyline points="${vertices}" fill="none" stroke="#326af6" stroke-dasharray="5 4" stroke-width="2"/>
      <circle cx="${sx}" cy="${sy}" r="6" fill="#139461"/><text x="14" y="21">Start</text>
      ${draft.map((p,i) => `<g data-index="${i}" transform="translate(${xy(p)})"><circle r="13" fill="#255fe9"/>
        <text text-anchor="middle" dy="4" fill="white">${i+1}</text></g>`).join('')}`;
    $('length').textContent = lengthLabel(draft, goal().speed);
    $('courseError').textContent = !draft.length ? 'Add at least one waypoint.' :
      edges(draft).some(v => v < .5) ? 'Keep consecutive points at least 0.5 m apart, including the start.' : '';
    $('saveCourse').disabled = $('use').disabled = !!$('courseError').textContent;
  }
  function redraw() {
    draw();
    $('points').replaceChildren(...draft.map(([x,y], i) => {
      const row = document.createElement('div');
      row.textContent = `${i+1}.  (${x}, ${y})`;
      for (const [icon,action,delta] of [['↑','Earlier',-1],['↓','Later',1],['×','Delete',0]]) {
        const button = document.createElement('button');
        button.textContent = icon;
        button.setAttribute('aria-label', action + ' waypoint ' + (i+1));
        button.disabled = !draft[i+delta];
        button.onclick = () => {
          if (delta) [draft[i],draft[i+delta]] = [draft[i+delta],draft[i]];
          else draft.splice(i,1);
          redraw();
        };
        row.append(button);
      }
      return row;
    }));
  }
  function coords(e) {
    const {x,y} = new DOMPoint(e.clientX,e.clientY).matrixTransform(map.getScreenCTM().inverse());
    return [x,-y].map(v => Math.round(10 * Math.max(-50,Math.min(50,v / extent))) / 10);
  }
  map.onpointerdown = e => {
    if (!e.isPrimary || e.button !== 0) return;
    e.preventDefault();
    const hit = e.target.closest('[data-index]');
    if (!hit && draft.length >= 32) return;
    moving = hit ? Number(hit.dataset.index) : draft.length;
    start = [e.clientX, e.clientY];
    map.setPointerCapture(e.pointerId);
    if (!hit) {
      draft.push(coords(e));
      draw();
    }
  };
  function move(e) {
    if (!e.isPrimary || moving === undefined) return;
    if (start && distance(start, [e.clientX, e.clientY]) < 2) return;
    start = null;
    draft[moving] = coords(e);
    draw();
  }
  map.onpointermove = move;
  function finishMove(e) {
    if (!e.isPrimary || moving === undefined) return;
    if (e.type === 'pointerup') move(e);
    moving = undefined;
    redraw();
  }
  map.onpointerup = map.onpointercancel = map.onlostpointercapture = finishMove;
  $('farther').onclick = () => { extent = Math.max(4, extent / 1.4); redraw(); };
  $('closer').onclick = () => { extent = Math.min(110, extent * 1.4); redraw(); };
  $('clearCourse').onclick = () => { draft = []; redraw(); };
  $('editCourse').onclick = () => {
    draft = courses.get(course.value).map(p => [...p]);
    extent = 210 / Math.max(5,...draft.flat().map(Math.abs));
    $('courseName').value = Object.hasOwn(saved,course.value) ? course.value : '';
    redraw();
    editor.showModal();
  };
  $('discard').onclick = () => editor.close();
  function apply(save) {
    const name = save ? $('courseName').value.trim() : 'Custom';
    if (!name || (save && (Object.hasOwn(presets,name) || name === 'Custom'))) {
      $('courseError').textContent = 'Choose a name distinct from the built-in courses.';
      return;
    }
    if (save) {
      saved = {...saved, [name]:draft};
      try { localStorage.setItem(key, JSON.stringify(saved)); }
      catch { $('courseError').textContent = 'Storage unavailable. Use once to continue.'; return; }
    }
    courses.set(name,draft);
    options(name);
    editor.close();
    update();
  }
  $('use').onclick = () => apply(false);
  $('saveCourse').onclick = () => apply(true);
  return {update, goal, copy(task) {
    $('objective').value = task.mode;
    $('pace').value = task.speed || .3;
    if (task.points) {
      courses.set('Custom',task.points);
      options('Custom');
    }
  }};
}
