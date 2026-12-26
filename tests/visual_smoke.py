"""Headless checks of Silhouette and Non-Manifold edges (drawing itself needs a window).

    blender -b --factory-startup --python tests/visual_smoke.py
"""

import os
import pathlib
import sys
import tempfile

import bmesh
import bpy

ROOT = pathlib.Path(__file__).resolve().parent.parent
FAILS = []


def check(cond, label):
    print(("ok   " if cond else "FAIL ") + label, flush=True)
    if not cond:
        FAILS.append(label)


tmp = pathlib.Path(tempfile.mkdtemp())
os.symlink(ROOT, tmp / "dnmtools")
sys.path.insert(0, str(tmp))
import addon_utils  # noqa: E402
from bl_ui import space_view3d  # noqa: E402

helper = space_view3d._toggle_xray_operator
addon_utils.enable("dnmtools", default_set=True)
from dnmtools.modules.visual import nonmanifold, silhouette  # noqa: E402

prefs = bpy.context.preferences.addons["dnmtools"].preferences


def view():
    return next(space for _screen, _key, space in silhouette._views())


# --- silhouette ---------------------------------------------------------------------------------
space = view()
shading = space.shading
others = [s for _screen, _key, s in silhouette._views() if s != space]


def solid(light):
    shading.type, shading.light = 'SOLID', light


def matcap():
    solid('MATCAP')
    shading.studio_light = [s.name for s in bpy.context.preferences.studio_lights if s.type == 'MATCAP'][-1]
    shading.show_cavity, shading.cavity_type, shading.show_xray = True, 'BOTH', True
    shading.background_type, shading.background_color = 'VIEWPORT', (0.2, 0.4, 0.6)


def studio():
    solid('STUDIO')
    shading.studio_light = [s.name for s in bpy.context.preferences.studio_lights if s.type == 'STUDIO'][-1]
    shading.show_shadows, shading.color_type, shading.background_type = True, 'RANDOM', 'WORLD'


def material():
    shading.type = 'MATERIAL'
    shading.studiolight_rotate_z = 1.0


def wire():
    shading.type = 'WIREFRAME'
    space.overlay.show_overlays = False


def rendered():
    shading.type = 'RENDERED'
    space.overlay.show_overlays = True


for setup in (matcap, studio, material, wire, rendered):
    setup()
    before = silhouette.capture(space)
    silhouette.turn_on(space)
    flat = all(getattr(shading, name) == value for name, value in silhouette.FLAT.items()) and not space.overlay.show_overlays
    colors = tuple(shading.single_color) == (1, 1, 1) and tuple(shading.background_color) == (0, 0, 0)
    check(flat and colors and silhouette.is_on(space), f"silhouette from {setup.__name__}: flat white on black")
    check(not any(silhouette.is_on(s) for s in others), "silhouette: other viewports are left alone")
    silhouette.turn_off(space)
    check(silhouette.capture(space) == before and not silhouette.is_on(space), f"silhouette off: {setup.__name__} as it was")

matcap()
before = silhouette.capture(space)
silhouette.turn_on(space)
prefs.silhouette_color = (0.0, 1.0, 0.0)
check(tuple(shading.single_color) == (0, 1, 0), "silhouette: a new colour shows at once")
file = str(tmp / "saved.blend")
bpy.ops.wm.save_as_mainfile(filepath=file)
bpy.ops.wm.open_mainfile(filepath=file, load_ui=True)
space = view()
check(silhouette.is_on(space), "silhouette: a file saved in the mode opens in it")
silhouette.turn_off(space)
check(silhouette.capture(space) == before, "silhouette: and goes back to the view from before")
check(space_view3d._toggle_xray_operator is not helper, "header: the button is next to X-Ray")

# --- non-manifold ---------------------------------------------------------------------------------
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj)
bpy.ops.mesh.primitive_cube_add()
cube = bpy.context.object


def count(obj):
    return len(nonmanifold.object_edges(obj, bpy.context.evaluated_depsgraph_get()))


check(count(cube) == 0, "a closed cube has none")
bm = bmesh.new()
bm.from_mesh(cube.data)
bm.faces.ensure_lookup_table()
bmesh.ops.delete(bm, geom=[bm.faces[0]], context='FACES_ONLY')
bm.to_mesh(cube.data)
bm.free()
points = nonmanifold.object_edges(cube, bpy.context.evaluated_depsgraph_get())
check(points.shape == (4, 2, 3) and abs(points).max() == 1.0, "a missing face: its four edges")
cube.modifiers.new("Solidify", 'SOLIDIFY')
check(count(cube) == 0, "after modifiers: Solidify closes it")
cube.modifiers.clear()
bpy.ops.object.mode_set(mode='EDIT')
bm = bmesh.from_edit_mesh(cube.data)
bm.faces.ensure_lookup_table()
bmesh.ops.delete(bm, geom=[bm.faces[0]], context='FACES_ONLY')
bmesh.update_edit_mesh(cube.data)
expected = sum(len(e.link_faces) != 2 for e in bm.edges)
check(expected > 4 and count(cube) == expected, f"Edit Mode: the mesh as it is being edited ({count(cube)})")
bpy.ops.object.mode_set(mode='OBJECT')
bpy.ops.mesh.primitive_plane_add()
plane = bpy.context.object
check(set(nonmanifold.checked_objects(bpy.context)) == {cube, plane}, "all visible meshes are checked")
cube.hide_set(True)
check(nonmanifold.checked_objects(bpy.context) == [plane], "a hidden one is not")
plane.display_type = 'WIRE'
check(nonmanifold.checked_objects(bpy.context) == [], "a wire cutter is not")
check(all(abs(a - b) < 1e-6 for a, b in zip(nonmanifold.complement((1, 0, 0)), (0, 1, 1))), "the glow of red is cyan")
prefs.nonmanifold_color = (0.0, 0.0, 1.0)
check(all(abs(a - b) < 1e-5 for a, b in zip(prefs.nonmanifold_glow_color, (1, 1, 0))), "a new edge colour brings its complementary glow")

# --- off -------------------------------------------------------------------------------------------
silhouette.turn_on(space)
addon_utils.disable("dnmtools", default_set=True)
check(silhouette.capture(space) == before, "the add-on off: no viewport is left in the mode")
check(space_view3d._toggle_xray_operator is helper and not hasattr(bpy.types.WindowManager, "dnmt_nonmanifold"), "unregister")
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
