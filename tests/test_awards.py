"""Unit tests for src/awards.py (Regular Season Awards) against espn_api-shaped fixtures."""

import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import awards, stats
from tests.test_stats import FakeBoxScore, FakePlayer, FakeTeam

SLOTS = {"QB": 1, "BE": 1}


def _row(name, w, l, apw, apl, pf=1000.0, pa=1000.0, bench=0.0, weeks=None):
    weeks = weeks if weeks is not None else w + l
    return stats.SeasonTeamRow(
        team_name=name, wins=w, losses=l, ties=0, all_play_wins=apw, all_play_losses=apl,
        points_for=pf, points_against=pa, average=pf / weeks, high=0.0, low=0.0,
        bench_points_lost=bench, last_week_max_points=0.0, beat_projection=0, weeks=weeks,
    )


def test_luck_is_actual_wins_minus_all_play_expected_wins():
    rows = [
        _row("Lucky", 8, 2, 30, 60),    # expected 10 * 30/90 = 3.3 -> +4.7
        _row("Unlucky", 2, 8, 70, 20),  # expected 7.8 -> -5.8
        _row("Fair", 5, 5, 45, 45),
    ]
    lucky, unlucky = awards.luckiest_unluckiest(rows)
    assert lucky.team_name == "Lucky" and lucky.value == "4.7 extra wins"
    assert lucky.detail == "Went 8-2, but scored like a 3-7 team"
    assert unlucky.team_name == "Unlucky" and unlucky.value == "5.8 wins short"


def test_luck_awards_are_dropped_when_nobody_is_on_that_side():
    rows = [_row("A", 5, 5, 45, 45), _row("B", 5, 5, 45, 45)]
    assert awards.luckiest_unluckiest(rows) == (None, None)


def _week(a, b, c=None, d=None, a_lineup=None, b_lineup=None):
    games = [FakeBoxScore(FakeTeam("A"), a, 0.0, FakeTeam("B"), b, 0.0, a_lineup, b_lineup)]
    if c is not None:
        games.append(FakeBoxScore(FakeTeam("C"), c, 0.0, FakeTeam("D"), d, 0.0))
    return games


def test_highest_and_lowest_single_week_name_the_week_and_result():
    weeks = {1: _week(150.0, 60.0, 100.0, 90.0), 2: _week(80.0, 120.0, 55.5, 110.0)}
    high, low = awards.highest_lowest_week(weeks)
    assert (high.team_name, high.value) == ("A", "150.00 pts")
    assert high.detail == "Week 1, beat B 150.00–60.00"
    assert (low.team_name, low.detail) == ("C", "Week 2, lost to D 55.50–110.00")


def test_consistency_picks_smallest_and_largest_spread():
    weeks = {1: _week(100.0, 50.0, 90.0, 120.0), 2: _week(102.0, 150.0, 95.0, 60.0)}
    steady, wild = awards.consistency(weeks)
    assert steady.team_name == "A" and steady.value == "100 to 102"
    assert wild.team_name == "B" and wild.value == "50 to 150"


def _drafted(pid, team, rnd, points, position="WR", name=None):
    return awards.DraftedPlayer(pid, team, rnd, (rnd - 1) * 4 + 1, name or f"P{pid}", position, "SF", points)


def test_draft_awards():
    # Two teams, so a steal has to finish within the top 4 RBs (2 per team) and 2 QBs.
    drafted = [
        _drafted(1, "A", 1, 250.0, position="RB"), _drafted(2, "A", 7, 230.0, position="RB", name="Sleeper"),
        _drafted(3, "B", 1, 20.0, position="RB", name="Dud"), _drafted(4, "B", 12, 190.0, position="K"),
        _drafted(5, "B", 2, 120.0, position="RB"), _drafted(6, "B", 3, 100.0, position="RB"),
        _drafted(7, "A", 15, 300.0, position="QB", name="Late QB"), _drafted(8, "B", 5, 310.0, position="QB"),
    ]
    best, worst = awards.best_worst_draft(drafted)
    assert (best.team_name, best.value) == ("A", "780.00 pts")
    assert best.detail == "Their picks scored the most. Top pick: Late QB"
    assert worst.team_name == "B"
    # Sleeper: RB5 taken, finished RB2 (2.5x). Late QB: QB2 taken, finished QB2 (1x), despite the
    # most points. The kicker never counts.
    steal = awards.steal_of_the_draft(drafted)
    assert (steal.player_name, steal.team_name) == ("Sleeper", "A")
    assert steal.detail == "5th RB drafted, finished 2nd"
    bust = awards.biggest_bust(drafted)  # RB2 taken, finished RB5
    assert (bust.player_name, bust.value) == ("Dud", "20.00 pts")
    assert bust.detail == "2nd RB drafted, finished 5th"


def test_steal_must_finish_as_a_starter_at_his_position():
    drafted = [_drafted(i, "AB"[i % 2], i, 200.0 - i, position="WR") for i in range(1, 6)]
    drafted.append(_drafted(9, "A", 16, 150.0, position="WR", name="Deep Cut"))  # WR6 -> WR6
    assert awards.steal_of_the_draft(drafted) is None  # nobody beat his draft slot


def test_drafted_players_sums_weeks_and_skips_missing_cards():
    team = FakeTeam("A")
    draft = [
        SimpleNamespace(playerId=1, team=team, round_num=2, round_pick=3),
        SimpleNamespace(playerId=2, team=team, round_num=1, round_pick=1),
    ]
    card = SimpleNamespace(
        playerId=1, name="Guy", position="RB", proTeam="DAL",
        stats={0: {"points": 999.0}, 1: {"points": 10.0}, 2: {"points": 5.5}, 3: {"points": 40.0}},
    )
    (d,) = awards.drafted_players(draft, [card], through_week=2, team_count=14)
    assert (d.name, d.points, d.overall) == ("Guy", 15.5, 17)  # season total (0) and week 3 ignored


def test_wire_awards_count_only_starters_the_team_did_not_draft():
    weeks = {
        1: _week(
            50.0, 40.0,
            a_lineup=[FakePlayer("Drafted", "QB", 30.0, "QB", player_id=1),
                      FakePlayer("Pickup", "RB", 20.0, "RB", player_id=2),
                      FakePlayer("Benched Pickup", "WR", 99.0, "BE", player_id=3)],
            b_lineup=[FakePlayer("Trade Return", "WR", 15.0, "WR", player_id=4)],
        ),
        2: _week(40.0, 30.0, a_lineup=[FakePlayer("Pickup", "RB", 12.0, "RB", player_id=2)]),
    }
    king, pickup = awards.wire_awards(weeks, {1: "A", 4: "A"})  # B traded for A's draftee
    assert (king.team_name, king.value) == ("A", "32.00 pts")
    assert (pickup.player_name, pickup.team_name, pickup.detail) == ("Pickup", "A", "Added after the draft")


def test_lineup_awards():
    weeks = {1: _week(
        20.0, 30.0,
        a_lineup=[FakePlayer("QB1", "QB", 20.0, "QB"), FakePlayer("QB2", "QB", 30.0, "BE")],
        b_lineup=[FakePlayer("QB3", "QB", 30.0, "QB")],
    )}
    rows = [_row("A", 0, 1, 0, 1, bench=10.0, weeks=1), _row("B", 1, 0, 1, 0, weeks=1)]
    setter, bench = awards.lineup_awards(weeks, rows, SLOTS)
    assert (setter.team_name, setter.value) == ("B", "100%")
    assert (bench.team_name, bench.value) == ("A", "10.00 pts")


def _team(name, projected, standing, acquisitions=0, trades=0):
    return SimpleNamespace(
        team_name=name, draft_projected_rank=projected, standing=standing,
        acquisitions=acquisitions, trades=trades,
    )


def test_versus_preseason_and_most_active():
    teams = [_team("Climber", 12, 2, 20, 1), _team("Faller", 1, 9), _team("Steady", 5, 5, 3, 3)]
    beat, fell = awards.versus_preseason(teams)
    assert (beat.team_name, beat.value) == ("Climber", "Up 10 spots")
    assert beat.detail == "ESPN picked them 12th. They finished 2nd."
    assert (fell.team_name, fell.value) == ("Faller", "Down 8 spots")
    active = awards.most_active(teams)
    assert (active.team_name, active.value, active.detail) == ("Climber", "21 moves", "20 pickups and 1 trade")


def test_regular_season_awards_features_the_headline_three_and_drops_empty_groups():
    weeks = {1: _week(110.0, 90.0, 100.0, 80.0)}
    rows = stats.season_team_table(weeks, SLOTS)
    sa = awards.regular_season_awards(weeks, rows, [], [], [], SLOTS)
    assert [a.title for a in sa.featured] == ["Regular Season Champion", "Points Champion"]  # no MVP data
    titles = {g.title: [a.title for a in g.awards] for g in sa.groups}
    assert "The Draft" not in titles  # no draft data -> group left out
    assert titles["Week to Week"][:2] == ["Highest Single-Week Score", "Lowest Single-Week Score"]
    assert all(g.awards for g in sa.groups)
    assert len(sa.all_awards()) == len(sa.featured) + sum(len(g.awards) for g in sa.groups)


def test_season_charts_luck_and_ranges_share_one_scale():
    rows = [
        _row("Lucky", 8, 2, 30, 60),    # +4.7
        _row("Unlucky", 2, 8, 70, 20),  # -5.8
    ]
    rows[0].low, rows[0].high, rows[1].low, rows[1].high = 60.0, 140.0, 90.0, 180.0
    ch = awards.season_charts(rows)
    assert [r.team_name for r in ch.luck] == ["Lucky", "Unlucky"]
    assert ch.luck_limit == 6
    assert abs(ch.luck[1].pct - 100 * (10 * 70 / 90 - 2) / 6) < 1e-9
    assert ch.range_ticks[0] == (50.0, 0.0) and ch.range_ticks[-1] == (200.0, 100.0)
    unlucky = next(r for r in ch.ranges if r.team_name == "Unlucky")
    assert (unlucky.low_pct, unlucky.high_pct) == (100 * 40 / 150, 100 * 130 / 150)
