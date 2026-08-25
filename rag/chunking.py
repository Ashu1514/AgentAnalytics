from dotenv import load_dotenv
from pathlib import Path
from langchain_community.document_loaders import TextLoader
from langchain_openai import OpenAIEmbeddings
from langchain_qdrant import QdrantVectorStore
from qdrant_client import QdrantClient
from qdrant_client.models import Filter, FieldCondition, MatchValue
import hashlib
from database.ragMetadata import saveHash, getHash, getAllFileFromFolder, deleteHash
import frontmatter

load_dotenv()

embedding_model = OpenAIEmbeddings(
    model="text-embedding-3-large"
)

def markdownLoader(folder):

    changedFiles, changedFileHashDict = filterChangedFiles(folder)

    allDocuments = []

    for path in changedFiles:
        mdLoaded = TextLoader(
                file_path=path, 
                autodetect_encoding=True,
            )
        
        mdDocuments = mdLoaded.load()

        for doc in mdDocuments:
            post = frontmatter.loads(doc.page_content)
            global_metadata = post.metadata
            global_metadata.update({"fileHash": changedFileHashDict.get(path)["new"]})
            doc.metadata.update(global_metadata)
            doc.page_content = post.content
            allDocuments.append(doc)

    return allDocuments, changedFileHashDict

def filterChangedFiles(folder):
    pathlist = (Path(__file__).parent/f'../knowledge_base/{folder}/').resolve().rglob('*.md')
    changedFiles = []
    changedFileHashDict = {}

    for path in pathlist:
        with open(path, "rb") as f:
            digest = hashlib.file_digest(f, "sha256")
        newHash = digest.hexdigest()
        oldHash = getHash(filePath=path)
        if newHash != oldHash:
            changedFiles.append(path)
            changedFileHashDict[path] = {"new": newHash, "old": oldHash}

    return changedFiles, changedFileHashDict

def filterDeletedFiles(folder):
    folderPath = (Path(__file__).parent/f'../knowledge_base/{folder}').resolve()
    allFilesAndHashes = getAllFileFromFolder(folderPath=folderPath)
    currentFiles = {str(p) for p in folderPath.rglob('*.md')}
    deletedFilePaths = {}
    
    for filePath, hash in allFilesAndHashes.items():
        if filePath not in currentFiles:
            deletedFilePaths[filePath] = hash

    return deletedFilePaths


def storeIntoVector(folder):
    allDocuments, changedFileHashDict = markdownLoader(folder)
    if not allDocuments:
        print("No changes detected, skipping.")
        return
    QdrantVectorStore.from_documents(
        documents=allDocuments,
        embedding=embedding_model,
        url="http://localhost:6333",
        collection_name="saas_knowledge_base",
    )
    for filePath in changedFileHashDict:
        newHash = changedFileHashDict.get(filePath)["new"]
        oldHash = changedFileHashDict.get(filePath)["old"]
        saveHash(filePath=filePath, hash=newHash)
        if oldHash:
            deleteVectorsByFileHash(fileHash=oldHash)

    deletedFileHashDict = filterDeletedFiles(folder)
    for filePath, hash in deletedFileHashDict.items():
        deleteHash(filePath=filePath)
        deleteVectorsByFileHash(fileHash=hash)

def deleteVectorsByFileHash(fileHash):
    client = QdrantClient(url="http://localhost:6333")
    client.delete(
        collection_name="saas_knowledge_base",
        points_selector=Filter(
            must=[
                FieldCondition(
                    key="metadata.fileHash",
                    match=MatchValue(value=fileHash)
                )
            ]
        )
    )
