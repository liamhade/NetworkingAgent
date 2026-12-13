"""Target companies and roles on requests, drafts, configurations and history (temp DB)."""

import json

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

import server
from schemas import SearchRequest
from userdata import history
from userdata.search_params import SearchParams

client = TestClient(server.app)
BASE = {"background": "Analyst", "location": "NYC", "looking_for": "Data roles"}
TARGETS = {"companies": ["Ramp", "Acme, Inc."], "roles": ["Data Analyst"]}


@pytest.mark.parametrize("model", [SearchRequest, SearchParams])
def test_names_are_trimmed_and_blanks_and_repeats_removed(model) -> None:
    request = model(**BASE, companies=[" Ramp ", "", "ramp", "  ", "Notion"], roles=None)
    assert request.companies == ["Ramp", "Notion"]
    assert request.roles == []


@pytest.mark.parametrize("model", [SearchRequest, SearchParams])
def test_limits(model) -> None:
    companies = [f"Company {i}" for i in range(10)]
    assert model(**BASE, companies=[*companies, "", "COMPANY 3"]).companies == companies
    assert model(**BASE, roles=["x" * 2000]).roles == ["x" * 2000]
    for bad in (
        {"companies": [*companies, "One more"]},
        {"companies": ["x" * 201]},
        {"companies": "Ramp"},
        {"companies": [1]},
        {"roles": [f"Role {i}" for i in range(6)]},
        {"roles": ["x" * 2001]},
    ):
        with pytest.raises(ValidationError):
            model(**BASE, **bad)


def test_both_fields_are_optional() -> None:
    request = SearchRequest.model_validate(BASE)
    assert request.companies == [] and request.roles == []


def test_drafts_and_configurations_keep_the_targets() -> None:
    put = client.put("/api/search/params", json=TARGETS).json()
    assert {k: put[k] for k in TARGETS} == TARGETS
    assert client.get("/api/search/params").json() == put
    created = client.post("/api/search/configs", json={"params": BASE | TARGETS}).json()
    assert {k: created["params"][k] for k in TARGETS} == TARGETS
    assert client.get("/api/search/configs").json() == [created]


def test_history_keeps_the_targets() -> None:
    saved = history.start_search(
        "TEST_USER", SearchRequest.model_validate(BASE | TARGETS), history.new_search_id()
    )
    loaded = history.get_search("TEST_USER", saved.id)
    assert loaded is not None
    assert loaded.request.companies == TARGETS["companies"]
    assert loaded.request.roles == TARGETS["roles"]


def test_files_saved_before_the_targets_existed_still_load(isolated_database) -> None:
    saved = history.start_search(
        "TEST_USER", SearchRequest.model_validate(BASE), history.new_search_id()
    )
    client.put("/api/search/params", json=BASE)
    client.post("/api/search/configs", json={"params": BASE})
    folder = isolated_database / "users" / "TEST_USER"
    for path in folder.rglob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        configs = data.get("configs", []) if isinstance(data, dict) else []
        for holder in (data, *[c["params"] for c in configs]):
            for params in (holder, holder.get("request", {})):
                params.pop("companies", None)
                params.pop("roles", None)
        path.write_text(json.dumps(data), encoding="utf-8")
        assert '"roles"' not in path.read_text(encoding="utf-8")

    assert client.get("/api/search/params").json()["companies"] == []
    assert client.get("/api/search/configs").json()[0]["params"]["roles"] == []
    loaded = history.get_search("TEST_USER", saved.id)
    assert loaded is not None and loaded.request.companies == []
