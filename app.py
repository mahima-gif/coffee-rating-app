"""Flask backend for the Coffee Rating Application.

Request-response flow:
1. GET /           -> serves the static single-page UI (static/index.html).
2. GET /items      -> queries SQLite and returns all coffees sorted by votes DESC, name ASC.
3. POST /items/<id>/vote -> atomically increments votes in SQLite, commits, reads the
   authoritative row back from the database, and returns it as JSON.
"""

import os
from flask import Flask, jsonify, send_from_directory

from database import get_connection, init_db

app = Flask(__name__, static_folder="static", static_url_path="/static")

# Ensure the database table and initial seed rows exist when the app loads.
init_db()


def row_to_dict(row) -> dict:
    """Convert a sqlite3.Row into a JSON-serializable dictionary."""
    return {
        "id": row["id"],
        "name": row["name"],
        "votes": row["votes"],
    }


@app.get("/")
def index():
    """Serve the main application page."""
    return send_from_directory(app.static_folder, "index.html")


@app.get("/items")
def list_items():
    """Return all coffee items sorted by highest votes first, then alphabetically."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, name, votes FROM items ORDER BY votes DESC, name ASC"
        ).fetchall()
        return jsonify([row_to_dict(row) for row in rows]), 200
    finally:
        conn.close()


@app.post("/items/<int:item_id>/vote")
def vote_item(item_id: int):
    """Increment a coffee's vote count by 1 using an atomic SQL UPDATE."""
    conn = get_connection()
    try:
        # Atomic update: SQLite increments the column in-place inside a single
        # write transaction. If we instead read votes into Python, added 1, and
        # wrote it back, two concurrent clicks could read the same value (e.g. 5)
        # and both write 6 — losing a vote. With `votes = votes + 1`, every click
        # is serialized by SQLite and all rapid/concurrent votes are counted.
        cursor = conn.execute(
            "UPDATE items SET votes = votes + 1 WHERE id = ?",
            (item_id,),
        )

        # If no row matched item_id, nothing was updated -> return 404.
        if cursor.rowcount == 0:
            return jsonify({"error": "Item not found."}), 404

        conn.commit()

        # Read the authoritative row back from SQLite after committing so the
        # client displays the exact count persisted on the server.
        updated = conn.execute(
            "SELECT id, name, votes FROM items WHERE id = ?",
            (item_id,),
        ).fetchone()
        return jsonify(row_to_dict(updated)), 200
    finally:
        conn.close()


@app.errorhandler(404)
def handle_not_found(_error):
    """Return JSON 404 for unknown routes and non-integer item IDs."""
    return jsonify({"error": "Not found."}), 404


@app.errorhandler(500)
def handle_server_error(_error):
    """Return JSON 500 for unexpected server errors."""
    return jsonify({"error": "Internal server error."}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=False, threaded=True)
