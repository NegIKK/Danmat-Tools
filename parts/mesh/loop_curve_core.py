"""Loop Curve, the maths: edge loops of a selection as smooth curves through a few points.

A curve is a cubic spline (its curvature has no jumps) through the ends of the loop and its control points.
At an end that goes on outside the selection it can continue the neighbour:
FREE    no condition;
G1      leaves the end in the direction of the neighbouring edge;
G2      in the direction and with the curvature of the two neighbouring edges.
Vertices keep the proportions of their distances along the curve. Everything here is in world space.
"""

import numpy as np

FREE, G1, G2 = "FREE", "G1", "G2"
JOINTS = (FREE, G1, G2)
SAMPLES = 24                    # per span, to measure the length along a curve


class SelectionError(Exception):
    """The selection is not loops; the text is for the user."""


# --- spline -------------------------------------------------------------------------------------

class Spline:
    """Cubic spline through ``values`` at ``knots`` (0..1). ``start`` / ``end``: None, or (tangent, None) or
    (tangent, second derivative). ``closed``: the first knot follows the last one after a full turn."""

    def __init__(self, knots, values, start=None, end=None, closed=False):
        knots, values = np.asarray(knots, float), np.asarray(values, float)
        if closed:
            knots, values = np.append(knots, knots[0] + 1.0), np.vstack((values, values[:1]))
        # one more free knot in the end span lets it meet the curvature too
        loose = []
        if not closed and start is not None and start[1] is not None:
            knots, values = np.insert(knots, 1, (knots[0] + knots[1]) * 0.5), np.insert(values, 1, 0.0, axis=0)
            loose.append(1)
        if not closed and end is not None and end[1] is not None:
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
                if joint is None:
                    a[row, k] = 1.0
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

    def set_points(self, knots, points):
        """Control points (without the fixed ends of an open loop)."""
        self.knots, self.points = np.array(knots, float), np.array(points, float).reshape(-1, 3)

    def _joint(self, side, speed):
        mode, outside = self.joints[side], self.outside[side]
        if mode == FREE or outside is None:
            return None
        end = self.original[0 if side == 0 else -1]
        leaving = _unit(end - outside[0])                   # from the neighbour into the loop
        bend = np.zeros(3)
        if mode == G2:
            if len(outside) > 1:
                near, far = np.linalg.norm(end - outside[0]), np.linalg.norm(outside[0] - outside[1])
                bend = (leaving - _unit(outside[0] - outside[1])) * 2.0 / max(near + far, 1e-12)
                leaving = _unit(leaving + bend * near * 0.5)
        tangent = leaving * speed * (1.0 if side == 0 else -1.0)
        return tangent, bend * speed * speed if mode == G2 else None

    def curve(self):
        if self.closed:
            return Spline(self.knots, self.points, closed=True)
        knots = np.concatenate(((0.0,), self.knots, (1.0,)))
        values = np.vstack((self.original[:1], self.points, self.original[-1:]))
        first = np.linalg.norm(values[1] - values[0]) / (knots[1] - knots[0])
        last = np.linalg.norm(values[-1] - values[-2]) / (knots[-1] - knots[-2])
        return Spline(knots, values, self._joint(0, first), self._joint(1, last))

    def result(self):
        """Position of every vertex; the ends of an open loop stay exactly."""
        out = self.curve().spread(self.shares)
        if not self.closed:
            out[0], out[-1] = self.original[0], self.original[-1]
        return out


def spread_knots(count, closed):
    return np.arange(count) / count if closed else np.arange(1, count + 1) / (count + 1.0)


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
