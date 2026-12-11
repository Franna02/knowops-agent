"""Exercise the running API without printing passwords or bearer tokens."""

import argparse
from pathlib import Path

import httpx
from dotenv import dotenv_values


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    values = dotenv_values(Path(__file__).resolve().parents[2] / ".env")
    password = values.get("DEMO_LOGIN_PASSWORD")
    if not password:
        raise SystemExit("Demo password is not configured. Run seed_demo.py first.")
    with httpx.Client(
        base_url=f"http://127.0.0.1:{args.port}", trust_env=False, timeout=10
    ) as client:
        response = client.post(
            "/api/v1/auth/login", json={"email": "wang@knowops.example", "password": password}
        )
        if response.status_code != 200:
            raise SystemExit(f"Login failed: HTTP {response.status_code}. No credentials printed.")
        client.headers["Authorization"] = "Bearer " + response.json()["access_token"]
        try:
            assert client.get("/api/v1/auth/me").status_code == 200
            organizations = client.get("/api/v1/organizations")
            assert organizations.status_code == 200
            org = next(o for o in organizations.json() if o["slug"] == "demo-a")
            assert (
                client.post(
                    "/api/v1/auth/select-organization", json={"organization_id": org["id"]}
                ).status_code
                == 200
            )
            tickets = client.get("/api/v1/tickets")
            assert tickets.status_code == 200
            assert client.get("/api/v1/members").status_code == 403
            print("Login, identity, organization selection and protected ticket list: passed.")
            print("Employee access to administrator member list: HTTP 403 as expected.")
        finally:
            client.post("/api/v1/auth/logout")
        assert client.get("/api/v1/auth/me").status_code == 401
        print("Logout invalidated the session: HTTP 401 as expected.")
        print("No password or bearer token was printed.")


if __name__ == "__main__":
    main()
