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
check(space_view3d._toggle_xray_operator is not helper, "header: the buttons are next to X-Ray")

# --- non-manifold ---------------------------------------------------------------------------------
for obj in list(bpy.data.objects):
    bpy.data.objects.remove(obj)
bpy.ops.mesh.primitive_cube_add()
cube = bpy.context.object


def outside(*objects):
    """{object name: (edges, length in the object's space)} of the open edges that are outside."""
    bpy.context.view_layer.update()
    search = nonmanifold.find_outside(objects or [cube])
    try:
        while True:
            next(search)
    except StopIteration as done:
        names = {o.session_uid: o.name for o in bpy.data.objects}
        return {names[uid]: (edges, round(float(sum(((s[:, 0] - s[:, 1]) ** 2).sum(axis=1) ** 0.5)), 2))
                for uid, (s, edges) in done.value.items()}


def open_bottom(obj):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    face = min(bm.faces, key=lambda f: f.calc_center_median().z)
    bmesh.ops.delete(bm, geom=[face], context='FACES_ONLY')
    bm.to_mesh(obj.data)
    bm.free()


def part(name, location, size=(1, 1, 1), rotation=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=location, rotation=rotation)
    obj = bpy.context.object
    obj.name, obj.scale = name, size
    open_bottom(obj)
    return obj


check(outside() == {}, "a closed cube has none")
open_bottom(cube)
check(outside() == {"Cube": (4, 8.0)}, f"a missing face: its four edges {outside()}")
cube.modifiers.new("Solidify", 'SOLIDIFY')
check(outside() == {}, "after modifiers: Solidify closes it")
cube.modifiers.clear()
bpy.ops.object.mode_set(mode='EDIT')
bm = bmesh.from_edit_mesh(cube.data)
bm.faces.ensure_lookup_table()
bmesh.ops.delete(bm, geom=[bm.faces[0]], context='FACES_ONLY')
bmesh.update_edit_mesh(cube.data)
expected = sum(len(e.link_faces) != 2 for e in bm.edges)
check(expected > 4 and outside()["Cube"][0] == expected, f"Edit Mode: the mesh as it is being edited {outside()}")
bpy.ops.object.mode_set(mode='OBJECT')

for hollow in (False, True):
    bpy.data.objects.remove(cube)
    bpy.ops.mesh.primitive_cube_add(size=1)
    cube = bpy.context.object
    cube.name, cube.scale = "Base", (6, 6, 1)
    if hollow:
        open_bottom(cube)
    parts = [cube, part("Sunk", (-2, -1.5, 0.8)), part("Barely", (-2, 1.5, 0.999)), part("Above", (2, 1.5, 1.001)),
             part("Sideways", (3.2, -1.5, 0.1), (1, 1, 0.6)), part("Tilted", (0.2, -1.5, 0.9), rotation=(0, 0.5, 0))]
    found = outside(*parts)
    found.pop("Base", None)
    kind = "an open" if hollow else "a closed"
    check("Sunk" not in found and "Barely" not in found, f"in {kind} base: sunk edges are left out {found}")
    check(found.get("Above") == (4, 4.0), f"on {kind} base: a part 1 mm above it is found")
    check(found.get("Sideways", (0, 0))[0] == 3 and abs(found["Sideways"][1] - 2.4) < 0.03, f"in {kind} base: only what sticks out of its side")
    check(found.get("Tilted", (0, 0))[0] == 3, f"in {kind} base: the raised side of a tilted part")
    if hollow:
        bpy.ops.object.select_all(action='SELECT')
        bpy.context.view_layer.objects.active = cube
        bpy.ops.object.join()
        joined = outside(cube)["Base"][0]
        check(joined == 4 + sum(edges for edges, _length in found.values()), f"joined into one mesh: the same edges ({joined})")
    else:
        for obj in parts[1:]:
            bpy.data.objects.remove(obj)
bpy.ops.mesh.primitive_plane_add()
plane = bpy.context.object
check(set(nonmanifold.checked_objects(bpy.context)) == {cube, plane}, "all visible meshes are checked")
cube.hide_set(True)
check(nonmanifold.checked_objects(bpy.context) == [plane], "a hidden one is not")
plane.display_type = 'WIRE'
check(nonmanifold.checked_objects(bpy.context) == [], "a wire cutter is not")
check(all(abs(a - b) < 1e-6 for a, b in zip(nonmanifold.complement((1, 0, 0)), (0, 1, 1))), "the glow of red is cyan")
colors = ("nonmanifold_color", "nonmanifold_glow_color")
check(all(abs(a - b) < 1e-6 for name in colors for a, b in zip(nonmanifold._value(name), nonmanifold.DEFAULTS[name], strict=True)),
      "the settings and the drawing have the same default colours, with opacity")
prefs.nonmanifold_color = (0.0, 0.0, 1.0, 1.0)
check(all(abs(a - b) < 1e-5 for a, b in zip(prefs.nonmanifold_glow_color, (1, 1, 0, 0.8), strict=True)),
      "a new edge colour brings its complementary glow, which keeps its opacity")
prefs.nonmanifold_glow_color = (0.0, 1.0, 0.0, 0.5)
prefs.nonmanifold_color[3] = 0.3
check(prefs.nonmanifold_glow_color[:] == (0.0, 1.0, 0.0, 0.5), "opacity of the edges leaves the chosen glow alone")

# --- off -------------------------------------------------------------------------------------------
silhouette.turn_on(space)
addon_utils.disable("dnmtools", default_set=True)
check(silhouette.capture(space) == before, "the add-on off: no viewport is left in the mode")
check(space_view3d._toggle_xray_operator is helper and not hasattr(bpy.types.WindowManager, "dnmt_nonmanifold"), "unregister")
print("\n%d failed" % len(FAILS))
sys.exit(1 if FAILS else 0)
