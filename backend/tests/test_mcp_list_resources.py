"""`list_resources` reports URI templates, not only fixed resources.

Every resource networkx-api serves has a `{network_id}` placeholder, so MCP
lists it under `resources/templates/list`; `resources/list` is empty.
"""

from types import SimpleNamespace

import pytest

from app.services.llm import mcp_client


class _Session:
    async def list_resources(self):
        return SimpleNamespace(resources=[])

    async def list_resource_templates(self):
        return SimpleNamespace(
            resource_templates=[
                SimpleNamespace(
                    uri_template="network://{network_id}/metadata",
                    name="metadata",
                    description="Network metadata.",
                    mime_type="application/json",
                )
            ]
        )


@pytest.mark.asyncio
async def test_templates_are_listed_when_no_fixed_resource_exists():
    listing = await mcp_client._list_resources_as_tool(_Session())

    assert listing["resources"] == []
    assert listing["resource_templates"] == [
        {
            "uriTemplate": "network://{network_id}/metadata",
            "name": "metadata",
            "description": "Network metadata.",
            "mimeType": "application/json",
        }
    ]
