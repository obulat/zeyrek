"""
Hashing strings as Java does, and Zemberek's `MultiLevelMphf`, the minimal perfect hash
its model files use to give each key an index into the model's data.
"""

import struct
from array import array
from typing import NamedTuple

_SEED = 0x811C9DC5
_MULTIPLIER = 16777619


def utf16_units(text: str) -> tuple[int, ...]:
    """The UTF-16 code units of `text`, which Java strings are hashed, measured and
    sliced by."""
    data = text.encode("utf-16-be", "surrogatepass")
    return struct.unpack(f">{len(data) // 2}H", data)


def java_hash(units: tuple[int, ...]) -> int:
    """`String.hashCode` in Java, as an unsigned 32-bit number."""
    h = 0
    for unit in units:
        h = (31 * h + unit) & 0xFFFFFFFF
    return h


def mphf_hash(units: tuple[int, ...], seed: int = -1) -> int:
    """`MultiLevelMphf.hash`: FNV-1a over the units, from `seed`, or from the FNV offset
    basis when `seed` isn't positive, kept to 31 bits."""
    d = seed if seed > 0 else _SEED
    for unit in units:
        d = ((d ^ unit) * _MULTIPLIER) & 0xFFFFFFFF
    return d & 0x7FFFFFFF


def read_ints(data: memoryview, offset: int, count: int) -> tuple[array, int]:
    """Reads `count` big-endian 32-bit integers, and returns them with the offset after."""
    ints = array("i")
    ints.frombytes(data[offset : offset + 4 * count])
    if ints.itemsize != 4:
        raise RuntimeError("32-bit integers are needed to read the model.")
    if struct.pack("=i", 1) != struct.pack(">i", 1):
        ints.byteswap()
    return ints, offset + 4 * count


class _HashLevel(NamedTuple):
    key_count: int
    bucket_count: int
    seeds: bytes
    failed_indexes: array


class MultiLevelMphf:
    def __init__(self, levels: list[_HashLevel]):
        self._levels = levels

    @classmethod
    def read(cls, data: memoryview, offset: int) -> tuple["MultiLevelMphf", int]:
        """Reads a hash written by Zemberek's `MultiLevelMphf.serialize` at `offset`,
        and returns it with the offset after it."""
        (level_count,) = struct.unpack_from(">i", data, offset)
        offset += 4
        levels = []
        for _ in range(level_count):
            key_count, bucket_count = struct.unpack_from(">ii", data, offset)
            offset += 8
            seeds = bytes(data[offset : offset + bucket_count])
            offset += bucket_count
            (failed_count,) = struct.unpack_from(">i", data, offset)
            failed, offset = read_ints(data, offset + 4, failed_count)
            levels.append(_HashLevel(key_count, bucket_count, seeds, failed))
        return cls(levels), offset

    def index(self, units: tuple[int, ...], initial_hash: int | None = None) -> int:
        """The index of a key the hash was made for. `initial_hash` is
        `mphf_hash(units)`, when it's already known. Any other key gets an index too."""
        if initial_hash is None:
            initial_hash = mphf_hash(units)
        for i, level in enumerate(self._levels):
            seed = level.seeds[initial_hash % level.bucket_count]
            if seed:
                index = mphf_hash(units, seed) % level.key_count
                return index if i == 0 else self._levels[i - 1].failed_indexes[index]
        raise ValueError("The model's hash levels are broken.")
