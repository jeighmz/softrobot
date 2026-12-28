// Run with node --experimental-test-module-mocks --test tests/replay.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';

test('replay restores the latest selected champion after a dropped physics socket', async t => {
  let select;
  const initialize = t.mock.fn();
  const noop = () => {};
  t.mock.module('../web/scene.js', {exports: {
    initialize, pose: noop, buildBody: noop, drawCourse: noop, markWaypoints: noop
  }});
  t.mock.module('../web/evolution.js', {exports: {
    startEvolution(play) {
      select = play;
      play({name:'demo'}, {mode:'distance'});
    }
  }});
  const elements = new Map();
  function element(id) {
    if (!elements.has(id)) elements.set(id, {
      classList: {add:noop}, setAttribute:noop, querySelector:element
    });
    return elements.get(id);
  }
  const sockets = [];
  class Socket {
    static OPEN = 1;
    readyState = Socket.OPEN;
    sent = [];
    constructor() { sockets.push(this); }
    send(request) { this.sent.push(JSON.parse(request)); }
    close() { this.readyState = 3; }
    receive(data) { return this.onmessage({target:this, data:JSON.stringify(data)}); }
  }
  const frames = new Set();
  const keys = ['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Space'].map(key => ({
    dataset:{key}, classList:{contains:()=>false, remove:noop}
  }));
  Object.assign(globalThis, {
    WebSocket:Socket, location:{pathname:'/',host:'localhost'},
    window:{}, document:{body:element('body'),getElementById:element,
      querySelectorAll:selector=>selector === '[data-key]' ? keys : []},
    requestAnimationFrame(fn) { frames.add(fn); return fn; },
    cancelAnimationFrame(fn) { frames.delete(fn); }
  });
  function advance() {
    assert.equal(frames.size, 1);
    const [callback] = frames;
    frames.clear();
    callback(performance.now() + 50);
  }
  t.mock.timers.enable({apis:['setTimeout']});
  await import('../web/app.js');
  const hello = {hz:240, duration:27};
  await sockets[0].receive(hello);
  advance();
  assert.equal(sockets[0].sent[0].body.name, 'demo');
  // Disconnect with a frame outstanding, then change designs while offline.
  sockets[0].onclose();
  assert.equal(frames.size, 0);
  select({name:'first'}, {mode:'distance'});
  const goal = {mode:'navigation',points:[[0,2],[2,2]]};
  select({name:'champion'}, goal);
  assert.equal(element('status').textContent, 'Reconnecting');
  await sockets[1].receive(hello);
  advance();
  const request = sockets[1].sent[0];
  assert.equal(request.body.name, 'champion');
  assert.deepEqual(request.goal, goal);
  assert.equal(request.steps, 0);
  assert.equal(request.reset, true);
  assert.equal(element('status').textContent, 'Running');
  assert.equal(element('pause').disabled, false);
  assert.equal(element('message').hidden, true);
  // A stale response must not release the new connection's in-flight frame.
  await sockets[0].receive({error:'stale'});
  advance();
  assert.equal(sockets[1].sent.length, 1);
  // Also recover if the server stops replying without sending a close event.
  t.mock.timers.tick(10000);
  t.mock.timers.tick(500);
  await sockets[2].receive(hello);
  advance();
  assert.deepEqual(sockets[2].sent[0], request);
  assert.equal(initialize.mock.callCount(), 1);
});
