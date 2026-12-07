"""One-off script: extracts a 2D axial (position_from_tip_mm, radius_mm) outline from
an axisymmetric (lathe-turned) external-shape STEP file, by reading every BREP vertex,
converting it to (height along the revolution axis, radial distance from that axis),
and keeping the largest radius found at each distinct height (collapsing thread/fillet
detail into the outer envelope). Not part of the app itself - run manually to regenerate
the `external_profile` arrays pasted into data/nozzle_series.json.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path


def parse_entities(text: str) -> dict[int, tuple[str, str]]:
    """Returns {id: (entity_type, raw_args_string)} for every '#id=TYPE(args);' line
    (STEP entities are one per logical statement; non-entity lines are ignored)."""
    entities: dict[int, tuple[str, str]] = {}
    # Join continuation lines: STEP entities end with ');' but may span multiple lines.
    joined = re.sub(r"\n(?!#)", " ", text)
    for match in re.finditer(r"#(\d+)\s*=\s*([A-Z_0-9]+)\s*\((.*)\)\s*;", joined):
        entities[int(match.group(1))] = (match.group(2), match.group(3))
    return entities


def parse_point(args: str) -> tuple[float, float, float]:
    # args look like: '',(x,y,z)
    nums = re.findall(r"-?\d+\.?\d*E?[+-]?\d*", args.split("(", 1)[1])
    x, y, z = (float(n) for n in nums[:3])
    return x, y, z


def extract_vertices(entities: dict[int, tuple[str, str]]) -> list[tuple[float, float, float]]:
    points: list[tuple[float, float, float]] = []
    for etype, args in entities.values():
        if etype == "VERTEX_POINT":
            point_ref = int(re.search(r"#(\d+)", args.split(",", 1)[1]).group(1))
            point_type, point_args = entities[point_ref]
            assert point_type == "CARTESIAN_POINT"
            points.append(parse_point(point_args))
    return points


def build_profile(points: list[tuple[float, float, float]]) -> list[tuple[float, float]]:
    xs = [p[0] for p in points]
    zs = [p[2] for p in points]
    # The revolution axis coordinate (here always Y) is whichever has the largest
    # spread; of the remaining two, the one with the larger magnitude holds the signed
    # radius (the other stays ~0 because these vertices all sit in a single half-plane).
    radius_axis = 0 if max(abs(x) for x in xs) > max(abs(z) for z in zs) else 2
    heights = [p[1] for p in points]
    radii = [abs(p[radius_axis]) for p in points]
    min_height = min(heights)

    by_height: dict[float, float] = {}
    for h, r in zip(heights, radii):
        h = round(h - min_height, 3)
        by_height[h] = max(r, by_height.get(h, 0.0))
    return sorted(by_height.items())


def main() -> None:
    for path_str in sys.argv[1:]:
        path = Path(path_str)
        entities = parse_entities(path.read_text(encoding="utf-8"))
        vertices = extract_vertices(entities)
        profile = build_profile(vertices)
        print(f"\n# {path.name} ({len(profile)} points)")
        for position_from_tip_mm, radius_mm in profile:
            print(f'  {{"position_from_tip_mm": {position_from_tip_mm}, "radius_mm": {round(radius_mm, 3)}}},')


if __name__ == "__main__":
    main()
