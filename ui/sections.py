"""Button groups drawn the same way in the N-panel and in the pie menu's bottom box."""

from ..modules.utilities import bools, detach, nodes


def draw_bools(layout, context, columns=2):
    """Booleans + Attach (a light union). Alt: the active cuts every selected, Shift: proxy."""
    grid = layout.grid_flow(row_major=True, columns=columns, even_columns=True, align=True)
    for ident, label, _desc, icon, _n in bools.OPERATIONS:
        grid.operator(bools.OBJECT_OT_dnmt_bool.bl_idname, text=label, icon=icon).operation = ident
    bools.draw_attach(grid)


def draw_nodes(layout, context, update=True):
    """Radial Array, Instance and back from an instance."""
    col = layout.column(align=True)
    row = col.row(align=True)
    for kind in ('RADIAL', 'DISTRIBUTE', 'INSTANCE'):
        label, icon = next((k[1], k[3]) for k in nodes.KINDS if k[0] == kind)
        row.operator(nodes.OBJECT_OT_dnmt_add_nodes.bl_idname, text=label, icon=icon).kind = kind
    col.operator(nodes.OBJECT_OT_dnmt_instance_to_original.bl_idname, icon='MESH_DATA')
    if update:                                          # the N-panel only, not the pie
        col.operator(nodes.OBJECT_OT_dnmt_update_nodes.bl_idname, icon='FILE_REFRESH')


def draw_detach(layout, context):
    scene = context.scene
    detached = any(detach.is_detached(scene, o) for o in context.selected_objects)
    light = context.active_object is not None and detach.light_copy_of(context.active_object) is not None
    row = layout.row(align=True)
    row.operator(detach.OBJECT_OT_dnmt_detach.bl_idname, text="Attach Utilities" if detached else "Detach Utilities",
                 icon='LINKED' if detached else 'UNLINKED', depress=detached)
    row.operator(detach.OBJECT_OT_dnmt_light_move.bl_idname, text="Finish Light Move" if light else "Light Move",
                 icon='CHECKMARK' if light else 'GHOST_ENABLED', depress=light)


def draw_pie_box(layout, context):
    """The pie's bottom box: everything that works on a selection, grouped."""
    box = layout.box()
    col = box.column()
    col.label(text="Booleans    Alt: active cuts, Shift: proxy", icon='MOD_BOOLEAN')
    draw_bools(col, context, columns=3)
    col.separator()
    col.label(text="Nodes", icon='GEOMETRY_NODES')
    draw_nodes(col, context, update=False)
    col.separator()
    draw_detach(col, context)
