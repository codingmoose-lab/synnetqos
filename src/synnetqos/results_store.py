# Results as Parquet tables that DuckDB reads as one star schema.
#
# Fact tables: receivers (one row per user and receive path), users (one row per user),
# holes (one row per run of missing packets) and silences (delivery intervals of constant flows).
# Dimension table: scenarios. Every experiment writes its own files, and the views join them.

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

STORE = Path("results/nr_downlink")
ANALYSIS = Path("results/analysis")
QUERIES = Path("sql")
TABLES = ("scenarios", "users", "receivers", "holes", "silences")


def write_table(root: Path, name: str, table: pd.DataFrame) -> Path:
    # Write one table as compressed Parquet with a fixed column order.
    path = root / STORE / f"{name}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect()
    connection.register("source", table)
    connection.execute(f"COPY source TO '{path}' (FORMAT parquet, COMPRESSION zstd, ROW_GROUP_SIZE 100000)")
    connection.close()
    return path


def connect(root: Path) -> duckdb.DuckDBPyConnection:
    # Open an in-memory database with one view per table over all stored experiments.
    connection = duckdb.connect()
    for table in TABLES:
        files = sorted((root / STORE).glob(f"*_{table}.parquet"))
        if files:
            listing = ", ".join(f"'{path}'" for path in files)
            connection.execute(f"CREATE VIEW {table} AS SELECT * FROM read_parquet([{listing}], union_by_name = true)")
    return connection


def query(connection: duckdb.DuckDBPyConnection, root: Path, name: str, **values: object) -> pd.DataFrame:
    # Run sql/<name>.sql with named parameters and return the rows.
    text = (root / QUERIES / f"{name}.sql").read_text(encoding="utf-8")
    return connection.execute(text, values or None).df()


def analysis_text(table: pd.DataFrame) -> str:
    # CSV text of a comparison table.
    return table.to_csv(index=False, float_format="%.8g")


def write_analysis(root: Path, name: str, table: pd.DataFrame) -> Path:
    # Write one comparison table under results/analysis/.
    path = root / ANALYSIS / f"{name}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(analysis_text(table), encoding="utf-8")
    return path


def read_analysis(root: Path, name: str) -> pd.DataFrame:
    # Read one comparison table.
    return pd.read_csv(root / ANALYSIS / f"{name}.csv")
