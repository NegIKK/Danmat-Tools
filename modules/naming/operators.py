"""Naming operators: _low / _high rename, bake group selection."""

import bpy

from ...libs import main_tools

class OBJECT_OT_RenameSimple(bpy.types.Operator):
    """Set suffixes. Active object - Lowpoly, Other Selected objects - Highpoly
    ALT - rename and isolate renamed objects"""
    bl_label = "Rename"
    bl_idname = "object.rename_simple"
    bl_options = {'UNDO'}
   
    def invoke(self, context, event):

        active_object = bpy.context.active_object
        objects = bpy.context.selected_objects

        scene = bpy.context.scene

        separator = getattr(scene.danmat_tools_props, 'digits_separator')
        wire_after_rename = getattr(scene.danmat_tools_props, 'wire_after_rename')
        hide_after_rename = getattr(scene.danmat_tools_props, 'hide_after_rename')
        
        if len(objects) <= 1:
            self.report({'WARNING'}, "Nothing to rename")
            
            return {'CANCELLED'}
        
        main_tools.rename()
        main_tools.swap_num_separator(objects, separator)

        if wire_after_rename:
            active_object.display_type = 'WIRE'

        if hide_after_rename:
            for obj in objects:
                obj.hide_set(True)

        # if getattr(scene.danmat_tools_props, 'use_alt_separator') == True:
            

        if event.alt:
            main_tools.set_wire_mode()
            bpy.ops.view3d.localview()

        # if event.alt:

        self.report({'INFO'}, "Bake Group Renamed")

        return {'FINISHED'}

#region BakeGroupSelect


class OBJECT_OT_BakeGroupSelect(bpy.types.Operator):
    """Select all objects in bake group
    ALT - select and isolate objects"""
    bl_label = "Select Bake Group"
    bl_idname = "object.bake_group_select"
    bl_options = {'UNDO'}
   
    def invoke(self, context, event):

        active_object = bpy.context.active_object
        objects = bpy.context.selected_objects
        scene = bpy.context.scene

        for obj in objects:
            main_tools.select_bake_group(obj)

        if event.alt:
            bpy.ops.view3d.localview()

        return {'FINISHED'}   

#region ManageUtils


classes_to_register = [
    OBJECT_OT_RenameSimple,
    OBJECT_OT_BakeGroupSelect,
]


def register():
    for cls in classes_to_register:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes_to_register):
        bpy.utils.unregister_class(cls)
