"""Which parts of open edges are outside, and which are sunk into other geometry.

Decided by the geometry alone, so the answer is the same from every side. From points along an edge rays go
in all directions through every mesh:
- sunk: most of the rays leave some other piece of geometry from its inside (the first face of that piece
  is met from behind). Pieces are connected parts, also inside one object;
- closed in: hardly a ray gets away without meeting anything.
Everything else is outside. Where the answer changes along an edge the place is found by halving.

``classify`` is a generator: it stops often, for a timer to run it in small slices.
"""

import math

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

VOTES = 26                 # directions for "sunk"
SUNK = 12                  # that many from behind; an edge lying on a surface (half of them) is sunk too
ESCAPES, NEEDED = 64, 4    # directions for "closed in" and how many have to get away
HALVINGS = 6
MAX_HITS = 64              # faces met by one ray


def _directions(count):
    """Even over the sphere, turned so that none is along an axis; mixed, so that a few are even too."""
    out = []
    for k in range(count):
        z = 1.0 - (2.0 * k + 1.0) / count
        angle = k * math.pi * (3.0 - math.sqrt(5.0)) + 0.37
        r = math.sqrt(1.0 - z * z)
        x, y = r * math.cos(angle), r * math.sin(angle)
        out.append(Vector((x * 0.936 + z * 0.352, y, z * 0.936 - x * 0.352)).normalized())
    step = next(s for s in range(int(count * 0.382), count) if math.gcd(s, count) == 1)
    return [out[(k * step) % count] for k in range(count)]


_VOTES, _ESCAPES = _directions(VOTES), _directions(ESCAPES)


def islands(vertex_count, edges):
    """Label of the connected part of every vertex."""
    labels = np.arange(vertex_count)
    while len(edges):
        a, b = labels[edges[:, 0]], labels[edges[:, 1]]
        apart = a != b
        if not apart.any():
            break
        edges, a, b = edges[apart], a[apart], b[apart]
        np.minimum.at(labels, np.maximum(a, b), np.minimum(a, b))
        while True:
            jumped = labels[labels]
            if np.array_equal(jumped, labels):
                break
            labels = jumped
    return labels


class Piece:
    """One object: its open edges and what the rays need."""

    def __init__(self, uid, mesh, matrix):
        self.uid, self.matrix = uid, matrix.copy()
        count = len(mesh.edges)
        ends = np.empty(count * 2, np.int32)
        mesh.edges.foreach_get("vertices", ends)
        self.ends = ends.reshape(-1, 2)
        points = np.empty(len(mesh.vertices) * 3, np.float32)
        mesh.vertices.foreach_get("co", points)
        self.points = points.reshape(-1, 3)
        corners = np.empty(len(mesh.loops), np.int32)
        mesh.loops.foreach_get("edge_index", corners)
        self.open = np.flatnonzero(np.bincount(corners, minlength=count) != 2) if len(mesh.polygons) else np.empty(0, np.int64)
        self.face_vertex = np.empty(0, np.int32)
        if len(mesh.polygons):
            starts = np.empty(len(mesh.polygons), np.int32)
            mesh.polygons.foreach_get("loop_start", starts)
            vertices = np.empty(len(mesh.loops), np.int32)
            mesh.loops.foreach_get("vertex_index", vertices)
            self.face_vertex = vertices[starts]
        self.tree = self.labels = self.faces = None

    def build(self, evaluated, depsgraph):
        self.tree = BVHTree.FromObject(evaluated, depsgraph)
        self.labels = islands(len(self.points), self.ends)
        self.faces = self.labels[self.face_vertex]

    def place(self):
        """World bounds and the way into local space."""
        low, high = self.points.min(axis=0), self.points.max(axis=0)
        corners = [self.matrix @ Vector((x, y, z)) for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])]
        self.low, self.high = np.min(corners, axis=0), np.max(corners, axis=0)
        self.inverse = self.matrix.inverted_safe()
        self.turn = self.inverse.to_3x3()


class Scene:
    def __init__(self, pieces):
        self.pieces = [p for p in pieces if len(p.face_vertex)]
        for piece in self.pieces:
            piece.place()
        self.low = np.array([p.low for p in self.pieces])
        self.high = np.array([p.high for p in self.pieces])
        size = float(np.linalg.norm(self.high.max(axis=0) - self.low.min(axis=0)))
        self.size, self.step = size, max(size * 2e-6, 1e-7)
        self.margin = size * 1e-3

    def around(self, point):
        """Pieces whose bounds hold the point: only in those it can be sunk."""
        p = np.array(point)
        inside = ((self.low - self.margin <= p) & (p <= self.high + self.margin)).all(axis=1)
        return [self.pieces[k] for k in np.flatnonzero(inside)]

    def _first_from_behind(self, piece, own, point, direction, skip):
        """Labels of the parts of ``piece`` whose first face along the ray is met from behind."""
        origin, way = piece.inverse @ point, piece.turn @ direction
        length = way.length
        if not length:
            return []
        way = way / length
        step = self.step * length
        origin = origin + way * step
        seen, out = set(), []
        for _ in range(MAX_HITS):
            hit, normal, index, _distance = piece.tree.ray_cast(origin, way)
            if hit is None:
                break
            label = piece.faces[index]
            if label not in seen:
                seen.add(label)
                if not (own and label == skip) and way.dot(normal) > 0.0:
                    out.append(label)
            origin = hit + way * step
        return out

    def sunk(self, owner, label, point):
        for piece in self.around(point):
            votes, best = {}, 0
            for k, direction in enumerate(_VOTES):
                for other in self._first_from_behind(piece, piece is owner, point, direction, label):
                    votes[other] = votes.get(other, 0) + 1
                    best = max(best, votes[other])
                if best >= SUNK:
                    return True
                if best + VOTES - 1 - k < SUNK:
                    break
        return False

    def closed_in(self, point):
        away, p = 0, np.array(point)
        for k, direction in enumerate(_ESCAPES):
            d = np.array(direction)
            with np.errstate(divide='ignore', invalid='ignore'):
                a, b = (self.low - p) / d, (self.high - p) / d
            near, far = np.minimum(a, b).max(axis=1), np.maximum(a, b).min(axis=1)
            for index in np.flatnonzero((far >= 0.0) & (near <= far + self.margin)):
                piece = self.pieces[index]
                way = piece.turn @ direction
                length = way.length
                if length and piece.tree.ray_cast(piece.inverse @ point + way * self.step, way / length)[0] is not None:
                    break
            else:
                away += 1
                if away >= NEEDED:
                    return False
            if away + ESCAPES - 1 - k < NEEDED:
                break
        return True

    def outside(self, owner, label, point):
        return not self.sunk(owner, label, point) and not self.closed_in(point)


def _stations(share):
    """Where an edge is looked at; ``share``: its length against the size of everything."""
    if share < 0.003:
        return (0.5,)
    if share < 0.1:
        return (0.02, 0.26, 0.5, 0.74, 0.98)
    return (0.02, 0.14, 0.26, 0.38, 0.5, 0.62, 0.74, 0.86, 0.98)


def classify(pieces):
    """Generator; returns {object uid: (n, 2, 3) local segments that are outside, number of their edges}."""
    result = {}
    scene = Scene(pieces)
    for piece in scene.pieces:
        segments, edges = [], 0
        for index in piece.open:
            i, j = piece.ends[index]
            a, b = Vector(piece.points[i]), Vector(piece.points[j])
            world_a, world_b = piece.matrix @ a, piece.matrix @ b
            label = piece.labels[i]

            def test(t):
                return scene.outside(piece, label, world_a.lerp(world_b, t))

            stations = _stations((world_b - world_a).length / max(scene.size, 1e-12))
            before, start, found = None, 0.0, False
            for t in stations:
                here = test(t)
                yield
                if before is not None and here != before[1]:
                    low, high = before[0], t
                    for _ in range(HALVINGS):
                        middle = (low + high) * 0.5
                        if test(middle) == here:
                            high = middle
                        else:
                            low = middle
                        yield
                    if here:
                        start = high
                    else:
                        segments.append((a.lerp(b, start), a.lerp(b, low)))
                elif before is None and here:
                    start = 0.0
                found = found or here
                before = (t, here)
            if before[1]:
                segments.append((a.lerp(b, start), b))
            edges += found
        if segments:
            result[piece.uid] = (np.array(segments, np.float32), edges)
    return result
