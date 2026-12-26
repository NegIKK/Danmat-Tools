"""Offset Cut: where a cut beside the selected edges goes, and the cut itself. No drawing, no events.

- a *half* is a selected edge with one of its faces; halves that follow each other around the vertices make a
  *side* of the selection. A loop has two sides, one on the border of the mesh has one;
- a *point* of the cut leaves a vertex of the loop: along the edge that is there (a rail), or, in a corner of a face
  without one, into the face. Then a new edge joins the two;
- ``Plan`` is the cut of the chosen sides: every point is ``start + reach * s``, s from 0 to 1. Even: the same distance
  from the edges everywhere, s = 1 is where the first point runs out of room. Percent: the same share of every rail.

Vertices and faces are kept by number: a plan outlives the bmesh it was read from, as long as the mesh is not changed.
Lengths are in world space. UVs: an edge is split with linear UVs and new corners inside a face are interpolated, the
corners that were there are not touched.
"""

import math

import bmesh
import numpy as np
from mathutils import Matrix, Vector

FULL = 0.99                            # the cut stops short of the vertices ahead
FLAT_END = math.radians(150)           # an end whose rail runs on along the loop gets its own edge instead
SHARP = math.radians(225)              # around an outer corner from here on the cut turns with a corner of its own
STEEPEST = 0.05                        # sin of the angle of a rail that hardly leaves the loop


class SelectionError(Exception):
    """The selection cannot be used; the text is for the user."""


class Point:
    """``vert`` + ``direction`` * ``rate`` * distance, not further than ``limit``."""

    def __init__(self, vert, start, direction, rate, limit, other=None):
        self.vert, self.start, self.direction, self.rate, self.limit = vert, start, direction, rate, limit
        self.other = other                                 # the far vertex of the rail, None: inside a face
        self.joined = True                                 # has an edge to ``vert``


class Side:
    def __init__(self, group):
        self.group = group                                 # number of the connected set of edges
        self.points = {}                                   # {key: Point}, key = (vert, other) or (vert, None, face)
        self.runs = []                                     # (face, [verts], [keys], closed): beside selected edges
        self.corners = []                                  # (face, vert, key, key, key of the point between or None): around a vertex
        self.inward = Vector()                             # mean direction away from the edges
        self.growth = 0.0                                  # how the length changes on the way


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
        side.points[vert.index, None, face.index] = Point(vert.index, start, direction, rate, reader.room(face, vert, direction))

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
    side.runs.append((face.index, [v.index for v in verts], keys, closed))


def _pairs(run):
    _face, verts, keys, closed = run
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
        self.keys = list(points)
        self.number = {key: k for k, key in enumerate(self.keys)}
        self.points = list(points.values())
        limits = []
        for key, point in points.items():
            shared = point.other is not None and (point.other, point.vert) in points      # cut from both ends
            limits.append(point.limit * (0.5 if shared else 1.0))
        self.room = min((limit / point.rate for limit, point in zip(limits, self.points)), default=0.0)
        for side in self.sides:                            # an edge that shrinks to nothing on the way
            for run in side.runs:
                for a, b in _pairs(run):
                    a, b = points[a], points[b]
                    along = b.start - a.start
                    shrink = -(b.direction * b.rate - a.direction * a.rate).dot(along.normalized())
                    if shrink > 1e-6:
                        self.room = min(self.room, along.length / shrink)
        self.starts = np.array([p.start for p in self.points], float)
        ways = [limit if percent and p.other is not None else p.rate * self.room for p, limit in zip(self.points, limits)]
        self.reach = np.array([p.direction for p in self.points], float) * np.array(ways)[:, None]
        # segments of the cut: beside the selected edges (these also tell where the mouse is), around vertices
        self.beside, self.faces, self.owner = [], [], []
        for number, side in zip(self.numbers, self.sides):
            for run in side.runs:
                for a, b in _pairs(run):
                    self.beside.append((self.number[a], self.number[b]))
                    self.faces.append(run[0])
                    self.owner.append(number)
        self.around = [(self.number[a], self.number[b]) for side in self.sides for _f, _v, *ends, tip in side.corners
                       for a, b in ([(ends[0], tip), (tip, ends[1])] if tip else [ends])]

    def places(self, s):
        return self.starts + self.reach * s

    def share(self, distance):
        """s of a distance from the edges."""
        return min(max(distance / self.room, 0.0), FULL) if self.room > 1e-12 else 0.0

    # -- the cut ----------------------------------------------------------------------------------
    def cut(self, bm, matrix, s):
        """Make it in ``bm``, the mesh the sides were read from. Returns the edges of the cut."""
        bm.verts.ensure_lookup_table()
        bm.faces.ensure_lookup_table()
        verts, faces = list(bm.verts), list(bm.faces)
        inverse = matrix.inverted_safe()
        made = {}
        for k, point in enumerate(self.points):
            if point.other is None:
                continue
            a, b = verts[point.vert], verts[point.other]
            opposite = made.get((point.other, point.vert))
            share = float(np.linalg.norm(self.reach[k]) * s / point.limit)
            if opposite is not None:                       # the rail is shorter by the cut from its other end
                share /= 1.0 - float(np.linalg.norm(self.reach[self.number[point.other, point.vert]]) * s / point.limit)
                b = opposite
            made[self.keys[k]] = bmesh.utils.edge_split(bm.edges.get((a, b)), a, share)[1]
        places = self.places(s)
        parts, out = {}, []

        def find(face, needed):
            return next(f for f in parts.setdefault(face, [faces[face]]) if needed <= set(f.verts))

        def split(face, needed, a, b):
            whole = find(face, needed)
            new, _loop = bmesh.utils.face_split(whole, a, b)
            parts[face].append(new)
            out.append(bm.edges.get((a, b)))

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
            for face, path, keys, closed in side.runs:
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
                out += [bm.edges.get(pair) for pair in zip(line, line[1:] + line[:1] if closed else line[1:])]
            for face, vert, a, b, tip in side.corners:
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
                out += [bm.edges.get((a, made[tip])), bm.edges.get((made[tip], b))]
        bm.normal_update()
        return out
