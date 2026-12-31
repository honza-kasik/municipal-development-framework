"""Reading and writing of small source and result files in the tests."""

import csv
import zipfile
from pathlib import Path


def read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def result_rows(out, result, name):
    """Rows of a table in the result directory of a run."""
    return read_csv(Path(out) / result["result_directory"] / name)


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(header)
        writer.writerows(rows)
    return path


def csv_text(header, rows):
    return "\n".join([";".join(header), *(";".join(map(str, row)) for row in rows)]) + "\n"


def xml_rows(root, rows):
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', f"<{root}>"]
    for row in rows:
        lines.append("<row>")
        lines.extend(f"<{key}>{value}</{key}>" for key, value in row.items())
        lines.append("</row>")
    lines.append(f"</{root}>")
    return "\n".join(lines) + "\n"


def write_zip(path, members):
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return path
