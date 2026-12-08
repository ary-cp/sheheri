import os
from sqlalchemy import create_engine, text
from dotenv import load_dotenv

load_dotenv()

db_url = os.getenv("NEON_DB_URL") or os.getenv("SUPABASE_DB_URL")
if not db_url:
    print("NEON_DB_URL or SUPABASE_DB_URL not found in .env")
    exit(1)

engine = create_engine(db_url)

# Columns to add to 'users' table
users_cols = [
    ("github_sid", "VARCHAR(120)"),
    ("twitter_sid", "VARCHAR(120)"),
    ("is_admin", "BOOLEAN DEFAULT FALSE"),
]

with engine.connect() as conn:
    print("Checking 'users' table columns...")
    for col_name, col_type in users_cols:
        try:
            # Check if column exists
            res = conn.execute(text(f"SELECT column_name FROM information_schema.columns WHERE table_name='users' AND column_name='{col_name}'"))
            if not res.fetchone():
                print(f"Adding column {col_name}...")
                conn.execute(text(f"ALTER TABLE users ADD COLUMN {col_name} {col_type}"))
                conn.commit()
            else:
                print(f"Column {col_name} already exists.")
        except Exception as e:
            print(f"Error adding {col_name}: {e}")

    # Also check 'direct_messages' for 'encrypted_content'
    try:
        res = conn.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name='direct_messages' AND column_name='encrypted_content'"))
        if not res.fetchone():
            print("Adding column encrypted_content to direct_messages...")
            conn.execute(text("ALTER TABLE direct_messages ADD COLUMN encrypted_content TEXT"))
            conn.commit()
        else:
            print("Column encrypted_content already exists.")
    except Exception as e:
        print(f"Error checking direct_messages: {e}")

    print("Migration complete.")
