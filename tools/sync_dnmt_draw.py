"""Copy the shared drawing package dnmt_draw from DaSerbia into this add-on.

    python3 tools/sync_dnmt_draw.py [path/to/DaSerbia]

The original lives in DaSerbia/dimensions/dnmt_draw; never edit ./libs/dnmt_draw
by hand. The copied commit is written to libs/dnmt_draw/SOURCE.txt.
"""

import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT = ROOT.parent / "DaSerbia"


def main():
    repo = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    source = repo / "dimensions" / "dnmt_draw"
    if not source.is_dir():
        raise SystemExit(f"no dnmt_draw in {source}")
    target = ROOT / "libs" / "dnmt_draw"
    if target.exists():
        shutil.rmtree(target)
    target.mkdir()
    for path in sorted(source.glob("*.py")):
        shutil.copy2(path, target / path.name)
    try:
        commit = subprocess.check_output(["git", "-C", str(repo), "log", "-1", "--format=%h %s", "--", "dimensions/dnmt_draw"], text=True).strip()
        dirty = subprocess.check_output(["git", "-C", str(repo), "status", "--porcelain", "--", "dimensions/dnmt_draw"], text=True).strip()
    except Exception:
        commit, dirty = "unknown", ""
    note = f"Copied from DaSerbia/dimensions/dnmt_draw at {commit}"
    if dirty:
        note += " (with uncommitted changes)"
    (target / "SOURCE.txt").write_text(note + "\nDo not edit here: change DaSerbia and run tools/sync_dnmt_draw.py.\n")
    print(note)


if __name__ == "__main__":
    main()
