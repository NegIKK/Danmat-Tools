"""N-panel of the mesh tools."""

import bpy

from . import loop_curve, offset_cut, operators
from .dev import dev_operators


class _Panel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "DNMT"


class VIEW3D_PT_dnmt_mesh(_Panel, bpy.types.Panel):
    bl_label = "Mesh"

    def draw(self, _context):
        col = self.layout.column(align=True)
        for cls in (operators.MESH_OT_SmartEdge, operators.MESH_OT_AlignGeo, operators.MESH_OT_Symmetrize):
            col.operator(cls.bl_idname)


class VIEW3D_PT_dnmt_mesh_develop(_Panel, bpy.types.Panel):
    """Unfinished and test operators."""
    bl_label = "Develop"
    bl_parent_id = "VIEW3D_PT_dnmt_mesh"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        col = self.layout.column(align=True)
        col.operator(loop_curve.MESH_OT_DnmtLoopCurve.bl_idname, icon='CURVE_BEZCURVE')
        col.operator(offset_cut.MESH_OT_DnmtOffsetCut.bl_idname, icon='MOD_EDGESPLIT')
        col.separator()
        col.operator(dev_operators.MESH_OT_SetLength.bl_idname)
        col.prop(context.scene.dnmt_mesh, "set_length_ignore_wire_bbox")
        col.separator()
        col.operator(dev_operators.OBJECT_OT_testOperator1.bl_idname)


CLASSES = (VIEW3D_PT_dnmt_mesh, VIEW3D_PT_dnmt_mesh_develop)
