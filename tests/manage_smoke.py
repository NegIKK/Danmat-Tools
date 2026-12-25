"""Headless checks of the Manage Utilities tree: levels, X / Shift+X, C / D / E.

    blender -b --factory-startup --python tests/manage_smoke.py
"""

import os
import pathlib
import sys
import tempfile
import types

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
from dnmtools.modules.utilities import manage_utils  # noqa: E402
from dnmtools.libs.hud import screen_overlay  # noqa: E402
from dnmtools.modules.utilities import utility_tree  # noqa: E402

addon.register()


def reset():
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj)
    for mesh in list(bpy.data.meshes):
        bpy.data.meshes.remove(mesh)
    for group in list(bpy.data.node_groups):
        bpy.data.node_groups.remove(group)


def cube(name, loc=(0, 0, 0), size=2.0):
    bpy.ops.mesh.primitive_cube_add(size=size, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    return obj


def fake_operator(cls):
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


def context(active):
    bpy.context.view_layer.objects.active = active
    return types.SimpleNamespace(
        area=types.SimpleNamespace(type="VIEW_3D", tag_redraw=lambda: None),
        scene=bpy.context.scene, view_layer=bpy.context.view_layer, active_object=active, mode="OBJECT",
        evaluated_depsgraph_get=bpy.context.evaluated_depsgraph_get,
        window_manager=types.SimpleNamespace(modal_handler_add=lambda op: None, clipboard=""),
    )


def key(kind, shift=False, text=""):
    return types.SimpleNamespace(type=kind, value="PRESS", mouse_region_x=500, mouse_region_y=400,
                                 alt=False, ctrl=False, shift=shift, unicode=text)


def start(host, selected=None):
    op = fake_operator(manage_utils.VIEW3D_OT_OverlayManageUtils)
    ctx = context(host)
    if selected is not None:
        ctx.selected_objects = selected
    r = op.invoke(ctx, key("MOUSEMOVE"))
    return op, ctx, r


def texts():
    return [(r["depth"], r["text"], r["current"]) for r in screen_overlay._state["rows"]]


# --- scene: Body <- D_Hole (<- D_Notch), D_Screw_proxy --------------------------------------
reset()
body = cube("Body")
hole = cube("Hole", (1, 0, 0), 0.8)
notch = cube("Notch", (1.3, 0, 0), 0.3)
screw = cube("Screw", (-1, 0, 0), 0.5)
bools.bool_objects([hole], [notch], 'DIFFERENCE')
bools.bool_objects([body], [hole], 'DIFFERENCE')
bools.bool_objects([body], [screw], 'DIFFERENCE', proxy=True)
proxy = body.modifiers[-1].object

op, ctx, r = start(body)
check(r == {"RUNNING_MODAL"}, "tree: invoke")
check(texts() == [(0, "D_Hole", True), (0, "D_Screw_proxy", True)], f"tree: root level {texts()}")
rows = screen_overlay._state["rows"]
check(rows[0]["marker"] == "children" and rows[1]["marker"] is None, "tree: row with own utilities is marked")
check("proxy" in rows[1]["flags"], "tree: proxy flagged")
keys = [k for k, _v in op.hints()]
check("T" in keys and "D" not in keys and screen_overlay._state["hints"], f"hints: grid of shortcuts for a boolean row ({keys})")
from dnmtools.libs.hud import hud_assets  # noqa: E402
fonts = [item[0] for item in hud_assets.text_font_items()]
check(len(fonts) == 6 and hud_assets.text_font_id('INTER_TIGHT') not in (0, -1) and hud_assets.text_font_id('DEFAULT') == 0,
      f"fonts: bundled HUD fonts load ({fonts})")
op.modal(ctx, key("TAB"))
check(op._host is body and bpy.context.mode == 'OBJECT', "tree: Tab swallowed, no Edit Mode")
op._level_down(ctx)
check(op._host is hole and op.active_obj is notch, "tree: level down goes into the utility's own utilities")
check(texts() == [(0, "D_Hole", False), (1, "D_Notch", True), (0, "D_Screw_proxy", False)], f"tree: path open, focus on level 2 {texts()}")
check(screen_overlay._state["rows"][0]["marker"] == "open", "tree: open marker on the path")
check(screen_overlay._state["header"] == "Body › D_Hole", f"tree: breadcrumbs ({screen_overlay._state['header']})")
op._level_down(ctx)
check(op._host is hole and any("No utilities" in t for t in op.reports), "tree: level down on a leaf stays")
op._level_up(ctx)
check(op._host is body and op.active_obj is hole, "tree: level up goes onto the parent row")
op._level_up(ctx)
check(op._host is body, "tree: level up on the root stays")
alt = lambda kind: type("E", (), dict(vars(key(kind)), alt=True))()
seen = []
for _ in range(4):
    op.modal(ctx, alt("WHEELDOWNMOUSE"))
    seen.append((len(op._path), op.active_obj.name))
check(seen[:3] == [(1, "D_Notch"), (0, "D_Screw_proxy"), (0, "D_Hole")], f"alt+wheel: walks every level depth first ({seen})")
op.modal(ctx, alt("WHEELUPMOUSE"))
check((len(op._path), op.active_obj.name) == (0, "D_Hole"), f"alt+wheel up: one step back ({op.active_obj.name})")
while op._path:
    op._level_up(ctx)
op._set_index(ctx, 0)

# --- P / U on the proxy -------------------------------------------------------------------
op.modal(ctx, key("WHEELDOWNMOUSE"))
check(op.active_obj is proxy, "proxy: selected")
op.modal(ctx, key("C"))
check(proxy.modifiers.get("print-offset") is not None and "print" in screen_overlay._state["rows"][1]["flags"], "C: print offset on, flagged")
op.modal(ctx, key("C"))
check(proxy.modifiers.get("print-offset") is None, "C: print offset off")
op.modal(ctx, key("D"))
check(bools.proxy_source(proxy) is None and len(proxy.data.vertices) == len(screw.data.vertices) and proxy.data is not screw.data,
      "D: proxy gets its own copy of the geometry")

# --- toggle utils: hide all levels, show direct (Shift: all) -------------------------------
from dnmtools.libs import main_tools  # noqa: E402
for o in (hole, notch, proxy):
    o.hide_set(False)
check(main_tools.toggle_utilities([body]) is False and all(not o.visible_get() for o in (hole, notch, proxy)), "toggle: hides every level")
main_tools.toggle_utilities([body])
check(hole.visible_get() and proxy.visible_get() and not notch.visible_get(), "toggle: shows only direct utilities")
main_tools.toggle_utilities([body])
main_tools.toggle_utilities([body], show_all=True)
check(hole.visible_get() and notch.visible_get(), "toggle shift: shows nested too")
check(screw.visible_get(), "toggle: proxy's original (a normal object) untouched")

# --- Keep Visible -------------------------------------------------------------------------------
check(not main_tools.keeps_visible(hole) and main_tools.keeps_visible(screw), "keep visible: off for wire, on for textured by default")
main_tools.set_keep_visible(hole, True)
check(main_tools.toggle_utilities([body]) is False and hole.visible_get() and not notch.visible_get() and not proxy.visible_get(),
      "keep visible: toggle hides the others, the kept one stays")
check(main_tools.toggle_utilities([body]) is True and proxy.visible_get(), "keep visible: a kept one alone does not block showing")
check(not proxy.hide_viewport and notch.hide_viewport, "toggle show: monitor back on for direct ones, nested stay hidden")
main_tools.toggle_utilities([body])
check(proxy.hide_get() and proxy.hide_viewport and proxy.hide_render, "toggle hide: eye, monitor and render")
check(not hole.hide_viewport, "keep visible: monitor untouched")
main_tools.toggle_utilities([body])
check(not proxy.hide_viewport and proxy.visible_get() and proxy.hide_render, "toggle show: a wire utility stays out of renders")
empty = bpy.data.objects.new("MirrorCenter", None)
bpy.context.scene.collection.objects.link(empty)
check(empty.display_type == 'TEXTURED' and not main_tools.keeps_visible(empty), "keep visible: empties off by default")
bpy.data.objects.remove(empty)
hole.display_type = 'BOUNDS'
check(main_tools.keeps_visible(hole), "keep visible: set by hand, display type no longer decides")
hole.display_type = 'WIRE'
op.modal(ctx, key("E"))
check(main_tools.keeps_visible(proxy) and "keep" in screen_overlay._state["rows"][1]["flags"], "E: keep visible on, flagged")
op.modal(ctx, key("E"))
check(not main_tools.keeps_visible(proxy) and "keep" not in screen_overlay._state["rows"][1]["flags"], "E: keep visible off")
select = [o for o in bpy.context.view_layer.objects if o.select_get()]
for o in bpy.context.view_layer.objects:
    o.select_set(o in (hole, proxy))
bpy.ops.object.dnmt_keep_visible()
check(main_tools.keeps_visible(hole) and main_tools.keeps_visible(proxy), "operator: mixed selection -> all on")
bpy.ops.object.dnmt_keep_visible()
check(not main_tools.keeps_visible(hole) and not main_tools.keeps_visible(proxy), "operator: all on -> all off")
for o in bpy.context.view_layer.objects:
    o.select_set(o in select)
del hole[main_tools.KEEP_VISIBLE]

# --- X ------------------------------------------------------------------------------------
proxy_mesh = proxy.data.name
op.modal(ctx, key("X"))
check("D_Screw_proxy" not in bpy.data.objects and proxy_mesh not in bpy.data.meshes, "X: unused proxy deleted with its mesh")
check(screw.name in bpy.data.objects and screw.display_type == 'TEXTURED', "X: proxy's original kept")
check(texts() == [(0, "D_Hole", True)], f"X: rows reloaded {texts()}")
loc = hole.matrix_world.translation.copy()
op.modal(ctx, key("X"))
check(not any(m.type == 'BOOLEAN' for m in body.modifiers), "X: modifier removed")
check(hole.name == "Hole" and hole.display_type == 'TEXTURED' and hole.parent is None and not hole.hide_render,
      f"X: unused cutter back to a normal object ({hole.name}, {hole.display_type}, {hole.parent})")
check((hole.matrix_world.translation - loc).length < 1e-6, "X: transform kept")
check(op._view_handler is None, "X: last utility removed -> modal finishes")

# X keeps an object still used elsewhere
reset()
a, b = cube("A"), cube("B", (3, 0, 0))
c = cube("C", (1.5, 0, 0), 0.5)
bools.bool_objects([a, b], [c], 'DIFFERENCE')
check(utility_tree.remove_row(utility_tree.rows(a)[0]) == 'kept' and c.display_type == 'WIRE', "X: cutter used by another host stays a cutter")

# --- Shift+X --------------------------------------------------------------------------------
reset()
body = cube("Body")
other = cube("Other", (4, 0, 0))
hole = cube("Hole", (1, 0, 0), 0.8)
notch = cube("Notch", (1.3, 0, 0), 0.3)
inner = cube("Inner", (1.1, 0, 0), 0.2)
deco = cube("Deco", (1, 1, 0), 0.2)
bools.bool_objects([hole], [notch], 'DIFFERENCE')
bools.bool_objects([hole], [inner], 'DIFFERENCE')
bools.bool_objects([other], [notch], 'DIFFERENCE')        # Notch is also used by Other
bools.bool_objects([body], [hole], 'DIFFERENCE')
bools.parent_keep(deco, hole)                              # ordinary child
mirror = other.modifiers.new("Mirror", 'MIRROR')
mirror.mirror_object = hole                                # optional pointer
hole_mesh, inner_mesh = hole.data.name, inner.data.name
deco_loc = deco.matrix_world.translation.copy()

op, ctx, r = start(body)
op.modal(ctx, key("X", shift=True))
check(op._confirm is not None and "Delete with the whole subtree?" == screen_overlay._state["header"], "shift+x: asks first")
desc = " ".join(screen_overlay._state["description"])
check("D_Hole" in desc and "D_Inner" in desc and "D_Notch" not in desc, f"shift+x: warning lists the subtree ({desc})")
op.modal(ctx, key("ESC"))
check(op._confirm is None and "D_Hole" in bpy.data.objects, "shift+x: Esc keeps everything")
op.modal(ctx, key("X", shift=True))
r = op.modal(ctx, key("RET"))
check("D_Hole" not in bpy.data.objects and "D_Inner" not in bpy.data.objects, "shift+x: object and its own utilities deleted")
check(hole_mesh not in bpy.data.meshes and inner_mesh not in bpy.data.meshes, "shift+x: no orphan meshes")
check("D_Notch" in bpy.data.objects and any(m.type == 'BOOLEAN' and m.object == notch for m in other.modifiers),
      "shift+x: utility still used elsewhere stays")
check(not any(m.type == 'BOOLEAN' for m in body.modifiers), "shift+x: host modifier removed")
check(other.modifiers.get("Mirror") is not None and other.modifiers["Mirror"].mirror_object is None, "shift+x: optional pointer cleared, modifier kept")
check(deco.parent is body and (deco.matrix_world.translation - deco_loc).length < 1e-6, "shift+x: ordinary child reparented in place")
check(r == {"FINISHED"} and op._view_handler is None, "shift+x: no utilities left -> modal finishes")

# --- panel node group goes with the last panel ---------------------------------------------
reset()
body = cube("Body")
c = cube("C", (0, 0, 1), 0.8)
bools.bool_objects([body], [c], 'PANEL')
check(bpy.data.node_groups.get(bools.PANEL_GROUP) is not None, "panel: node group exists")
utility_tree.remove_row(utility_tree.rows(body)[0])
check(bpy.data.node_groups.get(bools.PANEL_GROUP) is None, "panel: X removes the unused node group")

# --- cycles -----------------------------------------------------------------------------------
reset()
a, b = cube("A"), cube("B", (1, 0, 0), 0.5)
m1 = a.modifiers.new("ab", 'BOOLEAN'); m1.object = b
m2 = b.modifiers.new("ba", 'BOOLEAN'); m2.object = a
op, ctx, r = start(a)
check(texts() == [(0, "B", True)] and screen_overlay._state["rows"][0]["marker"] is None, f"cycle: root not shown below itself {texts()}")
plan = utility_tree.plan_delete(utility_tree.rows(a)[0])
check([o.name for o in plan['objects']] == ["B"], "cycle: plan does not run away")
op.finish(ctx)

# --- viewport: distance field, highlight -----------------------------------------------------
from dnmtools.modules.utilities import utility_highlight  # noqa: E402
from dnmtools.libs.dnmt_draw import meshview, patterns  # noqa: E402
import numpy as np  # noqa: E402

reset()
body = cube("Body", size=2.0)
pin = cube("Pin", (0, 0, 1.0), 0.6)
pin.scale.z = 4.0                                  # from z=-0.2 to 2.2, half inside the body
bpy.context.view_layer.update()
bools.bool_objects([body], [pin], 'DIFFERENCE')
dg = bpy.context.evaluated_depsgraph_get()
surface = meshview.SurfaceDistance(body, dg)
preview = meshview.MeshPreview(pin, dg)
field = patterns.DistanceField(surface, preview.coords.min(axis=0), preview.coords.max(axis=0), falloff=1.0)
near = field.sample(np.array([[0.3, 0.0, 0.9]]))[0]      # on the wall of the cut hole
far = field.sample(np.array([[0.0, 0.0, 2.15]]))[0]
check(near < 0.1 and far > 0.9 and max(field.shape) <= 24, f"field: 0 on the surface, 1 far away ({near:.2f}, {far:.2f}, {field.shape})")
row = utility_tree.rows(body)[0]
host_preview = meshview.MeshPreview(body, dg)
hl = utility_highlight.Highlight(row, dg, host_preview)
check(hl.preview is not None and hl.count > 0, "highlight: boolean -> contact faces found")
check(len(host_preview.tris) > len(hl.preview.tris) and host_preview._gpu == {}, "highlight: shared host preview left intact")
centres = hl.preview.coords[hl.preview.tris].mean(axis=1)
on_pin = meshview.SurfaceDistance(pin, dg).distances(centres)
check(float(on_pin.max()) < 0.01, f"highlight: contact faces lie on the pin ({float(on_pin.max()):.4f})")
check(len(hl.preview.edges) > 0, "highlight: outline of the region")
check(row.mod.show_viewport, "highlight: modifier state untouched")

# deferred Added Faces: contact while scrolling, the analysis (on a copy) when the wheel rests
op, ctx, r = start(body)
op._highlight = 'ADDED'
op._highlights.clear()
users = body.data.users
op._set_index(ctx, 0)
hl = op._highlight_of(op.active_row)
check(hl is not None and hl.method == 'CONTACT' and op._provisional and op._analyse_timer is not None,
      "deferred: contact at once, analysis scheduled")
op._run_analysis()
hl = op._highlight_of(op.active_row)
check(hl is not None and hl.method == 'ADDED' and not op._provisional, f"deferred: Added Faces after the rest ({hl and hl.method})")
check(not any(o.name.startswith("__dnmt_added_") for o in bpy.data.objects)
      and not any(m.name.startswith("__dnmt_added_") or m.users == 0 for m in bpy.data.meshes) and body.data.users == users,
      "deferred: the work copy and its mesh are gone, the object untouched")
check(op._flash() > 0.5, "flash: bright right after the row changed")
op._fade_start -= op.FLASH_SECONDS
check(op._flash() == 0.0, "flash: settled after FLASH_SECONDS")
op.finish(ctx)
check(op._analyse_timer is None, "deferred: finish stops the timer")

reset()
body = cube("Body", (1.5, 0, 0), 2.0)
axis = cube("Axis", (0, 0, 0), 0.2)
mirror = body.modifiers.new("Mirror", 'MIRROR'); mirror.mirror_object = axis
dg = bpy.context.evaluated_depsgraph_get()
hl = utility_highlight.Highlight(utility_tree.rows(body)[0], dg)
check(hl.preview is None, "highlight: none for a mirror (silhouette instead)")

op, ctx, r = start(body)
pat0, h0 = op._pattern, op._highlight
op.modal(ctx, key("F"))
op.modal(ctx, key("H"))
check(op._pattern == pat0 and op._highlight == h0 and not {"F", "H"} & {k for k, _v in op.hints()}, "F / H: prefs only, not in the modal")
op.finish(ctx)

# --- several hosts: trees one under the other, the wheel runs on into the next host ---------------
reset()
a = cube("A", (0, 0, 0))
b = cube("B", (5, 0, 0))
plain = cube("Plain", (10, 0, 0))
a1, a2, b1 = cube("A1", (0.9, 0, 0), 0.5), cube("A2", (-0.9, 0, 0), 0.5), cube("B1", (5.9, 0, 0), 0.5)
b1n = cube("B1n", (6.1, 0, 0), 0.2)
bools.bool_objects([a], [a1], 'DIFFERENCE')
bools.bool_objects([a], [a2], 'DIFFERENCE')
bools.bool_objects([b1], [b1n], 'DIFFERENCE')
bools.bool_objects([b], [b1], 'DIFFERENCE')
op, ctx, r = start(b, [a, b, plain, b1])
check([o.name for o in op._roots] == ["B", "A"], f"hosts: active first, without plain objects and own utilities ({[o.name for o in op._roots]})")
rows = screen_overlay._state["rows"]
check([(x["text"], x["current"], bool(x.get("gap"))) for x in rows] == [("D_B1", True, False), ("D_A1", False, True), ("D_A2", False, False)],
      f"hosts: trees one under the other, a gap before the next host ({[(x['text'], x.get('gap')) for x in rows]})")
check(screen_overlay._state["header"] == "B", "hosts: header is the current host")
lh = screen_overlay.line_height(20)
check(screen_overlay.row_offsets(rows, lh)[1] > lh * 1.5, "hosts: wider gap between hosts")
op.modal(ctx, key("WHEELDOWNMOUSE"))
check(op._root is a and op.active_obj.name == "D_A1" and screen_overlay._state["header"] == "A",
      f"hosts: wheel past the last row goes into the next host ({op._root.name}, {op.active_obj.name})")
check([x["text"] for x in screen_overlay._state["rows"]] == ["D_B1", "D_A1", "D_A2"], "hosts: order of the hosts kept")
op.modal(ctx, key("WHEELUPMOUSE"))
check(op._root is b and op.active_obj.name == "D_B1", "hosts: wheel up goes back onto the last row of the previous host")
op.modal(ctx, key("WHEELUPMOUSE"))
check(op._root is a and op.active_obj.name == "D_A2", "hosts: wheel up from the first host wraps to the last row of the last one")
seen = []
for _i in range(4):
    op._walk(ctx, 1)
    seen.append((op._root.name, op.active_obj.name))
check(seen == [("B", "D_B1"), ("B", "D_B1n"), ("A", "D_A1"), ("A", "D_A2")], f"hosts: alt+wheel walks every level of every host ({seen})")
op._walk(ctx, -1)
op._walk(ctx, -1)
check(op.active_obj.name == "D_B1n" and screen_overlay._state["header"] == "B › D_B1", "hosts: header names the host of the current utility")
op.modal(ctx, key("ESC"))
check({o.name for o in bpy.data.objects if o.select_get()} == {"A", "B", "Plain"} and bpy.context.view_layer.objects.active is b,
      f"hosts: Esc gives the selection back, utilities hidden again ({sorted(o.name for o in bpy.data.objects if o.select_get())}, {bpy.context.view_layer.objects.active.name})")
op, ctx, r = start(b, [a, b])
op.modal(ctx, key("X"))
check(op._root is a and [o.name for o in op._roots] == ["A"] and op._view_handler is not None,
      "hosts: last utility of a host removed -> on to the next host, the modal goes on")
op.finish(ctx)

# --- GPU: hatch / field on an offscreen ---------------------------------------------------------
import gpu  # noqa: E402
OUT = pathlib.Path(os.environ.get("DNMT_TEST_OUT", tempfile.mkdtemp()))
from mathutils import Matrix  # noqa: E402
try:
    gpu.init()
    gpu_ok = True
except Exception as exc:
    gpu_ok = False
    print("skip GPU:", exc)
if gpu_ok:
    reset()
    quad_host = cube("Host", (0, 0, -1.0), 2.0)
    plate = cube("Plate", (0, 0, 0), 2.0)
    plate.scale.z = 0.01
    dg = bpy.context.evaluated_depsgraph_get()
    preview = meshview.MeshPreview(plate, dg)
    W = H = 96
    view = Matrix.Translation((0, 0, -5))
    proj = Matrix(((4.0, 0, 0, 0), (0, 4.0, 0, 0), (0, 0, -1, -0.2), (0, 0, -1, 0)))
    fake_ctx = types.SimpleNamespace(region_data=types.SimpleNamespace(view_matrix=view, is_perspective=True, view_rotation=view.to_quaternion()))

    def render_mode(mode):
        off = gpu.types.GPUOffScreen(W, H)
        with off.bind():
            fb = gpu.state.active_framebuffer_get()
            fb.clear(color=(0, 0, 0, 1), depth=1.0)
            with gpu.matrix.push_pop(), gpu.matrix.push_pop_projection():
                gpu.matrix.load_matrix(view)
                gpu.matrix.load_projection_matrix(proj)
                preview.draw(fake_ctx, mode, face_color=(1, 1, 1, 0.2), wire_color=(1, 1, 1, 1))
            buf = fb.read_color(0, 0, W, H, 4, 0, 'FLOAT')
        off.free()
        return np.array(buf.to_list(), np.float32).reshape(H, W, 4)[..., 0]

    def render(**kw):
        off = gpu.types.GPUOffScreen(W, H)
        with off.bind():
            fb = gpu.state.active_framebuffer_get()
            fb.clear(color=(0, 0, 0, 1), depth=1.0)
            with gpu.matrix.push_pop(), gpu.matrix.push_pop_projection():
                gpu.matrix.load_matrix(view)
                gpu.matrix.load_projection_matrix(proj)
                preview.draw(fake_ctx, "FACES", face_color=(1, 1, 1, 0.2), wire_color=(0, 0, 0, 0), **kw)
            buf = fb.read_color(0, 0, W, H, 4, 0, 'FLOAT')
        off.free()
        return np.array(buf.to_list(), np.float32).reshape(H, W, 4)[..., 0]

    solid = render()
    hatch = render(pattern="HATCH")
    mid = solid[H // 2 - 10:H // 2 + 10, W // 2 - 10:W // 2 + 10]
    mid_h = hatch[H // 2 - 10:H // 2 + 10, W // 2 - 10:W // 2 + 10]
    check(mid.std() < 0.01 and mid.mean() > 0.05, f"gpu: solid fill is even ({mid.mean():.2f})")
    check(mid_h.std() > 0.1 and mid_h.max() > mid.mean() * 2, f"gpu: hatch makes stripes (std {mid_h.std():.2f})")
    # field: a small host under the plate's centre; far parts of the plate fade out
    small = cube("Small", (0, 0, -0.21), 0.4)          # top at z = -0.01, under the plate
    bpy.context.view_layer.update()
    surface = meshview.SurfaceDistance(small, bpy.context.evaluated_depsgraph_get())
    field = patterns.DistanceField(surface, preview.coords.min(axis=0), preview.coords.max(axis=0), falloff=0.3)
    faded = render(field=field, field_floor=0.0)
    np.save(OUT / "faded.npy", faded); np.save(OUT / "solid.npy", solid); np.save(OUT / "hatch.npy", hatch)
    centre, corner = faded[H // 2, W // 2], faded[H // 2 + 30, W // 2 + 30]
    check(centre > 0.1 and corner < centre * 0.2, f"gpu: field shows the part near the host, fades the rest ({centre:.3f}, {corner:.3f})")
    # lattice: index arrays from grid slicing are not contiguous - used to raise in the draw handler
    bpy.ops.object.add(type='LATTICE')
    lat = bpy.context.active_object
    lat.data.points_u = lat.data.points_v = lat.data.points_w = 3
    bpy.context.view_layer.update()
    preview = meshview.MeshPreview(lat, bpy.context.evaluated_depsgraph_get())
    lit = {}
    for mode in ("SILHOUETTE", "WIRE"):
        try:
            lit[mode] = float(render_mode(mode).max())
        except Exception as exc:
            lit[mode] = repr(exc)
    check(all(isinstance(v, float) and v > 0.2 for v in lit.values()), f"gpu: lattice preview draws ({lit})")

if gpu_ok:
    # the list HUD with a host gap and the bevel HUD (lines with values) draw without errors
    from dnmtools.libs.dnmt_draw import hud as dhud  # noqa: E402
    from dnmtools.libs.hud import panel_hud  # noqa: E402
    lit = {}
    for name in ("rows", "bevel"):
        screen_overlay.clear()
        screen_overlay.show()
        if name == "rows":
            screen_overlay.set_position(20, 200)
            screen_overlay.set_header("Host")
            screen_overlay.set_rows([{"depth": 0, "text": "D_A", "active": True}, {"depth": 1, "text": "D_B"},
                                     {"depth": 0, "text": "D_C", "gap": True, "current": False}])
        else:
            h = dhud.Hud("Bevel 1")
            h.anchor = (20, 200)
            h.param("Width", "2 mm", key="Move", active=True)
            h.param("Segments", "3", key="Alt")
            h.toggle("Harden normals", True, key="H")
            h.footer = "LMB confirm  \u00b7  Esc cancel"
            panel_hud.show(h)
        off = gpu.types.GPUOffScreen(320, 320)
        try:
            with off.bind():
                fb = gpu.state.active_framebuffer_get()
                fb.clear(color=(0, 0, 0, 1))
                with gpu.matrix.push_pop(), gpu.matrix.push_pop_projection():
                    gpu.matrix.load_identity()
                    gpu.matrix.load_projection_matrix(Matrix(((2 / 320, 0, 0, -1), (0, 2 / 320, 0, -1), (0, 0, 1, 0), (0, 0, 0, 1))))
                    screen_overlay.draw()
                buf = fb.read_color(0, 0, 320, 320, 4, 0, 'FLOAT')
            lit[name] = float(np.array(buf.to_list(), np.float32)[..., 0].max())
        except Exception as exc:
            lit[name] = repr(exc)
        off.free()
    screen_overlay.clear()
    check(all(isinstance(v, float) and v > 0.3 for v in lit.values()), f"gpu: list HUD with host gap and bevel HUD draw ({lit})")
    hud_assets._texture()
    check(patterns._state["shader"] is not None and hud_assets._state["texture"] is not None, "gpu: caches filled")
    del preview, field, off, fb                 # the test's own GPU objects: Blender crashes on exit with them

addon.unregister()
check(patterns._state["shader"] is None and patterns._state["dummy"] is None and hud_assets._state["texture"] is None,
      "unregister: no GPU objects kept (crash on exit)")
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
