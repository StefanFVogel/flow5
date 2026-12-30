cmake_minimum_required(VERSION 3.26)
project(flow5_python LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Build variant A (#4): the extension links against core libraries that were built
# beforehand with the upstream qmake projects and installed into FLOW5_PREFIX
# (tools/headless/build.sh -> build-headless/prefix). No core file is changed.
set(FLOW5_PREFIX "$ENV{FLOW5_PREFIX}" CACHE PATH "Install prefix of the prebuilt flow5 core libraries")
if(NOT FLOW5_PREFIX)
    message(FATAL_ERROR "FLOW5_PREFIX is not set: point it to the prefix of the prebuilt core libraries "
                        "(e.g. build-headless/prefix from tools/headless/build.sh)")
endif()

find_package(Python 3.12 REQUIRED COMPONENTS Interpreter Development.Module ${SKBUILD_SABI_COMPONENT})
find_package(nanobind CONFIG REQUIRED)

find_library(FLOW5_CORE_LIB flow5-lib PATHS "${FLOW5_PREFIX}/lib" NO_DEFAULT_PATH REQUIRED)
find_library(FLOW5_XFOIL_LIB XFoil PATHS "${FLOW5_PREFIX}/lib" NO_DEFAULT_PATH REQUIRED)
# XML readers and writers; the writers take a QFile, so the bindings use Qt6Core as flow5-io-lib does
find_package(Qt6 REQUIRED COMPONENTS Core)
find_library(FLOW5_IO_LIB flow5-io-lib PATHS "${FLOW5_PREFIX}/lib" NO_DEFAULT_PATH REQUIRED)
# system libraries of the core: Gmsh (fuselage meshing) and the OpenCASCADE headers used by flow5-io.h
find_library(GMSH_LIB gmsh HINTS "${FLOW5_PREFIX}/lib" REQUIRED)
find_path(OCCT_INCLUDE_DIR TopoDS_Shape.hxx PATH_SUFFIXES opencascade REQUIRED)

nanobind_add_module(_core STABLE_ABI NB_STATIC src/bindings/core.cpp src/bindings/plane.cpp
                    src/bindings/geometry.cpp src/bindings/fuse.cpp src/bindings/analysis.cpp
                    src/bindings/stability.cpp src/bindings/project.cpp)
# The installed XML writer headers include <api/xflxmlwriter.h>, but the prefix installs it flat
set(FLOW5_COMPAT_INCLUDE "${CMAKE_CURRENT_BINARY_DIR}/compat")
file(WRITE "${FLOW5_COMPAT_INCLUDE}/api/xflxmlwriter.h" "#include <xflxmlwriter.h>\n")
target_include_directories(_core PRIVATE "${FLOW5_PREFIX}/include/flow5" "${FLOW5_PREFIX}/include/XFoil"
                                         "${OCCT_INCLUDE_DIR}" "${FLOW5_COMPAT_INCLUDE}")
target_link_libraries(_core PRIVATE "${FLOW5_CORE_LIB}" "${FLOW5_XFOIL_LIB}" "${FLOW5_IO_LIB}" "${GMSH_LIB}" Qt6::Core)
# Qt keywords (slots, signals) clash with Python headers (PyType_Spec::slots)
target_compile_definitions(_core PRIVATE QT_NO_KEYWORDS)
# Until wheels bundle the core libraries (auditwheel), the module finds them in the prefix.
set_target_properties(_core PROPERTIES INSTALL_RPATH "${FLOW5_PREFIX}/lib")

install(TARGETS _core LIBRARY DESTINATION flow5)
