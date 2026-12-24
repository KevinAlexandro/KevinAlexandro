#!/usr/bin/env python3
"""Update the Recent Activity section of a GitHub profile README.

Zero external dependencies (Python standard library only). Fetches public
GitHub events for the configured user, formats meaningful recent activity
(pushes, PRs, new repos/tags, issues, comments, releases, forks), skips
automated profile-repo updates, and rewrites the block between
<!--START_SECTION:activity--> and <!--END_SECTION:activity-->.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

START_MARKER = "<!--START_SECTION:activity-->"
END_MARKER = "<!--END_SECTION:activity-->"
DEFAULT_FALLBACK = (
    "- 🌱 Quietly building behind the scenes — check back soon for new public updates!"
)


def _format_date(iso_timestamp: str | None) -> str:
    """Format an ISO-8601 UTC timestamp like '2026-12-20T15:30:00Z' as 'Dec 20'."""
    if not iso_timestamp:
        return ""
    try:
        dt = datetime.fromisoformat(iso_timestamp.replace("Z", "+00:00"))
        return dt.strftime("%b %d").replace(" 0", " ")
    except ValueError:
        return ""


def _date_key(iso_timestamp: str | None) -> str:
    """Return YYYY-MM-DD portion of an ISO timestamp for grouping."""
    if not iso_timestamp:
        return ""
    return iso_timestamp[:10]


def _truncate(text: str, max_len: int = 72) -> str:
    """Collapse whitespace and truncate long titles cleanly."""
    cleaned = " ".join(text.split())
    if len(cleaned) <= max_len:
        return cleaned
    return cleaned[: max_len - 1].rstrip() + "…"


def fetch_events(
    username: str,
    token: str | None = None,
    per_page: int = 100,
    timeout: int = 15,
) -> list[dict[str, Any]]:
    """Fetch public events for a GitHub user from the GitHub REST API."""
    url = f"https://api.github.com/users/{username}/events/public?per_page={per_page}"
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{username}-profile-activity-updater",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"GitHub API request failed ({exc.code} {exc.reason}): {body}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error calling GitHub API: {exc.reason}") from exc

    if not isinstance(data, list):
        raise RuntimeError(f"Unexpected GitHub API payload type: {type(data).__name__}")
    return data


def _format_non_push_event(event: dict[str, Any]) -> tuple[str, str] | None:
    """Format a non-PushEvent into a (dedupe_key, markdown_bullet) tuple."""
    event_type = event.get("type")
    repo_name = (event.get("repo") or {}).get("name", "")
    if not repo_name:
        return None

    repo_url = f"https://github.com/{repo_name}"
    payload = event.get("payload") or {}
    date_str = _format_date(event.get("created_at"))
    date_suffix = f" *({date_str})*" if date_str else ""

    if event_type == "PullRequestEvent":
        action = payload.get("action")
        pr = payload.get("pull_request") or {}
        number = pr.get("number")
        title = _truncate(pr.get("title") or "")
        url = pr.get("html_url") or f"{repo_url}/pulls"
        merged = bool(pr.get("merged"))

        if action == "opened":
            verb = "📬 Opened PR"
        elif action == "closed" and merged:
            verb = "🔀 Merged PR"
        elif action == "closed":
            verb = "🔒 Closed PR"
        elif action == "reopened":
            verb = "🔄 Reopened PR"
        else:
            return None

        label = f"#{number}" if number else "PR"
        title_part = f": {title}" if title else ""
        key = f"pr:{repo_name}:{number}:{action}:{merged}"
        line = f"- {verb} [{label}]({url}) in [{repo_name}]({repo_url}){title_part}{date_suffix}"
        return key, line

    if event_type == "CreateEvent":
        ref_type = payload.get("ref_type")
        ref = payload.get("ref") or ""
        if ref_type == "repository":
            key = f"create:repo:{repo_name}"
            line = f"- 🌱 Created repository [{repo_name}]({repo_url}){date_suffix}"
            return key, line
        if ref_type == "tag" and ref:
            key = f"create:tag:{repo_name}:{ref}"
            line = (
                f"- 🏷️ Tagged `{ref}` in [{repo_name}]({repo_url}){date_suffix}"
            )
            return key, line
        return None

    if event_type == "ReleaseEvent":
        if payload.get("action") != "published":
            return None
        release = payload.get("release") or {}
        tag = release.get("tag_name") or release.get("name") or "new release"
        url = release.get("html_url") or f"{repo_url}/releases"
        key = f"release:{repo_name}:{tag}"
        line = f"- 📦 Released [{tag}]({url}) in [{repo_name}]({repo_url}){date_suffix}"
        return key, line

    if event_type == "IssuesEvent":
        action = payload.get("action")
        if action not in {"opened", "closed", "reopened"}:
            return None
        issue = payload.get("issue") or {}
        number = issue.get("number")
        title = _truncate(issue.get("title") or "")
        url = issue.get("html_url") or f"{repo_url}/issues"
        icon = {"opened": "❗", "closed": "✅", "reopened": "🔄"}[action]
        verb = action.capitalize()
        label = f"#{number}" if number else "issue"
        title_part = f": {title}" if title else ""
        key = f"issue:{repo_name}:{number}:{action}"
        line = f"- {icon} {verb} issue [{label}]({url}) in [{repo_name}]({repo_url}){title_part}{date_suffix}"
        return key, line

    if event_type == "IssueCommentEvent":
        if payload.get("action") != "created":
            return None
        issue = payload.get("issue") or {}
        comment = payload.get("comment") or {}
        number = issue.get("number")
        url = comment.get("html_url") or issue.get("html_url") or repo_url
        kind = "PR" if "pull_request" in issue else "issue"
        label = f"{kind} #{number}" if number else kind
        key = f"comment:{repo_name}:{number}:{_date_key(event.get('created_at'))}"
        line = f"- 💬 Commented on [{label}]({url}) in [{repo_name}]({repo_url}){date_suffix}"
        return key, line

    if event_type == "ForkEvent":
        forkee = (payload.get("forkee") or {}).get("full_name")
        fork_url = (payload.get("forkee") or {}).get("html_url") or repo_url
        key = f"fork:{repo_name}"
        if forkee:
            line = f"- 🍴 Forked [{repo_name}]({repo_url}) to [{forkee}]({fork_url}){date_suffix}"
        else:
            line = f"- 🍴 Forked [{repo_name}]({repo_url}){date_suffix}"
        return key, line

    return None


def build_activity_lines(
    events: list[dict[str, Any]],
    username: str,
    max_lines: int = 5,
) -> list[str]:
    """Convert raw GitHub events into concise, deduplicated Markdown bullets."""
    profile_repo = f"{username}/{username}".lower()

    # Pre-aggregate PushEvents by (repo, YYYY-MM-DD) so rapid pushes to the
    # same repo on the same day collapse into a single summary line.
    push_totals: dict[tuple[str, str], int] = {}
    for event in events:
        if event.get("type") != "PushEvent":
            continue
        repo_name = (event.get("repo") or {}).get("name", "")
        if not repo_name or repo_name.lower() == profile_repo:
            continue
        payload = event.get("payload") or {}
        count = payload.get("size")
        if not isinstance(count, int) or count <= 0:
            commits = payload.get("commits")
            count = len(commits) if isinstance(commits, list) and commits else 1
        bucket = (repo_name, _date_key(event.get("created_at")))
        push_totals[bucket] = push_totals.get(bucket, 0) + count

    lines: list[str] = []
    seen_keys: set[str] = set()

    for event in events:
        if len(lines) >= max_lines:
            break

        event_type = event.get("type")
        repo_name = (event.get("repo") or {}).get("name", "")
        if not repo_name:
            continue

        if event_type == "PushEvent":
            if repo_name.lower() == profile_repo:
                continue
            day_key = _date_key(event.get("created_at"))
            dedupe_key = f"push:{repo_name}:{day_key}"
            if dedupe_key in seen_keys:
                continue
            seen_keys.add(dedupe_key)
            total = push_totals.get((repo_name, day_key), 1)
            noun = "commit" if total == 1 else "commits"
            date_str = _format_date(event.get("created_at"))
            date_suffix = f" *({date_str})*" if date_str else ""
            repo_url = f"https://github.com/{repo_name}"
            lines.append(
                f"- 🚀 Pushed {total} {noun} to [{repo_name}]({repo_url}){date_suffix}"
            )
            continue

        formatted = _format_non_push_event(event)
        if not formatted:
            continue
        dedupe_key, bullet = formatted
        if dedupe_key in seen_keys:
            continue
        seen_keys.add(dedupe_key)
        lines.append(bullet)

    return lines


def update_readme_content(readme_text: str, activity_lines: list[str]) -> str:
    """Replace the content between START_MARKER and END_MARKER in readme_text."""
    start_idx = readme_text.find(START_MARKER)
    end_idx = readme_text.find(END_MARKER)

    if start_idx == -1 or end_idx == -1 or end_idx < start_idx:
        raise ValueError(
            f"README must contain {START_MARKER} followed by {END_MARKER}."
        )

    body = "\n".join(activity_lines) if activity_lines else DEFAULT_FALLBACK
    before = readme_text[: start_idx + len(START_MARKER)]
    after = readme_text[end_idx:]
    return f"{before}\n{body}\n{after}"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Update the Recent Activity section in README.md."
    )
    parser.add_argument(
        "--readme",
        type=Path,
        default=Path("README.md"),
        help="Path to the profile README.md file (default: README.md).",
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("GH_USERNAME", "KevinAlexandro"),
        help="GitHub username (default: $GH_USERNAME or KevinAlexandro).",
    )
    parser.add_argument(
        "--max-lines",
        type=int,
        default=int(os.environ.get("MAX_LINES", "5")),
        help="Maximum number of activity items to include (default: 5).",
    )
    parser.add_argument(
        "--input-json",
        type=Path,
        default=None,
        help="Optional local JSON file of GitHub events (skips network fetch).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the generated activity block without modifying README.md.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.max_lines < 1:
        raise ValueError("--max-lines must be at least 1")

    if args.input_json is not None:
        events = json.loads(args.input_json.read_text(encoding="utf-8"))
    else:
        token = os.environ.get("GITHUB_TOKEN") or None
        events = fetch_events(args.username, token=token)

    lines = build_activity_lines(
        events=events,
        username=args.username,
        max_lines=args.max_lines,
    )

    readme_text = args.readme.read_text(encoding="utf-8")
    updated_text = update_readme_content(readme_text, lines)

    if args.dry_run:
        print("\n".join(lines) if lines else DEFAULT_FALLBACK)
        return 0

    if updated_text != readme_text:
        args.readme.write_text(updated_text, encoding="utf-8")
        print(f"Updated {args.readme} with {len(lines)} activity item(s).")
    else:
        print(f"No changes required for {args.readme}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
