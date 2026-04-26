"""
Vector Store — ChromaDB-based vector database for news embeddings.
Replaces the previous FAISS implementation.
Uses sentence-transformers for embedding generation.
"""
import os

try:
    import chromadb
    from chromadb.config import Settings

    HAS_CHROMADB = True
except ImportError:
    HAS_CHROMADB = False

CHROMA_DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "chroma_data"
)


class VectorStore:
    """
    ChromaDB-powered vector store for semantic search of financial news.
    Uses sentence-transformers embeddings via ChromaDB's built-in embedding function.
    """

    def __init__(self, collection_name: str = "financial_news"):
        if not HAS_CHROMADB:
            raise ImportError(
                "chromadb is not installed. Run: pip install chromadb sentence-transformers"
            )

        self.client = chromadb.PersistentClient(path=CHROMA_DB_PATH)
        self.collection = self.client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def add_documents(self, documents: list, metadatas: list = None, ids: list = None):
        """
        Add text documents to the vector store.

        Args:
            documents: List of text strings to embed and store
            metadatas: Optional list of metadata dicts for each document
            ids: Optional list of unique IDs (auto-generated if not provided)
        """
        if not ids:
            existing_count = self.collection.count()
            ids = [f"doc_{existing_count + i}" for i in range(len(documents))]

        self.collection.add(
            documents=documents,
            metadatas=metadatas or [{}] * len(documents),
            ids=ids,
        )

    def search(self, query: str, k: int = 5) -> list:
        """
        Search for the most semantically similar documents.

        Args:
            query: Search query text
            k: Number of results to return

        Returns:
            List of dicts with 'document', 'metadata', and 'distance'
        """
        results = self.collection.query(
            query_texts=[query],
            n_results=k,
        )

        output = []
        if results and results["documents"]:
            for i in range(len(results["documents"][0])):
                output.append({
                    "document": results["documents"][0][i],
                    "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                    "distance": results["distances"][0][i] if results["distances"] else None,
                })
        return output

    def add_news_articles(self, articles: list, ticker: str):
        """
        Convenience method to add news articles to the store.

        Args:
            articles: List of article dicts with 'title' and 'summary' keys
            ticker: Stock ticker for metadata tagging
        """
        documents = []
        metadatas = []
        ids = []

        existing_count = self.collection.count()
        for i, article in enumerate(articles):
            text = f"{article.get('title', '')}. {article.get('summary', '')}"
            documents.append(text)
            metadatas.append({
                "ticker": ticker,
                "source": article.get("source", ""),
                "url": article.get("url", ""),
                "date": article.get("publication_date", ""),
            })
            ids.append(f"news_{ticker}_{existing_count + i}")

        if documents:
            self.add_documents(documents, metadatas, ids)

    def get_relevant_news(self, query: str, ticker: str = None, k: int = 5) -> list:
        """
        Search for relevant news articles, optionally filtered by ticker.

        Args:
            query: Search query
            ticker: Optional ticker filter
            k: Number of results

        Returns:
            List of relevant article dicts
        """
        where_filter = {"ticker": ticker} if ticker else None

        results = self.collection.query(
            query_texts=[query],
            n_results=k,
            where=where_filter,
        )

        output = []
        if results and results["documents"]:
            for i in range(len(results["documents"][0])):
                output.append({
                    "document": results["documents"][0][i],
                    "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                    "distance": results["distances"][0][i] if results["distances"] else None,
                })
        return output

    @property
    def count(self) -> int:
        """Return total number of documents in the store."""
        return self.collection.count()


if __name__ == "__main__":
    store = VectorStore()
    print(f"ChromaDB Vector Store initialized at {CHROMA_DB_PATH}")
    print(f"Total documents: {store.count}")
