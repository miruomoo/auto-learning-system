"""
FSRS-5 spaced-repetition scheduler with pure-stdlib math.

This module is intentionally free of GitHub / filesystem dependencies so it
can be reused by a CLI, web interface, or tests without any side-effects.

Rating constants (mapped to FSRS-5 grades)
------------------------------------------
EASY   -> Good (3)  – solved quickly, no hints needed
MEDIUM -> Hard (2)  – solved eventually with extra thinking or 1-2 hints
FORGOT -> Again (1) – could not solve or had to look at the solution
"""

from __future__ import annotations

import math
import sys
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Callable, Iterable, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

Rating = Literal["Easy", "Medium", "Forgot"]

# Legacy default preserved for compatibility with existing metadata
_INITIAL_EASE = 2.5

# FSRS-5 defaults (open-spaced-repetition global parameters w0..w18)
DEFAULT_DESIRED_RETENTION = 0.85
DEFAULT_MAX_INTERVAL_DAYS = 180

_FSRS_DECAY = -0.5
_FSRS_FACTOR = 19.0 / 81.0
_FSRS_MIN_STABILITY = 0.4
_FSRS_MIN_DIFFICULTY = 1.0
_FSRS_MAX_DIFFICULTY = 10.0
_FSRS_W = (
    0.40255,   # w0:  S0(Again)
    1.18385,   # w1:  S0(Hard)
    3.173,     # w2:  S0(Good)
    15.69105,  # w3:  S0(Easy)
    7.1949,    # w4:  D0 baseline
    0.5345,    # w5:  D0 slope
    1.4604,    # w6:  difficulty delta scale
    0.0046,    # w7:  difficulty mean reversion weight
    1.54575,   # w8:  recall stability exp scale
    0.1192,    # w9:  recall stability damping exponent
    1.01925,   # w10: recall retrievability gain
    1.9395,    # w11: lapse stability scale
    0.11,      # w12: lapse difficulty exponent
    0.29605,   # w13: lapse prior stability exponent
    2.2698,    # w14: lapse retrievability gain
    0.2315,    # w15: Hard penalty on recall stability
    2.9898,    # w16: Easy bonus on recall stability
    0.51655,   # w17: same-day stability scale
    0.6621,    # w18: same-day stability offset
)

_RATING_TO_GRADE: dict[Rating, int] = {
    "Forgot": 1,  # FSRS Again
    "Medium": 2,  # FSRS Hard
    "Easy": 3,    # FSRS Good
}


def _round_half_up(value: float) -> int:
    """Round halves up; Python's ``round()`` rounds halves to the nearest even number."""
    return math.floor(round(value, 9) + 0.5)


def _clamp_difficulty(value: float) -> float:
    return max(_FSRS_MIN_DIFFICULTY, min(_FSRS_MAX_DIFFICULTY, value))


def _clamp_stability(value: float) -> float:
    return max(_FSRS_MIN_STABILITY, value)


def resolve_desired_retention(value: object) -> float:
    """Return a valid target retention in (0.5, 0.99], defaulting to 0.85."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        f = float(value)
        if 0.5 < f <= 0.99:
            return f
    return DEFAULT_DESIRED_RETENTION


def resolve_max_interval(value: object) -> int:
    """Return a valid maximum interval in days (>= 1), defaulting to 180."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
        return value
    return DEFAULT_MAX_INTERVAL_DAYS


def resolve_timezone(name: object) -> tzinfo:
    """Return the IANA timezone *name*, or UTC when it is unset or invalid."""
    if name is None or name == "":
        return timezone.utc
    if isinstance(name, str):
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError, OSError):
            pass
    print(f"⚠️  Unknown timezone {name!r} in config.json; using UTC.", file=sys.stderr)
    return timezone.utc


def local_today(timezone_name: object = None, now: datetime | None = None) -> date:
    """Return the current date in the configured timezone (UTC by default)."""
    if now is None:
        now = datetime.now(timezone.utc)
    return now.astimezone(resolve_timezone(timezone_name)).date()


def next_weekday(value: date) -> date:
    """Roll Saturday/Sunday dates forward to Monday."""
    if value.weekday() == 5:
        return value + timedelta(days=2)
    if value.weekday() == 6:
        return value + timedelta(days=1)
    return value


def _apply_weekend_policy(value: date, weekend_enabled: bool = False) -> date:
    """Return *value* unchanged only when weekend reviews are explicitly enabled."""
    return value if weekend_enabled is True else next_weekday(value)


def review_date(start: date, interval: int, weekend_enabled: bool = False) -> date:
    """Return the calculated review date under the configured weekend policy."""
    return _apply_weekend_policy(start + timedelta(days=interval), weekend_enabled)


def count_scheduled_dates(
    reviews: dict,
    *,
    exclude_problem_id: str | None = None,
    weekend_enabled: bool = False,
) -> dict[date, int]:
    """Count how many tracked problems are scheduled on each effective review date."""
    counts: dict[date, int] = {}
    for problem_id, entry in reviews.items():
        if problem_id == exclude_problem_id:
            continue
        next_review = entry.get("next_review")
        if not isinstance(next_review, str):
            continue
        try:
            effective = _apply_weekend_policy(
                date.fromisoformat(next_review), weekend_enabled
            )
        except ValueError:
            continue
        counts[effective] = counts.get(effective, 0) + 1
    return counts


def balanced_review_date(
    start: date,
    interval: int,
    weekend_enabled: bool = False,
    scheduled_counts: dict[date, int] | None = None,
    max_interval: int = DEFAULT_MAX_INTERVAL_DAYS,
) -> tuple[date, int]:
    """
    Pick an eligible review date near *interval*, load-balancing across nearby days.

    Intervals shorter than 7 days are kept exact. For intervals >= 7 days, when
    *scheduled_counts* is provided, searches within +/-5% (at least +/-1 day,
    capped at +/-7 days) and chooses the least-crowded effective review date,
    breaking ties closest to *interval*.
    """
    interval = max(1, min(max_interval, interval))
    ideal_date = review_date(start, interval, weekend_enabled)
    if not scheduled_counts or interval < 7:
        return ideal_date, interval

    fuzz = max(1, min(7, _round_half_up(interval * 0.05)))
    low = max(1, interval - fuzz)
    high = min(max_interval, interval + fuzz)

    # Deduplicate by effective review date, preferring the candidate interval closest to ideal
    by_date: dict[date, int] = {}
    for cand_iv in range(low, high + 1):
        cand_date = review_date(start, cand_iv, weekend_enabled)
        prev = by_date.get(cand_date)
        if prev is None or abs(cand_iv - interval) < abs(prev - interval):
            by_date[cand_date] = cand_iv

    best_date = min(
        by_date,
        key=lambda d: (scheduled_counts.get(d, 0), abs(by_date[d] - interval), d),
    )
    return best_date, by_date[best_date]


# ---------------------------------------------------------------------------
# FSRS-5 core equations
# ---------------------------------------------------------------------------


def _initial_stability(grade: int) -> float:
    return _clamp_stability(_FSRS_W[grade - 1])


def _initial_difficulty(grade: int) -> float:
    return _clamp_difficulty(
        _FSRS_W[4] - math.exp(_FSRS_W[5] * (grade - 1)) + 1.0
    )


def _next_difficulty(difficulty: float, grade: int) -> float:
    delta = -_FSRS_W[6] * (grade - 3)
    damped = difficulty + delta * (10.0 - difficulty) / 9.0
    reverted = _FSRS_W[7] * _initial_difficulty(4) + (1.0 - _FSRS_W[7]) * damped
    return _clamp_difficulty(reverted)


def retrievability(elapsed_days: float, stability: float) -> float:
    """Return recall probability R in [0, 1] after *elapsed_days* given *stability*."""
    if stability <= 0:
        return 0.0
    if elapsed_days <= 0:
        return 1.0
    return (1.0 + _FSRS_FACTOR * (elapsed_days / stability)) ** _FSRS_DECAY


def interval_for_retention(
    stability: float,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
    max_interval: int = DEFAULT_MAX_INTERVAL_DAYS,
) -> int:
    """Invert the forgetting curve to find the review interval for *desired_retention*."""
    desired_retention = resolve_desired_retention(desired_retention)
    max_interval = resolve_max_interval(max_interval)
    raw = (stability / _FSRS_FACTOR) * (
        desired_retention ** (1.0 / _FSRS_DECAY) - 1.0
    )
    return max(1, min(max_interval, _round_half_up(raw)))


def _same_day_stability(stability: float, grade: int) -> float:
    return _clamp_stability(
        stability * math.exp(_FSRS_W[17] * (grade - 3 + _FSRS_W[18]))
    )


def _next_recall_stability(
    difficulty: float, stability: float, r: float, grade: int
) -> float:
    hard_penalty = _FSRS_W[15] if grade == 2 else 1.0
    easy_bonus = _FSRS_W[16] if grade == 4 else 1.0
    gain = (
        math.exp(_FSRS_W[8])
        * (11.0 - difficulty)
        * (stability ** -_FSRS_W[9])
        * (math.exp(_FSRS_W[10] * (1.0 - r)) - 1.0)
        * hard_penalty
        * easy_bonus
    )
    return _clamp_stability(stability * (1.0 + gain))


def _next_forget_stability(difficulty: float, stability: float, r: float) -> float:
    post_lapse = (
        _FSRS_W[11]
        * (difficulty ** -_FSRS_W[12])
        * (((stability + 1.0) ** _FSRS_W[13]) - 1.0)
        * math.exp(_FSRS_W[14] * (1.0 - r))
    )
    return _clamp_stability(min(stability, post_lapse))


def _migrate_legacy_state(entry: dict) -> tuple[float, float]:
    """Derive FSRS (stability, difficulty) from a legacy SM-2 entry."""
    interval = max(1, int(entry.get("interval", 1)))
    stability = _clamp_stability(float(interval))
    ease = float(entry.get("ease_factor", _INITIAL_EASE))
    # Map typical SM-2 ease [1.3, 3.1] inversely onto FSRS difficulty [10.0, 2.0]
    difficulty = _clamp_difficulty(10.0 - (ease - 1.3) * (8.0 / 1.8))
    return stability, difficulty


def entry_fsrs_state(entry: dict) -> tuple[float | None, float | None]:
    """
    Return ``(stability, fsrs_difficulty)`` for *entry*.

    Unreviewed entries (no stored FSRS state and ``review_count == 0``) return
    ``(None, None)`` so their first rating initializes FSRS from ``S0`` / ``D0``.
    Legacy SM-2 entries with prior reviews are migrated deterministically.
    """
    raw_s = entry.get("stability")
    raw_d = entry.get("fsrs_difficulty")
    if (
        isinstance(raw_s, (int, float))
        and not isinstance(raw_s, bool)
        and raw_s > 0
        and isinstance(raw_d, (int, float))
        and not isinstance(raw_d, bool)
    ):
        return _clamp_stability(float(raw_s)), _clamp_difficulty(float(raw_d))

    if entry.get("review_count", 0) > 0:
        return _migrate_legacy_state(entry)

    return None, None


def entry_retrievability(
    entry: dict,
    today: date | None = None,
    weekend_enabled: bool = False,
) -> float:
    """Return estimated recall probability R for *entry* on *today*."""
    if today is None:
        today = date.today()

    stability, _ = entry_fsrs_state(entry)
    interval = max(1, int(entry.get("interval", 1)))
    if stability is None:
        stability = float(interval)

    last_review = entry.get("last_review")
    elapsed: int | None = None
    if isinstance(last_review, str):
        try:
            elapsed = max(0, (today - date.fromisoformat(last_review)).days)
        except ValueError:
            elapsed = None

    if elapsed is None:
        next_review = entry.get("next_review")
        if isinstance(next_review, str):
            try:
                due_date = _apply_weekend_policy(
                    date.fromisoformat(next_review), weekend_enabled
                )
                elapsed = max(0, interval + (today - due_date).days)
            except ValueError:
                elapsed = interval
        else:
            elapsed = interval

    return retrievability(elapsed, stability)


def entry_difficulty(entry: dict) -> float:
    """Return the entry's personal FSRS difficulty in [1, 10] (default ~5.0)."""
    _, diff = entry_fsrs_state(entry)
    if diff is not None:
        return diff
    return _initial_difficulty(3)


# ---------------------------------------------------------------------------
# Public entry lifecycle
# ---------------------------------------------------------------------------


def new_entry(today: date | None = None, weekend_enabled: bool = False) -> dict:
    """Return the default metadata for a newly discovered problem."""
    if today is None:
        today = date.today()
    return {
        "difficulty": "Medium",
        "topic": "Unknown",
        "last_review": None,
        "next_review": review_date(today, 1, weekend_enabled).isoformat(),
        "interval": 1,
        "ease_factor": _INITIAL_EASE,
        "review_count": 0,
        "lapses": 0,
    }


def schedule(
    entry: dict,
    rating: Rating,
    today: date | None = None,
    weekend_enabled: bool = False,
    *,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
    max_interval: int = DEFAULT_MAX_INTERVAL_DAYS,
    scheduled_counts: dict[date, int] | None = None,
) -> dict:
    """
    Apply an FSRS-5 update to *entry* given a review *rating*.

    Returns a **new** dict (the original is not mutated).
    """
    if today is None:
        today = date.today()

    desired_retention = resolve_desired_retention(desired_retention)
    max_interval = resolve_max_interval(max_interval)
    grade = _RATING_TO_GRADE[rating]

    entry = dict(entry)
    stability, difficulty = entry_fsrs_state(entry)

    if stability is None or difficulty is None:
        new_stability = _initial_stability(grade)
        new_difficulty = _initial_difficulty(grade)
    else:
        last_review = entry.get("last_review")
        elapsed = max(1, int(entry.get("interval", 1)))
        if isinstance(last_review, str):
            try:
                elapsed = max(0, (today - date.fromisoformat(last_review)).days)
            except ValueError:
                pass

        new_difficulty = _next_difficulty(difficulty, grade)
        if elapsed == 0:
            new_stability = _same_day_stability(stability, grade)
        else:
            r = retrievability(elapsed, stability)
            if grade == 1:
                new_stability = _next_forget_stability(difficulty, stability, r)
            else:
                new_stability = _next_recall_stability(
                    difficulty, stability, r, grade
                )

    raw_interval = interval_for_retention(
        new_stability, desired_retention, max_interval
    )
    next_date, final_interval = balanced_review_date(
        today,
        raw_interval,
        weekend_enabled=weekend_enabled,
        scheduled_counts=scheduled_counts,
        max_interval=max_interval,
    )

    entry["stability"] = round(new_stability, 4)
    entry["fsrs_difficulty"] = round(new_difficulty, 4)
    entry["interval"] = final_interval
    entry["last_review"] = today.isoformat()
    entry["next_review"] = next_date.isoformat()
    entry["review_count"] = entry.get("review_count", 0) + 1
    entry["lapses"] = entry.get("lapses", 0) + (1 if rating == "Forgot" else 0)
    return entry


def reset_entry(
    entry: dict,
    today: date | None = None,
    weekend_enabled: bool = False,
) -> dict:
    """
    Reset *entry*'s spaced-repetition schedule back to its initial state.

    Returns a **new** dict (the original is not mutated).  The ``difficulty``
    and ``topic`` fields are preserved; all scheduling fields are reset to the
    same defaults used for a newly discovered problem.  Processing markers and
    the issues the problem was completed in are kept; ``last_rated`` is
    cleared so the next rating counts as the first one after the reset.
    """
    if today is None:
        today = date.today()
    reset = {
        "difficulty": entry.get("difficulty", "Medium"),
        "topic": entry.get("topic", "Unknown"),
        "last_review": None,
        "next_review": review_date(today, 1, weekend_enabled).isoformat(),
        "interval": 1,
        "ease_factor": _INITIAL_EASE,
        "review_count": 0,
        "lapses": 0,
    }
    for marker in (
        "processed_submission_commits",
        "processed_rating_comment_ids",
        "completed_in_issues",
    ):
        if marker in entry:
            reset[marker] = list(entry[marker])
    return reset


def is_due(
    entry: dict,
    today: date | None = None,
    weekend_enabled: bool = False,
) -> bool:
    """Return True when the problem is due for review on or before *today*."""
    if today is None:
        today = date.today()
    next_review = entry.get("next_review")
    if next_review is None:
        return True
    due_date = _apply_weekend_policy(date.fromisoformat(next_review), weekend_enabled)
    return due_date <= today


def days_overdue(
    entry: dict,
    today: date | None = None,
    weekend_enabled: bool = False,
) -> int:
    """Return how many days overdue the problem is (0 if not overdue)."""
    if today is None:
        today = date.today()
    next_review = entry.get("next_review")
    if next_review is None:
        return 0
    due_date = _apply_weekend_policy(date.fromisoformat(next_review), weekend_enabled)
    delta = (today - due_date).days
    return max(0, delta)


# ---------------------------------------------------------------------------
# Priority sorting, pattern interleaving, and new-problem recommendation
# ---------------------------------------------------------------------------

_DIFFICULTY_PROGRESSION = {"Easy": 0, "Medium": 1, "Hard": 2, "Unknown": 3}


def sort_due_items(
    due_items: list[tuple[str, dict]],
    today: date,
    weekend_enabled: bool = False,
    *,
    backlog_mode: bool = False,
) -> list[tuple[str, dict]]:
    """
    Sort due ``(problem_id, entry)`` items by FSRS retrievability.

    In backlog mode (more problems due than the daily limit), sorts by
    **descending retrievability** (highest R first) so salvageable problems
    nearest the forgetting threshold are stabilized before they decay further.
    Otherwise sorts by **ascending retrievability** (most urgent first).
    Ties break by higher personal FSRS difficulty, then oldest last_review,
    preserving original order when all keys match.
    """

    def _key(item: tuple[str, dict]):
        _, entry = item
        r = round(entry_retrievability(entry, today, weekend_enabled), 6)
        d = round(entry_difficulty(entry), 4)
        last = entry.get("last_review") or "0000-00-00"
        return (-r if backlog_mode else r, -d, last)

    return sorted(due_items, key=_key)


def select_daily_items(
    due_items: list[tuple[str, dict]],
    limit: int,
    today: date,
    weekend_enabled: bool = False,
    pattern_fn: Callable[[str], str | None] | None = None,
) -> tuple[list[tuple[str, dict]], list[tuple[str, dict]]]:
    """
    Select up to *limit* due problems for today's session with pattern interleaving.

    Returns ``(shown_items, deferred_items)``. When *pattern_fn* is supplied and
    more than *limit* problems are due, greedily picks problems from distinct
    algorithmic patterns so the session forces pattern recognition rather than
    repeating one category.
    """
    limit = max(1, limit)
    ordered = sort_due_items(
        due_items,
        today,
        weekend_enabled,
        backlog_mode=len(due_items) > limit,
    )
    if pattern_fn is None or len(ordered) <= limit:
        return ordered[:limit], ordered[limit:]

    shown: list[tuple[str, dict]] = []
    deferred: list[tuple[str, dict]] = []
    used_patterns: set[str] = set()

    for item in ordered:
        problem_id, _ = item
        pattern = pattern_fn(problem_id)
        if len(shown) < limit and (pattern is None or pattern not in used_patterns):
            shown.append(item)
            if pattern is not None:
                used_patterns.add(pattern)
        else:
            deferred.append(item)

    while len(shown) < limit and deferred:
        shown.append(deferred.pop(0))

    return shown, deferred


def recommend_new_problem(
    discovered: dict[str, dict],
    reviews: dict[str, dict],
    *,
    shown_ids: Iterable[str] = (),
    pattern_fn: Callable[[str], str | None] | None = None,
) -> tuple[str, dict] | None:
    """
    Recommend one solved problem that is not yet tracked in *reviews*.

    Balances coverage across algorithmic patterns, avoids duplicating patterns
    already selected in *shown_ids*, and progresses Easy -> Medium -> Hard
    within equally under-covered patterns. Returns ``(problem_id, meta)`` or
    ``None`` when all discovered problems are already covered.
    """
    uncovered = [
        (pid, meta) for pid, meta in discovered.items() if pid not in reviews
    ]
    if not uncovered:
        return None

    total_by_pattern: dict[str, int] = {}
    covered_by_pattern: dict[str, int] = {}
    if pattern_fn is not None:
        for pid in discovered:
            pat = pattern_fn(pid)
            if pat is not None:
                total_by_pattern[pat] = total_by_pattern.get(pat, 0) + 1
                if pid in reviews:
                    covered_by_pattern[pat] = covered_by_pattern.get(pat, 0) + 1

    shown_patterns = {
        pat
        for pid in shown_ids
        if pattern_fn is not None and (pat := pattern_fn(pid)) is not None
    }

    def _rec_key(item: tuple[str, dict]):
        pid, meta = item
        pat = pattern_fn(pid) if pattern_fn is not None else None
        in_shown = pat is not None and pat in shown_patterns
        total = total_by_pattern.get(pat, 0) if pat is not None else 0
        covered = covered_by_pattern.get(pat, 0) if pat is not None else 0
        ratio = (covered / total) if total > 0 else 1.0
        diff_rank = _DIFFICULTY_PROGRESSION.get(meta.get("difficulty", "Unknown"), 3)
        return (in_shown, round(ratio, 6), covered, diff_rank, pid)

    return min(uncovered, key=_rec_key)
