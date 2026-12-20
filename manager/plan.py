MAX_PLACES = 255


def validate_plan(places):
    if not isinstance(places, list):
        raise ValueError("Places must be a list.")
    if len(places) > MAX_PLACES:
        raise ValueError(f"A room plan needs 1 to {MAX_PLACES} places.")
    for i, n in enumerate(places, 1):
        if (
            not isinstance(n, dict)
            or type(n.get("number")) is not int
            or n["number"] != i
            or type(n.get("active")) is not bool
            or any(
                type(n.get(k)) not in (int, float) or not 0 <= n[k] <= 1
                for k in ("x", "y")
            )
        ):
            raise ValueError(f"Invalid data for place {i}.")
