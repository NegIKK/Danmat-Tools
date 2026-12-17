"""Pie menu of DNMTools and the operator that opens it."""

import bpy

from ..modules.naming import operators as naming_ops
from ..modules.utilities import nodes
from ..modules.utilities import operators as utility_ops
from . import sections


class VIEW3D_OT_MainPieMenu(bpy.types.Operator):
    bl_idname = "view3d.main_pie_menu"
    bl_label = "Danmat Tools Pie Menu"
    bl_description = "Description that shows in blender tooltips"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        if context.mode == 'OBJECT' and context.active_object:
            return True
        return False

    def execute(self, context):
        if context.mode != 'OBJECT':
            self.report({'WARNING'}, "Object mode only")
            return {'CANCELLED'}

        bpy.ops.wm.call_menu_pie(name="VIEW3D_MT_main_pie_menu")
        return {"FINISHED"}


class VIEW3D_MT_MainPieMenu(bpy.types.Menu):
    bl_idname = "VIEW3D_MT_main_pie_menu"
    bl_label = "Danmat Tools"

    def draw(self, context):
        pie = self.layout.menu_pie()
        pie.operator(naming_ops.OBJECT_OT_RenameSimple.bl_idname) # left
        pie.operator(utility_ops.VIEW3D_OT_OverlayManageUtils.bl_idname) # right

        sections.draw_pie_box(pie, context) # bottom: buttons for the selection
        pie.operator(utility_ops.OBJECT_OT_ToggleUtilsVisibility.bl_idname) # top
        pie.menu("VIEW3D_MT_dnmt_bool", icon='MOD_BOOLEAN') # left up
        pie.operator(nodes.OBJECT_OT_dnmt_add_nodes.bl_idname, text="Radial Array", icon='MOD_ARRAY').kind = 'RADIAL' # right up
        pie.operator(naming_ops.OBJECT_OT_BakeGroupSelect.bl_idname) # left down


classes_to_register = [
    VIEW3D_OT_MainPieMenu,
    VIEW3D_MT_MainPieMenu,
]


def register():
    for cls in classes_to_register:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes_to_register):
        bpy.utils.unregister_class(cls)
