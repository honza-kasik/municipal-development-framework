"""Where the results of the selected runs come from: source files, input runs and lineage."""

from collections import defaultdict
from dataclasses import dataclass, field

from municipal_framework import dependencies, run_store
from municipal_framework.domains import DOMAINS

# Facts about one download or computer, not about the source.
TRANSIENT = {
    "downloaded_at",
    "resolved_url",
    "path",
    "local_path",
    "cache",
    "request_id",
    "acquisition_error",
    "error",
}
SELECTED = "selected_dependency_analytical_run"
NOT_SELECTED = "recorded_optional_dependency_not_selected"
UNAVAILABLE = "optional_dependency_unavailable_not_selected"


@dataclass(frozen=True)
class SourceGraph:
    """Every source once, the runs that the results refer to and who uses what."""

    objects: dict = field(default_factory=dict)
    references: dict = field(default_factory=dict)
    # Every name of a source and the name under which it is kept.
    aliases: dict = field(default_factory=dict)
    lineage: dict = field(default_factory=dict)
    embedded: list = field(default_factory=list)
    # The names that a domain uses for its sources, by domain.
    by_domain: dict = field(default_factory=dict)


def in_order(selected):
    return [kind for kind in dependencies.DOMAIN_ORDER if kind in selected]


def _direct_records(selected):
    """Source records of each domain without facts about their download."""
    known, direct = {}, {}
    for kind in in_order(selected):
        domain, run = DOMAINS[kind], selected[kind]
        records = domain.source_records(run)
        known = {**records, **known}
        listed = domain.source_objects(run)
        records |= {key: {"sha256": sha, **known.get(key, {})} for key, sha in listed.items()}
        direct[kind] = {
            key: {
                name: value
                for name, value in entry.items()
                if name not in TRANSIENT and value is not None
            }
            for key, entry in records.items()
        }
    return direct


class _PhysicalSources:
    """Keeps every file once, although the domains name it differently."""

    def __init__(self):
        self.objects, self.by_domain, self.by_location = {}, {}, {}

    def _name(self, key, entry):
        sha, url = entry.get("sha256"), entry.get("url")
        if sha and url and (sha, url) in self.by_location:
            return self.by_location[sha, url]
        if key not in self.objects or self.objects[key]["sha256"] == sha:
            return key
        return f"{key}@{str(sha or 'unknown')[:12]}"

    def add(self, kind, key, entry):
        name, sha = self._name(key, entry), entry.get("sha256")
        if name not in self.objects:
            self.objects[name] = {
                "id": name,
                "object_type": "verified_source",
                "source_ids": {name},
                "sha256": sha,
                "aliases": set(),
                "direct_domains": set(),
            }
            self.by_location[sha, entry.get("url")] = name
        source = self.objects[name]
        for column, value in entry.items():
            source.setdefault(column, value)
        source["source_ids"].add(key)
        source["direct_domains"].add(kind)
        self.by_domain.setdefault(kind, {})[key] = name

    def merge_same_content(self):
        """Join sources with the same checksum, also when their addresses differ."""
        first = {}
        for name, source in list(self.objects.items()):
            sha = source["sha256"]
            if not sha or first.setdefault(sha, name) == name:
                continue
            kept = self.objects[first[sha]]
            for column in ("source_ids", "direct_domains"):
                kept[column] |= source[column]
            for names in self.by_domain.values():
                names.update({key: kept["id"] for key, used in names.items() if used == name})
            del self.objects[name]

    def finished(self):
        for name, source in self.objects.items():
            source["aliases"] = sorted(source["source_ids"] - {name})
            source["source_ids"] = sorted(source["source_ids"])
            source["direct_domains"] = sorted(source["direct_domains"])
        return self.objects


def _physical_sources(selected):
    sources = _PhysicalSources()
    for kind, records in _direct_records(selected).items():
        sources.by_domain[kind] = {}
        for key in sorted(records):
            sources.add(kind, key, records[key])
    sources.merge_same_content()
    return sources.finished(), sources.by_domain


def _reference(domain, fingerprint, resolution, **details):
    return {
        "id": f"{domain}:{fingerprint or 'unavailable'}",
        "object_type": "dependency_reference",
        "domain": domain,
        "analytical_fingerprint": fingerprint,
        "resolution": resolution,
        **details,
    }


class _RunReferences:
    """The runs that the results refer to, selected or only recorded."""

    def __init__(self, selected):
        self.selected, self.references, self.embedded = selected, {}, []
        for kind in in_order(selected):
            for name in dependencies.selected_inputs(kind, selected):
                self._add_selected(kind, name)
        for kind in selected:
            if dependencies.DOMAIN_CONTRACTS[kind].get("optional_dependencies"):
                self._add_not_selected(kind)

    def _keep(self, reference):
        return self.references.setdefault(reference["id"], reference)

    def _add_selected(self, kind, name):
        run = self.selected[name]
        files = run_store.artifact_fingerprint(run["analytical_files"])
        details = {"analytical_files_sha256": files, "referenced_by": []}
        reference = self._keep(_reference(name, run["fingerprint"], SELECTED, **details))
        reference["referenced_by"].append(kind)
        recorded = dependencies.recorded_runs(self.selected[kind]).get(name)
        if recorded and recorded != run["fingerprint"]:
            details = {"embedded_in": kind, "resolved_to": reference["id"]}
            other = _reference(name, recorded, DOMAINS[kind].other_input_run, **details)
            self.references[other["id"]] = other
            self.embedded.append(other)

    def _add_not_selected(self, kind):
        """Runs that a domain can do without, so that the composition may lack them."""
        run = self.selected[kind]
        recorded = dependencies.recorded_runs(run)
        for name, fingerprint in sorted(recorded.items()):
            if fingerprint and name not in self.selected:
                self._keep(_reference(name, fingerprint, NOT_SELECTED, referenced_by=[kind]))
        marked = {name for name, _entry in DOMAINS[kind].input_markers(run).values()}
        optional = dependencies.DOMAIN_CONTRACTS[kind]["optional_dependencies"]
        for name in marked.intersection(optional) - set(self.selected):
            if not recorded.get(name):
                self._keep(_reference(name, None, UNAVAILABLE, referenced_by=[kind]))

    def of_markers(self, kind):
        """The runs that stand among the sources of the domain, by their name there."""
        run, found = self.selected[kind], {}
        recorded = dependencies.recorded_runs(run)
        for key, (name, entry) in DOMAINS[kind].input_markers(run).items():
            if name in self.selected:
                fingerprint, resolution = self.selected[name]["fingerprint"], SELECTED
            else:
                stated = entry if isinstance(entry, dict) else {}
                fingerprint = (
                    recorded.get(name)
                    or stated.get("analytical_fingerprint")
                    or stated.get("sha256")
                )
                resolution = NOT_SELECTED if fingerprint else UNAVAILABLE
            reference = _reference(name, fingerprint, resolution, referenced_by=[kind])
            found[key] = self._keep(reference)["id"]
        return found


def _with_inputs(kind, selected, found=None):
    """The domain and all that it was made from, each once and the domain first."""
    found = [] if found is None else found
    if kind not in found:
        found.append(kind)
        for name in dependencies.selected_inputs(kind, selected):
            _with_inputs(name, selected, found)
    return found


def _lineage(kind, selected, sources, embedded):
    run, chain = selected[kind], _with_inputs(kind, selected)
    inputs = [
        f"{name}:{selected[name]['fingerprint']}"
        for name in dependencies.selected_inputs(kind, selected)
    ]
    return {
        "analytical_fingerprint": run["fingerprint"],
        "contract_version": dependencies.contract_version(run),
        "depends_on": inputs,
        "embedded_dependency_references": [
            reference["id"] for reference in embedded if reference["embedded_in"] == kind
        ],
        "direct_source_ids": sorted(set(sources[kind].values())),
        "inherited_source_ids": sorted(
            {source for name in chain for source in sources[name].values()}
        ),
        "dependency_reference_ids": inputs,
        "complete_source_dependency_chain": [
            {
                "domain": name,
                "analytical_fingerprint": selected[name]["fingerprint"],
                "contract_version": dependencies.contract_version(selected[name]),
                "analytical_files_sha256": run_store.artifact_fingerprint(
                    selected[name]["analytical_files"]
                ),
            }
            for name in chain
        ],
        "recorded_dependency_fingerprints": dependencies.recorded_runs(run),
    }


def _add_users(objects, selected):
    """Say which domains use each source, directly or through their input runs."""
    users = defaultdict(set)
    for kind in selected:
        for name in _with_inputs(kind, selected):
            users[name].add(kind)
    for source in objects.values():
        source["used_by"] = sorted(set().union(*(users[name] for name in source["direct_domains"])))


def assemble_sources(selected):
    """Collect the sources of the selected runs and trace every result to them."""
    objects, by_domain = _physical_sources(selected)
    runs = _RunReferences(selected)
    lineage = {
        kind: _lineage(kind, selected, by_domain, runs.embedded) for kind in in_order(selected)
    }
    _add_users(objects, selected)
    for kind in selected:
        by_domain[kind] |= runs.of_markers(kind)
        lineage[kind]["source_map"] = by_domain[kind]
    aliases = {key: name for name, source in objects.items() for key in source["source_ids"]}
    return SourceGraph(objects, runs.references, aliases, lineage, runs.embedded, by_domain)
