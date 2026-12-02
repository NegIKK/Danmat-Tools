"""Headless checks of DNMTools in real Blender.

    blender -b --factory-startup --python tests/blender_smoke.py

The add-on folder is linked into a temp dir as the package ``dnmtools`` (the
repo folder name has a space). Modal operators run with a fake 3D view so the
axis flick gizmo is exercised in perspective and ortho.
"""

import math
import os
import pathlib
import sys
import tempfile
import types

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
from dnmtools import axis_pick, focus_frame, main_tools, operators, preferences  # noqa: E402

addon.register()
check(True, "register")


def fake_view(ortho=False):
    eye = Vector((7.0, -9.0, 5.0))
    forward = (-eye).normalized()
    right = forward.cross(Vector((0, 0, 1))).normalized()
    up = right.cross(forward)
    rotation = Matrix((right, up, -forward)).transposed().to_4x4()
    view = (Matrix.Translation(eye) @ rotation).inverted()
    width, height = 1600, 900
    aspect = width / height
    near, far = 0.1, 100.0
    if ortho:
        size = 8.0
        proj = Matrix((
            (2.0 / (size * aspect), 0, 0, 0),
            (0, 2.0 / size, 0, 0),
            (0, 0, -2.0 / (far - near), -(far + near) / (far - near)),
            (0, 0, 0, 1),
        ))
    else:
        f = 1.0 / math.tan(math.radians(40.0) / 2.0)
        proj = Matrix((
            (f / aspect, 0, 0, 0),
            (0, f, 0, 0),
            (0, 0, (far + near) / (near - far), 2 * far * near / (near - far)),
            (0, 0, -1, 0),
        ))
    rv3d = types.SimpleNamespace(
        view_matrix=view,
        perspective_matrix=proj @ view,
        window_matrix=proj,
        is_perspective=not ortho,
        view_perspective="ORTHO" if ortho else "PERSP",
        view_rotation=rotation.to_quaternion(),
        view_distance=eye.length,
    )
    region = types.SimpleNamespace(width=width, height=height, type="WINDOW")
    area = types.SimpleNamespace(type="VIEW_3D", tag_redraw=lambda: None)
    return types.SimpleNamespace(
        region=region,
        region_data=rv3d,
        area=area,
        space_data=types.SimpleNamespace(type="VIEW_3D", region_3d=rv3d),
        scene=bpy.context.scene,
        view_layer=bpy.context.view_layer,
        window_manager=types.SimpleNamespace(modal_handler_add=lambda op: None),
    )


def event(kind, x, y, value="NOTHING"):
    return types.SimpleNamespace(type=kind, value=value, mouse_region_x=x, mouse_region_y=y, alt=False, ctrl=False, shift=False)


def fake_operator(cls):
    op = types.SimpleNamespace(reports=[])
    for name, value in vars(cls).items():
        if callable(value) and not isinstance(value, type):
            setattr(op, name, types.MethodType(value, op))
    op.report = lambda level, text: op.reports.append(text)
    return op


def with_edit_context(ctx):
    ctx.active_object = bpy.context.active_object
    ctx.mode = bpy.context.mode
    ctx.objects_in_mode_unique_data = bpy.context.objects_in_mode_unique_data
    return ctx


def flick_run(op, ctx, key, start=(800, 450)):
    """invoke, move toward the projected half axis ``key`` until applied."""
    result = op.invoke(ctx, event("MOUSEMOVE", *start))
    if result != {"RUNNING_MODAL"}:
        return result, None
    offset = op.pick.flick.axes_2d[key]
    picked = None
    for step in (20, 40, op.pick.flick.radius + 6):
        p = Vector(start) + offset.normalized() * step
        result = op.modal(ctx, event("MOUSEMOVE", int(round(p.x)), int(round(p.y))))
        if result == {"RUNNING_MODAL"}:
            picked = (op.pick.flick.axis, op.pick.flick.sign)
            op.pick.flick.draw(None)  # drawing must not raise (gpu is skipped in -b)
    return result, picked


def new_cube(scale):
    bpy.ops.object.mode_set(mode="OBJECT") if bpy.context.mode != "OBJECT" else None
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete()
    bpy.ops.mesh.primitive_cube_add(size=2.0)
    cube = bpy.context.active_object
    cube.scale = scale
    bpy.context.view_layer.update()
    return cube


for name, ortho in (("perspective", False), ("ortho", True)):
    # --- Align: scaled cube, verts with y > 0 aligned to +Z ------------------------
    cube = new_cube((1.0, 1.0, 3.0))
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="DESELECT")
    bpy.ops.object.mode_set(mode="OBJECT")
    for v in cube.data.vertices:
        v.select = v.co.y > 0
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.context.scene.transform_orientation_slots[0].type = "GLOBAL"

    ctx = with_edit_context(fake_view(ortho))
    op = fake_operator(operators.MESH_OT_AlignGeo)
    result, picked = flick_run(op, ctx, ("Z", 1))
    check(result == {"FINISHED"}, f"{name} align: flick out of the circle applies ({result})")
    check(picked == ("Z", 1), f"{name} align: flick picks +Z ({picked})")
    bpy.ops.object.mode_set(mode="OBJECT")
    zs = sorted(round((cube.matrix_world @ v.co).z, 4) for v in cube.data.vertices if v.co.y > 0)
    check(zs == [3.0] * 4, f"{name} align: selected verts at world z=3 on a scaled object ({zs})")

    # wheel switches orientation and keeps the modal running
    bpy.ops.object.mode_set(mode="EDIT")
    ctx = with_edit_context(fake_view(ortho))
    op = fake_operator(operators.MESH_OT_AlignGeo)
    op.invoke(ctx, event("MOUSEMOVE", 800, 450))
    before = op.space_name
    r = op.modal(ctx, event("WHEELUPMOUSE", 800, 450, "PRESS"))
    check(r == {"RUNNING_MODAL"} and op.space_name != before, f"{name} align: wheel {before} -> {op.space_name}")
    r = op.modal(ctx, event("MIDDLEMOUSE", 800, 450, "PRESS"))
    check(r == {"PASS_THROUGH"}, f"{name} align: navigation passes through")
    r = op.modal(ctx, event("ESC", 800, 450, "PRESS"))
    check(r == {"CANCELLED"} and op.pick._handle is None, f"{name} align: Esc cancels and removes the handler")
    bpy.ops.object.mode_set(mode="OBJECT")

    # --- Symmetrize: flick toward +X replaces +X by -X --------------------------------
    cube = new_cube((1.0, 1.0, 1.0))
    for v in cube.data.vertices:
        if v.co.x < 0:
            v.co.y += 0.5           # mark the -X side
    bpy.ops.object.mode_set(mode="EDIT")
    ctx = with_edit_context(fake_view(ortho))
    op = fake_operator(operators.MESH_OT_Symmetrize)
    op.remove_redundant_center = True
    op.redundant_threshold = 0.0001
    result, picked = flick_run(op, ctx, ("X", 1))
    check(result == {"FINISHED"} and picked == ("X", 1), f"{name} symmetrize: flick +X applies ({result}, {picked})")
    bpy.ops.object.mode_set(mode="OBJECT")
    plus = sorted(round(v.co.y, 3) for v in cube.data.vertices if v.co.x > 0.5)
    check(plus and all(abs(y) == 1.5 or abs(y) == 0.5 for y in plus) and max(plus) == 1.5, f"{name} symmetrize: +X side mirrored from -X ({plus})")


# --- Utility filters (prefs) ------------------------------------------------------
bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
bpy.ops.mesh.primitive_cube_add()
base = bpy.context.active_object
cutters = {}
for name in ("cut_a", "cut_b", "mirror_obj", "gn_obj"):
    bpy.ops.mesh.primitive_cube_add(size=0.5)
    cutters[name] = bpy.context.active_object
    cutters[name].name = name
bool_a = base.modifiers.new("Bool Main", "BOOLEAN"); bool_a.object = cutters["cut_a"]
bool_b = base.modifiers.new("Weld Cut", "BOOLEAN"); bool_b.object = cutters["cut_b"]
mirror = base.modifiers.new("Mirror", "MIRROR"); mirror.mirror_object = cutters["mirror_obj"]
gn = base.modifiers.new("GeometryNodes", "NODES")
group = bpy.data.node_groups.new("Boolean Scatter", "GeometryNodeTree")
group.interface.new_socket("Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
group.interface.new_socket("Cutter", in_out="INPUT", socket_type="NodeSocketObject")
group.interface.new_socket("Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")
gin = group.nodes.new("NodeGroupInput"); gout = group.nodes.new("NodeGroupOutput")
group.links.new(gin.outputs[0], gout.inputs[0])
gn.node_group = group
socket_id = [item.identifier for item in group.interface.items_tree if getattr(item, "name", "") == "Cutter"][0]
if hasattr(gn, "properties"):          # Blender 5.2+
    getattr(gn.properties.inputs, socket_id).value = cutters["gn_obj"]
else:
    gn[socket_id] = cutters["gn_obj"]


def utils_with(**values):
    prefs = types.SimpleNamespace(
        utility_filter_modifiers="", utility_filter_modifiers_whitelist=False,
        utility_filter_geonodes="", utility_filter_geonodes_whitelist=False,
    )
    for key, value in values.items():
        setattr(prefs, key, value)
    original = preferences.get_prefs
    preferences.get_prefs = lambda: prefs
    try:
        return sorted(o.name for o in main_tools.get_modifier_objects(base))
    finally:
        preferences.get_prefs = original


every = ["cut_a", "cut_b", "gn_obj", "mirror_obj"]
check(utils_with() == every, f"filter: empty fields keep all utilities ({utils_with()})")
check(utils_with(utility_filter_modifiers="mirror") == ["cut_a", "cut_b", "gn_obj"], "filter: 'mirror' matches the Mirror type")
check(utils_with(utility_filter_modifiers="WELD*, bool m*") == ["gn_obj", "mirror_obj"], "filter: masks, case-insensitive, by modifier name")
check(utils_with(utility_filter_modifiers="weld*", utility_filter_modifiers_whitelist=True) == ["cut_b", "gn_obj"], "filter: modifier whitelist")
check(utils_with(utility_filter_geonodes="boolean*") == ["cut_a", "cut_b", "mirror_obj"], "filter: geo nodes by node group name")
check(utils_with(utility_filter_geonodes="GeometryNodes") == every, "filter: geo nodes ignore the modifier name")
check(utils_with(utility_filter_geonodes="other", utility_filter_geonodes_whitelist=True) == ["cut_a", "cut_b", "mirror_obj"], "filter: geo nodes whitelist")

# --- Manage Utilities modal ---------------------------------------------------------
for o in bpy.context.view_layer.objects:
    o.select_set(False)
bpy.context.view_layer.objects.active = base
ctx = fake_view()
ctx.active_object = base
ctx.mode = "OBJECT"
ctx.evaluated_depsgraph_get = bpy.context.evaluated_depsgraph_get
op = fake_operator(operators.VIEW3D_OT_OverlayManageUtils)
r = op.invoke(ctx, event("MOUSEMOVE", 500, 400))
check(r == {"RUNNING_MODAL"} and op.active_obj is not None, "manage: invoke shows the first utility right away")
check(op.active_obj.name in op._previews, "manage: preview cached for the first utility")
op.modal(ctx, event("WHEELDOWNMOUSE", 500, 400, "PRESS"))
op.modal(ctx, event("WHEELDOWNMOUSE", 500, 400, "PRESS"))
check(len(op._previews) == 3 and op._active_index == 2, f"manage: wheel steps, previews {len(op._previews)}")
op.modal(ctx, event("WHEELUPMOUSE", 500, 400, "PRESS"))
check(len(op._previews) == 3, "manage: going back reuses the cache")
modes = []
for _ in range(3):
    op.modal(ctx, event("V", 500, 400, "PRESS"))
    modes.append(op._mode)
check(modes == ["WIRE", "SILHOUETTE", "FACES"], f"manage: V cycles preview modes {modes}")
picked = op.active_obj
r = op.modal(ctx, event("LEFTMOUSE", 500, 400, "PRESS"))
check(r == {"FINISHED"} and not picked.hide_get() and op._view_handler is None, "manage: LMB confirms, shows the utility, removes handlers")

# --- Focus frame: only for our Focus ---------------------------------------------------
fctx = types.SimpleNamespace(scene=bpy.context.scene, space_data=types.SimpleNamespace(type="VIEW_3D", local_view=None))
check(focus_frame.focus_level(fctx) == 0, "focus frame: no local view -> no frame")
fctx.space_data.local_view = True
bpy.context.scene.danmat_tools_props.focus_history.clear()
check(focus_frame.focus_level(fctx) == 0, "focus frame: native local view (no history) -> no frame")
check(focus_frame._handle is not None, "focus frame: draw handler registered")

addon.unregister()
check(focus_frame._handle is None, "focus frame: handler removed on unregister")
check(True, "unregister")
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
