#!/usr/bin/env bash
# Run the headless DNMTools checks on every installed Blender 5.x.
#   tools/verify.sh
cd "$(dirname "$0")/.." || exit 1
FAILED=0
for b in "$HOME/.local/share/blender-5.2.5-linux-x64/blender" "$HOME"/.cache/blender-benchmark-launcher/blender-versions/*/blender-5.1.*-linux-x64/blender; do
  [ -x "$b" ] || continue
  out=$("$b" -b --factory-startup --python tests/blender_smoke.py 2>&1)
  name=$(basename "$(dirname "$b")")
  if echo "$out" | grep -q "^0 failed"; then
    echo "ok   $name: $(echo "$out" | grep -c '^ok ') checks"
  else
    echo "FAIL $name"; echo "$out" | grep -E "^FAIL|Traceback|Error" | head -20; FAILED=1
  fi
done
[ $FAILED -eq 0 ] && echo "ALL PASSED"
exit $FAILED
