#!/usr/bin/env bash
# Run the DNMTools checks: logic tests, then the headless tests on every installed Blender 5.x.
#   tools/verify.sh            four Blenders at a time; JOBS=1 tools/verify.sh for one
cd "$(dirname "$0")/.." || exit 1

run_one() {
  b=$1; test=$2; name=$(basename "$(dirname "$b")")
  out=$("$b" -b --factory-startup --python "tests/$test.py" 2>&1); code=$?
  if [ $code -eq 0 ] && echo "$out" | grep -q "^0 failed" && ! echo "$out" | grep -q "Traceback"; then
    echo "ok   $test on $name: $(echo "$out" | grep -c '^ok ') checks"
  else
    # a code above 128 is a crash, also when every check passed before it
    echo "FAIL $test on $name (exit code $code)
$(echo "$out" | grep -E "^FAIL|Traceback|Error|line [0-9]" | head -20)"
    return 1
  fi
}
export -f run_one

FAILED=0
out=$(python3 tests/test_mods_logic.py 2>&1)
if echo "$out" | grep -q "^0 failed"; then echo "ok   mods logic: $(echo "$out" | grep -c '^ok ') checks"; else echo "FAIL mods logic"; echo "$out" | grep -E "^FAIL|Error" | head; FAILED=1; fi
for b in "$HOME/.local/share/blender-5.2.5-linux-x64/blender" "$HOME"/.cache/blender-benchmark-launcher/blender-versions/*/blender-5.1.*-linux-x64/blender; do
  [ -x "$b" ] || continue
  for test in blender_smoke mods_smoke mods_render bools_smoke manage_smoke detach_smoke added_smoke nodes_smoke stack_smoke parts_smoke update_smoke visual_smoke loop_curve_smoke offset_cut_smoke; do
    printf '%s\0' "$b" "$test"
  done
done | xargs -0 -n2 -P"${JOBS:-4}" bash -c 'run_one "$@"' _ || FAILED=1
[ $FAILED -eq 0 ] && echo "ALL PASSED"
exit $FAILED
