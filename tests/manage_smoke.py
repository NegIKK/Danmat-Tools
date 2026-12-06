"""Headless checks of the Manage Utilities tree: Tab levels, X / Shift+X, P / U.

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
from dnmtools import bools, manage_utils, screen_overlay, utility_tree  # noqa: E402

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


def start(host):
    op = fake_operator(manage_utils.VIEW3D_OT_OverlayManageUtils)
    ctx = context(host)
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
op.modal(ctx, key("TAB"))
check(op._host is hole and op.active_obj is notch, "tree: Tab goes into the utility's own utilities")
check(texts() == [(0, "D_Hole", False), (1, "D_Notch", True), (0, "D_Screw_proxy", False)], f"tree: path open, focus on level 2 {texts()}")
check(screen_overlay._state["rows"][0]["marker"] == "open", "tree: open marker on the path")
check(screen_overlay._state["header"] == "Body › D_Hole", f"tree: breadcrumbs ({screen_overlay._state['header']})")
op.modal(ctx, key("TAB"))
check(op._host is hole and any("No utilities" in t for t in op.reports), "tree: Tab on a leaf stays")
op.modal(ctx, key("TAB", shift=True))
check(op._host is body and op.active_obj is hole, "tree: Shift+Tab goes up onto the parent row")
op.modal(ctx, key("TAB", shift=True))
check(op._host is body, "tree: Shift+Tab on the root stays")

# --- P / U on the proxy -------------------------------------------------------------------
op.modal(ctx, key("WHEELDOWNMOUSE"))
check(op.active_obj is proxy, "proxy: selected")
op.modal(ctx, key("P"))
check(proxy.modifiers.get("print-offset") is not None and "print" in screen_overlay._state["rows"][1]["flags"], "P: print offset on, flagged")
op.modal(ctx, key("P"))
check(proxy.modifiers.get("print-offset") is None, "P: print offset off")
shared = proxy.data
op.modal(ctx, key("U"))
check(proxy.data is not shared and screw.data is shared, "U: proxy gets its own mesh")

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

addon.unregister()
check(True, "unregister")
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
