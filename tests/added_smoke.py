"""Headless checks of libs.added_geometry and the Added Faces highlight.

    blender -b --factory-startup --python tests/added_smoke.py
"""

import os
import pathlib
import sys
import tempfile

import bpy
import numpy as np

ROOT = pathlib.Path(__file__).resolve().parent.parent
FAILS = []


def check(cond, label):
    print(("ok   " if cond else "FAIL ") + label, flush=True)
    if not cond:
        FAILS.append(label)


tmp = pathlib.Path(tempfile.mkdtemp())
os.symlink(ROOT, tmp / "dnmtools")
sys.path.insert(0, str(tmp))
import dnmtools as addon  # noqa: E402
from dnmtools.libs import added_geometry  # noqa: E402
from dnmtools.libs.dnmt_draw import meshview  # noqa: E402
from dnmtools.modules.utilities import bools, utility_highlight, utility_tree  # noqa: E402

addon.register()


def cube(name, loc=(0, 0, 0), size=2.0):
    bpy.ops.mesh.primitive_cube_add(size=size, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    return obj


def centres(result, name):
    tris = result.faces_of(name)
    return None if tris is None else result.coords[tris].mean(axis=1)


# --- boolean: the walls of the hole, not the host faces around it ----------------------------
host = cube("Host")
hole = cube("Hole", (0, 0, 1), 0.8)                 # a pocket in the top face, 0.4 deep
bools.bool_objects([host], [hole], 'DIFFERENCE', solver='EXACT')
bevel = host.modifiers.new("Bevel", 'BEVEL')
bevel.width, bevel.segments = 0.1, 2
bevel.use_pin_to_last = True
host.modifiers.new("Smooth", 'WEIGHTED_NORMAL')
order = [m.name for m in host.modifiers]
result = added_geometry.analyse(host, [hole.name, "Bevel"])
c = centres(result, hole.name)
check(c is not None and len(c) > 0, "boolean: added faces found")
inside = np.all((np.abs(c[:, 0]) <= 0.51) & (np.abs(c[:, 1]) <= 0.51) & (c[:, 2] >= 0.59) & (c[:, 2] <= 1.0 + 1e-4), axis=0) if c is not None else False
check(bool(np.all(inside)), "boolean: only the pocket (walls, floor, its bevelled rim)")
check(c is not None and not np.any(np.abs(c[:, 2] - 1.0) < 1e-4), "boolean: the top face around the pocket is not marked")
b = centres(result, "Bevel")
check(b is not None and len(b) > 0, "bevel: strips found")
all_c = result.coords[result.tris].mean(axis=1)
flat_top = np.abs(all_c[:, 2] - 1.0) < 1e-4
mask = result.masks["Bevel"]
check(not np.any(mask & flat_top), "bevel: the flat top face itself is not marked")
check([m.name for m in host.modifiers] == order, "analyse: stack restored (pinned modifier respected)")
check(not any(g.name.startswith("DNMT Mark") for g in bpy.data.node_groups), "analyse: no marker node groups left")

# --- highlight uses it --------------------------------------------------------------------------
dg = bpy.context.evaluated_depsgraph_get()
row = next(r for r in utility_tree.rows(host) if r.obj is hole)
hl = utility_highlight.Highlight(row, dg, meshview.MeshPreview(host, dg), result)
check(hl.method == 'ADDED' and hl.count == len(result.faces_of(hole.name)), f"highlight: added faces ({hl.method})")
hl = utility_highlight.Highlight(row, dg, meshview.MeshPreview(host, dg), None)
check(hl.method == 'CONTACT', "highlight: contact without analysis")

# --- mirror after the boolean carries the marks ----------------------------------------------
host.modifiers.new("Mirror", 'MIRROR').use_axis = (False, False, True)
host.location.z = 3.0
bpy.context.view_layer.update()
result = added_geometry.analyse(host, [hole.name])
c = centres(result, hole.name)
check(c is not None and (c[:, 2] > 3.0).any() and (c[:, 2] < 3.0).any(), "mirror after: both pockets marked")

# --- Radial Cutter: the copies' marks, Join without the share limit ---------------------------
from dnmtools.modules.utilities import nodes, radial  # noqa: E402

for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj)
host = cube("Host")
part = cube("Part", (1, 0, 1), 0.4)
for o in bpy.context.view_layer.objects:
    o.select_set(o in (host, part))
bpy.context.view_layer.objects.active = host
bpy.ops.object.dnmt_add_nodes(kind='RADIAL')
bools.bool_objects([host], [part], 'DIFFERENCE')
mod = radial.cutter_of(host, part)
check(mod is not None and utility_highlight.applies(mod), "radial cutter: gets a highlight")
for op in ("Difference", "Union", "Join"):
    nodes.set_input(mod, "Operation", op)
    host.update_tag()
    bpy.context.view_layer.update()
    result = added_geometry.analyse(host, [mod.name])
    dg = bpy.context.evaluated_depsgraph_get()
    row = next(r for r in utility_tree.rows(host) if r.mod.name == mod.name)
    hl = utility_highlight.Highlight(row, dg, meshview.MeshPreview(host, dg), result)
    c = centres(result, mod.name)
    # three copies on a circle of radius 1 around Z, at the top: every marked face near one of them
    near = c is not None and bool(np.all(np.abs(np.hypot(c[:, 0], c[:, 1]) - 1.0) <= 0.3 + 1e-3)) and bool(np.all(c[:, 2] >= 0.8 - 1e-3))
    check(hl.method == 'ADDED' and near, f"radial cutter {op}: added faces, only at the copies ({hl.method})")
    share = utility_highlight.added_share(result, result.faces_of(mod.name))
    check(share <= utility_highlight.ADDED_LIMIT, f"radial cutter {op}: area share {share:.2f}")

# --- perforation: many small holes are most of the triangles, the walls are still the answer --
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj)
plate = cube("Plate")
plate.scale = (1.0, 1.0, 0.1)                       # top z = 0.1
bpy.ops.mesh.primitive_cylinder_add(vertices=64, radius=0.04, depth=1.0, location=(-0.8, -0.8, 0))
holes = bpy.context.active_object
holes.name = "Holes"
for axis in (0, 1):
    arr = holes.modifiers.new(f"Array{axis}", 'ARRAY')
    arr.count, arr.use_relative_offset, arr.use_constant_offset = 9, False, True
    arr.constant_offset_displace = (0.2, 0, 0) if axis == 0 else (0, 0.2, 0)
bools.bool_objects([plate], [holes], 'DIFFERENCE')
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()
row = next(r for r in utility_tree.rows(plate) if r.obj is holes)
base = meshview.MeshPreview(plate, dg)
result = added_geometry.analyse(plate, [row.mod.name])
tri_share = len(result.faces_of(row.mod.name)) / len(result.tris)
for method, added in (("ADDED", result), ("CONTACT", None)):
    hl = utility_highlight.Highlight(row, dg, base, added)
    c = hl.preview.coords[hl.preview.tris].mean(axis=1) if hl.preview is not None else np.zeros((0, 3))
    walls = len(c) > 0 and bool(np.all(np.abs(c[:, 2]) < 0.1 - 1e-4))
    check(hl.method == method and walls, f"perforation {method}: only the hole walls ({hl.method}, {len(c)} tris, {tri_share:.0%} of the triangles)")

# --- intersect: the host is all inside the cutter, contact is only the cutter's surface -------
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj)
host = cube("Host")
bpy.ops.mesh.primitive_uv_sphere_add(radius=1.2, location=(0.6, 0.6, 0.6))
ball = bpy.context.active_object
bools.bool_objects([host], [ball], 'INTERSECT')
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()
row = next(r for r in utility_tree.rows(host) if r.obj is ball)
base = meshview.MeshPreview(host, dg)
hl = utility_highlight.Highlight(row, dg, base, None)
c = hl.preview.coords[hl.preview.tris].mean(axis=1) if hl.preview is not None else np.zeros((0, 3))
on_ball = len(c) > 0 and bool(np.all(np.abs(np.linalg.norm(c - (0.6, 0.6, 0.6), axis=1) - 1.2) < 0.05))
check(hl.method == 'CONTACT' and on_ball and hl.count < len(base.tris), f"intersect contact: only the sphere part ({hl.count} of {len(base.tris)})")

addon.unregister()
check(True, "unregister")
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
