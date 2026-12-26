"""Loop Curve, the maths: edge loops of a selection as smooth curves through a few points.

A curve is a cubic spline (its curvature has no jumps) through the ends of the loop and its control points.
The points start on the smooth way between the ends (Loop.base), not on the loop: a corner is rounded off inwards.
At an end that goes on outside the selection it can continue the neighbour:
FREE    no condition;
G1      leaves the end in the direction of the neighbouring edge;
G2      in the direction and with the curvature of the two neighbouring edges.
Vertices keep the proportions of their distances along the curve. Everything here is in world space.
"""

import numpy as np

FREE, G1, G2 = "FREE", "G1", "G2"
JOINTS = (FREE, G1, G2)
REACH = 2.4                     # speed at an end, in distances to the corner (3: the handle ends in it)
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


def _corner(a, u, b, v):
    """Distances from ``a`` along ``u`` and from ``b`` along ``v`` to where the lines meet; None: they do not."""
    w, dot = b - a, u @ v
    size = 1.0 - dot * dot
    if size < 1e-4:
        return None, None
    s, t = (w @ u - dot * (w @ v)) / size, (dot * (w @ u) - w @ v) / size
    return (s, t) if s > 0.0 and t > 0.0 else (None, None)


def _blend(values, joints):
    """The curve between two points: cubic, or of the fifth degree when a joint gives the curvature."""
    cubic = Spline((0.0, 1.0), values, *((None if j is None else (j[0], None)) for j in joints))
    if all(j is None or j[1] is None for j in joints):
        return cubic.at
    (p, q), (a, b) = cubic.values, cubic.bend
    u, v = q - p - (2.0 * a + b) / 6.0, q - p + (a + 2.0 * b) / 6.0
    a, b = (bend if j is None or j[1] is None else j[1] for j, bend in zip(joints, (a, b)))
    # Bezier points
    handles = np.array((p, p + u / 5.0, p + u * 0.4 + a / 20.0, q - v * 0.4 + b / 20.0, q - v / 5.0, q))

    def at(t):
        t = np.atleast_1d(np.asarray(t, float))[:, None]
        return sum(c * t ** k * (1.0 - t) ** (5 - k) * h for k, (c, h) in enumerate(zip((1, 5, 10, 10, 5, 1), handles)))

    return at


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
        self._base = None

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

    # The base: the smooth way from one end to the other, led by the joints alone. It rounds a corner off on its
    # inner side. Control points are kept as offsets from it, so a new joint reshapes the curve under them.

    def guides(self):
        """Points of the loop the base has to keep: none, unless the loop turns by 150 degrees or more."""
        steps = [_unit(step) for step in np.diff(self.original, axis=0)]
        for side, outside in enumerate(self.outside):
            if outside is not None:
                into = self._leaving(side, G1)[0]
                steps = [into] + steps if side == 0 else steps + [-into]
        crosses = [np.cross(a, b) for a, b in zip(steps, steps[1:])]
        normal = _unit(np.sum(crosses, axis=0))
        turn = sum(np.arctan2(c @ normal, a @ b) for c, a, b in zip(crosses, steps, steps[1:]))
        return int(np.degrees(turn) // 150.0)

    def _leaving(self, side, mode):
        """(direction from the end into the loop, curvature there) as the neighbouring edges have them."""
        outside = self.outside[side]
        end = self.original[0 if side == 0 else -1]
        into, bend = _unit(end - outside[0]), np.zeros(3)
        if mode == G2 and len(outside) > 1:
            near, far = np.linalg.norm(end - outside[0]), np.linalg.norm(outside[0] - outside[1])
            bend = (into - _unit(outside[0] - outside[1])) * 2.0 / max(near + far, 1e-12)
            into = _unit(into + bend * near * 0.5)
        return into, bend

    def base(self):
        """(position at parameters, joint at the start, joint at the end); a joint as Spline takes it."""
        key = tuple(self.joints)
        if self._base is not None and self._base[0] == key:
            return self._base[1]
        if self.closed:
            made = self.on_original, None, None
        else:
            count = self.guides()
            knots = np.linspace(0.0, 1.0, count + 2)
            values = self.on_original(knots)
            leaving = [None if mode == FREE or self.outside[side] is None else self._leaving(side, mode)
                       for side, mode in enumerate(self.joints)]
            speeds = [0.0, 0.0]
            for side, way in enumerate(leaving):
                if way is not None:                         # as an arc between the end and the next point has it
                    chord = values[1] - values[0] if side == 0 else values[-2] - values[-1]
                    half = (1.0 + way[0] @ _unit(chord)) * 0.5
                    speeds[side] = np.linalg.norm(chord) / max(half, 0.35) / knots[1]
            if count == 0:                                  # not past the corner, that would bulge out of it
                ways = [_unit(self.original[near] - self.original[end]) if way is None else way[0]
                        for way, end, near in zip(leaving, (0, -1), (1, -2))]
                least = np.linalg.norm(values[1] - values[0]) * 0.3
                for side, reach in enumerate(_corner(values[0], ways[0], values[-1], ways[1])):
                    if reach is not None:
                        speeds[side] = min(speeds[side], max(REACH * reach, least))
            joints = []
            for side, way in enumerate(leaving):
                if way is None:
                    joints.append(None)
                    continue
                bend = way[1] * speeds[side]
                bend *= min(1.0, 2.0 / max(np.linalg.norm(bend), 1e-12))      # a noisy neighbour
                joints.append((way[0] * speeds[side] * (1.0 if side == 0 else -1.0),
                               bend * speeds[side] if self.joints[side] == G2 else None))
            if count:
                at = Spline(knots, values, *joints).at
            else:
                at = _blend(values, joints)
            made = at, joints[0], joints[1]
        self._base = key, made
        return made

    def start(self, count):
        """``count`` control points on the base."""
        self.knots = spread_knots(count, self.closed)
        self.offsets = np.zeros((count, 3))

    def set_points(self, knots, points):
        """Control points (without the fixed ends of an open loop)."""
        self.knots = np.array(knots, float)
        self.offsets = np.array(points, float).reshape(-1, 3) - self.base()[0](self.knots)

    @property
    def points(self):
        return self.base()[0](self.knots) + self.offsets

    def curve(self):
        if self.closed:
            return Spline(self.knots, self.points, closed=True)
        at, *joints = self.base()
        ends, points, rest = self.original[[0, -1]], self.points, at(self.knots)
        for side, joint in enumerate(joints):
            if joint is not None:                           # a point pulled away: the end leaves faster
                before = np.linalg.norm(rest[-side] - ends[side])
                ratio = np.linalg.norm(points[-side] - ends[side]) / before if before > 1e-12 else 1.0
                ratio = min(max(ratio, 0.2), 5.0)
                joints[side] = joint[0] * ratio, None if joint[1] is None else joint[1] * ratio * ratio
        return Spline(np.concatenate(((0.0,), self.knots, (1.0,))), np.vstack((ends[:1], points, ends[1:])), *joints)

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
