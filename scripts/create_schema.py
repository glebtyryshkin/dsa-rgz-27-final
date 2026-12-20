from sqlalchemy import text

from app.db import engine
from app.models import Base


def main():
    with engine.begin() as conn:
        Base.metadata.create_all(conn)
        conn.execute(text("""
            CREATE OR REPLACE FUNCTION keep_seller_history() RETURNS trigger
            LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'Cannot change application history' USING ERRCODE = '23514';
            END; $$
        """))
        conn.execute(text("""
            CREATE OR REPLACE TRIGGER immutable_history
            BEFORE UPDATE OR DELETE OR TRUNCATE ON application_history
            FOR EACH STATEMENT EXECUTE FUNCTION keep_seller_history()
        """))


if __name__ == "__main__":
    main()
