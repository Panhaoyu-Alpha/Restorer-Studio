"""Parse vanilla /data get output as typed NBT, never as executable text."""

import math
import re
import unicodedata

from .nbt import Compound, NBTList

NUMBER = re.compile(
    r"([-+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]+)?)([bBsSlLfFdD]?)"
)
WORD = re.compile(r"[A-Za-z0-9._+-]+")
ESCAPES = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "b": "\b",
    "f": "\f",
    "s": " ",
    "\\": "\\",
    '"': '"',
    "'": "'",
}


class Reader:
    def __init__(self, text):
        self.text = text
        self.i = 0
        self.remaining = 150000

    def peek(self):
        while self.text[self.i : self.i + 1].isspace():
            self.i += 1
        return self.text[self.i : self.i + 1]

    def eat(self, ch):
        if self.peek() == ch:
            self.i += 1
            return True
        return False

    def error(self):
        raise ValueError(
            f"无法无损读取原版 SNBT（位置 {self.i}），请检查是否被截断或改写"
        )

    def word(self):
        m = WORD.match(self.text, self.i)
        if not m:
            self.error()
        self.i = m.end()
        return m[0]

    def string(self):
        q = self.peek()
        if q not in ('"', "'"):
            return self.word()
        self.i += 1
        out = []
        while self.i < len(self.text):
            ch = self.text[self.i]
            self.i += 1
            if ch == q:
                return "".join(out)
            if ch == "\\":
                esc = self.text[self.i : self.i + 1]
                self.i += 1
                if esc in ESCAPES:
                    ch = ESCAPES[esc]
                elif esc in ("u", "U", "x"):
                    count = {"u": 4, "U": 8, "x": 2}[esc]
                    raw = self.text[self.i : self.i + count]
                    if (
                        len(raw) != count
                        or not re.fullmatch("[a-fA-F0-9]+", raw)
                        or int(raw, 16) > 0x10FFFF
                    ):
                        self.error()
                    ch = chr(int(raw, 16))
                    self.i += count
                elif esc == "N" and self.eat("{"):
                    end = self.text.find("}", self.i, self.i + 120)
                    if end < 0:
                        self.error()
                    try:
                        ch = unicodedata.lookup(self.text[self.i : end])
                    except KeyError:
                        self.error()
                    self.i = end + 1
                else:
                    self.error()
            out.append(ch)
        self.error()

    def value(self, depth=0):
        self.remaining -= 1
        if depth > 64 or self.remaining < 0:
            self.error()
        if self.eat("{"):
            tag = Compound()
            while not self.eat("}"):
                key = self.string()
                if key in tag or not self.eat(":"):
                    self.error()
                tag.types[key], tag[key] = self.value(depth + 1)
                if self.eat("}"):
                    break
                if not self.eat(","):
                    self.error()
            return 10, tag
        if self.eat("["):
            self.peek()
            prefix = self.text[self.i : self.i + 2]
            kind, typ = {"B;": (7, 1), "I;": (11, 3), "L;": (12, 4)}.get(prefix, (9, 0))
            if kind != 9:
                self.i += 2
            values = []
            while not self.eat("]"):
                child, v = self.value(depth + 1)
                if not typ:
                    typ = child
                if child != typ:
                    self.error()
                values.append(v)
                if self.eat("]"):
                    break
                if not self.eat(","):
                    self.error()
            return kind, NBTList(values, typ) if kind == 9 else values
        if self.peek() in ('"', "'"):
            return 8, self.string()
        tok = self.word()
        if tok.lower() in ("true", "false"):
            return 1, int(tok.lower() == "true")
        m = NUMBER.fullmatch(tok)
        if not m:
            return 8, tok
        val, suffix = m[1], m[2].lower()
        floating = any(c in val for c in ".Ee")
        typ = {"b": 1, "s": 2, "l": 4, "f": 5, "d": 6}.get(suffix, 6 if floating else 3)
        if len(val) > 80:
            self.error()
        if typ < 5:
            if floating:
                self.error()
            n = int(val)
            limit = 1 << ((8, 16, 32, 64)[typ - 1] - 1)
            if not -limit <= n < limit:
                self.error()
        else:
            n = float(val)
            if not math.isfinite(n) or typ == 5 and abs(n) > 3.403e38:
                self.error()
        return typ, n

    def compound(self):
        k, t = self.value()
        if k != 10:
            self.error()
        return t


def parse(text):
    r = Reader(text)
    t = r.compound()
    if r.peek():
        r.error()
    return t
