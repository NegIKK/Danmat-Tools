"""Offset Cut: a cut on one side of the selected edges, shown over the mesh and made only on confirm.

The mouse picks the side and the width: the cut runs under it. The maths and the cut are in offset_cut_core.
"""

import types

import bmesh
import bpy
import numpy as np
from mathutils import Vector

from . import offset_cut_core as core
from ...libs.dnmt_draw import hud as dhud
from ...libs.dnmt_draw import prims, style, view
from ...libs.hud import panel_hud, screen_overlay

FINE = 0.1                             # Shift
CONFIRM = {"LEFTMOUSE", "RET", "NUMPAD_ENTER", "SPACE"}
NAVIGATION = {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "WHEELINMOUSE", "WHEELOUTMOUSE", "TRACKPADPAN",
              "TRACKPADZOOM", "MOUSEROTATE", "MOUSESMARTZOOM"}
UNITS = {'KILOMETERS': "km", 'METERS': "m", 'CENTIMETERS': "cm", 'MILLIMETERS': "mm", 'MICROMETERS': "um",
         'MILES': "mi", 'FEET': "ft", 'INCHES': "in", 'THOU': "thou"}


def show_length(scene, length):
    units = scene.unit_settings
    if units.system == 'NONE':
        return f"{length:.4g}"
    return bpy.utils.units.to_string(units.system, 'LENGTH', length * units.scale_length, precision=4)


def read_length(scene, text):
    """A typed length in scene units ("5", "5mm"); None: not a number yet."""
    units, text = scene.unit_settings, text.replace(",", ".")
    try:
        if units.system == 'NONE':
            return float(text)
        unit = UNITS.get(units.length_unit)
        return bpy.utils.units.to_value(units.system, 'LENGTH', text, str_ref_unit=unit) / units.scale_length
    except (ValueError, TypeError):
        return None


class MESH_OT_DnmtOffsetCut(bpy.types.Operator):
    """Cut the faces on one side of the selected edges, at the same distance everywhere. The cut is only shown until it is confirmed; UVs stay as they are"""
    bl_idname = "mesh.dnmt_offset_cut"
    bl_label = "Offset Cut"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    percent: bpy.props.BoolProperty(name="Percent", description="The same share of every edge the cut runs across, instead of the same distance", default=False)  # type: ignore
    offset: bpy.props.FloatProperty(name="Offset", description="Distance from the selected edges", default=0.1, min=0.0, soft_max=10.0, subtype='DISTANCE', precision=4)  # type: ignore
    share: bpy.props.FloatProperty(name="Share", description="How far along the edges ahead", default=50.0, min=0.0, max=100.0, subtype='PERCENTAGE')  # type: ignore
    flip: bpy.props.BoolProperty(name="Other Side", default=False)  # type: ignore
    sides: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})  # type: ignore

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH'

    def draw(self, _context):
        col = self.layout.column()
        col.use_property_split = True
        col.prop(self, "share" if self.percent else "offset")
        col.prop(self, "percent")
        col.prop(self, "flip")

    # -- the cut ----------------------------------------------------------------------------------
    def execute(self, context):
        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data)
        try:
            sides = core.find_sides(bm, obj.matrix_world)
        except core.SelectionError as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        numbers = tuple(int(n) for n in self.sides.split(",") if n)
        if not numbers or numbers[-1] >= len(sides):
            numbers = core.matching(sides, 0)
        if self.flip:
            numbers = core.flipped(sides, numbers)
        plan = core.Plan(sides, numbers, self.percent)
        s = self.share / 100.0 if self.percent else plan.share(self.offset)
        if s * plan.room < 1e-7 or s <= 0.0:
            self.report({'WARNING'}, "No room for a cut on this side" if plan.room < 1e-9 else "The offset is zero")
            return {'CANCELLED'}
        edges = plan.cut(bm, obj.matrix_world, s)
        if bm.select_mode == {'FACE'}:                     # an edge cannot stay selected there
            context.tool_settings.mesh_select_mode = (False, True, False)
            bm.select_mode = {'EDGE'}
        for items in (bm.faces, bm.edges, bm.verts):
            for item in items:
                item.select = False
        for edge in edges:
            edge.select_set(True)
        bm.select_history.clear()
        bmesh.update_edit_mesh(obj.data, loop_triangles=True, destructive=True)
        return {'FINISHED'}

    # -- start / end ------------------------------------------------------------------------------
    def invoke(self, context, event):
        if context.area is None or context.area.type != 'VIEW_3D':
            return self.execute(context)
        region = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if context.region is not None and context.region.type == 'WINDOW':
            region = context.region
        rv3d = context.region_data or context.space_data.region_3d
        self.area = context.area
        self.view = types.SimpleNamespace(region=region, region_data=rv3d, space_data=context.space_data)
        self.obj = context.edit_object
        bm = bmesh.from_edit_mesh(self.obj.data)
        try:
            self.all_sides = core.find_sides(bm, self.obj.matrix_world)
        except core.SelectionError as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        self.counts = len(bm.verts), len(bm.edges), len(bm.faces)
        self.normals = self._normals(bm)
        self.flip, self.typed, self.s = False, "", 0.0
        self.mouse = self.last = Vector((event.mouse_x - region.x, event.mouse_y - region.y))
        self.snap = False
        self._read_plans()
        self.plan = self.plans[0]
        self.update(context)
        self.hud = dhud.Hud("Offset Cut", accent=style.COLOR_HUD_ACTIVE)
        self.handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _normals(self, bm):
        turn = self.obj.matrix_world.to_3x3().inverted_safe().transposed()
        faces = {run[0] for side in self.all_sides for run in side.runs}
        bm.faces.ensure_lookup_table()
        return {k: turn @ bm.faces[k].normal for k in faces}

    def _read_plans(self):
        """A plan for every side the mouse can pick, and their pieces of faces beside the edges as arrays."""
        made, self.plans = {}, []
        for number in range(len(self.all_sides)):
            numbers = core.matching(self.all_sides, number)
            if numbers not in made:
                made[numbers] = core.Plan(self.all_sides, numbers, self.percent)
            self.plans.append(made[numbers])
        quads, normals, self.owners, self.spans = [], [], [], []
        for number, plan in enumerate(self.plans):
            shapes, spans, last, segments = plan.pieces(number)
            quads.append(shapes)
            normals += [self.normals[plan.faces[k]] for k in segments]
            self.spans += [(*span, end) for span, end in zip(spans, last)]
            self.owners += [number] * len(segments)
        self.quads, self.quad_normals = np.concatenate(quads), np.array(normals, float)

    def _finish(self):
        if self.handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self.handle, 'WINDOW')
            self.handle = None
        screen_overlay.clear()
        screen_overlay.hide()
        self.area.tag_redraw()

    def cancel(self, _context):
        """Blender ends the operator (another file, quitting)."""
        self._finish()

    # -- the mouse ----------------------------------------------------------------------------------
    def _project(self, points):
        """(pixels, depth) of world points; depth <= 0 is behind the camera."""
        m = np.array(self.view.region_data.perspective_matrix)
        clip = points @ m[:3, :3].T + m[:3, 3]
        w = points @ m[3, :3] + m[3, 3]
        size = np.array((self.view.region.width, self.view.region.height))
        safe = np.where(w > 1e-6, w, 1.0)[..., None]
        return (clip[..., :2] / safe * 0.5 + 0.5) * size, clip[..., 2] / safe[..., 0], w > 1e-6

    def _facing(self, centres, normals):
        """Which faces look at the viewer; all of them with X-Ray."""
        if view.is_xray_active(self.view):
            return np.ones(len(centres), bool)
        region_data = self.view.region_data
        back = np.array(region_data.view_rotation @ Vector((0.0, 0.0, 1.0)))
        if region_data.is_perspective:
            back = np.array(region_data.view_matrix.inverted().translation) - centres
        return (normals * back).sum(axis=1) > 0.0

    def under_mouse(self):
        """(side, s): the side whose faces are under the mouse, or the nearest one, and the cut that runs through it."""
        mouse = np.array(self.mouse)
        flat, depth, front = self._project(self.quads)
        usable = front.all(axis=1)
        if not usable.any():
            return None
        seen = usable & self._facing(self.quads.mean(axis=1), self.quad_normals)
        usable = seen if seen.any() else usable
        a, b = flat, np.roll(flat, -1, axis=1)
        line, way = b - a, mouse - a
        t = np.clip((way * line).sum(axis=2) / np.maximum((line ** 2).sum(axis=2), 1e-9), 0.0, 1.0)
        distance = np.linalg.norm(way - line * t[..., None], axis=2).min(axis=1)
        turns = line[..., 0] * way[..., 1] - line[..., 1] * way[..., 0]
        area = (a[..., 0] * b[..., 1] - a[..., 1] * b[..., 0]).sum(axis=1)
        inside = ((turns >= 0).all(axis=1) | (turns <= 0).all(axis=1)) & (abs(area) > 1e-3)
        distance[inside] = 0.0
        distance[~usable] = np.inf
        near = np.flatnonzero(distance <= distance.min() + 1e-6)
        best = near[np.argmin(depth[near].mean(axis=1))]
        low, high, last = self.spans[best]
        part = self._solve(self.quads[best], mouse)
        if part == 1.0 and last and high < 1.0 and not self.percent:
            return self.owners[best], self._beyond(best, mouse)
        return self.owners[best], low + (high - low) * part

    def _beyond(self, best, mouse):
        """s where the cut would pass the mouse had it not stopped here: other points still have room."""
        a, b, c, d = self.quads[best]
        high = self.spans[best][1]
        line = (c - d) / np.linalg.norm(c - d)
        away = np.cross(self.quad_normals[best], line)
        away /= max(np.linalg.norm(away), 1e-12)
        rest = (1.0 - high) * self.plans[self.owners[best]].room
        return high + (1.0 - high) * self._solve(np.array((d, c, c + away * rest, d + away * rest)), mouse)

    def _solve(self, quad, mouse):
        """Share of a quad from its first side to the opposite one where the line across it passes the mouse."""
        def past(k):
            (p, q), _depth, _front = self._project(np.array((quad[0] + (quad[3] - quad[0]) * k, quad[1] + (quad[2] - quad[1]) * k)))
            line = q - p
            return line[0] * (mouse - p)[1] - line[1] * (mouse - p)[0]

        (p, q, r), _depth, _front = self._project(np.array((quad[0], quad[1], quad[2:].mean(axis=0))))
        sign = 1.0 if (q - p)[0] * (r - p)[1] - (q - p)[1] * (r - p)[0] >= 0 else -1.0
        if past(0.0) * sign <= 0:
            return 0.0
        if past(0.9999) * sign >= 0:
            return 1.0
        low, high = 0.0, 1.0
        for _ in range(24):
            middle = (low + high) / 2
            low, high = (middle, high) if past(middle) * sign > 0 else (low, middle)
        return low

    def update(self, context):
        found = self.under_mouse()
        if found is not None:
            side, self.s = found
            self.plan = self.plans[side]
            if self.snap:
                self._round(context)
        value = self.typed_value(context)
        if value is not None:
            self.s = min(max(value / 100.0, 0.0), 1.0) if self.percent else self.plan.share(value)

    def _round(self, context):
        """Ctrl: whole steps, 5% or a round length."""
        if self.percent:
            self.s = round(self.s * 20) / 20
        elif self.s * self.plan.room > 1e-9:
            scale = context.scene.unit_settings.scale_length
            step = 10.0 ** np.floor(np.log10(self.s * self.plan.room * scale)) / 10.0 / scale
            self.s = self.plan.share(float(round(self.s * self.plan.room / step) * step))

    def typed_value(self, context):
        if not self.typed:
            return None
        if not self.percent:
            return read_length(context.scene, self.typed)
        try:
            return float(self.typed)
        except ValueError:
            return None

    # -- events ----------------------------------------------------------------------------------------
    def modal(self, context, event):
        if context.mode != 'EDIT_MESH' or context.edit_object != self.obj:
            self._finish()
            return {'CANCELLED'}
        try:
            result = self._event(context, event)
        except Exception:
            import traceback

            traceback.print_exc()
            result = {'CANCELLED'}
        self.area.tag_redraw()
        if result & {'FINISHED', 'CANCELLED'}:
            self._finish()
        return result

    def _event(self, context, event):
        kind, press = event.type, event.value == 'PRESS'
        region = self.view.region
        if kind == 'MOUSEMOVE':
            mouse = Vector((event.mouse_x - region.x, event.mouse_y - region.y))
            self.mouse = self.mouse + (mouse - self.last) * (FINE if event.shift else 1.0)
            self.last = mouse
            self.snap = event.ctrl
            self.update(context)
            # Blender makes its drag gestures (Alt + middle button: view along an axis) of moves nobody took
            return {'PASS_THROUGH'}
        if kind in {'LEFT_CTRL', 'RIGHT_CTRL'}:
            self.snap = press
            self.update(context)
            return {'RUNNING_MODAL'}
        if kind in NAVIGATION or kind.startswith("NDOF") or (event.alt and kind == 'LEFTMOUSE'):
            return {'PASS_THROUGH'}
        if not press:
            return {'RUNNING_MODAL'}
        if kind in CONFIRM:
            return self._confirm(context)
        if kind in {'ESC', 'RIGHTMOUSE'}:
            return {'CANCELLED'}
        if kind == 'BACK_SPACE':
            self.typed = "" if event.ctrl else self.typed[:-1]
        elif event.unicode and event.unicode in "0123456789.,":
            self.typed += event.unicode.replace(",", ".")
        elif kind == 'P':
            self.percent = not self.percent
            self.typed = ""
            self._read_plans()
        self.update(context)
        return {'RUNNING_MODAL'}

    def _confirm(self, context):
        bm = bmesh.from_edit_mesh(self.obj.data)
        if (len(bm.verts), len(bm.edges), len(bm.faces)) != self.counts:
            self.report({'WARNING'}, "The mesh has changed")
            return {'CANCELLED'}
        self.sides = ",".join(map(str, self.plan.numbers))
        if self.percent:
            self.share = self.s * 100.0
        else:
            self.offset = self.s * self.plan.room
        return self.execute(context)

    # -- drawing -----------------------------------------------------------------------------------------
    def _draw(self):
        if bpy.context.area != self.area or bpy.context.region != self.view.region:
            return
        try:
            self._draw_cut()
            self._draw_hud()
        except Exception as error:                         # drawing must not break the tool
            print("DNMTools Offset Cut:", error)

    def _draw_cut(self):
        plan, scale, batches = self.plan, style.ui_scale(), prims.Batches()
        starts, ends = plan.places(0.0), plan.places(self.s)
        a, _depth, a_front = self._project(starts)
        b, _depth, b_front = self._project(ends)
        shown = (a_front & b_front).tolist()
        a, b = [Vector(p) for p in a.tolist()], [Vector(p) for p in b.tolist()]
        pairs = np.array(plan.beside)
        facing = self._facing(starts[pairs].mean(axis=1), np.array([self.normals[face] for face in plan.faces], float)).tolist()
        wire, fill = style.COLOR_PREVIEW_WIRE, style.COLOR_PREVIEW_FACE
        behind = (*wire[:3], wire[3] * 0.25)
        lit = set()
        for (i, j), front in zip(plan.beside, facing):
            if front:
                lit |= {i, j}
                if shown[i] and shown[j]:
                    batches.add(fill, [tuple(p) for p in (a[i], a[j], b[j], a[i], b[j], b[i])])
        for k in range(len(a)):                            # what joins the cut to the edges; inside a face it is new
            if shown[k] and plan.points[k].joined:
                strong = plan.points[k].other is None
                color = (wire if strong else (*wire[:3], wire[3] * 0.5)) if k in lit else behind
                batches.line(color, a[k], b[k], (2.0 if strong else 1.0) * scale)
        for (i, j), front in zip(plan.beside, facing):
            if shown[i] and shown[j]:
                batches.line(wire if front else behind, b[i], b[j], 2.5 * scale)
        for i, j in plan.around:
            if shown[i] and shown[j]:
                batches.line(wire if i in lit or j in lit else behind, b[i], b[j], 2.5 * scale)
        batches.draw()

    def _draw_hud(self):
        hud, context = self.hud, bpy.context
        hud.clear()
        region = self.view.region
        scale = style.ui_scale()
        tools = next((r.width for r in self.area.regions if r.type == 'TOOLS' and r.width > 1), 0)
        hud.anchor = (tools + 20.0 * scale, region.height - 190.0 * scale)
        if self.percent:
            hud.param("Share", f"{self.s:.1%}", active=True, typed=self.typed or None)
        else:
            hud.param("Offset", show_length(context.scene, self.s * self.plan.room), active=True, typed=self.typed or None)
        hud.choice("Width", "percent" if self.percent else "distance", key="P")
        hud.action("Side and width", key="Mouse")
        hud.action("Exact width", key="0-9")
        hud.action("Round steps", key="Ctrl")
        hud.footer = "Shift fine  \u00b7  LMB cut  \u00b7  Esc cancel"
        panel_hud.draw(hud)


CLASSES = (MESH_OT_DnmtOffsetCut,)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
