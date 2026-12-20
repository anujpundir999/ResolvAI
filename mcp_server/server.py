import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from psycopg import AsyncConnection, Error
from psycopg.rows import DictRow, dict_row

from app.pii import redact_pii
from mcp_server.monday import create_monday_item

mcp = FastMCP("ResolvAI employee data", log_level="WARNING")


@asynccontextmanager
async def _database() -> AsyncGenerator[AsyncConnection[DictRow]]:
    password = os.environ.get("MCP_DB_PASSWORD")
    if not password:
        raise ToolError("MCP_DB_PASSWORD is required to connect to Postgres.")

    try:
        async with await AsyncConnection.connect(
            host=os.environ.get("MCP_DB_HOST", "127.0.0.1"),
            port=os.environ.get("MCP_DB_PORT", "5432"),
            dbname=os.environ.get("POSTGRES_DB", "helpdesk"),
            user="mcp_app",
            password=password,
            connect_timeout=5,
            row_factory=dict_row,
        ) as connection:
            yield connection
    except Error:
        raise ToolError("Could not access the employee database.") from None


@mcp.tool()
async def get_employee_profile(employee_id: str) -> dict[str, str]:
    """Get the employee profile for an ID such as E102."""
    async with _database() as connection:
        cursor = await connection.execute(
            """
            SELECT id, name, email, phone, department, role
            FROM employees
            WHERE id = %s
            """,
            (employee_id,),
        )
        profile = await cursor.fetchone()

    if profile is None:
        raise ToolError("Employee not found.")
    return profile


@mcp.tool()
async def get_leave_balance(employee_id: str) -> dict[str, str | dict[str, int]]:
    """Get an employee's remaining leave days by leave type."""
    async with _database() as connection:
        cursor = await connection.execute(
            """
            SELECT balance.leave_type, balance.total - balance.used AS days_left
            FROM employees AS employee
            LEFT JOIN leave_balances AS balance ON balance.employee_id = employee.id
            WHERE employee.id = %s
            ORDER BY balance.leave_type
            """,
            (employee_id,),
        )
        rows = await cursor.fetchall()

    if not rows:
        raise ToolError("Employee not found.")
    return {
        "employee_id": employee_id,
        "days_left": {
            row["leave_type"]: row["days_left"]
            for row in rows
            if row["leave_type"] is not None
        },
    }


@mcp.tool()
async def create_ticket(employee_id: str, category: str, summary: str) -> dict[str, str | int]:
    """Create an HR or IT support ticket for an employee and return its ID."""
    if category not in ("HR", "IT"):
        raise ToolError("Ticket category must be HR or IT.")
    summary = redact_pii(summary.strip())
    if not summary:
        raise ToolError("Ticket summary is required.")

    token = os.environ.get("MONDAY_API_TOKEN", "").strip()
    if token:
        await get_employee_profile(employee_id)
        item_id = await create_monday_item(
            token, os.environ.get("MONDAY_BOARD_ID", "").strip(), employee_id, category, summary
        )
        return {
            "id": item_id, "employee_id": employee_id, "category": category,
            "summary": summary, "status": "open", "provider": "monday.com",
        }

    async with _database() as connection:
        cursor = await connection.execute(
            """
            INSERT INTO tickets (employee_id, category, summary)
            SELECT id, %s, %s FROM employees WHERE id = %s
            RETURNING id, employee_id, category, summary, status
            """,
            (category, summary, employee_id),
        )
        ticket = await cursor.fetchone()

    if ticket is None:
        raise ToolError("Employee not found.")
    return ticket


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    mcp.run(transport="stdio")
