"""Deterministic structural, physics and archive tests for the browser simulator."""
import asyncio
import json
import math
import random
from dataclasses import replace
from unittest.mock import AsyncMock

import pybullet as p
import pytest
from pybullet_utils.bullet_client import BulletClient

from morphology import api, search
from morphology.genome import Block, Motor, category, example, layout, offspring, random_body
from morphology.physics import Episode, STEPS, evaluate, weighted_center


def pair():
    return Block((.2, .2, .2), children=(
        Block((.2, .2, .2), 1, Motor(2, 0, 1, 0, 0)),
    ))


def test_mutation_and_grafting_produce_varied_valid_robots():
    rng = random.Random(100)
    bodies = [random_body(rng) for _ in range(50)]
    categories = set()
    for body in bodies:
        original = body.encode()
        for donor in (None, rng.choice(bodies)):
            child = offspring(body, rng, donor)
            parts = layout(child)
            assert 2 <= len(parts) <= 16
            assert all(-1 <= part.parent < i for i, part in enumerate(parts))
            assert any(part.block.motor for part in parts)
            assert Block.decode(json.loads(json.dumps(child.encode()))) == child
            categories.add(category(child))
        assert body.encode() == original
    assert len(categories) > 10


def test_reject_invalid_designs():
    base = pair()
    limb = base.children[0]
    # Two distinct faces, but the second child reaches through the first.
    wide = Block((.4, .4, .4), 2)
    for invalid in (
        Block(base.size),
        replace(base, size=(math.nan, .1, .1)),
        replace(base, children=(limb, limb)),
        replace(base, children=(replace(limb, size=wide.size), wide)),
        replace(base, children=(replace(limb, motor=replace(limb.motor, axis=1)),)),
        replace(base, children=(replace(limb, face=4),)),
    ):
        with pytest.raises(ValueError):
            layout(invalid)


def test_center_of_mass_and_stationary_score():
    assert weighted_center([(0, 0, 0), (4, -8, 12)], [3, 1]) == (1, -2, 3)
    assert evaluate(pair()) < .01


def test_fitness_matches_replay_despite_frame_boundaries():
    body = example()
    score = evaluate(body)
    assert score > 0
    client = BulletClient(connection_mode=p.DIRECT)
    try:
        replay = Episode(client, Block.decode(body.encode()))
        assert replay.frame()["metrics"]["fitness"] == 0
        for _ in range(STEPS // 17 + 1):
            replay.advance(17)
            frame = replay.frame()
        assert frame["finished"]
        assert frame["metrics"]["fitness"] == pytest.approx(score)
        assert frame["metrics"]["path_distance"] >= score
        assert score == pytest.approx(math.dist(replay.start[:2], frame["center"][:2]))
        replay.advance(60)
        assert replay.frame() == frame
        smaller = Episode(client, pair())
        assert len(smaller.frame()["poses"]) == 2
    finally:
        client.disconnect()


def test_cell_elitism_and_resume(monkeypatch, tmp_path):
    monkeypatch.setattr(search, "RUNS", tmp_path)
    run = search.new_run(4, seed=123)
    search.record(run, [pair(), example(), pair(), pair()], [5, 3, None, 1])
    search.record(run, [pair(), example(), pair(), pair()], [2, 4, math.nan, 1])
    assert sorted(e["fitness"] for e in run["archive"].values()) == [4, 5]
    assert run["history"][-1]["winner"]["fitness"] == 4
    assert run["history"][-1]["rejected"] == 1
    search.save(run)
    loaded = search.load(run["id"])
    assert search.candidates(loaded) == search.candidates(run)
    assert len(search.candidates(loaded)) == 4
    assert len(loaded["history"]) == 2
    run["version"] += 1
    search.save(run)
    with pytest.raises(ValueError, match="Incompatible"):
        search.load(run["id"])


def test_resume_from_best_preserves_champion_and_diversifies_offspring(tmp_path, monkeypatch):
    monkeypatch.setattr(search, "RUNS", tmp_path)
    run = search.new_run(40, seed=32)
    search.record(run, [pair(), example()], [1, 8])
    search.save(run)
    resumed = search.load(run["id"])
    offspring = search.candidates(resumed, strategy="best")
    assert len(offspring) == 40
    assert offspring[0] == example()
    assert offspring == search.candidates(resumed, strategy="best")
    assert len({json.dumps(body.encode(), sort_keys=True) for body in offspring}) > 10
    assert all(2 <= len(layout(body)) <= 16 for body in offspring)
    with pytest.raises(ValueError, match="strategy"):
        search.candidates(resumed, strategy="unknown")


def test_cancel_preserves_only_completed_generations(monkeypatch, tmp_path):
    monkeypatch.setattr(search, "RUNS", tmp_path)
    monkeypatch.setattr(api, "evaluate", lambda body: len(layout(body)) / 10)
    run = search.new_run(8, seed=11)

    async def train():
        closed = asyncio.Future()
        ws = AsyncMock()

        async def send(data):
            if data.get("index") == 1:
                closed.set_result(True)

        ws.send_json.side_effect = send
        await api.batches(run, 3, None, ws, closed)

    asyncio.run(train())
    loaded = search.load(run["id"])
    assert len(loaded["history"]) == 1
    assert loaded["archive"]
