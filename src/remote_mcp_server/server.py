from fastmcp import FastMCP
import os
import sqlite3
import aiosqlite
import tempfile
import json
import math
from datetime import datetime


# ================= DATABASE CONFIGURATION =================

TEMP_DIR = tempfile.gettempdir()
DB_PATH = os.path.join(TEMP_DIR, "expenses.db")
CATEGORIES_PATH = os.path.join(
    os.path.dirname(__file__),
    "categories.json"
)


# ================= INITIALIZE MCP SERVER =================

mcp = FastMCP(
    "ExpenseTracker",
    instructions="""
    You are an expense tracking assistant.

    Before adding or categorizing expenses, use the
    get_categories tool to retrieve valid categories
    and subcategories.

    Always use exact category and subcategory identifiers.

    Never invent categories or subcategories.

    All monetary amounts are in Indian Rupees (INR).
    All dates must follow YYYY-MM-DD format.
    """
)


# ================= INITIALIZE DATABASE =================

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


init_db()


# ================= HELPER FUNCTIONS =================

def load_categories() -> dict:
    """Load predefined categories from categories.json."""

    with open(CATEGORIES_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, dict) or not data:
        raise ValueError("Invalid categories.json structure")

    for category, subcategories in data.items():

        if not isinstance(subcategories, list):
            raise ValueError(
                f"Invalid subcategories for {category}"
            )

        if not all(isinstance(s, str) for s in subcategories):
            raise ValueError(
                f"Invalid subcategory values for {category}"
            )

    return data


def validate_date(date: str) -> bool:
    """Validate date in YYYY-MM-DD format."""

    try:
        parsed_date = datetime.strptime(date, "%Y-%m-%d")
        return parsed_date.date().isoformat() == date

    except ValueError:
        return False


# ================= TOOL 1: GET CATEGORIES =================

@mcp.tool()
def get_categories() -> dict:
    """
    Retrieve all predefined expense categories and
    their corresponding subcategories.

    Call this tool before adding or categorizing expenses.

    Use this tool whenever the user asks about available
    categories, supported subcategories or expense
    classification.

    Always use the exact identifiers returned by this tool.
    """

    try:
        data = load_categories()

        return {
            "status": "success",
            "total_categories": len(data),
            "categories": data
        }

    except (OSError, ValueError) as e:
        return {
            "status": "error",
            "message": f"Unable to load categories: {str(e)}"
        }


# ================= TOOL 2: ADD EXPENSE =================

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

    Before using this tool, call get_categories to
    retrieve valid categories and subcategories.

    Automatically select the most appropriate category
    and subcategory based on the expense description.

    Never invent category or subcategory names.

    Args:
        date: Expense date in YYYY-MM-DD format.
        amount: Amount spent in Indian Rupees.
        category: Exact predefined category identifier.
        subcategory: Exact predefined subcategory identifier.
        note: Description of the expense.
    """

    # Validate date
    if not validate_date(date):
        return {
            "status": "error",
            "message": "Invalid date. Use YYYY-MM-DD format."
        }

    # Validate amount
    if not math.isfinite(amount) or amount <= 0:
        return {
            "status": "error",
            "message": "Amount must be a positive finite number."
        }

    # Normalize category names
    category = category.strip().lower()
    subcategory = subcategory.strip().lower()

    try:
        data = load_categories()

    except (OSError, ValueError) as e:
        return {
            "status": "error",
            "message": f"Unable to load categories: {str(e)}"
        }

    # Validate category
    if category not in data:
        return {
            "status": "error",
            "message": f"Invalid category: {category}",
            "valid_categories": list(data.keys())
        }

    # Assign default subcategory
    if not subcategory and "other" in data[category]:
        subcategory = "other"

    # Validate subcategory
    if subcategory not in data[category]:
        return {
            "status": "error",
            "message": (
                f"Invalid subcategory '{subcategory}' "
                f"for category '{category}'"
            ),
            "valid_subcategories": data[category]
        }

    # Insert expense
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
                    category,
                    subcategory,
                    note
                )
            )

            expense_id = cur.lastrowid

            await c.commit()

            return {
                "status": "success",
                "message": "Expense added successfully",
                "expense": {
                    "id": expense_id,
                    "date": date,
                    "amount": amount,
                    "currency": "INR",
                    "category": category,
                    "subcategory": subcategory,
                    "note": note
                }
            }

    except aiosqlite.Error as e:
        return {
            "status": "error",
            "message": f"Database error: {str(e)}"
        }


# ================= TOOL 3: LIST EXPENSES =================

@mcp.tool()
async def list_expenses(
    start_date: str,
    end_date: str
):
    """
    Retrieve all expenses within an inclusive date range.

    Use this tool when the user wants to view individual
    expenses, transaction history or spending records.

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

            total_spent = sum(
                expense["amount"] for expense in expenses
            )

            return {
                "status": "success",
                "start_date": start_date,
                "end_date": end_date,
                "total_entries": len(expenses),
                "total_spent": round(total_spent, 2),
                "currency": "INR",
                "expenses": expenses
            }

    except aiosqlite.Error as e:
        return {
            "status": "error",
            "message": f"Error listing expenses: {str(e)}"
        }


# ================= TOOL 4: SUMMARIZE EXPENSES =================

@mcp.tool()
async def summarize(
    start_date: str,
    end_date: str,
    category: str | None = None
):
    """
    Summarize expenses by category within a date range.

    Use this tool to calculate total spending, category-wise
    expenditure, monthly summaries and spending analysis.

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
                params.append(category.strip().lower())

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


# ================= MCP RESOURCE =================

@mcp.resource(
    "expense:///categories",
    mime_type="application/json"
)
def categories() -> str:
    """
    Provide predefined expense categories and subcategories.

    This resource contains the complete expense
    classification structure from categories.json.
    """

    try:
        data = load_categories()

        return json.dumps(
            data,
            indent=2,
            ensure_ascii=False
        )

    except (OSError, ValueError) as e:
        return json.dumps({
            "status": "error",
            "message": f"Unable to load categories: {str(e)}"
        })


# ================= START MCP SERVER =================

if __name__ == "__main__":
    mcp.run(
        transport="http",
        host="0.0.0.0",
        port=int(os.getenv("PORT", "8000"))
    )