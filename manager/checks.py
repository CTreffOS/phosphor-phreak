"""Checks for values that arrive as JSON."""

# Revisions and versions stay below this, so SQLite's signed 64-bit integers
# and PP01's unsigned 64-bit revision can always hold them and the next one.
MAX_COUNT = 2**62


def is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def is_count(value):
    """A revision or version number the Manager can store."""
    return is_int(value) and 0 <= value < MAX_COUNT
