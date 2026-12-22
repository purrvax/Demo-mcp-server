from fastmcp import FastMCP
import os
import sqlite3
import aiosqlite
import tempfile
import json
from datetime import datetime


# ---------------- DATABASE CONFIGURATION ----------------
TEMP_DIR = tempfile.gettempdir()
DB_PATH = os.path.join(TEMP_DIR, "expenses.db")
CATEGORIES_PATH = os.path.join(os.path.dirname(__file__),"categories.json")
# ---------------- INITIALIZE MCP SERVER ----------------
mcp = FastMCP("ExpenseTracker")
# ---------------- INITIALIZE DATABASE ----------------
def init_db():
    """Create the expenses table if it does not exist."""
    try:
        with sqlite3.connect(DB_PATH) as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("""
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    amount REAL NOT NULL,
                    category TEXT NOT NULL,
                    subcategory TEXT DEFAULT '',
                    note TEXT DEFAULT ''
                )
            """)
            c.commit()
        print("Database initialized successfully")
    except sqlite3.Error as e:
        print(f"Database initialization error: {e}")
        raise

# Initialize database when server starts
init_db()

# ---------------- DATE VALIDATION ----------------
def validate_date(date: str) -> bool:
    """Validate date in YYYY-MM-DD format."""
    try:
        parsed_date = datetime.strptime(date, "%Y-%m-%d")
        return parsed_date.date().isoformat() == date
    except ValueError:
        return False


# ---------------- TOOL 1: ADD EXPENSE ---------------
@mcp.tool()
async def add_expense(
    date: str,
    amount: float,
    category: str,
    subcategory: str = "",
    note: str = ""
):
    """
    Add a new expense entry to the database.
    Args:
        date: Date of expense in YYYY-MM-DD format.
        amount: Amount spent in Indian Rupees (INR).
        category: Main expense category.
        subcategory: Optional expense subcategory.
        note: Optional description of the expense.
    """
    if not validate_date(date):
        return {
            "status": "error",
            "message": "Invalid date. Use YYYY-MM-DD format." }
    if amount <= 0:
        return {
            "status": "error",
            "message": "Amount must be greater than zero." }
    if not category.strip():
        return {
            "status": "error",
            "message": "Category cannot be empty." }

    try:
        async with aiosqlite.connect(DB_PATH) as c:
            cur = await c.execute(
                """
                INSERT INTO expenses
                (date, amount, category, subcategory, note)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    date,
                    amount,
                    category.strip(),
                    subcategory,
                    note
                )
            )
            expense_id = cur.lastrowid
            await c.commit()
            return {
                "status": "success",
                "id": expense_id,
                "message": "Expense added successfully",
                "date": date,
                "amount": amount,
                "category": category.strip()
            }

    except aiosqlite.Error as e:
        return {
            "status": "error",
            "message": f"Database error: {str(e)}"
        }

# ---------------- TOOL 2: LIST EXPENSES ----------------
@mcp.tool()
async def list_expenses(
    start_date: str,
    end_date: str
):
    """
    List all expenses within an inclusive date range.

    Args:
        start_date: Starting date in YYYY-MM-DD format.
        end_date: Ending date in YYYY-MM-DD format.
    """
    if not validate_date(start_date) or not validate_date(end_date):
        return {
            "status": "error",
            "message": "Invalid date. Use YYYY-MM-DD format."
        }
    if start_date > end_date:
        return {
            "status": "error",
            "message": "Start date cannot be after end date."
        }
    try:
        async with aiosqlite.connect(DB_PATH) as c:
            c.row_factory = aiosqlite.Row
            cur = await c.execute(
                """
                SELECT
                    id,
                    date,
                    amount,
                    category,
                    subcategory,
                    note
                FROM expenses
                WHERE date BETWEEN ? AND ?
                ORDER BY date DESC, id DESC
                """,
                (start_date, end_date)
            )

            rows = await cur.fetchall()
            expenses = [dict(row) for row in rows]
            return {
                "status": "success",
                "total_entries": len(expenses),
                "expenses": expenses
            }

    except aiosqlite.Error as e:
        return {
            "status": "error",
            "message": f"Error listing expenses: {str(e)}"
        }


# ---------------- TOOL 3: SUMMARIZE EXPENSES ----------------
@mcp.tool()
async def summarize(
    start_date: str,
    end_date: str,
    category: str | None = None
):
    """
    Summarize expenses category-wise within an inclusive date range.

    Args:
        start_date: Starting date in YYYY-MM-DD format.
        end_date: Ending date in YYYY-MM-DD format.
        category: Optional category to filter expenses.
    """

    if not validate_date(start_date) or not validate_date(end_date):
        return {
            "status": "error",
            "message": "Invalid date. Use YYYY-MM-DD format."
        }

    if start_date > end_date:
        return {
            "status": "error",
            "message": "Start date cannot be after end date."
        }

    try:
        async with aiosqlite.connect(DB_PATH) as c:

            c.row_factory = aiosqlite.Row

            query = """
                SELECT
                    category,
                    ROUND(SUM(amount), 2) AS total_amount,
                    COUNT(*) AS count
                FROM expenses
                WHERE date BETWEEN ? AND ?
            """

            params = [start_date, end_date]

            if category:
                query += " AND category = ? COLLATE NOCASE"
                params.append(category.strip())

            query += """
                GROUP BY category COLLATE NOCASE
                ORDER BY total_amount DESC
            """

            cur = await c.execute(query, params)

            rows = await cur.fetchall()

            summary = [dict(row) for row in rows]

            total_spent = sum(
                row["total_amount"] for row in summary
            )

            total_transactions = sum(
                row["count"] for row in summary
            )

            return {
                "status": "success",
                "start_date": start_date,
                "end_date": end_date,
                "total_spent": round(total_spent, 2),
                "total_transactions": total_transactions,
                "currency": "INR",
                "summary": summary
            }

    except aiosqlite.Error as e:
        return {
            "status": "error",
            "message": f"Error summarizing expenses: {str(e)}"
        }


# ---------------- RESOURCE: EXPENSE CATEGORIES ----------------
@mcp.resource(
    "expense:///categories",
    mime_type="application/json"
)
def categories() -> str:
    """Return available expense categories."""

    default_categories = {
        "categories": [
            "Food & Dining",
            "Transportation",
            "Shopping",
            "Entertainment",
            "Bills & Utilities",
            "Healthcare",
            "Travel",
            "Education",
            "Business",
            "Other"
        ]
    }

    try:
        with open(CATEGORIES_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        return json.dumps(data, indent=2)

    except (FileNotFoundError, json.JSONDecodeError):
        return json.dumps(default_categories, indent=2)

    except OSError as e:
        return json.dumps({
            "error": f"Could not load categories: {str(e)}"
        })


# ---------------- START MCP SERVER ----------------

if __name__ == "__main__":
    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000"))
    )