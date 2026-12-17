"""Check municipal domestic flow releases and calculate the cross-release remainder."""

import json
from pathlib import Path

from municipal_framework.cz.normalize import valid_code

DIRECTIONS = ("in", "out")
MOVES = ("dojizdejiciPocet", "vyjizdejiciPocet")
TOTAL_MOVES = ("celkemDojizdejicich", "celkemVyjizdejich")


def parse_mobility(path, code):
    """Validate a Mobilita payload and classify each directional sum independently.

    Structural, identity, duplicate, count and accounting errors are fatal for the whole
    response. A directional total mismatch rejects only that direction so the other
    independently consistent direction remains usable.
    """

    payload = json.loads(Path(path).read_bytes())
    if not isinstance(payload, dict):
        raise ValueError("Mobilita response is not a JSON object")
    if payload.get("kodUzemi") != code:
        raise ValueError(f"Mobilita response geography disagrees with request for {code}")
    totals = []
    for field in TOTAL_MOVES:
        value = payload.get(field)
        if type(value) is not int or value < 0:
            raise ValueError(f"Invalid Mobilita endpoint total {field} for {code}")
        totals.append(value)
    net = payload.get("celkovyRozdil")
    if type(net) is not int or net != totals[0] - totals[1]:
        raise ValueError(f"Mobilita net accounting fails for {code}")
    proud = payload.get("proudList")
    if not isinstance(proud, list):
        raise ValueError("Mobilita proudList is not a JSON list")
    pairs = {}
    for pair in proud:
        if not isinstance(pair, dict):
            raise ValueError(f"Mobilita pair is not a JSON object for {code}")
        peer = pair.get("kodUzemi")
        if not isinstance(peer, str) or not valid_code(peer) or peer == code or peer in pairs:
            raise ValueError(f"Invalid or duplicate Mobilita endpoint {code}/{peer}")
        values = []
        for field in MOVES:
            if field not in pair:
                raise ValueError(f"Mobilita pair {code}/{peer} is missing {field}")
            value = pair[field]
            if value is None:
                values.append(None)
            elif type(value) is not int or value < 0:
                raise ValueError(f"Invalid Mobilita pair counts for {code}/{peer}")
            else:
                values.append(value)
        if "rozdil" not in pair or type(pair["rozdil"]) is not int:
            raise ValueError(f"Invalid Mobilita pair difference for {code}/{peer}")
        if (
            values[0] is not None
            and values[1] is not None
            and pair["rozdil"] != values[0] - values[1]
        ):
            raise ValueError(f"Mobilita pair accounting fails for {code}/{peer}")
        pairs[peer] = tuple(values)
    directions = {}
    for position, direction in enumerate(DIRECTIONS):
        values = [pair[position] for pair in pairs.values()]
        published = [value for value in values if value is not None]
        if any(value is None for value in values):
            if sum(published) > totals[position]:
                status = "rejected"
                reason = "direction_published_sum_exceeds_total"
            elif published:
                status = "partial"
                reason = "direction_sum_incomplete_due_to_suppressed_values"
            else:
                status = "suppressed"
                reason = "suppressed_values_in_source_response"
        elif sum(values) != totals[position]:
            status = "rejected"
            reason = "direction_total_mismatch"
        else:
            status = "accepted"
            reason = ""
        directions[direction] = {
            "status": status,
            "reason": reason,
            "sum": sum(published) if any(value is None for value in values) else sum(values),
            "total": totals[position],
        }
    return {"totals": tuple(totals), "pairs": pairs, "directions": directions}


def read_mobility(path, code):
    """Strict full-response reader for the cross-release remainder calculation."""

    parsed = parse_mobility(path, code)
    for direction in DIRECTIONS:
        info = parsed["directions"][direction]
        if info["status"] != "accepted":
            raise ValueError(
                f"Mobilita endpoint totals disagree with pairs for {code}: "
                f"{direction}/{info['reason'] or info['status']}"
            )
    return parsed["totals"], parsed["pairs"]


def migration_breakdown(paths, annual, names, years):
    results, published_pairs = [], {}
    for year in years:
        for code in sorted(names):
            source_id = f"mobility_{code}_{year}"
            domestic, pairs = read_mobility(paths[source_id], code)
            published_pairs[year, code] = pairs
            mos = annual[code].get(year, {})
            combined = mos.get("immigration"), mos.get("emigration")
            remainder = [
                None if whole is None or whole < part else int(whole) - part
                for whole, part in zip(combined, domestic, strict=True)
            ]
            if any(
                whole is not None and whole < part
                for whole, part in zip(combined, domestic, strict=True)
            ):
                status = "source_disagreement"
            elif None in combined:
                status = "missing_combined_flow"
            else:
                status = "cross_release_calculation"
            row = {
                "municipality_code": code,
                "municipality": names[code],
                "year": year,
                "domestic_source_id": source_id,
                "combined_source_id": f"mos_{year}",
                "combined_indicator_codes": "110400/110500",
                "international_remainder_status": status,
            }
            for label, values in (
                ("combined", combined),
                ("domestic", domestic),
                ("international_remainder", remainder),
            ):
                row.update(
                    {
                        f"{label}_{direction}": value
                        for direction, value in zip(DIRECTIONS, values, strict=True)
                    }
                )
                row[f"{label}_net"] = None if None in values else values[0] - values[1]
            results.append(row)
    for (year, code), peers in published_pairs.items():
        for peer, values in peers.items():
            reciprocal = published_pairs.get((year, peer))
            if reciprocal is not None and reciprocal.get(code) != values[::-1]:
                raise ValueError(f"Mobilita reciprocal pair disagrees for {year} {code}/{peer}")
    return results
