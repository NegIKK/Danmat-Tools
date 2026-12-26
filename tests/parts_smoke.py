"""Headless checks that parts/ (bake, mesh) stay separable: DNMTools works without them, and each works
without DNMTools as the add-on made by tools/build_part.py.

    blender -b --factory-startup --python tests/parts_smoke.py
"""

import ast
import importlib
import os
import pathlib
import sys
import tempfile
import types

import bpy

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import build_part  # noqa: E402

FAILS = []
PARTS = ("bake", "mesh")
OPERATORS = {"bake": ("object.rename_simple", "object.bake_group_select", "object.bake_groups_browse"),
             "mesh": ("mesh.smart_edge", "mesh.align_geo", "mesh.mesh_symmetrize", "mesh.custom_bridge", "mesh.set_length",
                      "mesh.dnmt_loop_curve", "mesh.dnmt_offset_cut")}


def check(cond, label):
    print(("ok   " if cond else "FAIL ") + label, flush=True)
    if not cond:
        FAILS.append(label)


def exists(idname):
    module, name = idname.split(".")
    return hasattr(bpy.types, f"{module.upper()}_OT_{name}")


def imports(path):
    """Imported modules as paths from the add-on's root ('libs.hud', 'parts.bake')."""
    package = path.relative_to(ROOT).with_suffix("").parts[:-1]
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.ImportFrom) and node.level:
            base = package[:len(package) - node.level + 1] + tuple((node.module or "").split(".") if node.module else ())
            for alias in node.names:
                yield ".".join(base + (alias.name,))


# --- who imports whom -----------------------------------------------------------------------------------
wrong = []
for part in PARTS:
    allowed = (f"parts.{part}.", "libs.", "core.config_visual")
    wrong += [f"{p.name}: {n}" for p in (ROOT / "parts" / part).rglob("*.py") for n in imports(p) if not (n + ".").startswith(allowed)]
check(not wrong, f"a part uses only itself and the shared code {wrong}")
wrong = [f"{p.relative_to(ROOT)}: {n}" for folder in ("core", "libs", "modules", "ui") for p in (ROOT / folder).rglob("*.py")
         for n in imports(p) if n.startswith("parts.")]
check(not wrong, f"DNMTools uses nothing of a part {wrong}")

# --- DNMTools without the parts -------------------------------------------------------------------------
tmp = pathlib.Path(tempfile.mkdtemp())
sys.path.insert(0, str(tmp))
bare = tmp / "dnmtools"
(bare / "parts").mkdir(parents=True)
for item in ("core", "libs", "modules", "ui", "assets", "__init__.py", "parts/__init__.py"):
    os.symlink(ROOT / item, bare / item)
import dnmtools  # noqa: E402

dnmtools.register()
check(not any(exists(i) for ids in OPERATORS.values() for i in ids) and exists("object.dnmt_bool"), "DNMTools alone: registers without the parts")


class Pie:
    def __init__(self):
        self.slots = []

    def operator(self, idname, **_kw):
        self.slots.append(idname)
        return types.SimpleNamespace()

    def separator(self):
        self.slots.append("")


def slots():
    from dnmtools.ui import pie, sections

    layout, draw = Pie(), sections.draw_pie_box
    sections.draw_pie_box = lambda p, _c: p.slots.append("box")
    try:
        pie.VIEW3D_MT_MainPieMenu.draw(types.SimpleNamespace(layout=types.SimpleNamespace(menu_pie=lambda: layout)), bpy.context)
    finally:
        sections.draw_pie_box = draw
    return layout.slots


empty = slots()
check(len(empty) == 6 and empty[0] == empty[4] == "", f"DNMTools alone: the pie keeps its places {empty}")

# --- each part without DNMTools, then next to it ----------------------------------------------------------
stored = bpy.context.scene.bl_system_properties_get(do_create=True)
stored["danmat_tools_props"] = {"wire_after_rename": 1, "digits_separator": "_", "set_length_ignore_wire_bbox": 1}
modules = {}
for alone in (False, True):
    if alone:
        dnmtools.unregister()
    for part in PARTS:
        if part not in modules:
            build_part.build(part, tmp)
            modules[part] = importlib.import_module(f"dnmt_{part}")
        modules[part].register()
        where = "alone" if alone else "next to DNMTools"
        check(all(exists(i) for i in OPERATORS[part]), f"{part} {where}: registers")
        if part == "bake":
            for obj in list(bpy.data.objects):
                bpy.data.objects.remove(obj)
            for _ in range(2):
                bpy.ops.mesh.primitive_cube_add()
            active = bpy.context.object
            active.name = "Bolt"
            bpy.ops.object.select_all(action='SELECT')
            bpy.context.scene.dnmt_bake.wire_after_rename = False
            operator = sys.modules["dnmt_bake.parts.bake.operators"].OBJECT_OT_RenameSimple      # no events in background
            result = operator.invoke(types.SimpleNamespace(report=print), bpy.context, types.SimpleNamespace(alt=False))
            check(sorted(o.name for o in bpy.data.objects) == ["Bolt_high", "Bolt_low"], f"bake {where}: Rename ({sorted(o.name for o in bpy.data.objects)}, {result})")
            if not alone:
                filled = slots()
                check(filled[0] == OPERATORS["bake"][0] and filled[4] == OPERATORS["bake"][1], "bake next to DNMTools: back in the pie")
        else:
            bpy.ops.object.mode_set(mode='EDIT')
            check(bpy.ops.mesh.smart_edge.poll() and bpy.ops.mesh.align_geo.poll(), f"mesh {where}: ready in Edit Mode")
            bpy.ops.object.mode_set(mode='OBJECT')
    if not alone:                                   # settings stored by older versions
        scene = bpy.context.scene
        for part in PARTS:
            getattr(scene, "dnmt_" + part).property_unset({"bake": "wire_after_rename", "mesh": "set_length_ignore_wire_bbox"}[part])
            sys.modules[f"dnmt_{part}.parts.{part}.props"]._adopt_now()
        check(scene.dnmt_bake.wire_after_rename and scene.dnmt_bake.digits_separator == "_" and scene.dnmt_mesh.set_length_ignore_wire_bbox,
              "settings of older files are taken over")
    for part in reversed(PARTS):
        modules[part].unregister()
check(not any(exists(i) for ids in OPERATORS.values() for i in ids) and not hasattr(bpy.types.Scene, "dnmt_bake"), "unregister")

print(f"\n{len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
