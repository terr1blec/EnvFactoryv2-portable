"""SiteIndex's schema metadata has one contract at load, authoring and public save."""

import copy

import pytest
from pydantic import ValidationError

from envs_verified.tools.SiteIndex import (
    CASE_REFERENCE,
    SITE_CODE_CATALOG,
    MainModel,
    SiteIndex,
    validate_authoring,
)


def _columns(index):
    return index.get_table_draft(CASE_REFERENCE)["columns"]


def test_public_manifest_roundtrip_preserves_published_metadata_and_history():
    index = SiteIndex({})
    opening = index.config.model_dump()
    columns = _columns(index)
    assert columns[0]["column_name"] == "site_code"
    assert columns[0]["allowed_values"] is None
    result = index.save_table_columns(CASE_REFERENCE, "site_code", columns)
    assert result["columns"] == columns
    restored = SiteIndex(index.config.model_dump())
    assert _columns(restored) == columns
    assert restored.config.model_dump()["versions"] == opening["versions"]
    for key, event in opening["events"].items():
        assert restored.config.events[key].model_dump() == event
    for mode in ("seed", "advance"):
        validate_authoring(opening, restored.config.model_dump(), mode)


def test_published_manifest_can_be_restored_without_mutating_the_publication():
    index = SiteIndex({})
    published = index.describe_reference_table(CASE_REFERENCE, 3)
    frozen = copy.deepcopy(index.config.versions["3"].model_dump())
    result = index.save_table_columns(CASE_REFERENCE, "site_code", published["columns"])
    assert result["columns"] == published["columns"]
    assert index.config.versions["3"].model_dump() == frozen
    assert index.describe_reference_table(CASE_REFERENCE, 3) == published


@pytest.mark.parametrize("name,change,code", [
    ("site_code", {"allowed_values": SITE_CODE_CATALOG}, "unexpected_allowed_values"),
    ("site_code", {"allowed_values": []}, "unexpected_allowed_values"),
    ("site_name", {"allowed_values": ["Station"]}, "unexpected_allowed_values"),
    ("zone_code", {"allowed_values": None}, "enumerated_column_without_allowed_values"),
    ("zone_code", {"allowed_values": []}, "enumerated_column_without_allowed_values"),
    ("zone_code", {"allowed_values": ["Z1", "Z2", "Z3", "Z4"]}, "invalid_allowed_values"),
    ("zone_code", {"allowed_values": ["Z1", "Z2", "Z3", "Z1"]}, "invalid_allowed_values"),
    ("site_code", {"semantic_role": "ATTRIBUTE"}, "join_key_role_missing"),
    ("site_code", {"unique": False}, "join_key_not_unique"),
    ("site_code", {"required": False}, "join_key_not_unique"),
    ("site_name", {"semantic_role": "JOIN_KEY"}, "join_key_role_missing"),
    ("site_name", {"description": " "}, "invalid_columns"),
    ("site_name", {"required": "true"}, "invalid_columns"),
])
def test_invalid_metadata_is_rejected_at_every_entry_point(name, change, code):
    index = SiteIndex({})
    opening = index.config.model_dump()
    columns = _columns(index)
    next(column for column in columns if column["column_name"] == name).update(change)
    assert index.save_table_columns(CASE_REFERENCE, "site_code", columns)["error"]["code"] == code
    assert index.config.model_dump() == opening

    draft = copy.deepcopy(opening)
    draft["columns"][name].update(change)
    published = copy.deepcopy(opening)
    next(column for column in published["versions"]["3"]["columns"] if column["column_name"] == name).update(change)
    for invalid in (draft, published):
        with pytest.raises(ValidationError):
            MainModel.model_validate(invalid)
        with pytest.raises(ValidationError):
            SiteIndex(invalid)
        for mode in ("seed", "advance"):
            with pytest.raises(ValueError):
                validate_authoring(opening, invalid, mode)


def test_incomplete_draft_is_repairable_but_incomplete_publication_is_not_a_schema():
    opening = MainModel().model_dump()
    incomplete = copy.deepcopy(opening)
    del incomplete["columns"]["site_status"]
    validate_authoring(opening, incomplete, "seed")
    index = SiteIndex(incomplete)
    refused = index.save_table_columns(CASE_REFERENCE, "site_code", _columns(index))
    assert refused["error"]["code"] == "undocumented_column"
    complete = opening["versions"]["3"]["columns"]
    assert index.save_table_columns(CASE_REFERENCE, "site_code", complete)["column_count"] == 6

    incomplete["versions"]["3"]["columns"].pop()
    incomplete["versions"]["3"]["column_count"] = 5
    with pytest.raises(ValueError, match="omits table column"):
        validate_authoring(opening, incomplete, "seed")


@pytest.mark.parametrize("change", ["duplicate_position", "gapped_publication", "wrong_column_key", "wrong_primary_key"])
def test_seed_manifest_identity_and_positions_must_be_roundtrippable(change):
    opening = MainModel().model_dump()
    invalid = copy.deepcopy(opening)
    if change == "duplicate_position":
        invalid["columns"]["site_name"]["position"] = 1
    elif change == "gapped_publication":
        invalid["versions"]["3"]["columns"][-1]["position"] = 7
    elif change == "wrong_column_key":
        invalid["columns"]["site_name"]["column_name"] = "zone_code"
    else:
        invalid["drafts"][CASE_REFERENCE]["primary_key"] = "site_name"
    with pytest.raises(ValueError):
        validate_authoring(opening, invalid, "seed")
    with pytest.raises(ValidationError):
        SiteIndex(invalid)


def test_enum_subsets_preserve_catalog_and_exact_supplied_order():
    index = SiteIndex({})
    columns = _columns(index)
    for column in columns:
        if column["column_name"] == "site_status":
            column["allowed_values"] = ["ACTIVE"]
        elif column["column_name"] == "zone_code":
            column["allowed_values"] = ["Z3", "Z1", "Z2"]
    saved = index.save_table_columns(CASE_REFERENCE, "site_code", columns)
    assert saved["columns"] == columns
    restored = SiteIndex(index.config.model_dump())
    assert _columns(restored) == columns
    assert restored.config.columns["site_code"].allowed_values is None


def test_public_row_edit_can_outgrow_draft_subset_without_corrupting_metadata():
    index = SiteIndex({})
    opening = index.config.model_dump()
    columns = _columns(index)
    status_column = next(column for column in columns if column["column_name"] == "site_status")
    status_column["allowed_values"] = ["ACTIVE"]
    assert "error" not in index.save_table_columns(CASE_REFERENCE, "site_code", columns)
    assert "error" not in index.retire_site(CASE_REFERENCE, "S01", "STOP_DECOMMISSIONED", "Stop closed.")
    state = index.config.model_dump()
    restored = SiteIndex(state)
    readiness = restored.check_publication_readiness(CASE_REFERENCE, 2, 3)
    assert any(finding["code"] == "column_values_outside_allowed" for finding in readiness["findings"])
    assert restored.save_table_columns(CASE_REFERENCE, "site_code", _columns(restored))["error"]["code"] == "column_values_outside_allowed"
    # Seed cannot claim this was a valid saved opening manifest, but an already
    # running world's repairable draft remains loadable and can advance its clock.
    with pytest.raises(ValueError, match="outside its allowed_values"):
        validate_authoring(opening, state, "seed")
    validate_authoring(state, state, "advance")
    status_column["allowed_values"] = ["ACTIVE", "TEMPORARILY_CLOSED", "RETIRED"]
    assert "error" not in restored.save_table_columns(CASE_REFERENCE, "site_code", columns)
    assert SiteIndex(restored.config.model_dump()).config.sites["S01"].site_status == "RETIRED"
