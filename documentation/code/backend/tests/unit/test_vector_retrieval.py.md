# `backend/tests/unit/test_vector_retrieval.py`

## Purpose
Offline unit tests verifying `LocalSentenceTransformerEmbedder` dimension/token checks (via fake model loader) and `ChromaVectorIndex` snapshot isolation, incompatible embedding config rejection, and `delete_snapshot`.
