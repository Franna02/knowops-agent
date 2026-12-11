"""Configure a dedicated local API login, without creating business tables."""

import asyncio
import re
import secrets
from pathlib import Path

import asyncpg
from dotenv import dotenv_values

PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = PROJECT_ROOT / ".env"


def configure_env() -> dict[str, str | None]:
    if not ENV_PATH.is_file():
        raise ValueError("Initialize the root .env before configuring the API")

    values = dotenv_values(ENV_PATH, encoding="utf-8")
    for key in ("POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
        if not values.get(key):
            raise ValueError(f"Missing configuration key: {key}")

    defaults = {
        "API_DB_HOST": "127.0.0.1",
        "API_DB_USER": "knowops_app",
        "API_DB_PASSWORD": secrets.token_hex(24),
    }
    additions = {key: value for key, value in defaults.items() if key not in values}
    if additions:
        # Append only missing settings; never rotate an existing password on a rerun.
        with ENV_PATH.open("a", encoding="utf-8", newline="\n") as file:
            file.write("\n# Local API connection\n")
            for key, value in additions.items():
                file.write(f"{key}={value}\n")
        values.update(additions)

    if not re.fullmatch(r"[a-z][a-z0-9_]{0,62}", values.get("API_DB_USER") or ""):
        raise ValueError("API_DB_USER must be a lowercase PostgreSQL role name")
    if values["API_DB_USER"] == values["POSTGRES_USER"]:
        raise ValueError("The API user must differ from the bootstrap database user")
    if not values.get("API_DB_PASSWORD"):
        raise ValueError("API_DB_PASSWORD must not be empty")
    return values


async def configure_database(values: dict[str, str | None]) -> None:
    connection = await asyncpg.connect(
        host=values["API_DB_HOST"],
        port=int(values.get("POSTGRES_PORT") or "15432"),
        user=values["POSTGRES_USER"],
        password=values["POSTGRES_PASSWORD"],
        database=values["POSTGRES_DB"],
        timeout=5,
        command_timeout=5,
        ssl=False,
    )
    try:
        async with connection.transaction():
            role = await connection.fetchrow(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, "
                "rolcanlogin FROM pg_roles WHERE rolname = $1",
                values["API_DB_USER"],
            )
            if role is None:
                command = await connection.fetchval(
                    "SELECT format('CREATE ROLE %I LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOINHERIT NOREPLICATION NOBYPASSRLS PASSWORD %L', $1::text, $2::text)",
                    values["API_DB_USER"],
                    values["API_DB_PASSWORD"],
                )
                await connection.execute(command)
            elif (
                any(role[key] for key in role.keys() if key != "rolcanlogin")
                or not role["rolcanlogin"]
            ):
                raise ValueError("Existing API role has unexpected privileges; inspect it manually")

            command = await connection.fetchval(
                "SELECT format('GRANT CONNECT ON DATABASE %I TO %I', $1::text, $2::text)",
                values["POSTGRES_DB"],
                values["API_DB_USER"],
            )
            await connection.execute(command)
    finally:
        await connection.close()

    # Authenticate independently instead of treating a successful CREATE ROLE as proof.
    api_connection = await asyncpg.connect(
        host=values["API_DB_HOST"],
        port=int(values.get("POSTGRES_PORT") or "15432"),
        user=values["API_DB_USER"],
        password=values["API_DB_PASSWORD"],
        database=values["POSTGRES_DB"],
        timeout=5,
        command_timeout=5,
        ssl=False,
    )
    try:
        if await api_connection.fetchval("SELECT 1") != 1:
            raise RuntimeError("Application database query did not succeed")
    finally:
        await api_connection.close()


def main() -> None:
    try:
        # Avoid inherited PG* settings silently changing this local bootstrap connection.
        values = configure_env()
        asyncio.run(configure_database(values))
    except (ValueError, OSError, TimeoutError, asyncpg.PostgresError) as error:
        # Never print SQL, environment contents, or database exception messages.
        print(f"API database setup failed ({type(error).__name__}).")
        print("Check the local .env and database availability. Existing passwords were preserved.")
        raise SystemExit(1) from None
    print("API database login verified. No business tables were created.")
    print("Local API settings are stored in .env; no password was printed.")


if __name__ == "__main__":
    main()
