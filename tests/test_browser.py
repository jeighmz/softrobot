"""Headless integration checks for browser control, replay and training."""
import asyncio
from unittest.mock import AsyncMock

import numpy as np
import pybullet as p
import pytest

from r2d2 import browser
from r2d2.evolutionary_algorithm.objective import EPISODE_STEPS, objective_function


@pytest.fixture
def sim():
    world = browser.Simulation()
    try:
        yield world
    finally:
        world.client.disconnect()


def test_drive_grip_and_reset(sim):
    start = sim.advance(0)
    assert len(start["poses"]) == len(sim.shapes())
    assert {item["link"] for item in sim.shapes()} == set(range(-1, 15))
    moving = sim.advance(browser.HZ, drive=1, grip=True)
    assert moving["metrics"]["distance_to_target"] < start["metrics"]["distance_to_target"]
    assert moving["metrics"]["speed"] > 0.1
    assert sim.client.getJointState(sim.robot, 9)[0] > 0.4
    turned = sim.advance(browser.HZ, turn=1)
    assert turned["poses"][0][1][2] > 0.1
    assert sim.client.getJointState(sim.robot, 9)[0] < 0.1

    sim.reset()
    reset = sim.advance(0)
    assert reset["metrics"]["path_distance"] == reset["time"] == 0
    assert reset["peak"] == start["peak"]


def test_tabs_have_independent_worlds(sim):
    other = browser.Simulation()
    try:
        initial = other.advance(0)
        sim.advance(browser.HZ, drive=1)
        sim.reset()
        assert other.advance(0) == initial
    finally:
        other.client.disconnect()


def test_replay_uses_exact_training_physics_and_horizon(sim):
    wheels = [-10, -10]
    sim.reset(wheels)
    for _ in range(EPISODE_STEPS // 47 + 1):
        last = sim.advance(47, drive=-1)
    assert last["finished"]
    assert last["time"] == EPISODE_STEPS / browser.HZ
    assert sim.advance(10) == last
    # The objective uses the default client. After replay, it may reset that world.
    assert p.isConnected()
    assert last["metrics"]["fitness"] == pytest.approx(objective_function(wheels))


def test_training_and_replay_without_saved_models(monkeypatch, tmp_path):
    monkeypatch.setattr(browser, "MODELS", tmp_path)
    monkeypatch.setattr(browser, "objective_function", lambda row: -abs(row[0]))

    async def run(generations):
        ws = AsyncMock()
        await browser.evaluate(None, generations, ws, asyncio.Future())
        return [call.args[0] for call in ws.send_json.await_args_list]

    assert asyncio.run(run(0)) == [{"demo": True, "wheels": [-10, -10]}]
    results = asyncio.run(run(2))
    assert [data["generation"] for data in results[:-1]] == [1, 2]
    population = browser.training.load_latest_population(tmp_path, 2)
    assert results[-1]["wheels"] == min(population, key=lambda row: abs(row[0])).tolist()
    assert asyncio.run(run(0)) == results[-1:]


def test_cancelled_training_does_not_save(monkeypatch, tmp_path):
    monkeypatch.setattr(browser, "MODELS", tmp_path)
    monkeypatch.setattr(browser, "objective_function", np.sum)

    async def cancel():
        closed = asyncio.Future()
        closed.set_result(None)
        await browser.evaluate(None, 1, AsyncMock(), closed)

    asyncio.run(cancel())
    assert not list(tmp_path.iterdir())
