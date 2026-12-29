"""Independent write sets for fixed records in signed transaction tests."""


def updated(record, /, **fields):
    """Apply named (offset, byte width, unsigned value) changes to the original bytes.

    The oracle supplies offsets from the external ABI, never the compiler.
    Compare the entire result, including padding, against the observed account.
    """
    data = bytearray(record)
    written = set()
    for name, (offset, width, value) in fields.items():
        if (type(offset) is not int or type(width) is not int or type(value) is not int
                or width not in (1, 2, 4, 8, 16, 32) or offset < 0 or offset + width > len(data)
                or not 0 <= value < 1 << (8 * width)):
            raise ValueError(f"invalid field {name}")
        span = range(offset, offset + width)
        if not written.isdisjoint(span):
            raise ValueError(f"overlapping field {name}")
        written.update(span)
        data[offset:offset+width] = value.to_bytes(width, "little")
    return bytes(data)
