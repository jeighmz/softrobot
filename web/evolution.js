import { setupCourse, describe } from './course.js';

const $ = id => document.getElementById(id);
const amount = (n, noun) => n + ' ' + noun + (n === 1 ? '' : 's');


export async function startEvolution(play, message) {
  let run, demo, selected, job, walker, example, seed;
  let task = {mode:'distance'};
  const score = value => value.toFixed(2) + (task.mode === 'distance' ? ' m' : ' / 100');
  const courses = setupCourse(goal => {
    task = goal;
    if (!run) {
      const useWalker = $('source').value === 'walker' || task.mode !== 'distance';
      demo = seed || (useWalker ? {body: walker, name: 'Course demo'} :
        {body: example, name: 'Example walker'});
      show(demo);
    }
  });
  const champions = (experiment = run) => Object.values(experiment?.archive || {}).sort((a,b) =>
    b.fitness - a.fitness || (a.completion ?? Infinity) - (b.completion ?? Infinity));
  function previewSeed(experiment) {
    return {body: champions(experiment)[0].body, name: 'Champion · ' + experiment.id.slice(0, 6)};
  }
  function show(entry) {
    selected = entry;
    const blocks = [];
    function visit(block) {
      blocks.push(block);
      block.children.forEach(visit);
    }
    visit(entry.body);
    $('designName').textContent = entry === demo ? 'Preview · ' + entry.name :
      `Generation ${entry.generation} · ${score(entry.fitness)}`;
    const powered = blocks.filter(b => b.motor).length;
    $('designSpec').textContent = `${blocks.length} blocks · ${amount(powered, 'powered hinge')}`;
    $('dimensions').replaceChildren();
    blocks.forEach((block, i) => {
      const row = $('dimensions').insertRow();
      row.insertCell().textContent = i === 0 ? 'Core' : i + ' · ' + (block.motor ? 'Hinge' : 'Fixed');
      row.insertCell().textContent = block.size.map(d => +(d * 100).toFixed(1)).join(' × ');
    });
    message('');
    play(entry.body, task);
    list();
  }

  function list() {
    const archive = $('collection').value === 'archive';
    const entries = run ? (archive ? champions() : run.history.map(item => item.winner).reverse()) : [demo];
    const rows = entries.map(entry => {
      const button = document.createElement('button');
      const text = document.createElement('span');
      const rating = document.createElement('b');
      text.textContent = entry === demo ? entry.name : archive ?
        `${entry.blocks} blocks · ${amount(entry.branches, 'fork')}` : `Generation ${entry.generation}`;
      rating.textContent = entry === demo ? 'Replay' : score(entry.fitness);
      button.append(text, rating);
      button.setAttribute('aria-pressed', entry.generation === selected?.generation && entry.fitness === selected?.fitness);
      button.onclick = () => show(entry);
      return button;
    });
    $('designs').replaceChildren(...rows);
    $('summary').textContent = run ?
      `${champions().length} categories · ${amount(run.history.length, 'generation')}. Select a design to replay it.` :
      'Start evolution to discover new designs.';
  }

  function tab(explore) {
    $('lab').hidden = explore;
    $('library').hidden = !explore;
    $('evolution').setAttribute('aria-pressed', !explore);
    $('explorer').setAttribute('aria-pressed', explore);
    document.querySelector('aside').scrollTop = 0;
    if (explore) list();
  }
  $('explorer').onclick = $('browse').onclick = () => tab(true);
  $('evolution').onclick = () => tab(false);
  $('collection').onchange = list;
  $('champion').onclick = () => {
    $('collection').value = 'archive';
    tab(true);
    show(champions()[0]);
    $('designs').scrollTop = 0;
  };

  function refresh() {
    $('fork').hidden = !run;
    $('newGoal').hidden = !!run;
    $('pace').disabled = !!run || $('speedField').hidden;
    $('goalDescription').hidden = !run;
    $('goalDescription').textContent = describe(task);
    $('population').disabled = !!run;
    $('population').value = run?.population || 40;
    $('parentsField').hidden = !run;
    $('start').querySelector('span').textContent = run ? 'Resume evolution' : 'Start evolution';
    $('history').hidden = $('bestEver').hidden = !run;
    if (!run) return;
    const rows = run.history;
    const best = champions()[0].fitness;
    const last = rows.at(-1);
    $('generationLabel').textContent = `Generation ${rows.length}`;
    $('champion').textContent = `Replay champion · ${score(best)}`;
    $('best').textContent = score(last.winner.fitness);
    $('mean').textContent = score(last.average);
    $('record').textContent = score(best);
    $('browse').textContent = `Explore ${champions().length} categories →`;
    for (const [id, value] of [['bestLine', row => row.winner.fitness], ['meanLine', row => row.average]]) {
      const path = rows.map((row, i) =>
        `${260 * i / Math.max(rows.length - 1, 1)},${58 - 52 * value(row) / Math.max(.001, best)}`);
      $(id).setAttribute('d', 'M' + path.join(' ') + (rows.length === 1 ? ' h260' : ''));
    }
  }

  async function load(id, fork = null) {
    $('start').disabled = $('runs').disabled = true;
    try {
      const response = await fetch('/library' + (id === undefined ? '' : '?id=' + encodeURIComponent(id)));
      if (!response.ok) throw new Error('Checkpoint unavailable');
      const data = await response.json();
      example = data.example;
      walker = data.walker;
      seed = null;
      $('source').replaceChildren(new Option('Random bodies', ''), new Option('Course demo', 'walker'));
      run = data.run;
      $('runs').replaceChildren(new Option('New experiment', ''));
      for (const value of data.ids) {
        $('runs').add(new Option('Run ' + value.slice(0, 6), value));
        $('source').add(new Option('Champion · ' + value.slice(0, 6), value));
      }
      $('runs').value = run?.id || '';
      if (run) {
        task = run.goal;
        show(champions()[0]);
      } else {
        if (fork) {
          seed = previewSeed(fork);
          $('source').value = fork.id;
          courses.copy(fork.goal);
        }
        courses.update();
      }
      refresh();
    } catch {
      message('Could not load the experiment. Choose a different run or start fresh.');
      if (!example && id !== '') {
        await load('');
        message('Latest checkpoint unavailable. Choose a different run or start fresh.');
        return;
      }
      if (!example) throw new Error('Library unavailable');
      $('runs').value = run?.id || '';
    } finally {
      $('start').disabled = $('runs').disabled = false;
    }
  }
  $('runs').onchange = () => load($('runs').value);
  $('fork').onclick = () => load('', run);
  $('source').onchange = async () => {
    const id = $('source').value;
    seed = null;
    if (!id || id === 'walker') return courses.update();
    $('start').disabled = $('runs').disabled = $('source').disabled = true;
    try {
      const response = await fetch('/library?id=' + encodeURIComponent(id));
      if (!response.ok) throw new Error('Checkpoint unavailable');
      seed = previewSeed((await response.json()).run);
      courses.update();
    } catch {
      $('source').value = '';
      courses.update();
      message('Could not load the champion. Switched to random bodies.');
    } finally {
      $('start').disabled = $('runs').disabled = $('source').disabled = false;
    }
  };
  function stop() {
    job?.close();
    job = null;
    $('working').hidden = true;
    $('search').hidden = false;
    refresh();
  }
  $('stop').onclick = () => {
    stop();
    message('Training cancelled. Completed generations are saved.');
  };
  $('search').onsubmit = event => {
    event.preventDefault();
    if (job || $('start').disabled) return;
    message('');
    const config = {id: run?.id, goal: run?.goal || courses.goal(),
                    source: run ? undefined : $('source').value, generations: $('count').valueAsNumber,
                    population: $('population').valueAsNumber,
                    strategy: run ? $('strategy').value : $('source').value ? 'best' : 'archive'};
    const ws = new WebSocket(`ws://${location.host}/evolve`);
    job = ws;
    $('search').hidden = true;
    $('working').hidden = false;
    $('batch').textContent = 'Evaluating robots…';
    $('batchProgress').max = config.generations * config.population;
    $('batchProgress').value = 0;
    ws.onopen = () => ws.send(JSON.stringify(config));
    ws.onmessage = e => {
      if (ws !== job) return;
      const data = JSON.parse(e.data);
      if (data.error) {
        stop();
        message(data.error);
      } else if (data.summary) {
        if (!run) {
          task = data.goal;
          run = {id: data.id, goal: task, history: [], population: config.population};
          $('runs').add(new Option('Run ' + data.id.slice(0, 6), data.id));
          $('runs').value = data.id;
        }
        run.history.push(data.summary);
        run.archive = data.archive;
        refresh();
        if (!$('lab').hidden) show(data.complete ? champions()[0] : data.summary.winner);
        else list();
        if (data.complete) stop();
      } else {
        $('batch').textContent = `Generation ${data.index + 1} of ${config.generations} · ${data.done}/${data.population} robots`;
        $('batchProgress').value = data.index * config.population + data.done;
      }
    };
    ws.onclose = () => {
      if (ws === job) {
        stop();
        message('Training interrupted. Reload to recover saved generations.');
      }
    };
  };
  await load();
}
