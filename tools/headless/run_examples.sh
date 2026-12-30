#!/usr/bin/env bash
# Run the API examples headless (no DISPLAY) and report exit code + runtime (issue #2).
# Run inside the container after build.sh:
#   tools/headless/run.sh tools/headless/run_examples.sh [examples...]
set -uo pipefail

SRC=$(pwd)
BUILD=${BUILD:-$SRC/build-headless}
LOGS=$BUILD/logs
TIMEOUT=${TIMEOUT:-1800}
EXAMPLES=("$@")
[ ${#EXAMPLES[@]} -eq 0 ] && EXAMPLES=(XFoilRun XFoilBatchRun PlaneRun1 PlaneRun2 PlaneRun3 PlaneRun4 PlaneRun5 PlaneRun6 FlyingWingFlaps XFoilPolarTypes)

unset DISPLAY WAYLAND_DISPLAY QT_QPA_PLATFORM
export LD_LIBRARY_PATH=$BUILD/prefix/lib:${LD_LIBRARY_PATH:-}
mkdir -p "$LOGS"

printf "%-14s %6s %9s  %s\n" EXAMPLE EXIT SECONDS LOG
fail=0
for ex in "${EXAMPLES[@]}"; do
    bin=$BUILD/examples/$ex/$ex
    log=$LOGS/$ex.log
    start=$(date +%s.%N)
    # examples use input paths relative to their source directory
    ( cd "$SRC/API_examples/$ex" && timeout "$TIMEOUT" "$bin" ) >"$log" 2>&1
    rc=$?
    end=$(date +%s.%N)
    printf "%-14s %6d %9.1f  %s\n" "$ex" "$rc" "$(awk -v a="$start" -v b="$end" 'BEGIN{print b-a}')" "${log#"$SRC"/}"
    [ $rc -ne 0 ] && fail=1
done
exit $fail
