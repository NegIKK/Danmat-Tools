"""Buttons of the visual modes in the viewport header, side by side next to X-Ray."""

import bpy

from . import nonmanifold, silhouette


def draw_header(layout, context):
    row = layout.row(align=True)
    silhouette.draw_toggle(row, context, text="")
    row.popover(panel=silhouette.VIEW3D_PT_dnmt_silhouette.__name__, text="")
    row = layout.row(align=True)
    nonmanifold.draw_toggle(row, context, text="")
    row.popover(panel=nonmanifold.VIEW3D_PT_dnmt_nonmanifold.__name__, text="")


def _draw_header_end(self, context):
    draw_header(self.layout, context)


# Between the overlay and X-Ray buttons there is no place for add-ons: the header is one function. It
# draws X-Ray through a helper of its module, that helper is wrapped. Gone in some later Blender: the
# buttons go to the end of the header.
_HELPER = "_toggle_xray_operator"
_hook = {"original": None, "wrapper": None}


def register():
    from bl_ui import space_view3d

    original = getattr(space_view3d, _HELPER, None)
    if original is None:
        bpy.types.VIEW3D_HT_header.append(_draw_header_end)
        return

    def wrapper(layout, context, *args, **kwargs):
        if kwargs.get("text") != "" or _hook["wrapper"] is None:      # the pie menu, or we are gone
            return original(layout, context, *args, **kwargs)
        active, layout.active = layout.active, True          # X-Ray's row is dimmed in Rendered, ours is not
        try:
            draw_header(layout, context)
        finally:
            row = layout.row()
            row.active = active
        return original(row, context, *args, **kwargs)

    _hook.update(original=original, wrapper=wrapper)
    setattr(space_view3d, _HELPER, wrapper)


def unregister():
    from bl_ui import space_view3d

    if _hook["wrapper"] is None:
        bpy.types.VIEW3D_HT_header.remove(_draw_header_end)
        return
    if getattr(space_view3d, _HELPER, None) is _hook["wrapper"]:      # else wrapped by someone after us
        setattr(space_view3d, _HELPER, _hook["original"])
    _hook.update(original=None, wrapper=None)
