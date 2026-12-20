"""Viewport dots, click hit test, HUD and the bevel modal on a fake 3D view.

GPU drawing is skipped in -b, but dot placement, hover hit testing, the HUD
layout and the whole modal key handling (mouse, typing, toggles, cancel,
confirm, delete) run for real on real meshes.

    blender -b --factory-startup --python tests/mods_render.py
"""

import math
import os
import pathlib
import sys
import tempfile
import traceback
import types

import bmesh
import bpy
from mathutils import Matrix, Vector

ROOT = pathlib.Path(__file__).resolve().parent.parent
TMP = pathlib.Path(tempfile.mkdtemp(prefix="dnmt_mods_r_"))
os.symlink(ROOT, TMP / "dnmtools")   # the repo folder name has a space
sys.path.insert(0, str(TMP))

failed = 0


def check(condition, text):
    global failed
    print(("ok   " if condition else "FAIL ") + text)
    failed += 0 if condition else 1


def fake_view(selected):
    eye = Vector((0.5, -9.0, 4.0))
    forward = (Vector() - eye).normalized()
    right = forward.cross(Vector((0, 0, 1))).normalized()
    up = right.cross(forward)
    rotation = Matrix((right, up, -forward)).transposed().to_4x4()
    view = (Matrix.Translation(eye) @ rotation).inverted()
    width, height = 1600, 900
    near, far = 0.1, 100.0
    f = 1.0 / math.tan(math.radians(40.0) / 2.0)
    proj = Matrix((
        (f / (width / height), 0, 0, 0),
        (0, f, 0, 0),
        (0, 0, (far + near) / (near - far), 2 * far * near / (near - far)),
        (0, 0, -1, 0),
    ))
    rv3d = types.SimpleNamespace(
        view_matrix=view, perspective_matrix=proj @ view, window_matrix=proj,
        is_perspective=True, view_perspective="PERSP", view_rotation=rotation.to_quaternion(),
        view_distance=(eye).length, view_size=6.0,
    )
    region = types.SimpleNamespace(width=width, height=height, type="WINDOW", as_pointer=lambda: 4242)
    return types.SimpleNamespace(
        region=region, region_data=rv3d, scene=bpy.context.scene, view_layer=bpy.context.view_layer,
        selected_objects=list(selected), objects_in_mode=[], active_object=selected[0] if selected else None,
        area=types.SimpleNamespace(type="VIEW_3D", regions=[region]), mode="OBJECT",
        window_manager=types.SimpleNamespace(modal_handler_add=lambda op: None),
    )


def event(kind="MOUSEMOVE", value="PRESS", x=800, shift=False, alt=False, ctrl=False):
    return types.SimpleNamespace(
        type=kind, value=value, mouse_x=x, mouse_region_x=x, mouse_region_y=450,
        shift=shift, alt=alt, ctrl=ctrl,
    )


def make_op(cls):
    """Plain Python object with the operator's methods (bpy operators can't be built)."""
    methods = {k: v for k, v in cls.__dict__.items() if callable(v) or isinstance(v, staticmethod)}
    fake = type("FakeOp", (), methods)()
    fake.messages = []
    fake.report = lambda level, text: fake.messages.append(text)
    fake.target = ""
    fake.edit_only = True
    fake.change = None
    fake.created = False
    return fake


def run():
    import dnmtools as dnmt_modifiers
    from dnmtools.modules.mods import bevel_data, bevel_modal, bevel_view, pure
    from dnmtools.libs.dnmt_draw import hud

    dnmt_modifiers.register()
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    bpy.ops.mesh.primitive_cube_add(location=(0, 0, 0))
    a = bpy.context.active_object
    bpy.ops.mesh.primitive_cube_add(location=(3, 0, 0))
    b = bpy.context.active_object

    # bevel 1: top ring of A (one chain) + two separate vertical edges of B (two chains)
    bm = bmesh.new()
    bm.from_mesh(a.data)
    ring = [e.index for e in bm.edges if all(v.co.z > 0 for v in e.verts)]
    bm.free()
    bm = bmesh.new()
    bm.from_mesh(b.data)
    verticals = {
        (round(e.verts[0].co.x), round(e.verts[0].co.y)): e.index
        for e in bm.edges if abs(e.verts[0].co.z - e.verts[1].co.z) > 1.0
    }
    opposite = [verticals[(1, 1)], verticals[(-1, -1)]]
    bm.free()
    params = dict(bevel_data.DEFAULT_PARAMS, width=0.1)
    bevel_data.assign([(a, ring), (b, opposite)], "dnmt_bevel_1", params, smoothing=False)
    bevel_data.assign([(a, ring[:1])], "dnmt_bevel_2", params, smoothing=False)

    ctx = fake_view([a, b])
    dots = bevel_view._dots(ctx)
    per = {}
    for _pos, obj_name, name in dots:
        per[(obj_name, name)] = per.get((obj_name, name), 0) + 1
    check(per.get((a.name, "dnmt_bevel_1")) == 1, f"A ring = one dot {per}")
    check(per.get((b.name, "dnmt_bevel_1")) == len(opposite), f"B separate edges = {len(opposite)} dots")
    check(per.get((a.name, "dnmt_bevel_2")) == 1, "second bevel dot on A")
    inside = all(0 <= p.x <= 1600 and 0 <= p.y <= 900 for p, _o, _n in dots)
    check(inside, "dots inside the region")
    for i, (p, _o, _n) in enumerate(dots):
        for q, _o2, _n2 in dots[i + 1:]:
            if (p - q).length < bevel_view.SPREAD_DISTANCE - 0.01:
                check(False, f"dots overlap {p} {q}")
    only_a = bevel_view._dots(fake_view([a]))
    check(all(o == a.name for _p, o, _n in only_a), "only selected objects get dots")

    # beside the object: one dot per bevel, in a column right of the object's screen box
    bpy.context.scene.dnmt_mods.dots_placement = "SIDE"
    side = bevel_view._dots(ctx)
    per_side = {}
    for _pos, obj_name, name in side:
        per_side[(obj_name, name)] = per_side.get((obj_name, name), 0) + 1
    check(per_side == {(a.name, "dnmt_bevel_1"): 1, (a.name, "dnmt_bevel_2"): 1, (b.name, "dnmt_bevel_1"): 1}, f"side: one dot per bevel {per_side}")
    a_side = [p for p, o, _n in side if o == a.name]
    corners = [bevel_view.view.world_to_region_2d(ctx, a.matrix_world @ Vector(c)) for c in a.bound_box]
    check(len({round(p.x, 3) for p in a_side}) == 1 and a_side[0].x > max(c.x for c in corners) and a_side[0].y > a_side[1].y,
          "side: a column right of the object, top to bottom")
    bpy.context.scene.dnmt_mods.dots_placement = "GEOMETRY"

    # bevel faces for the hover (analysis runs in a timer; here right away)
    deferred = bevel_view._defer
    bevel_view._defer = lambda function: function()
    try:
        bevel_view.request_faces(a)
    finally:
        bevel_view._defer = deferred
    faces = bevel_view.bevel_faces(a, "dnmt_bevel_1")
    check(faces is not None and len(faces[1]) > 0, "hover: faces of bevel 1 found")
    if faces is not None:
        coords, tris = faces
        centres = coords[tris].mean(axis=1)
        check(bool((centres[:, 2] > 0.8).all()), "hover: bevel 1 faces are on the top ring")
    check([m.name for m in a.modifiers] == [m.name for m in a.modifiers if not m.name.startswith("__dnmt")], "hover: no markers left on the object")
    width = a.modifiers[0].width
    a.modifiers[0].width = 0.15
    check(bevel_view.bevel_faces(a, "dnmt_bevel_1") is None, "hover: a changed bevel needs a new analysis")
    a.modifiers[0].width = width

    bevel_view._buttons[4242] = dots
    pos, obj_name, name = dots[0]
    hit = bevel_view.button_at(ctx.region, (pos.x + 5, pos.y - 3))
    check(hit == (obj_name, name), f"click near a dot hits it {hit}")
    check(bevel_view.button_at(ctx.region, (pos.x + 60, pos.y + 60)) is None, "click away misses")

    # HUD layout
    h = hud.Hud("Bevel 1", accent=pure.bevel_color("dnmt_bevel_1"))
    h.anchor = (1590, 20)
    h.param("Width", "2 mm", key="move", active=True, typed="2.5")
    h.toggle("Harden normals", True, key="H")
    h.footer = "LMB confirm"
    placed = h.layout(lambda t, s: (len(t) * s * 0.6, s), 1.0, (1600, 900))
    x, top, w, hgt = placed["box"]
    check(x + w <= 1600 and top - hgt >= 0, f"HUD kept inside the region {placed['box']}")
    check(any(i[1] == "2.5_" for i in placed["items"]), "typed value shown with a cursor")

    # Modal: edit bevel 1 from object mode
    op = make_op(bevel_modal.DNMTMODS_OT_bevel)
    ctx.active_object = a
    result = op._start(ctx, event(x=800), "dnmt_bevel_1")
    check(result == {"RUNNING_MODAL"}, "modal starts")
    check(sorted(op.objects) == sorted([a.name, b.name]), "modal edits the whole group")
    check(bevel_view.state["modal"] == "dnmt_bevel_1", "dots hidden while editing")
    w0 = bevel_data.find_mod(a, "dnmt_bevel_1").width
    op.modal(ctx, event(x=850))
    w1 = bevel_data.find_mod(b, "dnmt_bevel_1").width
    check(w1 > w0, f"mouse right widens on every object ({w0:.4f} -> {w1:.4f})")
    op.modal(ctx, event(x=900, shift=True))
    w2 = bevel_data.find_mod(a, "dnmt_bevel_1").width
    check(0 < w2 - w1 < (w1 - w0) * 0.5, "shift = fine")
    op.modal(ctx, event(x=900, alt=True))
    op.modal(ctx, event(x=900 + 3 * bevel_modal.SEGMENT_PIXELS + 1, alt=True))
    check(bevel_data.find_mod(b, "dnmt_bevel_1").segments == 4, f"alt + mouse = segments ({bevel_data.find_mod(b, 'dnmt_bevel_1').segments})")
    op.modal(ctx, event("WHEELUPMOUSE"))
    check(bevel_data.find_mod(a, "dnmt_bevel_1").segments == 5, "wheel = segments")
    op.modal(ctx, event("H"))
    check(bevel_data.find_mod(b, "dnmt_bevel_1").harden_normals, "H toggles harden normals")
    op.modal(ctx, event("W"))
    check(bevel_data.find_mod(a, "dnmt_bevel_1").offset_type == "DEPTH", "W cycles width type")
    op.modal(ctx, event("W"))
    op.modal(ctx, event("W"))
    op.modal(ctx, event("W"))
    op.modal(ctx, event("W"))
    for key in ("TWO", "PERIOD", "FIVE"):
        op.modal(ctx, event(key))
    unit = bpy.context.scene.unit_settings
    expected = 2.5 / pure.display_factor(unit.system, unit.length_unit, unit.scale_length)
    check(abs(bevel_data.find_mod(b, "dnmt_bevel_1").width - expected) < 1e-6, f"typed 2.5 -> {expected}")
    op.build_hud()
    check(any(r.typed == "2.5" for r in op.hud.rows), "HUD shows typed value")
    from dnmtools.libs.hud import panel_hud, screen_overlay
    header, desc, hints, lines, active = panel_hud.content(op.hud)
    check(header == "Bevel 1" and lines[0] == ("Width", "2.5_") and active == 0,
          f"HUD in the DNMTools look: header, typed width in the list ({header}, {lines}, {active})")
    check(("H", "harden normals: on") in hints and ("LMB / Enter", "confirm") in hints and ("Move", "width") in hints,
          f"HUD in the DNMTools look: keys in the shortcut grid ({hints})")
    panel_hud.show(op.hud)
    check(screen_overlay._state["header"] == "Bevel 1" and screen_overlay._state["lines"][0] == ("Width", "2.5_"),
          "HUD in the DNMTools look: screen overlay filled")
    op.modal(ctx, event("ESC"))
    check(op.typed is None and bevel_view.state["modal"] == "dnmt_bevel_1", "Esc drops typing, modal goes on")
    result = op.modal(ctx, event("ESC"))
    check(result == {"CANCELLED"}, "Esc cancels")
    mod = bevel_data.find_mod(b, "dnmt_bevel_1")
    check(abs(mod.width - w0) < 1e-9 and mod.segments == 1 and not mod.harden_normals, "cancel restores every object")
    check(bevel_view.state["modal"] is None and not bevel_view.state["highlight"], "cancel clears view state")

    # new bevel params: exact values from the preferences
    from dnmtools.core import preferences as core_prefs
    fake = types.SimpleNamespace(bevel_remember_last=False, bevel_offset_type="OFFSET", bevel_width=0.0025,
                                 bevel_segments=3, bevel_profile=0.7, bevel_harden_normals=True,
                                 bevel_clamp_overlap=False, bevel_loop_slide=True)
    real_get = core_prefs.get_prefs
    core_prefs.get_prefs = lambda: fake
    try:
        params = make_op(bevel_modal.DNMTMODS_OT_bevel)._new_params(ctx, [a])
    finally:
        core_prefs.get_prefs = real_get
    check(params == {"offset_type": "OFFSET", "width": 0.0025, "segments": 3, "profile": 0.7, "harden_normals": True,
                     "use_clamp_overlap": False, "loop_slide": True}, f"new bevel: exact prefs values {params}")

    # Enter / Space after typing apply the bevel at once
    for confirm in ("RET", "SPACE"):
        op = make_op(bevel_modal.DNMTMODS_OT_bevel)
        op._start(ctx, event(x=800), "dnmt_bevel_1")
        for key in ("ONE", "PERIOD", "FIVE"):
            op.modal(ctx, event(key))
        result = op.modal(ctx, event(confirm))
        expected = 1.5 / pure.display_factor(unit.system, unit.length_unit, unit.scale_length)
        check(result == {"FINISHED"} and abs(bevel_data.find_mod(b, "dnmt_bevel_1").width - expected) < 1e-6,
              f"{confirm} after typing applies the bevel")

    # confirm remembers params for new bevels
    op = make_op(bevel_modal.DNMTMODS_OT_bevel)
    op._start(ctx, event(x=800), "dnmt_bevel_1")
    op.modal(ctx, event("WHEELUPMOUSE"))
    check(op.modal(ctx, event("LEFTMOUSE")) == {"FINISHED"}, "LMB confirms")
    check(bpy.context.scene.dnmt_mods.last_segments == 2, "last segments remembered")

    # cancel of a new bevel removes it
    op = make_op(bevel_modal.DNMTMODS_OT_bevel)
    op.change = bevel_data.assign([(a, ring[1:3])], "dnmt_bevel_3", params, smoothing=False)
    op.created = True
    op._start(ctx, event(x=800), "dnmt_bevel_3")
    op.build_hud()
    check("NEW" in op.hud.tags, "HUD tag NEW")
    op.modal(ctx, event("RIGHTMOUSE"))
    check(bevel_data.find_mod(a, "dnmt_bevel_3") is None and "dnmt_bevel_3" not in bevel_data.attrs(a), "RMB on a new bevel removes it")

    # X deletes
    op = make_op(bevel_modal.DNMTMODS_OT_bevel)
    op._start(ctx, event(x=800), "dnmt_bevel_2")
    check(op.modal(ctx, event("X")) == {"FINISHED"}, "X finishes")
    check(bevel_data.find_mod(a, "dnmt_bevel_2") is None and "dnmt_bevel_2" not in bevel_data.attrs(a), "X deleted the bevel")

    # U: the active object gets its own bevel, the others keep the old one
    ctx.active_object = a
    ring_edges = bevel_data.membership(a, ["dnmt_bevel_1"])["dnmt_bevel_1"]
    op = make_op(bevel_modal.DNMTMODS_OT_bevel)
    op._start(ctx, event(x=800), "dnmt_bevel_1")
    op.modal(ctx, event("U"))
    new = op.bevel
    check(new != "dnmt_bevel_1" and op.objects == [a.name], f"U: editing a new bevel on A only ({new})")
    check(bevel_data.find_mod(a, "dnmt_bevel_1") is None and bevel_data.find_mod(b, "dnmt_bevel_1") is not None,
          "U: B keeps bevel 1, A left it")
    check(bevel_data.membership(a, [new])[new] == ring_edges, "U: same edges on the new bevel")
    op.modal(ctx, event(x=900))
    check(bevel_data.find_mod(a, new).width != bevel_data.find_mod(b, "dnmt_bevel_1").width, "U: editing no longer touches B")
    op.modal(ctx, event("RET"))

    # X in Object Mode: off this object only
    b2 = b.copy()
    b2.data = b.data.copy()
    bpy.context.collection.objects.link(b2)
    ctx.active_object = b
    op = make_op(bevel_modal.DNMTMODS_OT_bevel)
    op._start(ctx, event(x=800), "dnmt_bevel_1")
    op.modal(ctx, event("X"))
    check(bevel_data.find_mod(b, "dnmt_bevel_1") is None and bevel_data.find_mod(b2, "dnmt_bevel_1") is not None,
          "X in Object Mode: off the active object only, the copy keeps it")

    dnmt_modifiers.unregister()


try:
    run()
except Exception:
    traceback.print_exc()
    failed += 1
print(f"{failed} failed")
os.unlink(TMP / "dnmtools")
sys.exit(1 if failed else 0)
