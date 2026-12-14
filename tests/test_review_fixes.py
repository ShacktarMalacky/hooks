import os
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))

import github_digest as digest
import notion_to_issues as notion
import slack_to_issues as slack


class ReviewFixTests(unittest.TestCase):
    def test_checkpoint_creates_parent_and_writes_atomically(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, ".slack-state", "checkpoint.json")
            slack.save_checkpoint(path, "1700.42")
            self.assertEqual(slack.load_checkpoint(path), "1700.42")
            self.assertFalse(os.path.exists(path + ".tmp"))

    def test_slack_history_drains_all_cursors(self):
        pages = [
            {"messages": [{"ts": "2"}], "has_more": True,
             "response_metadata": {"next_cursor": "next"}},
            {"messages": [{"ts": "1"}], "has_more": False,
             "response_metadata": {"next_cursor": ""}},
        ]
        with mock.patch.object(slack, "slack_get", side_effect=pages) as get:
            messages = slack.slack_get_all("conversations.history", "token", channel="C1")
        self.assertEqual([m["ts"] for m in messages], ["2", "1"])
        self.assertEqual(get.call_args_list[1].kwargs["cursor"], "next")

    def test_close_maps_to_github_closed(self):
        with mock.patch.object(slack, "http_json", return_value={}) as call:
            slack.gh_set_issue_state("o/r", "g", 7, "close")
        self.assertEqual(call.call_args.kwargs["body"], {"state": "closed"})

    def test_stale_warning_closes_on_its_own_age(self):
        now = datetime(2026, 3, 1, tzinfo=timezone.utc)
        issue = {"number": 2, "body": "[slack-ts:1]", "updated_at": "2026-02-25T00:00:00Z"}
        comments = [{"body": "[stale:2026-02-20]"}]
        with mock.patch.object(slack, "fetch_open_issues", return_value=[issue]), \
             mock.patch.object(slack, "http_json", return_value=comments), \
             mock.patch.object(slack, "gh_set_issue_state") as close:
            self.assertTrue(slack.manage_stale("o/r", "g", 30, 7, now))
        close.assert_called_once_with("o/r", "g", 2, "closed")

    def test_untrusted_slack_user_cannot_run_commands(self):
        self.assertFalse(slack.command_authorized({"user": "U2"}, {"U1"}))
        self.assertTrue(slack.command_authorized({"user": "U1"}, {"U1"}))
        self.assertFalse(slack.command_authorized({"user": "U1"}, set()))

    def test_notion_issue_row_patch_repairs_status_and_url(self):
        row = {"Estado": {"type": "status"}, "Issue": {"type": "rich_text", "rich_text": []}}
        patch = notion.notion_patch_for_issue(row, "Estado", "Issue", "https://github.com/o/r/issues/9", "En GitHub")
        self.assertEqual(patch["properties"]["Estado"]["status"]["name"], "En GitHub")
        self.assertEqual(patch["properties"]["Issue"]["rich_text"][0]["text"]["content"], "https://github.com/o/r/issues/9")

    def test_notion_label_created_before_issue(self):
        def fake(url, method="GET", token=None, body=None, headers=None):
            if "/labels?" in url:
                return []
            return {}
        with mock.patch.object(notion, "http_json", side_effect=fake) as call:
            notion.ensure_labels("o/r", "g", ["notion"])
        self.assertTrue(any(c.kwargs.get("method") == "POST" for c in call.call_args_list))

    def test_digest_uses_exact_totals_even_when_display_items_are_capped(self):
        created = [{"number": 1, "title": "One", "labels": []}]
        message = digest.build_digest(created, [], 2, "7 días", created_total=120, closed_total=0)
        self.assertIn("Abiertos en el periodo:* 120", message)
        self.assertIn("… y 110 más", message)


    def test_main_p1_creates_checkpoint_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = os.path.join(directory, "new", "state", "checkpoint.json")
            threads = os.path.join(directory, "new", "state", "threads.json")
            env = {
                "SLACK_BOT_TOKEN": "x", "GITHUB_REPOSITORY": "o/r",
                "GITHUB_TOKEN": "g", "SLACK_CHANNEL_ID": "C1",
                "CHECKPOINT_FILE": checkpoint, "THREADS_FILE": threads,
                "STALE_DAYS": "0",
            }
            with mock.patch.dict(os.environ, env), \
                 mock.patch.object(slack, "slack_get", return_value={"messages": [
                     {"type": "message", "ts": "1700.2", "text": "new bug", "user": "U1"}
                 ]}), \
                 mock.patch.object(slack, "resolve_author", return_value="Ana"), \
                 mock.patch.object(slack, "issue_exists", return_value=None), \
                 mock.patch.object(slack, "find_similar_issue", return_value=None), \
                 mock.patch.object(slack, "ensure_labels"), \
                 mock.patch.object(slack, "create_issue", return_value={"number": 3, "html_url": "u"}), \
                 mock.patch.object(slack, "notify_issue_created"), \
                 mock.patch.object(slack, "sync_thread_replies", return_value=False), \
                 mock.patch.object(slack, "sync_issue_comments", return_value=False):
                self.assertEqual(slack.main(), 0)
            self.assertEqual(slack.load_checkpoint(checkpoint), "1700.2")
            self.assertEqual(slack.load_state(threads)["issues"]["3"]["ts"], "1700.2")

    def test_state_failure_does_not_advance_checkpoint(self):
        with tempfile.TemporaryDirectory() as directory:
            checkpoint = os.path.join(directory, "state", "checkpoint.json")
            threads = os.path.join(directory, "state", "threads.json")
            env = {
                "SLACK_BOT_TOKEN": "x", "GITHUB_REPOSITORY": "o/r",
                "GITHUB_TOKEN": "g", "SLACK_CHANNEL_ID": "C1",
                "CHECKPOINT_FILE": checkpoint, "THREADS_FILE": threads,
                "STALE_DAYS": "0",
            }
            with mock.patch.dict(os.environ, env), \
                 mock.patch.object(slack, "slack_get", return_value={"messages": [
                     {"type": "message", "ts": "1700.2", "text": "new bug", "user": "U1"}
                 ]}), \
                 mock.patch.object(slack, "resolve_author", return_value="Ana"), \
                 mock.patch.object(slack, "issue_exists", return_value=None), \
                 mock.patch.object(slack, "find_similar_issue", return_value=None), \
                 mock.patch.object(slack, "ensure_labels"), \
                 mock.patch.object(slack, "create_issue", return_value={"number": 3, "html_url": "u"}), \
                 mock.patch.object(slack, "notify_issue_created"), \
                 mock.patch.object(slack, "sync_thread_replies", return_value=False), \
                 mock.patch.object(slack, "sync_issue_comments", return_value=False), \
                 mock.patch.object(slack, "save_state", side_effect=OSError("disk full")):
                with self.assertRaises(OSError):
                    slack.main()
            self.assertFalse(os.path.exists(checkpoint))

    def test_digest_fetches_issue_pages(self):
        full = [{"number": n, "state": "open"} for n in range(100)]
        with mock.patch.object(digest, "http_json", side_effect=[full, [{"number": 101, "state": "closed"}]]):
            issues = digest.fetch_all_issues("o/r", "g")
        self.assertEqual(len(issues), 101)
        self.assertEqual(issues[-1]["number"], 101)


if __name__ == "__main__":
    unittest.main()
