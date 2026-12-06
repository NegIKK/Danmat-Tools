"""Fast preview of an object's evaluated geometry (POST_VIEW).

Geometry is read once with numpy ``foreach_get`` from the evaluated mesh
(after modifiers) and turned into GPU batches lazily on the first draw; a
modal can keep one ``MeshPreview`` per object and switch between them for free.
Meshes above ``edge_limit`` edges fall back to their bounding box. Empties
(their display shape), lattices (points + outer surface, the full grid in the
wire modes) and curves / text / surfaces (through to_mesh) are supported too. ``set_fade`` with ``SurfaceDistance``
makes parts far from a host object's surface more transparent.

Modes:
- ``FACES``      wire + translucent faces
- ``WIRE``       wire only
- ``SILHOUETTE`` outline (view dependent, recomputed when the view changes)
                 + sharp / boundary edges + translucent faces

Every mode draws twice: a dim x-ray pass and a depth-tested pass on top, so
hidden parts stay readable but the visible ones stand out.
"""

import math

import numpy as np
from mathutils import Matrix, Vector

from . import style

MODES = ("FACES", "WIRE", "SILHOUETTE")
MODE_LABELS = {"FACES": "Wire + Faces", "WIRE": "Wire", "SILHOUETTE": "Silhouette"}
SHARP_ANGLE = math.radians(30.0)

_BOX_EDGES = np.array(
    [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (5, 6), (6, 7), (7, 4), (0, 4), (1, 5), (2, 6), (3, 7)], dtype=np.int32
)
_BOX_TRIS = np.array(
    [(0, 1, 2), (0, 2, 3), (4, 6, 5), (4, 7, 6), (0, 4, 5), (0, 5, 1), (1, 5, 6), (1, 6, 2), (2, 6, 7), (2, 7, 3), (3, 7, 4), (3, 4, 0)],
    dtype=np.int32,
)


def _circle(axis_a, axis_b, segments=32, radius=1.0, centre=(0.0, 0.0, 0.0)):
    angles = np.linspace(0.0, 2.0 * math.pi, segments, endpoint=False)
    pts = np.tile(np.asarray(centre, np.float64), (segments, 1))
    pts[:, axis_a] += np.cos(angles) * radius
    pts[:, axis_b] += np.sin(angles) * radius
    idx = np.arange(segments)
    return pts, np.stack([idx, (idx + 1) % segments], axis=1)


def _join(parts):
    """[(points, edges), ...] -> one (points, edges) with shifted indices."""
    points, edges, offset = [], [], 0
    for pts, eds in parts:
        points.append(np.asarray(pts, np.float64))
        edges.append(np.asarray(eds, np.int64) + offset)
        offset += len(pts)
    if not points:
        return np.zeros((0, 3)), np.zeros((0, 2), np.int32)
    return np.concatenate(points), np.concatenate(edges).astype(np.int32)


def _segments(pairs):
    pts = np.asarray([p for pair in pairs for p in pair], np.float64)
    idx = np.arange(len(pairs) * 2).reshape(-1, 2)
    return pts, idx


def empty_shape(display_type):
    """Wire of an empty in its local space at display size 1 (like Blender's)."""
    if display_type == "PLAIN_AXES":
        return _join([_segments([((-1, 0, 0), (1, 0, 0)), ((0, -1, 0), (0, 1, 0)), ((0, 0, -1), (0, 0, 1))])])
    if display_type == "ARROWS":
        parts = []
        for axis in range(3):
            tip = [0.0, 0.0, 0.0]
            tip[axis] = 1.0
            side = (axis + 1) % 3
            a = list(tip); a[axis] = 0.85; a[side] = 0.05
            b = list(tip); b[axis] = 0.85; b[side] = -0.05
            parts.append(_segments([((0, 0, 0), tuple(tip)), (tuple(tip), tuple(a)), (tuple(tip), tuple(b))]))
        return _join(parts)
    if display_type == "SINGLE_ARROW":
        return _join([_segments([((0, 0, 0), (0, 0, 1)), ((0, 0, 1), (0.05, 0, 0.85)), ((0, 0, 1), (-0.05, 0, 0.85)),
                                 ((0, 0, 1), (0, 0.05, 0.85)), ((0, 0, 1), (0, -0.05, 0.85))])])
    if display_type == "CIRCLE":
        return _join([_circle(0, 1)])
    if display_type == "CUBE":
        corners = np.array([(-1, -1, -1), (-1, 1, -1), (1, 1, -1), (1, -1, -1),
                            (-1, -1, 1), (-1, 1, 1), (1, 1, 1), (1, -1, 1)], np.float64)
        return corners, _BOX_EDGES.copy()
    if display_type == "SPHERE":
        return _join([_circle(0, 1), _circle(0, 2), _circle(1, 2)])
    if display_type == "CONE":
        base, base_edges = _circle(0, 2, segments=16)
        apex = len(base)
        spokes = [(i * 4, apex) for i in range(4)]
        pts = np.vstack([base, [(0.0, 2.0, 0.0)]])
        return pts, np.vstack([base_edges, spokes]).astype(np.int32)
    if display_type == "IMAGE":
        corners = np.array([(-0.5, -0.5, 0), (0.5, -0.5, 0), (0.5, 0.5, 0), (-0.5, 0.5, 0)], np.float64)
        return corners, np.array([(0, 1), (1, 2), (2, 3), (3, 0)], np.int32)
    return _join([_segments([((-1, 0, 0), (1, 0, 0)), ((0, -1, 0), (0, 1, 0)), ((0, 0, -1), (0, 0, 1))])])


def lattice_wire(points_u, points_v, points_w, coords):
    """Edges between neighbouring lattice points (index = u + v*U + w*U*V)."""
    u, v, w = np.meshgrid(np.arange(points_u), np.arange(points_v), np.arange(points_w), indexing="ij")
    index = u + v * points_u + w * points_u * points_v
    edges = []
    if points_u > 1:
        edges.append(np.stack([index[:-1, :, :].ravel(), index[1:, :, :].ravel()], axis=1))
    if points_v > 1:
        edges.append(np.stack([index[:, :-1, :].ravel(), index[:, 1:, :].ravel()], axis=1))
    if points_w > 1:
        edges.append(np.stack([index[:, :, :-1].ravel(), index[:, :, 1:].ravel()], axis=1))
    edges = np.concatenate(edges).astype(np.int32) if edges else np.zeros((0, 2), np.int32)
    return coords, edges


def lattice_surface(points_u, points_v, points_w):
    """Quads (n, 4) on the outside of the lattice grid, wound consistently
    (index = u + v*U + w*U*V). Empty when fewer than two axes have 2+ points."""
    dims = (points_u, points_v, points_w)
    u, v, w = np.meshgrid(np.arange(points_u), np.arange(points_v), np.arange(points_w), indexing="ij")
    index = u + v * points_u + w * points_u * points_v
    quads = []
    # (axis, the two other axes in cyclic order) -> quad normal along +axis
    for axis, (first, second) in ((0, (1, 2)), (1, (2, 0)), (2, (0, 1))):
        if dims[first] < 2 or dims[second] < 2:
            continue
        slices = (0,) if dims[axis] == 1 else (0, dims[axis] - 1)
        for s in slices:
            sheet = np.take(index, s, axis=axis)       # axes: the remaining two, ascending
            if first > second:
                sheet = sheet.T
            q = np.stack([sheet[:-1, :-1], sheet[1:, :-1], sheet[1:, 1:], sheet[:-1, 1:]], axis=-1).reshape(-1, 4)
            if s == 0 and dims[axis] > 1:
                q = q[:, ::-1]                        # the low side faces -axis
            quads.append(q)
    return np.concatenate(quads).astype(np.int32) if quads else np.zeros((0, 4), np.int32)


def next_mode(mode):
    return MODES[(MODES.index(mode) + 1) % len(MODES)] if mode in MODES else MODES[0]


def _sum_by(groups, values, count):
    """Per-group sum of (N, 3) rows (much faster than np.add.at)."""
    return np.stack([np.bincount(groups, weights=values[:, i], minlength=count) for i in range(3)], axis=1)


def _read_array(mesh, attribute, prop, fallback, fallback_prop, count, width, dtype):
    """Read mesh data through its attribute (fast) or the RNA collection."""
    out = np.empty(count * width, dtype)
    try:
        mesh.attributes[attribute].data.foreach_get(prop, out)
    except Exception:
        fallback.foreach_get(fallback_prop, out)
    return out.reshape(count, width) if width > 1 else out


def _world(coords, matrix):
    if not len(coords):
        return coords
    m = np.array(matrix, dtype=np.float64)
    return (coords @ m[:3, :3].T + m[:3, 3]).astype(np.float32)


class MeshPreview:
    """Cached world-space geometry of one object."""

    def __init__(self, obj, depsgraph=None, edge_limit=None):
        self.name = obj.name
        self.edge_limit = style.PREVIEW_EDGE_LIMIT if edge_limit is None else edge_limit
        self.is_bbox = False
        self.coords = np.zeros((0, 3), np.float32)
        self.edges = np.zeros((0, 2), np.int32)
        self.tris = np.zeros((0, 3), np.int32)
        self.face_normals = np.zeros((0, 3), np.float32)
        self.face_centres = np.zeros((0, 3), np.float32)
        self.edge_faces = np.zeros((0, 2), np.int64)  # -1 = no second face
        self.sharp = np.zeros(0, bool)
        self._gpu = {}
        self._silhouette_key = None
        self._silhouette = None
        self._loops = None
        self.weights = None          # per-vertex opacity (distance fade) or None
        self.wire_edges = None       # edges for the wire modes when they differ from the surface
        self.show_points = False     # draw every vertex as a dot (lattices)
        self._read(obj, depsgraph)

    # -- reading -----------------------------------------------------------------
    def _read(self, obj, depsgraph):
        matrix = Matrix(obj.matrix_world)
        eval_obj = obj
        try:
            eval_obj = obj.evaluated_get(depsgraph) if depsgraph is not None else obj
        except Exception:
            pass
        mesh, temporary = None, False
        if obj.type == "MESH":
            mesh = eval_obj.data          # already the evaluated mesh: no copy
        elif obj.type in {"CURVE", "SURFACE", "META", "FONT"}:
            try:
                mesh, temporary = eval_obj.to_mesh(), True
            except Exception:
                mesh = None
        if obj.type == "EMPTY":
            self._read_empty(obj, matrix)
            return
        if obj.type == "LATTICE":
            self._read_lattice(eval_obj, matrix)
            return
        try:
            if mesh is None or len(mesh.edges) > self.edge_limit or not len(mesh.vertices):
                self._read_bbox(eval_obj, matrix)
            else:
                self._read_mesh(mesh, matrix)
        finally:
            if temporary:
                try:
                    eval_obj.to_mesh_clear()
                except Exception:
                    pass

    def _set_wire(self, local_points, edges, matrix):
        """Wire-only geometry (no faces): every edge counts as sharp."""
        self.coords = _world(np.asarray(local_points, np.float64), matrix)
        self.edges = np.asarray(edges, np.int32).reshape(-1, 2)
        self.tris = np.zeros((0, 3), np.int32)
        self.edge_faces = np.full((len(self.edges), 2), -1, np.int64)
        self.sharp = np.ones(len(self.edges), bool)

    def _read_empty(self, obj, matrix):
        points, edges = empty_shape(getattr(obj, "empty_display_type", "PLAIN_AXES"))
        points = points * float(getattr(obj, "empty_display_size", 1.0) or 1.0)
        self._set_wire(points, edges, matrix)

    def _read_lattice(self, obj, matrix):
        lattice = obj.data
        try:
            count = len(lattice.points)
            co = np.empty(count * 3, np.float32)
            lattice.points.foreach_get("co_deform", co)
            points, edges = lattice_wire(lattice.points_u, lattice.points_v, lattice.points_w, co.reshape(count, 3))
            quads = lattice_surface(lattice.points_u, lattice.points_v, lattice.points_w)
            if len(quads):
                self._set_quads(points, quads, matrix)
                self.wire_edges = edges
            else:
                self._set_wire(points, edges, matrix)
            self.show_points = True
        except Exception:
            self._read_bbox(obj, matrix)

    def _set_quads(self, local_points, quads, matrix):
        """Quad surface: edges, triangles and loops for the silhouette."""
        self.coords = _world(np.asarray(local_points, np.float64), matrix)
        nq = len(quads)
        loop_vert = quads.ravel().astype(np.int32)
        following = quads[:, [1, 2, 3, 0]].ravel()
        pairs = np.sort(np.stack([loop_vert, following], axis=1), axis=1)
        edges, loop_edge = np.unique(pairs, axis=0, return_inverse=True)
        self.edges = edges.astype(np.int32)
        self.tris = np.concatenate([quads[:, [0, 1, 2]], quads[:, [0, 2, 3]]]).astype(np.int32)
        loop_start = (np.arange(nq) * 4).astype(np.int32)
        loop_total = np.full(nq, 4, np.int32)
        self._loops = (loop_start, loop_total, loop_vert, np.asarray(loop_edge, np.int32).ravel())

    def _read_bbox(self, obj, matrix):
        self.is_bbox = True
        try:
            corners = np.array([tuple(c) for c in obj.bound_box], np.float64)
        except Exception:
            corners = np.zeros((8, 3))
        # bound_box order -> the ring order used by _BOX_EDGES
        order = [0, 3, 7, 4, 1, 2, 6, 5]
        self.coords = _world(corners[order], matrix)
        self.edges = _BOX_EDGES.copy()
        self.tris = _BOX_TRIS.copy()
        self._faces_from_tris()
        self.edge_faces = np.full((len(self.edges), 2), -1, np.int64)
        self.sharp = np.ones(len(self.edges), bool)

    def _read_mesh(self, mesh, matrix):
        nv, ne = len(mesh.vertices), len(mesh.edges)
        co = _read_array(mesh, "position", "vector", mesh.vertices, "co", nv, 3, np.float32)
        self.coords = _world(co.astype(np.float64), matrix)
        self.edges = _read_array(mesh, ".edge_verts", "value", mesh.edges, "vertices", ne, 2, np.int32)

        mesh.calc_loop_triangles()
        nt = len(mesh.loop_triangles)
        tri = np.empty(nt * 3, np.int32)
        mesh.loop_triangles.foreach_get("vertices", tri)
        self.tris = tri.reshape(nt, 3)

        # Topology for the silhouette is only built when that mode is used.
        npoly, nloop = len(mesh.polygons), len(mesh.loops)
        loop_start = np.empty(npoly, np.int32)
        loop_total = np.empty(npoly, np.int32)
        mesh.polygons.foreach_get("loop_start", loop_start)
        mesh.polygons.foreach_get("loop_total", loop_total)
        loop_vert = _read_array(mesh, ".corner_vert", "value", mesh.loops, "vertex_index", nloop, 1, np.int32)
        loop_edge = _read_array(mesh, ".corner_edge", "value", mesh.loops, "edge_index", nloop, 1, np.int32)
        self._loops = (loop_start, loop_total, loop_vert, loop_edge)

    def _ensure_topology(self):
        """Face normals / centres (world), edge -> two faces, sharp edges."""
        if self._loops is None:
            return
        loop_start, loop_total, loop_vert, loop_edge = self._loops
        self._loops = None
        ne, npoly, nloop = len(self.edges), len(loop_start), len(loop_vert)
        if not npoly:
            self.face_normals = np.zeros((0, 3), np.float32)
            self.face_centres = np.zeros((0, 3), np.float32)
            self.edge_faces = np.full((ne, 2), -1, np.int64)
            self.sharp = np.ones(ne, bool)   # loose wire edges are always shown
            return
        loop_face = np.repeat(np.arange(npoly), loop_total)

        pts = self.coords[loop_vert].astype(np.float64)
        sums = _sum_by(loop_face, pts, npoly)
        self.face_centres = (sums / loop_total[:, None]).astype(np.float32)
        # Newell normal from consecutive loop pairs: robust for n-gons, world space.
        nxt = np.arange(nloop) + 1
        nxt[loop_start + loop_total - 1] = loop_start
        a, b = pts, pts[nxt]
        cross = np.stack(
            [
                (a[:, 1] - b[:, 1]) * (a[:, 2] + b[:, 2]),
                (a[:, 2] - b[:, 2]) * (a[:, 0] + b[:, 0]),
                (a[:, 0] - b[:, 0]) * (a[:, 1] + b[:, 1]),
            ],
            axis=1,
        )
        normals = _sum_by(loop_face, cross, npoly)
        length = np.linalg.norm(normals, axis=1)
        length[length < 1e-20] = 1.0
        self.face_normals = (normals / length[:, None]).astype(np.float32)

        # Edge -> first two faces in O(n): fancy assignment keeps the last
        # write, so writing in reverse keeps the first face of each edge.
        count = np.bincount(loop_edge, minlength=ne)
        edge_faces = np.full((ne, 2), -1, np.int64)
        edge_faces[loop_edge[::-1], 0] = loop_face[::-1]
        other = loop_face != edge_faces[loop_edge, 0]
        edge_faces[loop_edge[other][::-1], 1] = loop_face[other][::-1]
        self.edge_faces = edge_faces

        sharp = count != 2  # boundary, loose and non-manifold edges
        both = ~sharp & (edge_faces[:, 1] >= 0)
        n0 = self.face_normals[edge_faces[both, 0]]
        n1 = self.face_normals[edge_faces[both, 1]]
        sharp[both] = np.einsum("ij,ij->i", n0, n1) < math.cos(SHARP_ANGLE)
        self.sharp = sharp

    def _faces_from_tris(self):
        a, b, c = (self.coords[self.tris[:, i]] for i in range(3))
        n = np.cross(b - a, c - a)
        length = np.linalg.norm(n, axis=1)
        length[length < 1e-20] = 1.0
        self.face_normals = (n / length[:, None]).astype(np.float32)
        self.face_centres = ((a + b + c) / 3.0).astype(np.float32)

    # -- logic -------------------------------------------------------------------
    @property
    def edge_count(self):
        return len(self.edges)

    def silhouette_edges(self, eye, ortho_direction=None):
        """Edge indices on the outline for a viewer at ``eye`` (or looking along
        ``ortho_direction`` in ortho), plus sharp / boundary edges."""
        if not len(self.edges):
            return self.edges
        if self.is_bbox:
            return self.edges
        self._ensure_topology()
        if ortho_direction is not None:
            d = np.asarray(tuple(ortho_direction), np.float32)
            facing = self.face_normals @ d < 0.0
        else:
            to_face = self.face_centres - np.asarray(tuple(eye), np.float32)
            facing = np.einsum("ij,ij->i", self.face_normals, to_face) < 0.0
        f0, f1 = self.edge_faces[:, 0], self.edge_faces[:, 1]
        two = f1 >= 0
        outline = np.zeros(len(self.edges), bool)
        outline[two] = facing[f0[two]] != facing[f1[two]]
        return self.edges[outline | self.sharp]

    # -- distance fade -----------------------------------------------------------
    def set_fade(self, distances, falloff, floor):
        """Per-vertex opacity: 1 on the host surface, ``floor`` at ``falloff`` and beyond."""
        if distances is None or falloff <= 0.0 or len(distances) != len(self.coords):
            self.weights = None
        else:
            t = np.clip(np.asarray(distances, np.float32) / float(falloff), 0.0, 1.0)
            self.weights = (1.0 - t) * (1.0 - float(floor)) + float(floor)
        self._gpu.clear()

    # -- drawing -----------------------------------------------------------------
    def _view_key(self, rv3d):
        m = rv3d.view_matrix
        return (bool(rv3d.is_perspective),) + tuple(round(m[i][j], 4) for i in range(3) for j in range(4))

    def _silhouette_indices(self, rv3d):
        key = self._view_key(rv3d)
        if key != self._silhouette_key:
            if rv3d.is_perspective:
                self._silhouette = self.silhouette_edges(rv3d.view_matrix.inverted().translation)
            else:
                self._silhouette = self.silhouette_edges(None, rv3d.view_rotation @ Vector((0.0, 0.0, -1.0)))
            self._silhouette_key = key
            for cache_key in [k for k in self._gpu if k[0] == "SIL"]:
                del self._gpu[cache_key]
        return self._silhouette

    def _get(self, kind, shader, indices, color=None, factor=None):
        """Cached batch. With per-vertex fade the colour is baked into the batch."""
        from gpu_extras.batch import batch_for_shader

        if indices is None or not len(indices):
            return None
        key = (kind, None if color is None else tuple(round(c, 3) for c in color), factor)
        batch = self._gpu.get(key)
        if batch is None:
            prim = "TRIS" if kind == "TRIS" else "LINES"
            attrs = {"pos": np.ascontiguousarray(self.coords, np.float32)}
            if color is not None:
                colors = np.empty((len(self.coords), 4), np.float32)
                colors[:, :3] = color[:3]
                colors[:, 3] = color[3] * factor * self.weights
                attrs["color"] = colors
            # numpy views (slices, fancy indexing of lattice grids) must be made contiguous
            batch = batch_for_shader(shader, prim, attrs, indices=np.ascontiguousarray(indices, np.int32))
            self._gpu[key] = batch
        return batch

    def _pattern_batch(self, field):
        """Faces for the pattern / field shader: colour = per-vertex weight (white) unless the
        field fades them, field texture coordinates when a field is given."""
        from gpu_extras.batch import batch_for_shader

        from . import patterns

        key = ("PTRI", id(field))
        batch = self._gpu.get(key)
        if batch is None and len(self.tris):
            colors = np.ones((len(self.coords), 4), np.float32)
            if self.weights is not None and field is None:
                colors[:, 3] = self.weights
            fieldco = field.coords(self.coords) if field is not None else np.zeros((len(self.coords), 3), np.float32)
            batch = batch_for_shader(patterns.shader(), "TRIS",
                                     {"pos": np.ascontiguousarray(self.coords, np.float32), "color": colors,
                                      "fieldco": np.ascontiguousarray(fieldco, np.float32)},
                                     indices=np.ascontiguousarray(self.tris, np.int32))
            self._gpu[key] = batch
        return batch

    def _draw_pattern_faces(self, face_color, alpha, factor, pattern, field, field_floor):
        from . import patterns

        batch = self._pattern_batch(field)
        if batch is None:
            return
        shader = patterns.shader()
        shader.bind()
        shader.uniform_float("tint", (*face_color[:3], face_color[3] * factor * (1.0 if self.weights is not None and field is None else alpha)))
        spacing = style.PATTERN_SPACING * style.ui_scale()
        shader.uniform_float("params", (float(patterns.pattern_index(pattern)), spacing,
                                        1.0 if field is not None else 0.0, float(field_floor)))
        shader.uniform_sampler("field", field.texture() if field is not None else patterns.dummy_field())
        batch.draw(shader)

    def draw(self, context, mode="FACES", wire_color=None, face_color=None, alpha=1.0, width=None, occluded_alpha=None,
             pattern="SOLID", field=None, field_floor=0.1):
        """Draw from a POST_VIEW handler. ``alpha`` scales both colours (fades);
        with a distance fade (``set_fade``) it is ignored.
        ``pattern`` (patterns.PATTERNS) fills the faces with a screen-space pattern;
        ``field`` (patterns.DistanceField) fades the faces per pixel by the true distance."""
        import gpu

        rv3d = context.region_data
        wire_color = tuple(wire_color or style.COLOR_PREVIEW_WIRE)
        face_color = tuple(face_color or style.COLOR_PREVIEW_FACE)
        width = (width or style.PREVIEW_WIDTH) * style.ui_scale()
        occluded = style.PREVIEW_OCCLUDED_ALPHA if occluded_alpha is None else occluded_alpha
        faded = self.weights is not None

        line_shader = gpu.shader.from_builtin("POLYLINE_SMOOTH_COLOR" if faded else "POLYLINE_UNIFORM_COLOR")
        face_shader = gpu.shader.from_builtin("SMOOTH_COLOR" if faded else "UNIFORM_COLOR")
        line_kind = "SIL" if mode == "SILHOUETTE" else "LINES"
        if mode == "SILHOUETTE":
            line_indices = self._silhouette_indices(rv3d)
        else:
            line_indices = self.edges if self.wire_edges is None else self.wire_edges
        show_faces = mode in {"FACES", "SILHOUETTE"}

        gpu.state.blend_set("ALPHA")
        gpu.state.depth_mask_set(False)
        viewport = gpu.state.viewport_get()[2:]
        try:
            for depth, factor in (("NONE", occluded), ("LESS_EQUAL", 1.0)):
                gpu.state.depth_test_set(depth)
                if show_faces and (pattern != "SOLID" or field is not None):
                    self._draw_pattern_faces(face_color, alpha, factor, pattern, field, field_floor)
                elif show_faces:
                    if faded:
                        faces = self._get("TRIS", face_shader, self.tris, face_color, factor)
                    else:
                        faces = self._get("TRIS", face_shader, self.tris)
                    if faces is not None:
                        face_shader.bind()
                        if not faded:
                            face_shader.uniform_float("color", (*face_color[:3], face_color[3] * alpha * factor))
                        faces.draw(face_shader)
                if faded:
                    lines = self._get(line_kind, line_shader, line_indices, wire_color, factor)
                else:
                    lines = self._get(line_kind, line_shader, line_indices)
                if lines is not None:
                    line_shader.bind()
                    if not faded:
                        line_shader.uniform_float("color", (*wire_color[:3], wire_color[3] * alpha * factor))
                    line_shader.uniform_float("lineWidth", width)
                    line_shader.uniform_float("viewportSize", viewport)
                    lines.draw(line_shader)
                if self.show_points:
                    self._draw_points(wire_color, alpha * factor)
        finally:
            gpu.state.depth_test_set("NONE")
            gpu.state.depth_mask_set(True)
            gpu.state.blend_set("NONE")


    def _draw_points(self, color, alpha):
        import gpu
        from gpu_extras.batch import batch_for_shader

        try:
            shader = gpu.shader.from_builtin("POINT_UNIFORM_COLOR")
        except Exception:
            return
        batch = self._gpu.get(("POINTS",))
        if batch is None:
            batch = self._gpu[("POINTS",)] = batch_for_shader(shader, "POINTS", {"pos": np.ascontiguousarray(self.coords, np.float32)})
        gpu.state.point_size_set(style.PREVIEW_POINT_SIZE * style.ui_scale())
        shader.bind()
        shader.uniform_float("color", (*color[:3], color[3] * alpha))
        batch.draw(shader)
        gpu.state.point_size_set(1.0)


class SurfaceDistance:
    """Distance from world points to the surface of a host object.

    Points inside the host count as distance 0. Exact (BVH nearest) up to ``vertex_limit`` points, distance to the host's
    world bounding box above that (vectorised, much cheaper).
    """

    VERTEX_LIMIT = 60000

    def __init__(self, host, depsgraph):
        from mathutils.bvhtree import BVHTree

        self.matrix = np.array(host.matrix_world, np.float64)
        self.inverse = np.linalg.inv(self.matrix)
        self.bvh = None
        try:
            self.bvh = BVHTree.FromObject(host, depsgraph)
        except Exception:
            self.bvh = None
        corners = np.array([tuple(c) for c in host.bound_box], np.float64)
        world = corners @ self.matrix[:3, :3].T + self.matrix[:3, 3]
        self.lo, self.hi = world.min(axis=0), world.max(axis=0)
        self.size = float(np.linalg.norm(self.hi - self.lo))

    def distances(self, points):
        points = np.asarray(points, np.float64)
        if not len(points):
            return np.zeros(0, np.float32)
        if self.bvh is None or len(points) > self.VERTEX_LIMIT:
            outside = np.maximum(self.lo - points, 0.0) + np.maximum(points - self.hi, 0.0)
            return np.linalg.norm(outside, axis=1).astype(np.float32)
        local = points @ self.inverse[:3, :3].T + self.inverse[:3, 3]
        nearest = np.empty_like(local)
        inside = np.zeros(len(local), bool)
        find = self.bvh.find_nearest
        for index, co in enumerate(local.tolist()):
            location, normal, _face, _dist = find(Vector(co))
            if location is None:
                nearest[index] = co
                continue
            nearest[index] = location
            # behind the nearest face = inside the host: counts as on the surface
            inside[index] = (Vector(co) - location).dot(normal) < 0.0
        world = nearest @ self.matrix[:3, :3].T + self.matrix[:3, 3]
        result = np.linalg.norm(world - points, axis=1)
        result[inside] = 0.0
        return result.astype(np.float32)
