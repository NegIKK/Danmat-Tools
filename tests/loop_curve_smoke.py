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


def row(points, near=2, closed=False):
    """A loop inside a longer line: its first and last ``near`` points are the neighbours."""
    points = np.asarray(points, float)
    if closed or not near:
        return core.Sheet([range(len(points))], points[None], (False, closed))
    inner = points[near:-near]
    order = list(range(near))[::-1]
    return core.Sheet([range(len(inner))], inner[None], (False, False),
                      [[None, None], [points[None, order], points[None, [-1 - k for k in order]]]])


def smooth(sheet, mode, strength=0.0, across=core.FREE):
    return sheet.smooth([[across, across], [mode, mode]], strength)


def refused(bm):
    try:
        core.find_patch(bm, Matrix()) if any(f.select for f in bm.faces) else core.find_loops(bm, Matrix())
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

# --- loops become smooth ---------------------------------------------------------------------------------
noise = np.random.default_rng(3)
t = np.linspace(0, 1, 25)
arc = np.stack((np.cos(t * 1.6), np.sin(t * 1.6), t * 0), axis=1)
crooked = arc.copy()
crooked[3:-3] += noise.normal(0, 0.03, (19, 3))
sheet = row(crooked)
for mode in (core.G1, core.G2):
    out = smooth(sheet, mode)[0]
    check(abs(np.linalg.norm(out[:, :2], axis=1) - 1).max() < 0.02, f"{mode}: a crooked arc becomes the arc")
    check(np.array_equal(out[[0, -1]], crooked[[2, -3]]), f"{mode}: the ends stay exactly")
    check(np.allclose(core.along(out), sheet.shares[1], atol=0.02), f"{mode}: the proportions of the distances stay")
out = smooth(sheet, core.FREE)[0]
check(np.linalg.norm(np.cross(out - out[0], out[-1] - out[0]), axis=1).max() < 1e-6, "Free: the shortest way, a line")
off = [np.linalg.norm(smooth(sheet, core.G1, k)[0] - sheet.original[0], axis=1).mean() for k in (0, 0.3, 0.6, 0.9, 1)]
check(all(a >= b - 1e-3 for a, b in zip(off, off[1:])) and off[-1] == 0, f"strength brings the shape back {np.round(off, 4)}")
wave = np.stack((t * 3, 0.4 * np.sin(t * 6.28), t * 0), axis=1)
check(np.linalg.norm(smooth(row(wave), core.G1, 0.5)[0] - wave[2:-2], axis=1).max() < 0.06, "half the strength keeps large bends")
wide = np.linspace(0, math.radians(270), 28)
sheet = row(np.stack((np.cos(wide), np.sin(wide), wide * 0), axis=1))
check(sheet.turn() > core.TURN and abs(np.linalg.norm(smooth(sheet, core.G1, 0.5)[0], axis=1) - 1).max() < 0.06, "three quarters of a ring stay")

# --- a corner is rounded off inwards ------------------------------------------------------------------------
bad = []
for turn in (20, 50, 90, 130):                               # 50: a shape bent to 130 degrees
    for legs in ((1.0, 1.0), (1.0, 0.25), (0.2, 1.5)):
        side = math.radians(turn)
        ways = np.array(((-1.0, 0, 0), (math.cos(side), -math.sin(side), 0)))   # from the corner, which points up
        steps = np.linspace(1, 0, 7)[:, None]
        line = np.vstack([ways[0] * (legs[0] + k) for k in (0.4, 0.2)] + [ways[0] * legs[0] * steps, ways[1] * legs[1] * steps[::-1][1:]]
                         + [ways[1] * (legs[1] + k) for k in (0.2, 0.4)])
        normals = np.array(((0, 1.0, 0), (math.sin(side), math.cos(side), 0)))
        for a in core.JOINTS:
            for b in core.JOINTS:
                out = row(line).smooth([[core.FREE] * 2, [a, b]], 0.0)[0] @ normals.T
                if out.max() > (0.008 if core.G2 in (a, b) and core.FREE in (a, b) else 0.004) or -out.max(axis=1).min() < 0.01 * min(legs):
                    bad.append(f"{turn} {legs} {a} {b}: {out.max():.4f} outside, {-out.max(axis=1).min():.4f} inside")
check(not bad, f"a corner never bulges out: any angle, legs and joints {bad}")

# --- patches ------------------------------------------------------------------------------------------------
def inside(whole):
    """The patch in a larger grid, two vertices off its sides."""
    part = whole[2:-2, 2:-2]
    outside = [[whole[[1, 0], 2:-2].transpose(1, 0, 2), whole[[-2, -1], 2:-2].transpose(1, 0, 2)],
               [whole[2:-2, [1, 0]], whole[2:-2, [-2, -1]]]]
    return core.Sheet(np.arange(part[..., 0].size).reshape(part.shape[:2]), part, outside=outside)


v, u = np.meshgrid(np.linspace(-1, 1, 14), np.linspace(-1, 1, 17), indexing="ij")
dome = np.stack((u, v, -0.4 * u * u - 0.2 * v * v), axis=-1)
rough = dome.copy()
rough[3:-3, 3:-3] += noise.normal(0, 0.03, rough[3:-3, 3:-3].shape)
sheet = inside(rough)
for mode in (core.G1, core.G2):
    out = smooth(sheet, mode, across=mode)
    before, after = (np.sqrt(((x - dome[2:-2, 2:-2]) ** 2).sum(-1).mean()) for x in (sheet.original, out))
    check(after < before * 0.35, f"{mode}: a rough dome becomes smooth, {before:.4f} -> {after:.4f} off the clean one")
    check(all(np.allclose(out[k], sheet.original[k]) for k in (0, -1, (slice(None), 0), (slice(None), -1))), f"{mode}: the sides stay")
roof = inside(np.stack((u, v, -0.47 * abs(u)), axis=-1))
out = smooth(roof, core.G1, across=core.FREE)
check(out[..., 2].max() < -0.05 and np.allclose(out[::out.shape[0] - 1, ::out.shape[1] - 1], roof.original[::out.shape[0] - 1, ::out.shape[1] - 1]),
      "Free sides: the corner is gone there too, the four corners of the patch stay")
check(np.ptp(out[..., 2], axis=0).max() < 0.02, "Free sides: the same section all along")
check(smooth(roof, core.HOLD, across=core.HOLD).shape == roof.original.shape, "Fixed sides work")
flat = roof.straight(1, [[core.FREE] * 2, [core.G1] * 2])
check(np.ptp(flat[..., 2]) < 1e-9, "straight lines along one direction")

# --- points pull on top of it ---------------------------------------------------------------------------------
track = core.Track(roof, 1, 5)
joints = [[core.G1] * 2, [core.G1, core.G2]]
track.offsets[0] = (0, 0, 1)
e = 1e-4
pull = track.pull(joints).at([0, e, 0.5, 1 - e, 1])[:, 2]
check(np.allclose(pull[[0, 2, 4]], (0, 1, 0)) and max(pull[1], pull[3]) / e < 0.01, "a pull leaves the ends and their directions")
curve = track.pull(joints).at(t)
track.place((0.25, 0.5, 0.75), joints)
check(abs(track.pull(joints).at(t) - curve).max() < 0.05, "more points keep the pull")
weights = roof.weights(1, 5, joints)
check(weights[0] == weights[-1] == 0 and weights[5] == 1, "the sides of a patch do not follow the points")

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
check(all(len(o) for loop in loops for o in loop.outside), "ends inside the mesh have neighbours")
check(all(abs(p[1] - loop.original[0][1]) < 1e-5 for loop in loops for o in loop.outside for p in o), "a joint goes on straight")
loops[1].flip()
core.line_up(loops)
check(len({np.sign(loop.original[-1][0] - loop.original[0][0]) for loop in loops}) == 1, "loops run the same way")
pick(lambda a, b: abs(a.y - b.y) < 1e-5 and abs(a.y) < 0.5)
check(all(loop.outside == [None, None] for loop in core.find_loops(bm, Matrix())), "no joint on the border of the mesh")
for face in bm.faces:
    centre = face.calc_center_median()
    face.select_set(abs(centre.x) < 0.8 and abs(centre.y) < 0.5)
patch = core.find_patch(bm, Matrix())
rows, columns = patch.original.shape[:2]
check(len(set(patch.verts.ravel().tolist())) == rows * columns and (rows - 1) * (columns - 1) == sum(f.select for f in bm.faces), f"faces are a patch {rows} x {columns}")
steps = [np.diff(patch.lines(patch.original, axis), axis=1) for axis in (0, 1)]
check(all((abs(step).max(axis=2) - abs(step).sum(axis=2)).max() < 1e-6 for step in steps), "its lines are straight rows")
check(all(patch.outside[axis][side].shape[0] == patch.original.shape[1 - axis] for axis in (0, 1) for side in (0, 1)), "it has four neighbours")
next(f for f in bm.faces if f.select).select_set(False)
check(refused(bm), "a patch with a gap is refused")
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
check(all(np.linalg.norm(core.smooth_line(loop.original, True, (None, None), (core.FREE,) * 2, 0.0) - loop.original, axis=1).max() < 0.01
          for loop in loops), "a ring stays round")
few = np.linspace(0, 2 * math.pi, 9)[:-1]
ring = np.stack((np.cos(few), np.sin(few), few * 0), axis=1)
ring[2] *= 1.15
size = np.linalg.norm(core.smooth_line(ring, True, (None, None), (core.FREE,) * 2, 0.0), axis=1)
check(size.min() > 0.97 and size.max() < 1.1, f"a ring of eight vertices with a bump gets round and keeps its size {size.round(2)}")
bm.free()
bm = bmesh.new()
bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=9, radius=1)
for face in bm.faces:
    face.select_set(abs(face.calc_center_median().z) < 0.6)
patch = core.find_patch(bm, Matrix())
around = patch.closed.index(True)
check(patch.original.shape[around] == 12 and not patch.closed[1 - around], f"a belt is closed one way {patch.original.shape}")
joints = [[core.G1] * 2, [core.G1] * 2]
check(abs(np.linalg.norm(patch.smooth(joints, 0.0), axis=2) - 1).max() < 0.05, "a belt of a sphere stays on it")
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
