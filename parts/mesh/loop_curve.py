"""Loop Curve: polish the selected edge loops or a patch of faces into a smooth form, then bend it by points.

The maths is in loop_curve_core, snapping in loop_curve_snap; the operator holds the state:
- ``sheets``: one patch, or a sheet of one row for every loop. Smoothed by the joints (one for each side, the same
  for all loops) and the strength;
- ``tracks[axis]``: the control points of every line along an axis, what the user pulled. A patch has two axes, R
  switches the one that is edited. Shared points (the default): the handles are those of the middle line and move
  the same point of every line; D: each line shows its own;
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
JOINT_COLORS = {core.FREE: (0.45, 0.45, 0.48, 0.9), core.G1: (0.16, 0.45, 0.68, 0.95), core.G2: (0.22, 0.55, 0.28, 0.95), core.HOLD: (0.6, 0.36, 0.12, 0.95)}
SELECTED = (1.0, 0.55, 0.1, 1.0)
JOINT_NAMES = {core.FREE: "Free", core.G1: "G1", core.G2: "G2", core.HOLD: "Fixed"}
STRENGTH_STEP = 0.1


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
    """Polish the selected edge loops, or a rectangular patch of faces, into a smooth form and bend it by points"""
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
            self._read(bm)
        except core.SelectionError as error:
            self.report({'WARNING'}, str(error))
            return {'CANCELLED'}
        self.shared, self.active = True, None              # active: the (axis, side) picked by its badge
        self.straight = False
        self.strength = 0.5 if max(sheet.turn() for sheet in self.sheets) >= core.TURN else 0.0
        self.selected = set()                              # {(track, point)}
        self.move, self.pressed, self.history = None, None, []
        self.badges = []
        self.smoothed = None
        self.refresh()
        self.set_count(0, first=True)
        self.hud = dhud.Hud("Loop Curve", accent=style.COLOR_HUD_ACTIVE)
        self.apply()
        self.handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_PIXEL')
        context.window_manager.modal_handler_add(self)
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _read(self, bm):
        """Sheets, joints and tracks of the selection: faces are a patch, edges are loops."""
        matrix = self.obj.matrix_world
        self.patch = any(f.select and not f.hide for f in bm.faces)
        if self.patch:
            sheet = core.find_patch(bm, matrix)
            self.sheets, self.middle_loop = [sheet], 0
        else:
            loops = core.find_loops(bm, matrix)
            self.middle_loop = core.line_up(loops)
            self.sheets = [loop.sheet() for loop in loops]
            if len({(sheet.original.shape, sheet.closed) for sheet in self.sheets}) == 1:
                shares = np.mean([sheet.shares[1] for sheet in self.sheets], axis=0)      # loops side by side: in step
                for sheet in self.sheets:
                    sheet.shares[1] = shares
        self.joints = [[core.FREE, core.FREE], [core.FREE, core.FREE]]
        self.sides = []                                    # (axis, side) that has a joint
        for axis in (0, 1) if self.patch else (1,):
            for side in (0, 1):
                beyond = any(sheet.outside[axis][side] is not None for sheet in self.sheets)
                if beyond:
                    self.joints[axis][side] = core.G1
                if beyond or (self.patch and not self.sheets[0].closed[axis]):
                    self.sides.append((axis, side))
            if self.patch and self.sheets[0].original.shape[axis] == 2:
                self.joints[axis] = [core.FREE, core.FREE]  # a strip one face wide has nothing between its sides
        self.tracks = [[], []]
        for axis in (0, 1) if self.patch else (1,):
            self.tracks[axis] = [core.Track(sheet, axis, k) for sheet in self.sheets for k in range(sheet.original.shape[1 - axis])]
        lengths = self.sheets[0].lengths
        self.axis = 0 if self.patch and lengths[0] > lengths[1] else 1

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
        """``positions``: one grid of world points per sheet."""
        bm = bmesh.from_edit_mesh(self.obj.data)
        bm.verts.ensure_lookup_table()
        inverse = self.obj.matrix_world.inverted_safe()
        for sheet, points in zip(self.sheets, positions):
            for index, point in zip(sheet.verts.ravel().tolist(), points.reshape(-1, 3).tolist()):
                bm.verts[index].co = inverse @ Vector(point)
        bm.normal_update()
        bmesh.update_edit_mesh(self.obj.data, loop_triangles=True, destructive=False)

    def apply(self):
        """Smoothed form + what the points of both axes pull, into the mesh."""
        self.refresh()
        self._write(self.result)

    def refresh(self):
        key = copy.deepcopy((self.joints, self.strength, self.straight, self.axis if self.straight else None))
        if self.smoothed is None or self.smoothed[0] != key:
            grids = [sheet.straight(self.axis, self.joints) if self.straight else sheet.smooth(self.joints, self.strength)
                     for sheet in self.sheets]
            self.smoothed = key, grids
        pulls = [[np.zeros_like(sheet.original) for sheet in self.sheets] for _ in (0, 1)]
        for axis in (0, 1):
            for sheet, grid in zip(self.sheets, pulls[axis]):
                lines, tracks = sheet.lines(grid, axis), [t for t in self.tracks[axis] if t.sheet is sheet and t.offsets.any()]
                for track in tracks:
                    lines[track.index] = track.pull(self.joints).at(sheet.knots(axis))
        self.result = [smooth + a + b for smooth, a, b in zip(self.smoothed[1], *pulls)]
        # the lines that are drawn and edited, without their own pull
        for sheet, whole, own in zip(self.sheets, self.result, pulls[self.axis]):
            lines = sheet.lines(whole - own, self.axis)
            closed = sheet.closed[self.axis]
            flat = lines.transpose(1, 0, 2).reshape(lines.shape[1], -1)
            base = core.Spline(sheet.knots(self.axis), flat, closed=closed) if not closed or lines.shape[1] > 2 else None
            for track in self.tracks[self.axis]:
                if track.sheet is sheet:
                    track.base = base

    def at(self, track, u):
        """Points of a line at parameters ``u``."""
        return track.base.at(u)[:, track.index * 3:track.index * 3 + 3] + track.pull(self.joints).at(u)

    def points(self, track):
        return self.at(track, track.knots)

    def restore(self):
        self._write([sheet.original for sheet in self.sheets])

    # -- state ----------------------------------------------------------------------------------------
    def state(self):
        points = [[(track.knots, track.offsets) for track in tracks] for tracks in self.tracks]
        return copy.deepcopy((points, self.joints, self.strength, self.straight, self.axis, self.shared, self.selected))

    def set_state(self, state):
        points, self.joints, self.strength, self.straight, self.axis, self.shared, self.selected = copy.deepcopy(state)
        for tracks, rows in zip(self.tracks, points):
            for track, row in zip(tracks, rows):
                track.set(*row)

    def remember(self):
        self.history.append(self.state())
        del self.history[:-100]

    @property
    def lines(self):
        """Tracks of the axis that is edited."""
        return self.tracks[self.axis]

    def loose(self):
        """Numbers of the tracks that may move."""
        if not self.patch:
            return list(range(len(self.lines)))
        return self.sheets[0].loose(self.axis, self.joints)

    @property
    def middle(self):
        if not self.patch:
            return self.middle_loop
        loose = self.loose()
        return loose[len(loose) // 2] if loose else len(self.lines) // 2

    def handles(self):
        """Tracks that show their points."""
        loose = self.loose()
        return [self.middle] if self.shared and loose else loose

    def targets(self):
        """{track: ([points], weight)} that the selected handles move."""
        out = {}
        for index, point in self.selected:
            if self.shared:
                for other, track in enumerate(self.lines):
                    if track.closed == self.lines[index].closed:
                        out.setdefault(other, set()).add(point)
            else:
                out.setdefault(index, set()).add(point)
        weights = np.ones(len(self.lines))
        if self.shared and self.patch:
            weights = self.sheets[0].weights(self.axis, self.middle, self.joints)
        return {index: (sorted(points), weights[index]) for index, points in out.items()}

    def pivot(self):
        chosen = [Vector(self.points(self.lines[index])[point]) for index, point in self.selected]
        return sum(chosen, Vector()) / len(chosen)

    # -- points ----------------------------------------------------------------------------------------
    def groups(self):
        """Tracks that have their points at the same places."""
        if not self.shared:
            return [[track] for track in self.lines]
        return [group for closed in (False, True) if (group := [track for track in self.lines if track.closed == closed])]

    def set_count(self, change, first=False):
        """Points on the bends of the lines, ``change`` more than now; what they pulled stays."""
        if not first:
            self.remember()
        even = np.linspace(0.0, 1.0, 257)
        for group in self.groups():
            count = min(max(len(group[0].knots) + change, 3 if group[0].closed else 1), core.LIMIT)
            knots = core.place_knots([self.at(track, even) for track in group], group[0].closed, count)
            for track in group:
                track.place(knots, self.joints)
        self.selected.clear()
        self.apply()

    def add_point(self, mouse):
        """A point on the line under the mouse; with shared points on every line."""
        best = None
        for index in self.handles():
            u, places = self._drawn(self.lines[index])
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
        source = self.lines[index]
        at = at % 1.0 if source.closed else at
        if len(source.knots) >= core.LIMIT or min(abs(source.knots - at)) < 1e-3 or (not source.closed and not 1e-3 < at < 1 - 1e-3):
            return False
        self.remember()
        for track in self.lines if self.shared else (source,):
            if track.closed == source.closed:
                track.place(np.sort([*track.knots, at]), self.joints)
        self.selected = {(index, source.knots.tolist().index(at))}
        self.apply()
        return True

    def delete_points(self):
        targets = self.targets()
        if not targets:
            return
        self.remember()
        for index, (points, _weight) in targets.items():
            track = self.lines[index]
            keep = [k for k in range(len(track.knots)) if k not in points]
            if len(keep) >= (3 if track.closed else 1):
                track.set(track.knots[keep], track.offsets[keep])
            else:                                          # the last one: only its pull goes
                track.offsets[points] = 0.0
        self.selected.clear()
        self.apply()

    def toggle_shared(self):
        self.remember()
        self.shared = not self.shared
        if self.shared:                                    # every line gets the points of the middle one
            middle = self.lines[self.middle]
            for track in self.lines:
                if track.closed == middle.closed and not np.array_equal(track.knots, middle.knots):
                    track.place(middle.knots, self.joints)
        self.selected.clear()
        self.apply()

    def turn_axis(self):
        """Edit the lines that run the other way."""
        if not self.patch:
            return
        self.remember()
        self.axis = 1 - self.axis
        self.selected.clear()
        self.refresh()
        if not any(track.offsets.any() for track in self.lines):
            self.set_count(0, first=True)
        self.apply()

    def toggle_straight(self):
        """Straight lines between the ends, or smooth ones again."""
        if all(track.closed for track in self.lines):
            return
        self.remember()
        self.straight = not self.straight
        self.apply()

    def set_strength(self, change):
        self.remember()
        self.strength = min(max(round(self.strength + change, 3), 0.0), 1.0)
        self.straight = False
        self.apply()

    # -- joints ----------------------------------------------------------------------------------------
    def _next_joint(self, axis, side):
        """What a click makes of a joint: with neighbours G1, G2, Free; a side without any is let go or held."""
        beyond = any(sheet.outside[axis][side] is not None for sheet in self.sheets)
        cycle = (core.G1, core.G2, core.FREE) if beyond else (core.FREE, core.HOLD)
        return cycle[(cycle.index(self.joints[axis][side]) + 1) % len(cycle)]

    def switch_joints(self, sides):
        """The next joint for these (axis, side), the same one where they can have it."""
        if not sides:
            return
        self.remember()
        mode = self._next_joint(*sides[0])
        for axis, side in sides:
            for _ in range(3):
                if self.joints[axis][side] == mode:
                    break
                self.joints[axis][side] = self._next_joint(axis, side)
        self.selected = {(index, point) for index, point in self.selected if index in self.handles()}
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
                    move.snapper = loop_curve_snap.Snapper(context, self.obj, bm, {v for sheet in self.sheets for v in sheet.verts.ravel().tolist()})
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
        for index, (points, weight) in self.targets().items():
            self.lines[index].offsets[points] += np.array(delta) * weight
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
            for number, point in enumerate(self.points(self.lines[index])):
                spot = view.world_to_region_2d(self.view, point)
                if spot is not None and (spot - mouse).length < limit:
                    best, limit = (index, number), (spot - mouse).length
        return best

    def _badge_at(self, mouse):
        for key, centre, width, height in self.badges:
            if abs(mouse.x - centre.x) <= width * 0.5 and abs(mouse.y - centre.y) <= height * 0.5:
                return key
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
        if kind in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.shift:
            self.set_strength(STRENGTH_STEP if kind == 'WHEELUPMOUSE' else -STRENGTH_STEP)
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
        elif kind == 'R':
            self.turn_axis()
        elif kind == 'S':
            self.toggle_straight()
        elif kind == 'J':
            self.switch_joints(self.sides)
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

    def _drawn(self, track):
        """(parameters, pixels or None) along a line, fine enough to draw."""
        count = min(max(len(track.sheet.knots(self.axis)) * 4, 48), 160)
        u = np.linspace(0.0, 1.0, count + 1)
        points = self.at(track, u)
        m = np.array(self.view.region_data.perspective_matrix)
        clip = points @ m[:, :3].T + m[:, 3]
        size = np.array((self.view.region.width, self.view.region.height))
        places = (clip[:, :2] / np.maximum(clip[:, 3:], 1e-9) * 0.5 + 0.5) * size
        return u, [Vector(p) if w > 1e-6 else None for p, w in zip(places.tolist(), clip[:, 3])]

    def _draw_curves(self):
        scale, batches = style.ui_scale(), prims.Batches()
        wire = style.COLOR_PREVIEW_WIRE
        shown = self.handles()
        move = self.move
        if move is not None and move.axis is not None:
            self._draw_axis(batches, scale)
        for index, track in enumerate(self.lines):
            _u, places = self._drawn(track)
            strong = index in shown
            color = (*wire[:3], wire[3] * (1.0 if strong else 0.45))
            for a, b in zip(places, places[1:]):
                if a is not None and b is not None:
                    batches.line(color, a, b, (2.5 if strong else 1.5) * scale)
        for index in shown:
            for number, point in enumerate(self.points(self.lines[index])):
                spot = view.world_to_region_2d(self.view, point)
                if spot is not None:
                    batches.add((0.05, 0.05, 0.06, 0.9), prims.dot(spot, 7.0 * scale, 16))
                    chosen = (index, number) in self.selected
                    batches.add(SELECTED if chosen else (1.0, 1.0, 1.0, 0.95), prims.dot(spot, (5.5 if chosen else 4.5) * scale, 16))
        if move is not None and move.snapped is not None:
            spot = view.world_to_region_2d(self.view, move.snapped)
            if spot is not None:
                batches.add(style.COLOR_HUD_TYPED, prims.ring(spot, 8.0 * scale, 10.0 * scale))
        top = prims.Batches()                              # over their outlines and lines
        texts = self._place_badges(batches, top, scale)
        batches.draw()
        top.draw()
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

    def _place_badges(self, batches, top, scale):
        """The joints: one badge a side, past the end of the middle line; the picked side is highlighted."""
        import blf

        font, size, height = screen_overlay.font_id(), 11.0 * scale, 18.0 * scale
        blf.size(font, size)
        self.badges, texts = [], []
        for axis, side in self.sides:
            picked = (axis, side) == self.active
            spots, border = [], []
            for number, (sheet, grid) in enumerate(zip(self.sheets, self.result)):
                if not self.patch and sheet.outside[axis][side] is None:
                    continue
                lines = sheet.lines(grid, axis)
                middle = lines[len(lines) // 2]
                ends = [view.world_to_region_2d(self.view, p) for p in (middle[-side], middle[1 if side == 0 else -2])]
                if None not in ends:
                    spots.insert(0 if number == self.middle_loop else len(spots), ends)
                if self.patch and picked:
                    border = [view.world_to_region_2d(self.view, p) for p in lines[:, -side]]
            for a, b in zip(border, border[1:]):
                if a is not None and b is not None:
                    batches.line(SELECTED, a, b, 3.0 * scale)
            if not spots:
                continue
            mode = self.joints[axis][side]
            text = JOINT_NAMES[mode]
            text_width, text_height = blf.dimensions(font, text)
            width = text_width + 12.0 * scale
            end, inner = spots[0]
            away = end - inner
            away = away.normalized() if away.length > 1e-3 else Vector((0.0, 1.0))
            centre = end + away * (26.0 * scale + abs(away.x) * width * 0.5)
            while any(abs(centre.x - c.x) < (width + w) * 0.5 and abs(centre.y - c.y) < (height + h) * 0.5
                      for _key, c, w, h in self.badges):
                centre = centre + away * height * 0.5
            self.badges.append(((axis, side), centre, width, height))
            for spot, _inner in spots:
                batches.line((1.0, 1.0, 1.0, 0.7 if picked else 0.3), spot, centre, scale)
            if picked:
                batches.add(SELECTED, prims.round_rect(centre, width + 4 * scale, height + 4 * scale, 6 * scale))
            top.add(JOINT_COLORS[mode], prims.round_rect(centre, width, height, 5.0 * scale))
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
        if self.patch:
            hud.param("Patch", " x ".join(str(n) for n in self.sheets[0].original.shape[:2]))
        else:
            hud.param("Loops", str(len(self.sheets)))
        hud.param("Points", str(len(self.lines[self.middle].knots)), key="Ctrl Wheel")
        hud.param("Original shape", f"{self.strength:.0%}", key="Shift Wheel")
        if move is None:
            hud.choice("Points of", "all lines" if self.shared else "each line", key="D")
            hud.choice("Form", "straight" if self.straight else "smooth", key="S")
            if self.patch:
                hud.action("Direction", key="R")
            hud.action("Switch all joints", key="J")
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
