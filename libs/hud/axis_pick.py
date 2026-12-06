"""Axis picking for modal tools (Align, Symmetrize, Mirror by axis).

One behaviour everywhere, built on dnmt_draw.axes.AxisFlick:
- the gizmo appears where the tool was started, drawn in pixels;
- moving the mouse picks a half axis, leaving the circle applies;
- LMB / Enter apply, RMB / Esc cancel;
- view navigation passes through and the gizmo restarts under the mouse.
"""

import bpy
from mathutils import Vector

from . import screen_overlay
from ..dnmt_draw.axes import AxisFlick

APPLY = "APPLY"
CANCEL = "CANCEL"
CHANGED = "CHANGED"
PASS = "PASS"
NONE = "NONE"

_NAVIGATION = {"MIDDLEMOUSE", "TRACKPADPAN", "TRACKPADZOOM", "MOUSEROTATE", "MOUSESMARTZOOM"}


def _mouse(event):
    return Vector((event.mouse_region_x, event.mouse_region_y))


class AxisPick:
    """Owns the AxisFlick, its POST_PIXEL handler and the text overlay."""

    def __init__(self, context, event, depth_location, matrix, title, subtitle="", use_wheel=False):
        self.area = context.area
        self.title = title
        self.subtitle = subtitle
        self.use_wheel = use_wheel
        self.navigating = False
        self.flick = AxisFlick(context, _mouse(event), depth_location, matrix)

        screen_overlay.clear()
        screen_overlay.set_offset(self.flick.radius + 12, -8)
        screen_overlay.show()
        self._sync_overlay()
        self._handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), "WINDOW", "POST_PIXEL")
        self.area.tag_redraw()

    # -- public ------------------------------------------------------------------
    @property
    def axis(self):
        return self.flick.axis

    @property
    def direction(self):
        return self.flick.direction_name

    def set_title(self, title, subtitle=None):
        self.title = title
        if subtitle is not None:
            self.subtitle = subtitle
        self._sync_overlay()
        if self.area:
            self.area.tag_redraw()

    def set_matrix(self, context, matrix, subtitle=None):
        if subtitle is not None:
            self.subtitle = subtitle
        self.flick.set_matrix(context, matrix)
        self._sync_overlay()

    def handle(self, context, event):
        """Feed a modal event; returns APPLY, CANCEL, CHANGED, PASS or NONE."""
        if self._is_navigation(event):
            self.navigating = True
            return PASS

        if self.navigating and event.type == "MOUSEMOVE":
            # The view moved: restart the gizmo where the mouse is now.
            self.navigating = False
            self.flick = AxisFlick(context, _mouse(event), self.flick.depth_location, self.flick.matrix)
            self._sync_overlay()
            self.area.tag_redraw()
            return CHANGED

        if event.type == "MOUSEMOVE":
            before = (self.flick.axis, self.flick.sign)
            flicked = self.flick.update(_mouse(event))
            self._sync_overlay()
            self.area.tag_redraw()
            if flicked:
                return APPLY
            return CHANGED if before != (self.flick.axis, self.flick.sign) else NONE

        if event.value == "PRESS" and event.type in {"LEFTMOUSE", "RET", "NUMPAD_ENTER", "SPACE"}:
            return APPLY
        if event.value == "PRESS" and event.type in {"RIGHTMOUSE", "ESC"}:
            return CANCEL
        return NONE

    def finish(self):
        if self._handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self._handle, "WINDOW")
            self._handle = None
        screen_overlay.clear()
        screen_overlay.hide()
        if self.area:
            self.area.tag_redraw()

    # -- internals ------------------------------------------------------------------
    def _is_navigation(self, event):
        if event.type in _NAVIGATION or event.type.startswith("NDOF"):
            return True
        if event.alt and event.type in {"LEFTMOUSE", "RIGHTMOUSE"}:
            return True
        if not self.use_wheel and event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            return True
        return False

    def _sync_overlay(self):
        lines = [self.subtitle] if self.subtitle else []
        screen_overlay.update_modal_overlay(
            self.flick.origin,
            header=f"{self.title}: {self.flick.label}",
            description=lines,
        )

    def _draw(self):
        if bpy.context.area != self.area or self.navigating:
            return
        self.flick.draw()
        screen_overlay.draw()
