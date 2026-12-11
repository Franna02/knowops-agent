"""Real HTTP smoke check against the local app; never prints credentials."""

import os
import sys
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]


def main():
    values = dotenv_values(ROOT / ".env")
    if not values.get("ANSWER_API_KEY"):
        print("Set ANSWER_API_KEY in the local .env and restart the API first.")
        return 2
    with httpx.Client(
        base_url=os.getenv("KNOWOPS_API_URL", "http://127.0.0.1:8000"), timeout=110, trust_env=False
    ) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "zhao@knowops.example", "password": values["DEMO_LOGIN_PASSWORD"]},
        )
        login.raise_for_status()
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}
        try:
            orgs = client.get("/api/v1/organizations", headers=headers)
            orgs.raise_for_status()
            org = next(o for o in orgs.json() if o["slug"] == "demo-a")
            selection = client.post(
                "/api/v1/auth/select-organization",
                headers=headers,
                json={"organization_id": org["id"]},
            )
            selection.raise_for_status()
            response = client.post(
                "/api/v1/knowledge/answer",
                headers=headers,
                json={
                    "query": "这份知识库上传验收文档用于验证什么？",
                    "knowledge_base_id": "c9a31ff9-9d45-4086-bd09-6668c9e46397",
                },
            )
            response.raise_for_status()
            body = response.json()
            print(
                "status:",
                body["status"],
                "claims:",
                len(body["claims"]),
                "sources:",
                len(body["hits"]),
            )
            if body.get("error_code"):
                print("error_code:", body["error_code"])
            if body["status"] != "answered":
                return 1
            for claim in body["claims"]:
                for evidence in claim["evidence"]:
                    assert evidence["quote"] in body["hits"][evidence["source_id"] - 1]["content"]
            print("Real model answer and exact source quotations verified.")
        finally:
            client.post("/api/v1/auth/logout", headers=headers)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (httpx.HTTPError, KeyError, StopIteration, AssertionError):
        print("Smoke check failed; check service configuration. No credentials logged.")
        sys.exit(1)
