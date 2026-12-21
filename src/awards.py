"""Regular Season Awards: one page in the report for the last week of the regular season.

Pure functions over espn_api-shaped objects (box scores, teams, draft picks), like stats.py, so
each award can be tested against small fixtures. report_data.py gathers the inputs; nothing here
fetches anything.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from statistics import pstdev

from .stats import BENCH_SLOTS, SeasonScorer, SeasonTeamRow, _ordinal, optimal_lineup_points

# Steal of the Draft and Biggest Bust compare where a player was drafted among his position with
# where he finished among it, so a quarterback's naturally bigger totals don't decide them.
# A steal has to have finished as a starter: this many per team at his position (14 teams: QB14,
# RB28, WR28, TE14). Kickers and defenses, which everyone takes late, are left out of both.
STARTERS_PER_TEAM = {"QB": 1, "RB": 2, "WR": 2, "TE": 1}
# Biggest Bust looks only at picks from the first this-many rounds.
BUST_MAX_ROUND = 3

@dataclass
class Award:
    title: str
    team_name: str | None  # the winning fantasy team (for a player award, his team); None = free agent
    value: str  # the headline number, already formatted
    detail: str = ""
    player_name: str | None = None  # set for player awards
    player_tag: str = ""  # "WR — CIN", for player awards


@dataclass
class AwardGroup:
    title: str
    awards: list[Award]


@dataclass
class DraftedPlayer:
    player_id: int
    team_name: str  # the team that drafted him
    round_num: int
    overall: int  # overall pick number, 1-based
    name: str
    position: str
    pro_team: str
    points: float  # season points through the report week, whoever had him (or nobody)


def _pts(x: float) -> str:
    return f"{x:,.2f} pts"


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def _record(w: int, l: int, t: int) -> str:
    return f"{w}-{l}" + (f"-{t}" if t else "")


# --- The standings --------------------------------------------------------------------------------

def regular_season_champion(rows: list[SeasonTeamRow]) -> Award | None:
    """Best record, ties broken on points for (the season table's own order)."""
    if not rows:
        return None
    best = rows[0]
    return Award(
        "Regular Season Champion", best.team_name, _record(best.wins, best.losses, best.ties),
        "Best record in the league",
    )


def points_champion(rows: list[SeasonTeamRow]) -> Award | None:
    if not rows:
        return None
    best = max(rows, key=lambda r: r.points_for)
    return Award(
        "Points Champion", best.team_name, _pts(best.points_for),
        f"{best.average:.2f} points a week",
    )


# --- Luck -----------------------------------------------------------------------------------------

def expected_wins(row: SeasonTeamRow) -> float:
    """Wins a team 'should' have from its all-play win rate: how often its weekly score beat the
    rest of the league, times the games it played."""
    games = row.all_play_wins + row.all_play_losses
    return row.weeks * row.all_play_wins / games if games else 0.0


def deserved_record(r: SeasonTeamRow) -> str:
    """The record a team's scoring earned, rounded to whole games: "4-9"."""
    wins = round(expected_wins(r))
    return f"{wins}-{r.weeks - wins}"


def luckiest_unluckiest(rows: list[SeasonTeamRow]) -> tuple[Award | None, Award | None]:
    """Actual wins minus all-play expected wins: the most above (luckiest) and most below
    (unluckiest). Either is None when no team is actually on that side of zero."""
    if not rows:
        return None, None

    def luck(r: SeasonTeamRow) -> float:
        return r.wins + 0.5 * r.ties - expected_wins(r)

    def build(title: str, r: SeasonTeamRow) -> Award:
        diff = luck(r)
        value = f"{diff:.1f} extra wins" if diff > 0 else f"{-diff:.1f} wins short"
        return Award(
            title, r.team_name, value,
            f"Went {_record(r.wins, r.losses, r.ties)}, but scored like a {deserved_record(r)} team",
        )

    lucky = max(rows, key=luck)
    unlucky = min(rows, key=luck)
    return (
        build("Luckiest Team", lucky) if luck(lucky) > 0 else None,
        build("Unluckiest Team", unlucky) if luck(unlucky) < 0 else None,
    )


def toughest_schedule(rows: list[SeasonTeamRow]) -> Award | None:
    if not rows:
        return None
    worst = max(rows, key=lambda r: r.points_against)
    return Award(
        "Toughest Schedule", worst.team_name, f"{_pts(worst.points_against)} against",
        "Opponents scored the most against them",
    )


# --- Single weeks & consistency --------------------------------------------------------------------

@dataclass
class _Game:
    week: int
    team_name: str
    score: float
    opponent: str
    opp_score: float


def _games(box_scores_by_week: dict[int, list]) -> list[_Game]:
    games = []
    for week in sorted(box_scores_by_week):
        for bs in box_scores_by_week[week]:
            games.append(_Game(week, bs.home_team.team_name, bs.home_score, bs.away_team.team_name, bs.away_score))
            games.append(_Game(week, bs.away_team.team_name, bs.away_score, bs.home_team.team_name, bs.home_score))
    return games


def _result(g: _Game) -> str:
    verb = "beat" if g.score > g.opp_score else ("lost to" if g.score < g.opp_score else "tied")
    return f"Week {g.week}, {verb} {g.opponent} {g.score:.2f}–{g.opp_score:.2f}"


def highest_lowest_week(box_scores_by_week: dict[int, list]) -> tuple[Award | None, Award | None]:
    games = _games(box_scores_by_week)
    if not games:
        return None, None
    hi = max(games, key=lambda g: g.score)
    lo = min(games, key=lambda g: g.score)
    return (
        Award("Highest Single-Week Score", hi.team_name, _pts(hi.score), _result(hi)),
        Award("Lowest Single-Week Score", lo.team_name, _pts(lo.score), _result(lo)),
    )


def consistency(box_scores_by_week: dict[int, list]) -> tuple[Award | None, Award | None]:
    """Lowest and highest spread (population standard deviation) of weekly scores."""
    by_team: dict[str, list[float]] = {}
    for g in _games(box_scores_by_week):
        by_team.setdefault(g.team_name, []).append(g.score)
    by_team = {name: scores for name, scores in by_team.items() if len(scores) >= 2}
    if not by_team:
        return None, None

    def build(title: str, name: str) -> Award:
        scores = by_team[name]
        return Award(
            title, name, f"{min(scores):.0f} to {max(scores):.0f}",
            "Scores stayed the steadiest week to week" if title == "Most Consistent"
            else "Scores swung up and down the most",
        )

    steady = min(by_team, key=lambda n: pstdev(by_team[n]))
    wild = max(by_team, key=lambda n: pstdev(by_team[n]))
    return build("Most Consistent", steady), build("Boom or Bust", wild)


# --- The draft & the wire --------------------------------------------------------------------------

def draft_totals(drafted: list[DraftedPlayer]) -> dict[str, float]:
    totals: dict[str, float] = {}
    for d in drafted:
        totals[d.team_name] = totals.get(d.team_name, 0.0) + d.points
    return totals


def best_worst_draft(drafted: list[DraftedPlayer]) -> tuple[Award | None, Award | None]:
    """Season points from each team's draft class, wherever those players ended up -- a team that
    drafted well and traded the haul away still drafted well."""
    totals = draft_totals(drafted)
    if len(totals) < 2:
        return None, None

    def build(title: str, team: str) -> Award:
        mine = sorted((d for d in drafted if d.team_name == team), key=lambda d: -d.points)
        top = mine[0]
        return Award(
            title, team, _pts(totals[team]),
            f"Their picks scored the {'most' if title == 'Best Draft' else 'least'}. Top pick: {top.name}",
        )

    best = max(totals, key=totals.get)
    worst = min(totals, key=totals.get)
    return build("Best Draft", best), build("Worst Draft", worst)


def positional_ranks(drafted: list[DraftedPlayer]) -> dict[int, tuple[int, int]]:
    """playerId -> (positional draft rank, positional finish rank), e.g. (33, 3) for the 33rd
    running back taken who has scored the 3rd most points among drafted running backs. Only the
    positions in STARTERS_PER_TEAM."""
    ranks = {}
    for pos in STARTERS_PER_TEAM:
        players = [d for d in drafted if d.position == pos]
        by_pick = sorted(players, key=lambda d: d.overall)
        by_points = sorted(players, key=lambda d: (-d.points, d.overall))
        finish = {d.player_id: i + 1 for i, d in enumerate(by_points)}
        for i, d in enumerate(by_pick):
            ranks[d.player_id] = (i + 1, finish[d.player_id])
    return ranks


def _draft_line(d: DraftedPlayer, drafted_rank: int, finish_rank: int) -> str:
    return f"{_ordinal(drafted_rank)} {d.position} drafted, finished {_ordinal(finish_rank)}"


def steal_of_the_draft(drafted: list[DraftedPlayer]) -> Award | None:
    """The biggest climb from draft slot to finish, as a ratio within the position (RB33 -> RB3 is
    11x), among players who finished as a starter at their position."""
    ranks = positional_ranks(drafted)
    team_count = len({d.team_name for d in drafted})
    candidates = [
        d for d in drafted
        if d.player_id in ranks and ranks[d.player_id][1] <= STARTERS_PER_TEAM[d.position] * team_count
    ]
    if not candidates:
        return None
    s = max(candidates, key=lambda d: (ranks[d.player_id][0] / ranks[d.player_id][1], d.points))
    drafted_rank, finish_rank = ranks[s.player_id]
    if drafted_rank <= finish_rank:
        return None  # nobody beat his draft slot
    return Award(
        "Steal of the Draft", s.team_name, _pts(s.points), _draft_line(s, drafted_rank, finish_rank),
        player_name=s.name, player_tag=f"{s.position} — {s.pro_team}",
    )


def biggest_bust(drafted: list[DraftedPlayer]) -> Award | None:
    """The biggest fall from draft slot to finish, as a ratio within the position (RB5 -> RB55 is
    11x), among picks from the first BUST_MAX_ROUND rounds."""
    ranks = positional_ranks(drafted)
    early = [d for d in drafted if d.round_num <= BUST_MAX_ROUND and d.player_id in ranks]
    if not early:
        return None
    b = max(early, key=lambda d: (ranks[d.player_id][1] / ranks[d.player_id][0], -d.points))
    drafted_rank, finish_rank = ranks[b.player_id]
    if finish_rank <= drafted_rank:
        return None
    return Award(
        "Biggest Bust", b.team_name, _pts(b.points), _draft_line(b, drafted_rank, finish_rank),
        player_name=b.name, player_tag=f"{b.position} — {b.pro_team}",
    )


def _starts(box_scores_by_week: dict[int, list]):
    """(team name, player) for every starter, every week."""
    for week in sorted(box_scores_by_week):
        for bs in box_scores_by_week[week]:
            for team, lineup in ((bs.home_team, bs.home_lineup), (bs.away_team, bs.away_lineup)):
                for p in lineup:
                    if p.lineupSlot not in BENCH_SLOTS:
                        yield team.team_name, p


def wire_awards(
    box_scores_by_week: dict[int, list], drafted_by: dict[int, str],
) -> tuple[Award | None, Award | None]:
    """Waiver Wire King: most starting points from players the team didn't draft (waivers, free
    agency, trades). Best Pickup: the single such player who scored the most for his new team.
    `drafted_by` maps playerId -> the team that drafted him."""
    team_totals: dict[str, float] = {}
    by_player: dict[tuple[str, int], list] = {}  # (team, playerId) -> [points, starts, player]
    for team_name, p in _starts(box_scores_by_week):
        if drafted_by.get(p.playerId) == team_name:
            continue
        team_totals[team_name] = team_totals.get(team_name, 0.0) + p.points
        entry = by_player.setdefault((team_name, p.playerId), [0.0, 0, p])
        entry[0] += p.points
        entry[1] += 1
        entry[2] = p
    if not team_totals:
        return None, None
    king = max(team_totals, key=team_totals.get)
    (pick_team, _), (pick_pts, _starts_count, pick_player) = max(by_player.items(), key=lambda kv: kv[1][0])
    return (
        Award(
            "Waiver Wire King", king, _pts(team_totals[king]),
            "Most points from players added after the draft",
        ),
        Award(
            "Best Pickup", pick_team, _pts(pick_pts),
            "Added after the draft",
            player_name=pick_player.name, player_tag=f"{pick_player.position} — {pick_player.proTeam}",
        ),
    )


# --- Management -----------------------------------------------------------------------------------

def lineup_awards(
    box_scores_by_week: dict[int, list], rows: list[SeasonTeamRow], slot_counts: dict[str, int],
) -> tuple[Award | None, Award | None]:
    """Best Lineup Setter: highest share of the best possible lineup's points actually started.
    Most Points Left on Bench: the season table's bench points lost."""
    actual: dict[str, float] = {}
    optimal: dict[str, float] = {}
    for week in sorted(box_scores_by_week):
        for bs in box_scores_by_week[week]:
            for team, score, lineup in (
                (bs.home_team, bs.home_score, bs.home_lineup), (bs.away_team, bs.away_score, bs.away_lineup),
            ):
                name = team.team_name
                actual[name] = actual.get(name, 0.0) + score
                optimal[name] = optimal.get(name, 0.0) + max(score, optimal_lineup_points(lineup, slot_counts))
    efficiency = {n: actual[n] / optimal[n] for n in actual if optimal[n] > 0}
    setter = None
    if efficiency:
        best = max(efficiency, key=efficiency.get)
        setter = Award(
            "Best Lineup Setter", best, f"{efficiency[best]:.0%}",
            "Got the most out of their best possible lineup",
        )
    bench = None
    if rows:
        r = max(rows, key=lambda r: r.bench_points_lost)
        bench = Award(
            "Most Points Left on Bench", r.team_name, _pts(r.bench_points_lost),
            "Most points left sitting on the bench",
        )
    return setter, bench


def most_active(teams: list) -> Award | None:
    """Most transactions: acquisitions plus trades, from ESPN's season counters."""
    if not teams:
        return None

    def moves(t) -> int:
        return (getattr(t, "acquisitions", 0) or 0) + (getattr(t, "trades", 0) or 0)

    t = max(teams, key=moves)
    if not moves(t):
        return None
    return Award(
        "Most Active Manager", t.team_name, f"{moves(t)} moves",
        f"{_count(t.acquisitions or 0, 'pickup')} and {_count(t.trades or 0, 'trade')}",
    )


def versus_preseason(teams: list) -> tuple[Award | None, Award | None]:
    """ESPN's preseason projected finish (from the draft) against the final regular-season seed:
    the biggest climb and the biggest fall. Either is None when nobody moved that way."""
    ranked = [t for t in teams if getattr(t, "draft_projected_rank", 0) and getattr(t, "standing", 0)]
    if not ranked:
        return None, None

    def climb(t) -> int:
        return t.draft_projected_rank - t.standing

    def build(title: str, t) -> Award:
        n = abs(climb(t))
        return Award(
            title, t.team_name, f"{'Up' if climb(t) > 0 else 'Down'} {n} {'spot' if n == 1 else 'spots'}",
            f"ESPN picked them {_ordinal(t.draft_projected_rank)}. They finished {_ordinal(t.standing)}.",
        )

    up = max(ranked, key=lambda t: (climb(t), -t.standing))
    down = min(ranked, key=lambda t: (climb(t), -t.standing))
    return (
        build("Beat the Experts", up) if climb(up) > 0 else None,
        build("Fell Short of the Hype", down) if climb(down) < 0 else None,
    )


# --- Players --------------------------------------------------------------------------------------

def season_mvp(top_scorers: list[SeasonScorer]) -> Award | None:
    if not top_scorers:
        return None
    m = top_scorers[0]
    return Award(
        "Regular Season MVP", m.team_name, _pts(m.points), "Most points as a starter",
        player_name=m.player_name, player_tag=f"{m.position} — {m.pro_team}",
    )


# --- All of it ------------------------------------------------------------------------------------

# --- Charts ---------------------------------------------------------------------------------------

@dataclass
class LuckRow:
    team_name: str
    record: str
    expected: float  # all-play expected wins
    deserved: str  # that, as a rounded record: "4-9"
    luck: float  # actual wins minus expected; positive = lucky
    pct: float  # |luck| as a percentage of the chart's half-width (0-100)


@dataclass
class RangeRow:
    team_name: str
    low: float
    average: float
    high: float
    # Positions on the chart's shared scale, as percentages of the track (0-100).
    low_pct: float
    average_pct: float
    high_pct: float


@dataclass
class SeasonCharts:
    luck: list[LuckRow]  # luckiest first
    luck_limit: float  # each half of the luck chart runs 0 to this many wins
    ranges: list[RangeRow]  # best average first
    range_ticks: list[tuple[float, float]]  # (points, percent across the track) for the axis


def _luck(r: SeasonTeamRow) -> float:
    return r.wins + 0.5 * r.ties - expected_wins(r)


def season_charts(rows: list[SeasonTeamRow], tick_step: float = 25.0) -> SeasonCharts | None:
    """The Luck Ledger (wins above or below all-play expectation, every team) and Floor & Ceiling
    (each team's lowest, average and highest weekly score on one shared scale)."""
    if not rows:
        return None
    biggest = max(abs(_luck(r)) for r in rows) or 1.0
    limit = math.ceil(biggest)  # whole wins, so the halves read 0..N
    luck = [
        LuckRow(
            r.team_name, _record(r.wins, r.losses, r.ties), expected_wins(r), deserved_record(r), _luck(r),
            100 * abs(_luck(r)) / limit,
        )
        for r in sorted(rows, key=lambda r: -_luck(r))
    ]
    lo = math.floor(min(r.low for r in rows) / tick_step) * tick_step
    hi = math.ceil(max(r.high for r in rows) / tick_step) * tick_step
    span = (hi - lo) or 1.0

    def pct(x: float) -> float:
        return 100 * (x - lo) / span

    ranges = [
        RangeRow(r.team_name, r.low, r.average, r.high, pct(r.low), pct(r.average), pct(r.high))
        for r in sorted(rows, key=lambda r: -r.average)
    ]
    ticks = []
    t = lo
    while t <= hi + 1e-9:
        ticks.append((t, pct(t)))
        t += tick_step
    return SeasonCharts(luck, limit, ranges, ticks)


# --- All of it ------------------------------------------------------------------------------------

@dataclass
class SeasonAwards:
    featured: list[Award]  # the headline trio shown as plaques: champion, points, MVP
    groups: list[AwardGroup]  # everything else, in table groups
    charts: SeasonCharts | None = None

    def all_awards(self) -> list[Award]:
        return self.featured + [a for g in self.groups for a in g.awards]


def regular_season_awards(
    box_scores_by_week: dict[int, list],
    season_table: list[SeasonTeamRow],
    teams: list,
    drafted: list[DraftedPlayer],
    top_scorers: list[SeasonScorer],
    slot_counts: dict[str, int],
) -> SeasonAwards:
    """Every award: the headline three as plaques, the rest grouped for the table, plus the chart
    data. Awards that can't be decided (no data, or no team on that side of the line) are left
    out, and so is a group left empty."""
    lucky, unlucky = luckiest_unluckiest(season_table)
    high, low = highest_lowest_week(box_scores_by_week)
    steady, wild = consistency(box_scores_by_week)
    best_draft, worst_draft = best_worst_draft(drafted)
    king, pickup = wire_awards(box_scores_by_week, {d.player_id: d.team_name for d in drafted})
    setter, bench = lineup_awards(box_scores_by_week, season_table, slot_counts)
    beat, fell = versus_preseason(teams)

    featured = [regular_season_champion(season_table), points_champion(season_table), season_mvp(top_scorers)]
    groups = [
        AwardGroup("Week to Week", [high, low, steady, wild]),
        AwardGroup("Luck & Fate", [lucky, unlucky, toughest_schedule(season_table)]),
        AwardGroup("The Draft", [
            best_draft, worst_draft, steal_of_the_draft(drafted), biggest_bust(drafted), beat, fell,
        ]),
        AwardGroup("The Front Office", [king, pickup, setter, bench, most_active(teams)]),
    ]
    kept = []
    for g in groups:
        awards = [a for a in g.awards if a is not None]
        if awards:
            kept.append(AwardGroup(g.title, awards))
    return SeasonAwards([a for a in featured if a is not None], kept, season_charts(season_table))


def drafted_players(draft: list, player_cards: list, through_week: int, team_count: int) -> list[DraftedPlayer]:
    """Join espn_api draft picks to player cards (espn_client.get_player_info), summing each
    player's points for weeks 1..through_week. Picks whose card didn't come back are skipped."""
    cards = {c.playerId: c for c in player_cards}
    out = []
    for pick in draft:
        card = cards.get(pick.playerId)
        if card is None:
            continue
        weekly = getattr(card, "stats", {}) or {}
        points = sum(
            (weekly.get(w) or {}).get("points") or 0.0 for w in range(1, through_week + 1)
        )
        out.append(DraftedPlayer(
            player_id=pick.playerId,
            team_name=pick.team.team_name,
            round_num=pick.round_num,
            overall=(pick.round_num - 1) * team_count + pick.round_pick,
            name=card.name,
            position=card.position,
            pro_team=card.proTeam,
            points=points,
        ))
    return out

