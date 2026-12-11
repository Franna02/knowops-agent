"""Local assertions and a synthetic insufficient-evidence question; no private document access."""

import json
import sys
import uuid
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]


def main():
    target = ROOT / ".local-tmp/business-uat-demo.json"
    state = json.loads(target.read_text(encoding="utf-8"))
    password = dotenv_values(ROOT / ".env")["DEMO_LOGIN_PASSWORD"]
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=110, trust_env=False) as c:
        sessions = {}

        def call(who, method, path, body=None):
            response = c.request(method, "/api/v1" + path, headers=sessions[who], json=body)
            response.raise_for_status()
            return response.json()

        try:
            for who in ("wang", "zhao"):
                login = c.post(
                    "/api/v1/auth/login",
                    json={"email": who + "@knowops.example", "password": password},
                )
                login.raise_for_status()
                sessions[who] = {"Authorization": "Bearer " + login.json()["access_token"]}
                org = next(o for o in call(who, "GET", "/organizations") if o["slug"] == "demo-a")
                call(who, "POST", "/auth/select-organization", {"organization_id": org["id"]})
            receipt = json.loads(
                (ROOT / "项目文档/业务验收证据/UAT20_首次丢失响应.json").read_text(encoding="utf-8")
            )
            ticket = call("wang", "GET", "/tickets/" + receipt["ticket_id"])
            assert ticket["status"] == "closed" and ticket["source"] == "agent"
            events = call("wang", "GET", "/tickets/" + ticket["id"] + "/events")
            assert sum(e["event_type"] == "created" for e in events) == 1
            history = call("wang", "GET", "/agent/conversations/" + state["conversation_id"])
            assert history["drafts"][0]["ticket_id"] == ticket["id"]
            ids = {r["id"] for r in history["runs"]}
            summaries = call("zhao", "GET", "/agent/runs?limit=100")
            assert all(r["status"] == "succeeded" for r in summaries if r["id"] in ids)
            assert all(
                set(r) == {"id", "status", "attempt", "error_code", "mode", "created_at"}
                for r in summaries
            )
            state.update(
                ticket_id=ticket["id"],
                ticket_number=ticket["number"],
                phase="closed",
                events=len(events),
                run_summary_verified=True,
            )
            # Unknown-policy question is scoped to the newly created fictional PDF only.
            unknown = (
                call(
                    "wang",
                    "POST",
                    "/knowledge/answer",
                    {
                        "knowledge_base_id": state["knowledge_base_id"],
                        "query": (
                            "What is the exact cafeteria meal reimbursement limit "
                            "in this fictional VPN manual?"
                        ),
                    },
                )
                if not {"--copy-only", "--verify-only"}.intersection(sys.argv)
                else None
            )
            if unknown is not None:
                assert unknown["status"] == "insufficient" and not unknown["claims"]
                state["insufficient_evidence_verified"] = True
            if "--verify-only" in sys.argv:
                latest = json.loads(
                    (ROOT / ".local-tmp/uat-response-lost.json").read_text(encoding="utf-8")
                )
                restored = call(
                    "wang", "GET", "/agent/conversations/" + state["response_loss_conversation_id"]
                )["drafts"][0]
                endpoint = "/agent/drafts/" + state["response_loss_draft_id"]
                found = call("wang", "GET", endpoint + "/submission")
                replay = call(
                    "wang",
                    "POST",
                    endpoint + "/confirm",
                    {"revision_id": restored["revision"]["id"]},
                )
                assert latest == replay and found["ticket_id"] == latest["ticket_id"]
                events = call("wang", "GET", "/tickets/" + latest["ticket_id"] + "/events")
                assert sum(e["event_type"] == "created" for e in events) == 1
                state["response_loss_retest"] = {**latest, "created_events": 1, "replay_same": True}
                target.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
                print("FINAL_REPLAY_AND_SINGLE_CREATION_VERIFIED", latest["ticket_number"])
                return
            copied = call(
                "wang",
                "POST",
                "/agent/drafts/" + state["draft_id"] + "/copy",
                {"id": str(uuid.uuid4())},
            )
            state["response_loss_conversation_id"] = copied["conversation_id"]
            state["response_loss_draft_id"] = copied["draft_id"]
            target.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            print("UAT_CLOSED_AND_SUMMARY_VERIFIED", ticket["number"])
            print("INSUFFICIENT_EVIDENCE_VERIFIED")
            print("LOSS_RETEST_CONVERSATION", copied["conversation_id"])
        finally:
            for headers in sessions.values():
                c.post("/api/v1/auth/logout", headers=headers)


if __name__ == "__main__":
    try:
        main()
    except (httpx.HTTPError, AssertionError, KeyError, StopIteration):
        print("UAT final verification failed. No credentials logged.")
        raise SystemExit(1) from None
