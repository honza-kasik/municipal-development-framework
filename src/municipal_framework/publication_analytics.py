"""Optional visitor analytics for a composed website.

The owner supplies a small JSON file naming one analytics service and its external
scripts. Only external HTTPS scripts with ``data-*`` attributes and a few boolean or
integrity attributes are accepted; inline code, other attributes and other URL schemes
are rejected, so the file cannot inject arbitrary code into the generated pages. The
normalized configuration is part of the publication's build digest and is disclosed on
the method page.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

FIELDS = {"provider", "privacy_url", "uses_cookies", "scripts", "noscript_image"}
SCRIPT_FIELDS = {"src", "async", "defer", "crossorigin", "integrity", "attributes"}
CROSSORIGIN_VALUES = {"anonymous", "use-credentials"}
DATA_ATTRIBUTE = re.compile(r"^data-[a-z0-9]+(?:-[a-z0-9]+)*$")
INTEGRITY = re.compile(r"^(?:sha256|sha384|sha512)-[A-Za-z0-9+/]+={0,2}$")
MAX_SCRIPTS = 3


def _https_url(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"analytics {field} must be an https URL")
    value = value.strip()
    if value.startswith("//"):
        value = "https:" + value
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.netloc or any(ch.isspace() for ch in value):
        raise ValueError(f"analytics {field} must be an https URL")
    return value


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"analytics {field} must be a non-empty string")
    return value.strip()


def normalize(config) -> dict:
    """Validated, canonical analytics configuration; raises ``ValueError`` otherwise."""
    if not isinstance(config, dict):
        raise ValueError("analytics configuration must be a JSON object")
    unknown = set(config) - FIELDS
    if unknown:
        raise ValueError(f"unknown analytics fields: {', '.join(sorted(unknown))}")
    if not isinstance(config.get("uses_cookies"), bool):
        raise ValueError("analytics uses_cookies must be true or false")
    scripts = config.get("scripts")
    if not isinstance(scripts, list) or not 1 <= len(scripts) <= MAX_SCRIPTS:
        raise ValueError(f"analytics scripts must list 1 to {MAX_SCRIPTS} scripts")
    normalized_scripts = []
    for index, script in enumerate(scripts):
        field = f"scripts[{index}]"
        if not isinstance(script, dict):
            raise ValueError(f"analytics {field} must be an object")
        unknown = set(script) - SCRIPT_FIELDS
        if unknown:
            raise ValueError(f"unknown analytics {field} fields: {', '.join(sorted(unknown))}")
        item = {"src": _https_url(script.get("src"), f"{field}.src")}
        for flag in ("async", "defer"):
            value = script.get(flag, False)
            if not isinstance(value, bool):
                raise ValueError(f"analytics {field}.{flag} must be true or false")
            item[flag] = value
        crossorigin = script.get("crossorigin")
        if crossorigin is not None and crossorigin not in CROSSORIGIN_VALUES:
            raise ValueError(f"analytics {field}.crossorigin must be anonymous or use-credentials")
        item["crossorigin"] = crossorigin
        integrity = script.get("integrity")
        if integrity is not None and (
            not isinstance(integrity, str) or not all(INTEGRITY.match(v) for v in integrity.split())
        ):
            raise ValueError(f"analytics {field}.integrity must be a subresource integrity value")
        item["integrity"] = integrity
        attributes = script.get("attributes") or {}
        if not isinstance(attributes, dict):
            raise ValueError(f"analytics {field}.attributes must be an object")
        clean = {}
        for name, value in attributes.items():
            if not isinstance(name, str) or not DATA_ATTRIBUTE.match(name):
                raise ValueError(f"analytics {field} allows only data-* attributes, not {name!r}")
            if not isinstance(value, str):
                raise ValueError(f"analytics {field}.attributes.{name} must be a string")
            clean[name] = value
        item["attributes"] = dict(sorted(clean.items()))
        normalized_scripts.append(item)
    noscript = config.get("noscript_image")
    return {
        "provider": _text(config.get("provider"), "provider"),
        "privacy_url": _https_url(config.get("privacy_url"), "privacy_url"),
        "uses_cookies": config["uses_cookies"],
        "scripts": normalized_scripts,
        "noscript_image": (
            _https_url(noscript, "noscript_image") if noscript is not None else None
        ),
    }


def load(path) -> dict:
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"analytics configuration file is missing: {path}")
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"analytics configuration is not valid JSON: {exc}") from exc
    return normalize(config)


def digest(config) -> str | None:
    if config is None:
        return None
    encoded = json.dumps(config, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def external_urls(config) -> frozenset:
    """External script URLs a page may load: exactly the declared analytics scripts."""
    if not config:
        return frozenset()
    return frozenset(script["src"] for script in config["scripts"])


def body_html(config) -> str:
    """Script (and optional no-script image) tags placed before ``</body>``."""
    if not config:
        return ""
    tags = []
    for script in config["scripts"]:
        attrs = [f'src="{html.escape(script["src"])}"']
        for name, value in script["attributes"].items():
            attrs.append(f'{name}="{html.escape(value)}"')
        if script["crossorigin"]:
            attrs.append(f'crossorigin="{script["crossorigin"]}"')
        if script["integrity"]:
            attrs.append(f'integrity="{html.escape(script["integrity"])}"')
        for flag in ("async", "defer"):
            if script[flag]:
                attrs.append(flag)
        tags.append(f"<script {' '.join(attrs)}></script>")
    if config["noscript_image"]:
        tags.append(
            f'<noscript><img src="{html.escape(config["noscript_image"])}" alt="" '
            'referrerpolicy="no-referrer-when-downgrade"></noscript>'
        )
    return "\n" + "\n".join(tags)


def disclosure_html(config) -> str:
    """Reader-facing statement for the method page."""
    if not config:
        return "<p>Stránky nepoužívají žádné měření návštěvnosti ani jiné externí skripty.</p>"
    cookies = (
        "Služba ukládá do prohlížeče cookies."
        if config["uses_cookies"]
        else "Služba podle svého provozovatele nepoužívá cookies."
    )
    hosts = sorted({html.escape(urlsplit(s["src"]).netloc) for s in config["scripts"]})
    return (
        f"<p>Návštěvnost stránek měříme službou {html.escape(config['provider'])}. "
        f"{cookies} Měřicí skript se načítá z adresy {', '.join(hosts)}; data obce ani "
        "výpočty neovlivňuje a stránky fungují i bez něj. "
        f'<a href="{html.escape(config["privacy_url"])}">Zásady ochrany soukromí služby</a>.</p>'
    )
