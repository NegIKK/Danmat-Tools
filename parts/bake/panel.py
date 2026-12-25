"""N-panel of the bake tools."""

import bpy

from . import bake_groups, operators


class _Panel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = "DNMT"


class VIEW3D_PT_dnmt_bake(_Panel, bpy.types.Panel):
    bl_label = "Bake"

    def draw(self, context):
        layout = self.layout
        props = context.scene.dnmt_bake
        col = layout.column(align=True)
        row = col.row(align=True)
        row.operator(operators.OBJECT_OT_RenameSimple.bl_idname)
        row.operator(operators.OBJECT_OT_BakeGroupSelect.bl_idname)
        col.operator(bake_groups.OBJECT_OT_BakeGroupsBrowse.bl_idname, icon='RESTRICT_VIEW_OFF')
        col = layout.column()
        for name in ("wire_after_rename", "hide_after_rename", "digits_separator", "translucent_alpha"):
            col.prop(props, name)


CLASSES = (VIEW3D_PT_dnmt_bake,)
