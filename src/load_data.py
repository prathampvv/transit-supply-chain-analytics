import pandas as pd
from pathlib import Path
from sqlalchemy import text
from database import get_engine

BASE_DIR = Path(__file__).resolve().parent.parent

FILE_PATH = BASE_DIR / "data" / "processed" / "cleaned_orders.csv"

engine = get_engine()


def validate_data():

    df = pd.read_csv(FILE_PATH)

    print("Dataset loaded successfully!")
    print("Total rows:", len(df))
    print("Total columns:", len(df.columns))

    print("\nColumn names:")
    print(df.columns.tolist())

    print("\nDuplicate orders:")
    print(df["order_id"].duplicated().sum())

    print("\nMissing critical values:")

    critical_columns = [
        "order_id",
        "customer_id",
        "seller_id",
        "seller_state",
        "customer_state",
        "total_order_value",
        "is_late"
    ]

    print(df[critical_columns].isnull().sum())

    if df["order_id"].duplicated().any():
        raise ValueError("Duplicate orders detected")

    if df[critical_columns].isnull().any().any():
        raise ValueError("Missing critical values detected")

    return df


def check_tables():

    query = text("""
        SELECT table_name
        FROM information_schema.tables
        WHERE table_schema = 'supply_chain'
        ORDER BY table_name
    """)

    with engine.connect() as connection:

        tables = connection.execute(query).scalars().all()

        print("\nAvailable PostgreSQL tables:")

        for table in tables:
            print(table)

        required_tables = {
            "dim_customer",
            "dim_seller",
            "dim_date",
            "dim_route",
            "fact_orders"
        }

        missing = required_tables - set(tables)

        if missing:
            raise ValueError(f"Missing tables: {missing}")

        print("\nAll required tables verified!")


if __name__ == "__main__":

    try:
        df = validate_data()
        check_tables()

        print("\nReady for ETL processing!")

    finally:
        engine.dispose()