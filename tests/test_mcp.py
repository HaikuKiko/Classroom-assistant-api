"""The MCP server, spoken to the way an AI assistant does: JSON-RPC messages over HTTP."""

import json
from contextlib import asynccontextmanager

from tests.conftest import auth
from tests.test_rest import NEW_SET, TOUR

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@asynccontextmanager
async def running(client):
    # Start the app's lifespan (the MCP session manager) inside the test's own task.
    async with client.app.router.lifespan_context(client.app):
        yield


async def call(client, token, method, params=None, id_=1):
    message = {"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}}
    return await client.post("/mcp", json=message, headers={**MCP_HEADERS, **(auth(token) if token else {})})


def data(result):
    """Our tools answer with JSON, sent to the assistant as text."""
    return json.loads(result["content"][0]["text"])


async def initialize(client, token):
    return await call(client, token, "initialize", {
        "protocolVersion": "2025-06-18", "capabilities": {},
        "clientInfo": {"name": "test-assistant", "version": "1"},
    })


async def test_without_sign_in_the_assistant_is_told_where_to_sign_in(client):
    async with running(client):
        response = await initialize(client, None)
        assert response.status_code == 401
        assert "oauth-protected-resource" in response.headers["www-authenticate"]
        metadata = (await client.get("/.well-known/oauth-protected-resource/mcp")).json()
        assert metadata["authorization_servers"] == ["https://pzvjttzapbzoozpxndbd.supabase.co/auth/v1"]


async def test_tools_list_and_call(client):
    async with running(client):
        assert (await initialize(client, "tok-ana")).status_code == 200
        tools = (await call(client, "tok-ana", "tools/list")).json()["result"]["tools"]
        names = {t["name"] for t in tools}
        assert {"create_quiz_set", "create_tour", "list_tours", "delete_tour", "save_marked_essays", "get_marking_guide"} <= names
        by_name = {t["name"]: t for t in tools}
        assert by_name["list_tours"]["annotations"]["readOnlyHint"] is True
        assert by_name["delete_tour"]["annotations"]["destructiveHint"] is True

        made = (await call(client, "tok-ana", "tools/call",
                           {"name": "create_quiz_set", "arguments": {"quiz_set": NEW_SET}})).json()["result"]
        assert not made.get("isError"), made
        assert data(made)["quiz_count"] == 2

        made = (await call(client, "tok-ana", "tools/call",
                           {"name": "create_tour", "arguments": {"tour": TOUR}})).json()["result"]
        assert not made.get("isError"), made
        listed = (await call(client, "tok-ana", "tools/call", {"name": "list_tours", "arguments": {}})).json()
        assert data(listed["result"])["tours"][0]["title"] == "Brighton seafront"


async def test_students_get_a_plain_message(client):
    async with running(client):
        result = (await call(client, "tok-student", "tools/call",
                             {"name": "list_tours", "arguments": {}})).json()["result"]
        assert result["isError"] is True
        assert "for teachers" in result["content"][0]["text"]


async def test_bad_input_and_other_teachers(client):
    async with running(client):
        made = (await call(client, "tok-ana", "tools/call",
                           {"name": "create_tour", "arguments": {"tour": TOUR}})).json()["result"]
        tour_id = data(made)["id"]
        other = (await call(client, "tok-ali", "tools/call",
                            {"name": "get_tour", "arguments": {"tour_id": tour_id}})).json()["result"]
        assert other["isError"] and "couldn't find" in other["content"][0]["text"]
        bad = (await call(client, "tok-ana", "tools/call",
                          {"name": "create_tour", "arguments": {"tour": {**TOUR, "aim": 9}}})).json()["result"]
        assert bad["isError"] and "aim" in bad["content"][0]["text"]


async def test_results_come_with_a_card(client):
    async with running(client):
        await initialize(client, "tok-ana")
        tools = (await call(client, "tok-ana", "tools/list")).json()["result"]["tools"]
        by_name = {t["name"]: t for t in tools}
        uri = by_name["create_quiz_set"]["_meta"]["ui"]["resourceUri"]
        assert uri == by_name["create_tour"]["_meta"]["ui"]["resourceUri"]
        assert "_meta" not in by_name["list_tours"] or "ui" not in by_name["list_tours"]["_meta"]

        page = (await call(client, "tok-ana", "resources/read", {"uri": uri})).json()["result"]["contents"][0]
        assert page["mimeType"] == "text/html;profile=mcp-app"
        assert "ui/initialize" in page["text"]

        made = (await call(client, "tok-ana", "tools/call",
                           {"name": "create_quiz_set", "arguments": {"quiz_set": NEW_SET}})).json()["result"]
        card = made["structuredContent"]["card"]
        assert card["link"]["url"] == data(made)["link"]
        assert card["preview"]["type"] == "question"
        assert "card" not in data(made)  # the assistant reads the data; the app shows the card

        made = (await call(client, "tok-ana", "tools/call",
                           {"name": "create_tour", "arguments": {"tour": TOUR}})).json()["result"]
        card = made["structuredContent"]["card"]
        assert card["preview"]["type"] == "route"
        assert len(card["preview"]["points"]) == len(TOUR["stops"])


async def test_cards_carry_the_tools_version(client):
    from mcp_server import TOOLS_VERSION
    async with running(client):
        await initialize(client, "tok-ana")
        made = (await call(client, "tok-ana", "tools/call",
                           {"name": "create_quiz_set", "arguments": {"quiz_set": NEW_SET}})).json()["result"]
        assert made["structuredContent"]["card"]["version"] == TOOLS_VERSION
        uri = "ui://result-card/v1.html"
        page = (await call(client, "tok-ana", "resources/read", {"uri": uri})).json()["result"]["contents"][0]["text"]
        assert f'PAGE_VERSION = "{TOOLS_VERSION}"' in page
        me = (await call(client, "tok-ana", "tools/call", {"name": "who_am_i", "arguments": {}})).json()["result"]
        assert data(me)["tools_version"] == TOOLS_VERSION
