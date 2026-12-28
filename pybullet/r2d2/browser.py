"""Loopback browser interface for the PyBullet simulator."""
import argparse
import asyncio
import math
import multiprocessing
import os
import signal
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pybullet as p
import pybullet_data
from aiohttp import web
from pybullet_utils.bullet_client import BulletClient

from morphology import api
from r2d2.analysis.telemetry import locomotion_metrics
from r2d2.evolutionary_algorithm import training
from r2d2.evolutionary_algorithm.objective import (
    EPISODE_STEPS, GENOME_SIZE, START_POSITION, TARGET_POSITION,
    apply_wheel_velocities, objective_function, setup_arena,
)

WEB = Path(__file__).resolve().parents[2] / "web"
MODELS = Path(__file__).parent / "evolutionary_algorithm" / "trained_models"
THREE = WEB / "node_modules" / "three"
DATA = Path(pybullet_data.getDataPath())
HZ = 240


class Simulation:
    """One independent DIRECT connection per open simulator tab."""

    def __init__(self):
        self.client = BulletClient(connection_mode=p.DIRECT)
        self.reset()

    def reset(self, wheels=None):
        self.robot = setup_arena(self.client)
        self.replay = wheels is not None
        self.steps = 0
        self.path = self.peak = 0.0
        self.previous = START_POSITION[:2]
        self.controls = None
        if self.replay:
            apply_wheel_velocities(self.robot, wheels, client=self.client)
        else:
            # Start manual control with the wheels already on the ground.
            for _ in range(HZ):
                self.client.stepSimulation()
            self.previous = self.client.getBasePositionAndOrientation(self.robot)[0][:2]

    def shapes(self):
        """URDF visuals in link-local coordinates, sent once at connection."""
        kinds = {p.GEOM_BOX: "box", p.GEOM_SPHERE: "sphere",
                 p.GEOM_CYLINDER: "cylinder", p.GEOM_MESH: "mesh"}
        return [
            dict(link=link, kind=kinds[kind], size=size, file=Path(file.decode()).name,
                 position=position, rotation=rotation, color=color)
            for _, link, kind, size, file, position, rotation, color, *_
            in self.client.getVisualShapeData(self.robot)
        ]

    def advance(self, steps, drive=0, turn=0, grip=False):
        if self.replay:
            steps = min(steps, EPISODE_STEPS - self.steps)
        elif self.controls != (drive, turn, grip):
            self.controls = (drive, turn, grip)
            wheels = [10 * (turn - drive), 10 * (-turn - drive)]
            apply_wheel_velocities(self.robot, wheels, force=10, client=self.client)
            for joint in (9, 11):
                self.client.setJointMotorControl2(
                    self.robot, joint, p.POSITION_CONTROL,
                    targetPosition=0.5 if grip else 0, force=10)
        step = self.client.stepSimulation
        for _ in range(steps):
            step()
        self.steps += steps

        position, rotation = self.client.getBasePositionAndOrientation(self.robot)
        velocity = self.client.getBaseVelocity(self.robot)[0]
        self.path += math.dist(self.previous, position[:2])
        self.previous = position[:2]
        metrics = locomotion_metrics(position, velocity, START_POSITION, TARGET_POSITION, self.path)
        self.peak = max(self.peak, metrics["speed"])
        links = self.client.getLinkStates(self.robot, range(self.client.getNumJoints(self.robot)))
        poses = [(position, rotation)] + [(link[4], link[5]) for link in links]
        return dict(poses=poses, metrics=metrics, peak=self.peak, time=self.steps / HZ,
                    finished=self.replay and self.steps == EPISODE_STEPS)


async def socket(request, limit=1024):
    if (request.url.host not in {"127.0.0.1", "localhost"}
            or request.headers.get("Origin") != f"http://{request.host}"):
        raise web.HTTPForbidden()
    ws = web.WebSocketResponse(max_msg_size=limit)
    await ws.prepare(request)
    return ws


async def simulate(request):
    ws = await socket(request)
    sim = Simulation()
    try:
        await ws.send_json(dict(shapes=sim.shapes(), target=TARGET_POSITION, hz=HZ,
                                duration=EPISODE_STEPS / HZ))
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                break
            data = msg.json()
            if data.get("reset"):
                wheels = data.get("wheels")
                if wheels is not None and (
                    not isinstance(wheels, list) or len(wheels) != GENOME_SIZE
                    or not all(isinstance(v, (int, float)) and -100 <= v <= 100 for v in wheels)
                ):
                    raise ValueError
                sim.reset(wheels)
            steps = data["steps"]
            drive, turn = data.get("drive", 0), data.get("turn", 0)
            if (type(steps) is not int or not 0 <= steps <= HZ // 4
                    or drive not in (-1, 0, 1) or turn not in (-1, 0, 1)):
                raise ValueError
            await ws.send_json(sim.advance(steps, drive, turn, bool(data.get("grip"))))
    except (AttributeError, KeyError, TypeError, ValueError):
        await ws.close(code=1008, message=b"Invalid controls")
    finally:
        sim.client.disconnect()
    return ws


async def experiment(request):
    """Score the latest population, optionally evolving it first."""
    generations = int(request.match_info["generations"])
    if generations > 100:
        raise web.HTTPBadRequest()
    ws = await socket(request)
    lock = request.app[TRAINING]
    if lock.locked():
        await ws.send_json({"error": "Training is already running in another tab."})
        return ws

    async with lock:
        # A WebSocket close frame must be read to notice a cancelled run.
        disconnected = asyncio.create_task(ws.receive())
        try:
            await evaluate(request.app[POOL], generations, ws, disconnected)
        finally:
            disconnected.cancel()
    return ws


async def evaluate(pool, generations, ws, disconnected):
    population = training.load_latest_population(MODELS, GENOME_SIZE) if MODELS.exists() else None
    if population is None:
        if not generations:
            await ws.send_json({"wheels": [-10, -10], "demo": True})
            return
        population = training.initialize_population(20, GENOME_SIZE)

    history, best, avg, worst = [], [], [], []
    loop = asyncio.get_running_loop()
    for index in range(generations + 1):
        # Each worker owns its own world. Never reset the live simulator
        # while evaluating candidates. Avoid duplicate work for clones.
        candidates, lookup = np.unique(population, axis=0, return_inverse=True)
        scores = await asyncio.gather(*[
            loop.run_in_executor(pool, objective_function, row)
            for row in candidates
        ])
        if disconnected.done():
            return
        fitness = np.array(scores)[lookup.reshape(-1)]
        if index == generations:
            break
        generation, population = training.next_generation(population, fitness)
        history.append(generation)
        best.append(float(max(fitness)))
        avg.append(float(np.mean(fitness)))
        worst.append(float(min(fitness)))
        await ws.send_json(dict(generation=index + 1, best=best[-1], avg=avg[-1],
                                worst=worst[-1]))

    if generations:
        training.save_run(population, history, best, avg, worst, MODELS)
    await ws.send_json(dict(wheels=population[np.argmax(fitness)].tolist()))


POOL = web.AppKey("pool", ProcessPoolExecutor)
TRAINING = web.AppKey("training", asyncio.Lock)


def create_app(pool):
    app = web.Application()
    app[POOL] = pool
    app[TRAINING] = asyncio.Lock()
    api.register(app, socket, pool, app[TRAINING])
    app.router.add_get("/simulation", simulate)
    app.router.add_get(r"/experiment/{generations:\d{1,3}}", experiment)

    # Serve only the viewer and the meshes referenced by the URDF.
    assets = {"/": WEB / "index.html", "/r2d2": WEB / "index.html"}
    for root, names in (
        (WEB, ["app.js", "scene.js", "style.css", "evolution.js", "course.js"]),
        (THREE / "build", ["three.module.min.js", "three.core.min.js"]),
        (THREE / "examples/jsm/loaders", ["STLLoader.js"]),
        (THREE / "examples/jsm/geometries", ["RoundedBoxGeometry.js"]),
        (DATA, ["l_finger.stl", "l_finger_tip.stl"]),
    ):
        for name in names:
            assets["/" + name] = root / name

    async def asset(request):
        return web.FileResponse(assets[request.path])

    for route in assets:
        app.router.add_get(route, asset)
    return app


def _init_worker():
    # Let the server handle Ctrl+C and shut down the workers cleanly.
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def worker_pool():
    return ProcessPoolExecutor(
        max_workers=min(4, os.cpu_count() or 1),
        mp_context=multiprocessing.get_context("spawn"),
        initializer=_init_worker,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    with worker_pool() as pool:
        web.run_app(create_app(pool), host="127.0.0.1", port=args.port,
                    handler_cancellation=True, shutdown_timeout=1)
