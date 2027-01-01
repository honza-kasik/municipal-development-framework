"""Check municipal domestic flow releases and calculate the cross-release remainder."""

import json
from pathlib import Path

from municipal_framework.cz.normalize import valid_code
from municipal_framework.status_rules import Value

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
                status = Value.REJECTED
                reason = "direction_published_sum_exceeds_total"
            elif published:
                status = Value.PARTIAL
                reason = "direction_sum_incomplete_due_to_suppressed_values"
            else:
                status = Value.SUPPRESSED
                reason = "suppressed_values_in_source_response"
        elif sum(values) != totals[position]:
            status = Value.REJECTED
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
