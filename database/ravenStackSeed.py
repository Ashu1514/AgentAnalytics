from contextlib import closing
from pathlib import Path
import sqlite3

import kagglehub
import pandas as pd

HANDLE = "rivalytics/saas-subscription-and-churn-analytics-dataset"

# database/ravenStackSeed.py -> project root -> RavenStack.db
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "RavenStack.db"

READERS = {
    ".csv": pd.read_csv,
    ".json": pd.read_json,
    ".parquet": pd.read_parquet,
    ".xlsx": pd.read_excel,
}
SQLITE_EXTS = {".db", ".sqlite", ".sqlite3"}


def to_table_name(path: Path) -> str:
    return path.stem.lower().replace("-", "_").replace(" ", "_")


def copy_sqlite_file(src: Path, dest: sqlite3.Connection) -> None:
    with closing(sqlite3.connect(src)) as src_conn:
        tables = pd.read_sql(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'",
            src_conn,
        )["name"]
        for table in tables:
            df = pd.read_sql(f'SELECT * FROM "{table}"', src_conn)
            df.to_sql(table, dest, if_exists="replace", index=False)
            print(f"  {src.name} -> {table}: {len(df)} rows")


def main() -> None:
    dataset_dir = Path(kagglehub.dataset_download(HANDLE))
    print(f"Dataset downloaded to: {dataset_dir}")

    files = sorted(p for p in dataset_dir.rglob("*") if p.is_file())
    print("Files found:", [f.name for f in files])

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    with closing(sqlite3.connect(DB_PATH)) as conn:
        for f in files:
            ext = f.suffix.lower()
            try:
                if ext in SQLITE_EXTS:
                    copy_sqlite_file(f, conn)
                elif ext in READERS:
                    df = READERS[ext](f)
                    table = to_table_name(f)
                    df.to_sql(table, conn, if_exists="replace", index=False)
                    print(f"  {f.name} -> {table}: {len(df)} rows")
                else:
                    print(f"  skipped {f.name} (unsupported type)")
            except Exception as e:
                print(f"  FAILED {f.name}: {e}")
        conn.commit()

    print(f"\nDone. SQLite DB at: {DB_PATH}")


if __name__ == "__main__":
    main()