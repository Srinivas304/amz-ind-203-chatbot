"""ChromaDB vector store client for RAG."""

import os
from typing import Optional

import chromadb
from chromadb.config import Settings as ChromaSettings
from langchain_openai import OpenAIEmbeddings

from ...core.config import settings


class ChromaDBClient:
    """Singleton ChromaDB client for the application."""
    
    _instance: Optional["ChromaDBClient"] = None
    _client = None
    _embeddings = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        
        self._initialized = True
        self._setup_client()
    
    def _setup_client(self):
        """Initialize ChromaDB client with cloud or local settings."""
        try:
            # Check if cloud credentials are configured
            chroma_host = (settings.CHROMA_HOST or "").strip()
            chroma_api_key = (settings.CHROMA_API_KEY or "").strip()
            chroma_tenant_id = (settings.CHROMA_TENANT_ID or "").strip()
            chroma_database = (settings.CHROMA_DATABASE or "").strip()
            
            if chroma_host and chroma_api_key:
                # Use cloud ChromaDB
                self._client = chromadb.HttpClient(
                    host=chroma_host,
                    port=443,
                    headers={"Authorization": f"Bearer {chroma_api_key}"},
                    tenant=chroma_tenant_id or "default_tenant",
                    database=chroma_database or "default_database",
                    ssl=True,
                )
            else:
                # Use local ChromaDB
                persist_dir = settings.CHROMA_PERSIST_DIR
                chroma_config = ChromaSettings(
                    is_persistent=True,
                    persist_directory=persist_dir,
                    allow_reset=True,
                )
                self._client = chromadb.Client(chroma_config)
        except Exception:
            # Fallback to local persistent ChromaDB
            persist_dir = settings.CHROMA_PERSIST_DIR
            chroma_config = ChromaSettings(
                is_persistent=True,
                persist_directory=persist_dir,
                allow_reset=True,
            )
            self._client = chromadb.Client(chroma_config)
    
    @property
    def client(self):
        """Get ChromaDB client instance."""
        if self._client is None:
            self._setup_client()
        return self._client
    
    @property
    def embeddings(self) -> OpenAIEmbeddings:
        """Get OpenAI embeddings instance."""
        if self._embeddings is None:
            self._embeddings = OpenAIEmbeddings(
                model=settings.LITELLM_EMBEDDING_MODEL,
                base_url=settings.LITELLM_PROXY_URL,
                api_key=settings.LITELLM_API_KEY,
            )
        return self._embeddings
    
    def get_or_create_collection(
        self,
        collection_name: str,
        metadata: Optional[dict] = None,
    ):
        """Get or create a ChromaDB collection."""
        try:
            return self.client.get_or_create_collection(
                name=collection_name,
                metadata=metadata or {"hnsw:space": "cosine"},
            )
        except Exception as e:
            raise RuntimeError(f"Failed to get or create collection '{collection_name}': {str(e)}")
    
    def delete_collection(self, collection_name: str):
        """Delete a ChromaDB collection."""
        try:
            self.client.delete_collection(name=collection_name)
        except Exception:
            # Silently ignore if collection doesn't exist
            pass
    
    def add_documents(
        self,
        collection_name: str,
        documents: list[str],
        metadatas: list[dict],
        ids: list[str],
    ):
        """Add documents to a ChromaDB collection."""
        collection = self.get_or_create_collection(collection_name)
        
        # Generate embeddings
        embeddings = self.embeddings.embed_documents(documents)
        
        # Add to ChromaDB
        collection.add(
            ids=ids,
            embeddings=embeddings,
            metadatas=metadatas,
            documents=documents,
        )
    
    def search_documents(
        self,
        collection_name: str,
        query: str,
        n_results: int = 5,
    ) -> list[dict]:
        """Search for documents in a ChromaDB collection."""
        collection = self.get_or_create_collection(collection_name)
        
        # Generate query embedding
        query_embedding = self.embeddings.embed_query(query)
        
        # Search
        results = collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results,
        )
        
        # Format results
        formatted_results = []
        if results["ids"] and len(results["ids"]) > 0:
            for i, doc_id in enumerate(results["ids"][0]):
                formatted_results.append({
                    "id": doc_id,
                    "document": results["documents"][0][i] if results["documents"] else "",
                    "metadata": results["metadatas"][0][i] if results["metadatas"] else {},
                    "distance": results["distances"][0][i] if results["distances"] else 0,
                })
        
        return formatted_results

    def get_documents_by_source(
        self,
        collection_name: str,
        source: str,
        limit: int = 4,
    ) -> list[dict]:
        """Get documents from a collection filtered by metadata source."""
        collection = self.get_or_create_collection(collection_name)

        results = collection.get(
            where={"source": source},
            limit=limit,
            include=["documents", "metadatas"],
        )

        formatted_results: list[dict] = []
        ids = results.get("ids") or []
        documents = results.get("documents") or []
        metadatas = results.get("metadatas") or []

        for i, doc_id in enumerate(ids):
            formatted_results.append(
                {
                    "id": doc_id,
                    "document": documents[i] if i < len(documents) else "",
                    "metadata": metadatas[i] if i < len(metadatas) else {},
                    "distance": 0,
                }
            )

        return formatted_results
    
    def delete_documents(
        self,
        collection_name: str,
        ids: list[str],
    ):
        """Delete documents from a ChromaDB collection."""
        try:
            collection = self.client.get_collection(name=collection_name)
            collection.delete(ids=ids)
        except Exception:
            # Silently ignore if collection or documents don't exist
            pass


# Global singleton instance
chroma_client = ChromaDBClient()
