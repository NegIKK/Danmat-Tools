"""Manage Utilities: modal tree of the active object's utilities.

Rows are modifiers that reference objects, in stack order (``utility_tree``). The path from
the root to the current level is open, other branches are folded; the wheel moves on the
current level, Alt+wheel walks the whole tree depth first (opening the levels on its way).
With several objects selected each one with utilities is a host: their trees go one under the
other with a wider gap, the wheel on the top level runs on into the next host.
"""

import time

import bpy

from . import bools
from ...libs.hud import hud_assets
from ...libs import main_tools
from ...libs.hud import screen_overlay
from . import utility_highlight
from . import utility_tree
from ...libs.dnmt_draw import meshview, patterns
from ...core.preferences import get_prefs


class VIEW3D_OT_OverlayManageUtils(bpy.types.Operator):
    bl_idname = "object.overlay_manage_utils"
    bl_label = "Manage Utilities"
    bl_description = ("Scroll active object utilities and manage.\n"
                      "Alt+Wheel - through every level, R - rename in the row, "
                      "T - boolean solver, X - remove the modifier, Shift+X - delete with its subtree, "
                      "E - keep visible, C - print offset (clearance), D - make the mesh unique (own data)")
    bl_options = {'REGISTER', 'UNDO'}

    FLASH_SECONDS = 0.35        # a new row flashes, then settles to its normal look
    FLASH_STRENGTH = 0.9        # extra pass on top of the normal one at the start of the flash
    ANALYSE_DELAY = 0.3         # Added Faces once the wheel rests this long (contact until then)

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and context.active_object is not None

    # -- setup -----------------------------------------------------------------------
    def invoke(self, context, event):
        obj = context.active_object
        self._exclude_mirror = getattr(context.scene.danmat_tools_props, 'exclude_mirror', False)
        self._initial_active = obj
        self._initial_selection = list(getattr(context, "selected_objects", None) or [obj])
        self._roots = self._pick_roots(obj, self._initial_selection)
        self._root_index = 0
        self._root = self._roots[0] if self._roots else obj
        self._seen = set()              # utilities shown as rows (hidden again on Esc)
        self._path = []                 # rows opened above the current level (Alt+wheel)
        self._levels = [[utility_tree.rows(self._root, self._exclude_mirror), 0]]
        self._rename = None             # {'text', 'cursor'} while renaming in the row
        self._confirm = None            # Shift+X plan waiting for confirmation
        self._edited = False            # any change -> finish with an undo step
        if not self._levels[0][0]:
            self.report({'WARNING'}, "No Utilities")
            return {'CANCELLED'}

        prefs = get_prefs()
        self._mode = prefs.utility_preview_mode if prefs else 'SILHOUETTE'
        self._fade_prefs = None
        if prefs is not None and prefs.utility_fade:
            self._fade_prefs = (prefs.utility_fade_distance, prefs.utility_fade_min)
        self._fade_method = getattr(prefs, "utility_fade_method", 'VERTEX') if prefs else 'VERTEX'
        self._pattern = getattr(prefs, "utility_fill_pattern", 'SOLID') if prefs else 'SOLID'
        self._highlight = getattr(prefs, "utility_highlight", 'ADDED') if prefs else 'ADDED'
        if self._highlight not in {m[0] for m in utility_highlight.METHODS}:
            self._highlight = 'ADDED'
        self._added = {}            # host -> libs.added_geometry.AddedFaces (ADDED highlight)
        self._fields = {}
        self._previews = {}
        self._volumes = {}          # (obj, host) -> DistanceField for the per-pixel fade
        self._highlights = {}       # (obj, host, mod) -> utility_highlight.Highlight
        self._host_previews = {}    # host -> MeshPreview, read once per host
        self._area = context.area
        self._context_depsgraph = context.evaluated_depsgraph_get
        self._fade_start = 0.0
        self._timer = None
        self._provisional = set()   # highlight keys drawn as contact while Added Faces waits
        self._analyse_due = 0.0
        self._analyse_timer = None
        self.active_obj = None
        self.active_row = None

        bpy.ops.object.select_all(action='DESELECT')

        screen_overlay.clear()
        screen_overlay.show()
        screen_overlay.set_position(event.mouse_region_x, event.mouse_region_y)

        self._draw_handler = bpy.types.SpaceView3D.draw_handler_add(screen_overlay.draw, (), 'WINDOW', 'POST_PIXEL')
        self._view_handler = bpy.types.SpaceView3D.draw_handler_add(self._draw_preview, (), 'WINDOW', 'POST_VIEW')
        self._set_index(context, 0)

        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def _pick_roots(self, active, selection):
        """Hosts: the active object first, then the other selected ones by name; only those
        with utilities, and not one that is itself a utility of another host."""
        others = sorted((o for o in selection if o is not None and o is not active), key=lambda o: o.name)
        roots = [o for o in [active, *others] if o is not None and utility_tree.rows(o, self._exclude_mirror)]
        used = {row.obj for root in roots for row in utility_tree.rows(root, self._exclude_mirror)}
        return [o for o in roots if o not in used] or roots[:1]

    def _switch_root(self, context, index, row_index=0):
        """Make host ``index`` current, on its top level; ``row_index`` -1 is its last row."""
        self._root_index = index % len(self._roots)
        self._root = self._roots[self._root_index]
        self._path = []
        self._levels = [[utility_tree.rows(self._root, self._exclude_mirror), 0]]
        self._set_index(context, row_index)

    def _step(self, context, step):
        """Wheel: next / previous row of the level; on the top level past the last row of a
        host comes the next host."""
        rows = self._level[0]
        target = self._active_index + step
        if not self._path and len(self._roots) > 1 and not 0 <= target < len(rows):
            self._switch_root(context, self._root_index + step, 0 if step > 0 else -1)
        else:
            self._set_index(context, target)

    # -- tree state ------------------------------------------------------------------
    @property
    def _host(self):
        return self._path[-1].obj if self._path else self._root

    @property
    def _level(self):
        return self._levels[-1]

    @property
    def _active_index(self):
        return self._level[1]

    @property
    def _items(self):
        """Objects of the current level (one per row)."""
        return [row.obj for row in self._level[0]]

    def _skip(self, depth):
        """Objects that may not appear below ``depth`` (root + path): no cycles."""
        return {self._root, *(row.obj for row in self._path[:depth])}

    def _rows_of(self, obj, depth):
        return utility_tree.rows(obj, self._exclude_mirror, self._skip(depth))

    def _reload_level(self):
        rows = utility_tree.rows(self._host, self._exclude_mirror, self._skip(len(self._path)))
        self._level[0] = rows
        self._level[1] = min(self._level[1], max(0, len(rows) - 1))

    def _refresh(self):
        out = []
        current = len(self._levels) - 1

        def entry(row, depth, *, active, on_level, marker, editing=False):
            flags = []
            if utility_tree.is_proxy(row.obj):
                flags.append("proxy")
            if utility_tree.has_print_offset(row.obj):
                flags.append("print")
            if not row.mod.show_viewport:
                flags.append("hidden")
            if main_tools.keeps_visible(row.obj):
                flags.append("keep")
            if editing:
                text, prefix = self._rename["text"], self._rename_prefix(row)
            else:
                text, prefix = row.obj.name, ""
            return {
                "depth": depth, "text": text, "prefix": prefix,
                "icon": hud_assets.icon_name(row.mod), "dim": not row.mod.show_viewport,
                "active": active, "current": on_level, "marker": marker, "flags": flags,
                "cursor": self._rename["cursor"] if editing else None,
            }

        def add(level, depth):
            rows, index = self._levels[level]
            for k, row in enumerate(rows):
                expanded = level < len(self._path) and row == self._path[level]
                editing = self._rename is not None and level == current and k == index
                out.append(entry(row, depth, active=level == current and k == index, on_level=level == current,
                                 marker="open" if expanded else ("children" if self._rows_of(row.obj, level + 1) else None),
                                 editing=editing))
                if expanded:
                    add(level + 1, depth + 1)

        for root in self._roots or [self._root]:
            start = len(out)
            if root is self._root:
                add(0, 0)
            else:           # another host: its top level, folded
                for row in utility_tree.rows(root, self._exclude_mirror):
                    sub = utility_tree.rows(row.obj, self._exclude_mirror, {root})
                    out.append(entry(row, 0, active=False, on_level=False, marker="children" if sub else None))
            if start and len(out) > start:
                out[start]["gap"] = True
        screen_overlay.set_rows(out)
        self._update_description()

    def _rename_prefix(self, row):
        return main_tools.boolean_prefix(main_tools.modifiers_using(row.host, row.obj, self._exclude_mirror))

    def _update_description(self):
        names = [self._root.name] + [row.obj.name for row in self._path]
        if self._confirm is not None:
            screen_overlay.set_header("Delete with the whole subtree?")
            screen_overlay.set_description(utility_tree.describe_plan(self._confirm))
            screen_overlay.set_hints([("Shift+X / Enter", "delete"), ("Esc / RMB", "keep")], columns=2)
            return
        if self._rename is not None:
            screen_overlay.set_header("Rename")
            screen_overlay.set_description([])
            screen_overlay.set_hints([("Enter / LMB", "apply"), ("Esc / RMB", "back"),
                                      ("\u2190 \u2192 Home End", "cursor"), ("Ctrl+Backspace", "clear")], columns=2)
            return
        screen_overlay.set_header(" \u203a ".join(names))
        screen_overlay.set_description([])
        screen_overlay.set_hints(self.hints(), columns=3)

    def hints(self):
        """(key, action) pairs for the shortcut grid; only what applies to the current row."""
        row = self.active_row
        # most used first; every key under the left hand (up to H / Y / N)
        pairs = [("Wheel", "navigate"), ("Alt+Wheel", "all levels"), ("LMB", "confirm"), ("Esc", "close"),
                 ("X", "remove modifier"), ("E", "keep visible"), ("R", "rename")]
        if row is not None and row.mod.type == 'BOOLEAN':
            pairs.append(("T", "solver: " + row.mod.solver.title()))
        pairs += [("Shift+X", "delete subtree"), ("C", "print offset")]
        if row is not None and (bools.proxy_source(row.obj) is not None
                                or (row.obj.data is not None and getattr(row.obj.data, "users", 1) > 1)):
            pairs.append(("D", "make unique"))
        return pairs

    # -- preview ---------------------------------------------------------------------
    def _field(self, host):
        field = self._fields.get(host.name)
        if field is None and self._fade_prefs is not None:
            distance, floor = self._fade_prefs
            surface = meshview.SurfaceDistance(host, self._context_depsgraph())
            field = self._fields[host.name] = (surface, distance * max(surface.size, 1e-6), floor)
        return field

    def _preview(self, context, row):
        key = (row.obj.name, row.host.name)
        preview = self._previews.get(key)
        if preview is None:
            preview = meshview.MeshPreview(row.obj, context.evaluated_depsgraph_get())
            # distance fade only for boolean cutters: they sit in / on the object
            if row.mod.type == 'BOOLEAN':
                field = self._field(row.host)
                if field is not None:
                    surface, falloff, floor = field
                    if self._fade_method == 'FIELD' and len(preview.coords):
                        volume = patterns.DistanceField(surface, preview.coords.min(axis=0), preview.coords.max(axis=0), falloff)
                        self._volumes[key] = volume
                        # lines keep per-vertex weights, read from the same field
                        preview.set_fade(volume.sample(preview.coords) * falloff, falloff, floor)
                    else:
                        preview.set_fade(surface.distances(preview.coords), falloff, floor)
            self._previews[key] = preview
        return preview

    def _highlight_of(self, row):
        """Contact highlight of a boolean / panel row (None: draw the utility's preview)."""
        if self._highlight == 'NONE' or not utility_highlight.applies(row.mod):
            return None
        key = (row.obj.name, row.host.name, row.mod.name, self._highlight)
        if key not in self._highlights:
            try:
                depsgraph = self._context_depsgraph()
                base = self._host_previews.get(row.host.name)
                if base is None:
                    base = self._host_previews[row.host.name] = meshview.MeshPreview(row.host, depsgraph)
                added = None
                if self._highlight == 'ADDED':
                    added = self._added.get(row.host.name)
                    if added is None:
                        # the analysis evaluates the whole stack: contact now (cheap),
                        # Added Faces when the wheel rests
                        self._provisional.add(key)
                        self._schedule_analysis()
                self._highlights[key] = utility_highlight.Highlight(row, depsgraph, base, added)
            except Exception as exc:     # never break the modal on a highlight
                print("DNMTools highlight:", exc)
                self._highlights[key] = None
        return self._highlights[key]

    def _schedule_analysis(self):
        self._analyse_due = time.monotonic() + self.ANALYSE_DELAY
        if self._analyse_timer is None:
            self._analyse_timer = self._analyse_tick
            bpy.app.timers.register(self._analyse_timer, first_interval=self.ANALYSE_DELAY)

    def _analyse_tick(self):
        wait = self._analyse_due - time.monotonic()
        if wait > 0.01:
            return wait
        self._analyse_timer = None
        self._run_analysis()
        return None

    def _run_analysis(self):
        """Added Faces of the active row's host; its contact stand-ins are replaced."""
        row = self.active_row
        if row is None or self._highlight != 'ADDED':
            return
        try:
            host = row.host.name
            if host not in self._added:
                from ...libs import added_geometry

                names = [m.name for m in row.host.modifiers if utility_highlight.applies(m)]
                self._added[host] = added_geometry.analyse(row.host, names)
        except Exception as exc:          # never break the modal on a highlight
            print("DNMTools highlight:", exc)
            return
        for key in [k for k in self._provisional if k[1] == host]:
            self._provisional.discard(key)
            self._highlights.pop(key, None)
        self._highlight_of(row)
        if self._area is not None:
            try:
                self._area.tag_redraw()
            except Exception:
                pass

    def _set_index(self, context, index):
        rows = self._level[0]
        if not rows:
            self.active_row = self.active_obj = None
            self._refresh()
            return
        self._level[1] = index % len(rows)
        self._seen.update(row.obj for row in rows)
        self.active_row = rows[self._level[1]]
        self.active_obj = self.active_row.obj
        try:
            self.active_row.host.modifiers.active = self.active_row.mod
        except Exception:
            pass
        self._preview(context, self.active_row)
        self._highlight_of(self.active_row)          # computed here, not in the draw handler
        if self._analyse_timer is not None:          # still scrolling: wait for the wheel to rest
            self._analyse_due = time.monotonic() + self.ANALYSE_DELAY
        self._refresh()
        self._start_fade()

    def _start_fade(self):
        self._fade_start = time.monotonic()
        if self._timer is None:
            self._timer = self._fade_tick
            bpy.app.timers.register(self._timer, first_interval=0.0)

    def _fade_tick(self):
        if self._area is not None:
            try:
                self._area.tag_redraw()
            except Exception:
                pass
        if time.monotonic() - self._fade_start > self.FLASH_SECONDS:
            self._timer = None
            return None
        return 1.0 / 60.0

    def _draw_preview(self):
        context = bpy.context
        if context.area != self._area or self.active_row is None:
            return
        try:
            preview = self._previews.get((self.active_row.obj.name, self.active_row.host.name))
        except ReferenceError:
            return
        if preview is None:
            return
        flash = self._flash()
        key = (self.active_row.obj.name, self.active_row.host.name)
        highlight = self._highlight_of(self.active_row)
        # normal look, plus a second pass on top while the flash lasts (brighter, fading out)
        passes = [1.0] + ([flash * self.FLASH_STRENGTH] if flash > 0.01 else [])
        if highlight is not None and highlight.preview is not None:
            # booleans / panels: only what the cut made, the cutter itself is not drawn
            for alpha in passes:
                highlight.draw(context, alpha=alpha, pattern=self._pattern)
            return
        floor = self._fade_prefs[1] if self._fade_prefs else 0.1
        for alpha in passes:
            preview.draw(context, self._mode, alpha=alpha, pattern=self._pattern,
                         field=self._volumes.get(key), field_floor=floor)

    def _flash(self):
        """1 right after the row changed, eased down to 0 over FLASH_SECONDS."""
        t = (time.monotonic() - self._fade_start) / self.FLASH_SECONDS
        return 0.0 if t >= 1.0 else (1.0 - t) ** 2

    # -- modal -----------------------------------------------------------------------
    def modal(self, context, event):
        if event.type == 'MOUSEMOVE':
            screen_overlay.set_position(event.mouse_region_x, event.mouse_region_y)
            context.area.tag_redraw()

        if self._rename is not None:
            return self._modal_rename(context, event)
        if self._confirm is not None:
            return self._modal_confirm(context, event)

        if event.value != 'PRESS':
            return {'PASS_THROUGH'}
        plain = not (event.ctrl or event.alt or event.shift)
        handled = True

        if event.type == 'R' and plain:
            name = self.active_obj.name
            if any(mod.type == 'BOOLEAN' for mod in main_tools.modifiers_using(self.active_row.host, self.active_obj, self._exclude_mirror)):
                name = main_tools.strip_boolean_prefix(name)
            self._rename = {"text": name, "cursor": len(name)}
            self._refresh()
        elif event.type == 'T' and plain:
            if main_tools.cycle_boolean_solver([self.active_row.mod]) is None:
                self.report({'INFO'}, "Not a boolean")
            else:
                self._edited = True
                self._refresh()
        elif event.type == 'TAB':
            pass                    # levels go by Alt+wheel; swallowed so Tab does not enter Edit Mode
        elif event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and event.alt and not event.ctrl:
            self._walk(context, -1 if event.type == 'WHEELUPMOUSE' else 1)
        elif event.type in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and not (event.ctrl or event.alt):
            self._step(context, -1 if event.type == 'WHEELUPMOUSE' else 1)
        elif event.type == 'X' and not (event.ctrl or event.alt):
            if event.shift:
                self._confirm = utility_tree.plan_delete(self.active_row)
                self._refresh()
            else:
                self._remove_active(context)
                if not self._levels[0][0]:
                    self.finish(context)
                    return {'FINISHED'}
        elif event.type == 'C' and plain:
            settings = getattr(context.scene, "dnmt_mods", None)
            value = settings.print_offset if settings is not None else 0.0001
            utility_tree.toggle_print_offset(self.active_obj, value)
            self._forget_preview(self.active_obj)
            self._edited = True
            self._set_index(context, self._active_index)
        elif event.type == 'D' and plain:
            if utility_tree.make_unique(self.active_obj):
                self._edited = True
                self.report({'INFO'}, f"{self.active_obj.name}: own mesh")
                self._refresh()
        elif event.type == 'E' and plain:
            obj = self.active_obj
            main_tools.set_keep_visible(obj, not main_tools.keeps_visible(obj))
            self._edited = True
            self.report({'INFO'}, f"{obj.name}: keep visible {'on' if main_tools.keeps_visible(obj) else 'off'}")
            self._refresh()
        elif event.type == 'LEFTMOUSE':
            for obj in self._items:
                if obj is self.active_obj:
                    main_tools.show_utility(obj)
                else:
                    main_tools.hide_utility(obj)
            self.active_obj.select_set(True)
            context.view_layer.objects.active = self.active_obj
            self.finish(context)
            return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'}:
            for obj in self._seen:
                try:
                    main_tools.hide_utility(obj)
                except ReferenceError:      # deleted while the modal ran
                    pass
            self.finish(context, cancelled=True)
            # changes stay: keep them in one undo step
            return {'FINISHED'} if self._edited else {'CANCELLED'}
        else:
            handled = False

        if handled:
            context.area.tag_redraw()
            return {'RUNNING_MODAL'}
        return {'PASS_THROUGH'}

    def _all_paths(self):
        """Every row of every host's tree as (host index, path from the host), depth first."""
        out = []

        def visit(index, root, host, path):
            skip = {root, *(r.obj for r in path)}
            for row in utility_tree.rows(host, self._exclude_mirror, skip):
                out.append((index, path + [row]))
                visit(index, root, row.obj, path + [row])

        for index, root in enumerate(self._roots or [self._root]):
            visit(index, root, root, [])
        return out

    def _open_path(self, context, path, root_index=None):
        """Open every level down to the last row of ``path`` and make it active."""
        if root_index is not None and self._roots:
            self._root_index = root_index
            self._root = self._roots[root_index]
        self._path = list(path[:-1])
        self._levels = []
        host = self._root
        for depth, row in enumerate(path):
            rows = utility_tree.rows(host, self._exclude_mirror, self._skip(depth))
            self._levels.append([rows, rows.index(row) if row in rows else 0])
            host = row.obj
        self._set_index(context, self._levels[-1][1])

    def _walk(self, context, step):
        """Alt+wheel: next / previous row through every level of the tree."""
        paths = self._all_paths()
        if not paths:
            return
        current = (self._root_index, self._path + [self.active_row])
        index = paths.index(current) if current in paths else -1
        root_index, path = paths[(index + step) % len(paths)]
        self._open_path(context, path, root_index)

    def _level_down(self, context):
        depth = len(self._path) + 1
        sub = utility_tree.rows(self.active_obj, self._exclude_mirror, self._skip(depth - 1) | {self.active_obj})
        if not sub:
            self.report({'INFO'}, "No utilities inside")
            return
        self._path.append(self.active_row)
        self._levels.append([sub, 0])
        self._set_index(context, 0)

    def _level_up(self, context):
        if not self._path:
            return
        row = self._path.pop()
        self._levels.pop()
        self._reload_level()
        rows = self._level[0]
        self._set_index(context, rows.index(row) if row in rows else self._active_index)

    def _forget_preview(self, obj):
        for cache in (self._previews, self._volumes, self._highlights):
            for key in [k for k in cache if k[0] == obj.name or k[1] == obj.name]:
                del cache[key]
        # the host changed too: its highlights are stale
        self._highlights.clear()
        self._provisional.clear()
        self._host_previews.clear()
        self._added.clear()

    def _remove_active(self, context):
        row = self.active_row
        self._forget_preview(row.obj)
        result = utility_tree.remove_row(row)
        self._edited = True
        self.report({'INFO'}, f"Modifier removed, object {result}")
        self._after_change(context)

    def _after_change(self, context):
        """Rows changed: reload the current level, climb up while it is empty."""
        self._reload_level()
        while not self._level[0] and self._path:
            self._path.pop()
            self._levels.pop()
            self._reload_level()
        self.active_row = None
        if not self._level[0] and len(self._roots) > 1:
            # this host has no utilities left: on to the next one
            self._roots.pop(self._root_index)
            self._switch_root(context, min(self._root_index, len(self._roots) - 1))
            return
        self._set_index(context, self._active_index)

    def _modal_confirm(self, context, event):
        if event.value != 'PRESS' or event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE', 'TIMER'}:
            return {'RUNNING_MODAL'} if event.type not in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE', 'TIMER'} else {'PASS_THROUGH'}
        if (event.type == 'X' and event.shift) or event.type in {'RET', 'NUMPAD_ENTER'}:
            plan, self._confirm = self._confirm, None
            for obj in plan['objects']:
                self._forget_preview(obj)
            utility_tree.apply_delete(plan)
            self._edited = True
            self._after_change(context)
            if not self._levels[0][0]:
                self.finish(context)
                return {'FINISHED'}
        elif event.type in {'ESC', 'RIGHTMOUSE'}:
            self._confirm = None
            self._refresh()
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def _modal_rename(self, context, event):
        if event.type in {'MOUSEMOVE', 'INBETWEEN_MOUSEMOVE', 'TIMER'} or event.type.startswith('NDOF') or event.type == 'MIDDLEMOUSE':
            return {'PASS_THROUGH'}
        if event.value != 'PRESS':
            return {'RUNNING_MODAL'}
        state = self._rename
        text, cursor = state["text"], state["cursor"]
        if event.type in {'RET', 'NUMPAD_ENTER', 'LEFTMOUSE'}:
            row = self.active_row
            old = row.obj.name
            new = main_tools.rename_utility(row.host, row.obj, text, self._exclude_mirror)
            if new is not None and new != old:
                self._edited = True
                for cache in (self._previews, self._volumes):
                    for key in [k for k in cache if k[0] == old]:
                        cache[(new, key[1])] = cache.pop(key)
                self._highlights.clear()
            self._rename = None
        elif event.type in {'ESC', 'RIGHTMOUSE'}:
            self._rename = None
        elif event.type == 'BACK_SPACE':
            if event.ctrl:
                text, cursor = "", 0
            elif cursor > 0:
                text, cursor = text[:cursor - 1] + text[cursor:], cursor - 1
        elif event.type == 'DEL':
            text = text[:cursor] + text[cursor + 1:]
        elif event.type == 'LEFT_ARROW':
            cursor = max(0, cursor - 1)
        elif event.type == 'RIGHT_ARROW':
            cursor = min(len(text), cursor + 1)
        elif event.type == 'HOME':
            cursor = 0
        elif event.type == 'END':
            cursor = len(text)
        elif event.type == 'V' and event.ctrl:
            clip = context.window_manager.clipboard
            paste = clip.splitlines()[0] if clip else ""
            text, cursor = text[:cursor] + paste + text[cursor:], cursor + len(paste)
        else:
            typed = getattr(event, "unicode", "")
            if typed and typed.isprintable() and not event.ctrl and not event.alt:
                text, cursor = text[:cursor] + typed + text[cursor:], cursor + len(typed)
        if self._rename is not None:
            self._rename = {"text": text, "cursor": cursor}
        self._refresh()
        context.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def finish(self, context, cancelled=False):
        for name in ("_draw_handler", "_view_handler"):
            handler = getattr(self, name, None)
            if handler is not None:
                bpy.types.SpaceView3D.draw_handler_remove(handler, 'WINDOW')
                setattr(self, name, None)
        if self._timer is not None and bpy.app.timers.is_registered(self._timer):
            bpy.app.timers.unregister(self._timer)
        self._timer = None
        if self._analyse_timer is not None and bpy.app.timers.is_registered(self._analyse_timer):
            bpy.app.timers.unregister(self._analyse_timer)
        self._analyse_timer = None
        self._provisional.clear()
        self._previews.clear()
        self._fields.clear()
        self._volumes.clear()
        self._highlights.clear()
        self._host_previews.clear()
        self._added.clear()
        screen_overlay.clear()

        if cancelled and self._initial_active:
            bpy.ops.object.select_all(action='DESELECT')
            for obj in self._initial_selection:
                try:
                    obj.select_set(True)
                except (ReferenceError, RuntimeError):
                    pass
            self._initial_active.select_set(True)
            context.view_layer.objects.active = self._initial_active

        if context.area:
            context.area.tag_redraw()
