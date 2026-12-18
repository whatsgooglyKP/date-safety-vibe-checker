"""Tests for explainable candidate matching, uncertainty notes, and opt-out filtering."""

from __future__ import annotations

from datetime import UTC, datetime

from backend.agents.matcher import match_and_rank_candidates
from backend.schemas import CandidateProfile, Location, OptOutEntry, SearchRequest
from backend.storage import InMemoryStore


def _make_request() -> SearchRequest:
    return SearchRequest(
        first_name="Jane",
        last_name="Doe",
        location=Location(place_id="osm:R:1", label="Orlando, Florida, United States"),
        city="Orlando",
        reason="Checking a date profile before meeting in public.",
        fcra_acknowledged=True,
    )


def test_matcher_signals_ranking_and_uncertainty_notes() -> None:
    req = _make_request()
    strong = CandidateProfile(
        candidate_id="bluesky:did:1",
        source="bluesky",
        source_actor_id="did:1",
        handle="janedoe.bsky.social",
        display_name="Jane Doe",
        profile_url="https://bsky.app/profile/janedoe.bsky.social",
        avatar_url="https://cdn.bsky.app/avatar/1.jpg",
        bio="Software engineer living in Orlando, Florida.",
    )
    weak = CandidateProfile(
        candidate_id="mastodon:mastodon.social:2",
        source="mastodon",
        source_actor_id="2",
        handle="jrandom@mastodon.social",
        display_name="Jane R",
        profile_url="https://mastodon.social/@jrandom",
        avatar_url=None,
        bio="Coffee enthusiast.",
        raw_metadata={"instance": "mastodon.social", "bot": False},
    )

    ranked, filtered = match_and_rank_candidates(req, [weak, strong])
    assert filtered == 0
    assert len(ranked) == 2
    assert ranked[0].candidate_id == "bluesky:did:1"
    assert ranked[0].match_score > ranked[1].match_score
    assert all(c.human_confirmation_required is True for c in ranked)

    strong_signals = {s.signal for s in ranked[0].match_signals}
    assert "name_exact_tokens" in strong_signals
    assert "handle_full_name" in strong_signals
    assert "location_hint_overlap" in strong_signals
    assert "avatar_present" in strong_signals
    assert any("does not filter by location" in n for n in ranked[0].uncertainty_notes)

    assert any("No profile picture" in n for n in ranked[1].uncertainty_notes)
    assert any("Mastodon search only covers" in n for n in ranked[1].uncertainty_notes)


def test_matcher_filters_opt_outs_by_handle_url_and_name() -> None:
    req = _make_request()
    store = InMemoryStore()
    store.add_opt_out(
        OptOutEntry(
            opt_out_id="opt_1",
            created_at=datetime.now(UTC),
            handle="@optedout.bsky.social",
        )
    )
    store.add_opt_out(
        OptOutEntry(
            opt_out_id="opt_2",
            created_at=datetime.now(UTC),
            profile_url="https://mastodon.social/@hidden/",
        )
    )

    c1 = CandidateProfile(
        candidate_id="bluesky:did:opt",
        source="bluesky",
        source_actor_id="did:opt",
        handle="optedout.bsky.social",
        display_name="Jane Doe",
        profile_url="https://bsky.app/profile/optedout.bsky.social",
    )
    c2 = CandidateProfile(
        candidate_id="mastodon:mastodon.social:opt",
        source="mastodon",
        source_actor_id="opt",
        handle="hidden@mastodon.social",
        display_name="Jane Doe",
        profile_url="https://mastodon.social/@hidden",
    )
    c3 = CandidateProfile(
        candidate_id="bluesky:did:keep",
        source="bluesky",
        source_actor_id="did:keep",
        handle="janedoe_ok.bsky.social",
        display_name="Jane Doe",
        profile_url="https://bsky.app/profile/janedoe_ok.bsky.social",
    )

    ranked, filtered = match_and_rank_candidates(req, [c1, c2, c3], store=store)
    assert filtered == 2
    assert [c.candidate_id for c in ranked] == ["bluesky:did:keep"]
