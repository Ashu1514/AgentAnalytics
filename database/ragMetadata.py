from .db import dbConnection

cursor = dbConnection.cursor()

def saveHash(filePath, hash):
    try:
        cursor.execute("""
            insert or replace into FileHash(FilePath, Hash) VALUES(?, ?)
        """, (str(filePath), hash))
        dbConnection.commit()
    except Exception as e:
        print(f"Failed to save hash for {filePath}: {e}")

def deleteHash(filePath):
    try:
        cursor.execute("""delete from FileHash where FilePath=?""",(str(filePath),))
        dbConnection.commit()
    except Exception as e:
        print(f"Failed to delete hash for {filePath}: {e}")

def getHash(filePath):
    try:
        res = cursor.execute(
            "select Hash from FileHash where FilePath=?", (str(filePath),)
        ).fetchone()
        return res[0] if res else ''
    except Exception as e:
        print(f"Failed to get hash for {filePath}: {e}")
        return ''

def getAllFileFromFolder(folderPath):
    try:
        res = cursor.execute(
            "select FilePath, Hash from FileHash where FilePath LIKE ?", (f"{str(folderPath)}%",)
        ).fetchall()
        return {data[0]:data[1] for data in res} if len(res) else {}
    except Exception as e:
        print(f"Failed to get files from {folderPath}: {e}")
        return {}