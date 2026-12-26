"""Loop Curve: smooth the selected edge loops and bend them by the points of a curve.

The maths is in loop_curve_core, snapping in loop_curve_snap; the operator holds the state:
- every loop has its own control points. Shared points (the default): the handles are those of the middle loop
  and move the same point of every loop; D: each loop shows its own;
- two joints, at the starts and at the ends of the loops, each the same for all loops: a click on its badge
  switches it and highlights the loops;
- moving is like Blender's: X / Y / Z (again: local, again: free), Shift + axis: the plane, middle button: the
  axis by the mouse, Ctrl: the magnet.
"""

import copy
import types

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector

from . import loop_curve_core as core
from . import loop_curve_snap
from ...libs.dnmt_draw import axes, prims, style, view
from ...libs.dnmt_draw import hud as dhud
from ...libs.hud import panel_hud, screen_overlay

PICK = 12.0                            # px
DRAG = 3.0                             # px before a click becomes a move
FINE = 0.1                             # Shift
NAVIGATION = {"MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "WHEELINMOUSE", "WHEELOUTMOUSE", "TRACKPADPAN",
              "TRACKPADZOOM", "MOUSEROTATE", "MOUSESMARTZOOM", "NDOF_MOTION", "NUMPAD_PERIOD",
              *(f"NUMPAD_{k}" for k in range(10))}
JOINT_COLORS = {core.FREE: (0.45, 0.45, 0.48, 0.9), core.G1: (0.16, 0.45, 0.68, 0.95), core.G2: (0.22, 0.55, 0.28, 0.95)}
SELECTED = (1.0, 0.55, 0.1, 1.0)
JOINT_NAMES = {core.FREE: "Free", core.G1: "G1", core.G2: "G2"}


class Move:
    """A move of the selected points, from its start to LMB."""

    def __init__(self, tool, mouse, held):
        self.held = held                                   # the button is held: its release ends it
        self.start_mouse, self.mouse = Vector(mouse), Vector(mouse)
        self.last = Vector(mouse)
        self.before = tool.state()
        self.origin = tool.pivot()
        self.axis, self.plane, self.local, self.choosing = None, False, False, False
        self.snapped = None
        self.snapper = None

    def constrain(self, axis, plane):
        if self.axis == axis and self.plane == plane:
            if self.local:
                self.axis, self.local = None, False
            else:
                self.local = True
        else:
            self.axis, self.plane, self.local = axis, plane, False


class MESH_OT_DnmtLoopCurve(bpy.types.Operator):
    """Smooth the selected edge loops and bend them by the points of a curve"""
    bl_idname = "mesh.dnmt_loop_curve"
    bl_label = "Loop Curve"
    bl_options = {'REGISTER', 'UNDO', 'BLOCKING'}

    @classmethod
    def poll(cls, context):
        return context.mode == 'EDIT_MESH' and context.area is not None and context.area.type == 'VIEW_3D'

    # -- start / end ------------------------------------------------------------------------------
    def invoke(self, context, event):
        region = next((r for r in context.area.regions if r.type == 'WINDOW'), None)
        if context.region is not None and context.region.type == 'WINDOW':
            region = context.region
        rv3d = context.region_data or context.space_data.region_3d
        self.area = context.area
        self.view = types.SimpleNamespace(region=region, region_data=rv3d, space_data=context.space_data)
        self.obj = context.edit_object
        bm = bmesh.from_edit_mesh(self.obj.data)
        bm.verts.index_update()
        try:
            self.loops = core.find_loops(bm, self.obj.matrix_world)
        except core.SelectionError as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        self.middle = core.line_up(self.loops)
        self.shared, self.active = True, None              # active: the side picked by its badge
        self.touched = False
        self.selected = set()                              # {(loop, point)}
        self.move, self.pressed, self.history = None, None, []
        self.badges = []
        self.straight = False
        self.fit()
        self.hud = dhud.Hud("Loop Curve", accent=style.COLOR_HUD_ACTIVE)
        self.apply()
        self.handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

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

    def _write(self, positions):
        """``positions``: one array of world points per loop."""
        bm = bmesh.from_edit_mesh(self.obj.data)
        bm.verts.ensure_lookup_table()
        inverse = self.obj.matrix_world.inverted_safe()
        for loop, points in zip(self.loops, positions):
            for index, point in zip(loop.verts, points):
                bm.verts[index].co = inverse @ Vector(point)
        bm.normal_update()
        bmesh.update_edit_mesh(self.obj.data, loop_triangles=True, destructive=False)

    def apply(self):
        self._write([loop.result() for loop in self.loops])

    def restore(self):
        self._write([loop.original for loop in self.loops])

    # -- state ----------------------------------------------------------------------------------------
    def state(self):
        return copy.deepcopy(([(loop.knots, loop.points, loop.joints, loop.pace, loop.reach, loop.rest) for loop in self.loops],
                self.shared, self.selected, self.touched, self.straight))

    def set_state(self, state):
        rows, self.shared, self.selected, self.touched, self.straight = copy.deepcopy(state)
        for loop, row in zip(self.loops, rows):
            loop.knots, loop.points, loop.joints, loop.pace, loop.reach, loop.rest = row

    def remember(self):
        self.history.append(self.state())
        del self.history[:-100]

    def handles(self):
        """Loops that show their points."""
        return [self.middle] if self.shared else list(range(len(self.loops)))

    def targets(self):
        """{loop: [points]} that the selected handles move."""
        out = {}
        for loop, point in self.selected:
            for other in range(len(self.loops)) if self.shared else (loop,):
                if self.loops[other].closed == self.loops[loop].closed:
                    out.setdefault(other, set()).add(point)
        return {loop: sorted(points) for loop, points in out.items()}

    def pivot(self):
        chosen = [Vector(self.loops[loop].points[point]) for loop, point in self.selected]
        return sum(chosen, Vector()) / len(chosen)

    # -- points ----------------------------------------------------------------------------------------
    def groups(self):
        """Loops that have their points at the same places."""
        if not self.shared:
            return [[loop] for loop in self.loops]
        return [group for closed in (False, True) if (group := [loop for loop in self.loops if loop.closed == closed])]

    def fit(self, change=None):
        """Points by the shape of the loops: as many as it needs, or ``change`` more than now."""
        for group in self.groups():
            closed = group[0].closed
            count = None if change is None else min(max(len(group[0].knots) + change, 3 if closed else 1), core.LIMIT)
            knots = core.place_knots([loop.sampled() for loop in group], closed, count)
            for loop in group:
                if self.straight and not closed:
                    loop.straighten(knots)
                else:
                    loop.fit(knots)

    def toggle_straight(self):
        """Straight lines between the ends, or the shape of the loops again."""
        if all(loop.closed for loop in self.loops):
            return
        self.remember()
        self.straight, self.touched = not self.straight, False
        for loop in self.loops:
            loop.joints = [core.FREE if self.straight or outside is None else core.G1 for outside in loop.outside]
        self.selected.clear()
        self.fit()
        self.apply()

    def set_count(self, change):
        self.remember()
        if self.touched:                                   # a curve edited by hand stays as it is
            even = np.linspace(0.0, 1.0, 257)
            for group in self.groups():
                count = min(max(len(group[0].knots) + change, 3 if group[0].closed else 1), core.LIMIT)
                knots = core.place_knots([loop.curve().at(even) for loop in group], group[0].closed, count)
                for loop in group:
                    loop.set_knots(knots)
        else:
            self.fit(change)
        self.selected.clear()
        self.apply()

    def add_point(self, mouse):
        """A point on the curve under the mouse; with shared points in every loop."""
        best = None
        for index in self.handles():
            curve = self.loops[index].curve()
            u = curve.parameters()
            places = [view.world_to_region_2d(self.view, p) for p in curve.at(u)]
            for k, (a, b) in enumerate(zip(places, places[1:])):
                if a is None or b is None:
                    continue
                line = b - a
                t = min(max((mouse - a).dot(line) / max(line.length_squared, 1e-9), 0.0), 1.0)
                distance = (a + line * t - mouse).length
                if best is None or distance < best[0]:
                    best = (distance, index, float(u[k] + (u[k + 1] - u[k]) * t))
        if best is None or best[0] > PICK * style.ui_scale():
            return False
        _distance, index, at = best
        source = self.loops[index]
        at = at % 1.0 if source.closed else at
        if len(source.knots) >= core.LIMIT or min(abs(source.knots - at)) < 1e-3 or (not source.closed and not 1e-3 < at < 1 - 1e-3):
            return False
        self.remember()
        for number in range(len(self.loops)) if self.shared else (index,):
            loop = self.loops[number]
            if loop.closed == source.closed:
                loop.set_knots(np.sort([*loop.knots, at]))
        self.selected = {(index, list(source.knots).index(at))}
        self.touched = True
        self.apply()
        return True

    def delete_points(self):
        targets = self.targets()
        if not targets:
            return
        self.remember()
        for number, points in targets.items():
            loop = self.loops[number]
            keep = [k for k in range(len(loop.knots)) if k not in points]
            if len(keep) >= (3 if loop.closed else 1):
                loop.drop(keep)
        self.selected.clear()
        self.touched = True
        self.apply()

    def toggle_shared(self):
        self.remember()
        self.shared = not self.shared
        if self.shared:                                    # every loop gets the points of the middle one
            knots = self.loops[self.middle].knots.copy()
            for loop in self.loops:
                same = len(loop.knots) == len(knots) and abs(loop.knots - knots).max() < 1e-9
                if loop.closed == self.loops[self.middle].closed and not same:
                    loop.set_knots(knots)
        self.selected.clear()
        self.apply()

    # -- joints ----------------------------------------------------------------------------------------
    def ends(self, side):
        """Loops that go on outside the selection at ``side``, the middle one first."""
        found = [k for k, loop in enumerate(self.loops) if loop.outside[side]]
        return sorted(found, key=lambda k: k != self.middle)

    def switch_joints(self, sides):
        """The next joint, the same for every loop at these sides."""
        sides = [side for side in sides if self.ends(side)]
        if not sides:
            return
        self.remember()
        now = self.loops[self.ends(sides[0])[0]].joints[sides[0]]
        mode = core.JOINTS[(core.JOINTS.index(now) + 1) % len(core.JOINTS)]
        for side in sides:
            for index in self.ends(side):
                self.loops[index].joints[side] = mode
        self.apply()

    # -- moving ----------------------------------------------------------------------------------------
    def _start_move(self, mouse, held):
        self.move = Move(self, mouse, held)

    def _directions(self):
        matrix = self.obj.matrix_world if self.move.local else None
        return axes.axis_vectors(matrix) if matrix is not None else [Vector((1, 0, 0)), Vector((0, 1, 0)), Vector((0, 0, 1))]

    def _limit(self, delta):
        """``delta`` on the axis or in the plane."""
        move = self.move
        if move.axis is None:
            return delta
        axis = self._directions()[move.axis]
        along = axis * delta.dot(axis)
        return delta - along if move.plane else along

    def _under_mouse(self, mouse):
        """The point of the axis, the plane or the view under a pixel."""
        move = self.move
        if move.axis is not None:
            origin, ray = view.region_ray(self.view, mouse)
            axis = self._directions()[move.axis]
            if origin is not None:
                facing = ray.dot(axis)
                if move.plane and abs(facing) > 0.02:
                    return origin + ray * ((move.origin - origin).dot(axis) / facing)
                if not move.plane and 1.0 - facing * facing > 4e-4:
                    w = move.origin - origin
                    return move.origin + axis * ((facing * w.dot(ray) - w.dot(axis)) / (1.0 - facing * facing))
        return view.region_to_world_at_depth(self.view, mouse, move.origin)

    def _choose_axis(self, mouse):
        """Middle button: the axis nearest to the direction from the start to the mouse."""
        move = self.move
        spot = view.world_to_region_2d(self.view, move.origin)
        spot = spot if spot is not None else move.start_mouse
        size = style.AXIS_PIXELS * style.ui_scale()
        offsets = axes.screen_axes(self.view, spot, move.origin, Matrix.Identity(4), size)
        flick = mouse - spot
        if flick.length >= style.FLICK_DEADZONE * style.ui_scale():
            move.axis, move.plane, move.local = axes.AXIS_NAMES.index(axes.pick(offsets, flick, size)[0]), False, False

    def update_move(self, context, ctrl):
        move = self.move
        delta = self._limit(self._under_mouse(move.mouse) - self._under_mouse(move.start_mouse))
        move.snapped = None
        tools = context.scene.tool_settings
        if ctrl != tools.use_snap:                         # as in Blender: Ctrl turns the magnet over
            wanted = loop_curve_snap.elements(tools)
            found = None
            if wanted - {'INCREMENT', 'GRID'}:
                if move.snapper is None:
                    bm = bmesh.from_edit_mesh(self.obj.data)
                    move.snapper = loop_curve_snap.Snapper(context, self.obj, bm, {v for loop in self.loops for v in loop.verts})
                found = move.snapper.find(self.view, move.mouse, wanted)
            if found is not None:
                move.snapped = found[0]
                delta = self._limit(found[0] - move.origin)
            elif wanted & {'INCREMENT', 'GRID'}:
                size = loop_curve_snap.step(self.view, move.origin)
                base = move.origin if 'GRID' in wanted else Vector()
                if move.axis is not None and not move.plane:
                    axis = self._directions()[move.axis]
                    start = base.dot(axis)
                    delta = axis * (round((start + delta.dot(axis)) / size) * size - start)
                else:
                    delta = self._limit(Vector(round((b + d) / size) * size - b for b, d in zip(base, delta)))
        self.set_state(move.before)
        for number, points in self.targets().items():
            self.loops[number].points[points] += delta
        self.touched = True
        self.apply()

    def end_move(self, keep):
        move, self.move = self.move, None
        if keep:
            self.history.append(move.before)
        else:
            self.set_state(move.before)
            self.apply()

    # -- events ----------------------------------------------------------------------------------------
    def _handle_at(self, mouse):
        best, limit = None, PICK * style.ui_scale()
        for index in self.handles():
            for number, point in enumerate(self.loops[index].points):
                spot = view.world_to_region_2d(self.view, point)
                if spot is not None and (spot - mouse).length < limit:
                    best, limit = (index, number), (spot - mouse).length
        return best

    def _badge_at(self, mouse):
        for side, centre, width, height in self.badges:
            if abs(mouse.x - centre.x) <= width * 0.5 and abs(mouse.y - centre.y) <= height * 0.5:
                return side
        return None

    def modal(self, context, event):
        if context.mode != 'EDIT_MESH' or context.edit_object != self.obj:
            self._finish()
            return {'FINISHED'}
        try:
            result = self._event(context, event)
        except Exception:
            import traceback

            traceback.print_exc()
            self.restore()
            result = {'CANCELLED'}
        self.area.tag_redraw()
        if result & {'FINISHED', 'CANCELLED'}:
            self._finish()
        return result

    def _event(self, context, event):
        region = self.view.region
        mouse = Vector((event.mouse_x - region.x, event.mouse_y - region.y))
        kind, press = event.type, event.value == 'PRESS'
        if self.move is not None:
            return self._move_event(context, event, mouse)

        if kind == 'MOUSEMOVE':
            if self.pressed is not None and (mouse - self.pressed).length > DRAG * style.ui_scale():
                self._start_move(self.pressed, True)
                self.move.last = mouse.copy()
                self.move.mouse = mouse.copy()
                self.pressed = None
                self.update_move(context, event.ctrl)
            # Blender makes its drag gestures (Alt + middle button: view along an axis) of moves nobody took
            return {'RUNNING_MODAL'} if self.pressed is not None or self.move is not None else {'PASS_THROUGH'}
        if kind == 'LEFTMOUSE' and event.value == 'RELEASE':
            self.pressed = None
            return {'RUNNING_MODAL'}
        if kind in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.ctrl:
            self.set_count(1 if kind == 'WHEELUPMOUSE' else -1)
            return {'RUNNING_MODAL'}
        if kind in NAVIGATION or kind.startswith("NDOF") or (event.alt and kind == 'LEFTMOUSE'):
            return {'PASS_THROUGH'}
        if not press:
            return {'RUNNING_MODAL'}
        if kind in {'RET', 'NUMPAD_ENTER', 'SPACE'}:
            return {'FINISHED'}
        if kind in {'ESC', 'RIGHTMOUSE'}:
            self.restore()
            return {'CANCELLED'}
        if kind == 'LEFTMOUSE':
            badge = self._badge_at(mouse)
            if badge is not None:
                self.active = badge
                self.switch_joints((badge,))
                return {'RUNNING_MODAL'}
            handle = self._handle_at(mouse)
            if handle is None:
                if not (event.ctrl and self.add_point(mouse)) and not event.shift:
                    self.selected.clear()
                    self.active = None
            elif event.shift:
                self.selected ^= {handle}
            else:
                if handle not in self.selected:
                    self.selected = {handle}
                self.pressed = mouse
        elif kind == 'G' and self.selected:
            self._start_move(mouse, False)
        elif kind == 'D':
            self.toggle_shared()
        elif kind == 'S':
            self.toggle_straight()
        elif kind == 'J':
            self.switch_joints((0, 1))
        elif kind == 'DEL':
            self.delete_points()
        elif kind == 'Z' and (event.ctrl or event.oskey):
            if self.history:
                self.set_state(self.history.pop())
                self.apply()
        return {'RUNNING_MODAL'}

    def _move_event(self, context, event, mouse):
        move, kind, press = self.move, event.type, event.value == 'PRESS'
        if kind == 'MOUSEMOVE':
            if move.choosing:
                self._choose_axis(mouse)
            move.mouse += (mouse - move.last) * (FINE if event.shift else 1.0)
            move.last = mouse
        elif kind in {'X', 'Y', 'Z'} and press and not event.ctrl:
            move.constrain('XYZ'.index(kind), event.shift)
        elif kind == 'MIDDLEMOUSE':
            move.choosing = press
            if press:
                move.axis, move.plane, move.local = None, False, False
        elif (kind == 'LEFTMOUSE' and event.value == ('RELEASE' if move.held else 'PRESS')) or \
                (kind in {'RET', 'NUMPAD_ENTER'} and press):
            self.end_move(True)
            return {'RUNNING_MODAL'}
        elif kind in {'ESC', 'RIGHTMOUSE'} and press:
            self.end_move(False)
            return {'RUNNING_MODAL'}
        elif kind not in {'LEFT_CTRL', 'RIGHT_CTRL', 'LEFT_SHIFT', 'RIGHT_SHIFT'}:
            return {'RUNNING_MODAL'}
        self.update_move(context, event.ctrl or (kind in {'LEFT_CTRL', 'RIGHT_CTRL'} and press))
        return {'RUNNING_MODAL'}

    # -- drawing -----------------------------------------------------------------------------------------
    def _draw(self):
        if bpy.context.area != self.area or bpy.context.region != self.view.region:
            return
        try:
            self._draw_curves()
            self._draw_hud()
        except Exception as error:                         # drawing must not break the tool
            print("DNMTools Loop Curve:", error)

    def _draw_curves(self):
        scale, batches = style.ui_scale(), prims.Batches()
        accent, wire = style.COLOR_HUD_ACTIVE, style.COLOR_PREVIEW_WIRE
        shown = self.handles()
        move = self.move
        if move is not None and move.axis is not None:
            self._draw_axis(batches, scale)
        for index, loop in enumerate(self.loops):
            curve = loop.curve()
            places = [view.world_to_region_2d(self.view, p) for p in curve.at(curve.parameters())]
            picked = self.active is not None and bool(loop.outside[self.active])
            color = accent if picked else (*wire[:3], wire[3] * (1.0 if index in shown else 0.45))
            for a, b in zip(places, places[1:]):
                if a is not None and b is not None:
                    batches.line(color, a, b, (3.5 if picked else 2.0) * scale)
        for index in shown:
            for number, point in enumerate(self.loops[index].points):
                spot = view.world_to_region_2d(self.view, point)
                if spot is not None:
                    batches.add((0.05, 0.05, 0.06, 0.9), prims.dot(spot, 7.0 * scale, 16))
                    chosen = (index, number) in self.selected
                    batches.add(SELECTED if chosen else (1.0, 1.0, 1.0, 0.95), prims.dot(spot, (5.5 if chosen else 4.5) * scale, 16))
        if move is not None and move.snapped is not None:
            spot = view.world_to_region_2d(self.view, move.snapped)
            if spot is not None:
                batches.add(style.COLOR_HUD_TYPED, prims.ring(spot, 8.0 * scale, 10.0 * scale))
        texts = self._place_badges(batches, scale)
        batches.draw()
        self._draw_texts(texts)

    def _draw_axis(self, batches, scale):
        move = self.move
        for k, axis in enumerate(self._directions()):
            if (k == move.axis) == move.plane:
                continue
            reach = view.pixel_to_world(self.view, move.origin, 2000.0)
            for part in (1.0, 0.3, 0.05):                  # an end behind the camera: a shorter line
                ends = [view.world_to_region_2d(self.view, move.origin + axis * reach * part * sign) for sign in (-1, 1)]
                if None not in ends:
                    batches.line((*style.axis_color(axes.AXIS_NAMES[k])[:3], 0.8), ends[0], ends[1], 1.5 * scale)
                    break

    def _place_badges(self, batches, scale):
        """The joints: one badge for the starts of the loops and one for the ends, tied to every loop it switches."""
        import blf

        font, size, height = screen_overlay.font_id(), 11.0 * scale, 18.0 * scale
        blf.size(font, size)
        self.badges, texts = [], []
        for side in (0, 1):
            ends = self.ends(side)
            spots = []
            for index in ends:
                points = self.loops[index].original[[0, 1] if side == 0 else [-1, -2]]
                end, inner = (view.world_to_region_2d(self.view, p) for p in points)
                if end is not None and inner is not None:
                    spots.append((end, inner))
            if not spots:
                continue
            mode = self.loops[ends[0]].joints[side]
            text = JOINT_NAMES[mode]
            text_width, text_height = blf.dimensions(font, text)
            width = text_width + 12.0 * scale
            end, inner = spots[0]
            away = end - inner
            away = away.normalized() if away.length > 1e-3 else Vector((0.0, 1.0))
            centre = end + away * (26.0 * scale + abs(away.x) * width * 0.5)
            while any(abs(centre.x - c.x) < (width + w) * 0.5 and abs(centre.y - c.y) < (height + h) * 0.5
                      for _side, c, w, h in self.badges):
                centre = centre + away * height * 0.5
            self.badges.append((side, centre, width, height))
            picked = side == self.active
            for spot, _inner in spots:
                batches.line((1.0, 1.0, 1.0, 0.7 if picked else 0.3), spot, centre, scale)
            if picked:
                batches.add(style.COLOR_HUD_ACTIVE, prims.round_rect(centre, width + 4 * scale, height + 4 * scale, 6 * scale))
            batches.add(JOINT_COLORS[mode], prims.round_rect(centre, width, height, 5.0 * scale))
            texts.append((font, size, text, centre.x - text_width * 0.5, centre.y - text_height * 0.5))
        return texts

    @staticmethod
    def _draw_texts(texts):
        import blf

        for font, size, text, x, y in texts:
            blf.size(font, size)
            blf.color(font, 1.0, 1.0, 1.0, 1.0)
            blf.position(font, x, y, 0)
            blf.draw(font, text)

    def _draw_hud(self):
        hud, move = self.hud, self.move
        hud.clear()
        region = self.view.region
        scale = style.ui_scale()
        tools = next((r.width for r in self.area.regions if r.type == 'TOOLS' and r.width > 1), 0)
        hud.anchor = (tools + 20.0 * scale, region.height - 190.0 * scale)
        hud.param("Loops", str(len(self.loops)))
        hud.param("Points", str(len(self.loops[self.middle].knots)), key="Ctrl Wheel")
        if move is None:
            hud.choice("Points of", "all loops" if self.shared else "each loop", key="D")
            hud.choice("Form", "straight" if self.straight else "loop", key="S")
            hud.action("Switch both joints", key="J")
            hud.action("Add point", key="Ctrl LMB")
            hud.action("Delete point", key="Del")
            hud.footer = "LMB move  \u00b7  Enter apply  \u00b7  Esc cancel"
        else:
            if move.axis is not None:
                name = axes.AXIS_NAMES[move.axis]
                hud.tags = [("local " if move.local else "global ") + (f"without {name}" if move.plane else name)]
            hud.action("Axis", key="X Y Z / MMB")
            hud.action("Plane", key="Shift X Y Z")
            hud.action("Snap", key="Ctrl")
            hud.footer = "Shift fine  \u00b7  Esc back"
        panel_hud.draw(hud)


CLASSES = (MESH_OT_DnmtLoopCurve,)


def register():
    for cls in CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(CLASSES):
        bpy.utils.unregister_class(cls)
