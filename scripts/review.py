"""
Daily review entrypoint.

Usage
-----
    python scripts/review.py [--today YYYY-MM-DD] [rate <problem-id> <Easy|Medium|Forgot>]

When called without arguments (the normal GitHub Actions path) it:

1. Discovers all solved problems in the repository.
2. Loads (or creates) .leetcode-review/reviews.json.
3. Registers any newly discovered problems (first review scheduled for tomorrow).
4. Saves the updated reviews.json.
5. Prints a human-readable report of all problems due today, sorted by:
      Hard first → most overdue → lowest ease factor → oldest review date.

When called with ``rate`` it applies a rating to a single problem and exits.
``--today`` overrides the date, which otherwise comes from the optional
``timezone`` in config.json (UTC by default).

Exit codes
----------
0  – success (even when no reviews are due)
1  – unexpected error
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path

# Allow running from repo root without installing a package
_HERE = Path(__file__).parent
sys.path.insert(0, str(_HERE))

from discovery import discover_problems, neetcode_difficulty  # noqa: E402
from scheduler import (  # noqa: E402
    DEFAULT_DESIRED_RETENTION,
    DEFAULT_MAX_INTERVAL_DAYS,
    count_scheduled_dates,
    days_overdue,
    entry_retrievability,
    is_due,
    local_today,
    new_entry,
    resolve_desired_retention,
    resolve_max_interval,
    review_date,
    schedule,
    sort_due_items,
)

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

_REPO_ROOT = Path(__file__).parent.parent
_REVIEWS_PATH = _REPO_ROOT / ".leetcode-review" / "reviews.json"
_CONFIG_PATH = _REPO_ROOT / ".leetcode-review" / "config.json"
_SOLUTION_EXTENSIONS = {".py", ".js", ".ts", ".java", ".cpp", ".cs", ".go", ".rs", ".kt", ".swift", ".sql"}

# ---------------------------------------------------------------------------
# JSON helpers
# ---------------------------------------------------------------------------


def _load_reviews() -> dict:
    if _REVIEWS_PATH.exists():
        with _REVIEWS_PATH.open() as fh:
            return json.load(fh)
    return {}


def _save_reviews(reviews: dict) -> None:
    _REVIEWS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _REVIEWS_PATH.open("w") as fh:
        json.dump(reviews, fh, indent=2, sort_keys=True)
        fh.write("\n")


def _load_config() -> dict:
    """Load .leetcode-review/config.json, returning sensible defaults if missing."""
    defaults = {
        "system_start_date": None,
        "daily_show_limit": 3,
        "desired_retention": DEFAULT_DESIRED_RETENTION,
        "max_interval_days": DEFAULT_MAX_INTERVAL_DAYS,
        "recommend_new_problem": True,
        "pause_until": None,
        "weekend_enabled": False,
    }
    if not _CONFIG_PATH.exists():
        return defaults
    try:
        with _CONFIG_PATH.open() as fh:
            data = json.load(fh)
        config = {**defaults, **data}
        config["weekend_enabled"] = data.get("weekend_enabled") is True
        config["desired_retention"] = resolve_desired_retention(
            data.get("desired_retention")
        )
        config["max_interval_days"] = resolve_max_interval(
            data.get("max_interval_days")
        )
        config["recommend_new_problem"] = (
            data.get("recommend_new_problem", True) is not False
        )
        return config
    except (json.JSONDecodeError, OSError):
        return defaults


def _save_config(config: dict) -> None:
    _CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _CONFIG_PATH.open("w") as fh:
        json.dump(config, fh, indent=2, sort_keys=True)
        fh.write("\n")


def is_paused(config: dict, today: date) -> bool:
    """Return True when the automation is paused for *today*."""
    pause_until = config.get("pause_until")
    if not pause_until:
        return False
    try:
        return today <= date.fromisoformat(pause_until)
    except ValueError:
        return False


# ---------------------------------------------------------------------------
# Discovery + sync
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SubmissionEvent:
    commit: str
    committed_at: datetime

    @property
    def submission_date(self) -> date:
        return self.committed_at.astimezone(timezone.utc).date()


def _submission_events(repo_root: Path, problem_id: str, meta: dict) -> list[SubmissionEvent] | None:
    """Return commits that added NeetCode submission files for one problem."""
    problem_dir = repo_root / meta["topic"] / problem_id
    try:
        pathspec = problem_dir.relative_to(repo_root).as_posix()
        result = subprocess.run(
            [
                "git",
                "log",
                "--format=%x1e%H%x09%cI",
                "--name-only",
                "--diff-filter=A",
                "--",
                pathspec,
            ],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=False,
        )
    except (OSError, ValueError) as exc:
        print(f"❌ Unable to inspect submission history for '{problem_id}': {exc}", file=sys.stderr)
        return None

    if result.returncode != 0:
        detail = result.stderr.strip() or f"git exited with status {result.returncode}"
        print(f"❌ Unable to inspect submission history for '{problem_id}': {detail}", file=sys.stderr)
        return None

    events: dict[str, SubmissionEvent] = {}
    try:
        for record in result.stdout.split("\x1e"):
            lines = [line.strip() for line in record.splitlines() if line.strip()]
            if not lines:
                continue
            commit, timestamp = lines[0].split("\t", 1)
            added_submission = any(
                Path(path).name.startswith("submission-")
                and Path(path).suffix in _SOLUTION_EXTENSIONS
                for path in lines[1:]
            )
            if added_submission:
                events[commit] = SubmissionEvent(commit, datetime.fromisoformat(timestamp))
    except (TypeError, ValueError) as exc:
        print(
            f"❌ Unable to parse submission history for '{problem_id}': {exc}. "
            "Existing metadata was left unchanged.",
            file=sys.stderr,
        )
        return None

    return sorted(events.values(), key=lambda event: (event.committed_at, event.commit))


def _has_established_schedule(entry: dict) -> bool:
    """Return whether a legacy entry contains evidence of user review progress."""
    return (
        entry.get("review_count", 0) > 0
        or entry.get("last_review") is not None
        or entry.get("interval", 1) != 1
        or entry.get("ease_factor", 2.5) != 2.5
        or "stability" in entry
    )


def _record_submission(
    entry: dict,
    event: SubmissionEvent,
    weekend_enabled: bool = False,
) -> None:
    """Record a completion without applying an FSRS rating."""
    submission_date = event.submission_date
    entry.setdefault("processed_submission_commits", []).append(event.commit)
    # Preserve a rating already recorded on the same day so load-balanced
    # scheduling is not overwritten by a follow-up commit sync.
    if entry.get("last_rated") == submission_date.isoformat():
        return
    interval = entry.get("interval", 1)
    entry["last_review"] = submission_date.isoformat()
    entry["next_review"] = review_date(
        submission_date, interval, weekend_enabled
    ).isoformat()


def sync_new_problems(reviews: dict, repo_root: Path, today: date) -> tuple[dict, list[str], list[str]]:
    """
    Synchronize discovered NeetCode submission commits into *reviews*.

    The cutoff applies to each submission event. Legacy entries with established
    schedules are migrated by recording all currently eligible commits as
    processed without replaying them.

    Returns (updated_reviews, list_of_new_problem_ids, list_of_completed_problem_ids).
    """
    config = _load_config()
    weekend_enabled = config.get("weekend_enabled") is True
    system_start_date: date | None = None
    if config.get("system_start_date"):
        try:
            system_start_date = date.fromisoformat(config["system_start_date"])
        except ValueError as exc:
            raise ValueError("system_start_date must use YYYY-MM-DD format") from exc

    discovered = discover_problems(repo_root)
    new_ids: list[str] = []
    completed_ids: list[str] = []
    excluded_ids: list[str] = []

    for problem_id, meta in discovered.items():
        events = _submission_events(repo_root, problem_id, meta)
        if events is None:
            continue
        eligible_events = sorted(
            (
                event
                for event in events
                if system_start_date is None or event.submission_date >= system_start_date
            ),
            key=lambda event: (event.committed_at, event.commit),
        )

        existing = reviews.get(problem_id)
        if existing is None:
            if not eligible_events:
                continue
            existing = new_entry(eligible_events[0].submission_date, weekend_enabled)
            existing["difficulty"] = meta["difficulty"]
            existing["topic"] = meta["topic"]
            existing["processed_submission_commits"] = []
            reviews[problem_id] = existing
            new_ids.append(problem_id)
        else:
            if existing.get("topic") in (None, "Unknown"):
                existing["topic"] = meta["topic"]
            known_difficulty = neetcode_difficulty(problem_id)
            if known_difficulty is not None:
                existing["difficulty"] = known_difficulty
            elif existing.get("difficulty") in (None, "Unknown"):
                existing["difficulty"] = meta["difficulty"]

            if "processed_submission_commits" not in existing:
                if _has_established_schedule(existing):
                    existing["processed_submission_commits"] = [
                        event.commit for event in eligible_events
                    ]
                    continue
                if not eligible_events:
                    excluded_ids.append(problem_id)
                    continue
                existing["processed_submission_commits"] = []
            elif not isinstance(existing["processed_submission_commits"], list) or not all(
                isinstance(commit, str) for commit in existing["processed_submission_commits"]
            ):
                print(
                    f"❌ Invalid processed_submission_commits for '{problem_id}'. "
                    "Existing metadata was left unchanged.",
                    file=sys.stderr,
                )
                continue

        processed = set(existing["processed_submission_commits"])
        unprocessed_events = [event for event in eligible_events if event.commit not in processed]
        for event in unprocessed_events:
            _record_submission(existing, event, weekend_enabled)
        if unprocessed_events:
            completed_ids.append(problem_id)

    for problem_id in excluded_ids:
        del reviews[problem_id]

    if excluded_ids:
        print(
            f"🗑️  Excluded {len(excluded_ids)} unreviewed problem(s) with no eligible "
            f"submissions: {', '.join(sorted(excluded_ids))}\n"
        )

    return reviews, new_ids, completed_ids


# ---------------------------------------------------------------------------
# Report
# ---------------------------------------------------------------------------

_DIFFICULTY_EMOJI = {"Hard": "🔴", "Medium": "🟡", "Easy": "🟢"}


def _build_report(
    due_items: list[tuple[str, dict]],
    today: date,
    weekend_enabled: bool = False,
) -> str:
    if not due_items:
        return "✅ No reviews scheduled for today."

    lines = [
        f"📚 **LeetCode Review — {today.isoformat()}**",
        f"   {len(due_items)} problem(s) due\n",
        f"{'Problem':<45} {'Topic':<30} {'Diff':<8} {'Recall':>6} {'Overdue':>7}",
        "-" * 102,
    ]
    for problem_id, entry in due_items:
        diff = entry.get("difficulty", "Unknown")
        topic = entry.get("topic", "Unknown")
        overdue = days_overdue(entry, today, weekend_enabled)
        recall_pct = round(entry_retrievability(entry, today, weekend_enabled) * 100)
        emoji = _DIFFICULTY_EMOJI.get(diff, "⚪")
        overdue_str = f"+{overdue}d" if overdue > 0 else "today"
        lines.append(
            f"{emoji} {problem_id:<43} {topic:<30} {diff:<8} {recall_pct:>5}% {overdue_str:>7}"
        )

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Main workflows
# ---------------------------------------------------------------------------


def run_daily(today: date | None = None) -> None:
    config = _load_config()
    if today is None:
        today = local_today(config.get("timezone"))
    weekend_enabled = config.get("weekend_enabled") is True

    if is_paused(config, today):
        pause_until = config["pause_until"]
        print(f"⏸️  Automation is paused until {pause_until}. Skipping daily review.")
        return

    reviews = _load_reviews()
    reviews, new_ids, completed_ids = sync_new_problems(reviews, _REPO_ROOT, today)

    _save_reviews(reviews)

    if new_ids:
        print(f"🆕 Registered {len(new_ids)} new problem(s): {', '.join(sorted(new_ids))}\n")
    if completed_ids:
        print(
            f"📅 Recorded new submissions for {len(completed_ids)} problem(s): "
            f"{', '.join(sorted(completed_ids))}\n"
        )

    due_items = [
        (pid, entry)
        for pid, entry in reviews.items()
        if is_due(entry, today, weekend_enabled)
    ]
    daily_limit = max(1, int(config.get("daily_show_limit", 3)))
    due_items = sort_due_items(
        due_items,
        today,
        weekend_enabled,
        backlog_mode=len(due_items) > daily_limit,
    )

    print(_build_report(due_items, today, weekend_enabled))


def run_rate(problem_id: str, rating: str, today: date | None = None) -> None:
    config = _load_config()
    if today is None:
        today = local_today(config.get("timezone"))
    weekend_enabled = config.get("weekend_enabled") is True
    desired_retention = resolve_desired_retention(config.get("desired_retention"))
    max_interval = resolve_max_interval(config.get("max_interval_days"))
    reviews = _load_reviews()
    if problem_id not in reviews:
        print(f"❌ Unknown problem: {problem_id}", file=sys.stderr)
        sys.exit(1)

    scheduled_counts = count_scheduled_dates(
        reviews, exclude_problem_id=problem_id, weekend_enabled=weekend_enabled
    )
    reviews[problem_id] = schedule(
        reviews[problem_id],
        rating,  # type: ignore[arg-type]
        today,
        weekend_enabled,
        desired_retention=desired_retention,
        max_interval=max_interval,
        scheduled_counts=scheduled_counts,
    )
    reviews[problem_id]["last_rated"] = today.isoformat()
    _save_reviews(reviews)

    entry = reviews[problem_id]
    print(
        f"✅ Rated '{problem_id}' as {rating}. "
        f"Next review: {entry['next_review']} (interval: {entry['interval']}d, "
        f"stability: {entry['stability']}d)"
    )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="LeetCode spaced-repetition system")
    parser.add_argument(
        "--today",
        type=date.fromisoformat,
        help="Override today's date (defaults to the configured timezone, or UTC)",
    )
    sub = parser.add_subparsers(dest="command")

    rate_cmd = sub.add_parser("rate", help="Record the result of a review")
    rate_cmd.add_argument("problem_id", help="Problem slug, e.g. two-integer-sum")
    rate_cmd.add_argument("rating", choices=["Easy", "Medium", "Forgot"])

    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    if args.command == "rate":
        run_rate(args.problem_id, args.rating, args.today)
    else:
        run_daily(args.today)


if __name__ == "__main__":
    main()
