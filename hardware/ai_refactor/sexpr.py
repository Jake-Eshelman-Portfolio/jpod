"""Lossless S-expression reader/writer for KiCad files (stdlib only).

Every byte of the input is kept: whitespace before each element and before each
closing paren is stored on the tree, so `dump(parse(text)) == text` exactly.
Edited or newly created nodes are written in KiCad's own style (tab indents).

Tree:
    Node(items=[Atom | Node, ...])   items[0] is usually the head atom, e.g. 'wire'
    Atom(raw)                        raw text: symbol, number or "quoted string"
Each element has `.pre` (whitespace before it); a Node also has `.post`
(whitespace before its ')').
"""
import re

__all__ = ["Atom", "Node", "parse", "dump", "atom", "node", "q"]

_TOKEN = re.compile(r'\s+|\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+', re.S)


class Atom:
    __slots__ = ("raw", "pre")

    def __init__(self, raw, pre=" "):
        self.raw = raw
        self.pre = pre

    @property
    def value(self):
        """Python value: unquoted string, or the raw text for symbols/numbers."""
        r = self.raw
        if len(r) >= 2 and r[0] == '"' and r[-1] == '"':
            return re.sub(r'\\(.)', lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), r[1:-1])
        return r

    def num(self):
        return float(self.raw)

    def __repr__(self):
        return f"Atom({self.raw!r})"


class Node:
    __slots__ = ("items", "pre", "post")

    def __init__(self, items=None, pre="", post=""):
        self.items = items if items is not None else []
        self.pre = pre
        self.post = post

    # ---- queries -------------------------------------------------------
    @property
    def head(self):
        return self.items[0].raw if self.items and isinstance(self.items[0], Atom) else None

    def children(self, head=None):
        return [c for c in self.items if isinstance(c, Node) and (head is None or c.head == head)]

    def first(self, head):
        for c in self.items:
            if isinstance(c, Node) and c.head == head:
                return c
        return None

    def atoms(self):
        """Atoms after the head."""
        return [c for c in self.items[1:] if isinstance(c, Atom)]

    def arg(self, i=0):
        a = self.atoms()
        return a[i].value if i < len(a) else None

    def nums(self):
        out = []
        for a in self.atoms():
            try:
                out.append(float(a.raw))
            except ValueError:
                pass
        return out

    def prop(self, name):
        """Value of (property "name" "value" ...)."""
        for p in self.children("property"):
            if p.arg(0) == name:
                return p.arg(1)
        return None

    def walk(self):
        yield self
        for c in self.items:
            if isinstance(c, Node):
                yield from c.walk()

    # ---- edits ---------------------------------------------------------
    def set_nums(self, values, start=0):
        """Replace numeric atoms (after the head) starting at index `start`."""
        atoms = self.atoms()
        for i, v in enumerate(values):
            atoms[start + i].raw = fmt(v)

    def remove(self, child):
        self.items.remove(child)

    def append(self, child, depth):
        """Append a child Node formatted at `depth` (tab count of this node's children)."""
        _reindent(child, depth)
        # keep this node's closing paren on its own line if it was
        self.items.append(child)
        if "\n" not in self.post and any(isinstance(c, Node) and "\n" in c.pre for c in self.items):
            self.post = "\n" + "\t" * (depth - 1)

    def __repr__(self):
        return f"Node({self.head!r}, {len(self.items)} items)"


def fmt(v):
    """Format a number the way KiCad does (no trailing zeros)."""
    if isinstance(v, str):
        return v
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def q(s):
    """Quote a string as a KiCad string atom."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def atom(v):
    return Atom(fmt(v) if not isinstance(v, str) else v)


def node(head, *items):
    """Build a Node: node('xy', 1.27, 2.54) or node('stroke', node('width', 0))."""
    out = Node([Atom(head, pre="")])
    for it in items:
        out.items.append(it if isinstance(it, (Node, Atom)) else atom(it))
    return out


def _reindent(n, depth):
    """Lay out a new node KiCad-style: child lists on new lines, small leaf lists inline."""
    n.pre = "\n" + "\t" * depth
    kids = n.children()
    inline = all(not c.children() for c in kids) and len(kids) <= 1 and n.head in ("xy",)
    for c in n.items[1:]:
        if isinstance(c, Atom):
            c.pre = " "
        elif _is_leaf(c):
            c.pre = " " if n.head == "pts" and c.head == "xy" else "\n" + "\t" * (depth + 1)
            for a in c.items[1:]:
                if isinstance(a, Atom):
                    a.pre = " "
            c.post = ""
        else:
            _reindent(c, depth + 1)
    if n.head == "pts":
        for c in n.items[1:]:
            c.pre = " " if c is not n.items[1] else "\n" + "\t" * (depth + 1)
        n.post = "\n" + "\t" * depth
    elif any(isinstance(c, Node) and "\n" in c.pre for c in n.items):
        n.post = "\n" + "\t" * depth
    else:
        n.post = ""


def _is_leaf(n):
    return not n.children()


def parse(text):
    """Parse KiCad text. Returns a root Node; dump(root) reproduces text exactly."""
    root = Node([])
    stack = [root]
    pending = ""
    pos = 0
    for m in _TOKEN.finditer(text):
        if m.start() != pos:
            raise ValueError(f"unparseable text at offset {pos}")
        pos = m.end()
        tok = m.group()
        if tok.isspace():
            pending += tok
        elif tok == "(":
            n = Node([], pre=pending)
            pending = ""
            stack[-1].items.append(n)
            stack.append(n)
        elif tok == ")":
            if len(stack) == 1:
                raise ValueError("unbalanced ')'")
            n = stack.pop()
            n.post = pending
            pending = ""
        else:
            stack[-1].items.append(Atom(tok, pre=pending))
            pending = ""
    if pos != len(text):
        raise ValueError(f"unparseable text at offset {pos}")
    if len(stack) != 1:
        raise ValueError("unbalanced '('")
    root.post = pending
    return root


def dump(n):
    """Text of a parsed file (root) or of a single node."""
    out = []
    _dump(n, out, is_root=isinstance(n, Node) and n.head is None)
    return "".join(out)


def _dump(n, out, is_root=False):
    if isinstance(n, Atom):
        out.append(n.pre + n.raw)
        return
    if is_root:
        for c in n.items:
            _dump(c, out)
        out.append(n.post)
        return
    out.append(n.pre + "(")
    for c in n.items:
        _dump(c, out)
    out.append(n.post + ")")
