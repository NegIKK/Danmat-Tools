"""Headless checks of Loop Curve: the curve, the joints, loops from a selection, snapping.

    blender -b --factory-startup --python tests/loop_curve_smoke.py
"""

import importlib
import math
import pathlib
import sys
import types

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

ROOT = pathlib.Path(__file__).resolve().parent.parent
package = types.ModuleType("dnmt_test")
package.__path__ = [str(ROOT)]
sys.modules["dnmt_test"] = package
core = importlib.import_module("dnmt_test.parts.mesh.loop_curve_core")
snap = importlib.import_module("dnmt_test.parts.mesh.loop_curve_snap")
FAILS = []


def check(cond, label):
    print(("ok   " if cond else "FAIL ") + label, flush=True)
    if not cond:
        FAILS.append(label)


def ready(loop, count=None):
    loop.fit(core.place_knots([loop.sampled()], loop.closed, count))
    return loop


def refused(bm):
    try:
        core.find_loops(bm, Matrix())
    except core.SelectionError:
        return True
    return False


# --- the curve ---------------------------------------------------------------------------------------
knots, values = [0, .2, .5, 1], np.random.default_rng(1).random((4, 3))
tangent, bend, e = np.array((1.0, 0, 0)), np.array((0, 2.0, 0)), 1e-5
for name, start in (("free", None), ("G1", (tangent, None)), ("G2", (tangent, bend))):
    spline = core.Spline(knots, values, start)
    check(np.allclose(spline.at(knots), values), f"{name}: the curve goes through its points")
    p = spline.at([0, e, 2 * e])
    if start:
        check(np.allclose((p[1] - p[0]) / e, tangent, atol=1e-2), f"{name}: leaves in the given direction")
    if name == "G2":
        check(np.allclose((p[2] - 2 * p[1] + p[0]) / e ** 2, bend, atol=0.05), "G2: with the given curvature")
angles = np.linspace(0, 1.5, 16)
arc = np.stack((np.cos(angles), np.sin(angles), angles * 0), axis=1)
for mode in core.JOINTS:
    loop = ready(core.Loop(range(10), arc[3:13], False, ([arc[2], arc[1]], [arc[13], arc[14]])), 3)
    loop.joints = [mode, mode]
    out = loop.result()
    check(abs(np.linalg.norm(out, axis=1) - 1).max() < 0.015, f"{mode}: an arc stays an arc")
    check(np.array_equal(out[[0, -1]], arc[[3, 12]]), f"{mode}: the ends stay exactly")
uneven = np.array(((0, 0, 0), (1, 0.1, 0), (3, -0.1, 0), (4, 0, 0)), float)
loop = ready(core.Loop(range(4), uneven, False), 1)
out = loop.result()
check(abs(out[:, 1]).max() < 0.06, f"small bumps are smoothed {out[:, 1].round(3)}")
check(np.allclose(core.along(out), loop.shares, atol=0.01), "the proportions of the distances stay")

# --- a corner is rounded off inwards ------------------------------------------------------------------------
for turn in (20, 50, 90, 130):                               # 50: a shape bent to 130 degrees
    for legs in ((1.0, 1.0), (1.0, 0.25), (0.2, 1.5)):
        side = math.radians(turn)
        ways = np.array(((-1.0, 0, 0), (math.cos(side), -math.sin(side), 0)))   # from the corner, which points up
        steps = np.linspace(1, 0, 5)[:, None]
        line = np.vstack((ways[0] * legs[0] * steps, ways[1] * legs[1] * steps[::-1][1:]))
        out_of = [[way * (leg + k) for k in (0.2, 0.4)] for way, leg in zip(ways, legs)]
        normals = np.array(((0, 1.0, 0), (math.sin(side), math.cos(side), 0)))
        for joints in ((a, b) for a in core.JOINTS for b in core.JOINTS):
            for count in (None, 3):
                loop = ready(core.Loop(range(9), line, False, out_of), count)
                if count is None and len(loop.knots) != 1:
                    check(False, f"corner {turn} {legs}: {loop.knots}")
                loop.joints = list(joints)
                curve = loop.curve()
                points = curve.at(curve.parameters())
                outside = (points @ normals.T).max()
                inside = -(points @ normals.T).max(axis=1).min()
                if outside > 1e-3 or inside < 0.01 * min(legs):
                    check(False, f"corner {turn} {legs} {joints} {count}: {outside:.4f} outside, {inside:.4f} inside")
check(not any("corner" in label for label in FAILS), "a corner never bulges out: any angle, legs, joints and points")


# --- the curve follows the loop, whatever the joints -----------------------------------------------------------
def shape(points, name, count, error, ends=True):
    points = np.asarray(points, float)
    loop = ready(core.Loop(range(len(points) - 2), points[1:-1], False, ([points[0]], [points[-1]])))
    check(len(loop.knots) in count, f"{name}: {len(loop.knots)} points at {loop.knots.round(2)}")
    results = []
    for mode in core.JOINTS:
        loop.joints = [mode, mode]
        curve = loop.curve()
        dense = curve.at(curve.parameters())
        results.append(max(np.linalg.norm(loop.sampled() - p, axis=1).min() for p in dense))
        check(np.allclose(curve.at(loop.knots), loop.points), f"{name} {mode}: the points stay")
    check(max(results) < error, f"{name}: off the loop by {np.round(results, 3)} with Free, G1, G2")
    return loop


x = np.linspace(0, 1, 257)
knots = core.place_knots([np.stack((x * 6, np.sin(x * 2 * math.pi), x * 0), axis=1)], False)
check(np.allclose(knots + knots[::-1], 1.0, atol=0.01), f"a symmetric wave gets symmetric points {knots.round(3)}")
x = np.linspace(0, 1, 34)
shape(np.stack((x * 6, np.sin(x * 2 * math.pi), x * 0), axis=1), "a wave", (2, 3, 4, 5), 0.15)
few = np.linspace(-1.75, 1.75, 15)
shape(np.stack((few, 0.5 * np.sin(few * 3.2), few * 0), axis=1), "a wave of few edges", (2, 3, 4, 5), 0.14)
few = np.linspace(0, math.radians(90), 7)
shape(np.stack((np.cos(few), np.sin(few), few * 0), axis=1), "an arc of few edges", (1, 2, 3), 0.03)
wide = x * math.radians(270)
shape(np.stack((np.cos(wide), np.sin(wide), x * 0), axis=1), "three quarters of a ring", (2, 3, 4, 5), 0.06)
low, high = np.linspace(0, 1, 6)[:, None], np.linspace(0, 1, 6)[1:, None]
line = np.vstack((np.array((-3, -1, 0)) + low * (2, 1, 0), np.array((-1, 0, 0)) + high * (2, 0, 0), np.array((1, 0, 0)) + high * (2, -1, 0)))
loop = shape(line, "two corners", (2,), 0.4)
check(loop.curve().at(np.linspace(0, 1, 99))[:, 1].max() < 1e-6, "two corners: nothing sticks out")
curve = loop.curve().at(x)
loop.set_knots(np.sort([*loop.knots, 0.5]))
check(np.allclose(loop.curve().at(x), curve, atol=1e-6), "one more point leaves the curve as it is")
loop.straighten(np.array((0.5,)))
loop.joints = [core.FREE, core.FREE]
out = loop.result()
check(np.linalg.norm(np.cross(out - out[0], out[-1] - out[0]), axis=1).max() < 1e-6, "straight: a line between the ends")

# --- loops from a selection -----------------------------------------------------------------------------
bpy.ops.mesh.primitive_grid_add(x_subdivisions=8, y_subdivisions=6, size=2)
grid = bpy.context.object
bm = bmesh.new()
bm.from_mesh(grid.data)


def pick(test):
    for edge in bm.edges:
        edge.select = bool(test(*(v.co for v in edge.verts)))


pick(lambda a, b: abs(a.y - b.y) < 1e-5 and abs(a.y) < 0.5 and max(abs(a.x), abs(b.x)) < 0.8)
loops = core.find_loops(bm, Matrix())
rows = len({round(v.co.y, 4) for v in bm.verts if abs(v.co.y) < 0.5})
check(len(loops) == rows > 1 and not any(loop.closed for loop in loops), "every row is a loop")
check(all(loop.joints == [core.G1, core.G1] for loop in loops), "ends inside the mesh start with G1")
check(all(abs(p[1] - loop.original[0][1]) < 1e-5 for loop in loops for o in loop.outside for p in o), "a joint goes on straight")
loops[1].flip()
core.line_up(loops)
check(len({np.sign(loop.original[-1][0] - loop.original[0][0]) for loop in loops}) == 1, "loops run the same way")
pick(lambda a, b: abs(a.y - b.y) < 1e-5 and abs(a.y) < 0.5)
check(all(loop.joints == [core.FREE, core.FREE] and loop.outside == [None, None] for loop in core.find_loops(bm, Matrix())),
      "no joint on the border of the mesh")
pick(lambda a, b: True)
check(refused(bm), "crossing edges are refused")
pick(lambda a, b: False)
check(refused(bm), "nothing selected is refused")
bm.free()

bm = bmesh.new()
bmesh.ops.create_cone(bm, segments=16, radius1=1, radius2=1, depth=2)
for edge in bm.edges:
    edge.select = abs(edge.verts[0].co.z - edge.verts[1].co.z) < 1e-5
loops = core.find_loops(bm, Matrix())
check(len(loops) == 2 and all(loop.closed for loop in loops), "rings are closed loops")
core.line_up(loops)
check(np.allclose(loops[0].original[:, :2], loops[1].original[:, :2], atol=1e-5), "rings start at the same place")
check(all(np.linalg.norm(ready(loop).result() - loop.original, axis=1).max() < 0.03 for loop in loops), "a ring stays round")
bm.free()

# --- snapping ---------------------------------------------------------------------------------------------
grid.location.x = 50
bpy.ops.mesh.primitive_cube_add(size=2)
cube = bpy.context.object
bpy.context.view_layer.update()
look = Matrix.Translation((0, 0, -10))                       # from above, 400 px for 8 units
window = Matrix.Diagonal((0.25, 0.25, -0.01, 1))
fake = types.SimpleNamespace(
    region=types.SimpleNamespace(width=400, height=400),
    region_data=types.SimpleNamespace(view_matrix=look, window_matrix=window, perspective_matrix=window @ look,
                                      view_perspective='ORTHO', is_perspective=False, view_rotation=Matrix().to_quaternion()),
    space_data=None)
empty = bmesh.new()
empty.from_mesh(grid.data)
snapper = snap.Snapper(bpy.context, grid, empty, set())
near = Vector((253, 252))                                    # the corner (1, 1) is at 250, 250
found = snapper.find(fake, near, {'VERTEX'})
check(found is not None and (found[0] - Vector((1, 1, 1))).length < 1e-4, f"vertex: the visible corner {found}")
found = snapper.find(fake, (252, 220), {'VERTEX', 'EDGE'})
check(found is not None and found[1] == 'EDGE' and (found[0] - Vector((1, 0.4, 1))).length < 1e-4, f"edge {found}")
found = snapper.find(fake, (252, 203), {'EDGE_MIDPOINT'})
check(found is not None and (found[0] - Vector((1, 0, 1))).length < 1e-4, f"middle of an edge {found}")
found = snapper.find(fake, (210, 190), {'FACE'})
check(found is not None and abs(found[0].z - 1) < 1e-4, f"face {found}")
check(snapper.find(fake, (350, 350), {'VERTEX', 'EDGE', 'FACE'}) is None, "nothing in the empty space")
size = snap.step(fake, Vector())
check(math.isclose(size, 1.0, rel_tol=1e-6), f"an increment is a step of the grid {size}")
empty.free()

print(f"\n{len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
