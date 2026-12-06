"""Bevel housekeeping: delete, take edges out, select edges, clean up."""

import bmesh
import bpy

from . import bevel_data, bevel_modal, bevel_view, pure


class DNMTMODS_OT_bevel_delete(bpy.types.Operator):
    bl_idname = "dnmt_mods.bevel_delete"
    bl_label = "Delete Bevel"
    bl_description = "Remove the bevel from the selected objects (modifier and edge attribute). Shift: from every object"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(options={"HIDDEN"})
    everywhere: bpy.props.BoolProperty(name="Every Object", default=False, options={"SKIP_SAVE"})

    def invoke(self, context, event):
        self.everywhere = event.shift
        return self.execute(context)

    def execute(self, context):
        if self.everywhere or not context.selected_objects:
            count = bevel_data.remove_bevel(context.scene, self.name)
        else:
            count = sum(bool(bevel_data.remove_from_object(o, self.name)) for o in context.selected_objects
                        if o.type == "MESH")
        bevel_view.invalidate()
        self.report({"INFO"}, f"{pure.display_name(self.name)} removed from {count} object(s)")
        return {"FINISHED"}


class DNMTMODS_OT_bevel_unassign(bpy.types.Operator):
    bl_idname = "dnmt_mods.bevel_unassign"
    bl_label = "Remove Edges"
    bl_description = (
        "Take the selected edges out of every bevel. A bevel left without edges on an "
        "object is removed from it"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH"

    def execute(self, context):
        count = bevel_data.unassign_selected(bevel_modal.edit_objects(context))
        bevel_view.invalidate()
        self.report({"INFO"}, f"{count} edge(s) taken out of bevels")
        return {"FINISHED"}


class DNMTMODS_OT_bevel_select(bpy.types.Operator):
    bl_idname = "dnmt_mods.bevel_select"
    bl_label = "Select Bevel Edges"
    bl_description = "Select the edges of this bevel on the objects in Edit Mode (Shift: add to selection)"
    bl_options = {"REGISTER", "UNDO"}

    name: bpy.props.StringProperty(options={"HIDDEN"})
    extend: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE"})

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH"

    def invoke(self, context, event):
        self.extend = event.shift
        return self.execute(context)

    def execute(self, context):
        total = 0
        vertex_bevel = False
        for obj in bevel_modal.edit_objects(context):
            items = bevel_data.membership(obj, [self.name]).get(self.name, set())
            on_points = bevel_data.domain_of(obj, self.name) == "POINT"
            vertex_bevel = vertex_bevel or (on_points and bool(items))
            bm = bmesh.from_edit_mesh(obj.data)
            elements = bm.verts if on_points else bm.edges
            elements.ensure_lookup_table()
            if not self.extend:
                for face in bm.faces:
                    face.select = False
                for edge in bm.edges:
                    edge.select = False
                for vert in bm.verts:
                    vert.select = False
            for index in items:
                elements[index].select = True
            bm.select_flush_mode()
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
            total += len(items)
        if total:
            if vertex_bevel:
                context.tool_settings.mesh_select_mode = (True, False, False)
            elif "EDGE" not in context.tool_settings.mesh_select_mode[:]:
                context.tool_settings.mesh_select_mode = (False, True, False)
        return {"FINISHED"}


class DNMTMODS_OT_bevel_cleanup(bpy.types.Operator):
    bl_idname = "dnmt_mods.bevel_cleanup"
    bl_label = "Clean Up"
    bl_description = "Remove bevel attributes that no modifier uses and bevel modifiers that have no edges"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        attrs, mods = bevel_data.cleanup(context.scene)
        bevel_view.invalidate()
        self.report({"INFO"}, f"Removed {attrs} attribute(s), {mods} modifier(s)")
        return {"FINISHED"}


def edge_menu(self, context):
    self.layout.separator()
    self.layout.operator(bevel_modal.DNMTMODS_OT_bevel.bl_idname, text="DNMT Bevel", icon="MOD_BEVEL")
    self.layout.operator(DNMTMODS_OT_bevel_unassign.bl_idname, text="DNMT Bevel: Remove Edges")


CLASSES = (
    DNMTMODS_OT_bevel_delete,
    DNMTMODS_OT_bevel_unassign,
    DNMTMODS_OT_bevel_select,
    DNMTMODS_OT_bevel_cleanup,
)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_edit_mesh_edges.append(edge_menu)
    bpy.types.VIEW3D_MT_edit_mesh_context_menu.append(edge_menu)


def unregister():
    bpy.types.VIEW3D_MT_edit_mesh_context_menu.remove(edge_menu)
    bpy.types.VIEW3D_MT_edit_mesh_edges.remove(edge_menu)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
