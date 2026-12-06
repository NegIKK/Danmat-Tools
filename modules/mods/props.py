"""Scene settings: ``scene.dnmt_mods``."""

import bpy

from . import print_offset


def _resync(context):
    print_offset.sync(context.scene, context.view_layer)


class DNMTMODS_PG_print_name(bpy.types.PropertyGroup):
    value: bpy.props.FloatProperty()
    name: bpy.props.StringProperty()


class DNMTMODS_PG_print_group(bpy.types.PropertyGroup):
    value: bpy.props.FloatProperty(
        name="Offset", subtype="DISTANCE", unit="LENGTH", min=0.0, precision=4, step=0.001,
        description="Offset of every object in this group",
        update=lambda self, context: print_offset.on_group_value_changed(self, context),
    )
    previous: bpy.props.FloatProperty(options={"HIDDEN"})
    name: bpy.props.StringProperty(
        name="Name", description="Your name for this group (kept with its value)",
        update=lambda self, context: print_offset.on_group_name_changed(self, context),
    )
    count: bpy.props.IntProperty()
    expanded: bpy.props.BoolProperty(name="Show objects", default=False)


class DNMTMODS_PG_settings(bpy.types.PropertyGroup):
    # Bevels
    show_dots: bpy.props.BoolProperty(
        name="Viewport Dots", default=True,
        description="Show a dot next to every bevel chain of the selected objects; click it to edit the bevel",
    )
    dots_placement: bpy.props.EnumProperty(
        name="Dots", description="Where the bevel dots are drawn",
        items=[
            ("GEOMETRY", "On Geometry", "Next to every chain of bevelled edges"),
            ("SIDE", "Beside Object", "One dot per bevel in a column to the right of the object"),
        ],
        default="GEOMETRY",
    )
    auto_smooth: bpy.props.BoolProperty(
        name="Auto Smooth", default=True,
        description="Add Smooth by Angle to objects that get their first bevel",
    )
    last_width_px: bpy.props.FloatProperty(default=0.0, options={"HIDDEN"})
    last_segments: bpy.props.IntProperty(default=1, min=1, options={"HIDDEN"})
    last_profile: bpy.props.FloatProperty(default=0.5, options={"HIDDEN"})
    last_offset_type: bpy.props.StringProperty(default="WIDTH", options={"HIDDEN"})

    # Print offset
    print_offset: bpy.props.FloatProperty(
        name="Print Offset", subtype="DISTANCE", unit="LENGTH", min=0.0, precision=4, step=0.001,
        default=print_offset.DEFAULT_OFFSET,
        description="Global offset; changing it writes it to every print-offset in scope",
        update=lambda self, context: print_offset.on_global_changed(self, context),
    )
    print_scope: bpy.props.EnumProperty(
        name="Scope",
        items=(
            ("SELECTED", "Selected", "Work on the selected objects only"),
            ("ALL", "All in Scene", "Work on every object of the scene that has print-offset"),
        ),
        default="SELECTED",
        update=lambda self, context: _resync(context),
    )
    print_groups: bpy.props.CollectionProperty(type=DNMTMODS_PG_print_group)
    print_names: bpy.props.CollectionProperty(type=DNMTMODS_PG_print_name)


CLASSES = (DNMTMODS_PG_print_name, DNMTMODS_PG_print_group, DNMTMODS_PG_settings)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.dnmt_mods = bpy.props.PointerProperty(type=DNMTMODS_PG_settings)


def unregister():
    del bpy.types.Scene.dnmt_mods
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
