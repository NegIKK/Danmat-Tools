"""Offset Cut: where a cut beside the selected edges goes, and the cut itself. No drawing, no events.

- a *half* is a selected edge with one of its faces; halves that follow each other around the vertices make a
  *side* of the selection. A loop has two sides, one on the border of the mesh has one;
- a *point* of the cut leaves a vertex of the loop: along the edge that is there (a rail), or, in a corner of a face
  without one, into the face. Then a new edge joins the two;
- ``Plan`` is the cut of the chosen sides at any width s from 0 to 1. Even: the same distance from the edges everywhere,
  s = 1 is where the last point has stopped. Percent: the same share of every rail. Every point has its own way: points
  of an edge that shrinks to nothing go on as one, a point that runs into geometry stays there (``offset_cut_front``);
- the cut is made as if all points were apart, then points that are at the same place are welded.

Vertices and faces are kept by number: a plan outlives the bmesh it was read from, as long as the mesh is not changed.
Lengths are in world space. UVs: an edge is split with linear UVs and new corners inside a face are interpolated, the
corners that were there are not touched.
"""

import math

import bmesh
import numpy as np
from mathutils import Matrix, Vector

from . import offset_cut_front as front

SAME = 3e-5                            # of the size of a face: points this near are one
FLAT_END = math.radians(150)           # an end whose rail runs on along the loop gets its own edge instead
SHARP = math.radians(225)              # around an outer corner from here on the cut turns with a corner of its own
STEEPEST = 0.05                        # sin of the angle of a rail that hardly leaves the loop


class SelectionError(Exception):
    """The selection cannot be used; the text is for the user."""


class Point:
    """``vert`` + ``direction`` * ``rate`` * distance, not further than ``limit``. Between two edges of one face the
    way comes from the front instead."""

    def __init__(self, vert, start, direction, rate, limit, other=None):
        self.vert, self.start, self.direction, self.rate, self.limit = vert, start, direction, rate, limit
        self.other = other                                 # the far vertex of the rail, None: inside a face
        self.joined = True                                 # has an edge to ``vert``


class Side:
    def __init__(self, group):
        self.group = group                                 # number of the connected set of edges
        self.points = {}                                   # {key: Point}, key = (vert, other) or (vert, None, face)
        self.runs = []                                     # (face, [verts], [keys], closed, Frame): beside selected edges
        self.corners = []                                  # (face, vert, key, key, key of the point between or None): around a vertex
        self.inward = Vector()                             # mean direction away from the edges
        self.growth = 0.0                                  # how the length changes on the way


class Frame:
    """The plane of a face, its outline from the first vertex of a run on."""

    def __init__(self, places, normal, chosen):
        self.origin, self.normal, self.chosen = np.array(places[0]), np.array(normal), chosen
        longest = max((b - a for a, b in zip(places, places[1:])), key=lambda e: e.length_squared)
        x = np.array(longest) - self.normal * np.dot(longest, self.normal)
        self.x = x / max(np.linalg.norm(x), 1e-12)
        self.y = np.cross(self.normal, self.x)
        away = np.array(places, float) - self.origin
        self.outline = self.flat(away)
        self.heights = away @ self.normal
        line = np.roll(self.outline, -1, axis=0) - self.outline
        self.convex = bool((front.cross(line, np.roll(line, -1, axis=0)) >= -1e-9).all())

    def flat(self, vectors):
        return np.stack((vectors @ self.x, vectors @ self.y), axis=-1)

    def place(self, flat, height):
        return self.origin + self.x * flat[0] + self.y * flat[1] + self.normal * height


class _Reader:
    def __init__(self, bm, matrix):
        bm.verts.ensure_lookup_table()
        bm.verts.index_update()
        bm.edges.index_update()
        bm.faces.index_update()
        self.matrix = matrix
        self.places, self.normals = {}, {}
        self.chosen = _chosen_edges(bm)
        if not self.chosen:
            raise SelectionError("Select edges first")
        self.halves = [(edge, face) for edge in bm.edges if edge in self.chosen for face in edge.link_faces if not face.hide]
        if not self.halves:
            raise SelectionError("The selected edges have no visible faces beside them")

    def at(self, vert):
        if vert.index not in self.places:
            self.places[vert.index] = self.matrix @ vert.co
        return self.places[vert.index]

    def normal(self, face):
        if face.index not in self.normals:
            points = [self.at(v) for v in face.verts]
            total = Vector()
            for a, b in zip(points[1:], points[2:]):
                total += (a - points[0]).cross(b - points[0])
            self.normals[face.index] = total.normalized()
        return self.normals[face.index]

    def corner(self, face, vert):
        """(angle inside the face, direction to the next vertex, to the previous one, axis of the turn between them)."""
        loop = next(l for l in face.loops if l.vert is vert)
        ahead = (self.at(loop.link_loop_next.vert) - self.at(vert)).normalized()
        back = (self.at(loop.link_loop_prev.vert) - self.at(vert)).normalized()
        axis, normal = ahead.cross(back), self.normal(face)
        angle = math.atan2(axis.length, ahead.dot(back))
        if axis.dot(normal) < 0:
            angle, axis = 2 * math.pi - angle, -axis
        return angle, ahead, back, axis.normalized() if axis.length > 0.1 else normal

    def fan(self, edge, face, vert):
        """From a half around a vertex: ([(rail, angle to it)], [faces], whole angle, the half it ends at or None)."""
        rails, faces, angle = [], [face], 0.0
        while True:
            angle += self.corner(face, vert)[0]
            ahead = next(e for e in face.edges if e is not edge and vert in e.verts)
            if ahead in self.chosen:
                return rails, faces, angle, (ahead, face)
            rails.append((ahead, angle))
            beyond = [f for f in ahead.link_faces if f is not face and not f.hide]
            if len(ahead.link_faces) != 2 or not beyond or beyond[0] in faces:
                return rails, faces, angle, None
            edge, face = ahead, beyond[0]
            faces.append(face)

    def room(self, face, vert, direction):
        """How far a point inside a face can go."""
        origin, across = self.at(vert), self.normal(face).cross(direction)
        best = math.inf
        for edge in face.edges:
            if vert in edge.verts:
                continue
            a, b = (self.at(v) - origin for v in edge.verts)
            ya, yb = a.dot(across), b.dot(across)
            if (ya > 1e-9) == (yb > 1e-9):
                continue
            x = (a + (b - a) * (ya / (ya - yb))).dot(direction)
            if x > 1e-9:
                best = min(best, x * (0.5 if edge in self.chosen else 1.0))
        return best if best < math.inf else 0.0


def _chosen_edges(bm):
    """Selected edges; in face mode the border of the selected faces."""
    edges = {e for e in bm.edges if e.select and not e.hide}
    if bm.select_mode == {'FACE'}:
        edges = {e for e in edges if sum(f.select for f in e.link_faces) == 1}
    return edges


def _rate(angle, whole):
    """Way along a rail for one unit away from the edges. ``whole``: angle between the two edges, None at an end."""
    if whole is None:
        return 1.0 / max(math.sin(angle), STEEPEST)
    rates = [1.0 / max(math.sin(a), STEEPEST) for a in (angle, whole - angle) if 1e-4 < a < math.pi - 1e-4]
    if not rates:
        return 1.0
    return max(rates) if whole < math.pi else min(rates)


def find_sides(bm, matrix):
    """All sides of the selected edges, always in the same order for the same mesh."""
    reader = _Reader(bm, matrix)
    parent = {half: half for half in reader.halves}

    def root(half):
        while parent[half] is not half:
            half = parent[half]
        return half

    fans = {}
    for edge, face in reader.halves:
        for vert in edge.verts:
            fan = fans[edge, face, vert] = reader.fan(edge, face, vert)
            end = fan[3]
            if end is not None and end[0] is not edge:
                parent[root(parent[edge, face])] = root(parent[end])

    groups, sides = _groups(reader.chosen), {}
    for half in reader.halves:
        sides.setdefault(root(half), Side(groups[half[0]]))
    for edge, face in reader.halves:
        side = sides[root((edge, face))]
        for vert in edge.verts:
            _read_corner(reader, side, edge, face, vert, fans[edge, face, vert])
    done = set()
    for edge, face in reader.halves:
        if (edge, face) not in done:
            _read_run(reader, sides[root((edge, face))], edge, face, done)
    out = list(sides.values())
    for side in out:
        _measure(reader, side)
    return out


def _groups(edges):
    """{edge: number of its connected set}."""
    out, count = {}, 0
    for first in sorted(edges, key=lambda e: e.index):
        if first in out:
            continue
        stack = [first]
        out[first] = count
        while stack:
            for vert in stack.pop().verts:
                for other in vert.link_edges:
                    if other in edges and other not in out:
                        out[other] = count
                        stack.append(other)
        count += 1
    return out


def _rail_key(vert, rail):
    return vert.index, rail.other_vert(vert).index


def _read_corner(reader, side, edge, face, vert, fan):
    """The points that leave ``vert`` on this side."""
    rails, faces, whole, end = fan
    start = reader.at(vert)

    def add_rail(rail, rate):
        other = rail.other_vert(vert)
        way = reader.at(other) - start
        side.points[_rail_key(vert, rail)] = Point(vert.index, start, way.normalized(), rate, way.length, other.index)

    def add_inside(direction, rate):
        side.points[vert.index, None, face.index] = Point(vert.index, start, direction, rate, 0.0)

    if end is None or end[0] is edge:                      # the loop ends here
        rail, angle = rails[0]
        if angle < FLAT_END:
            add_rail(rail, _rate(angle, None))
        else:
            _angle, ahead, back, axis = reader.corner(face, vert)
            leaves = next(l for l in face.loops if l.vert is vert).edge is edge
            add_inside(Matrix.Rotation(math.pi / 2 if leaves else -math.pi / 2, 3, axis) @ (ahead if leaves else back), 1.0)
    elif not rails:                                        # both edges are in one face
        angle, ahead, _back, axis = reader.corner(face, vert)
        add_inside(Matrix.Rotation(angle / 2, 3, axis) @ ahead, 1.0 / max(math.sin(angle / 2), STEEPEST))
    elif _rail_key(vert, rails[0][0]) not in side.points:   # not read yet from the other edge
        for rail, angle in rails:
            add_rail(rail, _rate(angle, whole))
        middle = whole / 2
        for (a, start_angle), (b, end_angle), between in zip(rails, rails[1:], faces[1:]):
            tip = None
            if whole > SHARP and start_angle + 0.1 < middle < end_angle - 0.1:
                _angle, ahead, back, axis = reader.corner(between, vert)
                from_ahead = next(l for l in between.loops if l.vert is vert).edge is a
                turn = middle - start_angle if from_ahead else start_angle - middle
                tip = vert.index, None, between.index
                direction = Matrix.Rotation(turn, 3, axis) @ (ahead if from_ahead else back)
                side.points[tip] = point = Point(vert.index, start, direction, 1.0 / max(math.sin(middle), 0.5), reader.room(between, vert, direction))
                point.joined = False
            side.corners.append((between.index, vert.index, _rail_key(vert, a), _rail_key(vert, b), tip))


def _read_run(reader, side, edge, face, done):
    """Selected edges that follow each other in one face."""
    loop = first = next(l for l in face.loops if l.edge is edge)
    while loop.link_loop_prev.edge in reader.chosen and loop.link_loop_prev is not first:
        loop = loop.link_loop_prev
    closed = loop.link_loop_prev.edge in reader.chosen
    before, verts = loop.link_loop_prev.edge, [loop.vert]
    begin = loop
    while loop.edge in reader.chosen:
        done.add((loop.edge, face))
        loop = loop.link_loop_next
        if loop is begin:
            break
        verts.append(loop.vert)
    keys = [(v.index, None, face.index) for v in verts]
    if not closed:
        for k, rail in ((0, before), (-1, loop.edge)):
            if keys[k] not in side.points:
                keys[k] = _rail_key(verts[k], rail)
    loops = [begin]
    while loops[-1].link_loop_next is not begin:
        loops.append(loops[-1].link_loop_next)
    frame = Frame([reader.at(l.vert) for l in loops], reader.normal(face), [l.edge in reader.chosen for l in loops])
    side.runs.append((face.index, [v.index for v in verts], keys, closed, frame))


def _pairs(run):
    _face, _verts, keys, closed, _frame = run
    pairs = list(zip(keys, keys[1:]))
    return pairs + [(keys[-1], keys[0])] if closed else pairs


def _measure(reader, side):
    total, inward = 0.0, Vector()
    for run in side.runs:
        for a, b in _pairs(run):
            a, b = side.points[a], side.points[b]
            along = b.start - a.start
            length = along.length
            if length < 1e-12:
                continue
            along /= length
            way = (a.direction * a.rate + b.direction * b.rate) * 0.5
            inward += (way - along * way.dot(along)) * length
            side.growth += (b.direction * b.rate - a.direction * a.rate).dot(along)
            total += length
    side.inward = inward / total if total else inward


def matching(sides, number):
    """Side ``number`` and, for every other set of edges, the side that goes the same way: numbers."""
    wanted, chosen = sides[number], [number]
    for group in sorted({side.group for side in sides} - {wanted.group}):
        options = [k for k, side in enumerate(sides) if side.group == group]
        if wanted.inward.length > 0.3 and max(sides[k].inward.length for k in options) > 0.3:
            chosen.append(max(options, key=lambda k: sides[k].inward.dot(wanted.inward)))
        else:                                              # rings: all to the inside or all to the outside
            sign = 1.0 if wanted.growth >= 0 else -1.0
            chosen.append(max(options, key=lambda k: sides[k].growth * sign))
    return tuple(sorted(chosen))


def flipped(sides, numbers):
    """The other side of every set of edges that has one."""
    out = []
    for number in numbers:
        group = [k for k, side in enumerate(sides) if side.group == sides[number].group]
        out.append(group[(group.index(number) + 1) % len(group)])
    return tuple(sorted(out))


class Plan:
    """The cut of the sides ``numbers``."""

    def __init__(self, sides, numbers, percent=False):
        self.numbers, self.percent = tuple(numbers), percent
        self.sides = [sides[k] for k in self.numbers]
        points = {key: point for side in self.sides for key, point in side.points.items()}
        # the tip of a corner needs the face for itself
        busy = [run[0] for side in self.sides for run in side.runs] + [corner[0] for side in self.sides for corner in side.corners]
        self.corners = []
        for side in self.sides:
            for face, vert, a, b, tip in side.corners:
                if tip is not None and busy.count(face) > 1:
                    points.pop(tip)
                    tip = None
                self.corners.append((face, vert, a, b, tip))
        self.keys = list(points)
        self.number = {key: k for k, key in enumerate(self.keys)}
        self.points = list(points.values())
        self.ends = {}                                     # {key: distance where a rail or a tip ends}
        for key, point in points.items():
            if point.other is None and point.joined:
                continue
            opposite = points.get((point.other, point.vert)) if point.other is not None else None
            self.ends[key] = point.limit / (point.rate + (opposite.rate if opposite else 0.0))      # cut from both ends: they meet
        ways = self._ways(points, lambda key: points[key].rate)
        self.room = max((way[-1][0] for way in ways.values()), default=0.0)
        if percent and self.room > 1e-12:
            shares = {key: 0.5 if (key[1], key[0]) in points else 1.0 for key in points}
            room, self.ends = self.room, {key: self.room for key in self.ends}
            ways = self._ways(points, lambda key: points[key].limit * shares[key] / room)
        longest = max(len(way) for way in ways.values())
        scale = 1.0 / max(self.room, 1e-12)
        self.times = np.array([[t * scale for t, _p in way] + [np.inf] * (longest - len(way)) for way in map(ways.get, self.keys)])
        self.path = np.array([[p for _t, p in way] + [way[-1][1]] * (longest - len(way)) for way in map(ways.get, self.keys)], float)
        self.starts = self.path[:, 0]
        # segments of the cut: beside the selected edges (these also tell where the mouse is), around vertices
        self.beside, self.faces, self.owner = [], [], []
        for number, side in zip(self.numbers, self.sides):
            for run in side.runs:
                for a, b in _pairs(run):
                    self.beside.append((self.number[a], self.number[b]))
                    self.faces.append(run[0])
                    self.owner.append(number)
        self.around = [(self.number[a], self.number[b]) for _f, _v, *ends, tip in self.corners
                       for a, b in ([(ends[0], tip), (tip, ends[1])] if tip else [ends])]

    def _ways(self, points, rate):
        """{key: [(distance, place)]} of every point."""
        for _ in range(20):                                # a rail that is stopped in one face stops in the other too
            ways, blocked = self._run(points, rate)
            if not blocked:
                break
            self.ends.update(blocked)
        return ways

    def _run(self, points, rate):
        ways, blocked = {}, {}
        for key, end in self.ends.items():
            point = points[key]
            start = np.array(point.start)
            ways[key] = [(0.0, start), (end, start + np.array(point.direction) * rate(key) * end)]
        for side in self.sides:
            for face, _verts, keys, closed, frame in side.runs:
                if all(key in self.ends for key in keys):
                    continue
                nodes = []
                for k, key in enumerate(keys):
                    point, spot = points[key], frame.outline[k]
                    if key in self.ends:
                        nodes.append(front.Node(spot, front.RAIL, frame.flat(np.array(point.direction)) * rate(key), self.ends[key]))
                    elif not closed and k in (0, len(keys) - 1):
                        nodes.append(front.Node(spot, front.PERP, frame.flat(np.array(point.direction))))
                    else:
                        nodes.append(front.Node(spot))
                rest = [] if closed else range(len(keys) - 1, len(frame.outline))
                walls = [(frame.outline[k], frame.outline[(k + 1) % len(frame.outline)]) for k in rest]
                cuts = [[frame.flat(ways[key][-1][1] - frame.origin) for key in corner[2:4]] for corner in self.corners if corner[0] == face]
                found = front.run_front(nodes, closed, walls, [frame.chosen[k] for k in rest], frame.convex and closed, cuts)
                for k, key in enumerate(keys):
                    if key not in self.ends:
                        ways[key] = [(t, frame.place(p, frame.heights[one].mean())) for t, p, one in found[k]]
                self._join_rails(ways, nodes, keys)
                for key, node in zip(keys, nodes):
                    if node.blocked is not None and node.blocked < self.ends[key] - 1e-9:
                        blocked[key] = min(node.blocked, blocked.get(key, np.inf))
        return ways, blocked

    @staticmethod
    def _join_rails(ways, nodes, keys):
        """Points that went over to a rail are exactly on it, also where the face is not flat."""
        for node in nodes:
            if node.kind != front.RAIL or len(node.members) < 2:
                continue
            (_zero, start), (end, stop) = next(ways[keys[k]] for k in node.members if nodes[k] is node)
            for k in node.members:
                if nodes[k] is not node:
                    ways[keys[k]] = [(t, p if t < node.joined.get(k, 0.0) - 1e-12 else start + (stop - start) * min(t / max(end, 1e-12), 1.0))
                                     for t, p in ways[keys[k]]]

    def places(self, s):
        row = np.arange(len(self.times))
        after = np.minimum((self.times <= s).sum(axis=1), self.times.shape[1] - 1)
        before = np.maximum(after - 1, 0)
        t0, t1 = self.times[row, before], self.times[row, after]
        part = np.where(np.isfinite(t1) & (t1 > t0), (s - t0) / np.where(np.isfinite(t1) & (t1 > t0), t1 - t0, 1.0), 1.0)
        part = np.clip(part, 0.0, 1.0)[:, None]
        return self.path[row, before] * (1.0 - part) + self.path[row, after] * part

    def pieces(self, owner):
        """What the segments beside the edges of side ``owner`` pass over: (quads, [(s0, s1)], [last], [segment])."""
        quads, spans, last, segments = [], [], [], []
        rows = [k for k, number in enumerate(self.owner) if number == owner]
        cuts = {}
        for k in rows:
            i, j = self.beside[k]
            times = sorted({float(t) for t in (*self.times[i], *self.times[j]) if t <= 1.0} | {0.0})
            whole = np.linalg.norm(self.starts[j] - self.starts[i])
            for s in times:
                if s not in cuts:
                    cuts[s] = self.places(s)
            for s0, s1 in zip(times, times[1:]) if len(times) > 1 else [(0.0, 0.0)]:
                a, b, c, d = cuts[s0][i], cuts[s0][j], cuts[s1][j], cuts[s1][i]
                if s0 > 0 and np.linalg.norm(a - b) < whole * 1e-4:
                    break
                quads.append((a, b, c, d))
                spans.append((s0, s1))
                last.append(s1 == times[-1] and np.linalg.norm(c - d) > whole * 1e-4)
                segments.append(k)
        return np.array(quads), spans, last, segments

    def share(self, distance):
        """s of a distance from the edges."""
        return min(max(distance / self.room, 0.0), 1.0) if self.room > 1e-12 else 0.0

    # -- the cut ----------------------------------------------------------------------------------
    def cut(self, bm, matrix, s):
        """Make it in ``bm``, the mesh the sides were read from. Returns the edges of the cut."""
        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        verts, faces = list(bm.verts), list(bm.faces)
        inverse = matrix.inverted_safe()
        made, places = {}, self.places(s)

        def along(k):
            return float(np.linalg.norm(places[k] - self.starts[k])) / max(self.points[k].limit, 1e-12)

        for k, point in enumerate(self.points):
            if point.other is None:
                continue
            a, b = verts[point.vert], verts[point.other]
            opposite = made.get((point.other, point.vert))
            share = along(k)
            if opposite is not None:                       # the rail is shorter by the cut from its other end
                share /= max(1.0 - along(self.number[point.other, point.vert]), 1e-12)
                b = opposite
            made[self.keys[k]] = bmesh.utils.edge_split(bm.edges.get((a, b)), a, min(share, 1.0))[1]
        parts, out = {}, []

        def find(face, needed):
            return next(f for f in parts.setdefault(face, [faces[face]]) if needed <= set(f.verts))

        def split(face, needed, a, b):
            whole = find(face, needed)
            new, _loop = bmesh.utils.face_split(whole, a, b)
            parts[face].append(new)
            out.append((a, b))

        def add(key, whole):
            made[key] = vert = bm.verts.new(inverse @ Vector(places[self.number[key]]))
            vert.copy_from_face_interp(whole)

        def rebuild(face, whole, polygons):
            corners = {loop.vert: loop for loop in whole.loops}
            for polygon in polygons:
                new = bm.faces.new(polygon, whole)
                for loop in new.loops:
                    if loop.vert in corners:
                        loop.copy_from(corners[loop.vert])
                    else:
                        loop.copy_from_face_interp(whole, False, False)
                parts[face].append(new)
            parts[face].remove(whole)
            bm.faces.remove(whole)

        for side in self.sides:
            for face, path, keys, closed, _frame in side.runs:
                path = [verts[v] for v in path]
                on_rails = [made[key] for key in keys if key in made]
                if len(on_rails) == len(keys):
                    split(face, {*path, *on_rails}, *on_rails)
                    continue
                whole = find(face, {*path, *on_rails})
                for key in keys:
                    if key not in made:
                        add(key, whole)
                line = [made[key] for key in keys]
                polygons = [(a, b, q, p) for a, b, p, q in zip(path, path[1:], line, line[1:])]
                if closed:
                    polygons.append((path[-1], path[0], line[0], line[-1]))
                    polygons.append(tuple(line))
                else:
                    ring = list(whole.verts)
                    at = ring.index(path[-1])
                    ring = ring[at + 1:] + ring[:at + 1]   # the rest of the face, then the path
                    rest = ring[:-len(path)]
                    if self.points[self.number[keys[0]]].other is None:
                        rest.append(path[0])
                    if self.points[self.number[keys[-1]]].other is None:
                        rest.insert(0, path[-1])
                    rest = [v for v in rest if v not in line]
                    polygons.append((*line, *rest))
                rebuild(face, whole, polygons)
                out += zip(line, line[1:] + line[:1] if closed else line[1:])
        for face, vert, a, b, tip in self.corners:
            vert, a, b = verts[vert], made[a], made[b]
            if tip is None:
                split(face, {vert, a, b}, a, b)
                continue
            whole = find(face, {vert, a, b})
            add(tip, whole)
            ring = list(whole.verts)
            at = ring.index(vert)
            ring = ring[at + 1:] + ring[:at]
            rebuild(face, whole, [(vert, ring[0], made[tip], ring[-1]), (made[tip], *ring)])
            out += [(a, made[tip]), (made[tip], b)]
        out = _weld(bm, parts, set(made.values()), out)
        bm.normal_update()
        return out


def _weld(bm, parts, fresh, pairs):
    """Make points at the same place one; a point on another edge becomes a vertex of it. ``fresh``: vertices of the cut,
    ``pairs``: its segments. Returns the edges of the cut."""
    target = {}

    def root(vert):
        while vert in target:
            vert = target[vert]
        return vert

    segments = {frozenset(pair) for pair in pairs}
    for faces in parts.values():
        faces = [f for f in faces if f.is_valid]
        verts = list(dict.fromkeys(v for f in faces for v in f.verts))
        places = np.array([v.co for v in verts], float)
        near = SAME * float(np.ptp(places, axis=0).max()) + 1e-6 * float(abs(places).max())
        ours = [v for v in verts if v in fresh]
        edges = list(dict.fromkeys(e for f in faces for e in f.edges))
        for vert in ours:
            place = np.array(vert.co, float)
            if (np.linalg.norm(places - place, axis=1) < near).sum() > 1 and any(
                    v not in fresh for v in (verts[k] for k in np.flatnonzero(np.linalg.norm(places - place, axis=1) < near))):
                continue                                   # it goes to a vertex that was there
            a = np.array([e.verts[0].co for e in edges], float)
            line = np.array([e.verts[1].co for e in edges], float) - a
            length = np.maximum(np.linalg.norm(line, axis=1), 1e-20)
            t = ((place - a) * line).sum(axis=1) / length ** 2
            on = (np.linalg.norm(a + line * t[:, None] - place, axis=1) < near) & (t * length > near) & ((1 - t) * length > near)
            for k in np.flatnonzero(on):
                edge = edges[k]
                if vert in edge.verts:
                    continue
                first, second = edge.verts
                new_edge, new = bmesh.utils.edge_split(edge, first, float(t[k]))
                new.co = vert.co
                if frozenset((first, second)) in segments:
                    segments.discard(frozenset((first, second)))
                    segments |= {frozenset((first, new)), frozenset((new, second))}
                fresh.add(new)
                edges.append(new_edge)
                verts.append(new)
                places = np.vstack((places, place))
                break
        old = [v for v in verts if v not in fresh]
        for vert in [*(v for v in verts if v in fresh)]:
            gone = root(vert)
            if gone not in fresh:
                continue
            for other in (*old, *(v for v in verts if v in fresh)):
                other = root(other)
                if other is not gone and max(abs(other.co.x - gone.co.x), abs(other.co.y - gone.co.y), abs(other.co.z - gone.co.z)) < near:
                    target[gone] = other
                    break
    if target:
        ends = {vert: root(vert) for vert in target}
        joined = [tuple(ends.get(v, v) for v in pair) for pair in segments]
        bmesh.ops.weld_verts(bm, targetmap=ends)
    else:
        joined = [tuple(pair) for pair in segments]
    edges = (bm.edges.get(pair) for pair in joined if len(set(pair)) == 2 and all(v.is_valid for v in pair))
    return list(dict.fromkeys(e for e in edges if e is not None))
