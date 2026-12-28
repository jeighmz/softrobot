"""Objective configuration and fixed-rate horizontal center-of-mass scoring."""
import math
from collections import deque

RATE = 20
SCORING = dict(version=1, radius=.25, feedback_hz=RATE, window=.5, warmup=1,
               navigation_weight=.6, deviation_scale=1.)
ORIGIN = (0., 0.)


def objective(data=None):
    """Normalize the public objective. All coordinates are relative to the settled start."""
    if data is None:
        data = {"mode": "distance"}
    if not isinstance(data, dict):
        raise ValueError("Invalid goal")
    mode = data.get("mode")
    if mode not in ("distance", "navigation", "speed", "combined"):
        raise ValueError("Unknown objective")
    result = dict(mode=mode)
    if mode in ("speed", "combined"):
        speed = data.get("speed", .3)
        if type(speed) not in (float, int) or not .01 <= speed <= 10:
            raise ValueError("Invalid speed")
        result["speed"] = speed
    if mode in ("navigation", "combined"):
        points = data.get("points")
        if not isinstance(points, list) or not 1 <= len(points) <= 32:
            raise ValueError("Expected 1 to 32 waypoints")
        last = ORIGIN
        for point in points:
            if (not isinstance(point, list) or len(point) != 2
                    or any(type(v) not in (float, int) or not -50 <= v <= 50 for v in point)
                    or math.dist(last, point) < 2 * SCORING["radius"]):
                raise ValueError("Invalid waypoint or overlapping consecutive targets")
            last = point
        result["points"] = points
    return result


def segment_distance(point, start, end):
    delta = (end[0] - start[0], end[1] - start[1])
    length2 = delta[0] ** 2 + delta[1] ** 2
    if not length2:
        return math.dist(point, start)
    t = sum((a - b) * d for a, b, d in zip(point, start, delta)) / length2
    t = min(1., max(0., t))
    return math.dist(point, (start[0] + delta[0] * t, start[1] + delta[1] * t))


class Tracker:
    """Only simulation ticks update the score. Reading telemetry has no side effects."""

    def __init__(self, goal):
        self.goal = goal
        self.points = goal.get("points", [])
        self.speed_target = goal.get("speed")
        self.lengths = [math.dist(a, b) for a, b in zip([ORIGIN] + self.points, self.points)]
        self.total = sum(self.lengths)
        self.positions = deque([ORIGIN], maxlen=1 + int(SCORING["window"] * RATE))
        self.heading = math.pi / 2
        self.reached = self.samples = self.speed_samples = 0
        self.squared_error = self.deviation = self.speed = self.progress = 0.
        self.peak = self.travel = 0.
        self.aim(ORIGIN)

    @property
    def complete(self):
        return bool(self.points) and self.reached == len(self.points)

    def aim(self, pos):
        self.desired = None
        self.turn = self.pace = self.range = 0.
        if self.points and not self.complete:
            x, y = self.points[self.reached]
            self.range = math.hypot(x - pos[0], y - pos[1])
            self.desired = math.atan2(y - pos[1], x - pos[0])
            error = math.remainder(self.desired - self.heading, math.tau)
            self.turn = max(-1., min(1., error / (math.pi / 2)))
        if self.speed_target:
            self.pace = max(-1., 1 - self.speed / self.speed_target)

    def update(self, pos):
        if self.complete:
            return
        previous = self.positions[-1]
        self.positions.append(pos)
        self.samples += 1
        self.travel += math.dist(previous, pos)
        first = self.positions[0]
        distance = math.dist(first, pos)
        self.speed = distance * RATE / (len(self.positions) - 1)
        self.peak = max(self.speed, self.peak)
        if distance > .003:
            self.heading = math.atan2(pos[1] - first[1], pos[0] - first[0])
        if self.speed_target and self.samples > RATE * SCORING["warmup"]:
            self.speed_samples += 1
            self.squared_error += (self.speed - self.speed_target) ** 2
        if self.points:
            i = self.reached
            start = self.points[i - 1] if i else ORIGIN
            end = self.points[i]
            self.deviation += segment_distance(pos, start, end)
            # Sweep the center between samples so a fast crossing counts once.
            if segment_distance(end, previous, pos) <= SCORING["radius"]:
                self.reached += 1
                self.progress = sum(self.lengths[:self.reached])
            else:
                self.progress = max(self.progress, sum(self.lengths[:i + 1]) - math.dist(pos, end))
        self.aim(pos)

    def metrics(self):
        pace = 0.
        if self.speed_samples:
            rmse = math.sqrt(self.squared_error / self.speed_samples)
            pace = 100 * max(0., 1 - rmse / self.speed_target)
        progress = self.progress / self.total if self.total else 0.
        deviation = self.deviation / max(1, self.samples)
        navigation = 100 * progress / (1 + deviation / SCORING["deviation_scale"])
        score = navigation if self.points else pace
        if self.goal["mode"] == "combined":
            weight = SCORING["navigation_weight"]
            score = 100 * (navigation / 100) ** weight * (pace / 100) ** (1 - weight)
        return dict(fitness=score, navigation=navigation, pace=pace, speed=self.speed,
                    path_distance=self.travel, reached=self.reached, progress=100 * progress,
                    remaining=self.range + sum(self.lengths[self.reached + 1:]),
                    heading=math.degrees(self.heading),
                    desired=None if self.desired is None else math.degrees(self.desired))
