"""CLI entry point: python -m src.main [--week N] [--draft-only] [--letter-file PATH] [--big | --standard]"""

from __future__ import annotations

import argparse
from pathlib import Path

import yaml
from dotenv import load_dotenv

from . import espn_client, narrative, render, report_data
from .progress import Step, progress
from .report_data import WeekReport

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = BASE_DIR / "config"
REPORTS_DIR = BASE_DIR / "reports"
DRAFTS_DIR = BASE_DIR / "drafts"
HISTORY_DIR = BASE_DIR / "data" / "history"

# Progress-bar stages, in run order. Weights are roughly each stage's seconds in a typical run
# (measured on the Weeks 13 and 14 runs), so the bar moves at an even pace.
DATA_STEPS = [
    Step("connect", "Connecting to ESPN", 5),
    Step("box_scores", "Loading box scores", 18),
    Step("nfl_data", "Downloading NFL stats", 3),
    Step("history", "Loading league history", 1),
    Step("extras", "Waivers & injuries", 40),  # ~80s on a regular week; skipped in the finale
    Step("preview", "Preview & awards", 3),
]


def run_steps(letter_file: str | Path | None, render_pdf: bool = True) -> list[Step]:
    letter = Step("letter", "Reading your letter" if letter_file else "Writing the letter with Claude",
                  0.5 if letter_file else 30)
    return DATA_STEPS + [letter] + ([Step("render", "Rendering the PDF", 5)] if render_pdf else [])


def is_big_report(league_config: dict, week: int, override: bool | None = None) -> bool:
    """Big Report mode for this week? An explicit --big / --standard (`override`) wins; otherwise
    weeks listed in league.yaml's `big_report_weeks` are Big and every other week is Standard."""
    if override is not None:
        return override
    return week in (league_config.get("big_report_weeks") or [])


def load_league_config() -> dict:
    path = CONFIG_DIR / "league.yaml"
    if not path.exists():
        path = CONFIG_DIR / "league.yaml.example"
    with open(path) as f:
        return yaml.safe_load(f)


def _connect_and_build_report(week: int | None, refresh_history: bool = False) -> tuple[WeekReport, dict]:
    load_dotenv(BASE_DIR / ".env")
    progress.begin("connect")
    league = espn_client.connect()
    league_config = load_league_config()
    report = report_data.build_week_report(
        league,
        week=week,
        power_rankings_override_path=CONFIG_DIR / "power_rankings_override.yaml",
        history_dir=HISTORY_DIR,
        refresh_history=refresh_history,
    )
    return report, league_config


def generate_letter_draft(week: int | None = None, refresh_history: bool = False) -> tuple[Path, int]:
    """Generate the Commissioner's Letter and write it to a plain-text draft file for manual
    editing, without touching the lore file, the nickname registry, or rendering a PDF. Pair with
    --letter-file once you're happy with the edits. Returns (draft_path, resolved_week).

    The draft file includes the trailing lore-note, nicknames and Bold Prediction sections (marked
    with narrative.LORE_NOTE_MARKER / NICKNAME_MARKER / BOLD_PREDICTION_MARKER) below the letter —
    they're there to review/edit too: the first two get folded into config/lore.md and
    config/nicknames.yaml for next week's continuity, and the prediction goes in the preview's
    highlights. --letter-file parses them back out, so leaving any in place (or editing it) works;
    deleting a section just means nothing gets recorded (or shown) there for the week."""
    report, league_config = _connect_and_build_report(week, refresh_history)
    progress.begin("letter")
    letter, lore_note, nicknames_text, bold_prediction = narrative.generate_commissioners_letter(
        report,
        theme=league_config["narrative_theme"],
        commissioner_name=league_config["commissioner_name"],
        lore_path=CONFIG_DIR / "lore.md",
        nicknames_path=CONFIG_DIR / "nicknames.yaml",
    )
    DRAFTS_DIR.mkdir(parents=True, exist_ok=True)
    draft_path = DRAFTS_DIR / f"week_{report.week}_{report.season_year}_letter.txt"
    draft_contents = letter
    if lore_note:
        draft_contents += f"\n\n{narrative.LORE_NOTE_MARKER}\n{lore_note}"
    if nicknames_text:
        draft_contents += f"\n\n{narrative.NICKNAME_MARKER}\n{nicknames_text}"
    if bold_prediction:
        draft_contents += f"\n\n{narrative.BOLD_PREDICTION_MARKER}\n{bold_prediction}"
    draft_path.write_text(draft_contents)
    return draft_path, report.week


def generate_report(
    week: int | None = None,
    letter_file: str | Path | None = None,
    refresh_history: bool = False,
    big_report: bool | None = None,
) -> Path:
    """`big_report` forces Big Report (True) or Standard Weekly (False) mode; None follows the
    `big_report_weeks` schedule in league.yaml."""
    report, league_config = _connect_and_build_report(week, refresh_history)
    report.big_report = is_big_report(league_config, report.week, big_report)

    progress.begin("letter")
    if letter_file:
        report.commissioners_letter, lore_note, nicknames_text, bold_prediction = narrative.split_response(
            Path(letter_file).read_text()
        )
    else:
        report.commissioners_letter, lore_note, nicknames_text, bold_prediction = narrative.generate_commissioners_letter(
            report,
            theme=league_config["narrative_theme"],
            commissioner_name=league_config["commissioner_name"],
            lore_path=CONFIG_DIR / "lore.md",
            nicknames_path=CONFIG_DIR / "nicknames.yaml",
        )
    if report.preview:
        report.preview.bold_prediction = narrative.bold_prediction_text(bold_prediction)

    factual_summary = narrative.summarize_matchups_for_lore(report)
    lore_summary = narrative.combine_lore_summary(factual_summary, lore_note)
    narrative.append_lore_entry(CONFIG_DIR / "lore.md", report.week, lore_summary)
    new_nicknames = narrative.parse_new_nicknames(nicknames_text)
    narrative.append_nicknames(CONFIG_DIR / "nicknames.yaml", new_nicknames, report.week)

    output_path = REPORTS_DIR / f"week_{report.week}_{report.season_year}.pdf"
    progress.begin("render")
    render.render_pdf(report, league_config, output_path)
    return output_path


def main():
    parser = argparse.ArgumentParser(description="Generate the weekly ESPN fantasy recap PDF.")
    parser.add_argument(
        "--week",
        type=int,
        default=None,
        help="Explicit week override (default: most recently completed week)",
    )
    parser.add_argument(
        "--draft-only",
        action="store_true",
        help="Write the Commissioner's Letter to a text file for editing and stop there "
        "(no lore update, no PDF)",
    )
    parser.add_argument(
        "--letter-file",
        type=str,
        default=None,
        help="Use this file's contents as the Commissioner's Letter instead of generating one "
        "(e.g. a draft from --draft-only that you've edited)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--big",
        dest="big_report",
        action="store_const",
        const=True,
        default=None,
        help="Render the Big Report (with the season and lifetime appendices) regardless of the "
        "big_report_weeks schedule in config/league.yaml",
    )
    mode.add_argument(
        "--standard",
        dest="big_report",
        action="store_const",
        const=False,
        help="Render the Standard Weekly report (no appendices) regardless of the schedule",
    )
    parser.add_argument(
        "--refresh-history",
        action="store_true",
        help="Re-download past seasons into data/history/ instead of using the cached copies",
    )
    args = parser.parse_args()

    progress.start(run_steps(args.letter_file, render_pdf=not args.draft_only))
    try:
        _run(args)
    finally:
        progress.stop()


def _run(args) -> None:
    if args.draft_only:
        draft_path, resolved_week = generate_letter_draft(week=args.week, refresh_history=args.refresh_history)
        progress.stop()
        print(f"Letter draft written to {draft_path}")
        mode_flag = {True: " --big", False: " --standard"}.get(args.big_report, "")
        print(
            f"Edit it, then run: python -m src.main --week {resolved_week} --letter-file {draft_path}{mode_flag}"
        )
        return

    output_path = generate_report(
        week=args.week,
        letter_file=args.letter_file,
        refresh_history=args.refresh_history,
        big_report=args.big_report,
    )
    progress.stop()
    print(f"Report written to {output_path}")


if __name__ == "__main__":
    main()
