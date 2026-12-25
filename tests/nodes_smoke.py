"""Headless checks of the node modifiers (assets/dnmt_nodes.blend): Attach, Instance, Radial Array,
Distribute, Surface Insert, Support Boolean.

    blender -b --factory-startup --python tests/nodes_smoke.py
"""

import math
import os
import pathlib
import sys
import tempfile

import bpy
from mathutils import Matrix, Vector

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
from dnmtools.libs import main_tools  # noqa: E402
from dnmtools.modules.utilities import bools, detach, nodes, radial, utility_tree  # noqa: E402

addon.register()
scene = bpy.context.scene


def reset():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    for col in list(bpy.data.collections):
        bpy.data.collections.remove(col)


def cube(name, loc=(0, 0, 0), rot=(0, 0, 0), size=1.0, collection=None):
    s = size / 2
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(x, y, z) for x in (-s, s) for y in (-s, s) for z in (-s, s)], [],
                     [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)])
    obj = bpy.data.objects.new(name, mesh)
    (collection or scene.collection).objects.link(obj)
    obj.location, obj.rotation_euler = loc, rot
    bpy.context.view_layer.update()
    return obj


def select(objects, active):
    for obj in bpy.context.view_layer.objects:
        obj.select_set(obj in objects)
    bpy.context.view_layer.objects.active = active


def centers(obj, per=8):
    """World centres of the result's pieces (``per`` vertices each, in vertex order)."""
    obj.update_tag()
    bpy.context.view_layer.update()
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = ev.to_mesh()
    points = [obj.matrix_world @ v.co for v in mesh.vertices]
    ev.to_mesh_clear()
    return [sum(points[i:i + per], Vector()) / per for i in range(0, len(points), per)]


def close(a, b, eps=1e-4):
    return len(a) == len(b) and all((Vector(p) - Vector(q)).length < eps for p, q in zip(a, b))


def same_set(a, b, eps=1e-4):
    return len(a) == len(b) and all(any((Vector(p) - Vector(q)).length < eps for q in b) for p in a)


def put(mod, **values):
    """Set inputs by name (menus by item name in every version)."""
    for name, value in values.items():
        assert nodes.set_input(mod, name.replace("_", " "), value), name
    mod.id_data.update_tag()


def add(kind, objects, active, **kw):
    select(objects, active)
    return bpy.ops.object.dnmt_add_nodes(kind=kind, **kw)


# --- the library ------------------------------------------------------------------------------
for name in nodes.GROUPS.values():
    group = nodes.node_group(name)
    check(group.is_modifier and group.asset_data is None and group.library is None, f"{name}: local, usable as a modifier")
    check(nodes.node_group(name) is group, f"{name}: loaded once")
check(hasattr(bpy.types, nodes.OBJECT_MT_dnmt_nodes.bl_idname), "menu registered")

# --- attach -----------------------------------------------------------------------------------
reset()
host = cube("Host", (1, 0, 0), (0, 0, 0.5))
parts = [cube(f"Part{i}", (3 + i, i, 0), (0.1 * i, 0, 0)) for i in range(3)]
before = [p.matrix_world.copy() for p in parts]
check(add('ATTACH', [host, *parts], host) == {'FINISHED'} and len(host.modifiers) == 1, "attach: three objects, one modifier")
check(same_set(centers(host), [o.matrix_world.translation for o in (host, *parts)]), "attach: everything in its place")
check(close(centers(host)[:1], [host.location]), "attach: the host's geometry stays first")
check(all(p.parent is host and p.hide_render and p.display_type == 'WIRE' for p in parts), "attach: utilities, parented")
check(all((p.matrix_world.translation - m.translation).length < 1e-5 for p, m in zip(parts, before)), "attach: objects did not move")
more = [cube(f"More{i}", (0, 4 + 2 * i, 0)) for i in range(7)]
add('ATTACH', [host, parts[0], *more], host)
mods = [m for m in host.modifiers if nodes.is_group(m, nodes.ATTACH)]
check(len(mods) == 2 and len(centers(host)) == 11, "attach: free slots first, then a second modifier, no doubles")
extra = cube("Extra", (0, 0, 9))
add('ATTACH', [host, extra], host, new_modifier=True, as_utility=False)
check(len(host.modifiers) == 3 and extra.parent is None and extra.display_type == 'TEXTURED', "attach: new modifier, object left alone")
check(main_tools.get_modifier_objects(host) == {*parts, *more, extra}, "attach: all are utilities of the host")

reset()
host = cube("Host")
col = bpy.data.collections.new("Parts")
sub = bpy.data.collections.new("Sub")
scene.collection.children.link(col)
col.children.link(sub)
a, b = cube("A", (3, 0, 0), collection=col), cube("B", (0, 5, 0), (0, 0, 1), collection=sub)
c = cube("C", (0, 0, 7))
add('ATTACH', [host, c], host)
mod = host.modifiers[0]
put(mod, Collection=col)
check(same_set(centers(host), [(0, 0, 0), (3, 0, 0), (0, 5, 0), (0, 0, 7)]), "attach: collection with children + object")
inst = cube("Nested", (0, -4, 0))
add('INSTANCE', [inst, a], a)
put(mod, Object_2=inst)
check(len(centers(host)) == 5, "attach: an instance attaches too")

# weld and the excluded vertex group
reset()
host, side = cube("Host"), cube("Side", (1, 0, 0))
add('ATTACH', [host, side], host)
mod = host.modifiers[0]


def count():
    return len(centers(host, 1))


check(count() == 16, "attach: merge off by default")
put(mod, Merge_by_Distance=True)
check(count() == 12, "attach: touching vertices merged")
group = host.vertex_groups.new(name="keep")
group.add(range(8), 1.0, 'REPLACE')
other = side.vertex_groups.new(name="keep")
other.add(range(8), 1.0, 'REPLACE')
put(mod, Exclude_Group="keep")
check(count() == 16, "attach: excluded vertex group is not merged")

# --- Manage Utilities with several objects in one modifier ---------------------------------------
reset()
host = cube("Host")
parts = [cube(f"Part{i}", (3 + i, 0, 0)) for i in range(3)]
add('ATTACH', [host, *parts], host)
rows = utility_tree.rows(host)
check(len(rows) == 3, "manage: a row per attached object")
check(utility_tree.remove_row(rows[1]) == 'restored' and len(host.modifiers) == 1 and len(centers(host)) == 3, "manage: X lets go of one object only")
check(parts[1].display_type == 'TEXTURED' and parts[1].parent is None, "manage: it is a normal object again")
utility_tree.apply_delete(utility_tree.plan_delete(utility_tree.rows(host)[0]))
check(len(host.modifiers) == 1 and len(centers(host)) == 2, "manage: Shift+X deletes one, the modifier stays")
utility_tree.remove_row(utility_tree.rows(host)[0])
check(len(host.modifiers) == 0, "manage: the last object takes the modifier with it")

col = bpy.data.collections.new("Parts")
scene.collection.children.link(col)
a, b = cube("A", (3, 0, 0), collection=col), cube("B", (5, 0, 0), collection=col)
mod = nodes.add_modifier(host, nodes.ATTACH)
put(mod, Collection=col)
utility_tree.remove_row(next(r for r in utility_tree.rows(host) if r.obj is a))
check(len(host.modifiers) == 1 and col.objects[:] == [b] and a.users_collection, "manage: X takes the object out of the collection")

# detach / attach utilities round trip
reset()
host = cube("Host")
parts = [cube(f"Part{i}", (3 + i, 0, 0)) for i in range(2)]
add('ATTACH', [host, *parts], host)
was = centers(host)
for chosen in (host, parts[1]):
    detach.detach(scene, [chosen])
    check(len(centers(host)) < 3, f"detach {chosen.name}: let go")
    detach.attach(scene)
    check(close(centers(host), was), f"detach {chosen.name}: back as it was")

# --- instance ----------------------------------------------------------------------------------
reset()
src = cube("Src", (4, 0, 0), size=2.0)
src.modifiers.new("Array", 'ARRAY').count = 3
user = cube("User", (0, 5, 0))
add('INSTANCE', [user, src], src)
check(len(centers(user)) == 3 and close(centers(user)[:1], [(0, 5, 0)]), "instance: final geometry at the own transform")
check(user.modifiers[0].name == bools.INSTANCE_GROUP and bools.proxy_source(user) is src, "instance: same group as the proxy")
check(user.modifiers[0].node_group is bools.make_proxy(src).modifiers[0].node_group, "instance: shared with the proxies")
third = cube("Third", (0, -5, 0))
check(add('INSTANCE', [third, src], src) == {'FINISHED'} and bools.proxy_source(third) is src, "instance: one more object gets it")
check(close(centers(third)[:1], [(0, -5, 0)]), "instance: stays in its own place")
parent = cube("Parent", (0, 0, 3), (0, 0, 0.5))
own = bpy.data.collections.new("Own")
scene.collection.children.link(own)
single = cube("Single", (1, 2, 3), (0.2, 0.3, 0.4), collection=own)
single.scale = (1, 2, 1)
single.modifiers.new("Array", 'ARRAY').count = 2
bpy.context.view_layer.update()
bools.parent_keep(single, parent)
bpy.context.view_layer.update()
check(add('INSTANCE', [single], single) == {'FINISHED'}, "instance of one object: runs")
new = bpy.context.view_layer.objects.active
check(new is not single and bools.proxy_source(new) is single and new.select_get() and not single.select_get(),
      f"instance of one object: a new object, selected and active ({new.name})")
check(new.parent is parent and list(new.users_collection) == [own], "instance of one object: same parent and collections")
check(close(centers(new), centers(single)), "instance of one object: same place, modifiers included")
check(not utility_tree.is_proxy(new), "instance of one object: not a boolean proxy")
empty = bpy.data.objects.new("Empty", None)
scene.collection.objects.link(empty)
check(add('INSTANCE', [empty], empty) == {'CANCELLED'}, "instance of one object: refused for an empty")
cutter = cube("Cutter", (4, 0, 0))
bools.bool_objects([src], [cutter], 'DIFFERENCE')
check(add('INSTANCE', [cutter, src], src) == {'CANCELLED'} and bools.proxy_source(cutter) is None, "instance: not on what the original is made of")

# --- radial array -------------------------------------------------------------------------------


def ring(point, center, axis, angles):
    center = Vector(center)
    return [center + Matrix.Rotation(a, 3, Vector(axis)) @ (Vector(point) - center) for a in angles]


full3 = [i * math.tau / 3 for i in range(3)]          # Count 3 by default
reset()
obj = cube("Obj", size=0.2)
obj.data.transform(Matrix.Translation((2, 0, 0)))
add('RADIAL', [obj], obj)
mod = obj.modifiers[0]
check(close(centers(obj), ring((2, 0, 0), (0, 0, 0), (0, 0, 1), full3)), "radial: own pivot, Z, 3 copies by default, first in place")
put(mod, Axis="Y")
check(close(centers(obj), ring((2, 0, 0), (0, 0, 0), (0, 1, 0), full3)), "radial: Y axis")
put(mod, Axis="Z", Spread="Arc", Count=4, Angle=math.pi / 2)
check(close(centers(obj), ring((2, 0, 0), (0, 0, 0), (0, 0, 1), [i * math.pi / 6 for i in range(4)])), "radial: arc reaches the angle")
put(mod, Count=1)
check(close(centers(obj), [(2, 0, 0)]), "radial: arc of one copy")

reset()
obj = cube("Obj", (3, 0, 1), (0.3, 0, 0), size=0.2)
center = cube("Center", (1, 1, 0), (0, math.pi / 2, 0.4))
add('RADIAL', [obj, center], center)
mod = obj.modifiers[0]
own, theirs = obj.matrix_world.to_3x3() @ Vector((0, 0, 1)), center.matrix_world.to_3x3() @ Vector((0, 0, 1))
check(close(centers(obj), ring(obj.location, center.location, own, full3)), "radial: around an object, own axes by default")
put(mod, Axes_Of="Center Object")
check(close(centers(obj), ring(obj.location, center.location, theirs, full3)), "radial: the center object's axes")
center.location = (0, 0, 2)
bpy.context.view_layer.update()
check(close(centers(obj), ring(obj.location, center.location, theirs, full3)), "radial: follows the center object")
obj.scale = (2, 2, 2)
bpy.context.view_layer.update()
check(close(centers(obj), ring(obj.location, center.location, theirs, full3)), "radial: uniform scale keeps the circle")
check(utility_tree.rows(obj)[0].obj is center, "radial: the center is a utility")
utility_tree.apply_delete(utility_tree.plan_delete(utility_tree.rows(obj)[0]))
check(len(obj.modifiers) == 1 and len(centers(obj)) == 3, "radial: deleting the center keeps the array")

reset()
wedge = bpy.data.meshes.new("Wedge")
wedge.from_pydata([(0, 0, 0), (1, 0, 0), (math.cos(math.tau / 6), math.sin(math.tau / 6), 0)], [], [(0, 1, 2)])
obj = bpy.data.objects.new("Wedge", wedge)
scene.collection.objects.link(obj)
bpy.context.view_layer.update()
add('RADIAL', [obj], obj)
put(obj.modifiers[0], Merge_by_Distance=True)
check(len(centers(obj, 1)) == 7, "radial: merged slices share the center and the edges")

# --- bisect: one wedge closes the circle --------------------------------------------------------


def evaluated(obj):
    """(vertices, edges with their face counts) of the result."""
    import bmesh
    obj.update_tag()
    bpy.context.view_layer.update()
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = ev.to_mesh()
    bm = bmesh.new()
    bm.from_mesh(mesh)
    verts = [v.co.copy() for v in bm.verts]
    faces_per_edge = [len(e.link_faces) for e in bm.edges]
    bm.free()
    ev.to_mesh_clear()
    return verts, faces_per_edge


reset()
obj = cube("Block", size=2.0)
obj.data.transform(Matrix.Translation((1, 0, 0)))          # x 0..2, y -1..1
add('RADIAL', [obj], obj)
mod = obj.modifiers[0]
put(mod, Count=4, Bisect=True)
verts, edges = evaluated(obj)
check(edges and all(n == 2 for n in edges), "bisect: closed result, seams welded, no inner faces")
check(max(max(abs(v.x), abs(v.y)) for v in verts) < 2 + 1e-4 and min(v.x for v in verts) < -2 + 1e-4,
      "bisect: four wedges make the whole shape")
put(mod, Count=1)
check(len(evaluated(obj)[0]) == 8, "bisect: one copy - nothing cut")
put(mod, Count=4)
straight = sorted(tuple(round(c, 4) for c in v) for v in evaluated(obj)[0])
put(mod, Wedge_Rotation=math.pi / 4)                       # keeps x 0..2, y 0..1: another shape
turned = sorted(tuple(round(c, 4) for c in v) for v in evaluated(obj)[0])
check(turned != straight and max(max(abs(c) for c in v[:2]) for v in turned) < 2 + 1e-4, "bisect: Wedge Rotation turns the kept wedge")

reset()
half = bpy.data.meshes.new("Half")
half.from_pydata([(x * 0.5, y * 0.5, 0) for y in range(-2, 3) for x in range(-2, 3)], [],
                 [(j * 5 + i, j * 5 + i + 1, (j + 1) * 5 + i + 1, (j + 1) * 5 + i) for j in range(4) for i in range(4)])
obj = bpy.data.objects.new("Half", half)
scene.collection.objects.link(obj)
bpy.context.view_layer.update()
obj.data.vertices[0].co.x = -1.3                            # the -X side differs: it must be cut away
add('RADIAL', [obj], obj)
put(obj.modifiers[0], Count=2, Bisect=True)
verts, edges = evaluated(obj)
check(all(any((v + w).length < 1e-4 for w in verts) for v in verts), "bisect open mesh: +X half turned 180, symmetric")
check(len(verts) == 25 and max(edges) <= 2, "bisect open mesh: seam welded")

reset()
obj = cube("Odd", size=1.0)
obj.data.transform(Matrix.Translation((0.6, 0.2, 0)))      # not symmetric about the wedge's middle
add('RADIAL', [obj], obj, bisect=True)
mod = obj.modifiers[0]
put(mod, Count=4)
check(nodes.input_value(mod, "Mirror Wedge") is True, "mirror wedge: on by default")
verts, edges = evaluated(obj)
check(edges and all(n == 2 for n in edges), "mirror wedge: seams meet on a non-symmetric object")
check(all(any((Vector((v.x, -v.y, v.z)) - w).length < 1e-4 for w in verts) for v in verts), "mirror wedge: kaleidoscope (mirror symmetric)")
put(mod, Mirror_Wedge=False)
check(any(n != 2 for n in evaluated(obj)[1]), "mirror wedge off: whole wedge, open seams on such an object")

reset()
far = cube("Far", loc=(3, 0, 0), size=0.5)
obj = cube("Spoke", size=1.0)                               # on the -X side of its center
add('RADIAL', [obj, far], far, bisect=True)
put(obj.modifiers[0], Count=4)
verts, edges = evaluated(obj)
check(len(verts) >= 32 and all(n == 2 for n in edges), "bisect around another object: the wedge points at the object")

reset()
host = cube("Host", size=4.0)
part = cube("Tooth", loc=(2.0, 0, 0), size=1.0)
part.data.transform(Matrix.Translation((0, 0.3, 0)))        # off-center: the wedge cuts it
add('RADIAL', [part, host], host, bisect=True)
array = part.modifiers[0]
check(nodes.input_value(array, "Bisect") is True, "bisect: F9 option sets it on the array")
put(array, Count=5)
add('ATTACH', [part, host], host)
cutter = radial.cutter_of(host, part)
check(cutter is not None and nodes.input_value(cutter, "Bisect") is True and nodes.input_value(cutter, "Count") == 5,
      "bisect: kept when the array turns into a Radial Cutter")
nodes.set_input(cutter, "Operation", "Difference")
verts, edges = evaluated(host)
check(edges and all(n == 2 for n in edges), "bisect: Radial Cutter Difference gives a closed mesh")
utility_tree.remove_row(next(r for r in utility_tree.rows(host) if r.obj is part))
back = radial.around(part, host)
check(back is not None and nodes.input_value(back, "Bisect") is True, "bisect: kept when X returns the array")

# F9 Copies Join Active: a Radial Cutter (Join) on the host
reset()
host, part = cube("Host", (1, 2, 0), (0, 0, 0.4)), cube("Part", (4, 2, 0), size=0.5)
check(add('RADIAL', [host, part], host, array_selected=True) == {'FINISHED'}, "cutter join: added to the host")
mod = host.modifiers[0]
check(nodes.is_group(mod, nodes.CUTTER) and nodes.input_value(mod, "Operation") == "Join", "cutter join: Radial Cutter, Join")
expected = [tuple(host.location)] + ring(part.location, host.location, (0, 0, 1), full3)
check(close(centers(host), expected), "cutter join: host first, copies around its origin")
check(part.parent is host and part.display_type == 'WIRE', "cutter join: the part is a utility")
third = cube("Third", (0, 0, 0))
put(mod, Center_Object=third)
check(close(centers(host), [tuple(host.location)] + ring(part.location, third.location, (0, 0, 1), full3)), "cutter join: a third object as the center")
put(mod, Axes_Of="Copied Object")
part.rotation_euler = (0.5, 0, 0)
bpy.context.view_layer.update()
axis = part.matrix_world.to_3x3() @ Vector((0, 0, 1))
check(same_set(centers(host)[1:], ring(part.location, third.location, axis, full3)), "cutter join: the copied object's axes")
part.rotation_euler = (0, 0, 0)
put(mod, Axes_Of="This Object")
utility_tree.remove_row(next(r for r in utility_tree.rows(host) if r.obj is part))
back = part.modifiers[0] if part.modifiers else None
check(not host.modifiers and back is not None and nodes.input_value(back, "Center Object") is third,
      "cutter join: X gives the part its Radial Array around the center back")
check(part.display_type == 'TEXTURED', "cutter join: the part is a normal object again")

# set the array up on the part first, attach / cut later: converted, settings kept
for use in ("attach", "bool", "proxy"):
    reset()
    host = cube("Host", (1, 2, 0), (0, 0.3, 0), size=4.0)
    part = cube("Part", (3, 2, 0), (0, 0.3, 0.2), size=0.5)
    add('RADIAL', [part, host], host)
    put(part.modifiers[0], Count=4, Axes_Of="Center Object", Spread="Arc", Angle=1.5)
    was = centers(part)
    if use == "attach":
        add('ATTACH', [host, part], host)
    else:
        made = bools.bool_objects([host], [part], 'DIFFERENCE', proxy=use == "proxy")
        check(len(made['converted']) == 1 and not made['proxies'], f"{use}: reported as converted, no proxy")
    mod = radial.cutter_of(host, part)
    check(mod is not None and not part.modifiers, f"{use}: the array moved onto the host")
    check(nodes.input_value(mod, "Operation") == ("Join" if use == "attach" else "Difference"), f"{use}: operation")
    check(nodes.input_value(mod, "Count") == 4 and nodes.input_value(mod, "Spread") == "Arc"
          and nodes.input_value(mod, "Axes Of") == "This Object" and nodes.input_value(mod, "Center Object") is None,
          f"{use}: settings kept")
    if use == "attach":
        check(same_set(centers(host)[1:], was), f"{use}: the copies where they were")
    else:
        check(len(centers(host, 1)) > 8, f"{use}: the host is cut")
    check(not any(o.type == 'EMPTY' for o in bpy.data.objects), f"{use}: no helper objects")
    host.location.x += 2
    bpy.context.view_layer.update()
    if use == "attach":
        check(same_set(centers(host)[1:], [p + Vector((2, 0, 0)) for p in was]), f"{use}: moves with the host")
    utility_tree.remove_row(next(r for r in utility_tree.rows(host) if r.obj is part))
    check(radial.cutter_of(host, part) is None and nodes.input_value(part.modifiers[0], "Center Object") is host
          and nodes.input_value(part.modifiers[0], "Count") == 4, f"{use}: X - the array is back on the part")
    check(same_set(centers(part), [p + Vector((2, 0, 0)) for p in was]), f"{use}: X - copies in the same place")

# print offset on a converted cut: the Solidify on the part, the copies cut wider
reset()
host = cube("Host", (1, 2, 0), (0, 0.3, 0), size=4.0)
part = cube("Part", (3, 2, 0), (0, 0.3, 0.2), size=0.5)
add('RADIAL', [part, host], host)
put(part.modifiers[0], Count=4)
made = bools.bool_objects([host], [part], 'DIFFERENCE', print_offset=0.05)
from dnmtools.modules.mods import print_offset as po  # noqa: E402
solid = po.get_mod(part)
check(len(made['converted']) == 1 and solid is not None and abs(solid.thickness - 0.05) < 1e-6,
      f"print offset + convert: Solidify on the part ({made['converted']}, {solid and solid.thickness})")
bpy.context.view_layer.update()
with_offset = sorted((round(p.x, 4), round(p.y, 4), round(p.z, 4)) for p in centers(host, 1))
solid.show_viewport = False
host.update_tag()
bpy.context.view_layer.update()
without = sorted((round(p.x, 4), round(p.y, 4), round(p.z, 4)) for p in centers(host, 1))
check(with_offset and with_offset != without, "print offset + convert: the Radial Cutter cuts with the offset")

# the other order: cut first, then Radial Array -> the Boolean becomes a Radial Cutter in its place
reset()
host = cube("Host", size=2.0)
other = host.modifiers.new("Bevel", 'BEVEL')
cut = cube("Cut", (0, 1, 0), size=0.6)
bools.bool_objects([host], [cut], 'UNION', solver='FLOAT')
host.modifiers.move(1, 0)
check(add('RADIAL', [host, cut], host) == {'FINISHED'}, "cut, then array: done")
mod = host.modifiers[0]
check(nodes.is_group(mod, nodes.CUTTER) and host.modifiers[1].type == 'BEVEL', "cut, then array: in the Boolean's place")
check(nodes.input_value(mod, "Operation") == "Union" and nodes.input_value(mod, "Solver") == "Float", "cut, then array: operation and solver")
check(not cut.modifiers and len(centers(host, 1)) > 8, "cut, then array: the host is cut by the copies")
attached = cube("Attached", (0, 3, 0), size=0.3)
add('ATTACH', [host, attached], host)
add('RADIAL', [host, attached], host)
check(radial.cutter_of(host, attached) is not None and not any(nodes.is_group(m, nodes.ATTACH) for m in host.modifiers),
      "attached, then array: Radial Cutter Join, the Attach goes")

# Slice / Panel: refused, nothing changes
reset()
host, cut = cube("Host", size=2.0), cube("Cut", (0, 1, 0), size=0.6)
add('RADIAL', [cut, host], host)
for operation in ('SLICE', 'PANEL'):
    made = bools.bool_objects([host], [cut], operation)
    check(made['refused'] and not made['mods'] and not host.modifiers and cut.modifiers and cut.display_type == 'TEXTURED',
          f"{operation.lower()}: refused, nothing changes")
cut.modifiers.clear()
bools.bool_objects([host], [cut], 'SLICE')
check(add('RADIAL', [host, cut], host) == {'CANCELLED'} and not cut.modifiers, "slice, then array: refused")

reset()
host, part, free = cube("Host"), cube("Part", (2, 0, 0)), cube("Free", (5, 0, 0))
add('RADIAL', [part, free], free)
add('ATTACH', [host, part], host)
check(nodes.input_value(part.modifiers[0], "Center Object") is free, "a center that makes no cycle is left alone")

# a boolean by an object that is the array's center is not "already cut"
reset()
host, cutter = cube("Host", (1, 0, 0)), cube("Cutter")
add('RADIAL', [host, cutter], cutter)
made = bools.bool_objects([host], [cutter], 'DIFFERENCE')
check(len(made['mods']) == 1 and made['mods'][0][1].type == 'BOOLEAN', "boolean by the array's center is a plain Boolean")

# several parts around the active one
reset()
host = cube("Host", size=2.0)
parts = [cube(f"Part{i}", (3, i, 0), size=0.3) for i in range(2)]
check(add('RADIAL', [host, *parts], host) == {'FINISHED'} and not host.modifiers, "radial: the active one is the center only")
check(all(nodes.input_value(p.modifiers[0], "Center Object") is host for p in parts), "radial: every selected around the active")
check(all(len(centers(p)) == 3 for p in parts), "radial: every selected copied")

# a file without the add-on: only node groups and modifiers, nothing else needed
check(not any(o.animation_data for o in bpy.data.objects) and not any(o.type == 'EMPTY' for o in bpy.data.objects),
      "no drivers, no helper objects")

# --- instance to original ----------------------------------------------------------------------
reset()
src = cube("Src", (4, 0, 0), (0, 0, 0.3), size=2.0)
src.modifiers.new("Bevel", 'BEVEL').width = 0.1
hole = cube("Hole", (4.8, 0, 0), size=0.6)
bools.bool_objects([src], [hole], 'DIFFERENCE')
far = cube("Far", (0, 0, 9))
mirror = src.modifiers.new("Mirror", 'MIRROR')
mirror.mirror_object = far
mirror.use_axis[0] = False          # a world-space utility gives another result elsewhere: only shared here
user = cube("User", (0, 6, 1), (0.5, 0, 0))
add('INSTANCE', [user, src], src)
user.modifiers.new("After", 'TRIANGULATE')
before = sorted(tuple(round(c, 4) for c in p) for p in centers(user, 1))
made = nodes.instance_to_original(user)
check(made is not None and len(made) == 1 and made[0] is not hole, "to original: the own cutter copied")
check([m.type for m in user.modifiers] == ['BEVEL', 'BOOLEAN', 'MIRROR', 'TRIANGULATE'], "to original: modifiers in place of the instance")
check(user.modifiers[1].object is made[0] and made[0].parent is user, "to original: the copy cuts the copy, parented")
check(user.modifiers[2].mirror_object is far, "to original: utilities from elsewhere are shared")
check(user.data is not src.data and len(user.data.vertices) == 8, "to original: an own copy of the mesh")
after = sorted(tuple(round(c, 4) for c in p) for p in centers(user, 1))
check(len(after) == len(before) and close(after, before, 1e-3), "to original: the same result")
check(nodes.instance_to_original(user) is None, "to original: nothing left to do")
proxy = bools.make_proxy(src)
check(nodes.instance_to_original(proxy) is not None and len(proxy.data.vertices) == 8, "to original: a proxy too")

# text / curve original: used to leave a single point
bpy.ops.object.text_add(location=(0, -6, 0))
text = bpy.context.active_object
text.data.extrude = 0.1
text.modifiers.new("Bevel", 'BEVEL').width = 0.01
inst = nodes.make_instance(text)
bpy.context.view_layer.update()


def evaluated_size(obj):
    bpy.context.view_layer.update()
    mesh = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
    return len(mesh.vertices), [round(max(v.co[i] for v in mesh.vertices), 4) for i in range(3)]


shown = evaluated_size(inst)
bpy.ops.object.select_all(action='DESELECT')
inst.select_set(True)
bpy.context.view_layer.objects.active = inst
check(bpy.ops.object.dnmt_instance_to_original() == {'FINISHED'} and not inst.modifiers, "make real: button, text original")
check(shown[0] > 8 and evaluated_size(inst) == shown and text.type == 'FONT', f"make real: text keeps its shape ({shown})")
check(not bpy.ops.object.dnmt_instance_to_original.poll(), "make real: button off without an instance")
bpy.ops.object.empty_add()
empty = bpy.context.active_object
inst = nodes.make_instance(empty)
check(nodes.instance_to_original(inst) is None and len(inst.modifiers) == 1, "make real: no geometry in the original, nothing changed")

# --- distribute ---------------------------------------------------------------------------------


def spots(obj):
    return sorted(tuple(round(c, 3) for c in p) for p in centers(obj))


def sizes(obj):
    obj.update_tag()
    bpy.context.view_layer.update()
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = ev.to_mesh()
    zs = [v.co.z for v in mesh.vertices]
    ev.to_mesh_clear()
    return sorted(round(max(zs[i:i + 8]) - min(zs[i:i + 8]), 3) for i in range(0, len(zs), 8))


reset()
item = cube("Stud", size=0.2)
add('DISTRIBUTE', [item], item)
dist = item.modifiers[0]
check(nodes.is_group(dist, nodes.DISTRIBUTE) and len(spots(item)) == 25 and (0, 0, 0) in spots(item),
      "distribute: 5 x 5, a copy at the pivot")
put(dist, X_Count=4, Y_Count=4)
xs = [p[0] for p in spots(item)]
check(len(xs) == 16 and min(xs) == -1 and max(xs) == 2 and (0, 0, 0) in spots(item), "distribute: even count, extra row to +X")
put(dist, Type="Hexagonal", X_Count=3, Y_Count=3)
three = len(spots(item))
put(dist, X_Count=4)
four_x = len(spots(item))
put(dist, X_Count=3, Y_Count=4)
check((three, four_x, len(spots(item))) == (9, 12, 12) and (0, 0, 0) in spots(item), "distribute: hex adds one row / column")
neighbours = [p for p in spots(item) if 0 < Vector(p).length < 1.5]
check(len(neighbours) >= 4 and all(abs(Vector(p).length - 1) < 1e-3 for p in neighbours), "distribute: hex neighbours 1 Spacing away")
put(dist, Anchor="Corner", Type="Square", X_Count=3, Y_Count=2)
check(min(spots(item)) == (0, 0, 0) and max(spots(item)) == (2, 1, 0), "distribute: Corner anchor")
put(dist, Anchor="Center", Fill="Size", Width=2.5, Height=1.0, Spacing=1.0)
check(len(spots(item)) == 6, "distribute: Fill Size (3 x 2 fit)")
put(dist, Fill="Count", X_Count=3, Y_Count=3, Spacing_Y=2.0)
grid = spots(item)
check(sorted({p[0] for p in grid}) == [-1, 0, 1] and sorted({p[1] for p in grid}) == [-2, 0, 2], "distribute: Spacing Y (rows apart)")
put(dist, Type="Hexagonal")
check(sorted({p[1] for p in spots(item)}) == [-1.732, 0, 1.732], "distribute: Spacing Y with hex rows")
put(dist, Type="Square", Spacing_Y=0.0, X_Count=5, Y_Count=5)
put(dist, Fill="Count", Shape="Cylinder", Radius=1.0, Y_Count=1)
ring = spots(item)
check(len(ring) == 6 and all(abs(Vector(p).length - 1) < 1e-3 for p in ring), "distribute: cylinder, no seam (6 on R 1)")
put(dist, Radius=1.1)
check(len(spots(item)) == 7, "distribute: cylinder count follows the radius")
put(dist, Axis="X", Radius=1.0)
check(all(abs(p[0]) < 1e-3 for p in spots(item)), "distribute: cylinder around local X")
put(dist, Axis="Z", Shape="Disc", Y_Count=3)
check(len(spots(item)) == 20, "distribute: disc rings 1 + 6 + 13")
put(dist, Shape="Flat", X_Count=5, Y_Count=1, Falloff="Axis", Start=-2.0, End=2.0)
check(sizes(item) == [0.05, 0.1, 0.15, 0.2], "distribute: axis falloff, zero-size copy culled")
put(dist, Freeze_Z=True)
check(sizes(item) == [0.2, 0.2, 0.2, 0.2], "distribute: Freeze Z")

reset()
arrow = bpy.data.meshes.new("Arrow")
arrow.from_pydata([(0, 0, 0), (0.1, 0, 0), (0, 0, 0.3)], [], [(0, 1, 2)])     # origin, +X tip, +Z tip
pin = bpy.data.objects.new("Pin", arrow)
scene.collection.objects.link(pin)
bpy.context.view_layer.update()
add('DISTRIBUTE', [pin], pin)
put(pin.modifiers[0], Shape="Cylinder", Radius=1.0, Y_Count=2)


def frames(obj):
    obj.update_tag()
    bpy.context.view_layer.update()
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    vs = [v.co.copy() for v in ev.to_mesh().vertices]
    ev.to_mesh_clear()
    return [(vs[i], (vs[i + 1] - vs[i]).normalized(), (vs[i + 2] - vs[i]).normalized()) for i in range(0, len(vs), 3)]


out = [(p, z) for p, _x, z in frames(pin)]
check(len(out) == 12 and all((z - Vector((p.x, p.y, 0)).normalized()).length < 1e-3 for p, z in out),
      "distribute: on the cylinder every copy faces out (its Z = from the axis)")
put(pin.modifiers[0], Shape="Disc", Y_Count=2)
check(all((z - Vector((0, 0, 1))).length < 1e-3 for _p, _x, z in frames(pin)), "distribute: disc copies keep Z up")

reset()
item = cube("Stud", size=0.2)
area = cube("Area", size=2.0)
add('DISTRIBUTE', [item, area], item)
dist = item.modifiers[0]
check(nodes.input_value(dist, "Proximity Object") is area and nodes.input_value(dist, "Falloff") == "Object"
      and area.display_type == 'WIRE' and area.parent is item, "distribute: second object = Proximity Object, utility")
put(dist, X_Count=7, Y_Count=1, Fade=2.0)
check(sizes(item) == [0.1], "distribute: object falloff, 0 on the edge and outside, half inside")
put(dist, Fade=0.5, Invert=True)
check(len(sizes(item)) == 6, "distribute: invert")
put(dist, Invert=False, Realize=False)
ev = item.evaluated_get(bpy.context.evaluated_depsgraph_get())
check(len(ev.to_mesh().vertices) == 0, "distribute: instances (Realize off), no mesh")
ev.to_mesh_clear()
put(dist, Realize=True)
rows = utility_tree.rows(item)
check(any(r.obj is area for r in rows), "distribute: proximity object listed in Manage Utilities")
utility_tree.remove_row(next(r for r in utility_tree.rows(item) if r.obj is area))
check(len(item.modifiers) == 1 and len(spots(item)) == 7, "distribute: X keeps the modifier, full size without the object")

reset()
host = cube("Host", size=4.0)
stud = cube("Stud", size=0.2)
select([stud, host], host)
host.modifiers.new("Cut", 'BOOLEAN').object = stud
add('DISTRIBUTE', [stud, host], stud)
check(nodes.input_value(stud.modifiers[0], "Proximity Object") is None, "distribute: no proximity object that it cuts (cycle)")

# --- surface insert / support boolean -----------------------------------------------------------
def grid(name, n, size, loc, rot=(0, 0, 0), bump=0.0, collection=None):
    """Open n x n patch, the middle points raised by ``bump``."""
    step = size / n
    verts = [(-size / 2 + i * step, -size / 2 + j * step,
              bump if max(abs(i - n / 2), abs(j - n / 2)) < n / 4 else 0.0) for j in range(n + 1) for i in range(n + 1)]
    faces = [(j * (n + 1) + i, j * (n + 1) + i + 1, (j + 1) * (n + 1) + i + 1, (j + 1) * (n + 1) + i)
             for j in range(n) for i in range(n)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    obj = bpy.data.objects.new(name, mesh)
    (collection or scene.collection).objects.link(obj)
    obj.location, obj.rotation_euler = loc, rot
    bpy.context.view_layer.update()
    return obj


def box(name, size=2.0, cuts=2):
    """Closed cube subdivided ``cuts`` times per side."""
    bpy.ops.mesh.primitive_cube_add(size=size)
    obj = bpy.context.object
    obj.name = name
    bpy.ops.object.mode_set(mode='EDIT')
    bpy.ops.mesh.subdivide(number_cuts=cuts)
    bpy.ops.object.mode_set(mode='OBJECT')
    return obj


def shape(obj):
    """(points in object space, open edges, edges of more than two faces) of the result."""
    obj.update_tag()
    bpy.context.view_layer.update()
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    mesh = ev.to_mesh()
    uses = {}
    for poly in mesh.polygons:
        for key in poly.edge_keys:
            uses[key] = uses.get(key, 0) + 1
    points = [v.co.copy() for v in mesh.vertices]
    ev.to_mesh_clear()
    return points, sum(1 for n in uses.values() if n == 1), sum(1 for n in uses.values() if n > 2)


reset()
host = box("Host")
patch = grid("Patch", 8, 0.8, (0.1, -0.05, 1.05), (0, 0, 0.5), bump=0.15)
check(add('INSERT', [host, patch], host) == {'FINISHED'} and nodes.is_group(host.modifiers[0], nodes.SURFACE_INSERT),
      "insert: Surface Insert on the active object")
mod = host.modifiers[0]
check(nodes.input_value(mod, "Object 1") is patch and patch.parent is host and patch.display_type == 'WIRE',
      "insert: the patch in a slot, a utility")
check(nodes.input_value(mod, "Solver") == "Manifold", "insert: prefs solver")
points, open_edges, over = shape(host)
check(open_edges == 0 and over == 0, f"insert: closed, welded result ({open_edges} open, {over} non-manifold edges)")
raised = [p for p in points if p.z > 1.0001]
check(len(raised) == 9 and all(abs(p.z - 1.15) < 1e-4 for p in raised), "insert: edge + 1 ring on the surface, bump kept")
put(mod, Loops=0, Blend_Loops=2, Inner_Part="As Modeled", Height_Offset=0.05)
points, open_edges, _over = shape(host)
heights = sorted({round(p.z, 3) for p in points if p.z > 0.5})
check(open_edges == 0 and heights == [1.0, 1.017, 1.033, 1.2], f"insert: blend rings As Modeled, the rest as it is ({heights})")
put(mod, Loops=1, Blend_Loops=0, Inner_Part="Follow Surface", Height_Offset=0.0)
far = grid("Far", 4, 0.5, (6, 0, 1))
check(add('INSERT', [host, far], host) == {'FINISHED'} and len(host.modifiers) == 1
      and nodes.input_value(mod, "Object 2") is far, "insert: a second patch goes to the free slot")
points, open_edges, _over = shape(host)
check(open_edges == 0 and max(p.x for p in points) < 1.0001, "insert: a patch missing the surface is skipped")

reset()
host = box("Dense", cuts=8)                             # more sections than the insert
before = [v.co.copy() for v in host.data.vertices]
patch = grid("Coarse", 2, 0.7, (0.13, -0.07, 1.0), (0, 0, 0.4))
add('INSERT', [host, patch], host)
mod = host.modifiers[0]
put(mod, Loops=0)
inside = patch.matrix_world.inverted()


def outside(v):
    local = inside @ v
    return not (abs(local.x) < 0.36 and abs(local.y) < 0.36 and v.z > 0.99)


kept = [v for v in before if outside(v)]
points, open_edges, over = shape(host)
lost = [v for v in kept if min((v - p).length for p in points) > 1e-4]
check(open_edges == 0 and over == 0 and not lost,
      f"insert: coarse insert on a dense surface - the surface keeps its points ({len(lost)} moved), seam closed")
count = len(points)
put(mod, Snap_Distance=0.2)
points, open_edges, _over = shape(host)
lost = [v for v in kept if min((v - p).length for p in points) > 1e-4]
check(open_edges == 0 and not lost and len(points) < count,
      f"insert: Snap Distance welds cut points to the insert's edge ({count} -> {len(points)} points), surface points stay")

reset()
host = cube("Low", size=2.0)                            # 8 points: smooth normals point away from the pivot
patch = grid("Patch", 8, 0.6, (0.55, 0.5, 1.3), bump=0.1)
add('INSERT', [host, patch], host)
mod = host.modifiers[0]
bump_xy = sorted((round(v.co.x + 0.55, 4), round(v.co.y + 0.5, 4)) for v in patch.data.vertices if v.co.z > 0.05)
for inner, top in (("Follow Surface", 1.1), ("As Modeled", 1.1)):
    put(mod, Inner_Part=inner)
    points, open_edges, _over = shape(host)
    raised = [p for p in points if p.z > 1.0001]
    xy = sorted((round(p.x, 4), round(p.y, 4)) for p in raised)
    check(open_edges == 0 and xy == bump_xy and all(abs(p.z - top) < 1e-4 for p in raised),
          f"insert: {inner} straight along the insert axis on a low-poly host, edge on the surface")

reset()
bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=1.0, depth=3.0)
cyl = bpy.context.object
patch = grid("Patch", 8, 0.8, (1.3, 0, 0), (0, math.pi / 2, 0), bump=0.1)
add('INSERT', [cyl, patch], cyl)
put(cyl.modifiers[0], Ray_Length=2.0)
points, open_edges, _over = shape(cyl)
radii = [math.hypot(p.x, p.y) for p in points]
check(open_edges == 0 and abs(max(radii) - 1.1) < 1e-3, f"insert: wraps a cylinder, bump above it ({max(radii):.4f})")

reset()
host = cube("Host", size=2.0)
cutter = cube("Cutter", loc=(1.0, 0.0, 1.0), size=0.6)
check(add('SUPPORT', [host, cutter], host) == {'FINISHED'} and nodes.is_group(host.modifiers[0], nodes.SUPPORT_BOOLEAN),
      "support: Support Boolean on the active object")
put(host.modifiers[0], Width=0.1, Loops=2)
points, open_edges, over = shape(host)
top = sorted({round(p.x, 3) for p in points if abs(p.z - 1) < 1e-4 and 0.32 < abs(p.y) < 0.45 and p.x < 0.99})
walls = sorted({round(p.z, 3) for p in points if abs(p.x - 0.7) < 1e-4})
check(open_edges == 0 and over == 0, "support: closed result on a corner")
check(top == [0.6, 0.65] and walls == [0.7, 0.9, 0.95, 1.0], f"support: two loops on the host {top} and on the cut {walls}")
put(host.modifiers[0], Boolean="Union")
points, open_edges, _over = shape(host)
check(open_edges == 0 and max(p.z for p in points) > 1.29, "support: Union")

# --- update the file's groups -------------------------------------------------------------------
reset()
host = cube("Host")
parts = [cube(f"Part{i}", (3 + i, 0, 0)) for i in range(8)]
mod = nodes.add_modifier(host, nodes.ATTACH)
for i, part in enumerate(parts[:5]):
    nodes.set_input(mod, f"Object {i + 1}", part)
old = mod.node_group
for i in range(6, 9):                                   # an Attach of 8 slots in an older file
    old.interface.new_socket(f"Object {i}", in_out='INPUT', socket_type='NodeSocketObject')
for i, part in enumerate(parts[5:]):
    nodes.set_input(mod, f"Object {i + 6}", part)
bpy.ops.object.dnmt_update_nodes()
attach_mods = [m for m in host.modifiers if nodes.is_group(m, nodes.ATTACH)]
check(len(attach_mods) == 2 and main_tools.get_modifier_objects(host) == set(parts),
      "update: Attach of 8 slots -> 5, the rest in a second Attach")
reset()
for name in list(nodes.PUBLIC) + list(nodes.INTERNAL):
    if name in bpy.data.node_groups:
        bpy.data.node_groups.remove(bpy.data.node_groups[name])
spin = cube("Spin", loc=(2, 0, 0))
mod = add_modifier = nodes.add_modifier(spin, nodes.RADIAL)
nodes.set_input(mod, "Count", 7)
nodes.set_input(mod, "Axis", "Y")
old = mod.node_group
old.interface.remove(next(i for i in old.interface.items_tree if getattr(i, "name", "") == "Mirror Wedge"))
check(nodes.input_value(mod, "Mirror Wedge") is None, "update: an outdated group in the file (no Mirror Wedge)")
check(bpy.ops.object.dnmt_update_nodes() == {'FINISHED'}, "update: runs")
group = spin.modifiers[0].node_group
check(group.name == nodes.RADIAL and nodes.input_value(spin.modifiers[0], "Mirror Wedge") is True,
      "update: the add-on's group, new input with its default")
check(nodes.input_value(spin.modifiers[0], "Count") == 7 and nodes.input_value(spin.modifiers[0], "Axis") == "Y",
      "update: settings kept")
check(not any(g.name.endswith("(old)") for g in bpy.data.node_groups), "update: old groups removed")

# --- menus --------------------------------------------------------------------------------------
drawn = bpy.types.VIEW3D_MT_object._dyn_ui_initialize()
check(nodes.menu_item not in drawn and not any(getattr(f, "__module__", "").endswith("bools") for f in drawn),
      "not in the Object menu")
check(nodes.menu_item in bpy.types.OBJECT_MT_modifier_add._dyn_ui_initialize(), "in Add Modifier")

addon.unregister()
check(not hasattr(bpy.types, "OBJECT_OT_dnmt_add_nodes"), "unregister")
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
