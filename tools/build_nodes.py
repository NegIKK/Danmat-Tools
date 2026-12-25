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
ATTACH_SLOTS = 5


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
    tree.socket("Mirror Wedge", 'Bool', panel, default_value=True,
                description="Kaleidoscope: half of the wedge is kept and mirrored, so the seams always meet. "
                            "Off: the whole wedge (seams meet only when the object is symmetric about its middle)")
    tree.socket("Wedge Rotation", 'Float', panel, default_value=0.0, subtype='ANGLE',
                description="Turn the kept wedge around the axis (0: centered on the object's origin; "
                            "copies around their own origin: on local +X for the Z axis)")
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
    t.socket("Mirror Wedge", 'Bool', default_value=True)
    t.socket("Toward", 'Vector', subtype='TRANSLATION', description="The wedge points from Pivot to here "
             "(the object's origin); at the pivot: local +X")
    x, y = 0, 0
    t.step(None)
    given = t.inputs(-440, 0, "Geometry", "Step", "Pivot", "Axis")
    geometry, step = given.outputs["Geometry"], given.outputs["Step"]
    pivot, axis = given.outputs["Pivot"], given.outputs["Axis"]

    t.step("Keep one wedge (Intersect with a closed prism, Manifold; Exact for open meshes; prism faces deleted)")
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
    mirrored = t.inputs(x + 440, y - 250, "Mirror Wedge")
    half = t.node('ShaderNodeMath', x + 640, y - 300, "Step / 2", operation='MULTIPLY')
    t.link(step, half.inputs[0])
    half.inputs[1].default_value = 0.5
    start_m = t.node('GeometryNodeSwitch', x + 640, y - 480, "Mirror: from the middle", input_type=FLOAT)
    t.link(mirrored.outputs["Mirror Wedge"], start_m.inputs['Switch'])
    t.link(start.outputs[0], start_m.inputs['False'])
    t.link(rotate.outputs["Wedge Rotation"], start_m.inputs['True'])
    sweep = t.node('GeometryNodeSwitch', x + 640, y - 660, "Mirror: half the step", input_type=FLOAT)
    t.link(mirrored.outputs["Mirror Wedge"], sweep.inputs['Switch'])
    t.link(step, sweep.inputs['False'])
    t.link(half.outputs[0], sweep.inputs['True'])
    arc = t.node('GeometryNodeCurveArc', x + 860, y + 100, "Wedge Outline", mode='RADIUS')
    arc.inputs['Resolution'].default_value = 16
    arc.inputs['Connect Center'].default_value = True
    t.link(reach.outputs[0], arc.inputs['Radius'])
    t.link(start_m.outputs[0], arc.inputs['Start Angle'])
    t.link(sweep.outputs[0], arc.inputs['Sweep Angle'])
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
    bottom = t.node('GeometryNodeFlipFaces', x + 1080, y + 360, "Bottom")
    t.link(fill.outputs[0], bottom.inputs['Mesh'])
    shut = t.node('GeometryNodeJoinGeometry', x + 1280, y + 360, "Closed")
    t.link(prism.outputs['Mesh'], shut.inputs[0])
    t.link(bottom.outputs[0], shut.inputs[0])
    sealed = t.node('GeometryNodeMergeByDistance', x + 1480, y + 400)
    t.link(shut.outputs[0], sealed.inputs['Geometry'])
    centered = t.node('GeometryNodeTransform', x + 1480, y + 100, "Centered on the plane")
    t.link(sealed.outputs[0], centered.inputs['Geometry'])
    t.link(shift.outputs[0], centered.inputs['Translation'])
    mark = t.node('GeometryNodeStoreNamedAttribute', x + 1680, y + 100, "Mark Prism Faces", data_type='BOOLEAN', domain='FACE')
    mark.inputs['Name'].default_value = "dnmt_wedge"
    mark.inputs['Value'].default_value = True
    t.link(centered.outputs[0], mark.inputs['Geometry'])
    first = t.node('FunctionNodeAlignRotationToVector', x + 1480, y - 400, "Z to the Axis", axis='Z')
    t.link(axis, first.inputs['Vector'])
    toward = t.inputs(x + 1280, y - 600, "Toward")
    offset = t.node('ShaderNodeVectorMath', x + 1480, y - 640, "Pivot -> Object", operation='SUBTRACT')
    t.link(toward.outputs["Toward"], offset.inputs[0])
    t.link(pivot, offset.inputs[1])
    align = t.node('FunctionNodeAlignRotationToVector', x + 1680, y - 400, "X to the Object", axis='X', pivot_axis='Z')
    t.link(first.outputs[0], align.inputs['Rotation'])
    t.link(offset.outputs[0], align.inputs['Vector'])
    placed = t.node('GeometryNodeTransform', x + 1900, y + 100, "Around the Axis")
    t.link(mark.outputs[0], placed.inputs['Geometry'])
    t.link(align.outputs[0], placed.inputs['Rotation'])
    t.link(pivot, placed.inputs['Translation'])
    fast = t.node('GeometryNodeMeshBoolean', x + 2120, y + 560, "Keep the Wedge (Manifold: fast)",
                  operation='INTERSECT', solver='MANIFOLD')
    t.link(placed.outputs[0], fast.inputs['Mesh 2'])
    t.link(geometry, fast.inputs['Mesh 2'])
    cut = t.node('GeometryNodeMeshBoolean', x + 2120, y + 260, "Keep the Wedge (Exact: open meshes too)",
                 operation='INTERSECT', solver='EXACT')
    cut.inputs['Hole Tolerant'].default_value = True
    t.link(placed.outputs[0], cut.inputs['Mesh 2'])
    t.link(geometry, cut.inputs['Mesh 2'])
    got = t.node('GeometryNodeAttributeDomainSize', x + 2340, y + 760, "Manifold result", component='MESH')
    t.link(fast.outputs['Mesh'], got.inputs[0])
    had = t.node('GeometryNodeAttributeDomainSize', x + 2340, y + 1000, "Input", component='MESH')
    t.link(geometry, had.inputs[0])
    none = t.node('FunctionNodeCompare', x + 2540, y + 760, "Nothing", data_type='INT', operation='EQUAL')
    t.link(got.outputs['Face Count'], none.inputs[2])
    some = t.node('FunctionNodeCompare', x + 2540, y + 1000, "Something", data_type='INT', operation='GREATER_THAN')
    t.link(had.outputs['Face Count'], some.inputs[2])
    failed = t.node('FunctionNodeBooleanMath', x + 2740, y + 860, "Manifold failed (open mesh)", operation='AND')
    t.link(none.outputs[0], failed.inputs[0])
    t.link(some.outputs[0], failed.inputs[1])
    use = t.node('GeometryNodeSwitch', x + 2740, y + 560, "Exact only when needed", input_type=GEOMETRY)
    t.link(failed.outputs[0], use.inputs['Switch'])
    t.link(fast.outputs['Mesh'], use.inputs['False'])
    t.link(cut.outputs['Mesh'], use.inputs['True'])
    flag = t.node('GeometryNodeInputNamedAttribute', x + 2120, y - 40, "", data_type='BOOLEAN')
    flag.inputs['Name'].default_value = "dnmt_wedge"
    drop = t.node('GeometryNodeDeleteGeometry', x + 2340, y + 260, "Delete Prism Faces", domain='FACE')
    t.link(use.outputs[0], drop.inputs['Geometry'])
    t.link(flag.outputs['Attribute'], drop.inputs['Selection'])
    clean = t.node('GeometryNodeRemoveAttribute', x + 2540, y + 260)
    clean.inputs['Name'].default_value = "dnmt_wedge"
    t.link(drop.outputs[0], clean.inputs['Geometry'])

    t.step("Mirror Wedge: the half mirrored over the wedge's middle (seams always meet)")
    given = t.inputs(x + 3100, y - 200, "Wedge Rotation", "Mirror Wedge")
    c = Calc(t, x + 3300, y - 200)
    rot = given.outputs["Wedge Rotation"]
    plane = c.xyz(c.f('MULTIPLY', c.f('SINE', rot), -1.0), c.f('COSINE', rot), 0.0, "Middle Plane Normal")
    x0, y0 = c.at()
    normal = t.node('FunctionNodeRotateVector', x0, y0, "Around the Axis")
    t.link(plane, normal.inputs['Vector'])
    t.link(align.outputs[0], normal.inputs['Rotation'])
    pos = t.node('GeometryNodeInputPosition', x + 3100, y - 500)
    depth = c.v('DOT_PRODUCT', c.v('SUBTRACT', pos.outputs[0], pivot), normal.outputs[0], "Distance to the Plane")
    back = c.v('SCALE', normal.outputs[0], label="Over the Plane")
    back_node = back.node
    t.link(c.f('MULTIPLY', depth, -2.0), back_node.inputs['Scale'])
    moved = t.node('GeometryNodeSetPosition', x + 4200, y + 260, "Mirror")
    t.link(clean.outputs[0], moved.inputs['Geometry'])
    t.link(back, moved.inputs['Offset'])
    flip = t.node('GeometryNodeFlipFaces', x + 4400, y + 260)
    t.link(moved.outputs[0], flip.inputs['Mesh'])
    whole = t.node('GeometryNodeJoinGeometry', x + 4600, y + 260, "Half + Mirror")
    t.link(flip.outputs[0], whole.inputs[0])
    t.link(clean.outputs[0], whole.inputs[0])
    kaleido = t.node('GeometryNodeSwitch', x + 4800, y + 260, "Mirror Wedge?", input_type=GEOMETRY)
    t.link(given.outputs["Mirror Wedge"], kaleido.inputs['Switch'])
    t.link(clean.outputs[0], kaleido.inputs['False'])
    t.link(whole.outputs[0], kaleido.inputs['True'])

    t.step("Bisect on (and more than one copy)")
    given = t.inputs(x + 5100, y - 60, "Bisect", "Count")
    several = t.node('FunctionNodeCompare', x + 5320, y - 100, "Count > 1", data_type='INT', operation='GREATER_THAN')
    t.link(given.outputs["Count"], several.inputs[2])
    several.inputs[3].default_value = 1
    both = t.node('FunctionNodeBooleanMath', x + 5540, y - 40, "", operation='AND')
    t.link(given.outputs["Bisect"], both.inputs[0])
    t.link(several.outputs[0], both.inputs[1])
    pick = t.node('GeometryNodeSwitch', x + 5760, y + 200, "Whole or Wedge", input_type=GEOMETRY)
    t.link(both.outputs[0], pick.inputs['Switch'])
    t.link(geometry, pick.inputs['False'])
    t.link(kaleido.outputs[0], pick.inputs['True'])
    t.finish(pick.outputs[0], x + 6000, y + 200, internal=True)
    out = next(n for n in t.group.nodes if n.bl_idname == 'NodeGroupOutput')
    t.link(both.outputs[0], out.inputs["Bisecting"])


def wedge_node(t, geometry, step, pivot, axis, x, y, toward=None):
    """(geometry: whole or the wedge, bisecting) through DNMT Radial Wedge."""
    t.step("Bisect (DNMT Radial Wedge)")
    given = t.inputs(x, y - 120, "Bisect", "Count", "Mirror Wedge", "Wedge Rotation")
    node = t.subgroup(WEDGE, x + 220, y)
    t.link(geometry, node.inputs["Geometry"])
    for name in ("Bisect", "Count", "Mirror Wedge", "Wedge Rotation"):
        t.link(given.outputs[name], node.inputs[name])
    t.link(step, node.inputs["Step"])
    t.link(pivot, node.inputs["Pivot"])
    t.link(axis, node.inputs["Axis"])
    if toward is not None:
        t.link(toward, node.inputs["Toward"])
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
    piece, bisecting = wedge_node(t, other.outputs['Geometry'], step, pivot, axis_out, 600, 1000,
                                  toward=other.outputs['Location'])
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


DIST_GRID, DIST_SHAPE, DIST_FALLOFF = "DNMT Distribute Grid", "DNMT Distribute Shape", "DNMT Distribute Falloff"
DIST_LAYOUT = "DNMT Distribute Layout"
DISTRIBUTE = "DNMT Distribute"
TAU = math.tau


class Calc:
    """Math nodes placed in columns: ``f(op, a, b)`` with sockets or numbers, returns the output."""

    def __init__(self, t, x, y, rows=4, dx=200, dy=190):
        self.t, self.x0, self.y0, self.rows, self.dx, self.dy, self.k = t, x, y, rows, dx, dy, 0

    def at(self):
        col, row = divmod(self.k, self.rows)
        self.k += 1
        return self.x0 + col * self.dx, self.y0 - row * self.dy

    def put(self, socket, value):
        if isinstance(value, (int, float)):
            socket.default_value = value
        elif value is not None:
            self.t.link(value, socket)

    def f(self, op, a, b=None, c=None, label=""):
        x, y = self.at()
        node = self.t.node('ShaderNodeMath', x, y, label, operation=op)
        self.put(node.inputs[0], a)
        self.put(node.inputs[1], b)
        self.put(node.inputs[2], c)
        return node.outputs[0]

    def v(self, op, a, b=None, label=""):
        x, y = self.at()
        node = self.t.node('ShaderNodeVectorMath', x, y, label, operation=op)
        self.put(node.inputs[0], a)
        self.put(node.inputs[1], b)
        return node.outputs[0] if op not in ('DOT_PRODUCT', 'LENGTH', 'DISTANCE') else node.outputs['Value']

    def xyz(self, x_, y_, z_, label=""):
        x, y = self.at()
        node = self.t.node('ShaderNodeCombineXYZ', x, y, label)
        for socket, value in zip(node.inputs, (x_, y_, z_)):
            self.put(socket, value)
        return node.outputs[0]

    def split(self, vector, label=""):
        x, y = self.at()
        node = self.t.node('ShaderNodeSeparateXYZ', x, y, label)
        self.t.link(vector, node.inputs[0])
        return node.outputs

    def pick(self, data_type, index, values, label=""):
        """Index Switch: values[index]."""
        x, y = self.at()
        self.k += 1                                     # a tall node: two places
        node = self.t.node('GeometryNodeIndexSwitch', x, y, label, data_type=data_type)
        while len(node.index_switch_items) < len(values):
            node.index_switch_items.new()
        self.put(node.inputs[0], index)
        for k, value in enumerate(values):
            if isinstance(value, (tuple, list)):
                node.inputs[k + 1].default_value = value
            else:
                self.put(node.inputs[k + 1], value)
        return node.outputs[0]

    def switch(self, data_type, flag, off, on, label=""):
        x, y = self.at()
        node = self.t.node('GeometryNodeSwitch', x, y, label, input_type=data_type)
        self.put(node.inputs['Switch'], flag)
        for socket, value in ((node.inputs[1], off), (node.inputs[2], on)):
            if isinstance(value, (tuple, list)):
                socket.default_value = value
            else:
                self.put(socket, value)
        return node.outputs[0]

    def compare(self, op, a, b, label=""):
        x, y = self.at()
        node = self.t.node('FunctionNodeCompare', x, y, label, data_type='FLOAT', operation=op)
        self.put(node.inputs[0], a)
        self.put(node.inputs[1], b)
        return node.outputs[0]

    def logic(self, op, a, b=None, label=""):
        x, y = self.at()
        node = self.t.node('FunctionNodeBooleanMath', x, y, label, operation=op)
        self.put(node.inputs[0], a)
        self.put(node.inputs[1], b)
        return node.outputs[0]


def menu_index(t, x, y, name, items):
    """A menu input as 0, 1, 2... (one Menu Switch per menu input, see build_mesh_boolean)."""
    given = t.inputs(x, y, name)
    node = t.menu(x + 200, y, 'INT', items, name)
    for k in range(len(items)):
        node.inputs[k + 1].default_value = k
    t.link(given.outputs[name], node.inputs[0])
    return node.outputs[0]


def build_dist_layout(name):
    """Columns, rows and steps from the type, the shape and the fill."""
    t = Tree(name, "Columns, rows and steps of the grid from Type / Shape / Fill (used inside DNMT Distribute)",
             geometry=False)
    for out, kind in (("Columns", 'Int'), ("Rows", 'Int'), ("Column Step", 'Float'), ("Row Step", 'Float'),
                      ("Row Shift", 'Float'), ("Corner", 'Bool')):
        t.socket(out, kind, in_out='OUTPUT')
    t.socket("Type", 'Int', description="0 Square, 1 Diagonal, 2 Hexagonal")
    t.socket("Shape", 'Int', description="0 Flat, 1 Cylinder, 2 Disc")
    t.socket("Fill", 'Int', description="0 Count, 1 Size")
    t.socket("Anchor", 'Int', description="0 Center, 1 Corner")
    t.socket("X Count", 'Int', default_value=5)
    t.socket("Y Count", 'Int', default_value=5)
    t.socket("Width", 'Float', default_value=4.0)
    t.socket("Height", 'Float', default_value=4.0)
    t.socket("Spacing", 'Float', default_value=1.0)
    t.socket("Spacing Y", 'Float', default_value=0.0, description="0: the same as Spacing")
    t.socket("Radius", 'Float', default_value=2.0)

    t.step("Type: row step and shift (rows Spacing Y apart, 0: Spacing)")
    given = t.inputs(0, 0, "Type", "Spacing", "Spacing Y")
    c = Calc(t, 220, 0, dx=230, dy=210)
    own_y = c.compare('GREATER_THAN', given.outputs["Spacing Y"], 0.0, "Spacing Y set")
    spacing_y = c.switch(FLOAT, own_y, given.outputs["Spacing"], given.outputs["Spacing Y"], "Row Spacing")
    row_f = c.pick(FLOAT, given.outputs["Type"], (1.0, 0.5, math.sqrt(3) / 2), "Row Step / Spacing")
    shift = c.pick(FLOAT, given.outputs["Type"], (0.0, 0.5, 0.5), "Row Shift")
    row_step = c.f('MULTIPLY', spacing_y, row_f, label="Row Step")

    t.step("Fill: Count, or as many as fit in Width x Height (Disc: rings in Width / 2)")
    given = t.inputs(800, 0, "Fill", "Shape", "X Count", "Y Count", "Width", "Height", "Spacing")
    g = given.outputs
    c = Calc(t, 1050, 0, dx=230, dy=210)
    fit_x = c.f('ADD', c.f('FLOOR', c.f('DIVIDE', g["Width"], g["Spacing"])), 1.0, label="Columns in Width")
    fit_y = c.f('ADD', c.f('FLOOR', c.f('DIVIDE', g["Height"], row_step)), 1.0, label="Rows in Height")
    fit_r = c.f('ADD', c.f('FLOOR', c.f('DIVIDE', c.f('MULTIPLY', g["Width"], 0.5), row_step)), 1.0, label="Rings in Width")
    is_disc = c.compare('EQUAL', g["Shape"], 2.0, "Disc")
    fit_rows = c.switch(FLOAT, is_disc, fit_y, fit_r)
    sized = c.compare('EQUAL', g["Fill"], 1.0, "Fill: Size")
    cols = c.switch(FLOAT, sized, g["X Count"], fit_x, "Columns")
    rows = c.switch(FLOAT, sized, g["Y Count"], fit_rows, "Rows")

    t.step("Shape: Cylinder - columns all around (no seam); Disc - the widest ring")
    given = t.inputs(2200, 0, "Shape", "Spacing", "Radius", "Anchor")
    g = given.outputs
    c = Calc(t, 2450, 0, dx=230, dy=210)
    around = c.f('MAXIMUM', c.f('ROUND', c.f('DIVIDE', c.f('MULTIPLY', g["Radius"], TAU), g["Spacing"])), 3.0,
                 label="Around the Cylinder")
    arc = c.f('DIVIDE', c.f('MULTIPLY', g["Radius"], TAU), around, label="Arc Step")
    widest = c.f('ADD', c.f('ROUND', c.f('DIVIDE', c.f('MULTIPLY', c.f('MULTIPLY', c.f('SUBTRACT', rows, 1.0), row_step),
                                                                 TAU), g["Spacing"])), 1.0, label="Widest Ring")
    cols = c.pick(FLOAT, g["Shape"], (cols, around, widest), "Columns")
    col_step = c.pick(FLOAT, g["Shape"], (g["Spacing"], arc, g["Spacing"]), "Column Step")
    corner = c.logic('OR', c.compare('EQUAL', g["Anchor"], 1.0), c.compare('EQUAL', g["Shape"], 2.0), "Corner (Disc: always)")

    t.step(None)
    out = t.node('NodeGroupOutput', 3800, 0)
    for key, value in (("Columns", cols), ("Rows", rows), ("Column Step", col_step), ("Row Step", row_step),
                       ("Row Shift", shift), ("Corner", corner)):
        t.link(value, out.inputs[key])
    t.group.is_modifier = False
    t.group.use_fake_user = True




def build_dist_grid(name):
    t = Tree(name, "Points of a grid: Columns x Rows, odd rows shifted (used inside DNMT Distribute)", geometry=False)
    t.socket("Points", 'Geometry', in_out='OUTPUT')
    t.socket("Columns", 'Int', default_value=5, min_value=1)
    t.socket("Rows", 'Int', default_value=5, min_value=1)
    t.socket("Column Step", 'Float', default_value=1.0, subtype='DISTANCE')
    t.socket("Row Step", 'Float', default_value=1.0, subtype='DISTANCE')
    t.socket("Row Shift", 'Float', default_value=0.0, subtype='FACTOR', description="Odd rows move by this part of a column step")
    t.socket("Corner", 'Bool', default_value=False, description="Off: centered, a point at the origin (extra row / column "
             "to +X / +Y). On: the grid starts at the origin")

    t.step("Column and row of every point (0 at the origin)")
    given = t.inputs(0, 0, "Columns", "Rows", "Corner")
    cols, rows, corner = given.outputs["Columns"], given.outputs["Rows"], given.outputs["Corner"]
    index = t.node('GeometryNodeInputIndex', 0, -260)
    c = Calc(t, 220, 0)
    row = c.f('FLOOR', c.f('DIVIDE', index.outputs[0], cols), label="Row")
    col = c.f('SUBTRACT', index.outputs[0], c.f('MULTIPLY', row, cols), label="Column")
    mid_c = c.switch(FLOAT, corner, c.f('FLOOR', c.f('MULTIPLY', c.f('SUBTRACT', cols, 1), 0.5)), 0.0, "Center Column")
    mid_r = c.switch(FLOAT, corner, c.f('FLOOR', c.f('MULTIPLY', c.f('SUBTRACT', rows, 1), 0.5)), 0.0, "Center Row")
    dc = c.f('SUBTRACT', col, mid_c, label="Column from origin")
    dr = c.f('SUBTRACT', row, mid_r, label="Row from origin")

    t.step("Position")
    steps = t.inputs(1800, 0, "Column Step", "Row Step", "Row Shift")
    c = Calc(t, 2000, 0)
    odd = c.f('FLOORED_MODULO', dr, 2.0, label="Odd Row")
    u = c.f('MULTIPLY', c.f('MULTIPLY_ADD', odd, steps.outputs["Row Shift"], dc), steps.outputs["Column Step"], label="X")
    v = c.f('MULTIPLY', dr, steps.outputs["Row Step"], label="Y")
    position = c.xyz(u, v, 0.0)
    count = c.f('MULTIPLY', cols, rows, label="Columns x Rows")
    points = t.node('GeometryNodePoints', 2800, 200)
    t.link(count, points.inputs['Count'])
    t.link(position, points.inputs['Position'])
    keep = []
    geometry = points.outputs[0]
    for k, (attr, value) in enumerate((("dnmt_col", dc), ("dnmt_row", dr))):
        store = t.node('GeometryNodeStoreNamedAttribute', 3000 + k * 200, 200, "", data_type='INT', domain='POINT')
        store.inputs['Name'].default_value = attr
        t.link(geometry, store.inputs['Geometry'])
        t.link(value, store.inputs['Value'])
        geometry = store.outputs[0]
    t.finish(geometry, 3440, 200, internal=True)


def build_dist_shape(name):
    t = Tree(name, "Flat grid, the grid wrapped into a cylinder, or rings of a disc; stores the copies' rotation "
                   "(used inside DNMT Distribute)", geometry=False)
    t.socket("Points", 'Geometry', in_out='OUTPUT')
    t.socket("Points", 'Geometry')
    t.socket("Shape", 'Int', default_value=0, min_value=0, max_value=2, description="0 Flat, 1 Cylinder, 2 Disc")
    t.socket("Radius", 'Float', default_value=2.0, subtype='DISTANCE')
    t.socket("Spacing", 'Float', default_value=1.0, subtype='DISTANCE')
    t.socket("Row Step", 'Float', default_value=1.0, subtype='DISTANCE')
    t.socket("Row Shift", 'Float', default_value=0.0, subtype='FACTOR')

    t.step("Grid point")
    pos = t.node('GeometryNodeInputPosition', 0, 0)
    attrs = []
    for k, attr in enumerate(("dnmt_col", "dnmt_row")):
        node = t.node('GeometryNodeInputNamedAttribute', 0, -120 - k * 140, "", data_type='INT')
        node.inputs['Name'].default_value = attr
        attrs.append(node.outputs['Attribute'])
    col, row = attrs
    c = Calc(t, 220, 0)
    flat = c.split(pos.outputs[0], "Grid X / Y")

    t.step("Cylinder: X goes around (arc length), Y along the axis; copies face out")
    given = t.inputs(600, -700, "Radius")
    c = Calc(t, 800, -700)
    theta = c.f('DIVIDE', flat[0], given.outputs["Radius"], label="Angle")
    cyl = c.xyz(c.f('MULTIPLY', c.f('COSINE', theta), given.outputs["Radius"]),
                c.f('MULTIPLY', c.f('SINE', theta), given.outputs["Radius"]), flat[1], "On the Cylinder")
    cyl_rot = c.xyz(math.pi / 2, 0.0, c.f('ADD', theta, math.pi / 2), "Face Out")

    t.step("Disc: rings Row Step apart, about Spacing between copies on a ring, no seam")
    given = t.inputs(600, -1500, "Spacing", "Row Step", "Row Shift")
    c = Calc(t, 800, -1500)
    rho = c.f('MULTIPLY', row, given.outputs["Row Step"], label="Ring Radius")
    on_ring = c.f('MAXIMUM', c.f('ROUND', c.f('DIVIDE', c.f('MULTIPLY', rho, TAU), given.outputs["Spacing"])), 1.0,
                  label="Copies on the Ring")
    odd = c.f('FLOORED_MODULO', row, 2.0, label="Odd Ring")
    angle = c.f('MULTIPLY', c.f('MULTIPLY_ADD', odd, given.outputs["Row Shift"], col),
                c.f('DIVIDE', TAU, on_ring), label="Angle")
    disc = c.xyz(c.f('MULTIPLY', c.f('COSINE', angle), rho), c.f('MULTIPLY', c.f('SINE', angle), rho), 0.0, "On the Ring")
    disc_rot = c.xyz(0.0, 0.0, angle, "Along the Ring")
    extra = c.compare('GREATER_EQUAL', col, on_ring, "Past the Ring")

    t.step("Pick the shape")
    shape = t.inputs(2400, 300, "Shape")
    c = Calc(t, 2600, 300)
    where = c.pick('VECTOR', shape.outputs["Shape"], (pos.outputs[0], cyl, disc), "Position")
    turn = c.pick('VECTOR', shape.outputs["Shape"], ((0.0, 0.0, 0.0), cyl_rot, disc_rot), "Rotation (Euler)")
    is_disc = c.compare('EQUAL', shape.outputs["Shape"], 2.0, "Disc")
    drop_it = c.logic('AND', is_disc, extra)
    points = t.inputs(3000, 600, "Points")
    drop = t.node('GeometryNodeDeleteGeometry', 3300, 600, "Disc: past the ring", domain='POINT')
    t.link(points.outputs["Points"], drop.inputs['Geometry'])
    t.link(drop_it, drop.inputs['Selection'])
    store = t.node('GeometryNodeStoreNamedAttribute', 3500, 600, "Copy Rotation (before the move: it reads the grid "
                   "position)", data_type='FLOAT_VECTOR', domain='POINT')
    store.inputs['Name'].default_value = "dnmt_euler"
    t.link(drop.outputs[0], store.inputs['Geometry'])
    t.link(turn, store.inputs['Value'])
    place = t.node('GeometryNodeSetPosition', 3750, 600)
    t.link(store.outputs[0], place.inputs['Geometry'])
    t.link(where, place.inputs['Position'])
    t.finish(place.outputs[0], 3940, 600, internal=True)


def build_dist_falloff(name):
    t = Tree(name, "Size of the copies by an axis or by the inside of Proximity, small ones removed "
                   "(used inside DNMT Distribute)", geometry=False)
    t.socket("Instances", 'Geometry', in_out='OUTPUT')
    t.socket("Instances", 'Geometry')
    t.socket("Falloff", 'Int', default_value=0, min_value=0, max_value=2, description="0 None, 1 Axis, 2 Object")
    t.socket("Direction", 'Vector', default_value=(1.0, 0.0, 0.0))
    t.socket("Start", 'Float', default_value=0.0, subtype='DISTANCE')
    t.socket("End", 'Float', default_value=4.0, subtype='DISTANCE')
    t.socket("Proximity", 'Geometry')
    t.socket("Fade", 'Float', default_value=1.0, min_value=0.0, subtype='DISTANCE')
    t.socket("Invert", 'Bool', default_value=False)
    t.socket("Min Size", 'Float', default_value=0.0, min_value=0.0)
    t.socket("Max Size", 'Float', default_value=1.0, min_value=0.0)
    t.socket("Freeze Z", 'Bool', default_value=False)
    t.socket("Cull Below", 'Float', default_value=0.01, min_value=0.0, max_value=1.0, subtype='FACTOR')

    pos = t.node('GeometryNodeInputPosition', 0, 0)

    t.step("Axis: 0 at Start, 1 at End")
    given = t.inputs(200, -200, "Direction", "Start", "End")
    c = Calc(t, 400, -200)
    along = c.v('DOT_PRODUCT', pos.outputs[0], c.v('NORMALIZE', given.outputs["Direction"]), "Along the Axis")
    ramp = t.node('ShaderNodeMapRange', 800, -200, "Start..End to 0..1")
    t.link(along, ramp.inputs['Value'])
    t.link(given.outputs["Start"], ramp.inputs['From Min'])
    t.link(given.outputs["End"], ramp.inputs['From Max'])
    by_axis = ramp.outputs['Result']

    t.step("Object: closed mesh or closed curve (filled, as a tall prism)")
    given = t.inputs(200, -800, "Proximity")
    parts = t.node('GeometryNodeSeparateComponents', 400, -800)
    t.link(given.outputs["Proximity"], parts.inputs[0])
    fill = t.node('GeometryNodeFillCurve', 600, -950)
    fill.inputs['Mode'].default_value = 'N-gons'
    t.link(parts.outputs['Curve'], fill.inputs[0])
    prism = t.node('GeometryNodeExtrudeMesh', 800, -950)
    prism.inputs['Offset Scale'].default_value = 2000.0
    t.link(fill.outputs[0], prism.inputs['Mesh'])
    down = t.node('GeometryNodeTransform', 1000, -950, "Centered")
    down.inputs['Translation'].default_value = (0.0, 0.0, -1000.0)
    t.link(prism.outputs['Mesh'], down.inputs['Geometry'])
    closed = t.node('GeometryNodeJoinGeometry', 1200, -800)
    t.link(down.outputs[0], closed.inputs[0])
    t.link(parts.outputs['Mesh'], closed.inputs[0])
    near = t.node('GeometryNodeProximity', 1400, -700, target_element='FACES')
    t.link(closed.outputs[0], near.inputs[0])
    normal = t.node('GeometryNodeInputNormal', 1400, -1000)
    side = t.node('GeometryNodeSampleNearestSurface', 1600, -950, "Normal there", data_type='FLOAT_VECTOR')
    t.link(closed.outputs[0], side.inputs['Mesh'])
    t.link(normal.outputs['Normal'], side.inputs['Value'])
    faces = t.node('GeometryNodeAttributeDomainSize', 1600, -1250, component='MESH')
    t.link(closed.outputs[0], faces.inputs[0])
    fade = t.inputs(1600, -600, "Fade")
    c = Calc(t, 1900, -700)
    out_dir = c.v('SUBTRACT', pos.outputs[0], near.outputs['Position'], "From the Surface")
    inside = c.compare('LESS_THAN', c.v('DOT_PRODUCT', out_dir, side.outputs[0]), 0.0, "Inside")
    deep = c.f('DIVIDE', near.outputs['Distance'], c.f('MAXIMUM', fade.outputs["Fade"], 1e-6))
    deep = c.f('MINIMUM', deep, 1.0, label="Inside: 0 at the edge, 1 after Fade")
    by_object = c.switch(FLOAT, inside, 0.0, deep)
    none = c.compare('EQUAL', faces.outputs['Face Count'], 0.0, "No Object")
    by_object = c.switch(FLOAT, none, by_object, 1.0, "No object: full size")

    t.step("Size")
    given = t.inputs(2900, 0, "Falloff", "Invert", "Min Size", "Max Size", "Freeze Z")
    c = Calc(t, 3100, 0)
    amount = c.pick(FLOAT, given.outputs["Falloff"], (1.0, by_axis, by_object), "0..1")
    flipped = c.f('SUBTRACT', 1.0, amount)
    used = c.logic('AND', given.outputs["Invert"], c.compare('GREATER_THAN', given.outputs["Falloff"], 0.0))
    amount = c.switch(FLOAT, used, amount, flipped, "Invert")
    size = c.f('MULTIPLY_ADD', amount, c.f('SUBTRACT', given.outputs["Max Size"], given.outputs["Min Size"]),
               given.outputs["Min Size"], label="Size")
    scale = c.switch(VECTOR, given.outputs["Freeze Z"], c.xyz(size, size, size), c.xyz(size, size, 1.0), "Freeze Z")

    t.step("Scale; remove the ones below Cull Below x Max Size")
    given2 = t.inputs(4000, 500, "Instances", "Cull Below", "Max Size")
    grow = t.node('GeometryNodeScaleInstances', 4300, 500)
    t.link(given2.outputs["Instances"], grow.inputs['Instances'])
    t.link(scale, grow.inputs['Scale'])
    c = Calc(t, 4300, 150)
    tiny = c.compare('LESS_THAN', size, c.f('MULTIPLY', given2.outputs["Cull Below"], given2.outputs["Max Size"]), "Too Small")
    cull = t.node('GeometryNodeDeleteGeometry', 4700, 500, "Cull", domain='INSTANCE')
    t.link(grow.outputs[0], cull.inputs['Geometry'])
    t.link(tiny, cull.inputs['Selection'])
    t.finish(cull.outputs[0], 4920, 500, internal=True)


def build_distribute(name):
    t = Tree(name, "Copies of this object on a grid, a cylinder or a disc, sized by an axis or by an object "
                   "(DNMT Distribute Grid -> Shape -> Falloff -> Place)")
    grid = t.panel("Grid")
    kind = t.socket("Type", 'Menu', grid, description="Square: rows Spacing apart. Diagonal: half as far, every other "
                    "row shifted half a step. Hexagonal: rows 0.866 x Spacing, every other row shifted half a step")
    fill = t.socket("Fill", 'Menu', grid, description="Count: X / Y Count copies. Size: as many as fit in Width x Height "
                    "(Disc: Width across)")
    t.socket("X Count", 'Int', grid, default_value=5, min_value=1, max_value=1000)
    t.socket("Y Count", 'Int', grid, default_value=5, min_value=1, max_value=1000, description="Rows (Disc: rings)")
    t.socket("Width", 'Float', grid, default_value=4.0, min_value=0.0, subtype='DISTANCE')
    t.socket("Height", 'Float', grid, default_value=4.0, min_value=0.0, subtype='DISTANCE')
    t.socket("Spacing", 'Float', grid, default_value=1.0, min_value=0.001, subtype='DISTANCE',
             description="Between neighbour copies in a row (along X; on a cylinder: around it)")
    t.socket("Spacing Y", 'Float', grid, default_value=0.0, min_value=0.0, subtype='DISTANCE',
             description="Between the rows (along Y; Disc: between the rings) - for long shapes. "
                         "0: the same as Spacing")
    anchor = t.socket("Anchor", 'Menu', grid, description="Center: a copy at the origin, the grid around it "
                      "(an extra row / column goes to +X / +Y). Corner: the grid starts at the origin")
    shape_p = t.panel("Shape", closed=True)
    shape = t.socket("Shape", 'Menu', shape_p, description="Flat grid; Cylinder: the grid wrapped around the axis "
                     "(columns all around, no seam); Disc: rings around the axis")
    t.socket("Radius", 'Float', shape_p, default_value=2.0, min_value=0.001, subtype='DISTANCE')
    axis = t.socket("Axis", 'Menu', shape_p, description="Normal of the grid / disc, axis of the cylinder: local X / Y / Z "
                    "(of Axis Object when it is set)")
    t.socket("Axis Object", 'Object', shape_p, description="Its origin and axes place the shape. Not an object this one "
             "cuts or joins (dependency cycle)")
    size_p = t.panel("Size", closed=True)
    falloff = t.socket("Falloff", 'Menu', size_p, description="None: all Max Size. Axis: from Min at Start to Max at End "
                       "along a local axis. Object: Min outside Proximity Object and on its edge, Max deeper than Fade")
    f_axis = t.socket("Falloff Axis", 'Menu', size_p)
    t.socket("Start", 'Float', size_p, default_value=0.0, subtype='DISTANCE')
    t.socket("End", 'Float', size_p, default_value=4.0, subtype='DISTANCE')
    t.socket("Proximity Object", 'Object', size_p, description="Closed mesh or closed curve. Not an object this one "
             "cuts or joins (dependency cycle)")
    t.socket("Fade", 'Float', size_p, default_value=1.0, min_value=0.0, subtype='DISTANCE',
             description="From the edge inwards: how deep the copies reach Max Size")
    t.socket("Invert", 'Bool', size_p, default_value=False)
    t.socket("Min Size", 'Float', size_p, default_value=0.0, min_value=0.0)
    t.socket("Max Size", 'Float', size_p, default_value=1.0, min_value=0.0)
    t.socket("Freeze Z", 'Bool', size_p, default_value=False, description="Do not scale the copies along their Z")
    t.socket("Cull Below", 'Float', size_p, default_value=0.01, min_value=0.0, max_value=1.0, subtype='FACTOR',
             description="Copies smaller than this part of Max Size are removed")
    out_p = t.panel("Output", closed=True)
    t.socket("Realize", 'Bool', out_p, default_value=True, description="On: one mesh (for booleans). Off: instances "
             "(light, for decor)")
    merge_panel(t)

    t.step("Grid numbers (DNMT Distribute Layout)")
    layout = t.subgroup(DIST_LAYOUT, 450, 0)
    for k, (name, items) in enumerate((("Type", ("Square", "Diagonal", "Hexagonal")), ("Shape", ("Flat", "Cylinder", "Disc")),
                                       ("Fill", ("Count", "Size")), ("Anchor", ("Center", "Corner")))):
        t.link(menu_index(t, 0, -k * 200, name, items), layout.inputs[name])
    given = t.inputs(200, -800, "X Count", "Y Count", "Width", "Height", "Spacing", "Spacing Y", "Radius")
    g = given.outputs
    for name in ("X Count", "Y Count", "Width", "Height", "Spacing", "Spacing Y", "Radius"):
        t.link(g[name], layout.inputs[name])
    shape_i = layout.inputs["Shape"].links[0].from_socket
    lo = layout.outputs
    cols, rows, col_step, row_step, shift, from_corner = (lo["Columns"], lo["Rows"], lo["Column Step"], lo["Row Step"],
                                                          lo["Row Shift"], lo["Corner"])

    t.step("Grid -> Shape (DNMT Distribute Grid, DNMT Distribute Shape)")
    grid_n = t.subgroup(DIST_GRID, 900, 0)
    for key, value in (("Columns", cols), ("Rows", rows), ("Column Step", col_step), ("Row Step", row_step),
                       ("Row Shift", shift), ("Corner", from_corner)):
        t.link(value, grid_n.inputs[key])
    shape_n = t.subgroup(DIST_SHAPE, 1150, 0)
    t.link(grid_n.outputs[0], shape_n.inputs["Points"])
    for key, value in (("Shape", shape_i), ("Radius", g["Radius"]), ("Spacing", g["Spacing"]),
                       ("Row Step", row_step), ("Row Shift", shift)):
        t.link(value, shape_n.inputs[key])

    t.step("Place: this object's geometry on the points, turned to the axis")
    this = t.inputs(1400, 250, "Geometry")
    rot_attr = t.node('GeometryNodeInputNamedAttribute', 1400, -150, "", data_type='FLOAT_VECTOR')
    rot_attr.inputs['Name'].default_value = "dnmt_euler"
    euler = t.node('FunctionNodeEulerToRotation', 1600, -150)
    t.link(rot_attr.outputs['Attribute'], euler.inputs[0])
    put = t.node('GeometryNodeInstanceOnPoints', 1800, 100)
    t.link(shape_n.outputs[0], put.inputs['Points'])
    t.link(this.outputs["Geometry"], put.inputs['Instance'])
    t.link(euler.outputs[0], put.inputs['Rotation'])
    geometry = put.outputs[0]
    for k, attr in enumerate(("dnmt_col", "dnmt_row", "dnmt_euler")):
        node = t.node('GeometryNodeRemoveAttribute', 2000 + k * 200, 100)
        node.inputs['Name'].default_value = attr
        t.link(geometry, node.inputs['Geometry'])
        geometry = node.outputs[0]
    axis_i = menu_index(t, 2000, -200, "Axis", AXES)
    c = Calc(t, 2400, -200)
    tilt = c.pick(VECTOR, axis_i, ((0.0, math.pi / 2, 0.0), (-math.pi / 2, 0.0, 0.0), (0.0, 0.0, 0.0)), "Z to the Axis")
    turn = t.node('GeometryNodeTransform', 2700, 100, "Local Axis")
    t.link(geometry, turn.inputs['Geometry'])
    t.link(tilt, turn.inputs['Rotation'])
    owner = t.inputs(2700, -250, "Axis Object")
    info = t.node('GeometryNodeObjectInfo', 2900, -200, "Axis Object", transform_space='RELATIVE')
    t.link(owner.outputs["Axis Object"], info.inputs['Object'])
    placed = t.node('GeometryNodeTransform', 3150, 100, "At the Axis Object")
    t.link(turn.outputs[0], placed.inputs['Geometry'])
    t.link(info.outputs['Location'], placed.inputs['Translation'])
    t.link(info.outputs['Rotation'], placed.inputs['Rotation'])

    t.step("Size (DNMT Distribute Falloff)")
    f_i = menu_index(t, 3400, -200, "Falloff", ("None", "Axis", "Object"))
    fa_i = menu_index(t, 3400, -400, "Falloff Axis", AXES)
    c = Calc(t, 3800, -400)
    direction = c.pick(VECTOR, fa_i, ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)), "Direction")
    prox = t.inputs(3400, -700, "Proximity Object")
    prox_info = t.node('GeometryNodeObjectInfo', 3600, -700, "Proximity Object", transform_space='RELATIVE')
    t.link(prox.outputs["Proximity Object"], prox_info.inputs['Object'])
    rest = t.inputs(3800, -900, "Start", "End", "Fade", "Invert", "Min Size", "Max Size", "Freeze Z", "Cull Below")
    size_n = t.subgroup(DIST_FALLOFF, 4100, 100)
    t.link(placed.outputs[0], size_n.inputs["Instances"])
    t.link(f_i, size_n.inputs["Falloff"])
    t.link(direction, size_n.inputs["Direction"])
    t.link(prox_info.outputs['Geometry'], size_n.inputs["Proximity"])
    for key in ("Start", "End", "Fade", "Invert", "Min Size", "Max Size", "Freeze Z", "Cull Below"):
        t.link(rest.outputs[key], size_n.inputs[key])

    t.step("Realize (one mesh) or instances; Merge by Distance on the mesh")
    flag = t.inputs(4400, 300, "Realize")
    real = t.node('GeometryNodeRealizeInstances', 4600, 100)
    t.link(size_n.outputs[0], real.inputs['Geometry'])
    pick = t.node('GeometryNodeSwitch', 4800, 200, "Realize?", input_type=GEOMETRY)
    t.link(flag.outputs["Realize"], pick.inputs['Switch'])
    t.link(size_n.outputs[0], pick.inputs['False'])
    t.link(real.outputs[0], pick.inputs['True'])
    merge = t.inputs(4800, 450, "Merge by Distance")
    both = t.node('FunctionNodeBooleanMath', 5000, 450, "Merge and Realize", operation='AND')
    t.link(merge.outputs["Merge by Distance"], both.inputs[0])
    t.link(flag.outputs["Realize"], both.inputs[1])
    result = t.weld(pick.outputs[0], 5100, 200, toggle=both.outputs[0])
    t.finish(result, 5800, 200)
    kind.default_value, fill.default_value, anchor.default_value = "Square", "Count", "Center"
    shape.default_value, axis.default_value = "Flat", "Z"
    falloff.default_value, f_axis.default_value = "None", "X"




# --- Surface Insert / Support Boolean ---------------------------------------------------------

INSERT_SLOTS = 5
INSERT_OBJECTS, INDEX_BOOLEAN = "DNMT Insert Objects", "DNMT Index Boolean"
EVEN_OFFSET, IMPRINT = "DNMT Even Offset", "DNMT Imprint"
SURFACE_INSERT, SUPPORT_BOOLEAN = "DNMT Surface Insert", "DNMT Support Boolean"
SOLVERS = ("Exact", "Float", "Manifold")          # the order of nodes.MENUS_OF["Solver"]
TEMP = "dnmt_si_"                                   # prefix of the attributes these groups remove at the end


class Flow(Calc):
    """Calc that also places any node: ``n(kind, label, [(input, socket or value)], **props)``."""

    def put(self, socket, value):
        if isinstance(value, (tuple, list, str)):
            socket.default_value = value
        else:
            super().put(socket, value)

    def n(self, kind, label="", ins=(), **props):
        x, y = self.at()
        node = self.t.node(kind, x, y, label, **props)
        for key, value in ins:
            self.put(node.inputs[key], value)
        return node

    def attr(self, name, data_type='FLOAT'):
        return self.n('GeometryNodeInputNamedAttribute', name, [('Name', name)], data_type=data_type).outputs['Attribute']

    def store(self, geometry, name, value, data_type='FLOAT', domain='POINT', selection=None):
        ins = [('Geometry', geometry), ('Name', name), ('Value', value)]
        if selection is not None:
            ins.append(('Selection', selection))
        return self.n('GeometryNodeStoreNamedAttribute', name if isinstance(name, str) else "", ins, data_type=data_type, domain=domain).outputs[0]

    def on(self, domain, data_type, value, label=""):
        """Evaluate on Domain."""
        return self.n('GeometryNodeFieldOnDomain', label, [('Value', value)], domain=domain, data_type=data_type).outputs[0]

    def touches_open_edge(self, domain, label=""):
        """Point / face with at least one edge of a single face (compared on the edges, then carried over)."""
        count = self.n('GeometryNodeInputMeshEdgeNeighbors').outputs['Face Count']
        edge = self.on('EDGE', 'FLOAT', self.switch(FLOAT, self.compare('EQUAL', count, 1.0), 0.0, 1.0), "Open edge (on edges)")
        return self.compare('GREATER_THAN', self.on(domain, 'FLOAT', edge), 0.0, label)

    def by_island(self, kind, value, group, data_type='FLOAT', out=0, label=""):
        node = self.n(kind, label, [('Value', value), ('Group ID', group)], data_type=data_type, domain='POINT')
        return node.outputs[out]

    def remove_temp(self, geometry):
        node = self.n('GeometryNodeRemoveAttribute', "Remove " + TEMP + "*",
                      [('Geometry', geometry), ('Pattern Mode', 'Wildcard'), ('Name', TEMP + "*")])
        return node.outputs[0]


def object_sockets(t, what, panel_closed=False):
    t.socket("Collection", 'Collection', description=f"Every object of the collection is {what}. This object must not be in it")
    panel = t.panel("Objects", closed=panel_closed)
    slots = [f"Object {i + 1}" for i in range(INSERT_SLOTS)]
    for slot in slots:
        t.socket(slot, 'Object', panel)
    return slots


def objects_node(t, slots, x, y):
    """DNMT Insert Objects fed by this group's Collection and Object slots."""
    t.step("Objects (DNMT Insert Objects)")
    given = t.inputs(x, y, "Collection", *slots)
    node = t.subgroup(INSERT_OBJECTS, x + 260, y)
    for name in ("Collection", *slots):
        t.link(given.outputs[name], node.inputs[name])
    return node.outputs[0]


def build_insert_objects(name):
    t = Tree(name, "Meshes of the Object slots and the collection in this object's space; every point stores "
                   f"{TEMP}down = the local -Z of its object (used inside DNMT Surface Insert / Support Boolean)",
             geometry=False)
    t.socket("Geometry", 'Geometry', in_out='OUTPUT')
    t.socket("Collection", 'Collection')
    slots = [f"Object {i + 1}" for i in range(INSERT_SLOTS)]
    for slot in slots:
        t.socket(slot, 'Object')

    t.step("Objects and the collection as instances (their transform relative to this object)")
    given = t.inputs(0, 0, "Collection", *slots)
    joined = t.node('GeometryNodeJoinGeometry', 560, -100, "All")
    for i, slot in enumerate(slots):
        info = t.node('GeometryNodeObjectInfo', 260, -i * 45, slot, transform_space='RELATIVE')
        info.inputs['As Instance'].default_value = True
        info.hide = True
        for socket in (*info.inputs, *info.outputs):
            socket.hide = socket.name not in {'Object', 'Geometry'}
        t.link(given.outputs[slot], info.inputs['Object'])
        t.link(info.outputs['Geometry'], joined.inputs[0])
    collection = t.node('GeometryNodeCollectionInfo', 260, -300, transform_space='RELATIVE')
    collection.inputs['Separate Children'].default_value = True
    t.link(given.outputs["Collection"], collection.inputs['Collection'])
    t.link(collection.outputs[0], joined.inputs[0])

    t.step("Local -Z of every object, stored before Realize")
    c = Flow(t, 800, -100, rows=3, dx=220)
    rotation = c.n('GeometryNodeInputInstanceRotation').outputs[0]
    down = c.n('FunctionNodeRotateVector', "-Z of the object", [('Vector', (0.0, 0.0, -1.0)), ('Rotation', rotation)])
    geometry = c.store(joined.outputs[0], TEMP + "down", down.outputs[0], 'FLOAT_VECTOR', 'INSTANCE')
    real = c.n('GeometryNodeRealizeInstances', "", [('Geometry', geometry)])
    mesh = c.n('GeometryNodeSeparateComponents', "Meshes only", [('Geometry', real.outputs[0])])
    t.finish(mesh.outputs['Mesh'], 1700, -100, internal=True)


def build_index_boolean(name):
    """Boolean by numbers (Operation 0 Difference 1 Union 2 Intersect; Solver 0 Exact 1 Float 2 Manifold).
    Manifold gives nothing on an open mesh: Exact (hole tolerant) is used then. Only the picked
    branch is computed."""
    t = Tree(name, "Boolean of the geometry with Cutter by numbers: Operation 0 Difference / 1 Union / 2 Intersect, "
                   "Solver 0 Exact / 1 Float / 2 Manifold (an open mesh: Exact instead)")
    t.socket("Cutter", 'Geometry')
    t.socket("Operation", 'Int', min_value=0, max_value=2)
    t.socket("Solver", 'Int', default_value=2, min_value=0, max_value=2)

    def index_switch(x, y, label, count):
        node = t.node('GeometryNodeIndexSwitch', x, y, label, data_type=GEOMETRY)
        while len(node.index_switch_items) < count:
            node.index_switch_items.new()
        return node

    picks = []
    for row, solver_name in enumerate(SOLVERS):
        y = 800 - row * 850
        t.step(f"{solver_name} solver")
        given = t.inputs(0, y, "Geometry", "Cutter", "Operation")
        pick = index_switch(640, y, "Operation", 3)
        t.link(given.outputs["Operation"], pick.inputs['Index'])
        for k, op in enumerate(("Difference", "Union", "Intersect")):
            node = t.node('GeometryNodeMeshBoolean', 320, y - 250 * k, op, operation=op.upper(), solver=solver_name.upper())
            if solver_name == "Exact":
                node.inputs['Hole Tolerant'].default_value = True
            if op == "Difference":
                t.link(given.outputs["Geometry"], node.inputs['Mesh 1'])
                t.link(given.outputs["Cutter"], node.inputs['Mesh 2'])
            else:
                t.link(given.outputs["Cutter"], node.inputs['Mesh 2'])
                t.link(given.outputs["Geometry"], node.inputs['Mesh 2'])
            t.link(node.outputs['Mesh'], pick.inputs[k + 1])
        picks.append(pick.outputs[0])
    exact, floating, manifold = picks

    t.step("Manifold gave nothing from something (open mesh): Exact")
    given = t.inputs(1000, -1200, "Geometry", "Solver")
    c = Flow(t, 1250, -1200, rows=3, dx=220)
    got = c.n('GeometryNodeAttributeDomainSize', "Manifold result", [(0, manifold)], component='MESH').outputs['Face Count']
    had = c.n('GeometryNodeAttributeDomainSize', "Input", [(0, given.outputs["Geometry"])], component='MESH').outputs['Face Count']
    failed = c.logic('AND', c.compare('EQUAL', got, 0.0, "Nothing"), c.compare('GREATER_THAN', had, 0.0, "Something"),
                     "Manifold failed")
    manifold = c.switch(GEOMETRY, failed, manifold, exact, "Exact only when needed")
    pick = c.pick(GEOMETRY, given.outputs["Solver"], (exact, floating, manifold), "Solver")
    t.finish(pick, 2400, -1200, internal=True)


def build_even_offset(name):
    t = Tree(name, "Points moved along their normal so that the faces move by Distance (even thickness; "
                   "negative: inwards). Used inside DNMT Support Boolean")
    t.socket("Distance", 'Float', default_value=0.01, subtype='DISTANCE')
    t.step("Vertex normal x Distance / mean cos(vertex normal, face normal)")
    given = t.inputs(0, 0, "Geometry", "Distance")
    c = Flow(t, 260, -200, rows=4, dx=220)
    normal = c.n('GeometryNodeInputNormal').outputs[0]
    vertex = c.on('POINT', 'FLOAT_VECTOR', normal, "Vertex Normal")
    face = c.on('FACE', 'FLOAT_VECTOR', normal, "Face Normal")
    cos = c.on('CORNER', 'FLOAT', c.v('DOT_PRODUCT', vertex, face), "cos at the corner")
    cos = c.on('POINT', 'FLOAT', cos, "mean cos")
    scale = c.f('DIVIDE', given.outputs["Distance"], c.f('MAXIMUM', cos, 0.25))
    offset = c.v('SCALE', vertex, label="Offset")
    t.link(scale, offset.node.inputs['Scale'])
    moved = c.n('GeometryNodeSetPosition', "", [('Geometry', given.outputs["Geometry"]), ('Offset', offset)])
    t.finish(moved.outputs[0], 1600, 0, internal=True)


def build_imprint(name):
    t = Tree(name, "Edges where the surface of Knife (closed) crosses the geometry, cut into it; nothing is removed. "
                   "Difference + Intersect, Knife faces deleted, the two halves welded. Used inside DNMT Support Boolean")
    t.socket("Knife", 'Geometry')
    t.socket("Solver", 'Int', default_value=2, min_value=0, max_value=2)
    t.socket("Distance", 'Float', default_value=0.0001, min_value=0.0, subtype='DISTANCE')
    given = t.inputs(0, 0, "Geometry", "Knife", "Solver", "Distance")
    g = given.outputs

    t.step("Both sides of the Knife")
    c = Flow(t, 260, 0, rows=3, dx=240)
    knife = c.store(g["Knife"], TEMP + "knife", True, 'BOOLEAN', 'FACE')
    halves = c.n('GeometryNodeJoinGeometry', "Outside + Inside")
    for op in (2, 0):
        node = c.n('GeometryNodeGroup', ("Difference", "Union", "Intersect")[op])
        node.node_tree = bpy.data.node_groups[INDEX_BOOLEAN]
        for key, value in (("Geometry", g["Geometry"]), ("Cutter", knife), ("Operation", op), ("Solver", g["Solver"])):
            c.put(node.inputs[key], value)
        t.link(node.outputs[0], halves.inputs[0])

    t.step("Knife faces out, the halves welded on the cut")
    c = Flow(t, 1100, 0, rows=3, dx=240)
    flag = c.attr(TEMP + "knife", 'BOOLEAN')
    seam = c.store(halves.outputs[0], TEMP + "cut", c.on('POINT', 'BOOLEAN', flag, "On a knife face"), 'BOOLEAN')
    cut = c.n('GeometryNodeDeleteGeometry', "Knife faces", [('Geometry', seam), ('Selection', flag)], domain='FACE')
    weld = c.n('GeometryNodeMergeByDistance', "Weld the cut",
               [('Geometry', cut.outputs[0]), ('Selection', c.attr(TEMP + "cut", 'BOOLEAN')), ('Distance', g["Distance"])])
    result = c.remove_temp(weld.outputs[0])
    faces = c.n('GeometryNodeAttributeDomainSize', "", [(0, result)], component='MESH').outputs['Face Count']
    result = c.switch(GEOMETRY, c.compare('EQUAL', faces, 0.0, "Failed"), result, g["Geometry"], "Nothing: unchanged")
    t.finish(result, 2400, 0, internal=True)


def build_support_boolean(name):
    t = Tree(name, "Boolean with support loops on both sides of the seam, like a bevel with a flat profile: "
                   "loops at Width / Loops steps. Cutters are closed meshes (EXPERIMENTAL)")
    slots = object_sockets(t, "a cutter")
    boolean = t.socket("Boolean", 'Menu', description="Difference / Union / Intersect with the cutters")
    t.socket("Width", 'Float', default_value=0.05, min_value=0.0, subtype='DISTANCE',
             description="Distance from the seam to the farthest support loop")
    t.socket("Loops", 'Int', default_value=2, min_value=0, max_value=8,
             description="Support loops on each side, evenly up to Width (2: like a flat bevel of 5 segments)")
    t.socket("Host Loops", 'Bool', default_value=True, description="Loops on this object's surface")
    t.socket("Cutter Loops", 'Bool', default_value=True, description="Loops on the cutter's faces")
    seam = t.panel("Seam", closed=True)
    solver = t.socket("Solver", 'Menu', seam, description="Manifold: fast, closed meshes (an open one falls back to Exact)")
    t.socket("Weld Distance", 'Float', seam, default_value=0.0001, min_value=0.0, subtype='DISTANCE')

    cutters = objects_node(t, slots, 0, 0)
    op = menu_index(t, 0, -500, "Boolean", ("Difference", "Union", "Intersect"))
    solver_i = menu_index(t, 0, -700, "Solver", SOLVERS)
    t.step("Boolean (DNMT Index Boolean)")
    host = t.inputs(600, 200, "Geometry")
    c = Flow(t, 800, 0, rows=3, dx=240)
    cutters = c.remove_temp(cutters)
    main = c.n('GeometryNodeGroup', "Boolean")
    main.node_tree = bpy.data.node_groups[INDEX_BOOLEAN]
    for key, value in (("Geometry", host.outputs["Geometry"]), ("Cutter", cutters), ("Operation", op), ("Solver", solver_i)):
        c.put(main.inputs[key], value)
    # loops on the host: the cutter grown (Intersect: shrunk); on the cutter: the host shrunk (Union: grown)
    host_sign = c.pick(FLOAT, op, (1.0, 1.0, -1.0), "Host side")
    cut_sign = c.pick(FLOAT, op, (-1.0, 1.0, -1.0), "Cutter side")

    geometry = main.outputs[0]
    for k, (label, toggle, source, sign) in enumerate((("Host Loops", "Host Loops", cutters, host_sign),
                                                       ("Cutter Loops", "Cutter Loops", host.outputs["Geometry"], cut_sign))):
        x, y = 1800 + k * 1700, 0
        t.step(f"{label}: imprint the {'cutter' if k == 0 else 'host'} offset by Width x i / Loops (repeat)")
        given = t.inputs(x, y - 300, toggle, "Loops", "Width", "Weld Distance")
        g = given.outputs
        c = Flow(t, x + 220, y - 300, rows=3, dx=220)
        count = c.switch('INT', g[toggle], 0, g["Loops"], "Iterations")
        start = t.node('GeometryNodeRepeatInput', x + 300, y + 200)
        end = t.node('GeometryNodeRepeatOutput', x + 1400, y + 200)
        start.pair_with_output(end)
        t.link(count, start.inputs['Iterations'])
        t.link(geometry, start.inputs['Geometry'])
        c = Flow(t, x + 520, y + 200, rows=4, dx=220)
        step = c.f('DIVIDE', g["Width"], c.f('MAXIMUM', g["Loops"], 1.0))
        distance = c.f('MULTIPLY', c.f('MULTIPLY', c.f('ADD', start.outputs['Iteration'], 1.0), step), sign, label="Offset")
        knife = c.n('GeometryNodeGroup', "Knife")
        knife.node_tree = bpy.data.node_groups[EVEN_OFFSET]
        c.put(knife.inputs["Geometry"], source)
        c.put(knife.inputs["Distance"], distance)
        imprint = c.n('GeometryNodeGroup', "Imprint")
        imprint.node_tree = bpy.data.node_groups[IMPRINT]
        for key, value in (("Geometry", start.outputs['Geometry']), ("Knife", knife.outputs[0]), ("Solver", solver_i),
                           ("Distance", g["Weld Distance"])):
            c.put(imprint.inputs[key], value)
        t.link(imprint.outputs[0], end.inputs['Geometry'])
        geometry = end.outputs['Geometry']
    t.finish(geometry, 5400, 0)
    boolean.default_value, solver.default_value = "Difference", "Manifold"


def build_surface_insert(name):
    t = Tree(name, "Insert meshes with an open edge into this surface: the edge and Loops rings next to it are "
                   "projected onto the surface (support loops for Subdivision), the surface is cut along the edge and "
                   "welded to it. Normals and shading are not touched")
    slots = object_sockets(t, "inserted")
    loops_p = t.panel("Loops")
    t.socket("Loops", 'Int', loops_p, default_value=1, min_value=0, max_value=64,
             description="Rings next to the open edge that lie on the surface (support loops). 0: the edge only")
    t.socket("Blend Loops", 'Int', loops_p, default_value=0, min_value=0, max_value=64,
             description="Rings after them that go from the surface to the insert's own shape")
    falloff = t.socket("Blend Falloff", 'Menu', loops_p)
    proj = t.panel("Projection")
    direction = t.socket("Direction", 'Menu', proj, description="Insert Axis: along the insert object's local -Z. "
                         "Insert Normal: every point along its own normal (strongly curved surfaces)")
    inner = t.socket("Inner Part", 'Menu', proj, description="Follow Surface: the rest of the insert keeps its height "
                     "above the plane of its edge, from the surface under every point (bends with a cylinder). "
                     "As Modeled: exactly the insert's shape, only moved along its axis so that its edge sits on the "
                     "surface (no need to sink the object into it); never turned")
    t.socket("Height Offset", 'Float', proj, default_value=0.0, subtype='DISTANCE',
             description="Lifts the part of the insert that is not on the surface")
    t.socket("Ray Length", 'Float', proj, default_value=1.0, min_value=0.0, subtype='DISTANCE',
             description="How far from the surface an insert may be (both ways)")
    seam = t.panel("Seam", closed=True)
    solver = t.socket("Solver", 'Menu', seam, description="Cut of the surface. Manifold: fast; an open surface falls "
                      "back to Exact")
    t.socket("Cut Depth", 'Float', seam, default_value=0.02, min_value=0.0001, subtype='DISTANCE',
             description="Half thickness of the cutter along the edge; thinner than the wall it cuts")
    t.socket("Snap Distance", 'Float', seam, default_value=0.0, min_value=0.0, subtype='DISTANCE',
             description="Where the surface's edges cross the insert's edge: points closer than this to a point of the "
                         "insert's edge are welded to it (no thin slivers). 0: the surface keeps all its own points, "
                         "the insert's edge faces become N-gons with them")
    t.socket("Weld Distance", 'Float', seam, default_value=0.0001, min_value=0.0, subtype='DISTANCE')
    t.socket("Triangulate", 'Bool', seam, default_value=False, description="Triangulate the N-gons of the surface on the seam")

    inserts = objects_node(t, slots, 0, 0)
    dir_i = menu_index(t, 0, -500, "Direction", ("Insert Axis", "Insert Normal"))
    inner_i = menu_index(t, 0, -700, "Inner Part", ("Follow Surface", "As Modeled"))
    fall_i = menu_index(t, 0, -900, "Blend Falloff", ("Linear", "Smooth"))
    solver_i = menu_index(t, 0, -1100, "Solver", SOLVERS)

    t.step("Rings from the open edge, islands, projection direction; islands facing away flipped")
    given = t.inputs(600, -300, "Loops", "Blend Loops")
    g = given.outputs
    c = Flow(t, 800, -300, rows=5, dx=230)
    on_edge = c.touches_open_edge('POINT', "On the open edge")
    ring = c.n('GeometryNodeInputShortestEdgePaths', "Ring", [('End Vertex', on_edge), ('Edge Cost', 1.0)]).outputs['Total Cost']
    weight = c.f('SUBTRACT', 1.0, c.f('DIVIDE', c.f('SUBTRACT', ring, g["Loops"]), c.f('ADD', g["Blend Loops"], 1.0)))
    weight = c.f('MINIMUM', c.f('MAXIMUM', weight, 0.0), 1.0, label="1 on Loops, down over Blend Loops")
    smooth = c.f('MULTIPLY', c.f('MULTIPLY', weight, weight), c.f('MULTIPLY_ADD', weight, -2.0, 3.0), label="Smoothstep")
    weight = c.pick(FLOAT, fall_i, (weight, smooth), "Falloff")
    island = c.n('GeometryNodeInputMeshIsland').outputs['Island Index']
    normal = c.n('GeometryNodeInputNormal').outputs[0]
    axis = c.v('NORMALIZE', c.attr(TEMP + "down", 'FLOAT_VECTOR'), label="Insert Axis")
    along_normal = c.v('SCALE', c.v('NORMALIZE', c.on('POINT', 'FLOAT_VECTOR', normal)), label="Insert Normal")
    along_normal.node.inputs['Scale'].default_value = -1.0
    down = c.pick(VECTOR, dir_i, (axis, along_normal), "Down")
    facing = c.v('DOT_PRODUCT', c.on('FACE', 'FLOAT_VECTOR', normal), down, "Face . Down")
    face_island = c.on('FACE', 'INT', island)
    away = c.compare('GREATER_THAN', c.n('GeometryNodeFieldAverage', "", [('Value', facing), ('Group ID', face_island)],
                                         data_type='FLOAT', domain='FACE').outputs['Mean'], 0.0, "Island faces down")
    flipped = c.n('GeometryNodeFlipFaces', "", [('Mesh', inserts), ('Selection', away)]).outputs[0]
    geometry = c.store(flipped, TEMP + "edge", on_edge, 'BOOLEAN')
    geometry = c.store(geometry, TEMP + "w", weight)
    geometry = c.store(geometry, TEMP + "d", down, 'FLOAT_VECTOR')

    t.step("Surface under every point: the nearer of the rays down and up (nearest point when both miss)")
    host = t.inputs(2200, 300, "Geometry", "Ray Length")
    c = Flow(t, 2450, 0, rows=5, dx=230)
    pos = c.n('GeometryNodeInputPosition').outputs[0]
    d = c.attr(TEMP + "d", 'FLOAT_VECTOR')
    up = c.v('SCALE', d, label="Up")
    up.node.inputs['Scale'].default_value = -1.0
    rays = []
    for label, way in (("Down", d), ("Up", up)):
        rays.append(c.n('GeometryNodeRaycast', label, [('Target Geometry', host.outputs["Geometry"]), ('Source Position', pos),
                                                       ('Ray Direction', way), ('Ray Length', host.outputs["Ray Length"])]))
    fwd, back = rays
    use_back = c.logic('AND', back.outputs['Is Hit'], c.logic(
        'OR', c.logic('NOT', fwd.outputs['Is Hit']), c.compare('LESS_THAN', back.outputs['Hit Distance'], fwd.outputs['Hit Distance'])),
        "Up is nearer")
    hit = c.logic('OR', fwd.outputs['Is Hit'], back.outputs['Is Hit'], "Hit")
    near = c.n('GeometryNodeProximity', "Nearest (no hit)", [('Geometry', host.outputs["Geometry"])], target_element='FACES')
    spot = c.switch(VECTOR, use_back, fwd.outputs['Hit Position'], back.outputs['Hit Position'])
    spot = c.switch(VECTOR, hit, near.outputs['Position'], spot, "On the surface")
    geometry = c.store(geometry, TEMP + "s", spot, 'FLOAT_VECTOR')
    geometry = c.store(geometry, TEMP + "hit", hit, 'BOOLEAN')

    t.step("Skip islands whose rings miss the surface or that have no open edge")
    c = Flow(t, 4000, 0, rows=4, dx=230)
    w = c.attr(TEMP + "w")
    island = c.n('GeometryNodeInputMeshIsland').outputs['Island Index']
    missed = c.logic('AND', c.compare('GREATER_THAN', w, 0.0), c.logic('NOT', c.attr(TEMP + "hit", 'BOOLEAN')), "Ring missed")
    missed = c.by_island('GeometryNodeFieldMinAndMax', c.switch(FLOAT, missed, 0.0, 1.0), island, out='Max')
    edge = c.switch(FLOAT, c.attr(TEMP + "edge", 'BOOLEAN'), 0.0, 1.0)
    closed = c.compare('EQUAL', c.by_island('GeometryNodeFieldMinAndMax', edge, island, out='Max'), 0.0, "No open edge")
    bad = c.logic('OR', c.compare('GREATER_THAN', missed, 0.0), closed, "Skip")
    geometry = c.store(geometry, TEMP + "bad", bad, 'BOOLEAN')
    skipped = c.n('GeometryNodeAttributeStatistic', "", [(0, geometry), ('Attribute', c.switch(FLOAT, c.attr(TEMP + "bad", 'BOOLEAN'), 0.0, 1.0))])
    warn = c.n('GeometryNodeWarning', "", [('Show', c.compare('GREATER_THAN', skipped.outputs['Max'], 0.0)),
                                            ('Message', "An insert is skipped: its rings do not hit the surface "
                                                        "(Ray Length, Direction) or it has no open edge")])
    good = c.n('GeometryNodeDeleteGeometry', "Skipped islands", [('Geometry', geometry),
                                                                 ('Selection', c.attr(TEMP + "bad", 'BOOLEAN'))], domain='POINT')
    good = c.switch(GEOMETRY, warn.outputs[0], good.outputs[0], good.outputs[0], "(shows the warning)")

    t.step("Insert: rings on the surface; the rest along the projection axis (never turned): Follow Surface - its "
           "height above the plane of the edge, from the surface under it; As Modeled - the whole island moved so "
           "that its edge sits on the surface on average")
    given = t.inputs(5000, -400, "Height Offset")
    c = Flow(t, 5250, 0, rows=5, dx=230)
    pos = c.n('GeometryNodeInputPosition').outputs[0]
    spot, d = c.attr(TEMP + "s", 'FLOAT_VECTOR'), c.attr(TEMP + "d", 'FLOAT_VECTOR')
    island = c.n('GeometryNodeInputMeshIsland').outputs['Island Index']
    up = c.v('SCALE', d, label="Up")
    up.node.inputs['Scale'].default_value = -1.0
    edge = c.switch(FLOAT, c.attr(TEMP + "edge", 'BOOLEAN'), 0.0, 1.0)
    edge_mean = c.f('MAXIMUM', c.by_island('GeometryNodeFieldAverage', edge, island, out='Mean'), 1e-6)
    edge_pos = c.v('SCALE', pos, label="Edge points (others 0)")
    t.link(edge, edge_pos.node.inputs['Scale'])
    centre = c.v('SCALE', c.by_island('GeometryNodeFieldAverage', edge_pos, island, 'FLOAT_VECTOR', 'Mean'),
                 label="Centre of the edge")
    t.link(c.f('DIVIDE', 1.0, edge_mean), centre.node.inputs['Scale'])
    height = c.v('DOT_PRODUCT', c.v('SUBTRACT', pos, centre), up, "Height above the plane of the edge")
    lift = c.f('ADD', height, given.outputs["Height Offset"])
    along = c.v('SCALE', up, label="Along the axis")
    t.link(lift, along.node.inputs['Scale'])
    follow = c.v('ADD', spot, along, "Follow Surface")
    edge_height = c.f('MULTIPLY', c.v('DOT_PRODUCT', c.v('SUBTRACT', pos, spot), up, "Above the surface"), edge)
    sink = c.f('DIVIDE', c.by_island('GeometryNodeFieldAverage', edge_height, island, out='Mean'), edge_mean,
               label="Mean height of the edge above the surface")
    raise_ = c.v('SCALE', up, label="Moved along the axis")
    t.link(c.f('SUBTRACT', given.outputs["Height Offset"], sink), raise_.node.inputs['Scale'])
    modeled = c.v('ADD', pos, raise_, "As Modeled")
    inner_pos = c.pick(VECTOR, inner_i, (follow, modeled), "Inner Part")
    toward = c.v('SCALE', c.v('SUBTRACT', spot, inner_pos), label="Rings on the surface (x weight)")
    t.link(c.attr(TEMP + "w"), toward.node.inputs['Scale'])
    insert = c.n('GeometryNodeSetPosition', "", [('Geometry', good), ('Position', c.v('ADD', inner_pos, toward))]).outputs[0]
    insert = c.store(insert, TEMP + "seam", c.attr(TEMP + "edge", 'BOOLEAN'), 'BOOLEAN')

    t.step("Cutter: the insert laid on the surface, thickened by Cut Depth both ways along the projection axis")
    given = t.inputs(5000, -1400, "Cut Depth")
    c = Flow(t, 5250, -1200, rows=4, dx=230)
    spot = c.attr(TEMP + "s", 'FLOAT_VECTOR')
    depth = c.f('MULTIPLY', given.outputs["Cut Depth"], -1.0)
    thick = c.v('SCALE', c.attr(TEMP + "d", 'FLOAT_VECTOR'), label="Up x Depth")
    t.link(depth, thick.node.inputs['Scale'])
    below = c.v('SUBTRACT', spot, thick, "Below")
    above = c.v('ADD', spot, thick, "Above")
    bottom = c.n('GeometryNodeSetPosition', "Bottom", [('Geometry', good), ('Position', below)]).outputs[0]
    prism = c.n('GeometryNodeExtrudeMesh', "", [('Mesh', bottom)], mode='FACES')
    prism.inputs['Individual'].default_value = False
    top = c.on('POINT', 'BOOLEAN', prism.outputs['Top'], "Top points")
    prism = c.n('GeometryNodeSetPosition', "Top", [('Geometry', prism.outputs['Mesh']), ('Selection', top), ('Position', above)])
    shut = c.n('GeometryNodeJoinGeometry', "Closed")
    t.link(prism.outputs[0], shut.inputs[0])
    t.link(c.n('GeometryNodeFlipFaces', "", [('Mesh', bottom)]).outputs[0], shut.inputs[0])
    sealed = c.n('GeometryNodeMergeByDistance', "", [('Geometry', shut.outputs[0]), ('Distance', 1e-6)]).outputs[0]
    cutter = c.store(sealed, TEMP + "cut", True, 'BOOLEAN', 'FACE')

    t.step("Cut the surface (DNMT Index Boolean, Difference), cutter faces out")
    host = t.inputs(6400, -600, "Geometry")
    c = Flow(t, 6650, -600, rows=4, dx=240)
    cut = c.n('GeometryNodeGroup', "Difference")
    cut.node_tree = bpy.data.node_groups[INDEX_BOOLEAN]
    for key, value in (("Geometry", host.outputs["Geometry"]), ("Cutter", cutter), ("Operation", 0), ("Solver", solver_i)):
        c.put(cut.inputs[key], value)
    flag = c.attr(TEMP + "cut", 'BOOLEAN')
    surface = c.store(cut.outputs[0], TEMP + "seam", c.on('POINT', 'BOOLEAN', flag, "On a cutter face"), 'BOOLEAN')
    surface = c.n('GeometryNodeDeleteGeometry', "Cutter faces", [('Geometry', surface), ('Selection', flag)], domain='FACE').outputs[0]

    t.step("Cut points near an edge point of the insert (Snap Distance) go onto it; the others stay where they are")
    given = t.inputs(7600, -400, "Snap Distance", "Weld Distance")
    c = Flow(t, 7850, -400, rows=4, dx=240)
    edge_points = c.n('GeometryNodeMeshToPoints', "Edge of the insert", [('Mesh', insert),
                                                                          ('Selection', c.attr(TEMP + "edge", 'BOOLEAN'))])
    nearest = c.n('GeometryNodeProximity', "", [('Geometry', edge_points.outputs[0])], target_element='POINTS')
    reach = c.f('MAXIMUM', given.outputs["Snap Distance"], given.outputs["Weld Distance"], label="Snap reach")
    seam_point = c.attr(TEMP + "seam", 'BOOLEAN')
    close = c.logic('AND', seam_point, c.compare('LESS_THAN', nearest.outputs['Distance'], reach), "Snapped")
    surface = c.store(surface, TEMP + "free", c.logic('AND', seam_point, c.logic('NOT', close)), 'BOOLEAN')
    surface = c.n('GeometryNodeSetPosition', "Snap", [('Geometry', surface), ('Selection', close),
                                                      ('Position', nearest.outputs['Position'])]).outputs[0]

    t.step("Every open edge of the insert: its face, the place in the face, its ends and the face normal")
    c = Flow(t, 7850, -1500, rows=5, dx=240)
    index = c.n('GeometryNodeInputIndex').outputs[0]
    corner = c.n('GeometryNodeCornersOfEdge', "", [('Edge Index', index)]).outputs['Corner Index']
    of_corner = c.n('GeometryNodeFaceOfCorner', "", [('Corner Index', index)])
    face = c.n('GeometryNodeFieldAtIndex', "Face", [('Value', of_corner.outputs['Face Index']), ('Index', corner)],
               domain='CORNER', data_type='INT').outputs[0]
    place = c.n('GeometryNodeFieldAtIndex', "Place in the face", [('Value', of_corner.outputs['Index in Face']), ('Index', corner)],
                domain='CORNER', data_type='INT').outputs[0]
    pos = c.n('GeometryNodeInputPosition').outputs[0]
    start = c.n('GeometryNodeFieldAtIndex', "Start (corner's point)", [('Value', pos), ('Index', corner)],
                domain='CORNER', data_type='FLOAT_VECTOR').outputs[0]
    ends = c.n('GeometryNodeInputMeshEdgeVertices')
    finish = c.v('SUBTRACT', c.v('ADD', ends.outputs['Position 1'], ends.outputs['Position 2']), start, "End")
    normal = c.n('GeometryNodeInputNormal').outputs[0]
    face_n = c.n('GeometryNodeFieldAtIndex', "Face normal", [('Value', normal), ('Index', face)],
                 domain='FACE', data_type='FLOAT_VECTOR').outputs[0]
    edges = insert
    for key, value, kind in (("ef", face, 'INT'), ("ek", place, 'INT'), ("ea", start, 'FLOAT_VECTOR'),
                             ("eb", finish, 'FLOAT_VECTOR'), ("en", face_n, 'FLOAT_VECTOR')):
        edges = c.store(edges, TEMP + key, value, kind, 'EDGE')
    inner_edge = c.compare('NOT_EQUAL', c.n('GeometryNodeInputMeshEdgeNeighbors').outputs['Face Count'], 1.0, "Not open")
    edges = c.n('GeometryNodeDeleteGeometry', "Open edges only", [('Geometry', edges), ('Selection', inner_edge)],
                domain='EDGE').outputs[0]

    t.step("Free cut points: on which open edge, how far along it (they go into its face)")
    c = Flow(t, 7850, -2600, rows=5, dx=240)
    free = c.n('GeometryNodeMeshToPoints', "Free cut points", [('Mesh', surface), ('Selection', c.attr(TEMP + "free", 'BOOLEAN'))])
    free = free.outputs[0]
    pos = c.n('GeometryNodeInputPosition').outputs[0]
    on_edge = c.n('GeometryNodeSampleNearest', "Nearest open edge", [('Geometry', edges), ('Sample Position', pos)],
                  domain='EDGE').outputs[0]
    got = {}
    for key, kind in (("ef", 'INT'), ("ek", 'INT'), ("ea", 'FLOAT_VECTOR'), ("eb", 'FLOAT_VECTOR'), ("en", 'FLOAT_VECTOR')):
        got[key] = c.n('GeometryNodeSampleIndex', key, [('Geometry', edges), ('Value', c.attr(TEMP + key, kind)),
                                                        ('Index', on_edge)], domain='EDGE', data_type=kind).outputs[0]
    along = c.v('SUBTRACT', got["eb"], got["ea"])
    share = c.f('DIVIDE', c.v('DOT_PRODUCT', c.v('SUBTRACT', pos, got["ea"]), along),
                c.f('MAXIMUM', c.v('DOT_PRODUCT', along, along), 1e-12), label="Along the edge 0..1")
    key = c.f('ADD', got["ek"], c.f('MINIMUM', c.f('MAXIMUM', share, 0.001), 0.999), label="Place in the face")
    free = c.store(free, TEMP + "g", got["ef"], 'INT')
    free = c.store(free, TEMP + "k", key)
    free = c.store(free, TEMP + "fn", got["en"], 'FLOAT_VECTOR')

    t.step("Corners of the faces on the open edge: the same numbers")
    c = Flow(t, 7850, -3500, rows=5, dx=240)
    open_face = c.touches_open_edge('FACE', "Face on the open edge")
    of_corner = c.n('GeometryNodeFaceOfCorner', "", [('Corner Index', c.n('GeometryNodeInputIndex').outputs[0])])
    face_normal = c.on('FACE', 'FLOAT_VECTOR', c.n('GeometryNodeInputNormal').outputs[0])
    corners = c.store(insert, TEMP + "g", of_corner.outputs['Face Index'], 'INT', 'CORNER')
    corners = c.store(corners, TEMP + "k", of_corner.outputs['Index in Face'], 'FLOAT', 'CORNER')
    corners = c.store(corners, TEMP + "fn", face_normal, 'FLOAT_VECTOR', 'CORNER')
    corners = c.n('GeometryNodeMeshToPoints', "Corners", [('Mesh', corners), ('Selection', open_face)], mode='CORNERS').outputs[0]

    t.step("The faces again with the cut points in them: a curve per face, filled flat in its plane, put back")
    c = Flow(t, 7850, -4500, rows=5, dx=240)
    points = c.n('GeometryNodeJoinGeometry', "Corners + cut points")
    t.link(free, points.inputs[0])
    t.link(corners, points.inputs[0])
    curves = c.n('GeometryNodePointsToCurves', "", [('Points', points.outputs[0]), ('Curve Group ID', c.attr(TEMP + "g", 'INT')),
                                                     ('Weight', c.attr(TEMP + "k"))]).outputs[0]
    curves = c.n('GeometryNodeSetSplineCyclic', "", [('Curve', curves), ('Cyclic', True)]).outputs[0]
    pos = c.n('GeometryNodeInputPosition').outputs[0]
    curves = c.store(curves, TEMP + "p", pos, 'FLOAT_VECTOR')
    plane = c.n('FunctionNodeAlignRotationToVector', "Z to the face", [('Vector', c.attr(TEMP + "fn", 'FLOAT_VECTOR'))], axis='Z')
    back = c.n('FunctionNodeInvertRotation', "", [('Rotation', plane.outputs[0])]).outputs[0]
    local = c.n('FunctionNodeRotateVector', "", [('Vector', pos), ('Rotation', back)]).outputs[0]
    flat = c.split(local)
    flat = c.n('GeometryNodeSetPosition', "Flat", [('Geometry', curves), ('Position', c.xyz(flat[0], flat[1], 0.0))]).outputs[0]
    group = c.on('CURVE', 'INT', c.attr(TEMP + "g", 'INT'))
    filled = c.n('GeometryNodeFillCurve', "", [('Curve', flat), ('Group ID', group), ('Mode', 'N-gons')]).outputs[0]
    index = c.n('GeometryNodeInputIndex').outputs[0]
    where = c.n('GeometryNodeSampleIndex', "3D point", [('Geometry', curves), ('Value', c.attr(TEMP + "p", 'FLOAT_VECTOR')),
                                                       ('Index', index)], domain='POINT', data_type='FLOAT_VECTOR').outputs[0]
    want = c.n('GeometryNodeSampleIndex', "Face normal", [('Geometry', curves), ('Value', c.attr(TEMP + "fn", 'FLOAT_VECTOR')),
                                                         ('Index', index)], domain='POINT', data_type='FLOAT_VECTOR').outputs[0]
    want = c.on('FACE', 'FLOAT_VECTOR', want)
    filled = c.n('GeometryNodeSetPosition', "", [('Geometry', filled), ('Position', where)]).outputs[0]
    wrong = c.compare('LESS_THAN', c.v('DOT_PRODUCT', c.n('GeometryNodeInputNormal').outputs[0], want), 0.0, "Turned over")
    filled = c.n('GeometryNodeFlipFaces', "", [('Mesh', filled), ('Selection', wrong)]).outputs[0]
    filled = c.store(filled, TEMP + "seam", True, 'BOOLEAN')
    rest = c.store(insert, TEMP + "seam", c.on('POINT', 'BOOLEAN', open_face), 'BOOLEAN')
    rest = c.n('GeometryNodeDeleteGeometry', "Faces on the open edge", [('Geometry', rest), ('Selection', open_face)],
               domain='FACE').outputs[0]

    t.step("Weld; Triangulate the seam N-gons (optional)")
    given = t.inputs(9400, -400, "Weld Distance", "Triangulate")
    c = Flow(t, 9650, -400, rows=4, dx=240)
    joined = c.n('GeometryNodeJoinGeometry', "Surface + Insert")
    t.link(filled, joined.inputs[0])
    t.link(rest, joined.inputs[0])
    t.link(surface, joined.inputs[0])                       # linked last = first: the surface's materials stay first
    seam_flag = c.attr(TEMP + "seam", 'BOOLEAN')
    weld = c.n('GeometryNodeMergeByDistance', "", [('Geometry', joined.outputs[0]), ('Selection', seam_flag),
                                                   ('Distance', given.outputs["Weld Distance"])]).outputs[0]
    ngon = c.compare('GREATER_THAN', c.n('GeometryNodeInputMeshFaceNeighbors').outputs['Vertex Count'], 4.0, "N-gon")
    pick = c.logic('AND', c.logic('AND', ngon, c.on('FACE', 'BOOLEAN', seam_flag, "On the seam")), given.outputs["Triangulate"])
    tri = c.n('GeometryNodeTriangulate', "", [('Mesh', weld), ('Selection', pick)]).outputs[0]
    t.finish(c.remove_temp(tri), 11000, -400)
    falloff.default_value, direction.default_value, inner.default_value = "Linear", "Insert Axis", "Follow Surface"
    solver.default_value = "Manifold"


MARK_SLOTS = 8                                      # modules/mods/stack_edit.py fills them
MARK_SPACE = "dnmt_space"                           # point attribute of the marks mesh: 0 this object, k = Cutter k


def build_edge_marks(name):
    t = Tree(name, "Writes an edge attribute for a Bevel modifier in the middle of the stack: edges lying on the marks "
                   "(each mark follows its cutter), or the whole seam with one cutter. Made by Pick Edges / Seam Bevel")
    t.socket("Attribute", 'String', default_value="bevel_weight_edge", description="Edge attribute the Bevel modifier reads")
    t.socket("Marks", 'Object', description="Mesh whose edges say where the marked edges are")
    t.socket("Whole Seam", 'Bool', default_value=False, description="Every edge between Seam Cutter's faces and the rest")
    t.socket("Seam Cutter", 'Object')
    t.socket("Distance", 'Float', default_value=0.0001, min_value=0.0, subtype='DISTANCE',
             description="How far an edge may be from its mark / the cutter's surface")
    panel = t.panel("Cutters", closed=True)
    slots = [f"Cutter {k + 1}" for k in range(MARK_SLOTS)]
    for slot in slots:
        t.socket(slot, 'Object', panel, description="Marks made on this cutter move with it")

    t.step("Marks: each point from its cutter's space into this object's")
    given = t.inputs(0, 0, "Marks", *slots)
    c = Flow(t, 220, 0, rows=5, dx=240)
    marks = c.n('GeometryNodeObjectInfo', "Marks", [('Object', given.outputs["Marks"])], transform_space='ORIGINAL').outputs['Geometry']
    moves = [c.n('GeometryNodeObjectInfo', slot, [('Object', given.outputs[slot])], transform_space='RELATIVE').outputs['Transform']
             for slot in slots]
    position = c.n('GeometryNodeInputPosition').outputs[0]
    places = [position] + [c.n('FunctionNodeTransformPoint', "", [('Vector', position), ('Transform', m)]).outputs[0] for m in moves]
    place = c.pick(VECTOR, c.attr(MARK_SPACE, 'INT'), places, "By space")
    marks = c.n('GeometryNodeSetPosition', "", [('Geometry', marks), ('Position', place)]).outputs[0]

    t.step("Edges whose ends and middle lie on the marks")
    limit = t.inputs(2200, 300, "Distance").outputs["Distance"]
    c = Flow(t, 2200, 0, rows=4, dx=220)
    ends = c.n('GeometryNodeInputMeshEdgeVertices')
    a, b = ends.outputs['Position 1'], ends.outputs['Position 2']

    def near(flow, target, point, element):
        node = flow.n('GeometryNodeProximity', "", [(0, target)], target_element=element)
        flow.t.link(point, next(s for s in node.inputs if s.name in ("Source Position", "Sample Position")))
        # no geometry: distance 0, Is Valid off
        return flow.logic('AND', node.outputs['Is Valid'], flow.compare('LESS_THAN', node.outputs['Distance'], limit))

    middle = c.n('ShaderNodeMix', "Middle", [], data_type='VECTOR')
    t.link(a, middle.inputs[4])
    t.link(b, middle.inputs[5])
    middle.inputs[0].default_value = 0.5
    marked = c.logic('AND', c.logic('AND', near(c, marks, a, 'EDGES'), near(c, marks, b, 'EDGES')), near(c, marks, middle.outputs[1], 'EDGES'))
    marked = c.switch(FLOAT, marked, 0.0, 1.0)

    given = t.inputs(3800, 300, "Geometry", "Attribute")
    c = Flow(t, 4000, 0, rows=3, dx=240)
    by_marks = c.store(given.outputs["Geometry"], given.outputs["Attribute"], marked, domain='EDGE')

    t.step("Whole seam: edges with the cutter's face on one side only")
    given = t.inputs(2200, -1400, "Geometry", "Seam Cutter", "Attribute")
    c = Flow(t, 2440, -1400, rows=5, dx=240)
    cutter = c.n('GeometryNodeObjectInfo', "Cutter", [('Object', given.outputs["Seam Cutter"])], transform_space='RELATIVE').outputs['Geometry']
    here = c.n('GeometryNodeInputPosition').outputs[0]
    flat = c.store(given.outputs["Geometry"], TEMP + "on", c.switch(FLOAT, near(c, cutter, here, 'FACES'), 0.0, 1.0))
    after = c.n('GeometryNodeOffsetCornerInFace', "Next corner", [('Offset', 1)]).outputs[0]
    v0 = c.n('GeometryNodeVertexOfCorner').outputs[0]
    v1 = c.n('GeometryNodeVertexOfCorner', "", [('Corner Index', after)]).outputs[0]

    def at(domain, data_type, value, index):
        return c.n('GeometryNodeFieldAtIndex', "", [('Value', value), ('Index', index)], domain=domain, data_type=data_type).outputs[0]

    p0, p1 = at('POINT', 'FLOAT_VECTOR', here, v0), at('POINT', 'FLOAT_VECTOR', here, v1)
    on = c.attr(TEMP + "on")
    both = c.compare('GREATER_THAN', c.f('ADD', at('POINT', 'FLOAT', on, v0), at('POINT', 'FLOAT', on, v1)), 1.5, "Both ends on the cutter")
    normal = c.on('FACE', 'FLOAT_VECTOR', c.n('GeometryNodeInputNormal').outputs['True Normal'], "Face normal")
    inward = c.v('NORMALIZE', c.v('CROSS_PRODUCT', normal, c.v('SUBTRACT', p1, p0)))
    half = c.v('SCALE', c.v('ADD', p0, p1))
    half.node.inputs['Scale'].default_value = 0.5
    step = c.v('SCALE', inward, label="A little into the face")
    c.put(step.node.inputs['Scale'], c.f('MULTIPLY', limit, 5.0))
    side = c.switch(FLOAT, near(c, cutter, c.v('ADD', half, step), 'FACES'), 0.0, 1.0)
    flat = c.store(flat, TEMP + "side", side, domain='CORNER', selection=both)
    first = c.n('GeometryNodeCornersOfEdge')
    second = c.n('GeometryNodeCornersOfEdge', "", [('Sort Index', 1)])
    value = c.attr(TEMP + "side")
    total = c.f('ADD', at('CORNER', 'FLOAT', value, first.outputs['Corner Index']), at('CORNER', 'FLOAT', value, second.outputs['Corner Index']))
    seam = c.logic('AND', c.compare('EQUAL', first.outputs['Total'], 2.0), c.compare('EQUAL', total, 1.0), "One side")
    by_seam = c.remove_temp(c.store(flat, given.outputs["Attribute"], c.switch(FLOAT, seam, 0.0, 1.0), domain='EDGE'))

    t.step(None)
    c = Flow(t, 6400, 0, rows=2, dx=240)
    t.finish(c.switch(GEOMETRY, t.inputs(6200, 200, "Whole Seam").outputs["Whole Seam"], by_marks, by_seam), 6900, 0)


BUILDERS = {"DNMT Edge Marks": build_edge_marks, "DNMT Attach": build_attach, "DNMT Instance": build_instance, STEP: build_step, WEDGE: build_wedge, COPIES: build_copies,
            MESH_BOOLEAN: build_mesh_boolean, "DNMT Radial Array": build_radial, "DNMT Radial Cutter": build_radial_cutter,
            DIST_LAYOUT: build_dist_layout, DIST_GRID: build_dist_grid, DIST_SHAPE: build_dist_shape, DIST_FALLOFF: build_dist_falloff,
            DISTRIBUTE: build_distribute, INSERT_OBJECTS: build_insert_objects, INDEX_BOOLEAN: build_index_boolean,
            EVEN_OFFSET: build_even_offset, IMPRINT: build_imprint, SUPPORT_BOOLEAN: build_support_boolean,
            SURFACE_INSERT: build_surface_insert}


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


if __name__ == "__main__":
    main()
