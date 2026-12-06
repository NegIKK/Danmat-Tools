"""Short blink + fade of some geometry in the viewport (e.g. the mirrored half after a Mirror).

``flash(points, color)`` - (N, 3) world positions drawn as vertex dots (``kind="POINTS"``),
or every 3 rows one triangle (``kind="TRIS"``).
Drawn in POST_VIEW for ``duration`` seconds: ``pulses`` blinks fading out; the handler and
the redraw timer remove themselves when nothing is left.
"""

import math
import time

import numpy as np

import bpy

DURATION = 0.8
PULSES = 2
COLOR = (0.45, 0.85, 1.0, 0.9)
POINT_SIZE = 5.0

_flashes = []
_state = {"handle": None, "timer": None}


def envelope(t, duration=DURATION, pulses=PULSES):
    """Opacity factor at ``t`` seconds: ``pulses`` blinks under a linear fade, 0 at the end."""
    if t < 0.0 or t >= duration:
        return 0.0
    phase = t / duration
    return 0.5 * (1.0 - math.cos(2.0 * math.pi * pulses * phase)) * (1.0 - phase)


def flash(coords, color=COLOR, duration=DURATION, pulses=PULSES, kind="POINTS"):
    coords = np.asarray(coords, np.float32).reshape(-1, 3)
    if not len(coords) or bpy.app.background:
        return False
    _flashes.append({"coords": coords, "color": tuple(color), "start": time.monotonic(),
                     "duration": duration, "pulses": pulses, "batch": None, "kind": kind})
    if _state["handle"] is None:
        _state["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_VIEW')
    if _state["timer"] is None:
        _state["timer"] = _tick
        bpy.app.timers.register(_tick, first_interval=0.0)
    return True


def _redraw():
    for window in getattr(bpy.context.window_manager, "windows", []):
        for area in window.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


def _tick():
    now = time.monotonic()
    _flashes[:] = [f for f in _flashes if now - f["start"] < f["duration"]]
    _redraw()
    if _flashes:
        return 1.0 / 60.0
    _state["timer"] = None
    if _state["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_state["handle"], 'WINDOW')
        _state["handle"] = None
    return None


def _draw():
    import gpu
    from gpu_extras.batch import batch_for_shader

    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    point_shader = gpu.shader.from_builtin('POINT_UNIFORM_COLOR')
    gpu.state.blend_set('ALPHA')
    gpu.state.point_size_set(POINT_SIZE)
    gpu.state.depth_test_set('LESS_EQUAL')
    gpu.state.depth_mask_set(False)
    now = time.monotonic()
    for item in _flashes:
        factor = envelope(now - item["start"], item["duration"], item["pulses"])
        if factor <= 0.0:
            continue
        use = point_shader if item["kind"] == "POINTS" else shader
        if item["batch"] is None:
            item["batch"] = batch_for_shader(use, item["kind"], {"pos": item["coords"]})
        r, g, b, a = item["color"]
        use.bind()
        use.uniform_float("color", (r, g, b, a * factor))
        item["batch"].draw(use)
    gpu.state.point_size_set(1.0)
    gpu.state.depth_mask_set(True)
    gpu.state.depth_test_set('NONE')
    gpu.state.blend_set('NONE')


def side_triangles(coords, tris, matrix_world, axis, positive, space=None, lift=0.0):
    """World triangles of ``tris`` whose centre lies on one side of an axis plane.

    ``coords`` local to ``matrix_world``; the plane is the axis plane of ``space`` (a world
    matrix, e.g. the mirror object's) or of the object itself."""
    coords = np.asarray(coords, np.float64)
    tris = np.asarray(tris, np.int64)
    if not len(tris):
        return np.zeros((0, 3), np.float32)
    m = np.array(matrix_world, np.float64)
    world = coords @ m[:3, :3].T + m[:3, 3]
    plane = np.linalg.inv(np.array(space, np.float64)) if space is not None else np.linalg.inv(m)
    local = world @ plane[:3, :3].T + plane[:3, 3]
    centre = local[tris].mean(axis=1)[:, axis]
    pick = centre > 1e-6 if positive else centre < -1e-6
    picked = tris[pick]
    out = world[picked]
    if lift and len(picked):
        a, b, c = out[:, 0], out[:, 1], out[:, 2]
        n = np.cross(b - a, c - a)
        n /= np.maximum(np.linalg.norm(n, axis=1)[:, None], 1e-12)
        out = out + n[:, None, :] * lift
    return out.reshape(-1, 3).astype(np.float32)


def mesh_triangles(mesh):
    """(coords, tris) of a mesh (loop triangles)."""
    count = len(mesh.vertices)
    co = np.empty(count * 3, np.float32)
    mesh.vertices.foreach_get("co", co)
    mesh.calc_loop_triangles()
    nt = len(mesh.loop_triangles)
    tris = np.empty(nt * 3, np.int32)
    mesh.loop_triangles.foreach_get("vertices", tris)
    return co.reshape(count, 3), tris.reshape(nt, 3)


def side_points(coords, matrix_world, axis, positive, space=None):
    """World positions of the vertices on one side of an axis plane (see side_triangles)."""
    coords = np.asarray(coords, np.float64)
    if not len(coords):
        return np.zeros((0, 3), np.float32)
    m = np.array(matrix_world, np.float64)
    world = coords @ m[:3, :3].T + m[:3, 3]
    plane = np.linalg.inv(np.array(space, np.float64)) if space is not None else np.linalg.inv(m)
    side = (world @ plane[:3, :3].T + plane[:3, 3])[:, axis]
    return world[side > 1e-6 if positive else side < -1e-6].astype(np.float32)
