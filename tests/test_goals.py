"""Objective scoring, inheritance, checkpoint and playback invariants."""
import math

import pybullet as p
import pytest
from pybullet_utils.bullet_client import BulletClient

from morphology import search
from morphology.genome import Block, course_example
from morphology.goals import RATE, Tracker, objective
from morphology.physics import Episode, STEPS, evaluate

COURSE = [[0, 2], [2, 2]]
COMBINED = dict(mode="combined", points=COURSE, speed=.3)


def test_ordered_turns_and_no_repeat_credit():
    tracker = Tracker(objective(COMBINED))
    tracker.update((2, 2))
    assert tracker.reached == 0
    tracker.update((0, 2))
    assert tracker.reached == 1
    assert tracker.desired == 0
    for _ in range(20):
        tracker.update((0, 1.9))
        tracker.update((0, 2.1))
    assert tracker.metrics()["progress"] == 50
    tracker.update((2, 2))
    assert tracker.complete
    assert tracker.metrics()["navigation"] < 100
    assert tracker.metrics()["remaining"] == 0


def test_full_navigation_and_speed_agree_on_perfect_straight_course():
    tracker = Tracker(objective(dict(mode="combined", points=[[0, 3]], speed=1)))
    for i in range(1, 3 * RATE + 1):
        tracker.update((0, i / RATE))
    assert tracker.complete
    for name in ("navigation", "pace", "fitness"):
        assert tracker.metrics()[name] == pytest.approx(100)


def test_speed_penalizes_stops_with_same_mean_and_ignores_launch():
    def pace(speeds):
        tracker = Tracker(objective(dict(mode="speed", speed=1)))
        y = 0
        for speed in speeds:
            for _ in range(RATE):
                y += speed / RATE
                tracker.update((0, y))
        return tracker.metrics()["fitness"]

    assert pace([0, 0, 0]) == 0
    assert pace([1, 1, 1]) > pace([1, 0, 2])
    assert pace([1, 1, 1]) == pytest.approx(100)


@pytest.mark.parametrize("data", [
    dict(mode="speed", speed=0), dict(mode="navigation", points=[]),
    dict(mode="combined", points=[[0, 1], [0, 1.1]]),
    dict(mode="navigation", points=[[math.nan, 0]]), dict(mode="fastest")])
def test_invalid_challenges(data):
    with pytest.raises(ValueError):
        objective(data)


def test_legacy_checkpoint_and_fresh_champion_scores(tmp_path, monkeypatch):
    monkeypatch.setattr(search, "RUNS", tmp_path)
    body = course_example()
    run = search.new_run(6, seed=19)
    search.record(run, [body], [987])
    run["version"] = 1
    for key in ("goal", "source", "scoring", "controller"):
        del run[key]
    search.save(run)
    source = search.load(run["id"])
    assert source["goal"] == dict(mode="distance")
    child = search.new_run(6, seed=19, goal=COMBINED)
    child["source"] = dict(id=source["id"], body=search.champion(source)["body"])
    bodies = search.candidates(child)
    assert bodies[0] == body and not child["archive"]
    assert len(set(bodies)) > 1
    search.record(child, bodies, [evaluate(body, COMBINED)] + [None] * 5)
    search.save(child)
    restored = search.load(child["id"])
    assert search.champion(restored)["fitness"] <= 100
    assert restored["goal"] == COMBINED
    assert search.candidates(restored, "best") == search.candidates(child, "best")
    assert search.champion(search.load(source["id"]))["fitness"] == 987


def test_earlier_completion_breaks_navigation_ties():
    run = search.new_run(goal=dict(mode="navigation", points=COURSE))
    search.record(run, [course_example()] * 2, [
        dict(fitness=90, completion=1000), dict(fitness=90, completion=900)])
    assert search.champion(run)["completion"] == 900
    assert run["history"][0]["winner"]["completion"] == 900


@pytest.mark.parametrize("mode", ["combined", "navigation", "speed"])
def test_scoring_independent_of_replay_frame_rate(mode):
    body = course_example()
    goal = objective(dict(COMBINED, mode=mode))
    expected = evaluate(body, goal)
    client = BulletClient(connection_mode=p.DIRECT)
    try:
        episode = Episode(client, Block.decode(body.encode()), goal)
        for _ in range(STEPS // 17 + 1):
            episode.advance(17)
            frame = episode.frame()
            if frame["finished"]:
                break
        assert frame["finished"]
        assert frame["metrics"]["fitness"] == pytest.approx(expected["fitness"])
        assert frame["metrics"]["reached"] == expected["reached"]
        assert episode.steps == (expected["completion"] or STEPS)
    finally:
        client.disconnect()
