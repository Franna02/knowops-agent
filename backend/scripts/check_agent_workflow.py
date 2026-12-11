"""Real model smoke test using ONLY the hard-coded fictional IT incident below."""

import json
import sys
import uuid
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]


def main(restore_only=False):
    values = dotenv_values(ROOT / ".env")
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=110, trust_env=False) as client:
        login = client.post(
            "/api/v1/auth/login",
            json={"email": "wang@knowops.example", "password": values["DEMO_LOGIN_PASSWORD"]},
        )
        login.raise_for_status()
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}

        def call(method, path, body=None):
            response = client.request(method, "/api/v1" + path, headers=headers, json=body)
            response.raise_for_status()
            return response.json()

        try:
            org = next(o for o in call("GET", "/organizations") if o["slug"] == "demo-a")
            call("POST", "/auth/select-organization", {"organization_id": org["id"]})
            if restore_only:
                receipt = json.loads(
                    (ROOT / ".local-tmp" / "agent-smoke-result.json").read_text(encoding="utf-8")
                )
                restored = call("GET", "/agent/conversations/" + receipt["conversation_id"])
                assert len(restored["messages"]) == receipt["messages"]
                assert restored["drafts"][0]["status"] == "submitted"
                assert restored["drafts"][0]["ticket_id"] == receipt["ticket_id"]
                print("RESTART_RESTORE_PASSED", receipt["ticket_number"])
                return
            cid = str(uuid.uuid4())
            call(
                "POST",
                "/agent/conversations",
                {"id": cid, "title": "Agent 报修开发验收（虚构示例）"},
            )
            first = call(
                "POST",
                f"/agent/conversations/{cid}/messages",
                {
                    "request_id": str(uuid.uuid4()),
                    "expected_version": 1,
                    "mode": "ticket",
                    "content": (
                        "开发验收的虚构故障示例：VPN 连接失败。"
                        "暂未提供影响范围，请帮我整理报修并询问缺失信息。"
                    ),
                },
            )
            assert first["status"] == "waiting_input", "Expected missing-field follow-up"
            state = call("GET", "/agent/conversations/" + cid)
            second = call(
                "POST",
                f"/agent/conversations/{cid}/messages",
                {
                    "request_id": str(uuid.uuid4()),
                    "expected_version": state["version"],
                    "mode": "ticket",
                    "content": (
                        "继续这个虚构开发验收示例。标题：VPN 登录连接异常。"
                        "完整故障描述：今天上午9点开始，测试电脑登录 VPN 后持续提示连接超时，"
                        "重启客户端和电脑后仍未恢复，其他网络访问正常。"
                        "类别为 VPN，只影响我个人，优先级中。请生成草稿，等待我确认。"
                    ),
                },
            )
            assert second["status"] == "waiting_confirmation", (
                "Model did not produce complete fields"
            )
            state = call("GET", "/agent/conversations/" + cid)
            draft = state["drafts"][0]
            old = draft["revision"]["id"]
            fields = {
                k: draft["revision"][k]
                for k in ("title", "description", "category", "impact", "priority")
            }
            fields["title"] = "开发验收：VPN 连接异常（虚构工单）"
            changed = call(
                "PATCH",
                "/agent/drafts/" + draft["id"],
                {**fields, "expected_revision_id": old, "attachment_ids": []},
            )
            stale = client.post(
                "/api/v1/agent/drafts/" + draft["id"] + "/confirm",
                headers=headers,
                json={"revision_id": old},
            )
            assert stale.status_code == 409
            payload = {"revision_id": changed["revision"]["id"]}
            ticket = call("POST", "/agent/drafts/" + draft["id"] + "/confirm", payload)
            replay = call("POST", "/agent/drafts/" + draft["id"] + "/confirm", payload)
            assert ticket == replay
            restored = call("GET", "/agent/conversations/" + cid)
            assert restored["drafts"][0]["status"] == "submitted"
            receipt = {
                "conversation_id": cid,
                "draft_id": draft["id"],
                **ticket,
                "messages": len(restored["messages"]),
                "status": "passed",
            }
            (ROOT / ".local-tmp" / "agent-smoke-result.json").write_text(
                json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            print(
                "REAL_AGENT_FLOW_PASSED",
                ticket["ticket_number"],
                "messages=",
                len(restored["messages"]),
            )
        finally:
            client.post("/api/v1/auth/logout", headers=headers)


if __name__ == "__main__":
    try:
        main("--restore-only" in sys.argv)
    except (httpx.HTTPError, KeyError, StopIteration, AssertionError):
        print("Agent smoke test failed. No credentials or private messages logged.")
        raise SystemExit(1) from None
