"""One coordinate system for plotting, picking and moving light stands."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class RoomMap:
    width: int
    height: int

    def point(self, node):
        return (
            52 + node["x"] * max(1, self.width - 100),
            58 + node["y"] * max(1, self.height - 103),
        )

    def pick(self, nodes, x, y):
        distance, i = min(
            (math.dist(self.point(node), (x, y)), i) for i, node in enumerate(nodes)
        )
        return i if distance <= 24 else None

    def moved(self, origin, dx, dy):
        return tuple(
            min(1, max(0, v + d / max(1, span)))
            for v, d, span in zip(
                origin, (dx, dy), (self.width - 100, self.height - 103)
            )
        )

    def draw(self, cr, nodes, selected, sample):
        cr.set_source_rgb(3 / 255, 18 / 255, 2 / 255)
        cr.paint()
        cr.select_font_face("Hack")
        cr.set_font_size(10)
        for i in range(11):
            x, y = self.point({"x": i / 10, "y": i / 10})
            cr.set_line_width(1)
            cr.set_source_rgb(0.14, 0.23, 0.13)
            cr.move_to(x, 49)
            cr.line_to(x, self.height - 36)
            cr.move_to(42, y)
            cr.line_to(self.width - 36, y)
            cr.stroke()
            if i % 2 == 0:
                cr.set_source_rgb(0.53, 0.67, 0.51)
                cr.move_to(x - 9, self.height - 14)
                cr.show_text(f"{i * 10:02}")
                cr.move_to(10, y + 4)
                cr.show_text(f"{i * 10:02}")
        for i, node in enumerate(nodes):
            x, y = self.point(node)
            light = sample(node) if node["active"] else (0.23, 0.34, 0.20)
            cr.set_source_rgb(*light)
            cr.arc(x, y, 10, 0, math.tau)
            cr.fill()
            cr.set_source_rgb(
                *((0.49, 0.68, 0.51) if node["active"] else (0.23, 0.34, 0.20))
            )
            cr.arc(x, y, 11, 0, math.tau)
            cr.set_line_width(1)
            cr.stroke()
            # The ID is instrument text, independent of the simulated LED color.
            cr.set_source_rgb(0.875, 0.933, 0.835)
            cr.set_font_size(12)
            cr.move_to(x + 18, y + 5)
            cr.show_text(f"{node['id']:02}")
            if i == selected:
                cr.set_source_rgb(0.46, 0.71, 0.29)
                cr.set_line_width(2)
                for a, b in [(-1, -1), (1, -1), (-1, 1), (1, 1)]:
                    cr.move_to(x + a * 7, y + b * 16)
                    cr.line_to(x + a * 16, y + b * 16)
                    cr.line_to(x + a * 16, y + b * 7)
                cr.stroke()
