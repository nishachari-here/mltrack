from modeltrace.db import init_db

def initialize_database():
    init_db()
    print("Database tables initialized.")

if __name__ == "__main__":
    initialize_database()