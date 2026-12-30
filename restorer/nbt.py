"""Small, defensive NBT reader for Litematica files (big-endian Java NBT)."""

from __future__ import annotations

import gzip
import io
import struct
from pathlib import Path
from typing import Any, BinaryIO


class NBTError(ValueError):
    pass


class NBTList(list):
    def __init__(self, values=(), item_type: int = 0):
        super().__init__(values)
        self.item_type = item_type


class Compound(dict):
    """Keep numeric widths and array tag IDs alongside ordinary Python values."""

    def __init__(self, values=None, **types):
        super().__init__(values or {})
        self.types = {**getattr(values, "types", {}), **types}

    def copy(self):
        return Compound(self)


def utf(value):
    # Java DataOutput.writeUTF writes surrogate pairs separately (modified UTF-8).
    pairs = "".join(
        (
            c
            if ord(c) < 65536
            else chr(0xD800 + ((ord(c) - 65536) >> 10)) + chr(0xDC00 + (ord(c) & 1023))
        )
        for c in value
    )
    raw = pairs.encode("utf-8", "surrogatepass").replace(b"\0", b"\xc0\x80")
    if len(raw) > 65535:
        raise NBTError("NBT 单个字符串过长")
    return struct.pack(">H", len(raw)) + raw


def payload_bytes(kind, value):
    if kind in range(1, 7):
        return struct.pack(">" + "bhiqfd"[kind - 1], value)
    if kind == 8:
        return utf(value)
    if kind == 10:
        return (
            b"".join(
                bytes([value.types[k]]) + utf(k) + payload_bytes(value.types[k], v)
                for k, v in value.items()
            )
            + b"\0"
        )
    if kind == 9:
        return (
            bytes([value.item_type])
            + struct.pack(">i", len(value))
            + b"".join(payload_bytes(value.item_type, v) for v in value)
        )
    if kind in (7, 11, 12):
        return struct.pack(">i", len(value)) + struct.pack(
            f">{len(value)}" + {7: "b", 11: "i", 12: "q"}[kind], *value
        )
    raise NBTError(f"未知 NBT 标签 {kind}")


class _Reader:
    def __init__(self, stream: BinaryIO, max_bytes: int):
        self.stream = stream
        self.remaining = max_bytes

    def read(self, size: int) -> bytes:
        if size < 0 or size > self.remaining:
            raise NBTError("NBT 数据超过允许大小或已损坏")
        data = self.stream.read(size)
        if len(data) != size:
            raise NBTError("NBT 数据意外结束")
        self.remaining -= size
        return data

    def unpack(self, fmt: str) -> tuple:
        size = struct.calcsize(fmt)
        return struct.unpack(fmt, self.read(size))

    def byte(self) -> int:
        return self.unpack(">b")[0]

    def int(self) -> int:
        return self.unpack(">i")[0]

    def string(self) -> str:
        length = self.unpack(">H")[0]
        if length > 4 * 1024 * 1024:
            raise NBTError("NBT 字符串异常大")
        raw = self.read(length)
        try:
            text = raw.replace(b"\xc0\x80", b"\0").decode("utf-8", "surrogatepass")
            if any(0xD800 <= ord(c) <= 0xDFFF for c in text):
                text = text.encode("utf-16-le", "surrogatepass").decode(
                    "utf-16-le", "surrogatepass"
                )
            return text
        except UnicodeDecodeError as exc:
            raise NBTError("NBT 字符串不是有效 UTF-8") from exc

    def payload(self, tag: int, depth: int = 0) -> Any:
        if depth > 64:
            raise NBTError("NBT 嵌套层级过深")
        if tag == 1:
            return self.byte()
        if tag == 2:
            return self.unpack(">h")[0]
        if tag == 3:
            return self.int()
        if tag == 4:
            return self.unpack(">q")[0]
        if tag == 5:
            return self.unpack(">f")[0]
        if tag == 6:
            return self.unpack(">d")[0]
        if tag == 7:
            length = self._length()
            return list(self.unpack(f">{length}b"))
        if tag == 8:
            return self.string()
        if tag == 9:
            item_type = self.byte()
            length = self._length()
            if not 0 <= item_type <= 12 or item_type == 0 and length:
                raise NBTError("NBT List 类型无效")
            if length > 50_000_000:
                raise NBTError("NBT List 条目过多")
            return NBTList(
                (self.payload(item_type, depth + 1) for _ in range(length)), item_type
            )
        if tag == 10:
            result = Compound()
            while True:
                child_type = self.byte()
                if child_type == 0:
                    return result
                if not 1 <= child_type <= 12:
                    raise NBTError(f"未知 NBT 标签类型: {child_type}")
                name = self.string()
                result.types[name] = child_type
                result[name] = self.payload(child_type, depth + 1)
        if tag == 11:
            length = self._length()
            self._check_array_bytes(length, 4)
            return list(self.unpack(f">{length}i")) if length else []
        if tag == 12:
            length = self._length()
            self._check_array_bytes(length, 8)
            return list(self.unpack(f">{length}q")) if length else []
        raise NBTError(f"未知 NBT 标签类型: {tag}")

    def _length(self) -> int:
        length = self.int()
        if length < 0:
            raise NBTError("NBT 集合长度为负数")
        return length

    def _check_array_bytes(self, length: int, width: int) -> None:
        if length > self.remaining // width:
            raise NBTError("NBT 数组长度超过剩余数据")


def read_nbt_stream(
    stream: BinaryIO, *, max_bytes: int = 1024 * 1024 * 1024
) -> tuple[str, dict]:
    reader = _Reader(stream, max_bytes)
    root_type = reader.byte()
    if root_type != 10:
        raise NBTError("根标签不是 TAG_Compound，可能不是 Java 版 NBT 文件")
    name = reader.string()
    root = reader.payload(10)
    return name, root


def loads_nbt(data: bytes, *, max_bytes: int = 1024 * 1024 * 1024) -> tuple[str, dict]:
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
            return read_nbt_stream(stream, max_bytes=max_bytes)
    except (gzip.BadGzipFile, EOFError, OSError) as exc:
        raise NBTError("无法解压 gzip；请确认这是 .litematic 文件") from exc


def load_nbt(
    path: str | Path, *, max_bytes: int = 1024 * 1024 * 1024
) -> tuple[str, dict]:
    try:
        with gzip.open(path, "rb") as stream:
            return read_nbt_stream(stream, max_bytes=max_bytes)
    except (gzip.BadGzipFile, EOFError, OSError) as exc:
        raise NBTError(f"无法读取 NBT 文件: {path}") from exc
