"""Logic without bpy: bevel names, colours, edge chains, numbers, value groups.

Kept free of bpy so tests/test_logic.py runs in plain Python.
"""

import colorsys
import math
import re
import zlib

# Bevel identity ---------------------------------------------------------------------
# One bevel = an edge FLOAT attribute ``dnmt_bevel_<n>`` + a Bevel modifier that limits
# by that attribute, with the same <n> on every object of the bevel.
ATTR_PREFIX = "dnmt_bevel_"
MOD_PREFIX = "DNMT Bevel "
_ATTR_RE = re.compile(r"^" + re.escape(ATTR_PREFIX) + r"(\d+)$")


def attr_name(number):
    return f"{ATTR_PREFIX}{int(number)}"


def mod_name(number):
    return f"{MOD_PREFIX}{int(number)}"


def bevel_number(attr):
    """Number of a bevel attribute name, or None for foreign names."""
    match = _ATTR_RE.match(attr or "")
    return int(match.group(1)) if match else None


def is_bevel_attr(attr):
    return bevel_number(attr) is not None


def display_name(attr):
    number = bevel_number(attr)
    return f"Bevel {number}" if number is not None else str(attr)


def next_number(used):
    """First number above every used one (numbers never get reused while in use)."""
    used = [n for n in used if n is not None]
    return (max(used) + 1) if used else 1


# Colours ----------------------------------------------------------------------------
def bevel_color(attr, alpha=1.0):
    """Stable colour per bevel: same name -> same colour in every session."""
    number = bevel_number(attr)
    seed = number if number is not None else zlib.crc32(str(attr).encode())
    hue = (0.07 + seed * 0.618033988749895) % 1.0
    r, g, b = colorsys.hsv_to_rgb(hue, 0.62, 1.0)
    return (r, g, b, alpha)


# Chains -----------------------------------------------------------------------------
def chains(edges):
    """Group edges into connected chains.

    ``edges``: iterable of (edge_index, vert_a, vert_b). Returns a list of lists of
    edge indices; edges sharing a vertex are in the same chain. Order is stable
    (by the smallest edge index of the chain).
    """
    parent = {}

    def find(v):
        root = v
        while parent.setdefault(root, root) != root:
            root = parent[root]
        while parent[v] != root:
            parent[v], v = root, parent[v]
        return root

    edges = list(edges)
    for _index, a, b in edges:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra
    groups = {}
    for index, a, _b in edges:
        groups.setdefault(find(a), []).append(index)
    result = [sorted(group) for group in groups.values()]
    result.sort(key=lambda group: group[0])
    return result


def chain_anchor(chain, midpoints):
    """Edge of a chain whose midpoint is closest to the chain centre.

    ``midpoints``: {edge_index: (x, y, z)}. For a closed loop the centre is
    inside the loop, so the pick is the nearest edge - still deterministic.
    """
    if not chain:
        return None
    n = float(len(chain))
    centre = [sum(midpoints[i][k] for i in chain) / n for k in range(3)]

    def dist(i):
        p = midpoints[i]
        return sum((p[k] - centre[k]) ** 2 for k in range(3))

    return min(chain, key=lambda i: (dist(i), i))


def spread(points, min_distance, step):
    """Move 2D points apart: a point closer than ``min_distance`` to an earlier
    one is shifted right by ``step`` until it is free. Returns new points."""
    placed = []
    for x, y in points:
        px, py = x, y
        for _ in range(16):
            if all((px - qx) ** 2 + (py - qy) ** 2 >= min_distance ** 2 for qx, qy in placed):
                break
            px += step
        placed.append((px, py))
    return placed


# Selection analysis ------------------------------------------------------------------
def classify(selected, membership):
    """Which bevels a selection touches.

    ``selected``: set of selected edge indices of one object.
    ``membership``: {attr: set of edge indices with weight > 0}.
    Returns (touched attrs sorted, empty edge indices sorted) - empty = in no bevel.
    """
    touched = sorted(attr for attr, edges in membership.items() if edges & selected)
    used = set()
    for edges in membership.values():
        used |= edges
    return touched, sorted(selected - used)


def decide(touched, force_new):
    """What the Bevel button does: ('new', None) | ('extend', attr) | ('pick', attrs)."""
    if force_new or not touched:
        return ("new", None)
    if len(touched) == 1:
        return ("extend", touched[0])
    return ("pick", list(touched))


# Numbers -----------------------------------------------------------------------------
UNIT_METERS = {
    "KILOMETERS": 1000.0, "METERS": 1.0, "CENTIMETERS": 0.01, "MILLIMETERS": 0.001,
    "MICROMETERS": 1e-6, "MILES": 1609.344, "FEET": 0.3048, "INCHES": 0.0254,
    "THOU": 2.54e-5, "ADAPTIVE": 1.0,
}
UNIT_SUFFIX = {
    "KILOMETERS": "km", "METERS": "m", "CENTIMETERS": "cm", "MILLIMETERS": "mm",
    "MICROMETERS": "µm", "MILES": "mi", "FEET": "'", "INCHES": "\"", "THOU": "thou",
    "ADAPTIVE": "m",
}


def display_factor(system, length_unit, scale_length):
    """Blender units -> displayed number (scene unit)."""
    if system == "NONE":
        return 1.0
    meters = UNIT_METERS.get(length_unit, 1.0)
    return float(scale_length or 1.0) / meters


def format_length(value_bu, system, length_unit, scale_length, digits=3):
    factor = display_factor(system, length_unit, scale_length)
    number = value_bu * factor
    text = f"{number:.{digits}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("-0", ""):
        text = "0"
    if system == "NONE":
        return text
    return text + " " + UNIT_SUFFIX.get(length_unit, "m")


TYPED_CHARS = set("0123456789.-")


def type_char(buffer, char):
    """Append a typed character; '-' toggles the sign; ',' is a decimal point."""
    if char == ",":
        char = "."
    if char not in TYPED_CHARS:
        return buffer
    if char == "-":
        return buffer[1:] if buffer.startswith("-") else "-" + buffer
    if char == "." and "." in buffer:
        return buffer
    return buffer + char


def parse_typed(buffer):
    try:
        return float(buffer)
    except (TypeError, ValueError):
        return None


# Value groups (print offset) -----------------------------------------------------------
VALUE_DIGITS = 7      # values equal after rounding to this many decimals are one group


def value_key(value):
    return round(float(value), VALUE_DIGITS)


def group_values(items):
    """``items``: iterable of (name, value). Returns [(value, [names])] sorted by value."""
    groups = {}
    for name, value in items:
        groups.setdefault(value_key(value), []).append(name)
    return [(value, sorted(names)) for value, names in sorted(groups.items())]


def same_value(a, b):
    return math.isclose(value_key(a), value_key(b), abs_tol=10.0 ** -VALUE_DIGITS)
