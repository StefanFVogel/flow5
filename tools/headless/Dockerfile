# Headless build environment for the flow5 core libraries (no GUI, no display).
# Fedora matches the Linux paths/libs assumed by the upstream .pro files
# (openblasp, /usr/lib64, /usr/include/opencascade).
#
# Build image:  docker build -t flow5-headless tools/headless
# Build libs:   docker run --rm -v "$PWD":/src -w /src flow5-headless tools/headless/build.sh
FROM fedora:43

RUN dnf -y install --setopt=install_weak_deps=False \
        gcc-c++ make cmake ninja-build \
        qt6-qtbase-devel \
        openblas-devel lapack-devel \
        opencascade-devel \
        gmsh-devel \
        python3-devel python3-pip \
        clang-tools-extra git-clang-format git \
    && dnf clean all
# clang-tools-extra/git-clang-format: style check of new lines only, see docs/cpp-style.md
# Deliberately no DISPLAY and no QT_QPA_PLATFORM: the core must not need one.
