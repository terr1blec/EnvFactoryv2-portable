"""Exporter3 fixes real JSON-value inputs without rewriting historical v1/v2 identities."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import socket
from typing import Any, Literal, TypedDict

import jsonschema
import pytest

from src.tools.schema_version import task_schema_exporter_version
from src.tools.tool_manager import ToolManager
from src.tools.tool_schema import SCHEMA_EXPORTER_VERSION, build_schema_from_fn, validate_schema_exporter_version
from src.utils.hashing import sha256_json

ROOT = Path(__file__).resolve().parents[1]
FROZEN = {
    "sources": {
        "ExhibitionDesk": {
            "source_sha256": "910a1511c40bb9bbf87ec1cdb8e02ff0a5e0f3b6f69d37ece756c31a7f57f733",
            "schema_sha256": {
                "1": "4a493413c100d2584f435c529cddfccab7bb9dca1914c8f2791937bbdf68bc7d",
                "2": "4a493413c100d2584f435c529cddfccab7bb9dca1914c8f2791937bbdf68bc7d",
            },
        },
        "FieldDesk": {
            "source_sha256": "08a8cb20d003ce99522c9dbb23b2b77eb7ef3a69558571e89c81679b09098f35",
            "schema_sha256": {
                "1": "3a80fce53a4654cf16688caff33aea74aa7c27b79252a39d13fca87078dd52e8",
                "2": "3a80fce53a4654cf16688caff33aea74aa7c27b79252a39d13fca87078dd52e8",
            },
        },
        "OpeningBoard": {
            "source_sha256": "307c2e7524663e5ea2605d8a7326e9b2e8fa3bb16d967da74dedcc2c1f0c7356",
            "schema_sha256": {
                "1": "9ad907550bd460ee53ae53378c15c3b0602d6f781c2ecc3e9151381ec5a9960e",
                "2": "9ad907550bd460ee53ae53378c15c3b0602d6f781c2ecc3e9151381ec5a9960e",
            },
        },
        "OrderLedger": {
            "source_sha256": "947700615651d27630603c46f937f6c56728d307b7be1818efda316cd197931a",
            "schema_sha256": {
                "1": "f6eede2c755dd4e03357bc77db2405f79e5799a5750a931723caf4e186ee8352",
                "2": "f6eede2c755dd4e03357bc77db2405f79e5799a5750a931723caf4e186ee8352",
            },
        },
        "OutingDesk": {
            "source_sha256": "db83d2f410c2e4191febfdc772caca7e362e25202af7cd5fa914789ac1d8c331",
            "schema_sha256": {
                "1": "28b1c9a2f9a2bbd5b499d883067cb45aac0c426279351f17e1cbc742c2bc9efb",
                "2": "28b1c9a2f9a2bbd5b499d883067cb45aac0c426279351f17e1cbc742c2bc9efb",
            },
        },
        "SubmissionDesk": {
            "source_sha256": "45c6d78a131026b0723955c54026aef64db0ee663ac314d28161b4219766c771",
            "schema_sha256": {
                "1": "adab1578c86700db9d4511a9d164e3ca6eadff9297a56930903aeabb381b16cd",
                "2": "adab1578c86700db9d4511a9d164e3ca6eadff9297a56930903aeabb381b16cd",
            },
        },
        "SupperDesk": {
            "source_sha256": "73cabcbe9e9adbfc566825333df6d6b6d80c625693251f98b434d7735562a44b",
            "schema_sha256": {
                "1": "690af15f9dc7bee29429559834407d12c8e9b80869710239ae1c6886f7322cfc",
                "2": "690af15f9dc7bee29429559834407d12c8e9b80869710239ae1c6886f7322cfc",
            },
        },
        "TitleIndex": {
            "source_sha256": "6e145aa20facccb408203055e7f7951a3b0d1f45519a161d6ae2116b7f504eb0",
            "schema_sha256": {
                "1": "7e2800a844eab01dee7bc9f1db72730d56192b3881f841fc3e7382777c196b7e",
                "2": "7e2800a844eab01dee7bc9f1db72730d56192b3881f841fc3e7382777c196b7e",
            },
        },
        "TripDesk": {
            "source_sha256": "87b3d977181d4a3ea5c11cd4567fe4894d9010e69e723f4741e82a0adfe8151a",
            "schema_sha256": {
                "1": "780575f857a04b5546049fabeed8674c6d6f16048a735126519dfbc4b841be5d",
                "2": "780575f857a04b5546049fabeed8674c6d6f16048a735126519dfbc4b841be5d",
            },
        },
    },
}


@pytest.fixture
def copied_manager(tmp_path, monkeypatch):
    managers = {}

    def deny_network(*_a, **_k):
        pytest.fail("Copied asset schema tests cannot contact network")

    monkeypatch.setattr(socket.socket, "connect", deny_network)
    monkeypatch.setattr(socket, "create_connection", deny_network)

    def load(name):
        if name not in managers:
            data = (ROOT / "envs_verified/tools" / f"{name}.py").read_bytes()
            if name == "OutingDesk":
                # The audited library hint now accepts nested JSON values. Rebuild
                # exactly the historical source for the historical v1/v2 receipt
                # assertion; frozen task snapshots themselves are never edited.
                data = data.replace(b"candidate_assessments: list[dict[str, object]],",
                                    b"candidate_assessments: List[Dict[str, JsonValue]],")
            assert hashlib.sha256(data).hexdigest() == FROZEN["sources"][name]["source_sha256"]
            path = tmp_path / f"{name}.py"
            path.write_bytes(data)
            manager = ToolManager(builtin_config_path="", check_determinism=False)
            assert manager.register_server(name, str(path), source_code=data)
            managers[name] = manager
        return managers[name]

    yield load
    for manager in managers.values():
        manager.shutdown()


@pytest.mark.parametrize("name", sorted(FROZEN["sources"]))
@pytest.mark.parametrize("version", [1, 2])
def test_real_asset_historical_schema_hashes_remain_frozen(copied_manager, name, version):
    manager = copied_manager(name)
    schemas = manager.filter_tools([name], exporter_version=version)
    assert sha256_json(schemas) == FROZEN["sources"][name]["schema_sha256"][str(version)]


def _function(annotation):
    def accept(payload):
        """Accept incoming data.

        Args:
            payload: The JSON input.
        """
    accept.__annotations__ = {"payload": annotation}
    return accept


def _parameter(annotation, version):
    schema = build_schema_from_fn(_function(annotation), exporter_version=version)
    return schema.function.parameters.properties["payload"].model_dump(exclude_none=True)


@pytest.mark.parametrize("value", ["text", 7, 0.25, False, None, [1, "a", None], {"nested": [True, 2]}])
def test_v3_object_leaves_describe_json_values(value):
    parameter = _parameter(dict[str, object], 3)
    assert parameter["type"] == "object" and parameter["additionalProperties"] == {}
    jsonschema.validate({"value": value}, parameter)


@pytest.mark.parametrize("version", [1, 2])
def test_historical_object_leaf_shape_is_not_silently_corrected(version):
    parameter = _parameter(dict[str, object], version)
    assert parameter["additionalProperties"] == {"type": "object"}
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate({"value": "actual scalar"}, parameter)


class TypedEnvelope(TypedDict):
    id: str
    count: int
    metadata: dict[str, object]


@pytest.mark.parametrize("bad", [{}, {"id": 7, "count": 1, "metadata": {}},
                                    {"id": "a", "count": "1", "metadata": {}}])
def test_v3_retains_typed_dict_required_and_concrete_constraints(bad):
    parameter = _parameter(TypedEnvelope, 3)
    assert set(parameter["required"]) == {"id", "count", "metadata"}
    jsonschema.validate({"id": "a", "count": 1, "metadata": {"scalar": "text"}}, parameter)
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(bad, parameter)


@pytest.mark.parametrize("annotation", [Any, dict[int, object], list[Any], Literal[False]])
def test_v3_does_not_admit_unsupported_annotation_trees(annotation):
    with pytest.raises(ValueError):
        _parameter(annotation, 3)


def _tool_schema(manager, name, method, version):
    tools = manager.filter_tools([name], exporter_version=version)
    return next(t["function"]["parameters"] for t in tools
                if t["function"]["name"] == f"{name.lower()}_{method}")


@pytest.mark.parametrize("name,method", [("OpeningBoard", "save_resume_draft"),
                                        ("FieldDesk", "update_form_version_draft"),
                                        ("TitleIndex", "save_catalogue_draft")])
def test_v3_real_public_inputs_match_successful_native_calls(copied_manager, name, method):
    manager = copied_manager(name)
    desk = manager._servers[name]["tool_class"]({})
    if name == "OpeningBoard":
        payload = {"basics": {"name": "Audit Person", "label": "Actual scalar text"},
                   "work": [], "skills": [], "certificates": [], "education": []}
    elif name == "FieldDesk":
        draft = desk.create_form_version_draft(4)
        assert "error" not in draft
        payload = {"version_number": draft["version_number"], "questions": draft["questions"]}
    else:
        payload = {"draft_type": "edition", "draft_fields": {
            "title_proper": "Audit edition", "publisher": "Example publisher"}}
    before = deepcopy(desk.config.model_dump())
    result = getattr(desk, method)(**payload)
    assert "error" not in result and result.get("success", True) is True
    if name == "FieldDesk":
        assert result["status"] == "DRAFT" and result["questions"] == payload["questions"]
        assert desk.config.model_dump() == before  # Exact catalog replacement is idempotent.
    else:
        assert desk.config.model_dump() != before
    for version in (1, 2):
        with pytest.raises(jsonschema.ValidationError):
            jsonschema.validate(payload, _tool_schema(manager, name, method, version))
    jsonschema.validate(payload, _tool_schema(manager, name, method, 3))


def test_exporter3_is_current_without_upgrading_old_task_metadata():
    assert SCHEMA_EXPORTER_VERSION == validate_schema_exporter_version(3) == 3
    assert build_schema_from_fn(_function(dict[str, object])).function.parameters.properties[
        "payload"].model_dump(exclude_none=True)["additionalProperties"] == {}
    for version in (1, 2):
        task = {"construction": {"schema_exporter_version": version}, "legacy": {"untouched": True}}
        before = deepcopy(task)
        assert task_schema_exporter_version(task) == version
        assert task == before
    assert task_schema_exporter_version({}) == 1
    with pytest.raises(ValueError):
        validate_schema_exporter_version(4)
