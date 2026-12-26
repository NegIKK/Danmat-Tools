"""Auto Light Move: G / R / S in Object Mode without the lag of heavy modifier stacks.

One macro per transform: prepare -> Blender's own transform -> finish (one undo step).
- a selected object whose own booleans / nodes use objects: a light copy is moved instead of it
  (its look is baked, children hidden) and the object takes over the transform at the end;
- any other selected object used by booleans / nodes somewhere (or with such children): detached
  while it moves.
Mirror, Lattice, Curve and the like stay live: their result is what one looks at while moving.
With nothing of that in the selection, or the option off, the operators are not available and the
key goes on to the normal transform.

Blender ends a cancelled macro without its last step, and undo / redo can land on the state in the
middle of one. Everything needed to finish is therefore stored in the file: a watching timer and the
undo / load handlers finish what is left.
"""

import json

import bpy

from ...libs import main_tools
from . import detach

STATE = "dnmt_auto_move"                  # scene property while a move is on: selection and active, JSON
CHANNELS = ("location", "rotation_euler", "rotation_quaternion", "rotation_axis_angle", "scale")
WATCH = 0.1


def enabled():
    from ...core.preferences import get_prefs

    return bool(getattr(get_prefs(), "auto_light_move", False))


# --- what to do with the selection ----------------------------------------------------------

def _heavy_modifiers(obj):
    """Modifiers that evaluate again when an object they use moves, and are slow."""
    return [m for m in getattr(obj, "modifiers", ()) if m.type in detach.AUTO_TYPES
            and getattr(getattr(m, "node_group", None), "name", "") != "DNMT Instance"]


def _wants_light(obj):
    return (obj.type == 'MESH' and obj.library is None and obj.override_library is None
            and detach.light_copy_of(obj) is None
            and any(main_tools.modifier_objects(m) - {obj} for m in _heavy_modifiers(obj)))


def plan(context):
    """(objects to replace with a light copy, objects to detach)."""
    selected = list(context.selected_objects)
    light = {o for o in selected if _wants_light(o)}

    def under_light(obj):
        parent = obj.parent
        while parent is not None:
            if parent in light:
                return True
            parent = parent.parent
        return False

    hosts = [o for o in selected if o in light and not under_light(o)]
    movers = [o for o in selected if o not in light and not under_light(o)]
    moving = set(movers).union(*(detach._descendants(o) for o in movers))
    used = set()
    if moving:
        for host in bpy.data.objects:
            for mod in _heavy_modifiers(host):
                used.update(target for _prop, _gn, target in detach._links(host, mod))
    cut = [o for o in movers if o in used or used.intersection(detach._descendants(o))]
    return hosts, cut


def _available(context):
    tools = context.scene.tool_settings
    return (context.mode == 'OBJECT' and bool(context.selected_objects) and enabled()
            and not tools.use_keyframe_insert_auto              # the keys would go to the copy
            and not tools.use_transform_data_origin and not tools.use_transform_skip_children)


# --- start / finish ---------------------------------------------------------------------------

def _has_instances(context, obj):
    """The result has instances: a baked copy would lose them."""
    evaluated = obj.evaluated_get(context.evaluated_depsgraph_get())
    return evaluated.evaluated_geometry().instances_pointcloud() is not None


def start(context):
    scene, layer = context.scene, context.view_layer
    hosts, cut = plan(context)
    hosts = [o for o in hosts if not _has_instances(context, o)]
    if not hosts and not cut:
        return
    active = layer.objects.active
    selected = list(context.selected_objects)
    scene[STATE] = json.dumps({"selected": [o.name for o in selected], "active": active.name if active else ""})
    copies = {obj: detach.make_light_copy(context, obj, auto=True) for obj in hosts}     # with the cuts still in
    if cut:
        detach.detach(scene, cut, auto=True)
    for copy in copies.values():
        copy.select_set(True)
    if active in copies:
        layer.objects.active = copies[active]
    layer.update()


def pending(scene):
    return scene.get(STATE) is not None


def finish(context):
    """Objects take over the transform of their copies, links come back, selection as before."""
    scene, layer = context.scene, context.view_layer
    if not pending(scene):
        return False
    try:
        state = json.loads(scene[STATE])
    except (TypeError, ValueError):
        state = {"selected": [], "active": ""}
    del scene[STATE]
    for copy in [o for o in scene.objects if o.get(detach.LIGHT_AUTO)]:
        obj = copy.get(detach.LIGHT_KEY)
        if obj is not None:
            for name in CHANNELS:
                setattr(obj, name, getattr(copy, name))
        detach.remove_light_copy(copy)
    detach.attach(scene, auto=True)
    for name in state["selected"]:
        obj = layer.objects.get(name)
        if obj is not None and obj.visible_get():
            obj.select_set(True)
    active = layer.objects.get(state["active"])
    if active is not None:
        layer.objects.active = active
    return True


# --- a cancelled move, undo, redo, load -----------------------------------------------------------

def _moving():
    """A transform (ours or Blender's) is running in some window."""
    return any(op.bl_idname.startswith(("OBJECT_OT_dnmt_auto_", "TRANSFORM_OT_"))
               for window in bpy.context.window_manager.windows for op in window.modal_operators)


def _finish_left():
    if _moving():
        return WATCH
    if pending(bpy.context.scene):
        finish(bpy.context)
    return None


def _watch(delay=WATCH):
    if not bpy.app.timers.is_registered(_finish_left):
        bpy.app.timers.register(_finish_left, first_interval=delay)


@bpy.app.handlers.persistent
def _on_state_change(*_args):
    if pending(bpy.context.scene):
        _watch(0.0)


# --- operators ----------------------------------------------------------------------------------

class OBJECT_OT_dnmt_auto_prepare(bpy.types.Operator):
    bl_idname = "object.dnmt_auto_prepare"
    bl_label = "Prepare Light Move"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        finish(context)                                    # left from a move that just ended
        start(context)
        if not bpy.app.background:
            _watch()
        return {'FINISHED'}


class OBJECT_OT_dnmt_auto_finish(bpy.types.Operator):
    bl_idname = "object.dnmt_auto_finish"
    bl_label = "Finish Light Move"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        context.view_layer.update()
        finish(context)
        return {'FINISHED'}


class _AutoTransform:
    bl_options = {'REGISTER', 'UNDO'}

    @classmethod
    def poll(cls, context):
        return _available(context) and any(plan(context))


class OBJECT_OT_dnmt_auto_translate(_AutoTransform, bpy.types.Macro):
    """Move without the lag of heavy modifiers (Auto Light Move)"""
    bl_idname = "object.dnmt_auto_translate"
    bl_label = "Move (Light)"


class OBJECT_OT_dnmt_auto_rotate(_AutoTransform, bpy.types.Macro):
    """Rotate without the lag of heavy modifiers (Auto Light Move)"""
    bl_idname = "object.dnmt_auto_rotate"
    bl_label = "Rotate (Light)"


class OBJECT_OT_dnmt_auto_resize(_AutoTransform, bpy.types.Macro):
    """Scale without the lag of heavy modifiers (Auto Light Move)"""
    bl_idname = "object.dnmt_auto_resize"
    bl_label = "Scale (Light)"


MACROS = ((OBJECT_OT_dnmt_auto_translate, "TRANSFORM_OT_translate", 'G'),
          (OBJECT_OT_dnmt_auto_rotate, "TRANSFORM_OT_rotate", 'R'),
          (OBJECT_OT_dnmt_auto_resize, "TRANSFORM_OT_resize", 'S'))
STEPS = (OBJECT_OT_dnmt_auto_prepare, OBJECT_OT_dnmt_auto_finish)
HANDLERS = ("undo_post", "redo_post", "load_post")

_keys = []


def register():
    for cls in STEPS:
        bpy.utils.register_class(cls)
    config = bpy.context.window_manager.keyconfigs.addon        # None in background
    keymap = config.keymaps.new(name="Object Mode", space_type='EMPTY') if config is not None else None
    for cls, transform, key in MACROS:
        bpy.utils.register_class(cls)
        cls.define("OBJECT_OT_dnmt_auto_prepare")
        cls.define(transform)
        cls.define("OBJECT_OT_dnmt_auto_finish")
        if keymap is not None:
            _keys.append((keymap, keymap.keymap_items.new(cls.bl_idname, key, 'PRESS')))
    for name in HANDLERS:
        getattr(bpy.app.handlers, name).append(_on_state_change)


def unregister():
    for name in HANDLERS:
        handlers = getattr(bpy.app.handlers, name)
        if _on_state_change in handlers:
            handlers.remove(_on_state_change)
    if bpy.app.timers.is_registered(_finish_left):
        bpy.app.timers.unregister(_finish_left)
    for keymap, item in _keys:
        keymap.keymap_items.remove(item)
    _keys.clear()
    for cls, _transform, _key in reversed(MACROS):
        bpy.utils.unregister_class(cls)
    for cls in reversed(STEPS):
        bpy.utils.unregister_class(cls)
