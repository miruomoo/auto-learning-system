"""
Build the GitHub issue body for today's LeetCode review session.

The issue body contains a numbered list of due problems (prioritized by FSRS
retrievability and interleaved across algorithmic patterns), an optional
recommended new problem from the solved pool not yet in reviews.json, and
instructions for submitting results via comments.  The number assigned to each
problem is its **1-based position** in the issue, and that mapping is embedded
in the issue body as a hidden JSON block so the comment parser can reconstruct
it without re-running discovery.

Usage
-----
    python scripts/issue_formatter.py
    python scripts/issue_formatter.py --today 2026-08-04
    python scripts/issue_formatter.py --body-file issue.md --github-output "$GITHUB_OUTPUT"

Stdout: the full issue body (Markdown).
Exit codes: 0 success, 1 error.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

_HERE = Path(__file__).parent
sys.path.insert(0, str(_HERE))

from discovery import discover_problems, neetcode_pattern  # noqa: E402
from scheduler import (  # noqa: E402
    days_overdue,
    is_due,
    local_today,
    recommend_new_problem,
    select_daily_items,
)

_REPO_ROOT = Path(__file__).parent.parent
_REVIEWS_PATH = _REPO_ROOT / ".leetcode-review" / "reviews.json"
_CONFIG_PATH = _REPO_ROOT / ".leetcode-review" / "config.json"

_DIFFICULTY_EMOJI = {"Hard": "🔴", "Medium": "🟡", "Easy": "🟢", "Unknown": "⚪"}


def _load_reviews() -> dict:
    if _REVIEWS_PATH.exists():
        with _REVIEWS_PATH.open() as fh:
            return json.load(fh)
    return {}


def _load_config() -> dict:
    defaults = {
        "daily_show_limit": 3,
        "pause_until": None,
        "recommend_new_problem": True,
        "weekend_enabled": False,
    }
    if not _CONFIG_PATH.exists():
        return defaults
    try:
        with _CONFIG_PATH.open() as fh:
            data = json.load(fh)
        config = {**defaults, **data}
        config["weekend_enabled"] = data.get("weekend_enabled") is True
        config["recommend_new_problem"] = (
            data.get("recommend_new_problem", True) is not False
        )
        return config
    except (json.JSONDecodeError, OSError):
        return defaults


def _is_paused(config: dict, today: date) -> bool:
    """Return True when the automation is paused for *today*."""
    pause_until = config.get("pause_until")
    if not pause_until:
        return False
    try:
        return today <= date.fromisoformat(pause_until)
    except ValueError:
        return False


def _display_name(problem_id: str) -> str:
    return problem_id.replace("-", " ").title()


def _due_label(
    entry: dict,
    today: date,
    weekend_enabled: bool = False,
) -> str:
    overdue = days_overdue(entry, today, weekend_enabled)
    if overdue == 0:
        return "Today"
    return f"{overdue} day{'s' if overdue != 1 else ''} overdue"


def _format_problem_card(
    idx: int,
    problem_id: str,
    meta: dict,
    status_label: str,
    status_value: str,
) -> str:
    diff = meta.get("difficulty", "Unknown")
    topic = meta.get("topic", "Unknown")
    emoji = _DIFFICULTY_EMOJI.get(diff, "⚪")
    name = _display_name(problem_id)
    return (
        f"{idx}. {emoji} **{name}**\n"
        f"   - Difficulty: {diff}\n"
        f"   - Topic: {topic}\n"
        f"   - {status_label}: {status_value}"
    )


def build_issue_body(today: date | None = None) -> tuple[str, list[tuple[str, dict]]]:
    """
    Build the Markdown body for the daily review issue.

    Returns (body_str, shown_items) where shown_items is the ordered list of
    required ``(problem_id, entry)`` pairs shown in the issue.
    """
    config = _load_config()
    if today is None:
        today = local_today(config.get("timezone"))

    weekend_enabled = config.get("weekend_enabled") is True
    if _is_paused(config, today):
        pause_until = config["pause_until"]
        body = (
            f"## 📚 Today's LeetCode Reviews — {today.isoformat()}\n\n"
            f"⏸️ Reviews are paused until **{pause_until}**. No problems will be shown until then."
        )
        return body, []

    reviews = _load_reviews()

    due_items = [
        (pid, entry)
        for pid, entry in reviews.items()
        if is_due(entry, today, weekend_enabled)
    ]

    max_daily = max(1, int(config["daily_show_limit"]))
    shown_items, deferred_items = select_daily_items(
        due_items,
        max_daily,
        today,
        weekend_enabled,
        pattern_fn=neetcode_pattern,
    )

    recommended: tuple[str, dict] | None = None
    covered_count = 0
    total_discovered = 0
    if config.get("recommend_new_problem") is True:
        discovered = discover_problems(_REPO_ROOT)
        total_discovered = len(discovered)
        covered_count = sum(1 for pid in discovered if pid in reviews)
        recommended = recommend_new_problem(
            discovered,
            reviews,
            shown_ids=[pid for pid, _ in shown_items],
            pattern_fn=neetcode_pattern,
        )

    if not shown_items and recommended is None:
        body = (
            f"## 📚 Today's LeetCode Reviews — {today.isoformat()}\n\n"
            "✅ No reviews scheduled for today. Come back tomorrow!"
        )
        return body, []

    # Build numbered problem lists
    problem_lines: list[str] = []
    problem_map: dict[str, str] = {}
    required_problem_map: dict[str, str] = {}
    next_num = 1
    recommended_section = ""

    if shown_items:
        for problem_id, entry in shown_items:
            problem_map[str(next_num)] = problem_id
            required_problem_map[str(next_num)] = problem_id
            problem_lines.append(
                _format_problem_card(
                    next_num,
                    problem_id,
                    entry,
                    "Due",
                    _due_label(entry, today, weekend_enabled),
                )
            )
            next_num += 1

        problems_heading = "### Today's Problems"
        problems_section = "\n\n".join(problem_lines)

        total_due = len(due_items)
        shown_count = len(shown_items)
        if total_due > shown_count:
            summary_line = (
                f"Showing {shown_count} of {total_due} problems due today "
                f"(prioritized by recall probability, interleaved across patterns). "
                f"The remaining {total_due - shown_count} will appear in upcoming issues."
            )
        else:
            summary_line = f"{shown_count} problem(s) due today."

        if recommended is not None:
            rec_id, rec_meta = recommended
            rec_num = next_num
            problem_map[str(rec_num)] = rec_id
            next_num += 1
            rec_card = _format_problem_card(
                rec_num, rec_id, rec_meta, "Status", "Not yet reviewed"
            )
            recommended_section = (
                "\n\n---\n\n"
                "### 🆕 Recommended New Problem\n\n"
                f"Optional ({covered_count} of {total_discovered} solved problems covered). "
                f"Rate it with `review {rec_num} easy` (or `medium` / `forgot`) to add it to your schedule.\n\n"
                f"{rec_card}"
            )
    else:
        # No due reviews, but an uncovered problem is available — make it today's focus
        assert recommended is not None
        rec_id, rec_meta = recommended
        problem_map["1"] = rec_id
        required_problem_map["1"] = rec_id
        shown_items = [(rec_id, rec_meta)]
        problems_heading = "### 🆕 Recommended New Problem"
        problems_section = _format_problem_card(
            1, rec_id, rec_meta, "Status", "Not yet reviewed"
        )
        summary_line = (
            f"No scheduled reviews due today — 1 new problem recommended "
            f"({covered_count} of {total_discovered} solved problems covered)."
        )

    # Optional deferred section
    if deferred_items:
        deferred_lines: list[str] = []
        first_deferred_number = next_num
        for problem_id, entry in deferred_items:
            problem_map[str(next_num)] = problem_id
            deferred_lines.append(
                _format_problem_card(
                    next_num,
                    problem_id,
                    entry,
                    "Due",
                    _due_label(entry, today, weekend_enabled),
                )
            )
            next_num += 1
        deferred_section = (
            "\n\n---\n\n"
            "### ⏭️ Deferred to Tomorrow\n\n"
            "These problems are also due and will appear in the next daily issue. "
            "They are optional, but you can review one now using its displayed number, "
            f"e.g. `review {first_deferred_number} easy`.\n\n"
            + "\n\n".join(deferred_lines)
        )
    else:
        deferred_section = ""

    map_json = json.dumps(problem_map)
    required_map_json = json.dumps(required_problem_map)

    body = f"""## 📚 Today's LeetCode Reviews — {today.isoformat()}

{summary_line}

---

### How to submit results

After completing each problem, comment on this issue using:

```
review <number> <result>
```

**Valid results:** `easy` · `medium` · `forgot` · `reset` · `remove`

**Example:**
```
review 1 easy
review 2 medium
review 3 forgot
review 4 reset
review 5 remove
```

---

### ⏸️ Need a break?

To pause the daily reviews, comment:

```
pause <days>
```

**Example:** `pause 7` freezes automation for 7 days (max 365) and moves every scheduled review 7 days later. Reviews resume automatically when the pause expires.

---

{problems_heading}

{problems_section}{recommended_section}{deferred_section}

---

<!-- problem-map: {map_json} -->
<!-- required-problem-map: {required_map_json} -->"""

    return body, shown_items


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate daily review issue body")
    parser.add_argument("--today", help="Override today's date (YYYY-MM-DD)")
    parser.add_argument("--body-file", type=Path, help="Write Markdown to this file instead of stdout")
    parser.add_argument("--github-output", type=Path, help="Write has_reviews to a GitHub Actions output file")
    args = parser.parse_args()

    config = _load_config()
    today = date.fromisoformat(args.today) if args.today else local_today(config.get("timezone"))
    body, shown_items = build_issue_body(today)
    if args.body_file:
        args.body_file.write_text(body + "\n")
    else:
        print(body)
    if args.github_output:
        paused = _is_paused(config, today)
        with args.github_output.open("a") as fh:
            fh.write(f"has_reviews={'true' if shown_items else 'false'}\n")
            fh.write(f"paused={'true' if paused else 'false'}\n")


if __name__ == "__main__":
    main()
