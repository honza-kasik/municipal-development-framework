"""Shared components extracted from edition interactive."""

from __future__ import annotations

import json
import statistics
from pathlib import Path


def rnd(value, digits):
    if value is None:
        return None
    value = round(float(value), digits)
    return int(value) if digits == 0 else value


def band(values: list) -> dict | None:
    present = [v for v in values if v is not None]
    if len(present) < 4:
        return None
    q1, median, q3 = statistics.quantiles(present, n=4, method="inclusive")
    return {"median": median, "q1": q1, "q3": q3, "n": len(present)}


def bands_for(values: dict, members: dict, years: list, digits: int) -> dict:
    out = {}
    for group, codes in members.items():
        series = {"median": [], "q1": [], "q3": [], "n": []}
        for i, _ in enumerate(years):
            stats = band([values.get(c, [None] * len(years))[i] for c in codes])
            for key in ("median", "q1", "q3"):
                series[key].append(rnd(stats[key], digits) if stats else None)
            series["n"].append(stats["n"] if stats else 0)
        out[group] = series
    return out


def _variant(values: dict, members: dict, years: list, unit: str, digits: int, groups=True):
    rounded = {c: [rnd(v, digits) for v in vals] for c, vals in values.items()}
    variant = {"unit": unit, "digits": digits, "values": rounded}
    if groups:
        variant["bands"] = bands_for(values, members, years, digits)
    return variant


def _path(geom, origin, tolerance) -> str:
    minx, maxy = origin
    geom = geom.simplify(tolerance, preserve_topology=True)
    polys = [geom] if geom.geom_type == "Polygon" else list(getattr(geom, "geoms", []))
    parts = []
    for poly in polys:
        if poly.geom_type != "Polygon" or poly.is_empty:
            continue
        for ring in (poly.exterior, *poly.interiors):
            coords = [(round(x - minx), round(maxy - y)) for x, y in ring.coords]
            if len(coords) < 4:
                continue
            parts.append("M" + "L".join(f"{x} {y}" for x, y in coords[:-1]) + "Z")
    return "".join(parts)


def write(out: Path, datasets: dict) -> dict[str, str]:
    folder = out / "assets" / "data"
    folder.mkdir(parents=True, exist_ok=True)
    written = {}
    for name, data in datasets.items():
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        path = folder / f"{name}.js"
        path.write_text(
            "window.LVD=window.LVD||{};LVD.data=LVD.data||{};"
            f"LVD.data[{json.dumps(name)}]={text};\n",
            encoding="utf-8",
        )
        (folder / f"{name}.json").write_text(text + "\n", encoding="utf-8")
        written[name] = f"assets/data/{name}.js"
    return written
