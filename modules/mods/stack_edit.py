"""Bevels in the middle of the modifier stack (the Develop panel, unfinished).

- Marked edges: edges picked on the result of a modifier get a bevel right after it while the
  whole stack stays live. The edges are picked in Edit Mode on a temporary mesh; their places are
  kept in a small marks mesh, each in the space of the cutter whose surface it lies on, so the
  marks move with the cutter. "DNMT Edge Marks" finds the edges there and writes the bevel's
  attribute; the Bevel modifier is a normal DNMT bevel (same modal, same list).
- Seam: the same node takes every edge between a boolean cutter's faces and the rest.

Edit Mesh is an add-on of its own (DNMT Edit Mesh; Modifier List has one too). Here its marker is
only recognised: the modifiers above it are baked into the mesh, no bevel may go among them.
"""

import bpy
from mathutils.bvhtree import BVHTree

from ..utilities import nodes
from . import bevel_data, bevel_view, pure

EDIT_MESH = "Edit Mesh"         # node group of the marker
HOST, AFTER, EDITED = "dnmt_marks_host", "dnmt_marks_after", "dnmt_marks_edited"     # on the temporary mesh object
SLOTS = 8                       # Cutter 1..8 of the node group
SPACE = "dnmt_space"            # point attribute of the marks mesh: 0 the object, k = Cutter k
KINDS = [('BEVEL', "Bevel", "Round bevel on the edges"),
         ('SUPPORT', "Support Loops", "Flat bevel (2 segments, profile 1): the shape stays, loops for Subdivision")]


# --- the mesh after a modifier ------------------------------------------------------------------

# Built-in flags by the domain they belong to. Geometry Nodes (Mesh to Curve to Mesh and the like) can leave
# one on another domain: writing the edge selection of such a mesh crashes Blender 5.1 / 5.2.
FLAGS = (".select_vert", ".select_edge", ".select_poly", ".hide_vert", ".hide_edge", ".hide_poly")
DOMAINS = {"sharp_edge": 'EDGE', "sharp_face": 'FACE'}


def _clean_flags(mesh):
    """A result for editing: nothing selected or hidden, no built-in flag on a wrong domain."""
    for name in [a.name for a in mesh.attributes if a.name in FLAGS or DOMAINS.get(a.name, a.domain) != a.domain]:
        mesh.attributes.remove(mesh.attributes[name])
    return mesh


def stage_mesh(obj, index):
    """New mesh: the result of the modifiers 0..``index`` as the viewport shows them."""
    later = [(m, m.show_viewport) for m in list(obj.modifiers)[index + 1:]]
    try:
        for mod, _shown in later:
            mod.show_viewport = False
        depsgraph = bpy.context.evaluated_depsgraph_get()
        depsgraph.update()
        return _clean_flags(bpy.data.meshes.new_from_object(
            obj.evaluated_get(depsgraph), preserve_all_data_layers=True, depsgraph=depsgraph))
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


# --- Edit Mesh ----------------------------------------------------------------------------------------

def is_edit_mesh(mod):
    return nodes.is_group(mod, EDIT_MESH)


def frozen_count(obj):
    """Modifiers from the top of the list down to the last Edit Mesh, it included: not in play."""
    return max((k + 1 for k, m in enumerate(obj.modifiers) if is_edit_mesh(m)), default=0)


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
    """The bevel modal for the new bevel, in the largest viewport of the window (the button can be in the
    Properties editor), once this operator is over."""
    bevel_view.invalidate()
    window, screen = context.window, context.screen
    if bpy.app.background or window is None:
        return
    area = context.area
    if area is None or area.type != 'VIEW_3D':
        area = max((a for a in screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height, default=None)
    region = next((r for r in area.regions if r.type == 'WINDOW'), None) if area is not None else None
    if region is not None:
        obj_name = context.active_object.name
        bevel_view._defer(lambda: bevel_view.open_bevel(obj_name, name, window, area, region, screen))


class _StackOperator:
    bl_options = {'REGISTER', 'UNDO'}

    modifier: bpy.props.StringProperty(
        name="Modifier", description="Empty: the active modifier", default="", options={'SKIP_SAVE'})  # type: ignore

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        if context.mode != 'OBJECT' or chosen(obj) is None or session_host(obj) is not None or not obj.visible_get():
            return False
        if _index(obj, chosen(obj)) < frozen_count(obj) - 1:
            cls.poll_message_set("This modifier is baked into the mesh by the Edit Mesh below it")
            return False
        return True

    def baked(self, obj, mod):
        """The modifier named by the call (not only the active one) is above an Edit Mesh."""
        if _index(obj, mod) >= frozen_count(obj) - 1:
            return False
        self.report({'WARNING'}, f"{mod.name} is already baked by the Edit Mesh below it")
        return True


class DNMTMODS_OT_marks_start(_StackOperator, bpy.types.Operator):
    bl_idname = "dnmt_mods.marks_start"
    bl_label = "Pick Edges"
    bl_description = ("Pick edges on the mesh this modifier makes, then press Bevel or Support Loops: the bevel goes right after "
                      "the modifier and nothing is applied. On a Marks modifier: change its edges")

    def execute(self, context):
        obj = context.active_object
        mod = chosen(obj, self.modifier)
        if mod is None or self.baked(obj, mod):
            return {'CANCELLED'}
        start_session(context, obj, mod)
        self.report({'INFO'}, "Select edges, then Bevel / Support Loops (right click, the buttons, or the Bevel key)")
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
        if mod is None or mod.type != 'BOOLEAN' or mod.object is None or self.baked(obj, mod):
            return {'CANCELLED'}
        name = bevel_seam(obj, mod, self.kind)
        self.report({'INFO'}, f"{pure.display_name(name)}: {marked_count(obj, name)} seam edge(s)")
        _set_width(context, name)
        return {'FINISHED'}


def draw_picking(layout):
    row = layout.row(align=True)
    for kind, label, _desc in KINDS:
        row.operator(DNMTMODS_OT_marks_finish.bl_idname, text=label).kind = kind
    row.operator(DNMTMODS_OT_marks_cancel.bl_idname, text="", icon='X')


def draw_develop(layout, context):
    """Unfinished tools for the active modifier (the Develop panel)."""
    obj = context.active_object
    if session_host(obj) is not None:
        draw_picking(layout)
        return
    active = chosen(obj)
    if active is None:
        layout.label(text="Select a mesh with modifiers", icon='INFO')
        return
    layout.label(text=f"After {active.name}", icon='MODIFIER')
    col = layout.column(align=True)
    marks = nodes.is_group(active, nodes.EDGE_MARKS)
    col.operator(DNMTMODS_OT_marks_start.bl_idname, text="Change Edges" if marks else "Pick Edges", icon='EDGESEL')
    row = col.row(align=True)
    for kind, label, _desc in KINDS:
        row.operator(DNMTMODS_OT_seam.bl_idname, text="Seam " + label).kind = kind


CLASSES = (DNMTMODS_OT_marks_start, DNMTMODS_OT_marks_finish, DNMTMODS_OT_marks_cancel, DNMTMODS_OT_seam)

def edges_menu(self, context):
    """Right click while picking edges."""
    if session_host(context.active_object) is None:
        return
    layout = self.layout
    for kind, label, _desc in KINDS:
        layout.operator(DNMTMODS_OT_marks_finish.bl_idname, text=label + " after the modifier", icon='MOD_BEVEL').kind = kind
    layout.operator(DNMTMODS_OT_marks_cancel.bl_idname, text="Cancel Picking", icon='X')
    layout.separator()


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_edit_mesh_context_menu.prepend(edges_menu)


def unregister():
    bpy.types.VIEW3D_MT_edit_mesh_context_menu.remove(edges_menu)
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
