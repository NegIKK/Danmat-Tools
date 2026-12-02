"""Fast preview of an object's evaluated geometry (POST_VIEW).

Geometry is read once with numpy ``foreach_get`` from the evaluated mesh
(after modifiers) and turned into GPU batches lazily on the first draw; a
modal can keep one ``MeshPreview`` per object and switch between them for free.
Meshes above ``edge_limit`` edges fall back to their bounding box.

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

    # -- drawing -----------------------------------------------------------------
    def _view_key(self, rv3d):
        m = rv3d.view_matrix
        return (bool(rv3d.is_perspective),) + tuple(round(m[i][j], 4) for i in range(3) for j in range(4))

    def _silhouette_batch(self, shader, rv3d):
        from gpu_extras.batch import batch_for_shader

        key = self._view_key(rv3d)
        if key != self._silhouette_key or self._silhouette is None:
            if rv3d.is_perspective:
                edges = self.silhouette_edges(rv3d.view_matrix.inverted().translation)
            else:
                edges = self.silhouette_edges(None, rv3d.view_rotation @ Vector((0.0, 0.0, -1.0)))
            self._silhouette = batch_for_shader(shader, "LINES", {"pos": self.coords}, indices=edges) if len(edges) else None
            self._silhouette_key = key
        return self._silhouette

    def _batch(self, kind, shader):
        from gpu_extras.batch import batch_for_shader

        batch = self._gpu.get(kind)
        if batch is None:
            if kind == "LINES":
                if not len(self.edges):
                    return None
                batch = batch_for_shader(shader, "LINES", {"pos": self.coords}, indices=self.edges)
            else:
                if not len(self.tris):
                    return None
                batch = batch_for_shader(shader, "TRIS", {"pos": self.coords}, indices=self.tris)
            self._gpu[kind] = batch
        return batch

    def draw(self, context, mode="FACES", wire_color=None, face_color=None, alpha=1.0, width=None):
        """Draw from a POST_VIEW handler. ``alpha`` scales both colours (fades)."""
        import gpu

        rv3d = context.region_data
        wire_color = wire_color or style.COLOR_PREVIEW_WIRE
        face_color = face_color or style.COLOR_PREVIEW_FACE
        width = (width or style.PREVIEW_WIDTH) * style.ui_scale()

        line_shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
        face_shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        if mode == "SILHOUETTE":
            lines = self._silhouette_batch(line_shader, rv3d)
        else:
            lines = self._batch("LINES", line_shader)
        faces = self._batch("TRIS", face_shader) if mode in {"FACES", "SILHOUETTE"} else None

        gpu.state.blend_set("ALPHA")
        gpu.state.depth_mask_set(False)
        viewport = gpu.state.viewport_get()[2:]
        try:
            for depth, factor in (("NONE", style.PREVIEW_OCCLUDED_ALPHA), ("LESS_EQUAL", 1.0)):
                gpu.state.depth_test_set(depth)
                if faces is not None:
                    face_shader.bind()
                    face_shader.uniform_float("color", (*face_color[:3], face_color[3] * alpha * factor))
                    faces.draw(face_shader)
                if lines is not None:
                    line_shader.bind()
                    line_shader.uniform_float("color", (*wire_color[:3], wire_color[3] * alpha * factor))
                    line_shader.uniform_float("lineWidth", width)
                    line_shader.uniform_float("viewportSize", viewport)
                    lines.draw(line_shader)
        finally:
            gpu.state.depth_test_set("NONE")
            gpu.state.depth_mask_set(True)
            gpu.state.blend_set("NONE")
