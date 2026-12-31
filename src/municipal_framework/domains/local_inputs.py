"""Files that the caller gives to the calculation of a land-use plan, compared by content."""

import json
from collections import Counter
from pathlib import Path

from municipal_framework.regulation_review import (
    REVIEW_INPUT_ROLES,
    load_review_inputs,
    review_input_identity,
)
from municipal_framework.run_store import file_sha256


def _ordered(entries):
    keys = ("role", "sha256", "suffix")
    return sorted(entries, key=lambda entry: [str(entry.get(key) or "") for key in keys])


def _regulation_entries(role, path):
    """The regulations with the files that their review consists of."""
    content = path.read_bytes()
    entries = [review_input_identity(role, path, content)]
    if path.suffix.casefold() == ".json":
        try:
            payload = json.loads(content.decode("utf-8"))
        except ValueError:
            payload = None
        _, inputs, _ = load_review_inputs(path, payload)
        entries += [
            review_input_identity(input_role, input_path, data)
            for input_role, (input_path, data) in inputs.items()
        ]
    return entries


def _entries(role, raw):
    label = f"Explicit planning adapter input for role {role!r}"
    if not isinstance(raw, (str, Path)) or str(raw).strip() == "":
        raise ValueError(f"{label} is invalid")
    path = Path(raw)
    if not path.is_file():
        raise ValueError(f"{label} is not a readable file: {raw}")
    try:
        if role == "regulations":
            return _regulation_entries(role, path)
        return [{"role": role, "sha256": file_sha256(path), "suffix": path.suffix.casefold()}]
    except OSError as error:
        raise ValueError(f"{label} is not readable: {raw}") from error


def requested(plan_data, regulations, constraint_data):
    """The identity of the files that the caller gave."""
    if constraint_data is None or isinstance(constraint_data, (str, Path)):
        constraint_data = [constraint_data]
    values = [("plan_data", plan_data), ("regulations", regulations)]
    values += [("constraint_data", item) for item in constraint_data]
    given = [(role, raw) for role, raw in values if raw is not None]
    return _ordered(entry for role, raw in given for entry in _entries(role, raw))


def recorded(value):
    """The identity of the files that a finished run was calculated from."""
    entries = [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []
    return _ordered(
        {"role": role, "sha256": item.get("sha256"), "suffix": item.get("suffix")}
        for item in entries
        if (role := str(item.get("role") or "").strip())
    )


def roles(entries):
    return {entry["role"] for entry in entries if entry.get("role")}


def _by_role(entries):
    """How many times each content occurs in each role."""
    contents = {}
    for entry in entries:
        role, digest = entry["role"], entry.get("sha256")
        if digest or role in REVIEW_INPUT_ROLES:
            contents.setdefault(role, Counter())[str(digest or ""), entry.get("suffix")] += 1
    return {
        role: [
            {"sha256": digest, "suffix": suffix, "count": count}
            for (digest, suffix), count in sorted(
                counts.items(), key=lambda item: (item[0][0], str(item[0][1]))
            )
        ]
        for role, counts in contents.items()
    }


def differences(wanted, actual):
    """Requested roles whose files differ from those of the run.

    Roles that nobody asked for may differ; the run says what it used for them.
    """
    expected, found = _by_role(wanted), _by_role(actual)
    return [
        {"role": role, "requested": contents, "actual": found.get(role, [])}
        for role, contents in sorted(expected.items())
        if found.get(role, []) != contents
    ]
