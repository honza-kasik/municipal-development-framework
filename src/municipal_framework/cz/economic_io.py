"""Read and audit versioned economic source observations."""

import csv
import io
from zipfile import ZipFile


def rows(path, *, delimiter=",", encoding="utf-8-sig", zipped=False):
    if zipped:
        with ZipFile(path) as archive:
            members = [n for n in archive.namelist() if n.lower().endswith(".csv")]
            if len(members) != 1:
                raise ValueError(f"Expected one CSV in {path.name}")
            with archive.open(members[0]) as source:
                yield from csv.DictReader(
                    io.TextIOWrapper(source, encoding=encoding), delimiter=delimiter
                )
    else:
        with path.open(encoding=encoding, newline="") as stream:
            yield from csv.DictReader(stream, delimiter=delimiter)
