#!/usr/bin/env python3
"""List the types and functions each code file declares, so a finding can target one by name.

Two reviewers who report the same fault should write the same target, or the
fault is counted twice. This script gives every reviewer the same list to
choose from:

    symbols.py <path> [<path> ...]

It prints one JSON object, with one entry per argument in argument order:

    {"symbols": [{"path": "<path>", "names": ["<name>", ...]}, ...], "fnv": "<checksum>"}

A name is in dotted form: `Type`, `Type.member`, `Outer.Inner.member`, or a
bare `name` for a top-level function. The list holds types (class, struct,
interface, enum, trait, module) and functions and methods, in order of
declaration and without repeats; fields, properties, constants, parameters and
local names are left out, because a fault is targeted at the code that holds it.

Python is read with :mod:`ast`. C#, TypeScript and JavaScript, Rust, Go and Ruby
are read with regular expressions, so the script needs no parser that is not in
the standard library. The regular expressions read ordinary code, not every
corner of each grammar; a name they miss only means a reviewer's target stays
as written. A file with any other extension, a missing file and a file that
cannot be decoded or parsed get an empty list, and the script still exits 0.

The checksum is FNV-1a over the `symbols` value in canonical JSON, made the way
:mod:`verify` makes its own, so a run script can tell that the agent relaying
this output did not change it. Serves FR-12.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
import re
import sys

from validate_plan import fnv1a

LANGUAGES = {
    ".py": "python", ".cs": "csharp", ".rs": "rust", ".go": "go", ".rb": "ruby",
    ".ts": "js", ".tsx": "js", ".js": "js", ".mjs": "js", ".cjs": "js", ".jsx": "js",
}
"""The language each file extension is read as; any other extension has no names."""

LINE_COMMENT = r"//[^\n]*"
"""[inferred] A `//` comment, up to the end of its line."""
BLOCK_COMMENT = r"/\*.*?\*/"
"""[inferred] A `/* ... */` comment, which may span lines."""
DOUBLE_QUOTED = r'"(?:\\.|[^"\\\n])*"'
"""[inferred] A double-quoted string on one line, with backslash escapes."""
SINGLE_QUOTED = r"'(?:\\.|[^'\\\n])*'"
"""[inferred] A single-quoted string or character on one line, with backslash escapes."""
NOISE = {
    "csharp": re.compile("|".join([LINE_COMMENT, BLOCK_COMMENT, r'@"(?:""|[^"])*"', DOUBLE_QUOTED,
                                   SINGLE_QUOTED]), re.S),
    # A template literal is not here: its `${...}` can nest, so :func:`blank_js` reads it.
    "js": re.compile("|".join([LINE_COMMENT, BLOCK_COMMENT, DOUBLE_QUOTED, SINGLE_QUOTED]), re.S),
    # A Rust quote that is not one character then a quote is a lifetime, not a literal.
    "rust": re.compile("|".join([LINE_COMMENT, BLOCK_COMMENT, r'"(?:\\.|[^"\\])*"', r"'(?:\\.|[^'\\\n])'"]),
                       re.S),
    "go": re.compile("|".join([LINE_COMMENT, BLOCK_COMMENT, DOUBLE_QUOTED, SINGLE_QUOTED, r"`[^`]*`"]), re.S),
    "ruby": re.compile("|".join([r"#[^\n]*", DOUBLE_QUOTED, SINGLE_QUOTED])),
}
"""Comments and string literals per language, blanked by :func:`blank` before reading so their text declares nothing."""
JS_TEMPLATE_STEP = re.compile(r"\\.|`|\$\{", re.S)
"""Inside a JavaScript template literal's text: an escaped character, the closing backtick, or the start of a `${...}`."""
JS_REGEX = (r"(?:(?<=[(,=:\[!&|?{;])|(?<=[(,=:\[!&|?{;] )|(?<=\breturn ))"
            r"/(?![/*])(?:\\.|\[(?:\\.|[^\]\\\n])*\]|[^/\\\n\[])+/")
"""[inferred] A JavaScript regular expression literal: a `/` where a value can start, up to its
closing `/` on the same line. A value can start directly after, or one space after, one of
`( , = : [ ! & | ? { ;`, or exactly one space after `return`. A `/` after a name, a number or a
closing bracket is a division and does not match. Nor does a `/` that starts a line or follows
any other operator, so a literal written there is read as code.
"""
JS_CODE_STEP = re.compile("|".join([NOISE["js"].pattern, JS_REGEX, r"[`{}]"]), re.S)
"""In JavaScript code: a comment, a quoted string or a regular expression literal, the backtick
that opens a template literal, or a brace. The regular expression literal is stepped over whole
because a quote or backtick inside it opens nothing.
"""

KEYWORDS = {"if", "for", "foreach", "while", "switch", "catch", "using", "lock", "fixed", "return",
            "new", "typeof", "sizeof", "nameof", "base", "this", "function", "await", "throw", "do", "else"}
"""Words that can stand before a parenthesis without naming a method."""

CS_NAMESPACE = re.compile(r"\bnamespace\s+[\w.]+\s*$")
"""[inferred] A C# header that ends with a namespace declaration, which opens a block of top-level declarations."""
CS_TYPE = re.compile(r"\b(?:class|struct|interface|enum|record)\s+(?:class\s+|struct\s+)?(\w+)")
"""[inferred] A C# class, struct, interface, enum or record (also `record class` and `record struct`);
group 1 is its name.
"""
CS_METHOD = re.compile(r"^\s*(?:\[[^\]]*\]\s*)*[\w<>\[\],.?\s]*?\b(\w+)\s*(?:<[\w\s,.?\[\]<>]*>)?\s*\(")
"""[inferred] A C# member header with a parameter list; group 1 is the name before the `(`, which
:data:`KEYWORDS` rules out when it is a statement.
"""
# The JavaScript patterns match at the start of any line (re.M), because a file written without
# semicolons has nothing else to mark where a declaration starts.
JS_TYPE = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:abstract\s+)?"
                     r"(class|interface|enum|namespace|module)\s+(\w+)", re.M)
"""[inferred] A JavaScript or TypeScript class, interface, enum, namespace or module; group 1 is the
kind and group 2 the name.
"""
JS_FUNCTION = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:declare\s+)?(?:async\s+)?function\s*\*?\s*(\w+)",
                         re.M)
"""[inferred] A `function` declaration, with any of export, default, declare, async and a generator
star; group 1 is its name.
"""
# The variable's type stays on one line, so a `let a: T` with no value cannot take the next line's `=`.
JS_ARROW = re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*(?::[^=\n]+)?=\s*(?:async\s*)?"
                      r"(?:function\b|(?:\([^()]*\)|\w+)\s*(?::[^=]+)?=>)", re.M)
"""[inferred] A `const`, `let` or `var` whose value is an arrow function or a function expression;
group 1 is its name.
"""
JS_METHOD = re.compile(r"^\s*(?:@\w+(?:\([^)]*\))?\s*)*(?:(?:public|private|protected|static|readonly|async|"
                       r"abstract|override|declare|get|set)\s+)*\*?\s*#?(\w+)\s*\??\s*(?:<[\w\s,.?\[\]<>]*>)?\s*\(",
                       re.M)
"""[inferred] A class or interface member with a parameter list, after any decorators and modifiers;
group 1 is its name.
"""
JS_CONTINUES = ("=", "=>", ",", "(", "[", ":", "?", "|", "&", "+", "-", "*", "<", ".")
"""Line endings that say a JavaScript statement goes on, so the next line starts no declaration."""
RS_FN = re.compile(r"\bfn\s+(\w+)")
"""[inferred] A Rust `fn`; group 1 is its name."""
RS_TYPE = re.compile(r"\b(struct|enum|trait|union|mod)\s+(\w+)")
"""[inferred] A Rust struct, enum, trait, union or mod; group 1 is the kind and group 2 the name."""
RS_IMPL = re.compile(r"\bimpl\b\s*(?:<.*?>)?\s*(?:.*?\bfor\s+)?[&\s]*(?:dyn\s+)?(?:\w+::)*(\w+)", re.S)
"""[inferred] A Rust `impl` header; group 1 is the type the block implements for, without its path."""
GO_TYPE = re.compile(r"\btype\s+(\w+)\s*(?:\[[^\]]*\])?\s+(struct|interface)\s*$")
"""[inferred] A Go struct or interface type declaration; group 1 is its name and group 2 says which of
the two it is.
"""
GO_FUNC = re.compile(r"\bfunc\s+(?:\(([^)]*)\)\s*)?(\w+)\s*(?:\[[^\]]*\])?\s*\([^{]*$")
"""[inferred] A Go `func` header; group 1 is the receiver of a method, when there is one, and group 2 the name."""
GO_RECEIVER = re.compile(r"(\w+)\s*(?:\[[^\]]*\])?\s*$")
"""[inferred] The type name at the end of a Go receiver, without its type parameters."""
GO_IFACE_METHOD = re.compile(r"^\s*(\w+)\s*\(")
"""[inferred] A method line inside a Go interface; group 1 is its name."""
RB_TYPE = re.compile(r"^\s*(class|module)\s+(?!<<)([\w:]+)")
"""[inferred] A Ruby `class` or `module` line other than `class << self`; group 2 is its name, which may hold `::`."""
RB_SINGLETON = re.compile(r"^\s*class\s*<<\s*self\b")
"""[inferred] A Ruby `class << self` line, whose methods belong to the enclosing type."""
RB_DEF = re.compile(r"^\s*def\s+(self\.)?([A-Za-z_]\w*[?!=]?|[^\s\w(;]+)")
"""[inferred] A Ruby `def` line; group 1 is `self.` on a singleton method and group 2 the method or operator name."""
RB_ENDLESS = re.compile(r"^\s*def\s+\S+?(?:\([^)]*\))?\s*=(?!=)")
"""[inferred] A Ruby endless method (`def name = value`), which has no `end` to pair with."""
RB_OPENER = re.compile(r"(?:^\s*|=\s*)(?:if|unless|while|until|case|begin|for)\b|\bdo\b(?:\s*\|[^|]*\|)?")
"""[inferred] A Ruby keyword that opens a block closed by `end` and declares nothing: `if`, `unless`,
`while`, `until`, `case`, `begin` or `for` at the start of a line or after `=`, or a `do`.
"""
RB_END = re.compile(r"\bend\b")
"""[inferred] A Ruby `end` keyword."""


def blank(noise):
    """Replace the text of a comment or literal with spaces, keeping its newlines so line breaks stay put.

    A literal keeps a `"` in its first place, so the code around it still sees
    a value there. Without it, `const NAME = 'x'` would end with `=` and read
    as a statement that goes on, hiding a declaration on the next line or
    lending its name to it. A quote is used because no pattern reads one as
    part of a name. A comment is not a value and leaves nothing behind. A
    JavaScript regular expression literal also starts with `/` but is a value,
    so a comment is told by its first two characters.
    """
    blanked = re.sub(r"[^\n]", " ", noise)
    return blanked if noise.startswith(("//", "/*", "#")) else '"' + blanked[1:]


def js_template_end(text, start):
    """Return the index just after the template literal whose text starts at `start`, or None when it never closes.

    A `${...}` holds code, which can hold braces, quoted strings, comments and
    further template literals, so the end cannot be found by looking for the
    next backtick: in `${on ? `'` : ''}` that would pair the wrong backticks
    and let a quote swallow the real end. The text is walked instead. Inside
    a `${...}` braces are counted, strings, comments and regular expression
    literals are stepped over whole, and an inner backtick is read by a call
    to this same function.
    """
    pos = start
    while step := JS_TEMPLATE_STEP.search(text, pos):
        pos = step.end()
        if step.group() == "`":
            return pos
        if step.group() != "${":
            continue
        depth = 1
        while depth:
            code = JS_CODE_STEP.search(text, pos)
            if code is None:
                return None
            pos = code.end()
            if code.group() == "`":
                pos = js_template_end(text, pos)
                if pos is None:
                    return None
            elif code.group() in ("{", "}"):
                depth += 1 if code.group() == "{" else -1
    return None


def blank_js(text):
    """Blank the comments, strings, regular expression literals and template literals of JavaScript or TypeScript text.

    A template literal is blanked whole, with the code in its `${...}`, since
    that code is a value and declares nothing to list. A backtick that opens
    no closed template literal is left as written and reading goes on after
    it, so one stray backtick does not blank the rest of the file. Serves FR-12.
    """
    parts, pos = [], 0
    while pos < len(text):
        noise = JS_CODE_STEP.search(text, pos)
        if noise is None:
            break
        end = noise.end()
        if noise.group() == "`":
            end = js_template_end(text, end)
        if noise.group() in ("{", "}") or end is None:
            parts.append(text[pos:noise.end()])
            pos = noise.end()
            continue
        parts.append(text[pos:noise.start()] + blank(text[noise.start():end]))
        pos = end
    return "".join(parts) + text[pos:]


def python_names(text):
    """Read names from the syntax tree, skipping the bodies of functions, whose names are local."""
    names = []

    def walk(body, prefix):
        """Add the types and functions declared directly in one module or class body."""
        for node in body:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                full = f"{prefix}.{node.name}" if prefix else node.name
                names.append(full)
                if isinstance(node, ast.ClassDef):
                    walk(node.body, full)

    walk(ast.parse(text).body, "")
    return names


def js_declarations(header, mode):
    """List what a stretch of JavaScript or TypeScript declares, one (name, scope, child_mode) per declaration.

    Code written without semicolons has no `;` between one statement and the
    next declaration, so a header can hold several lines, and member lines of
    an interface end with a newline alone. Every line is therefore tried as
    the start of a declaration. A line is skipped when the text before it ends
    with one of :data:`JS_CONTINUES`, because it then continues a statement
    (an argument on its own line, the value of a field) and declares nothing.
    Counting parentheses was considered and left out: the header starts at the
    last brace, which can itself be inside an open parenthesis.

    The tuples mean what :func:`classify` returns. Serves FR-12.
    """
    found = []
    for pattern in (JS_TYPE, JS_FUNCTION, JS_ARROW) if mode == "top" else (JS_METHOD,):
        for match in pattern.finditer(header):
            if not header[:match.start()].rstrip().endswith(JS_CONTINUES):
                found.append((match.start(), pattern, match))
    declarations = []
    for _, pattern, match in sorted(found, key=lambda item: item[0]):
        if pattern is JS_TYPE:
            # A namespace holds top-level declarations; a class or interface holds members.
            inside = "top" if match.group(1) in ("namespace", "module") else "members"
            declarations.append((match.group(2), match.group(2), inside))
        elif match.group(1) not in KEYWORDS:
            declarations.append((match.group(1), None, None))
    return declarations


def classify(lang, header, mode, at_brace):
    """Say what the text before a `{`, `;` or Go interface line declares.

    JavaScript and TypeScript are read by :func:`js_declarations` instead,
    because one stretch of their text can declare more than one thing.

    Returns (name, scope, child_mode): the name to list or None, the name the
    opened block adds to the prefix of the names inside it or None, and how the
    inside is read. A child_mode of None means the block is a body or literal
    whose names are local and are not listed.
    """
    if lang == "csharp":
        if at_brace and CS_NAMESPACE.search(header):
            # A namespace is a naming prefix, not a declared type, so it adds nothing to the names.
            return None, None, "top"
        if match := CS_TYPE.search(header):
            return match.group(1), match.group(1), "members"
        if mode == "members" and (match := CS_METHOD.match(header)) and match.group(1) not in KEYWORDS:
            return match.group(1), None, None
    elif lang == "rust":
        # fn goes first, because a function's return type can be an `impl Trait`.
        if match := RS_FN.search(header):
            return match.group(1), None, None
        if match := RS_TYPE.search(header):
            return match.group(2), match.group(2), "members"
        if at_brace and (match := RS_IMPL.search(header)):
            # An impl block lists nothing itself; its methods take its type.
            return None, match.group(1), "members"
    elif lang == "go":
        if mode == "iface":
            match = GO_IFACE_METHOD.match(header)
            return (match.group(1), None, None) if match else None
        if match := GO_TYPE.search(header):
            return match.group(1), match.group(1), "iface" if match.group(2) == "interface" else None
        if match := GO_FUNC.search(header):
            if match.group(1) and (receiver := GO_RECEIVER.search(match.group(1))):
                return f"{receiver.group(1)}.{match.group(2)}", None, None
            return match.group(2), None, None
    return None


def brace_names(lang, text):
    """Read names from a brace language by walking its blocks with a stack of scopes.

    The text before each `{` says what the block is; a `}` closes the latest
    block. Names are listed only in blocks that declare things (the file,
    a namespace, a type), never inside a function body or a literal, which
    keeps local names out without parsing expressions. A `;` ends a declaration
    with no body, such as an interface method. In Go, whose interfaces end
    method lines with a newline, a newline inside an interface ends one too.

    JavaScript and TypeScript need no semicolons, so there the text before a
    `}` and the text after the last boundary are read as well, and one stretch
    can list several names (see :func:`js_declarations`). The last declaration
    of a stretch is the one the `{` after it opens.
    """
    names, stack = [], []
    prefix, mode, start = "", "top", 0
    # The empty match at the end of the text stands for the end of the file.
    for boundary in re.finditer(r"[{};\n]|\Z", text):
        char = boundary.group()
        if char == "\n" and mode != "iface":
            continue
        header, start = text[start:boundary.start()], boundary.end()
        found = []
        if mode and header.strip():
            if lang == "js":
                found = js_declarations(header, mode)
            elif char in ("{", ";", "\n") and (decl := classify(lang, header, mode, char == "{")):
                found = [decl]
        for name, _, _ in found:
            if name:
                names.append(f"{prefix}.{name}" if prefix else name)
        if char == "}":
            if stack:
                prefix, mode = stack.pop()
            continue
        _, scope, child_mode = found[-1] if found else (None, None, None)
        if char == "{":
            stack.append((prefix, mode))
            if scope:
                prefix = f"{prefix}.{scope}" if prefix else scope
            mode = child_mode
    return names


def ruby_names(text):
    """Read names from Ruby by pairing each block opener with its `end`, line by line.

    `class` and `module` open a type, `def` opens a method, and `if`, `do` and
    the other block keywords open a block that lists nothing. A `def self.name`
    or a `def` inside `class << self` is a method of the enclosing type.
    """
    names, stack = [], []
    prefix, mode = "", "top"
    for line in text.splitlines():
        opened = None
        if match := RB_TYPE.match(line):
            name = match.group(2).replace("::", ".")
            full = f"{prefix}.{name}" if prefix else name
            names.append(full)
            opened = (full, "top")
        elif RB_SINGLETON.match(line):
            opened = (prefix, "top")
        elif match := RB_DEF.match(line):
            if mode:
                names.append(f"{prefix}.{match.group(2)}" if prefix else match.group(2))
            if not RB_ENDLESS.match(line):
                opened = (prefix, None)
        if opened:
            stack.append((prefix, mode))
            prefix, mode = opened
        for _ in RB_OPENER.finditer(line):
            stack.append((prefix, mode))
        for _ in RB_END.finditer(line):
            if stack:
                prefix, mode = stack.pop()
    return names


def file_names(path, *, text=None):
    """Return the names one file declares, or [] when it cannot be read as a known language."""
    lang = LANGUAGES.get(Path(path).suffix.lower())
    if lang is None:
        return []
    try:
        if text is None:
            text = Path(path).read_bytes().decode("utf-8-sig")
        if lang == "python":
            names = python_names(text)
        else:
            text = blank_js(text) if lang == "js" else NOISE[lang].sub(lambda noise: blank(noise.group()), text)
            names = ruby_names(text) if lang == "ruby" else brace_names(lang, text)
    except (OSError, UnicodeDecodeError, SyntaxError, ValueError, RecursionError):
        return []
    # dict.fromkeys drops repeats, such as overloads, and keeps the first one's place.
    return list(dict.fromkeys(names))


def main(argv=None):
    """Print the symbols of every path given, with their checksum, and exit 0."""
    paths = sys.argv[1:] if argv is None else argv
    symbols = [{"path": path, "names": file_names(path)} for path in paths]
    canonical = json.dumps(symbols, sort_keys=True, ensure_ascii=True, separators=(",", ":"))
    print(json.dumps({"symbols": symbols, "fnv": fnv1a(canonical.encode("ascii"))}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
