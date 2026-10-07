import json
from pathlib import Path

import pytest

from dossify.enrich import Entry, enrich, load_entries, report_markdown


def people():
    return {
        "Ann Example": {"instagram_names": ["Ann 🌸"], "instagram_usernames": ["ann_ex"], "facebook_names": [], "facebook_usernames": []},
        "Bob Sample": {"instagram_names": [], "instagram_usernames": ["bobby", "bob.second"], "facebook_names": ["Bob Sample"],
                       "facebook_usernames": []},
        "Cy Twin": {"instagram_names": ["Twin"], "instagram_usernames": [], "facebook_names": [], "facebook_usernames": []},
        "Di Twin": {"instagram_names": ["Twin"], "instagram_usernames": [], "facebook_names": [], "facebook_usernames": []},
    }


def ig(name, username):
    return Entry("instagram", name, username, "t.json")


def test_a_known_username_gains_its_display_name_and_matching_ignores_case() -> None:
    result, report = enrich(people(), [ig("Ann Example", "ANN_EX")])
    assert result["Ann Example"]["instagram_names"] == ["Ann 🌸", "Ann Example"]
    assert report.names_added == [("Ann Example", "instagram", "Ann Example")] and not report.conflicts


def test_a_known_display_name_gains_its_username_and_nobody_is_created() -> None:
    result, report = enrich(people(), [ig("Ann 🌸", "ann_new"), ig("Stranger", "stranger1")])
    assert result["Ann Example"]["instagram_usernames"] == ["ann_ex", "ann_new"]
    assert set(result) == set(people()) and report.unmatched == 1


def test_ambiguity_and_conflicts_are_reported_and_left_alone() -> None:
    result, report = enrich(people(), [ig("Twin", "twin_handle"), ig("Bob Sample", "ann_ex")])
    assert result == enrich(people(), [])[0]
    assert len(report.ambiguous) == 1 and "Cy Twin" in report.ambiguous[0]
    # @ann_ex is Ann's, and "Bob Sample" is Bob's name on another site: that is a conflict, not a new name for Ann
    assert len(report.conflicts) == 1 and "Bob Sample" in report.conflicts[0] and "Ann Example" in report.conflicts[0]
    _, report = enrich(people(), [ig("Ann 🌸", "bobby")])
    assert len(report.conflicts) == 1


def test_a_second_account_is_paired_with_its_display_name() -> None:
    result, report = enrich(people(), [ig("Bobby B", "bobby")])
    assert {"handle": "bobby", "display": "Bobby B"} in result["Bob Sample"]["instagram"]
    assert report.pairs_added == [("Bob Sample", "bobby", "Bobby B")]
    again, second = enrich(result, [ig("Bobby B", "bobby")])
    assert again == result and not second.changed                 # running it twice changes nothing


def test_sites_do_not_mix() -> None:
    result, _ = enrich(people(), [Entry("facebook", "Bob Sample", "bob.sample", "t")])
    assert result["Bob Sample"]["facebook_usernames"] == ["bob.sample"] and result["Bob Sample"]["instagram_usernames"] == ["bobby", "bob.second"]


def test_the_input_is_never_mutated_and_names_equal_to_the_username_are_skipped() -> None:
    original = people()
    snapshot = json.dumps(original, sort_keys=True)
    result, _ = enrich(original, [ig("ann_ex", "ann_ex")])
    assert json.dumps(original, sort_keys=True) == snapshot and result["Ann Example"]["instagram_names"] == ["Ann 🌸"]


def test_loading_the_three_shapes(tmp_path: Path) -> None:
    a = tmp_path / "ig.json"
    a.write_text(json.dumps({"relationships_followers": [{"name": "A", "username": "a1"}],
                             "relationships_following": [{"name": "A", "username": "a1"}, {"name": "", "username": "b1"}]}))
    assert [(e.site, e.username) for e in load_entries(a)] == [("instagram", "a1"), ("instagram", "b1")]
    f = tmp_path / "fb.json"
    f.write_text(json.dumps({"friends_v2": [{"name": "F", "username": "f.one"}]}))
    assert [(e.site, e.name) for e in load_entries(f)] == [("facebook", "F")]
    plain = tmp_path / "plain.json"
    plain.write_text(json.dumps([{"name": "P", "username": "p1"}]))
    with pytest.raises(ValueError, match="--site"):
        load_entries(plain)
    assert load_entries(plain, "facebook")[0].site == "facebook"
    with pytest.raises(ValueError, match="holds instagram"):
        load_entries(a, "facebook")


def test_the_report_is_marked_sensitive_and_says_whether_it_wrote() -> None:
    _, report = enrich(people(), [ig("Ann Example", "ann_ex")])
    text = report_markdown(report, ["ig.json"], applied=False)
    assert "SENSITIVE" in text and "no (dry run)" in text and "Ann Example" in text


def test_one_word_display_name_matches_are_flagged_for_a_second_look() -> None:
    data = people()
    data["Ann Example"]["instagram_names"].append("Annie")
    _, report = enrich(data, [ig("Annie", "ann_new")])
    assert report.weak == [("Ann Example", "instagram", "ann_new", "Annie")]
    assert "Check these" in report_markdown(report, ["x"], False)
