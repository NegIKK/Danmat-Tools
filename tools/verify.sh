#!/usr/bin/env bash
# Run the DNMTools checks: logic tests, then the headless tests on every installed Blender 5.x.
#   tools/verify.sh
cd "$(dirname "$0")/.." || exit 1
FAILED=0
out=$(python3 tests/test_mods_logic.py 2>&1)
if echo "$out" | grep -q "^0 failed"; then echo "ok   mods logic: $(echo "$out" | grep -c '^ok ') checks"; else echo "FAIL mods logic"; echo "$out" | grep -E "^FAIL|Error" | head; FAILED=1; fi
for b in "$HOME/.local/share/blender-5.2.5-linux-x64/blender" "$HOME"/.cache/blender-benchmark-launcher/blender-versions/*/blender-5.1.*-linux-x64/blender; do
  [ -x "$b" ] || continue
  name=$(basename "$(dirname "$b")")
  for test in blender_smoke mods_smoke mods_render bools_smoke manage_smoke detach_smoke added_smoke nodes_smoke; do
    out=$("$b" -b --factory-startup --python "tests/$test.py" 2>&1)
    if echo "$out" | grep -q "^0 failed" && ! echo "$out" | grep -q "Traceback"; then
      echo "ok   $test on $name: $(echo "$out" | grep -c '^ok ') checks"
    else
      echo "FAIL $test on $name"; echo "$out" | grep -E "^FAIL|Traceback|Error|line [0-9]" | head -20; FAILED=1
    fi
  done
done
[ $FAILED -eq 0 ] && echo "ALL PASSED"
exit $FAILED
