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

## Left over
- `draw_3d.py` / `overlay_3d.py` are now used only by dev debug operators in
  `dev_operators.py` (test1, debug line/axis tools); remove them together with those
  operators or port the operators to `dnmt_draw`.
- GPU drawing cannot run headless: preview modes, gizmo and frame need a manual check
  (see TESTING below).

## Process
- Commits locally on `dev25`, no push until access is given; patch version bump per commit.

## Checks
- `tools/verify.sh` — headless tests (`tests/blender_smoke.py`) on every installed Blender 5.x.
- `tools/sync_dnmt_draw.py` — refresh `dnmt_draw/` from DaSerbia before committing.
