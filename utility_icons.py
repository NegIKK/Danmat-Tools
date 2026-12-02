"""Small vector icons of modifier types for the HUD list (POST_PIXEL).

Blender's own icons cannot be drawn from a draw handler, so the common utility
modifiers get simple shapes; the rest get a badge with two letters of the type.
Shapes are in a unit square (0..1), scaled to ``size`` pixels.
"""

from mathutils import Vector

from .dnmt_draw import prims

DIM_ALPHA = 0.35     # icon / text opacity of a modifier hidden in the viewport

_ABBREVIATIONS = {
    "SHRINKWRAP": "Sw", "HOOK": "Hk", "DISPLACE": "Ds", "SIMPLE_DEFORM": "SD", "CAST": "Ca",
    "WARP": "Wp", "UV_PROJECT": "UV", "SURFACE_DEFORM": "SD", "MESH_DEFORM": "MD", "SCREW": "Sc",
    "VOLUME_TO_MESH": "Vo", "DATA_TRANSFER": "DT", "NORMAL_EDIT": "Nm", "WAVE": "Wv", "SOLIDIFY": "So",
}


def icon_kind(mod):
    if mod.type == 'BOOLEAN':
        return "BOOLEAN_" + mod.operation
    return mod.type


class _Painter:
    def __init__(self, batches, x, y, size, color):
        self.b, self.x, self.y, self.s, self.color = batches, x, y, size, color
        self.width = max(1.0, size * 0.09)

    def p(self, u, v):
        return Vector((self.x + u * self.s, self.y + v * self.s))

    def fill(self, u0, v0, u1, v1):
        a, c = self.p(u0, v0), self.p(u1, v1)
        self.b.add(self.color, [(a.x, a.y), (c.x, a.y), (c.x, c.y), (a.x, a.y), (c.x, c.y), (a.x, c.y)])

    def line(self, u0, v0, u1, v1):
        self.b.line(self.color, self.p(u0, v0), self.p(u1, v1), self.width)

    def outline(self, u0, v0, u1, v1):
        h = self.width * 0.5 / self.s   # close the corners
        self.line(u0 - h, v0, u1 + h, v0)
        self.line(u0 - h, v1, u1 + h, v1)
        self.line(u0, v0, u0, v1)
        self.line(u1, v0, u1, v1)

    def tri(self, a, b, c, filled):
        if filled:
            self.b.add(self.color, prims.triangle(self.p(*a), self.p(*b), self.p(*c)))
        else:
            for p, q in ((a, b), (b, c), (c, a)):
                self.line(*p, *q)


def add_icon(batches, kind, x, y, size, color, enabled=True):
    """Add the icon's triangles to ``batches`` (bottom-left at x, y).
    Returns a text badge (text, x, y, size) for types without a shape, else None."""
    if not enabled:
        color = (color[0], color[1], color[2], color[3] * DIM_ALPHA)
    pen = _Painter(batches, x, y, size, color)
    badge = None
    if kind == "BOOLEAN_UNION":
        pen.fill(0.05, 0.05, 0.65, 0.65)
        pen.fill(0.65, 0.35, 0.95, 0.95)
        pen.fill(0.35, 0.65, 0.65, 0.95)
    elif kind == "BOOLEAN_DIFFERENCE":
        pen.fill(0.05, 0.05, 0.65, 0.35)
        pen.fill(0.05, 0.35, 0.35, 0.65)
        pen.outline(0.35, 0.35, 0.95, 0.95)
    elif kind == "BOOLEAN_INTERSECT":
        pen.outline(0.05, 0.05, 0.65, 0.65)
        pen.outline(0.35, 0.35, 0.95, 0.95)
        pen.fill(0.35, 0.35, 0.65, 0.65)
    elif kind == "MIRROR":
        batches.add(color, prims.dash(pen.p(0.5, 0.0), pen.p(0.5, 1.0), size * 0.14, size * 0.1, pen.width))
        pen.tri((0.38, 0.1), (0.38, 0.9), (0.02, 0.5), filled=False)
        pen.tri((0.62, 0.1), (0.98, 0.5), (0.62, 0.9), filled=True)
    elif kind == "ARRAY":
        pen.outline(0.05, 0.05, 0.37, 0.37)
        pen.outline(0.34, 0.34, 0.66, 0.66)
        pen.fill(0.63, 0.63, 0.95, 0.95)
    elif kind == "NODES":
        pen.fill(0.0, 0.58, 0.38, 0.92)
        pen.fill(0.62, 0.08, 1.0, 0.42)
        pen.line(0.38, 0.75, 0.62, 0.25)
    elif kind == "LATTICE":
        pen.outline(0.05, 0.05, 0.95, 0.95)
        for t in (0.35, 0.65):
            pen.line(t, 0.05, t, 0.95)
            pen.line(0.05, t, 0.95, t)
    elif kind == "CURVE":
        import math

        points = [(0.05 + 0.9 * i / 10, 0.5 + 0.38 * math.sin(i / 10 * 2.0 * math.pi)) for i in range(11)]
        for a, b in zip(points, points[1:]):
            pen.line(*a, *b)
    else:
        pen.outline(0.0, 0.0, 1.0, 1.0)
        text = _ABBREVIATIONS.get(kind) or kind.replace("_", "")[:2].title()
        badge = (text, x + size * 0.14, y + size * 0.26, size * 0.55, color)
    if not enabled:
        pen.line(-0.1, -0.1, 1.1, 1.1)
    return badge


def draw_icons(items, size):
    """``items``: (kind, enabled, x, y, color). Draws shapes, then the text badges."""
    batches = prims.Batches()
    badges = []
    for kind, enabled, x, y, color in items:
        badge = add_icon(batches, kind, x, y, size, color, enabled)
        if badge is not None:
            badges.append(badge)
    batches.draw()
    if badges:
        import blf

        for text, bx, by, bsize, color in badges:
            blf.size(0, bsize)
            blf.color(0, *color)
            blf.position(0, bx, by, 0)
            blf.draw(0, text)
