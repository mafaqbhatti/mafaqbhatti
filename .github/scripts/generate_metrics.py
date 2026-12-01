#!/usr/bin/env python3
"""Generate unified TokyoNight SVG metric cards (Streak Stats & Top Languages) from GitHub."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

GITHUB_API = "https://api.github.com"
GITHUB_WEB = "https://github.com"

# Curated TokyoNight palette ordered for maximum adjacent contrast and eye comfort
DISTINCT_PALETTE: tuple[str, ...] = (
    "#2AC3DE",  # Cyan / Teal
    "#E0AF68",  # Warm Gold
    "#7AA2F7",  # Periwinkle Blue
    "#F7768E",  # Soft Coral
    "#9ECE6A",  # Sage Green
    "#BB9AF7",  # Soft Lavender
    "#FF9E64",  # Muted Apricot
    "#73DACA",  # Seafoam
)


def language_color(index: int, language: str) -> str:
    """Return a distinct, eye-friendly color for a ranked language slot."""
    if index < len(DISTINCT_PALETTE):
        return DISTINCT_PALETTE[index]
    digest = hashlib.sha256(language.encode("utf-8")).hexdigest()
    r = 100 + (int(digest[0:2], 16) % 120)
    g = 100 + (int(digest[2:4], 16) % 120)
    b = 100 + (int(digest[4:6], 16) % 120)
    return f"#{r:02x}{g:02x}{b:02x}"


def http_get_text(url: str, headers: dict[str, str] | None = None) -> str:
    """Fetch UTF-8 text from an HTTP endpoint."""
    req_headers = {"User-Agent": "mafaqbhatti-profile-metrics"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} for {url}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Network error for {url}: {exc.reason}") from exc


def github_get_json(url: str, token: str | None) -> object:
    """Fetch JSON from the GitHub REST API with optional bearer auth."""
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return json.loads(http_get_text(url, headers=headers))


def fetch_all_repos(username: str, token: str | None, include_private: bool) -> list[dict]:
    """Fetch all non-fork owner repositories for a GitHub user."""
    repos: list[dict] = []
    page = 1
    while True:
        if include_private and token:
            url = f"{GITHUB_API}/user/repos?per_page=100&affiliation=owner&page={page}"
        else:
            url = f"{GITHUB_API}/users/{username}/repos?per_page=100&type=owner&page={page}"
        batch = github_get_json(url, token)
        if not isinstance(batch, list):
            raise RuntimeError(f"Unexpected response listing repos: {batch}")
        if not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return repos


def aggregate_languages(
    username: str,
    exclude_repos: set[str],
    hide_langs: set[str],
    token: str | None,
    include_private: bool,
) -> list[tuple[str, int]]:
    """Aggregate language byte counts across eligible repositories."""
    totals: dict[str, int] = {}
    repos = fetch_all_repos(username, token, include_private)

    for repo in repos:
        if repo.get("fork"):
            continue
        name = str(repo.get("name", ""))
        if name.lower() in exclude_repos:
            continue

        langs_url = repo.get("languages_url")
        if not langs_url:
            continue
        lang_map = github_get_json(str(langs_url), token)
        if not isinstance(lang_map, dict):
            continue

        for lang, size in lang_map.items():
            if lang.lower() in hide_langs:
                continue
            totals[lang] = totals.get(lang, 0) + int(size)

    return sorted(totals.items(), key=lambda item: item[1], reverse=True)


def fetch_contribution_calendar(username: str, starting_year: int) -> dict[date, int]:
    """Fetch daily contribution counts from GitHub's public profile calendar (includes private if enabled)."""
    current_year = datetime.now(timezone.utc).year
    daily: dict[date, int] = {}

    for year in range(starting_year, current_year + 1):
        url = f"{GITHUB_WEB}/users/{username}/contributions?from={year}-01-01&to={year}-12-31"
        html = http_get_text(url)
        days = re.findall(r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*id="([^"]+)"', html)
        tips = dict(re.findall(r'for="([^"]+)"[^>]*>(.*?)</tool-tip>', html, re.S))
        for date_str, cell_id in days:
            tip_text = tips.get(cell_id, "").strip()
            match = re.match(r"(\d+)\s+contribution", tip_text)
            daily[date.fromisoformat(date_str)] = int(match.group(1)) if match else 0

    return daily


def format_short_date(d: date, include_year: bool = False) -> str:
    """Format a date compactly without zero-padded day numbers."""
    month = d.strftime("%b")
    if include_year:
        return f"{month} {d.day}, {d.year}"
    return f"{month} {d.day}"


def compute_streak_metrics(daily: dict[date, int]) -> dict[str, object]:
    """Compute total contributions, current streak, and longest streak."""
    if not daily:
        raise RuntimeError("No contribution calendar data retrieved.")

    today_utc = datetime.now(timezone.utc).date()
    active_days = sorted(d for d, count in daily.items() if count > 0)
    if not active_days:
        return {
            "total": 0,
            "total_range": "No contributions yet",
            "current": 0,
            "current_range": "-",
            "longest": 0,
            "longest_range": "-",
        }

    first_day = active_days[0]
    latest_day = max(today_utc, active_days[-1])
    total = sum(count for d, count in daily.items() if d <= latest_day)

    # Longest streak across all recorded days
    longest = 0
    cur_run = 0
    run_start: date | None = None
    best_start = first_day
    best_end = first_day
    for d in sorted(k for k in daily if k <= latest_day):
        if daily[d] > 0:
            if cur_run == 0:
                run_start = d
            cur_run += 1
            if cur_run >= longest:
                longest = cur_run
                best_start = run_start or d
                best_end = d
        else:
            cur_run = 0

    # Current streak ending on latest active day if today or yesterday
    anchor = latest_day if daily.get(latest_day, 0) > 0 else latest_day - timedelta(days=1)
    current = 0
    cur_start = anchor
    cur_end = anchor
    cursor = anchor
    while daily.get(cursor, 0) > 0:
        if current == 0:
            cur_end = cursor
        cur_start = cursor
        current += 1
        cursor -= timedelta(days=1)

    current_range = (
        f"{format_short_date(cur_start)} - {format_short_date(cur_end)}"
        if current > 0
        else "No active streak"
    )
    longest_range = f"{format_short_date(best_start)} - {format_short_date(best_end)}"
    total_range = f"{format_short_date(first_day, include_year=True)} - Present"

    return {
        "total": total,
        "total_range": total_range,
        "current": current,
        "current_range": current_range,
        "longest": longest,
        "longest_range": longest_range,
    }


def render_streak_svg(metrics: dict[str, object]) -> str:
    """Render a 495x195 TokyoNight Streak Stats SVG matched to the dashboard pair."""
    width = 495
    height = 195
    font_family = "'Segoe UI', Ubuntu, Sans-Serif"

    total = escape(f"{int(metrics['total']):,}")
    total_range = escape(str(metrics["total_range"]))
    current = escape(str(metrics["current"]))
    current_range = escape(str(metrics["current_range"]))
    longest = escape(str(metrics["longest"]))
    longest_range = escape(str(metrics["longest_range"]))

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" fill="none" role="img" aria-labelledby="streak-title streak-desc">
  <title id="streak-title">GitHub Contributions and Streak</title>
  <desc id="streak-desc">Total contributions {total}, current streak {current} days, longest streak {longest} days.</desc>

  <rect x="0.5" y="0.5" rx="4.5" width="{width - 1}" height="{height - 1}" fill="#1A1B27" stroke="#292E42" />

  <line x1="165" y1="28" x2="165" y2="167" stroke="#00FF66" stroke-width="1" stroke-opacity="0.7" />
  <line x1="330" y1="28" x2="330" y2="167" stroke="#00FF66" stroke-width="1" stroke-opacity="0.7" />

  <!-- Column 1: Total Contributions -->
  <text x="82.5" y="76" text-anchor="middle" fill="#00FF66" font-family="{font_family}" font-size="28" font-weight="700">{total}</text>
  <text x="82.5" y="114" text-anchor="middle" fill="#9ECE6A" font-family="{font_family}" font-size="14" font-weight="400">Total Contributions</text>
  <text x="82.5" y="142" text-anchor="middle" fill="#7AA2F7" font-family="{font_family}" font-size="12" font-weight="400">{total_range}</text>

  <!-- Column 2: Current Streak Ring + Flame -->
  <path d="M 263.77 31.46 A 40 40 0 1 1 231.23 31.46" stroke="#00FF66" stroke-width="5" stroke-linecap="round" fill="none" />
  <g transform="translate(235.5, 13) scale(1)">
    <path d="M12 2c.6 3.1-1.3 5.2-2.8 6.8-.9 1-1.7 1.9-1.7 3.2 0 1.8 1.2 3.3 2.8 3.8-.5-.7-.7-1.6-.4-2.5.4-1.1 1.4-1.9 2.1-2.8.8 1.1 1.7 2.1 1.7 3.5 0 .7-.2 1.3-.5 1.8 1.6-.6 2.8-2.1 2.8-4 0-3.3-2.2-5.4-4-9.8z" fill="#00FF66" />
  </g>
  <text x="247.5" y="77" text-anchor="middle" fill="#00FF66" font-family="{font_family}" font-size="28" font-weight="700">{current}</text>
  <text x="247.5" y="138" text-anchor="middle" fill="#9ECE6A" font-family="{font_family}" font-size="14" font-weight="700">Current Streak</text>
  <text x="247.5" y="162" text-anchor="middle" fill="#7AA2F7" font-family="{font_family}" font-size="12" font-weight="400">{current_range}</text>

  <!-- Column 3: Longest Streak -->
  <text x="412.5" y="76" text-anchor="middle" fill="#00FF66" font-family="{font_family}" font-size="28" font-weight="700">{longest}</text>
  <text x="412.5" y="114" text-anchor="middle" fill="#9ECE6A" font-family="{font_family}" font-size="14" font-weight="400">Longest Streak</text>
  <text x="412.5" y="142" text-anchor="middle" fill="#7AA2F7" font-family="{font_family}" font-size="12" font-weight="400">{longest_range}</text>
</svg>
"""


def render_top_langs_svg(languages: list[tuple[str, int]], langs_count: int) -> str:
    """Render a 362x195 compact Top Languages SVG matched to the 495x195 streak card."""
    if langs_count < 1:
        raise ValueError("langs_count must be at least 1.")
    top = languages[:langs_count]
    total_bytes = sum(size for _, size in top)
    if total_bytes <= 0:
        raise RuntimeError("No language bytes found after filtering.")

    # Exact 195px height so 56% (495x195) and 41% (362x195) render at identical vertical height
    width = 362
    height = 195
    pad_x = 25
    bar_width = width - (pad_x * 2)  # 312px
    bar_y = 54
    bar_height = 8
    font_family = "'Segoe UI', Ubuntu, Sans-Serif"

    bar_segments: list[str] = []
    bar_separators: list[str] = []
    cursor_x = 0.0
    for idx, (lang, size) in enumerate(top):
        color = language_color(idx, lang)
        if idx == len(top) - 1:
            seg_w = max(0.0, bar_width - cursor_x)
        else:
            seg_w = (size / total_bytes) * bar_width
        bar_segments.append(
            f'      <rect x="{cursor_x:.2f}" y="0" width="{seg_w:.2f}" height="{bar_height}" fill="{color}" />'
        )
        if idx > 0 and seg_w >= 3.0:
            bar_separators.append(
                f'      <line x1="{cursor_x:.2f}" y1="0" x2="{cursor_x:.2f}" y2="{bar_height}" stroke="#1A1B27" stroke-width="1.5" />'
            )
        cursor_x += seg_w

    col_x = (pad_x, 192)
    row_start_y = 86
    row_step_y = 32
    legend_items: list[str] = []

    for idx, (lang, size) in enumerate(top):
        col = idx % 2
        row = idx // 2
        x = col_x[col]
        y = row_start_y + (row * row_step_y)
        pct = (size / total_bytes) * 100.0
        color = language_color(idx, lang)
        label = escape(f"{lang} {pct:.2f}%")
        legend_items.append(
            f'    <g transform="translate({x}, {y})">\n'
            f'      <circle cx="5" cy="5" r="5" fill="{color}" />\n'
            f'      <text x="16" y="9.5" fill="#9ECE6A" font-family="{font_family}" font-size="12" font-weight="400">{label}</text>\n'
            f"    </g>"
        )

    bar_xml = "\n".join(bar_segments + bar_separators)
    legend_xml = "\n".join(legend_items)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" fill="none" role="img" aria-labelledby="langs-title langs-desc">
  <title id="langs-title">Most Used Languages</title>
  <desc id="langs-desc">Compact summary of most used programming languages across GitHub repositories.</desc>

  <rect x="0.5" y="0.5" rx="4.5" width="{width - 1}" height="{height - 1}" fill="#1A1B27" stroke="#292E42" />

  <text x="{pad_x}" y="35" fill="#00FF66" font-family="{font_family}" font-size="18" font-weight="600">Most Used Languages</text>

  <defs>
    <clipPath id="progress-bar-clip">
      <rect x="0" y="0" width="{bar_width}" height="{bar_height}" rx="4" ry="4" />
    </clipPath>
  </defs>

  <g transform="translate({pad_x}, {bar_y})">
    <rect x="0" y="0" width="{bar_width}" height="{bar_height}" rx="4" ry="4" fill="#292E42" />
    <g clip-path="url(#progress-bar-clip)">
{bar_xml}
    </g>
  </g>

  <g>
{legend_xml}
  </g>
</svg>
"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate unified dashboard SVG cards.")
    parser.add_argument("--username", default=os.getenv("GITHUB_USERNAME", "mafaqbhatti"))
    parser.add_argument("--starting-year", type=int, default=int(os.getenv("STARTING_YEAR", "2024")))
    parser.add_argument(
        "--exclude-repos",
        default=os.getenv("EXCLUDE_REPOS", "portfolio-,AssessOps"),
        help="Comma-separated repository names to exclude.",
    )
    parser.add_argument(
        "--hide-langs",
        default=os.getenv("HIDE_LANGS", "html,css"),
        help="Comma-separated language names to hide.",
    )
    parser.add_argument("--langs-count", type=int, default=int(os.getenv("LANGS_COUNT", "6")))
    parser.add_argument("--langs-output", default=os.getenv("LANGS_OUTPUT", "assets/top-langs.svg"))
    parser.add_argument("--streak-output", default=os.getenv("STREAK_OUTPUT", "assets/streak-stats.svg"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    metrics_token = os.getenv("METRICS_TOKEN") or None
    api_token = metrics_token or os.getenv("GITHUB_TOKEN") or None

    exclude_repos = {item.strip().lower() for item in args.exclude_repos.split(",") if item.strip()}
    hide_langs = {item.strip().lower() for item in args.hide_langs.split(",") if item.strip()}

    languages = aggregate_languages(
        args.username,
        exclude_repos,
        hide_langs,
        api_token,
        include_private=bool(metrics_token),
    )
    langs_svg = render_top_langs_svg(languages, args.langs_count)

    daily = fetch_contribution_calendar(args.username, args.starting_year)
    streak_metrics = compute_streak_metrics(daily)
    streak_svg = render_streak_svg(streak_metrics)

    langs_path = Path(args.langs_output)
    langs_path.parent.mkdir(parents=True, exist_ok=True)
    langs_path.write_text(langs_svg, encoding="utf-8")

    streak_path = Path(args.streak_output)
    streak_path.parent.mkdir(parents=True, exist_ok=True)
    streak_path.write_text(streak_svg, encoding="utf-8")

    summary = ", ".join(f"{lang}={size}" for lang, size in languages[: args.langs_count])
    print(f"Generated {langs_path} ({summary})")
    print(
        f"Generated {streak_path} (total={streak_metrics['total']}, "
        f"current={streak_metrics['current']}, longest={streak_metrics['longest']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
