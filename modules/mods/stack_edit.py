"""Edit Stack: work on the mesh in the middle of the modifier stack.

- Edit Mesh Here: the modifiers up to the chosen one are applied to the object's mesh, the ones
  after it stay live. The state before is kept in a data-only copy of the object (custom property
  ``dnmt_stack_backup``); Restore Modifiers brings it back and drops the mesh edits. Levels nest.
- Marked edges: edges picked on the result of a modifier get a bevel right after it while the
  whole stack stays live. The edges are picked in Edit Mode on a temporary mesh; their places are
  kept in a small marks mesh, each in the space of the cutter whose surface it lies on, so the
  marks move with the cutter. "DNMT Edge Marks" finds the edges there and writes the bevel's
  attribute; the Bevel modifier is a normal DNMT bevel (same modal, same list).
- Seam: the same node takes every edge between a boolean cutter's faces and the rest.
"""

import bpy
from mathutils.bvhtree import BVHTree

from ..utilities import nodes
from . import bevel_data, bevel_view, pure

BACKUP = "dnmt_stack_backup"
HOST, AFTER, EDITED = "dnmt_marks_host", "dnmt_marks_after", "dnmt_marks_edited"     # on the temporary mesh object
SLOTS = 8                       # Cutter 1..8 of the node group
SPACE = "dnmt_space"            # point attribute of the marks mesh: 0 the object, k = Cutter k
KINDS = [('BEVEL', "Bevel", "Round bevel on the edges"),
         ('SUPPORT', "Support Loops", "Flat bevel (2 segments, profile 1): the shape stays, loops for Subdivision")]


# --- the mesh after a modifier ------------------------------------------------------------------

def stage_mesh(obj, index):
    """New mesh: the result of the modifiers 0..``index`` as the viewport shows them."""
    later = [(m, m.show_viewport) for m in list(obj.modifiers)[index + 1:]]
    try:
        for mod, _shown in later:
            mod.show_viewport = False
        depsgraph = bpy.context.evaluated_depsgraph_get()
        depsgraph.update()
        return bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph), preserve_all_data_layers=True, depsgraph=depsgraph)
    finally:
        for mod, shown in later:
            mod.show_viewport = shown


def chosen(obj, name=""):
    """The modifier by name, else the active one."""
    if obj is None or obj.type != 'MESH' or not obj.modifiers:
        return None
    return obj.modifiers.get(name) if name else obj.modifiers.active


def _index(obj, mod):
    return list(obj.modifiers).index(mod)


def _drop_mesh(mesh):
    if mesh is not None and mesh.users == 0:
        bpy.data.meshes.remove(mesh)


# --- Edit Mesh Here -------------------------------------------------------------------------------

def freeze(obj, index):
    """Apply the modifiers 0..``index``; returns the names of those that were off in the viewport
    (not in the mesh, they come back with Restore)."""
    mods = list(obj.modifiers)
    hidden = [m.name for m in mods[:index + 1] if not m.show_viewport]
    mesh = stage_mesh(obj, index)
    backup = obj.copy()                                 # shares the old mesh and an older backup
    backup.name = obj.name + " (stack)"
    for mod in list(backup.modifiers)[index + 1:]:
        backup.modifiers.remove(mod)
    for mod in mods[:index + 1]:
        obj.modifiers.remove(mod)
    left = set(bevel_data.bevel_mods(obj))              # weights already used up would join new bevels
    for attribute in [a.name for a in mesh.attributes if pure.is_bevel_attr(a.name) and a.name not in left]:
        mesh.attributes.remove(mesh.attributes[attribute])
    mesh.name = obj.data.name
    obj.data = mesh
    obj[BACKUP] = backup
    return hidden


def backup_of(obj):
    backup = obj.get(BACKUP) if obj is not None else None
    return backup if isinstance(backup, bpy.types.Object) else None


def restore(obj):
    """The mesh and modifiers from before the last Edit Mesh Here, under the present ones."""
    backup = backup_of(obj)
    if backup is None:
        return False
    shared = any(o is not obj and o.get(BACKUP) is backup for o in bpy.data.objects)     # a duplicate of the object
    old = obj.data
    obj.data = backup.data.copy() if shared else backup.data
    _drop_mesh(old)
    collection = bpy.context.scene.collection           # the copy operator needs it in the view layer
    collection.objects.link(backup)
    try:
        nodes._copy_modifiers(backup, obj, 0)
    finally:
        collection.objects.unlink(backup)
    older = backup_of(backup)
    if older is not None:
        obj[BACKUP] = older
    else:
        del obj[BACKUP]
    if not shared:
        bpy.data.objects.remove(backup)
    obj.update_tag()
    return True


# --- marks ------------------------------------------------------------------------------------------

def _cutters(obj, index):
    """Boolean cutters of the modifiers 0..``index``, the last one first."""
    found = []
    for mod in reversed(list(obj.modifiers)[:index + 1]):
        cutter = mod.object if mod.type == 'BOOLEAN' and mod.operand_type == 'OBJECT' and mod.show_viewport else None
        if cutter is not None and cutter not in found:
            found.append(cutter)
    return found[:SLOTS]


def _tolerance(obj):
    size = max(obj.bound_box[6][k] - obj.bound_box[0][k] for k in range(3))
    return max(size * 1e-4, 1e-6)


def _marks_mesh(obj, index, edges):
    """Data-only object with the marks. ``edges``: [(a, b)] in the object's space."""
    depsgraph = bpy.context.evaluated_depsgraph_get()
    limit = _tolerance(obj)
    surfaces = []
    for slot, cutter in enumerate(_cutters(obj, index), 1):
        to_cutter = cutter.matrix_world.inverted_safe() @ obj.matrix_world
        try:
            surfaces.append((slot, to_cutter, to_cutter.inverted_safe(), BVHTree.FromObject(cutter, depsgraph)))
        except (RuntimeError, ValueError):              # no faces
            continue

    def space_of(points):
        for slot, there, back, tree in surfaces:
            for point in points:
                hit = tree.find_nearest(there @ point)[0]
                if hit is None or (back @ hit - point).length > limit:
                    break
            else:
                return slot, there
        return 0, None

    points, spaces = [], []
    for a, b in edges:
        slot, there = space_of((a, b, (a + b) / 2))
        points += [there @ a, there @ b] if slot else [a, b]
        spaces += [slot, slot]
    mesh = bpy.data.meshes.new(obj.name + " Marks")
    mesh.from_pydata(points, [(k, k + 1) for k in range(0, len(points), 2)], [])
    mesh.attributes.new(SPACE, 'INT', 'POINT').data.foreach_set("value", spaces)
    return bpy.data.objects.new(mesh.name, mesh)


def _remove_marks_object(marks):
    if marks is not None and marks.users == 0:
        mesh = marks.data
        bpy.data.objects.remove(marks)
        _drop_mesh(mesh)


def _add_bevel(obj, index, kind):
    """Edge Marks + Bevel after modifier ``index``. Returns the marks modifier and the attribute."""
    name = bevel_data.new_attr_name()
    size = [s for s in ((obj.bound_box[6][k] - obj.bound_box[0][k]) for k in range(3)) if s > 1e-9]
    params = dict(bevel_data.DEFAULT_PARAMS, offset_type='OFFSET', width=0.02 * min(size, default=1.0), use_clamp_overlap=True)
    params.update({"segments": 2, "profile": 1.0} if kind == 'SUPPORT' else {"segments": 3})
    marks = nodes.add_modifier(obj, nodes.EDGE_MARKS)
    marks.name = "Marks " + str(pure.bevel_number(name))
    marks.show_expanded = False
    nodes.set_input(marks, "Attribute", name)
    nodes.set_input(marks, "Distance", _tolerance(obj))
    bevel = bevel_data.add_mod(obj, name, params)
    if kind == 'SUPPORT':
        bevel.miter_outer = 'MITER_SHARP'
    marks_name, bevel_name = marks.name, bevel.name
    obj.modifiers.move(obj.modifiers.find(marks_name), index + 1)
    obj.modifiers.move(obj.modifiers.find(bevel_name), index + 2)
    return obj.modifiers[marks_name], name


def mark_edges(obj, index, edges, kind='BEVEL', marks=None):
    """Bevel ``edges`` [(a, b)] of the stage after modifier ``index``; ``marks``: an Edge Marks
    modifier whose edges are replaced instead. Returns the bevel's attribute name."""
    carrier = _marks_mesh(obj, index, edges)
    old = None
    if marks is None:
        marks, name = _add_bevel(obj, index, kind)
    else:
        name = nodes.input_value(marks, "Attribute")
        old = nodes.input_value(marks, "Marks")
        nodes.set_input(marks, "Whole Seam", False)
    nodes.set_input(marks, "Marks", carrier)
    cutters = _cutters(obj, index)
    for k in range(SLOTS):
        nodes.set_input(marks, f"Cutter {k + 1}", cutters[k] if k < len(cutters) else None)
    _remove_marks_object(old)
    return name


def bevel_seam(obj, mod, kind='BEVEL'):
    """Bevel the whole seam of a Boolean modifier. Returns the bevel's attribute name."""
    cutter = mod.object
    marks, name = _add_bevel(obj, _index(obj, mod), kind)
    nodes.set_input(marks, "Whole Seam", True)
    nodes.set_input(marks, "Seam Cutter", cutter)
    return name


def marked_count(obj, name):
    """Edges the marks of bevel ``name`` find now."""
    marks = bevel_data.marks_mod(obj, name)
    if marks is None:
        return 0
    mesh = stage_mesh(obj, _index(obj, marks))
    attribute = mesh.attributes.get(name)
    count = sum(d.value > 0.5 for d in attribute.data) if attribute is not None else 0
    bpy.data.meshes.remove(mesh)
    return count


# --- picking the edges on a temporary mesh ----------------------------------------------------------

def session_host(obj):
    """The object whose edges are being picked on ``obj``, or None."""
    host = obj.get(HOST) if obj is not None else None
    return host if isinstance(host, bpy.types.Object) else None


def start_session(context, obj, mod):
    """Edit Mode on the mesh after ``mod``; an Edge Marks modifier: its edges are picked again."""
    from ..utilities import bools

    index = _index(obj, mod)
    edited = nodes.is_group(mod, nodes.EDGE_MARKS)
    mesh = stage_mesh(obj, index)
    flags = [False] * len(mesh.edges)
    if edited:
        attribute = mesh.attributes.get(nodes.input_value(mod, "Attribute"))
        if attribute is not None:
            flags = [d.value > 0.5 for d in attribute.data]
    for name in [a.name for a in mesh.attributes if pure.is_bevel_attr(a.name)]:
        mesh.attributes.remove(mesh.attributes[name])
    temp = bpy.data.objects.new("Pick Edges: " + obj.name, mesh)
    bools.link_like(temp, obj)
    temp.matrix_world = obj.matrix_world
    temp[HOST], temp[AFTER], temp[EDITED] = obj, mod.name, edited
    context.view_layer.update()
    for other in context.selected_objects:
        other.select_set(False)
    obj.hide_set(True)
    temp.select_set(True)
    context.view_layer.objects.active = temp
    points = {v for e, on in zip(mesh.edges, flags) if on for v in e.vertices}
    mesh.polygons.foreach_set("select", [False] * len(mesh.polygons))
    mesh.edges.foreach_set("select", flags)
    mesh.vertices.foreach_set("select", [k in points for k in range(len(mesh.vertices))])
    context.tool_settings.mesh_select_mode = (False, True, False)
    bpy.ops.object.mode_set(mode='EDIT')
    return temp


def end_session(context, temp):
    host = session_host(temp)
    if context.mode != 'OBJECT':
        bpy.ops.object.mode_set(mode='OBJECT')
    mesh = temp.data
    bpy.data.objects.remove(temp)
    _drop_mesh(mesh)
    if host.name in context.view_layer.objects:
        host.hide_set(False)
        host.select_set(True)
        context.view_layer.objects.active = host
    return host


# --- operators ------------------------------------------------------------------------------------------

def _set_width(context, name):
    """The bevel modal for the new bevel (a window is needed)."""
    bevel_view.invalidate()
    if not bpy.app.background and context.area is not None and context.area.type == 'VIEW_3D':
        bpy.ops.dnmt_mods.bevel('INVOKE_DEFAULT', target=name, edit_only=True)


class _StackOperator:
    bl_options = {'REGISTER', 'UNDO'}

    modifier: bpy.props.StringProperty(
        name="Modifier", description="Empty: the active modifier", default="", options={'SKIP_SAVE'})  # type: ignore

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return context.mode == 'OBJECT' and chosen(obj) is not None and session_host(obj) is None and obj.visible_get()


class DNMTMODS_OT_stack_pick(bpy.types.Operator):
    bl_idname = "dnmt_mods.stack_pick"
    bl_label = "Modifier"
    bl_description = "The tools below work on the mesh right after this modifier"
    bl_options = {'INTERNAL', 'UNDO'}

    modifier: bpy.props.StringProperty()  # type: ignore

    def execute(self, context):
        mod = chosen(context.active_object, self.modifier)
        if mod is None:
            return {'CANCELLED'}
        context.active_object.modifiers.active = mod
        return {'FINISHED'}


class DNMTMODS_OT_edit_mesh(_StackOperator, bpy.types.Operator):
    bl_idname = "dnmt_mods.edit_mesh_here"
    bl_label = "Edit Mesh Here"
    bl_description = ("Apply the modifiers up to and including this one and edit the mesh by hand; the modifiers after it "
                      "stay live. Restore Modifiers brings the applied ones back (the mesh edits are lost then)")

    def execute(self, context):
        obj = context.active_object
        mod = chosen(obj, self.modifier)
        if mod is None:
            return {'CANCELLED'}
        index = _index(obj, mod)
        hidden = freeze(obj, index)
        bevel_view.invalidate()
        text = f"{index + 1} modifier(s) applied, {len(obj.modifiers)} still live"
        self.report({'WARNING' if hidden else 'INFO'},
                    text + (f"; off in the viewport, not in the mesh: {', '.join(hidden)}" if hidden else ""))
        for other in context.selected_objects:
            other.select_set(other is obj)
        bpy.ops.object.mode_set(mode='EDIT')
        return {'FINISHED'}


class DNMTMODS_OT_stack_restore(bpy.types.Operator):
    bl_idname = "dnmt_mods.stack_restore"
    bl_label = "Restore Modifiers"
    bl_description = "Back to the mesh and modifiers from before the last Edit Mesh Here. The mesh edits made since are lost"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and backup_of(context.active_object) is not None

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(
            self, event, title="Restore Modifiers", message="The mesh edits made since Edit Mesh Here will be lost",
            confirm_text="Restore", icon='WARNING')

    def execute(self, context):
        if not restore(context.active_object):
            return {'CANCELLED'}
        bevel_view.invalidate()
        return {'FINISHED'}


class DNMTMODS_OT_marks_start(_StackOperator, bpy.types.Operator):
    bl_idname = "dnmt_mods.marks_start"
    bl_label = "Pick Edges"
    bl_description = ("Pick edges on the mesh this modifier makes, then press Bevel or Support Loops: the bevel goes right after "
                      "the modifier and nothing is applied. On a Marks modifier: change its edges")

    def execute(self, context):
        obj = context.active_object
        mod = chosen(obj, self.modifier)
        if mod is None:
            return {'CANCELLED'}
        start_session(context, obj, mod)
        self.report({'INFO'}, "Select edges, then Bevel / Support Loops (N-panel > Edit Stack, or the Bevel key)")
        return {'FINISHED'}


class DNMTMODS_OT_marks_finish(bpy.types.Operator):
    bl_idname = "dnmt_mods.marks_finish"
    bl_label = "Bevel Picked Edges"
    bl_description = "Bevel the selected edges right after the modifier, the stack stays live"
    bl_options = {'REGISTER', 'UNDO'}

    kind: bpy.props.EnumProperty(name="Type", items=KINDS, default='BEVEL')  # type: ignore

    @classmethod
    def poll(cls, context):
        return session_host(context.active_object) is not None

    def execute(self, context):
        temp = context.active_object
        host = session_host(temp)
        was_edit = context.mode == 'EDIT_MESH'
        if was_edit:
            bpy.ops.object.mode_set(mode='OBJECT')
        mesh = temp.data
        edges = [tuple(mesh.vertices[v].co.copy() for v in e.vertices) for e in mesh.edges if e.select]
        mod = host.modifiers.get(temp[AFTER])
        if not edges or mod is None:
            if was_edit:
                bpy.ops.object.mode_set(mode='EDIT')
            self.report({'WARNING'}, "Select edges first" if mod is not None else f"Modifier {temp[AFTER]} is gone: press Cancel")
            return {'CANCELLED'}
        edited = bool(temp[EDITED])
        index = _index(host, mod) - (1 if edited else 0)
        end_session(context, temp)
        name = mark_edges(host, index, edges, self.kind, host.modifiers[mod.name] if edited else None)
        self.report({'INFO'}, f"{pure.display_name(name)}: {len(edges)} edge(s)")
        _set_width(context, name)
        return {'FINISHED'}


class DNMTMODS_OT_marks_cancel(bpy.types.Operator):
    bl_idname = "dnmt_mods.marks_cancel"
    bl_label = "Cancel"
    bl_description = "Leave without changes"
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return session_host(context.active_object) is not None

    def execute(self, context):
        end_session(context, context.active_object)
        return {'FINISHED'}


class DNMTMODS_OT_seam(_StackOperator, bpy.types.Operator):
    bl_idname = "dnmt_mods.seam_bevel"
    bl_label = "Bevel the Seam"
    bl_description = ("Bevel every edge where this Boolean's cutter meets the surface. The seam is found again after any "
                      "change of the cutter")

    kind: bpy.props.EnumProperty(name="Type", items=KINDS, default='BEVEL')  # type: ignore

    @classmethod
    def poll(cls, context):
        if not super().poll(context):
            return False
        mod = chosen(context.active_object)
        return mod.type == 'BOOLEAN' and mod.operand_type == 'OBJECT' and mod.object is not None

    def execute(self, context):
        obj = context.active_object
        mod = chosen(obj, self.modifier)
        if mod is None or mod.type != 'BOOLEAN' or mod.object is None:
            return {'CANCELLED'}
        name = bevel_seam(obj, mod, self.kind)
        self.report({'INFO'}, f"{pure.display_name(name)}: {marked_count(obj, name)} seam edge(s)")
        _set_width(context, name)
        return {'FINISHED'}


def draw(layout, context):
    obj = context.active_object
    host = session_host(obj)
    if host is not None:
        layout.label(text=f"Pick edges of {host.name}", icon='EDGESEL')
        row = layout.row(align=True)
        row.scale_y = 1.3
        for kind, label, _desc in KINDS:
            row.operator(DNMTMODS_OT_marks_finish.bl_idname, text=label).kind = kind
        layout.operator(DNMTMODS_OT_marks_cancel.bl_idname, icon='X')
        return
    if obj is None or obj.type != 'MESH':
        layout.label(text="Select a mesh object", icon='INFO')
        return
    if obj.modifiers:
        layout.label(text="Work after the modifier:")
        col = layout.column(align=True)
        active = obj.modifiers.active
        for mod in obj.modifiers:
            col.operator(DNMTMODS_OT_stack_pick.bl_idname, text=mod.name, depress=mod == active).modifier = mod.name
        col = layout.column(align=True)
        marks = active is not None and nodes.is_group(active, nodes.EDGE_MARKS)
        col.operator(DNMTMODS_OT_marks_start.bl_idname, text="Change Picked Edges" if marks else "Pick Edges", icon='EDGESEL')
        row = col.row(align=True)
        for kind, label, _desc in KINDS:
            row.operator(DNMTMODS_OT_seam.bl_idname, text="Seam " + label).kind = kind
        layout.operator(DNMTMODS_OT_edit_mesh.bl_idname, icon='EDITMODE_HLT')
    else:
        layout.label(text="No modifiers", icon='INFO')
    if backup_of(obj) is not None:
        layout.operator(DNMTMODS_OT_stack_restore.bl_idname, icon='LOOP_BACK')


CLASSES = (DNMTMODS_OT_stack_pick, DNMTMODS_OT_edit_mesh, DNMTMODS_OT_stack_restore, DNMTMODS_OT_marks_start,
           DNMTMODS_OT_marks_finish, DNMTMODS_OT_marks_cancel, DNMTMODS_OT_seam)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
