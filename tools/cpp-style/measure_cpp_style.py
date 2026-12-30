#!/usr/bin/env python3
"""Measure C++ style conventions of the flow5 upstream code per module.

Counts occurrences of competing conventions (e.g. ``if(`` vs ``if (``) with
regular expressions and prints one Markdown table per metric group. The
numbers back the rules in ``docs/cpp-style.md`` (issue #16).

Usage (from the repository root)::

    python3 tools/cpp-style/measure_cpp_style.py            # all modules
    python3 tools/cpp-style/measure_cpp_style.py flow5-lib  # single module

The script only reads files; it never modifies sources. All regexes are
heuristics on comment- and string-free text, not a C++ parser: treat the
numbers as shares, not exact counts.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_MODULES = ("flow5-lib", "flow5-io-lib", "XFoil-lib", "flow5-app")
SOURCE_SUFFIXES = (".h", ".cpp")
LICENSE_SCAN_LINES = 30
LINE_LENGTH_LIMITS = (100, 120, 150, 200)
TAB_WIDTH = 4
MAX_ORDER_GROUPS = 4
MAX_BLANK_BUCKET = 3

RE_BLOCK_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
RE_LINE_COMMENT = re.compile(r"//[^\n]*")
RE_STRING = re.compile(r'"(?:\\.|[^"\\\n])*"')
RE_CHAR = re.compile(r"'(?:\\.|[^'\\\n])'")

# A declaration context: line start or after "(" / "," with an optional const.
DECL = r"(?:^[ \t]*|[(,][ \t]*)(?:const[ \t]+)?[A-Za-z_][\w:]*(?:<[^;(){}\n]*>)?(?:[ \t]+const)?"

# Groups of mutually exclusive alternatives: shares are shown in percent.
COMPETING_PATTERNS: dict[str, dict[str, str]] = {
    "if-Klammer": {"if(": r"\bif\(", "if (": r"\bif \("},
    "for-Klammer": {"for(": r"\bfor\(", "for (": r"\bfor \("},
    "while/switch-Klammer": {
        "while(/switch(": r"\b(?:while|switch)\(",
        "while (/switch (": r"\b(?:while|switch) \(",
    },
    "Klammerstil (Block-Öffnung)": {
        "'{' allein auf Zeile (Allman)": r"^[ \t]*\{[ \t]*$",
        "'... {' am Zeilenende (K&R)": r"[)\w][ \t]*\{[ \t]*$",
    },
    "else-Stil": {
        "'else' auf eigener Zeile": r"^[ \t]*else\b",
        "'} else' (cuddled)": r"\}[ \t]*else\b",
    },
    "Zugriffsspezifizierer": {
        "eingerückt (4) public/private/protected:": r"^ {4}(?:public|private|protected)(?: slots| Q_SLOTS)?:",
        "Spalte 0 public/private/protected:": r"^(?:public|private|protected)(?: slots| Q_SLOTS)?:",
    },
    "const-Stellung (Referenzen)": {
        "T const &": r"\b[A-Za-z_][\w:]*(?:<[^;(){}\n]*>)?[ \t]+const[ \t]*&",
        "const T &": r"\bconst[ \t]+[A-Za-z_][\w:]*(?:<[^;(){}\n]*>)?[ \t]*&",
    },
    "const-Stellung (Zeiger)": {
        "T const *": r"\b[A-Za-z_][\w:]*(?:<[^;(){}\n]*>)?[ \t]+const[ \t]*\*",
        "const T *": r"\bconst[ \t]+[A-Za-z_][\w:]*(?:<[^;(){}\n]*>)?[ \t]*\*",
    },
    "Zeiger-Bindung": {
        "T *p (am Namen)": DECL + r"[ \t]+\*\w",
        "T* p (am Typ)": DECL + r"\*[ \t]+\w",
        "T * p (beidseitig)": DECL + r"[ \t]+\*[ \t]+\w",
    },
    "Referenz-Bindung": {
        "T &r (am Namen)": DECL + r"[ \t]+&\w",
        "T& r (am Typ)": DECL + r"&[ \t]+\w",
        "T & r (beidseitig)": DECL + r"[ \t]+&[ \t]+\w",
    },
    "Zuweisung (Anweisung)": {
        "a=b (ohne Leerzeichen)": r"^[ \t]+[\w.\[\]>-]*[\w\])]=[^=]",
        "a = b (mit Leerzeichen)": r"^[ \t]+[\w.\[\]>-]*[\w\])] = ",
    },
    "Binäre Operatoren (+ - / == != <= >= && ||)": {
        "a+b (eng)": r"[\w)\]](?:\+|-|/|==|!=|<=|>=|&&|\|\|)[\w(]",
        "a + b (mit Leerzeichen)": r"[\w)\]] (?:\+|-|/|==|!=|<=|>=|&&|\|\|) [\w(]",
    },
    "Komma": {
        "f(a,b) (eng)": r",[^\s]",
        "f(a, b) (mit Leerzeichen)": r", ",
    },
    "Default-Argument": {
        "bool b=true (ohne Leerzeichen)": r"[(,][ \t]*[\w:<>]+[ \t*&]+\w+=[^=]",
        "bool b = true (mit Leerzeichen)": r"[(,][ \t]*[\w:<>]+[ \t*&]+\w+ = ",
    },
    "Include-Klammern": {
        "#include <...>": r"^#include[ \t]*<",
        '#include "..."': r'^#include[ \t]*"',
    },
    "Header-Schutz": {
        "#pragma once": r"^#pragma once",
        "#ifndef ..._H": r"^#ifndef \w+_H\w*",
    },
    "Null-Zeiger": {
        "nullptr": r"\bnullptr\b",
        "NULL": r"\bNULL\b",
    },
    "Cast-Stil": {
        "static_cast/dynamic_cast/...": r"\b(?:static|dynamic|reinterpret|const)_cast\b",
        "Funktions-Cast int(x)/double(x)": r"(?<![\w.])(?:int|double|float)\([\w.]",
        "C-Cast (int)x/(double)x": r"\((?:int|double|float)\)[ \t]*[\w(]",
    },
    "connect()-Stil": {
        "SIGNAL()/SLOT()-Makros": r"\bconnect\([^;]*\bSIGNAL\(",
        "Zeiger auf Member (&Class::sig)": r"\bconnect\([^;]*&\w+::\w+",
    },
}

# Groups of independent features: absolute counts plus occurrences per kLOC.
COUNT_PATTERNS: dict[str, dict[str, str]] = {
    "Ownership": {
        "new T": r"\bnew[ \t]+[A-Za-z_]",
        "delete": r"\bdelete\b",
        "std::unique_ptr": r"\bunique_ptr\b",
        "std::shared_ptr": r"\bshared_ptr\b",
        "QScopedPointer/QSharedPointer": r"\bQ(?:Scoped|Shared)Pointer\b",
        "QPointer": r"\bQPointer\b",
    },
    "Fehlerbehandlung": {
        "throw": r"\bthrow\b",
        "try": r"\btry\b",
        "catch": r"\bcatch\b",
        "assert(": r"\bassert\(",
        "Q_ASSERT": r"\bQ_ASSERT",
        "return false;": r"\breturn false;",
        "std::optional": r"\bstd::optional\b",
    },
    "Container / Strings": {
        "std::vector": r"\bstd::vector\b",
        "std::array": r"\bstd::array\b",
        "std::map/unordered_map": r"\bstd::(?:unordered_)?map\b",
        "std::string": r"\bstd::string\b",
        "QVector": r"\bQVector\b",
        "QList": r"\bQList\b",
        "QMap/QHash": r"\bQ(?:Map|Hash)\b",
        "QString": r"\bQString\b",
        "QStringList": r"\bQStringList\b",
        "C-Array-Deklaration double x[N]": r"^[ \t]+(?:double|int|float|bool)[ \t]+\w+\[\w+\]",
    },
    "Konstanten / Enums": {
        "#define NAME wert": r"^#define[ \t]+[A-Z][A-Z0-9_]*[ \t]+\S",
        "constexpr": r"\bconstexpr\b",
        "static const": r"\bstatic[ \t]+const\b",
        "const double/int x = (Variable)": r"^[ \t]*const[ \t]+(?:double|int|float)[ \t]+\w+[ \t]*=",
        "enum enumXxx": r"\benum[ \t]+enum[A-Z]\w*",
        "enum (anderer Name)": r"\benum[ \t]+(?!enum[A-Z]|class\b|struct\b)\w+",
        "enum class": r"\benum[ \t]+(?:class|struct)\b",
    },
    "C++-Features": {
        "auto": r"\bauto\b",
        "override": r"\boverride\b",
        "virtual": r"\bvirtual\b",
        "final": r"\bfinal\b",
        "range-for for(x : v)": r"\bfor[ \t]*\([^;()]*[^:]:[^:][^;()]*\)",
        "Lambda": r"[=(,][ \t]*\[[&=\w, ]*\][ \t]*\(",
        "std::format": r"\bstd::format\b",
        "std::thread/async/future": r"\bstd::(?:thread|async|future)\b",
        "std::mutex": r"\bstd::mutex\b",
        "using X = (Alias)": r"\busing[ \t]+\w+[ \t]*=",
        "typedef": r"\btypedef\b",
        "using namespace": r"\busing[ \t]+namespace\b",
        "namespace-Block": r"^[ \t]*namespace[ \t]+\w+",
        "template<": r"\btemplate[ \t]*<",
        "= default / = delete": r"=[ \t]*(?:default|delete)[ \t]*;",
        "noexcept": r"\bnoexcept\b",
        "[[nodiscard]]/[[maybe_unused]]": r"\[\[(?:nodiscard|maybe_unused)\]\]",
    },
    "Qt-Spezifika": {
        "Q_OBJECT": r"\bQ_OBJECT\b",
        "Slot-Deklaration void onXxx()": r"^[ \t]+void[ \t]+on[A-Z]\w*\(",
        "emit": r"\bemit\b",
        "tr(": r"\btr\(",
    },
}

RE_BRACE_INLINE_TIGHT = re.compile(r"\{return [^{}\n]*;\}")
RE_BRACE_INLINE_SPACED = re.compile(r"\{ return [^{}\n]*; \}")
RE_DOXY_BLOCK = re.compile(r"/\*\*(?!<)")
RE_DOXY_MEMBER = re.compile(r"/\*\*<|///<|//!<")
RE_DOXY_TRIPLE = re.compile(r"^[ \t]*///(?!<)", re.MULTILINE)
RE_BRIEF_AT = re.compile(r"@brief")
RE_BRIEF_BACKSLASH = re.compile(r"\\brief")
RE_LINE_COMMENT_ONLY = re.compile(r"^[ \t]*//", re.MULTILINE)
RE_COMMENTED_CODE = re.compile(r"^[ \t]*//[^\n]*[;{}][ \t]*$", re.MULTILINE)

# Data member declaration at class-body indentation (4 or 8 spaces).
RE_MEMBER_DECL = re.compile(
    r"[ \t]+(?:static[ \t]+|mutable[ \t]+|inline[ \t]+)*"
    r"(?P<type>(?:const[ \t]+)?[A-Za-z_][\w:]*(?:<[^;(){}\n]*>)?)(?:[ \t]+const)?"
    r"(?:[ \t]*(?P<ptr>[*&]+)[ \t]*|[ \t]+)(?P<name>[A-Za-z_]\w*)[ \t]*(?:\[[^\]\n]*\])*[ \t]*"
    r"(?:=[^;(\n]*|\{[^;}\n]*\})?;"
)
RE_TYPE_OPEN = re.compile(r"^[ \t]*(?:template[ \t]*<[^>]*>[ \t]*)?(?P<kind>class|struct)\b[^;]*$")
RE_METHOD_DECL = re.compile(
    r"^[ \t]{4,}(?:static[ \t]+|virtual[ \t]+|inline[ \t]+|explicit[ \t]+)*"
    r"(?:const[ \t]+)?[A-Za-z_][\w:]*(?:<[^;(){}\n]*>)?[ \t]*[*&]*[ \t]*(?P<name>[A-Za-z_]\w*)[ \t]*\(",
    re.MULTILINE,
)
RE_GETTER_DECL = re.compile(
    r"^[ \t]{4,}[A-Za-z_][\w:<>, \t*&]*?[ \t*&](?P<name>[A-Za-z_]\w*)\(\)[ \t]*const\b",
    re.MULTILINE,
)
RE_CLASS_DECL = re.compile(
    r"^[ \t]*(?:class|struct)[ \t]+(?:[A-Z0-9_]+_EXPORT[ \t]+)?(?P<name>[A-Za-z_]\w*)[ \t]*(?::|\{|$)",
    re.MULTILINE,
)
RE_POINTER_PARAM = re.compile(
    r"[(,][ \t]*(?:const[ \t]+)?[A-Za-z_][\w:]*(?:[ \t]+const)?[ \t]*\*[ \t]*(?P<name>[A-Za-z_]\w*)[ \t]*(?=[,)=])"
)
RE_NUMERIC_POINTER = re.compile(r"\b(?:double|int|float|char|bool|void|uint\w*|size_t)\b")
RE_BOOL_PARAM = re.compile(r"[(,][ \t]*bool[ \t]+(?P<name>[A-Za-z_]\w*)[ \t]*(?=[,)=])")
RE_FUNC_DEF_CPP = re.compile(
    r"^[A-Za-z_][\w:<>, \t*&]*\b\w+::~?\w+\([^;\n]*$", re.MULTILINE
)
RE_COMMENT_LINE = re.compile(r"^[ \t]*(?://|/\*|\*)")
RE_INCLUDE = re.compile(r'^#include[ \t]*([<"])([^>"]+)[>"]', re.MULTILINE)
RE_QT_HEADER = re.compile(r"Q[A-Z]\w*$|Qt\w*/")
THIRD_PARTY_PREFIXES = (
    "gmsh",
    "TopoDS",
    "TopTools",
    "TopExp",
    "TopAbs",
    "BRep",
    "Standard",
    "gp_",
    "STEP",
    "STL",
    "Geom",
    "TColgp",
    "TColStd",
    "Poly",
    "Precision",
    "Bnd",
    "Interface",
    "ShapeFix",
    "ShapeUpgrade",
    "IGES",
    "Message",
    "XSControl",
    "openblas",
    "cblas",
    "lapack",
    "omp",
    "GL/",
    "Quantity",
    "BOPAlgo",
    "Extrema",
    "GC",
    "GProp",
    "Law",
    "IFSelect",
)

KEYWORDS = {
    "return",
    "delete",
    "else",
    "case",
    "goto",
    "throw",
    "new",
    "using",
    "typedef",
    "friend",
    "public",
    "private",
    "protected",
    "emit",
    "operator",
    "if",
    "for",
    "while",
    "switch",
    "sizeof",
}


@dataclass
class ModuleStats:
    """Aggregated counts for one module."""

    name: str
    files: int = 0
    headers: int = 0
    lines: int = 0
    counters: dict[str, Counter] = field(default_factory=dict)
    count_groups: set[str] = field(default_factory=set)

    def add(self, group: str, key: str, amount: int = 1) -> None:
        """Add ``amount`` to ``key`` in a competing-alternatives group."""
        self.counters.setdefault(group, Counter())[key] += amount

    def add_count(self, group: str, key: str, amount: int = 1) -> None:
        """Add ``amount`` to ``key`` in an absolute-count group."""
        self.count_groups.add(group)
        self.add(group, key, amount)


def strip_comments_and_strings(text: str) -> str:
    """Remove comments and string/char literals, keeping line structure."""

    def blank(match: re.Match[str]) -> str:
        return "\n" * match.group(0).count("\n")

    text = RE_BLOCK_COMMENT.sub(blank, text)
    text = RE_LINE_COMMENT.sub("", text)
    text = RE_STRING.sub('""', text)
    return RE_CHAR.sub("''", text)


def iter_sources(module: Path) -> list[Path]:
    """Return all C++ sources of a module, sorted for reproducible output."""
    return sorted(
        p for p in module.rglob("*") if p.suffix in SOURCE_SUFFIXES and p.is_file()
    )


def indentation_kind(line: str) -> str | None:
    """Classify the leading whitespace of an indented, non-empty line."""
    if not line.strip() or not line.startswith((" ", "\t")):
        return None
    if line.startswith("\t"):
        return "Tab"
    indent = len(line) - len(line.lstrip(" "))
    return "Leerzeichen, Vielfaches von 4" if indent % TAB_WIDTH == 0 else "Leerzeichen, sonst"


def measure_whitespace(stats: ModuleStats, line: str) -> None:
    """Trailing whitespace and tabs of a single raw line."""
    if line.rstrip() != line:
        stats.add_count("Leerraum", "Trailing Whitespace")
    if "\t" in line:
        stats.add_count("Leerraum", "Zeile mit Tab")


def measure_line(stats: ModuleStats, line: str) -> None:
    """Line length, whitespace and indentation of a single raw line."""
    width = len(line.expandtabs(TAB_WIDTH))
    for limit in LINE_LENGTH_LIMITS:
        if width > limit:
            stats.add_count("Zeilenlänge", f"> {limit} Zeichen")
    measure_whitespace(stats, line)
    kind = indentation_kind(line)
    if kind:
        stats.add("Einrückung", kind)


def measure_lines(stats: ModuleStats, raw: str) -> None:
    """Indentation, line length and whitespace metrics on raw text."""
    for line in raw.splitlines():
        stats.lines += 1
        measure_line(stats, line)


def measure_file_level(stats: ModuleStats, path: Path, raw: str) -> None:
    """License header, file naming, comment style and inline getters."""
    head = "\n".join(raw.splitlines()[:LICENSE_SCAN_LINES])
    stats.add(
        "Lizenzkopf",
        "GPL-Kopf (erste 30 Zeilen)"
        if "GNU General Public License" in head
        else "kein GPL-Kopf",
    )
    stats.add(
        "Dateinamen",
        "nur Kleinbuchstaben"
        if path.name == path.name.lower()
        else "mit Großbuchstaben",
    )
    comment_counts = {
        "/** ... */ (Doxygen-Block)": RE_DOXY_BLOCK,
        "/**< bzw. ///< (Member-Doku)": RE_DOXY_MEMBER,
        "/// (Dreifach-Slash)": RE_DOXY_TRIPLE,
        "@brief": RE_BRIEF_AT,
        "\\brief": RE_BRIEF_BACKSLASH,
        "// ganze Kommentarzeile": RE_LINE_COMMENT_ONLY,
        "auskommentierter Code (// ...;)": RE_COMMENTED_CODE,
    }
    for label, pattern in comment_counts.items():
        stats.add_count("Kommentare", label, len(pattern.findall(raw)))
    stats.add(
        "Einzeiler-Rumpf",
        "{return m_x;} (eng)",
        len(RE_BRACE_INLINE_TIGHT.findall(raw)),
    )
    stats.add(
        "Einzeiler-Rumpf",
        "{ return m_x; } (mit Leerzeichen)",
        len(RE_BRACE_INLINE_SPACED.findall(raw)),
    )


def measure_code_patterns(stats: ModuleStats, code: str) -> None:
    """Apply all regex groups to comment-free code."""
    for group, patterns in COMPETING_PATTERNS.items():
        for label, pattern in patterns.items():
            stats.add(group, label, len(re.findall(pattern, code, re.MULTILINE)))
    for group, patterns in COUNT_PATTERNS.items():
        for label, pattern in patterns.items():
            stats.add_count(group, label, len(re.findall(pattern, code, re.MULTILINE)))


def pointer_member_kind(stem: str) -> str:
    """Classify the name of a pointer member after its m_/s_ prefix."""
    if re.match(r"p[A-Z]", stem):
        return "m_pName (m_pFoil)"
    if re.match(r"p[a-z]{1,4}[A-Z]", stem):
        return "m_p + Widget-Kürzel (m_ppbOK, m_pchShow)"
    return "ohne p"


def member_scope(name: str) -> str:
    """Return the scope prefix of a member name: m_, s_ or none."""
    for prefix in ("m_", "s_"):
        if name.startswith(prefix):
            return prefix
    return "ohne m_/s_"


def classify_member(name: str, type_name: str, ptr: str) -> list[tuple[str, str]]:
    """Return (group, key) pairs for one data member declaration."""
    scope = member_scope(name)
    result = [("Member-Präfix", scope)]
    stem = name[2:]
    if scope == "ohne m_/s_":
        return result
    if ptr.startswith("*"):
        result.append(("Zeiger-Member", pointer_member_kind(stem)))
    elif type_name == "bool":
        result.append(("Bool-Member", "m_bName" if re.match(r"b[A-Z]", stem) else "ohne b"))
    return result


def measure_parameters(stats: ModuleStats, code: str) -> None:
    """Prefix conventions for pointer and bool parameters."""
    for match in RE_POINTER_PARAM.finditer(code):
        prefixed = "p-Präfix" if re.match(r"p[A-Z]", match.group("name")) else "ohne p-Präfix"
        numeric = RE_NUMERIC_POINTER.search(match.group(0))
        group = "Zeiger-Parameter (Zahlen-Array double*/int*)" if numeric else "Zeiger-Parameter (Objekt)"
        stats.add(group, prefixed)
    for match in RE_BOOL_PARAM.finditer(code):
        prefixed = re.match(r"b[A-Z]", match.group("name"))
        stats.add("Bool-Parameter", "b-Präfix (bMeta)" if prefixed else "ohne b-Präfix")


def class_name_kind(name: str) -> str:
    """Classify a class/struct name."""
    if name.isupper():
        return "GROSS"
    if name[0].isupper():
        return "PascalCase"
    return "beginnt klein (z. B. gl3dView, fl5Color)"


class ScopeTracker:
    """Line-based brace scanner that knows whether a line is inside a class body."""

    def __init__(self) -> None:
        self.stack: list[str] = []
        self.pending = ""

    def current(self) -> str:
        """Return "class", "struct" or "other" for the innermost open scope."""
        return self.stack[-1] if self.stack else "other"

    def feed(self, line: str) -> None:
        """Update the scope stack with the braces of one line."""
        opener = RE_TYPE_OPEN.match(line)
        if opener and "enum" not in line:
            self.pending = opener.group("kind")
        for char in (c for c in line if c in "{}"):
            self.brace(char)

    def brace(self, char: str) -> None:
        """Open or close one scope."""
        if char == "{":
            self.stack.append(self.pending or "other")
            self.pending = ""
        elif self.stack:
            self.stack.pop()


def iter_class_members(code: str) -> list[tuple[str, re.Match[str]]]:
    """Return (class|struct, match) for declarations directly inside a class body.

    Declarations in function bodies, namespaces or enums are skipped.
    """
    members: list[tuple[str, re.Match[str]]] = []
    scope = ScopeTracker()
    for line in code.splitlines():
        kind = scope.current()
        match = RE_MEMBER_DECL.fullmatch(line.rstrip()) if kind != "other" else None
        if match:
            members.append((kind, match))
        scope.feed(line)
    return members


def member_entries(code: str) -> list[tuple[str, str]]:
    """Return (group, key) for all data members; struct prefixes are marked."""
    entries: list[tuple[str, str]] = []
    for kind, match in iter_class_members(code):
        if match.group("type") in KEYWORDS:
            continue
        pairs = classify_member(match.group("name"), match.group("type"), match.group("ptr") or "")
        entries.extend(mark_struct_prefix(kind, group, key) for group, key in pairs)
    return entries


def mark_struct_prefix(kind: str, group: str, key: str) -> tuple[str, str]:
    """Mark member-prefix entries of structs so they can be told apart from classes."""
    if kind == "struct" and group == "Member-Präfix":
        return group, f"{key} (struct)"
    return group, key


def measure_members(stats: ModuleStats, code: str) -> None:
    """Prefix conventions of data members in class and struct bodies."""
    for group, key in member_entries(code):
        stats.add(group, key)


def is_method_name(name: str) -> bool:
    """True for real method names (no keywords, Qt macros or operators)."""
    return name not in KEYWORDS and not name.startswith(("Q_", "operator"))


def getter_kind(name: str) -> str:
    """Classify a ``name() const`` getter by its get prefix."""
    return "get-Präfix (getX)" if re.match(r"get[A-Z]", name) else "ohne get (x())"


def method_kind(name: str) -> str:
    """Classify a method name by its first letter."""
    return "beginnt klein (camelCase)" if name[0].islower() else "beginnt groß"


def measure_methods(stats: ModuleStats, code: str) -> None:
    """Getter prefixes and first letter of method names."""
    for match in RE_GETTER_DECL.finditer(code):
        if is_method_name(match.group("name")):
            stats.add("Getter (name() const)", getter_kind(match.group("name")))
    for match in RE_METHOD_DECL.finditer(code):
        if is_method_name(match.group("name")):
            stats.add("Methodennamen", method_kind(match.group("name")))


def measure_header_names(stats: ModuleStats, code: str) -> None:
    """Naming conventions for classes, members and methods in headers."""
    for match in RE_CLASS_DECL.finditer(code):
        stats.add("Klassennamen", class_name_kind(match.group("name")))
    measure_members(stats, code)
    measure_methods(stats, code)


def blank_lines_above(lines: list[str], line_no: int) -> int:
    """Count blank lines above ``line_no``, skipping a directly preceding comment."""
    while line_no > 0 and RE_COMMENT_LINE.match(lines[line_no - 1]):
        line_no -= 1
    blanks = 0
    while line_no - blanks - 1 >= 0 and not lines[line_no - blanks - 1].strip():
        blanks += 1
    return blanks


def measure_function_spacing(stats: ModuleStats, raw: str) -> None:
    """Blank lines before out-of-class function definitions in .cpp files."""
    lines = raw.splitlines()
    for match in RE_FUNC_DEF_CPP.finditer(raw):
        blanks = blank_lines_above(lines, raw.count("\n", 0, match.start()))
        label = f"{MAX_BLANK_BUCKET}+" if blanks >= MAX_BLANK_BUCKET else str(blanks)
        stats.add("Leerzeilen vor Funktionsdefinition (.cpp)", label)


def include_kind(bracket: str, target: str) -> str:
    """Classify an include target as std (S), Qt (Q), third-party (X) or project (P)."""
    if bracket == '"':
        return "P"
    if RE_QT_HEADER.match(target):
        return "Q"
    if "." not in target:
        return "S"
    if target.startswith(THIRD_PARTY_PREFIXES):
        return "X"
    return "P"


def include_group_sequence(includes: list[tuple[str, str]]) -> str:
    """Collapse the include list to its sequence of groups, e.g. "S,P"."""
    order: list[str] = []
    for kind in (include_kind(bracket, target) for bracket, target in includes):
        if not order or order[-1] != kind:
            order.append(kind)
    return ",".join(order) if len(order) <= MAX_ORDER_GROUPS else "stärker gemischt"


def own_header_position(path: Path, includes: list[tuple[str, str]]) -> str:
    """Where a .cpp file includes its own header."""
    targets = [t.rsplit("/", 1)[-1] for _, t in includes]
    own = path.with_suffix(".h").name
    if own not in targets:
        return "nicht inkludiert"
    return "erstes Include" if targets.index(own) == 0 else "nach anderen Includes"


def measure_includes(stats: ModuleStats, path: Path, raw: str) -> None:
    """Order of include groups and position of the own header in .cpp files."""
    includes = RE_INCLUDE.findall(raw)
    if not includes:
        return
    stats.add("Include-Gruppenfolge (S=std Q=Qt X=extern P=Projekt)", include_group_sequence(includes))
    if path.suffix == ".cpp":
        stats.add("Eigener Header in .cpp", own_header_position(path, includes))


def measure_module(module: Path) -> ModuleStats:
    """Collect all metrics for one module directory."""
    stats = ModuleStats(module.name)
    for path in iter_sources(module):
        raw = path.read_text(encoding="utf-8", errors="replace")
        code = strip_comments_and_strings(raw)
        is_header = path.suffix == ".h"
        stats.files += 1
        stats.headers += int(is_header)
        measure_lines(stats, raw)
        measure_file_level(stats, path, raw)
        measure_code_patterns(stats, code)
        measure_parameters(stats, code)
        measure_includes(stats, path, raw)
        if is_header:
            measure_header_names(stats, code)
        else:
            measure_function_spacing(stats, raw)
    return stats


def format_cell(stats: ModuleStats, group: str, key: str) -> str:
    """Render one table cell: share in percent or count per kLOC."""
    counter = stats.counters.get(group, Counter())
    value = counter[key]
    if group in stats.count_groups:
        return (
            f"{value} ({1000 * value / stats.lines:.1f}/kLOC)" if stats.lines else "0"
        )
    total = sum(counter.values())
    return f"{value} ({100 * value / total:.0f} %)" if total else "–"


def table_keys(group: str, all_stats: list[ModuleStats]) -> list[str]:
    """All keys of a group across modules, in first-seen order."""
    keys: list[str] = []
    for stats in all_stats:
        keys.extend(k for k in stats.counters.get(group, Counter()) if k not in keys)
    return keys


def format_table(group: str, all_stats: list[ModuleStats]) -> str:
    """Render one metric group as a Markdown table."""
    rows = [
        "| " + group + " | " + " | ".join(s.name for s in all_stats) + " |",
        "|---" * (len(all_stats) + 1) + "|",
    ]
    for key in table_keys(group, all_stats):
        rows.append(f"| {key} | " + " | ".join(format_cell(s, group, key) for s in all_stats) + " |")
    return "\n".join(rows)


def render_report(all_stats: list[ModuleStats]) -> str:
    """Render the overview and all metric tables as Markdown."""
    parts = ["| Modul | Dateien | Header | Zeilen |\n|---|---|---|---|"]
    parts[0] += "".join(
        f"\n| {s.name} | {s.files} | {s.headers} | {s.lines} |" for s in all_stats
    )
    groups: list[str] = []
    for stats in all_stats:
        groups.extend(g for g in stats.counters if g not in groups)
    parts.extend(format_table(group, all_stats) for group in groups)
    return "\n\n".join(parts) + "\n"


def main(argv: list[str]) -> int:
    """Measure the given (or default) modules and write the report to stdout."""
    modules = argv or list(DEFAULT_MODULES)
    missing = [m for m in modules if not Path(m).is_dir()]
    if missing:
        sys.stderr.write(f"Modul-Verzeichnis nicht gefunden: {', '.join(missing)}\n")
        return 2
    sys.stdout.write(render_report([measure_module(Path(m)) for m in modules]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
