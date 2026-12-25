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
from dnmtools.libs.hud import axis_pick  # noqa: E402
from dnmtools.modules.naming import bake_groups  # noqa: E402
from dnmtools.dev import dev_operators  # noqa: E402
from dnmtools.modules.view import focus_frame  # noqa: E402
from dnmtools.libs import main_tools  # noqa: E402
from dnmtools.modules.mesh import operators as mesh_ops  # noqa: E402
from dnmtools.modules.utilities import operators as utility_ops  # noqa: E402
from dnmtools.ui import panels  # noqa: E402
from dnmtools.core import preferences  # noqa: E402
from dnmtools.core import theme  # noqa: E402
from dnmtools.core.config_visual import OverlayConfig  # noqa: E402
from dnmtools.libs.dnmt_draw import style as draw_style  # noqa: E402

addon.register()
check(True, "register")


# --- No writes to built-in RNA attributes (self.name in an operator is read-only) -------
def reserved_writes():
    import ast

    reserved = {}
    for kind in ("Operator", "Gizmo", "GizmoGroup", "Panel", "Menu"):
        reserved[kind] = {p.identifier for p in getattr(bpy.types, kind).bl_rna.properties} | {"bl_rna", "id_data"}
    found = []
    for path in ROOT.rglob("*.py"):
        if "tests" in path.parts or path.name.startswith("_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            kinds = [k for k in reserved if any(ast.unparse(b).endswith(k) for b in cls.bases)]
            if not kinds:
                continue
            declared = {t.target.id for t in cls.body if isinstance(t, ast.AnnAssign) and isinstance(t.target, ast.Name)}
            for node in ast.walk(cls):
                if (isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and isinstance(node.value, ast.Name)
                        and node.value.id == "self" and node.attr in reserved[kinds[0]] and node.attr not in declared):
                    found.append(f"{path.relative_to(ROOT)}:{node.lineno} {cls.name}.{node.attr}")
    return found


bad = reserved_writes()
check(not bad, f"no writes to read-only RNA attributes of operators / gizmos / panels {bad}")

# --- N-panel category moves right away ------------------------------------------------
panels.apply_category("DNMT Test")
moved = [cls.__name__ for cls in panels._panels() if getattr(bpy.types, cls.__name__, None) is not None and getattr(bpy.types, cls.__name__).bl_category == "DNMT Test"]
check(len(moved) == len(panels._panels()), f"panels: all moved to the new category ({len(moved)}/{len(panels._panels())})")
panels.apply_category("Tool")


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


def event(kind, x, y, value="NOTHING", shift=False):
    return types.SimpleNamespace(type=kind, value=value, mouse_region_x=x, mouse_region_y=y, alt=False, ctrl=False, shift=shift)


def fake_operator(cls):
    """Plain object with the operator's methods / properties (no RNA)."""
    members = {}
    for klass in reversed(cls.__mro__):
        if klass.__module__.startswith("bpy") or klass is object:
            continue
        for name, value in vars(klass).items():
            if name.startswith("__") or name in {"bl_rna", "poll"}:
                continue
            if callable(value) or isinstance(value, property) or not hasattr(value, "keywords"):
                members[name] = value
    fake = type("Fake" + cls.__name__, (), members)()
    fake.reports = []
    fake.report = lambda level, text: fake.reports.append(text)
    return fake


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
    op = fake_operator(mesh_ops.MESH_OT_AlignGeo)
    result, picked = flick_run(op, ctx, ("Z", 1))
    check(result == {"FINISHED"}, f"{name} align: flick out of the circle applies ({result})")
    check(picked == ("Z", 1), f"{name} align: flick picks +Z ({picked})")
    bpy.ops.object.mode_set(mode="OBJECT")
    zs = sorted(round((cube.matrix_world @ v.co).z, 4) for v in cube.data.vertices if v.co.y > 0)
    check(zs == [3.0] * 4, f"{name} align: selected verts at world z=3 on a scaled object ({zs})")

    # wheel switches orientation and keeps the modal running
    bpy.ops.object.mode_set(mode="EDIT")
    ctx = with_edit_context(fake_view(ortho))
    op = fake_operator(mesh_ops.MESH_OT_AlignGeo)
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
    op = fake_operator(mesh_ops.MESH_OT_Symmetrize)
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
from dnmtools.modules.utilities import manage_utils  # noqa: E402
from dnmtools.libs.hud import screen_overlay  # noqa: E402
for o in bpy.context.view_layer.objects:
    o.select_set(False)
bpy.context.view_layer.objects.active = base
ctx = fake_view()
ctx.active_object = base
ctx.mode = "OBJECT"
ctx.evaluated_depsgraph_get = bpy.context.evaluated_depsgraph_get
bool_b.show_viewport = False
fade_prefs = types.SimpleNamespace(utility_preview_mode="SILHOUETTE", utility_fade=True, utility_fade_distance=0.3, utility_fade_min=0.1)
original_get_prefs = manage_utils.get_prefs
manage_utils.get_prefs = lambda: fade_prefs
op = fake_operator(utility_ops.VIEW3D_OT_OverlayManageUtils)
r = op.invoke(ctx, event("MOUSEMOVE", 500, 400))
manage_utils.get_prefs = original_get_prefs
first = op._preview(ctx, op.active_row)
check(first.weights is not None and 0.1 - 1e-6 <= float(first.weights.min()) and float(first.weights.max()) <= 1.0 + 1e-6, "manage: distance fade weights computed for the preview")
check(r == {"RUNNING_MODAL"} and op.active_obj is not None, "manage: invoke shows the first utility right away")
rows = screen_overlay._state["rows"]
check([row["text"] for row in rows] == ["cut_a", "cut_b", "mirror_obj", "gn_obj"], f"manage: rows in modifier stack order {[row['text'] for row in rows]}")
check([row["icon"] for row in rows] == ["MOD_BOOLEAN", "MOD_BOOLEAN", "MOD_MIRROR", "GEOMETRY_NODES"], f"manage: Blender modifier icons {[row['icon'] for row in rows]}")
check([row["dim"] for row in rows] == [False, True, False, False] and "hidden" in rows[1]["flags"], "manage: utility of a disabled modifier is dimmed and flagged")
from dnmtools.libs.hud import hud_assets  # noqa: E402
atlas = hud_assets.atlas_pixels()
check(atlas is not None and atlas[0] >= 50 and atlas[2].shape == (atlas[0] * atlas[1], atlas[1], 4), "icons: atlas of Blender modifier icons loads")
check(all(hud_assets.has_icon(row["icon"]) for row in rows), "icons: every row icon is in the atlas")
check(float(atlas[2][..., 3].max()) > 0.9, "icons: atlas has opaque pixels")
check(hud_assets.FONT_PATH.exists() and hud_assets.FONT_PATH.stat().st_size < 50000, "glyphs: bundled symbol font subset")
op.modal(ctx, event("WHEELDOWNMOUSE", 500, 400, "PRESS"))
op.modal(ctx, event("WHEELDOWNMOUSE", 500, 400, "PRESS"))
check(len(op._previews) == 3 and op._active_index == 2, f"manage: wheel steps, previews {len(op._previews)}")
check(op._previews[("mirror_obj", base.name)].weights is None and op._previews[("cut_b", base.name)].weights is not None, "manage: distance fade only for boolean cutters")
check(base.modifiers.active == mirror, "manage: the row's modifier becomes active")
op.modal(ctx, event("WHEELUPMOUSE", 500, 400, "PRESS"))
check(len(op._previews) == 3, "manage: going back reuses the cache")
mode = op._mode
op.modal(ctx, event("V", 500, 400, "PRESS"))
check(op._mode == mode and "V" not in [k for k, _v in op.hints()], "manage: V no longer in the modal (prefs only)")


def key(kind, text="", ctrl=False, shift=False):
    e = event(kind, 500, 400, "PRESS", shift=shift)
    e.unicode, e.ctrl = text, ctrl
    return e


check(op.active_obj == cutters["cut_b"], "manage: back on cut_b")
start = bool_b.solver
solvers = main_tools.boolean_solvers()
op.modal(ctx, key("T"))
check(bool_b.solver == solvers[(solvers.index(start) + 1) % len(solvers)] and op._edited, f"manage: T cycles the solver {start} -> {bool_b.solver}")
op.modal(ctx, key("T")); op.modal(ctx, key("T"))
check(bool_b.solver == start and solvers == ["FLOAT", "EXACT", "MANIFOLD"], f"manage: T comes back round {solvers}")
op.modal(ctx, key("R"))
check(op._rename == {"text": "cut_b", "cursor": 5}, "manage: R starts renaming in the row")
row = screen_overlay._state["rows"][1]
check(row["cursor"] == 5 and row["text"] == "cut_b", "manage: the row shows the text with a cursor")
op.modal(ctx, key("BACK_SPACE", ctrl=True))
for ch in "D_Hle":
    op.modal(ctx, key(ch.upper() if ch.isalpha() else ch, ch))
op.modal(ctx, key("LEFT_ARROW")); op.modal(ctx, key("LEFT_ARROW"))
op.modal(ctx, key("O", "o"))
check(op.modal(ctx, key("WHEELDOWNMOUSE")) == {"RUNNING_MODAL"} and op._rename["text"] == "D_Hole", f"manage: typing at the cursor, wheel ignored ({op._rename})")
op.modal(ctx, key("RET"))
check(cutters["cut_b"].name == "D_Hole" and bool_b.name == "D_Hole" and op._rename is None, f"manage: boolean renamed with prefix, modifier too ({cutters['cut_b'].name}, {bool_b.name})")
check("D_Hole" in [r["text"] for r in screen_overlay._state["rows"]] and ("D_Hole", base.name) in op._previews, "manage: rows and preview cache follow the rename")
bool_b.operation = "UNION"
op.modal(ctx, key("R")); op.modal(ctx, key("RET"))
check(cutters["cut_b"].name == "U_Hole" and bool_b.name == "U_Hole", f"manage: prefix follows the operation ({cutters['cut_b'].name})")
op.modal(ctx, key("WHEELDOWNMOUSE")); op.modal(ctx, key("WHEELDOWNMOUSE"))
op.modal(ctx, key("R")); op.modal(ctx, key("X", "x")); op.modal(ctx, key("ESC"))
check(cutters["gn_obj"].name == "gn_obj" and op._rename is None, "manage: Esc leaves renaming without changes")
op.modal(ctx, key("R")); op.modal(ctx, key("X", "x")); op.modal(ctx, key("RET"))
check(cutters["gn_obj"].name == "gn_objx" and gn.name == "GeometryNodes", "manage: non-boolean renamed without prefix, modifier kept")
picked = op.active_obj
r = op.modal(ctx, event("LEFTMOUSE", 500, 400, "PRESS"))
check(r == {"FINISHED"} and not picked.hide_get() and op._view_handler is None, "manage: LMB confirms, shows the utility, removes handlers")
check(bpy.context.view_layer.objects.active == picked and picked.select_get(), "manage: confirmed utility is selected and active")
bpy.context.view_layer.objects.active = base
op = fake_operator(utility_ops.VIEW3D_OT_OverlayManageUtils)
op.invoke(ctx, event("MOUSEMOVE", 500, 400))
check(op.modal(ctx, key("ESC")) == {"CANCELLED"}, "manage: Esc without changes cancels")
op = fake_operator(utility_ops.VIEW3D_OT_OverlayManageUtils)
op.invoke(ctx, event("MOUSEMOVE", 500, 400))
op.modal(ctx, key("T"))
check(op.modal(ctx, key("ESC")) == {"FINISHED"}, "manage: Esc after a change finishes (undo step)")

# --- Bake groups ------------------------------------------------------------------------
from mathutils import Quaternion  # noqa: E402

check([bake_groups.name_role(n) for n in ("Bolt_low", "Bolt_high.001", "Bolt.low", "low", "Bolt_lowres", "Bolt_high_low")] == ["LOW", "HIGH", "LOW", None, None, "LOW"], "bake: name roles")

bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
scene = bpy.context.scene
weapon = bpy.data.collections.new("Weapon"); scene.collection.children.link(weapon)
weapon_hp = bpy.data.collections.new("Weapon_HP"); weapon.children.link(weapon_hp)
character = bpy.data.collections.new("Character"); scene.collection.children.link(character)


def make(name, coll, loc=(0, 0, 0)):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    coll.objects.link(obj)
    return obj


bolt_low = make("Bolt_low", weapon, (0, 0, 0))
make("Bolt_high", weapon_hp); make("Bolt_high.001", weapon_hp)
barrel_low = make("Barrel_low", weapon, (5, 0, 0)); make("Barrel_high", weapon_hp, (5, 0, 0))
grip_low = make("Grip_low", weapon, (-5, 0, 0))
cutter = make("Cutter", weapon, (9, 9, 9))
make("Bolt_low", character)            # becomes Bolt_low.001 -> its own set
make("Hidden_high", weapon).hide_set(True)
bpy.context.view_layer.update()

layer_objects = list(bpy.context.view_layer.objects)
coll, groups = bake_groups.browse_set(scene, layer_objects, bolt_low)
check(coll == weapon and [g.name for g in groups] == ["Barrel", "Bolt", "Grip"], f"bake: set = groups with low poly in the LP collection {[g.name for g in groups]}")
bolt = groups[1]
check((len(bolt.lows), len(bolt.highs)) == (1, 2) and not groups[2].complete, "bake: lp/hp counts and incomplete groups")
coll, groups = bake_groups.browse_set(scene, layer_objects, bpy.data.objects["Bolt_low.001"])
check(coll == character and [(g.name, [o.name for o in g.lows]) for g in groups] == [("Bolt", ["Bolt_low.001"])], "bake: a low poly in another collection is its own set")
coll, groups = bake_groups.browse_set(scene, layer_objects, cutter)
check(coll is None and [g.name for g in groups] == ["Barrel", "Bolt", "Grip", "Hidden"], f"bake: anchor without a group -> all groups {[g.name for g in groups]}")

rv3d = types.SimpleNamespace(
    view_location=Vector((1, 2, 3)), view_rotation=Quaternion((1, 0, 0, 0)), view_distance=10.0,
    view_perspective="PERSP", is_perspective=True, window_matrix=fake_view().region_data.window_matrix,
)
shading = types.SimpleNamespace(color_type="MATERIAL")
bctx = types.SimpleNamespace(
    scene=scene, view_layer=bpy.context.view_layer, mode="OBJECT",
    area=types.SimpleNamespace(type="VIEW_3D", tag_redraw=lambda: None),
    region=fake_view().region, region_data=rv3d,
    space_data=types.SimpleNamespace(type="VIEW_3D", shading=shading),
    window_manager=types.SimpleNamespace(modal_handler_add=lambda op: None),
)
for o in bpy.context.view_layer.objects:
    o.select_set(False)
cutter.select_set(True)
bpy.context.view_layer.objects.active = bolt_low
before_hidden = {o.name: o.hide_get() for o in bpy.context.view_layer.objects}

op = fake_operator(bake_groups.OBJECT_OT_BakeGroupsBrowse)
r = op.invoke(bctx, event("MOUSEMOVE", 300, 300))
visible = sorted(o.name for o in bpy.context.view_layer.objects if not o.hide_get())
check(r == {"RUNNING_MODAL"} and visible == ["Bolt_high", "Bolt_high.001", "Bolt_low"], f"bake: starts isolated on the active group {visible}")
check((rv3d.view_location - Vector((0.5, 0.5, 0.0))).length < 0.6 and rv3d.view_distance < 10.0, f"bake: camera framed the group {tuple(rv3d.view_location)}")

op.modal(bctx, event("WHEELDOWNMOUSE", 300, 300, "PRESS"))
visible = sorted(o.name for o in bpy.context.view_layer.objects if not o.hide_get())
check(visible == ["Grip_low"], f"bake: wheel isolates the next group {visible}")
op.modal(bctx, event("V", 300, 300, "PRESS"))
check(abs(grip_low.color[3] - bake_groups.TRANSLUCENT_ALPHA) < 1e-6 and shading.color_type == "OBJECT", "bake: V -> translucent LP, shading colour Object")
op.modal(bctx, event("V", 300, 300, "PRESS"))
check(grip_low.display_type == "WIRE" and abs(grip_low.color[3] - 1.0) < 1e-6 and shading.color_type == "MATERIAL", "bake: V -> wire, colour and shading back")
op.modal(bctx, event("V", 300, 300, "PRESS"))
check(grip_low.hide_get(), "bake: V -> hidden LP")
op.modal(bctx, event("V", 300, 300, "PRESS"))
op.modal(bctx, event("V", 300, 300, "PRESS"))
op.modal(bctx, event("V", 300, 300, "PRESS"))   # NORMAL -> TRANSLUCENT -> WIRE
op.modal(bctx, event("WHEELUPMOUSE", 300, 300, "PRESS"))
op.modal(bctx, event("WHEELUPMOUSE", 300, 300, "PRESS"))  # -> Barrel
check(grip_low.display_type == "TEXTURED" and barrel_low.display_type == "WIRE" and op.group.name == "Barrel", "bake: LP mode moves with the group, the old LP is restored")

op.modal(bctx, event("A", 300, 300, "PRESS"))
visible = sorted(o.name for o in bpy.context.view_layer.objects if not o.hide_get())
check("Barrel_low" not in visible and "Cutter" in visible and "Hidden_high" not in visible, f"bake: add mode inverts visibility {visible}")
check(not any(bake_groups.name_role(n) == "LOW" for n in visible) and "Bolt_high" in visible, "bake: add mode shows no _low objects")
check(op.modal(bctx, event("LEFTMOUSE", 300, 300, "PRESS")) == {"PASS_THROUGH"}, "bake: add mode passes clicks to selection")
cutter.select_set(True)
op.modal(bctx, event("RET", 300, 300, "PRESS"))
check(cutter.name == "Barrel_high.001" and cutter.users_collection[0] == weapon_hp, f"bake: added as {cutter.name} in {cutter.users_collection[0].name}")
check(op.group.name == "Barrel" and len(op.group.highs) == 2 and not op.adding, "bake: group refreshed, back to browsing")

op.modal(bctx, event("ESC", 300, 300, "PRESS"))
after_hidden = {o.name: o.hide_get() for o in bpy.context.view_layer.objects}
after_hidden["Cutter"] = after_hidden.pop("Barrel_high.001")  # renamed by add mode
check(after_hidden == before_hidden, "bake: Esc restores visibility")
check(barrel_low.display_type == "TEXTURED" and shading.color_type == "MATERIAL", "bake: LP display and shading restored")
check(rv3d.view_location == Vector((1, 2, 3)) and rv3d.view_distance == 10.0, "bake: camera restored")
check(cutter.select_get() and bpy.context.view_layer.objects.active == bolt_low, "bake: selection and active restored")

op = fake_operator(bake_groups.OBJECT_OT_BakeGroupsBrowse)
op.invoke(bctx, event("MOUSEMOVE", 300, 300))
op.modal(bctx, event("LEFTMOUSE", 300, 300, "PRESS"))
selected = sorted(o.name for o in bpy.context.view_layer.objects if o.select_get())
check(selected == ["Bolt_high", "Bolt_high.001", "Bolt_low"], f"bake: LMB selects the current group {selected}")

# high poly in a completely different top-level collection, low poly loose in the scene
highpoly = bpy.data.collections.new("Highpoly"); scene.collection.children.link(highpoly)
make("Grip_high", highpoly, (-5, 0, 0))
loose = make("Loose_low", scene.collection)
bpy.context.view_layer.update()
layer_objects = list(bpy.context.view_layer.objects)
coll, groups = bake_groups.browse_set(scene, layer_objects, grip_low)
grip = next(g for g in groups if g.name == "Grip")
check(coll == weapon and grip.complete and grip.highs[0].users_collection[0] == highpoly, "bake: high poly found in another collection")
coll, groups = bake_groups.browse_set(scene, layer_objects, loose)
check(coll is None and "Loose" in [g.name for g in groups] and "Barrel" in [g.name for g in groups], "bake: low poly in the scene collection -> all groups")
orphan = make("Stray", character)
added = bake_groups.add_highs(next(g for g in groups if g.name == "Loose"), [orphan])
check(added and orphan.name == "Loose_high" and orphan.users_collection[0] == character, "bake: group without high poly - added object stays in its collection")

# --- Mirror by axis: Shift adds / removes axes on an existing Mirror ---------------------
def mirror_run(obj, key, shift=False, cancel=False):
    for o in bpy.context.view_layer.objects:
        o.select_set(o == obj)
    bpy.context.view_layer.objects.active = obj
    ctx = fake_view()
    ctx.active_object = obj
    ctx.selected_objects = [obj]
    op = fake_operator(dev_operators.VIEW3D_OT_SymmetryByAxisModal)
    op.invoke(ctx, event("MOUSEMOVE", 800, 450, shift=shift))
    offset = op.pick.flick.axes_2d[key].normalized()
    if cancel:
        op.modal(ctx, event("MOUSEMOVE", int(800 + offset.x * 40), int(450 + offset.y * 40), shift=shift))
        return op.modal(ctx, event("ESC", 800, 450, "PRESS", shift=shift))
    p = Vector((800, 450)) + offset * (op.pick.flick.radius + 6)
    op.modal(ctx, event("MOUSEMOVE", int(800 + offset.x * 40), int(450 + offset.y * 40), shift=shift))
    return op.modal(ctx, event("MOUSEMOVE", int(p.x), int(p.y), shift=shift))


bpy.ops.object.select_all(action="SELECT")
bpy.ops.object.delete()
bpy.context.scene.transform_orientation_slots[0].type = "GLOBAL"
bpy.ops.mesh.primitive_cube_add()
mcube = bpy.context.active_object
user_mirror = mcube.modifiers.new("Mirror", "MIRROR")
user_mirror.use_axis = (True, False, False)
r = mirror_run(mcube, ("Y", 1), shift=True)
check(r == {"FINISHED"} and tuple(user_mirror.use_axis) == (True, True, False) and len(mcube.modifiers) == 1, f"mirror: Shift adds Y to the existing Mirror {tuple(user_mirror.use_axis)}")
mirror_run(mcube, ("X", 1), shift=True)
check(tuple(user_mirror.use_axis) == (False, True, False), f"mirror: Shift on an enabled axis removes it {tuple(user_mirror.use_axis)}")
r = mirror_run(mcube, ("Z", 1), shift=True, cancel=True)
check(r == {"CANCELLED"} and len(mcube.modifiers) == 1 and tuple(user_mirror.use_axis) == (False, True, False), "mirror: RMB on an existing Mirror restores it, keeps it")

# --- blink of the mirrored half ------------------------------------------------------------------
from dnmtools.libs.hud import flash  # noqa: E402
check(flash.envelope(0.0) == 0.0 and flash.envelope(flash.DURATION) == 0.0 and flash.envelope(flash.DURATION * 0.25) > 0.5
      and flash.envelope(flash.DURATION * 0.5) < 0.05, "flash: blinks twice and fades out")
captured = []
real_flash = flash.flash
flash.flash = lambda tris, *a, **k: captured.append(tris) or True
try:
    bpy.ops.mesh.primitive_cube_add(location=(0, 4, 0))
    fcube = bpy.context.active_object
    for v in fcube.data.vertices:                              # local -0.5..1.5 on X: the plane cuts it
        v.co.x += 0.5
    mirror_run(fcube, ("X", 1))
    mod = fcube.modifiers[-1]
    ok = bool(captured) and len(captured[-1]) > 0
    xs = captured[-1][:, 0] if ok else []
    side = (xs < 1e-3).all() if not mod.use_bisect_flip_axis[0] else (xs > -1e-3).all()
    check(ok and side, f"flash: Mirror by axis blinks the mirrored half only (flip {mod.use_bisect_flip_axis[0]})")
    captured.clear()
    mirror_run(fcube, ("X", 1), shift=True)                     # Shift on X: the axis goes, no blink
    check(not captured, "flash: no blink when Shift removes the axis")
finally:
    flash.flash = real_flash
mirror_run(mcube, ("Z", -1))
check(tuple(user_mirror.use_axis) == (False, False, True) and user_mirror.use_bisect_flip_axis[2], "mirror: without Shift the axis replaces the others")
bpy.ops.mesh.primitive_cube_add(location=(4, 0, 0))
plain = bpy.context.active_object
r = mirror_run(plain, ("X", 1), cancel=True)
check(r == {"CANCELLED"} and not len(plain.modifiers), "mirror: RMB removes a Mirror the modal created")

# --- Theme preferences -------------------------------------------------------------------
check(set(theme.annotations()) <= set(preferences.DNMTools_prefs.__annotations__), "theme: every entry is a preference")
values = dict(theme._DEFAULTS)
values.update(theme_preview_wire=(1.0, 0.0, 0.0, 1.0), theme_hud_header=(0.0, 0.0, 1.0, 1.0), theme_gizmo_radius=120.0,
              theme_axis_use_blender=False, theme_axis_x=(0.1, 0.2, 0.3, 1.0), theme_bake_translucent=0.5)
theme.apply(types.SimpleNamespace(**values))
check(draw_style.COLOR_PREVIEW_WIRE == (1.0, 0.0, 0.0, 1.0) and OverlayConfig.COLOR_HEADER == (0.0, 0.0, 1.0, 1.0), "theme: colours reach dnmt_draw and the HUD")
check(draw_style.FLICK_RADIUS == 120.0 and bake_groups.TRANSLUCENT_ALPHA == 0.5, "theme: sizes and bake opacity applied")
check(draw_style.axis_color("X") == (0.1, 0.2, 0.3, 1.0), "theme: custom axis colours override Blender's")
theme.apply(types.SimpleNamespace(**theme._DEFAULTS))
check(draw_style.AXIS_COLOR_OVERRIDE is None and draw_style.FLICK_RADIUS == theme._DEFAULTS["theme_gizmo_radius"], "theme: defaults restore everything")

# migration: stored HUD Text values of the old look go to the new defaults once, the rest stays
class _Prefs(types.SimpleNamespace):
    def property_unset(self, name):
        setattr(self, name, theme._DEFAULTS[name])


old = _Prefs(**dict(theme._DEFAULTS, theme_hud_header_size=16, theme_hud_text_size=14, theme_preview_width=7.0,
                    theme_hud_style_version=0))
check(theme.migrate(old) and old.theme_hud_header_size == theme._DEFAULTS["theme_hud_header_size"]
      and old.theme_hud_text_size == theme._DEFAULTS["theme_hud_text_size"] and old.theme_preview_width == 7.0
      and old.theme_hud_style_version == theme.HUD_STYLE_VERSION, "theme: old HUD sizes moved to the new look, other values kept")
old.theme_hud_header_size = 30
check(not theme.migrate(old) and old.theme_hud_header_size == 30, "theme: migration runs once (own sizes stay afterwards)")
theme.apply(types.SimpleNamespace(**theme._DEFAULTS))
check(draw_style.HUD_TITLE_SIZE == float(OverlayConfig.PANEL_HUD_SIZES[0]), "theme: the bevel HUD keeps its compact title")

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

# --- Enabled as a real add-on: preferences, theme, panel category ------------------------
import addon_utils  # noqa: E402
import json  # noqa: E402
from dnmtools.core import settings_file  # noqa: E402

check(settings_file.path() is None, "settings: the user's file is not touched in tests")
settings_path = tmp / "settings.json"
os.environ[settings_file.PATH_VARIABLE] = str(settings_path)
mod = addon_utils.enable("dnmtools", default_set=True)
prefs = preferences.get_prefs()
check(mod is not None and prefs is not None, "addon: enabled with preferences")
if prefs is not None:
    check(prefs.utility_preview_mode == "SILHOUETTE" and not prefs.utility_fade and prefs.hud_font == "JETBRAINS_MONO"
          and prefs.panel_category == "DNMT" and not hasattr(prefs, "utility_fill_pattern"), "addon: defaults (silhouette, no fade, JetBrains Mono, DNMT tab, no fill patterns)")
    prefs.theme_preview_wire = (0.0, 1.0, 1.0, 1.0)
    check(tuple(draw_style.COLOR_PREVIEW_WIRE) == (0.0, 1.0, 1.0, 1.0), "addon: theme change applies immediately")
    bpy.ops.dnmtools.reset_theme()
    check(tuple(round(c, 4) for c in draw_style.COLOR_PREVIEW_WIRE) == tuple(round(c, 4) for c in theme._DEFAULTS["theme_preview_wire"]), "addon: Reset Theme restores defaults")
    prefs.panel_category = "DNMT"
    check(bpy.types.VIEW3D_PT_Main.bl_category == "DNMT", "addon: panel category update moves the panel")
    prefs.panel_category = "Tool"
    prefs.bevel_segments = 5
    prefs.hud_font = "INTER_TIGHT" if "INTER_TIGHT" in [i[0] for i in preferences._hud_font_items()] else prefs.hud_font
    font = prefs.hud_font
    prefs.theme_preview_wire = (0.0, 0.5, 1.0, 1.0)
    check(bpy.app.timers.is_registered(settings_file._save_later), "settings: a change schedules saving")
    settings_file._save_later()
    stored = json.loads(settings_path.read_text())["settings"]
    check(stored["bevel_segments"] == 5 and "bevel_width" not in stored, "settings: only changed values in the file")
    prefs.bevel_segments = 6
    addon_utils.disable("dnmtools", default_set=True)
    check(preferences.get_prefs() is None, "settings: Blender dropped the preferences")
    check(not bpy.app.timers.is_registered(settings_file._save_later), "settings: no timer left after disable")
    addon_utils.enable("dnmtools", default_set=True)
    prefs = preferences.get_prefs()
    check(prefs.bevel_segments == 6 and prefs.panel_category == "Tool" and prefs.hud_font == font,
          "settings: back after disable / enable")
    check(bpy.types.VIEW3D_PT_Main.bl_category == "Tool" and tuple(round(c, 3) for c in draw_style.COLOR_PREVIEW_WIRE) == (0.0, 0.5, 1.0, 1.0),
          "settings: panel tab and theme applied")
    check(bpy.ops.dnmtools.reset_settings() == {"FINISHED"} and prefs.bevel_segments == 1 and prefs.panel_category == "DNMT"
          and bpy.types.VIEW3D_PT_Main.bl_category == "DNMT", "settings: Reset All Settings")
    addon_utils.disable("dnmtools", default_set=True)
    addon_utils.enable("dnmtools", default_set=True)
    check(preferences.get_prefs().bevel_segments == 1, "settings: the reset is kept")
    addon_utils.disable("dnmtools", default_set=True)
    settings_path.write_text("{broken")
    addon_utils.enable("dnmtools", default_set=True)
    check(preferences.get_prefs() is not None and preferences.get_prefs().bevel_segments == 1, "settings: a broken file gives defaults")
    settings_path.write_text(json.dumps({"settings": {"bevel_segments": 4, "gone": 1, "boolean_solver": "NOPE"}}))
    prefs = preferences.get_prefs()
    prefs.bevel_segments = 7
    settings_file.restore(prefs)
    check(prefs.bevel_segments == 7, "settings: Blender's own values win over the file")
    addon_utils.disable("dnmtools", default_set=True)
    settings_path.write_text(json.dumps({"settings": {"bevel_segments": 4, "gone": 1, "boolean_solver": "NOPE"}}))
    addon_utils.enable("dnmtools", default_set=True)
    prefs = preferences.get_prefs()
    check(prefs.bevel_segments == 4 and prefs.boolean_solver == "MANIFOLD", "settings: unknown names and options skipped")
addon_utils.disable("dnmtools", default_set=True)
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
