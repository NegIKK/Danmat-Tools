# DNMTools roadmap

Source task: `Danechka/Tasks/DNMTools 1.txt` (2026-12-02). Agreed spec below.

## Architecture
- Shared drawing package `dnmt_draw`. Original lives in DaSerbia
  (`DaSerbia/dimensions/dnmt_draw/`, inside the shipped module), this add-on gets a
  copy via `tools/sync_dnmt_draw.py`. Never edit `dnmt_draw/` here directly.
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
- `draw_3d.py` / `overlay_3d.py` are now used only by dev debug operators in
  `dev_operators.py` (test1, debug line/axis tools); remove them together with those
  operators or port the operators to `dnmt_draw`.
- GPU drawing cannot run headless: preview modes, gizmo and frame need a manual check
  (see TESTING.md).

## Process
- Commits on `dev26`, pushed to origin; patch version bump per commit.

## Checks
- `tools/verify.sh` — headless tests (`tests/blender_smoke.py`) on every installed Blender 5.x.
- `tools/sync_dnmt_draw.py` — refresh `dnmt_draw/` from DaSerbia before committing.

## Task 3 (2026-12-02): bevels + print offset (`mods/`, merged from DNMT Modifiers 0.0.1)
Agreed spec and open items: see below; user docs in README (Bevels / Print Offset).
- [x] Multi-object attribute bevels based on ND (GPL-3): one bevel = edge attribute
  `dnmt_bevel_N` + modifier `DNMT Bevel N` on every object; modal with `dnmt_draw.hud`;
  selection rules (empty -> new, one bevel + empty -> extend, several -> menu, Shift -> new);
  viewport dots per edge chain (selected objects), hover grows, click edits (Edit/Object Mode).
- [x] Print offset: Solidify `print-offset` (offset +1, even, HQ normals, fill rim, only rim),
  global value written at once in scope (Selected / All), value groups with names and merge.
- [x] Panels follow the DNMTools N-panel category.
- [ ] Final Solidify parameters - `mods/print_offset.py: SOLIDIFY_SETTINGS`.
- [ ] Bevel colour palette; HUD / dot colours from the theme prefs.
- [ ] Dot occlusion behind geometry.
- [ ] Edit-mode undo keeps modifiers (Blender limit): cancel with Esc in the modal or X.
- [ ] Sync group params when a bevel modifier is edited in Properties.
