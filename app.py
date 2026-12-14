import json
import os
import sqlite3
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from flask import Flask, jsonify, request, send_from_directory

app = Flask(__name__)
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", BASE_DIR))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DATABASE = DATA_DIR / "expense_tracker.db"
LEGACY_DATA_FILE = BASE_DIR / "data.json"


def get_db():
    connection = sqlite3.connect(DATABASE)
    connection.row_factory = sqlite3.Row
    return connection


def expense_dict(row):
    return {"id": row["id"], "title": row["title"], "amount": row["amount"],
            "category": row["category"], "date": row["date"], "note": row["note"],
            "createdAt": row["created_at"]}


def initialize_database():
    """Create SQLite tables and import the existing JSON data once, if available."""
    first_database = not DATABASE.exists()
    with get_db() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS profile (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                name TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
                avatar TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS expenses (
                id TEXT PRIMARY KEY, title TEXT NOT NULL,
                amount REAL NOT NULL CHECK (amount > 0), category TEXT NOT NULL,
                date TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
            );
        """)
        db.execute("INSERT OR IGNORE INTO profile (id) VALUES (1)")
        if first_database and LEGACY_DATA_FILE.exists():
            try:
                legacy = json.loads(LEGACY_DATA_FILE.read_text(encoding="utf-8"))
                profile = legacy.get("profile", {})
                db.execute("UPDATE profile SET name=?, email=?, avatar=? WHERE id=1", (
                    str(profile.get("name", "")), str(profile.get("email", "")), str(profile.get("avatar", ""))))
                for item in legacy.get("expenses", []):
                    amount = float(item.get("amount", 0) or 0)
                    if amount > 0:
                        db.execute("""INSERT OR IGNORE INTO expenses
                            (id,title,amount,category,date,note,created_at) VALUES (?,?,?,?,?,?,?)""", (
                            str(item.get("id", uuid4())), str(item.get("title", "")), amount,
                            str(item.get("category", "Other")), str(item.get("date", "")),
                            str(item.get("note", "")), str(item.get("createdAt", datetime.utcnow().isoformat()))))
            except (OSError, json.JSONDecodeError, ValueError, TypeError):
                pass


@app.get("/")
def index():
    return send_from_directory(BASE_DIR, "./Frontend/index.html")


@app.get("/api/data")
def get_data():
    with get_db() as db:
        profile = dict(db.execute("SELECT name,email,avatar FROM profile WHERE id=1").fetchone())
        expenses = [expense_dict(row) for row in db.execute("SELECT * FROM expenses ORDER BY date DESC, created_at DESC")]
    return jsonify({"profile": profile, "expenses": expenses})


@app.put("/api/profile")
def update_profile():
    payload = request.get_json() or {}
    profile = {"name": str(payload.get("name", "")).strip(), "email": str(payload.get("email", "")).strip(),
               "avatar": str(payload.get("avatar", ""))}
    with get_db() as db:
        db.execute("UPDATE profile SET name=?, email=?, avatar=? WHERE id=1", tuple(profile.values()))
    return jsonify(profile)


def validate_expense(payload):
    if not all(str(payload.get(field, "")).strip() for field in ("title", "amount", "category", "date")):
        return None, "Please fill in all expense fields."
    try:
        amount = float(payload["amount"])
        if amount <= 0:
            raise ValueError
    except (ValueError, TypeError):
        return None, "Amount must be greater than zero."
    return {"title": str(payload["title"]).strip(), "amount": amount, "category": str(payload["category"]).strip(),
            "date": str(payload["date"]), "note": str(payload.get("note", "")).strip()}, None


@app.post("/api/expenses")
def add_expense():
    fields, error = validate_expense(request.get_json() or {})
    if error:
        return jsonify({"error": error}), 400
    expense = {"id": str(uuid4()), **fields, "createdAt": datetime.utcnow().isoformat()}
    with get_db() as db:
        db.execute("""INSERT INTO expenses (id,title,amount,category,date,note,created_at)
                      VALUES (:id,:title,:amount,:category,:date,:note,:createdAt)""", expense)
    return jsonify(expense), 201


@app.put("/api/expenses/<expense_id>")
def edit_expense(expense_id):
    fields, error = validate_expense(request.get_json() or {})
    if error:
        return jsonify({"error": error}), 400
    with get_db() as db:
        cursor = db.execute("""UPDATE expenses SET title=:title, amount=:amount, category=:category,
                             date=:date, note=:note WHERE id=:id""", {**fields, "id": expense_id})
        if not cursor.rowcount:
            return jsonify({"error": "Expense not found."}), 404
        row = db.execute("SELECT * FROM expenses WHERE id=?", (expense_id,)).fetchone()
    return jsonify(expense_dict(row))


@app.delete("/api/expenses/<expense_id>")
def delete_expense(expense_id):
    with get_db() as db:
        cursor = db.execute("DELETE FROM expenses WHERE id=?", (expense_id,))
        if not cursor.rowcount:
            return jsonify({"error": "Expense not found."}), 404
    return "", 204


initialize_database()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
