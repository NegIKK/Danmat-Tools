"""Highlight the part of the host made by one utility modifier (Manage Utilities).

Methods (prefs ``utility_highlight``, H cycles in the modal):
- CONTACT: faces of the evaluated host lying on (or inside) the utility object - exactly
  what a Boolean / Panel cut makes. One BVH query per host triangle.
- DIFF: faces that do not exist without the modifier: the host is evaluated once more with
  the modifier off. Works for any modifier (Mirror halves, Array copies, GN output).
- AUTO: CONTACT for Boolean / Panel, DIFF for the rest.
Computed once per row and cached by the modal.
"""

import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from .dnmt_draw import meshview

METHODS = [
    ('AUTO', "Auto", "Contact for booleans and panels, Diff for other modifiers"),
    ('CONTACT', "Contact", "Host faces on the utility's surface"),
    ('DIFF', "Diff", "Host faces that are not there without the modifier (one extra evaluation)"),
    ('NONE', "None", "No highlight"),
]
TRI_LIMIT = 150000          # above this no highlight (per-triangle queries)
FACE_COLOR = (1.0, 0.62, 0.18, 0.35)
WIRE_COLOR = (1.0, 0.68, 0.25, 0.95)


def next_method(method):
    ids = [m[0] for m in METHODS]
    return ids[(ids.index(method) + 1) % len(ids)] if method in ids else ids[0]


def resolve(method, mod):
    if method != 'AUTO':
        return method
    if mod.type == 'BOOLEAN':
        return 'CONTACT'
    if mod.type == 'NODES' and getattr(mod.node_group, "name", "").startswith("DNMT Panel"):
        return 'CONTACT'
    return 'DIFF'


def _centres(preview):
    return preview.coords[preview.tris].mean(axis=1)


def _nearest_distances(bvh, inverse, matrix, points):
    """Distances (world) from world points to a BVH built in object space."""
    local = points @ inverse[:3, :3].T + inverse[:3, 3]
    out = np.empty(len(points), np.float64)
    find = bvh.find_nearest
    for i, co in enumerate(local.tolist()):
        location, _normal, _face, _dist = find(Vector(co))
        if location is None:
            out[i] = np.inf
            continue
        world = np.asarray(matrix[:3, :3] @ np.asarray(location) + matrix[:3, 3])
        out[i] = np.linalg.norm(world - points[i])
    return out


def contact_mask(preview, utility, depsgraph, eps):
    surface = meshview.SurfaceDistance(utility, depsgraph)
    if surface.bvh is None:
        return None
    centres = _centres(preview)
    # only triangles inside the utility's (padded) box can touch it
    near = np.all((centres >= surface.lo - eps) & (centres <= surface.hi + eps), axis=1)
    mask = np.zeros(len(centres), bool)
    if near.any():
        surface.VERTEX_LIMIT = int(near.sum()) + 1      # always exact here
        mask[near] = surface.distances(centres[near]) <= eps
    return mask


def diff_mask(preview, host, mod, depsgraph, eps):
    if not mod.show_viewport:
        return None
    mod.show_viewport = False
    try:
        depsgraph.update()
        bvh = BVHTree.FromObject(host, depsgraph)
    finally:
        mod.show_viewport = True
        depsgraph.update()
    matrix = np.array(host.matrix_world, np.float64)
    return _nearest_distances(bvh, np.linalg.inv(matrix), matrix, _centres(preview).astype(np.float64)) > eps


class Highlight:
    """Host faces made by ``row.mod``; ``preview`` is None when nothing to show."""

    def __init__(self, row, method, depsgraph):
        self.preview = None
        self.method = resolve(method, row.mod)
        if self.method == 'NONE':
            return
        preview = meshview.MeshPreview(row.host, depsgraph)
        if preview.is_bbox or not len(preview.tris) or len(preview.tris) > TRI_LIMIT:
            return
        size = float(np.linalg.norm(preview.coords.max(axis=0) - preview.coords.min(axis=0))) or 1.0
        eps = size * 1e-4
        if self.method == 'CONTACT':
            mask = contact_mask(preview, row.obj, depsgraph, eps)
        else:
            mask = diff_mask(preview, row.host, row.mod, depsgraph, eps)
        if mask is None or not mask.any():
            return
        tris = preview.tris[mask]
        # outline of the region: triangle edges used once
        pairs = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
        unique, counts = np.unique(pairs, axis=0, return_counts=True)
        preview.tris = tris
        preview.edges = unique[counts == 1].astype(np.int32)
        preview.wire_edges = None
        preview._loops = None
        preview.sharp = np.ones(len(preview.edges), bool)
        # lift a hair off the host surface along vertex normals: no z-fighting
        a, b, c = (preview.coords[tris[:, i]] for i in range(3))
        normals = np.cross(b - a, c - a)
        vertex_normals = np.zeros_like(preview.coords)
        for i in range(3):
            np.add.at(vertex_normals, tris[:, i], normals)
        length = np.linalg.norm(vertex_normals, axis=1)
        length[length < 1e-20] = 1.0
        preview.coords = (preview.coords + vertex_normals / length[:, None] * size * 5e-4).astype(np.float32)
        self.preview = preview
        self.count = int(mask.sum())

    def draw(self, context, alpha=1.0):
        if self.preview is not None:
            self.preview.draw(context, "FACES", wire_color=WIRE_COLOR, face_color=FACE_COLOR, alpha=alpha)
