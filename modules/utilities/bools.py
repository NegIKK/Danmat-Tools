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

from ...libs import main_tools
from ...core.preferences import get_prefs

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
    obj.hide_viewport = mode == 'HIDDEN'          # hidden like Toggle Utils: eye + monitor
    try:
        obj.hide_set(mode == 'HIDDEN')
    except RuntimeError:          # not in the view layer
        pass


INSTANCE_GROUP = "DNMT Instance"
PROXY_MESH = "DNMT Proxy Point"
PROXY_TYPES = {'MESH', 'FONT', 'CURVE', 'SURFACE', 'META'}     # cutters that can go through a proxy
NEEDS_PROXY = PROXY_TYPES - {'MESH'}                             # a Boolean takes only meshes


def instance_node_group():
    """Replace the geometry with an object's evaluated geometry in its own space (the idea of
    normalMagic's "Instance Object"); the same group the user adds by hand (nodes.py)."""
    from . import nodes

    return nodes.node_group(INSTANCE_GROUP)


def proxy_point_mesh():
    mesh = bpy.data.meshes.get(PROXY_MESH)
    if mesh is None or len(mesh.vertices) != 1:
        mesh = bpy.data.meshes.new(PROXY_MESH)
        mesh.from_pydata([(0.0, 0.0, 0.0)], [], [])
    return mesh


def proxy_source(proxy):
    """The original a proxy instances (None when the proxy was baked / is an old copy)."""
    mod = proxy.modifiers.get(INSTANCE_GROUP)
    if mod is None or mod.type != 'NODES':
        return None
    return next(iter(main_tools.modifier_objects(mod)), None)


def make_proxy(original):
    """One-point mesh whose geometry is replaced by the original's (GN), child of the original."""
    proxy = bpy.data.objects.new(base_name(original.name) + PROXY_SUFFIX, proxy_point_mesh())
    proxy["dnmt_proxy"] = True
    link_like(proxy, original)
    proxy.matrix_world = original.matrix_world.copy()
    parent_keep(proxy, original)
    mod = proxy.modifiers.new(INSTANCE_GROUP, 'NODES')
    mod.node_group = instance_node_group()
    mod.show_expanded = False
    set_gn_input(mod, "Object", original)
    return proxy


def bake_proxy(proxy, depsgraph):
    """D on a proxy of a text / curve: the final geometry becomes its own mesh, the instance goes."""
    source = proxy_source(proxy)
    if source is None:
        return False
    mesh = bpy.data.meshes.new_from_object(source.evaluated_get(depsgraph))
    mesh.name = proxy.name
    old = proxy.data
    proxy.data = mesh
    proxy.modifiers.remove(proxy.modifiers[INSTANCE_GROUP])
    if old is not None and old.users == 0:
        bpy.data.meshes.remove(old)
    return True


def set_gn_input(mod, name, value):
    """Set a Geometry Nodes modifier input by its interface name (Blender 5.2+ and older)."""
    for item in mod.node_group.interface.items_tree:
        if getattr(item, "in_out", None) == 'INPUT' and item.name == name:
            inputs = getattr(getattr(mod, "properties", None), "inputs", None)
            if inputs is not None:
                getattr(inputs, item.identifier).value = value
            else:
                if isinstance(value, str) and isinstance(mod.get(item.identifier), int):
                    return False      # menu socket before 5.2: item ids are not exposed, keep the default
                mod[item.identifier] = value
            return True
    return False


PANEL_VERSION = 5                # bump to rebuild the node groups in old files
SHELL_GROUP = "DNMT Panel Shell"


def _new_group(name, version):
    """Existing group of the current version, or a cleared / new one to build (second value True)."""
    group = bpy.data.node_groups.get(name)
    if group is not None and group.bl_idname == 'GeometryNodeTree':
        if group.get("dnmt_version") == version:
            return group, False
        group.nodes.clear()
    else:
        group = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    group["dnmt_version"] = version
    return group, True


def _socket(group, name, in_out, socket_type, **values):
    face = group.interface
    for item in face.items_tree:
        if getattr(item, "in_out", None) == in_out and item.name == name:
            return item
    item = face.new_socket(name, in_out=in_out, socket_type=socket_type)
    for key, value in values.items():
        setattr(item, key, value)
    return item


class _Nodes:
    """Tiny helper: n(type, **props) adds a node in a row, link(a, b) connects sockets."""

    def __init__(self, group):
        self.group, self.x = group, 0

    def n(self, kind, **props):
        node = self.group.nodes.new(kind)
        for key, value in props.items():
            setattr(node, key, value)
        node.location = (self.x, 0)
        self.x += 180
        return node

    def link(self, a, b):
        self.group.links.new(a, b)


def _input(node, name):
    """Input by name; the enabled one first (Compare has one A / B per data type)."""
    sockets = [s for s in node.inputs if s.name == name]
    return next((s for s in sockets if s.enabled), sockets[0])


def _even_offset(g, distance):
    """Vector field: point normal * distance / mean cos(point normal, face normals): an even
    thickness like Solidify's Even Thickness (corners and edges keep the full distance)."""
    normal = g.n('GeometryNodeInputNormal')
    point_n = g.n('GeometryNodeFieldOnDomain', domain='POINT', data_type='FLOAT_VECTOR')
    face_n = g.n('GeometryNodeFieldOnDomain', domain='FACE', data_type='FLOAT_VECTOR')
    dot = g.n('ShaderNodeVectorMath', operation='DOT_PRODUCT')
    on_corner = g.n('GeometryNodeFieldOnDomain', domain='CORNER', data_type='FLOAT')
    on_point = g.n('GeometryNodeFieldOnDomain', domain='POINT', data_type='FLOAT')
    clamp = g.n('ShaderNodeMath', operation='MAXIMUM')
    clamp.inputs[1].default_value = 0.5      # at most 2x the distance: no spikes on messy normals
    divide = g.n('ShaderNodeMath', operation='DIVIDE')
    scale = g.n('ShaderNodeVectorMath', operation='SCALE')
    g.link(normal.outputs['Normal'], point_n.inputs[0])
    g.link(normal.outputs['Normal'], face_n.inputs[0])
    g.link(point_n.outputs[0], dot.inputs[0])
    g.link(face_n.outputs[0], dot.inputs[1])
    g.link(dot.outputs['Value'], on_corner.inputs[0])
    g.link(on_corner.outputs[0], on_point.inputs[0])
    g.link(on_point.outputs[0], clamp.inputs[0])
    g.link(distance, divide.inputs[0])
    g.link(clamp.outputs[0], divide.inputs[1])
    g.link(point_n.outputs[0], scale.inputs[0])
    g.link(divide.outputs[0], scale.inputs['Scale'])
    return scale.outputs[0]


PANEL_SOLVERS = ("Exact", "Float", "Manifold")
PANEL_OVERLAP = 0.25        # share of the depth the slab reaches into the host (no coplanar faces)


def panel_shell_group():
    """Closed slab along the mesh surface: from the surface moved by -Overlap to the surface
    moved by Offset (negative = inside), even thickness capped at 2x. The overlap puts the
    slab's base inside / outside the host instead of on it: booleans never see coplanar faces.
    Boundary edges of open meshes (a half before Mirror) get side walls."""
    group, build = _new_group(SHELL_GROUP, PANEL_VERSION)
    _socket(group, "Geometry", 'INPUT', 'NodeSocketGeometry')
    _socket(group, "Offset", 'INPUT', 'NodeSocketFloat', default_value=-0.02)
    _socket(group, "Overlap", 'INPUT', 'NodeSocketFloat', default_value=0.005)
    _socket(group, "Geometry", 'OUTPUT', 'NodeSocketGeometry')
    if not build:
        return group
    g = _Nodes(group)
    gin = g.n('NodeGroupInput')
    offset_in, overlap_in = gin.outputs[1], gin.outputs[2]
    # unit even-thickness direction, captured before any point moves
    one = g.n('ShaderNodeValue')
    one.outputs[0].default_value = 1.0
    capture = g.n('GeometryNodeCaptureAttribute', domain='POINT')
    capture.capture_items.new('VECTOR', "Direction")
    g.link(gin.outputs[0], capture.inputs['Geometry'])
    g.link(_even_offset(g, one.outputs[0]), capture.inputs['Direction'])
    unit = capture.outputs['Direction']
    inside = g.n('FunctionNodeCompare', data_type='FLOAT', operation='LESS_THAN')
    g.link(offset_in, _input(inside, "A"))
    _input(inside, "B").default_value = 0.0
    outside = g.n('FunctionNodeBooleanMath', operation='NOT')
    g.link(inside.outputs[0], outside.inputs[0])
    sign = g.n('GeometryNodeSwitch', input_type='FLOAT')        # +1 outside, -1 inside
    sign.inputs[1].default_value, sign.inputs[2].default_value = 1.0, -1.0
    g.link(inside.outputs[0], sign.inputs[0])
    base_d = g.n('ShaderNodeMath', operation='MULTIPLY')        # -sign * overlap
    g.link(sign.outputs[0], base_d.inputs[0])
    g.link(overlap_in, base_d.inputs[1])
    neg = g.n('ShaderNodeMath', operation='MULTIPLY')
    neg.inputs[1].default_value = -1.0
    g.link(base_d.outputs[0], neg.inputs[0])
    wall_d = g.n('ShaderNodeMath', operation='SUBTRACT')        # offset - base
    g.link(offset_in, wall_d.inputs[0])
    g.link(neg.outputs[0], wall_d.inputs[1])

    def scaled(distance):
        v = g.n('ShaderNodeVectorMath', operation='SCALE')
        g.link(unit, v.inputs[0])
        g.link(distance, v.inputs['Scale'])
        return v.outputs[0]

    base = g.n('GeometryNodeSetPosition')
    g.link(capture.outputs['Geometry'], base.inputs['Geometry'])
    g.link(scaled(neg.outputs[0]), base.inputs['Offset'])
    moved = g.n('GeometryNodeSetPosition')
    g.link(capture.outputs['Geometry'], moved.inputs['Geometry'])
    g.link(scaled(offset_in), moved.inputs['Offset'])
    # walls: boundary edges (one face) of the base extruded up to the moved copy
    neighbours = g.n('GeometryNodeInputMeshEdgeNeighbors')
    boundary = g.n('FunctionNodeCompare', data_type='INT', operation='EQUAL')
    g.link(neighbours.outputs['Face Count'], _input(boundary, "A"))
    _input(boundary, "B").default_value = 1
    walls = g.n('GeometryNodeExtrudeMesh', mode='EDGES')
    g.link(base.outputs[0], walls.inputs['Mesh'])
    g.link(boundary.outputs[0], walls.inputs['Selection'])
    g.link(scaled(wall_d.outputs[0]), walls.inputs['Offset'])
    walls.inputs['Offset Scale'].default_value = 1.0
    not_side = g.n('FunctionNodeBooleanMath', operation='NOT')
    g.link(walls.outputs['Side'], not_side.inputs[0])
    only_walls = g.n('GeometryNodeDeleteGeometry', domain='FACE', mode='ALL')
    g.link(walls.outputs['Mesh'], only_walls.inputs['Geometry'])
    g.link(not_side.outputs[0], only_walls.inputs['Selection'])
    # winding: the slab faces outwards. Inside: flip the moved copy; outside: flip base and walls
    flip_moved = g.n('GeometryNodeFlipFaces')
    g.link(moved.outputs[0], flip_moved.inputs['Mesh'])
    g.link(inside.outputs[0], flip_moved.inputs['Selection'])
    flip_walls = g.n('GeometryNodeFlipFaces')
    g.link(only_walls.outputs[0], flip_walls.inputs['Mesh'])
    g.link(outside.outputs[0], flip_walls.inputs['Selection'])
    flip_base = g.n('GeometryNodeFlipFaces')
    g.link(base.outputs[0], flip_base.inputs['Mesh'])
    g.link(outside.outputs[0], flip_base.inputs['Selection'])
    join = g.n('GeometryNodeJoinGeometry')
    for part in (flip_base, flip_moved, flip_walls):
        g.link(part.outputs[0], join.inputs[0])
    # weld only along open edges (walls meet the moved copy there); a closed input may hold
    # coincident but separate vertices (booleans + mirror) that must stay separate
    open_count = g.n('GeometryNodeInputMeshEdgeNeighbors')
    is_open = g.n('FunctionNodeCompare', data_type='INT', operation='EQUAL')
    g.link(open_count.outputs['Face Count'], _input(is_open, "A"))
    _input(is_open, "B").default_value = 1
    on_edges = g.n('GeometryNodeFieldOnDomain', domain='EDGE', data_type='BOOLEAN')
    g.link(is_open.outputs[0], on_edges.inputs[0])
    weld = g.n('GeometryNodeMergeByDistance')
    _input(weld, "Distance").default_value = 1e-6
    g.link(join.outputs[0], weld.inputs['Geometry'])
    g.link(on_edges.outputs[0], weld.inputs['Selection'])
    gout = g.n('NodeGroupOutput')
    g.link(weld.outputs[0], gout.inputs[0])
    return group


def _boolean_node(g, operation, solver):
    node = g.n('GeometryNodeMeshBoolean', operation=operation)
    try:
        node.solver = solver.upper()
    except TypeError:                     # solver missing in this Blender: Exact
        node.solver = 'EXACT'
    if operation != 'INTERSECT':
        _input(node, "Hole Tolerant").default_value = True
    return node


def panel_node_group():
    """Panel: host - (cutter & slab inside) or host + (cutter & slab outside), with the solver
    chosen on the modifier (one branch per solver; only the chosen one is evaluated).
    Depth is in object units: add_modifier converts the world depth with the host's scale."""
    group, build = _new_group(PANEL_GROUP, PANEL_VERSION)
    _socket(group, "Geometry", 'INPUT', 'NodeSocketGeometry')
    _socket(group, "Cutter", 'INPUT', 'NodeSocketObject')
    _socket(group, "Depth", 'INPUT', 'NodeSocketFloat', default_value=0.02, min_value=0.0, subtype='DISTANCE')
    _socket(group, "Raise", 'INPUT', 'NodeSocketBool')
    solver_socket = _socket(group, "Solver", 'INPUT', 'NodeSocketMenu')
    _socket(group, "Geometry", 'OUTPUT', 'NodeSocketGeometry')
    if not build:
        return group
    g = _Nodes(group)
    gin = g.n('NodeGroupInput')
    # Depth is in object units (the operator converts from world units). No Self Object here:
    # reading the own transform would re-evaluate the whole stack on every move of the host.
    local = g.n('ShaderNodeMath', operation='MULTIPLY')
    local.inputs[1].default_value = 1.0
    g.link(gin.outputs[2], local.inputs[0])
    sign = g.n('GeometryNodeSwitch', input_type='FLOAT')
    sign.inputs[1].default_value, sign.inputs[2].default_value = -1.0, 1.0
    g.link(gin.outputs[3], sign.inputs[0])
    offset = g.n('ShaderNodeMath', operation='MULTIPLY')
    g.link(sign.outputs[0], offset.inputs[0])
    g.link(local.outputs[0], offset.inputs[1])
    overlap = g.n('ShaderNodeMath', operation='MULTIPLY')
    overlap.inputs[1].default_value = PANEL_OVERLAP
    g.link(local.outputs[0], overlap.inputs[0])
    shell = g.n('GeometryNodeGroup')
    shell.node_tree = panel_shell_group()
    g.link(gin.outputs[0], shell.inputs[0])
    g.link(offset.outputs[0], shell.inputs[1])
    g.link(overlap.outputs[0], shell.inputs[2])
    info = g.n('GeometryNodeObjectInfo', transform_space='RELATIVE')
    g.link(gin.outputs[1], info.inputs['Object'])
    choose = g.n('GeometryNodeMenuSwitch', data_type='GEOMETRY')
    choose.enum_items.clear()
    for name in PANEL_SOLVERS:
        choose.enum_items.new(name)
    g.link(gin.outputs[4], choose.inputs[0])
    for i, name in enumerate(PANEL_SOLVERS):
        tool = _boolean_node(g, 'INTERSECT', name)
        g.link(info.outputs['Geometry'], tool.inputs['Mesh 2'])
        g.link(shell.outputs[0], tool.inputs['Mesh 2'])
        cut = _boolean_node(g, 'DIFFERENCE', name)
        g.link(gin.outputs[0], cut.inputs['Mesh 1'])
        g.link(tool.outputs[0], cut.inputs['Mesh 2'])
        add = _boolean_node(g, 'UNION', name)
        g.link(gin.outputs[0], add.inputs['Mesh 2'])
        g.link(tool.outputs[0], add.inputs['Mesh 2'])
        final = g.n('GeometryNodeSwitch', input_type='GEOMETRY')
        g.link(gin.outputs[3], final.inputs[0])
        g.link(cut.outputs[0], final.inputs[1])
        g.link(add.outputs[0], final.inputs[2])
        g.link(final.outputs[0], choose.inputs[i + 1])
    gout = g.n('NodeGroupOutput')
    g.link(choose.outputs[0], gout.inputs[0])
    solver_socket.default_value = "Exact"
    return group


def panel_solver_name(solver):
    """Modifier solver id (EXACT / FLOAT / MANIFOLD) -> panel menu item."""
    return {"EXACT": "Exact", "FLOAT": "Float", "MANIFOLD": "Manifold"}.get(str(solver).upper(), "Exact")


def mean_scale(obj):
    """World units per object unit (mean of the axes)."""
    scale = obj.matrix_world.to_scale()
    return max(1e-9, (abs(scale.x) + abs(scale.y) + abs(scale.z)) / 3.0)


def default_solver():
    """Prefs Default Solver, Exact when this Blender has no such solver."""
    prefs = get_prefs()
    solver = getattr(prefs, "boolean_solver", 'MANIFOLD') if prefs is not None else 'MANIFOLD'
    return solver if solver in main_tools.boolean_solvers() else 'EXACT'


def add_modifier(host, cutter, operation, name, solver, depth=0.02, raise_=False):
    if operation == 'PANEL':
        mod = host.modifiers.new(name, 'NODES')
        mod.node_group = panel_node_group()
        set_gn_input(mod, "Cutter", cutter)
        set_gn_input(mod, "Depth", depth / mean_scale(host))
        set_gn_input(mod, "Raise", raise_)
        try:
            set_gn_input(mod, "Solver", panel_solver_name(solver))
        except (TypeError, ValueError, KeyError):     # older Blender: menu value by id
            pass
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
        if not self.properties.is_property_set("solver"):
            self.solver = default_solver()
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
        others = [o for o in context.selected_objects if o is not active]
        if self.invert:
            hosts, cutters = [o for o in others if o.type == 'MESH'], [active]
        else:
            hosts, cutters = [active], [o for o in others if o.type in PROXY_TYPES]
        if active is None or active.type not in (PROXY_TYPES if self.invert else {'MESH'}):
            self.report({'WARNING'}, "The object being cut must be a mesh")
            return {'CANCELLED'}
        if not hosts or not cutters:
            self.report({'WARNING'}, "Select a mesh and something to cut it with")
            return {'CANCELLED'}
        made = bool_objects(hosts, cutters, self.operation, proxy=self.proxy, solver=self.solver,
                            depth=self.depth, raise_=self.raise_panel,
                            print_offset=self.print_offset_value if self.print_offset else None)

        if self.print_offset:
            from ..mods import print_offset
            print_offset.sync(context.scene, context.view_layer)
        for obj in context.selected_objects:
            obj.select_set(False)
        for obj in cutters:
            if obj.visible_get():
                obj.select_set(True)
        if cutters[0].visible_get():
            context.view_layer.objects.active = cutters[0]
        notes = []
        if made['converted']:
            notes.append("Radial Array converted to Radial Cutter: "
                         + ", ".join(f"{c.name} -> {h.name}" for h, c in made['converted']))
        if made['refused']:
            from . import radial
            notes.append(radial.REFUSED_NOTE + ": " + ", ".join(c.name for _h, c in made['refused']))
        if made['skipped']:
            notes.append(f"{len(made['skipped'])} already cut by the same object - skipped")
        flat = [c.name for c in cutters if c.type == 'FONT' and c.data.extrude == 0.0 and c.data.bevel_depth == 0.0]
        if flat:
            notes.append("flat text (no Extrude) cuts nothing solid: " + ", ".join(flat))
        self.report({'WARNING'} if flat or made['refused'] else {'INFO'},
                    f"{self.operation.title()}: {len(made['mods'])} modifier(s)" + ("; " + "; ".join(notes) if notes else ""))
        return {'FINISHED'}


def bool_objects(hosts, cutters, operation, proxy=False, solver='EXACT', depth=0.02, raise_=False, print_offset=None):
    """Add ``operation`` of every cutter to every host. Returns what was made:
    {'mods': [(host, mod)], 'proxies': [...], 'slices': [...]}."""
    from . import radial

    made = {'mods': [], 'proxies': [], 'slices': [], 'skipped': [], 'converted': [], 'refused': []}
    prefix = PREFIXES[operation]
    single_host = len(hosts) == 1
    for cutter in cutters:
        arrayed = [h for h in hosts if radial.around(cutter, h) is not None or radial.cutter_of(h, cutter) is not None]
        if operation in radial.REFUSED and arrayed:
            made['refused'] += [(h, cutter) for h in arrayed]      # nothing changes
            continue
        via_proxy = proxy or cutter.type in NEEDS_PROXY
        if not via_proxy:
            cutter.name = prefix + base_name(cutter.name)
            apply_utility_display(cutter)
        elif cutter.type in NEEDS_PROXY:
            # text / curve: edited through the object itself, shown as its bounds
            cutter.display_type = 'BOUNDS'
            cutter.hide_render = True
        if single_host:
            parent_keep(cutter, hosts[0])
        for host in hosts:
            array = radial.around(cutter, host)
            if host in arrayed:
                # copies around this host: the host copies the cutter itself (no dependency cycle)
                if array is None:
                    made['skipped'].append((host, cutter))
                else:
                    made['mods'].append((host, radial.to_cutter(cutter, array, host, operation, solver)))
                    made['converted'].append((host, cutter))
                    if print_offset is not None:
                        # the Radial Cutter reads the part with its modifiers: the Solidify works
                        from ..mods import print_offset as po
                        po.ensure_mod(cutter, print_offset)
                continue
            if not via_proxy and any(main_tools.modifier_objects(m) == {cutter} for m in host.modifiers
                                     if m.type == 'BOOLEAN' or getattr(getattr(m, "node_group", None), "name", "").startswith(PANEL_GROUP)):
                made['skipped'].append((host, cutter))      # already cut by it: no duplicate
                continue
            used = cutter
            if via_proxy:
                used = make_proxy(cutter)
                used.name = prefix + used.name
                apply_utility_display(used)
                made['proxies'].append(used)
            if print_offset is not None:
                from ..mods import print_offset as po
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
        draw_attach(layout)


def draw_attach(layout, text="Attach"):
    """Attach next to the booleans: a light union (joined, no boolean)."""
    op = layout.operator("object.dnmt_add_nodes", text=text, icon='AUTOMERGE_ON')
    op.kind = 'ATTACH'


classes = (OBJECT_OT_dnmt_bool, VIEW3D_MT_dnmt_bool)


def upgrade_panels():
    """Rebuild the panel node groups of an older version in place (fixes travel with the file)."""
    group = bpy.data.node_groups.get(PANEL_GROUP)
    if group is not None and group.get("dnmt_version") != PANEL_VERSION:
        panel_node_group()
        return True
    return False


@bpy.app.handlers.persistent
def _on_load(*_args):
    try:
        upgrade_panels()
    except Exception as exc:
        print("DNMTools panel upgrade:", exc)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_post.append(_on_load)
    # the file open while the add-on is enabled (bpy.data is not writable during register)
    bpy.app.timers.register(lambda: _on_load() or None, first_interval=0.1)


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
