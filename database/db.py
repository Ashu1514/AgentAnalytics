import sqlite3

from config import RAG_META_DB

# Absolute path: a relative "SaaSAnalytics.db" silently created a new empty DB
# whenever a script ran from a different working directory.
dbConnection = sqlite3.connect(RAG_META_DB, check_same_thread=False)
dbConnection.execute(
    "CREATE TABLE IF NOT EXISTS FileHash(FilePath varchar(255) PRIMARY KEY, Hash varchar(255) NOT NULL)"
)
dbConnection.commit()
