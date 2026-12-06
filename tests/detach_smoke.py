"""Headless checks of Detach Utilities and Light Move.

    blender -b --factory-startup --python tests/detach_smoke.py
"""

import os
import pathlib
import sys
import tempfile

import bmesh
import bpy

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
from dnmtools.modules.utilities import bools, detach  # noqa: E402

addon.register()
scene = bpy.context.scene


def cube(name, loc=(0, 0, 0), size=2.0):
    bpy.ops.mesh.primitive_cube_add(size=size, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    return obj


def geometry(obj):
    bm = bmesh.new()
    bm.from_object(obj, bpy.context.evaluated_depsgraph_get())
    out = (len(bm.verts), round(bm.calc_volume(), 5))
    bm.free()
    return out


updates = {"n": 0, "watch": set()}


def on_update(_scene, depsgraph):
    for u in depsgraph.updates:
        if u.is_updated_geometry and u.id.original in updates["watch"]:
            updates["n"] += 1


bpy.app.handlers.depsgraph_update_post.append(on_update)


def moves(obj, axis=0, steps=3):
    updates["n"] = 0
    for _ in range(steps):
        obj.location[axis] += 0.01
        bpy.context.view_layer.update()
    return updates["n"]


host = cube("Host")
other = cube("Other", (0, 3, 0))
cutter = cube("Cutter", (1, 0, 0), 0.6)
shared = cube("Shared", (0, 1.5, 0), 0.6)
bools.bool_objects([host], [cutter], 'DIFFERENCE', solver='EXACT')
bools.bool_objects([host, other], [shared], 'DIFFERENCE', solver='EXACT')
bools.bool_objects([host], [cube("Panel", (0, 0, 1), 0.5)], 'PANEL', depth=0.05, solver='EXACT')
bools.parent_keep(shared, host)
host.modifiers.new("Bevel", 'BEVEL').use_pin_to_last = True   # not a utility, pinned: restored ones go before it
updates["watch"] = {host, other}
bpy.context.view_layer.update()
before = (geometry(host), geometry(other))
order = [m.name for m in host.modifiers]
check(moves(cutter) > 0, "baseline: moving a cutter re-evaluates the host")
for _ in range(3):
    cutter.location.x -= 0.01
bpy.context.view_layer.update()

# --- cutter -----------------------------------------------------------------------------------
n = detach.detach(scene, [cutter])
bpy.context.view_layer.update()
check(n == 1 and host.modifiers[order[0]].object is None and len(scene.dnmt_detached) == 1, "detach cutter: its pointer cleared, recorded")
check(moves(cutter) == 0, "detach cutter: moving it re-evaluates nothing")
for _ in range(3):
    cutter.location.x -= 0.01
check(detach.is_detached(scene, cutter) and detach.is_detached(scene, host), "detach: both ends flagged")
detach.attach(scene)
bpy.context.view_layer.update()
check(host.modifiers[order[0]].object is cutter and len(scene.dnmt_detached) == 0, "attach: pointer back, records gone")
check((geometry(host), geometry(other)) == before and [m.name for m in host.modifiers] == order, "attach: same geometry, same stack")

# --- host: its utilities and everything parented under it (used by other hosts too) --------
n = detach.detach(scene, [host])
bpy.context.view_layer.update()
check(other.modifiers[0].object is None, "detach host: its child cutter cut loose in other hosts too")
check([m.name for m in host.modifiers] == ["Bevel"], f"detach host: only the utility modifiers removed ({[m.name for m in host.modifiers]})")
check(moves(host, axis=2) == 0, "detach host: moving it re-evaluates nothing")
for _ in range(3):
    host.location.z -= 0.01
detach.attach(scene)
bpy.context.view_layer.update()
check((geometry(host), geometry(other)) == before, f"attach host: everything as before ({geometry(host)}, {geometry(other)})")
check([m.name for m in host.modifiers] == order and host.modifiers[order[-2]].node_group.name == bools.PANEL_GROUP, "attach host: same stack, panel group kept")

# --- panel has no dependency on its own transform -------------------------------------------
group = bpy.data.node_groups[bools.PANEL_GROUP]
check(not any(node.bl_idname == 'GeometryNodeSelfObject' for node in group.nodes), "panel: no Self Object (no re-evaluation on host moves)")

# --- light move ----------------------------------------------------------------------------------
bpy.context.view_layer.objects.active = host
copy = detach.start_light_move(bpy.context, host)
check(copy.data.users == 1 and not copy.modifiers and len(copy.data.vertices) == geometry(host)[0], "light: copy with modifiers applied")
check(not host.visible_get() and not cutter.visible_get() and bpy.context.view_layer.objects.active is copy, "light: original and children hidden, copy active")
check(detach.light_copy_of(host) is copy and detach.light_copy_of(copy) is copy, "light: copy found from both")
copy.location.y += 2.0
start = host.matrix_world.translation.copy()
detach.finish_light_move(bpy.context, copy)
check(abs(host.matrix_world.translation.y - start.y - 2.0) < 1e-5 and host.visible_get() and cutter.visible_get(), "light: original moved into place, shown")
check(not any(o.name.endswith("_light") for o in bpy.data.objects) and not any(m.name.endswith("_light") for m in bpy.data.meshes), "light: no leftovers")

# copy deleted by hand: the next Light Move shows the original again
copy = detach.start_light_move(bpy.context, host)
bpy.data.objects.remove(copy)
check(not host.visible_get(), "light orphan: original hidden after the copy was deleted by hand")
check(detach.recover_orphans() == 1 and host.visible_get() and cutter.visible_get() and "dnmt_light_hidden" not in host, "light orphan: recovered")
addon.unregister()
check(True, "unregister")
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
