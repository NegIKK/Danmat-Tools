"""Utility operators: toggle visibility, parenting, unused utilities, debug listing.
Manage Utilities itself lives in manage_utils.py."""

import bpy
from bpy.props import BoolProperty

from ...libs import main_tools
from .manage_utils import VIEW3D_OT_OverlayManageUtils

class OBJECT_OT_ToggleUtilsVisibility(bpy.types.Operator):
    """Hide every utility (all levels) of the selected objects, or show their direct utilities.
Shift - show every level"""
    bl_label = "Toggle Utils"
    bl_idname = "object.bool_hide"
    bl_options = {'REGISTER', 'UNDO'}

    show_all: BoolProperty(name="All Levels", description="Show nested utilities too (Shift)", default=False)  # type: ignore

    def invoke(self, context, event):
        self.show_all = event.shift
        return self.execute(context)

    def execute(self, context):
        exclude_mirror = getattr(context.scene.danmat_tools_props, 'exclude_mirror', False)
        objects = list(context.selected_objects) or ([context.active_object] if context.active_object else [])
        main_tools.toggle_utilities(objects, exclude_mirror, self.show_all)
        return {'FINISHED'}


class OBJECT_OT_dnmt_keep_visible(bpy.types.Operator):
    """Keep the selected utilities visible: Toggle Utils and Manage Utilities do not hide them.
Off by default for Wire / Bounds, on for Textured / Solid until set by hand"""
    bl_label = "Keep Visible"
    bl_idname = "object.dnmt_keep_visible"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return bool(context.selected_objects)

    def execute(self, context):
        objects = context.selected_objects
        value = not all(main_tools.keeps_visible(o) for o in objects)
        for obj in objects:
            main_tools.set_keep_visible(obj, value)
        self.report({'INFO'}, f"Keep visible {'on' if value else 'off'}: {len(objects)} object(s)")
        return {'FINISHED'}


class OBJECT_OT_BoolSetChildren(bpy.types.Operator):
    """Делает бъекты булевых операций дочерними главному, отправляет в отдельную коллекцию и скрывает"""
    bl_label = "Contain and Hide"
    bl_idname = "object.bool_set_children"
    bl_options = {'UNDO'}
   
    def execute(self, context):
        
        obj = bpy.context.object
        main_tools.show_utility_objects(obj)
        main_tools.set_utility_as_child(obj)
        main_tools.to_collection(obj)
        main_tools.hide_utility_objects(obj)

        return {'FINISHED'}


class OBJECT_OT_SelectUnusedUtility(bpy.types.Operator):
    """Делает бъекты булевых операций дочерними главному, отправляет в отдельную коллекцию и скрывает"""
    bl_label = "Select Unused Utility"
    bl_idname = "object.select_unused_utility"
    bl_options = {'UNDO'}

    def execute(self, context):

        main_tools.select_unused_children_utility()

        return {'FINISHED'}


class OBJECT_OT_DebugModifiers(bpy.types.Operator):
    """Отладка: вывести информацию об объектах в модификаторах"""
    bl_label = "Debug Modifiers"
    bl_idname = "object.debug_modifiers"
    bl_options = {'UNDO'}

    def execute(self, context):
        obj = bpy.context.object
        if obj:
            main_tools.debug_modifier_objects(obj)
        return {'FINISHED'}

#region Rename


classes_to_register = [
    OBJECT_OT_ToggleUtilsVisibility,
    OBJECT_OT_dnmt_keep_visible,
    OBJECT_OT_BoolSetChildren,
    OBJECT_OT_DebugModifiers,
    VIEW3D_OT_OverlayManageUtils,
]


def register():
    for cls in classes_to_register:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes_to_register):
        bpy.utils.unregister_class(cls)
