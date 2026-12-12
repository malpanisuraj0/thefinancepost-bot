"""Where carousel JPEGs live while Meta fetches them, and where per-channel state is kept.

Instagram's API only accepts carousel images as public URLs, so:
  * GitBranchStorage (default in GitHub Actions): force-pushes today's images + state.json to an
    orphan branch `media-<channel>` of a PUBLIC repo and returns raw.githubusercontent.com URLs.
    After publishing, the branch is overwritten with state.json only, so nothing accumulates.
  * S3Storage: any S3-compatible bucket with public read (Cloudflare R2 free tier works).
  * LocalStorage: dry runs - state lives in ./state/<channel>.json.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .config import ROOT

EMPTY_STATE = {"posted_ids": [], "history": []}


class LocalStorage:
    def __init__(self, channel_id: str):
        self.path = ROOT / "state" / f"{channel_id}.json"

    def load_state(self) -> dict:
        return json.loads(self.path.read_text()) if self.path.exists() else json.loads(json.dumps(EMPTY_STATE))

    def save_state(self, state: dict) -> None:
        self.path.parent.mkdir(exist_ok=True)
        self.path.write_text(json.dumps(state, indent=1))

    def upload(self, files: list[Path], prefix: str) -> list[str]:
        return [f.resolve().as_uri() for f in files]


class GitBranchStorage:
    def __init__(self, channel_id: str):
        self.repo = os.environ.get("MEDIA_REPO") or os.environ["GITHUB_REPOSITORY"]
        token = os.environ.get("MEDIA_REPO_TOKEN") or os.environ["GITHUB_TOKEN"]
        self.url = f"https://x-access-token:{token}@github.com/{self.repo}.git"
        self.branch = f"media-{channel_id}"

    def _git(self, cwd, *args, check=True):
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=check)

    def load_state(self) -> dict:
        with tempfile.TemporaryDirectory() as d:
            self._git(d, "init", "-q")
            if self._git(d, "fetch", "-q", "--depth", "1", self.url, self.branch, check=False).returncode != 0:
                return json.loads(json.dumps(EMPTY_STATE))  # first run
            out = self._git(d, "show", "FETCH_HEAD:state.json", check=False)
            return json.loads(out.stdout) if out.returncode == 0 else json.loads(json.dumps(EMPTY_STATE))

    def _push(self, files: dict[str, Path | str], msg: str) -> str:
        with tempfile.TemporaryDirectory() as d:
            self._git(d, "init", "-q")
            self._git(d, "config", "user.name", "insta-summary-bot")
            self._git(d, "config", "user.email", "bot@users.noreply.github.com")
            self._git(d, "checkout", "-q", "--orphan", self.branch)
            for rel, src in files.items():
                dst = Path(d) / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                if isinstance(src, Path):
                    shutil.copy(src, dst)
                else:
                    dst.write_text(src)
            self._git(d, "add", "-A")
            self._git(d, "commit", "-q", "-m", msg)
            self._git(d, "push", "-q", "-f", self.url, f"HEAD:refs/heads/{self.branch}")
            return self._git(d, "rev-parse", "HEAD").stdout.strip()

    def upload(self, files: list[Path], prefix: str) -> list[str]:
        state = json.dumps(self.load_state(), indent=1)
        payload = {f"{prefix}/{f.name}": f for f in files}
        payload["state.json"] = state
        sha = self._push(payload, f"media {prefix}")
        return [f"https://raw.githubusercontent.com/{self.repo}/{sha}/{prefix}/{f.name}" for f in files]

    def save_state(self, state: dict) -> None:
        self._push({"state.json": json.dumps(state, indent=1)}, "state")


class S3Storage:
    def __init__(self, channel_id: str):
        import boto3
        self.s3 = boto3.client("s3", endpoint_url=os.environ.get("S3_ENDPOINT_URL"),
                               aws_access_key_id=os.environ["S3_ACCESS_KEY_ID"],
                               aws_secret_access_key=os.environ["S3_SECRET_ACCESS_KEY"],
                               region_name=os.environ.get("S3_REGION", "auto"))
        self.bucket = os.environ["S3_BUCKET"]
        self.public = os.environ["S3_PUBLIC_BASE_URL"].rstrip("/")
        self.key_state = f"{channel_id}/state.json"
        self.cid = channel_id

    def load_state(self) -> dict:
        try:
            return json.loads(self.s3.get_object(Bucket=self.bucket, Key=self.key_state)["Body"].read())
        except Exception:
            return json.loads(json.dumps(EMPTY_STATE))

    def save_state(self, state: dict) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=self.key_state, Body=json.dumps(state).encode(),
                           ContentType="application/json")

    def upload(self, files: list[Path], prefix: str) -> list[str]:
        urls = []
        for f in files:
            key = f"{self.cid}/{prefix}/{f.name}"
            self.s3.upload_file(str(f), self.bucket, key, ExtraArgs={"ContentType": "image/jpeg"})
            urls.append(f"{self.public}/{key}")
        return urls


def make_storage(channel_id: str, dry_run: bool):
    if dry_run:
        return LocalStorage(channel_id)
    kind = os.environ.get("MEDIA_STORAGE", "github")
    return {"github": GitBranchStorage, "s3": S3Storage, "local": LocalStorage}[kind](channel_id)
