#!/usr/bin/env bash
# Measure how closely .clang-format reproduces the existing upstream style.
#
# Dry run only: formats every .h/.cpp of the given modules to stdout and counts
# the original lines clang-format would change. Source files are never written.
#
# Usage (from repo root, clang-format is in the headless image):
#   tools/headless/run.sh tools/cpp-style/clang_format_fit.sh [module ...]
# Output: one Markdown table row per module (unchanged lines in percent).
# "strukturell" ignores whitespace inside a line (operator/comma spacing,
# alignment) and only counts changes to indentation, line breaks and braces.
set -euo pipefail

STYLE_FILE=${STYLE_FILE:-.clang-format}
modules=("$@")
if [ ${#modules[@]} -eq 0 ]; then
    modules=(flow5-lib flow5-io-lib XFoil-lib flow5-app)
fi

squeeze() {
    sed -E 's/[[:space:]]+$//; :a; s/([^[:space:]])[[:space:]]+([^[:space:]])/\1\2/; ta' "$@"
}

echo "| Modul | Dateien | Zeilen | geänderte Zeilen | unverändert | strukturell unverändert |"
echo "|---|---|---|---|---|---|"
all_lines=0
all_changed=0
all_struct=0
for module in "${modules[@]}"; do
    files=0
    lines=0
    changed=0
    struct=0
    while IFS= read -r -d '' file; do
        files=$((files + 1))
        n=$(wc -l < "$file")
        # diff exits 1 when files differ; that is the expected case here.
        formatted=$(clang-format --style="file:$STYLE_FILE" "$file")
        c=$(diff -U0 "$file" <(printf '%s\n' "$formatted") | grep -c '^-[^-]' || true)
        sc=$(diff -U0 <(squeeze "$file") <(printf '%s\n' "$formatted" | squeeze) | grep -c '^-[^-]' || true)
        struct=$((struct + ${sc:-0}))
        lines=$((lines + n))
        changed=$((changed + ${c:-0}))
    done < <(find "$module" \( -name '*.h' -o -name '*.cpp' \) -print0 | sort -z)
    all_lines=$((all_lines + lines))
    all_changed=$((all_changed + changed))
    all_struct=$((all_struct + struct))
    awk -v m="$module" -v f="$files" -v l="$lines" -v c="$changed" -v s="$struct" \
        'BEGIN { printf "| %s | %d | %d | %d | %.1f %% | %.1f %% |\n", m, f, l, c, 100 * (l - c) / l, 100 * (l - s) / l }'
done
awk -v l="$all_lines" -v c="$all_changed" -v s="$all_struct" \
    'BEGIN { printf "| **gesamt** | | %d | %d | **%.1f %%** | **%.1f %%** |\n", l, c, 100 * (l - c) / l, 100 * (l - s) / l }'
