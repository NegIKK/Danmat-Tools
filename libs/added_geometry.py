"""Which faces of an object's final mesh were made by which modifier.

Around every modifier asked for, two temporary Geometry Nodes markers are put in the stack:
- before it: every face gets ``__dnmt_a_<n>`` = True and ``__dnmt_n_<n>`` = its normal;
- after it: ``__dnmt_new_<n>`` = the face has no ``a`` (made by the modifier: boolean walls,
  inserts, panel floors) or its normal turned more than ``ANGLE`` (bevel strips, mirrored halves),
  then ``a`` / ``n`` are removed.
The flag is an ordinary face attribute, so the later modifiers carry it to the final mesh
(mirrored, smoothed ...). One evaluation answers for every modifier; the markers are removed
right after. The markers go on a temporary copy of the object (same mesh and modifiers), so the
object's own evaluation stays as it was. Arrays and other pure copies of unchanged faces are
not caught.
"""

import math

import numpy as np

import bpy

ANGLE = math.radians(2.0)
BEFORE_GROUP = "DNMT Mark Before"
AFTER_GROUP = "DNMT Mark After"
PREFIX = "__dnmt_new_"


def _group(name, build):
    group = bpy.data.node_groups.get(name)
    if group is not None and group.get("dnmt_version") == 4:
        return group
    if group is None:
        group = bpy.data.node_groups.new(name, 'GeometryNodeTree')
    else:
        group.nodes.clear()
        group.interface.clear()
    group["dnmt_version"] = 4
    face = group.interface
    face.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
    face.new_socket("Key", in_out='INPUT', socket_type='NodeSocketString')
    face.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    build(group)
    return group


def _input(node, name):
    sockets = [s for s in node.inputs if s.name == name]
    return next((s for s in sockets if s.enabled), sockets[0])


def _join(group, *parts):
    node = group.nodes.new('GeometryNodeStringJoin')
    for part in reversed(parts):          # a multi-input puts the last link first
        group.links.new(part, node.inputs['Strings'])
    return node.outputs[0]


def _text(group, value):
    node = group.nodes.new('FunctionNodeInputString')
    node.string = value
    return node.outputs[0]


def _store(group, geometry, name_socket, data_type, value_socket=None, value=None):
    node = group.nodes.new('GeometryNodeStoreNamedAttribute')
    node.data_type, node.domain = data_type, 'FACE'
    group.links.new(geometry, node.inputs['Geometry'])
    group.links.new(name_socket, _input(node, "Name"))
    if value_socket is not None:
        group.links.new(value_socket, _input(node, "Value"))
    else:
        _input(node, "Value").default_value = value
    return node.outputs[0]


def _true_normal(group):
    """Geometric face normal (custom normals - Weighted Normal, bevel harden - ignored)."""
    node = group.nodes.new('GeometryNodeInputNormal')
    return node.outputs.get("True Normal") or node.outputs[0]


def _build_before(group):
    nodes, links = group.nodes, group.links
    gin, gout = nodes.new('NodeGroupInput'), nodes.new('NodeGroupOutput')
    a_name = _join(group, _text(group, "__dnmt_a_"), gin.outputs[1])
    n_name = _join(group, _text(group, "__dnmt_n_"), gin.outputs[1])
    geo = _store(group, gin.outputs[0], a_name, 'BOOLEAN', value=True)
    geo = _store(group, geo, n_name, 'FLOAT_VECTOR', value_socket=_true_normal(group))
    links.new(geo, gout.inputs[0])


def _build_after(group):
    nodes, links = group.nodes, group.links
    gin, gout = nodes.new('NodeGroupInput'), nodes.new('NodeGroupOutput')
    a_name = _join(group, _text(group, "__dnmt_a_"), gin.outputs[1])
    n_name = _join(group, _text(group, "__dnmt_n_"), gin.outputs[1])
    flag_name = _join(group, _text(group, PREFIX), gin.outputs[1])
    read_a = nodes.new('GeometryNodeInputNamedAttribute')
    read_a.data_type = 'BOOLEAN'
    links.new(a_name, _input(read_a, "Name"))
    read_n = nodes.new('GeometryNodeInputNamedAttribute')
    read_n.data_type = 'FLOAT_VECTOR'
    links.new(n_name, _input(read_n, "Name"))
    dot = nodes.new('ShaderNodeVectorMath')
    dot.operation = 'DOT_PRODUCT'
    links.new(_true_normal(group), dot.inputs[0])
    links.new(read_n.outputs[0], dot.inputs[1])
    turned = nodes.new('FunctionNodeCompare')
    turned.data_type, turned.operation = 'FLOAT', 'LESS_THAN'
    links.new(dot.outputs['Value'], _input(turned, "A"))
    _input(turned, "B").default_value = math.cos(ANGLE)
    missing = nodes.new('FunctionNodeBooleanMath')
    missing.operation = 'NOT'
    links.new(read_a.outputs[0], missing.inputs[0])
    new = nodes.new('FunctionNodeBooleanMath')
    new.operation = 'OR'
    links.new(missing.outputs[0], new.inputs[0])
    links.new(turned.outputs[0], new.inputs[1])
    # a modifier that rebuilt the mesh and dropped other attributes (no "a" anywhere) cannot be
    # told apart: no flag at all, the caller falls back to another highlight
    known = nodes.new('FunctionNodeBooleanMath')
    known.operation = 'AND'
    links.new(new.outputs[0], known.inputs[0])
    links.new(read_a.outputs['Exists'], known.inputs[1])
    geo = _store(group, gin.outputs[0], flag_name, 'BOOLEAN', value_socket=known.outputs[0])
    known_name = _join(group, _text(group, "__dnmt_known_"), gin.outputs[1])
    geo = _store(group, geo, known_name, 'BOOLEAN', value_socket=read_a.outputs['Exists'])
    for name in (a_name, n_name):
        remove = nodes.new('GeometryNodeRemoveAttribute')
        links.new(geo, remove.inputs['Geometry'])
        links.new(name, _input(remove, "Name"))
        geo = remove.outputs[0]
    links.new(geo, gout.inputs[0])


def _set_key(mod, value):
    group = mod.node_group
    item = next(i for i in group.interface.items_tree if getattr(i, "in_out", None) == 'INPUT' and i.name == "Key")
    inputs = getattr(getattr(mod, "properties", None), "inputs", None)
    if inputs is not None:
        getattr(inputs, item.identifier).value = value
    else:
        mod[item.identifier] = value


def _marker(obj, group, key, index):
    mod = obj.modifiers.new("__dnmt_mark", 'NODES')
    mod.node_group = group
    mod.show_in_editmode = False
    _set_key(mod, key)
    obj.modifiers.move(list(obj.modifiers).index(mod), index)
    return mod


class AddedFaces:
    """Final mesh of ``obj`` (world space) and, per modifier name, the mask of its triangles
    made by that modifier. ``analyse`` evaluates once with markers, then removes them."""

    def __init__(self):
        self.coords = np.zeros((0, 3), np.float32)
        self.tris = np.zeros((0, 3), np.int32)
        self.masks = {}          # modifier name -> bool per triangle
        self.seconds = 0.0

    def faces_of(self, name):
        mask = self.masks.get(name)
        return None if mask is None or not mask.any() else self.tris[mask]


def _work_copy(obj):
    """A temporary copy (same mesh, modifiers, transform, collections) to put the markers on:
    the object itself is not touched, so it is not evaluated again when the markers go.
    Falls back to ``obj`` when it cannot be linked."""
    copy = obj.copy()
    copy.name = "__dnmt_added_" + obj.name
    # own mesh (cheap: implicit sharing); a shared one would make Blender evaluate the object too
    copy.data = obj.data.copy()
    copy.animation_data_clear()            # drivers: the copy must not fight the object
    collections = list(obj.users_collection) or [bpy.context.scene.collection]
    try:
        collections[0].objects.link(copy)
    except RuntimeError:
        mesh = copy.data
        bpy.data.objects.remove(copy)
        bpy.data.meshes.remove(mesh)
        return obj
    copy.matrix_world = obj.matrix_world.copy()
    copy.hide_viewport = False
    try:
        copy.hide_set(False)
    except RuntimeError:
        pass
    return copy


def analyse(obj, modifier_names, depsgraph=None):
    """``AddedFaces`` of ``obj`` for ``modifier_names`` (modifiers on ``obj``)."""
    import time

    start = time.perf_counter()
    result = AddedFaces()
    names = [n for n in modifier_names if obj.modifiers.get(n) is not None]
    if obj.type != 'MESH' or not names:
        return result
    before = _group(BEFORE_GROUP, _build_before)
    after = _group(AFTER_GROUP, _build_after)
    markers = []
    source, obj = obj, _work_copy(obj)
    # a modifier pinned to last cannot have a marker after it: unpinned while analysing
    pinned = [m for m in obj.modifiers if getattr(m, "use_pin_to_last", False)]
    for mod in pinned:
        mod.use_pin_to_last = False
    try:
        for key, name in enumerate(names):
            index = list(obj.modifiers).index(obj.modifiers[name])
            markers.append(_marker(obj, before, str(key), index))
            markers.append(_marker(obj, after, str(key), index + 2))
        depsgraph = bpy.context.evaluated_depsgraph_get()
        mesh = obj.evaluated_get(depsgraph).data
        count = len(mesh.vertices)
        co = np.empty(count * 3, np.float32)
        mesh.vertices.foreach_get("co", co)
        matrix = np.array(obj.matrix_world, np.float64)
        co = co.reshape(count, 3).astype(np.float64) @ matrix[:3, :3].T + matrix[:3, 3]
        result.coords = co.astype(np.float32)
        mesh.calc_loop_triangles()
        nt = len(mesh.loop_triangles)
        tris = np.empty(nt * 3, np.int32)
        mesh.loop_triangles.foreach_get("vertices", tris)
        result.tris = tris.reshape(nt, 3)
        polys = np.empty(nt, np.int32)
        mesh.loop_triangles.foreach_get("polygon_index", polys)
        for key, name in enumerate(names):
            attr = mesh.attributes.get(PREFIX + str(key))
            known = mesh.attributes.get("__dnmt_known_" + str(key))
            if attr is None or attr.domain != 'FACE' or known is None:
                continue          # lost on the way (a later modifier rebuilt the mesh)
            known_flags = np.zeros(len(mesh.polygons), bool)
            known.data.foreach_get("value", known_flags)
            if not known_flags.any():
                continue          # this modifier rebuilt the mesh itself: no answer
            flags = np.zeros(len(mesh.polygons), bool)
            attr.data.foreach_get("value", flags)
            result.masks[name] = flags[polys]
    finally:
        if obj is not source:            # the copy goes with its markers: the object never changed
            mesh = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if mesh is not source.data and mesh.users == 0:
                bpy.data.meshes.remove(mesh)
        else:
            for mod in markers:
                try:
                    obj.modifiers.remove(mod)
                except (ReferenceError, RuntimeError):
                    pass
            for mod in pinned:
                mod.use_pin_to_last = True
        for group in (before, after):           # no tails in the file
            if group.users == 0:
                bpy.data.node_groups.remove(group)
    result.seconds = time.perf_counter() - start
    return result
