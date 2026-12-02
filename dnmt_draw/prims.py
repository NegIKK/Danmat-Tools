"""Region-space (POST_PIXEL) primitives: everything here is in pixels.

Shapes return flat triangle vertex lists; ``Batches`` groups them by colour and
draws them in a few calls with the UNIFORM_COLOR shader. Shared by DNMT add-ons
(original in DaSerbia/dimensions/dnmt_draw, copied elsewhere by sync).
"""

import math

from mathutils import Vector


def quad(p1, p2, width):
    direction = p2 - p1
    length = direction.length
    if length < 1e-6:
        return []
    normal = Vector((-direction.y, direction.x)) / length * (max(0.5, width) * 0.5)
    a = p1 + normal
    b = p1 - normal
    c = p2 - normal
    d = p2 + normal
    return [tuple(a), tuple(b), tuple(c), tuple(a), tuple(c), tuple(d)]


def dot(center, radius, segments=10):
    verts = []
    for index in range(segments):
        angle = (2.0 * math.pi * index) / segments
        verts.append(tuple(center + Vector((math.cos(angle), math.sin(angle))) * radius))
    tris = []
    for index in range(segments):
        tris.append(tuple(center))
        tris.append(verts[index])
        tris.append(verts[(index + 1) % segments])
    return tris


def square(center, size):
    h = size * 0.5
    x, y = center
    a = (x - h, y - h)
    b = (x + h, y - h)
    c = (x + h, y + h)
    d = (x - h, y + h)
    return [a, b, c, a, c, d]


def ring(center, inner, outer, segments=20, start=0.0, sweep=2.0 * math.pi):
    verts = []
    for index in range(segments):
        a0 = start + sweep * index / segments
        a1 = start + sweep * (index + 1) / segments
        p0 = center + Vector((math.cos(a0), math.sin(a0))) * inner
        p1 = center + Vector((math.cos(a1), math.sin(a1))) * inner
        p2 = center + Vector((math.cos(a1), math.sin(a1))) * outer
        p3 = center + Vector((math.cos(a0), math.sin(a0))) * outer
        verts.extend((tuple(p0), tuple(p1), tuple(p2), tuple(p0), tuple(p2), tuple(p3)))
    return verts


def dash(p1, p2, dash=6.0, gap=4.0, width=1.2):
    verts = []
    direction = p2 - p1
    length = direction.length
    if length < 1e-6:
        return verts
    unit = direction / length
    travelled = 0.0
    while travelled < length:
        start = p1 + unit * travelled
        end = p1 + unit * min(length, travelled + dash)
        verts.extend(quad(start, end, width))
        travelled += dash + gap
    return verts


def triangle(a, b, c):
    return [tuple(a), tuple(b), tuple(c)]


def round_rect(center, width, height, radius):
    """Convex rounded rectangle as a triangle fan."""
    cx, cy = center
    half_w = max(1.0, width) * 0.5
    half_h = max(1.0, height) * 0.5
    r = max(0.0, min(radius, half_w, half_h))
    points = []
    corners = (
        (cx + half_w - r, cy + half_h - r, 0.0),
        (cx - half_w + r, cy + half_h - r, 0.5 * math.pi),
        (cx - half_w + r, cy - half_h + r, math.pi),
        (cx + half_w - r, cy - half_h + r, 1.5 * math.pi),
    )
    steps = 4
    for ox, oy, start in corners:
        for step in range(steps + 1):
            angle = start + (0.5 * math.pi) * (step / steps)
            points.append((ox + math.cos(angle) * r, oy + math.sin(angle) * r))
    tris = []
    for index in range(len(points)):
        tris.append((cx, cy))
        tris.append(points[index])
        tris.append(points[(index + 1) % len(points)])
    return tris


class Batches:
    """Collect triangles grouped by colour, then draw them in few calls."""

    def __init__(self):
        self.groups = []
        self._lookup = {}

    def add(self, color, verts):
        if not verts:
            return
        key = tuple(round(float(c), 3) for c in color)
        group = self._lookup.get(key)
        if group is None:
            group = (key, [])
            self.groups.append(group)
            self._lookup[key] = group
        group[1].extend(verts)

    def line(self, color, p1, p2, width=1.0):
        self.add(color, quad(p1, p2, width))

    def draw(self):
        if not self.groups:
            return
        try:
            import gpu
            from gpu_extras.batch import batch_for_shader

            shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        except Exception:
            return
        try:
            gpu.state.blend_set("ALPHA")
        except Exception:
            pass
        for color, verts in self.groups:
            if not verts:
                continue
            try:
                batch = batch_for_shader(shader, "TRIS", {"pos": verts})
                shader.bind()
                shader.uniform_float("color", color)
                batch.draw(shader)
            except Exception:
                pass
        try:
            gpu.state.blend_set("NONE")
        except Exception:
            pass
