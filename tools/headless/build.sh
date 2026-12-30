#!/usr/bin/env bash
# Headless build of the flow5 core libraries + API examples (issue #2).
# Run inside the flow5-headless container from the repo root:
#   docker run --rm -v "$PWD":/src -w /src flow5-headless tools/headless/build.sh [examples...]
set -euo pipefail

SRC=$(pwd)
BUILD=${BUILD:-$SRC/build-headless}
PREFIX=$BUILD/prefix
JOBS=${JOBS:-$(nproc)}
EXAMPLES=("$@")
[ ${#EXAMPLES[@]} -eq 0 ] && EXAMPLES=(XFoilRun XFoilBatchRun PlaneRun1 PlaneRun2 PlaneRun3 PlaneRun4 PlaneRun5 PlaneRun6 FlyingWingFlaps XFoilPolarTypes)

mkdir -p "$BUILD" "$PREFIX"

# --- core libraries (qmake, upstream project files) -------------------------
for lib in XFoil-lib flow5-lib flow5-io-lib; do
    echo "=== [lib] $lib"
    mkdir -p "$BUILD/$lib"
    ( cd "$BUILD/$lib" && qmake6 "$SRC/$lib/$lib.pro" PREFIX="$PREFIX" CONFIG+=release \
        && make -j"$JOBS" && make install )
done

# --- API examples (CMake, upstream CMakeLists) -------------------------------
# The upstream example CMakeLists hard-code /usr/local paths via set(... CACHE),
# so the prefix is injected through compiler/linker flags instead.
export LD_LIBRARY_PATH=$PREFIX/lib:${LD_LIBRARY_PATH:-}
# The installed XML writer headers include <api/xflxmlwriter.h>, which only resolves
# against the flow5-io-lib source tree (used by FlyingWingFlaps).
export CXXFLAGS="-I$PREFIX/include/XFoil -I$PREFIX/include/flow5 -I$SRC/flow5-io-lib -I/usr/include/opencascade ${CXXFLAGS:-}"
export LDFLAGS="-L$PREFIX/lib -Wl,-rpath,$PREFIX/lib ${LDFLAGS:-}"
for ex in "${EXAMPLES[@]}"; do
    echo "=== [example] $ex"
    cmake -S "$SRC/API_examples/$ex" -B "$BUILD/examples/$ex" -G Ninja -DCMAKE_BUILD_TYPE=Release
    cmake --build "$BUILD/examples/$ex"
done
echo "=== build OK"
