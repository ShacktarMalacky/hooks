#!/usr/bin/env python3
"""Post a weekly digest of repository issues to a Slack channel.

Queries every issue page to calculate exact created/closed counts and label
activity for the selected period, then posts a compact Slack summary. All free: GitHub
Actions on a public repo are unlimited and Slack messages cost nothing.
"""

import json
import os
import sys
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timedelta, timezone

SLACK_API = "https://slack.com/api"
GITHUB_API = "https://api.github.com"

MAX_LISTED = 10


def http_json(url, method="GET", token=None, body=None, headers=None):
    request = urllib.request.Request(url, data=None, method=method)
    if body is not None:
        request.data = json.dumps(body).encode("utf-8")
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    request.add_header("Accept", "application/vnd.github+json")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"HTTP {error.code} calling {url}: {detail}") from error


def fetch_all_issues(repo, token):
    """Fetch every issue page (excluding pull requests) without Search API's 1k cap."""
    issues = []
    page = 1
    while True:
        batch = http_json(
            f"{GITHUB_API}/repos/{repo}/issues?state=all&per_page=100&page={page}",
            token=token,
        )
        issues.extend(issue for issue in batch if not issue.get("pull_request"))
        if len(batch) < 100:
            return issues
        page += 1


def slack_post(token, channel, text):
    result = http_json(
        f"{SLACK_API}/chat.postMessage",
        method="POST",
        token=token,
        body={"channel": channel, "text": text},
    )
    if not result.get("ok"):
        raise RuntimeError(f"Slack API chat.postMessage failed: {result.get('error')}")
    return result


def build_digest(created, closed, total_open, window_label, created_total=None, closed_total=None):
    created_total = len(created) if created_total is None else created_total
    closed_total = len(closed) if closed_total is None else closed_total
    lines = [f"*Resumen de issues* ({window_label})", ""]
    lines.append(f":inbox_tray: *Abiertos en el periodo:* {created_total}")
    for issue in created[:MAX_LISTED]:
        lines.append(f"  • #{issue['number']} — {issue['title']}")
    if created_total > MAX_LISTED:
        lines.append(f"  • … y {created_total - MAX_LISTED} más")
    lines.append("")
    lines.append(f":outbox_tray: *Cerrados en el periodo:* {closed_total}")
    for issue in closed[:MAX_LISTED]:
        lines.append(f"  • #{issue['number']} — {issue['title']}")
    if closed_total > MAX_LISTED:
        lines.append(f"  • … y {closed_total - MAX_LISTED} más")

    label_counts = Counter()
    for issue in created + closed:
        for label in issue.get("labels", []):
            label_counts[label["name"]] += 1
    if label_counts:
        top = ", ".join(
            f"{name} ({count})" for name, count in label_counts.most_common(5)
        )
        lines.append("")
        lines.append(f":label: *Etiquetas más activas:* {top}")
    lines.append("")
    lines.append(f":dart: *Abiertos ahora mismo:* {total_open}")
    return "\n".join(lines)


def main():
    slack_token = os.environ.get("SLACK_BOT_TOKEN", "").strip()
    github_token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not slack_token or not github_token:
        print("WARNING: faltan SLACK_BOT_TOKEN o GITHUB_TOKEN; no se hace nada.")
        return 0
    repo = os.environ["GITHUB_REPOSITORY"]
    channel_id = os.environ["SLACK_CHANNEL_ID"]
    window_days = int(os.environ.get("DIGEST_WINDOW_DAYS", "7") or 7)

    since = (datetime.now(timezone.utc) - timedelta(days=window_days)).strftime("%Y-%m-%d")
    window_label = f"últimos {window_days} días"

    issues = fetch_all_issues(repo, github_token)
    created = [
        issue for issue in issues
        if issue.get("state") == "open" and issue.get("created_at", "")[:10] >= since
    ]
    closed = [
        issue for issue in issues
        if issue.get("state") == "closed" and issue.get("closed_at", "")[:10] >= since
    ]
    total_open = sum(issue.get("state") == "open" for issue in issues)

    message = build_digest(
        created, closed, total_open, window_label,
        created_total=len(created), closed_total=len(closed),
    )
    slack_post(slack_token, channel_id, message)
    print("Digest publicado en Slack.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
