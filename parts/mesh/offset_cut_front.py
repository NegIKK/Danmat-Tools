"""Offset Cut: how the points beside a run of edges move inside one face, in the plane of the face (numpy, no bpy).

Every edge moves inwards at speed 1 and its points follow. Where an edge shrinks to nothing its two points become one,
which goes on as the corner of the edges that are left. A point that meets the outline or another part of the cut stays there,
the others go on. ``run_front`` gives every point its way as [(distance, place, the points it is one with)]; after the last one it stands.
"""

import numpy as np

FREE, PERP, RAIL = range(3)
FOLDED = 0.005                         # 1 + cos between two normals: the edges have met


class Node:
    """A point of the cut. ``end``: the distance where a rail ends. ``way``: speed on a rail or across the edge."""

    def __init__(self, place, kind=FREE, way=None, end=np.inf):
        self.place, self.kind, self.end = np.asarray(place, float), kind, end
        self.anchor = self.place
        self.way = np.zeros(2) if way is None else np.asarray(way, float)
        self.blocked = None                                # where a rail had to stop before its end
        self.members, self.joined = [], {}                 # points it stands for; since when, those that came later

    def stop(self):
        self.way = np.zeros(2)

    @property
    def moving(self):
        return bool(self.way.any())


def cross(a, b):
    return a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]


def _corner(before, after):
    total = 1.0 + before @ after
    return (before + after) / total if total > FOLDED else np.zeros(2)


def _crossings(p, v, count, corners, anchors, eps):
    """When a point (of the cut, then of the outline) comes onto a side it is not an end of: [(time, point, (end, end))].
    ``anchors``: {point: where the edge that joins it to the loop starts}, these edges are sides too."""
    start, stop = np.arange(count), (np.arange(count) + 1) % len(p)
    start = np.concatenate((start, np.array(list(anchors), int)))
    stop = np.concatenate((stop, np.arange(len(anchors)) + len(p) + len(corners)))
    corners = np.concatenate((corners, np.array(list(anchors.values()), float).reshape(-1, 2)))
    points, speeds = np.concatenate((p, corners)), np.concatenate((v, np.zeros_like(corners)))
    a, da = points[:, None] - points[start], speeds[:, None] - speeds[start]
    b, db = (points[stop] - points[start])[None], (speeds[stop] - speeds[start])[None]
    zero, one, two = cross(b, a), cross(b, da) + cross(db, a), cross(db, da)          # the side of the line it is on
    free = np.ones(zero.shape, bool)
    free[start, np.arange(len(start))] = free[stop, np.arange(len(start))] = False
    free &= abs(zero) > eps * np.linalg.norm(b, axis=2)    # already on it: they stand together
    out = []
    with np.errstate(divide='ignore', invalid='ignore'):
        root = np.sqrt(one * one - 4 * two * zero)
        half = -0.5 * (one + np.where(one >= 0, root, -root))
        for t in (half / two, zero / half):
            good = free & (t > 0) & (t < np.inf)
            for i, s in zip(*np.nonzero(good)):
                line, at = b[0, s] + db[0, s] * t[i, s], a[i, s] + da[i, s] * t[i, s]
                length = np.linalg.norm(line)
                if length > eps and -eps <= at @ line / length <= length + eps:
                    out.append((float(t[i, s]), int(i), (int(start[s]), int(stop[s]))))
    return out


def run_front(nodes, closed, walls=(), halved=(), convex=False, cuts=()):
    """``nodes`` in the order of the face (counter-clockwise), ``walls``: other edges [(a, b)] of the outline, ``halved``: which
    of them another cut leaves from, so that they meet half way. ``cuts``: other cuts [(a, b)] in this face, where they end up."""
    count = len(nodes)
    places = np.array([n.place for n in nodes])
    size = float(np.ptp(places, axis=0).max())
    if len(walls):
        size = max(size, float(np.ptp(np.asarray(walls).reshape(-1, 2), axis=0).max()))
    eps = max(size * 1e-6, 1e-12)
    along = np.roll(places, -1, axis=0) - places
    along /= np.maximum(np.linalg.norm(along, axis=1), 1e-12)[:, None]
    normals = np.stack((-along[:, 1], along[:, 0]), axis=1)
    ways = [[(0.0, n.place.copy(), [k])] for k, n in enumerate(nodes)]
    for k, node in enumerate(nodes):
        node.members = [k]
        node.before, node.after = (k - 1) % count, k
        if node.kind == FREE:
            node.way = _corner(normals[k - 1], normals[k])
    if not closed:
        nodes[0].before = nodes[-1].after = None
    ring = list(nodes)
    walls = np.asarray(walls, float).reshape(-1, 2, 2)
    share = np.where(np.asarray(halved, bool), 0.5, 1.0) if len(walls) else np.ones(0)
    corners = walls[:-1, 1]                                # of the outline, without the ends of the run
    if len(cuts):
        walls, share = np.concatenate((walls, cuts)), np.concatenate((share, np.ones(len(cuts))))
    own = {id(n): [bool(np.linalg.norm(w - n.place, axis=1).min() < eps) for w in walls] for n in nodes if n.kind == PERP}
    now, dead = 0.0, set()

    def note(node):
        for k in node.members:
            if now - ways[k][-1][0] > 1e-12 or np.linalg.norm(ways[k][-1][1] - node.place) > eps:
                ways[k].append((now, node.place.copy(), node.members))
            else:
                ways[k][-1] = (ways[k][-1][0], node.place.copy(), node.members)

    for _ in range(count * 6 + 20):
        if not any(n.moving for n in ring):
            break
        p, v = np.array([n.place for n in ring]), np.array([n.way for n in ring])
        sides = [n.after for n in ring if n.after is not None]                    # sides[i]: the edge from ring[i]
        shrinks, hits, ends = [], [], []
        for i, k in enumerate(sides):
            j = (i + 1) % len(ring)
            if k in dead:
                continue
            length, change = (p[j] - p[i]) @ along[k], (v[j] - v[i]) @ along[k]
            if change < -1e-9:
                shrinks.append((max(length / -change, 0.0), i))
        for i, node in enumerate(ring):
            if node.kind == RAIL and node.moving:
                ends.append((max(node.end - now, 0.0), i))
        inside = [i for i, n in enumerate(ring) if n.kind != RAIL and n.moving]
        if inside and len(walls):
            q, w = p[inside][:, None], v[inside][:, None]
            a, line = walls[None, :, 0], (walls[:, 1] - walls[:, 0])[None]
            down = cross(w, line)
            with np.errstate(divide='ignore', invalid='ignore'):
                t, u = cross(a - q, line) / down, cross(a - q, w) / down
            good = (abs(down) > 1e-12) & (t > -eps) & (u > -1e-6) & (u < 1 + 1e-6)
            for row, i in enumerate(inside):
                if id(ring[i]) in own:
                    good[row] &= ~np.array(own[id(ring[i])])
            # half way of the whole way: what is behind counts too
            t = np.where(good, t * share - now * (1 - share), np.inf)
            for row, i in enumerate(inside):
                if t[row].min() < np.inf:
                    hits.append((max(float(t[row].min()), 0.0), i, None))
        if not convex or any(n.kind == FREE and not n.moving for n in ring):
            hits += _crossings(p, v, len(sides), corners, {i: n.anchor for i, n in enumerate(ring) if n.kind == PERP}, eps)
        events = [e[0] for e in shrinks + ends + hits]
        if not events:
            for node in ring:
                if node.kind != RAIL:
                    node.stop()
            break
        step = min(events)
        now += step
        for node in ring:
            if node.moving:
                node.place = node.place + node.way * step
        for t, i in ends:
            if t <= step + eps:
                ring[i].stop()
                note(ring[i])
        merges = []
        for t, i in shrinks:
            if t <= step + eps:
                a, b = ring[i], ring[(i + 1) % len(ring)]
                if np.linalg.norm(a.place - b.place) < eps * 4 and not (a.kind == RAIL and b.kind == RAIL):
                    merges.append(sides[i])
                else:                                      # one of them stands: it cannot be passed
                    dead.add(sides[i])
                    for node in (a, b):
                        if node.kind != RAIL and node.moving:
                            node.stop()
                            note(node)
        for t, i, s in hits:
            if t <= step + eps:
                met = [] if s is None else [ring[k] for k in s if k < len(ring)]
                for node in met + ([ring[i]] if i < len(ring) else []):
                    if node.moving:
                        node.stop()
                        note(node)
                        if node.kind == RAIL:
                            node.end = node.blocked = now
        for k in merges:
            if closed and len(ring) <= 2:
                break
            i = next(i for i, node in enumerate(ring) if node.after == k)
            j = (i + 1) % len(ring)
            a, b = ring[i], ring[j]
            keep, gone = (b, a) if b.kind > a.kind else (a, b)
            still = not (a.moving and b.moving)
            keep.members = keep.members + gone.members
            keep.joined.update({k: now for k in gone.members})
            note(keep)                                     # the place where they met
            keep.before, keep.after = a.before, b.after
            ring[i] = keep
            del ring[j]
            if keep.kind == FREE:
                keep.way = np.zeros(2) if still else _corner(normals[keep.before], normals[keep.after])
        if closed and len(ring) <= 2:
            if len(ring) == 2 and np.linalg.norm(ring[0].place - ring[1].place) < eps * 4:
                ring[0].members = ring[0].members + ring[1].members
                del ring[1]
            for node in ring:
                node.stop()
                note(node)
    return ways
