"""
Readers of the binary files that Zemberek writes with Java's `DataOutputStream`, and
of its `MultiLevelMphf`, the minimal perfect hash that its quantized tables use. Also
the parts of Java's arithmetic that its models need: 32-bit floats and 64-bit hashes.
Rust: `binary.rs`.
"""

import struct
from array import array

_FLOAT = struct.Struct("f")
M32 = 0xFFFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF


def f32(x: float) -> float:
    """The float nearest to a number, as Java's `float` arithmetic rounds."""
    return _FLOAT.unpack(_FLOAT.pack(x))[0]


def mix64(z: int) -> int:
    """SplitMix64's finalizer."""
    z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & M64
    z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & M64
    return z ^ (z >> 31)


def utf16_units(text: str) -> tuple[int, ...]:
    """The UTF-16 code units of a string, Java's `char`s, which Java strings are
    hashed, measured and sliced by."""
    data = text.encode("utf-16-le", "surrogatepass")
    return struct.unpack(f"<{len(data) // 2}H", data)


def java_hash(units) -> int:
    """`String.hashCode` in Java of UTF-16 code units, as an unsigned 32-bit number."""
    h = 0
    for unit in units:
        h = (31 * h + unit) & M32
    return h


def java_spread_hash(text: str) -> int:
    """Java's `String.hashCode` of a string, spread as `HashMap.hash` spreads it."""
    h = java_hash(utf16_units(text))
    return h ^ (h >> 16)


def java_table_size(entries: int, initial: int) -> int:
    """The table size of a Java `HashMap` made with an initial capacity and then
    given a number of entries."""
    size = 1 << max(initial - 1, 0).bit_length()
    while entries > int(size * 0.75):
        size *= 2
    return size


def fnv1a64(units) -> int:
    """FNV-1a, 64 bits, over UTF-16 code units, as Zemberek hashes the `char`s of a
    string."""
    h = 0xCBF29CE484222325
    for unit in units:
        h = ((h ^ unit) * 0x100000001B3) & M64
    return h


class Reader:
    """Reads the values Java's `DataOutputStream` writes, big-endian."""

    def __init__(self, data: bytes, name: str):
        self.data = data
        self.offset = 0
        self.name = name

    def unpack(self, fmt: str):
        size = struct.calcsize(fmt)
        if self.offset + size > len(self.data):
            raise ValueError(f"The {self.name} ends too early")
        values = struct.unpack_from(fmt, self.data, self.offset)
        self.offset += size
        return values

    def int(self) -> int:
        return self.unpack(">i")[0]

    def count(self) -> int:
        """An `int` that can't be negative."""
        value = self.int()
        if value < 0:
            raise ValueError(f"A negative count in the {self.name}")
        return value

    def short(self) -> int:
        return self.unpack(">H")[0]

    def byte(self) -> int:
        if self.offset >= len(self.data):
            raise ValueError(f"The {self.name} ends too early")
        self.offset += 1
        return self.data[self.offset - 1]

    def float(self) -> float:
        return self.unpack(">f")[0]

    def double(self) -> float:
        return self.unpack(">d")[0]

    def bytes(self, size: int) -> bytes:
        if self.offset + size > len(self.data):
            raise ValueError(f"The {self.name} ends too early")
        value = self.data[self.offset : self.offset + size]
        self.offset += size
        return value

    def array(self, typecode: str, count: int) -> array:
        values = array(typecode)
        values.frombytes(self.bytes(count * values.itemsize))
        if struct.pack("=H", 1) != struct.pack(">H", 1):
            values.byteswap()
        return values

    def utf16(self) -> str:
        """A string of `writeUTF` as its UTF-16 code units, one character each.
        `writeUTF` writes Java's modified UTF-8: each code unit on its own, so a
        character outside the BMP is a pair of surrogates of 3 bytes each, and NUL is
        written in 2 bytes."""
        raw = self.bytes(self.short())
        if b"\xc0\x80" in raw:
            raw = raw.replace(b"\xc0\x80", b"\x00")
        return raw.decode("utf-8", "surrogatepass")

    def utf(self) -> str:
        """A string of `writeUTF`."""
        return from_utf16(self.utf16())

    def varint(self) -> int:
        """An unsigned variable-length integer, seven bits a byte, low bits first."""
        data, offset = self.data, self.offset
        value = shift = 0
        while True:
            if offset >= len(data):
                raise ValueError(f"The {self.name} ends too early")
            b = data[offset]
            offset += 1
            value |= (b & 0x7F) << shift
            if not b & 0x80:
                self.offset = offset
                return value
            shift += 7
            if shift > 28:
                raise ValueError(f"A number of the {self.name} is too long")

    def expect(self, magic: int, version: int, what: str):
        if self.int() != magic or self.int() != version:
            raise ValueError(f"Not a {what} of the {self.name}")


def from_utf16(units: str, errors: str = "strict") -> str:
    """The string of UTF-16 code units, each one a character, with the surrogate
    pairs joined."""
    return units.encode("utf-16-le", "surrogatepass").decode("utf-16-le", errors)


def mphf_hash(key, seed: int = 0) -> int:
    """`MultiLevelMphf.hash`: FNV-1a over a key, a sequence of 32-bit numbers, from
    the seed of a level, or from the FNV offset basis when `seed` isn't positive, kept
    to 31 bits."""
    d = seed if seed > 0 else 0x811C9DC5
    for k in key:
        d = ((d ^ k) * 16777619) & M32
    return d & 0x7FFFFFFF


class Mphf:
    """Zemberek's `MultiLevelMphf`: the slot of each of its keys, a sequence of
    32-bit numbers. A key it wasn't built with gets some slot, so tables check a
    fingerprint."""

    def __init__(self, reader: "Reader | None" = None):
        self.levels: list[tuple[int, bytes, array]] = []
        if reader is None:
            return
        for _ in range(reader.count()):
            key_count = reader.int() & M32
            seeds = reader.bytes(reader.count())
            failed = reader.array("i", reader.count())
            if not key_count or not seeds:
                raise ValueError(f"A hash level of the {reader.name} is empty")
            self.levels.append((key_count, seeds, failed))

    def find(self, key, initial: int | None = None) -> int | None:
        """The slot of a key, or `None` if no level has it. `initial` is
        `mphf_hash(key)`, when it's already known."""
        if initial is None:
            initial = mphf_hash(key)
        for i, (key_count, seeds, _) in enumerate(self.levels):
            seed = seeds[initial % len(seeds)]
            if seed:
                slot = mphf_hash(key, seed) % key_count
                return self.levels[i - 1][2][slot] if i else slot
        return None

    def slot(self, key: int) -> int:
        """The slot of a 64-bit key, split into its low and high halves."""
        slot = self.find((key & M32, (key >> 32) & M32))
        return 0 if slot is None else slot


class WeightTable:
    """Zemberek's `QuantizedWeightTable`: the weights of hashed features, checked
    with a 16-bit fingerprint of the feature. A feature that isn't in the table weighs
    0."""

    def __init__(self, reader: Reader):
        reader.expect(0x5A4C5754, 1, "weight table")
        count = reader.count()
        self.size = count
        self.mphf = Mphf()
        if count == 0:
            return
        self.mphf = Mphf(reader)
        self.fingerprints = reader.array("H", count)
        self.codes = reader.bytes(count)
        self.codebook = list(reader.array("f", 256))

    def get(self, key: int) -> float:
        if not self.mphf.levels:
            return 0.0
        slot = self.mphf.slot(key)
        fingerprint = ((key >> 48) ^ (key >> 32) ^ (key >> 16)) & 0xFFFF
        if self.fingerprints[slot] != (fingerprint or 1):
            return 0.0
        return self.codebook[self.codes[slot]]

    def sum(self, keys: list[int]) -> float:
        """The sum of the weights of the keys, added in order in `float`."""
        total = 0.0
        for key in keys:
            weight = self.get(key)
            if weight:
                total = f32(total + weight)
        return total
