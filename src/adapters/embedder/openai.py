import httpx

MAX_BATCH = 256


class OpenAIEmbedder:
    """Any OpenAI-compatible /embeddings endpoint: OpenAI, Ollama
    (http://localhost:11434/v1), LM Studio, vLLM, OpenRouter, ...
    Plain HTTP rather than the openai SDK: one endpoint doesn't justify a dependency."""

    def __init__(
        self,
        model: str,
        base_url: str = "https://api.openai.com/v1",
        api_key: str | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            timeout=30.0,
            transport=transport,
        )
        self._model = model
        # base_url is part of the identity: "nomic-embed-text" on two servers
        # may be different weights.
        self.model = f"openai:{base_url}:{model}"
        self.dim = len(self.embed_query("dimension probe"))

    def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for i in range(0, len(texts), MAX_BATCH):
            resp = self._client.post("/embeddings", json={"model": self._model, "input": texts[i : i + MAX_BATCH]})
            resp.raise_for_status()
            data = sorted(resp.json()["data"], key=lambda d: d["index"])
            vectors += [d["embedding"] for d in data]
        return vectors

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts)

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text])[0]
