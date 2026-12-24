"""QB Help Score tab: how much help each QB gets, and how sure each rank is."""

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

# category: (label, rank column, value column, value format)
CATEGORIES = {
    "defense": ("Defense", "defense_rank", "points_allowed", "{:.1f} points allowed a game"),
    "protection": ("Protection", "protection_rank", "hit_rate", "hit or sacked on {:.1f}% of dropbacks"),
    "play_calls": ("Easy play calls", "play_calls_rank", "easy_call_rate", "{:.1f}% play action, screens and RPOs"),
    "receivers": ("Receivers after the catch", "receivers_rank", "yac_over_expected", "{:+.2f} yards vs expected per catch"),
    "run_game": ("Run game", "run_game_rank", "good_run_game_rate", "good run game on {:.1f}% of dropbacks"),
}


def ranks(values: np.ndarray) -> np.ndarray:
    """Rank 1 is the most help. Ties share the better rank, like RANK() in SQL. Works on the last axis."""
    return 1 + (values[..., :, None] < values[..., None, :]).sum(axis=-1)


def rank_ranges(games: pd.DataFrame, qb_ids: list, median_run_epa: float, draws: int = 1000, seed: int = 7) -> pd.DataFrame:
    """Resample each QB's games with replacement, rescore everyone, and return the middle 80% of ranks."""
    rng = np.random.default_rng(seed)
    help_values = np.empty((draws, len(CATEGORIES), len(qb_ids)))
    for i, qb_id in enumerate(qb_ids):
        g = games[games.qb_id == qb_id]
        n = len(g)
        started = g.points_allowed.notna().to_numpy(float)
        has_run = g.run_epa.notna().to_numpy(float) * g.dropbacks.to_numpy(float)
        good_run = (g.run_epa >= median_run_epa).to_numpy(float) * g.dropbacks.to_numpy(float)
        cols = np.column_stack([
            g.points_allowed.fillna(0), started, g.hits, g.dropbacks, g.easy_calls.fillna(0),
            g.charted_dropbacks, g.yac_over_expected, g.yac_catches, good_run, has_run,
        ]).astype(float)
        t = rng.multinomial(n, np.full(n, 1 / n), size=draws) @ cols
        ratio = lambda a, b: np.divide(t[:, a], t[:, b], out=np.zeros(draws), where=t[:, b] > 0)  # noqa: E731
        # Fewer points allowed and fewer hits mean more help, so those two are flipped.
        help_values[:, :, i] = np.column_stack([-ratio(0, 1), -ratio(2, 3), ratio(4, 5), ratio(6, 7), ratio(8, 9)])
    overall = ranks(-ranks(help_values).mean(axis=1))
    low, high = np.percentile(overall, [10, 90], axis=0)
    return pd.DataFrame({"qb_id": qb_ids, "rank_low": np.round(low).astype(int), "rank_high": np.round(high).astype(int)})


@st.cache_data(ttl=3600)
def cached_ranges(games, qb_ids, median_run_epa):
    return rank_ranges(games, qb_ids, median_run_epa)


def show(query, base_layout, blue, gray, ink):
    st.subheader("Which QB gets the most help?")
    try:
        scores = query("select * from marts.mart_qb_help")
        games = query("select * from marts.mart_qb_help_games")
    except Exception:
        # The tables appear after the first refresh that includes the QB models.
        st.info("The QB Help Score is not built yet. It appears after the next data refresh.")
        return

    numbers = [c for c in scores if c not in ("period", "qb_id", "qb", "teams")]
    scores[numbers] = scores[numbers].astype(float)
    games[["points_allowed", "run_epa", "easy_calls"]] = games[["points_allowed", "run_epa", "easy_calls"]].astype(float)

    st.info(
        "**This is not a best to worst QB ranking.** Getting help is not the same as needing it. "
        "A great QB can have a lot of help, and a QB with little help can still play well."
    )
    st.caption(
        "Each QB is ranked on five kinds of help: his defense, protection, play calls, receivers and run game. "
        "100 would be the most help in all five, 0 the least."
    )
    periods = scores.sort_values(["last_season", "first_season"], ascending=[False, True]).period.unique().tolist()
    period = st.selectbox("Seasons", periods, index=0)
    board = scores[scores.period == period]
    first, last = int(board.first_season.iloc[0]), int(board.last_season.iloc[0])
    ranges = cached_ranges(
        games[games.season.between(first, last)], board.qb_id.tolist(), float(board.median_run_epa.iloc[0])
    )
    board = board.merge(ranges, on="qb_id").sort_values(["help_rank", "qb"])

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=np.column_stack([board.rank_low, board.rank_high, np.full(len(board), np.nan)]).ravel(),
        y=np.repeat(board.qb.to_numpy(), 3),
        mode="lines", line=dict(color=gray, width=6), opacity=0.45, hoverinfo="skip", name="Likely range",
    ))
    fig.add_trace(go.Scatter(
        x=board.help_rank, y=board.qb, mode="markers", name="Rank",
        marker=dict(size=11, color=blue, line=dict(width=2, color="white")),
        customdata=board[["help_score", "rank_low", "rank_high", "teams"]],
        hovertemplate=(
            "<b>%{y}</b> (%{customdata[3]})<br>Rank %{x:.0f}, score %{customdata[0]:.0f}<br>"
            "Likely between %{customdata[1]} and %{customdata[2]}<extra></extra>"
        ),
    ))
    base_layout(fig, height=max(360, 23 * len(board) + 70), x_title="Rank (1 = most help)")
    fig.update_yaxes(autorange="reversed", type="category")
    fig.update_xaxes(range=[0, len(board) + 1])
    st.plotly_chart(fig, use_container_width=True)
    st.caption(
        "The bar is the middle 80% of each QB's rank when his games are resampled 1,000 times. "
        "When two bars overlap a lot, do not read much into the order."
    )

    pick = st.selectbox("Break down one QB", board.qb.tolist())
    row = board[board.qb == pick].iloc[0]
    st.markdown(f"**{pick}: rank {int(row.help_rank)} of {int(row.qbs)}**, likely between {row.rank_low} and {row.rank_high}")
    for col, (label, rank_col, value_col, text) in zip(st.columns(len(CATEGORIES)), CATEGORIES.values()):
        col.metric(label, f"#{int(row[rank_col])}")
        col.caption(text.format(row[value_col]))

    with st.expander("Table view"):
        names = {"help_rank": "Rank", "qb": "QB", "teams": "Teams", "help_score": "Score", "rank_low": "Likely best",
                 "rank_high": "Likely worst", "dropbacks": "Dropbacks",
                 **{rank_col: label for label, rank_col, _, _ in CATEGORIES.values()}}
        st.dataframe(board[list(names)].rename(columns=names), hide_index=True, use_container_width=True)

    with st.expander("How it works, and its limits"):
        st.markdown(
            """
| Help | How it is measured |
|---|---|
| Defense | Points allowed a game in his regular season games as the main QB, leaving out opponents' defensive and return touchdowns |
| Protection | How rarely he is hit or sacked |
| Easy play calls | Share of dropbacks with play action, a screen, or an RPO |
| Receivers after the catch | Yards his receivers gain beyond what is expected from where they caught the ball |
| Run game | Share of his dropbacks in games where the non-QB run game beat the league's middle game |

* All five count equally. That is a choice, not a finding.
* Protection and yards after the catch are partly the QB's own work: a quick release, mobility, a well placed ball.
* It does not measure how open receivers get, or how good they are before the catch.
* QBs need 700 dropbacks across three seasons, or 250 in one season (fewer early in a season).

Data: nflverse, and FTN Data via nflverse (CC BY-SA 4.0).
"""
        )
