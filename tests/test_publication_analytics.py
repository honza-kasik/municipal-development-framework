"""Optional visitor analytics in a composed website."""

import json

import pytest

from municipal_framework import publication_analytics as pa
from municipal_framework.publication_composition import publish_composition
from municipal_framework.publication_release import REQUIRED_DECISIONS, release_gate
from tests.test_publication_composition import _compose

SIMPLE = {
    "provider": "Simple Analytics",
    "privacy_url": "https://www.simpleanalytics.com/privacy",
    "uses_cookies": False,
    "scripts": [{"src": "https://scripts.simpleanalyticscdn.com/latest.js", "async": True}],
    "noscript_image": "https://queue.simpleanalyticscdn.com/noscript.gif",
}
GOATCOUNTER = {
    "provider": "GoatCounter",
    "privacy_url": "https://www.goatcounter.com/help/privacy",
    "uses_cookies": False,
    "scripts": [
        {
            "src": "//gc.zgo.at/count.js",
            "async": True,
            "attributes": {"data-goatcounter": "https://example.goatcounter.com/count"},
        }
    ],
}


def test_simple_analytics_and_goatcounter_render_their_documented_tags():
    simple = pa.body_html(pa.normalize(SIMPLE))
    assert (
        '<script src="https://scripts.simpleanalyticscdn.com/latest.js" async></script>' in simple
    )
    assert '<noscript><img src="https://queue.simpleanalyticscdn.com/noscript.gif"' in simple
    goat = pa.body_html(pa.normalize(GOATCOUNTER))
    # Protocol-relative sources become https.
    assert (
        '<script src="https://gc.zgo.at/count.js" '
        'data-goatcounter="https://example.goatcounter.com/count" async></script>'
    ) in goat
    assert "<noscript>" not in goat
    assert pa.body_html(None) == ""


@pytest.mark.parametrize(
    "change",
    [
        {"scripts": [{"src": "http://example.org/a.js"}]},
        {"scripts": [{"src": "javascript:alert(1)"}]},
        {"scripts": [{"src": "https://example.org/a.js", "attributes": {"onload": "x()"}}]},
        {"scripts": [{"src": "https://example.org/a.js", "attributes": {"data-x": 1}}]},
        {"scripts": [{"src": "https://example.org/a.js", "inline": "alert(1)"}]},
        {"scripts": [{"src": "https://example.org/a.js", "integrity": "md5-abc"}]},
        {"scripts": []},
        {"uses_cookies": "no"},
        {"privacy_url": "ftp://example.org"},
        {"provider": " "},
        {"tracking_id": "G-123"},
    ],
)
def test_configurations_that_could_inject_code_or_hide_facts_are_rejected(change):
    with pytest.raises(ValueError):
        pa.normalize({**SIMPLE, **change})


def test_disclosure_names_the_service_cookies_and_host():
    text = pa.disclosure_html(pa.normalize(GOATCOUNTER))
    assert "GoatCounter" in text and "nepoužívá cookies" in text and "gc.zgo.at" in text
    cookies = pa.disclosure_html(pa.normalize({**SIMPLE, "uses_cookies": True}))
    assert "ukládá do prohlížeče cookies" in cookies
    assert "žádné měření návštěvnosti" in pa.disclosure_html(None)


def test_analytics_is_on_every_page_bound_to_the_build_and_disclosed(tmp_path):
    run, _, _ = _compose(tmp_path, ["demography"])
    config = tmp_path / "analytics.json"
    config.write_text(json.dumps(GOATCOUNTER), encoding="utf-8")
    plain = publish_composition(run, tmp_path / "plain")
    measured = publish_composition(run, tmp_path / "measured", analytics=config)
    assert plain["build_digest"] != measured["build_digest"]
    assert plain["analytics"] is None
    assert measured["analytics"]["provider"] == "GoatCounter"
    for page in (tmp_path / "plain").glob("*.html"):
        assert "gc.zgo.at" not in page.read_text(encoding="utf-8")
    pages = list((tmp_path / "measured").glob("*.html"))
    assert pages
    for page in pages:
        assert page.read_text(encoding="utf-8").count('src="https://gc.zgo.at/count.js"') == 1
    method = (tmp_path / "measured" / "zdroje-metodika-a-omezeni.html").read_text(encoding="utf-8")
    assert 'id="mereni-navstevnosti"' in method and "GoatCounter" in method

    # An approval recorded for the build without analytics does not cover it.
    record = {
        "release_state": "approved_public_edition",
        "build_digest": plain["build_digest"],
        "publisher": "Example Publisher",
        "correction_contact": "corrections@example.org",
        "approved_by": "Example Reviewer",
        "approved_on": "2026-12-23",
        "decisions": dict.fromkeys(REQUIRED_DECISIONS, "approved"),
    }
    record_path = tmp_path / "release.json"
    record_path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(ValueError):
        publish_composition(run, tmp_path / "wrong", release_record=record_path, analytics=config)
    record_path.write_text(
        json.dumps({**record, "build_digest": measured["build_digest"]}), encoding="utf-8"
    )
    publish_composition(run, tmp_path / "approved", release_record=record_path, analytics=config)
    assert release_gate(tmp_path / "approved") == []


def test_an_undeclared_external_script_still_fails_verification(tmp_path):
    from municipal_framework.publication_composition import verify_composition_publication

    run, _, _ = _compose(tmp_path, ["demography"])
    config = tmp_path / "analytics.json"
    config.write_text(json.dumps(SIMPLE), encoding="utf-8")
    site = tmp_path / "site"
    publish_composition(run, site, analytics=config)
    page = site / "index.html"
    page.write_text(
        page.read_text(encoding="utf-8").replace(
            "</body>", '<script src="https://tracker.example.org/t.js"></script></body>'
        ),
        encoding="utf-8",
    )
    problems = verify_composition_publication(site)
    assert any("tracker.example.org" in problem for problem in problems)
    assert not any("scripts.simpleanalyticscdn.com" in problem for problem in problems)
