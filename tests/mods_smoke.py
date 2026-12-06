"""Headless check in real Blender:

    blender -b --factory-startup --python tests/mods_smoke.py

Links DNMTools into a temp folder as ``dnmtools``, registers it and runs the data layer of bevels and print offset on real meshes. The modal and
drawing need a window: see TESTING.md.
"""

import os
import pathlib
import sys
import tempfile
import traceback

import bmesh
import bpy

ROOT = pathlib.Path(__file__).resolve().parent.parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix="dnmt_mods_"))
os.symlink(ROOT, TMP / "dnmtools")   # the repo folder name has a space
sys.path.insert(0, str(TMP))

failed = 0


def check(condition, text):
    global failed
    print(("ok   " if condition else "FAIL ") + text)
    failed += 0 if condition else 1


def evaluated_verts(obj):
    depsgraph = bpy.context.evaluated_depsgraph_get()
    return len(obj.evaluated_get(depsgraph).data.vertices)


def select_edges(obj, indices):
    bm = bmesh.from_edit_mesh(obj.data)
    bm.edges.ensure_lookup_table()
    for face in bm.faces:
        face.select = False
    for edge in bm.edges:
        edge.select = False
    for vert in bm.verts:
        vert.select = False
    for index in indices:
        bm.edges[index].select = True
    bm.select_flush_mode()
    bmesh.update_edit_mesh(obj.data)


def top_ring(obj):
    """Indices of the 4 edges around the top face of a cube."""
    bm = bmesh.from_edit_mesh(obj.data)
    bm.edges.ensure_lookup_table()
    return sorted(e.index for e in bm.edges if all(v.co.z > 0 for v in e.verts))


def run():
    import dnmtools as dnmt_modifiers
    from dnmtools.modules.mods import bevel_data, bevel_modal, bevel_view, print_offset, pure

    dnmt_modifiers.register()
    check(hasattr(bpy.types.Scene, "dnmt_mods"), "registered")
    from dnmtools.ui import panels as host_panels
    from dnmtools.modules.mods import panels as mods_panels

    host_panels.apply_category("DNMT")
    check(mods_panels.DNMTMODS_PT_bevels.bl_category == "DNMT", "mods panels follow the DNMTools tab")
    host_panels.apply_category("Tool")
    scene = bpy.context.scene
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)

    bpy.ops.mesh.primitive_cube_add(location=(0, 0, 0))
    a = bpy.context.active_object
    bpy.ops.mesh.primitive_cube_add(location=(4, 0, 0))
    b = bpy.context.active_object
    a.select_set(True)
    base_a = evaluated_verts(a)

    bpy.ops.object.mode_set(mode="EDIT")
    objects = bevel_modal.edit_objects(bpy.context)
    check(len(objects) == 2, f"two objects in edit mode ({len(objects)})")
    ring_a, ring_b = top_ring(a), top_ring(b)
    select_edges(a, ring_a)
    select_edges(b, ring_b[:2])

    rows, touched = bevel_modal.analyse(objects)
    check(touched == [] and pure.decide(touched, False)[0] == "new", "fresh selection -> new bevel")
    name = bevel_data.new_attr_name()
    params = dict(bevel_data.DEFAULT_PARAMS, width=0.1, segments=2)
    change = bevel_data.assign([(o, sel) for o, sel, _m in rows], name, params, smoothing=True)
    check(name == "dnmt_bevel_1", f"first bevel name {name}")
    check(bevel_data.find_mod(a, name) is not None and bevel_data.find_mod(b, name) is not None, "modifier on both objects")
    check(sorted(change.new_mods) == sorted([a.name, b.name]), "change records new modifiers")
    check(set(bevel_data.membership(a)[name]) == set(ring_a), "edges of A in the attribute")
    check(len(bevel_data.group_objects(scene, name)) == 2, "group spans both objects")
    check(bevel_data.has_smoothing(a), "Smooth by Angle added in edit mode")
    stack = [m.name for m in a.modifiers]
    check(stack.index(pure.mod_name(1)) < len(stack) - 1 or len(stack) == 1, f"bevel before smoothing {stack}")

    # extend: one bevel edge + empty edges on B
    select_edges(b, ring_b)
    rows, touched = bevel_modal.analyse(objects)
    check(touched == [name], f"touched one bevel {touched}")
    check(pure.decide(touched, False) == ("extend", name), "extend existing")
    plan = [(o, pure.classify(sel, m)[1]) for o, sel, m in rows]
    extend = bevel_data.assign(plan, name, params)
    check(set(bevel_data.membership(b)[name]) == set(ring_b), "B edges added to the bevel")
    check(extend.edge_count == 2 and not extend.new_mods, f"extend changed 2 edges ({extend.edge_count})")
    extend.revert()
    check(len(bevel_data.membership(b)[name]) == 2, "extend reverted")

    # second bevel overlapping -> pick
    select_edges(a, ring_a[:1])
    second = bevel_data.new_attr_name()
    bevel_data.assign([(a, {ring_a[0]})], second, params)
    check(second == "dnmt_bevel_2", "second bevel numbered 2")
    select_edges(a, ring_a[:1])
    rows, touched = bevel_modal.analyse(objects)
    check(pure.decide(touched, False)[0] == "pick", f"edge in two bevels -> pick {touched}")
    stack = [m.name for m in a.modifiers if m.type == "BEVEL"]
    check(stack == [pure.mod_name(1), pure.mod_name(2)], f"bevels in creation order {stack}")

    # parameters shared through the group
    for obj in bevel_data.group_objects(scene, name):
        bevel_data.write_params(bevel_data.find_mod(obj, name), {"width": 0.2})
    check(abs(bevel_data.find_mod(b, name).width - 0.2) < 1e-6, "group write")

    # unassign
    select_edges(a, ring_a[:1])
    taken = bevel_data.unassign_selected([a])
    check(taken == 2, f"edge taken out of both bevels ({taken})")
    check(bevel_data.find_mod(a, second) is None and second not in bevel_data.attrs(a), "empty bevel removed from A")

    # X in Edit Mode: only the selected edges leave this bevel, the rest of it stays
    members = bevel_data.membership(a, [name])[name]
    one = sorted(members)[:1]
    select_edges(a, one)
    select_edges(b, [])
    taken = bevel_data.remove_from_selected_edges([a, b], name)
    left = bevel_data.membership(a, [name])[name]
    check(taken == 1 and left == members - set(one) and bevel_data.find_mod(a, name) is not None,
          f"remove from selected edges: one edge out, bevel stays ({taken})")
    check(bevel_data.find_mod(b, name) is not None, "remove from selected edges: other object untouched")
    bevel_data.set_edges(a, name, one, 1.0)

    # view data (edit mode and object mode)
    entry = bevel_view._compute(a)
    check(len(entry["bevels"].get(name, {}).get("anchors", [])) == 1, "one chain -> one dot (edit mode)")
    bpy.ops.object.mode_set(mode="OBJECT")
    check(evaluated_verts(a) > base_a, f"bevel visible in object mode ({base_a} -> {evaluated_verts(a)})")
    entry = bevel_view._compute(a)
    check(len(entry["bevels"].get(name, {}).get("anchors", [])) == 1, "one chain -> one dot (object mode)")
    check(set(bevel_data.membership(a)[name]) == {i for i in ring_a if i != ring_a[0]}, "object mode membership")

    # change.revert of the first creation (object mode)
    change.revert()
    check(bevel_data.find_mod(a, name) is None and name not in bevel_data.attrs(a), "creation reverted on A")
    check(not bevel_data.has_smoothing(a), "smoothing reverted")

    # cleanup + remove_bevel
    bevel_data.set_edges(a, "dnmt_bevel_9", [0], 1.0)
    attrs, mods = bevel_data.cleanup(scene)
    check(attrs >= 1 and "dnmt_bevel_9" not in bevel_data.attrs(a), f"cleanup removed orphan attribute ({attrs}, {mods})")
    bevel_data.assign([(a, {0, 1})], "dnmt_bevel_5", params)
    bevel_data.assign([(b, {0})], "dnmt_bevel_5", params)
    check(bevel_data.remove_bevel(scene, "dnmt_bevel_5") == 2, "remove_bevel on both")
    check(bevel_data.new_attr_name() == "dnmt_bevel_1", f"no bevels left -> numbering restarts ({bevel_data.new_attr_name()})")

    # operators
    bpy.ops.object.select_all(action="DESELECT")
    a.select_set(True)
    bpy.context.view_layer.objects.active = a
    check(bpy.ops.dnmt_mods.bevel_cleanup() == {"FINISHED"}, "cleanup operator")

    # print offset
    s = scene.dnmt_mods
    check(abs(s.print_offset - 0.0001) < 1e-9, "default offset 0.1 mm")
    a.select_set(True)
    b.select_set(True)
    check(bpy.ops.dnmt_mods.print_add() == {"FINISHED"}, "print add")
    mod = print_offset.get_mod(a)
    check(mod is not None and mod.use_rim_only and mod.use_rim and mod.offset == 1.0, "solidify settings")
    check(abs(mod.thickness - 0.0001) < 1e-9, "thickness = global")
    s.print_scope = "ALL"
    s.print_offset = 0.0002
    check(abs(print_offset.get_mod(b).thickness - 0.0002) < 1e-9, "global writes to all in scope")
    print_offset.get_mod(b).thickness = 0.0003
    print_offset.sync(scene)
    check(len(s.print_groups) == 2, f"two groups ({len(s.print_groups)})")
    group_b = next(i for i in s.print_groups if pure.same_value(i.value, 0.0003))
    group_b.name = "tight"
    check(print_offset.name_for(scene, 0.0003) == "tight", "group name stored")
    group_b.value = 0.0004
    check(abs(print_offset.get_mod(b).thickness - 0.0004) < 1e-9, "group value writes members")
    check(print_offset.name_for(scene, 0.0004) == "tight", "name follows the value")
    check(abs(print_offset.get_mod(a).thickness - 0.0002) < 1e-9, "other group untouched")
    check(bpy.ops.dnmt_mods.print_merge("EXEC_DEFAULT", value=0.0004, target=0.0002) == {"FINISHED"}, "merge operator")
    print_offset.sync(scene)
    check(len(s.print_groups) == 1 and abs(print_offset.get_mod(b).thickness - 0.0002) < 1e-9, "merged into one group")
    check(print_offset.name_for(scene, 0.0002) == "tight", "name moved with the merge")
    s.print_scope = "SELECTED"
    b.select_set(False)
    s.print_offset = 0.0005
    check(abs(print_offset.get_mod(b).thickness - 0.0002) < 1e-9, "selected scope leaves unselected")
    check(abs(print_offset.get_mod(a).thickness - 0.0005) < 1e-9, "selected scope writes selected")
    check(bpy.ops.dnmt_mods.print_remove() == {"FINISHED"} and print_offset.get_mod(a) is None, "print remove")


    # --- vertex bevels: everything as with edges, on the POINT domain -------------------------
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    bpy.ops.mesh.primitive_cube_add(location=(0, 0, 0))
    v = bpy.context.active_object
    base_v = evaluated_verts(v)
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.context.tool_settings.mesh_select_mode = (True, False, False)
    bm = bmesh.from_edit_mesh(v.data)
    bm.verts.ensure_lookup_table()
    corners = sorted(x.index for x in bm.verts if x.co.z > 0 and x.co.x > 0)      # two top corners on +X
    far = next(x.index for x in bm.verts if x.co.z < 0 and x.co.x < 0)              # one far corner
    for x in bm.verts:
        x.select = x.index in corners + [far]
    bm.select_flush_mode()
    bmesh.update_edit_mesh(v.data)
    check(bevel_modal.select_domain(bpy.context) == "POINT", "vertex mode -> vertex bevel")
    rows, touched = bevel_modal.analyse([v], "POINT")
    check(rows[0][1] == set(corners + [far]) and not touched, "vertex selection analysed")
    vname = bevel_data.new_attr_name()
    bevel_data.assign([(v, rows[0][1])], vname, dict(bevel_data.DEFAULT_PARAMS, width=0.2), smoothing=False, domain="POINT")
    vmod = bevel_data.find_mod(v, vname)
    check(vmod is not None and vmod.affect == "VERTICES" and vmod.vertex_weight == vname, "vertex bevel modifier")
    check(bevel_data.domain_of(v, vname) == "POINT" and bevel_data.membership(v, [vname])[vname] == set(corners + [far]),
          "vertex bevel attribute on points")
    entry = bevel_view._compute(v)
    check(len(entry["bevels"][vname]["anchors"]) == 2, f"dots: two groups of vertices ({len(entry['bevels'][vname]['anchors'])})")
    # remove from one selected vertex only
    for x in bm.verts:
        x.select = x.index == far
    bmesh.update_edit_mesh(v.data)
    check(bevel_data.remove_from_selected_edges([v], vname) == 1 and bevel_data.membership(v, [vname])[vname] == set(corners),
          "remove from the selected vertex only")
    # select operator picks the bevel's vertices
    with bpy.context.temp_override(active_object=v, object=v):
        bpy.ops.dnmt_mods.bevel_select(name=vname)
    bm = bmesh.from_edit_mesh(v.data)
    check({x.index for x in bm.verts if x.select} == set(corners), "select bevel: its vertices")
    bpy.ops.object.mode_set(mode="OBJECT")
    check(evaluated_verts(v) > base_v, f"vertex bevel visible ({base_v} -> {evaluated_verts(v)})")
    # make unique keeps the vertex domain
    v2 = v.copy()
    bpy.context.collection.objects.link(v2)
    v2.data = v.data.copy()
    new = bevel_data.make_unique([v2], vname)
    check(bevel_data.find_mod(v2, new).vertex_weight == new and bevel_data.domain_of(v2, new) == "POINT"
          and bevel_data.find_mod(v, vname) is not None, "make unique: vertex bevel stays on vertices")

    dnmt_modifiers.unregister()
    check(not hasattr(bpy.types.Scene, "dnmt_mods"), "unregistered")


try:
    run()
except Exception:
    traceback.print_exc()
    failed += 1
print(f"{failed} failed")
os.unlink(TMP / "dnmtools")
sys.exit(1 if failed else 0)
