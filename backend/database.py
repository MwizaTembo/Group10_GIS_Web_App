import os
import psycopg2
from dotenv import load_dotenv

load_dotenv() #read my values from my .emv file


#open a connection to my postgres
def get_connection():
    """Open a new connection to the PostgreSQL database."""


    return psycopg2.connect(
        host=os.getenv("DB_HOST", "localhost"),
        port=os.getenv("DB_PORT", "5432"),
        dbname=os.getenv("DB_NAME", "mangochi_schools"),
        user=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD"),
    )


#run my queries, return rows and close connection afterwards
def run_query(sql, params=None):
    """Run a SELECT query and return all the rows."""
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()
    finally:
        conn.close()