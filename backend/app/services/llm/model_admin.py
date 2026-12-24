"""Administrator-only provider diagnostics. Never send chat data."""

import asyncio
import os

from .providers.factory import instantiate
from .providers.types import LLMMessage, LLMTextPart, UsageData


def _vertex_models(publisher):
    import google.auth
    from google.auth.transport.requests import AuthorizedSession

    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"],
        quota_project_id=os.environ["VERTEX_PROJECT_ID"],
    )
    base = "https://us-central1-aiplatform.googleapis.com/v1beta1"
    url = f"{base}/publishers/{publisher}/models"
    names = set()
    params = {"pageSize": 100}
    with AuthorizedSession(credentials) as session:
        while True:
            response = session.get(url, params=params, timeout=10)
            if response.status_code == 403:
                raise PermissionError("Vertex AI denied access to the model catalog.")
            response.raise_for_status()
            data = response.json()
            for item in data.get("publisherModels", []):
                name = item["name"].removeprefix("publishers/").replace("/models/", "/")
                if publisher != "*":
                    name = name.split("/")[-1]
                names.add(name)
            if not data.get("nextPageToken"):
                return sorted(names)
            params["pageToken"] = data["nextPageToken"]


async def discover(provider, model):
    if os.getenv("VERTEX_PROJECT_ID") and provider in (
        "google",
        "anthropic",
        "vertex-open",
    ):
        publisher = "*" if provider == "vertex-open" else provider
        return await asyncio.to_thread(_vertex_models, publisher)
    if provider == "lmstudio":
        from .providers.lmstudio_provider import list_lmstudio_model_ids

        return await asyncio.to_thread(list_lmstudio_model_ids)
    client = instantiate(provider, model).client
    if provider == "google":
        async with client.aio as api:
            return sorted(
                [
                    m.name.removeprefix("models/")
                    async for m in await api.models.list()
                    if m.name
                ]
            )
    async with client:
        return sorted([m.id async for m in client.models.list()])


async def probe(provider, model) -> UsageData:
    """Ask the model for a word; returns what that cost, or raises."""
    client = instantiate(provider, model)
    history = [LLMMessage(role="user", parts=[LLMTextPart(text="Reply only with OK.")])]
    usage, answered = UsageData(), False
    # Read to the end: providers report usage last.
    async for chunk in client.generate(history, [], "Connection test."):
        answered = answered or bool(chunk.text and chunk.text.strip())
        if chunk.usage:
            usage.add(chunk.usage)
    if not answered:
        raise ValueError("Empty response")
    return usage
