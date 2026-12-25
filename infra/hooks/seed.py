"""Set up the credentials and sample data used by the azd deployment hooks."""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
from urllib.parse import quote
from urllib.request import urlopen
import uuid
import venv


ROOT = Path(__file__).resolve().parents[2]


def azd_env(*args: str) -> str:
    """Run an azd environment command for the environment that triggered the hook."""
    command = ["azd", "env", *args]
    if environment := os.environ.get("AZURE_ENV_NAME"):
        command.extend(["--environment", environment])
    result = subprocess.run(command, cwd=ROOT, check=True, capture_output=True, text=True)
    return result.stdout


def configure(settings: dict[str, str]) -> None:
    """Generate one administrator password per azd environment."""
    if not settings.get("POSTGRES_ADMIN_PASSWORD"):
        password = "Pg7_" + secrets.token_hex(24)
        azd_env("set", "POSTGRES_ADMIN_PASSWORD", password)


def seed(settings: dict[str, str]) -> None:
    """Load the catalog, sales knowledge base, and matching product vectors."""
    postgres_host = settings["POSTGRES_HOST"]
    postgres_database = settings["POSTGRES_DATABASE"]
    postgres_password = quote(settings["POSTGRES_ADMIN_PASSWORD"], safe="")
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "POSTGRES_URL": f"postgresql://pgadmin:{postgres_password}@{postgres_host}:5432/{postgres_database}?sslmode=require",
        "AZURE_OPENAI_ENDPOINT": settings["AZURE_OPENAI_ENDPOINT"],
        "AZURE_OPENAI_EMBEDDING_DEPLOYMENT": settings["AZURE_OPENAI_EMBEDDING_DEPLOYMENT"],
    }

    virtualenv = ROOT / ".azure" / "seed-venv"
    python = virtualenv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        venv.create(virtualenv, with_pip=True)
    subprocess.run(
        [str(python), "-m", "pip", "install", "--disable-pip-version-check", "asyncpg", "azure-identity", "openai", "python-dotenv", "aiohttp"],
        check=True,
    )

    with urlopen("https://api.ipify.org", timeout=15) as response:
        ip = str(ipaddress.IPv4Address(response.read().decode().strip()))
    rule = [
        "--subscription", settings["AZURE_SUBSCRIPTION_ID"],
        "--resource-group", settings["AZURE_RESOURCE_GROUP"],
        "--server-name", settings["POSTGRES_SERVER_NAME"],
        "--name", f"azd-seed-{uuid.uuid4().hex[:8]}",
        "--output", "none",
    ]
    azure_cli = shutil.which("az")
    if azure_cli is None:
        raise SystemExit("Install the Azure CLI and sign in before seeding the database.")
    firewall = [azure_cli, "postgres", "flexible-server", "firewall-rule"]
    subprocess.run([*firewall, "create", *rule, "--start-ip-address", ip, "--end-ip-address", ip], check=True)
    try:
        for script in (
            ["generate_database.py", "--if-missing"],
            ["generate_sales_kb.py"],
            ["regenerate_embeddings.py"],
        ):
            name, *arguments = script
            subprocess.run([str(python), str(ROOT / "data" / name), *arguments], cwd=ROOT, env=env, check=True)
    finally:
        subprocess.run([*firewall, "delete", *rule, "--yes"], check=True)
    print("Sample data is ready.", flush=True)


def main() -> int:
    """Run the requested provisioning hook."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("configure", "seed"))
    command = parser.parse_args().command
    try:
        settings = json.loads(azd_env("get-values", "--output", "json"))
        if command == "configure":
            configure(settings)
        else:
            seed(settings)
    except subprocess.CalledProcessError as error:
        # Some CLI arguments may contain credentials.
        print(f"Deployment hook failed (exit code {error.returncode}).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
