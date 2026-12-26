# DNMTools roadmap

Source task: `Danechka/Tasks/DNMTools 1.txt` (2026-12-02). Agreed spec below.

## Architecture
- Folders (0.7.23): `core/` settings (preferences, properties, theme, config_visual) ·
  `libs/` shared code without operators (`dnmt_draw/`, `hud/` overlay + icons/fonts + axis picker,
  `main_tools`, `mesh_tools`, `bridge`) · `modules/<feature>/` operators + logic per feature
  (`utilities`, `naming`, `mesh`, `view`, `mods`) · `ui/` N-panel + pie · `dev/` Testing panel
  operators and legacy drawing · `assets/` icons and fonts · `tests/` · `tools/`.
  Package `__init__` files import their children inside `register()` (core.preferences imports
  parts of modules: eager imports would be circular). Add-on id: `core.ADDON_ID`.
- Shared drawing package `dnmt_draw`. Original lives in DaSerbia
  (`DaSerbia/dimensions/dnmt_draw/`, inside the shipped module), this add-on gets a
  copy via `tools/sync_dnmt_draw.py` into `libs/dnmt_draw/`. Never edit it here directly.
- Everything that must keep a constant on-screen size is drawn in region pixels
  (POST_PIXEL); only depth-dependent geometry (wire / faces) is drawn in POST_VIEW.
- `draw_3d.py`, `overlay_3d.py` and the duplicates in `viewport_helpers.py` go away.

## Stages
1. [x] `dnmt_draw` + axis gizmo (Align, Symmetrize, Symmetry by Axis):
   centre = start mouse position unprojected at the depth of the selection / object;
   axes in pixels with perspective foreshortening (same in ortho and perspective);
   2D flick circle — leaving it applies; LMB/Enter apply; wheel = orientation; ESC/RMB cancel.
2. [x] Manage Utilities geometry preview: evaluated mesh via numpy, one cached batch per
   object for the modal; bbox above an edge limit. Three modes to test, `V` cycles,
   default in prefs: wire + translucent faces / wire only / silhouette.
3. [x] Prefs: exclusion fields "Modifiers" (mask vs modifier name and type) and
   "Geo Nodes" (mask vs `node_group.name`). Comma separated, `*` wildcard,
   case-insensitive; per-field Whitelist toggle (off by default). `exclude_mirror` stays.
4. [x] Frame around the viewport while our Focus is active (not native local view),
   title "Focus Level N"; toggle + colour in prefs.
5. [x] Bake group modal (Object Mode) — `bake_groups.py`, button in the Naming panel:
   - set = top-level collection of the active (or last selected) object; group = common
     base name (`get_base_name`); groups without a pair are marked;
   - wheel isolates groups one by one (lp + hp), camera frames the group;
   - `V` cycles LP display: normal -> translucent (temp Object colour + alpha) -> wire -> hidden;
   - `A` add mode: visibility inverted (group hidden, rest shown), select objects normally,
     Enter/Space renames them to `<Group>_high[.NNN]` and moves them to the collection where
     the group's high poly lives (else its low poly, else the set collection),
     ESC leaves add mode;
   - any exit restores visibility, selection, camera, shading; renames stay (Undo reverts);
     LMB on exit only selects the current group.

## Task 2 (2026-12-02, `Tasks/archive/2026-12-02/DNMTools 2.txt`)
- [x] Silhouette default; previews for empties / lattices / curves; distance fade (prefs).
- [x] Mirror by axis: Shift adds / removes axes on an existing Mirror; RMB restores it.
- [x] Bake add mode hides `_low` objects.
- [x] Theme section in prefs for everything drawn (+ Reset Theme); defaults to be chosen.
- [x] N-panel category change applies immediately.

## Left over
- `dev/draw_3d.py` / `dev/overlay_3d.py` are now used only by dev debug operators in
  `dev/dev_operators.py` (test1, debug line/axis tools); remove them together with those
  operators or port the operators to `dnmt_draw`.
- GPU drawing cannot run headless: preview modes, gizmo and frame need a manual check
  (see TESTING.md).

## Process
- Commits on `dev26`, pushed to origin; patch version bump per commit.

## Checks
- `tools/verify.sh` — headless tests (`tests/blender_smoke.py`) on every installed Blender 5.x.
- `tools/sync_dnmt_draw.py` — refresh `libs/dnmt_draw/` from DaSerbia before committing.

## Task 3 (2026-12-02): bevels + print offset (`mods/`, merged from DNMT Modifiers 0.0.1)
Agreed spec and open items: see below; user docs in README (Bevels / Print Offset).
- [x] Multi-object attribute bevels based on ND (GPL-3): one bevel = edge attribute
  `dnmt_bevel_N` + modifier `DNMT Bevel N` on every object; modal with `dnmt_draw.hud`;
  selection rules (empty -> new, one bevel + empty -> extend, several -> menu, Shift -> new);
  viewport dots per edge chain (selected objects), hover grows, click edits (Edit/Object Mode).
- [x] Print offset: Solidify `print-offset` (offset +1, even, HQ normals, fill rim, only rim),
  global value written at once in scope (Selected / All), value groups with names and merge.
- [x] Panels follow the DNMTools N-panel category.
- [ ] Final Solidify parameters - `modules/mods/print_offset.py: SOLIDIFY_SETTINGS`.
- [ ] Bevel colour palette; HUD / dot colours from the theme prefs.
- [ ] Dot occlusion behind geometry.
- [ ] Edit-mode undo keeps modifiers (Blender limit): cancel with Esc in the modal or X.
- [ ] Sync group params when a bevel modifier is edited in Properties.

## Task 4 (2026-12-06, `Tasks/DNMTools 4.txt`): Bool + Manage Utilities v2
Agreed spec (grill 2026-12-06):
### Bool (multi-object)
- [x] Difference / Union / Intersect / Slice / Panel. Default: selected cut the active;
  **Alt**: the active cuts every selected; **Shift**: through a proxy. Alt+Shift combine.
- [x] Cutter: display by one prefs setting "utility display" (Wire / Bounds / Hidden ...),
  prefix U_ / D_ / I_ / P_ (Slice keeps D_ so R rename stays consistent), parent to the host keeping transform; collection untouched.
  With Alt (several hosts) no parenting.
- [x] Slice: Difference on the host + a copy of the host with Intersect.
- [x] Panel: inside the cutter the host surface goes in (subtract) or out (add) by a depth,
  the floor follows the surface. Geometry Nodes modifier on the host with the cutter as input
  (a separate cutter object reading the host would be a dependency cycle).
- [x] Proxy: linked duplicate of the cutter is used by the Boolean, child of the original;
  the original is a child of the host. Alt+Shift: one proxy per host, original unparented.
  Proxy display follows the same prefs setting.
- [x] Redo panel (F9 / last operator) of every Bool operator: **Print Offset** checkbox
  (adds `print-offset` Solidify to the cutter / proxy). In Manage Utilities: P toggles print
  offset, U makes the proxy mesh unique. 
### Viewport (each as a prefs dropdown for testing, performance first)
- [x] Highlight the geometry made by the modifier: host faces lying on the cutter surface (BVH, once).
- [x] Fade by true distance to the surface (per point / per fragment variants).
- [x] Silhouette fill patterns: hatch 45 deg / grid / dots, screen space in the fragment shader.
- Prefs: Fade Method (Field per pixel / Vertex), Fill Pattern (Solid / Hatch / Cross / Dots / Grid,
  F cycles), Highlight (Auto / Contact / Diff / None, H cycles). Shaders in DaSerbia
  `dnmt_draw/patterns.py` (0.0.25). Timing on 84k tris: field 12 ms, contact 34 ms, diff 0.8 s
  (re-evaluates the host: Exact booleans are the cost; Auto uses Contact for booleans).
- Field fade is per pixel for faces; wire keeps per-vertex weights read from the same field.
- GPU checks run headless only on 5.2+ (`gpu.init()`); 5.1 skips them.
### Manage Utilities menu
- [x] Blender's modifier icons: SVG from Blender sources -> PNG atlas in the add-on, tinted by theme.
- [x] Nerd Font (bundled) for the rest of the HUD glyphs; several glyph sets selectable in prefs.
- [x] Row = a modifier that references an object, in stack order (no objectless modifiers).
- [x] Tree: path root -> current level + all items of the level, other branches folded.
  Tab enters the item's own utilities, Shift+Tab goes up, unlimited depth; wheel on the level.
- [x] Rename inline in the row (cursor), prefix rule kept.
- [x] X: remove the modifier; a cutter no longer used anywhere becomes a normal object
  (Textured, shown, no prefix, unparented keeping transform); a proxy is deleted.
- [x] Shift+X: delete the whole subtree (object, its utilities not used elsewhere, every
  modifier in the scene pointing at them, orphan meshes); ordinary children reparented
  keeping transform. Warning with the list first, Shift+X / Enter confirms, Esc cancels.
- Assets: `tools/build_hud_assets.py` (needs ImageMagick + fontTools) -> `assets/`
  (modifier_icons.bin/.json atlas 32 px, dnmt_symbols.ttf 5 KB subset, Nerd Fonts MIT licence).
- Shift+X: modifiers where the object is optional (Mirror, Array, Simple Deform, Displace, Cast,
  Wave, Normal Edit, Screw, UV Project) only get the pointer cleared; others are removed.
- Old vector icons (`utility_icons.py`) removed.

## Task 5 (2026-12-06, `Tasks/DNMTools 5.txt`)
- [x] Panel inward: rebuilt as a separate node pass `DNMT Panel Shell` (closed slab: surface + even
  offset copy + walls on open boundaries) -> host - (cutter & slab) / host + (cutter & slab).
  Root cause of "works on some objects": GN Mesh Boolean defaults to the Float solver in 5.2
  (coplanar faces break) -> Exact everywhere. Depth in world units. Old files upgrade in place
  (`dnmt_version` on the group). Open meshes: raise works, inward needs a closed host (put the
  panel after Mirror); flipped normals swap in / out.
- [x] Proxy = one-point mesh + GN `DNMT Instance` (idea of normalMagic "Instance Object":
  Object Info, Original space, replace). U bakes the geometry into the proxy (editable copy).
- [x] Text cutters (and curves) always go through a proxy; the text becomes Bounds, child of the host.
- [x] Toggle Utils: hides every nested utility; shows only the selected objects' direct ones;
  Shift shows all levels.
- [x] Manage Utilities: the confirmed utility becomes the active object.
- [x] Booleans / panels: contact highlight only (cutter hidden; silhouette when nothing touches);
  other modifiers: silhouette only (Diff removed). Host preview cached per host.
- [x] Lattice preview visible: the draw handler raised on non-contiguous index arrays (fixed in dnmt_draw 0.0.26); silhouette + points, Wire = full grid.
- [x] Hints in columns, keys in their own colour.
- [x] Material Design glyphs by default.
- [x] HUD font choice (bundled compact fonts, Latin + Cyrillic subsets) + text size.
- Fonts: Blender / Inter Tight / Roboto Condensed / IBM Plex Sans Condensed / Barlow Semi Condensed /
  JetBrains Mono (`assets/hud_*.ttf`, 27-45 KB each, Medium, OFL in `assets/LICENSE-hud-fonts-OFL.txt`).
  Sizes, line spacing and the key colour are in Theme > HUD Text.

## Task 6 (2026-12-06, `Tasks/DNMTools 6.txt` + Debug.blend)
- [x] Panel kinks (Debug.blend): the even-thickness factor reached 5x on boolean geometry (spikes)
  -> capped at 2x; the slab's base sat exactly on the host surface (coplanar faces) -> it now
  reaches 25% of the depth into the host; the slab's weld merged coincident-but-separate
  vertices of boolean/mirror output -> welds only along open edges. Panel v4.
- [x] Panel solver on the modifier (menu Exact / Float / Manifold, one branch per solver, lazy);
  prefs Default Solver = Manifold for booleans and panels (Exact where Manifold is missing).
  Blender 5.1: menu values are not settable from Python -> the group default (Exact).
- [x] Detach Utilities (N-panel toggle): cutters (and everything parented under a chosen object)
  get their pointer cleared in every modifier using them; a chosen host's object-using utility
  modifiers are removed with a snapshot (`libs/modifier_state.py`) and rebuilt exactly on Attach
  (values, GN inputs, place in the stack, pinned modifiers respected). Measured on Debug.blend:
  moving a cutter 4.8 s -> 0 re-evaluations, moving the host 5.7 s -> 0.19 s. Why not show_viewport:
  a disabled modifier, a Boolean without object and Object Info (Relative) keep the dependency.
- [x] Panel no longer reads its own transform (Self Object re-evaluated the stack on every host
  move): depth stored in object units, converted from world units on creation. Panel v5.
- [x] Light Move (N-panel toggle): applied copy stands in, original + children hidden; again:
  original takes the copy's place.
- [x] Prefs compact: sections Utilities / Preview / HUD, two columns, one line per setting; theme
  entries one line each (name + field), two columns.
- [x] Contact highlight uses the theme preview colours (Wire / Faces) and the fill pattern (F).
- [x] Alt+wheel in Manage Utilities walks every level of the tree depth first (levels open by themselves).
- [x] HUD background: rounded panel behind header / hints / rows, Theme > HUD Text > Background
  (alpha = opacity, 0 = off).
- [x] `libs/added_geometry.py`: which faces each modifier made. Temporary GN markers before /
  after every asked modifier (face tag + true normal before; after: no tag or normal turned > 2 deg
  -> flag), one evaluation per object, markers and their node groups removed, pinned modifiers
  unpinned meanwhile. Right for booleans (walls, not the neighbours), panels, bevel strips, text
  cuts; Mirror only where normals flip. GN modifiers that rebuild the mesh (normalMagic Surface
  Insert, Remove Custom Normals) lose the tags -> no answer for them / earlier ones.
- [x] Highlight "Added Faces" (default) in Manage Utilities for booleans, panels, bevels; falls back
  to Contact when no answer or > 60 % of the faces. Debug.blend host: 0.85 s once per object.
- [x] Bevel dots placement (Bevels panel): On Geometry / Beside Object (one dot per bevel, column
  right of the object's screen box). Hover fills the faces the bevel made (added_geometry, run by a
  timer - not allowed while drawing - cached by the stack's signature, not by depsgraph updates:
  the analysis itself updates the depsgraph).
- [x] Blink of the mirrored side (`libs/hud/flash.py`: two blinks fading out in 0.8 s) after
  Mirror by Axis (faces of the evaluated mesh on the mirrored side of the mirror plane: bisect keeps
  +, Flip keeps -; mirror object respected; none when Shift removes an axis) and after Symmetrize.
- [x] Weak spots fixed: Light Move copy deleted by hand left the original hidden (now recovered on the
  next Light Move); repeating a boolean with the same cutter duplicated the modifier (skipped);
  flat text (no Extrude) warned about.
- [ ] Weak spots left (review 2026-12-06):
  - Detach: modifiers added to a detached host shift the stored indices (restore may land one off);
    a detached host shows no rows in Manage Utilities (its links are gone) - no hint yet.
  - Panel depth is stored in object units: rescaling the host later changes the depth.
  - Panel inward needs a closed host; flipped normals swap in / out.
  - Added Faces: GN modifiers that rebuild the mesh (normalMagic Surface Insert, Remove Custom Normals)
    drop the tags -> contact / silhouette for them and for modifiers before them; Array copies are not caught;
    the first highlight of a heavy object blocks ~1 s without feedback.
  - utility_tree.users() and modifier_objects() reflect over RNA for every object x modifier: slow in very
    big scenes (X / Shift+X, Detach).
  - Panel solver menu cannot be set from Python on Blender 5.1 (group default Exact).
- [x] Old panel node groups are rebuilt when a file is loaded (and for the open file when the add-on
  is enabled), not only when a new panel is made.

## Task 7 (2026-12-06, pasted)
- [x] V / F / H out of the Manage Utilities modal (preview mode, fill, highlight: prefs only).
- [x] Prefs Highlight Offset (% of the object's size) lifts utility and bevel highlights (z-fighting).
- [x] Mirror blink: vertices only (dots), not faces.
- [x] Bevel modal: Enter / Space after typing a value apply the bevel (no extra press).
- [x] Prefs "New Bevel": width type (Offset by default), exact width, segments, profile, harden /
  clamp / loop slide; "Remember Last Used" (off) brings back the old last-used behaviour.
- [x] Bevel removal like the rest of Blender: X in the modal takes the bevel off the selected edges
  (Edit Mode) or off this object (Object Mode); the panel's Delete removes from the selected
  objects (Shift: every object).
- [x] U in the bevel modal: the objects in scope get their own bevel (same edges, weights, settings),
  the others stay on the shared one ("linked").
- [x] Vertex bevels: vertex select mode -> bevel on the POINT domain, modifier Affect Vertices +
  Vertex Weight; membership, removal, make unique, select, dots (one per connected group) and the
  highlight (strokes along the vertices' edges) work for both domains.
- [x] One HUD look: the bevel HUD (dnmt_draw.hud) takes background, title / key / text / active colours,
  sizes and the HUD font from Theme > HUD Text (`theme.sync_hud_style`, dnmt_draw 0.0.27
  `style.HUD_FONT_ID`); the utilities HUD takes the bevel HUD's active-row bar, separators, padding and
  corner. Default sizes 16 / 14 / 12.

## Versions (from 0.8.0, 2026-12-06)
MAJOR.MINOR.PATCH. PATCH: every commit (fixes, small additions). MINOR: a set of user-visible
changes or anything that changes behaviour / files (0.8.0: folder structure, booleans + utilities v2,
detach, bevel removal semantics, panel v5). MAJOR 1.0.0: the first version handed to users as stable;
after it MAJOR only for breaking changes. While 0.x, MINOR may break things.

## Split proposal (logical blocks, possible separate add-ons)
Shared by all: `libs/` (dnmt_draw, hud, main_tools, modifier_state, added_geometry) - vendored into each
add-on by a sync script, as dnmt_draw already is (Blender add-ons cannot share a module safely).
1. DNMT Modeling (non-destructive, Object Mode): DNMT Boolean (Difference / Union / Intersect / Slice /
   Panel, proxies, text), Manage Utilities, Toggle Utils, Detach / Light Move, Mirror by Axis, Bevels
   (edges / vertices; assigned in Edit Mode but they are modifiers and use the same HUD / highlight),
   Print Offset. Folders: modules/utilities, modules/mods, dev Mirror by Axis.
2. DNMT Mesh (Edit Mode tools): Align, Symmetrize, Smart Edge, Custom Bridge, Set Length. Folder: modules/mesh
   (+ Set Length from dev).
3. DNMT Bake: _low / _high rename, bake group select, Bake Groups browser. Folder: modules/naming.
4. View (small, can stay in Modeling): Focus + frame, pie menu. Folders: modules/view, ui.
Optional 5. DNMT Print: Print Offset alone (Solidify clearance for printed fits), if printing users
should not get the modeling tools.

## Task 7 (2026-12-16, `Tasks/archive/2026-12-16/nodes.blend`): node modifiers
- [x] 0.8.1 `DNMT Attach` (collection + 8 objects), `DNMT Instance` (shared with the proxies),
  `DNMT Radial Array`. Source of truth: `assets/dnmt_nodes.blend`, edited by hand;
  `modules/utilities/nodes.py` appends from it. One object of a multi-object modifier can be
  removed in Manage Utilities without losing the others.
- [x] 0.8.2 Radial Array: Array Other Object (modifier on the host); a center that would make a
  dependency cycle is replaced by an Empty at its origin (`nodes.free_centers`) on Attach / Boolean.
- [ ] Distribute + Proximity: only reviewed, proposals in the task's RESULT.md.

## Task 8 (2026-12-17, pasted): 0.9.0 - selection-driven node tools, UI
- [x] Object menu: DNMT Nodes and DNMT Boolean removed (N-panel, pie, Add Modifier stay).
- [x] Radial Array by selection: one - around itself; more - every selected around the active;
  a utility of the active gets the Empty center at once; F9 Copies Join Active (modifier on the active).
- [x] Attach in the boolean menu / buttons (a light union).
- [x] Instance: the active is the original, every selected gets it (was: the other way round).
- [x] Instance to Original: mesh + modifiers in place + copies of the original's own utilities.
- [x] N-panel Booleans / Nodes; pie: bottom box of buttons, Radial Array right-up.
  The user will say later how the bottom box should be formed.
- [x] An object deleted by hand while a modifier still holds it: not listed / not a utility
  (was an error on select).
- [x] 0.9.1 Empty centers replaced by drivers - dropped in 0.9.2 (drivers lag, the file must work without the add-on).
- [x] 0.9.2 (grill 2026-12-17) Two nodes: DNMT Radial Array (the object copies itself) and DNMT Radial Cutter
  (on the host, copies another object: Join / Difference / Union / Intersect + Solver); shared core
  DNMT Radial Copies, menu-driven DNMT Mesh Boolean. A part arrayed around the host it cuts /
  attaches is converted to a Radial Cutter automatically (report says so), X in Manage Utilities
  converts back. Slice / Panel refused for now (later: Slice = Difference + a host copy with
  Intersect, Panel = the panel node with the copies as input). No migration of 0.8.2 - 0.9.1 test files.

## Task 9 (2026-12-17, grill): DNMT Distribute — done in 0.9.6
Replaces the user's "Distribute + Proximity Size" for new work (the old node is left alone).
- Purpose: cutters and decor equally. Realize toggle (mesh for booleans / instances). Copies below
  Cull Below (default 1% of Max Size) are removed before Realize.
- Grid: Square / Diagonal / Hexagonal as one grid (type = row step + row shift). Fill: Count
  (X / Y Count) or Size (width / height, count computed). One row per step on each axis, hex too.
  Centered on the pivot with a copy always at the pivot (even count: extra row to +X / +Y);
  Anchor: Corner keeps the old placement.
- Shape: Flat / Cylinder (the flat grid wrapped around an axis, any grid type) / Disc (rings,
  equal spacing). Around the circle no seam: count rounded, step adjusted. Cylinder axis: local
  X / Y / Z or an axis object (warn: the host it cuts = cycle). Own axis block, not shared with
  the radial nodes.
- Falloff: None / Axis (local axis, Start / End in metres: 0 at Start, Max Size at End) /
  Object (edge of Proximity Object: 0 outside and on the edge, growing inside to Max Size over
  Fade; closed mesh or curve) + Invert. Min / Max Size, Freeze Z kept. Proximity Object = the
  host it cuts: warn (cycle).
- Structure: subgroups Grid -> Shape -> Falloff -> Place; Merge by Distance as in the other
  nodes (no "Megre", one Distance).
- Add-on: Nodes -> Distribute; modifier on the active, the other selected object becomes the
  Proximity Object (utility, wire).

## Task 10 (2026-12-17): Radial Array Bisect (0.9.5)
- Count default 3 (Radial Array, Radial Cutter).
- Bisect panel (Bisect, Wedge Rotation) in Radial Array and Radial Cutter: only the wedge of one
  step (360 / Count, or the arc step) around the axis is kept, the copies close the circle, the
  seams are welded with Merge's Distance (in the Cutter before Join / Boolean). Count 1: no cut.
- Internal groups: DNMT Radial Step (angle between copies), DNMT Radial Wedge (Exact Intersect,
  Hole Tolerant, with an N-gon prism whose own faces are marked and deleted - works on open
  meshes too; triangle fill would split the faces). Copies now takes Count + Step.
- F9 of Radial Array: Bisect. Conversion Array <-> Cutter keeps Bisect and Wedge Rotation.

### Task 9 as built (0.9.6)
- Groups: DNMT Distribute + internal Layout (columns / rows / steps) -> Grid (points, column / row
  attributes) -> Shape (flat / cylinder / disc, copy rotation) -> Falloff (size, cull).
- Spacing = between neighbours in a row; Diagonal: rows Spacing / 2 apart, Hexagonal 0.866 x Spacing,
  both shift every other row half a step. Disc: rings Row Step apart, round(2 pi r / Spacing) copies
  per ring, odd rings shifted; Fill Size: Width is the diameter.
- Axis turns the whole shape (normal of flat / disc, axis of the cylinder), then Axis Object's
  location and rotation. Copies on a cylinder face out (their Z = radial).
- Object falloff: inside = the surface normal at the nearest point faces away; a curve is filled and
  extruded to a tall prism. No object (or X in Manage Utilities): full size.
- Operator: Proximity Object refused (warning) when it is made with the active object (cycle).

## 0.9.7 (2026-12-17): Bisect around another object
- Bug: the wedge always pointed at local +X from the pivot; an object on the other side of its
  Center Object got an empty result. DNMT Radial Wedge has a Toward input now: the wedge points from
  the pivot to the object's origin (Radial Cutter: the copied object's origin), +X only when the
  origin is at the pivot. Checked on 5.0.1, 5.1, 5.2.
- Known: an object not symmetric about the wedge's middle leaves open seams (the cut at one side
  of the wedge differs from the cut at the other). Option to discuss: a mirrored half wedge.

## 0.9.8 (2026-12-17): Mirror Wedge (kaleidoscope), on by default
- Bisect panel: Mirror Wedge. Half of the wedge (from its middle, Wedge Rotation) is cut, mirrored
  over the middle plane (Set Position offset -2 (p - pivot)·n n, Flip Faces) and joined; the seams
  then always meet. Off: the whole wedge as in 0.9.5. Kept on conversion Array <-> Cutter.
- Known: input with touching volumes (Array with copies face to face) can still leave open edges
  after the Exact intersect.

## 0.9.9 (2026-12-17): Update DNMT Nodes
- A file keeps its own copy of the DNMT groups (hand edits survive), so a new add-on version did not
  reach old projects. N-panel > Nodes > Update DNMT Nodes: the public groups are appended anew,
  modifiers are switched through RNA (so 5.0 / 5.1 create the new inputs), settings restored by input
  name, the old groups and their old inner groups removed.

## 0.9.10 (2026-12-17): Bisect speed
- The wedge prism was open at the bottom (Extrude Mesh leaves no bottom face): only Exact (Hole
  Tolerant) could use it. Now closed (flipped fill + extrude, welded), and the cut runs with the
  Manifold solver; Exact is evaluated only when Manifold gives nothing for a non-empty input (open
  or non-manifold mesh). Test object (bevel + subsurf, 6 copies): 42 ms -> 5 ms.

## 0.9.11 (2026-12-17): Distribute cylinder orientation
- Bug: DNMT Distribute Shape stored the copy rotation after Set Position, so the cylinder angle was
  read from the moved point (R cos θ instead of the grid X): copies turned in a jumble. Stored
  before the move now; copies face out (Z from the axis, X along the circle). Test added.

## 0.9.12 (2026-12-17): Distribute Spacing Y
- Spacing Y: rows apart (Disc: rings apart), for long shapes; 0 = Spacing (old modifiers unchanged
  after Update DNMT Nodes). Type keeps its row factor (Diagonal 0.5, Hexagonal 0.866 x Spacing Y).

## 0.9.13 (2026-12-18): Keep Visible, Radial Cutter highlight, pie (BACKLOG 4, 6)
- Keep Visible: object custom property `dnmt_keep_visible` (`main_tools.keeps_visible`); unset =
  Textured / Solid on, Wire / Bounds off. Toggle Utils and Manage Utilities (LMB / Esc) skip kept
  ones; Toggle Utils hides when any non-kept utility is visible. K in Manage Utilities (row flag
  "keep", plain ● until the symbol font gets a glyph), `object.dnmt_keep_visible` for the
  selection (N-panel, pie box).
- Highlight: Radial Cutter rows use Added Faces like booleans; Join has no share limit (its copies
  are the result). Attach / Instance / Distribute stay silhouettes (whole objects, nothing cut).
- Pie: bottom box laid out in three columns (Booleans | Nodes | Utilities), left-up = Bake Group
  Select (the Boolean menu went: its buttons are in the box), left-down empty.

## 0.9.14 (2026-12-18): hide fully, empties hidden, left-hand keys
- Hiding a utility (Toggle Utils, Manage Utilities, Utility Display = Hidden) turns off the eye,
  the monitor (`hide_viewport`) and render; modifiers still read it (checked: Boolean, Radial
  Cutter, Mirror object, file reopened; 5.1 / 5.2). Showing turns eye + monitor on; render only for
  Textured / Solid objects (wire / bounds cutters and empties stay out of renders).
- Keep Visible is off by default for empties (mirror / radial centers hide).
- Manage Utilities keys under the left hand (up to H / Y / N), hints ordered by use:
  Wheel, Tab, Shift+Tab, LMB, Esc, X, E keep visible, R, T, Alt+Wheel, Shift+X, C print offset
  (was P), D make unique (was U). K is gone (E).

## 0.9.15 (2026-12-18): no Tab in Manage Utilities
- Tab / Shift+Tab removed (Alt+wheel walks every level); Tab is swallowed so it does not enter
  Edit Mode. README key table updated (E, C / D; V / F / H were long gone).
- Highlight lag measured (8k tris, 5 Exact booleans + bevel): per row 1 ms (Added) / 4 ms
  (Contact); the cost is `added_geometry.analyse` once per host and after every change: markers
  -> full stack evaluation (98 ms), markers removed -> the host evaluates again (90 ms). With
  normalMagic Repair Boolean Normals at the end: 240 + 191 ms. Contact faces are not the cause.

## 0.9.16 (2026-12-18): faster highlight, flash
- `added_geometry.analyse` puts the markers on a temporary copy with its own mesh (a shared mesh
  made Blender evaluate the object too): the object is not evaluated again afterwards. Same test:
  98 + 90 ms -> 98 ms; with normalMagic 244 + 191 ms -> 244 ms.
- Manage Utilities: until the analysis is done the row shows contact faces (ms); Added Faces is
  computed once the wheel rests 0.3 s (`ANALYSE_DELAY`), then replaces them. After X / C the
  same (no freeze right after the edit).
- Row change: a flash (second, brighter pass) easing out over 0.35 s to the normal look, instead
  of fading in from dim (`FLASH_SECONDS`, `FLASH_STRENGTH`).

## Task 11 (2026-12-20, grill): Surface Insert + Support Boolean (0.9.24)
Own light version of normalMagic Surface Insert for a Subdivision pipeline (non-destructive
geometry; normals / shading / materials / UVs are not touched), plus an experimental boolean
with support loops. Decisions:
- **DNMT Surface Insert** - the insert is a patch with an open edge (no corner case).
  - Loops (int, 1): the edge + N rings lie on the surface = support loops. Blend Loops (0):
    rings after them go to the insert's own shape, Linear / Smooth.
  - Direction: Insert Axis (local -Z of the insert object) or Insert Normal; rays both ways,
    the nearer hit; Ray Length.
  - Inner Part: Follow Surface (height above the plane of the edge laid along the surface normal:
    bends with a cylinder) or As Modeled. Height Offset lifts the part off the surface.
  - Cut: the insert laid on the surface, thickened by Cut Depth both ways = closed cutter;
    Difference (Index Boolean: Manifold, an open surface falls back to Exact); cutter faces
    deleted; the cut points snapped to the nearest edge point of the insert, welded -> no
    T-junctions, no cracks under Subdivision (host edges that crossed the insert edge move to
    its points: no change on a flat surface). N-gons stay; Triangulate (off) for the seam N-gons.
  - An island whose rings miss the surface (or with no open edge) is skipped + node warning.
  - 5 slots + Collection like Attach (Attach 8 -> 5; Update DNMT Nodes moves objects of the old
    slots 6-8 into a second Attach).
  - Speed (5.2, host 5.8k verts, patch 24 x 24): normalMagic 51.6 ms, ours 14.5 ms.
- **DNMT Support Boolean** (experimental) - closed cutters, Difference / Union / Intersect.
  Loops (2) per side at Width x i / Loops. Host side: imprint of the cutter grown evenly by the
  distance; cutter side: imprint of the host shrunk (Union: grown). Imprint = Difference +
  Intersect with the knife, knife faces deleted, halves welded (DNMT Imprint). Works on corners.
  1 + 2 x 2 x Loops booleans (Manifold): 82 ms on a 5.8k host.
- Groups live in assets/dnmt_nodes.blend (first build: tools/build_nodes.py, then hand edits);
  internal: DNMT Insert Objects, DNMT Index Boolean, DNMT Even Offset, DNMT Imprint.
- Operator: DNMT Nodes > Surface Insert / Support Boolean (selected -> active), utilities like
  Attach (wire, parented; New Modifier / Make Utilities in F9); solver from prefs.

## 0.9.25 (2026-12-20): Surface Insert straight along the insert axis
- The inner part was laid along the surface's smooth normal: on a low-poly host those fan out
  from the pivot -> the insert was skewed. Now everything (inner part and cutter) goes along the
  projection axis (local -Z, or the point's own normal in Insert Normal); surface normals are
  not read at all.
- As Modeled: the shape inside the loops is the insert's own, the island is only moved along
  the axis by the mean height of its edge above the surface (no need to sink the object).

## 0.9.26 (2026-12-20): Surface Insert keeps the surface's own points
- Was: the points where the surface's edges cross the insert's edge were snapped to the nearest
  edge point of the insert -> with an insert coarser than the surface, the surface around it was
  pulled in. Now they stay: the faces of the insert on its open edge are rebuilt with them
  (a curve per face in its plane -> Fill Curve N-gons -> points put back in 3D), no T-junctions.
  The surface outside the insert is untouched. Same topology as normalMagic (6301 points on the
  benchmark), still 14 ms vs 42 ms.
- Snap Distance (Seam, 0): cut points closer than this to an edge point of the insert are welded
  to it (the old behaviour, for thin slivers only).
- Fix: "open edge" is now compared on the edges, then carried to points / faces (before, the
  face count was averaged first - worked for points by int rounding only).

## 0.9.27 (2026-12-20): Manage Utilities over several hosts; bevel HUD in the new look
- Manage Utilities with several objects selected: every one with utilities is a host (active
  first, then by name; an object that is a utility of another selected host stays in its tree).
  Hosts go one under the other with a wider gap (`gap` rows of screen_overlay); the wheel on the
  top level runs past the last row into the next host, Alt+wheel walks every host's tree; header
  = the current utility's host. A host left without utilities drops out, the modal goes on.
  Esc gives the whole selection back.
- Bevel modal HUD: the data stays in dnmt_draw.hud (shared copy), drawn by libs/hud/panel_hud in
  the list-HUD look (big header, tags, shortcut grid, parameters with a value column).
- HUD defaults: sizes 32 / 16 / 11, line spacing 1.1, white active row (HUD style 3, reset once),
  JetBrains Mono, N-panel tab DNMT, solid fill, no distance fade, highlight offset 0.05 %.

## 0.9.28 (2026-12-25): settings kept, D on a proxy keeps the stack, Instance of one object
- `core/settings_file.py`: every change of the preferences is written (1 s later, and on disable) to
  `dnmtools_settings.json` in Blender's config folder; fresh preferences (add-on enabled again) are
  filled from it. Blender's own stored values win. Only values that were set are stored. Not used with
  --factory-startup / in background (tests set DNMTOOLS_SETTINGS). Reset All Settings in the prefs.
- D in Manage Utilities on a proxy = Instance to Original: own base mesh, copied modifiers, copies of
  the utilities parented under the original (tagged `dnmt_proxy_part`: X on the proxy deletes them
  too). Text / curve originals are still baked (a mesh object cannot hold them).
- Instance with one object selected: a new object (one-point mesh + DNMT Instance) in its place, then
  Blender's Move starts (from invoke only, F9 does not move again).
- Known, older: manage_smoke on 5.2 crashes while Blender exits, after all checks passed (same on 0.9.27).

## 0.9.29 (2026-12-25): crash of manage_smoke on exit
- Cause: Python still held GPU objects (the pattern shader / 1x1x1 texture of dnmt_draw.patterns, the
  test's own previews) when `sys.exit` ended Blender -> segfault in Py_Exit. A normal quit with the
  add-on enabled did not crash. Fixed: `libs.release_gpu()` on unregister (patterns, icon atlas, HUD shader);
  the test drops its objects.
- `tools/verify.sh` checks the exit code (the crash went unnoticed: "0 failed" was printed before it)
  and runs four Blenders at a time (5 s for everything).

## 0.9.30 (2026-12-25): fill patterns removed from the add-on
- They do not look good: the Fill Pattern setting is gone, previews are always a plain translucent fill.
- The work is kept in the shared `dnmt_draw/patterns.py` (its shader also does the Field fade) with its
  GPU test. To bring them back: pass `pattern=` ("HATCH", "CROSS", "DOTS", "GRID") to `MeshPreview.draw`;
  the setting and its use in the modal are in the 0.9.29 commit (8ba9d1b).

## 0.9.31 (2026-12-25): Make Instance Real
- "Instance to Original" renamed (same operator id) and moved right under Radial / Distribute / Instance.
- Fixed: with a text / curve original it left a single point; now the final geometry becomes the mesh.
  An original without geometry (empty) changes nothing and gives a warning.

## 0.9.32 (2026-12-25): Edit Stack
- `modules/mods/stack_edit.py`, node group DNMT Edge Marks (tools/build_nodes.py), `tests/stack_smoke.py`.
- Edit Mesh Here / Restore Modifiers: the backup is a data-only copy of the object in `obj["dnmt_stack_backup"]`.
- Marks are stored per cutter (8 slots) in its space; the seam is found from the faces: the cutter's surface on one side only.
- Limits: a rim marked by hand is lost when the cutter's depth changes (use the seam); a Boolean with a
  Collection has no seam tool; where a cutter's face lies exactly in the object's face there is no seam edge to find.

## 0.9.33 (2026-12-25): Pick Edges crash, Edit Mesh in the modifier list
- Crash: Mesh to Curve to Mesh nodes (Circle/Slot, Distribute) leave the built-in `.select_edge` on the POINT
  domain; writing the edge selection of such a mesh segfaults Blender 5.1 / 5.2. `stage_mesh` drops built-in
  selection / hide flags (`_clean_flags`).
- Edit Mesh keeps the baked modifiers in the list, switched off, with an "Edit Mesh" pass-through node after
  them: the data format of the Modifier List add-on (`edit_mesh_data_<n>`, input Index). Objects edited with
  0.9.32 can still be restored.

## 0.9.35 (2026-12-25): no separate Edit Stack
- The Edit Stack panel with its own modifier list is gone: the tools follow the active modifier of the normal
  list. A header-less panel above it (Properties > Modifiers, also over Modifier List), Add Modifier, and
  while picking edges the N-panel and the right-click menu.

## 0.9.36 (2026-12-25): Edit Mesh in the right-click menu, Develop panel
- Edit Mesh / Restore Modifiers: right click on a modifier (`UI_MT_button_context_menu`), in Blender's stack and
  in the Modifier List add-on (preference `modifier_list_menu` turns the latter off), and Add Modifier.
- The button row above the modifiers (0.9.35) is gone.
- N-panel > Develop: Pick Edges, Seam Bevel, Support Boolean (out of Nodes and the pie) and the old Testing panel.

## 0.9.37 (2026-12-25): standalone Edit Mesh
- Edit Mesh is also a separate add-on now (`../DNMT Edit Mesh`, same format). While it is on, DNMTools hides its
  own Edit Mesh menu items. A fix in one of them belongs in the other too.

## 0.9.38 (2026-12-25): Edit Mesh is gone from here
- Edit Mesh / Restore Modifiers live only in the separate DNMT Edit Mesh add-on (same data, it restores objects
  frozen here since 0.9.33). DNMTools only recognises the marker: no bevel goes among baked modifiers.

## 0.9.39 (2026-12-25): bake and mesh tools separated
- `parts/bake` and `parts/mesh`: future add-ons with their own panels and scene settings (`scene.dnmt_bake`,
  `scene.dnmt_mesh`; values of older files are taken over). Operator names are unchanged, so shortcuts stay.
- DNMTools = Object Mode work: utilities, booleans, nodes, bevels, print offset, focus. It imports nothing from the
  parts and runs without them; `tests/parts_smoke.py` checks that and builds both as stand-alone add-ons.
- `dev/` is gone: Mirror Object -> `modules/utilities/mirror.py`, the mesh test operators -> `parts/mesh/dev`.
- The theme entry Translucent LP Opacity is now a setting in the Bake panel.
- Moving a part to its own repository: `tools/build_part.py <part> <folder>`, then delete `parts/<part>`.

## 0.9.40 (2026-12-26): Update Add-on
- N-panel > Develop: Update DNMT Nodes (out of Nodes) and the new Update Add-on (`core/updater.py`): `git pull --ff-only`
  in the folder behind the link, then disable / enable with fresh modules from a timer. Preferences stay.
- No git, no clone or a failed pull: the message says so, the code on disk is still reloaded.

## 0.9.41 (2026-12-26): Auto Light Move
- Preference `auto_light_move` (N-panel, pie, preferences; off by default). `modules/utilities/auto_move.py`: G / R / S in
  the Object Mode keymap start a macro prepare -> transform -> finish, one undo step. Not available -> the normal transform.
- Hosts (booleans / nodes with objects) move as a light copy, utilities are detached from booleans and nodes.
- Blender ends a cancelled macro without its last step: the state is in the file, a timer and undo / redo / load finish it.
- Limits: gizmo and mouse drags start Blender's transform directly; utilities used through a collection are not detached;
  a host whose result has instances moves as usual.
- Light Move copies are now put into the local view (Focus) of their object.

## 0.9.42 (2026-12-26): Visual
- N-panel > Visual (`modules/visual`). `silhouette.py`: per viewport, every shading setting is remembered and put back;
  written to the screens on save, so a file saved in the mode can leave it. Disabling the add-on leaves the mode.
- The header button sits between Overlays and X-Ray: Blender's header has no hook there, `_toggle_xray_operator` of
  `bl_ui.space_view3d` is wrapped (missing in a later Blender: the button goes to the end of the header).
- `nonmanifold.py`: evaluated meshes, edges without exactly two faces; cached per object until its geometry changes.
  Glow = distance field in a framebuffer (depth = distance). No GPUOffScreen: creating one in a draw callback breaks that frame.
- Limits: instances (nodes, collections) are not checked.

## 0.9.43 (2026-12-26): Non-Manifold Edges by depth
- Only edges seen directly, with their glow: open edges sunk into other geometry are normal for low poly. Each edge pixel
  is tested against the viewport's depth at the edge itself, then jump flooding spreads the distance to the seen ones.
- The depth goes through `read_depth` (Blender gives no texture of it): about 5 ms a frame at 1574x924 on an RTX 4060,
  16 ms on Intel Iris Xe. Depth precision is the limit: 1 cm deep is told apart at 17 m with Clip Start 0.01, not at 45 m.

## 0.9.44 (2026-12-26): Non-Manifold Edges outside or sunk, by geometry
- The depth test of 0.9.43 flickered at grazing angles; gone, with its `read_depth`. `modules/visual/exposure.py` decides once:
  rays from points along an edge; mostly leaving another connected part from behind = sunk, hardly any getting away = closed in.
  Partly sunk edges are cut where they come out. The result is drawn from every side, without depth.
- Runs in a timer, 12 ms slices, 0.15 s after the last change; the last answer stays on screen. Kept by what is visible.
  A million faces: about one second once per geometry change, that part is not sliced.
- Relies on normals: a part with flipped normals can count what stands on it as sunk. An edge lying exactly in a
  surface is sunk if that part is closed.

## 0.9.45 (2026-12-26): Loop Curve
- `parts/mesh`: `loop_curve_core.py` (loops, cubic spline, joints; numpy only, world space), `loop_curve_snap.py` (the magnet's
  targets), `loop_curve.py` (modal and drawing). In Mesh > Develop until it is tried on real models.
- G2 has one more free knot in the end span: direction and curvature at once without giving up a point.
- A joint takes the edge across the vertex, else the straightest one; none on a border or where the mesh turns away.
- Shared points move the same point of every loop by the same distance; the handles are those of the middle loop.
- Limits: ends of loops do not move; several objects at once and X Mirror are not supported; loops may not cross.

## 0.9.46 (2026-12-26): Loop Curve - two joints
- One joint for the starts and one for the ends, the same for all loops, with shared points or not. `line_up` gives the
  loops one direction, so a side means the same for each of them.

## 0.9.47 (2026-12-26): Loop Curve - corners are rounded off inwards
- The control points used to start on the loop itself: a curve through the corner that leaves along both sides can only
  bulge out. Now the base is the way between the ends led by the joints alone, never past the corner; points are offsets
  from it, so switching a joint reshapes the curve under them. One point at the start.
- A loop that turns by 150 degrees or more keeps some of its own points in the base, or half a ring would collapse.

## 0.9.48 (2026-12-26): Loop Curve - follows the shape of the loop
- The shape comes from the loop, not from the joints. `place_knots`: a point at the farthest place from the straight line
  between two points, while it is farther than 4% of the length (all loops together, the points are shared).
- `Loop.fit`: at a corner the points of a B-spline with the loop as control polygon (inside its hull, nothing sticks out);
  on an arc (the turn is spread over several vertices) the points are on the loop. Free keeps the bend of the fit at the end.
- Before a point is moved, Ctrl + wheel fits again; after that it keeps the curve. S: straight lines, joints off.

## 0.9.49 (2026-12-26): Loop Curve - Alt + middle button
- Mouse moves are passed on while no point is moved: Blender makes CLICK_DRAG events (view along an axis) only of those.
- Points are placed again after the last one is known: a symmetric loop gets symmetric points.

## 0.9.50 (2026-12-26): Loop Curve - a tool to polish, loops and patches
- New base: `Sheet.smooth`, the least bent curve or surface between the sides (bending of cubic splines along both axes,
  solved by their modes: 120 x 120 vertices in about 20 ms). G2 sides use the change of the curvature instead of the curvature.
  Strength = how much the original holds; low waves come back first. A closed loop starts as an ellipse.
- Patch of faces: a rectangle of quads or a belt closed one way (`find_patch`). A Free side is smoothed as a loop first.
- Points no longer make the form, they pull on top of it (`Track`), separately for each direction.
- Loops with the same number of vertices take the mean of their spacing.
- Limits: one patch at a time, no poles inside it, no holes; one object.

## 0.9.51 (2026-12-26): Offset Cut
- `parts/mesh`: `offset_cut_core.py` (sides, points, the cut; bmesh, world distances), `offset_cut.py` (modal and drawing). In
  Mesh > Develop until it is tried on real models.
- A side = selected edges with one of their faces, linked around the vertices; a border has one, a branching has more.
- Distance: the offset lines of both edges of a vertex, along the rail between them. Width stops for all points at once where
  the first one runs out of room; Percent (P) has no such limit.
- New points inside a face: a corner of a face without a rail (with a new edge), the tip of an outer corner over 225 degrees.
  Only those faces are rebuilt, the others are split; corner data is kept or interpolated.
- Limits: not past the next edge ahead; one object; no X Mirror; custom normals are not checked.

## 0.9.52 (2026-12-26): Loop Curve - one direction at a time
- Held side loops kept the corner they should lose. A patch is now its lines along one axis, the side ones too; only the
  ends stay. The surface solver of 0.9.50 (both axes at once, four joints) is removed, it is in git.
- Starts with the axis that turns more. R: the other one instead; what was done along each is kept, one is applied.

## 0.9.53 (2026-12-26): Offset Cut - points stop one by one
- No common limit: `offset_cut_front.py` moves the points of a run inside its face from event to event (an edge shrinks to
  nothing: its points go on as one; a point meets the outline or the cut: it stays). A rail blocked in one face stops in the other.
- `Plan.times` / `path`: every point has its own way; s = 1 is where the last one stops.
- `_weld` after the cut: points at the same place (3e-5 of the face) become one, a point on an edge becomes its vertex.
- The tip of an outer corner is left out (a chamfer) when the face has another cut too.
- Limits: a cut that splits in two inside an n-gon (a narrow waist) stops there instead of going on as two loops.

## 0.9.54 (2026-12-26): Non-Manifold Edges - opacity
- Opacity of the line and of the glow, separate settings next to the colours (an RGBA colour would drop the saved ones).
- No glow is drawn under a transparent line: complementary colours would mix to grey.

## 0.9.55 (2026-12-26): Non-Manifold Edges - opacity in the colours
- Alpha of the two colours instead of the separate settings of 0.9.54. Colours saved by earlier versions go back to default.
- A new edge colour still brings the complementary glow; a change of alpha alone does not (`nonmanifold_glow_source`).

## 0.9.56 (2026-12-26): both visual modes in the viewport header
- `modules/visual/header.py`: Silhouette and Non-Manifold Edges side by side next to X-Ray, each with a popover of its settings.
