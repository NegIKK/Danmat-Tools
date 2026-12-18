"""Highlight the part of the host made by a Boolean / Panel / Bevel / Radial Cutter (Manage Utilities).

ADDED: the faces the modifier made (libs.added_geometry: markers around the modifiers, one
evaluation per host) - boolean walls, panel floors, bevel strips, not the neighbouring faces.
Falls back to CONTACT when the stack loses the markers (a later modifier rebuilt the mesh) or
when nearly everything looks added (not for a Radial Cutter's Join: its copies are the result).
CONTACT: faces of the evaluated host lying on (or inside) the cutter (BVH, cutter box only).
Other modifiers (Attach, Instance, Distribute: whole objects) get no highlight - their preview
is the silhouette.
"""

import copy

import numpy as np

from ...libs.dnmt_draw import meshview

METHODS = [
    ('ADDED', "Added Faces", "Booleans, panels, bevels: the faces the modifier made (one extra evaluation per object)"),
    ('CONTACT', "Contact", "Booleans and panels: the host faces on the cutter's surface"),
    ('NONE', "None", "No highlight: every utility is drawn as its preview"),
]
TRI_LIMIT = 300000          # above this no highlight


def next_method(method):
    ids = [m[0] for m in METHODS]
    return ids[(ids.index(method) + 1) % len(ids)] if method in ids else ids[0]


ADDED_LIMIT = 0.6           # more than this share of the faces "added": not trusted, contact instead


HIGHLIGHT_GROUPS = ("DNMT Panel", "DNMT Radial Cutter")


def _group_name(mod):
    """Node group name without Blender's ".001" suffix (a copy appended twice)."""
    name = getattr(mod.node_group, "name", "") if mod.type == 'NODES' else ""
    base, dot, tail = name.rpartition(".")
    return base if dot and tail.isdigit() else name


def applies(mod):
    """Booleans, bevels, DNMT panels and Radial Cutters get a highlight."""
    if mod.type in {'BOOLEAN', 'BEVEL'}:
        return True
    return _group_name(mod) in HIGHLIGHT_GROUPS


def _joins(mod):
    """A Radial Cutter that joins its copies: they all are new, no share limit."""
    if _group_name(mod) != "DNMT Radial Cutter":
        return False
    from . import nodes

    return nodes.input_value(mod, "Operation") == "Join"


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

    def __init__(self, row, depsgraph, host_preview=None, added=None):
        """``added``: libs.added_geometry.AddedFaces of the host (ADDED method), else contact."""
        self.preview = None
        self.count = 0
        self.method = None
        if not applies(row.mod):
            return
        base = host_preview if host_preview is not None else meshview.MeshPreview(row.host, depsgraph)
        if base.is_bbox or not len(base.tris) or len(base.tris) > TRI_LIMIT:
            return
        coords, tris = base.coords, None
        if added is not None:
            faces = added.faces_of(row.mod.name)
            if faces is not None and (_joins(row.mod) or len(faces) <= ADDED_LIMIT * max(len(added.tris), 1)):
                coords, tris, self.method = added.coords, faces, 'ADDED'
        if tris is None and row.mod.type != 'BEVEL':
            size = float(np.linalg.norm(base.coords.max(axis=0) - base.coords.min(axis=0))) or 1.0
            mask = contact_mask(base, row.obj, depsgraph, size * 1e-4)
            if mask is not None and mask.any():
                tris, self.method = base.tris[mask], 'CONTACT'
        if tris is None:
            return
        size = float(np.linalg.norm(coords.max(axis=0) - coords.min(axis=0))) or 1.0
        # outline of the region: triangle edges used once
        pairs = np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1)
        unique, counts = np.unique(pairs, axis=0, return_counts=True)
        # lift a hair off the host surface along vertex normals: no z-fighting
        a, b, c = (coords[tris[:, i]] for i in range(3))
        normals = np.cross(b - a, c - a)
        vertex_normals = np.zeros_like(coords)
        for i in range(3):
            np.add.at(vertex_normals, tris[:, i], normals)
        length = np.linalg.norm(vertex_normals, axis=1)
        length[length < 1e-20] = 1.0
        preview = copy.copy(base)            # own arrays and GPU cache, the base stays intact
        preview._gpu = {}
        preview.weights = None
        from ...core.preferences import highlight_lift

        preview.coords = (coords + vertex_normals / length[:, None] * highlight_lift(size)).astype(np.float32)
        preview.tris = tris
        preview.edges = unique[counts == 1].astype(np.int32)
        preview.wire_edges = None
        preview._loops = None
        preview.show_points = False
        preview.sharp = np.ones(len(preview.edges), bool)
        self.preview = preview
        self.count = len(tris)

    def draw(self, context, alpha=1.0, pattern="SOLID"):
        """Theme colours of the utility preview (Wire / Faces), fill pattern of the modal (F)."""
        if self.preview is not None:
            self.preview.draw(context, "FACES", alpha=alpha, pattern=pattern)
