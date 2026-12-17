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
CENTER_KEY = "dnmt_center"           # Empty standing in for an object as the center of an array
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


def node_group(name):
    """The group of this file, appended from the add-on's .blend when missing."""
    group = bpy.data.node_groups.get(name)
    if group is None or group.bl_idname != 'GeometryNodeTree':
        with bpy.data.libraries.load(str(BLEND), link=False) as (source, target):
            if name not in source.node_groups:
                raise RuntimeError(f"{name} is missing in {BLEND.name}")
            target.node_groups = [name]
        group = target.node_groups[0]
        if group.asset_data is not None:
            group.asset_clear()             # an asset of the library, not of every project
        group.use_fake_user = False
    group.is_modifier = True                # older files: the group could not be picked in a modifier
    return group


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
            return getattr(inputs, item.identifier).value if inputs is not None else mod.get(item.identifier)
    return None


# --- array centers without dependency cycles ---------------------------------------------------
# Object Info makes a modifier wait for the whole geometry of its object, even when only the
# transform is read. A part arrayed around its host and then attached to / cut from that host is
# a cycle; an Empty at the host's origin gives the same center and axes without the geometry.

def is_center(obj):
    return bool(obj.get(CENTER_KEY))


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


def center_empty(host):
    """The Empty at the origin of ``host`` (a child without own transform), made when missing."""
    from . import bools

    for child in host.children:
        if is_center(child):
            if not child.users_collection:      # deleted by hand while an array still used it
                bools.link_like(child, host)
            return child
    empty = bpy.data.objects.new(f"{bools.base_name(host.name)}_center", None)
    empty[CENTER_KEY] = True
    empty.empty_display_type = 'ARROWS'
    empty.empty_display_size = 0.1
    bools.link_like(empty, host)
    empty.parent = host
    return empty


def free_centers(host):
    """Replace the array centers that depend on their own array, among everything ``host`` is
    made of. All other settings stay. Returns the changed objects."""
    changed = []
    for obj in _closure(host):
        for mod in getattr(obj, "modifiers", ()):
            center = input_value(mod, "Center Object") if is_group(mod, RADIAL) else None
            if center is not None and center is not obj and obj in _closure(center):
                from .bools import set_gn_input
                set_gn_input(mod, "Center Object", center_empty(center))
                obj.update_tag()
                changed.append(obj)
    return changed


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
            set_input(add_modifier(part, RADIAL), "Center Object", active)
        for obj in (active, *parts):                    # a part the active one is made of: its Empty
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
    _copy_modifiers(source, obj, index)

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


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    for name in MENUS:
        getattr(bpy.types, name).append(menu_item)


def unregister():
    for name in MENUS:
        getattr(bpy.types, name).remove(menu_item)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
