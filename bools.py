"""Boolean utilities for many objects at once.

Default: the selected objects cut the active one. Alt: the active cuts every selected.
Shift: through a proxy - a linked duplicate of the cutter (shared mesh) is used by the
modifier and parented to the original, which stays a normal object (a screw, a pin).

Operations: Difference / Union / Intersect / Slice (Difference on the host + a copy of the
host with Intersect) / Panel (Geometry Nodes on the host: inside the cutter the surface goes
in or out by a depth, the floor follows the surface).

Everything shown in the redo panel (F9): operation, Alt / Shift switches, print offset.
"""

import bpy

from . import main_tools
from .preferences import get_prefs

PANEL_GROUP = "DNMT Panel"
PROXY_SUFFIX = "_proxy"
SLICE_SUFFIX = "_slice"
PREFIXES = dict(main_tools.BOOLEAN_PREFIXES, SLICE="D_", PANEL="P_")

OPERATIONS = [
    ('DIFFERENCE', "Difference", "Cut the cutter out of the host", 'SELECT_SUBTRACT', 0),
    ('UNION', "Union", "Add the cutter to the host", 'SELECT_EXTEND', 1),
    ('INTERSECT', "Intersect", "Keep only the common part", 'SELECT_INTERSECT', 2),
    ('SLICE', "Slice", "Cut out of the host and keep the cut part as a separate object", 'SELECT_DIFFERENCE', 3),
    ('PANEL', "Panel", "Recess (or raise) the host surface inside the cutter", 'MOD_SOLIDIFY', 4),
]


# --- helpers ------------------------------------------------------------------------------

def base_name(name):
    name = main_tools.strip_boolean_prefix(name)
    for prefix in PREFIXES.values():
        if name.startswith(prefix):
            name = name[len(prefix):]
    return name


def parent_keep(child, parent):
    """Parent ``child`` to ``parent`` (or clear it with None) keeping the world transform."""
    world = child.matrix_world.copy()
    child.parent = parent
    if parent is not None:
        child.matrix_parent_inverse = parent.matrix_world.inverted()
    else:
        child.matrix_parent_inverse.identity()
    child.matrix_world = world


def link_like(obj, like):
    """Link ``obj`` to the collections of ``like`` (scene collection as a fallback)."""
    collections = list(like.users_collection) or [bpy.context.scene.collection]
    for col in collections:
        if obj.name not in col.objects:
            col.objects.link(obj)


def apply_utility_display(obj, mode=None):
    """Show a utility the way prefs say: WIRE / BOUNDS / HIDDEN (wire and hidden)."""
    if mode is None:
        prefs = get_prefs()
        mode = prefs.utility_display if prefs is not None else 'WIRE'
    obj.display_type = 'BOUNDS' if mode == 'BOUNDS' else 'WIRE'
    obj.hide_render = True
    obj.visible_shadow = False
    try:
        obj.hide_set(mode == 'HIDDEN')
    except RuntimeError:          # not in the view layer
        pass


def make_proxy(original):
    proxy = original.copy()        # shares the mesh: an instance of the original
    proxy.name = base_name(original.name) + PROXY_SUFFIX
    for key in [k for k in proxy.keys()]:
        del proxy[key]
    proxy["dnmt_proxy"] = True
    link_like(proxy, original)
    proxy.matrix_world = original.matrix_world.copy()
    parent_keep(proxy, original)
    return proxy


def set_gn_input(mod, name, value):
    """Set a Geometry Nodes modifier input by its interface name (Blender 5.2+ and older)."""
    for item in mod.node_group.interface.items_tree:
        if getattr(item, "in_out", None) == 'INPUT' and item.name == name:
            inputs = getattr(getattr(mod, "properties", None), "inputs", None)
            if inputs is not None:
                getattr(inputs, item.identifier).value = value
            else:
                mod[item.identifier] = value
            return True
    return False


def panel_node_group():
    """Node group of the panel: host - (cutter - inset host), or host + (cutter & outset host)."""
    group = bpy.data.node_groups.get(PANEL_GROUP)
    if group is not None and group.bl_idname == 'GeometryNodeTree':
        return group
    group = bpy.data.node_groups.new(PANEL_GROUP, 'GeometryNodeTree')
    face = group.interface
    face.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    face.new_socket("Cutter", in_out='INPUT', socket_type='NodeSocketObject')
    depth = face.new_socket("Depth", in_out='INPUT', socket_type='NodeSocketFloat')
    depth.default_value, depth.min_value = 0.02, 0.0
    depth.subtype = 'DISTANCE'
    face.new_socket("Raise", in_out='INPUT', socket_type='NodeSocketBool')
    face.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')

    nodes, links = group.nodes, group.links
    gin, gout = nodes.new('NodeGroupInput'), nodes.new('NodeGroupOutput')
    info = nodes.new('GeometryNodeObjectInfo')
    info.transform_space = 'RELATIVE'
    normal = nodes.new('GeometryNodeInputNormal')
    # even thickness: offset / mean cos(point normal, face normal) over the point's corners
    point_n = nodes.new('GeometryNodeFieldOnDomain')
    point_n.domain, point_n.data_type = 'POINT', 'FLOAT_VECTOR'
    face_n = nodes.new('GeometryNodeFieldOnDomain')
    face_n.domain, face_n.data_type = 'FACE', 'FLOAT_VECTOR'
    dot = nodes.new('ShaderNodeVectorMath')
    dot.operation = 'DOT_PRODUCT'
    on_corner = nodes.new('GeometryNodeFieldOnDomain')
    on_corner.domain, on_corner.data_type = 'CORNER', 'FLOAT'
    on_point = nodes.new('GeometryNodeFieldOnDomain')
    on_point.domain, on_point.data_type = 'POINT', 'FLOAT'
    clamp = nodes.new('ShaderNodeMath')
    clamp.operation = 'MAXIMUM'
    clamp.inputs[1].default_value = 0.2
    divide = nodes.new('ShaderNodeMath')
    divide.operation = 'DIVIDE'
    sign = nodes.new('GeometryNodeSwitch')
    sign.input_type = 'FLOAT'
    sign.inputs[1].default_value, sign.inputs[2].default_value = -1.0, 1.0
    mul = nodes.new('ShaderNodeMath')
    mul.operation = 'MULTIPLY'
    scale = nodes.new('ShaderNodeVectorMath')
    scale.operation = 'SCALE'
    shifted = nodes.new('GeometryNodeSetPosition')
    cut_in = nodes.new('GeometryNodeMeshBoolean')       # cutter - inset host
    cut_in.operation = 'DIFFERENCE'
    cut_out = nodes.new('GeometryNodeMeshBoolean')      # cutter & outset host
    cut_out.operation = 'INTERSECT'
    result = nodes.new('GeometryNodeMeshBoolean')       # host -/+ tool
    result.operation = 'DIFFERENCE'
    result_add = nodes.new('GeometryNodeMeshBoolean')
    result_add.operation = 'UNION'
    final = nodes.new('GeometryNodeSwitch')
    final.input_type = 'GEOMETRY'

    links.new(gin.outputs[1], info.inputs['Object'])
    links.new(gin.outputs[3], sign.inputs[0])
    links.new(sign.outputs[0], mul.inputs[0])
    links.new(gin.outputs[2], mul.inputs[1])
    links.new(normal.outputs['Normal'], point_n.inputs[0])
    links.new(normal.outputs['Normal'], face_n.inputs[0])
    links.new(point_n.outputs[0], dot.inputs[0])
    links.new(face_n.outputs[0], dot.inputs[1])
    links.new(dot.outputs['Value'], on_corner.inputs[0])
    links.new(on_corner.outputs[0], on_point.inputs[0])
    links.new(on_point.outputs[0], clamp.inputs[0])
    links.new(mul.outputs[0], divide.inputs[0])
    links.new(clamp.outputs[0], divide.inputs[1])
    links.new(point_n.outputs[0], scale.inputs[0])
    links.new(divide.outputs[0], scale.inputs['Scale'])
    links.new(gin.outputs[0], shifted.inputs['Geometry'])
    links.new(scale.outputs[0], shifted.inputs['Offset'])
    # subtract: cutter - inset host
    links.new(info.outputs['Geometry'], cut_in.inputs['Mesh 1'])
    links.new(shifted.outputs[0], cut_in.inputs['Mesh 2'])
    # raise: cutter & outset host
    links.new(info.outputs['Geometry'], cut_out.inputs['Mesh 2'])
    links.new(shifted.outputs[0], cut_out.inputs['Mesh 2'])
    links.new(gin.outputs[0], result.inputs['Mesh 1'])
    links.new(cut_in.outputs[0], result.inputs['Mesh 2'])
    links.new(gin.outputs[0], result_add.inputs['Mesh 2'])
    links.new(cut_out.outputs[0], result_add.inputs['Mesh 2'])
    links.new(gin.outputs[3], final.inputs[0])
    links.new(result.outputs[0], final.inputs[1])
    links.new(result_add.outputs[0], final.inputs[2])
    links.new(final.outputs[0], gout.inputs[0])
    for i, node in enumerate((gin, info, normal, point_n, face_n, dot, on_corner, on_point, clamp, sign, mul, divide, scale, shifted, cut_in, cut_out, result, result_add, final, gout)):
        node.location = (i * 200, 0)
    return group


def add_modifier(host, cutter, operation, name, solver, depth=0.02, raise_=False):
    if operation == 'PANEL':
        mod = host.modifiers.new(name, 'NODES')
        mod.node_group = panel_node_group()
        set_gn_input(mod, "Cutter", cutter)
        set_gn_input(mod, "Depth", depth)
        set_gn_input(mod, "Raise", raise_)
    else:
        mod = host.modifiers.new(name, 'BOOLEAN')
        mod.operation = 'DIFFERENCE' if operation == 'SLICE' else operation
        mod.object = cutter
        if solver in main_tools.boolean_solvers():
            mod.solver = solver
    mod.show_expanded = False
    return mod


def make_slice(host, mod):
    """Copy of the host (own mesh) with ``mod`` switched to Intersect."""
    piece = host.copy()
    piece.data = host.data.copy()
    piece.name = host.name + SLICE_SUFFIX
    link_like(piece, host)
    piece.modifiers[mod.name].operation = 'INTERSECT'
    return piece


# --- operator -----------------------------------------------------------------------------

class OBJECT_OT_dnmt_bool(bpy.types.Operator):
    bl_idname = "object.dnmt_bool"
    bl_label = "DNMT Boolean"
    bl_description = ("Selected objects cut the active one.\n"
                      "Alt - the active cuts every selected; Shift - through a proxy (linked copy)")
    bl_options = {'REGISTER', 'UNDO'}

    operation: bpy.props.EnumProperty(name="Operation", items=OPERATIONS, default='DIFFERENCE')  # type: ignore
    invert: bpy.props.BoolProperty(
        name="Active Cuts Selected", description="Alt: the active object cuts every selected one", default=False)  # type: ignore
    proxy: bpy.props.BoolProperty(
        name="Proxy", description="Shift: a linked copy of the cutter does the cut; the original stays a normal object",
        default=False)  # type: ignore
    solver: bpy.props.EnumProperty(
        name="Solver", items=[('EXACT', "Exact", ""), ('FLOAT', "Float", ""), ('MANIFOLD', "Manifold", "")],
        default='EXACT')  # type: ignore
    depth: bpy.props.FloatProperty(
        name="Depth", description="Panel depth", default=0.02, min=0.0, subtype='DISTANCE', unit='LENGTH')  # type: ignore
    raise_panel: bpy.props.BoolProperty(name="Raise", description="Panel goes out instead of in", default=False)  # type: ignore
    print_offset: bpy.props.BoolProperty(
        name="Print Offset", description="Add the print-offset Solidify to the cutter (the proxy with Shift)",
        default=False)  # type: ignore
    print_offset_value: bpy.props.FloatProperty(
        name="Offset", default=0.0001, min=0.0, precision=4, step=0.001, subtype='DISTANCE', unit='LENGTH')  # type: ignore

    @classmethod
    def poll(cls, context):
        return (context.mode == 'OBJECT' and context.active_object is not None
                and len(context.selected_objects) > 1)

    @classmethod
    def description(cls, context, properties):
        label = dict((i[0], i[2]) for i in OPERATIONS).get(properties.operation, "")
        return label + ".\n" + cls.bl_description

    def invoke(self, context, event):
        self.invert = event.alt
        self.proxy = event.shift
        settings = getattr(context.scene, "dnmt_mods", None)
        if settings is not None and not self.properties.is_property_set("print_offset_value"):
            self.print_offset_value = settings.print_offset
        return self.execute(context)

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        layout.prop(self, "operation")
        layout.prop(self, "invert")
        layout.prop(self, "proxy")
        if self.operation == 'PANEL':
            layout.prop(self, "depth")
            layout.prop(self, "raise_panel")
        else:
            layout.prop(self, "solver")
        row = layout.row(heading="Print Offset")
        row.prop(self, "print_offset", text="")
        sub = row.row()
        sub.active = self.print_offset
        sub.prop(self, "print_offset_value", text="")

    def execute(self, context):
        active = context.active_object
        meshes = [o for o in context.selected_objects if o.type == 'MESH']
        if active is None or active.type != 'MESH':
            self.report({'WARNING'}, "Active object must be a mesh")
            return {'CANCELLED'}
        others = [o for o in meshes if o is not active]
        if not others:
            self.report({'WARNING'}, "Select at least two meshes")
            return {'CANCELLED'}
        hosts, cutters = (others, [active]) if self.invert else ([active], others)
        made = bool_objects(hosts, cutters, self.operation, proxy=self.proxy, solver=self.solver,
                            depth=self.depth, raise_=self.raise_panel,
                            print_offset=self.print_offset_value if self.print_offset else None)

        if self.print_offset:
            from .mods import print_offset
            print_offset.sync(context.scene, context.view_layer)
        for obj in context.selected_objects:
            obj.select_set(False)
        for obj in cutters:
            if obj.visible_get():
                obj.select_set(True)
        if cutters[0].visible_get():
            context.view_layer.objects.active = cutters[0]
        self.report({'INFO'}, f"{self.operation.title()}: {len(made['mods'])} modifier(s)")
        return {'FINISHED'}


def bool_objects(hosts, cutters, operation, proxy=False, solver='EXACT', depth=0.02, raise_=False, print_offset=None):
    """Add ``operation`` of every cutter to every host. Returns what was made:
    {'mods': [(host, mod)], 'proxies': [...], 'slices': [...]}."""
    made = {'mods': [], 'proxies': [], 'slices': []}
    prefix = PREFIXES[operation]
    single_host = len(hosts) == 1
    for cutter in cutters:
        if not proxy:
            cutter.name = prefix + base_name(cutter.name)
            apply_utility_display(cutter)
            if single_host:
                parent_keep(cutter, hosts[0])
        elif single_host:
            parent_keep(cutter, hosts[0])
        for host in hosts:
            used = cutter
            if proxy:
                used = make_proxy(cutter)
                used.name = prefix + used.name
                apply_utility_display(used)
                made['proxies'].append(used)
            if print_offset is not None:
                from .mods import print_offset as po
                po.ensure_mod(used, print_offset)
            mod = add_modifier(host, used, operation, used.name, solver, depth, raise_)
            made['mods'].append((host, mod))
            if operation == 'SLICE':
                made['slices'].append(make_slice(host, mod))
    return made


class VIEW3D_MT_dnmt_bool(bpy.types.Menu):
    bl_idname = "VIEW3D_MT_dnmt_bool"
    bl_label = "DNMT Boolean"

    def draw(self, context):
        layout = self.layout
        layout.label(text="Alt: active cuts selected   Shift: proxy")
        for ident, label, _desc, icon, _n in OPERATIONS:
            layout.operator(OBJECT_OT_dnmt_bool.bl_idname, text=label, icon=icon).operation = ident


classes = (OBJECT_OT_dnmt_bool, VIEW3D_MT_dnmt_bool)


def menu_object(self, context):
    self.layout.menu(VIEW3D_MT_dnmt_bool.bl_idname)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_object.append(menu_object)


def unregister():
    bpy.types.VIEW3D_MT_object.remove(menu_object)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
