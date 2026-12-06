"""Axis picking gizmo ("flick"), drawn in region pixels.

The gizmo sits where the mouse was when the tool started. Its 3D anchor is that
pixel unprojected at the depth of the thing being edited, so the axes show the
real orientation and perspective of the object, while their length stays in
pixels: an axis lying in the screen plane is ``AXIS_PIXELS`` long, an axis
pointing at the viewer shrinks to a dot. This works the same in ortho,
perspective and camera view.

Moving the mouse picks the half axis whose screen direction is closest to the
mouse direction; leaving the flick circle means "apply" (``update`` returns
True). The caller owns the draw handler and calls ``draw`` from POST_PIXEL.

    flick = AxisFlick(context, mouse, depth_location, matrix)
    if flick.update(mouse): apply(flick.axis, flick.sign)
    # in a POST_PIXEL handler:
    flick.draw()
"""

from mathutils import Matrix, Vector

from . import prims, style, view

AXIS_NAMES = ("X", "Y", "Z")
_PROBE_PIXELS = 10.0


def axis_vectors(matrix):
    """World unit vectors of the X, Y, Z axes of an orientation matrix."""
    basis = Matrix(matrix).to_3x3().normalized()
    return [Vector(basis.col[index]).normalized() for index in range(3)]


def screen_axes(context, origin_2d, depth_location, matrix, axis_pixels):
    """Pixel offsets of the six half axes from ``origin_2d``.

    Returns {("X", 1): Vector2, ("X", -1): Vector2, ...}; the length already
    includes foreshortening (side-on = ``axis_pixels``, end-on ~ 0).
    """
    anchor = view.region_to_world_at_depth(context, origin_2d, depth_location)
    anchor_2d = view.world_to_region_2d(context, anchor, clamp_behind=False)
    if anchor_2d is None:
        anchor_2d = Vector(origin_2d)
    probe = view.pixel_to_world(context, anchor, _PROBE_PIXELS)
    result = {}
    for name, direction in zip(AXIS_NAMES, axis_vectors(matrix)):
        for sign in (1, -1):
            tip = view.world_to_region_2d(context, anchor + direction * (probe * sign), clamp_behind=False)
            if tip is None:
                result[(name, sign)] = Vector((0.0, 0.0))
                continue
            offset = (Vector(tip) - anchor_2d) / _PROBE_PIXELS
            if offset.length > 1.0:          # numeric noise very close to the camera
                offset.normalize()
            result[(name, sign)] = offset * axis_pixels
    return result


def pick(axes_2d, flick, axis_pixels, previous=None):
    """Half axis (name, sign) whose screen direction best matches ``flick``."""
    if flick.length < style.FLICK_DEADZONE * style.ui_scale() and previous is not None:
        return previous
    if flick.length < 1e-6:
        return previous or ("X", 1)
    flick = flick.normalized()
    best, best_dot = None, -2.0
    for key, offset in axes_2d.items():
        if offset.length < axis_pixels * style.AXIS_MIN_SCREEN:
            continue
        dot = flick.dot(offset.normalized())
        if dot > best_dot:
            best, best_dot = key, dot
    return best or previous or ("X", 1)


class AxisFlick:
    def __init__(self, context, mouse, depth_location, matrix, radius=None, axis_pixels=None):
        scale = style.ui_scale()
        self.origin = Vector((float(mouse[0]), float(mouse[1])))
        self.mouse = self.origin.copy()
        self.depth_location = Vector(depth_location)
        self.radius = (radius if radius is not None else style.FLICK_RADIUS) * scale
        self.axis_pixels = (axis_pixels if axis_pixels is not None else style.AXIS_PIXELS) * scale
        self.axis, self.sign = "X", 1
        self._picked = False
        self.set_matrix(context, matrix)

    # -- state -----------------------------------------------------------------
    def set_matrix(self, context, matrix, depth_location=None):
        """New orientation (e.g. the wheel switched Global/Local); keeps the pick."""
        if depth_location is not None:
            self.depth_location = Vector(depth_location)
        self.matrix = Matrix(matrix)
        self.refresh(context)

    def refresh(self, context):
        """Recompute screen axes (call after the view changed)."""
        self.axes_2d = screen_axes(context, self.origin, self.depth_location, self.matrix, self.axis_pixels)
        self._repick()

    def update(self, mouse):
        """Track the mouse; True once it has left the flick circle."""
        self.mouse = Vector((float(mouse[0]), float(mouse[1])))
        self._repick()
        return self.flicked

    def _repick(self):
        previous = (self.axis, self.sign) if self._picked else None
        key = pick(self.axes_2d, self.mouse - self.origin, self.axis_pixels, previous)
        self.axis, self.sign = key
        self._picked = (self.mouse - self.origin).length >= style.FLICK_DEADZONE * style.ui_scale() or self._picked

    @property
    def flicked(self):
        return (self.mouse - self.origin).length > self.radius

    @property
    def axis_index(self):
        return AXIS_NAMES.index(self.axis)

    @property
    def direction_name(self):
        """'POSITIVE' / 'NEGATIVE' as used by Blender operators."""
        return "POSITIVE" if self.sign > 0 else "NEGATIVE"

    @property
    def label(self):
        return ("+" if self.sign > 0 else "-") + self.axis

    def world_vector(self):
        return axis_vectors(self.matrix)[self.axis_index] * self.sign

    # -- drawing (POST_PIXEL) ------------------------------------------------------
    def draw(self, batches=None):
        own = batches is None
        if own:
            batches = prims.Batches()
        scale = style.ui_scale()
        origin = self.origin

        batches.add(style.COLOR_FLICK_RING, prims.ring(origin, self.radius - style.FLICK_RING_WIDTH * scale, self.radius, segments=64))

        flick = self.mouse - origin
        if flick.length > 1.0:
            tip = origin + flick if flick.length <= self.radius else origin + flick.normalized() * self.radius
            batches.line(style.COLOR_FLICK_VECTOR, origin, tip, 1.0 * scale)

        # Draw the inactive halves first so the picked one stays on top.
        order = sorted(self.axes_2d.items(), key=lambda item: item[0] == (self.axis, self.sign))
        for (name, sign), offset in order:
            if offset.length < 0.5:
                continue
            active = (name, sign) == (self.axis, self.sign)
            color = style.axis_color(name)
            if not active and sign < 0:
                color = (color[0], color[1], color[2], color[3] * style.AXIS_NEGATIVE_ALPHA)
            length = style.AXIS_ACTIVE_SCALE if active else 1.0
            width = (style.AXIS_ACTIVE_WIDTH if active else style.AXIS_WIDTH) * scale
            end = origin + offset * length
            batches.line(color, origin, end, width)
            if active:
                batches.add(color, prims.dot(end, 4.0 * scale, segments=12))

        batches.add(style.COLOR_CENTRE, prims.dot(origin, 2.5 * scale, segments=10))
        if own:
            batches.draw()
        return batches
