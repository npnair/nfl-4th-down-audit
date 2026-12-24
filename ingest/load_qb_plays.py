"""Load the plays behind the QB Help Score into raw.qb_plays.

One row per play from nflverse play by play, with the FTN charting flags (play action, screen, RPO)
attached. It is a separate table from raw.pbp because FTN charting only starts in 2022 and the 4th down
models do not need these columns. Seasons are replaced as a unit, the same way load_pbp.py does it.

Usage:
    python ingest/load_qb_plays.py --current      # refresh the current season, plus any season not loaded yet
    python ingest/load_qb_plays.py --start 2022   # reload every season from this year

The warehouse and credentials work the same way as in load_pbp.py.
FTN charting is CC BY-SA 4.0. Credit "FTN Data via nflverse" wherever the results appear.
"""

import argparse
import io
import os
import time

import nflreadpy as nfl
import polars as pl
from load_pbp import POLARS_TYPES, WRITERS

FIRST_SEASON = 2022  # first season with FTN charting
TABLE = "qb_plays"

PBP_COLUMNS = {
    "game_id": "text",
    "play_id": "integer",
    "season": "integer",
    "week": "integer",
    "season_type": "text",
    "home_team": "text",
    "away_team": "text",
    "home_score": "integer",
    "away_score": "integer",
    "posteam": "text",
    "play_type": "text",
    "qb_dropback": "integer",
    "rush_attempt": "integer",
    "two_point_attempt": "integer",
    "epa": "double precision",
    "qb_epa": "double precision",
    "qb_hit": "integer",
    "sack": "integer",
    "complete_pass": "integer",
    "yards_after_catch": "double precision",
    "xyac_mean_yardage": "double precision",
    "passing_yards": "double precision",
    "passer_player_id": "text",
    "passer_player_name": "text",
    "rusher_player_id": "text",
    "rusher_player_name": "text",
    "touchdown": "integer",
    "td_team": "text",
}
FTN_COLUMNS = {"is_play_action": "integer", "is_screen_pass": "integer", "is_rpo": "integer"}
COLUMNS = PBP_COLUMNS | FTN_COLUMNS


def fetch_season(season: int) -> pl.DataFrame:
    plays = nfl.load_pbp([season]).select(list(PBP_COLUMNS)).with_columns(
        [pl.col(c).cast(POLARS_TYPES[t], strict=False) for c, t in PBP_COLUMNS.items()]
    )
    charting = nfl.load_ftn_charting([season]).select(
        pl.col("nflverse_game_id").alias("game_id"),
        pl.col("nflverse_play_id").cast(pl.Int64).alias("play_id"),
        *[pl.col(c).cast(pl.Int64) for c in FTN_COLUMNS],
    )
    # Uncharted plays keep nulls, so a gap in the charting shows up in the dbt tests.
    return plays.join(charting, on=["game_id", "play_id"], how="left", validate="1:1").select(list(COLUMNS))


def ensure_table(writer, warehouse: str):
    if warehouse == "bigquery":
        dataset = writer.bq.Dataset(writer.dataset)
        dataset.location = writer.location
        writer.client.create_dataset(dataset, exists_ok=True)
        writer._partitioned_table(TABLE, [writer.bq.SchemaField(c, writer.BQ_TYPES[t]) for c, t in COLUMNS.items()])
        return
    cols = ", ".join(f'"{name}" {sqltype}' for name, sqltype in COLUMNS.items())
    with writer.conn.cursor() as cur:
        cur.execute("create schema if not exists raw;")
        cur.execute(f"create table if not exists raw.{TABLE} ({cols});")
        cur.execute(f"create index if not exists {TABLE}_season_idx on raw.{TABLE} (season);")
    writer.conn.commit()


def loaded_seasons(writer, warehouse: str) -> set[int]:
    if warehouse == "bigquery":
        # Partition names come from table metadata, so this check is free.
        return {int(p) for p in writer.client.list_partitions(f"{writer.dataset}.{TABLE}") if p.isdigit()}
    with writer.conn.cursor() as cur:
        cur.execute(f"select distinct season from raw.{TABLE};")
        return {row[0] for row in cur.fetchall()}


def replace_season(writer, warehouse: str, season: int, df: pl.DataFrame):
    if warehouse == "bigquery":
        writer._replace_partition(TABLE, season, df)
        return
    buf = io.StringIO()
    df.write_csv(buf, null_value="")
    buf.seek(0)
    col_list = ", ".join(f'"{c}"' for c in COLUMNS)
    with writer.conn.cursor() as cur:
        cur.execute(f"delete from raw.{TABLE} where season = %s;", (season,))
        cur.copy_expert(f"copy raw.{TABLE} ({col_list}) from stdin with (format csv, header true, null '')", buf)
    writer.conn.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--current", action="store_true", help="load the current season and any missing season")
    group.add_argument("--start", type=int, help="first season to reload (2022 or later)")
    parser.add_argument("--warehouse", choices=sorted(WRITERS), default=os.environ.get("WAREHOUSE") or "postgres")
    args = parser.parse_args()

    current = nfl.get_current_season()
    writer = WRITERS[args.warehouse]()
    ensure_table(writer, args.warehouse)
    if args.current:
        done = loaded_seasons(writer, args.warehouse)
        seasons = [s for s in range(FIRST_SEASON, current + 1) if s == current or s not in done]
    else:
        seasons = list(range(max(args.start, FIRST_SEASON), current + 1))

    for season in seasons:
        t0 = time.time()
        df = fetch_season(season)
        replace_season(writer, args.warehouse, season, df)
        print(f"{season}: {df.height:,} plays loaded into {args.warehouse} raw.{TABLE} in {time.time() - t0:.1f}s")
    writer.close()


if __name__ == "__main__":
    main()
