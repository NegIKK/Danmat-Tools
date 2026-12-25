"""Scene settings of the bake tools: ``scene.dnmt_bake``."""

import bpy

from ...libs import moved_props

MOVED = ("wire_after_rename", "hide_after_rename", "digits_separator")


class DNMTBakeProps(bpy.types.PropertyGroup):
    wire_after_rename: bpy.props.BoolProperty(
        name="Set LP to Wire", description="Set LowPoly Object to Wireframe after renaming", default=False)  # type: ignore
    hide_after_rename: bpy.props.BoolProperty(
        name="Hide After Rename", description="Hide Bake Group after renaming", default=False)  # type: ignore
    digits_separator: bpy.props.StringProperty(
        name="Digits Separator", description="Separator for digits", default=".")  # type: ignore
    translucent_alpha: bpy.props.FloatProperty(
        name="Translucent LP", description="Bake groups browser: opacity of the translucent low poly",
        default=0.3, min=0.0, max=1.0)  # type: ignore


@bpy.app.handlers.persistent
def _loaded(*_args):
    moved_props.adopt("dnmt_bake", MOVED)


def _adopt_now():
    """bpy.data is locked while Blender starts with the add-on on."""
    _loaded()


def register():
    bpy.utils.register_class(DNMTBakeProps)
    bpy.types.Scene.dnmt_bake = bpy.props.PointerProperty(type=DNMTBakeProps)
    bpy.app.handlers.load_post.append(_loaded)
    bpy.app.timers.register(_adopt_now, first_interval=0.0)


def unregister():
    if bpy.app.timers.is_registered(_adopt_now):
        bpy.app.timers.unregister(_adopt_now)
    bpy.app.handlers.load_post.remove(_loaded)
    del bpy.types.Scene.dnmt_bake
    bpy.utils.unregister_class(DNMTBakeProps)
