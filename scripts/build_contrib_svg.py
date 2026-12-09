import base64
import datetime
import html
import json
import os
import urllib.request
from pathlib import Path

GREEN_PALETTE = {
    "NONE": "#161B22",
    "FIRST_QUARTILE": "#0E4429",
    "SECOND_QUARTILE": "#006D32",
    "THIRD_QUARTILE": "#26A641",
    "FOURTH_QUARTILE": "#39D353",
}

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    avatarUrl(size: 160)
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            contributionLevel
          }
        }
      }
    }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        stargazerCount
        languages(first: 8, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
              color
            }
          }
        }
      }
    }
  }
}
"""


def fetch_github_data(username: str, token: str) -> dict:
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "saikriz898-profile-builder",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GitHub GraphQL error: {data['errors']}")
    return data["data"]["user"]


def fetch_avatar_b64(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "saikriz898-profile-builder"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read()
    return base64.b64encode(raw).decode("ascii")


def compute_streaks(weeks: list) -> tuple[int, int]:
    days = [d for w in weeks for d in w["contributionDays"]]
    longest = 0
    run = 0
    for d in days:
        if d["contributionCount"] > 0:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0

    current = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current += 1
        idx -= 1
    return current, longest


def compute_languages(repos: list) -> list[tuple[str, str, float]]:
    totals: dict[str, dict] = {}
    for repo in repos:
        for edge in repo.get("languages", {}).get("edges", []):
            name = edge["node"]["name"]
            color = edge["node"]["color"] or "#39D353"
            size = edge["size"]
            if name not in totals:
                totals[name] = {"size": 0, "color": color}
            totals[name]["size"] += size

    grand_total = sum(v["size"] for v in totals.values()) or 1
    ranked = sorted(totals.items(), key=lambda kv: kv[1]["size"], reverse=True)[:6]
    return [(name, info["color"], (info["size"] / grand_total) * 100.0) for name, info in ranked]


def render_svg(username: str, user: dict, avatar_b64: str) -> str:
    cal = user["contributionsCollection"]["contributionCalendar"]
    weeks = cal["weeks"]
    total_contribs = cal["totalContributions"]
    current_streak, longest_streak = compute_streaks(weeks)

    repos = user["repositories"]["nodes"]
    public_repos = user["repositories"]["totalCount"]
    total_stars = sum(r["stargazerCount"] for r in repos)
    total_prs = user["contributionsCollection"]["totalPullRequestContributions"]
    langs = compute_languages(repos)

    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    # Build 52-week contribution grid cells
    grid_x0 = 32
    grid_y0 = 178
    cell = 12
    gap = 4.6
    step = cell + gap

    month_labels = []
    seen_months = set()
    cells_svg = []

    for w_idx, week in enumerate(weeks):
        x = grid_x0 + w_idx * step
        first_day = week["contributionDays"][0]["date"]
        ym = first_day[:7]
        if ym not in seen_months and w_idx < len(weeks) - 1:
            seen_months.add(ym)
            m_name = datetime.date.fromisoformat(first_day).strftime("%b")
            month_labels.append(
                f'<text x="{x:.1f}" y="{grid_y0 - 8}" fill="#8B949E" font-size="10.5">{m_name}</text>'
            )

        for d_idx, day in enumerate(week["contributionDays"]):
            y = grid_y0 + d_idx * step
            lvl = day["contributionLevel"]
            fill = GREEN_PALETTE.get(lvl, "#161B22")
            cnt = day["contributionCount"]
            date_str = day["date"]
            title = html.escape(f"{cnt} contribution(s) on {date_str}")

            anim = ""
            if lvl in ("THIRD_QUARTILE", "FOURTH_QUARTILE"):
                delay = ((w_idx * 7 + d_idx) % 12) * 0.35
                anim = (
                    f'<animate attributeName="opacity" values="1;0.68;1" '
                    f'dur="4.2s" begin="{delay:.2f}s" repeatCount="indefinite"/>'
                )

            cells_svg.append(
                f'<rect x="{x:.1f}" y="{y:.1f}" width="{cell}" height="{cell}" rx="2.5" fill="{fill}">'
                f"<title>{title}</title>{anim}</rect>"
            )

    # Language stacked bar
    bar_x = 32
    bar_y = 312
    bar_w = 896
    bar_h = 8
    lang_bars = []
    lang_legend = []
    cursor_x = bar_x
    legend_x = 32

    for idx, (name, color, pct) in enumerate(langs):
        seg_w = max(2.0, (pct / 100.0) * bar_w)
        if idx == len(langs) - 1:
            seg_w = max(2.0, (bar_x + bar_w) - cursor_x)
        lang_bars.append(
            f'<rect x="{cursor_x:.1f}" y="{bar_y}" width="{seg_w:.1f}" height="{bar_h}" fill="{color}"/>'
        )
        cursor_x += seg_w

        label = f"{html.escape(name)} {pct:.1f}%"
        lang_legend.append(
            f'<circle cx="{legend_x + 5}" cy="{bar_y + 24}" r="4.5" fill="{color}"/>'
            f'<text x="{legend_x + 15}" y="{bar_y + 28}" fill="#C9D1D9" font-size="11.5">{label}</text>'
        )
        legend_x += max(115, len(label) * 7.4 + 28)

    kpis = [
        ("CONTRIBUTIONS (1Y)", f"{total_contribs:,}", "#39D353"),
        ("CURRENT STREAK", f"{current_streak}d (best {longest_streak}d)", "#F0F6FC"),
        ("PUBLIC REPOS", f"{public_repos}", "#F0F6FC"),
        ("STARS / PRS", f"{total_stars} ★ · {total_prs} PRs", "#39D353"),
    ]
    kpi_svg = []
    for i, (label, val, val_color) in enumerate(kpis):
        kx = 32 + i * 228
        kpi_svg.append(
            f'<rect x="{kx}" y="82" width="212" height="58" rx="10" fill="#161B22" stroke="#30363D"/>'
            f'<text x="{kx + 16}" y="103" fill="#8B949E" font-size="10.5" letter-spacing="1.2">{label}</text>'
            f'<text x="{kx + 16}" y="127" fill="{val_color}" font-size="18" font-weight="700">{html.escape(val)}</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 364" width="960" height="364" role="img" aria-label="GitHub Contributions and Live Stats for {html.escape(username)}">
  <defs>
    <clipPath id="miniAvatarClip">
      <circle cx="56" cy="44" r="21"/>
    </clipPath>
    <clipPath id="langBarClip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="4"/>
    </clipPath>
  </defs>

  <rect width="960" height="364" rx="16" fill="#0D1117"/>
  <rect x="0.75" y="0.75" width="958.5" height="362.5" rx="15.25" fill="none" stroke="#30363D" stroke-width="1.2"/>

  <!-- Top Identity Strip with Clear Natural Photo -->
  <circle cx="56" cy="44" r="24" fill="none" stroke="#39D353" stroke-width="2"/>
  <g clip-path="url(#miniAvatarClip)">
    <image href="data:image/jpeg;base64,{avatar_b64}" x="35" y="23" width="42" height="42" preserveAspectRatio="xMidYMid slice"/>
  </g>

  <text x="94" y="40" fill="#F0F6FC" font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif" font-size="18" font-weight="700">@{html.escape(username)} — Contribution Graph &amp; Stats</text>
  <text x="94" y="59" fill="#8B949E" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="11">LIVE GITHUB GRAPHQL BUILDER · UPDATED {now_utc}</text>

  <!-- Live Pulse Badge -->
  <rect x="822" y="28" width="106" height="28" rx="14" fill="#0E4429" stroke="#26A641"/>
  <circle cx="840" cy="42" r="4" fill="#39D353">
    <animate attributeName="opacity" values="1;0.3;1" dur="1.8s" repeatCount="indefinite"/>
  </circle>
  <text x="851" y="46" fill="#39D353" font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="11" font-weight="600">LIVE SYNC</text>

  <!-- KPI Cards -->
  <g font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif">
    {''.join(kpi_svg)}
  </g>

  <!-- 52-Week Green Contribution Grid -->
  <g font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace">
    {''.join(month_labels)}
    {''.join(cells_svg)}
  </g>

  <!-- Legend -->
  <g font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace" font-size="10.5">
    <text x="760" y="302" fill="#8B949E">Less</text>
    <rect x="794" y="293" width="11" height="11" rx="2" fill="#161B22"/>
    <rect x="809" y="293" width="11" height="11" rx="2" fill="#0E4429"/>
    <rect x="824" y="293" width="11" height="11" rx="2" fill="#006D32"/>
    <rect x="839" y="293" width="11" height="11" rx="2" fill="#26A641"/>
    <rect x="854" y="293" width="11" height="11" rx="2" fill="#39D353"/>
    <text x="871" y="302" fill="#8B949E">More</text>
  </g>

  <!-- Language Breakdown -->
  <g clip-path="url(#langBarClip)">
    {''.join(lang_bars)}
  </g>
  <g font-family="-apple-system, BlinkMacSystemFont, 'Segoe UI', Helvetica, Arial, sans-serif">
    {''.join(lang_legend)}
  </g>
</svg>
"""


def main() -> None:
    username = os.environ.get("GITHUB_USERNAME", "saikriz898")
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        raise SystemExit("GITHUB_TOKEN environment variable is required.")

    user = fetch_github_data(username, token)
    avatar_b64 = fetch_avatar_b64(user["avatarUrl"])
    svg = render_svg(username, user, avatar_b64)

    out_dir = Path(os.environ.get("OUTPUT_DIR", "dist"))
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "github-contributions.svg"
    out_file.write_text(svg, encoding="utf-8")
    print(f"Generated {out_file} ({len(svg)} bytes)")


if __name__ == "__main__":
    main()
