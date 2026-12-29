"""Deploy RixxAI to Vercel through the REST API, without the Vercel CLI.

Reads the Vercel token from VERCEL_TOKEN_FILE (default
~/.config/rixxai/vercel-token) and the ComputeHub key from .env. Neither value
is ever printed.

Usage: python scripts/deploy_vercel.py
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
API = "https://api.vercel.com"
PROJECT = os.environ.get("VERCEL_PROJECT", "rixxai")
SHIPPED_DIRS = ("app", "static")
SHIPPED_FILES = ("asgi.py", "requirements.txt", "pyproject.toml")
# Vercel rejects request bodies above 4.5 MB and ends a request after 300 seconds.
SETTINGS = {"TRUSTED_PROXY_HOPS": "1", "MAX_UPLOAD_MB": "4", "STREAM_DEADLINE_SECONDS": "280"}
# Singapore is close to the users and to ComputeHub. New projects default to Washington.
REGION = "sin1"
WAIT_SECONDS = 900


def read_token() -> str:
    default = Path.home() / ".config" / "rixxai" / "vercel-token"
    path = Path(os.environ.get("VERCEL_TOKEN_FILE", default))
    try:
        return path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        sys.exit(f"Berkas token Vercel tidak ada: {path}")


def read_hub_key() -> str:
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("COMPUTEHUB_API_KEY="):
            return line.split("=", 1)[1].strip().strip("'\"")
    sys.exit("COMPUTEHUB_API_KEY tidak ada di .env")


TOKEN = read_token()
HUB_KEY = read_hub_key()


def scrub(text: str) -> str:
    return text.replace(TOKEN, "***").replace(HUB_KEY, "***")


def call(method: str, path: str, body: Any = None, headers: dict[str, str] | None = None) -> tuple[int, Any]:
    data = body if isinstance(body, bytes) else (None if body is None else json.dumps(body).encode())
    request = urllib.request.Request(  # noqa: S310
        API + path,
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json", **(headers or {})},
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:  # noqa: S310
            raw = response.read()
            return response.status, (json.loads(raw) if raw else None)
    except urllib.error.HTTPError as error:
        return error.code, scrub(error.read().decode("utf-8", "replace"))[:700]


def must(result: tuple[int, Any], what: str) -> Any:
    status, data = result
    if status >= 400:
        sys.exit(f"{what} gagal: HTTP {status} {data}")
    return data


def shipped_files() -> list[Path]:
    files = [ROOT / name for name in SHIPPED_FILES]
    for directory in SHIPPED_DIRS:
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                files.append(path)
    return files


def main() -> None:
    user = must(call("GET", "/v2/user"), "membaca akun")["user"]
    team = urllib.parse.quote(user["defaultTeamId"])
    query = f"teamId={team}"

    status, project = call("GET", f"/v9/projects/{PROJECT}?{query}")
    if status == 404:
        project = must(
            call("POST", f"/v11/projects?{query}", {"name": PROJECT, "framework": "fastapi"}),
            "membuat proyek",
        )
        print(f"proyek {PROJECT} dibuat")
    elif status >= 400:
        sys.exit(f"membaca proyek gagal: HTTP {status} {project}")
    project_id = project["id"]
    region = {"resourceConfig": {"functionDefaultRegions": [REGION]}}
    must(call("PATCH", f"/v9/projects/{project_id}?{query}", region), "mengatur wilayah")

    variables = [
        {
            "key": "COMPUTEHUB_API_KEY",
            "value": HUB_KEY,
            "type": "encrypted",
            "target": ["production", "preview"],
        },
        *(
            {"key": key, "value": value, "type": "plain", "target": ["production", "preview"]}
            for key, value in SETTINGS.items()
        ),
    ]
    must(call("POST", f"/v10/projects/{project_id}/env?upsert=true&{query}", variables), "mengisi variabel")
    print("variabel lingkungan terisi:", ", ".join(item["key"] for item in variables))

    manifest = []
    for path in shipped_files():
        content = path.read_bytes()
        digest = hashlib.sha1(content).hexdigest()  # noqa: S324
        headers = {"Content-Type": "application/octet-stream", "x-vercel-digest": digest}
        must(call("POST", f"/v2/files?{query}", content, headers), f"mengunggah {path.name}")
        manifest.append({"file": path.relative_to(ROOT).as_posix(), "sha": digest, "size": len(content)})
    print(f"{len(manifest)} berkas terunggah")

    body = {"name": PROJECT, "project": project_id, "target": "production", "files": manifest}
    deployment = must(
        call("POST", f"/v13/deployments?skipAutoDetectionConfirmation=1&{query}", body), "membuat deployment"
    )
    deployment_id = deployment["id"]
    print("deployment:", deployment_id, "| https://" + deployment["url"])

    deadline = time.monotonic() + WAIT_SECONDS
    state = deployment.get("readyState", "QUEUED")
    while state not in ("READY", "ERROR", "CANCELED") and time.monotonic() < deadline:
        time.sleep(8)
        deployment = must(call("GET", f"/v13/deployments/{deployment_id}?{query}"), "membaca deployment")
        if deployment.get("readyState") != state:
            state = deployment["readyState"]
            print("tahap:", state, flush=True)
    if state != "READY":
        _, events = call("GET", f"/v3/deployments/{deployment_id}/events?builds=1&limit=200&{query}")
        if isinstance(events, list):
            lines = [
                str((event.get("payload") or {}).get("text") or event.get("text") or "") for event in events
            ]
            print("\n".join(scrub(line) for line in lines if line.strip())[-3500:])
        sys.exit(f"deployment berakhir di tahap {state}: {scrub(str(deployment.get('errorMessage', '')))}")
    print("alamat:", ", ".join("https://" + alias for alias in deployment.get("alias", [])))


if __name__ == "__main__":
    main()
