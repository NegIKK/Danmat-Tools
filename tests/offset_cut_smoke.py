"""Headless checks of Offset Cut: sides, the distance, the topology, UVs, the mouse.

    blender -b --factory-startup --python tests/offset_cut_smoke.py
"""

import importlib
import math
import pathlib
import random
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
core = importlib.import_module("dnmt_test.parts.mesh.offset_cut_core")
tool = importlib.import_module("dnmt_test.parts.mesh.offset_cut")
FAILS = []


def check(cond, label):
    print(("ok   " if cond else "FAIL ") + label, flush=True)
    if not cond:
        FAILS.append(label)


def uv_of(bm, skew=False):
    """UVs that are an affine map of the position, a different one for every other face (islands)."""
    layer = bm.loops.layers.uv.verify()
    for face in bm.faces:
        n = face.normal
        x = n.orthogonal()
        y = n.cross(x)
        shift = face.index % 2 * 3.0
        for loop in face.loops:
            loop[layer].uv = loop.vert.co.dot(x) * 0.3 + shift, loop.vert.co.dot(y) * 0.7 + loop.vert.co.dot(x) * 0.1
    return layer


def sample(bm, layer):
    """{(rounded place, normal): uv} of the corners, and the total UV area."""
    corners = {}
    for f in bm.faces:                                       # islands meet at a place: all their UVs there
        for l in f.loops:
            key = tuple(round(c, 5) for c in l.vert.co), tuple(round(c, 3) for c in f.normal)
            corners.setdefault(key, []).append(l[layer].uv.copy())
    area = 0.0
    for f in bm.faces:
        uv = [l[layer].uv for l in f.loops]
        area += abs(sum(a.cross(b) for a, b in zip(uv, uv[1:] + uv[:1]))) / 2
    return corners, area


def grid(n=4, size=4.0):
    bm = bmesh.new()
    bmesh.ops.create_grid(bm, x_segments=n, y_segments=n, size=size / 2)
    for f in bm.faces:
        f.normal_update()
    return bm


def pick(bm, test):
    bm.select_mode = {'EDGE'}
    for f in bm.faces:
        f.select = False
    for e in bm.edges:
        e.select = False
    chosen = [e for e in bm.edges if test(*(v.co for v in e.verts))]
    for e in chosen:
        e.select_set(True)
    return chosen


def make(bm, distance=None, number=0, percent=None, matrix=Matrix(), numbers=None):
    bm.normal_update()
    sides = core.find_sides(bm, matrix)
    plan = core.Plan(sides, numbers or core.matching(sides, number), percent is not None)
    s = percent if percent is not None else plan.share(distance)
    chi = len(bm.verts) - len(bm.edges) + len(bm.faces)
    area = sum(f.calc_area() for f in bm.faces)
    places = plan.places(s)
    edges = plan.cut(bm, matrix, s)
    ok = (chi == len(bm.verts) - len(bm.edges) + len(bm.faces) and abs(area - sum(f.calc_area() for f in bm.faces)) < 1e-4 * area
          and None not in edges and not any(e.is_wire for e in bm.edges) and all(f.calc_area() > 1e-9 for f in bm.faces))
    found = np.array([matrix @ v.co for e in edges for v in e.verts])
    seen = np.array([np.linalg.norm(found - p, axis=1).min() for p in places]).max()
    return plan, edges, ok and seen < 1e-4


def joined(edges, chosen_verts):
    """Every vertex of the cut has an edge to the loop."""
    near = {v for edge in edges for v in edge.verts if any(e.other_vert(v) in chosen_verts for e in v.link_edges)}
    return all(v in near or len(v.link_edges) == 2 and all(e.other_vert(v) in near for e in v.link_edges)      # the tip of a corner
               for edge in edges for v in edge.verts)


def uv_kept(before, bm, layer):
    corners, area = sample(bm, layer)
    return all(any((new - uv).length < 1e-5 for new in corners.get(key, ())) for key, uvs in before[0].items() for uv in uvs) and abs(area - before[1]) < 1e-4 * before[1]


def affine(bm, layer):
    """The mesh has UVs of uv_of still: each corner is where the map of its face puts it (up to the shift)."""
    worst = 0.0
    for f in bm.faces:
        n = f.normal
        x = n.orthogonal()
        y = n.cross(x)
        for l in f.loops:
            u = l.vert.co.dot(x) * 0.3
            v = l.vert.co.dot(y) * 0.7 + l.vert.co.dot(x) * 0.1
            worst = max(worst, min(abs(l[layer].uv.x - u), abs(l[layer].uv.x - u - 3)), abs(l[layer].uv.y - v))
    return worst < 1e-4


# --- a straight loop through a grid -------------------------------------------------------------------------
bm = grid()
layer = uv_of(bm)
chosen = pick(bm, lambda a, b: abs(a.x) < 1e-5 and abs(b.x) < 1e-5)
seam = chosen[0]
seam.seam = True
loop = {v for e in chosen for v in e.verts}
sides = core.find_sides(bm, Matrix())
check(len(sides) == 2 and len(chosen) == 4, f"a loop has two sides {len(sides)}")
before, count = sample(bm, layer), len(bm.faces)
plan, edges, ok = make(bm, 0.3)
xs = {round(v.co.x, 5) for e in edges for v in e.verts}
check(ok and len(xs) == 1 and abs(abs(xs.pop()) - 0.3) < 1e-5, "the cut is on one side, at the distance")
check(len(edges) == 4 and len(bm.faces) == count + 4 and joined(edges, loop), "one new edge a face, joined to the loop")
check(uv_kept(before, bm, layer) and affine(bm, layer), "UVs stay")
check(seam.seam and not any(e.seam for e in edges), "seams stay, the cut is not one")
bm.free()

bm = grid()
pick(bm, lambda a, b: abs(a.x) < 1e-5 and abs(b.x) < 1e-5)
sides = core.find_sides(bm, Matrix())
a, b = core.matching(sides, 0), core.matching(sides, 1)
check(a != b and core.flipped(sides, a) == b, "the other side")
plan = core.Plan(sides, a)
check(abs(plan.room - 1) < 1e-5 and plan.share(5) == 1.0, f"not past the next loop {plan.room}")
bm.free()

# --- a loop that ends inside the mesh, a border, two loops -----------------------------------------------------------
bm = grid()
layer = uv_of(bm)
before = sample(bm, layer)
pick(bm, lambda a, b: abs(a.x) < 1e-5 and abs(b.x) < 1e-5 and abs(a.y + b.y) < 1.1 and max(abs(a.y), abs(b.y)) < 1.1)
plan, edges, ok = make(bm, 0.25)
check(ok and len(edges) == 2 and uv_kept(before, bm, layer), "a loop that ends inside the mesh")
bm.free()
bm = grid()
pick(bm, lambda a, b: a.x < -1.99 and b.x < -1.99)
check(len(core.find_sides(bm, Matrix())) == 1, "a border has one side")
check(make(bm, 0.25)[2], "a cut beside the border")
bm.free()
bm = grid()
pick(bm, lambda a, b: abs(abs(a.x) - 1) < 1e-5 and abs(a.x - b.x) < 1e-5)
plan, edges, ok = make(bm, 0.25)
xs = sorted({round(v.co.x, 4) for e in edges for v in e.verts})
check(ok and len(xs) == 2 and abs(xs[1] - xs[0] - 2) < 1e-3, f"two loops go the same way {xs}")
bm.free()
bm = grid()
pick(bm, lambda a, b: abs(abs(a.x) - 1) < 1e-5 and abs(a.x - b.x) < 1e-5)
sides = core.find_sides(bm, Matrix())
towards = tuple(k for g in (0, 1) for k in [next(i for i, s in enumerate(sides) if s.group == g and s.inward.x * s.points[next(iter(s.points))].start.x < 0)])
plan, edges, ok = make(bm, 0.25, numbers=towards)
check(ok, "two loops towards each other")
bm.free()

# --- corners ------------------------------------------------------------------------------------------------------
for number, name in ((0, "one side"), (1, "other side")):
    bm = grid(6, 6.0)
    layer = uv_of(bm)
    before = sample(bm, layer)
    square = lambda p: max(abs(p.x), abs(p.y))
    chosen = pick(bm, lambda a, b: abs(square(a) - 1) < 1e-5 and abs(square(b) - 1) < 1e-5)
    loop = {v for e in chosen for v in e.verts}
    plan, edges, ok = make(bm, 0.3, number)
    far = {round(square(v.co), 4) for e in edges for v in e.verts}
    check(ok and len(far) == 1 and joined(edges, loop), f"a ring with corners, {name}: even distance, joined {far}")
    check(len(edges) == (8 if max(far) < 1 else 16) and all(len(f.verts) == 4 for f in bm.faces if any(v in loop for v in f.verts)),
          f"a ring with corners, {name}: quads along it")
    check(uv_kept(before, bm, layer) and affine(bm, layer), f"a ring with corners, {name}: UVs stay")
    bm.free()

bm = bmesh.new()
bmesh.ops.create_cube(bm, size=2)
layer = uv_of(bm)
before = sample(bm, layer)
bm.normal_update()
chosen = pick(bm, lambda a, b: a.z > 0.9 and b.z > 0.9)
sides = core.find_sides(bm, Matrix())
top = next(k for k, s in enumerate(sides) if s.runs[0][3])
plan, edges, ok = make(bm, 0.25, top)
loop = {v for e in chosen for v in e.verts}
check(ok and len(edges) == 4 and len(bm.faces) == 10 and joined(edges, loop) and all(abs(abs(v.co.x) - 0.75) < 1e-5 and abs(abs(v.co.y) - 0.75) < 1e-5 for e in edges for v in e.verts),
      "all edges of a face: a frame inside it")
check(uv_kept(before, bm, layer) and affine(bm, layer), "a frame inside a face: UVs stay")
bm.free()
for picked in range(1, 4):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=2)
    layer = uv_of(bm)
    before = sample(bm, layer)
    face = next(f for f in bm.faces if f.normal.z > 0.9)
    wanted = [l.edge for l in face.loops][:picked]
    pick(bm, lambda a, b: False)
    for e in wanted:
        e.select_set(True)
    loop = {v for e in wanted for v in e.verts}
    results = []
    for number in range(2):
        copy = bm.copy()
        layer2 = copy.loops.layers.uv.active
        copy.select_mode = {'EDGE'}
        plan, edges, ok = make(copy, 0.25, number)
        results.append(ok and uv_kept(before, copy, layer2) and affine(copy, layer2) and len(edges) >= picked)
        copy.free()
    check(all(results), f"{picked} edges of a cube, both sides {results}")
    bm.free()

# a side of an n-gon whose neighbours go on along it: the cut gets edges of its own at the ends
bm = bmesh.new()
bm.faces.new([bm.verts.new(p) for p in ((0, 0, 0), (1, 0, 0), (2, 0, 0), (3, 0, 0), (3, 2, 0), (0, 2, 0))])
bm.normal_update()
layer = uv_of(bm)
before = sample(bm, layer)
chosen = pick(bm, lambda a, b: abs(a.y) + abs(b.y) < 1e-5 and abs(a.x + b.x - 3) < 1e-5)
plan, edges, ok = make(bm, 0.5)
check(ok and len(bm.faces) == 2 and all(abs(v.co.y - 0.5) < 1e-5 for e in edges for v in e.verts) and uv_kept(before, bm, layer) and affine(bm, layer),
      "an edge in the middle of an n-gon's side")
bm.free()

# --- points that meet, points that stop --------------------------------------------------------------------------------
def outline(points):
    bm = bmesh.new()
    bm.faces.new([bm.verts.new((x, y, 0)) for x, y in points])
    bm.normal_update()
    return bm


def rounded(w, h, r, n=6):
    out = []
    for cx, cy, turn in ((w - r, h - r, 0), (r - w, h - r, 1), (r - w, r - h, 2), (w - r, r - h, 3)):
        for k in range(n + 1):
            angle = math.pi / 2 * (turn + k / n)
            out.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return out


def sound(bm, area):
    faces = [f.calc_area() for f in bm.faces]
    double = [1 for f in bm.faces for a in f.verts for b in f.verts if a is not b and (a.co - b.co).length < 1e-5]
    return min(faces) > 1e-8 and not double and abs(sum(faces) - area) < 1e-4 * area and all(e.is_manifold or e.is_boundary for e in bm.edges)


for distance, corners in ((0.3, 28), (0.55, 4), (0.8, 4), (1.0, 2), (9.0, 2)):
    bm = outline(rounded(2, 1, 0.5))
    layer = uv_of(bm)
    before = sample(bm, layer)
    pick(bm, lambda a, b: True)
    area = sum(f.calc_area() for f in bm.faces)
    plan = core.Plan(core.find_sides(bm, Matrix()), (0,))
    edges = plan.cut(bm, Matrix(), plan.share(distance))
    verts = {v for e in edges for v in e.verts}
    d = min(distance, 1.0)
    even = distance < 0.5 or all(abs(max(abs(v.co.x) - (2 - d), abs(v.co.y) - (1 - d))) < 1e-4 for v in verts)
    check(len(verts) == corners and even and sound(bm, area) and uv_kept(before, bm, layer) and affine(bm, layer),
          f"round corners, {distance}: {len(verts)} points, {len(bm.faces)} faces")
    bm.free()

random.seed(7)
bad = []
for trial in range(1500):
    count, wild = random.randint(4, 14), random.random() < 0.5
    ring = [(math.cos(a) * r, math.sin(a) * r) for a, r in ((math.tau * k / count, random.uniform(0.4 if wild else 0.95, 1)) for k in range(count))]
    bm = outline(ring)
    layer = uv_of(bm)
    first, some = random.randrange(count), random.randint(1, count)
    pick(bm, lambda a, b: False)
    loops = list(bm.faces)[0].loops[:]
    for k in range(some):
        loops[(first + k) % count].edge.select_set(True)
    area, s = sum(f.calc_area() for f in bm.faces), random.choice((0.2, 0.5, 0.8, 1.0))
    try:
        plan = core.Plan(core.find_sides(bm, Matrix()), (0,), random.random() < 0.3)
        plan.cut(bm, Matrix(), s)
        if not sound(bm, area):
            bad.append((trial, wild, s, some, count))
    except Exception as error:
        bad.append((trial, wild, s, some, count, repr(error)))
    bm.free()
check(not bad, f"1500 random n-gons {len(bad)} {bad[:8]}")

# one short rail: its point stays at its vertex, the others go on
bm = bmesh.new()
rows = [[bm.verts.new((x, y, 0)) for x in (0, 1, 2, 3)] for y in (0, 1, 2)]
rows[1][1].co.y = 0.3
for low, high in zip(rows, rows[1:]):
    for k in range(3):
        bm.faces.new((low[k], low[k + 1], high[k + 1], high[k]))
bm.normal_update()
layer = uv_of(bm)
pick(bm, lambda a, b: abs(a.y) + abs(b.y) < 1e-6)
area = sum(f.calc_area() for f in bm.faces)
plan = core.Plan(core.find_sides(bm, Matrix()), (0,))
edges = plan.cut(bm, Matrix(), plan.share(0.6))
ys = sorted(round(v.co.y, 4) for v in {v for e in edges for v in e.verts})
check(ys == [0.3, 0.6, 0.6, 0.6] and len(bm.verts) == 15 and sound(bm, area), f"a point that has no more room stays, the others go on {ys}")
bm.free()

# --- shapes from all sides, any selection -------------------------------------------------------------------------
random.seed(4)
shapes = {"sphere": lambda bm: bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=1),
          "ico": lambda bm: bmesh.ops.create_icosphere(bm, subdivisions=2, radius=1),
          "cylinder": lambda bm: bmesh.ops.create_cone(bm, cap_ends=True, segments=10, radius1=1, radius2=0.7, depth=2),
          "monkey": lambda bm: bmesh.ops.create_monkey(bm)}
for name, build in shapes.items():
    bad, runs = [], 0
    for trial in range(200):
        bm = bmesh.new()
        build(bm)
        bm.normal_update()
        layer = uv_of(bm)
        bm.edges.ensure_lookup_table()
        pick(bm, lambda a, b: False)
        edge = random.choice(bm.edges)
        vert = random.choice(edge.verts)
        for _ in range(random.randint(1, 8)):
            edge.select_set(True)
            vert = edge.other_vert(vert)
            edge = random.choice(vert.link_edges)
        percent = random.choice((None, 0.4))
        number = random.randrange(len(core.find_sides(bm, Matrix())))
        try:
            plan = core.Plan(core.find_sides(bm, Matrix()), (number,), percent is not None)
            corners = {(l.vert.index, l.face.index): l[layer].uv.copy() for f in bm.faces for l in f.loops}
            olds = {v: v.index for v in bm.verts}
            chi, volume = len(bm.verts) - len(bm.edges) + len(bm.faces), len(bm.faces)
            uvs = {}
            for (v, _f), uv in corners.items():
                uvs.setdefault(v, []).append(uv)
            s = random.choice((0.1, 0.3, 0.5, 0.8, 1.0))
            area = sum(f.calc_area() for f in bm.faces)
            edges = plan.cut(bm, Matrix(), s)
            fine = (chi == len(bm.verts) - len(bm.edges) + len(bm.faces) and None not in edges and not any(e.is_wire for e in bm.edges)
                    and all(e.is_manifold or e.is_boundary for e in bm.edges)
                    and all(min((l[layer].uv - uv).length for uv in uvs[olds[l.vert]]) < 1e-5 for f in bm.faces for l in f.loops if l.vert in olds)
                    and joined(edges, {v for v in olds}))
            total = sum(f.calc_area() for f in bm.faces)
            flat = sum(f.calc_area() < 1e-9 for f in bm.faces)
            double = sum((a.co - b.co).length < 1e-6 for f in bm.faces for a in f.verts for b in f.verts if a is not b)
            if not fine or flat or double:
                bad.append((trial, s, 'shape' if not fine else '', flat, double))
        except Exception as error:
            bad.append((trial, repr(error)))
        runs += 1
        bm.free()
    check(not bad, f"{name}: {runs} random selections {bad[:4]}")

# --- the operator ----------------------------------------------------------------------------------------------------
bpy.utils.register_class(tool.MESH_OT_DnmtOffsetCut)
mesh = bpy.data.meshes.new("grid")
bm = grid()
uv_of(bm)
pick(bm, lambda a, b: abs(a.x) < 1e-5 and abs(b.x) < 1e-5)
bm.to_mesh(mesh)
bm.free()
obj = bpy.data.objects.new("grid", mesh)
bpy.context.collection.objects.link(obj)
bpy.context.view_layer.objects.active = obj
obj.scale = (2, 1, 1)
obj.shape_key_add(name="Basis")
obj.shape_key_add(name="Key").data[0].co.z = 1
obj.active_shape_key_index = 0
bpy.context.view_layer.update()
bpy.context.tool_settings.mesh_select_mode = (False, True, False)
bpy.ops.object.mode_set(mode='EDIT')
result = bpy.ops.mesh.dnmt_offset_cut(offset=0.5)
bm = bmesh.from_edit_mesh(mesh)
cut = [e for e in bm.edges if e.select]
check(result == {'FINISHED'} and len(cut) == 4 and all(abs(abs(v.co.x) - 0.25) < 1e-5 for e in cut for v in e.verts),
      "the operator: world distance on a scaled object, the cut is selected")
result = bpy.ops.mesh.dnmt_offset_cut(percent=True, share=50, flip=True)
check(result == {'FINISHED'} and sum(e.select for e in bmesh.from_edit_mesh(mesh).edges) == 4, "again from the cut, percent")
bpy.ops.object.mode_set(mode='OBJECT')
check(not mesh.validate(verbose=True), "the mesh is valid")
key = mesh.shape_keys.key_blocks
check(all((a.co - b.co).length < 1e-5 for a, b in zip(list(key["Key"].data)[1:], list(key["Basis"].data)[1:])
          if max(abs(a.co.x), abs(a.co.y)) < 1.01), "shape keys follow the cut")

# --- the mouse, from above, 50 px a unit ---------------------------------------------------------------------------
look = Matrix.Translation((0, 0, -10))
window = Matrix.Diagonal((0.25, 0.25, -0.01, 1))
fake = types.SimpleNamespace(
    region=types.SimpleNamespace(width=400, height=400),
    region_data=types.SimpleNamespace(view_matrix=look, window_matrix=window, perspective_matrix=window @ look,
                                      view_perspective='ORTHO', is_perspective=False, view_rotation=Matrix().to_quaternion()),
    space_data=None)
cls = tool.MESH_OT_DnmtOffsetCut
bm = grid()
bm.normal_update()
pick(bm, lambda a, b: abs(a.x) < 1e-5 and abs(b.x) < 1e-5)
stub = types.SimpleNamespace(view=fake, obj=types.SimpleNamespace(matrix_world=Matrix()), percent=False, all_sides=core.find_sides(bm, Matrix()),
                             typed="", snap=False)
for name in ("_project", "_facing", "_solve", "under_mouse", "_normals", "_read_plans", "update", "_round", "typed_value"):
    setattr(stub, name, types.MethodType(getattr(cls, name), stub))
stub.normals = stub._normals(bm)
stub._read_plans()
for x, wanted in ((0.4, 0.4), (-0.7, -0.7), (0.0, 0.0), (1.8, 1.0)):
    stub.mouse = Vector((200 + x * 50, 215))
    stub.update(bpy.context)
    got = {round(p, 3) for p in stub.plan.places(stub.s)[:, 0].tolist()}
    check(got == {wanted} or (wanted == 0 and max(map(abs, got)) < 1e-3), f"the cut is under the mouse at {x}: {got}")
stub.mouse, stub.snap = Vector((200 + 0.437 * 50, 215)), True
stub.update(bpy.context)
check(abs(stub.s * stub.plan.room - 0.44) < 1e-5, f"Ctrl: a round step {stub.s * stub.plan.room}")
stub.typed = "25cm"
stub.update(bpy.context)
check(abs(stub.s * stub.plan.room - 0.25) < 1e-5, "a typed width")
bm.free()

print(f"\n{len(FAILS)} failed")
sys.exit(1 if FAILS else 0)
