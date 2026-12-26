"""Put the company's platform, as it is now, in one DuckDB file. First use python manage.py setup or break.

python manage_duckdb.py
Then: faultline investigate --connector demo_connectors.mini_fedex_duckdb:MiniFedexDuckDbConnector
"""
from mini_fedex import duckdb_copy, settings


def main() -> None:
    with settings.connect() as conn:
        for day, pct, late, parcels in duckdb_copy.write(conn):
            print(f"  {day}  {pct}%  {late} of {parcels} late")
    print(f"Written to {duckdb_copy.file()}")


if __name__ == "__main__":
    main()
