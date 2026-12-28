from fastembed import TextEmbedding


class FastEmbedEmbedder:
    """Local ONNX embeddings: no API key, no network after the first model download."""

    def __init__(self, model: str = "BAAI/bge-small-en-v1.5"):
        self._model = TextEmbedding(model)
        self.model = f"fastembed:{model}"
        self.dim = len(self.embed_query("dimension probe"))

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [v.tolist() for v in self._model.passage_embed(texts)]

    def embed_query(self, text: str) -> list[float]:
        return next(iter(self._model.query_embed(text))).tolist()
