import * as T from 'three';
import { STLLoader } from './STLLoader.js';
import { RoundedBoxGeometry } from './RoundedBoxGeometry.js';

const canvas = document.querySelector('#view');
const scene = new T.Scene();
const camera = new T.PerspectiveCamera(38, 1, .025, 125);
camera.up.set(0, 0, 1);
const focus = new T.Vector3();
const center = new T.Vector3();
const sun = new T.DirectionalLight(0xfffbf4, 2.55);
const goal = new T.Vector3();
const links = [];
const points = [];
const trail = new T.Line(new T.BufferGeometry(), new T.LineBasicMaterial({color: 0x2465ff}));
const label = document.querySelector('#target');
let morphology, fit = 3, fitNext = false;
let usableHeight = 1;
let renderer, yaw, pitch, distance, top = false, automatic = true;

function floor() {
  const tile = document.createElement('canvas');
  tile.width = tile.height = 1024;
  const ctx = tile.getContext('2d');
  ctx.fillStyle = '#f3f6fb';
  ctx.fillRect(0, 0, 1024, 1024);
  for (let i = 0; i <= 4; i++) {
    ctx.fillStyle = i % 4 ? '#dce3ef' : '#bdcadd';
    const w = i % 4 ? 2 : 4;
    ctx.fillRect(i * 256 - w/2, 0, w, 1024);
    ctx.fillRect(0, i * 256 - w/2, 1024, w);
  }
  const texture = new T.CanvasTexture(tile);
  texture.colorSpace = T.SRGBColorSpace;
  texture.wrapS = texture.wrapT = T.RepeatWrapping;
  texture.repeat.set(200, 200);
  texture.anisotropy = 8;
  const ground = new T.Mesh(new T.PlaneGeometry(200, 200), new T.MeshBasicMaterial({map: texture}));
  const shadow = new T.Mesh(ground.geometry, new T.ShadowMaterial({opacity: .19}));
  shadow.position.z = .001;
  shadow.receiveShadow = true;
  scene.add(ground, shadow);
}

function destination(target) {
  goal.fromArray(target);
  const marker = new T.Mesh(new T.SphereGeometry(.25, 40, 24),
    new T.MeshStandardMaterial({color: 0xff6a17, roughness: .45}));
  marker.position.copy(goal);
  scene.add(marker);
  for (const [radius, width, opacity] of [[.73, .04, 1], [.69, .68, .12], [.47, .018, .8]]) {
    const ring = new T.Mesh(new T.RingGeometry(radius - width, radius, 80),
      new T.MeshBasicMaterial({color: 0xff7425, transparent: true, opacity}));
    ring.position.copy(goal);
    ring.position.z = opacity < .2 ? .003 : .004;
    scene.add(ring);
  }
  const guide = new T.Line(new T.BufferGeometry().setFromPoints([
    new T.Vector3(0, 0, .004), new T.Vector3(goal.x, goal.y - .75, .004)
  ]), new T.LineDashedMaterial({color: 0xf57524, dashSize: .15, gapSize: .1}));
  guide.computeLineDistances();
  scene.add(guide);
}

async function robot(shapes) {
  const loader = new STLLoader();
  const meshes = new Map();
  for (const shape of shapes) {
    const [length, radius] = shape.size;
    let geometry;
    switch (shape.kind) {
      case 'box': geometry = new RoundedBoxGeometry(...shape.size, 3, .008); break;
      case 'cylinder':
        geometry = new T.CylinderGeometry(radius, radius, length, 64);
        geometry.rotateX(Math.PI/2);
        break;
      case 'sphere': geometry = new T.SphereGeometry(length, 64, 32); break;
      case 'mesh':
        if (!meshes.has(shape.file)) meshes.set(shape.file, await loader.loadAsync(shape.file));
        geometry = meshes.get(shape.file);
        break;
    }
    const color = shape.color[2] > shape.color[0] ? 0x1550de :
      shape.color[0] < .6 ? 0x263041 : shape.kind === 'mesh' ? 0x576375 : 0xe3eaf5;
    const mesh = new T.Mesh(geometry, new T.MeshStandardMaterial({color, roughness: .36, metalness: .18}));
    mesh.castShadow = mesh.receiveShadow = true;
    mesh.position.fromArray(shape.position);
    mesh.quaternion.fromArray(shape.rotation);
    const group = new T.Group();
    group.add(mesh);
    links[shape.link + 1] = group;
    scene.add(group);
  }
}

// Morphology poses are centers of mass. Place each hinge back at its pivot
// in the child's local frame, with the axle along the physical rotation axis.
export function buildBody(shapes) {
  for (const group of links) {
    scene.remove(group);
    group.traverse(obj => {
      obj.geometry?.dispose();
      obj.material?.dispose();
    });
  }
  links.length = 0;
  shapes.forEach(({size, face, axis, gap}, i) => {
    const group = new T.Group();
    function solid(geometry, color) {
      const mesh = new T.Mesh(geometry, new T.MeshStandardMaterial({color, roughness: .38, metalness: .16}));
      mesh.castShadow = mesh.receiveShadow = true;
      group.add(mesh);
      return mesh;
    }
    solid(new RoundedBoxGeometry(...size, 3, .012), i === 0 ? 0x1648c6 : axis ? 0x3678fa : 0xc2cee2);
    if (axis) {
      const normal = Math.abs(face) - 1;
      const offset = -Math.sign(face) * (size[normal] + gap) / 2;
      const width = size[axis - 1] + .014;
      for (const [radius, length, color] of [[gap * .54, width, 0xff852d], [.016, width + .004, 0x27364f]]) {
        const barrel = solid(new T.CylinderGeometry(radius, radius, length, 24), color);
        barrel.position.setComponent(normal, offset);
        if (axis === 1) barrel.rotation.z = Math.PI / 2;
        if (axis === 3) barrel.rotation.x = Math.PI / 2;
      }
    }
    links.push(group);
    scene.add(group);
  });
  fitNext = true;
}

export function pose(poses, reset, com) {
  poses.forEach(([position, rotation], index) => {
    links[index].position.fromArray(position);
    links[index].quaternion.fromArray(rotation);
  });
  if (com) focus.fromArray(com);
  else focus.set(links[0].position.x, links[0].position.y, .65);
  const {x, y} = focus;
  if (fitNext) {
    const bounds = new T.Box3();
    links.forEach(group => bounds.expandByObject(group));
    fit = Math.max(.95, bounds.getSize(new T.Vector3()).length() * 2.05 / Math.min(camera.aspect, 1));
    distance = top && overview ? courseFit() : fit;
    fitNext = false;
  }
  sun.position.set(x - 3, y - 4, 6);
  sun.target.position.set(x, y, 0);
  const here = new T.Vector3(x, y, .006);
  if (reset) points.length = 0;
  if (!points.length || points.at(-1).distanceTo(here) > .04) {
    points.push(here);
    if (points.length > 1024) points.shift();
    trail.geometry.setDrawRange(0, points.length);
    trail.geometry.setFromPoints(points);
    trail.geometry.computeBoundingSphere();
  }
  render();
}

function axes() {
  const root = document.querySelector('#axes');
  const rotation = camera.quaternion.clone().invert();
  const coords = [new T.Vector3(1,0,0), new T.Vector3(0,1,0), new T.Vector3(0,0,1)];
  const lines = coords.map((v, i) => {
    v.applyQuaternion(rotation);
    const color = ['#e95260', '#15956b', '#3167ed'][i];
    return `<g transform="translate(40,40)" fill="${color}">
      <path d="M0 0L${v.x*25} ${-v.y*25}" stroke="${color}" stroke-width="2"/>
      <circle cx="${v.x*25}" cy="${-v.y*25}" r="3"/>
      <text x="${v.x*37}" y="${-v.y*37+4}" font-size="11" font-weight="600" text-anchor="middle">${'XYZ'[i]}</text>
    </g>`;
  });
  root.innerHTML = `<svg viewBox="0 0 80 80">${lines.join('')}<circle cx="40" cy="40" r="3" fill="#64758f"/></svg>`;
}

function render() {
  center.copy(focus);
  // Look down more steeply on approach so the robot doesn't obscure the goal.
  const separation = Math.hypot(goal.x - focus.x, goal.y - focus.y);
  const angle = !morphology && automatic && !top ? pitch + .85 * (1 - T.MathUtils.smoothstep(separation, 0, 5)) : pitch;
  if (top && overview) overview.getCenter(center);
  if (top && !morphology) center.lerp(goal, .5);
  const horiz = distance * Math.cos(angle);
  camera.position.set(horiz * Math.sin(yaw), -horiz * Math.cos(yaw), distance * Math.sin(angle)).add(center);
  camera.far = Math.max(125, distance * 2);
  camera.updateProjectionMatrix();
  camera.lookAt(center);
  // Keep the robot visible when zooming out to the full course.
  scene.fog.density = Math.min(.044, .18 / distance);
  renderer.render(scene, camera);
  if (morphology) return;
  const screen = goal.clone().setZ(.25).project(camera);
  const x = (screen.x + 1) * canvas.clientWidth / 2;
  const y = (1 - screen.y) * canvas.clientHeight / 2 - 15;
  label.hidden = separation < 1 || Math.abs(screen.z) > 1 || y < 100 ||
    y > canvas.clientHeight - 80 || x < 42 || x > canvas.clientWidth - 42;
  label.style.left = x + 'px';
  label.style.top = y + 'px';
}

function courseFit() {
  const size = overview.getSize(new T.Vector3());
  return Math.max(fit, 2.35 * Math.max((size.y + 1) / usableHeight, (size.x + 1) / camera.aspect));
}

function setView(overhead = false) {
  top = overhead;
  automatic = true;
  yaw = top ? 0 : morphology ? .68 : Math.min(.51, .295 * camera.aspect);
  pitch = top ? Math.PI/2 - .0001 : morphology ? .53 : .31;
  distance = morphology ? (top && overview ? courseFit() : fit) : top ? Math.max(9, 2.25 * Math.max(Math.abs(goal.y - focus.y) + 2,
    (Math.abs(goal.x - focus.x) + 2) / camera.aspect)) : 3.35;
  document.querySelector('#follow').setAttribute('aria-pressed', !top);
  document.querySelector('#overhead').setAttribute('aria-pressed', top);
  render();
  axes();
}

function zoom(amount) {
  distance = T.MathUtils.clamp(distance * amount, morphology ? .35 : 1.4, overview ? courseFit() * 2 : 40);
  render();
}

function controls() {
  let drag;
  canvas.onpointerdown = e => {
    canvas.setPointerCapture(e.pointerId);
    drag = e;
  };
  canvas.onlostpointercapture = () => drag = null;
  canvas.onpointermove = e => {
    if (!drag) return;
    automatic = false;
    yaw -= (e.clientX - drag.clientX) * .008;
    pitch = T.MathUtils.clamp(pitch + (e.clientY - drag.clientY) * .008, .06, Math.PI/2 - .0001);
    drag = e;
    render();
    axes();
  };
  canvas.onwheel = e => {
    e.preventDefault();
    zoom(Math.exp(T.MathUtils.clamp(e.deltaY, -150, 150) * .002));
  };
  document.querySelector('#in').onclick = () => zoom(.8);
  document.querySelector('#out').onclick = () => zoom(1.25);
  document.querySelector('#center').onclick = document.querySelector('#follow').onclick = () => setView();
  document.querySelector('#overhead').onclick = () => setView(true);
  const expand = document.querySelector('#expand');
  expand.hidden = !document.fullscreenEnabled;
  expand.onclick = () => document.fullscreenElement ? document.exitFullscreen() : document.documentElement.requestFullscreen();
}

export async function initialize({shapes, target}) {
  renderer = new T.WebGLRenderer({canvas, antialias: true});
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = T.PCFSoftShadowMap;
  scene.background = new T.Color(0xe3eaf5);
  scene.fog = new T.FogExp2(0xe3eaf5, .044);
  sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, {left: -1.5, right: 1.5, top: 1.5, bottom: -1.5, far: 12});
  sun.shadow.normalBias = .002;
  const sky = new T.HemisphereLight(0xffffff, 0xaabbd9, 1.8);
  sky.position.set(0, 0, 1);
  const rim = new T.DirectionalLight(0xc4d8ff, 2.2);
  rim.position.set(2, 3, 3);
  scene.add(sky, sun, sun.target, rim, trail);
  trail.geometry.setAttribute('position', new T.BufferAttribute(new Float32Array(1024 * 3), 3));
  floor();
  morphology = !target;
  if (!morphology) {
    destination(target);
    await robot(shapes);
  }
  focus.set(0, 0, .65);
  const caption = document.querySelector('#caption');
  let lastLayout;
  function resize() {
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (!w || !h) return;
    // Place the course between the live readout and camera controls.
    const inset = morphology && !document.querySelector('#liveGoal').hidden
      ? Math.min(h * .47, caption.offsetTop + caption.offsetHeight) : 0;
    const layout = [w,h,inset].join(',');
    if (layout === lastLayout) return;
    lastLayout = layout;
    const bottom = Math.min(h * .2, 78);
    usableHeight = inset ? (h - inset - bottom) / h : 1;
    camera.setViewOffset(w, h, 0, inset ? (bottom - inset) / 2 : 0, w, h);
    renderer.setSize(w, h, false);
    if (top && overview) distance = courseFit();
    if (!distance) setView();
    else render();
  }
  resize();
  const observer = new ResizeObserver(resize);
  observer.observe(canvas);
  if (morphology) observer.observe(caption);
  controls();
}

const route = new T.Group();
const markers = [];
let overview, current;

export function drawCourse(points, origin) {
  route.traverse(obj => {
    obj.geometry?.dispose();
    obj.material?.map?.dispose();
    obj.material?.dispose();
  });
  route.clear();
  markers.length = 0;
  current = overview = undefined;
  if (!points) return;
  scene.add(route);
  const positions = [[0,0], ...points].map(([x,y]) => new T.Vector3(x+origin[0], y+origin[1], .009));
  overview = new T.Box3().setFromPoints(positions);
  const line = new T.Line(new T.BufferGeometry().setFromPoints(positions),
    new T.LineDashedMaterial({color:0x485672, dashSize:.11, gapSize:.08}));
  line.computeLineDistances();
  route.add(line);
  positions.slice(1).forEach((position, i) => {
    const ring = new T.Mesh(new T.RingGeometry(.222,.25,48),new T.MeshBasicMaterial({side:T.DoubleSide}));
    ring.position.copy(position);
    const tile = document.createElement('canvas');
    tile.width = tile.height = 128;
    const texture = new T.CanvasTexture(tile);
    const pin = new T.Sprite(new T.SpriteMaterial({map:texture, depthTest:false}));
    pin.renderOrder = 3;
    pin.position.copy(position);
    pin.position.z = .23;
    pin.scale.setScalar(.23);
    markers.push({ring, pin, texture, tile});
    route.add(ring, pin);
  });
  markWaypoints(0);
}

export function markWaypoints(count) {
  if (current === count) return;
  current = count;
  markers.forEach(({ring, texture, tile}, i) => {
    const color = i < count ? '#108961' : i === count ? '#eb610c' : '#697789';
    ring.material.color.set(color);
    const ctx = tile.getContext('2d');
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(64,64,59,0,2*Math.PI);
    ctx.fill();
    ctx.lineWidth = 6;
    ctx.strokeStyle = '#fff';
    ctx.stroke();
    ctx.fillStyle = '#fff';
    ctx.font = 'bold 66px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(i+1,64,66);
    texture.needsUpdate = true;
  });
}
