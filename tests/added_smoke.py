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

addon.unregister()
check(True, "unregister")
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
