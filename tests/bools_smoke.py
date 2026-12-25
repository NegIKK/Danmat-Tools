"""Headless checks of the DNMT Boolean operator.

    blender -b --factory-startup --python tests/bools_smoke.py
"""

import os
import pathlib
import sys
import tempfile

import bpy
from mathutils import Vector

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
from dnmtools.modules.utilities import bools  # noqa: E402

addon.register()


def reset():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    for mesh in list(bpy.data.meshes):
        bpy.data.meshes.remove(mesh)


def cube(name, loc=(0, 0, 0), size=2.0):
    bpy.ops.mesh.primitive_cube_add(size=size, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    return obj


def select(objs, active):
    for o in bpy.context.view_layer.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = active


def evaluated_volume_verts(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    return len(obj.evaluated_get(dg).data.vertices)


def run(**kw):
    return bpy.ops.object.dnmt_bool('EXEC_DEFAULT', **kw)


# --- Difference: selected cut the active --------------------------------------------------
reset()
host = cube("Host")
a = cube("A", (1, 0, 0), 0.5)
b = cube("B", (-1, 0, 0), 0.5)
select([host, a, b], host)
check(run(operation='DIFFERENCE') == {'FINISHED'}, "difference: finished")
mods = [m for m in host.modifiers if m.type == 'BOOLEAN']
check(len(mods) == 2 and all(m.operation == 'DIFFERENCE' for m in mods), "difference: two booleans on the host")
check(a.name == "D_A" and b.name == "D_B", f"difference: prefix ({a.name}, {b.name})")
check({m.name for m in mods} == {"D_A", "D_B"}, "difference: modifier named as the cutter")
check(a.parent is host and b.parent is host, "difference: cutters parented to the host")
check(a.display_type == 'WIRE' and a.hide_render, "difference: cutter wire, hidden from render")
check((a.matrix_world.translation - Vector((1, 0, 0))).length < 1e-6, "difference: parenting keeps transform")
check(a.select_get() and bpy.context.view_layer.objects.active in (a, b), "difference: cutters selected afterwards")

select([host, a], host)
before = len(host.modifiers)
run(operation='DIFFERENCE')
check(len(host.modifiers) == before, "repeat: the same cutter twice gives no duplicate modifier")

# --- Alt: the active cuts every selected ---------------------------------------------------
reset()
p1, p2 = cube("P1", (0, 0, 0)), cube("P2", (3, 0, 0))
screw = cube("Screw", (1.5, 0, 0), 0.5)
select([p1, p2, screw], screw)
run(operation='UNION', invert=True)
check(all(any(m.type == 'BOOLEAN' and m.object is screw and m.operation == 'UNION' for m in p.modifiers) for p in (p1, p2)),
      "alt: active added to every selected")
check(screw.parent is None and screw.name == "U_Screw", "alt: cutter not parented, U_ prefix")

# --- Shift: proxy -------------------------------------------------------------------------
reset()
host = cube("Host")
screw = cube("Screw", (1, 0, 0), 0.5)
select([host, screw], host)
run(operation='DIFFERENCE', proxy=True)
proxy = host.modifiers[-1].object
dg = bpy.context.evaluated_depsgraph_get()
check(proxy is not screw and len(proxy.data.vertices) == 1 and bools.proxy_source(proxy) is screw, "proxy: one-point mesh instancing the original")
check(len(proxy.evaluated_get(dg).data.vertices) == len(screw.data.vertices), "proxy: evaluated geometry is the original's")
screw.data.vertices[0].co.x += 0.1
screw.data.update()
dg = bpy.context.evaluated_depsgraph_get()
check(abs(proxy.evaluated_get(dg).data.vertices[0].co.x - screw.data.vertices[0].co.x) < 1e-6, "proxy: follows edits of the original")
check(proxy.parent is screw and screw.parent is host, "proxy: proxy -> original -> host")
check(screw.name == "Screw" and screw.display_type == 'TEXTURED', "proxy: original stays a normal object")
check(proxy.name == "D_Screw_proxy" and proxy.display_type == 'WIRE', f"proxy: name and display ({proxy.name})")
check((proxy.matrix_world.translation - screw.matrix_world.translation).length < 1e-6, "proxy: same place as the original")

# --- text cutter: always through a proxy ------------------------------------------------------
reset()
host = cube("Host")
bpy.ops.object.text_add(location=(0, 0, 0.9))
text = bpy.context.active_object
text.data.extrude = 0.2
select([host, text], host)
check(run(operation='DIFFERENCE') == {'FINISHED'}, "text: boolean with a text object")
proxy = host.modifiers[-1].object
check(proxy is not text and proxy.type == 'MESH' and bools.proxy_source(proxy) is text, "text: proxy made without Shift")
check(text.display_type == 'BOUNDS' and text.parent is host and proxy.parent is text, "text: bounds, child of the host, proxy under it")
dg = bpy.context.evaluated_depsgraph_get()
check(len(host.evaluated_get(dg).data.vertices) > 8, "text: letters cut into the host")
from dnmtools.modules.utilities import utility_tree  # noqa: E402
check(utility_tree.make_unique(proxy) and bools.proxy_source(proxy) is None and len(proxy.data.vertices) > 1,
      "U: proxy baked into its own editable mesh")
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj)
check(bpy.data.meshes.get(bools.PROXY_MESH) is None or bpy.data.meshes[bools.PROXY_MESH].users == 0, "proxy point mesh not held")

# --- D: the proxy of a mesh keeps an editable stack ----------------------------------------
reset()
host = cube("Host")
screw = cube("Screw", (0, 0, 1), 0.8)
screw.modifiers.new("Bevel", 'BEVEL').width = 0.05
slot = cube("Slot", (0, 0, 1.4), 0.3)
bools.bool_objects([screw], [slot], 'DIFFERENCE')
slot.hide_set(True)
made = bools.bool_objects([host], [screw], 'DIFFERENCE', proxy=True)
proxy = made['proxies'][0]
bpy.context.view_layer.update()
screw.hide_viewport = True                      # a hidden original works too
before = (evaluated_volume_verts(proxy), evaluated_volume_verts(host))
check(utility_tree.make_unique(proxy) and bools.proxy_source(proxy) is None, "D: the instance goes")
bpy.context.view_layer.update()
check([m.type for m in proxy.modifiers] == ['BEVEL', 'BOOLEAN'] and len(proxy.data.vertices) == 8
      and proxy.data is not screw.data, "D: own base mesh, modifiers copied, nothing applied")
part = proxy.modifiers[1].object
check(part is not slot and part.parent is proxy and part.hide_get(), "D: own copy of the original's cutter, hidden like it")
check((evaluated_volume_verts(proxy), evaluated_volume_verts(host)) == before, "D: the same result on the proxy and the host")
proxy.modifiers[0].segments = 3
check(screw.modifiers[0].segments == 1, "D: the original's stack is separate")
row = next(r for r in utility_tree.rows(host) if r.obj is proxy)
part_name = part.name
check(utility_tree.remove_row(row) == 'deleted' and part_name not in bpy.data.objects and slot.name in bpy.data.objects,
      "X after D: the copied cutter goes with the proxy, the original's stays")

# --- Alt+Shift + print offset: one proxy per host ----------------------------------------
reset()
p1, p2 = cube("P1", (0, 0, 0)), cube("P2", (3, 0, 0))
screw = cube("Screw", (1.5, 0, 0), 0.5)
select([p1, p2, screw], screw)
run(operation='DIFFERENCE', invert=True, proxy=True, print_offset=True, print_offset_value=0.0002)
proxies = [p.modifiers[-1].object for p in (p1, p2)]
check(len(set(proxies)) == 2 and all(px.parent is screw for px in proxies), "alt+shift: own proxy per host, children of the original")
check(screw.parent is None, "alt+shift: original unparented")
po = [px.modifiers.get("print-offset") for px in proxies]
check(all(m is not None and abs(m.thickness - 0.0002) < 1e-9 for m in po), "print offset: Solidify on every proxy")
check(screw.modifiers.get("print-offset") is None, "print offset: not on the original")
check(all(list(px.modifiers).index(px.modifiers["print-offset"]) > list(px.modifiers).index(px.modifiers[bools.INSTANCE_GROUP]) for px in proxies),
      "print offset: after the instance in the stack")

# --- prefs display: bounds / hidden --------------------------------------------------------
reset()
host = cube("Host")
c = cube("C", (1, 0, 0), 0.5)
bools.apply_utility_display(c, 'BOUNDS')
check(c.display_type == 'BOUNDS' and c.visible_get(), "display: bounds")
bools.apply_utility_display(c, 'HIDDEN')
check(c.display_type == 'WIRE' and not c.visible_get(), "display: hidden")

# --- Slice ---------------------------------------------------------------------------------
reset()
host = cube("Host")
c = cube("C", (1, 0, 0), 1.0)
select([host, c], host)
run(operation='SLICE')
piece = bpy.data.objects.get("Host_slice")
check(piece is not None and piece.data is not host.data, "slice: separate copy of the host with its own mesh")
check(host.modifiers[-1].operation == 'DIFFERENCE' and piece.modifiers[-1].operation == 'INTERSECT', "slice: difference on host, intersect on copy")
check(piece.modifiers[-1].object is c, "slice: same cutter")

# --- Panel ---------------------------------------------------------------------------------
reset()
host = cube("Host", size=2.0)
before = evaluated_volume_verts(host)
c = cube("C", (0, 0, 1), 0.8)
select([host, c], host)
check(run(operation='PANEL', depth=0.1) == {'FINISHED'}, "panel: finished")
mod = host.modifiers[-1]
check(mod.type == 'NODES' and mod.node_group.name == bools.PANEL_GROUP, "panel: geometry nodes modifier")
check(c.name == "P_C" and c.parent is host, "panel: P_ prefix, parented")
dg = bpy.context.evaluated_depsgraph_get()
ev = host.evaluated_get(dg).data
zs = sorted({round(v.co.z, 4) for v in ev.vertices})
check(evaluated_volume_verts(host) > before and 0.9 in zs, f"panel: recess of depth 0.1 on top (z levels {zs})")
bounds_top = max(v.co.z for v in ev.vertices)
check(abs(bounds_top - 1.0) < 1e-4, "panel: nothing above the surface when recessed")
from dnmtools.libs.main_tools import modifier_objects  # noqa: E402
check(c in modifier_objects(mod), "panel: cutter counts as a utility of the host")

c2 = cube("C2", (0, 0, -1), 0.8)
select([host, c2], host)
run(operation='PANEL', depth=0.1, raise_panel=True)
dg = bpy.context.evaluated_depsgraph_get()
ev = host.evaluated_get(dg).data
check(abs(min(v.co.z for v in ev.vertices) + 1.1) < 1e-4, "panel raise: bump of 0.1 below the bottom")
check(sorted(g.name for g in bpy.data.node_groups if g.name.startswith(bools.PANEL_GROUP)) == [bools.PANEL_GROUP, bools.SHELL_GROUP], "panel: node groups reused")

# in and out are symmetric on closed shapes, depth in world units
import bmesh  # noqa: E402


def volume(obj):
    bm = bmesh.new()
    bm.from_object(obj, bpy.context.evaluated_depsgraph_get())
    bm.transform(obj.matrix_world)
    v = bm.calc_volume(signed=True)
    bm.free()
    return v


for shape in ("cube", "sphere", "scaled"):
    deltas = []
    for raise_ in (False, True):
        reset()
        if shape == "sphere":
            bpy.ops.mesh.primitive_uv_sphere_add(radius=1)
        else:
            bpy.ops.mesh.primitive_cube_add(size=2 if shape == "cube" else 2 / 3)
            if shape == "scaled":
                bpy.context.active_object.scale = (3, 3, 3)
        host = bpy.context.active_object
        bpy.context.view_layer.update()
        before = volume(host)
        c = cube("C", (0, 0, 1), 0.6)
        bools.bool_objects([host], [c], 'PANEL', depth=0.1, raise_=raise_)
        deltas.append(volume(host) - before)
    check(deltas[0] < 0 < deltas[1] and abs(deltas[0] + deltas[1]) < 0.003 and abs(deltas[1] - 0.036) < 0.003,
          f"panel {shape}: in and out symmetric, world depth ({deltas[0]:+.4f}, {deltas[1]:+.4f})")

# messy host (booleans + bevel before the panel, like a real model): clean result with every solver
reset()
host = cube("Host", (1.0, 0, 0), 2.0)
for i, loc in enumerate(((1.8, 0.6, 0.6), (1.7, -0.7, -0.4), (0.4, 0.0, 1.0))):
    bools.bool_objects([host], [cube(f"N{i}", loc, 0.5)], 'DIFFERENCE', solver='EXACT')
bevel = host.modifiers.new("Bevel", 'BEVEL')
bevel.width, bevel.segments = 0.05, 2
bpy.ops.mesh.primitive_uv_sphere_add(radius=0.4, location=(1.4, 0.3, 1.0))
blob = bpy.context.active_object
bpy.context.view_layer.update()
before = volume(host)
bm = bmesh.new()
bm.from_object(host, bpy.context.evaluated_depsgraph_get())
check(all(e.is_manifold for e in bm.edges), "panel messy host: closed input")
bm.free()
for raise_ in (True, False):
    bools.bool_objects([host], [blob], 'PANEL', depth=0.05, raise_=raise_, solver='EXACT') if raise_ else None
    mod = host.modifiers[-1]
    bools.set_gn_input(mod, "Raise", raise_)
    for solver in (bools.PANEL_SOLVERS if hasattr(mod, "properties") else ("Exact",)):   # menu values: 5.2+
        bools.set_gn_input(mod, "Solver", solver)
        host.update_tag()
        bpy.context.view_layer.update()
        bm = bmesh.new()
        bm.from_object(host, bpy.context.evaluated_depsgraph_get())
        broken = sum(1 for e in bm.edges if not e.is_manifold)
        bm.free()
        delta = volume(host) - before
        # Float is the fragile solver by design: only the direction is checked for it
        ok = (broken == 0 or solver == "Float") and (delta > 0.003 if raise_ else delta < -0.003)
        check(ok, f"panel messy host {'raise' if raise_ else 'in'} {solver}: closed, right direction (open edges {broken}, {delta:+.4f})")

# a file saved with an older panel is upgraded on load
group = bpy.data.node_groups[bools.PANEL_GROUP]
group["dnmt_version"] = 2
check(bools.upgrade_panels() and group["dnmt_version"] == bools.PANEL_VERSION and not bools.upgrade_panels(), "panel: upgraded once when loaded")

# an old file's panel group is rebuilt in place
group = bpy.data.node_groups[bools.PANEL_GROUP]
group["dnmt_version"] = 2
check(bools.panel_node_group() is group and group["dnmt_version"] == bools.PANEL_VERSION, "panel: old node group upgraded in place")

# --- poll ------------------------------------------------------------------------------------
reset()
host = cube("Host")
select([host], host)
check(not bpy.ops.object.dnmt_bool.poll(), "poll: one object -> no")

addon.unregister()
check(True, "unregister")
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
