"""The Bevel operator: create, extend and edit attribute bevels on many objects.

Invoke (Edit Mode, edges selected on any number of objects):
- only empty edges, or Shift  -> a new bevel on every object with selected edges;
- edges of one bevel + empty  -> the empty edges join that bevel, then edit it;
- edges of several bevels     -> a menu: pick one of them or a new one.
In Object Mode (or from a viewport dot / the panel) it edits an existing bevel.

The modal (idea and keys from the ND add-on, HUD data in dnmt_draw.hud, drawn in the
DNMTools HUD look by libs.hud.panel_hud):
mouse = width, Alt = segments (also the wheel), Ctrl = profile, Shift = fine,
digits type the active value, W width type, H / C / S toggles, X deletes the
bevel, LMB / Enter confirm, RMB / Esc revert everything this run did.
"""

import bpy

from . import bevel_data, bevel_view, pure
from ...libs.dnmt_draw import hud as dhud
from ...libs.dnmt_draw import view
from ...libs.hud import panel_hud, screen_overlay

WIDTH_TYPES = ["OFFSET", "WIDTH", "DEPTH", "PERCENT", "ABSOLUTE"]
SEGMENT_PIXELS = 14.0          # mouse travel per segment with Alt held
PROFILE_PER_PIXEL = 0.004
FINE = 0.1                     # Shift
NEW_WIDTH_PIXELS = 18.0        # width of a brand new bevel when nothing is remembered
CONFIRM = {"LEFTMOUSE", "RET", "NUMPAD_ENTER", "SPACE"}
CANCEL = {"RIGHTMOUSE", "ESC"}
PASS = {"MIDDLEMOUSE", "TRACKPADPAN", "TRACKPADZOOM", "MOUSEROTATE", "NDOF_MOTION"}
TYPE_KEYS = {
    "ZERO": "0", "ONE": "1", "TWO": "2", "THREE": "3", "FOUR": "4", "FIVE": "5", "SIX": "6",
    "SEVEN": "7", "EIGHT": "8", "NINE": "9", "NUMPAD_0": "0", "NUMPAD_1": "1", "NUMPAD_2": "2",
    "NUMPAD_3": "3", "NUMPAD_4": "4", "NUMPAD_5": "5", "NUMPAD_6": "6", "NUMPAD_7": "7",
    "NUMPAD_8": "8", "NUMPAD_9": "9", "PERIOD": ".", "NUMPAD_PERIOD": ".", "COMMA": ".",
    "MINUS": "-", "NUMPAD_MINUS": "-",
}

_hud_handler = {"handle": None, "op": None}


def edit_objects(context):
    objects = [o for o in (getattr(context, "objects_in_mode_unique_data", None) or []) if o.type == "MESH"]
    return objects if context.mode == "EDIT_MESH" else []


def select_domain(context):
    """POINT in vertex-only select mode (vertex bevel), else EDGE."""
    try:
        mode = tuple(context.tool_settings.mesh_select_mode)
    except Exception:
        mode = tuple(bpy.context.tool_settings.mesh_select_mode)
    return "POINT" if mode == (True, False, False) else "EDGE"


def analyse(objects, domain="EDGE"):
    """[(obj, selected, membership)] and the set of touched bevels over all objects - bevels
    of ``domain`` only (edges, or vertices in vertex select mode)."""
    rows = []
    touched = set()
    for obj in objects:
        selected = bevel_data.selected_items(obj, domain)
        members = {n: m for n, m in bevel_data.membership(obj).items() if bevel_data.domain_of(obj, n) == domain}
        hit, _empty = pure.classify(selected, members)
        touched.update(hit)
        rows.append((obj, selected, members))
    return rows, sorted(touched, key=pure.bevel_number)


def _window_region(context):
    area = context.area
    if area is None:
        return None
    for region in area.regions:
        if region.type == "WINDOW":
            return region
    return None


def _draw_hud():
    op = _hud_handler["op"]
    if op is None:
        return
    try:
        op.build_hud()
        panel_hud.draw(op.hud)
    except Exception:
        pass


class DNMTMODS_OT_bevel(bpy.types.Operator):
    bl_idname = "dnmt_mods.bevel"
    bl_label = "Bevel"
    bl_description = (
        "Attribute bevel on the selected edges of every object in Edit Mode.\n"
        "Edges of one existing bevel: the empty ones join it. Several bevels: pick one.\n"
        "Shift: always a new bevel. Object Mode: edit a bevel of the active object"
    )
    bl_options = {"REGISTER", "UNDO", "GRAB_CURSOR_X", "BLOCKING"}

    target: bpy.props.StringProperty(
        name="Bevel", default="", options={"SKIP_SAVE", "HIDDEN"},
        description="'' = decide from the selection, NEW = new bevel, else a bevel attribute name",
    )
    edit_only: bpy.props.BoolProperty(default=False, options={"SKIP_SAVE", "HIDDEN"})

    @classmethod
    def poll(cls, context):
        if context.area is None or context.area.type != "VIEW_3D":
            return False
        if context.mode == "EDIT_MESH":
            return True
        if context.mode != "OBJECT":
            return False
        objects = list(context.selected_objects) + [context.active_object]
        return any(o is not None and bevel_data.bevel_mods(o) for o in objects)

    # Invoke -------------------------------------------------------------------------------
    def invoke(self, context, event):
        self.change = None
        self.created = False
        scene = context.scene
        from . import stack_edit

        if stack_edit.session_host(context.active_object) is not None:      # picking edges for a mark
            return bpy.ops.dnmt_mods.marks_finish('INVOKE_DEFAULT', kind='BEVEL')

        if self.edit_only or context.mode != "EDIT_MESH":
            name = self.target or self._pick_object_mode(context)
            if name is None:
                return {"CANCELLED"}
            if name == "":
                return {"CANCELLED"}  # menu shown
            return self._start(context, event, name)

        objects = edit_objects(context)
        domain = select_domain(context)
        rows, touched = analyse(objects, domain)
        if not any(selected for _obj, selected, _m in rows):
            self.report({"INFO"}, "Select vertices first" if domain == "POINT" else "Select edges first")
            return {"CANCELLED"}

        target = self.target
        if not target:
            kind, value = pure.decide(touched, event.shift)
            if kind == "pick":
                self._menu(context, value)
                return {"CANCELLED"}
            target = "NEW" if kind == "new" else value

        if target == "NEW":
            name = bevel_data.new_attr_name()
            params = self._new_params(context, objects)
            plan = [(obj, selected) for obj, selected, _m in rows]
            self.created = True
        else:
            name = target
            group = bevel_data.group_objects(scene, name)
            source = next((bevel_data.find_mod(o, name) for o in group), None)
            params = bevel_data.read_params(source) if source is not None else self._new_params(context, objects)
            plan = []
            for obj, selected, members in rows:
                _hit, empty = pure.classify(selected, members)
                plan.append((obj, empty))
        self.change = bevel_data.assign(plan, name, params, smoothing=scene.dnmt_mods.auto_smooth,
                                        domain=domain if target == "NEW" else None)
        bevel_view.invalidate()
        return self._start(context, event, name)

    def _pick_object_mode(self, context):
        obj = context.active_object
        names = list(bevel_data.bevel_mods(obj)) if obj is not None else []
        if not names:
            for other in context.selected_objects:
                names.extend(n for n in bevel_data.bevel_mods(other) if n not in names)
        if not names:
            self.report({"INFO"}, "The active object has no DNMT bevels")
            return None
        if len(names) == 1:
            return names[0]
        self._menu(context, names, allow_new=False)
        return ""

    def _menu(self, context, names, allow_new=True):
        def draw(menu, _context):
            layout = menu.layout
            layout.operator_context = "INVOKE_DEFAULT"
            for name in names:
                op = layout.operator(DNMTMODS_OT_bevel.bl_idname, text=pure.display_name(name), icon="MOD_BEVEL")
                op.target = name
                op.edit_only = not allow_new
            if allow_new:
                layout.separator()
                op = layout.operator(DNMTMODS_OT_bevel.bl_idname, text="New Bevel", icon="ADD")
                op.target = "NEW"

        context.window_manager.popup_menu(draw, title="Which bevel?", icon="MOD_BEVEL")

    def _new_params(self, context, objects):
        from ...core.preferences import get_prefs

        prefs = get_prefs()
        if prefs is not None and not prefs.bevel_remember_last:
            # exact values from the preferences
            return {
                "offset_type": prefs.bevel_offset_type, "width": prefs.bevel_width,
                "segments": prefs.bevel_segments, "profile": prefs.bevel_profile,
                "harden_normals": prefs.bevel_harden_normals, "use_clamp_overlap": prefs.bevel_clamp_overlap,
                "loop_slide": prefs.bevel_loop_slide,
            }
        s = context.scene.dnmt_mods
        params = dict(bevel_data.DEFAULT_PARAMS)
        params["segments"] = max(1, s.last_segments)
        params["profile"] = s.last_profile
        if s.last_offset_type in WIDTH_TYPES:
            params["offset_type"] = s.last_offset_type
        pixels = s.last_width_px if s.last_width_px > 0.0 else NEW_WIDTH_PIXELS
        params["width"] = max(1e-6, self._pixel_size(context, objects) * pixels)
        return params

    # Modal ------------------------------------------------------------------------------
    def _start(self, context, event, name):
        scene = context.scene
        self.bevel = name
        self.objects = [o.name for o in bevel_data.group_objects(scene, name)]
        if not self.objects:
            if self.change is not None:
                self.change.revert()
            self.report({"INFO"}, "Nothing to bevel")
            return {"CANCELLED"}
        mods = self._mods()
        active = context.active_object
        lead = bevel_data.find_mod(active, name) if active is not None and active.name in self.objects else None
        lead = lead or mods[0]
        self.params = bevel_data.read_params(lead)
        self.before = {o: bevel_data.read_params(m) for o, m in zip(self.objects, mods)}
        self._apply()
        self.pixel = self._pixel_size(context, [bpy.data.objects[n] for n in self.objects])
        if self._percent():
            self.saved = {"percent": self.params["width"], "length": self.pixel * NEW_WIDTH_PIXELS}
        else:
            self.saved = {"percent": 10.0, "length": self.params["width"]}
        self.typed = None            # (param, text)
        self.segment_travel = 0.0
        self.last_x = event.mouse_x
        self.deleted = False
        self.hud = dhud.Hud(pure.display_name(name), accent=pure.bevel_color(name))
        region = context.region
        if region is not None and region.type == "WINDOW":
            self.hud.anchor = (event.mouse_region_x, event.mouse_region_y)
        else:  # started from the N-panel: put the HUD in the middle of the viewport
            window_region = _window_region(context)
            if window_region is not None:
                self.hud.anchor = (window_region.width * 0.35, window_region.height * 0.6)
        self.shift = self.alt = self.ctrl = False

        bevel_view.state["modal"] = name
        bevel_view.state["highlight"] = [(o, name) for o in self.objects]
        _hud_handler["op"] = self
        if _hud_handler["handle"] is None:
            _hud_handler["handle"] = bpy.types.SpaceView3D.draw_handler_add(_draw_hud, (), "WINDOW", "POST_PIXEL")
        context.window_manager.modal_handler_add(self)
        view.tag_redraw()
        return {"RUNNING_MODAL"}

    def _mods(self):
        result = []
        for obj_name in self.objects:
            obj = bpy.data.objects.get(obj_name)
            mod = bevel_data.find_mod(obj, self.bevel) if obj is not None else None
            if mod is not None:
                result.append(mod)
        return result

    def _apply(self):
        for mod in self._mods():
            bevel_data.write_params(mod, self.params)

    @staticmethod
    def _pixel_size(context, objects):
        """World size of one screen pixel at the middle of the objects."""
        points = [o.matrix_world.translation for o in objects if o is not None]
        if not points:
            return 0.001
        centre = sum(points, points[0] * 0.0) / len(points)
        try:
            region = context.region
            if region is not None and region.type == "WINDOW" and context.region_data is not None:
                return max(1e-7, view.pixel_to_world(context, centre, 1.0))
            window_region = _window_region(context)
            if window_region is None:
                return 0.001
            with context.temp_override(region=window_region):
                return max(1e-7, view.pixel_to_world(bpy.context, centre, 1.0))
        except Exception:
            return 0.001

    def _percent(self):
        return self.params["offset_type"] == "PERCENT"

    def active_param(self):
        if self.alt:
            return "segments"
        if self.ctrl:
            return "profile"
        return "width"

    def modal(self, context, event):
        self.shift, self.alt, self.ctrl = event.shift, event.alt, event.ctrl
        try:
            result = self._handle(context, event)
        except Exception:
            import traceback

            traceback.print_exc()
            self._cancel(context)
            return {"CANCELLED"}
        view.tag_redraw()
        return result

    def _handle(self, context, event):
        kind, value = event.type, event.value
        if kind in PASS:
            return {"PASS_THROUGH"}
        if kind == "MOUSEMOVE":
            self._mouse(context, event)
            return {"RUNNING_MODAL"}
        if value != "PRESS":
            return {"RUNNING_MODAL"}
        if kind in CONFIRM:
            if self.typed is not None:
                self._commit_typed()          # Enter / Space after typing apply the bevel too
            return self._finish(context)
        if kind in CANCEL:
            if self.typed is not None and kind == "ESC":
                self.typed = None
                return {"RUNNING_MODAL"}
            self._cancel(context)
            return {"CANCELLED"}
        if kind in TYPE_KEYS:
            self._type(TYPE_KEYS[kind])
            return {"RUNNING_MODAL"}
        if kind == "BACK_SPACE" and self.typed is not None:
            param, text = self.typed
            self.typed = (param, text[:-1]) if text else None
            self._apply_typed()
            return {"RUNNING_MODAL"}
        if kind in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}:
            step = 1 if kind == "WHEELUPMOUSE" else -1
            if event.ctrl:
                self.params["profile"] = min(1.0, max(0.0, round(self.params["profile"] + step * 0.05, 3)))
            else:
                self.params["segments"] = max(1, self.params["segments"] + step)
            self._apply()
            return {"RUNNING_MODAL"}
        if kind == "W":
            was_percent = self._percent()
            index = WIDTH_TYPES.index(self.params["offset_type"]) if self.params["offset_type"] in WIDTH_TYPES else 1
            self.params["offset_type"] = WIDTH_TYPES[(index + 1) % len(WIDTH_TYPES)]
            if was_percent != self._percent():
                # a percentage and a length share one value: keep each side's own
                key_old = "percent" if was_percent else "length"
                key_new = "percent" if self._percent() else "length"
                self.saved[key_old] = self.params["width"]
                self.params["width"] = self.saved[key_new]
            self.typed = None
        elif kind == "H":
            self.params["harden_normals"] = not self.params["harden_normals"]
        elif kind == "C":
            self.params["use_clamp_overlap"] = not self.params["use_clamp_overlap"]
        elif kind == "S":
            self.params["loop_slide"] = not self.params["loop_slide"]
        elif kind in {"X", "DEL"}:
            return self._delete(context)
        elif kind == "U":
            self._make_unique(context)
            return {"RUNNING_MODAL"}
        else:
            return {"RUNNING_MODAL"}
        self._apply()
        return {"RUNNING_MODAL"}

    def _mouse(self, context, event):
        dx = event.mouse_x - self.last_x
        self.last_x = event.mouse_x
        if context.region is not None and abs(dx) > context.region.width * 0.5:
            return  # cursor wrapped around the region
        param = self.active_param()
        if self.typed is not None and self.typed[0] == param:
            return
        fine = FINE if self.shift else 1.0
        if param == "width" and self._percent():
            self.params["width"] = min(100.0, max(0.0, self.params["width"] + dx * 0.2 * fine))
        elif param == "width":
            self.params["width"] = max(0.0, self.params["width"] + dx * self.pixel * fine)
        elif param == "profile":
            self.params["profile"] = min(1.0, max(0.0, self.params["profile"] + dx * PROFILE_PER_PIXEL * fine))
        elif param == "segments":
            self.segment_travel += dx * fine
            steps = int(self.segment_travel / SEGMENT_PIXELS)
            if steps:
                self.segment_travel -= steps * SEGMENT_PIXELS
                self.params["segments"] = max(1, self.params["segments"] + steps)
        self._apply()

    def _type(self, char):
        param = self.active_param()
        text = self.typed[1] if self.typed is not None and self.typed[0] == param else ""
        self.typed = (param, pure.type_char(text, char))
        self._apply_typed()

    def _apply_typed(self):
        if self.typed is None:
            return
        param, text = self.typed
        number = pure.parse_typed(text)
        if number is None:
            return
        if param == "width" and self._percent():
            self.params["width"] = min(100.0, max(0.0, number))
        elif param == "width":
            unit = bpy.context.scene.unit_settings
            factor = pure.display_factor(unit.system, unit.length_unit, unit.scale_length)
            self.params["width"] = max(0.0, number / factor)
        elif param == "segments":
            self.params["segments"] = max(1, int(round(number)))
        elif param == "profile":
            self.params["profile"] = min(1.0, max(0.0, number))
        self._apply()

    def _commit_typed(self):
        self._apply_typed()
        self.typed = None

    # Endings ----------------------------------------------------------------------------
    def _cleanup(self, context):
        bevel_view.state["modal"] = None
        bevel_view.state["highlight"] = []
        bevel_view.invalidate()
        if _hud_handler["op"] is self:
            _hud_handler["op"] = None
            if _hud_handler["handle"] is not None:
                bpy.types.SpaceView3D.draw_handler_remove(_hud_handler["handle"], "WINDOW")
                _hud_handler["handle"] = None
            screen_overlay.clear()
        view.tag_redraw()

    def _finish(self, context):
        s = context.scene.dnmt_mods
        if self.pixel > 0.0 and not self._percent():
            s.last_width_px = self.params["width"] / self.pixel
        s.last_segments = self.params["segments"]
        s.last_profile = self.params["profile"]
        s.last_offset_type = self.params["offset_type"]
        self._cleanup(context)
        return {"FINISHED"}

    def _cancel(self, context):
        for obj_name, params in self.before.items():
            obj = bpy.data.objects.get(obj_name)
            mod = bevel_data.find_mod(obj, self.bevel) if obj is not None else None
            if mod is not None:
                bevel_data.write_params(mod, params)
        if self.change is not None:
            self.change.revert()
        self._cleanup(context)

    def _scope(self, context):
        """Objects the edges / object actions work on: Edit Mode objects with this bevel,
        else the active object (the one whose dot was clicked)."""
        if getattr(context, "mode", bpy.context.mode) == "EDIT_MESH":
            return [o for o in edit_objects(context) if bevel_data.find_mod(o, self.bevel) is not None]
        active = context.active_object
        if active is not None and active.name in self.objects:
            return [active]
        obj = bpy.data.objects.get(self.objects[0]) if self.objects else None
        return [obj] if obj is not None else []

    def _delete(self, context):
        """X: off the selected edges (Edit Mode) or off this object - never off the whole scene."""
        self._apply()                                   # the values seen stay on the others
        if getattr(context, "mode", bpy.context.mode) == "EDIT_MESH":
            count = bevel_data.remove_from_selected_edges(self._scope(context), self.bevel)
            self.report({"INFO"}, f"{count} edge(s) taken out of {pure.display_name(self.bevel)}")
        else:
            scope = self._scope(context)
            for obj in scope:
                bevel_data.remove_from_object(obj, self.bevel)
            self.report({"INFO"}, f"{pure.display_name(self.bevel)} removed from {', '.join(o.name for o in scope)}")
        self._cleanup(context)
        return {"FINISHED"}

    def _make_unique(self, context):
        """U: the objects in scope get their own copy of the bevel (same edges and values)."""
        scope = self._scope(context)
        if not scope or len(scope) == len(self.objects):
            self.report({"INFO"}, "Already unique")
            return
        new = bevel_data.make_unique(scope, self.bevel)
        self.before = {o.name: self.before.get(o.name, self.params) for o in scope}
        self.objects = [o.name for o in scope]
        self.bevel = new
        self.hud.title = pure.display_name(new)
        self.hud.accent = pure.bevel_color(new)
        bevel_view.state["modal"] = new
        bevel_view.state["highlight"] = [(o, new) for o in self.objects]
        bevel_view.invalidate()
        self.report({"INFO"}, f"{pure.display_name(new)}: own bevel for {len(scope)} object(s)")

    # HUD --------------------------------------------------------------------------------
    def build_hud(self):
        hud = self.hud
        hud.clear()
        unit = bpy.context.scene.unit_settings
        hud.tags.append("NEW" if self.created else "EDIT")
        if self.change is not None and self.change.edge_count and not self.created:
            hud.tags.append(f"+{self.change.edge_count} edges")
        hud.tags.append(f"{len(self.objects)} obj")
        param = self.active_param()
        typed = self.typed[1] if self.typed is not None else None
        if self._percent():
            hud.param("Width", f"{self.params['width']:.1f} %", key="Move", active=param == "width",
                      typed=typed if param == "width" else None)
        else:
            value = pure.format_length(self.params["width"], unit.system, unit.length_unit, unit.scale_length, 3)
            hud.param("Width", value, key="Move", active=param == "width", typed=typed if param == "width" else None)
        hud.param("Segments", str(self.params["segments"]), key="Alt / Wheel", active=param == "segments",
                  typed=typed if param == "segments" else None)
        hud.param("Profile", f"{self.params['profile']:.2f}", key="Ctrl", active=param == "profile",
                  typed=typed if param == "profile" else None)
        hud.separator()
        hud.choice("Width type", self.params["offset_type"].capitalize(), key="W")
        hud.toggle("Harden normals", self.params["harden_normals"], key="H")
        hud.toggle("Clamp overlap", self.params["use_clamp_overlap"], key="C")
        hud.toggle("Loop slide", self.params["loop_slide"], key="S")
        hud.separator()
        hud.action("Make unique", key="U")
        hud.action("Remove from edges" if bpy.context.mode == "EDIT_MESH" else "Remove from object", key="X")
        hud.footer = "LMB / Enter confirm  ·  RMB / Esc cancel  ·  Shift fine  ·  0-9 type"


CLASSES = (DNMTMODS_OT_bevel,)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    if _hud_handler["handle"] is not None:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_hud_handler["handle"], "WINDOW")
        except Exception:
            pass
        _hud_handler["handle"] = None
    _hud_handler["op"] = None
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
