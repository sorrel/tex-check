"""The fonts inside a PDF, read with the standard library alone.

A PDF carries a copy of each font it uses, in that font's own format, and a
printer draws every letter from that copy: so the format matters, not just
the name. For each font this gives its name, its format, whether it is
embedded, and which characters it was used for. A subset font holds only
the characters set in it, and its ToUnicode map lists them, so a stand-in
font (STSong for one stray character, an emoji font for a ❤️) can be traced
to the very characters it supplies.

Only what tex-check needs is parsed: objects (loose, or packed in object
streams), Flate streams and ToUnicode maps. Anything unreadable is skipped,
not fatal: a font we cannot read is simply not reported.
"""

import re
import zlib
from dataclasses import dataclass, field
from pathlib import Path

#: Font formats, as the PDF's font descriptor names its embedded file.
TYPE1 = "Type 1"
CFF = "PostScript (CFF)"
TRUETYPE = "TrueType"
OPENTYPE = "OpenType"
TYPE3 = "Type 3 (bitmap)"


@dataclass
class Font:
    name: str                 # as in the PDF, subset tag dropped: "Charter-Roman"
    format: str               # one of the formats above, or "" if unknown
    embedded: bool
    chars: set[str] = field(default_factory=set)   # from its ToUnicode map

    @property
    def family(self) -> str:
        """"Charter" for Charter-BoldItalic, "XCharter" for XCharter-Roman-Identity-H."""
        return self.name.removesuffix("-Identity-H").split("-")[0].split(",")[0]


class Unreadable(Exception):
    """Not a PDF this reader can make sense of."""


_OBJ = re.compile(rb"(\d+)\s+(\d+)\s+obj\b")
_REF = r"(\d+)\s+\d+\s+R"


def read(path: Path) -> list[Font]:
    """Every font in the PDF at `path`, in no particular order."""
    data = path.read_bytes()
    if not data.startswith(b"%PDF"):
        raise Unreadable("not a PDF")
    return fonts(_objects(data))


def fonts(objects: dict[int, tuple[str, bytes | None]]) -> list[Font]:
    """The fonts among `objects` (number → dictionary text, stream bytes)."""
    out = []
    for body, _ in objects.values():
        if not re.search(r"/Type\s*/Font\b", body):
            continue
        subtype = _name(body, "Subtype")
        if subtype in ("CIDFontType0", "CIDFontType2"):
            continue  # a Type0 font's descendant: reported through its parent
        base = _name(body, "BaseFont") or ""
        name = base.split("+", 1)[-1]
        if subtype == "Type3":
            out.append(Font(name or "(unnamed)", TYPE3, True, _unicode(body, objects)))
            continue
        descriptor = body
        if subtype == "Type0":
            descendant = _descendant(body, objects)
            descriptor = descendant or ""
        descriptor = _resolve(descriptor, "FontDescriptor", objects) or ""
        fmt, embedded = _format(descriptor, objects)
        out.append(Font(name, fmt, embedded, _unicode(body, objects)))
    return out


def _objects(data: bytes) -> dict[int, tuple[str, bytes | None]]:
    """number → (dictionary as text, decoded stream or None), loose objects
    and those packed in object streams alike. A later copy of an object (an
    incremental update) replaces an earlier one."""
    objects: dict[int, tuple[str, bytes | None]] = {}
    starts = list(_OBJ.finditer(data))
    for k, m in enumerate(starts):
        end = data.find(b"endobj", m.end())
        if end < 0:
            end = starts[k + 1].start() if k + 1 < len(starts) else len(data)
        objects[int(m.group(1))] = _split(data[m.end():end])
    for body, stream in list(objects.values()):
        if stream is not None and re.search(r"/Type\s*/ObjStm\b", body):
            objects.update(_packed(body, stream))
    return objects


def _split(raw: bytes) -> tuple[str, bytes | None]:
    """An object's dictionary text and, if it has one, its decoded stream."""
    at = re.search(rb"stream\r?\n", raw)
    if not at:
        return raw.decode("latin-1"), None
    head = raw[:at.start()].decode("latin-1")
    body = raw[at.end():]
    stop = body.rfind(b"endstream")
    if stop >= 0:
        body = body[:stop]
    if "/FlateDecode" in head:
        try:
            body = zlib.decompressobj().decompress(body)
        except zlib.error:
            return head, None
    elif "/Filter" in head:
        return head, None  # a filter we do not read (images, mostly)
    return head, body


def _packed(head: str, stream: bytes) -> dict[int, tuple[str, None]]:
    """The objects inside an object stream: "n1 off1 n2 off2 …" then the
    objects themselves, from /First on."""
    try:
        count = int(_value(head, "N") or 0)
        first = int(_value(head, "First") or 0)
    except ValueError:
        return {}
    numbers = stream[:first].split()
    pairs = [(int(numbers[i]), int(numbers[i + 1])) for i in range(0, min(len(numbers), 2 * count) - 1, 2)]
    out = {}
    for k, (number, offset) in enumerate(pairs):
        end = pairs[k + 1][1] if k + 1 < len(pairs) else len(stream) - first
        out[number] = (stream[first + offset:first + end].decode("latin-1"), None)
    return out


def _name(body: str, key: str) -> str | None:
    m = re.search(rf"/{key}\s*/([^\s/<>\[\]()]+)", body)
    return m.group(1) if m else None


def _value(body: str, key: str) -> str | None:
    m = re.search(rf"/{key}\s+(\d+)", body)
    return m.group(1) if m else None


def _resolve(body: str, key: str, objects) -> str | None:
    """The dictionary `key` refers to, whether by reference or written inline."""
    m = re.search(rf"/{key}\s*{_REF}", body)
    if m:
        found = objects.get(int(m.group(1)))
        return found[0] if found else None
    m = re.search(rf"/{key}\s*(<<.*)", body, re.DOTALL)
    return m.group(1) if m else None


def _descendant(body: str, objects) -> str | None:
    """A Type0 font's one descendant CIDFont: `/DescendantFonts [12 0 R]`,
    or a reference to such an array."""
    m = re.search(rf"/DescendantFonts\s*\[\s*{_REF}", body)
    if not m:
        array = re.search(rf"/DescendantFonts\s*{_REF}", body)
        if not array or not (found := objects.get(int(array.group(1)))):
            return None
        m = re.search(_REF, found[0])
        if not m:
            return None
    found = objects.get(int(m.group(1)))
    return found[0] if found else None


def _format(descriptor: str, objects) -> tuple[str, bool]:
    """The embedded font file's format, and whether there is one at all."""
    if re.search(r"/FontFile\b", descriptor):   # \b: not /FontFile2 or /FontFile3
        return TYPE1, True
    if re.search(r"/FontFile2\b", descriptor):
        return TRUETYPE, True
    m = re.search(rf"/FontFile3\s*{_REF}", descriptor)
    if m:
        head = objects.get(int(m.group(1)), ("", None))[0]
        kind = _name(head, "Subtype")
        return (OPENTYPE if kind == "OpenType" else CFF), True
    return "", False


def _unicode(body: str, objects) -> set[str]:
    """The characters a font's ToUnicode map gives: those it was used for."""
    m = re.search(rf"/ToUnicode\s*{_REF}", body)
    if not m:
        return set()
    stream = objects.get(int(m.group(1)), ("", None))[1]
    return cmap_chars(stream.decode("latin-1")) if stream else set()


def cmap_chars(cmap: str) -> set[str]:
    """Every character a ToUnicode CMap maps to (bfchar and bfrange)."""
    out: set[str] = set()
    for block in re.findall(r"beginbfchar(.*?)endbfchar", cmap, re.DOTALL):
        for _, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>", block):
            out.update(_utf16(dst))
    for block in re.findall(r"beginbfrange(.*?)endbfrange", cmap, re.DOTALL):
        for lo, hi, rest in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(\[[^\]]*\]|<[0-9A-Fa-f]*>)", block):
            if rest.startswith("["):
                for dst in re.findall(r"<([0-9A-Fa-f]*)>", rest):
                    out.update(_utf16(dst))
                continue
            first = _utf16(rest[1:-1])
            if len(first) != 1:
                out.update(first)
                continue
            start = ord(first)
            for k in range(min(int(hi, 16) - int(lo, 16), 0xFFFF) + 1):
                out.add(chr(start + k))
    return out


def _utf16(hexes: str) -> str:
    try:
        return bytes.fromhex(hexes).decode("utf-16-be")
    except (ValueError, UnicodeDecodeError):
        return ""
