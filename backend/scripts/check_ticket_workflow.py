"""Create one visible demo ticket and verify the running HTTP workflow through closure."""

import argparse
import json
import uuid
from contextlib import ExitStack
from pathlib import Path

import httpx
from dotenv import dotenv_values


def expected(response, status):
    if response.status_code != status:
        raise SystemExit(
            f"Workflow check failed: expected HTTP {status}, got {response.status_code}."
        )
    return response.json() if response.content else None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    password = dotenv_values(Path(__file__).resolve().parents[2] / ".env").get(
        "DEMO_LOGIN_PASSWORD"
    )
    if not password:
        raise SystemExit("Demo password is not configured. Run seed_demo.py first.")
    clients = {}
    with ExitStack() as stack:
        try:
            for name in ("wang", "zhao", "li", "zhou"):
                client = stack.enter_context(
                    httpx.Client(
                        base_url=f"http://127.0.0.1:{args.port}", trust_env=False, timeout=10
                    )
                )
                token = expected(
                    client.post(
                        "/api/v1/auth/login",
                        json={"email": name + "@knowops.example", "password": password},
                    ),
                    200,
                )["access_token"]
                client.headers["Authorization"] = "Bearer " + token
                clients[name] = client
                orgs = expected(client.get("/api/v1/organizations"), 200)
                org = next(row for row in orgs if row["slug"] == "demo-a")
                expected(
                    client.post(
                        "/api/v1/auth/select-organization", json={"organization_id": org["id"]}
                    ),
                    200,
                )
            owner, admin, li, zhou = (clients[name] for name in ("wang", "zhao", "li", "zhou"))
            body = {
                "submission_key": str(uuid.uuid4()),
                "title": "工单流程验收 VPN 报修",
                "description": (
                    "本条为开发阶段的流程验证工单，"
                    "用于确认创建、分配、回复、解决、重开、转交和关闭均能正确保存。"
                ),
                "category": "vpn",
                "impact": "individual",
                "priority": "medium",
            }
            ticket = expected(owner.post("/api/v1/tickets", json=body), 201)
            base = "/api/v1/tickets/" + ticket["id"]
            replay = expected(owner.post("/api/v1/tickets", json=body), 200)
            assert replay["id"] == ticket["id"]
            handlers = expected(admin.get("/api/v1/ticket-handlers"), 200)
            handler_ids = {row["display_name"]: row["membership_id"] for row in handlers}

            def run(client, action, **extra):
                nonlocal ticket
                result = expected(
                    client.post(
                        base + "/" + action, json={"expected_version": ticket["version"], **extra}
                    ),
                    201 if action == "comments" else 200,
                )
                ticket = result["ticket"] if action == "comments" else result

            run(admin, "assign", assigned_to_membership_id=handler_ids["李工"])
            assert ticket["status"] == "pending"
            run(li, "start")
            old_version = ticket["version"]
            run(li, "comments", content="正在核对 VPN 权限与网络配置。")
            expected(
                li.post(
                    base + "/resolve",
                    json={
                        "expected_version": old_version,
                        "resolution": "旧页面不能覆盖刚刚添加的处理回复。",
                    },
                ),
                409,
            )
            run(li, "resolve", resolution="已恢复 VPN 账号权限，请员工重新连接并验证。")
            expected(admin.post(base + "/close", json={"expected_version": ticket["version"]}), 403)
            run(owner, "reopen", reason="重新连接后依然无法访问企业内网。")
            run(
                admin,
                "assign",
                assigned_to_membership_id=handler_ids["周工"],
                reason="转交网络处理人员进一步排查路由配置。",
            )
            expected(
                li.post(
                    base + "/comments",
                    json={
                        "expected_version": ticket["version"],
                        "content": "原处理人不能继续写入。",
                    },
                ),
                404,
            )
            run(zhou, "comments", content="已定位并修复企业内网路由配置。")
            run(zhou, "resolve", resolution="VPN 账号与内网路由均已验证，当前可以正常连接。")
            run(owner, "close")
            assert ticket["status"] == "closed" and ticket["closed_at"]
            expected(
                owner.post(
                    base + "/comments",
                    json={"expected_version": ticket["version"], "content": "关闭后不可回复。"},
                ),
                409,
            )
            events = expected(owner.get(base + "/events"), 200)
            assert len(events) == 10
            assert len(expected(owner.get(base + "/comments"), 200)) == 2
            replay = expected(owner.post("/api/v1/tickets", json=body), 200)
            assert replay["id"] == ticket["id"] and replay["status"] == "closed"
            print(
                "HTTP ticket workflow passed: create, replay, assign, start, reply, "
                "resolve, reopen, reassign and close."
            )
            print(
                "Stale version, non-owner closure, previous handler "
                "and closed-ticket writes were rejected."
            )
            print(
                json.dumps(
                    {
                        "ticket_id": ticket["id"],
                        "number": ticket["number"],
                        "status": ticket["status"],
                        "version": ticket["version"],
                        "events": len(events),
                    },
                    ensure_ascii=True,
                )
            )
            print("One closed demonstration ticket was saved. No passwords or tokens were printed.")
        finally:
            for client in clients.values():
                client.post("/api/v1/auth/logout")


if __name__ == "__main__":
    main()
