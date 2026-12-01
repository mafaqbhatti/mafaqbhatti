#!/usr/bin/env python3
"""Generate a TokyoNight-themed compact Top Languages SVG from GitHub repo stats."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

GITHUB_API = "https://api.github.com"

# Official GitHub Linguist colors for common languages
LINGUIST_COLORS: dict[str, str] = {
    "Python": "#3572A5",
    "TypeScript": "#3178c6",
    "JavaScript": "#f1e05a",
    "C++": "#f34b7d",
    "C": "#555555",
    "C#": "#178600",
    "Shell": "#89e051",
    "HCL": "#844FBA",
    "Dockerfile": "#384d54",
    "Go": "#00ADD8",
    "Rust": "#dea584",
    "Java": "#b07219",
    "Jupyter Notebook": "#DA5B0B",
    "HTML": "#e34c26",
    "CSS": "#563d7c",
    "SCSS": "#c6538c",
    "Cypher": "#34c0eb",
    "SQL": "#e38c00",
    "PLpgSQL": "#336790",
    "Makefile": "#427819",
    "PowerShell": "#012456",
    "Batchfile": "#C1F12E",
    "YAML": "#cb171e",
    "Lua": "#000080",
    "Dart": "#00B4AB",
    "Kotlin": "#A97BFF",
    "Swift": "#F05138",
    "Ruby": "#701516",
    "PHP": "#4F5D95",
}


def fallback_color(language: str) -> str:
    """Return a deterministic hex color for languages not in LINGUIST_COLORS."""
    digest = hashlib.sha256(language.encode("utf-8")).hexdigest()
    r = 90 + (int(digest[0:2], 16) % 140)
    g = 90 + (int(digest[2:4], 16) % 140)
    b = 90 + (int(digest[4:6], 16) % 140)
    return f"#{r:02x}{g:02x}{b:02x}"


def github_get_json(url: str, token: str | None) -> object:
    """Fetch JSON from the GitHub REST API with optional bearer auth."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "mafaqbhatti-top-langs-generator",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub API HTTP {exc.code} for {url}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"GitHub API network error for {url}: {exc.reason}") from exc


def fetch_all_repos(username: str, token: str | None) -> list[dict]:
    """Fetch all non-fork owner repositories for a GitHub user."""
    repos: list[dict] = []
    page = 1
    while True:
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
) -> list[tuple[str, int]]:
    """Aggregate language byte counts across eligible public repositories."""
    totals: dict[str, int] = {}
    repos = fetch_all_repos(username, token)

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


def render_compact_svg(languages: list[tuple[str, int]], langs_count: int) -> str:
    """Render a compact Top Languages SVG card matched to the TokyoNight streak card."""
    if langs_count < 1:
        raise ValueError("langs_count must be at least 1.")
    top = languages[:langs_count]
    total_bytes = sum(size for _, size in top)
    if total_bytes <= 0:
        raise RuntimeError("No language bytes found after filtering.")

    # Dimensions matched to streak-stats (495x195 at 56% width -> 362x195 at 41% width)
    width = 362
    rows = (len(top) + 1) // 2
    height = max(195, 92 + (rows * 32) + 12)
    pad_x = 25
    bar_width = width - (pad_x * 2)  # 312px
    bar_y = 55
    bar_height = 8
    font_family = "'Segoe UI', Ubuntu, Sans-Serif"

    bar_segments: list[str] = []
    cursor_x = 0.0
    for idx, (lang, size) in enumerate(top):
        color = LINGUIST_COLORS.get(lang, fallback_color(lang))
        if idx == len(top) - 1:
            seg_w = max(0.0, bar_width - cursor_x)
        else:
            seg_w = (size / total_bytes) * bar_width
        bar_segments.append(
            f'      <rect x="{cursor_x:.2f}" y="0" width="{seg_w:.2f}" height="{bar_height}" fill="{color}" />'
        )
        cursor_x += seg_w

    # 2-column grid below the stacked progress bar
    col_x = (pad_x, 192)
    row_start_y = 92
    row_step_y = 32
    legend_items: list[str] = []

    for idx, (lang, size) in enumerate(top):
        col = idx % 2
        row = idx // 2
        x = col_x[col]
        y = row_start_y + (row * row_step_y)
        pct = (size / total_bytes) * 100.0
        color = LINGUIST_COLORS.get(lang, fallback_color(lang))
        label = escape(f"{lang} {pct:.2f}%")
        legend_items.append(
            f'    <g transform="translate({x}, {y})">\n'
            f'      <circle cx="5" cy="5" r="5" fill="{color}" />\n'
            f'      <text x="16" y="9.5" fill="#9ECE6A" font-family="{font_family}" font-size="12" font-weight="400">{label}</text>\n'
            f"    </g>"
        )

    bar_xml = "\n".join(bar_segments)
    legend_xml = "\n".join(legend_items)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" fill="none" role="img" aria-labelledby="title-id desc-id">
  <title id="title-id">Most Used Languages</title>
  <desc id="desc-id">Compact summary of most used programming languages across public GitHub repositories.</desc>

  <rect x="0.5" y="0.5" rx="4.5" width="{width - 1}" height="{height - 1}" fill="#1A1B27" stroke="#1A1B27" />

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
    parser = argparse.ArgumentParser(description="Generate Top Languages SVG card.")
    parser.add_argument("--username", default=os.getenv("GITHUB_USERNAME", "mafaqbhatti"))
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
    parser.add_argument("--output", default=os.getenv("OUTPUT_PATH", "assets/top-langs.svg"))
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    token = os.getenv("GITHUB_TOKEN") or None
    exclude_repos = {item.strip().lower() for item in args.exclude_repos.split(",") if item.strip()}
    hide_langs = {item.strip().lower() for item in args.hide_langs.split(",") if item.strip()}

    languages = aggregate_languages(args.username, exclude_repos, hide_langs, token)
    svg = render_compact_svg(languages, args.langs_count)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(svg, encoding="utf-8")

    summary = ", ".join(f"{lang}={size}" for lang, size in languages[: args.langs_count])
    print(f"Generated {out_path} ({summary})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
