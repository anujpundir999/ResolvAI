import unittest

from mcp.types import TextContent

from app.mcp_client import open_employee_session


class MCPServerTests(unittest.IsolatedAsyncioTestCase):
    async def test_lists_only_employee_tools(self):
        async with open_employee_session() as session:
            result = await session.list_tools()
        self.assertEqual(
            {tool.name for tool in result.tools},
            {"get_employee_profile", "get_leave_balance"},
        )

    async def test_get_employee_profile(self):
        async with open_employee_session() as session:
            result = await session.call_tool(
                "get_employee_profile", {"employee_id": "E105"}
            )
        self.assertFalse(result.isError, result.content)
        self.assertEqual(
            result.structuredContent,
            {
                "id": "E105",
                "name": "Priya Nair",
                "email": "priya.nair@example.com",
                "phone": "+91-90000-00105",
                "department": "HR",
                "role": "hr",
            },
        )

    async def test_get_leave_balance(self):
        async with open_employee_session() as session:
            result = await session.call_tool(
                "get_leave_balance", {"employee_id": "E102"}
            )
        self.assertFalse(result.isError, result.content)
        self.assertEqual(
            result.structuredContent,
            {
                "employee_id": "E102",
                "days_left": {"casual": 8, "sick": 8, "earned": 13},
            },
        )

    async def test_unknown_employee(self):
        async with open_employee_session() as session:
            for tool_name in ("get_employee_profile", "get_leave_balance"):
                result = await session.call_tool(
                    tool_name, {"employee_id": "E999"}
                )
                with self.subTest(tool=tool_name):
                    self.assertTrue(result.isError)
                    messages = [
                        block.text
                        for block in result.content
                        if isinstance(block, TextContent)
                    ]
                    self.assertEqual(
                        messages,
                        [f"Error executing tool {tool_name}: Employee not found."],
                    )
