import json

MAX_PLACES = 255


def extend(nodes, count):
    """Allocate stable slots on a room grid without moving existing slots."""
    if len(nodes) + count > MAX_PLACES:
        raise ValueError(f"A room plan supports up to {MAX_PLACES} places.")
    for i in range(len(nodes), len(nodes) + count):
        # Successive rows start at the next column to spread small fleets out.
        layer, cell = divmod(i, 35)
        row, col = divmod(cell, 7)
        subcell_offsets = (0, -1 / 3, 1 / 3)
        dx = subcell_offsets[layer % 3]
        dy = subcell_offsets[layer // 3]
        nodes.append(
            {
                "id": i + 1,
                "x": (col + 0.5 + dx) / 7,
                "y": ((row + col * 2) % 5 + 0.5 + dy) / 5,
                "active": True,
            }
        )


def decode(text):
    data = json.loads(text)
    if not isinstance(data, dict) or data.get("format") != "fleet-room/1":
        raise ValueError("Unsupported room plan.")
    nodes = data.get("nodes")
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= MAX_PLACES:
        raise ValueError(f"A room plan needs 1 to {MAX_PLACES} places.")
    for i, n in enumerate(nodes, 1):
        if (
            not isinstance(n, dict)
            or type(n.get("id")) is not int
            or n["id"] != i
            or type(n.get("active")) is not bool
            or any(
                type(n.get(k)) not in (int, float) or not 0 <= n[k] <= 1
                for k in ("x", "y")
            )
        ):
            raise ValueError(f"Invalid data for place {i}.")
    return nodes
