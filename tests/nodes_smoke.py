"""Headless checks of the node modifiers (assets/dnmt_nodes.blend): Attach, Instance, Radial Array.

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
from dnmtools.modules.utilities import bools, detach, nodes, utility_tree  # noqa: E402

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
    """Set inputs by name; menus before 5.2 take an item number."""
    for name, value in values.items():
        name = name.replace("_", " ")
        if isinstance(value, str) and value in MENU_ITEMS and not hasattr(mod, "properties"):
            item = next(i for i in mod.node_group.interface.items_tree if i.name == name)
            first = FIRST_ITEM.setdefault(name, mod[item.identifier] - MENU_ITEMS[item.default_value])
            mod[item.identifier] = first + MENU_ITEMS[value]
        else:
            assert bools.set_gn_input(mod, name, value), name
    mod.id_data.update_tag()


FIRST_ITEM = {}      # number of a menu's first item, from the default of a fresh modifier (before 5.2)
MENU_ITEMS = {"X": 0, "Y": 1, "Z": 2, "This Object": 0, "Center Object": 1, "Full Circle": 0, "Arc": 1}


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
add('INSTANCE', [inst, a], inst)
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
add('INSTANCE', [user, src], user)
check(len(centers(user)) == 3 and close(centers(user)[:1], [(0, 5, 0)]), "instance: final geometry at the own transform")
check(user.modifiers[0].name == bools.INSTANCE_GROUP and bools.proxy_source(user) is src, "instance: same group as the proxy")
check(user.modifiers[0].node_group is bools.make_proxy(src).modifiers[0].node_group, "instance: shared with the proxies")
third = cube("Third")
check(add('INSTANCE', [user, src, third], user) == {'CANCELLED'}, "instance: two sources refused")

# --- radial array -------------------------------------------------------------------------------


def ring(point, center, axis, angles):
    center = Vector(center)
    return [center + Matrix.Rotation(a, 3, Vector(axis)) @ (Vector(point) - center) for a in angles]


full6 = [i * math.tau / 6 for i in range(6)]
reset()
obj = cube("Obj", size=0.2)
obj.data.transform(Matrix.Translation((2, 0, 0)))
add('RADIAL', [obj], obj)
mod = obj.modifiers[0]
check(close(centers(obj), ring((2, 0, 0), (0, 0, 0), (0, 0, 1), full6)), "radial: own pivot, Z, 6 copies, first in place")
put(mod, Axis="Y")
check(close(centers(obj), ring((2, 0, 0), (0, 0, 0), (0, 1, 0), full6)), "radial: Y axis")
put(mod, Axis="Z", Spread="Arc", Count=4, Angle=math.pi / 2)
check(close(centers(obj), ring((2, 0, 0), (0, 0, 0), (0, 0, 1), [i * math.pi / 6 for i in range(4)])), "radial: arc reaches the angle")
put(mod, Count=1)
check(close(centers(obj), [(2, 0, 0)]), "radial: arc of one copy")

reset()
obj = cube("Obj", (3, 0, 1), (0.3, 0, 0), size=0.2)
center = cube("Center", (1, 1, 0), (0, math.pi / 2, 0.4))
add('RADIAL', [obj, center], obj)
mod = obj.modifiers[0]
own, theirs = obj.matrix_world.to_3x3() @ Vector((0, 0, 1)), center.matrix_world.to_3x3() @ Vector((0, 0, 1))
check(close(centers(obj), ring(obj.location, center.location, own, full6)), "radial: around an object, own axes by default")
put(mod, Axes_Of="Center Object")
check(close(centers(obj), ring(obj.location, center.location, theirs, full6)), "radial: the center object's axes")
center.location = (0, 0, 2)
bpy.context.view_layer.update()
check(close(centers(obj), ring(obj.location, center.location, theirs, full6)), "radial: follows the center object")
obj.scale = (2, 2, 2)
bpy.context.view_layer.update()
check(close(centers(obj), ring(obj.location, center.location, theirs, full6)), "radial: uniform scale keeps the circle")
check(utility_tree.rows(obj)[0].obj is center, "radial: the center is a utility")
utility_tree.apply_delete(utility_tree.plan_delete(utility_tree.rows(obj)[0]))
check(len(obj.modifiers) == 1 and len(centers(obj)) == 6, "radial: deleting the center keeps the array")

reset()
wedge = bpy.data.meshes.new("Wedge")
wedge.from_pydata([(0, 0, 0), (1, 0, 0), (math.cos(math.tau / 6), math.sin(math.tau / 6), 0)], [], [(0, 1, 2)])
obj = bpy.data.objects.new("Wedge", wedge)
scene.collection.objects.link(obj)
bpy.context.view_layer.update()
add('RADIAL', [obj], obj)
put(obj.modifiers[0], Merge_by_Distance=True)
check(len(centers(obj, 1)) == 7, "radial: merged slices share the center and the edges")

# the array of another object lives on the host
reset()
host, part = cube("Host", (1, 2, 0), (0, 0, 0.4)), cube("Part", (4, 2, 0), size=0.5)
check(add('RADIAL', [host, part], host, array_selected=True) == {'FINISHED'}, "radial other: added to the host")
mod = host.modifiers[0]
expected = [tuple(host.location)] + ring(part.location, host.location, (0, 0, 1), full6)
check(close(centers(host), expected), "radial other: host first, copies around its origin")
check(part.parent is host and part.display_type == 'WIRE', "radial other: the part is a utility")
third = cube("Third", (0, 0, 0))
put(mod, Center_Object=third)
check(close(centers(host), [tuple(host.location)] + ring(part.location, third.location, (0, 0, 1), full6)), "radial other: a third object as the center")
utility_tree.remove_row(next(r for r in utility_tree.rows(host) if r.obj is part))
check(len(host.modifiers) == 0, "radial other: X on the copied object removes the modifier")

# set the array up on the part first, attach / cut later: no cycle, no new setup
for use in ("attach", "bool", "proxy"):
    reset()
    host = cube("Host", (1, 2, 0), (0, 0.3, 0), size=4.0)
    part = cube("Part", (3, 2, 0), (0, 0.3, 0.2), size=0.5)
    add('RADIAL', [part, host], part)
    mod = part.modifiers[0]
    put(mod, Count=4, Axes_Of="Center Object")
    was = centers(part)
    if use == "attach":
        add('ATTACH', [host, part], host)
    else:
        bools.bool_objects([host], [part], 'DIFFERENCE', proxy=use == "proxy")
    bpy.context.view_layer.update()
    center = nodes.input_value(mod, "Center Object")
    check(center is not host and nodes.is_center(center) and center.parent is host, f"{use}: the host as center became its Empty")
    check(close(centers(part), was) and nodes.input_value(mod, "Count") == 4, f"{use}: the array did not change")
    n = len(centers(host, 1))
    check(n == (40 if use == "attach" else 8 + 4 * 8), f"{use}: the host sees all copies ({n} vertices)")
    host.location.x += 2
    bpy.context.view_layer.update()
    check(same_set(centers(part), [p + Vector((2, 0, 0)) for p in was]), f"{use}: moves with the host")
    # the other order: used by the host already, then arrayed around it
    part.modifiers.clear()
    add('RADIAL', [part, host], part)
    check(nodes.input_value(part.modifiers[0], "Center Object") is center, f"{use}: arrayed afterwards - the same Empty")

reset()
host, part, free = cube("Host"), cube("Part", (2, 0, 0)), cube("Free", (5, 0, 0))
add('RADIAL', [part, free], part)
add('ATTACH', [host, part], host)
check(nodes.input_value(part.modifiers[0], "Center Object") is free, "a center that makes no cycle is left alone")
add('RADIAL', [free, host], free)
put(part.modifiers[0], Center_Object=host)
put(free.modifiers[0], Center_Object=host)
add('ATTACH', [host, free, part], host)
center = nodes.input_value(part.modifiers[0], "Center Object")
check(nodes.is_center(center) and nodes.input_value(free.modifiers[0], "Center Object") is center, "attach again repairs a center set by hand; one Empty per host")
utility_tree.remove_row(utility_tree.rows(part)[0])
check(center.name in bpy.data.objects, "manage: a shared Empty stays")
check(utility_tree.remove_row(utility_tree.rows(free)[0]) == 'deleted' and not any(nodes.is_center(o) for o in bpy.data.objects), "manage: the last user takes the Empty with it")

# a boolean by an object that is the array's center is not "already cut"
reset()
host, cutter = cube("Host", (1, 0, 0)), cube("Cutter")
add('RADIAL', [host, cutter], host)
made = bools.bool_objects([host], [cutter], 'DIFFERENCE')
check(len(made['mods']) == 1, "boolean by the array's center is added")

addon.unregister()
check(not hasattr(bpy.types, "OBJECT_OT_dnmt_add_nodes"), "unregister")
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
