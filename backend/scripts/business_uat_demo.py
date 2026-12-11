"""Prepare synthetic PDF -> real RAG -> pending draft; UI completes confirmation/lifecycle."""

import io
import json
import time
import uuid
from pathlib import Path

import httpx
from dotenv import dotenv_values
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / ".local-tmp" / "business-uat-demo.json"


def manual():
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=800)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    stream = DecodedStreamObject()
    stream.set_data(
        b"BT /F1 12 Tf 30 740 Td (Fictional UAT VPN manual) Tj 0 -24 Td "
        b"(VPN activation: contact the IT help desk to request access.) Tj 0 -24 Td "
        b"(If VPN login still fails, submit a support ticket with the error and impact.) Tj ET"
    )
    page[NameObject("/Contents")] = writer._add_object(stream)
    data = io.BytesIO()
    writer.write(data)
    return data.getvalue()


def main():
    values = dotenv_values(ROOT / ".env")
    with httpx.Client(base_url="http://127.0.0.1:8000", timeout=110, trust_env=False) as client:
        sessions = {}

        def call(who, method, path, body=None, **kwargs):
            response = client.request(
                method, "/api/v1" + path, headers=sessions[who], json=body, **kwargs
            )
            response.raise_for_status()
            return response.json()

        try:
            for who in ("zhao", "wang", "li"):
                response = client.post(
                    "/api/v1/auth/login",
                    json={
                        "email": who + "@knowops.example",
                        "password": values["DEMO_LOGIN_PASSWORD"],
                    },
                )
                response.raise_for_status()
                sessions[who] = {"Authorization": "Bearer " + response.json()["access_token"]}
                org = next(o for o in call(who, "GET", "/organizations") if o["slug"] == "demo-a")
                call(who, "POST", "/auth/select-organization", {"organization_id": org["id"]})
            kb = call(
                "zhao",
                "POST",
                "/knowledge-bases",
                {
                    "submission_key": str(uuid.uuid4()),
                    "name": "完整业务验收：虚构VPN手册",
                    "granted_roles": ["employee", "handler"],
                },
            )
            response = client.post(
                "/api/v1/knowledge-bases/" + kb["id"] + "/documents",
                headers={**sessions["zhao"], "Content-Type": "application/pdf"},
                params={
                    "filename": "fictional-uat-vpn.pdf",
                    "upload_key": str(uuid.uuid4()),
                    "title": "虚构VPN验收手册",
                },
                content=manual(),
            )
            response.raise_for_status()
            uploaded = response.json()
            for _ in range(60):
                doc = call("zhao", "GET", "/documents/" + uploaded["document"]["id"])
                if doc["latest_version"]["status"] in ("ready", "failed"):
                    break
                time.sleep(1)
            assert doc["latest_version"]["status"] == "ready"
            cid = str(uuid.uuid4())
            call(
                "wang",
                "POST",
                "/agent/conversations",
                {"id": cid, "title": "完整业务验收：VPN咨询与报修（虚构）"},
            )
            first = call(
                "wang",
                "POST",
                f"/agent/conversations/{cid}/messages",
                {
                    "request_id": str(uuid.uuid4()),
                    "expected_version": 1,
                    "mode": "answer",
                    "knowledge_base_id": kb["id"],
                    "content": (
                        "How can I activate VPN access according to this fictional UAT manual?"
                    ),
                },
            )
            assert first["status"] == "succeeded", first.get("error_code")
            state = call("wang", "GET", "/agent/conversations/" + cid)
            assert "[" in state["messages"][-1]["content"]
            second = call(
                "wang",
                "POST",
                f"/agent/conversations/{cid}/messages",
                {
                    "request_id": str(uuid.uuid4()),
                    "expected_version": state["version"],
                    "mode": "ticket",
                    "content": (
                        "开发验收虚构故障仍未解决，请整理报修。标题：VPN授权后连接失败。"
                        "描述：测试电脑今天上午十点完成虚构VPN账号授权后，登录仍持续提示超时，"
                        "重启客户端和电脑两次均无效，普通网页可正常访问。"
                        "只影响我个人，类别VPN，优先级中。"
                    ),
                },
            )
            assert second["status"] == "waiting_confirmation", second.get("error_code")
            state = call("wang", "GET", "/agent/conversations/" + cid)
            draft = state["drafts"][0]
            assert not draft["ticket_id"]
            receipt = {
                "knowledge_base_id": kb["id"],
                "document_id": doc["id"],
                "version_id": doc["current_version_id"],
                "conversation_id": cid,
                "draft_id": draft["id"],
                "revision_id": draft["revision"]["id"],
                "messages": len(state["messages"]),
                "phase": "waiting_confirmation",
            }
            OUT.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
            print("UAT_REAL_RAG_AND_PENDING_DRAFT_READY", cid)
        finally:
            for headers in sessions.values():
                client.post("/api/v1/auth/logout", headers=headers)


if __name__ == "__main__":
    try:
        main()
    except (httpx.HTTPError, AssertionError, KeyError, StopIteration):
        print("UAT preparation failed. No credentials logged.")
        raise SystemExit(1) from None
