"""Highlight the part of the host made by a Boolean / Panel / Bevel / Radial Cutter (Manage Utilities).

ADDED: the faces the modifier made (libs.added_geometry: markers around the modifiers, one
evaluation per host) - boolean walls, panel floors, bevel strips, not the neighbouring faces.
Falls back to CONTACT when the stack loses the markers (a later modifier rebuilt the mesh) or
when nearly the whole surface (by area) looks added (not for a Radial Cutter's Join: its copies
are the result).
CONTACT: faces of the evaluated host lying on the cutter's surface: centre and corners (BVH,
cutter box only). Faces inside the cutter do not count (an Intersect keeps only those).
Both: needle triangles (no area: squashed copies, solver slivers) are left out - their normal is
noise, and they only draw stray lines.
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


ADDED_LIMIT = 0.9           # more than this share of the area "added": not trusted, contact instead
NEEDLE = 1e-3               # triangle area / longest edge^2 below this: a needle, not drawn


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


def _areas(coords, tris):
    """(area, longest edge squared) per triangle."""
    a, b, c = (coords[tris[:, i]].astype(np.float64) for i in range(3))
    area = np.linalg.norm(np.cross(b - a, c - a), axis=1) * 0.5
    longest = np.max([((a - b) ** 2).sum(1), ((b - c) ** 2).sum(1), ((c - a) ** 2).sum(1)], axis=0)
    return area, longest


def solid(coords, tris):
    """Mask of the triangles that are not needles."""
    area, longest = _areas(coords, tris)
    return area > NEEDLE * np.maximum(longest, 1e-30)


def added_share(added, faces):
    """Share of the final surface (by area, needles left out) taken by ``faces``."""
    total = _areas(added.coords, added.tris)[0].sum()
    return float(_areas(added.coords, faces)[0].sum() / total) if total > 0 else 1.0


def _on_surface(surface, points, eps):
    """Points within ``eps`` (world) of the utility's surface; inside does not count."""
    from mathutils import Vector

    local = points @ surface.inverse[:3, :3].T + surface.inverse[:3, 3]
    nearest = local.copy()
    find = surface.bvh.find_nearest
    for index, co in enumerate(local.tolist()):
        location = find(Vector(co))[0]
        if location is not None:
            nearest[index] = location
    world = nearest @ surface.matrix[:3, :3].T + surface.matrix[:3, 3]
    return np.linalg.norm(world - points, axis=1) <= eps


def contact_mask(preview, utility, depsgraph, eps):
    """Triangles of ``preview`` whose centre and corners lie on the utility's surface."""
    surface = meshview.SurfaceDistance(utility, depsgraph)
    if surface.bvh is None:
        return None
    coords = preview.coords.astype(np.float64)
    centres = coords[preview.tris].mean(axis=1)
    # only triangles inside the utility's (padded) box can touch it
    mask = np.all((centres >= surface.lo - eps) & (centres <= surface.hi + eps), axis=1)
    mask &= solid(preview.coords, preview.tris)
    if mask.any():
        mask[mask] = _on_surface(surface, centres[mask], eps)
    if mask.any():
        # a long triangle between two holes has its corners on the cutter, its centre off it;
        # the corners too: a face of the cap with only its centre near the cutter is not on it
        picked = np.flatnonzero(mask)
        corners = preview.tris[picked].reshape(-1)
        unique, inverse = np.unique(corners, return_inverse=True)
        on = _on_surface(surface, coords[unique], eps)[inverse].reshape(-1, 3)
        mask[picked] = on.all(axis=1)
    return mask


def _outline(coords, tris, size):
    """Edges used by one triangle only; corners welded by position first (a solver may leave
    the same corner twice, and every edge between such twins would look like a border)."""
    keys = np.round(coords.astype(np.float64) / (size * 1e-6)).astype(np.int64)
    _unique, first, weld = np.unique(keys, axis=0, return_index=True, return_inverse=True)
    weld = weld.reshape(-1)
    welded = weld[tris]
    welded = welded[(welded[:, 0] != welded[:, 1]) & (welded[:, 1] != welded[:, 2]) & (welded[:, 2] != welded[:, 0])]
    pairs = np.sort(np.concatenate([welded[:, [0, 1]], welded[:, [1, 2]], welded[:, [2, 0]]]), axis=1)
    unique, counts = np.unique(pairs, axis=0, return_counts=True)
    return first[unique[counts == 1]]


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
            if faces is not None:
                faces = faces[solid(added.coords, faces)]
            if faces is not None and len(faces) and (_joins(row.mod) or added_share(added, faces) <= ADDED_LIMIT):
                coords, tris, self.method = added.coords, faces, 'ADDED'
        if tris is None and row.mod.type != 'BEVEL':
            size = float(np.linalg.norm(base.coords.max(axis=0) - base.coords.min(axis=0))) or 1.0
            # a later Weld (default 1 mm) moves the cut corners a little off the cutter
            mask = contact_mask(base, row.obj, depsgraph, max(size * 1e-4, min(1.05e-3, size * 1e-2)))
            if mask is not None and mask.any():
                tris, self.method = base.tris[mask], 'CONTACT'
        if tris is None:
            return
        size = float(np.linalg.norm(coords.max(axis=0) - coords.min(axis=0))) or 1.0
        outline = _outline(coords, tris, size)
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
        preview.edges = outline.astype(np.int32)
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
