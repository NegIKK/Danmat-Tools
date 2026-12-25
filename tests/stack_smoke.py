"""Headless checks of mods/stack_edit.py: Edit Mesh / Restore, picked edges, seam bevels.

    blender -b --factory-startup --python tests/stack_smoke.py
"""

import os
import pathlib
import sys
import tempfile
import types
import time

import bmesh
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
from dnmtools.core import preferences  # noqa: E402
from dnmtools.modules.mods import bevel_data, stack_edit  # noqa: E402
from dnmtools.modules.utilities import nodes, utility_tree  # noqa: E402

addon.register()
ops = bpy.ops.dnmt_mods


def reset():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)


def box(name, loc, size, cuts=0):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    for v in bm.verts:
        v.co = Vector(a * b for a, b in zip(v.co, size))
    if cuts:
        bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=cuts, use_grid_fill=True)
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = loc
    return obj


def activate(obj):
    for other in bpy.context.view_layer.objects:
        other.select_set(other is obj)
    bpy.context.view_layer.objects.active = obj


def info(obj):
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    bm = bmesh.new()
    bm.from_mesh(obj.evaluated_get(dg).data)
    out = (len(bm.verts), len(bm.faces), sum(not e.is_manifold for e in bm.edges), round(bm.calc_volume(), 4))
    bm.free()
    return out


def scene(solver='EXACT', cuts=0, rot=(0, 0, 0), op='DIFFERENCE'):
    """A 2 m box with a 0.8 x 0.5 slot 0.5 deep, then a Mirror-free live stack."""
    reset()
    host = box("Host", (3, 1, 0), (2, 2, 2), cuts)
    host.rotation_euler = rot
    cutter = box("Cut", (0.33, 0.21, 1.0), (0.8, 0.5, 1.0))
    cutter.parent = host
    mod = host.modifiers.new("Slot", 'BOOLEAN')
    mod.object, mod.solver, mod.operation = cutter, solver, op
    cutter.hide_set(True)
    activate(host)
    bpy.context.view_layer.update()
    return host, cutter, mod


def names(obj):
    return [m.type if m.type != 'NODES' else m.node_group.name for m in obj.modifiers]


def pick(temp, test):
    """Edit Mode selection: edges with both ends passing ``test``."""
    bm = bmesh.from_edit_mesh(temp.data)
    for face in bm.faces:
        face.select = False
    for edge in bm.edges:
        edge.select = False
    for edge in bm.edges:
        if all(test(v.co) for v in edge.verts):
            edge.select = True
    bmesh.update_edit_mesh(temp.data)
    return sum(e.select for e in bm.edges)


def rim(co):
    return abs(co.z - 1) < 1e-4 and abs(co.x - 0.33) < 0.401 and abs(co.y - 0.21) < 0.251


# --- Edit Mesh / Restore ----------------------------------------------------------------------------
host, cutter, _mod = scene(rot=(0.3, 0.2, 0.1))
host.modifiers.new("Taper", 'SIMPLE_DEFORM').angle = 0.0
off = host.modifiers.new("Off", 'DISPLACE')
off.show_viewport = False
tail = host.modifiers.new("Tri", 'TRIANGULATE')
host.modifiers.move(host.modifiers.find("Off"), 0)
ALL = ['DISPLACE', 'BOOLEAN', 'SIMPLE_DEFORM', 'TRIANGULATE']
start, original = info(host), host.data
host.modifiers.active = host.modifiers["Slot"]


def shown(obj):
    return "".join("1" if m.show_viewport else "0" for m in obj.modifiers)


check(ops.edit_mesh_here() == {'FINISHED'} and host.mode == 'EDIT', "edit mesh: straight into Edit Mode")
bpy.ops.object.mode_set(mode='OBJECT')
check(names(host) == ['DISPLACE', 'BOOLEAN', 'Edit Mesh', 'SIMPLE_DEFORM', 'TRIANGULATE'] and shown(host) == "00111",
      f"edit mesh: baked ones stay in the list switched off, Edit Mesh after them ({names(host)} {shown(host)})")
check(host.modifiers.active.name == "Edit Mesh", "edit mesh: it is the active modifier")
check(info(host) == start and len(host.data.vertices) == 16, f"edit mesh: the same result ({info(host)})")
cutter.location.x -= 0.2
check(info(host) == start, "edit mesh: the cutter no longer changes it")
cutter.location.x += 0.2
host.data.vertices[0].co.x -= 0.5
host.data.update()
edited = info(host)
check(edited != start, "edit mesh: hand edits go through the live modifiers")
host.modifiers.active = host.modifiers["Slot"]
check(ops.edit_mesh_here() == {'CANCELLED'} and not ops.marks_start.poll() and len(host.modifiers) == 5, "edit mesh: no tools on a baked modifier")
host.modifiers.active = host.modifiers["Edit Mesh"]
check(ops.marks_start(modifier="Slot") == {'CANCELLED'} and ops.edit_mesh_here(modifier="Slot") == {'CANCELLED'}
      and bpy.context.mode == 'OBJECT' and len(host.modifiers) == 5, "edit mesh: nor on a baked modifier given by name")
ops.edit_mesh_here()
check(host.mode == 'EDIT' and len(host.modifiers) == 5, "edit mesh: on Edit Mesh itself - only Edit Mode")
bpy.ops.object.mode_set(mode='OBJECT')
host.modifiers.active = host.modifiers["Taper"]
ops.edit_mesh_here()
bpy.ops.object.mode_set(mode='OBJECT')
check(names(host).count('Edit Mesh') == 2 and shown(host) == "000011" and info(host) == edited, f"edit mesh: a second level ({shown(host)})")
name = bevel_data.new_attr_name()
bevel_data.assign([(host, [0])], name, bevel_data.DEFAULT_PARAMS, smoothing=False)
check(names(host)[-2:] == ['TRIANGULATE', 'BEVEL'] or names(host)[4:6] == ['Edit Mesh', 'BEVEL'], "edit mesh: a new bevel goes after it")
bevel_data.remove_bevel(bpy.context.scene, name)
copy = host.copy()
copy.data = host.data.copy()
bpy.context.scene.collection.objects.link(copy)
check(ops.stack_restore('EXEC_DEFAULT') == {'FINISHED'} and shown(host) == "00111" and info(host) == edited, "restore: one level back, with the edits of the level below")
check(ops.stack_restore('EXEC_DEFAULT') == {'FINISHED'} and names(host) == ALL and shown(host) == "0111", "restore: all modifiers, the one that was off stays off")
check(info(host) == start, "restore: the first result")
check(not ops.stack_restore.poll() and not [k for k in host.keys() if "edit_mesh" in k], "restore: nothing left")
activate(copy)
copy.modifiers.remove(copy.modifiers[4])                # the marker deleted by hand: still a way back
ops.stack_restore('EXEC_DEFAULT')
ops.stack_restore('EXEC_DEFAULT')
check(names(copy) == ALL and info(copy) == start and copy.data is not host.data, "restore: a duplicate, its marker deleted, has its own way back")
host.modifiers["Slot"].show_viewport = False
check(stack_edit.freeze(host, 1) == ["Off", "Slot"], "edit mesh: modifiers that are off are reported")

# a bevel among the baked ones: Clean Up leaves it, its used-up weights are not in the new mesh
host, cutter, mod = scene()
name = bevel_data.new_attr_name()
bevel_data.assign([(host, [0, 1])], name, bevel_data.DEFAULT_PARAMS, smoothing=False)
start = info(host)
stack_edit.freeze(host, 1)
check(name not in host.data.attributes and info(host) == start, "edit mesh: used-up bevel weights are gone")
bevel_data.cleanup(bpy.context.scene)
stack_edit.restore(host)
check(names(host) == ['BOOLEAN', 'BEVEL'] and info(host) == start, "edit mesh: Clean Up keeps a baked bevel, Restore brings it back")

# a node result can have the edge selection stored on points: writing it crashed Blender (Pick Edges, 0.9.32)
reset()
host = box("Host", (0, 0, 0), (2, 2, 2))
host.data.attributes.new(".select_edge", 'BOOLEAN', 'POINT')
host.modifiers.new("Keep", 'DISPLACE').strength = 0.0
bpy.context.view_layer.update()
activate(host)
raw = host.evaluated_get(bpy.context.evaluated_depsgraph_get()).data.attributes.get(".select_edge")
check(raw is not None and raw.domain == 'POINT', "bad flag: the case is there")
ops.marks_start()
check(bpy.context.mode == 'EDIT_MESH' and pick(bpy.context.active_object, lambda co: co.z > 0) == 4, "bad flag: Pick Edges works")
ops.marks_cancel()

# --- picked edges -----------------------------------------------------------------------------------
for solver in ('EXACT', 'MANIFOLD'):
    host, cutter, mod = scene(solver, rot=(0.3, 0.2, 0.1))
    host.modifiers.new("Tri", 'TRIANGULATE')
    host.modifiers.active = mod
    before = info(host)
    ops.marks_start()
    temp = bpy.context.active_object
    check(temp is not host and temp.mode == 'EDIT' and not host.visible_get(), f"{solver} pick: temporary mesh in Edit Mode, the object hidden")
    count = pick(temp, rim)
    check(count == 4, f"{solver} pick: rim of the slot ({count})")
    check(ops.marks_finish(kind='SUPPORT') == {'FINISHED'} and bpy.context.active_object is host and host.visible_get(), f"{solver} pick: back on the object")
    check(names(host) == ['BOOLEAN', 'DNMT Edge Marks', 'BEVEL', 'TRIANGULATE'], f"{solver} pick: bevel right after the modifier ({names(host)})")
    check(not any(o.name.startswith("Pick Edges") for o in bpy.data.objects), f"{solver} pick: the temporary object is gone")
    name = next(iter(bevel_data.bevel_mods(host)))
    after = info(host)
    check(stack_edit.marked_count(host, name) == 4 and after[0] > before[0] and after[2] == 0 and abs(after[3] - before[3]) < 1e-3,
          f"{solver} pick: support loops, closed, the same volume ({before} -> {after})")
    cutter.location.x -= 0.3
    check(stack_edit.marked_count(host, name) == 4 and info(host)[2] == 0, f"{solver} pick: follows the moved cutter")
    cutter.scale = (1.3, 0.8, 1)
    cutter.rotation_euler.z = 0.4
    check(stack_edit.marked_count(host, name) == 4, f"{solver} pick: follows the scaled and turned cutter")
    host.location.x += 5
    check(stack_edit.marked_count(host, name) == 4, f"{solver} pick: moving the object changes nothing")

rows = [r.obj.name for r in utility_tree.rows(host)]
check(rows == ["Cut"], f"pick: Manage Utilities shows the cutter once ({rows})")
check([m.name for _h, m in utility_tree.users(cutter)] == ["Slot"], "pick: marks are not users of the cutter")
bevel_data.cleanup(bpy.context.scene)
check(bevel_data.find_mod(host, name) is not None, "pick: Clean Up keeps the bevel")
host.modifiers.active = bevel_data.marks_mod(host, name)
ops.marks_start()
temp = bpy.context.active_object
bm = bmesh.from_edit_mesh(temp.data)
chosen = [e for e in bm.edges if e.select]
check(len(chosen) == 4, f"change: the marked edges come selected ({len(chosen)})")
chosen[0].select = False
bmesh.update_edit_mesh(temp.data)
objects = len(bpy.data.objects)
ops.marks_finish(kind='BEVEL')
check(names(host) == ['BOOLEAN', 'DNMT Edge Marks', 'BEVEL', 'TRIANGULATE'] and stack_edit.marked_count(host, name) == 3, "change: one edge less, the same bevel")
check(len(bpy.data.objects) == objects - 1, "change: the old marks mesh is gone")
new = bevel_data.make_unique([host], name)
check(stack_edit.marked_count(host, new) == 3, "make unique: the marks write the new attribute")
ops.marks_start(modifier="Slot")
check(ops.marks_cancel() == {'FINISHED'} and bpy.context.active_object is host and host.visible_get(), "cancel: back on the object")
bevel_data.remove_bevel(bpy.context.scene, new)
check(names(host) == ['BOOLEAN', 'TRIANGULATE'], "delete: bevel and marks go together")

# edges not on a cutter keep their place on the object; the order of two bevels
host, cutter, mod = scene()
ops.marks_start()
pick(bpy.context.active_object, lambda co: co.x > 0.99 and co.y > 0.99)
ops.marks_finish(kind='BEVEL')
one = next(iter(bevel_data.bevel_mods(host)))
cutter.location.x -= 0.2
check(stack_edit.marked_count(host, one) == 1, "pick: an edge of the object itself stays")
cutter.location.x += 0.2
ops.marks_start(modifier="Slot")
check(pick(bpy.context.active_object, rim) == 4, "pick: a second set on the same modifier")
ops.marks_finish(kind='BEVEL')
two = next(n for n in bevel_data.bevel_mods(host) if n != one)
check(info(host)[2] == 0 and [bevel_data.mod_attr(m) for m in host.modifiers if m.type == 'BEVEL'] == [two, one], "pick: two bevels after one modifier")
check(stack_edit.marked_count(host, two) == 4 and stack_edit.marked_count(host, one) == 1, "pick: both find their edges")

# --- seam -----------------------------------------------------------------------------------------------
for solver in ('EXACT', 'MANIFOLD'):
    for op, rot in (('DIFFERENCE', (0, 0, 0)), ('DIFFERENCE', (0.3, 0.2, 0.1)), ('UNION', (0, 0, 0))):
        host, cutter, mod = scene(solver, rot=rot, op=op)
        plain = info(host)
        ops.seam_bevel(kind='SUPPORT')
        name = next(iter(bevel_data.bevel_mods(host)))
        label = f"seam {solver} {op}{' turned' if any(rot) else ''}"
        after = info(host)
        check(stack_edit.marked_count(host, name) == 4 and after[2] == 0 and abs(after[3] - plain[3]) < 1e-3, f"{label}: 4 edges, closed, same volume ({plain} -> {after})")
        cutter.location.z += 0.1
        check(stack_edit.marked_count(host, name) == 4, f"{label}: another depth")
        for v in cutter.data.vertices:
            v.co.x *= 1.2
        cutter.data.update()
        check(stack_edit.marked_count(host, name) == 4 and info(host)[2] == 0, f"{label}: the cutter's mesh edited")
host, cutter, mod = scene()
bpy.ops.mesh.primitive_cylinder_add(vertices=48, radius=0.4, depth=1.0, location=(3, 1, 1))
round_cutter = bpy.context.active_object
mod.object = round_cutter
activate(host)
ops.seam_bevel(kind='BEVEL')
name = next(iter(bevel_data.bevel_mods(host)))
check(stack_edit.marked_count(host, name) == 48 and info(host)[2] == 0, f"seam: round cutter ({stack_edit.marked_count(host, name)})")
round_cutter.location.x += 0.9                          # over the side of the box
check(stack_edit.marked_count(host, name) > 20 and info(host)[2] == 0, f"seam: over the object's edge ({stack_edit.marked_count(host, name)}, {info(host)})")

# --- the panel (a stand-in for the layout: background Blender does not draw) ------------------------------
class Layout:
    def __init__(self, texts):
        self.texts = texts

    def label(self, text="", icon='NONE'):
        self.texts.append(text)

    def operator(self, idname, text=None, icon='NONE', depress=False):
        module, name = idname.split(".")
        rna = getattr(getattr(bpy.ops, module), name).get_rna_type()
        self.texts.append(text if text is not None else rna.name)
        return type("Props", (), {})()

    def separator(self):
        pass

    def column(self, **_kw):
        return Layout(self.texts)

    row = column


def panel():
    texts = []
    stack_edit.draw_develop(Layout(texts), bpy.context)
    return texts


def menu(function):
    texts = []
    function(type("Menu", (), {"layout": Layout(texts)})(), bpy.context)
    return texts


host, cutter, mod = scene()
check(panel() == ["After Slot", "Pick Edges", "Seam Bevel", "Seam Support Loops"], f"panel: tools for the active modifier ({panel()})")
check(menu(stack_edit.add_menu) == ["Edit Mesh after Slot"], f"menu: Add Modifier ({menu(stack_edit.add_menu)})")


def right_click(area='PROPERTIES', **button):
    """The menu Blender would show for that button."""
    data = {"active_object": bpy.context.active_object, "area": types.SimpleNamespace(type=area)}
    texts = []
    stack_edit.modifier_menu(types.SimpleNamespace(layout=Layout(texts)), types.SimpleNamespace(**data, **button))
    return texts


ROW = {"button_pointer": host, "button_prop": types.SimpleNamespace(identifier="ml_modifier_active_index")}
prefs = types.SimpleNamespace(modifier_list_menu=True)
get_prefs, preferences.get_prefs = preferences.get_prefs, lambda: prefs
check(right_click(button_pointer=mod) == ["Edit Mesh after Slot"], "right click: a modifier")
check(right_click(button_pointer=cutter) == right_click() == right_click(button_pointer=host.data) == [], "right click: other buttons are untouched")
check(right_click(**ROW) == right_click('VIEW_3D', button_pointer=mod) == ["Edit Mesh after Slot"], "right click: Modifier List")
prefs.modifier_list_menu = False
check(right_click(**ROW) == right_click('VIEW_3D', button_pointer=mod) == [] and right_click(button_pointer=mod) != [],
      "right click: switched off for Modifier List only")
preferences.get_prefs = get_prefs
check(menu(stack_edit.edges_menu) == [], "menu: right click is untouched outside picking")
ops.marks_start()
check(menu(stack_edit.edges_menu)[-1] == "Cancel Picking" and menu(stack_edit.add_menu) == [], "menu: right click while picking")
check(panel() == ["Bevel", "Support Loops", ""], f"panel: while picking ({panel()})")
pick(bpy.context.active_object, lambda co: False)
try:
    result = ops.marks_finish()
except RuntimeError:                                    # a warning report raises from a script
    result = {'CANCELLED'}
check(result == {'CANCELLED'} and bpy.context.mode == 'EDIT_MESH', "pick: nothing selected - picking goes on")
ops.marks_cancel()
ops.edit_mesh_here()
bpy.ops.object.mode_set(mode='OBJECT')
check(menu(stack_edit.add_menu) == ["Edit Mesh", "Restore Modifiers"], f"panel: after Edit Mesh ({panel()})")

# --- a heavy object ---------------------------------------------------------------------------------------
host, cutter, mod = scene('MANIFOLD', cuts=127)


def cost():
    times = []
    for _ in range(3):
        host.update_tag(refresh={'DATA'})
        t = time.perf_counter()
        bpy.context.view_layer.update()
        times.append((time.perf_counter() - t) * 1000)
    return min(times)


base = cost()
ops.seam_bevel(kind='BEVEL')
bevel = host.modifiers[-1]
bevel.show_viewport = False
seam = cost()
count = stack_edit.marked_count(host, next(iter(bevel_data.bevel_mods(host))))
print(f"     {len(host.data.vertices)} vertices: boolean {base:.0f} ms, + seam node {seam - base:.0f} ms, {count} edges")
check(count > 50 and seam - base < 400, "heavy: the seam node keeps up")

addon.unregister()
print(f"\n{len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
