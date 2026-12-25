"""N-panel: Bevels and Print Offset."""

import bpy

from . import bevel_data, bevel_modal, bevel_ops, bevel_view, print_offset, pure, stack_edit

CATEGORY = "DNMT"


def category():
    """N-panel tab of the host add-on (DNMTools prefs), else the default."""
    try:
        from ...ui.panels import get_panel_category

        return get_panel_category()
    except Exception:
        return CATEGORY


class _Panel:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_options = {"DEFAULT_CLOSED"}


class DNMTMODS_PT_bevels(_Panel, bpy.types.Panel):
    bl_idname = "DNMTMODS_PT_bevels"
    bl_label = "Bevels"

    def draw(self, context):
        layout = self.layout
        s = context.scene.dnmt_mods
        col = layout.column(align=True)
        row = col.row(align=True)
        row.scale_y = 1.3
        row.operator(bevel_modal.DNMTMODS_OT_bevel.bl_idname, icon="MOD_BEVEL")
        row = col.row(align=True)
        row.operator(bevel_ops.DNMTMODS_OT_bevel_unassign.bl_idname, icon="REMOVE")
        row.operator(bevel_ops.DNMTMODS_OT_bevel_cleanup.bl_idname, icon="BRUSH_DATA")
        row = layout.row(align=True)
        row.prop(s, "show_dots", toggle=True, icon="DOT")
        row.prop(s, "auto_smooth", toggle=True, icon="MOD_SMOOTH")
        row = layout.row(align=True)
        row.active = s.show_dots
        row.prop(s, "dots_placement", expand=True)

        objects = bevel_view.target_objects(context)
        names = []
        for obj in objects:
            for name in bevel_data.bevel_mods(obj):
                if name not in names:
                    names.append(name)
        if not names:
            layout.label(text="No bevels on the selection", icon="INFO")
            return
        names.sort(key=pure.bevel_number)
        unit = context.scene.unit_settings
        edit = context.mode == "EDIT_MESH"
        box = layout.box()
        col = box.column(align=True)
        for name in names:
            group = bevel_data.group_objects(context.scene, name)
            mod = next((bevel_data.find_mod(o, name) for o in group), None)
            row = col.row(align=True)
            op = row.operator(bevel_modal.DNMTMODS_OT_bevel.bl_idname, text="", icon="GREASEPENCIL")
            op.target = name
            op.edit_only = True
            if mod is not None:
                if mod.offset_type == "PERCENT":
                    width = f"{mod.width:.1f}%"
                else:
                    width = pure.format_length(mod.width, unit.system, unit.length_unit, unit.scale_length, 3)
                text = f"{pure.display_name(name)}   {width} · {mod.segments} seg · {len(group)} obj"
            else:
                text = pure.display_name(name)
            row.label(text=text)
            if edit:
                op = row.operator(bevel_ops.DNMTMODS_OT_bevel_select.bl_idname, text="", icon="RESTRICT_SELECT_OFF")
                op.name = name
            op = row.operator(bevel_ops.DNMTMODS_OT_bevel_delete.bl_idname, text="", icon="X")
            op.name = name


class DNMTMODS_PT_print_offset(_Panel, bpy.types.Panel):
    bl_idname = "DNMTMODS_PT_print_offset"
    bl_label = "Print Offset"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        s = scene.dnmt_mods
        row = layout.row(align=True)
        row.operator(print_offset.DNMTMODS_OT_print_add.bl_idname, icon="ADD")
        row.operator(print_offset.DNMTMODS_OT_print_remove.bl_idname, icon="REMOVE")
        layout.row().prop(s, "print_scope", expand=True)
        row = layout.row(align=True)
        row.prop(s, "print_offset", text="Global")

        items = list(s.print_groups)
        if not items:
            layout.label(text="No print-offset in scope", icon="INFO")
            return
        single = len(items) == 1 and pure.same_value(items[0].value, s.print_offset)
        if single:
            layout.label(text=f"{items[0].count} object(s) at the global value", icon="CHECKMARK")
            return
        row.operator(print_offset.DNMTMODS_OT_print_apply_global.bl_idname, text="", icon="FILE_REFRESH")

        layout.label(text=f"{len(items)} value(s)")
        objects = print_offset.scope_objects(scene, context.view_layer)
        box = layout.box()
        col = box.column(align=True)
        for item in items:
            row = col.row(align=True)
            row.prop(item, "expanded", text="", icon="DOWNARROW_HLT" if item.expanded else "RIGHTARROW", emboss=False)
            row.prop(item, "value", text="")
            row.prop(item, "name", text="", placeholder="name")
            row.label(text=f"{item.count} obj")
            op = row.operator(print_offset.DNMTMODS_OT_print_select.bl_idname, text="", icon="RESTRICT_SELECT_OFF")
            op.value = item.value
            if len(items) > 1:
                op = row.operator(print_offset.DNMTMODS_OT_print_merge.bl_idname, text="", icon="FORWARD")
                op.value = item.value
            if item.expanded:
                sub = col.column(align=True)
                for obj in objects:
                    mod = print_offset.get_mod(obj)
                    if mod is None or not pure.same_value(mod.thickness, item.value):
                        continue
                    line = sub.row(align=True)
                    line.label(text="", icon="BLANK1")
                    line.label(text=obj.name, icon="OBJECT_DATA")
                    line.prop(mod, "thickness", text="")
                col.separator()


class DNMTMODS_PT_picking(_Panel, bpy.types.Panel):
    """Only while edges are being picked (stack_edit.py)."""
    bl_idname = "DNMTMODS_PT_picking"
    bl_label = "Pick Edges"
    bl_options = set()
    bl_order = -1

    @classmethod
    def poll(cls, context):
        return stack_edit.session_host(context.active_object) is not None

    def draw(self, context):
        stack_edit.draw(self.layout, context)


CLASSES = (DNMTMODS_PT_bevels, DNMTMODS_PT_picking, DNMTMODS_PT_print_offset)


def register():
    tab = category()
    for cls in CLASSES:
        cls.bl_category = tab
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
