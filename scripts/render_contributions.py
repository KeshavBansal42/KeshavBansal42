"""Render the README's 3D graph using GitHub's public contribution calendar."""

import argparse
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.request import Request, urlopen


OUTPUT = Path(__file__).resolve().parents[1] / "assets/github-activity.svg"
DARK_GREENS = ("#0e4429", "#006d32", "#26a641", "#39d353")
LIGHT_GREENS = ("#9be9a8", "#40c463", "#30a14e", "#216e39")
FACES = ("roof", "front", "side")


@dataclass(frozen=True)
class Day:
    date: date
    count: int
    level: int


class ContributionCalendar(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cells = {}
        self.labels = {}
        self.tooltip = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "td" and {"data-date", "data-level", "id"} <= attrs.keys():
            self.cells[attrs["id"]] = (
                date.fromisoformat(attrs["data-date"]),
                int(attrs["data-level"]),
            )
        elif tag == "tool-tip" and attrs.get("for") in self.cells:
            self.tooltip = attrs["for"]
            self.labels[self.tooltip] = ""

    def handle_data(self, data):
        if self.tooltip is not None:
            self.labels[self.tooltip] += data

    def handle_endtag(self, tag):
        if tag == "tool-tip":
            self.tooltip = None


def parse_calendar(html):
    parser = ContributionCalendar()
    parser.feed(html)
    parser.close()

    days = []
    for cell, (day, level) in parser.cells.items():
        label = parser.labels.get(cell, "").strip()
        match = re.match(r"^(No|[\d,]+) contributions?\b", label)
        if not match or not 0 <= level <= 4:
            raise ValueError(f"Missing or invalid contributions for {day}")
        value = match[1]
        count = 0 if value == "No" else int(value.replace(",", ""))
        if (count == 0) != (level == 0):
            raise ValueError(f"Contribution count and level disagree for {day}")
        days.append(Day(day, count, level))

    days.sort(key=lambda day: day.date)
    if not 365 <= len(days) <= 372 or days[0].date.weekday() != 6:
        raise ValueError("Expected a full rolling contribution calendar starting on Sunday")
    if days[-1].date - days[0].date != timedelta(days=len(days) - 1) or len(
        {day.date for day in days}
    ) != len(days):
        raise ValueError("Contribution calendar has gaps or duplicate dates")
    return days


def fetch_calendar(username):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", username):
        raise ValueError("Expected a GitHub username")
    request = Request(
        f"https://github.com/users/{username}/contributions",
        headers={"Accept-Language": "en", "User-Agent": "Profile contributions renderer"},
    )
    with urlopen(request, timeout=30) as response:
        days = parse_calendar(response.read().decode("utf-8"))
    today = datetime.now(timezone.utc).date()
    if not today - timedelta(days=1) <= days[-1].date <= today:
        raise ValueError(f"GitHub returned an out-of-date calendar ending {days[-1].date}")
    return days


def face_colors(green):
    rgb = bytes.fromhex(green[1:])
    return (green,) + tuple(
        "#" + bytes(round(channel * shade) for channel in rgb).hex()
        for shade in (0.72, 0.87)
    )


def point(x, y):
    return f"{round(x, 2):g},{round(y, 2):g}"


def render_day(day, week, weekday, height):
    x = 26 + week * 14.5 + weekday * 7.6
    y = 201 - week * 0.82 + weekday * 6.4

    def corners(top):
        return (
            point(x, top),
            point(x + 13, top - 0.74),
            point(x + 19.8, top + 5.02),
            point(x + 6.8, top + 5.76),
        )

    title = f"<title>{day.date} · {day.count}</title>"
    a, b, c, d = corners(y - height)
    if day.level == 0:
        return f'<g>{title}<polygon fill="#21262d" points="{a} {b} {c} {d}"/></g>'

    ground_a, _, ground_c, ground_d = corners(y)
    faces = (f"{a} {b} {c} {d}", f"{d} {c} {ground_c} {ground_d}", f"{a} {d} {ground_d} {ground_a}")
    polygons = "".join(
        f'<polygon class="{face}" fill="{color}" points="{points}"/>'
        for face, color, points in zip(FACES, face_colors(DARK_GREENS[day.level - 1]), faces)
    )
    windows = "".join(
        '<path stroke="#aff5b4" stroke-width="1.5" stroke-dasharray="2 2" '
        f'd="M{point(x + 8.3, y + 5.5 - row)}l9,-0.5"/>'
        for row in range(7, int(height) - 1, 9)
    )
    return f'<g class="level-{day.level}">{title}{polygons}{windows}</g>'


def month_labels(days):
    labels = [(0, days[0].date.strftime("%b ’%y"))]
    final_week = (len(days) - 1) // 7
    for index, day in enumerate(days):
        week = index // 7
        if day.date.day == 1 and week - labels[-1][0] >= 7 and final_week - week >= 5:
            labels.append((week, day.date.strftime("%b")))
    left_labels = "\n".join(
        f'<text x="{82 + week * 14.5:g}" y="{263 - week * 0.82:.2f}" '
        f'font-size="13" fill="#8b949e">{label}</text>'
        for week, label in labels
    )
    return (
        f'{left_labels}\n<text x="854" y="{263 - final_week * 0.82:.2f}" '
        f'font-size="13" fill="#8b949e" text-anchor="end">{days[-1].date:%b ’%y}</text>'
    )


def render_svg(days):
    start, finish = days[0].date, days[-1].date
    total = sum(day.count for day in days)
    active = sum(day.count > 0 for day in days)
    # Keep the same scale for ordinary days while fitting unusually large peaks.
    scale = min(3.15, 100 / max(1, max(day.count for day in days)))
    cells = "\n".join(
        render_day(days[index], index // 7, weekday, days[index].count * scale)
        for weekday in range(7)
        for index in reversed(range(weekday, len(days), 7))
    )
    theme = "\n".join(
        f"    .level-{level} .{face} {{ fill: {color}; }}"
        for level, green in enumerate(LIGHT_GREENS, 1)
        for face, color in zip(FACES, face_colors(green))
    )
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="880" height="290" viewBox="0 0 880 290" role="img" aria-labelledby="title desc">
<!-- Generated by scripts/render_contributions.py. -->
<title id="title">My contributions</title>
<desc id="desc">From {start} through {finish}, GitHub recorded {total:,} contributions across {active:,} active days. Each building represents an active day, and its height is proportional to the count.</desc>
<style>
  @media (prefers-color-scheme: light) {{
    [fill="#0d1117"] {{ fill: #f6f8fa; }}
    [fill="#21262d"] {{ fill: #ebedf0; }}
    [fill="#8b949e"] {{ fill: #57606a; }}
    [fill="#c9d1d9"] {{ fill: #24292f; }}
    [fill="#f0f6fc"] {{ fill: #1f2328; }}
    [stroke="#aff5b4"] {{ stroke: #9be9a8; }}
{theme}
  }}
</style>
<rect width="880" height="290" rx="16" fill="#0d1117"/>
<g font-family="DejaVu Sans, sans-serif">
<text x="25" y="41" font-size="27" fill="#f0f6fc" font-weight="bold">My contributions</text>
<text x="26" y="67" font-size="16" fill="#c9d1d9">{total:,} contributions across {active:,} active days</text>
<text x="852" y="40" font-size="14" fill="#8b949e" text-anchor="end">{start:%b %Y} – {finish:%b %Y}</text>
<text x="852" y="64" font-size="13" fill="#8b949e" text-anchor="end">Taller buildings mean busier days</text>
{cells}
{month_labels(days)}
</g></svg>
"""


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("username", help="GitHub profile username")
    days = fetch_calendar(cli.parse_args().username)
    OUTPUT.write_text(render_svg(days), encoding="utf-8")
