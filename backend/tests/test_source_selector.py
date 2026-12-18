"""Tests for PolicySourceSelector enforcing free/official source rules."""

from __future__ import annotations

from pathlib import Path

from backend.agents.source_selector import PolicySourceSelector


def test_real_sources_yaml_selects_only_free_permitted_sources() -> None:
    selector = PolicySourceSelector()
    result = selector.select(available_adapter_ids=["bluesky", "mastodon"])

    selected_ids = [s.id for s in result.selected]
    assert selected_ids == ["bluesky", "mastodon"]

    skipped_by_name = {s.name: s for s in result.skipped}

    # Paid and cost-flagged sources MUST be rejected
    assert "X API" in skipped_by_name
    assert "status='paid'" in (skipped_by_name["X API"].skip_reason or "")

    assert "Brave Search API" in skipped_by_name
    assert "cost flagged" in (skipped_by_name["Brave Search API"].skip_reason or "").lower()

    # Closed / forbidden platforms MUST be rejected
    for forbidden in (
        "Meta (Facebook, Instagram, Threads)",
        "LinkedIn",
        "Discord",
        "TikTok",
        "Snapchat",
    ):
        assert forbidden in skipped_by_name
        assert "not_usable" in (skipped_by_name[forbidden].skip_reason or "")

    # Approval-needed and unconfigured-auth sources MUST be skipped
    assert "Reddit API" in skipped_by_name
    assert "approval_needed" in (skipped_by_name["Reddit API"].skip_reason or "")

    assert "YouTube Data API v3" in skipped_by_name
    assert "auth" in (skipped_by_name["YouTube Data API v3"].skip_reason or "").lower()


def test_custom_yaml_rejects_unverified_and_cost_flagged(tmp_path: Path) -> None:
    cfg = tmp_path / "sources.yaml"
    cfg.write_text(
        """
social_media:
  - name: Free Good Source
    cost: free
    auth: none
    status: usable
  - name: Unverified Source
    cost: free
    status: unverified
  - name: Sneaky Paid Source
    cost: "COST FLAGGED: $5/mo"
    status: usable
""",
        encoding="utf-8",
    )
    selector = PolicySourceSelector(config_path=cfg)
    result = selector.select(available_adapter_ids=["free_good_source"])

    assert [s.id for s in result.selected] == ["free_good_source"]
    skipped_names = {s.name: s.skip_reason for s in result.skipped}
    assert "Unverified Source" in skipped_names
    assert "unverified" in (skipped_names["Unverified Source"] or "")
    assert "Sneaky Paid Source" in skipped_names
    assert "cost flagged" in (skipped_names["Sneaky Paid Source"] or "").lower()
