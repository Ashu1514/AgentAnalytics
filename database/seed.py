from .db import dbConnection

cursor = dbConnection.cursor()

fileHashTable = """
CREATE TABLE FileHash(
    FilePath varchar(255) PRIMARY KEY, 
    Hash varchar(255) NOT NULL
)
"""

cursor.execute(fileHashTable)

dbConnection.commit()