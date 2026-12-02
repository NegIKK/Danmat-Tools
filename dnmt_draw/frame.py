"""Frame around a viewport region with an optional title (POST_PIXEL).

Used to show that a viewport is in a special state (e.g. DNMTools Focus).
"""

from mathutils import Vector

from . import prims, style


def top_inset(context):
    """Pixels hidden under transparent headers at the top of the region."""
    inset = 0.0
    try:
        prefs = context.preferences
        if not prefs.system.use_region_overlap:
            return 0.0
        for region in context.area.regions:
            if region.alignment == "TOP" and region.type in {"HEADER", "TOOL_HEADER"} and region.height > 1:
                inset += region.height
    except Exception:
        return 0.0
    return inset


def draw(context, color=None, width=None, title="", title_color=None):
    """Draw the frame; returns its Batches (nothing is sent to the GPU in background mode)."""
    region = context.region
    if region is None or region.width <= 0 or region.height <= 0:
        return
    scale = style.ui_scale()
    color = tuple(color) if color is not None else style.COLOR_FRAME
    width = (width if width is not None else style.FRAME_WIDTH) * scale
    w, h = float(region.width), float(region.height)
    half = width * 0.5
    corners = [Vector((half, half)), Vector((w - half, half)), Vector((w - half, h - half)), Vector((half, h - half))]

    batches = prims.Batches()
    for index in range(4):
        a, b = corners[index], corners[(index + 1) % 4]
        # extend each side by half the width so the corners are closed
        direction = (b - a).normalized() * half
        batches.line(color, a - direction, b + direction, width)
    if _background():
        return batches   # no GPU / fonts in background Blender (blf would crash)
    batches.draw()

    if title:
        try:
            import blf

            font = 0
            size = 12.0 * scale
            blf.size(font, size)
            text_w, text_h = blf.dimensions(font, title)
            x = (w - text_w) * 0.5
            y = h - top_inset(context) - 6.0 * scale - text_h
            tc = tuple(title_color) if title_color is not None else (color[0], color[1], color[2], min(1.0, color[3] * 3.2))
            blf.color(font, *tc)
            blf.position(font, x, y, 0)
            blf.draw(font, title)
        except Exception:
            pass
    return batches


def _background():
    try:
        import bpy

        return bool(bpy.app.background)
    except Exception:
        return False
