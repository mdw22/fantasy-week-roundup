"""Jinja2 + WeasyPrint: WeekReport -> styled PDF."""

from __future__ import annotations

import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader
from weasyprint import HTML

from .report_data import WeekReport

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"


def clean_team_name(name: str) -> str:
    """ESPN team names sometimes carry stray leading/trailing/doubled whitespace."""
    return re.sub(r"\s+", " ", name).strip()


def asset_exists(relative_path: str) -> bool:
    """Checks a template-relative asset path against disk — lets the template fall back to
    generated graphics (e.g. the wax seal) when an optional asset like the league logo hasn't
    been supplied yet, rather than silently rendering a broken image."""
    return bool(relative_path) and (TEMPLATE_DIR / relative_path).is_file()


ESPN_IMAGE = "https://a.espncdn.com/combiner/i?img={path}&w={w}&h={h}"


def player_image(position: str, pro_team: str, player_id: int | None, big: bool = False) -> str | None:
    """ESPN's image for a highlight: the player's headshot, or the NFL team logo for a defense.
    Resized by ESPN's image service so the PDF stays small (~30 KB each). None if there's no ID;
    if the fetch fails at render time WeasyPrint just leaves the spot empty."""
    if position == "D/ST":
        if not pro_team:
            return None
        size = 160 if big else 80
        return ESPN_IMAGE.format(path=f"/i/teamlogos/nfl/500/{pro_team.lower()}.png", w=size, h=size)
    if not player_id or player_id < 0:
        return None
    w, h = (240, 175) if big else (120, 88)
    return ESPN_IMAGE.format(path=f"/i/headshots/nfl/players/full/{player_id}.png", w=w, h=h)


def render_html(report: WeekReport, league_config: dict) -> str:
    env = Environment(loader=FileSystemLoader(TEMPLATE_DIR))
    env.filters["clean_team_name"] = clean_team_name
    env.globals["asset_exists"] = asset_exists
    env.globals["player_image"] = player_image
    template = env.get_template("report.html.jinja")
    return template.render(report=report, league=league_config)


def render_pdf(report: WeekReport, league_config: dict, output_path: str | Path) -> Path:
    html_str = render_html(report, league_config)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    HTML(string=html_str, base_url=str(TEMPLATE_DIR)).write_pdf(str(output_path))
    return output_path
