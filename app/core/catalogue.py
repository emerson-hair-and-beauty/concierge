"""The product catalogue: the Pinecone index of Emerson's products, and the search over it.

scripts/catalogue/index_product_matrix.py fills the index from the product spreadsheet.
The chat, the routine generator, and POST /search/products search it here.
"""

import asyncio
import os
from pathlib import Path

from dotenv import load_dotenv
from pinecone import Pinecone, ServerlessSpec

from app.core.llm import embed

# The keys file stays at app/.env, one folder above this file.
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

# text-embedding-3-small, cut to 384 dimensions (app/core/llm.py).
DIMENSION = 384

_index = None


def get_pinecone_index():
    """Connect to the product index once, and create it if it does not exist."""
    global _index
    if _index is not None:
        return _index

    index_name = os.getenv("PINECONE_INDEX", "concierge-knowledge-base")
    client = Pinecone(api_key=os.getenv("PINECONE_API_KEY"))

    # Listing the indexes is slow, so it happens once for each process.
    existing = [idx.name for idx in client.list_indexes()]
    if index_name not in existing:
        client.create_index(
            name=index_name,
            dimension=DIMENSION,
            metric="cosine",
            spec=ServerlessSpec(cloud="aws", region="us-east-1"),
        )
    else:
        found = client.describe_index(index_name).dimension
        if found != DIMENSION:
            # This code used to delete the index and make an empty one. A read must
            # never delete the live catalogue, so stop and say what is wrong.
            raise RuntimeError(
                f"Pinecone index {index_name!r} has {found} dimensions, but the embeddings "
                f"have {DIMENSION}. Rebuild it with scripts/catalogue/index_product_matrix.py on purpose."
            )

    _index = client.Index(index_name)
    return _index


def warm_up() -> None:
    """Connect to the product index before the first guest searches.

    The first connection took 17 seconds on Render (5 December 2026). The app
    starts it at startup, so the first guest does not wait for it. If it fails,
    the first search tries again.
    """
    try:
        get_pinecone_index()
        print("[Startup] Connected to the product index.")
    except Exception as error:
        print(f"[Startup] Cannot connect to the product index. The first search tries again: {error}")


async def query_products(query_text, top_k=5, filter=None):
    """Return the `top_k` products that match `query_text` best.

    `filter` is an optional Pinecone metadata filter, for example
    {"category": {"$eq": "Detox"}}.
    """
    print(f"--> Querying products for: {query_text[:50]}...")
    try:
        query_vector = await embed(query_text)
        print(f"--> Embedding generated, size: {len(query_vector)}")
    except Exception as e:
        print(f"ERROR in embed: {str(e)}")
        raise e

    # The Pinecone client blocks, so the query runs in a thread.
    try:
        index = get_pinecone_index()
        response = await asyncio.to_thread(
            index.query,
            vector=query_vector,
            top_k=top_k,
            filter=filter,
            include_metadata=True,
        )
        print(f"--> Pinecone query successful, matches: {len(response.matches)}")
    except Exception as e:
        print(f"ERROR in pinecone query: {str(e)}")
        raise e

    products = [
        {"id": match.id, "content": match.metadata.get("content", ""), "metadata": match.metadata}
        for match in response.matches
    ]
    return {"products": products}


async def fetch_products_by_ids(product_ids: list[str]) -> list[dict]:
    """Fetch exact catalogue products by ID from Pinecone without running an embedding model call."""
    clean_ids = [str(pid).strip() for pid in dict.fromkeys(product_ids) if str(pid).strip()]
    if not clean_ids:
        return []
    index = get_pinecone_index()
    response = await asyncio.to_thread(index.fetch, ids=clean_ids)
    vectors = getattr(response, "vectors", None) or (response.get("vectors") if isinstance(response, dict) else {}) or {}
    out: list[dict] = []
    for pid in clean_ids:
        entry = vectors.get(pid)
        if not entry:
            continue
        meta = getattr(entry, "metadata", None) or (entry.get("metadata") if isinstance(entry, dict) else {}) or {}
        out.append({"id": pid, "content": meta.get("content", ""), "metadata": dict(meta)})
    return out
