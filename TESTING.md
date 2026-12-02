# Manual checks (v0.7.7)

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

## Manage Utilities
- [ ] Scrolling is smooth on a heavy object with booleans.
- [ ] Preview shows geometry after modifiers; hidden parts are dim, visible ones bright.
- [ ] `V` cycles Wire + Faces / Wire / Silhouette; which one reads best?
- [ ] Silhouette follows the camera while orbiting (MMB) without lag.
- [ ] Prefs default preview mode is used on start.
- [ ] Prefs → Modifiers / Geo Nodes masks remove utilities; Whitelist inverts.

## Focus frame
- [ ] Our Focus: frame + "Focus Level N" under the header; level grows with nested focus.
- [ ] Native `/` local view: no frame.
- [ ] Prefs toggle and colour work; hidden when overlays are off.

## Browse Bake Groups (Naming panel)
- [ ] Starts on the active object's group, only that group visible, camera framed.
- [ ] Wheel goes through the groups of the same top-level collection only.
- [ ] `V`: Normal → Translucent (solid shading switches to Object colour) → Wire → Hidden.
- [ ] `A`: group hidden, rest shown; select objects, Enter → renamed `<Group>_high`, moved
      next to the group's high poly; Esc leaves add mode.
- [ ] Esc / RMB: visibility, selection, camera, shading all as before; LMB selects the group.
