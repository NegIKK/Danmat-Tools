import bpy

from ..core import ADDON_ID
from ..dev import dev_operators
from ..modules.mesh import operators as mesh_ops
from ..modules.naming import operators as naming_ops
from ..modules.utilities import operators as utility_ops
from . import pie, sections

DEFAULT_CATEGORY = "DNMT"


def get_panel_category():
    try:
        prefs = bpy.context.preferences.addons[ADDON_ID].preferences
        return prefs.panel_category.strip() or DEFAULT_CATEGORY
    except Exception:
        return DEFAULT_CATEGORY



class VIEW3D_PT_DanmatPanel:
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'DNMT'
    # bl_options = {"DEFAULT_CLOSED"}
    
    @classmethod
    def poll(cls, context):
        return True

        

class VIEW3D_PT_Main(VIEW3D_PT_DanmatPanel, bpy.types.Panel):
    bl_idname = "VIEW3D_PT_Main"
    bl_label = "Danmat Tools"

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        row = layout.row()
        col = layout.column(align=True)

        col.operator(pie.VIEW3D_OT_MainPieMenu.bl_idname)
        col.separator()
        col.operator(utility_ops.OBJECT_OT_ToggleUtilsVisibility.bl_idname)
        col.operator(utility_ops.VIEW3D_OT_OverlayManageUtils.bl_idname)
        col.separator()
        sections.draw_detach(col, context)
        sections.draw_keep_visible(col, context)
        col.separator()
        col.prop(scene.danmat_tools_props, "set_selected_util_obj_active")
        col.prop(scene.danmat_tools_props, "exclude_mirror")
        # col.operator(operators.VIEW3D_OT_ToggleFlippedFaces.bl_idname)
        # col.operator(utility_ops.OBJECT_OT_BoolSetChildren.bl_idname)
        # col.operator(utility_ops.OBJECT_OT_SelectUnusedUtility.bl_idname)

        # DEBUG
        # row = layout.row()
        # row.label(text= "DEBUG")

        # row = layout.row(align=True)
        # row.operator("object.flip_screw")
       


# class VIEW3D_PT_Bool(VIEW3D_PT_DanmatPanel, bpy.types.Panel):
#     bl_parent_id = "VIEW3D_PT_Main"
#     bl_label = "Bools"

#     def draw(self, context):
#         layout = self.layout

#         # Bools
#         # row = layout.row()
#         # row.label(text= "Bools")

#         col = layout.column(align=True)
#         row = col.row(align=True)
#         row.operator(utility_ops.OBJECT_OT_ToggleUtilsVisibility.bl_idname)
#         col.operator(utility_ops.VIEW3D_OT_OverlayManageUtils.bl_idname)
#         col.operator(utility_ops.OBJECT_OT_BoolSetChildren.bl_idname)
#         # col.operator(utility_ops.OBJECT_OT_SelectUnusedUtility.bl_idname)



# class VIEW3D_PT_Remesh(VIEW3D_PT_DanmatPanel, bpy.types.Panel):
#     bl_parent_id = "Danmat"
#     bl_label = "Remesh"

#     def draw(self, context):
#         layout = self.layout

#         row = layout.row(align=True)
#         row.operator("object.remesh_enable")
#         row.operator("object.remesh_disable")



class VIEW3D_PT_Booleans(VIEW3D_PT_DanmatPanel, bpy.types.Panel):
    bl_parent_id = "VIEW3D_PT_Main"
    bl_label = "Booleans"

    def draw(self, context):
        layout = self.layout
        layout.label(text="Alt: active cuts selected   Shift: proxy")
        sections.draw_bools(layout, context)


class VIEW3D_PT_Nodes(VIEW3D_PT_DanmatPanel, bpy.types.Panel):
    bl_parent_id = "VIEW3D_PT_Main"
    bl_label = "Nodes"

    def draw(self, context):
        sections.draw_nodes(self.layout, context)


class VIEW3D_PT_Naming(VIEW3D_PT_DanmatPanel, bpy.types.Panel):
    bl_parent_id = "VIEW3D_PT_Main"
    bl_label = "Naming"

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        col = layout.column()
        row = col.row(align=True)
        row.operator(naming_ops.OBJECT_OT_RenameSimple.bl_idname)
        # row.operator(operators.OBJECT_OT_RenameIsolate.bl_idname)

        row.operator(naming_ops.OBJECT_OT_BakeGroupSelect.bl_idname)
        col.operator("object.bake_groups_browse", icon="RESTRICT_VIEW_OFF")
        
        row = col.row(align=True)
        # row.prop(scene.danmat_tools_props, "use_alt_separator")
        col.separator()
        col.label(text="Settings")
        col.prop(scene.danmat_tools_props, "wire_after_rename")
        col.prop(scene.danmat_tools_props, "hide_after_rename")
        col.prop(scene.danmat_tools_props, "digits_separator")


class VIEW3D_PT_MeshEdit(VIEW3D_PT_DanmatPanel, bpy.types.Panel):
    bl_parent_id = "VIEW3D_PT_Main"
    bl_label = "Mesh"

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        col = layout.column()
        row = col.row(align=True)

        col.operator(mesh_ops.MESH_OT_SmartEdge.bl_idname)
        col.operator(mesh_ops.MESH_OT_AlignGeo.bl_idname)
        col.operator(mesh_ops.MESH_OT_Symmetrize.bl_idname)



class VIEW3D_PT_Testing(VIEW3D_PT_DanmatPanel, bpy.types.Panel):
    bl_parent_id = "VIEW3D_PT_Main"
    bl_label = "Testing"

    def draw(self, context):
        layout = self.layout
        scene = context.scene

        col = layout.column(align=True)
        row = col.row(align=True)
        col.operator(dev_operators.OBJECT_OT_testOperator1.bl_idname)
        # col.operator(dev_operators.VIEW3D_OT_3DOverlay.bl_idname)
        # col.operator(operators.VIEW3D_OT_overlay_example.bl_idname)
        # col.separator()
        # col.operator(operators.VIEW3D_OT_overlay_select_object.bl_idname)
        col.separator()
        
        # col.operator(dev_operators.MESH_OT_SmartEdge.bl_idname)
        # col.operator(dev_operators.VIEW3D_OT_Focus.bl_idname)
        # col.operator(dev_operators.MESH_OT_align_geo.bl_idname)
        col.operator(dev_operators.VIEW3D_OT_SymmetryByAxisModal.bl_idname)
        col.operator(dev_operators.MESH_OT_SetLength.bl_idname)
        col.operator(dev_operators.MESH_OT_SetLength.bl_idname)
        col.separator()
        col.prop(scene.danmat_tools_props, "set_length_ignore_wire_bbox")
        # col.operator(dev_operators.MESH_OT_Symmetrize.bl_idname)

        # col.operator(operators.OBJECT_OT_GetModifiersObjects.bl_idname)



# Pie Menu

# class OBJECT_PT_PieMenuPanel(bpy.types.Panel):
#     bl_idname = "OBJECT_PT_pie_menu_panel"
#     bl_label = "Settings"
#     bl_space_type = "VIEW_3D"
#     bl_region_type = "TOOLS"
#     bl_category = "category"

#     def draw(self, context):
#         layout = self.layout
        

classes_to_register = [
    # VIEW3D_PT_DanmatPanel,
    VIEW3D_PT_Main,
    VIEW3D_PT_Booleans,
    VIEW3D_PT_Nodes,
    # VIEW3D_PT_Bool,
    # PT_Remesh,
    VIEW3D_PT_MeshEdit,
    VIEW3D_PT_Naming,
    VIEW3D_PT_Testing,
]

def _panels():
    """Our N-panel classes, parents before children."""
    return [cls for cls in classes_to_register if issubclass(cls, VIEW3D_PT_DanmatPanel)]


def apply_category(category=None):
    """Move every add-on panel to ``category`` right away.

    bl_category is read only at registration, so the panels are re-registered
    (children first out, parents first in).
    """
    category = (category or get_panel_category()).strip() or DEFAULT_CATEGORY
    panels = _panels()
    for cls in reversed(panels):
        if getattr(cls, "is_registered", False):
            bpy.utils.unregister_class(cls)
    for cls in panels:
        cls.bl_category = category
        bpy.utils.register_class(cls)
    _move_mods_panels(category)


def _move_mods_panels(category):
    """Panels of the mods package (bevels, print offset) follow the same tab."""
    try:
        from ..modules.mods import panels as mods_panels
    except Exception:
        return
    for cls in reversed(mods_panels.CLASSES):
        if getattr(cls, "is_registered", False):
            bpy.utils.unregister_class(cls)
            cls.bl_category = category
            bpy.utils.register_class(cls)
        else:
            cls.bl_category = category


def register():
    category = get_panel_category()
    for cls in _panels():
        cls.bl_category = category
    for cls in classes_to_register:
        bpy.utils.register_class(cls)

def unregister():
    for cls in reversed(classes_to_register):
        bpy.utils.unregister_class(cls)