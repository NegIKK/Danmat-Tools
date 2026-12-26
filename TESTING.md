# Manual checks (v0.7.14)

Headless tests (`tools/verify.sh`) cover the logic; these need a real viewport.

## Axis gizmo — Align (Edit Mode), Symmetrize (Edit Mode), Mirror by axis (dev panel)
- [ ] Gizmo appears at the mouse, circle around it, label `Align: +Z` to the right.
- [ ] Same size in perspective, ortho (numpad 5) and camera view; zooming does not change it.
- [ ] Axis pointing at you shrinks to a dot and cannot be picked.
- [ ] Moving the mouse out of the circle applies; LMB / Enter apply earlier; Esc / RMB cancel.
- [ ] Align: wheel switches Global / Local / Cursor (+ custom), axes rotate accordingly.
- [ ] MMB orbit during the tool: gizmo hides, then restarts under the mouse.
- [ ] Symmetrize: flicking toward +X replaces the +X side with the -X side (as before);
      Adjust Last Operation panel works.

## Mirror by axis (0.7.10)
- [ ] Object with a Mirror: Shift + flick adds the axis; Shift + flick on an enabled axis removes it.
- [ ] HUD shows "(add)" / "(remove)" while Shift is held.
- [ ] RMB on an object that had a Mirror: modifier stays, axes as before the modal.
- [ ] RMB on an object without one: the created Mirror is removed.

## Manage Utilities
- [ ] Scrolling is smooth on a heavy object with booleans.
- [ ] Preview shows geometry after modifiers; hidden parts are dim, visible ones bright.
- [ ] `V` cycles Wire + Faces / Wire / Silhouette; which one reads best?
- [ ] Silhouette follows the camera while orbiting (MMB) without lag.
- [ ] Prefs default preview mode is used on start.
- [ ] Prefs → Modifiers / Geo Nodes masks remove utilities; Whitelist inverts.
- [ ] Silhouette is the default (new install / reset prefs).
- [ ] Empties (each display type), lattices and curves show as wire. Check that the empty
      Circle and Cone shapes match Blender's (orientation guessed: circle in XY, cone along +Y).
- [ ] Fade by Distance: far parts of a utility are transparent, parts inside the object are
      solid; Fade Distance / Minimum Opacity in prefs change it. Is it worth keeping?
- [ ] (0.7.13) Fade only on boolean cutters; mirror / GN / lattice utilities are drawn without it.
- [ ] (0.7.13) Lattice: every point as a dot; Silhouette = outline of the lattice box + fill,
      Wire / Wire + Faces = the full point grid. Does it read well?
- [ ] (0.7.13) Icons before the names: boolean union / difference / intersect (two squares),
      mirror, array, geo nodes, lattice, curve; other types = two-letter badge. Readable at your UI scale?
- [ ] (0.7.13) A utility whose modifier is off in the viewport: dim name, dim crossed icon.
- [ ] (0.7.13) R: header becomes "Rename: D_name|"; typing, Backspace, Ctrl+Backspace (clear),
      Ctrl+V (paste); Enter / LMB apply, Esc / RMB back to scrolling. Boolean cutter gets U_ / D_ / I_
      by its operation and the boolean modifier gets the same name; other utilities only the object.
- [ ] (0.7.13) T: boolean solver Float -> Exact -> Manifold from the current one; shown in the HUD.
- [ ] (0.7.13) After R / T, Esc leaves the tool with the changes in one undo step (Ctrl+Z reverts them).
- [ ] Opening the modal on a heavy utility is not noticeably slower with the fade on.

## Focus frame
- [ ] Our Focus: frame + "Focus Level N" under the header; level grows with nested focus.
- [ ] Native `/` local view: no frame.
- [ ] Prefs toggle and colour work; hidden when overlays are off.

## Preferences
- [ ] Changing N-Panel Category moves the panels at once (no restart).
- [ ] Theme (collapsed box): every colour / size changes the drawing live; Reset Theme works.
- [ ] "Use Blender Axis Colours" off → custom X/Y/Z colours in the gizmo.

## Browse Bake Groups (Bake panel)
- [ ] Starts on the active object's group, only that group visible, camera framed.
- [ ] (0.7.13) Real project: HP and LP in different collections - groups are found; the wheel goes
      through groups whose LP is in the same collection as the start group's LP (header shows it);
      LP straight in the scene collection or active object without suffix -> all groups ("all").
- [ ] `V`: Normal → Translucent (solid shading switches to Object colour) → Wire → Hidden.
- [ ] `A`: group and every `_low` object hidden, rest shown; select objects, Enter → renamed `<Group>_high`, moved
      next to the group's high poly; Esc leaves add mode.
- [ ] Esc / RMB: visibility, selection, camera, shading all as before; LMB selects the group.

## Bevels / Print Offset (mods)
1. Два куба в Edit Mode, рёбра на обоих → Bevel: HUD у курсора, ширина меняется на обоих; Alt/колесо,
   Ctrl, Shift, цифры `2.5`. Esc → бевел и атрибуты `dnmt_bevel_*` исчезли с обоих.
2. Ребро бевела + пустые → Bevel: пустые добавились (HUD «EDIT +N edges»). Shift+Bevel → Bevel 2.
   Рёбра обоих бевелов → меню выбора.
3. Object Mode: точки только у выделенных; наведение — круг, имя, подсветка рёбер; клик — модалка;
   клик мимо — обычное выделение. X в модалке удаляет бевел со всех объектов.
4. Смена категории N-панели в настройках переносит и панели Bevels / Print Offset.
5. Print Offset: Add на 3 объекта; Global 0.2 мм → у всех; поменять у одного → две группы; имя;
   значение группы; «→» слить; Selected / All.

## Bool (0.7.15)
N-panel > Booleans, or the pie (left-up / bottom box). Tests: `tests/bools_smoke.py`.
- [ ] Difference with 2+ cutters: cutters wire (prefs Utility Display), parented, D_ prefix.
- [ ] Alt+click a menu item: the active cuts every selected; cutter not parented.
- [ ] Shift+click: proxy (linked copy) cuts, original stays solid; moving the original moves the cut.
- [ ] Alt+Shift: one proxy per host.
- [ ] F9 / last-operator panel: Operation, Alt / Shift switches, Solver (or Depth / Raise for Panel),
      Print Offset checkbox + value - toggling them redoes the operation.
- [ ] Panel on a curved surface: floor follows the surface; Raise makes a bump.
- [ ] Slice: Host_slice appears with the cut part.

## Manage Utilities v2 (0.7.16)
Tests: `tests/manage_smoke.py`. HUD can be rendered headless with `gpu.init()` (offscreen).
- [ ] Rows follow the modifier stack; Blender modifier icons; disabled modifier dimmed + eye glyph.
- [ ] (0.9.15) Alt+wheel goes into rows with ▸ and back out; Tab does nothing (no Edit Mode).
- [ ] (0.9.16) Scrolling booleans on a heavy object: no stall per step; contact faces at once, exact faces ~0.3 s after the wheel stops.
- [ ] (0.9.16) A new row flashes bright and settles in ~0.35 s; feels quicker than the old fade-in? Strength / time OK?
- [ ] R: rename in the row, cursor with arrows / Home / End, Enter applies, Esc back.
- [ ] X on a proxy deletes it; X on a cutter used nowhere else makes it a normal object in place.
- [ ] Shift+X shows the list, Esc keeps, Shift+X / Enter deletes; check Outliner > Blender File: no orphan meshes.
- [ ] C toggles print offset on the row's object, D gives a proxy its own mesh (0.9.14; were P / U).
- [ ] Prefs > HUD Glyphs: Codicons / Material / Font Awesome / Octicons.
- [ ] One Ctrl+Z after the modal undoes all its changes.

## Viewport preview (0.7.17)
- [ ] Fade Method Field vs Vertex on a low-poly cutter (cylinder with long sides): Field fades smoothly along the side.
- [ ] Highlight (H): orange faces on the host where the boolean cut; Mirror row - Diff shows the mirrored half.
- [ ] No flicker (z-fighting) of the highlight on the host surface.

## Task 5 (0.7.18 - 0.7.22)
- [ ] Panel inward on your problem objects (closed meshes): recess; on a half before Mirror move the panel after Mirror.
- [ ] Shift+Boolean: proxy shows the original's shape, follows its edits; U bakes it for editing.
- [ ] Boolean with a text: letters cut, text shown as bounds under the host; Tab on the text (outside Manage Utilities) edits the cut.
- [ ] Toggle Utils hides every level; again shows direct ones; Shift shows all.
- [ ] Manage Utilities LMB: the utility is active (Properties show it).
- [ ] Boolean rows: only orange contact faces, no lag while scrolling; Mirror rows: silhouette.
- [ ] Lattice rows visible (silhouette + points, V Wire = grid).
- [ ] Hints in columns, keys amber (Theme > HUD Text > Shortcut Key); Prefs > HUD Font: pick one.

## DNMT Nodes (0.9.0)
Tests: `tests/nodes_smoke.py`.
- [ ] Object menu: no DNMT Nodes / DNMT Boolean; Add Modifier > DNMT Nodes is there; N-panel: Booleans, Nodes.
- [ ] Pie: bottom box (booleans + Attach, nodes, detach), right-up Radial Array; Alt / Shift on the box's boolean buttons.
- [ ] (0.9.13) Pie: bottom box wider than tall (Booleans | Nodes | Utilities), left-up Bake Group Select, no Boolean menu.
- [ ] (0.9.13) Keep Visible: a Textured utility (array part, mirror object) stays on Toggle Utils and after Manage Utilities;
      Wire cutters and empties hide. E in Manage Utilities toggles (● after the name); pie / N-panel button for the selection.
- [ ] (0.9.14) Hidden utilities: eye, monitor and camera all off in the Outliner; cuts / mirror still work; shown again: eye + monitor on.
- [ ] (0.9.14) Manage Utilities keys all under the left hand: X, E, R, T, C (print offset), D (make unique); hints in that order.
- [ ] (0.9.13) Manage Utilities on a Radial Cutter row: orange faces at every copy (Difference / Union), all copies on Join.
- [ ] Attach: several selected + active -> one modifier, parts wire and parented; F9: New Modifier / Make Utilities.
- [ ] Radial Array: one object - around itself; two or more - each selected around the active one; Axes Of switches the axes.
- [ ] Radial Array on a part around a host, then Boolean / Attach: Radial Cutter on the host, same Count / Spread / axes, a note in the report.
- [ ] Boolean first, then Radial Array (active = host): the Boolean becomes a Radial Cutter in its place, operation and solver kept.
- [ ] Radial Cutter: Operation / Solver / Center Object / Axes Of (Copied Object) in the modifier.
- [ ] Manage Utilities, X on the Radial Cutter's part: the Radial Array comes back on the part.
- [ ] Slice / Panel with a part arrayed around the host: refused with a message, nothing changes.
- [ ] F9 > Copies Join Active: Radial Cutter (Join) for every selected object.
- [ ] Radial Array, Bisect (F9 or the Bisect panel): one wedge, seams welded, no faces inside; Wedge Rotation turns it; Count 1 does not cut.
- [ ] Bisect kept when the array becomes a Radial Cutter and back (X in Manage Utilities).
- [ ] Bisect around another object (Center Object on the far side): not empty. Mirror Wedge on (default): seams closed on a non-symmetric object; off: whole wedge.
- [ ] Update DNMT Nodes in a file with old DNMT nodes: Bisect / Mirror Wedge appear, Count and other settings kept, no "(old)" groups left.
- [ ] Distribute on one object: 5 x 5 with a copy at the pivot; Hexagonal +1 row / column per step; Corner anchor; Fill Size; Spacing Y for long shapes (0 = Spacing).
- [ ] Distribute Cylinder: no seam, count follows Radius; Axis X / Y / Z and Axis Object; Disc rings.
- [ ] Distribute with an area selected first: Proximity Object, wire, parented; Fade / Invert / Freeze Z / Cull Below; closed curve as the area.
- [ ] Distribute Realize off: instances; Merge only on the mesh. X on the area in Manage Utilities: copies stay, full size.
- [ ] Open the file with the add-on disabled: arrays and cutters look the same.
- [ ] Instance: select targets, the original last -> all show it in their own place.
- [ ] Make Instance Real on an instance and on a Shift-proxy: mesh + modifiers + cutter copies, looks the same.
- [ ] Manage Utilities on an Attach host: X lets go of one part, the rest stays.

## Surface Insert / Support Boolean (0.9.24)
- [ ] Patch with an open edge above a subdivided cube, select it, then the cube: Surface Insert -> edge + 1 ring on the surface, the rest keeps its shape, no holes; add Subdivision: no cracks on the seam.
- [ ] Loops 0 / 3; Blend Loops 2 with Inner Part As Modeled: rings go smoothly from the surface to the patch; Blend Falloff Smooth.
- [ ] Patch over a cylinder (Insert Axis): bends with it (Follow Surface); As Modeled: only the rings stick.
- [ ] Patch turned so cube edges cross its edge: seam closed, the cube faces stay flat.
- [ ] Move / rotate the patch: updates live; move it off the surface: it disappears with a warning on the modifier, the cube is whole.
- [ ] Two patches and a collection of patches in one modifier; a sixth selected patch goes to a second modifier.
- [ ] Open host (a plane): works (Exact fallback). Thin wall thinner than Cut Depth: lower Cut Depth.
- [ ] Support Boolean: a cube cutter over the edge of the host -> two loops on both host faces and two on the cut walls; Width / Loops change them; Union, Intersect; Host Loops / Cutter Loops off.
- [ ] Old file with an Attach of 8 slots: Update DNMT Nodes -> 5 slots + a second Attach with the rest.
- [ ] Insert with fewer sections than the surface under it: the surface outside keeps its grid, the insert's edge faces are N-gons; Snap Distance > 0 welds the near cut points (fewer slivers).

## Manage Utilities: several hosts, bevel HUD (0.9.27)
- [ ] Select 2-3 objects with utilities, run Manage Utils: their lists one under the other, the
      gap between hosts is clear; the header names the current host.
- [ ] Wheel down off the last utility of a host goes into the next host; up comes back.
- [ ] Alt+Wheel goes into nested utilities of every host; the header shows the chain.
- [ ] Esc: the selection is as before the modal; LMB selects the utility.
- [ ] Bevel modal: HUD in the same look as Manage Utils (header, keys grid, Width / Segments /
      Profile list); typed digits show in the list; nothing cut off at the viewport edge.

## Settings, proxy D, Instance of one object (0.9.28)
- [ ] Select one object, Instance (N-panel, pie, Add Modifier > DNMT Nodes): the new object moves with the
      mouse at once; LMB places it, Esc leaves it on the original.
- [ ] Manage Utilities, D on a proxy: its modifiers can be edited, the cut looks the same; X removes the
      proxy with its copied cutters.
- [ ] Change some settings and the theme, disable the add-on, enable it: all back. Reset All Settings asks first.

## Tools in the middle of the stack (0.9.32, menus in 0.9.36)
- [ ] N-panel > Develop: Pick Edges, Seam, Support Boolean, Mirror Object.
- [ ] Pick Edges on a Boolean: loop select (Alt+click) works, Bevel / Support Loops starts the width modal at once.
- [ ] The normal DNMT Bevel key while picking does the same.
- [ ] Move / rotate / scale the cutter: the bevel follows. Marks > Change Edges: the edges come selected.
- [ ] Seam Bevel on a Boolean, then change the cutter's depth and mesh: the bevel stays on the seam.
- [ ] Pick Edges on objects with node modifiers (Circle/Slot, Distribute): no crash (0.9.33).
- [ ] One Ctrl+Z after each of them.

## Bake and Mesh as parts (0.9.39)
- [ ] N-panel: Bake and Mesh are panels of their own; Set Length is in Mesh > Develop, Mirror Object in Develop.
- [ ] Own shortcuts of Rename, Select Bake Group, Smart Edge and the others still work.
- [ ] A file from before: Set LP to Wire, Hide After Rename and Digits Separator are as they were.

## Update Add-on (0.9.40)
- [ ] N-panel > Develop: Update DNMT Nodes is here and no more in Nodes; the version is shown above Update Add-on.
- [ ] Update Add-on with a new commit on git: a popup with the old and new version, tools and shortcuts work at once.
- [ ] The same on Windows through a `mklink` folder; no console window flashes.
- [ ] Without a new commit: "No new commits", the add-on is reloaded.

## Auto Light Move (0.9.41)
- [ ] Toggle under Light Move (N-panel, pie). Off: G / R / S as before.
- [ ] On, heavy host: G is smooth, the look stays, utilities are hidden; LMB, Enter and Esc bring everything back.
- [ ] On, a cutter: smooth, the cut is gone while moving and back at the end.
- [ ] One Ctrl+Z undoes the move. Snapping, axis keys and typed numbers work.
- [ ] Inside Focus, and with several objects selected.
- [ ] Own shortcuts on G / R / S (other add-ons) are not disturbed.

## Visual (0.9.42)
- [ ] Silhouette from Solid with your matcap, from Material Preview and Rendered: and back, nothing changed.
- [ ] Header: Silhouette and Non-Manifold Edges side by side between Overlays and X-Ray (0.9.56); each arrow opens its settings, they change the view at once.
- [ ] Non-Manifold Edges: a tiny hole is easy to spot from afar; Focus and hiding take objects out.
- [ ] On a heavy scene: orbiting is smooth, editing a mesh is not noticeably slower.

## Non-Manifold Edges by depth (0.9.43)
- [ ] A real low poly: parts sunk into each other show nothing, a part whose open edge sticks out does.
- [ ] No false marks at a normal working distance.

## Non-Manifold Edges outside (0.9.44)
- [ ] Orbit at grazing angles: no flicker; an edge that sticks out is drawn from every side.
- [ ] Move a part in and out of another: the marks follow after a moment.
- [ ] A real low poly: nothing on sunk parts; how long "Checking..." takes.
- [ ] Opacity (alpha) of both colours (0.9.55): each alone, 0 hides it, the model shows through.

## Loop Curve (0.9.45)
- [ ] Several loops across a corner (130 degrees): rounded off inwards, no hump outside; G1, G2 and Free change only the ends.
- [ ] Several loops on a real model: one point, three points; the result is smooth, spacing looks right.
- [ ] Two badges, at the starts and at the ends: a click switches G1 / G2 / Free for all loops of that side, also after D.
- [ ] Move with X / Y / Z, twice for local, Shift + axis, middle button; Ctrl with Vertex, Edge, Face and Increment.
- [ ] A closed loop; loops of different length; a scaled and rotated object.
- [ ] Orbit, zoom and Alt + middle button drag (view along an axis) between moves; one Ctrl+Z after Enter undoes everything.

## Loop Curve: polish and patches (0.9.50)
- [ ] Crooked loops on a real model: smooth from side to side at once, no waves left.
- [ ] A patch of faces across a corner: the corner is gone on the side loops too; no kink at the ends with G1 / G2.
- [ ] Shift + wheel brings the original shape back; R and back: only one direction is applied; S.
- [ ] A strip one face wide; a belt around a cylinder; a patch at the border of the mesh.

## Offset Cut (0.9.51)
- [ ] A loop on a real model: the mouse picks the side, the cut runs under it; nothing in the mesh before LMB, Esc leaves it as is.
- [ ] UV editor before and after: the layout is the same, seams too.
- [ ] The border of a cylinder cap: a frame with new edges; a loop with sharp corners; several loops at once.
- [ ] Typed width with units, Ctrl, Shift, P; F9 after the cut; one Ctrl+Z.
- [ ] Orbit and zoom inside the tool; a dense model: the preview is not slow.

## Offset Cut without a common stop (0.9.53)
- [ ] An n-gon with smooth bevels at the corners: past the radius the arcs become points and the cut goes on with sharp corners.
- [ ] A loop with one short edge ahead: that point waits at its vertex, the others go on; no doubles after the cut (Merge by Distance: 0).
