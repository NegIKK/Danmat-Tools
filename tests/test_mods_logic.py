"""Logic tests without Blender: python3 tests/test_mods_logic.py"""

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("pure", ROOT / "modules" / "mods" / "pure.py")
pure = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pure)

failed = 0


def check(condition, text):
    global failed
    print(("ok   " if condition else "FAIL ") + text)
    failed += 0 if condition else 1


check(pure.attr_name(3) == "dnmt_bevel_3" and pure.mod_name(3) == "DNMT Bevel 3", "names")
check(pure.bevel_number("dnmt_bevel_12") == 12 and pure.bevel_number("dnmt_bevel_x") is None, "bevel_number")
check(pure.bevel_number("ND.EdgeWeight") is None, "foreign attribute ignored")
check(pure.next_number([]) == 1 and pure.next_number([1, 5, None]) == 6, "next_number")
check(pure.bevel_color("dnmt_bevel_1") == pure.bevel_color("dnmt_bevel_1"), "colour stable")
check(pure.bevel_color("dnmt_bevel_1") != pure.bevel_color("dnmt_bevel_2"), "colours differ")

# square 0-1-2-3 plus a separate edge 4-5
edges = [(0, 0, 1), (1, 1, 2), (2, 2, 3), (3, 3, 0), (7, 4, 5)]
c = pure.chains(edges)
check(c == [[0, 1, 2, 3], [7]], f"chains {c}")
check(pure.chains([]) == [], "no chains")
mids = {0: (0, 0, 0), 1: (1, 0, 0), 2: (2, 0, 0)}
check(pure.chain_anchor([0, 1, 2], mids) == 1, "anchor = middle edge of an open chain")
pts = pure.spread([(0, 0), (1, 0), (50, 0)], 10, 12)
check(pts[0] == (0, 0) and pts[1][0] >= 10 and pts[2] == (50, 0), f"spread {pts}")

touched, empty = pure.classify({1, 2, 3}, {"dnmt_bevel_1": {1, 9}, "dnmt_bevel_2": {7}})
check(touched == ["dnmt_bevel_1"] and empty == [2, 3], "classify one bevel + empty")
touched, empty = pure.classify({1, 7}, {"dnmt_bevel_1": {1}, "dnmt_bevel_2": {7}})
check(touched == ["dnmt_bevel_1", "dnmt_bevel_2"] and empty == [], "classify two bevels")
check(pure.decide([], False) == ("new", None), "decide new")
check(pure.decide(["a"], False) == ("extend", "a"), "decide extend")
check(pure.decide(["a"], True) == ("new", None), "decide shift = new")
check(pure.decide(["a", "b"], False) == ("pick", ["a", "b"]), "decide pick")

check(pure.format_length(0.002, "METRIC", "MILLIMETERS", 1.0) == "2 mm", pure.format_length(0.002, "METRIC", "MILLIMETERS", 1.0))
check(pure.format_length(0.0001, "METRIC", "MILLIMETERS", 1.0, 4) == "0.1 mm", "0.1 mm")
check(pure.format_length(1.5, "NONE", "METERS", 1.0) == "1.5", "no units")
check(abs(pure.display_factor("METRIC", "MILLIMETERS", 1.0) - 1000.0) < 1e-9, "factor mm")
b = ""
for ch in "1,5-":
    b = pure.type_char(b, ch)
check(b == "-1.5" and pure.parse_typed(b) == -1.5, f"typing {b}")
check(pure.type_char("1.5", ".") == "1.5", "single decimal point")
check(pure.parse_typed("") is None and pure.parse_typed("-") is None, "empty typed")

g = pure.group_values([("A", 0.0001), ("B", 0.00010000001), ("C", 0.00015)])
check(len(g) == 2 and g[0][1] == ["A", "B"] and g[1][1] == ["C"], f"groups {g}")
check(pure.same_value(0.0001, 0.00010000001) and not pure.same_value(0.0001, 0.0002), "same_value")

print(f"{failed} failed")
sys.exit(1 if failed else 0)
