import json
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from mcp.server.fastmcp.exceptions import ToolError

from mcp_server.monday import create_monday_item
from mcp_server.server import create_ticket


class MondayTests(unittest.IsolatedAsyncioTestCase):
    async def test_maps_board_columns_and_creates_item(self):
        requests = []

        def respond(request):
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(200, json={"data": {"boards": [{
                    "id": "123",
                    "columns": [
                        {"id": "category_1", "title": "Category", "type": "dropdown"},
                        {"id": "employee_1", "title": "Employee ID", "type": "text"},
                        {"id": "status_1", "title": "Status", "type": "status"},
                    ],
                }]}})
            return httpx.Response(200, json={"data": {"create_item": {"id": "12345678901"}}})

        original_client = httpx.AsyncClient
        with patch("mcp_server.monday.httpx.AsyncClient", side_effect=lambda **kwargs:
                   original_client(transport=httpx.MockTransport(respond), **kwargs)):
            item_id = await create_monday_item("test-token", "123", "E102", "IT", "Laptop issue")

        self.assertEqual(item_id, 12345678901)
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[1].headers["Authorization"], "test-token")
        self.assertEqual(requests[1].headers["API-Version"], "2026-10")
        self.assertTrue(requests[1].headers["Idempotency-Key"])
        variables = json.loads(requests[1].content)["variables"]
        self.assertEqual(variables["board"], "123")
        self.assertEqual(variables["name"], "Laptop issue")
        self.assertEqual(json.loads(variables["values"]), {
            "category_1": {"labels": ["IT"]},
            "employee_1": "E102",
            "status_1": {"label": "Open"},
        })

    async def test_graphql_error_is_rejected(self):
        original_client = httpx.AsyncClient
        transport = httpx.MockTransport(lambda _: httpx.Response(
            200, json={"errors": [{"message": "Access denied"}]}
        ))
        with patch("mcp_server.monday.httpx.AsyncClient", side_effect=lambda **kwargs:
                   original_client(transport=transport, **kwargs)):
            with self.assertRaises(ToolError):
                await create_monday_item("test-token", "123", "E102", "HR", "Leave issue")

    @patch.dict("os.environ", {"MONDAY_API_TOKEN": "test-token", "MONDAY_BOARD_ID": "123"})
    async def test_mcp_verifies_employee_and_redacts_before_sending(self):
        with (
            patch("mcp_server.server.get_employee_profile", new_callable=AsyncMock) as lookup,
            patch("mcp_server.server.create_monday_item", new_callable=AsyncMock,
                  return_value=12345678901) as create,
        ):
            ticket = await create_ticket("E102", "IT", "Contact demo@example.com")
            lookup.assert_awaited_once_with("E102")
            create.assert_awaited_once_with("test-token", "123", "E102", "IT",
                                           "Contact [REDACTED_EMAIL]")
            self.assertEqual(ticket, {
                "id": 12345678901, "employee_id": "E102", "category": "IT",
                "summary": "Contact [REDACTED_EMAIL]", "status": "open", "provider": "monday.com",
            })
            lookup.side_effect = ToolError("Employee not found.")
            create.reset_mock()
            with self.assertRaises(ToolError):
                await create_ticket("E999", "IT", "Laptop issue")
            create.assert_not_called()

    @patch.dict("os.environ", {"MONDAY_API_TOKEN": "test-token", "MONDAY_BOARD_ID": "123"})
    async def test_monday_failure_does_not_create_a_local_duplicate(self):
        with (
            patch("mcp_server.server.get_employee_profile", new_callable=AsyncMock),
            patch("mcp_server.server.create_monday_item", new_callable=AsyncMock,
                  side_effect=ToolError("Creation could not be confirmed.")),
            patch("mcp_server.server._database") as database,
        ):
            with self.assertRaises(ToolError):
                await create_ticket("E102", "IT", "Laptop issue")
            database.assert_not_called()
