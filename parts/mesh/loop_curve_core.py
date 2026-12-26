"""Loop Curve, the maths: edge loops of a selection as smooth curves through a few points.

A curve is a cubic spline (its curvature has no jumps) through the ends of the loop and its control points.
The points start where the loop bends and follow its shape, a corner is cut on its inner side (Loop.fit).
At an end that goes on outside the selection it can continue the neighbour:
FREE    not tied to the neighbour: the end bends as the loop did and turns freely with the points;
G1      leaves the end in the direction of the neighbouring edge;
G2      in the direction and with the curvature of the two neighbouring edges.
Vertices keep the proportions of their distances along the curve. Everything here is in world space.
"""

import numpy as np

FREE, G1, G2 = "FREE", "G1", "G2"
JOINTS = (FREE, G1, G2)
LIMIT = 32                      # control points
TOLERANCE = 0.04                # of the length: a bend smaller than this gets no point of its own
ARC, CORNER = 0.45, 0.7          # share of a bend in one vertex: the bend is kept / cut
SWING = 0.1, 0.17                # how far a curve through the loop may leave it, in heights of the loop: kept / cut
SAMPLES = 24                    # per span, to measure the length along a curve


class SelectionError(Exception):
    """The selection is not loops; the text is for the user."""


# --- spline -------------------------------------------------------------------------------------

class Spline:
    """Cubic spline through ``values`` at ``knots`` (0..1). ``start`` / ``end``: None, or (tangent,
    second derivative), either of them None. ``closed``: the first knot follows the last one after a full turn."""

    def __init__(self, knots, values, start=None, end=None, closed=False):
        knots, values = np.asarray(knots, float), np.asarray(values, float)
        if closed:
            knots, values = np.append(knots, knots[0] + 1.0), np.vstack((values, values[:1]))
        # one more free knot in the end span lets it meet the curvature too
        loose = []
        if not closed and start is not None and start[0] is not None and start[1] is not None:
            knots, values = np.insert(knots, 1, (knots[0] + knots[1]) * 0.5), np.insert(values, 1, 0.0, axis=0)
            loose.append(1)
        if not closed and end is not None and end[0] is not None and end[1] is not None:
            at = len(knots) - 1
            knots, values = np.insert(knots, at, (knots[-2] + knots[-1]) * 0.5), np.insert(values, at, 0.0, axis=0)
            loose.append(at)
        n, h = len(knots), np.diff(knots)
        size = n + len(loose)                               # second derivatives, then the loose values
        a, b = np.zeros((size, size)), np.zeros((size, values.shape[1]))
        column = {k: n + i for i, k in enumerate(loose)}

        def value(row, k, factor):
            """``factor`` * value k on the left side of the equation."""
            if k in column:
                a[row, column[k]] += factor
            else:
                b[row] -= factor * values[k]

        def slope(row, k, at_end, sign=1.0):
            """The derivative of span k at its start or end."""
            value(row, k + 1, sign / h[k])
            value(row, k, -sign / h[k])
            a[row, k] += sign * (h[k] / 6.0 if at_end else -h[k] / 3.0)
            a[row, k + 1] += sign * (h[k] / 3.0 if at_end else -h[k] / 6.0)

        for k in range(1, n - 1):                           # no jump of the slope
            slope(k, k - 1, True)
            slope(k, k, False, -1.0)
        if closed:
            slope(0, n - 2, True)
            slope(0, 0, False, -1.0)
            a[n - 1, 0], a[n - 1, n - 1] = 1.0, -1.0
        else:
            extra = n
            for row, k, span, at_end, joint in ((0, 0, 0, False, start), (n - 1, n - 1, n - 2, True, end)):
                if joint is None or joint[0] is None:
                    a[row, k] = 1.0
                    b[row] = 0.0 if joint is None or joint[1] is None else joint[1]
                    continue
                slope(row, span, at_end)
                b[row] += joint[0]
                if joint[1] is not None:
                    a[extra, k] = 1.0
                    b[extra] += joint[1]
                    extra += 1
        solved = np.linalg.solve(a, b)
        for k, col in column.items():
            values[k] = solved[col]
        self.knots, self.values, self.bend, self.closed = knots, values, solved[:n], closed

    def at(self, u):
        u = np.atleast_1d(np.asarray(u, float))
        if self.closed:
            u = self.knots[0] + np.mod(u - self.knots[0], 1.0)
        k = np.clip(np.searchsorted(self.knots, u, side='right') - 1, 0, len(self.knots) - 2)
        h = (self.knots[k + 1] - self.knots[k])[:, None]
        t = (u - self.knots[k])[:, None]
        y0, y1, m0, m1 = self.values[k], self.values[k + 1], self.bend[k], self.bend[k + 1]
        return y0 + t * ((y1 - y0) / h - h * (2.0 * m0 + m1) / 6.0) + t * t * m0 * 0.5 + t ** 3 * (m1 - m0) / (6.0 * h)

    def parameters(self):
        """Dense parameters along the whole curve, for measuring and drawing."""
        first = 0.0 if self.closed else self.knots[0]
        return np.linspace(first, first + 1.0 if self.closed else self.knots[-1], SAMPLES * (len(self.knots) - 1) + 1)

    def speeds(self):
        """Length of the derivative at the start and at the end."""
        h, y, m = np.diff(self.knots), self.values, self.bend
        return [np.linalg.norm((y[1] - y[0]) / h[0] - h[0] * (2.0 * m[0] + m[1]) / 6.0),
                np.linalg.norm((y[-1] - y[-2]) / h[-1] + h[-1] * (m[-2] + 2.0 * m[-1]) / 6.0)]

    def spread(self, shares):
        """Points at ``shares`` (0..1) of the length."""
        u = self.parameters()
        return self.at(np.interp(shares, along(self.at(u)), u))


def along(points):
    """Share of the length (0..1) at every point of a polyline."""
    steps = np.linalg.norm(np.diff(points, axis=0), axis=1)
    out = np.concatenate(((0.0,), np.cumsum(steps)))
    return out / out[-1] if out[-1] > 0.0 else np.linspace(0.0, 1.0, len(points))


# --- loops --------------------------------------------------------------------------------------

def _unit(v):
    length = np.linalg.norm(v)
    return v / length if length > 1e-12 else v * 0.0


def _basis(t, x):
    """Values of the cubic B-splines over the knots ``t`` at one parameter."""
    k = min(max(int(np.searchsorted(t, x, side='right')) - 1, 3), len(t) - 5)
    values = np.zeros(len(t) - 1)
    values[k] = 1.0
    for degree in range(1, 4):
        for i in range(len(t) - 1 - degree):
            a, b = t[i + degree] - t[i], t[i + degree + 1] - t[i + 1]
            values[i] = ((x - t[i]) / a * values[i] if a > 0.0 else 0.0) + ((t[i + degree + 1] - x) / b * values[i + 1] if b > 0.0 else 0.0)
    return values[:len(t) - 4]


def _to_line(points, a, b):
    """Distances of ``points`` to the segment a-b."""
    line = b - a
    t = np.clip((points - a) @ line / max(line @ line, 1e-24), 0.0, 1.0)
    return np.linalg.norm(points - a - t[:, None] * line, axis=1)


def place_knots(curves, closed, count=None):
    """Parameters for the control points, where the curves bend: the farthest place from the straight line between
    two points gets the next one. ``curves``: the same loops as (n, 3) arrays at even parameters 0..1.
    ``count`` None: as many as the shape needs."""
    curves = [c / max(np.linalg.norm(np.diff(c, axis=0), axis=1).sum(), 1e-12) for c in curves]
    last = len(curves[0]) - 1
    gap = max(int(last * 0.02), 1)
    if closed:
        first = int(np.argmax(sum(np.linalg.norm(c[:-1] - c[:-1].mean(axis=0), axis=1) for c in curves)))
        curves = [np.vstack((c[first:-1], c[:first + 1])) for c in curves]
    taken, wanted, least = [0, last], (count or LIMIT) + (1 if closed else 2), 4 if closed else 3
    while len(taken) < wanted:
        best = None
        for a, b in zip(taken, taken[1:]):
            if b - a < 2 * gap:
                continue
            far = np.max([_to_line(c[a:b + 1], c[a], c[b]) for c in curves], axis=0)[gap:b - a - gap + 1]
            k = int(np.argmax(far))
            if far[k] < 1e-4:                               # straight: the middle, the longest one first
                k, size = (b - a) // 2 - gap, (b - a) * 1e-9
            else:
                size = far[k]
            if best is None or size > best[0]:
                best = size, a + gap + k
        if best is None or (count is None and best[0] < TOLERANCE and len(taken) >= least):
            break
        taken = sorted(taken + [best[1]])
    for _ in range(10):                                     # each was placed before the later ones: to its bend again
        before = list(taken)
        for k in range(1, len(taken) - 1):
            a, b = taken[k - 1], taken[k + 1]
            far = np.max([_to_line(c[a:b + 1], c[a], c[b]) for c in curves], axis=0)
            taken[k] = a + min(max(int(np.argmax(far)) if far.max() > 1e-4 else (b - a) // 2, gap), b - a - gap)
        if taken == before:
            break
    if closed:
        return np.sort(np.mod(np.array(taken[:-1]) + first, last)) / last
    return np.array(taken[1:-1]) / last


class Loop:
    """One loop: its vertices, what it looked like, and its curve."""

    def __init__(self, verts, points, closed, outside=(None, None)):
        self.verts, self.original, self.closed = list(verts), np.asarray(points, float), closed
        self.outside = [None if o is None else [np.asarray(p, float) for p in o] for o in outside]   # nearest first
        self.joints = [FREE if o is None else G1 for o in self.outside]
        self.measure()

    def measure(self):
        line = np.vstack((self.original, self.original[:1])) if self.closed else self.original
        self._line, self._shares = line, along(line)
        self.shares = self._shares[:len(self.original)]
        self.pace = self.reach = self.rest = None           # speeds, distances to the points, bends at the ends
        self.length = np.linalg.norm(np.diff(line, axis=0), axis=1).sum()

    def flip(self):
        self.verts.reverse()
        self.original = self.original[::-1].copy()
        self.outside.reverse()
        self.joints.reverse()
        self.measure()

    def turn(self, first):
        """A closed loop starts at another vertex."""
        self.verts = self.verts[first:] + self.verts[:first]
        self.original = np.roll(self.original, -first, axis=0)
        self.measure()

    def on_original(self, u):
        return np.stack([np.interp(u, self._shares, self._line[:, axis]) for axis in range(3)], axis=1)

    def sampled(self):
        return self.on_original(np.linspace(0.0, 1.0, 257))

    def fit(self, knots):
        """Control points at ``knots`` so that the curve follows the loop. A corner is cut on its inner side: the points
        are those of a B-spline with the loop as its control polygon, which never leaves the hull of the polygon.
        A loop that is smooth already keeps its shape: the points are on it."""
        knots = np.array(knots, float)
        if self.closed:
            t = np.concatenate((knots - 2.0, knots - 1.0, knots, knots + 1.0, knots + 2.0))
        else:
            t = np.concatenate((np.zeros(4), knots, np.ones(4)))
        middles = (t[1:-3] + t[2:-2] + t[3:-1]) / 3.0
        control = self.on_original(np.mod(middles, 1.0) if self.closed else middles)
        cut = np.array([_basis(t, k) for k in knots]) @ control
        exact = self.on_original(knots)
        ends, speeds = self.original[[0, -1]], None
        if not self.closed:
            speeds = [3.0 * np.linalg.norm(control[1] - ends[0]) / knots[0],
                      3.0 * np.linalg.norm(control[-2] - ends[1]) / (1.0 - knots[-1])]
        self.knots, self.points = knots, cut + (exact - cut) * self._smooth(knots, cut, exact, speeds)[:, None]
        if not self.closed:
            self.reach = self._reaches()
            self.pace = [speed * now / max(np.linalg.norm(cut[-side] - ends[side]), 1e-12)
                         for side, (speed, now) in enumerate(zip(speeds, self.reach))]
            ways = _unit(control[1] - ends[0]), _unit(ends[1] - control[-2])
            self.rest = self._spline(knots, self.points, *((way * pace, None) for way, pace in zip(ways, self.pace))).bend[[0, -1]]

    def _smooth(self, knots, cut, exact, speeds):
        """1 where the loop bends as an arc, 0 at a corner (or where it is straight), for every knot."""
        steps = np.diff(self._line, axis=0)
        steps = steps / np.maximum(np.linalg.norm(steps, axis=1), 1e-12)[:, None]
        if self.closed:
            steps, places = np.vstack((steps[-1:], steps)), self._shares[:-1]
        else:
            places = self._shares[1:-1]
        turns = np.arccos(np.clip((steps[:-1] * steps[1:]).sum(axis=1), -1.0, 1.0))
        around = np.concatenate(([knots[-1] - 1.0], knots, [knots[0] + 1.0]) if self.closed else ([0.0], knots, [1.0]))
        keep = np.zeros(len(knots))
        for k, knot in enumerate(knots):
            away = places - knot
            away = away - np.round(away) if self.closed else away
            near = turns[(away >= (around[k] - knot) * 0.55) & (away <= (around[k + 2] - knot) * 0.55)]
            if near.sum() > 1e-3:                           # the share of the turn that is in one vertex
                keep[k] = (CORNER - (near ** 2).sum() / near.sum() ** 2) / (CORNER - ARC)
        keep = np.clip(keep, 0.0, 1.0)
        if keep.any():                                      # a small arc between long straight sides is a corner too
            points = cut + (exact - cut) * keep[:, None]
            joints = [None, None]
            if not self.closed:
                joints = [(_unit(way) * speed, None) for way, speed in zip((steps[0], steps[-1]), speeds)]
            curve, line = self._spline(knots, points, *joints), self.sampled()
            off = max(np.linalg.norm(line - p, axis=1).min() for p in curve.at(curve.parameters()))
            size = np.linalg.norm(line - line.mean(axis=0), axis=1).max() if self.closed else _to_line(line, line[0], line[-1]).max()
            keep *= min(max((SWING[1] - off / max(size, 1e-12)) / (SWING[1] - SWING[0]), 0.0), 1.0)
        return keep

    def straighten(self, knots):
        self._keep(knots, self.original[0] + np.outer(knots, self.original[-1] - self.original[0]),
                   [np.linalg.norm(self.original[-1] - self.original[0])] * 2, np.zeros((2, 3)))

    def set_knots(self, knots):
        """Other control points on the curve as it is."""
        curve = self.curve()
        self._keep(knots, curve.at(knots), curve.speeds(), curve.bend[[0, -1]])

    def drop(self, keep):
        """Only the control points ``keep``."""
        curve = self.curve()
        self._keep(self.knots[keep], self.points[keep], curve.speeds(), curve.bend[[0, -1]])

    def _keep(self, knots, points, pace, rest):
        self.knots, self.points, self.pace = np.array(knots, float), np.array(points, float).reshape(-1, 3), list(pace)
        self.reach, self.rest = self._reaches(), np.array(rest)

    def _reaches(self):
        """Distances from the ends to the nearest control points."""
        return [np.linalg.norm(self.points[-side] - self.original[-side]) for side in (0, 1)]

    def _leaving(self, side, mode):
        """(direction from the end into the loop, curvature there or None) as the neighbouring edges have them."""
        outside = self.outside[side]
        end = self.original[-side]
        into, bend = _unit(end - outside[0]), None
        if mode == G2 and len(outside) > 1:
            near, far = np.linalg.norm(end - outside[0]), np.linalg.norm(outside[0] - outside[1])
            bend = (into - _unit(outside[0] - outside[1])) * 2.0 / max(near + far, 1e-12)
            into = _unit(into + bend * near * 0.5)
        return into, bend

    def _joint(self, side, reach):
        mode = self.joints[side]
        if mode == FREE or self.outside[side] is None:
            return None, self.rest[side]
        way, bend = self._leaving(side, mode)
        ratio = reach / self.reach[side] if self.reach[side] > 1e-12 else 1.0
        speed = self.pace[side] * min(max(ratio, 0.2), 5.0)            # a point pulled away: the end leaves faster
        if bend is None:
            return way * speed * (1.0 if side == 0 else -1.0), None
        bend = bend * speed
        bend *= min(1.0, 2.0 / max(np.linalg.norm(bend), 1e-12))       # a noisy neighbour
        return way * speed * (1.0 if side == 0 else -1.0), bend * speed

    def _spline(self, knots, points, start=None, end=None):
        if self.closed:
            return Spline(knots, points, closed=True)
        return Spline(np.concatenate(((0.0,), knots, (1.0,))), np.vstack((self.original[:1], points, self.original[-1:])), start, end)

    def curve(self):
        """Through the points; the joints only lead its ends."""
        if self.closed:
            return self._spline(self.knots, self.points)
        return self._spline(self.knots, self.points, *(self._joint(side, r) for side, r in enumerate(self._reaches())))

    def result(self):
        """Position of every vertex; the ends of an open loop stay exactly."""
        out = self.curve().spread(self.shares)
        if not self.closed:
            out[0], out[-1] = self.original[0], self.original[-1]
        return out


def line_up(loops):
    """Same direction (and start, when closed) for loops next to each other; returns the index of the middle one."""
    centres = np.array([loop.original.mean(axis=0) for loop in loops])
    spread = centres - centres.mean(axis=0)
    order = [0]
    if len(loops) > 1:
        axis = np.linalg.svd(spread, full_matrices=False)[2][0]
        order = list(np.argsort(spread @ axis, kind='stable'))
    u = np.linspace(0.0, 1.0, 9)[:-1]
    for before, k in zip(order, order[1:]):
        a, b = loops[before], loops[k]
        if a.closed != b.closed:
            continue
        shift = centres[before] - centres[k]                # compare the shapes, not the places
        if b.closed:
            b.turn(int(np.argmin(np.linalg.norm(b.original + shift - a.original[0], axis=1))))
        same = np.linalg.norm(a.on_original(u) - b.on_original(u) - shift)
        other = np.linalg.norm(a.on_original(u) - b.on_original(1.0 - u) - shift)
        if other < same:
            b.flip()
            if b.closed:
                b.turn(len(b.verts) - 1)                    # the start stays the start
    return int(order[len(order) // 2])


# --- from the mesh ------------------------------------------------------------------------------

def _goes_on(vert, edge, taken):
    """The edge that continues ``edge`` past ``vert``: across the vertex, else the straightest."""
    into = (vert.co - edge.other_vert(vert).co).normalized()
    faces = set(edge.link_faces)
    best, best_dot = None, 0.0
    for other in vert.link_edges:
        if other is edge or other in taken or other.hide:
            continue
        straight = into.dot((other.other_vert(vert).co - vert.co).normalized())
        across = not faces.intersection(other.link_faces)
        if straight > (0.0 if across else 0.7):
            score = straight + (1.0 if across else 0.0)
            if score > best_dot:
                best, best_dot = other, score
    return best


def find_loops(bm, matrix):
    """[Loop] of the selected edges. Raises SelectionError with a hint."""
    selected = [e for e in bm.edges if e.select and not e.hide]
    if not selected:
        raise SelectionError("Select edge loops first")
    links = {}
    for edge in selected:
        for vert in edge.verts:
            links.setdefault(vert, []).append(edge)
    if any(len(edges) > 2 for edges in links.values()):
        raise SelectionError("Selected edges cross: select separate loops in Edge Select mode")
    taken, used, loops = set(selected), set(), []

    def walk(vert, edge):
        verts, edges = [vert], []
        while edge is not None:
            used.add(edge)
            edges.append(edge)
            vert = edge.other_vert(vert)
            if vert is verts[0]:
                return verts, edges, True
            verts.append(vert)
            edge = next((e for e in links[vert] if e not in used), None)
        return verts, edges, False

    starts = [v for v, edges in links.items() if len(edges) == 1] + list(links)
    for start in starts:
        edge = next((e for e in links[start] if e not in used), None)
        if edge is None:
            continue
        verts, edges, closed = walk(start, edge)
        if len(verts) < 3:
            continue
        outside = [None, None]
        if not closed:
            for side, (vert, end) in enumerate(((verts[0], edges[0]), (verts[-1], edges[-1]))):
                points, where, step = [], vert, end
                for _ in range(2):
                    step = _goes_on(where, step, taken)
                    if step is None:
                        break
                    where = step.other_vert(where)
                    points.append(tuple(matrix @ where.co))
                outside[side] = points or None
        loops.append(Loop([v.index for v in verts], [tuple(matrix @ v.co) for v in verts], closed, outside))
    if not loops:
        raise SelectionError("A loop needs at least two edges")
    return loops
