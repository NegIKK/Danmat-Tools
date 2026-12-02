"""dnmt_draw - drawing rules shared by the DNMT add-ons.

The original lives in DaSerbia/dimensions/dnmt_draw. Other add-ons (DNMTools)
get a byte-identical copy through their sync script; edit it only here.

Rules:
- anything that must keep its on-screen size (lines, ticks, gizmos, labels)
  is drawn in region pixels in a POST_PIXEL handler;
- only geometry that has to respect depth (wire, faces) is drawn in POST_VIEW;
- world <-> pixel conversion goes through ``view`` so ortho and perspective
  behave the same.

Modules import gpu / blf lazily so pure-python tests can import them.
"""

VERSION = (0, 1, 0)
