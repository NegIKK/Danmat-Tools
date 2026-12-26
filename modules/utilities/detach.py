"""Move heavy setups without lag.

Detach (toggle, selected objects):
- a chosen object used as a cutter (and everything parented under a chosen object) has its
  pointer cleared in every modifier using it: the relation is gone, the host is no longer
  re-evaluated when the cutter moves; the modifier stays where it is;
- the utility modifiers of a chosen host are removed (snapshot kept): a Boolean without an
  object, or a modifier only switched off, still depends on the host's own transform and the
  whole stack is re-evaluated on every move of the host.
Attach puts everything back - same values, same place in the stack. Records live on the scene
(object / node group pointers: renames are fine, removed node groups keep a user).

Light Move (toggle, active object): a copy with every modifier applied stands in for the object
(original and its children hidden); toggling again moves the original to where the copy is
(children - utilities - follow), deletes the copy and shows everything as it was.
"""

import bpy

from ...libs import main_tools

LIGHT_KEY = "dnmt_light_of"
LIGHT_AUTO = "dnmt_light_auto"            # on copies made by Auto Light Move (auto_move.py)
AUTO_TYPES = {'BOOLEAN', 'NODES'}         # what Auto Light Move detaches


# --- detach ---------------------------------------------------------------------------------

class DNMT_PG_detached(bpy.types.PropertyGroup):
    host: bpy.props.PointerProperty(type=bpy.types.Object)  # type: ignore
    target: bpy.props.PointerProperty(type=bpy.types.Object)  # type: ignore
    modifier: bpy.props.StringProperty()  # type: ignore
    prop: bpy.props.StringProperty()  # type: ignore   # RNA pointer name or GN socket identifier
    gn: bpy.props.BoolProperty()  # type: ignore
    removed: bpy.props.BoolProperty()  # type: ignore   # True: the whole modifier, in ``data``
    data: bpy.props.StringProperty()  # type: ignore
    index: bpy.props.IntProperty()  # type: ignore
    group: bpy.props.PointerProperty(type=bpy.types.NodeTree)  # type: ignore
    auto: bpy.props.BoolProperty()  # type: ignore   # cut by Auto Light Move, for one transform


def records(scene):
    return scene.dnmt_detached


def _gn_object_inputs(mod):
    """(identifier, value) of Object inputs of a Geometry Nodes modifier."""
    group = getattr(mod, "node_group", None)
    if group is None:
        return []
    inputs = getattr(getattr(mod, "properties", None), "inputs", None)
    out = []
    for item in group.interface.items_tree:
        if getattr(item, "in_out", None) != 'INPUT' or getattr(item, "socket_type", "") != 'NodeSocketObject':
            continue
        if inputs is not None:
            value = getattr(getattr(inputs, item.identifier, None), "value", None)
        else:
            value = mod.get(item.identifier)
        out.append((item.identifier, value))
    return out


def _set_gn(mod, identifier, value):
    inputs = getattr(getattr(mod, "properties", None), "inputs", None)
    if inputs is not None:
        getattr(inputs, identifier).value = value
    else:
        mod[identifier] = value


def _links(host, mod, only=None):
    """[(prop, is_gn, object)] pointers of ``mod`` (to ``only`` when given)."""
    found = []
    for prop in mod.bl_rna.properties:
        if prop.type == 'POINTER' and getattr(prop.fixed_type, "identifier", "") == 'Object':
            value = getattr(mod, prop.identifier, None)
            if value is not None and value is not host and (only is None or value is only):
                found.append((prop.identifier, False, value))
    if mod.type == 'NODES':
        for identifier, value in _gn_object_inputs(mod):
            if isinstance(value, bpy.types.Object) and value is not host and (only is None or value is only):
                found.append((identifier, True, value))
    return found


def _clear(scene, host, mod, prop, gn, target, auto=False):
    item = records(scene).add()
    item.host, item.target, item.modifier, item.prop, item.gn = host, target, mod.name, prop, gn
    item.auto = auto
    if gn:
        _set_gn(mod, prop, None)
    else:
        setattr(mod, prop, None)


def is_detached(scene, obj):
    return any(r.host == obj or r.target == obj for r in records(scene))


def detach(scene, objects, exclude_mirror=False, auto=False):
    """Cut ``objects`` loose. Returns how many links were cut (pointers cleared + modifiers removed).
    ``auto`` (Auto Light Move): only as cutters, only from booleans and nodes."""
    from ...libs import modifier_state

    hosts = set() if auto else set(objects)
    cutters = set(objects)
    for obj in objects:
        # everything parented under a chosen object moves with it: cut it loose everywhere too
        cutters.update(_descendants(obj))
    count = 0
    for host in bpy.data.objects:
        utility_mods = set(main_tools.utility_modifiers(host, exclude_mirror)) if host in hosts else set()
        removals = []
        for index, mod in enumerate(getattr(host, "modifiers", ())):
            if mod.type == 'NODES' and getattr(mod.node_group, "name", "") == "DNMT Instance":
                continue          # a proxy keeps its shape
            if auto and mod.type not in AUTO_TYPES:
                continue
            if mod in utility_mods and _links(host, mod):
                removals.append((index, mod))     # only modifiers that use an object
                continue
            for prop, gn, target in _links(host, mod):
                if target in cutters:
                    _clear(scene, host, mod, prop, gn, target, auto)
                    count += 1
        for index, mod in reversed(removals):
            item = records(scene).add()
            targets = [t for _p, _g, t in _links(host, mod)]
            item.host, item.target, item.modifier = host, targets[0] if targets else None, mod.name
            item.removed, item.index, item.data = True, index, modifier_state.dumps(mod)
            item.group = getattr(mod, "node_group", None) if mod.type == 'NODES' else None
            host.modifiers.remove(mod)
            count += 1
    return count


def attach(scene, objects=None, auto=False):
    """Put everything back (of ``objects`` only, or all). Returns how many links.
    ``auto``: only what Auto Light Move cut."""
    from ...libs import modifier_state

    items = records(scene)
    chosen = set(objects) if objects else None
    picked = [i for i, item in enumerate(items)
              if (not auto or item.auto) and (chosen is None or item.host in chosen or item.target in chosen)]
    count = 0
    # removed modifiers first, lowest index first per host: every index is valid when used
    for i in sorted((i for i in picked if items[i].removed), key=lambda i: (items[i].host.name if items[i].host else "", items[i].index)):
        item = items[i]
        if item.host is not None:
            modifier_state.restore(item.host, item.data, item.index)
            count += 1
    for i in picked:
        item = items[i]
        if item.removed:
            continue
        mod = item.host.modifiers.get(item.modifier) if item.host is not None else None
        if mod is not None and item.target is not None:
            try:
                if item.gn:
                    _set_gn(mod, item.prop, item.target)
                else:
                    setattr(mod, item.prop, item.target)
                count += 1
            except (AttributeError, TypeError, KeyError):
                pass
    for i in sorted(picked, reverse=True):
        items.remove(i)
    return count


class OBJECT_OT_dnmt_detach(bpy.types.Operator):
    bl_idname = "object.dnmt_detach"
    bl_label = "Detach Utilities"
    bl_description = ("Toggle. Cut the selected objects loose from their modifiers for fast moving: "
                      "cutters from every host, hosts from their utilities (pointers cleared, modifiers kept). "
                      "Again: everything back as it was")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and (context.selected_objects or records(context.scene))

    def execute(self, context):
        scene = context.scene
        selected = list(context.selected_objects)
        if any(is_detached(scene, o) for o in selected) or (not selected and records(scene)):
            n = attach(scene, selected or None)
            self.report({'INFO'}, f"Attached {n} link(s)")
        else:
            exclude = getattr(scene.danmat_tools_props, 'exclude_mirror', False)
            n = detach(scene, selected, exclude)
            self.report({'INFO'} if n else {'WARNING'}, f"Detached {n} link(s)" if n else "Nothing to detach")
        return {'FINISHED'}


# --- light move ------------------------------------------------------------------------------

def _descendants(obj):
    out, todo = [], list(obj.children)
    while todo:
        child = todo.pop()
        out.append(child)
        todo.extend(child.children)
    return out


def light_copy_of(obj):
    """The light copy standing in for ``obj`` (or ``obj`` itself when it is one)."""
    if obj.get(LIGHT_KEY) is not None:
        return obj
    return next((o for o in bpy.data.objects if o.get(LIGHT_KEY) == obj), None)


def _follow_local_view(context, copy, obj):
    """New objects are not in a local view (Focus): put the copy where the object is."""
    for window in context.window_manager.windows:
        for area in window.screen.areas:
            space = area.spaces.active
            if area.type == 'VIEW_3D' and space.local_view and obj.local_view_get(space):
                copy.local_view_set(space, True)


def make_light_copy(context, obj, auto=False):
    """A copy with the modifiers applied; the object and its children are hidden.
    ``auto``: with the object's parent and transform channels, to hand them back as they are."""
    depsgraph = context.evaluated_depsgraph_get()
    mesh = bpy.data.meshes.new_from_object(obj.evaluated_get(depsgraph))
    if auto:
        copy = obj.copy()
        copy.name = obj.name + "_light"
        copy.modifiers.clear()
        copy.data = mesh
        for key in list(copy.keys()):
            del copy[key]
        copy[LIGHT_AUTO] = True
    else:
        copy = bpy.data.objects.new(obj.name + "_light", mesh)
    for col in obj.users_collection or [context.scene.collection]:
        col.objects.link(copy)
    if not auto:
        copy.matrix_world = obj.matrix_world.copy()
    copy[LIGHT_KEY] = obj
    _follow_local_view(context, copy, obj)
    hidden = [o for o in [obj] + _descendants(obj) if o.visible_get()]
    copy["dnmt_light_hidden"] = [o.name for o in hidden]
    obj["dnmt_light_hidden"] = [o.name for o in hidden]      # survives a copy deleted by hand
    for o in hidden:
        o.hide_set(True)
    return copy


def start_light_move(context, obj):
    copy = make_light_copy(context, obj)
    for o in context.selected_objects:
        o.select_set(False)
    copy.select_set(True)
    context.view_layer.objects.active = copy
    return copy


def remove_light_copy(copy):
    """Delete the copy and show what it had hidden."""
    obj = copy.get(LIGHT_KEY)
    names = list(copy.get("dnmt_light_hidden", []))
    if obj is not None:
        obj.pop("dnmt_light_hidden", None)
    mesh = copy.data
    bpy.data.objects.remove(copy, do_unlink=True)
    if mesh is not None and mesh.users == 0:
        bpy.data.meshes.remove(mesh)
    for name in names:
        o = bpy.data.objects.get(name)
        if o is not None:
            try:
                o.hide_set(False)
            except RuntimeError:
                pass


def finish_light_move(context, copy):
    context.view_layer.update()            # the copy's last move must be in matrix_world
    obj = copy.get(LIGHT_KEY)
    if obj is not None:
        obj.matrix_world = copy.matrix_world.copy()
    remove_light_copy(copy)
    if obj is not None:
        for o in context.selected_objects:
            o.select_set(False)
        obj.select_set(True)
        context.view_layer.objects.active = obj
    return obj


def recover_orphans():
    """Originals whose light copy was deleted by hand: show what was hidden. Returns how many."""
    count = 0
    for obj in bpy.data.objects:
        names = obj.get("dnmt_light_hidden")
        if names is None or light_copy_of(obj) is not None:
            continue
        for name in list(names):
            other = bpy.data.objects.get(name)
            if other is not None:
                try:
                    other.hide_set(False)
                except RuntimeError:
                    pass
        del obj["dnmt_light_hidden"]
        count += 1
    return count


class OBJECT_OT_dnmt_light_move(bpy.types.Operator):
    bl_idname = "object.dnmt_light_move"
    bl_label = "Light Move"
    bl_description = ("Toggle. Stand in a light copy (modifiers applied) for the active object to move and snap it; "
                      "again: the object takes the copy's place, the copy goes")
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return context.mode == 'OBJECT' and (obj is None or obj.type == 'MESH' or light_copy_of(obj) is not None)

    def execute(self, context):
        if recover_orphans():
            self.report({'INFO'}, "Shown again: objects of a light copy deleted by hand")
        obj = context.active_object
        if obj is None:
            return {'FINISHED'}
        copy = light_copy_of(obj)
        if copy is not None:
            finish_light_move(context, copy)
            self.report({'INFO'}, "Moved into place")
        else:
            start_light_move(context, obj)
            self.report({'INFO'}, "Light copy: move it, then Light Move again")
        return {'FINISHED'}


classes = (DNMT_PG_detached, OBJECT_OT_dnmt_detach, OBJECT_OT_dnmt_light_move)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.dnmt_detached = bpy.props.CollectionProperty(type=DNMT_PG_detached)


def unregister():
    del bpy.types.Scene.dnmt_detached
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
