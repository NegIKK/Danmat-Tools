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

    def __init__(self, name, description):
        self.group = bpy.data.node_groups.new(name, 'GeometryNodeTree')
        self.group.is_modifier = True
        self.group.description = description
        self.frame = None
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

    def weld(self, geometry, x, y, selection=None):
        """Merge by Distance switched by the group's "Merge by Distance" input."""
        toggle = self.inputs(x + 220, y + 80, "Merge by Distance")
        given = self.inputs(x, y - (220 if selection is None else 380), "Distance")
        merge = self.node('GeometryNodeMergeByDistance', x + 220, y - 150)
        switch = self.node('GeometryNodeSwitch', x + 440, y, input_type=GEOMETRY)
        self.link(geometry, merge.inputs['Geometry'])
        self.link(given.outputs["Distance"], merge.inputs['Distance'])
        if selection is not None:
            self.link(selection, merge.inputs['Selection'])
        self.link(toggle.outputs["Merge by Distance"], switch.inputs['Switch'])
        self.link(geometry, switch.inputs['False'])
        self.link(merge.outputs['Geometry'], switch.inputs['True'])
        return switch.outputs[0]

    def finish(self, geometry, x, y):
        self.step(None)
        out = self.node('NodeGroupOutput', x, y)
        self.link(geometry, out.inputs[0])
        self.group.asset_mark()
        self.group.asset_data.description = self.group.description
        self.group.use_fake_user = True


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


def build_radial(name):
    t = Tree(name, "Copies of this object, or of another object added to it, around an origin")
    t.socket("Count", 'Int', default_value=6, min_value=1, max_value=10000)
    spread = t.socket("Spread", 'Menu', description="Full Circle: evenly over 360 degrees. Arc: first to last copy over Angle")
    t.socket("Angle", 'Float', default_value=math.pi / 2, subtype='ANGLE', description="Arc from the first to the last copy")
    centre = t.panel("Center")
    t.socket("Center Object", 'Object', centre, description="Rotate around its origin. Empty: around this object's origin. "
                         "Not an object that itself uses this one (Attach, Boolean): the add-on sets Host Center instead")
    axis = t.socket("Axis", 'Menu', centre)
    axes_of = t.socket("Axes Of", 'Menu', centre, description="Whose local axes are used when Center Object is set")
    host = t.panel("Host Center", closed=True)
    t.socket("Follow Host", 'Bool', host, default_value=False,
             description="Set by the add-on: the center is the origin of the object this one is attached to / cuts, "
                         "given by drivers (that object cannot be the Center Object: dependency cycle)")
    t.socket("Host Location", 'Vector', host, subtype='TRANSLATION', description="World location (driven)")
    t.socket("Host Rotation", 'Vector', host, subtype='EULER', description="World rotation (driven)")
    merge_panel(t)
    source = t.panel("Source")
    t.socket("Array Other Object", 'Bool', source, default_value=False,
             description="Keep this object as it is and add the copies of Object to it")
    t.socket("Object", 'Object', source, description="What is copied. Its own array is not needed: remove or disable it")

    t.step("What is copied")
    use_other = t.inputs(1140, 760, "Array Other Object")
    this = t.inputs(1140, 660, "Geometry")
    given = t.inputs(920, 500, "Object")
    other = t.node('GeometryNodeObjectInfo', 1140, 560, "Other Object", transform_space='RELATIVE')
    t.link(given.outputs["Object"], other.inputs['Object'])
    copied = t.node('GeometryNodeSwitch', 1360, 700, "This or Other", input_type=GEOMETRY)
    t.link(use_other.outputs["Array Other Object"], copied.inputs['Switch'])
    t.link(this.outputs["Geometry"], copied.inputs['False'])
    t.link(other.outputs['Geometry'], copied.inputs['True'])

    t.step("Center (no object: own origin, no rotation)")
    given = t.inputs(0, 240, "Center Object")
    object_info = t.node('GeometryNodeObjectInfo', 220, 300, "Center Object", transform_space='RELATIVE')
    t.link(given.outputs["Center Object"], object_info.inputs['Object'])

    t.step("Host Center: driven world transform, in this object's space")
    driven = t.inputs(-760, 1120, "Host Location", "Host Rotation")
    world = t.node('FunctionNodeCombineTransform', -520, 1120, "Host in World")
    t.link(driven.outputs["Host Location"], world.inputs['Translation'])
    t.link(driven.outputs["Host Rotation"], world.inputs['Rotation'])
    me = t.node('GeometryNodeSelfObject', -760, 920)
    mine = t.node('GeometryNodeObjectInfo', -520, 920, "This Object", transform_space='ORIGINAL')
    t.link(me.outputs[0], mine.inputs['Object'])
    inverse = t.node('FunctionNodeInvertMatrix', -300, 920, "World to This")
    t.link(mine.outputs['Transform'], inverse.inputs[0])
    relative = t.node('FunctionNodeMatrixMultiply', -80, 1040, "Host in This")
    t.link(inverse.outputs[0], relative.inputs[0])
    t.link(world.outputs[0], relative.inputs[1])
    split = t.node('FunctionNodeSeparateTransform', 140, 1040)
    t.link(relative.outputs[0], split.inputs[0])

    t.step("Object or Host Center")
    follow = t.inputs(440, 620, "Follow Host")
    loc = t.node('GeometryNodeSwitch', 700, 620, "Location", input_type=VECTOR)
    rot = t.node('GeometryNodeSwitch', 700, 420, "Rotation", input_type='ROTATION')
    for switch, a, b in ((loc, 'Location', 'Translation'), (rot, 'Rotation', 'Rotation')):
        t.link(follow.outputs["Follow Host"], switch.inputs['Switch'])
        t.link(object_info.outputs[a], switch.inputs['False'])
        t.link(split.outputs[b], switch.inputs['True'])
    info = {'Location': loc.outputs[0], 'Rotation': rot.outputs[0]}

    t.step("Rotation axis")
    given = t.inputs(480, -120, "Axis")
    pick = t.menu(700, -60, VECTOR, ("X", "Y", "Z"), "Local Axis")
    for i in range(3):
        pick.inputs[i + 1].default_value = [float(i == j) for j in range(3)]
    t.link(given.outputs["Axis"], pick.inputs[0])
    turned = t.node('FunctionNodeRotateVector', 920, 40, "Center's Axis")
    t.link(pick.outputs[0], turned.inputs['Vector'])
    t.link(info['Rotation'], turned.inputs['Rotation'])
    whose = t.inputs(920, -160, "Axes Of")
    axis_out = t.menu(1140, 40, VECTOR, ("This Object", "Center Object"), "Axes Of")
    t.link(whose.outputs["Axes Of"], axis_out.inputs[0])
    t.link(pick.outputs[0], axis_out.inputs[1])
    t.link(turned.outputs[0], axis_out.inputs[2])

    t.step("Angle between copies")
    count = t.inputs(480, -800, "Count")
    spread_in = t.inputs(920, -560, "Spread")
    full = t.node('ShaderNodeMath', 920, -640, "360 / Count", operation='DIVIDE')
    full.inputs[0].default_value = math.tau
    t.link(count.outputs["Count"], full.inputs[1])
    gaps = t.node('ShaderNodeMath', 700, -820, "Count - 1", operation='SUBTRACT')
    t.link(count.outputs["Count"], gaps.inputs[0])
    gaps.inputs[1].default_value = 1.0
    angle_in = t.inputs(700, -1000, "Angle")
    arc = t.node('ShaderNodeMath', 920, -840, "Angle / (Count - 1)", operation='DIVIDE')
    t.link(angle_in.outputs["Angle"], arc.inputs[0])
    t.link(gaps.outputs[0], arc.inputs[1])
    step = t.menu(1140, -680, FLOAT, ("Full Circle", "Arc"), "Spread")
    t.link(spread_in.outputs["Spread"], step.inputs[0])
    t.link(full.outputs[0], step.inputs[1])
    t.link(arc.outputs[0], step.inputs[2])

    t.step("Copies turned around the center")
    given = t.inputs(1620, 340, "Count")
    single = t.node('GeometryNodeGeometryToInstance', 1620, 460)
    t.link(copied.outputs[0], single.inputs[0])
    copies = t.node('GeometryNodeDuplicateElements', 1820, 460, domain='INSTANCE')
    t.link(single.outputs[0], copies.inputs['Geometry'])
    t.link(given.outputs["Count"], copies.inputs['Amount'])
    angle = t.node('ShaderNodeMath', 2040, -20, "Copy Index x Step", operation='MULTIPLY')
    t.link(copies.outputs['Duplicate Index'], angle.inputs[0])
    t.link(step.outputs[0], angle.inputs[1])
    rotation = t.node('FunctionNodeAxisAngleToRotation', 2260, 120)
    t.link(axis_out.outputs[0], rotation.inputs['Axis'])
    t.link(angle.outputs[0], rotation.inputs['Angle'])
    pivot = t.node('NodeReroute', 2380, 235, "Center")
    t.link(info['Location'], pivot.inputs[0])
    turn = t.node('GeometryNodeRotateInstances', 2480, 460)
    turn.inputs['Local Space'].default_value = False
    t.link(copies.outputs['Geometry'], turn.inputs['Instances'])
    t.link(rotation.outputs[0], turn.inputs['Rotation'])
    t.link(pivot.outputs[0], turn.inputs['Pivot Point'])
    real = t.node('GeometryNodeRealizeInstances', 2680, 460)
    t.link(turn.outputs[0], real.inputs['Geometry'])

    t.step("Other Object: this one stays too")
    use_other = t.inputs(2940, 760, "Array Other Object")
    this = t.inputs(2940, 660, "Geometry")
    keep = t.node('GeometryNodeSwitch', 3160, 700, "Nothing or This", input_type=GEOMETRY)
    t.link(use_other.outputs["Array Other Object"], keep.inputs['Switch'])
    t.link(this.outputs["Geometry"], keep.inputs['True'])
    joined = t.node('GeometryNodeJoinGeometry', 3380, 460, "This + Copies")
    t.link(real.outputs[0], joined.inputs[0])
    t.link(keep.outputs[0], joined.inputs[0])                 # linked last = first

    t.step("Merge by Distance (optional)")
    result = t.weld(joined.outputs[0], 3640, 460)
    t.finish(result, 4340, 460)
    spread.default_value, axis.default_value, axes_of.default_value = "Full Circle", "Z", "This Object"


BUILDERS = {"DNMT Attach": build_attach, "DNMT Instance": build_instance, "DNMT Radial Array": build_radial}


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
            bpy.data.node_groups.remove(old)
        BUILDERS[name](name)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(BLEND), compress=True)


main()
