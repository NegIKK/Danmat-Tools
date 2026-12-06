"""Frame around viewports isolated by our Focus (not by native Local View)."""

import bpy

from ...libs.dnmt_draw import frame, style
from ...core.preferences import get_prefs

_handle = None


def focus_level(context):
    """Focus level shown in this viewport, 0 when it is not our Focus.

    Native Local View has no focus history; a stale history (Local View left
    natively, then re-entered with '/') is ignored because the isolated objects
    no longer match the last focus step.
    """
    space = getattr(context, "space_data", None)
    if space is None or space.type != 'VIEW_3D' or not space.local_view:
        return 0
    props = getattr(context.scene, "danmat_tools_props", None)
    history = props.focus_history if props else ()
    if not len(history):
        return 0
    objects = [entry.obj for entry in history[-1].objects if entry.obj]
    if not objects:
        return 0
    try:
        if not all(obj.local_view_get(space) for obj in objects):
            return 0
    except Exception:
        return 0
    return len(history)


def _draw():
    context = bpy.context
    prefs = get_prefs()
    if prefs is not None and not prefs.focus_frame:
        return
    space = context.space_data
    if space is None or not space.overlay.show_overlays:
        return
    level = focus_level(context)
    if level:
        color = tuple(prefs.focus_frame_color) if prefs is not None else None
        frame.draw(context, color=color, title=f"Focus Level {level}", title_color=style.COLOR_FRAME_TEXT_OVERRIDE)


def register():
    global _handle
    if _handle is None:
        _handle = bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_PIXEL')


def unregister():
    global _handle
    if _handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, 'WINDOW')
        _handle = None
