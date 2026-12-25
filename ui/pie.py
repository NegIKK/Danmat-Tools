"""Pie menu of DNMTools and the operator that opens it."""

import bpy

from ..modules.utilities import nodes
from ..modules.utilities import operators as utility_ops
from . import sections


def _bake(pie, idname):
    """A slot of the bake tools (parts/bake or its own add-on); empty without them."""
    module, name = idname.split(".")
    if hasattr(bpy.types, f"{module.upper()}_OT_{name}"):
        pie.operator(idname)
    else:
        pie.separator()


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
        _bake(pie, "object.rename_simple") # left
        pie.operator(utility_ops.VIEW3D_OT_OverlayManageUtils.bl_idname) # right

        sections.draw_pie_box(pie, context) # bottom: buttons for the selection
        pie.operator(utility_ops.OBJECT_OT_ToggleUtilsVisibility.bl_idname) # top
        _bake(pie, "object.bake_group_select") # left up (booleans are in the bottom box)
        pie.operator(nodes.OBJECT_OT_dnmt_add_nodes.bl_idname, text="Radial Array", icon='MOD_ARRAY').kind = 'RADIAL' # right up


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
