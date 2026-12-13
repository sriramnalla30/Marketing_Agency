"""What the creative check is told: facts code can establish about the served ad. Fake model only."""
import json

import pytest

from campaign_agent.creative.media import MediaLibrary
from campaign_agent.data.dossier import build_dossier
from campaign_agent.planning.verify_terms import verify
from tests.test_creative import accept, run

SPOKEN = "media/cadbury/secret-santa-presenter-2127431434651045.mp4"


@pytest.fixture(scope="module")
def library(dataset_dir, tmp_path_factory):
    return MediaLibrary(dataset_dir, tmp_path_factory.mktemp("media"))


def media_of(store, ad_id):
    return store.ad(ad_id)["media_paths"]


def crop_term(quote):
    return {"kind": "creative_condition", "source_id": "ad-limit_703", "quote": quote, "text": "the cleared render"}


def test_a_crop_the_note_states_is_applied_even_when_the_reading_left_the_field_out(store):
    quote = "the only cleared render of the common storefront photo is the top 76% of its height"
    terms, rejected = verify([crop_term(quote)], build_dossier(store, "case_52"))
    assert rejected == () and terms[0].fields == {"keep_top_pct": 76}


@pytest.mark.parametrize("quote", ["The supplied Nashik caption", "cleared render of the common storefront photo"])
def test_no_crop_is_invented_where_the_note_states_none(store, quote):
    terms, _ = verify([crop_term(quote)], build_dossier(store, "case_52"))
    assert terms and "keep_top_pct" not in terms[0].fields


def test_the_sound_of_a_video_is_measured_from_its_track(store, library):
    assert library.sound(media_of(store, "ad_23")) == "silent"  # a track that holds digital silence
    assert library.sound(media_of(store, "ad_21")) == "audible"
    assert library.sound(media_of(store, "ad_33")) is None  # pictures have no sound
    assert library.sound(["media/cadbury/missing.mp4"]) is None


def payload_for(store, library, case_id, term):
    seen = []

    def vision(payload):
        seen.append(payload)
        return {"meets": True, "evidence": "seen", "shows": "a thing"}

    result, _ = run(store, case_id, {"terms": [term]}, accept, library, vision)
    return seen, result


def note_of(store, case_id, ad_id):
    for group in build_dossier(store, case_id)["ad_limits"]:
        row = group["current"]
        if row["ad_id"] == ad_id:
            return {"kind": "creative_condition", "source_id": row["limit_id"], "quote": row["reason"],
                    "text": "as the note says"}
    raise AssertionError(f"no note for {ad_id} in {case_id}")


def test_the_check_is_told_what_a_video_sounds_like(store, library):
    seen, result = payload_for(store, library, "case_237", note_of(store, "case_237", "ad_23"))
    assert sorted(p["sound"] for p in seen if "versions" not in p) == ["audible", "silent"]
    assert {c["ad_id"]: c["sound"] for c in result.trace["media_checks"]} == {"ad_21": "audible", "ad_23": "silent"}


def test_the_check_is_told_that_a_text_ad_has_no_picture_or_video(store, library):
    seen, _ = payload_for(store, library, "case_01", note_of(store, "case_01", "ad_12"))
    assert seen and all("no image or video" in p["media"] and "sound" not in p for p in seen if not p["frames"])
    assert any(not p["frames"] for p in seen)


# ---- versions that the separate checks could not tell apart -----------------

def judged(store, library, alone, together):
    """case_435, two versions of one placement: `alone` answers each single check, `together` the joint one."""
    seen = []

    def vision(payload):
        seen.append(payload)
        if "versions" in payload:
            return together(payload["versions"])
        return {"meets": alone.pop(0), "evidence": "one version", "shows": "a kitchen"}

    terms = [note_of(store, "case_435", ad) for ad in ("ad_220", "ad_221")]
    result, _ = run(store, "case_435", {"terms": terms}, accept, library, vision)
    checks = {c["ad_id"]: c["meets"] for c in result.trace["media_checks"]}
    funded = {a["ad_variant_id"] for a in json.loads(result.row["allocations_json"])}
    return [p for p in seen if "versions" in p], checks, funded, result


def only_the_first(versions):
    return {"ads": [{"ad_id": v["ad_id"], "meets": v["ad_id"] == "ad_220", "evidence": "side by side"}
                    for v in versions]}


@pytest.mark.parametrize("alone", [False, True])
def test_versions_that_all_fail_or_all_pass_alone_are_looked_at_together(store, library, alone):
    joint, checks, funded, result = judged(store, library, [alone, alone], only_the_first)
    assert len(joint) == 1 and [v["ad_id"] for v in joint[0]["versions"]] == ["ad_220", "ad_221"]
    first, second = (v["image_numbers"] for v in joint[0]["versions"])
    assert first and second and first + second == list(range(1, len(first + second) + 1))
    assert checks == {"ad_220": True, "ad_221": False} and funded == {"ad_220"}
    assert [c["separately"] for c in result.trace["media_checks"]] == [alone, alone]
    assert [c["purpose"] for c in result.trace["llm_calls"]].count("media_pair") == 1


def test_a_clear_split_needs_no_joint_look(store, library):
    joint, checks, funded, _ = judged(store, library, [True, False], only_the_first)
    assert joint == [] and checks == {"ad_220": True, "ad_221": False}


@pytest.mark.parametrize("reply", [{}, {"ads": "both"}, {"ads": [{"ad_id": "ad_220", "meets": True}]}])
def test_a_joint_answer_that_does_not_cover_every_version_changes_nothing(store, library, reply):
    joint, checks, funded, _ = judged(store, library, [False, False], lambda versions: reply)
    assert len(joint) == 1 and checks == {"ad_220": False, "ad_221": False} and funded == set()
