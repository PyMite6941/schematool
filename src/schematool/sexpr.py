"""A tiny reader and writer for KiCad's S-expression files.

KiCad stores schematics and symbol libraries as nested lists, like
``(symbol "R" (pin passive line (at 0 3.81 270)))``. We read them into
plain Python lists so the rest of the code can walk them easily.

- A list in the file becomes a Python ``list``.
- A quoted string becomes a ``QStr`` (a ``str`` that remembers its quotes).
- Anything else (numbers, keywords like ``passive``) becomes a plain ``str``.
"""

from __future__ import annotations


class QStr(str):
    """A string that was written with quotes, so we write it back with quotes."""


def parse(text: str):
    """Parse S-expression text and return the first top-level list."""
    pos = 0
    n = len(text)
    stack: list[list] = []
    result = None

    while pos < n:
        ch = text[pos]
        if ch in " \t\r\n":
            pos += 1
        elif ch == "(":
            stack.append([])
            pos += 1
        elif ch == ")":
            done = stack.pop()
            if stack:
                stack[-1].append(done)
            else:
                result = done
                break
            pos += 1
        elif ch == '"':
            pos += 1
            chars = []
            while text[pos] != '"':
                if text[pos] == "\\":
                    pos += 1
                    esc = text[pos]
                    chars.append({"n": "\n", "t": "\t"}.get(esc, esc))
                else:
                    chars.append(text[pos])
                pos += 1
            pos += 1
            stack[-1].append(QStr("".join(chars)))
        else:
            start = pos
            while pos < n and text[pos] not in ' \t\r\n()"':
                pos += 1
            stack[-1].append(text[start:pos])
    if result is None:
        raise ValueError("no complete S-expression found")
    return result


def _quote(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def _atom(x) -> str:
    if isinstance(x, QStr):
        return _quote(x)
    if isinstance(x, bool):
        return "yes" if x else "no"
    if isinstance(x, float):
        return fmt_num(x)
    return str(x)


def fmt_num(v: float) -> str:
    """Write a number the way KiCad likes: no trailing zeros, no -0."""
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def dumps(expr, indent: int = 0) -> str:
    """Turn a nested list back into S-expression text (readable, indented)."""
    if not isinstance(expr, list):
        return _atom(expr)
    pad = "  " * indent
    head_atoms = []
    children = []
    for item in expr:
        if isinstance(item, list) and not children and _is_short(item):
            head_atoms.append(dumps(item, 0))
        elif isinstance(item, list):
            children.append(item)
        elif children:
            # an atom after a nested list: keep order by treating it as a child
            children.append(item)
        else:
            head_atoms.append(_atom(item))
    out = "(" + " ".join(head_atoms)
    for child in children:
        out += "\n" + pad + "  " + dumps(child, indent + 1)
    if children:
        out += "\n" + pad
    return out + ")"


def _is_short(item: list) -> bool:
    return all(not isinstance(x, list) for x in item) and len(item) <= 6


def find(expr: list, key: str):
    """Return the first child list whose first word is ``key``."""
    for item in expr:
        if isinstance(item, list) and item and item[0] == key:
            return item
    return None


def find_all(expr: list, key: str):
    """Return every child list whose first word is ``key``."""
    return [i for i in expr if isinstance(i, list) and i and i[0] == key]
