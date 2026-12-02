"""Tests for Shareable Replay Links (v2.6.0).

Pins the ?retail=&pod=&ship=&plan=&ads=&preset=&q= contract between the
copy control, the one-shot applier, the plan/preset allowlists + numeric
bounds, the delegated click wiring, the real control IDs in
public/index.html + public/shopify_deck.js, plus the 2.6.0 release pins.
"""

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HTML = (REPO / "public" / "index.html").read_text()
JS = (REPO / "public" / "shopify_deck.js").read_text()


def test_share_button_present_and_delegated():
    assert 'data-action="copy-replay-link"' in HTML
    assert 'aria-label="Copy shareable replay link"' in HTML
    assert "getAttribute('data-action') === 'copy-replay-link'" in JS
    assert 'id="catalogSearch"' in HTML


def test_oneshot_applier():
    assert "function applyReplayFromURL()" in JS
    assert "function copyReplayLink(" in JS
    assert "function buildReplayLink()" in JS
    assert "__replayConsumed" in JS
    assert "applyReplayFromURL();" in JS


def test_values_validated():
    assert "REPLAY_PLANS.includes(params.get('plan'))" in JS
    assert "REPLAY_PRESETS.includes(preset)" in JS
    assert "replayNum(params.get('retail'), 5, 9999" in JS
    assert "replayNum(params.get('pod'), 1, 9999" in JS
    assert "replayNum(params.get('ship'), 0, 999" in JS
    assert ".slice(0, 80)" in JS


def test_serialized_ids_exist():
    for cid in ("simRetail", "simPod", "simShipping", "simPlan", "simAds", "catalogSearch"):
        assert f'id="{cid}"' in HTML, f"missing control {cid}"
    for preset in ("sweatshirt", "mug", "tote"):
        assert f'data-preset="{preset}"' in HTML, f"missing preset {preset}"


def test_no_new_inline_handlers():
    assert HTML.count("onclick") == 5


def test_version_pinned():
    assert "v2.6 SOVEREIGN" in HTML
    assert "v2.5 SOVEREIGN" not in HTML
    assert '"version": "2.6.0"' in (REPO / "package.json").read_text()
    cli = (REPO / "src" / "shopify_connector" / "cli.py").read_text()
    assert "2.6.0" in cli
    assert "2.5.0" not in cli
