"""Publish the app to a Hugging Face Space. GitHub Actions runs this script.

Required environment: HF_TOKEN (write access) and COMPUTEHUB_API_KEY.
Optional: SPACE_NAME (default "rixxai") and TRUSTED_PROXY_HOPS (default "1").
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from huggingface_hub import HfApi

ROOT = Path(__file__).resolve().parents[2]
SHIPPED = ("app", "static", "Dockerfile", "requirements.txt")
FAILED_STAGES = {"BUILD_ERROR", "RUNTIME_ERROR", "CONFIG_ERROR", "NO_APP_FILE"}
WAIT_SECONDS = 900


def required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        sys.exit(f"Variabel {name} belum diisi.")
    return value


def stage_files(target: Path) -> None:
    for name in SHIPPED:
        source = ROOT / name
        if source.is_dir():
            shutil.copytree(source, target / name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(source, target / name)
    shutil.copy2(ROOT / "deploy" / "space" / "README.md", target / "README.md")


def wait_until_running(api: HfApi, repo_id: str) -> str:
    deadline = time.monotonic() + WAIT_SECONDS
    stage = "UNKNOWN"
    while time.monotonic() < deadline:
        stage = str(api.get_space_runtime(repo_id).stage)
        print(f"tahap Space: {stage}", flush=True)
        if stage == "RUNNING" or stage in FAILED_STAGES:
            return stage
        time.sleep(15)
    return stage


def check_health(url: str) -> None:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=30) as response:  # noqa: S310
            health = json.load(response)["data"]
        with urllib.request.urlopen("https://api.ipify.org", timeout=15) as response:  # noqa: S310
            runner = response.read().decode().strip()
    except (OSError, ValueError, KeyError) as error:
        print(f"pemeriksaan /api/health gagal: {type(error).__name__}")
        return
    seen = health.get("client")
    verdict = "cocok" if seen == runner else "TIDAK cocok, ubah TRUSTED_PROXY_HOPS"
    print(f"/api/health: status {health.get('status')}, client {seen}, runner {runner}: {verdict}")


def main() -> None:
    api = HfApi(token=required("HF_TOKEN"))
    hub_key = required("COMPUTEHUB_API_KEY")
    repo_id = f"{api.whoami()['name']}/{os.environ.get('SPACE_NAME') or 'rixxai'}"
    api.create_repo(repo_id, repo_type="space", space_sdk="docker", exist_ok=True)
    api.add_space_secret(repo_id, "COMPUTEHUB_API_KEY", hub_key)
    api.add_space_variable(repo_id, "TRUSTED_PROXY_HOPS", os.environ.get("TRUSTED_PROXY_HOPS") or "1")
    # The Space page on huggingface.co shows the app in a frame.
    api.add_space_variable(repo_id, "FRAME_ANCESTORS", "https://huggingface.co")

    with tempfile.TemporaryDirectory() as staging:
        stage_files(Path(staging))
        api.upload_folder(
            repo_id=repo_id,
            repo_type="space",
            folder_path=staging,
            commit_message=f"Deploy {os.environ.get('GITHUB_SHA', 'manual')[:7]}",
            delete_patterns=["app/**", "static/**"],
        )

    info = api.space_info(repo_id)
    host = (
        getattr(info, "host", None)
        or f"https://{repo_id.replace('/', '-').replace('_', '-').lower()}.hf.space"
    )
    print(f"Space: https://huggingface.co/spaces/{repo_id}")
    print(f"Alamat aplikasi: {host}")
    stage = wait_until_running(api, repo_id)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write(f"Aplikasi: {host}\n\nTahap Space: {stage}\n")
    if stage != "RUNNING":
        sys.exit(f"Space tidak sampai ke tahap RUNNING (tahap terakhir: {stage}).")
    check_health(host)


if __name__ == "__main__":
    main()
