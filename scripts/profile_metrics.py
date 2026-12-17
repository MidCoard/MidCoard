"""Render the profile card from GitHub GraphQL data."""

import base64
import json
import subprocess
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen
from zoneinfo import ZoneInfo


PROFILE = """
query($login: String!, $start: DateTime!, $end: DateTime!) {
  user(login: $login) {
    login
    name
    avatarUrl(size: 64)
    createdAt
    followers { totalCount }
    issueComments { totalCount }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestReviewContributions
      totalPullRequestContributions
      totalIssueContributions
      totalRepositoriesWithContributedCommits
    }
    recent: contributionsCollection(from: $start, to: $end) {
      contributionCalendar { weeks { contributionDays { date contributionCount } } }
    }
  }
}
"""

PUBLIC_REPOSITORIES = """
query($login: String!, $endCursor: String) {
  user(login: $login) {
    repositories(first: 25, after: $endCursor, ownerAffiliations: [OWNER], privacy: PUBLIC, isFork: false) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        stargazerCount
        forkCount
        watchers { totalCount }
        licenseInfo { spdxId }
        releases(first: 100) {
          pageInfo { hasNextPage endCursor }
          nodes { isDraft }
        }
      }
    }
  }
}
"""

MORE_RELEASES = """
query($login: String!, $name: String!, $endCursor: String) {
  repository(owner: $login, name: $name) {
    releases(first: 100, after: $endCursor) {
      pageInfo { hasNextPage endCursor }
      nodes { isDraft }
    }
  }
}
"""


def github(query, *, paginate=False, **variables):
    command = ["gh", "api", "graphql", "-f", f"query={query}"]
    if paginate:
        command.extend(["--paginate", "--slurp"])
    for name, value in variables.items():
        command.extend(["-f", f"{name}={value}"])

    response = json.loads(subprocess.check_output(command, timeout=120))
    pages = response if paginate else [response]
    if not pages or any(page.get("errors") or "data" not in page for page in pages):
        raise RuntimeError("GitHub GraphQL returned incomplete data")
    return [page["data"] for page in pages]


def public_repository_totals(login):
    pages = github(PUBLIC_REPOSITORIES, paginate=True, login=login)
    repositories = [repo for page in pages for repo in page["user"]["repositories"]["nodes"]]
    totals = {
        "repositories": len(repositories),
        "stars": sum(repo["stargazerCount"] for repo in repositories),
        "forks": sum(repo["forkCount"] for repo in repositories),
        "watchers": sum(repo["watchers"]["totalCount"] for repo in repositories),
        "releases": 0,
    }
    for repo in repositories:
        releases = repo["releases"]
        totals["releases"] += sum(not release["isDraft"] for release in releases["nodes"])
        if releases["pageInfo"]["hasNextPage"]:
            remaining = github(
                MORE_RELEASES,
                paginate=True,
                login=login,
                name=repo["name"],
                endCursor=releases["pageInfo"]["endCursor"],
            )
            for page in remaining:
                totals["releases"] += sum(
                    not release["isDraft"] for release in page["repository"]["releases"]["nodes"]
                )
    return totals


def avatar_markup(url, login):
    if urlsplit(url).scheme == "https" and urlsplit(url).hostname == "avatars.githubusercontent.com":
        try:
            with urlopen(url, timeout=8) as response:
                kind = response.headers.get_content_type()
                raw = response.read(65537)
            if kind in {"image/png", "image/jpeg", "image/webp", "image/gif"} and len(raw) <= 65536:
                data = base64.b64encode(raw).decode("ascii")
                return (
                    f'<image x="28" y="25" width="40" height="40" clip-path="url(#avatar)" '
                    f'href="data:{kind};base64,{data}"/>'
                )
        except OSError:
            pass
    return (
        '<circle cx="48" cy="45" r="20" class="avatar-background"/>'
        + text(48, 51, login[:1].upper(), "number", anchor="middle")
    )


def text(x, y, value, style="", *, anchor="start"):
    return f'<text x="{x}" y="{y}" class="{style}" text-anchor="{anchor}">{escape(str(value))}</text>'


def stat_rows(x, y, rows):
    return "\n".join(
        text(x + 49, y + 25 * index, f"{count:,}", "number", anchor="end")
        + text(x + 63, y + 25 * index, label, "metric")
        for index, (count, label) in enumerate(rows)
    )


def render(profile, totals, today):
    activity = profile["contributionsCollection"]
    joined = date.fromisoformat(profile["createdAt"][:10])
    recent_days = {
        day["date"]: day["contributionCount"]
        for week in profile["recent"]["contributionCalendar"]["weeks"]
        for day in week["contributionDays"]
    }
    squares = []
    for index in range(14):
        day = today - timedelta(days=13 - index)
        count = recent_days.get(day.isoformat(), 0)
        level = min(4, count.bit_length())
        squares.append(
            f'<rect x="{592 + index * 24}" y="30" width="16" height="16" rx="3" class="day-{level}">'
            f'<title>{day.isoformat()}: {count} contributions</title></rect>'
        )

    activity_rows = [
        (activity["totalCommitContributions"], "Commits"),
        (activity["totalPullRequestContributions"], "Pull requests opened"),
        (activity["totalPullRequestReviewContributions"], "Pull requests reviewed"),
        (activity["totalIssueContributions"], "Issues opened"),
        (profile["issueComments"]["totalCount"], "Issue comments (all time)"),
    ]
    repo_rows = [
        (totals["repositories"], "Repositories (excluding forks)"),
        (totals["stars"], "Stars"),
        (totals["forks"], "Forks"),
        (totals["watchers"], "Watchers"),
        (totals["releases"], "Published releases"),
    ]
    name = profile["name"] or profile["login"]
    followers = f"On GitHub since {joined.year} · {profile['followers']['totalCount']:,} followers"
    contributed = f"Contributed to {activity['totalRepositoriesWithContributedCommits']:,} repositories in the past year"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="960" height="281" viewBox="0 0 960 281" role="img" aria-labelledby="title description">
  <title id="title">{escape(profile["login"])} on GitHub</title>
  <desc id="description">GitHub activity over the past year and totals for owned, public, non-fork repositories.</desc>
  <defs><clipPath id="avatar"><circle cx="48" cy="45" r="20"/></clipPath></defs>
  <style>
    text {{ font-family: -apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif; fill: #1f2328; }}
    .name {{ font-size: 27px; font-weight: 700; }}
    .heading {{ font-size: 19px; font-weight: 650; }}
    .secondary {{ font-size: 15px; fill: #59636e; }}
    .metric {{ font-size: 16px; fill: #424a53; }}
    .number {{ font-size: 16px; font-weight: 650; }}
    .panel {{ fill: #ffffff; }}
    .divider {{ stroke: #d1d9e0; }}
    .day-0,.avatar-background {{ fill: #eff2f5; }}
    .day-1 {{ fill: #aceebb; }}
    .day-2 {{ fill: #4ac26b; }}
    .day-3 {{ fill: #2da44e; }}
    .day-4 {{ fill: #116329; }}
    @media (prefers-color-scheme: dark) {{
      text {{ fill: #f0f6fc; }}
      .secondary,.metric {{ fill: #b1bac4; }}
      .panel {{ fill: #161b22; }}
      .divider {{ stroke: #30363d; }}
      .day-0,.avatar-background {{ fill: #21262d; }}
      .day-1 {{ fill: #0e4429; }}
      .day-2 {{ fill: #006d32; }}
      .day-3 {{ fill: #26a641; }}
      .day-4 {{ fill: #3fb950; }}
    }}
  </style>
  <rect width="960" height="281" rx="12" class="panel"/>
  {avatar_markup(profile["avatarUrl"], profile["login"])}
  {text(82, 44, name, "name")}
  {text(82, 66, followers, "secondary")}
  {"".join(squares)}
  {text(592, 67, contributed, "secondary")}
  <path d="M28 92H932" class="divider"/>
  {text(28, 124, "Activity · past year", "heading")}
  {text(518, 124, "Public projects", "heading")}
  {stat_rows(28, 151, activity_rows)}
  {stat_rows(518, 151, repo_rows)}
</svg>
"""


def main():
    login = "MidCoard"
    now = datetime.now(ZoneInfo("Asia/Shanghai"))
    start = (now - timedelta(days=13)).replace(hour=0, minute=0, second=0, microsecond=0)
    profile = github(PROFILE, login=login, start=start.isoformat(), end=now.isoformat())[0]["user"]
    totals = public_repository_totals(login)
    Path("github-metrics.svg").write_text(render(profile, totals, now.date()), encoding="utf-8")


if __name__ == "__main__":
    main()
