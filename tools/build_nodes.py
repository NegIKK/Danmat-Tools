"""First build of the node groups in assets/dnmt_nodes.blend.

    blender -b --factory-startup --python tools/build_nodes.py -- "DNMT Radial Array" [more groups]
    blender -b --factory-startup --python tools/build_nodes.py -- --all

The .blend is the source of truth: open it, edit the nodes, save - the add-on appends the groups
from there. This script only makes a group from scratch: it REPLACES the named groups (hand edits
of them are lost) and leaves the others alone. Build with the oldest supported Blender.
"""

import math
import pathlib
import sys

import bpy

BLEND = pathlib.Path(__file__).resolve().parent.parent / "assets" / "dnmt_nodes.blend"
FLOAT, VECTOR, GEOMETRY = 'FLOAT', 'VECTOR', 'GEOMETRY'
ATTACH_SLOTS = 8


class Tree:
    """Small layout helper: sockets by name, nodes placed by hand, one labelled frame per step."""

    def __init__(self, name, description, geometry=True):
        self.group = bpy.data.node_groups.new(name, 'GeometryNodeTree')
        self.group.is_modifier = True
        self.group.description = description
        self.frame = None
        if geometry:
            self.socket("Geometry", 'Geometry', in_out='OUTPUT')
            self.socket("Geometry", 'Geometry')

    # interface
    def panel(self, name, closed=False):
        return self.group.interface.new_panel(name, default_closed=closed)

    def socket(self, name, kind, panel=None, in_out='INPUT', **values):
        item = self.group.interface.new_socket(name, in_out=in_out, socket_type="NodeSocket" + kind, parent=panel)
        for key, value in values.items():
            setattr(item, key, value)
        return item

    # nodes
    def step(self, label):
        """Following nodes go into a new frame."""
        self.frame = None
        if label:
            self.frame = self.group.nodes.new('NodeFrame')
            self.frame.label = label
            self.frame.label_size = 20

    def node(self, kind, x, y, label="", **props):
        node = self.group.nodes.new(kind)
        for key, value in props.items():
            setattr(node, key, value)
        node.label = label
        node.location = (x, y)
        node.parent = self.frame
        return node

    def inputs(self, x, y, *names):
        """A Group Input next to its use, showing only the sockets it gives."""
        node = self.node('NodeGroupInput', x, y)
        for socket in node.outputs:
            socket.hide = socket.name not in names
        return node

    def menu(self, x, y, data_type, names, label=""):
        node = self.node('GeometryNodeMenuSwitch', x, y, label, data_type=data_type)
        node.enum_items.clear()
        for name in names:
            node.enum_items.new(name)
        return node

    def link(self, a, b):
        self.group.links.new(a, b)

    def weld(self, geometry, x, y, selection=None, toggle=None):
        """Merge by Distance switched by the group's "Merge by Distance" input (or ``toggle``)."""
        if toggle is None:
            toggle = self.inputs(x + 220, y + 80, "Merge by Distance").outputs["Merge by Distance"]
        given = self.inputs(x, y - (220 if selection is None else 380), "Distance")
        merge = self.node('GeometryNodeMergeByDistance', x + 220, y - 150)
        switch = self.node('GeometryNodeSwitch', x + 440, y, input_type=GEOMETRY)
        self.link(geometry, merge.inputs['Geometry'])
        self.link(given.outputs["Distance"], merge.inputs['Distance'])
        if selection is not None:
            self.link(selection, merge.inputs['Selection'])
        self.link(toggle, switch.inputs['Switch'])
        self.link(geometry, switch.inputs['False'])
        self.link(merge.outputs['Geometry'], switch.inputs['True'])
        return switch.outputs[0]

    def finish(self, geometry, x, y, internal=False):
        """``internal``: a part of other groups - not an asset, not offered as a modifier."""
        self.step(None)
        out = self.node('NodeGroupOutput', x, y)
        self.link(geometry, out.inputs[0])
        if internal:
            self.group.is_modifier = False
        else:
            self.group.asset_mark()
            self.group.asset_data.description = self.group.description
        self.group.use_fake_user = True

    def subgroup(self, name, x, y, label="", **values):
        """A node of another group of this file; ``values`` set its unlinked inputs by name."""
        node = self.node('GeometryNodeGroup', x, y, label)
        node.node_tree = bpy.data.node_groups[name]
        for key, value in values.items():
            node.inputs[key.replace("_", " ")].default_value = value
        return node


def bisect_panel(tree, what):
    panel = tree.panel("Bisect", closed=True)
    tree.socket("Bisect", 'Bool', panel, default_value=False,
                description=f"Like Mirror's Bisect: only the wedge of one step around the axis is kept of {what}, "
                            "the copies close the circle and the seams are welded (Distance of Merge)")
    tree.socket("Wedge Rotation", 'Float', panel, default_value=0.0, subtype='ANGLE',
                description="Turn the kept wedge around the axis (0: centered on local +X for the Z axis)")
    return panel


def merge_panel(tree):
    panel = tree.panel("Merge", closed=True)
    tree.socket("Merge by Distance", 'Bool', panel, default_value=False, description="Weld vertices that touch")
    tree.socket("Distance", 'Float', panel, default_value=0.001, min_value=0.0, subtype='DISTANCE')
    return panel


def build_attach(name):
    t = Tree(name, "Join objects and a whole collection to this mesh: a light replacement of Boolean Union "
                   "where surfaces do not have to be cut")
    t.socket("Collection", 'Collection',
             description="Every object of the collection is attached. This object must not be in it")
    objects = t.panel("Objects")
    slots = [f"Object {i + 1}" for i in range(ATTACH_SLOTS)]
    for slot in slots:
        t.socket(slot, 'Object', objects)
    merge = merge_panel(t)
    t.socket("Exclude Group", 'String', merge, description="Vertex group that is NOT merged by distance")

    t.step("Objects (an empty slot gives nothing)")
    given = t.inputs(0, 0, *slots)
    infos = []
    for i, slot in enumerate(slots):
        info = t.node('GeometryNodeObjectInfo', 260, -i * 45, slot, transform_space='RELATIVE')
        info.hide = True
        for socket in (*info.inputs, *info.outputs):      # only what is used: a compact row
            socket.hide = socket.name not in {'Object', 'Geometry'}
        t.link(given.outputs[slot], info.inputs['Object'])
        infos.append(info)

    t.step("Collection")
    given = t.inputs(0, -500, "Collection")
    collection = t.node('GeometryNodeCollectionInfo', 220, -440, transform_space='RELATIVE')
    t.link(given.outputs["Collection"], collection.inputs['Collection'])

    t.step("Attach to this mesh")
    attached = t.node('GeometryNodeJoinGeometry', 560, -160, "All Attached")
    for info in infos:
        t.link(info.outputs['Geometry'], attached.inputs[0])
    t.link(collection.outputs[0], attached.inputs[0])
    real = t.node('GeometryNodeRealizeInstances', 760, -160)
    t.link(attached.outputs[0], real.inputs['Geometry'])
    given = t.inputs(760, 0, "Geometry")
    joined = t.node('GeometryNodeJoinGeometry', 980, -60, "Host + Attached")
    t.link(real.outputs[0], joined.inputs[0])
    t.link(given.outputs["Geometry"], joined.inputs[0])       # linked last = first: its materials stay first

    t.step("Not in Exclude Group")
    given = t.inputs(560, -440, "Exclude Group")
    weight = t.node('GeometryNodeInputNamedAttribute', 760, -440, data_type=FLOAT)
    t.link(given.outputs["Exclude Group"], weight.inputs['Name'])
    free = t.node('FunctionNodeCompare', 980, -440, "Weight < 1", data_type=FLOAT, operation='LESS_THAN')
    t.link(weight.outputs['Attribute'], free.inputs[0])
    free.inputs[1].default_value = 1.0

    t.step("Merge by Distance (optional)")
    result = t.weld(joined.outputs[0], 1260, -60, free.outputs[0])
    t.finish(result, 1960, -60)


def build_instance(name):
    t = Tree(name, "Show another object's final geometry (with its modifiers) instead of this one, "
                   "at this object's transform")
    t.socket("Object", 'Object', description="Its geometry replaces this object's")
    t.step("Geometry of the object in its own space")
    given = t.inputs(0, 0, "Object")
    info = t.node('GeometryNodeObjectInfo', 220, 0, transform_space='ORIGINAL')
    real = t.node('GeometryNodeRealizeInstances', 440, 0)
    t.link(given.outputs["Object"], info.inputs['Object'])
    t.link(info.outputs['Geometry'], real.inputs['Geometry'])
    t.finish(real.outputs[0], 700, 0)


COPIES, MESH_BOOLEAN, STEP, WEDGE = "DNMT Radial Copies", "DNMT Mesh Boolean", "DNMT Radial Step", "DNMT Radial Wedge"
AXES = ("X", "Y", "Z")


def spread_sockets(t):
    t.socket("Count", 'Int', default_value=3, min_value=1, max_value=10000)
    spread = t.socket("Spread", 'Menu', description="Full Circle: evenly over 360 degrees. Arc: first to last copy over Angle")
    t.socket("Angle", 'Float', default_value=math.pi / 2, subtype='ANGLE', description="Arc from the first to the last copy")
    return spread


def build_step(name):
    """Angle between neighbour copies (shared by the radial groups)."""
    t = Tree(name, "Angle between neighbour copies: 360 / Count or Angle / (Count - 1)", geometry=False)
    t.socket("Step", 'Float', in_out='OUTPUT', subtype='ANGLE')
    spread = spread_sockets(t)
    t.step("Angle between copies")
    count = t.inputs(0, -200, "Count")
    spread_in = t.inputs(440, 60, "Spread")
    full = t.node('ShaderNodeMath', 440, -40, "360 / Count", operation='DIVIDE')
    full.inputs[0].default_value = math.tau
    t.link(count.outputs["Count"], full.inputs[1])
    gaps = t.node('ShaderNodeMath', 220, -220, "Count - 1", operation='SUBTRACT')
    t.link(count.outputs["Count"], gaps.inputs[0])
    gaps.inputs[1].default_value = 1.0
    angle_in = t.inputs(220, -420, "Angle")
    arc = t.node('ShaderNodeMath', 440, -240, "Angle / (Count - 1)", operation='DIVIDE')
    t.link(angle_in.outputs["Angle"], arc.inputs[0])
    t.link(gaps.outputs[0], arc.inputs[1])
    step = t.menu(660, -80, FLOAT, ("Full Circle", "Arc"), "Spread")
    t.link(spread_in.outputs["Spread"], step.inputs[0])
    t.link(full.outputs[0], step.inputs[1])
    t.link(arc.outputs[0], step.inputs[2])
    t.finish(step.outputs[0], 900, -80, internal=True)
    spread.default_value = "Full Circle"


def build_copies(name):
    """The core both radial groups share: copies of a geometry turned around a pivot."""
    t = Tree(name, "Count copies of the geometry, each Step further around Pivot about Axis "
                   "(used inside DNMT Radial Array / Cutter)")
    t.socket("Count", 'Int', default_value=3, min_value=1, max_value=10000)
    t.socket("Step", 'Float', subtype='ANGLE')
    t.socket("Pivot", 'Vector', subtype='TRANSLATION')
    t.socket("Axis", 'Vector', default_value=(0.0, 0.0, 1.0))

    t.step("Copies turned around the pivot")
    given = t.inputs(0, 300, "Geometry", "Count")
    single = t.node('GeometryNodeGeometryToInstance', 220, 340)
    t.link(given.outputs["Geometry"], single.inputs[0])
    copies = t.node('GeometryNodeDuplicateElements', 420, 340, domain='INSTANCE')
    t.link(single.outputs[0], copies.inputs['Geometry'])
    t.link(given.outputs["Count"], copies.inputs['Amount'])
    step = t.inputs(420, 0, "Step")
    angle = t.node('ShaderNodeMath', 640, 40, "Copy Index x Step", operation='MULTIPLY')
    t.link(copies.outputs['Duplicate Index'], angle.inputs[0])
    t.link(step.outputs["Step"], angle.inputs[1])
    axis = t.inputs(640, -160, "Axis", "Pivot")
    rotation = t.node('FunctionNodeAxisAngleToRotation', 860, 40)
    t.link(axis.outputs["Axis"], rotation.inputs['Axis'])
    t.link(angle.outputs[0], rotation.inputs['Angle'])
    turn = t.node('GeometryNodeRotateInstances', 1080, 340)
    turn.inputs['Local Space'].default_value = False
    t.link(copies.outputs['Geometry'], turn.inputs['Instances'])
    t.link(rotation.outputs[0], turn.inputs['Rotation'])
    t.link(axis.outputs["Pivot"], turn.inputs['Pivot Point'])
    real = t.node('GeometryNodeRealizeInstances', 1280, 340)
    t.link(turn.outputs[0], real.inputs['Geometry'])
    t.finish(real.outputs[0], 1520, 340, internal=True)


def build_mesh_boolean(name):
    """Difference / Union / Intersect with a solver picked by menus (the node has them as
    properties). Only the picked branch is computed."""
    t = Tree(name, "Boolean of the geometry with Cutter; Operation and Solver as menus (used inside DNMT Radial Cutter)")
    t.socket("Cutter", 'Geometry')
    operation = t.socket("Operation", 'Menu')
    solver = t.socket("Solver", 'Menu')
    operations, solvers = ("Difference", "Union", "Intersect"), ("Exact", "Float", "Manifold")

    t.step("Menus to numbers (one menu may drive one switch only)")
    numbers = []
    for k, (socket, names) in enumerate((("Operation", operations), ("Solver", solvers))):
        given = t.inputs(0, 1300 - k * 200, socket)
        menu = t.menu(220, 1300 - k * 200, 'INT', names, socket)
        for i in range(len(names)):
            menu.inputs[i + 1].default_value = i
        t.link(given.outputs[socket], menu.inputs[0])
        numbers.append(menu.outputs[0])
    op_index, solver_index = numbers

    def index_switch(x, y, label, count):
        node = t.node('GeometryNodeIndexSwitch', x, y, label, data_type=GEOMETRY)
        while len(node.index_switch_items) < count:
            node.index_switch_items.new()
        return node

    t.step(None)
    pick_solver = index_switch(1000, 0, "Solver", len(solvers))
    t.link(solver_index, pick_solver.inputs['Index'])
    for row, solver_name in enumerate(solvers):
        y = 800 - row * 850
        t.step(f"{solver_name} solver")
        given = t.inputs(0, y, "Geometry", "Cutter")
        pick = index_switch(640, y, "Operation", len(operations))
        t.link(op_index, pick.inputs['Index'])
        for k, op in enumerate(operations):
            node = t.node('GeometryNodeMeshBoolean', 320, y - 250 * k, f"{op}",
                          operation=op.upper(), solver=solver_name.upper())
            if op == "Difference":
                t.link(given.outputs["Geometry"], node.inputs['Mesh 1'])
                t.link(given.outputs["Cutter"], node.inputs['Mesh 2'])
            else:
                t.link(given.outputs["Cutter"], node.inputs['Mesh 2'])
                t.link(given.outputs["Geometry"], node.inputs['Mesh 2'])
            t.link(node.outputs['Mesh'], pick.inputs[k + 1])
        t.link(pick.outputs[0], pick_solver.inputs[row + 1])
    t.finish(pick_solver.outputs[0], 1240, 0, internal=True)
    operation.default_value, solver.default_value = "Difference", "Exact"


def center_sockets(t, axes_of_names, axes_of_description):
    centre = t.panel("Center")
    t.socket("Center Object", 'Object', centre, description="Rotate around its origin. Empty: around this object's origin. "
             "Not an object made from this one (it attaches / cuts it): use DNMT Radial Cutter on that object instead")
    axis = t.socket("Axis", 'Menu', centre)
    axes_of = t.socket("Axes Of", 'Menu', centre, description=axes_of_description)
    return axis, axes_of


def center_and_axis(t, x, y, extra_rotations=()):
    """Pivot = Center Object's origin (none: this object's), axis = local X / Y / Z of the
    object picked in Axes Of. Returns (pivot socket, axis socket)."""
    t.step("Center (no object: this object's origin)")
    given = t.inputs(x, y, "Center Object")
    info = t.node('GeometryNodeObjectInfo', x + 220, y + 60, "Center Object", transform_space='RELATIVE')
    t.link(given.outputs["Center Object"], info.inputs['Object'])

    t.step("Rotation axis")
    given = t.inputs(x, y - 480, "Axis")
    pick = t.menu(x + 220, y - 420, VECTOR, AXES, "Local Axis")
    for i in range(3):
        pick.inputs[i + 1].default_value = [float(i == j) for j in range(3)]
    t.link(given.outputs["Axis"], pick.inputs[0])
    rotations = (("Center's Axis", info.outputs['Rotation']), *extra_rotations)
    turned = []
    for k, (label, rotation) in enumerate(rotations):
        node = t.node('FunctionNodeRotateVector', x + 440, y - 320 - k * 160, label)
        t.link(pick.outputs[0], node.inputs['Vector'])
        t.link(rotation, node.inputs['Rotation'])
        turned.append(node)
    whose = t.inputs(x + 440, y - 320 - len(rotations) * 160, "Axes Of")
    names = ("This Object", "Center Object") + tuple(r[0].replace("'s Axis", "") for r in extra_rotations)
    axis_out = t.menu(x + 660, y - 320, VECTOR, names, "Axes Of")
    t.link(whose.outputs["Axes Of"], axis_out.inputs[0])
    t.link(pick.outputs[0], axis_out.inputs[1])
    for k, node in enumerate(turned):
        t.link(node.outputs[0], axis_out.inputs[k + 2])
    return info.outputs['Location'], axis_out.outputs[0]


def step_node(t, x, y):
    """Step between copies from Count / Spread / Angle (DNMT Radial Step)."""
    t.step("Angle between copies (DNMT Radial Step)")
    given = t.inputs(x, y, "Count", "Spread", "Angle")
    node = t.subgroup(STEP, x + 220, y)
    for name in ("Count", "Spread", "Angle"):
        t.link(given.outputs[name], node.inputs[name])
    return node.outputs[0]


def copies_node(t, geometry, step, pivot, axis, x, y):
    t.step("Copies (DNMT Radial Copies)")
    given = t.inputs(x, y - 120, "Count")
    node = t.subgroup(COPIES, x + 220, y)
    t.link(geometry, node.inputs["Geometry"])
    t.link(given.outputs["Count"], node.inputs["Count"])
    t.link(step, node.inputs["Step"])
    t.link(pivot, node.inputs["Pivot"])
    t.link(axis, node.inputs["Axis"])
    return node.outputs[0]


def build_wedge(name):
    """Bisect: only the wedge of one step around the axis stays (like Mirror's Bisect), the
    copies close the circle. Exact Intersect with a prism; the prism's own faces are deleted."""
    t = Tree(name, "Bisect: the wedge of one Step around Axis through Pivot (used inside DNMT Radial Array / Cutter)")
    t.socket("Bisecting", 'Bool', in_out='OUTPUT')
    t.socket("Bisect", 'Bool', default_value=False)
    t.socket("Count", 'Int', default_value=3, min_value=1)
    t.socket("Step", 'Float', subtype='ANGLE')
    t.socket("Pivot", 'Vector', subtype='TRANSLATION')
    t.socket("Axis", 'Vector', default_value=(0.0, 0.0, 1.0))
    t.socket("Wedge Rotation", 'Float', subtype='ANGLE')
    x, y = 0, 0
    t.step(None)
    given = t.inputs(-440, 0, "Geometry", "Step", "Pivot", "Axis")
    geometry, step = given.outputs["Geometry"], given.outputs["Step"]
    pivot, axis = given.outputs["Pivot"], given.outputs["Axis"]

    t.step("Keep one wedge (Exact Intersect with a prism, its faces deleted)")
    size = t.node('GeometryNodeBoundBox', x, y + 200)
    t.link(geometry, size.inputs[0])
    lengths = []
    for k, (socket) in enumerate((size.outputs['Min'], size.outputs['Max'], pivot)):
        node = t.node('ShaderNodeVectorMath', x + 220, y + 260 - k * 140, "", operation='LENGTH')
        t.link(socket, node.inputs[0])
        lengths.append(node.outputs['Value'])
    sum1 = t.node('ShaderNodeMath', x + 440, y + 260, "", operation='ADD')
    t.link(lengths[0], sum1.inputs[0])
    t.link(lengths[1], sum1.inputs[1])
    reach = t.node('ShaderNodeMath', x + 640, y + 200, "Reach = 2 x size + 1", operation='MULTIPLY_ADD')
    t.link(sum1.outputs[0], reach.inputs[0])
    reach.inputs[1].default_value = 2.0
    t.link(lengths[2], reach.inputs[2])
    rotate = t.inputs(x + 440, y - 40, "Wedge Rotation")
    start = t.node('ShaderNodeMath', x + 640, y, "Start = -Step / 2 + Rotation", operation='MULTIPLY_ADD')
    t.link(step, start.inputs[0])
    start.inputs[1].default_value = -0.5
    t.link(rotate.outputs["Wedge Rotation"], start.inputs[2])
    arc = t.node('GeometryNodeCurveArc', x + 860, y + 100, "Wedge Outline", mode='RADIUS')
    arc.inputs['Resolution'].default_value = 16
    arc.inputs['Connect Center'].default_value = True
    t.link(reach.outputs[0], arc.inputs['Radius'])
    t.link(start.outputs[0], arc.inputs['Start Angle'])
    t.link(step, arc.inputs['Sweep Angle'])
    fill = t.node('GeometryNodeFillCurve', x + 1080, y + 100)
    fill.inputs['Mode'].default_value = 'N-gons'                 # no fan of triangles: it would split the faces
    t.link(arc.outputs['Curve'], fill.inputs[0])
    height = t.node('ShaderNodeMath', x + 860, y - 160, "2 x Reach", operation='MULTIPLY')
    t.link(reach.outputs[0], height.inputs[0])
    height.inputs[1].default_value = 2.0
    prism = t.node('GeometryNodeExtrudeMesh', x + 1280, y + 100)
    t.link(fill.outputs[0], prism.inputs['Mesh'])
    t.link(height.outputs[0], prism.inputs['Offset Scale'])
    down = t.node('ShaderNodeMath', x + 1080, y - 160, "-Reach", operation='MULTIPLY')
    t.link(reach.outputs[0], down.inputs[0])
    down.inputs[1].default_value = -1.0
    shift = t.node('ShaderNodeCombineXYZ', x + 1280, y - 160)
    t.link(down.outputs[0], shift.inputs['Z'])
    centered = t.node('GeometryNodeTransform', x + 1480, y + 100, "Centered on the plane")
    t.link(prism.outputs['Mesh'], centered.inputs['Geometry'])
    t.link(shift.outputs[0], centered.inputs['Translation'])
    mark = t.node('GeometryNodeStoreNamedAttribute', x + 1680, y + 100, "Mark Prism Faces", data_type='BOOLEAN', domain='FACE')
    mark.inputs['Name'].default_value = "dnmt_wedge"
    mark.inputs['Value'].default_value = True
    t.link(centered.outputs[0], mark.inputs['Geometry'])
    align = t.node('FunctionNodeAlignRotationToVector', x + 1680, y - 160, "Z to the Axis", axis='Z')
    t.link(axis, align.inputs['Vector'])
    placed = t.node('GeometryNodeTransform', x + 1900, y + 100, "Around the Axis")
    t.link(mark.outputs[0], placed.inputs['Geometry'])
    t.link(align.outputs[0], placed.inputs['Rotation'])
    t.link(pivot, placed.inputs['Translation'])
    cut = t.node('GeometryNodeMeshBoolean', x + 2120, y + 260, "Keep the Wedge", operation='INTERSECT', solver='EXACT')
    cut.inputs['Hole Tolerant'].default_value = True
    t.link(placed.outputs[0], cut.inputs['Mesh 2'])
    t.link(geometry, cut.inputs['Mesh 2'])
    flag = t.node('GeometryNodeInputNamedAttribute', x + 2120, y - 40, "", data_type='BOOLEAN')
    flag.inputs['Name'].default_value = "dnmt_wedge"
    drop = t.node('GeometryNodeDeleteGeometry', x + 2340, y + 260, "Delete Prism Faces", domain='FACE')
    t.link(cut.outputs['Mesh'], drop.inputs['Geometry'])
    t.link(flag.outputs['Attribute'], drop.inputs['Selection'])
    clean = t.node('GeometryNodeRemoveAttribute', x + 2540, y + 260)
    clean.inputs['Name'].default_value = "dnmt_wedge"
    t.link(drop.outputs[0], clean.inputs['Geometry'])

    t.step("Bisect on (and more than one copy)")
    given = t.inputs(x + 2900, y - 60, "Bisect", "Count")
    several = t.node('FunctionNodeCompare', x + 3120, y - 100, "Count > 1", data_type='INT', operation='GREATER_THAN')
    t.link(given.outputs["Count"], several.inputs[2])
    several.inputs[3].default_value = 1
    both = t.node('FunctionNodeBooleanMath', x + 3340, y - 40, "", operation='AND')
    t.link(given.outputs["Bisect"], both.inputs[0])
    t.link(several.outputs[0], both.inputs[1])
    pick = t.node('GeometryNodeSwitch', x + 3560, y + 200, "Whole or Wedge", input_type=GEOMETRY)
    t.link(both.outputs[0], pick.inputs['Switch'])
    t.link(geometry, pick.inputs['False'])
    t.link(clean.outputs[0], pick.inputs['True'])
    t.finish(pick.outputs[0], x + 3800, y + 200, internal=True)
    out = next(n for n in t.group.nodes if n.bl_idname == 'NodeGroupOutput')
    t.link(both.outputs[0], out.inputs["Bisecting"])


def wedge_node(t, geometry, step, pivot, axis, x, y):
    """(geometry: whole or the wedge, bisecting) through DNMT Radial Wedge."""
    t.step("Bisect (DNMT Radial Wedge)")
    given = t.inputs(x, y - 120, "Bisect", "Count", "Wedge Rotation")
    node = t.subgroup(WEDGE, x + 220, y)
    t.link(geometry, node.inputs["Geometry"])
    for name in ("Bisect", "Count", "Wedge Rotation"):
        t.link(given.outputs[name], node.inputs[name])
    t.link(step, node.inputs["Step"])
    t.link(pivot, node.inputs["Pivot"])
    t.link(axis, node.inputs["Axis"])
    return node.outputs["Geometry"], node.outputs["Bisecting"]


def build_radial(name):
    t = Tree(name, "Copies of this object around its origin or around another object; "
                   "Bisect: one wedge of the object closes the circle")
    spread = spread_sockets(t)
    axis, axes_of = center_sockets(t, ("This Object", "Center Object"), "Whose local axes: this object's or Center Object's")
    bisect_panel(t, "this object")
    merge_panel(t)

    pivot, axis_out = center_and_axis(t, 0, 0)
    step = step_node(t, 0, 500)
    t.step(None)
    this = t.inputs(780, 300, "Geometry")
    piece, bisecting = wedge_node(t, this.outputs["Geometry"], step, pivot, axis_out, 1000, 300)
    copies = copies_node(t, piece, step, pivot, axis_out, 1600, 300)
    t.step("Merge by Distance (Merge on, or Bisect: the seams)")
    merge = t.inputs(2200, 560, "Merge by Distance")
    either = t.node('FunctionNodeBooleanMath', 2420, 560, "Merge or Bisect", operation='OR')
    t.link(merge.outputs["Merge by Distance"], either.inputs[0])
    t.link(bisecting, either.inputs[1])
    result = t.weld(copies, 2200, 300, toggle=either.outputs[0])
    t.finish(result, 2900, 300)
    spread.default_value, axis.default_value, axes_of.default_value = "Full Circle", "Z", "This Object"


def build_radial_cutter(name):
    t = Tree(name, "Copies of another object around this one, joined to it or cutting it "
                   "(no dependency cycle: this object reads the other one, not the other way round)")
    t.socket("Object", 'Object', description="What is copied: a cutter or a part. It shows one copy itself, the copies are here")
    operation = t.socket("Operation", 'Menu', description="Join: add the copies. Difference / Union / Intersect: a boolean with them")
    solver = t.socket("Solver", 'Menu', description="Boolean solver (not used by Join)")
    spread = spread_sockets(t)
    axis, axes_of = center_sockets(t, ("This Object", "Center Object", "Copied Object"),
                                   "Whose local axes: this object's, Center Object's or the copied object's")
    bisect_panel(t, "the copied object")
    merge_panel(t)

    t.step("What is copied")
    given = t.inputs(0, 700, "Object")
    other = t.node('GeometryNodeObjectInfo', 220, 760, "Copied Object", transform_space='RELATIVE')
    t.link(given.outputs["Object"], other.inputs['Object'])

    pivot, axis_out = center_and_axis(t, 0, 200, ((f"Copied Object's Axis", other.outputs['Rotation']),))
    step = step_node(t, 0, 1100)
    piece, bisecting = wedge_node(t, other.outputs['Geometry'], step, pivot, axis_out, 600, 1000)
    copies = copies_node(t, piece, step, pivot, axis_out, 1000, 520)
    t.step("Bisect: weld the seams before Join / Boolean")
    copies = t.weld(copies, 1000, 200, toggle=bisecting)

    t.step("Join or Boolean")
    this = t.inputs(1600, 820, "Geometry")
    joined = t.node('GeometryNodeJoinGeometry', 1860, 700, "Join")
    t.link(copies, joined.inputs[0])
    t.link(this.outputs["Geometry"], joined.inputs[0])            # linked last = first: this object's geometry
    pick = t.menu(2500, 640, GEOMETRY, ("Join", "Difference", "Union", "Intersect"), "Operation")
    t.link(t.inputs(2280, 820, "Operation").outputs["Operation"], pick.inputs[0])
    t.link(joined.outputs[0], pick.inputs[1])
    solver_in = t.inputs(1600, 160, "Solver")
    for k, op in enumerate(("Difference", "Union", "Intersect")):
        node = t.subgroup(MESH_BOOLEAN, 2080, 520 - k * 200, op, Operation=op)
        t.link(this.outputs["Geometry"], node.inputs["Geometry"])
        t.link(copies, node.inputs["Cutter"])
        t.link(solver_in.outputs["Solver"], node.inputs["Solver"])
        t.link(node.outputs[0], pick.inputs[k + 2])

    t.step("Merge by Distance (optional)")
    result = t.weld(pick.outputs[0], 2760, 640)
    t.finish(result, 3460, 640)
    operation.default_value, solver.default_value = "Difference", "Exact"
    spread.default_value, axis.default_value, axes_of.default_value = "Full Circle", "Z", "This Object"


BUILDERS = {"DNMT Attach": build_attach, "DNMT Instance": build_instance, STEP: build_step, WEDGE: build_wedge, COPIES: build_copies,
            MESH_BOOLEAN: build_mesh_boolean, "DNMT Radial Array": build_radial, "DNMT Radial Cutter": build_radial_cutter}


def main():
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    names = list(BUILDERS) if args == ["--all"] else args
    if not names or any(n not in BUILDERS for n in names):
        sys.exit(f"give --all or names of {list(BUILDERS)}")
    if BLEND.exists():
        bpy.ops.wm.open_mainfile(filepath=str(BLEND))
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
    for name in names:
        old = bpy.data.node_groups.get(name)
        if old is not None:
            old.name = name + " (replaced)"
        BUILDERS[name](name)
        if old is not None:                     # groups that use it get the new one
            old.user_remap(bpy.data.node_groups[name])
            bpy.data.node_groups.remove(old)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND), compress=True)


main()
