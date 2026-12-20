import asyncio
import json
import re
from uuid import uuid4

import httpx
from mcp.server.fastmcp.exceptions import ToolError

API_URL = "https://api.monday.com/v2"
API_VERSION = "2026-10"

BOARD_QUERY = """
query ($board: [ID!]!) {
  boards(ids: $board) {
    id
    columns { id title type }
  }
}
"""
CREATE_ITEM = """
mutation ($board: ID!, $name: String!, $values: JSON!) {
  create_item(board_id: $board, item_name: $name, column_values: $values) {
    id
  }
}
"""


async def _request(client: httpx.AsyncClient, query: str, variables: dict, **kwargs) -> dict:
    response = await client.post(API_URL, json={"query": query, "variables": variables}, **kwargs)
    response.raise_for_status()
    payload = response.json()
    if payload.get("errors") or not isinstance(payload.get("data"), dict):
        raise ToolError("monday.com could not complete the ticket request.")
    return payload["data"]


async def create_monday_item(
    token: str, board_id: str, employee_id: str, category: str, summary: str
) -> int:
    if not re.fullmatch(r"[1-9][0-9]*", board_id):
        raise ToolError("Configure a valid MONDAY_BOARD_ID.")
    try:
        async with asyncio.timeout(8), httpx.AsyncClient(
            headers={"Authorization": token, "API-Version": API_VERSION},
            timeout=4.0,
        ) as client:
            data = await _request(client, BOARD_QUERY, {"board": [board_id]})
            boards = data["boards"]
            if len(boards) != 1 or boards[0]["id"] != board_id:
                raise ToolError("The configured monday.com board is unavailable.")
            columns = {}
            for title, expected_type in (
                ("Category", "dropdown"), ("Employee ID", "text"), ("Status", "status")
            ):
                matches = [column for column in boards[0]["columns"] if column["title"] == title]
                if len(matches) != 1 or matches[0]["type"] != expected_type:
                    raise ToolError("The monday.com board is missing the required ticket columns.")
                columns[title] = matches[0]["id"]

            values = {
                columns["Category"]: {"labels": [category]},
                columns["Employee ID"]: employee_id,
                columns["Status"]: {"label": "Open"},
            }
            data = await _request(
                client, CREATE_ITEM,
                {"board": board_id, "name": summary, "values": json.dumps(values)},
                headers={"Idempotency-Key": str(uuid4())},
            )
            item_id = int(data["create_item"]["id"])
            if item_id <= 0:
                raise ValueError("Invalid item ID")
            return item_id
    except (httpx.HTTPError, TimeoutError, ValueError, KeyError, TypeError, AttributeError):
        raise ToolError("monday.com ticket creation could not be confirmed.") from None
