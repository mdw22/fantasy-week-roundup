"""Unit tests for src/stats.py against lightweight fixtures that mimic espn_api's
Team/BoxScore/Player attribute shapes (see src/espn_client.py's probe notes),
without depending on espn_api itself or a live connection.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import nfl_supplemental, stats


class FakeTeam:
    def __init__(self, team_name, outcomes=None):
        self.team_name = team_name
        self.outcomes = outcomes or []


class FakePlayer:
    def __init__(
        self, name, position, points, lineup_slot, pro_team="NFL", player_id=None,
        projected_points=0.0, eligible_slots=None,
    ):
        self.playerId = player_id
        self.name = name
        self.position = position
        self.points = points
        self.lineupSlot = lineup_slot
        self.proTeam = pro_team
        self.projected_points = projected_points
        self.eligibleSlots = eligible_slots if eligible_slots is not None else [position, "BE", "IR"]


class FakeBoxScore:
    def __init__(
        self,
        home_team,
        home_score,
        home_projected,
        away_team,
        away_score,
        away_projected,
        home_lineup=None,
        away_lineup=None,
    ):
        self.home_team = home_team
        self.home_score = home_score
        self.home_projected = home_projected
        self.away_team = away_team
        self.away_score = away_score
        self.away_projected = away_projected
        self.home_lineup = home_lineup or []
        self.away_lineup = away_lineup or []


def make_box_scores():
    house_stark = FakeTeam("House Stark")
    house_lannister = FakeTeam("House Lannister")
    house_targaryen = FakeTeam("House Targaryen")
    house_greyjoy = FakeTeam("House Greyjoy")

    bs1 = FakeBoxScore(
        home_team=house_stark,
        home_score=120.5,
        home_projected=100.0,
        away_team=house_lannister,
        away_score=90.0,
        away_projected=110.0,
        home_lineup=[
            FakePlayer("Jon Snow", "QB", 30.0, "QB"),
            FakePlayer("Robb Stark", "RB", 15.0, "BE"),
        ],
        away_lineup=[
            FakePlayer("Tyrion Lannister", "WR", 25.0, "WR"),
        ],
    )
    bs2 = FakeBoxScore(
        home_team=house_targaryen,
        home_score=95.0,
        home_projected=105.0,
        away_team=house_greyjoy,
        away_score=94.0,
        away_projected=80.0,
        home_lineup=[
            FakePlayer("Daenerys Targaryen", "QB", 20.0, "QB"),
        ],
        away_lineup=[
            FakePlayer("Theon Greyjoy", "RB", 40.0, "RB"),
            FakePlayer("Yara Greyjoy", "TE", 5.0, "BE"),
        ],
    )
    return [bs1, bs2]


def test_team_scores():
    box_scores = make_box_scores()
    scores = stats.team_scores(box_scores)
    assert scores["House Stark"] == 120.5
    assert scores["House Greyjoy"] == 94.0


def test_best_worst_team():
    box_scores = make_box_scores()
    best, worst = stats.best_worst_team(box_scores)
    assert best.team_name == "House Stark"
    assert best.detail == "highest score this week"
    assert worst.team_name == "House Lannister"
    assert worst.detail == "lowest score this week"


def test_most_improved_biggest_dropoff():
    current = {"House Stark": 120.5, "House Lannister": 90.0}
    prior = {"House Stark": 80.0, "House Lannister": 130.0}
    improved, dropoff = stats.most_improved_biggest_dropoff(current, prior)
    assert improved.team_name == "House Stark"
    assert improved.detail == "point increase from last week"
    assert dropoff.team_name == "House Lannister"
    assert dropoff.detail == "point decrease from last week"


def test_most_improved_biggest_dropoff_no_prior_week():
    improved, dropoff = stats.most_improved_biggest_dropoff({"House Stark": 100.0}, {})
    assert improved is None
    assert dropoff is None


def test_closest_win_biggest_blowout():
    box_scores = make_box_scores()
    closest, blowout = stats.closest_win_biggest_blowout(box_scores)
    assert closest.team_name == "House Targaryen"
    assert closest.value == 1.0
    assert closest.detail == "margin of victory over House Greyjoy"
    assert blowout.team_name == "House Stark"
    assert blowout.value == 30.5
    assert blowout.detail == "margin of victory over House Lannister"


def test_streak_ending_at():
    outcomes = ["W", "W", "L", "W", "W", "W"]
    result, length = stats.streak_ending_at(outcomes, 6)
    assert result == "W"
    assert length == 3

    result, length = stats.streak_ending_at(outcomes, 3)
    assert result == "L"
    assert length == 1


def test_streak_ending_at_unplayed_week():
    result, length = stats.streak_ending_at(["W", "U", "U"], 2)
    assert result == ""
    assert length == 0


def test_longest_streaks():
    teams = [
        FakeTeam("House Stark", outcomes=["W", "W", "W"]),
        FakeTeam("House Lannister", outcomes=["L", "L", "L", "L"]),
        FakeTeam("House Targaryen", outcomes=["W", "L", "W"]),
    ]
    win_streak, loss_streak = stats.longest_streaks(teams, 4)
    assert win_streak.team_name == "House Stark"
    assert win_streak.value == 3
    assert win_streak.detail == "consecutive wins"
    assert win_streak.display == "3"  # a whole number, not "3.00"
    assert loss_streak.team_name == "House Lannister"
    assert loss_streak.value == 4
    assert loss_streak.detail == "consecutive losses"


def test_biggest_upset():
    box_scores = make_box_scores()
    upset = stats.biggest_upset(box_scores)
    # House Greyjoy was projected to lose by 25 but won by 1 -> upset.
    # House Lannister was favored by 10 but lost by 30.5 -> also an upset, bigger swing.
    assert upset.team_name == "House Stark"
    assert upset.detail == "beat House Lannister, who were expected to win"


def test_biggest_underachiever():
    box_scores = make_box_scores()
    underachiever = stats.biggest_underachiever(box_scores)
    assert underachiever.team_name == "House Lannister"
    assert underachiever.value == -20.0
    assert underachiever.detail == "points under what ESPN expected"


def test_individual_mvp():
    box_scores = make_box_scores()
    mvp = stats.individual_mvp(box_scores)
    assert mvp.player_name == "Theon Greyjoy"
    assert mvp.points == 40.0


def test_top_scorer_by_position():
    box_scores = make_box_scores()
    top = stats.top_scorer_by_position(box_scores)
    assert top["QB"].player_name == "Jon Snow"
    assert top["RB"].player_name == "Theon Greyjoy"
    assert "TE" not in top  # Yara Greyjoy was benched


def test_bench_mvp():
    box_scores = make_box_scores()
    bench = stats.bench_mvp(box_scores)
    assert bench.player_name == "Robb Stark"
    assert bench.points == 15.0


def _standout_performer_box_score():
    return FakeBoxScore(
        home_team=FakeTeam("House Stark"), home_score=0, home_projected=0,
        away_team=FakeTeam("House Lannister"), away_score=0, away_projected=0,
        home_lineup=[
            FakePlayer("Jon Snow", "QB", 30.0, "QB", projected_points=20.0),   # delta +10
            FakePlayer("Bran Stark", "TE", 50.0, "BE", projected_points=0.0),  # delta +50, but benched
        ],
        away_lineup=[
            FakePlayer("Tyrion Lannister", "WR", 8.0, "WR", projected_points=20.0),   # delta -12
            FakePlayer("Cersei Lannister", "TE", 10.0, "TE", projected_points=10.0),  # delta 0
        ],
    )


def test_matchup_standout_performers_picks_biggest_over_and_under_among_starters():
    over, under = stats.matchup_standout_performers(_standout_performer_box_score())
    assert over.player_name == "Jon Snow"
    assert over.team_name == "House Stark"
    assert over.projected_points == 20.0
    assert over.detail == "+10.0 vs. 20.0 projected"
    assert under.player_name == "Tyrion Lannister"
    assert under.team_name == "House Lannister"
    assert under.detail == "-12.0 vs. 20.0 projected"


def test_matchup_standout_performers_excludes_bench_even_with_the_biggest_delta():
    over, under = stats.matchup_standout_performers(_standout_performer_box_score())
    assert over.player_name != "Bran Stark"
    assert under.player_name != "Bran Stark"


def test_matchup_standout_performers_none_with_no_starters():
    bs = FakeBoxScore(
        home_team=FakeTeam("House Stark"), home_score=0, home_projected=0,
        away_team=FakeTeam("House Lannister"), away_score=0, away_projected=0,
        home_lineup=[FakePlayer("Bench Only", "QB", 10.0, "BE")],
        away_lineup=[],
    )
    over, under = stats.matchup_standout_performers(bs)
    assert over is None
    assert under is None


def _rookie_gamecock_box_scores():
    return [
        FakeBoxScore(
            home_team=FakeTeam("House Stark"), home_score=0, home_projected=0,
            away_team=FakeTeam("House Lannister"), away_score=0, away_projected=0,
            home_lineup=[
                FakePlayer("Vet Starter", "QB", 40.0, "QB", player_id=1),
                FakePlayer("Bench Rookie", "RB", 18.0, "BE", player_id=2),
            ],
            away_lineup=[
                FakePlayer("Starter Rookie", "WR", 12.0, "WR", player_id=3),
                FakePlayer("No Id Player", "TE", 50.0, "TE"),
            ],
        )
    ]


def _rookie(name, points, espn_id, position="WR", pro_team="MIA"):
    return nfl_supplemental.RookieCandidate(
        espn_id=espn_id, name=name, position=position, pro_team=pro_team, points=points
    )


def test_rookie_spotlight_picks_highest_league_wide_and_credits_rostering_team():
    # id 2 is a benched rookie on House Stark; id 3 a starter on House Lannister
    result = stats.rookie_spotlight(
        _rookie_gamecock_box_scores(), [_rookie("Bench Rookie", 18.0, 2), _rookie("Starter Rookie", 12.0, 3)]
    )
    assert result.player_name == "Bench Rookie"
    assert result.team_name == "House Stark"
    assert result.points == 18.0
    assert result.pro_team == "MIA" and result.position == "WR"


def test_rookie_spotlight_unrostered_rookie_can_win_and_has_no_team():
    result = stats.rookie_spotlight(
        _rookie_gamecock_box_scores(), [_rookie("Free Agent Rookie", 30.0, 999), _rookie("Bench Rookie", 18.0, 2)]
    )
    assert result.player_name == "Free Agent Rookie"
    assert result.team_name is None


def test_rookie_spotlight_none_without_candidates():
    assert stats.rookie_spotlight(_rookie_gamecock_box_scores(), []) is None


def _candidate(name, score, espn_id):
    return nfl_supplemental.GamecockCandidate(
        espn_id=espn_id, name=name, position="LB", pro_team="SEA", score=score, detail="13 tkl"
    )


def test_gamecock_of_the_week_credits_rostering_team_and_carries_detail():
    result = stats.gamecock_of_the_week(
        _rookie_gamecock_box_scores(), [_candidate("Low", 5.0, 1), _candidate("High", 13.0, 3)]
    )
    assert result.player_name == "High"
    assert result.team_name == "House Lannister"
    assert result.detail == "13 tkl"


def test_gamecock_of_the_week_unrostered_has_no_team():
    result = stats.gamecock_of_the_week(_rookie_gamecock_box_scores(), [_candidate("Free", 9.0, 777)])
    assert result.team_name is None


def test_gamecock_of_the_week_missing_espn_id_never_matches_id_less_roster_player():
    # "No Id Player" has playerId None on the roster; a candidate with espn_id None must not match it.
    result = stats.gamecock_of_the_week(_rookie_gamecock_box_scores(), [_candidate("Nobody", 9.0, None)])
    assert result.team_name is None


def test_gamecock_of_the_week_none_without_candidates():
    assert stats.gamecock_of_the_week(_rookie_gamecock_box_scores(), []) is None


def _injury(name, espn_id, description="Left the game in Q3 and did not return"):
    return nfl_supplemental.InjuryCandidate(
        espn_id=espn_id, name=name, position="RB", pro_team="MIA", description=description
    )


def test_notable_injuries_drops_unrostered_players():
    # id 1 (Vet Starter) and id 2 (Bench Rookie) are rostered; 999 is nobody in this league.
    result = stats.notable_injuries(
        _rookie_gamecock_box_scores(), [_injury("Vet Starter", 1), _injury("Nobody Here", 999)]
    )
    assert [n.player_name for n in result] == ["Vet Starter"]
    assert result[0].team_name == "House Stark"
    assert result[0].description == "Left the game in Q3 and did not return"


def test_notable_injuries_missing_espn_id_never_matches_id_less_roster_player():
    # "No Id Player" has playerId None on the roster; a candidate with espn_id None must not match it.
    result = stats.notable_injuries(_rookie_gamecock_box_scores(), [_injury("Nobody", None)])
    assert result == []


def test_notable_injuries_empty_without_candidates():
    assert stats.notable_injuries(_rookie_gamecock_box_scores(), []) == []


def _value_filter_box_scores():
    return [
        FakeBoxScore(
            home_team=FakeTeam("House Stark"), home_score=0, home_projected=0,
            away_team=FakeTeam("House Lannister"), away_score=0, away_projected=0,
            home_lineup=[
                FakePlayer("Low Value Starter", "WR", 4.0, "WR", player_id=1, projected_points=6.0),
                FakePlayer("High Value Bench", "RB", 0.0, "BE", player_id=2, projected_points=18.0),
            ],
            away_lineup=[
                FakePlayer("Low Value Bench", "TE", 0.0, "BE", player_id=3, projected_points=3.0),
                FakePlayer(
                    "Right At The Line", "RB", 0.0, "BE", player_id=4,
                    projected_points=stats.HIGH_VALUE_PROJECTED_POINTS,
                ),
            ],
        )
    ]


def test_notable_injuries_keeps_low_value_starter():
    result = stats.notable_injuries(_value_filter_box_scores(), [_injury("Low Value Starter", 1)])
    assert [n.player_name for n in result] == ["Low Value Starter"]


def test_notable_injuries_keeps_high_value_bench_player():
    result = stats.notable_injuries(_value_filter_box_scores(), [_injury("High Value Bench", 2)])
    assert [n.player_name for n in result] == ["High Value Bench"]


def test_notable_injuries_drops_low_value_bench_player():
    result = stats.notable_injuries(_value_filter_box_scores(), [_injury("Low Value Bench", 3)])
    assert result == []


def test_notable_injuries_high_value_threshold_is_inclusive():
    result = stats.notable_injuries(_value_filter_box_scores(), [_injury("Right At The Line", 4)])
    assert [n.player_name for n in result] == ["Right At The Line"]


def test_score_bars_sorted_descending_with_winner_flags_and_relative_width():
    bars = stats.score_bars(make_box_scores())
    assert [b.score for b in bars] == sorted((b.score for b in bars), reverse=True)
    assert bars[0].pct == 100.0
    by_name = {b.team_name: b for b in bars}
    assert by_name["House Stark"].won and not by_name["House Lannister"].won  # 120.5 vs 90.0
    assert by_name["House Targaryen"].won and not by_name["House Greyjoy"].won  # 95.0 vs 94.0
    assert abs(by_name["House Lannister"].pct - 90.0 / 120.5 * 100) < 1e-9


def test_score_bars_tie_goes_to_home_team_and_handles_empty():
    tie = FakeBoxScore(FakeTeam("H"), 100.0, 0, FakeTeam("A"), 100.0, 0)
    bars = {b.team_name: b for b in stats.score_bars([tie])}
    assert bars["H"].won and not bars["A"].won
    assert stats.score_bars([]) == []


def _four_team_week(m1, m2):
    (a, a_pts, b, b_pts), (c, c_pts, d, d_pts) = m1, m2
    return [
        FakeBoxScore(FakeTeam(a), a_pts, 0, FakeTeam(b), b_pts, 0),
        FakeBoxScore(FakeTeam(c), c_pts, 0, FakeTeam(d), d_pts, 0),
    ]


def test_luckiest_win_and_unluckiest_loss():
    # T1 (80) beat T2 (70) but only beat one team all-play; T3 (120) lost to T4 (130) yet beat two.
    lucky, unlucky = stats.luckiest_win_unluckiest_loss(
        _four_team_week(("T1", 80.0, "T2", 70.0), ("T3", 120.0, "T4", 130.0))
    )
    assert lucky.team_name == "T1" and lucky.display == "Would have beaten 1 team" and lucky.value == 1.0
    assert lucky.detail == "won with the 3rd-best score of 4"
    assert unlucky.team_name == "T3" and unlucky.display == "Would have beaten 2 teams"
    assert unlucky.detail == "lost with the 2nd-best score of 4"


def test_luck_rows_are_omitted_when_the_claim_would_be_false():
    # Every winner is also a top-half scorer, every loser a bottom-half scorer: nobody was lucky.
    lucky, unlucky = stats.luckiest_win_unluckiest_loss(
        _four_team_week(("T1", 100.0, "T2", 10.0), ("T3", 90.0, "T4", 20.0))
    )
    assert lucky is None and unlucky is None


def test_ordinal_handles_teens_and_twenties():
    assert [stats._ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 14, 21, 22, 23)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "14th", "21st", "22nd", "23rd",
    ]


def _week(home, away, home_lineup, away_lineup):
    return [FakeBoxScore(FakeTeam(home), 0, 0, FakeTeam(away), 0, 0, home_lineup, away_lineup)]


def test_season_top_scorers_sums_starters_across_weeks_and_ignores_bench():
    by_week = {
        1: _week("A", "B",
                 [FakePlayer("Star", "WR", 20.0, "WR", "SF", player_id=1), FakePlayer("Benchie", "RB", 50.0, "BE", "DAL", player_id=2)],
                 [FakePlayer("Other", "QB", 25.0, "QB", "BUF", player_id=3)]),
        2: _week("A", "B",
                 [FakePlayer("Star", "WR", 18.0, "WR", "SF", player_id=1), FakePlayer("Benchie", "RB", 40.0, "BE", "DAL", player_id=2)],
                 [FakePlayer("Other", "QB", 10.0, "QB", "BUF", player_id=3)]),
    }
    top = stats.season_top_scorers(by_week, limit=3)
    assert [(s.player_name, s.points) for s in top] == [("Star", 38.0), ("Other", 35.0)]  # bench points never count
    assert top[0].team_name == "A" and top[0].pro_team == "SF" and top[0].position == "WR"


def test_season_top_scorers_follows_a_player_who_changed_teams():
    by_week = {
        1: _week("A", "B", [FakePlayer("Traded", "RB", 10.0, "RB", "NYJ", player_id=9)], []),
        2: _week("C", "D", [FakePlayer("Traded", "RB", 12.0, "RB", "NYJ", player_id=9)], []),
    }
    top = stats.season_top_scorers(by_week)
    assert top[0].points == 22.0 and top[0].team_name == "C"  # one running total, latest team credited


def test_season_top_scorers_limit_and_empty():
    assert stats.season_top_scorers({}) == []
    by_week = {1: _week("A", "B", [FakePlayer(f"P{i}", "WR", float(i), "WR", player_id=i) for i in range(1, 8)], [])}
    assert [s.player_name for s in stats.season_top_scorers(by_week, limit=3)] == ["P7", "P6", "P5"]


FLEX = ["RB/WR/TE"]
SLOTS = {"QB": 1, "RB": 1, "WR": 1, "RB/WR/TE": 1, "BE": 5, "IR": 1}


def test_optimal_lineup_fills_positions_then_flex_with_best_leftover():
    players = [
        FakePlayer("QB1", "QB", 20.0, "QB"),
        FakePlayer("RB1", "RB", 15.0, "RB", eligible_slots=["RB"] + FLEX),
        FakePlayer("RB2", "RB", 12.0, "BE", eligible_slots=["RB"] + FLEX),
        FakePlayer("WR1", "WR", 5.0, "WR", eligible_slots=["WR"] + FLEX),
        FakePlayer("WR2", "WR", 9.0, "BE", eligible_slots=["WR"] + FLEX),
    ]
    # QB 20 + RB 15 + WR 9 + flex RB2 12 = 56; WR1 (5) sits.
    assert stats.optimal_lineup_points(players, SLOTS) == 56.0


def test_optimal_lineup_skips_a_slot_nobody_can_fill():
    assert stats.optimal_lineup_points([FakePlayer("QB1", "QB", 20.0, "QB")], SLOTS) == 20.0


def _season_week(home_pts, away_pts, home_proj=100.0, away_proj=100.0, third=None):
    games = [
        FakeBoxScore(
            FakeTeam("A"), home_pts, home_proj, FakeTeam("B"), away_pts, away_proj,
            home_lineup=[FakePlayer("a", "QB", home_pts, "QB"), FakePlayer("a-bench", "QB", 30.0, "BE")],
            away_lineup=[FakePlayer("b", "QB", away_pts, "QB")],
        )
    ]
    if third:
        games.append(FakeBoxScore(
            FakeTeam("C"), third[0], 100.0, FakeTeam("D"), third[1], 100.0,
            home_lineup=[FakePlayer("c", "QB", third[0], "QB")],
            away_lineup=[FakePlayer("d", "QB", third[1], "QB")],
        ))
    return games


def test_season_team_table_records_all_play_and_bench_points():
    weeks = {
        1: _season_week(110.0, 90.0, home_proj=100.0, third=(80.0, 120.0)),
        2: _season_week(70.0, 100.0, home_proj=95.0, third=(60.0, 50.0)),
    }
    rows = {r.team_name: r for r in stats.season_team_table(weeks, {"QB": 1, "BE": 1})}
    a = rows["A"]
    assert (a.wins, a.losses, a.ties) == (1, 1, 0)
    # Week 1: 110 beats 90 and 80, loses to 120 -> 2-1. Week 2: 70 beats 60 and 50, loses to 100 -> 2-1.
    assert (a.all_play_wins, a.all_play_losses) == (4, 2)
    assert a.points_for == 180.0 and a.points_against == 190.0
    assert a.high == 110.0 and a.low == 70.0 and a.average == 90.0
    assert a.bench_points_lost == 0.0  # the 30-point bench QB never outscored the starter (110, 70)
    assert a.beat_projection == 1  # 110 > 100 in week 1; 70 < 95 in week 2
    assert a.weeks == 2


def test_season_team_table_counts_points_left_on_bench():
    weeks = {1: _season_week(20.0, 10.0)}  # starter 20, bench QB 30 -> 10 points left
    rows = {r.team_name: r for r in stats.season_team_table(weeks, {"QB": 1, "BE": 1})}
    assert rows["A"].bench_points_lost == 10.0
    assert rows["A"].last_week_max_points == 30.0  # the 30-point bench QB, not the 20 started
    assert rows["B"].bench_points_lost == 0.0


def test_season_team_table_sorts_best_record_first():
    weeks = {1: _season_week(110.0, 90.0, third=(80.0, 120.0))}
    order = [r.team_name for r in stats.season_team_table(weeks, {"QB": 1})]
    assert order[:2] == ["D", "A"]  # both 1-0; D has more points


def test_season_team_table_keeps_weekly_scores_and_heat_levels():
    weeks = {
        1: _season_week(110.0, 90.0, third=(80.0, 120.0)),
        2: _season_week(70.0, 100.0, third=(60.0, 150.0)),
    }
    rows = {r.team_name: r for r in stats.season_team_table(weeks, {"QB": 1})}
    assert rows["A"].weekly_scores == [110.0, 70.0]
    assert rows["D"].weekly_levels[1] == 4  # 150, the league's best week, is the darkest shade
    assert min(level for r in rows.values() for level in r.weekly_levels) == 0
