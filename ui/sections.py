"""Button groups drawn the same way in the N-panel and in the pie menu's bottom box."""

from ..core import updater
from ..core.preferences import get_prefs
from ..libs import main_tools
from ..modules.utilities import bools, detach, nodes
from ..modules.visual import nonmanifold, silhouette


def draw_bools(layout, context, columns=2):
    """Booleans + Attach (a light union). Alt: the active cuts every selected, Shift: proxy."""
    grid = layout.grid_flow(row_major=True, columns=columns, even_columns=True, align=True)
    for ident, label, _desc, icon, _n in bools.OPERATIONS:
        grid.operator(bools.OBJECT_OT_dnmt_bool.bl_idname, text=label, icon=icon).operation = ident
    bools.draw_attach(grid)


def _add_nodes(layout, kind):
    label, icon = next((k[1], k[3]) for k in nodes.KINDS if k[0] == kind)
    layout.operator(nodes.OBJECT_OT_dnmt_add_nodes.bl_idname, text=label, icon=icon).kind = kind


def draw_nodes_develop(layout, context):
    """The experimental node tools and the update of the file's groups (the Develop panel)."""
    _add_nodes(layout, 'SUPPORT')
    layout.operator(nodes.OBJECT_OT_dnmt_update_nodes.bl_idname, icon='FILE_REFRESH')


def draw_addon(layout):
    """The add-on itself: its version and the update from git."""
    layout.label(text=f"DNMTools {updater.current_version()}")
    layout.operator(updater.WM_OT_dnmt_update_addon.bl_idname, icon='IMPORT')


def draw_nodes(layout, context):
    """Radial Array, Distribute, Instance and Make Instance Real under them, Surface Insert."""
    col = layout.column(align=True)
    row = col.row(align=True)
    for kind in ('RADIAL', 'DISTRIBUTE', 'INSTANCE'):
        _add_nodes(row, kind)
    col.operator(nodes.OBJECT_OT_dnmt_instance_to_original.bl_idname, icon='MESH_DATA')
    _add_nodes(col, 'INSERT')


def draw_detach(layout, context):
    scene = context.scene
    detached = any(detach.is_detached(scene, o) for o in context.selected_objects)
    light = context.active_object is not None and detach.light_copy_of(context.active_object) is not None
    row = layout.row(align=True)
    row.operator(detach.OBJECT_OT_dnmt_detach.bl_idname, text="Attach Utilities" if detached else "Detach Utilities",
                 icon='LINKED' if detached else 'UNLINKED', depress=detached)
    row.operator(detach.OBJECT_OT_dnmt_light_move.bl_idname, text="Finish Light Move" if light else "Light Move",
                 icon='CHECKMARK' if light else 'GHOST_ENABLED', depress=light)
    prefs = get_prefs()
    if prefs is not None:
        layout.prop(prefs, "auto_light_move", toggle=True, icon='AUTO')


def draw_keep_visible(layout, context):
    """Toggle for the selection; pressed when every selected keeps visible."""
    objects = context.selected_objects
    kept = bool(objects) and all(main_tools.keeps_visible(o) for o in objects)
    layout.operator("object.dnmt_keep_visible", icon='HIDE_OFF' if kept else 'HIDE_ON', depress=kept)


def draw_visual(layout, context):
    """Silhouette and Non-Manifold edges with their colours."""
    col = layout.column(align=True)
    silhouette.draw_toggle(col, context)
    silhouette.draw_colors(col.row(align=True))
    nonmanifold.draw_ui(layout.column(), context)


def draw_pie_box(layout, context):
    """The pie's bottom box: everything that works on a selection, in columns side by side
    (wider than tall)."""
    box = layout.box()
    row = box.row()
    col = row.column()
    col.label(text="Booleans    Alt: active cuts, Shift: proxy", icon='MOD_BOOLEAN')
    draw_bools(col, context, columns=3)
    col = row.column()
    col.label(text="Nodes", icon='GEOMETRY_NODES')
    draw_nodes(col, context)
    col = row.column()
    col.label(text="Utilities", icon='MODIFIER')
    sub = col.column(align=True)
    draw_detach(sub, context)
    draw_keep_visible(sub, context)
