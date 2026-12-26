"""Loop Curve, the maths: smooth edge loops and patches of quads. World space, numpy only.

A Sheet is a grid of vertices: a patch, or one loop (a single row). Its lines along one axis are smoothed, all of
them; only their ends stay:
- a line is the least bent one between its ends, where by the joint it has
  G1    the direction of the neighbouring edge,
  G2    and its curvature (then the change of the curvature is the least, not the curvature),
  FREE  nothing: a kink is allowed;
- ``strength`` 0..1 brings the original shape back, its large bends first; 1 is the original.
What the user pulls (Track) is added to that, so the joints and the strength never lose it.
"""

import numpy as np

FREE, G1, G2 = "FREE", "G1", "G2"
JOINTS = (FREE, G1, G2)
SAMPLES = 24                    # per span, to measure the length along a curve
LIMIT = 32                      # control points
REACH = 2.4                     # speed at an end, in distances to the corner (3: the handle ends in it)
TOLERANCE = 0.04                # of the length: a bend smaller than this gets no point of its own
TURN = 150.0                    # degrees: a loop that turns more would collapse without its shape


class SelectionError(Exception):
    """The selection is not loops or a patch; the text is for the user."""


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

    def spread(self, shares):
        """Points at ``shares`` (0..1) of the length."""
        u = self.parameters()
        return self.at(np.interp(shares, along(self.at(u)), u))



def along(points):
    """Share of the length (0..1) at every point of a polyline."""
    steps = np.linalg.norm(np.diff(points, axis=0), axis=1)
    out = np.concatenate(((0.0,), np.cumsum(steps)))
    return out / out[-1] if out[-1] > 0.0 else np.linspace(0.0, 1.0, len(points))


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


# --- the least bent lines -----------------------------------------------------------------------

def _unit(v):
    length = np.linalg.norm(v, axis=-1, keepdims=True)
    return np.where(length > 1e-12, v / np.maximum(length, 1e-12), 0.0)


def _bending(s, clamped, third):
    """Bending of the spline through values at ``s`` as a form on (values, slope at the start, slope at the end),
    and the second derivatives at both ends as rows on the same."""
    h = np.diff(s)
    n = len(s)
    a, b = np.zeros((n, n)), np.zeros((n, n + 2))
    for k in range(1, n - 1):
        l, r = h[k - 1], h[k]
        a[k, k - 1:k + 2] = l / 6.0, (l + r) / 3.0, r / 6.0
        b[k, k - 1:k + 2] = 1.0 / l, -1.0 / r - 1.0 / l, 1.0 / r
    for k, near, side, step in ((0, 1, 0, h[0]), (n - 1, n - 2, 1, h[-1])):
        if clamped[side]:
            a[k, k], a[k, near] = step / 3.0, step / 6.0
            b[k, near], b[k, k], b[k, n + side] = 1.0 / step, -1.0 / step, 1.0 if side else -1.0
        else:
            a[k, k] = 1.0
    bend = np.linalg.solve(a, b)
    first, second, w = bend[:-1], bend[1:], h[:, None]
    if third:
        form = (second - first).T @ ((second - first) / w)
    else:
        cross = first.T @ (second * w)
        form = (first.T @ (first * w) + second.T @ (second * w)) / 3.0 + (cross + cross.T) / 6.0
    return form, bend[[0, -1]]


class _Axis:
    """Vertices along a line, ready to solve: the form of its bending, weights, and the modes of what may move."""

    def __init__(self, s, joints):
        self.count = n = len(s)
        inside = np.arange(1, n - 1)
        length = s[-1] - s[0]
        self.curved = [] if len(inside) < 4 else [side for side in (0, 1) if joints[side] == G2]
        self.clamped = [joints[side] in (G1, G2) for side in (0, 1)]
        self.form, rows = _bending(s, self.clamped, bool(self.curved))
        if self.curved:
            self.form = self.form * (length / (2.0 * np.pi)) ** 2         # as strong as the other kind
        h = np.diff(s)
        self.mass = np.concatenate((h[:1], h[1:] + h[:-1], h[-1:])) * 0.5
        self.rows = rows[self.curved]
        free = np.zeros((n, len(inside)))
        free[inside, np.arange(len(inside))] = 1.0
        if self.curved:                                     # only what leaves the curvature at the ends alone
            held = self.rows[:, :n] @ free
            self.push = free @ np.linalg.pinv(held)
            free = free @ np.linalg.svd(held)[2][len(held):].T
        root = np.linalg.cholesky(free.T @ (free * self.mass[:, None]))
        basis = free @ np.linalg.inv(root).T
        self.stiff, turn = np.linalg.eigh(basis.T @ self.form[:n, :n] @ basis)
        self.modes = basis @ turn

    def force(self, x, slopes):
        """Gradient of the bending for lines ``x`` (n, m) with the ``slopes`` (2, m) at their ends."""
        return self.form[:self.count] @ np.vstack((x, slopes))

    def bent(self, x, slopes, bends):
        """``x`` moved so that the curvature at the G2 ends is ``bends`` (2, m)."""
        if not self.curved:
            return x
        return x + self.push @ (bends[self.curved] - self.rows @ np.vstack((x, slopes)))


def _pull(strength, length):
    """How much the original holds; ``strength`` below 1."""
    return (np.pi * 3.0 * strength / (1.0 - strength) / length) ** 4


def _corner(a, u, b, v):
    """Distances from ``a`` along ``u`` and from ``b`` along ``v`` to where the lines meet; None: they do not."""
    w, dot = b - a, u @ v
    size = 1.0 - dot * dot
    if size < 1e-4:
        return None, None
    s, t = (w @ u - dot * (w @ v)) / size, (dot * (w @ u) - w @ v) / size
    return (s, t) if s > 0.0 and t > 0.0 else (None, None)


def _speeds(line, ways):
    """How fast a curve leaves the ends of ``line`` in the directions ``ways`` (both into the line): as an arc has it,
    but not past the corner between them, that would bulge out of it."""
    chord = line[-1] - line[0]
    size = np.linalg.norm(chord)
    speeds = [size / max((1.0 + way @ _unit(c)) * 0.5, 0.35) for way, c in zip(ways, (chord, -chord))]
    for side, reach in enumerate(_corner(line[0], ways[0], line[-1], ways[1])):
        if reach is not None:
            speeds[side] = min(speeds[side], max(REACH * reach, size * 0.3))
    return speeds


def _ends(line, outside, joints, length):
    """(slopes, bends) at the ends of a line (n, 3): two (2, 3) arrays over a parameter of ``length``.
    ``outside``: per side None or (1 or 2, 3), the next vertices past the end."""
    ways, curves = [], []
    for side in (0, 1):
        end, near = line[-side], line[1 if side == 0 else -2]
        way, curve = _unit(near - end), np.zeros(3)
        if joints[side] != FREE:
            beyond = outside[side]
            way = _unit(end - beyond[0])
            if joints[side] == G2 and len(beyond) > 1:
                a, b = np.linalg.norm(end - beyond[0]), np.linalg.norm(beyond[0] - beyond[1])
                curve = (way - _unit(beyond[0] - beyond[1])) * 2.0 / max(a + b, 1e-12)
                way = _unit(way + curve * a * 0.5)
        ways.append(way)
        curves.append(curve)
    slopes, bends = np.zeros((2, 3)), np.zeros((2, 3))
    for side, speed in enumerate(_speeds(line, ways)):
        curve = curves[side] * speed
        curve *= min(1.0, 2.0 / max(np.linalg.norm(curve), 1e-12))         # a noisy neighbour
        slopes[side] = ways[side] * speed / length * (1.0 if side == 0 else -1.0)
        bends[side] = curve * speed / length ** 2
    return slopes, bends


def smooth_line(points, closed, outside, joints, strength, shares=None):
    """One loop (n, 3) smoothed; its ends stay. ``shares``: places of the vertices along it, else as they are now."""
    if strength >= 1.0:
        return points.copy()
    line = np.vstack((points, points[:1])) if closed else points
    own = along(line)
    shares = own if shares is None else shares
    if closed:                                              # an ellipse, and what the strength adds
        turn = 2.0 * np.pi * own[:-1]
        round_ = lambda t: np.stack((np.ones(len(t)), np.cos(t), np.sin(t)), axis=1)
        fit = np.linalg.lstsq(round_(turn), points, rcond=None)[0]
        ring = round_(2.0 * np.pi * shares[:-1]) @ fit
        if strength <= 0.0:
            return ring
        rest = Spline(own[:-1], points - round_(turn) @ fit, closed=True)
        waves = np.fft.rfft(rest.at(np.arange(256) / 256.0), axis=0)
        k = np.arange(len(waves), dtype=float)
        hold = (3.0 * strength / (1.0 - strength)) ** 4
        waves *= np.where(k < 2, 1.0, hold / (hold + k ** 4))[:, None]
        return ring + Spline(np.arange(256) / 256.0, np.fft.irfft(waves, 256, axis=0), closed=True).at(shares[:-1])
    if len(points) < 3:
        return points.copy()
    length = max(np.linalg.norm(np.diff(line, axis=0), axis=1).sum(), 1e-12)
    joints = [FREE if o is None else joint for o, joint in zip(outside, joints)]
    axis = _Axis(shares * length, joints)
    slopes, bends = _ends(points, outside, joints, length)
    x = axis.bent(points, slopes, bends)
    pull = _pull(strength, length)
    force = axis.modes.T @ (axis.force(x, slopes) + pull * axis.mass[:, None] * (x - points))
    x = x - axis.modes @ (force / (axis.stiff + pull)[:, None])
    joint = [(slopes[side] * length, None) if axis.clamped[side] else None for side in (0, 1)]
    out = Spline(shares, x, *joint).spread(shares)
    out[0], out[-1] = points[0], points[-1]
    return out


# --- sheets -------------------------------------------------------------------------------------

class Sheet:
    """A grid of vertices. Axis 1 runs along the rows, axis 0 across them; a loop is one row.
    ``outside[axis][side]``: None or (lines, 1 or 2, 3), the vertices the lines of that axis go on to."""

    def __init__(self, verts, points, closed=(False, False), outside=None):
        self.verts, self.original = np.asarray(verts, int), np.asarray(points, float)
        self.closed = tuple(closed)
        self.outside = outside or [[None, None], [None, None]]
        self.shares = [None, None]
        for axis in (0, 1):
            if self.original.shape[axis] > 1:
                self._measure(axis)

    def _measure(self, axis):
        lines = self.lines(self.original, axis)
        if self.closed[axis]:
            lines = np.concatenate((lines, lines[:, :1]), axis=1)
        steps = np.linalg.norm(np.diff(lines, axis=1), axis=2)
        steps = (steps / np.maximum(steps.sum(axis=1, keepdims=True), 1e-12)).mean(axis=0)
        steps = np.maximum(steps, 1e-6)
        self.shares[axis] = np.concatenate(((0.0,), np.cumsum(steps / steps.sum())))
        self.shares[axis][-1] = 1.0

    @staticmethod
    def lines(grid, axis):
        """(lines, vertices, 3) along ``axis``."""
        return grid if axis == 1 else grid.transpose(1, 0, 2)

    def knots(self, axis):
        """Parameter of every vertex along ``axis``."""
        return self.shares[axis][:-1] if self.closed[axis] else self.shares[axis]

    def turn(self, axis):
        """How much the lines along ``axis`` turn, in degrees (the mean)."""
        turns = []
        if self.closed[axis]:
            return 0.0
        for k, line in enumerate(self.lines(self.original, axis)):
            near = [None if o is None else o[k][:1] for o in self.outside[axis]]
            whole = np.vstack([p for p in (near[0], line, near[1]) if p is not None])
            steps = _unit(np.diff(whole, axis=0))
            cross = np.cross(steps[:-1], steps[1:])
            normal = _unit(cross.sum(axis=0))
            turns.append(np.degrees(np.arctan2(cross @ normal, (steps[:-1] * steps[1:]).sum(axis=1)).sum()))
        return float(np.mean(turns))

    def smooth(self, axis, joints, strength):
        """The grid with its lines along ``axis`` smoothed. ``joints``: at their starts and at their ends."""
        out = self.original.copy()
        target = self.lines(out, axis)
        for k, line in enumerate(self.lines(self.original, axis)):
            near = [None if o is None else o[k] for o in self.outside[axis]]
            target[k] = smooth_line(line, self.closed[axis], near, joints, strength, self.shares[axis])
        return out

    def straight(self, axis):
        """Straight lines along ``axis``."""
        out = self.original.copy()
        if not self.closed[axis]:
            lines, t = self.lines(out, axis), self.shares[axis][None, :, None]
            lines[:] = lines[:, :1] * (1.0 - t) + lines[:, -1:] * t
        return out


class Track:
    """Control points on one line of a sheet: how far each is pulled off the smooth line."""

    def __init__(self, sheet, axis, index):
        self.sheet, self.axis, self.index = sheet, axis, index
        self.closed = sheet.closed[axis]
        self.base = None                                    # Spline of the smooth line, set by the tool
        self.set(np.array((0.0, 0.25, 0.5, 0.75) if self.closed else (0.5,)))

    def set(self, knots, offsets=None):
        self.knots = np.array(knots, float)
        self.offsets = np.zeros((len(self.knots), 3)) if offsets is None else np.array(offsets, float)

    def pull(self, joints):
        """Spline of the offsets: nothing at the ends, where a joint holds the direction too. ``joints`` of its axis."""
        if self.closed:
            return Spline(self.knots, self.offsets, closed=True)
        zero = np.zeros(3)
        ends = [{G1: (zero, None), G2: (zero, zero)}.get(joint) for joint in joints]
        return Spline(np.concatenate(((0.0,), self.knots, (1.0,))), np.vstack((zero, self.offsets, zero)), *ends)

    def place(self, knots, joints):
        """Other control points, the pull as it is."""
        self.set(knots, self.pull(joints).at(knots) if self.offsets.any() else None)


class Loop:
    """A loop as selected: vertices, positions, and the vertices it goes on to at both ends (nearest first)."""

    def __init__(self, verts, points, closed, outside=(None, None)):
        self.verts, self.original, self.closed = list(verts), np.asarray(points, float), closed
        self.outside = [None if o is None else np.asarray(o, float) for o in outside]

    def flip(self):
        self.verts.reverse()
        self.original = self.original[::-1].copy()
        self.outside.reverse()

    def turn(self, first):
        """A closed loop starts at another vertex."""
        self.verts = self.verts[first:] + self.verts[:first]
        self.original = np.roll(self.original, -first, axis=0)

    def on_original(self, u):
        line = np.vstack((self.original, self.original[:1])) if self.closed else self.original
        return np.stack([np.interp(u, along(line), line[:, axis]) for axis in range(3)], axis=1)

    def sheet(self):
        return Sheet([self.verts], self.original[None], (False, self.closed),
                     [[None, None], [None if o is None else o[None] for o in self.outside]])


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
        outside = [None, None] if closed else [_beyond(verts[0], edges[0], taken, matrix), _beyond(verts[-1], edges[-1], taken, matrix)]
        loops.append(Loop([v.index for v in verts], [tuple(matrix @ v.co) for v in verts], closed, outside))
    if not loops:
        raise SelectionError("A loop needs at least two edges")
    return loops


def _across(face, p, q, faces):
    """(face, r, s) on the other side of the edge p-q: r next to p, s next to q. None: not selected."""
    edge = next(e for e in face.edges if p in e.verts and q in e.verts)
    others = [f for f in edge.link_faces if f in faces and f is not face]
    if not others:
        return None
    if len(others) > 1:
        raise SelectionError("More than two selected faces share an edge")
    other = others[0]
    corners = list(other.verts)
    r, s = (next(v for v in corners if v not in (p, q) and any(v in e.verts for e in end.link_edges if e in other.edges))
            for end in (p, q))
    return other, r, s


def find_patch(bm, matrix):
    """Sheet of the selected faces: a rectangle of quads, or a closed belt of them."""
    faces = {f for f in bm.faces if f.select and not f.hide}
    if any(len(f.verts) != 4 for f in faces):
        raise SelectionError("The patch must be made of quads")
    shape_error = SelectionError("The patch must be one rectangle of quads: rows of the same length, no holes")
    first = next(iter(faces))
    a, b, c, d = first.verts
    cells, places, queue, periods = {(0, 0): (a, b, c, d)}, {first: (0, 0)}, [((0, 0), first)], set()
    while queue:                                            # a-b is the lower edge of a cell, d-c the upper one
        (i, j), face = queue.pop(0)
        a, b, c, d = cells[i, j]
        for step, p, q in (((1, 0), d, c), ((-1, 0), a, b), ((0, 1), b, c), ((0, -1), a, d)):
            found = _across(face, p, q, faces)
            if found is None:
                continue
            other, r, s = found
            place = i + step[0], j + step[1]
            if other in places:
                if places[other] != place:
                    periods.add((abs(places[other][0] - place[0]), abs(places[other][1] - place[1])))
                continue
            if place in cells:
                raise shape_error
            places[other] = place
            cells[place] = {(1, 0): (p, q, s, r), (-1, 0): (r, s, q, p), (0, 1): (p, r, s, q), (0, -1): (r, p, q, s)}[step]
            queue.append((place, other))
    if len(places) != len(faces):
        raise SelectionError("Select one patch of faces at a time")
    if len(periods) > 1 or any(min(p) != 0 or max(p) < 3 for p in periods):
        raise shape_error
    period = next(iter(periods), (0, 0))
    closed = period[0] > 0, period[1] > 0
    low = [0 if closed[k] else min(place[k] for place in cells) for k in (0, 1)]
    wrap = lambda k, value: value % period[k] if closed[k] else value - low[k]
    grid = {}
    for (i, j), corners in cells.items():
        for (di, dj), vert in zip(((0, 0), (0, 1), (1, 1), (1, 0)), corners):
            if grid.setdefault((wrap(0, i + di), wrap(1, j + dj)), vert) is not vert:
                raise shape_error
    rows, columns = (max(place[k] for place in grid) + 1 for k in (0, 1))
    if len(grid) != rows * columns or len(set(grid.values())) != len(grid) \
            or len(faces) != (rows - (not closed[0])) * (columns - (not closed[1])):
        raise shape_error
    verts = [[grid[i, j] for j in range(columns)] for i in range(rows)]
    taken = {e for f in faces for e in f.edges}
    outside = [[None, None], [None, None]]
    for axis in (0, 1):
        lines = verts if axis == 1 else [list(column) for column in zip(*verts)]
        for side in (0, 1):
            if closed[axis]:
                continue
            beyond = [_beyond(line[-side], next(e for e in line[-side].link_edges if line[1 if side == 0 else -2] in e.verts),
                              taken, matrix) for line in lines]
            outside[axis][side] = _side(beyond, [tuple(matrix @ line[-side].co) for line in lines])
    points = [[tuple(matrix @ v.co) for v in row] for row in verts]
    return Sheet([[v.index for v in row] for row in verts], points, closed, outside)


def _beyond(vert, edge, taken, matrix):
    """The next one or two vertices a line goes on to past ``vert``, or None."""
    points = []
    for _ in range(2):
        edge = _goes_on(vert, edge, taken)
        if edge is None:
            break
        vert = edge.other_vert(vert)
        points.append(tuple(matrix @ vert.co))
    return points or None


def _side(beyond, ends):
    """One array for the side of a patch, or None: most lines end there. A single one that does (a pole) goes on
    as the nearest that has a neighbour. ``ends``: where the lines end."""
    known = [k for k, points in enumerate(beyond) if points]
    if len(known) * 2 < len(beyond) or not known:
        return None
    depth, ends = min(len(beyond[k]) for k in known), np.array(ends, float)
    out = []
    for k in range(len(beyond)):
        near = min(known, key=lambda other: abs(other - k))
        out.append(np.array(beyond[near][:depth], float) + ends[k] - ends[near])
    return np.array(out)
