"""Highlight the part of the host made by a Boolean / Panel cutter (Manage Utilities).

CONTACT: faces of the evaluated host lying on (or inside) the cutter - exactly what the cut
made. Only triangles inside the cutter's box are queried (BVH). Other modifiers get no
highlight (their preview is the silhouette). Computed once per row; the host's geometry is
read once per host and shared.
"""

import copy

import numpy as np

from ...libs.dnmt_draw import meshview

METHODS = [
    ('CONTACT', "Contact", "Booleans and panels: the host faces made by the cut; the cutter itself is not drawn"),
    ('NONE', "None", "No highlight: every utility is drawn as its preview"),
]
TRI_LIMIT = 300000          # above this no highlight


def next_method(method):
    ids = [m[0] for m in METHODS]
    return ids[(ids.index(method) + 1) % len(ids)] if method in ids else ids[0]


def applies(mod):
    """Booleans and DNMT panels get the contact highlight."""
    if mod.type == 'BOOLEAN':
        return True
    return mod.type == 'NODES' and getattr(mod.node_group, "name", "") == "DNMT Panel"


def _centres(preview):
    return preview.coords[preview.tris].mean(axis=1)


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


class Highlight:
    """Host faces made by ``row.mod``; ``preview`` is None when nothing to show.
    ``host_preview``: a shared, untouched MeshPreview of the host (read once per host)."""

    def __init__(self, row, depsgraph, host_preview=None):
        self.preview = None
        self.count = 0
        if not applies(row.mod):
            return
        base = host_preview if host_preview is not None else meshview.MeshPreview(row.host, depsgraph)
        if base.is_bbox or not len(base.tris) or len(base.tris) > TRI_LIMIT:
            return
        size = float(np.linalg.norm(base.coords.max(axis=0) - base.coords.min(axis=0))) or 1.0
        eps = size * 1e-4
        mask = contact_mask(base, row.obj, depsgraph, eps)
        if mask is None or not mask.any():
            return
        tris = base.tris[mask]
        # outline of the region: triangle edges used once
        pairs = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
        unique, counts = np.unique(pairs, axis=0, return_counts=True)
        # lift a hair off the host surface along vertex normals: no z-fighting
        a, b, c = (base.coords[tris[:, i]] for i in range(3))
        normals = np.cross(b - a, c - a)
        vertex_normals = np.zeros_like(base.coords)
        for i in range(3):
            np.add.at(vertex_normals, tris[:, i], normals)
        length = np.linalg.norm(vertex_normals, axis=1)
        length[length < 1e-20] = 1.0
        preview = copy.copy(base)            # own arrays and GPU cache, the base stays intact
        preview._gpu = {}
        preview.weights = None
        preview.coords = (base.coords + vertex_normals / length[:, None] * size * 5e-4).astype(np.float32)
        preview.tris = tris
        preview.edges = unique[counts == 1].astype(np.int32)
        preview.wire_edges = None
        preview._loops = None
        preview.show_points = False
        preview.sharp = np.ones(len(preview.edges), bool)
        self.preview = preview
        self.count = int(mask.sum())

    def draw(self, context, alpha=1.0, pattern="SOLID"):
        """Theme colours of the utility preview (Wire / Faces), fill pattern of the modal (F)."""
        if self.preview is not None:
            self.preview.draw(context, "FACES", alpha=alpha, pattern=pattern)
