#!/usr/bin/env python3
"""Update README.md Recent Activity section with a terminal monospace log.

Public-only by design: reads /users/{username}/events/public so private
repository names and commit messages are never exposed in README.md.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GH_USERNAME", "0xrizz")
README_PATH = Path(os.environ.get("README_PATH", "README.md"))
MAX_LINES = int(os.environ.get("MAX_LINES", "5"))
MAX_DETAIL_LEN = 54
REPO_COL_WIDTH = 22

START_MARKER = "<!--START_SECTION:activity-->"
END_MARKER = "<!--END_SECTION:activity-->"

IGNORED_EVENTS = {
    "WatchEvent",
    "ForkEvent",
    "IssueCommentEvent",
    "CommitCommentEvent",
    "DeleteEvent",
    "PublicEvent",
    "MemberEvent",
}


def truncate(text: str, max_len: int = MAX_DETAIL_LEN) -> str:
    clean = " ".join(text.splitlines()[0].split()) if text else ""
    if len(clean) <= max_len:
        return clean
    return clean[: max_len - 3].rstrip() + "..."


def fetch_public_events(username: str) -> list[dict] | None:
    url = f"https://api.github.com/users/{username}/events/public?per_page=50"
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "0xrizz-activity-updater",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status != 200:
                print(f"WARN: GitHub API returned HTTP {resp.status}", file=sys.stderr)
                return None
            data = json.load(resp)
            if not isinstance(data, list):
                print("WARN: Unexpected GitHub API payload shape", file=sys.stderr)
                return None
            return data
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"WARN: Failed to fetch GitHub events: {exc}", file=sys.stderr)
        return None


def map_event(event: dict) -> tuple[str, str, str, str] | None:
    etype = event.get("type", "")
    if etype in IGNORED_EVENTS:
        return None

    date = (event.get("created_at") or "")[:10]
    repo = (event.get("repo") or {}).get("name", "")
    payload = event.get("payload") or {}

    if not date or not repo:
        return None

    if etype == "PushEvent":
        commits = payload.get("commits") or []
        if commits:
            msg = commits[0].get("message", "")
            return (date, "PUSH", repo, truncate(msg or "pushed commits"))
        ref = (payload.get("ref") or "").replace("refs/heads/", "")
        if ref:
            return (date, "PUSH", repo, truncate(f"push to {ref}"))
        return None

    if etype == "PullRequestEvent":
        action = payload.get("action")
        pr = payload.get("pull_request") or {}
        number = payload.get("number") or pr.get("number")
        title = pr.get("title") or "pull request"
        suffix = f" (#{number})" if number else ""
        if action == "closed" and pr.get("merged"):
            return (date, "PR_MERGE", repo, truncate(f"{title}{suffix}"))
        if action == "opened":
            return (date, "PR_OPEN", repo, truncate(f"{title}{suffix}"))
        return None

    if etype == "ReleaseEvent" and payload.get("action") == "published":
        release = payload.get("release") or {}
        tag = release.get("tag_name") or ""
        name = release.get("name") or ""
        detail = f"{tag} - {name}" if tag and name and name != tag else (tag or name or "published release")
        return (date, "RELEASE", repo, truncate(detail))

    if etype == "CreateEvent" and payload.get("ref_type") == "repository":
        return (date, "CREATE", repo, "initial repository setup")

    return None


def format_activity(events: list[dict], max_lines: int = MAX_LINES) -> str:
    rows: list[str] = []
    seen: set[tuple[str, str, str, str]] = set()

    for event in events:
        mapped = map_event(event)
        if not mapped or mapped in seen:
            continue
        seen.add(mapped)
        date, tag, repo, detail = mapped
        rows.append(f"{date}  {tag:<8}  {repo:<{REPO_COL_WIDTH}}  {detail}")
        if len(rows) >= max_lines:
            break

    if not rows:
        body = "[status: idle] No recent public activity recorded."
    else:
        body = "\n".join(rows)

    return f"```text\n{body}\n```"


def update_readme(readme_path: Path, block: str) -> bool:
    content = readme_path.read_text(encoding="utf-8")
    if START_MARKER not in content or END_MARKER not in content:
        print(f"ERROR: Missing activity markers in {readme_path}", file=sys.stderr)
        return False

    pattern = re.compile(
        rf"({re.escape(START_MARKER)}\n)(.*?)(\n{re.escape(END_MARKER)})",
        re.DOTALL,
    )
    new_content, count = pattern.subn(lambda m: f"{m.group(1)}{block}{m.group(3)}", content, count=1)
    if count != 1:
        print(f"ERROR: Could not replace activity section in {readme_path}", file=sys.stderr)
        return False

    if new_content != content:
        readme_path.write_text(new_content, encoding="utf-8")
    return True


def main() -> int:
    events = fetch_public_events(USERNAME)
    if events is None:
        # Leave README untouched on transient API/network failures.
        return 0

    block = format_activity(events, MAX_LINES)
    ok = update_readme(README_PATH, block)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
