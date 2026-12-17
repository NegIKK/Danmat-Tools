"""Geometry Nodes modifiers of the add-on: Attach, Instance, Radial Array.

The node groups live in ``assets/dnmt_nodes.blend`` - made to be opened and edited by hand; the
add-on appends a group by name the first time it is needed, a group already in the file is used
as it is (so edits made inside a project stay).

The active object is the one everything is about, the operator works by what is selected:
- Attach: the selected objects are joined to the active one;
- Instance: every selected object shows the active one's final geometry;
- Radial Array: one object - copies of itself around its origin; more - every selected object is
  copied around the active one (F9: the copies are joined to the active object instead).
"Instance to Original" turns an instance back into a real copy: the original's mesh, modifiers and
their utilities.
"""

import pathlib

import bpy

from ...libs import main_tools

BLEND = pathlib.Path(__file__).resolve().parents[2] / "assets" / "dnmt_nodes.blend"
ATTACH, INSTANCE, RADIAL = "DNMT Attach", "DNMT Instance", "DNMT Radial Array"
HOST_TYPES = {'MESH', 'CURVE', 'FONT'}

KINDS = [
    ('ATTACH', "Attach", "Join the selected objects to the active one without a boolean. "
                         "An existing Attach modifier gets them in its free slots", 'AUTOMERGE_ON', 0),
    ('INSTANCE', "Instance", "Every selected object shows the active object's final geometry instead of its own, "
                             "in its own place", 'DUPLICATE', 1),
    ('RADIAL', "Radial Array", "One object: copies of it around its origin. More objects: every selected one is "
                              "copied around the active one (F9: the copies join the active object)", 'MOD_ARRAY', 2),
]
GROUPS = {'ATTACH': ATTACH, 'INSTANCE': INSTANCE, 'RADIAL': RADIAL}


REQUIRED = {RADIAL: ("Array Other Object", "Follow Host")}   # inputs an older copy in a project lacks


def _input_names(group):
    return {i.name for i in group.interface.items_tree if getattr(i, "in_out", None) == 'INPUT'}


def _append(name):
    with bpy.data.libraries.load(str(BLEND), link=False) as (source, target):
        if name not in source.node_groups:
            raise RuntimeError(f"{name} is missing in {BLEND.name}")
        target.node_groups = [name]
    group = target.node_groups[0]
    if group.asset_data is not None:
        group.asset_clear()             # an asset of the library, not of every project
    group.use_fake_user = False
    return group


def node_group(name):
    """The group of this file, appended from the add-on's .blend when missing. A copy older than
    the add-on (without inputs it needs) is replaced, the modifiers keep their values by name."""
    group = bpy.data.node_groups.get(name)
    if group is None or group.bl_idname != 'GeometryNodeTree':
        group = _append(name)
    elif not set(REQUIRED.get(name, ())) <= _input_names(group):
        group = _upgrade(group)
    group.is_modifier = True                # older files: the group could not be picked in a modifier
    return group


def _upgrade(old):
    name = old.name
    users = [(obj, mod) for obj in bpy.data.objects for mod in getattr(obj, "modifiers", ())
             if mod.type == 'NODES' and mod.node_group is old]
    kept = [(obj, mod.name, {n: input_value(mod, n) for n in _input_names(old)}) for obj, mod in users]
    old.name = name + " (old)"
    new = _append(name)
    new.name = name
    for obj, mod_name, values in kept:
        mod = obj.modifiers[mod_name]
        mod.node_group = new
        for key, value in values.items():
            if key in _input_names(new) and key != "Geometry" and value is not None:
                set_input(mod, key, value)
    if old.users == 0:
        bpy.data.node_groups.remove(old)
    return new


def object_slots(mod):
    """[(socket identifier, object or None)] of the modifier's Object inputs."""
    from .detach import _gn_object_inputs

    return _gn_object_inputs(mod)


def is_group(mod, name):
    return mod.type == 'NODES' and mod.node_group is not None and mod.node_group.name == name


def add_modifier(host, name):
    mod = host.modifiers.new(name, 'NODES')
    mod.node_group = node_group(name)
    return mod


def attach_objects(host, objects, new_modifier=False):
    """Put ``objects`` into Attach modifiers of ``host``: free slots first, a new modifier when
    there are none. Returns (modifiers used, objects that were attached already)."""
    from .detach import _set_gn

    mods = [m for m in host.modifiers if is_group(m, ATTACH)]
    there = set().union(*(main_tools.modifier_objects(m) for m in mods)) if mods else set()
    todo = [o for o in objects if o not in there]
    free = [] if new_modifier else [(m, ident) for m in mods for ident, value in object_slots(m) if value is None]
    used = []
    while todo:
        if not free:
            mod = add_modifier(host, ATTACH)
            free = [(mod, ident) for ident, _value in object_slots(mod)]
        mod, ident = free.pop(0)
        _set_gn(mod, ident, todo.pop(0))
        if mod not in used:
            used.append(mod)
    for mod in used:
        host.update_tag()
    return used, [o for o in objects if o in there]


def input_value(mod, name):
    """Value of a Geometry Nodes modifier input by its interface name (None when missing)."""
    for item in mod.node_group.interface.items_tree:
        if getattr(item, "in_out", None) == 'INPUT' and item.name == name:
            inputs = getattr(getattr(mod, "properties", None), "inputs", None)
            return getattr(getattr(inputs, item.identifier), "value", None) if inputs is not None else mod.get(item.identifier)
    return None


# --- array centers without dependency cycles ---------------------------------------------------
# Object Info makes a modifier wait for the whole geometry of its object, even when only the
# transform is read. A part arrayed around its host and then attached to / cut from that host is
# a cycle. Then the array follows the host by drivers (they read only the transform): Center
# Object is cleared, Follow Host is on, Host Location / Host Rotation are driven by the host.

LEGACY_CENTER_KEY = "dnmt_center"     # 0.8.2 - 0.9.0: an Empty stood in for the host


def is_center(obj):
    """An Empty of an older version standing in for a host (replaced by drivers when met)."""
    return bool(obj.get(LEGACY_CENTER_KEY))


def _input_path(mod, name):
    for item in mod.node_group.interface.items_tree:
        if getattr(item, "in_out", None) == 'INPUT' and item.name == name:
            if getattr(getattr(mod, "properties", None), "inputs", None) is not None:
                return f'modifiers["{mod.name}"].properties.inputs.{item.identifier}.value'
            return f'modifiers["{mod.name}"]["{item.identifier}"]'
    return None


DRIVEN = (("Host Location", ('LOC_X', 'LOC_Y', 'LOC_Z')), ("Host Rotation", ('ROT_X', 'ROT_Y', 'ROT_Z')))


def drop_drivers(obj, mod):
    """Remove the drivers of ``mod``'s inputs."""
    anim = obj.animation_data
    if anim is None:
        return
    prefix = f'modifiers["{mod.name}"]'
    for curve in [c for c in anim.drivers if c.data_path.startswith(prefix)]:
        anim.drivers.remove(curve)


def followed_host(mod):
    """The object a Follow Host array is driven by (None when not following)."""
    obj = mod.id_data
    path = _input_path(mod, "Host Location") if is_group(mod, RADIAL) else None
    if path is None or not input_value(mod, "Follow Host") or obj.animation_data is None:
        return None
    for curve in obj.animation_data.drivers:
        if curve.data_path == path and curve.driver.variables:
            return curve.driver.variables[0].targets[0].id
    return None


def follow_host(mod, host):
    """The array of ``mod`` turns around ``host``'s origin and axes without reading its geometry."""
    obj = mod.id_data
    drop_drivers(obj, mod)
    set_input(mod, "Center Object", None)
    set_input(mod, "Follow Host", True)
    for name, kinds in DRIVEN:
        path = _input_path(mod, name)
        for index, kind in enumerate(kinds):
            driver = obj.driver_add(path, index).driver
            driver.type = 'AVERAGE'              # one variable, no Python expression
            var = driver.variables.new()
            var.name = kind.lower()
            var.type = 'TRANSFORMS'
            target = var.targets[0]
            target.id = host
            target.transform_type = kind
            target.transform_space = 'WORLD_SPACE'
            target.rotation_mode = 'XYZ'
    obj.update_tag()


def set_center(mod, center):
    """An ordinary Center Object (or none): no drivers."""
    if input_value(mod, "Follow Host"):
        drop_drivers(mod.id_data, mod)
        set_input(mod, "Follow Host", False)
    set_input(mod, "Center Object", center)


def _geometry_sources(obj):
    """Objects whose geometry the modifiers of ``obj`` wait for."""
    from .utility_tree import OPTIONAL_OBJECT

    found = set()
    for mod in getattr(obj, "modifiers", ()):
        if mod.type not in OPTIONAL_OBJECT:          # those read only the transform
            found |= main_tools.modifier_objects(mod)
    found.discard(obj)
    return found


def _closure(obj):
    """``obj`` and everything its geometry depends on."""
    seen, todo = {obj}, [obj]
    while todo:
        for source in _geometry_sources(todo.pop()):
            if source not in seen:
                seen.add(source)
                todo.append(source)
    return seen


def free_centers(host):
    """Arrays among everything ``host`` is made of whose center depends on them: they follow the
    center by drivers instead. An Empty of an older version gives way to its host. All other
    settings stay. Returns the changed objects."""
    changed, legacy = [], []
    for obj in _closure(host):
        for mod in list(getattr(obj, "modifiers", ())):
            if not is_group(mod, RADIAL):
                continue
            center = input_value(mod, "Center Object")
            if center is not None and is_center(center) and center.parent is not None:
                mod = _upgraded(obj, mod)
                follow_host(mod, center.parent)
                legacy.append(center)
                changed.append(obj)
            elif center is not None and center is not obj and obj in _closure(center):
                mod = _upgraded(obj, mod)
                follow_host(mod, center)
                changed.append(obj)
    for empty in set(legacy):
        _drop_legacy(empty)
    return changed


def _upgraded(obj, mod):
    name = mod.name
    node_group(RADIAL)                      # an older group without Follow Host is replaced
    return obj.modifiers[name]


def _drop_legacy(empty):
    from .utility_tree import users

    if not users(empty):
        bpy.data.objects.remove(empty, do_unlink=True)


def drop_legacy_centers():
    """Files of 0.8.2 - 0.9.0: every array around an Empty center follows the Empty's host."""
    for name in [o.name for o in bpy.data.objects if is_center(o)]:
        empty = bpy.data.objects.get(name)
        if empty is None:
            continue
        for user, _mod in _users_of(empty):
            free_centers(user)
        empty = bpy.data.objects.get(name)
        if empty is not None:
            _drop_legacy(empty)


def _users_of(obj):
    from .utility_tree import users

    return users(obj)


class OBJECT_OT_dnmt_add_nodes(bpy.types.Operator):
    bl_idname = "object.dnmt_add_nodes"
    bl_label = "DNMT Nodes"
    bl_description = "Attach / Instance / Radial Array"
    bl_options = {'REGISTER', 'UNDO'}

    kind: bpy.props.EnumProperty(name="Modifier", items=KINDS, default='ATTACH')  # type: ignore
    new_modifier: bpy.props.BoolProperty(
        name="New Modifier", description="Do not fill the free slots of an existing Attach modifier", default=False)  # type: ignore
    as_utility: bpy.props.BoolProperty(
        name="Make Utilities", description="Attached objects: utility display, not rendered, parented to the active object",
        default=True)  # type: ignore
    array_selected: bpy.props.BoolProperty(
        name="Copies Join Active", description="The copies of the selected objects are added to the active object "
        "(one modifier on it per object). Off: every selected object gets its own array around the active one",
        default=False)  # type: ignore

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.active_object is not None

    @classmethod
    def description(cls, context, properties):
        return dict((i[0], i[2]) for i in KINDS)[properties.kind]

    def draw(self, context):
        layout = self.layout
        layout.use_property_split = True
        if self.kind == 'ATTACH':
            layout.prop(self, "new_modifier")
            layout.prop(self, "as_utility")
        elif self.kind == 'RADIAL' and len(context.selected_objects) > 1:
            layout.prop(self, "array_selected")
            if self.array_selected:
                layout.prop(self, "as_utility")

    def execute(self, context):
        active = context.active_object
        others = sorted((o for o in context.selected_objects if o is not active and o.type in HOST_TYPES),
                        key=lambda o: o.name)
        if self.kind == 'ATTACH':
            return self.attach(active, others)
        if self.kind == 'INSTANCE':
            return self.instance(active, others)
        return self.radial(active, others)

    def _not_host(self, obj):
        if obj.type in HOST_TYPES:
            return False
        self.report({'WARNING'}, f"{obj.name} cannot take a modifier (mesh, curve or text)")
        return True

    def attach(self, host, others):
        from . import bools

        others = [o for o in others if o.type in bools.PROXY_TYPES]
        if self._not_host(host):
            return {'CANCELLED'}
        if not others:
            self.report({'WARNING'}, "Select the objects to attach, then the object they join")
            return {'CANCELLED'}
        used, known = attach_objects(host, others, self.new_modifier)
        for obj in others:
            if self.as_utility and obj not in known:
                bools.apply_utility_display(obj)
                bools.parent_keep(obj, host)
        free_centers(host)
        note = f"Attached {len(others) - len(known)} object(s)"
        if known:
            note += f"; {len(known)} attached already"
        self.report({'INFO'}, note)
        return {'FINISHED'}

    def instance(self, source, targets):
        if not targets:
            self.report({'WARNING'}, "Select the objects that get the instance, the original last (active)")
            return {'CANCELLED'}
        loops = [o for o in targets if o in _closure(source)]       # the original is made of them
        done = []
        for obj in targets:
            if obj in loops:
                continue
            set_input(add_modifier(obj, INSTANCE), "Object", source)
            done.append(obj)
        note = f"Instance of {source.name} on {len(done)} object(s)"
        if loops:
            note += "; skipped (the original uses them): " + ", ".join(o.name for o in loops)
        self.report({'WARNING'} if loops else {'INFO'}, note)
        return {'FINISHED'} if done else {'CANCELLED'}

    def radial(self, active, parts):
        from . import bools

        if not parts:                                   # one object: around its own origin
            if self._not_host(active):
                return {'CANCELLED'}
            add_modifier(active, RADIAL)
            self._scale_note([active])
            return {'FINISHED'}
        if self.array_selected:                         # copies joined to the active object
            if self._not_host(active):
                return {'CANCELLED'}
            for part in parts:
                mod = add_modifier(active, RADIAL)
                if not (set_input(mod, "Array Other Object", True) and set_input(mod, "Object", part)):
                    active.modifiers.remove(mod)
                    self.report({'WARNING'}, f"This file has an older {RADIAL}: rename that node group and try again")
                    return {'CANCELLED'}
                if self.as_utility:
                    bools.apply_utility_display(part)
                    bools.parent_keep(part, active)
            free_centers(active)
            self._scale_note([active])
            return {'FINISHED'}
        for part in parts:                              # every part around the active object
            set_center(add_modifier(part, RADIAL), active)
        for obj in (active, *parts):                    # a part the active one is made of: drivers
            free_centers(obj)
        self._scale_note(parts)
        return {'FINISHED'}

    def _scale_note(self, objects):
        for obj in objects:
            scale = obj.matrix_world.to_scale()
            if max(scale) - min(scale) > 1e-4 * max(abs(v) for v in scale):
                self.report({'WARNING'}, f"{obj.name} has a non-uniform scale: the circle is squashed until it is "
                                         "applied (Ctrl+A)")
                return


def set_input(mod, name, value):
    from .bools import set_gn_input

    return set_gn_input(mod, name, value)


# --- instance back to the original -----------------------------------------------------------

def instance_source(obj):
    """(modifier, original) of the object's DNMT Instance (proxies too), (None, None) without one."""
    for mod in getattr(obj, "modifiers", ()):
        if is_group(mod, INSTANCE):
            source = input_value(mod, "Object")
            if source is not None:
                return mod, source
    return None, None


def _own_utilities(source):
    """Objects the modifiers of ``source`` use (and theirs, deeper) that are its descendants:
    they go with a copy. Utilities parented elsewhere are shared."""
    found, todo = [], [source]
    while todo:
        obj = todo.pop()
        for mod in getattr(obj, "modifiers", ()):
            for used in main_tools.modifier_objects(mod):
                if used is source or used in found:
                    continue
                parent = used.parent
                while parent is not None and parent is not source:
                    parent = parent.parent
                if parent is source:
                    found.append(used)
                    todo.append(used)
    return found


def _remap(obj, mapping):
    from .detach import _gn_object_inputs, _set_gn

    for mod in obj.modifiers:
        for prop in mod.bl_rna.properties:
            if prop.type == 'POINTER' and getattr(prop.fixed_type, "identifier", "") == 'Object':
                value = getattr(mod, prop.identifier, None)
                if value in mapping:
                    setattr(mod, prop.identifier, mapping[value])
        if mod.type == 'NODES':
            for identifier, value in _gn_object_inputs(mod):
                if value in mapping:
                    _set_gn(mod, identifier, mapping[value])
    if obj.animation_data is not None:                  # Follow Host drivers came with copy()
        for curve in obj.animation_data.drivers:
            for var in curve.driver.variables:
                for target in var.targets:
                    if target.id in mapping:
                        target.id = mapping[target.id]


def _copy_modifiers(source, target, index):
    """Copies of the modifiers of ``source`` on ``target``, from ``index`` on in the stack."""
    names = []
    for mod in source.modifiers:
        before = set(m.name for m in target.modifiers)
        with bpy.context.temp_override(object=source, active_object=source,
                                       selected_objects=[target], selected_editable_objects=[target]):
            bpy.ops.object.modifier_copy_to_selected(modifier=mod.name)
        names += [m.name for m in target.modifiers if m.name not in before]
    for k, name in enumerate(names):
        target.modifiers.move(target.modifiers.find(name), index + k)
    return list(zip(source.modifiers, names))


def instance_to_original(obj, linked=False):
    """The instance becomes a copy of the original: its mesh, its modifiers in the place of the
    Instance modifier, and copies of the utilities parented under the original (they keep their
    place relative to this object). Returns the copied utilities, None without an instance."""
    from . import bools

    mod, source = instance_source(obj)
    if mod is None:
        return None
    index = obj.modifiers.find(mod.name)
    obj.modifiers.remove(mod)
    old = obj.data
    if source.type == obj.type and source.data is not None:
        obj.data = source.data if linked else source.data.copy()
        if not linked:
            obj.data.name = bools.base_name(obj.name)
        if old is not None and old is not obj.data and old.users == 0:
            from .utility_tree import _data_collection
            getattr(bpy.data, _data_collection(old)).remove(old)
    for slot, own in zip(source.material_slots, obj.material_slots):
        if slot.link == 'OBJECT':
            own.link = 'OBJECT'
            own.material = slot.material
    pairs = _copy_modifiers(source, obj, index)

    utilities = _own_utilities(source)
    mapping = {source: obj}
    for util in utilities:
        copy = util.copy()
        if util.data is not None:
            copy.data = util.data.copy()
        bools.link_like(copy, util)
        mapping[util] = copy
    for util in utilities:
        copy = mapping[util]
        inverse = util.matrix_parent_inverse.copy()             # setting the parent resets it
        copy.parent = mapping.get(util.parent, util.parent)
        copy.matrix_parent_inverse = inverse
        _remap(copy, mapping)
    _remap(obj, mapping)
    for mod_of_source, name in pairs:                  # drivers do not come with the modifiers
        host = followed_host(mod_of_source)
        if host is not None:
            follow_host(obj.modifiers[name], mapping.get(host, host))
    obj.update_tag()
    return [mapping[u] for u in utilities]


class OBJECT_OT_dnmt_instance_to_original(bpy.types.Operator):
    bl_idname = "object.dnmt_instance_to_original"
    bl_label = "Instance to Original"
    bl_description = ("Selected instances (DNMT Instance, boolean proxies) become copies of the original: its mesh, "
                      "its modifiers, copies of its utilities - editable, not a baked result")
    bl_options = {'REGISTER', 'UNDO'}

    linked: bpy.props.BoolProperty(
        name="Linked Mesh", description="Share the original's mesh (like Alt+D) instead of a copy", default=False)  # type: ignore

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and any(instance_source(o)[0] for o in context.selected_objects)

    def execute(self, context):
        done, copies = 0, 0
        for obj in list(context.selected_objects):
            made = instance_to_original(obj, self.linked)
            if made is not None:
                done += 1
                copies += len(made)
        self.report({'INFO'}, f"{done} instance(s) back to the original" + (f", {copies} utilities copied" if copies else ""))
        return {'FINISHED'} if done else {'CANCELLED'}

class OBJECT_MT_dnmt_nodes(bpy.types.Menu):
    bl_idname = "OBJECT_MT_dnmt_nodes"
    bl_label = "DNMT Nodes"

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'EXEC_REGION_WIN'
        for ident, label, _desc, icon, _n in KINDS:
            layout.operator(OBJECT_OT_dnmt_add_nodes.bl_idname, text=label, icon=icon).kind = ident
        layout.operator(OBJECT_OT_dnmt_instance_to_original.bl_idname, icon='MESH_DATA')


classes = (OBJECT_OT_dnmt_add_nodes, OBJECT_OT_dnmt_instance_to_original, OBJECT_MT_dnmt_nodes)
MENUS = ("OBJECT_MT_modifier_add",)      # Add Modifier (the rest: N-panel and the pie)


def menu_item(self, context):
    self.layout.menu(OBJECT_MT_dnmt_nodes.bl_idname, icon='GEOMETRY_NODES')


@bpy.app.handlers.persistent
def _on_load(*_args):
    try:
        drop_legacy_centers()
    except Exception as exc:
        print("DNMTools array centers:", exc)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.app.handlers.load_post.append(_on_load)
    # the file open while the add-on is enabled (bpy.data is not writable during register)
    bpy.app.timers.register(lambda: _on_load() or None, first_interval=0.1)
    for name in MENUS:
        getattr(bpy.types, name).append(menu_item)


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    for name in MENUS:
        getattr(bpy.types, name).remove(menu_item)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
