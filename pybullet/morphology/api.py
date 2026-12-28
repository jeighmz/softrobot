"""Local browser endpoints for evolution, browsing and replay."""
import asyncio

from aiohttp import web
import pybullet as p
from pybullet_utils.bullet_client import BulletClient

from . import search
from .genome import Block, course_example, example, GAP
from .goals import objective
from .physics import Episode, HZ, STEPS, evaluate


def register(app, socket, pool, lock):
    async def library(request):
        ids = search.available()
        selected = request.query.get("id", ids[0] if ids else None)
        try:
            run = search.load(selected) if selected else None
        except (KeyError, OSError, ValueError, TypeError):
            raise web.HTTPConflict(text="Unable to load this checkpoint.")
        return web.json_response(dict(ids=ids, run=run, example=example().encode(),
                                      walker=course_example().encode()))

    async def evolve(request):
        ws = await socket(request, limit=8192)
        try:
            config = await ws.receive_json(timeout=10)
            count = config["generations"]
            size = config["population"]
            strategy = config.get("strategy", "archive")
            if type(count) is not int or not 1 <= count <= 100 or type(size) is not int or not 2 <= size <= 128:
                raise ValueError
            if strategy not in ("archive", "best"):
                raise ValueError
            if lock.locked():
                await ws.send_json(dict(error="Another training run is active."))
                return ws
            async with lock:
                if config.get("id"):
                    run = search.load(config["id"])
                    if config.get("source") or objective(config.get("goal", run["goal"])) != run["goal"]:
                        raise ValueError("Start a new experiment to change goals")
                else:
                    run = search.new_run(size, goal=config.get("goal"))
                    source = config.get("source")
                    if source:
                        body = (course_example().encode() if source == "walker" else
                                search.champion(search.load(source))["body"])
                        run["source"] = dict(id=source, body=body)
                closed = asyncio.create_task(ws.receive())
                try:
                    await batches(run, count, pool, ws, closed, strategy)
                finally:
                    closed.cancel()
        except (KeyError, TypeError, ValueError, OSError, asyncio.TimeoutError, OverflowError):
            if not ws.closed:
                await ws.send_json(dict(error="Training stopped. Check the run settings or checkpoint."))
        return ws

    async def body(request):
        return await replay(request, socket)

    app.router.add_get("/library", library)
    app.router.add_get("/evolve", evolve)
    app.router.add_get("/body", body)


async def batches(run, count, pool, ws, closed, strategy="archive"):
    loop = asyncio.get_running_loop()
    args = () if run["goal"]["mode"] == "distance" else (run["goal"],)
    for index in range(count):
        bodies = search.candidates(run, strategy)
        scores = []
        # Bound the amount of work left in the pool if the user cancels.
        for start in range(0, len(bodies), 4):
            batch = bodies[start:start + 4]
            scores.extend(await asyncio.gather(*[
                loop.run_in_executor(pool, evaluate, body, *args) for body in batch
            ]))
            if closed.done():
                return
            await ws.send_json(dict(done=len(scores), population=len(bodies), index=index))
        summary = search.record(run, bodies, scores)
        search.save(run)
        await ws.send_json(dict(summary=summary, goal=run["goal"], id=run["id"], seed=run["seed"],
                                archive=run["archive"], complete=index + 1 == count))


async def replay(request, socket):
    ws = await socket(request, limit=16384)
    client = BulletClient(connection_mode=p.DIRECT)
    episode = None
    try:
        await ws.send_json(dict(hz=HZ, duration=STEPS / HZ))
        async for msg in ws:
            if msg.type != web.WSMsgType.TEXT:
                break
            try:
                data = msg.json()
                if "body" in data:
                    episode = Episode(client, Block.decode(data["body"]), data.get("goal"))
                steps = data["steps"]
                if episode is None or type(steps) is not int or not 0 <= steps <= HZ // 4:
                    raise ValueError
                episode.advance(steps)
                frame = episode.frame()
                if "body" in data:
                    frame["shapes"] = [dict(size=part.block.size, face=part.block.face,
                                             axis=part.block.motor.axis if part.block.motor else 0,
                                             gap=GAP) for part in episode.parts]
                await ws.send_json(frame)
            except (ValueError, KeyError, AttributeError, TypeError, OverflowError, p.error):
                episode = None
                await ws.send_json(dict(error="Invalid or unstable body. Select another design."))
    finally:
        client.disconnect()
    return ws
