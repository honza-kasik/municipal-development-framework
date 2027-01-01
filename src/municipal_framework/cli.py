"""Run an analytical, publication or optional evidence-audit workflow."""

import argparse
import json
import logging
import sys
from datetime import date
from pathlib import Path

from municipal_framework.claim_candidates import candidates
from municipal_framework.document_text import clean_page, page_texts, sha256_file, units
from municipal_framework.status_rules import RunState


def audit(document: Path, ident: str, expected_hash: str, out: Path) -> None:
    digest = sha256_file(document)
    if digest != expected_hash:
        raise ValueError("Document checksum differs")
    text_units = [
        unit
        for number, page in enumerate(page_texts(document), start=1)
        for unit in units(clean_page(page), number)
    ]
    payload = {"document_id": ident, "sha256": digest, "claims": candidates(ident, text_units)}
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def compare_documents(target: Path, target_hash: str, source: Path, source_hash: str, out: Path):
    from municipal_framework.text_similarity import compare, prepare

    def prepared(path, ident, expected):
        if sha256_file(path) != expected:
            raise ValueError(f"{ident} document checksum differs")
        extracted = [
            unit
            for number, page in enumerate(page_texts(path), start=1)
            for unit in units(clean_page(page), number)
        ]
        return prepare(
            ident,
            [
                (record["id"], unit)
                for record, unit in zip(candidates(ident, extracted), extracted, strict=True)
            ],
        )

    result = compare(
        prepared(target, "TARGET", target_hash), {"SOURCE": prepared(source, "SOURCE", source_hash)}
    )
    payload = {
        "target_sha256": target_hash,
        "source_sha256": source_hash,
        "interpretation": "Candidate passage matches requiring human review.",
        "matches": result,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("analyse")
    run.add_argument("profile", type=Path)
    run.add_argument("--out", type=Path)
    demo = commands.add_parser(
        "demography", help="Acquire and analyse public Czech population data"
    )
    demo.add_argument("municipality", help="Official name or six-digit municipality code")
    demo.add_argument("--district", help="Resolve equally named municipalities")
    demo.add_argument(
        "--from",
        type=int,
        default=2000,
        dest="first",
        help="First observation year (default: 2000)",
    )
    demo.add_argument(
        "--through",
        type=int,
        default=date.today().year - 1,
        dest="last",
        help="Last requested observation (default: last complete calendar year)",
    )
    demo.add_argument("--to", type=int, help="Optional projection endpoint year")
    demo.add_argument(
        "--out",
        type=Path,
        default=Path("runs/demography"),
        help="Run workspace (default: runs/demography in current directory)",
    )
    demo.add_argument(
        "--cache",
        type=Path,
        default=Path(".municipal-cache/cz-demography"),
        help="Source cache (default: .municipal-cache/cz-demography in current directory)",
    )
    operation = demo.add_mutually_exclusive_group()
    operation.add_argument(
        "--offline", action="store_true", help="Use verified cached objects only"
    )
    operation.add_argument("--refresh", action="store_true", help="Fetch a new vintage from ČSÚ")
    demo.add_argument(
        "--backtest",
        action="store_true",
        help="Evaluate three-year forecasts from historical origins; requires --to",
    )
    fin = commands.add_parser(
        "finance", help="Acquire and analyse public Czech municipal finance data"
    )
    fin.add_argument("municipality", help="Official name or six-digit municipality code")
    fin.add_argument("--district", help="Resolve equally named municipalities")
    fin.add_argument(
        "--from",
        type=int,
        default=2010,
        dest="first",
        help="First observation year (default: 2010)",
    )
    fin.add_argument(
        "--through",
        type=int,
        default=date.today().year - 1,
        dest="last",
        help="Last complete observation year (default: last complete calendar year)",
    )
    fin.add_argument(
        "--out",
        type=Path,
        default=Path("runs/finance"),
        help="Run workspace (default: runs/finance in current directory)",
    )
    fin.add_argument(
        "--cache",
        type=Path,
        default=Path(".municipal-cache/cz-finance"),
        help="Source cache (default: .municipal-cache/cz-finance in current directory)",
    )
    fin.add_argument(
        "--classification",
        type=Path,
        help="Versioned functional classification YAML (default: packaged configuration)",
    )
    fin.add_argument(
        "--peers",
        default="auto",
        help=(
            "Peer selection: 'auto' adaptive size band (default), 'none', or "
            "comma-separated municipality codes/names"
        ),
    )
    fin.add_argument(
        "--peer-min",
        type=int,
        help="Optional lower population bound for automatic peers (requires --peer-max)",
    )
    fin.add_argument(
        "--peer-max",
        type=int,
        help="Optional upper population bound for automatic peers (requires --peer-min)",
    )
    fin_operation = fin.add_mutually_exclusive_group()
    fin_operation.add_argument(
        "--offline", action="store_true", help="Use verified cached objects only"
    )
    fin_operation.add_argument(
        "--refresh", action="store_true", help="Fetch new MONITOR and ČSÚ vintages"
    )
    rud = commands.add_parser(
        "rud",
        help="Calculate municipal tax-sharing (RUD) shares from official decree parameters",
    )
    rud.add_argument("municipality", help="Official name or six-digit municipality code")
    rud.add_argument("--district", help="Resolve equally named municipalities")
    rud.add_argument(
        "--from",
        type=int,
        default=2024,
        dest="first",
        help="First observation year (default: 2024)",
    )
    rud.add_argument(
        "--through",
        type=int,
        default=date.today().year - 1,
        dest="last",
        help="Last complete calendar year (default: last complete calendar year)",
    )
    rud.add_argument(
        "--out",
        type=Path,
        default=Path("runs/rud"),
        help="Run workspace (default: runs/rud in current directory)",
    )
    rud.add_argument(
        "--cache",
        type=Path,
        default=Path(".municipal-cache/cz-finance"),
        help="Shared source cache (default: .municipal-cache/cz-finance)",
    )
    rud.add_argument(
        "--parameters",
        type=Path,
        help="Versioned RUD legislative parameters YAML (default: packaged configuration)",
    )
    rud.add_argument(
        "--as-of",
        type=date.fromisoformat,
        help="As-of date YYYY-MM-DD for statutory calculations (default: today)",
    )
    rud_operation = rud.add_mutually_exclusive_group()
    rud_operation.add_argument(
        "--offline", action="store_true", help="Use verified cached objects only"
    )
    rud_operation.add_argument(
        "--refresh", action="store_true", help="Fetch new official decree and pool vintages"
    )
    fiscal = commands.add_parser(
        "fiscal",
        help="Conditional fiscal implications of validated demographic scenarios",
    )
    fiscal.add_argument("municipality", help="Official name or six-digit municipality code")
    fiscal.add_argument("--district", help="Resolve equally named municipalities")
    fiscal.add_argument(
        "--runs-root",
        type=Path,
        default=Path("runs"),
        help="Workspace root containing validated runs (default: runs)",
    )
    fiscal.add_argument("--demography-run", type=Path, help="Explicit validated demography run")
    fiscal.add_argument("--finance-run", type=Path, help="Explicit validated finance run")
    fiscal.add_argument("--rud-run", type=Path, help="Explicit validated RUD run")
    fiscal.add_argument(
        "--to",
        type=int,
        help=(
            "Requested final fiscal/projection year; selects a compatible demography "
            "run and clips its projection to this year"
        ),
    )
    fiscal.add_argument(
        "--cache",
        type=Path,
        default=Path(".municipal-cache/cz-finance"),
        help="Shared verified source cache (default: .municipal-cache/cz-finance)",
    )
    fiscal.add_argument(
        "--out",
        type=Path,
        default=Path("runs/fiscal"),
        help="Run workspace (default: runs/fiscal)",
    )
    fiscal.add_argument(
        "--tax-base-growth",
        type=float,
        action="append",
        help=(
            "Hypothetical annual real national tax-base growth sensitivity in percent; "
            "repeatable (default sensitivities: -1, +1; baseline 0 is always included)"
        ),
    )
    fiscal.add_argument(
        "--offline",
        action="store_true",
        help="Use existing validated runs and verified cached source objects only",
    )
    housing = commands.add_parser(
        "housing",
        help="Autonomous historical housing and residential development analysis",
    )
    housing.add_argument("municipality", help="Official name or six-digit municipality code")
    housing.add_argument("--district", help="Resolve equally named municipalities")
    housing.add_argument("--from", dest="first", type=int, default=2010,
                         help="First analysis year (default: 2010)")
    housing.add_argument("--through", type=int, default=None,
                         help="Last complete observation year (default: latest complete year)")
    housing.add_argument("--out", type=Path, default=Path("runs/housing"),
                         help="Run workspace (default: runs/housing)")
    housing.add_argument("--cache", type=Path, default=Path(".municipal-cache/cz-housing"),
                         help="Housing source cache (default: .municipal-cache/cz-housing)")
    housing.add_argument("--demography-cache", type=Path,
                         default=Path(".municipal-cache/cz-demography"),
                         help="Shared demography source cache")
    housing.add_argument("--peers", default="auto",
                         help="Peer selection: auto, none or comma-separated municipalities")
    housing.add_argument("--peer-min", type=int, help="Lower population band")
    housing.add_argument("--peer-max", type=int, help="Upper population band")
    housing.add_argument("--period", action="append", dest="periods",
                         help="Cumulative period START-END; repeatable")
    housing.add_argument("--offline", action="store_true", help="Use verified cached objects only")
    housing.add_argument("--refresh", action="store_true",
                         help="Fetch new source vintages")
    services = commands.add_parser(
        "services",
        help="Registered schools, doctors and pharmacies and distances from municipality parts",
    )
    services.add_argument("municipality", help="Official name or six-digit municipality code")
    services.add_argument("--district", help="Resolve equally named municipalities")
    services.add_argument("--spatial-run", type=Path, help="Validated spatial run to use")
    services.add_argument(
        "--runs-root", type=Path, default=Path("runs"),
        help="Where to discover a validated spatial run (default: runs)",
    )
    services.add_argument(
        "--out", type=Path, default=Path("runs/services"),
        help="Run workspace (default: runs/services)",
    )
    services.add_argument(
        "--cache", type=Path, default=Path(".municipal-cache/cz-services"),
        help="Service register cache (default: .municipal-cache/cz-services)",
    )
    services.add_argument("--offline", action="store_true", help="Use verified cached objects only")
    services.add_argument("--refresh", action="store_true", help="Fetch new register snapshots")
    commuting = commands.add_parser(
        "commuting",
        help="Census 2021 commuting to work and school between municipalities",
    )
    commuting.add_argument("municipality", help="Official name or six-digit municipality code")
    commuting.add_argument("--district", help="Resolve equally named municipalities")
    commuting.add_argument(
        "--out", type=Path, default=Path("runs/commuting"),
        help="Run workspace (default: runs/commuting)",
    )
    commuting.add_argument(
        "--cache", type=Path, default=Path(".municipal-cache/cz-commuting"),
        help="Census commuting cache (default: .municipal-cache/cz-commuting)",
    )
    commuting.add_argument(
        "--offline", action="store_true", help="Use verified cached objects only"
    )
    commuting.add_argument("--refresh", action="store_true", help="Fetch the census tables again")
    peers = commands.add_parser(
        "population-peers",
        help="Population development compared with similar-sized municipalities nearby",
    )
    peers.add_argument("municipality", help="Official name or six-digit municipality code")
    peers.add_argument("--district", help="Resolve equally named municipalities")
    peers.add_argument(
        "--from", type=int, default=2000, dest="first",
        help="First observation year and peer baseline year (default: 2000)",
    )
    peers.add_argument(
        "--through", type=int, dest="last",
        help="Last observation year (default: last complete calendar year)",
    )
    peers.add_argument("--radius-km", type=float, help="Starting radius (default: 30)")
    peers.add_argument("--radius-step-km", type=float, help="Radius growth step (default: 10)")
    peers.add_argument("--max-radius-km", type=float, help="Maximum radius (default: 100)")
    peers.add_argument("--min-peers", type=int, help="Minimum number of peers (default: 10)")
    peers.add_argument(
        "--distribution-threshold", type=int,
        help="Peers with a value needed for median and quartiles (default: 8)",
    )
    peers.add_argument(
        "--area-break-pct", type=float,
        help="Annual area change treated as a territorial change, in per cent (default: 1)",
    )
    peers.add_argument(
        "--out", type=Path, default=Path("runs/population-peers"),
        help="Run workspace (default: runs/population-peers)",
    )
    peers.add_argument(
        "--cache", type=Path, default=Path(".municipal-cache/cz-demography"),
        help="Shared demography source cache (default: .municipal-cache/cz-demography)",
    )
    peers_mode = peers.add_mutually_exclusive_group()
    peers_mode.add_argument(
        "--offline", action="store_true", help="Use verified cached objects only"
    )
    peers_mode.add_argument("--refresh", action="store_true", help="Fetch new source snapshots")
    waste = commands.add_parser(
        "waste", help="Municipal waste, separation and net costs compared with similar places"
    )
    waste.add_argument("municipality", help="Official name or six-digit municipality code")
    waste.add_argument("--district", help="Resolve equally named municipalities")
    waste.add_argument("--from", type=int, default=2021, dest="first", help="First year")
    waste.add_argument("--through", type=int, dest="last", help="Last year (default: newest)")
    waste.add_argument("--radius-km", type=float, help="Starting peer radius (default: 30)")
    waste.add_argument("--max-radius-km", type=float, help="Maximum peer radius (default: 500)")
    waste.add_argument("--min-peers", type=int, help="Minimum number of peers (default: 10)")
    waste.add_argument(
        "--distribution-threshold", type=int,
        help="Peers with a value needed for median and quartiles (default: 8)",
    )
    waste.add_argument("--out", type=Path, default=Path("runs/waste"), help="Run workspace")
    for option, folder in (
        ("--cache", "cz-waste"),
        ("--demography-cache", "cz-demography"),
        ("--finance-cache", "cz-finance"),
    ):
        waste.add_argument(
            option, type=Path, default=Path(".municipal-cache") / folder,
            help=f"Source cache (default: .municipal-cache/{folder})",
        )
    waste_mode = waste.add_mutually_exclusive_group()
    waste_mode.add_argument(
        "--offline", action="store_true", help="Use verified cached objects only"
    )
    waste_mode.add_argument("--refresh", action="store_true", help="Fetch new source snapshots")
    transport = commands.add_parser(
        "transport",
        help="Scheduled public-transport connections from the municipality and its parts",
    )
    transport.add_argument("municipality", help="Official name or six-digit municipality code")
    transport.add_argument("--district", help="Resolve equally named municipalities")
    transport.add_argument(
        "--destination", action="append", default=[], metavar="CODE",
        help="Destination municipality code (repeatable; default: regional capital, district "
        "town and top commuting destinations)",
    )
    transport.add_argument(
        "--commuting-run", type=Path,
        help="Validated commuting run for default destinations (default: discover under runs)",
    )
    transport.add_argument("--runs-root", type=Path, default=Path("runs"))
    transport.add_argument("--working-day", help="Representative working day YYYY-MM-DD")
    transport.add_argument("--sunday", help="Representative Sunday YYYY-MM-DD")
    transport.add_argument(
        "--out", type=Path, default=Path("runs/transport"),
        help="Run workspace (default: runs/transport)",
    )
    transport.add_argument(
        "--cache", type=Path, default=Path(".municipal-cache/cz-transport"),
        help="Timetable cache (default: .municipal-cache/cz-transport)",
    )
    transport.add_argument(
        "--offline", action="store_true", help="Use verified cached objects only"
    )
    transport.add_argument("--refresh", action="store_true", help="Fetch the timetables again")
    spatial = commands.add_parser(
        "spatial",
        help="Autonomous spatial analysis of existing municipal land and settlement structure",
    )
    spatial.add_argument("municipality", help="Official name or six-digit municipality code")
    spatial.add_argument("--district", help="Resolve equally named municipalities")
    spatial.add_argument(
        "--snapshot",
        help="Optional spatial reference date YYYY-MM-DD for archived VFR/ÚHDP selection",
    )
    spatial.add_argument(
        "--out",
        type=Path,
        default=Path("runs/spatial"),
        help="Run workspace (default: runs/spatial)",
    )
    spatial.add_argument(
        "--cache",
        type=Path,
        default=Path(".municipal-cache/cz-spatial"),
        help="Spatial source cache (default: .municipal-cache/cz-spatial)",
    )
    spatial.add_argument(
        "--grid-size-m",
        type=float,
        help="Gross density grid cell size in metres (default: 200)",
    )
    spatial.add_argument(
        "--grid-min-buildings",
        type=int,
        help="Minimum residential buildings per eligible grid cell (default: 4)",
    )
    spatial.add_argument(
        "--grid-min-dwelling-coverage",
        type=float,
        help="Minimum observed dwelling-attribute coverage in eligible cell, 0-1 (default: 0.9)",
    )
    spatial.add_argument(
        "--grid-family-threshold",
        type=float,
        help="Family-dominant cell share threshold, 0-1 (default: 0.8)",
    )
    spatial.add_argument(
        "--core-density-threshold",
        type=float,
        help="Morphological core recorded dwellings per gross grid hectare (default: 10)",
    )
    spatial.add_argument(
        "--dominant-settlement-share",
        type=float,
        help="Dominant municipality-part share threshold, 0-1 (default: 0.6)",
    )
    spatial_operation = spatial.add_mutually_exclusive_group()
    spatial_operation.add_argument(
        "--offline",
        action="store_true",
        help="Use verified cached objects and discovery indexes only",
    )
    spatial_operation.add_argument(
        "--refresh",
        action="store_true",
        help="Refresh source discovery and archives",
    )
    planning = commands.add_parser(
        "spatial-planning",
        aliases=["spatial-plans", "spatial-constraints"],
        help=(
            "Autonomous land-use plan metadata, documented local plan/regulation "
            "adapters and official spatial constraint intersection analysis"
        ),
    )
    planning.add_argument(
        "municipality", help="Official name or six-digit municipality code"
    )
    planning.add_argument("--district", help="Resolve equally named municipalities")
    planning.add_argument(
        "--as-of",
        dest="as_of",
        help="As-of date YYYY-MM-DD for effective plan versions and BPEJ validity (default: today)",
    )
    planning.add_argument(
        "--spatial-run",
        type=Path,
        help="Explicit validated phase 8A spatial run workspace (containing checkpoint.json)",
    )
    planning.add_argument(
        "--runs-root",
        type=Path,
        default=Path("runs"),
        help="Workspace root for discovering/acquiring a validated phase 8A spatial run",
    )
    planning.add_argument(
        "--plan-data",
        type=Path,
        help="Documented local plan adapter GeoJSON/GeoPackage with explicit effective geometry",
    )
    planning.add_argument(
        "--regulations",
        type=Path,
        help="Optional documented local regulations adapter JSON or CSV",
    )
    planning.add_argument(
        "--constraint-data",
        type=Path,
        action="append",
        help="Optional documented local constraint adapter GeoJSON or GeoPackage; repeatable",
    )
    planning.add_argument(
        "--out",
        type=Path,
        default=Path("runs/spatial-planning"),
        help="Run workspace (default: runs/spatial-planning)",
    )
    planning.add_argument(
        "--cache",
        type=Path,
        default=Path(".municipal-cache/cz-spatial"),
        help="Shared spatial source cache (default: .municipal-cache/cz-spatial)",
    )
    planning_operation = planning.add_mutually_exclusive_group()
    planning_operation.add_argument(
        "--offline",
        action="store_true",
        help="Use verified cached objects and discovery pins only",
    )
    planning_operation.add_argument(
        "--refresh",
        action="store_true",
        help="Refresh planning and constraint source queries",
    )
    capacity = commands.add_parser(
        "spatial-capacity",
        help=(
            "Autonomous residential development capacity analysis and comparison "
            "with validated conditional housing-demand scenarios"
        ),
    )
    capacity.add_argument(
        "municipality", help="Official name or six-digit municipality code"
    )
    capacity.add_argument("--district", help="Resolve equally named municipalities")
    capacity.add_argument(
        "--spatial-run",
        type=Path,
        help="Explicit validated phase 8A spatial run workspace",
    )
    capacity.add_argument(
        "--planning-run",
        type=Path,
        help="Explicit validated phase 8B spatial-planning run workspace",
    )
    capacity.add_argument(
        "--housing-demand-run",
        type=Path,
        help=(
            "Explicit validated housing-demand run workspace (optional for capacity; "
            "comparison unavailable without it)"
        ),
    )
    capacity.add_argument(
        "--runs-root",
        type=Path,
        default=Path("runs"),
        help="Workspace root for discovering validated dependency runs (default: runs)",
    )
    capacity.add_argument(
        "--assumptions",
        type=Path,
        help="Optional versioned capacity scenario assumptions JSON",
    )
    capacity.add_argument(
        "--out",
        type=Path,
        default=Path("runs/spatial-capacity"),
        help="Run workspace (default: runs/spatial-capacity)",
    )
    capacity.add_argument(
        "--offline",
        action="store_true",
        help="Use validated local dependency runs without network acquisition",
    )
    housing_demand = commands.add_parser(
        "housing-demand",
        help="Conditional housing demand and residential development scenarios",
    )
    housing_demand.add_argument(
        "municipality", help="Official name or six-digit municipality code"
    )
    housing_demand.add_argument("--district", help="Resolve equally named municipalities")
    housing_demand.add_argument(
        "--runs-root",
        type=Path,
        default=Path("runs"),
        help="Workspace root containing validated demography and housing runs (default: runs)",
    )
    housing_demand.add_argument(
        "--demography-run", type=Path, help="Explicit validated demography projection run"
    )
    housing_demand.add_argument(
        "--housing-run", type=Path, help="Explicit validated autonomous housing run"
    )
    housing_demand.add_argument(
        "--to",
        type=int,
        help=(
            "Requested final projection year; selects compatible demography run "
            "and clips projection"
        ),
    )
    housing_demand.add_argument(
        "--assumptions",
        type=Path,
        help="Optional JSON file with assumptions, profiles, stock scenarios and sensitivities",
    )
    housing_demand.add_argument(
        "--population-target",
        type=float,
        action="append",
        dest="population_targets",
        help="Optional user-defined population target at horizon; repeatable",
    )
    housing_demand.add_argument(
        "--out",
        type=Path,
        default=Path("runs/housing-demand"),
        help="Run workspace (default: runs/housing-demand)",
    )
    housing_demand.add_argument(
        "--offline",
        action="store_true",
        help="Use existing validated runs and verified local sources only",
    )
    compose = commands.add_parser(
        "compose",
        aliases=["cross-domain"],
        help=(
            "Compose validated autonomous municipal analysis domains with "
            "explicit consistency checks"
        ),
    )
    compose.add_argument("municipality", help="Official name or six-digit municipality code")
    compose.add_argument("--district", help="Resolve equally named municipalities")
    compose.add_argument(
        "--domains",
        default=None,
        help=(
            "Comma-separated domains: demography,finance,rud,housing,fiscal,housing-demand,"
            "spatial,spatial-planning,spatial-capacity,services,commuting,transport,"
            "population-peers,waste or all "
            "(default: all). Required "
            "dependencies are added automatically."
        ),
    )
    compose.add_argument(
        "--domain",
        action="append",
        dest="domain",
        help="Single domain to compose; repeatable. Combined with --domains when both are used.",
    )
    compose.add_argument(
        "--runs-root",
        type=Path,
        default=Path("runs"),
        help="Workspace root containing validated domain runs (default: runs)",
    )
    compose.add_argument(
        "--out",
        type=Path,
        default=Path("runs/composition"),
        help="Composition run workspace (default: runs/composition)",
    )
    compose.add_argument(
        "--to",
        type=int,
        help=(
            "Requested final effective horizon; required for fiscal/housing-demand "
            "composition in a clean workspace when no projection run exists"
        ),
    )
    compose.add_argument(
        "--from",
        dest="first",
        type=int,
        help="Requested first observation year; actual coverage omissions are disclosed",
    )
    compose.add_argument(
        "--through",
        type=int,
        help="Requested last observation year; actual coverage omissions are disclosed",
    )
    compose.add_argument(
        "--as-of", dest="as_of", help="As-of date YYYY-MM-DD for statutory RUD acquisition"
    )
    compose.add_argument(
        "--offline",
        action="store_true",
        help=(
            "Reuse existing validated runs and verified local sources only; "
            "do not acquire missing domains"
        ),
    )
    compose.add_argument(
        "--refresh", action="store_true", help="Refresh sources for newly acquired domains"
    )
    compose.add_argument(
        "--no-execute-missing",
        action="store_false",
        dest="execute_missing",
        default=True,
        help="Disable automatic execution of missing compatible domain runs",
    )
    compose.add_argument(
        "--assumptions",
        type=Path,
        help="Optional JSON assumptions file forwarded to housing-demand",
    )
    compose.add_argument(
        "--population-target",
        type=float,
        action="append",
        dest="population_targets",
        help="Optional housing-demand population target at horizon; repeatable",
    )
    compose.add_argument(
        "--cache",
        type=Path,
        default=Path(".municipal-cache"),
        help="Shared cache root (default: .municipal-cache)",
    )
    compose.add_argument("--demography-cache", type=Path, help="Demography source cache override")
    compose.add_argument("--finance-cache", type=Path, help="Finance/RUD source cache override")
    compose.add_argument("--housing-cache", type=Path, help="Housing source cache override")
    compose.add_argument(
        "--spatial-cache",
        type=Path,
        help="Spatial source cache override (default: CACHE/cz-spatial)",
    )
    compose.add_argument(
        "--services-cache",
        type=Path,
        help="Service register cache override (default: CACHE/cz-services)",
    )
    compose.add_argument(
        "--commuting-cache",
        type=Path,
        help="Census commuting cache override (default: CACHE/cz-commuting)",
    )
    compose.add_argument(
        "--transport-cache",
        type=Path,
        help="Timetable cache override (default: CACHE/cz-transport)",
    )
    compose.add_argument(
        "--waste-cache", type=Path, help="Waste cache override (default: CACHE/cz-waste)"
    )
    compose.add_argument(
        "--snapshot",
        help="Optional spatial reference date YYYY-MM-DD for archived VFR/ÚHDP selection",
    )
    compose.add_argument(
        "--planning-as-of",
        dest="planning_as_of",
        help=(
            "As-of date YYYY-MM-DD for effective plan versions and BPEJ validity "
            "(default: --as-of or today)"
        ),
    )
    compose.add_argument(
        "--plan-data",
        type=Path,
        help="Documented local plan adapter GeoJSON/GeoPackage forwarded to spatial-planning",
    )
    compose.add_argument(
        "--regulations",
        type=Path,
        help="Documented local planning regulations adapter JSON/CSV forwarded to spatial-planning",
    )
    compose.add_argument(
        "--constraint-data",
        type=Path,
        action="append",
        help=(
            "Documented local constraint adapter GeoJSON/GeoPackage forwarded to "
            "spatial-planning; repeatable"
        ),
    )
    compose.add_argument(
        "--capacity-assumptions",
        type=Path,
        help="Optional versioned capacity scenario assumptions JSON forwarded to spatial-capacity",
    )
    compose.add_argument(
        "--capacity-demand-comparison",
        action="store_true",
        help=(
            "Request capacity comparison against housing-demand and include its "
            "dependency closure"
        ),
    )
    compose.add_argument(
        "--grid-size-m", type=float, help="Spatial gross density grid cell size in metres"
    )
    compose.add_argument(
        "--grid-min-buildings", type=int, help="Spatial minimum residential buildings per cell"
    )
    compose.add_argument(
        "--grid-min-dwelling-coverage",
        type=float,
        help="Spatial minimum observed dwelling-attribute coverage in cell",
    )
    compose.add_argument(
        "--grid-family-threshold", type=float, help="Spatial family-dominant cell share threshold"
    )
    compose.add_argument(
        "--core-density-threshold", type=float, help="Spatial morphological core density threshold"
    )
    compose.add_argument(
        "--dominant-settlement-share",
        type=float,
        help="Spatial dominant municipality-part share threshold",
    )
    compose.add_argument(
        "--peers",
        default="auto",
        help=(
            "Finance peer selection for an automatically acquired finance run: "
            "'auto' adaptive band (default), 'none', or comma-separated codes/names"
        ),
    )
    compose.add_argument(
        "--peer-min", type=int, help="Lower population bound for automatic finance peers"
    )
    compose.add_argument(
        "--peer-max", type=int, help="Upper population bound for automatic finance peers"
    )
    compose.add_argument("--demography-run", type=Path, help="Explicit validated demography run")
    compose.add_argument("--finance-run", type=Path, help="Explicit validated finance run")
    compose.add_argument("--rud-run", type=Path, help="Explicit validated RUD run")
    compose.add_argument("--housing-run", type=Path, help="Explicit validated housing run")
    compose.add_argument("--fiscal-run", type=Path, help="Explicit validated fiscal scenario run")
    compose.add_argument(
        "--housing-demand-run", type=Path, help="Explicit validated housing-demand run"
    )
    compose.add_argument(
        "--spatial-run", type=Path, help="Explicit validated phase 8A spatial run"
    )
    compose.add_argument(
        "--spatial-planning-run",
        type=Path,
        help="Explicit validated phase 8B spatial-planning run",
    )
    compose.add_argument(
        "--spatial-capacity-run", type=Path, help="Explicit validated phase 8C spatial-capacity run"
    )
    compose.add_argument("--services-run", type=Path, help="Explicit validated services run")
    compose.add_argument("--commuting-run", type=Path, help="Explicit validated commuting run")
    compose.add_argument("--transport-run", type=Path, help="Explicit validated transport run")
    compose.add_argument(
        "--population-peers-run", type=Path, help="Explicit validated population-peers run"
    )
    compose.add_argument("--waste-run", type=Path, help="Explicit validated waste run")
    paper = commands.add_parser("publish")
    paper.add_argument("profile", type=Path)
    paper.add_argument("--analysis", type=Path, required=True)
    paper.add_argument("--out", type=Path, required=True)
    demo_site = commands.add_parser(
        "publish-demography",
        help=(
            "Deprecated: build a local review site from a completed demographic run; "
            "prefer compose --domains demography with publish-composition"
        ),
    )
    demo_site.add_argument("run", type=Path, help="Run directory containing checkpoint.json")
    demo_site.add_argument("--out", type=Path, required=True, help="New or empty site directory")
    demo_site.add_argument(
        "--interpretation", type=Path, help="Separate AI Markdown interpretation"
    )
    demo_site.add_argument(
        "--ai-tool", action="append", default=[], help="AI tool name; repeatable"
    )
    composition_site = commands.add_parser(
        "publish-composition",
        help="Build a local review site from a completed cross-domain composition run",
    )
    composition_site.add_argument(
        "run", type=Path, help="Composition run directory containing checkpoint.json"
    )
    composition_site.add_argument(
        "--out", type=Path, required=True, help="New or empty site directory outside the run"
    )
    composition_site.add_argument(
        "--interpretation", type=Path, help="Separate optional AI Markdown interpretation"
    )
    composition_site.add_argument(
        "--ai-tool", action="append", default=[], help="AI tool name; repeatable"
    )
    composition_site.add_argument(
        "--release-record",
        type=Path,
        help=(
            "Owner-edited release record (JSON) naming the approved build digest, "
            "publisher, correction contact and decisions; builds an approved public edition"
        ),
    )
    composition_site.add_argument(
        "--analytics",
        type=Path,
        help=(
            "Optional JSON naming one visitor-analytics service and its external https "
            "scripts (data-* attributes only); disclosed on the method page"
        ),
    )
    release_gate = commands.add_parser(
        "publication-release-gate",
        help="Check that a built composition publication may be released externally",
    )
    release_gate.add_argument("site", type=Path, help="Built publication directory")
    citations = commands.add_parser(
        "review-regulation-citations", help="Check local planning citations against a pinned PDF",
    )
    citations.add_argument("pdf", type=Path)
    citations.add_argument(
        "adapter", type=Path, help="JSON with the PDF pin and proposed citations",
    )
    citations.add_argument("--out", type=Path, required=True, help="Local CSV review table")
    review = commands.add_parser("audit-extract")
    review.add_argument("pdf", type=Path)
    review.add_argument("--document-id", required=True)
    review.add_argument("--sha256", required=True)
    review.add_argument("--out", type=Path, required=True)
    diff = commands.add_parser("audit-compare")
    diff.add_argument("target", type=Path)
    diff.add_argument("source", type=Path)
    diff.add_argument("--target-sha256", required=True)
    diff.add_argument("--source-sha256", required=True)
    diff.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "analyse":
        from municipal_framework.workflow import run as analyse

        print(analyse(args.profile, args.out))
    elif args.command == "demography":
        from municipal_framework.demography import run as demography

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        if args.backtest and args.to is None:
            parser.error("--backtest requires --to")
        try:
            result, reused = demography(
                args.municipality,
                district=args.district,
                first=args.first,
                last=args.last,
                horizon=args.to,
                out=args.out,
                cache=args.cache,
                offline=args.offline,
                refresh=args.refresh,
                backtest=args.backtest,
            )
        except ValueError as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command == "finance":
        from municipal_framework.finance import run as finance

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = finance(
                args.municipality,
                district=args.district,
                first=args.first,
                last=args.last,
                out=args.out,
                cache=args.cache,
                offline=args.offline,
                refresh=args.refresh,
                classification=args.classification,
                peers=args.peers,
                peer_min=args.peer_min,
                peer_max=args.peer_max,
            )
        except ValueError as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command == "rud":
        from municipal_framework.rud import run as rud_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = rud_run(
                args.municipality,
                district=args.district,
                first=args.first,
                last=args.last,
                out=args.out,
                cache=args.cache,
                offline=args.offline,
                refresh=args.refresh,
                parameters=args.parameters,
                as_of=args.as_of,
            )
        except ValueError as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command == "fiscal":
        from municipal_framework.fiscal_scenarios import run as fiscal_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = fiscal_run(
                args.municipality,
                district=args.district,
                runs_root=args.runs_root,
                out=args.out,
                cache=args.cache,
                demography_run=args.demography_run,
                finance_run=args.finance_run,
                rud_run=args.rud_run,
                tax_base_growth=args.tax_base_growth,
                offline=args.offline,
                to=args.to,
            )
        except (ValueError, KeyError, OSError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command == "housing":
        from municipal_framework.housing import run as housing_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = housing_run(
                args.municipality,
                district=args.district,
                first=args.first,
                through=args.through,
                out=args.out,
                cache=args.cache,
                demography_cache=args.demography_cache,
                peers=args.peers,
                peer_min=args.peer_min,
                peer_max=args.peer_max,
                periods=args.periods,
                offline=args.offline,
                refresh=args.refresh,
            )
        except (ValueError, KeyError, OSError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command == "services":
        from municipal_framework.services import run as services_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = services_run(
                args.municipality,
                district=args.district,
                spatial_run=args.spatial_run,
                runs_root=args.runs_root,
                out=args.out,
                cache=args.cache,
                offline=args.offline,
                refresh=args.refresh,
            )
        except (ValueError, KeyError, OSError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command == "commuting":
        from municipal_framework.commuting import run as commuting_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = commuting_run(
                args.municipality,
                district=args.district,
                out=args.out,
                cache=args.cache,
                offline=args.offline,
                refresh=args.refresh,
            )
        except (ValueError, KeyError, OSError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command == "population-peers":
        from municipal_framework.population_peers import run as peers_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = peers_run(
                args.municipality,
                district=args.district,
                first=args.first,
                last=args.last,
                out=args.out,
                cache=args.cache,
                offline=args.offline,
                refresh=args.refresh,
                radius_km=args.radius_km,
                radius_step_km=args.radius_step_km,
                max_radius_km=args.max_radius_km,
                min_peers=args.min_peers,
                distribution_threshold=args.distribution_threshold,
                area_break_pct=args.area_break_pct,
            )
        except (ValueError, KeyError, OSError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command == "waste":
        from municipal_framework.waste import run as waste_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = waste_run(
                args.municipality,
                district=args.district,
                first=args.first,
                last=args.last,
                out=args.out,
                cache=args.cache,
                demography_cache=args.demography_cache,
                finance_cache=args.finance_cache,
                offline=args.offline,
                refresh=args.refresh,
                radius_km=args.radius_km,
                max_radius_km=args.max_radius_km,
                min_peers=args.min_peers,
                distribution_threshold=args.distribution_threshold,
            )
        except (ValueError, KeyError, OSError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command == "transport":
        from municipal_framework.transport import run as transport_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = transport_run(
                args.municipality,
                district=args.district,
                destinations=args.destination,
                commuting_run=args.commuting_run,
                runs_root=args.runs_root,
                working_day=args.working_day,
                sunday=args.sunday,
                out=args.out,
                cache=args.cache,
                offline=args.offline,
                refresh=args.refresh,
            )
        except (ValueError, KeyError, OSError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command == "spatial":
        from municipal_framework.spatial import run as spatial_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = spatial_run(
                args.municipality,
                district=args.district,
                snapshot=args.snapshot,
                out=args.out,
                cache=args.cache,
                offline=args.offline,
                refresh=args.refresh,
                grid_size_m=args.grid_size_m,
                grid_min_buildings=args.grid_min_buildings,
                grid_min_dwelling_coverage=args.grid_min_dwelling_coverage,
                grid_family_threshold=args.grid_family_threshold,
                core_density_threshold=args.core_density_threshold,
                dominant_settlement_share=args.dominant_settlement_share,
            )
        except (ValueError, KeyError, OSError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command in {"spatial-planning", "spatial-plans", "spatial-constraints"}:
        from municipal_framework.spatial_planning import run as spatial_planning_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = spatial_planning_run(
                args.municipality,
                district=args.district,
                as_of=args.as_of,
                spatial_run=args.spatial_run,
                runs_root=args.runs_root,
                out=args.out,
                cache=args.cache,
                plan_data=args.plan_data,
                regulations=args.regulations,
                constraint_data=args.constraint_data,
                offline=args.offline,
                refresh=args.refresh,
            )
        except (ValueError, KeyError, OSError, json.JSONDecodeError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
        if result.get("state") == RunState.VALIDATION_FAILED:
            parser.exit(1, "spatial-planning validation_failed: hard validation checks failed\n")
    elif args.command == "spatial-capacity":
        from municipal_framework.spatial_capacity_workflow import run as spatial_capacity_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        try:
            result, reused = spatial_capacity_run(
                args.municipality,
                district=args.district,
                runs_root=args.runs_root,
                out=args.out,
                spatial_run=args.spatial_run,
                planning_run=args.planning_run,
                housing_demand_run=args.housing_demand_run,
                assumptions=args.assumptions,
                offline=args.offline,
            )
        except (ValueError, KeyError, OSError, json.JSONDecodeError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
        if result.get("state") == RunState.VALIDATION_FAILED:
            parser.exit(1, "spatial-capacity validation_failed: hard validation checks failed\n")
    elif args.command == "housing-demand":
        from municipal_framework.housing_demand import run as housing_demand_run

        logging.basicConfig(level=logging.INFO, format="%(message)s")
        assumptions = None
        if args.assumptions is not None:
            try:
                assumptions = json.loads(args.assumptions.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                parser.exit(2, f"Cannot read assumptions JSON: {error}\n")
        try:
            result, reused = housing_demand_run(
                args.municipality,
                district=args.district,
                runs_root=args.runs_root,
                out=args.out,
                demography_run=args.demography_run,
                housing_run=args.housing_run,
                to=args.to,
                assumptions=assumptions,
                population_targets=args.population_targets,
                offline=args.offline,
            )
        except (ValueError, KeyError, OSError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command in {"compose", "cross-domain"}:
        from municipal_framework.composition import run as compose_run

        assumptions = None
        if args.assumptions is not None:
            try:
                assumptions = json.loads(args.assumptions.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                parser.exit(2, f"Cannot read assumptions JSON: {error}\n")
        domain_parts = []
        if args.domains:
            domain_parts.append(args.domains)
        if args.domain:
            domain_parts.extend(args.domain)
        domain_request = domain_parts or "all"
        overrides = {
            "demography": args.demography_run,
            "finance": args.finance_run,
            "rud": args.rud_run,
            "housing": args.housing_run,
            "fiscal": args.fiscal_run,
            "housing-demand": args.housing_demand_run,
            "spatial": args.spatial_run,
            "spatial-planning": args.spatial_planning_run,
            "spatial-capacity": args.spatial_capacity_run,
            "services": args.services_run,
            "commuting": args.commuting_run,
            "transport": args.transport_run,
            "population-peers": args.population_peers_run,
            "waste": args.waste_run,
        }
        try:
            result, reused = compose_run(
                args.municipality,
                district=args.district,
                domains=domain_request,
                runs_root=args.runs_root,
                out=args.out,
                to=args.to,
                first=args.first,
                through=args.through,
                overrides=overrides,
                offline=args.offline,
                refresh=args.refresh,
                execute_missing=args.execute_missing,
                assumptions=assumptions,
                population_targets=args.population_targets,
                as_of=args.as_of,
                cache=args.cache,
                demography_cache=args.demography_cache,
                finance_cache=args.finance_cache,
                housing_cache=args.housing_cache,
                peers=args.peers,
                peer_min=args.peer_min,
                peer_max=args.peer_max,
                snapshot=args.snapshot,
                planning_as_of=args.planning_as_of,
                plan_data=args.plan_data,
                regulations=args.regulations,
                constraint_data=args.constraint_data,
                capacity_assumptions=args.capacity_assumptions,
                capacity_demand_comparison=args.capacity_demand_comparison,
                spatial_cache=args.spatial_cache,
                services_cache=args.services_cache,
                commuting_cache=args.commuting_cache,
                transport_cache=args.transport_cache,
                waste_cache=args.waste_cache,
                grid_size_m=args.grid_size_m,
                grid_min_buildings=args.grid_min_buildings,
                grid_min_dwelling_coverage=args.grid_min_dwelling_coverage,
                grid_family_threshold=args.grid_family_threshold,
                core_density_threshold=args.core_density_threshold,
                dominant_settlement_share=args.dominant_settlement_share,
            )
        except (ValueError, KeyError, OSError, json.JSONDecodeError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps({**result, "reused": reused}, ensure_ascii=False))
    elif args.command == "publish":
        from municipal_framework.publication import publish

        print(json.dumps(publish(args.profile, args.analysis, args.out), ensure_ascii=False))
    elif args.command == "publish-demography":
        from municipal_framework.publication_demography import publish_demography

        print(
            "Deprecated: publish-demography is deprecated. Use "
            "`municipal-framework compose <municipality> --domains demography ...` and "
            "`municipal-framework publish-composition RUN --out SITE` instead.",
            file=sys.stderr,
        )
        try:
            manifest = publish_demography(args.run, args.out, args.interpretation, args.ai_tool)
        except (ValueError, KeyError, OSError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps(manifest, ensure_ascii=False))
    elif args.command == "publish-composition":
        from municipal_framework.publication_composition import publish_composition

        try:
            manifest = publish_composition(
                args.run,
                args.out,
                args.interpretation,
                args.ai_tool,
                release_record=args.release_record,
                analytics=args.analytics,
            )
        except (ValueError, KeyError, OSError, json.JSONDecodeError) as error:
            parser.exit(2, f"{error}\n")
        print(json.dumps(manifest, ensure_ascii=False))
    elif args.command == "publication-release-gate":
        from municipal_framework.publication_release import release_gate

        problems = release_gate(args.site)
        print(json.dumps(
            {"release_allowed": not problems, "problems": problems}, ensure_ascii=False
        ))
        if problems:
            return 1
    elif args.command == "review-regulation-citations":
        from municipal_framework.regulation_review import review_regulations

        try:
            review_regulations(args.pdf, args.adapter, args.out)
        except ValueError as error:
            citations.error(str(error))
    elif args.command == "audit-extract":
        audit(args.pdf, args.document_id, args.sha256, args.out)
    else:
        compare_documents(
            args.target, args.target_sha256, args.source, args.source_sha256, args.out
        )
    return 0
