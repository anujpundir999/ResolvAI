import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from psycopg import AsyncConnection, Error
from psycopg.rows import DictRow, dict_row

mcp = FastMCP("ResolvAI employee data", log_level="WARNING")


@asynccontextmanager
async def _database() -> AsyncIterator[AsyncConnection[DictRow]]:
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
        raise ToolError("Could not read from the employee database.") from None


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


if __name__ == "__main__":
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    mcp.run(transport="stdio")
