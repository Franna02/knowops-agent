import asyncio
import os
import uuid

import pytest
from test_auth_access import schema_url as schema_url  # noqa: F401
from test_auth_access import seeded_url as seeded_url  # noqa: F401
from test_auth_access import sql
from test_knowledge_retrieval import TestEmbedder, process
from test_knowledge_uploads import api as api  # noqa: F401
from test_knowledge_uploads import base, upload
from test_ticket_workflow import actor as actor  # noqa: F401

from app.services.answers import GeneratedAnswer, ModelFailure

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.getenv("KNOWOPS_RUN_DB_TESTS") != "1", reason="Requires local PostgreSQL"
    ),
]


class Generator:
    configured = True
    calls = 0

    async def generate(self, question, hits):
        self.calls += 1
        return GeneratedAnswer.model_validate(
            {
                "sufficient": True,
                "claims": [
                    {
                        "text": "联系 IT 申请权限。",
                        "evidence": [{"source_id": 1, "quote": "Request access from IT."}],
                    }
                ],
            }
        )


def ask(api, actor, kb, who="wang", org="a"):
    return api.post(
        "/api/v1/knowledge/answer",
        headers=actor(who, org),
        json={"query": "如何申请权限？", "knowledge_base_id": kb["id"]},
    )


def setup(api, actor):
    kb = base(api, actor, ["employee"])
    upload(api, actor, kb)
    process(api)
    api.app.state.embedder = TestEmbedder()
    api.app.state.answer_generator = Generator()
    return kb


def test_answer_sources_and_cross_org_no_model_call(api, actor):
    kb = setup(api, actor)
    result = ask(api, actor, kb)
    assert result.status_code == 200 and result.json()["status"] == "answered"
    assert result.json()["claims"][0]["evidence"][0]["quote"] in result.json()["hits"][0]["content"]
    assert ask(api, actor, kb, "zheng", "b").status_code == 404
    assert api.app.state.answer_generator.calls == 1


def test_no_hits_skips_generation(api, actor):
    kb = base(api, actor, ["employee"])
    api.app.state.embedder = TestEmbedder()
    api.app.state.answer_generator = Generator()
    assert ask(api, actor, kb).json()["status"] == "insufficient"
    assert api.app.state.answer_generator.calls == 0


def test_model_failure_returns_references_without_fabricated_answer(api, actor):
    kb = setup(api, actor)

    class Broken(Generator):
        async def generate(self, question, hits):
            raise ModelFailure("model_timeout")

    api.app.state.answer_generator = Broken()
    response = ask(api, actor, kb).json()
    assert response["status"] == "unavailable" and response["hits"] and not response["claims"]


@pytest.mark.parametrize("change", ["remove", "revoke"])
def test_permission_or_document_change_during_inference_discards_answer(
    api, actor, seeded_url, change
):
    kb = setup(api, actor)

    class Changing(Generator):
        async def generate(self, question, hits):
            if change == "remove":
                await asyncio.to_thread(
                    sql,
                    seeded_url,
                    "UPDATE knowops.documents SET is_removed=true, removed_at=now() WHERE id=:id",
                    id=hits[0]["document_id"],
                )
            else:
                await asyncio.to_thread(
                    sql,
                    seeded_url,
                    "DELETE FROM knowops.knowledge_base_role_grants WHERE knowledge_base_id=:id",
                    id=uuid.UUID(kb["id"]),
                )
            return await super().generate(question, hits)

    api.app.state.answer_generator = Changing()
    response = ask(api, actor, kb)
    assert response.status_code == (409 if change == "remove" else 404)
    assert "Request access" not in response.text
