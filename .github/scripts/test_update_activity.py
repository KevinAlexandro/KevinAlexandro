"""Unit tests for .github/scripts/update_activity.py."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import update_activity as ua  # noqa: E402


SAMPLE_EVENTS = [
    # Automated profile-repo push should be ignored
    {
        "type": "PushEvent",
        "repo": {"name": "KevinAlexandro/KevinAlexandro"},
        "created_at": "2026-12-23T12:00:00Z",
        "payload": {"size": 1},
    },
    # Two pushes to the same repo on the same day should aggregate into 1 line
    {
        "type": "PushEvent",
        "repo": {"name": "KevinAlexandro/make-it-punny-spanglish"},
        "created_at": "2026-12-22T18:00:00Z",
        "payload": {"size": 2},
    },
    {
        "type": "PushEvent",
        "repo": {"name": "KevinAlexandro/make-it-punny-spanglish"},
        "created_at": "2026-12-22T10:15:00Z",
        "payload": {"size": 3},
    },
    # Merged PR
    {
        "type": "PullRequestEvent",
        "repo": {"name": "Tarunjeev/cmpt983-financebench-rag"},
        "created_at": "2026-12-20T09:00:00Z",
        "payload": {
            "action": "closed",
            "pull_request": {
                "number": 14,
                "title": "Add cross-encoder reranker and unit tests",
                "html_url": "https://github.com/Tarunjeev/cmpt983-financebench-rag/pull/14",
                "merged": True,
            },
        },
    },
    # New repository created
    {
        "type": "CreateEvent",
        "repo": {"name": "KevinAlexandro/airflow-dp700-lab"},
        "created_at": "2026-12-18T14:00:00Z",
        "payload": {"ref_type": "repository", "ref": None},
    },
    # Branch create should be ignored
    {
        "type": "CreateEvent",
        "repo": {"name": "KevinAlexandro/airflow-dp700-lab"},
        "created_at": "2026-12-18T14:05:00Z",
        "payload": {"ref_type": "branch", "ref": "feature/dags"},
    },
    # Published release
    {
        "type": "ReleaseEvent",
        "repo": {"name": "BigData-OG/og-gdelt"},
        "created_at": "2026-12-10T05:00:00Z",
        "payload": {
            "action": "published",
            "release": {
                "tag_name": "v1.0.0",
                "html_url": "https://github.com/BigData-OG/og-gdelt/releases/tag/v1.0.0",
            },
        },
    },
    # Issue opened
    {
        "type": "IssuesEvent",
        "repo": {"name": "BigData-OG/og-gdelt"},
        "created_at": "2026-12-08T11:00:00Z",
        "payload": {
            "action": "opened",
            "issue": {
                "number": 7,
                "title": "Document Terraform state setup",
                "html_url": "https://github.com/BigData-OG/og-gdelt/issues/7",
            },
        },
    },
    # Comment on PR
    {
        "type": "IssueCommentEvent",
        "repo": {"name": "Tarunjeev/cmpt983-financebench-rag"},
        "created_at": "2026-12-05T16:00:00Z",
        "payload": {
            "action": "created",
            "issue": {"number": 12, "pull_request": {"url": "https://api.github.com/..."}},
            "comment": {
                "html_url": "https://github.com/Tarunjeev/cmpt983-financebench-rag/pull/12#issuecomment-1"
            },
        },
    },
]


class TestUpdateActivity(unittest.TestCase):
    def test_aggregates_pushes_and_ignores_profile_repo(self) -> None:
        lines = ua.build_activity_lines(
            SAMPLE_EVENTS, username="KevinAlexandro", max_lines=6
        )
        self.assertEqual(len(lines), 6)
        self.assertEqual(
            lines[0],
            "- 🚀 Pushed 5 commits to [KevinAlexandro/make-it-punny-spanglish]"
            "(https://github.com/KevinAlexandro/make-it-punny-spanglish) *(Dec 22)*",
        )
        self.assertFalse(any("KevinAlexandro/KevinAlexandro" in line for line in lines))

    def test_formats_pr_repo_release_issue_comment(self) -> None:
        lines = ua.build_activity_lines(
            SAMPLE_EVENTS, username="KevinAlexandro", max_lines=6
        )
        self.assertIn("🔀 Merged PR [#14]", lines[1])
        self.assertIn("🌱 Created repository [KevinAlexandro/airflow-dp700-lab]", lines[2])
        self.assertIn("📦 Released [v1.0.0]", lines[3])
        self.assertIn("❗ Opened issue [#7]", lines[4])
        self.assertIn("💬 Commented on [PR #12]", lines[5])

    def test_respects_max_lines(self) -> None:
        lines = ua.build_activity_lines(
            SAMPLE_EVENTS, username="KevinAlexandro", max_lines=2
        )
        self.assertEqual(len(lines), 2)

    def test_update_readme_preserves_surrounding_text(self) -> None:
        original = (
            "# Header\n\n"
            "<!--START_SECTION:activity-->\n"
            "- old item\n"
            "<!--END_SECTION:activity-->\n\n"
            "## Footer\n"
        )
        updated = ua.update_readme_content(original, ["- 🚀 New item"])
        expected = (
            "# Header\n\n"
            "<!--START_SECTION:activity-->\n"
            "- 🚀 New item\n"
            "<!--END_SECTION:activity-->\n\n"
            "## Footer\n"
        )
        self.assertEqual(updated, expected)

    def test_empty_events_uses_fallback(self) -> None:
        original = "<!--START_SECTION:activity-->\nold\n<!--END_SECTION:activity-->\n"
        updated = ua.update_readme_content(original, [])
        self.assertIn(ua.DEFAULT_FALLBACK, updated)

    def test_missing_markers_raises(self) -> None:
        with self.assertRaises(ValueError):
            ua.update_readme_content("# No markers here", ["- item"])

    def test_cli_end_to_end_with_input_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            events_path = tmp / "events.json"
            readme_path = tmp / "README.md"
            events_path.write_text(json.dumps(SAMPLE_EVENTS), encoding="utf-8")
            readme_path.write_text(
                "Intro\n<!--START_SECTION:activity-->\nplaceholder\n<!--END_SECTION:activity-->\nOutro\n",
                encoding="utf-8",
            )

            exit_code = ua.main(
                [
                    "--readme",
                    str(readme_path),
                    "--username",
                    "KevinAlexandro",
                    "--max-lines",
                    "3",
                    "--input-json",
                    str(events_path),
                ]
            )
            self.assertEqual(exit_code, 0)
            result = readme_path.read_text(encoding="utf-8")
            self.assertIn("Pushed 5 commits", result)
            self.assertIn("Merged PR [#14]", result)
            self.assertIn("Created repository", result)
            self.assertNotIn("placeholder", result)


if __name__ == "__main__":
    unittest.main()
