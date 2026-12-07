# Coffee Rating Application

A full-stack coffee voting leaderboard built with Python, Flask, SQLite, and vanilla HTML/CSS/JavaScript. Every click on **Vote** sends a request to the server, atomically increments the vote count in SQLite, and updates the UI strictly from the server's response.

![Coffee Rating Leaderboard](screenshots/leaderboard.png)

## Built With

- **Backend:** Python 3.10+, Flask
- **Database:** SQLite (`sqlite3` standard library module)
- **Frontend:** Vanilla HTML5, CSS3 (custom properties, FLIP animations, dark mode), and JavaScript (`fetch` API)

## Running Locally

### Windows (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

### macOS / Linux

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Then open [http://127.0.0.1:5000](http://127.0.0.1:5000) in your browser.

To use a custom SQLite database file path, set the `COFFEE_DB` environment variable before starting `app.py`:

```powershell
$env:COFFEE_DB = "custom.db"
python app.py
```

## API Reference

| Method | Endpoint | Description | Status |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | Serves the single-page UI (`static/index.html`) | `200` |
| `GET` | `/items` | Returns all coffees sorted by `votes DESC, name ASC` | `200` |
| `POST` | `/items/<int:item_id>/vote` | Atomically increments `votes` by 1 and returns the updated item | `200` / `404` |

### Sample Requests & Responses

**`GET /items`** (`200 OK`)

```json
[
  { "id": 1, "name": "Filter Coffee", "votes": 18 },
  { "id": 6, "name": "Cold Brew", "votes": 15 },
  { "id": 2, "name": "Espresso", "votes": 8 }
]
```

**`POST /items/1/vote`** (`200 OK`)

```json
{
  "id": 1,
  "name": "Filter Coffee",
  "votes": 19
}
```

**`POST /items/9999/vote`** (`404 Not Found`)

```json
{
  "error": "Item not found."
}
```

## Why `UPDATE items SET votes = votes + 1`

If the backend read the current vote count into Python (`SELECT votes ...`), added `1` in Python, and wrote the new number back (`UPDATE items SET votes = ?`), two rapid or concurrent requests could read the same starting value (for example, `5`) and both write `6` — silently losing a vote.

Using an atomic SQL statement:

```sql
UPDATE items SET votes = votes + 1 WHERE id = ?
```

lets SQLite perform the increment inside a single serialized write transaction. Even under 50 simultaneous requests, every vote is counted accurately. After `commit()`, the server reads the row back from SQLite and returns that authoritative count to the browser. On the frontend, out-of-order responses are guarded so the displayed count never goes backward.

## How I Tested It

### 1. API & Concurrency Tests (`tests/api_check.py`)

Uses Python's standard library only (`urllib`, `threading`, `subprocess`) against an isolated temporary `COFFEE_DB`:

```powershell
python tests/api_check.py
```

Actual output:

```text
[PASS] Fresh database seeds 6 coffees sorted by votes DESC, name ASC (status=200, count=6)
[PASS] Single vote increments by 1 and matches GET /items (reply_votes=1, get_votes=1)
[PASS] 50 concurrent votes all counted without lost updates (expected=50, actual=50, errors=0)
[PASS] 404 JSON error for missing ID (9999) and non-integer ID (abc) (9999->404, abc->404)
[PASS] Persistence across restart preserves votes without duplicating seed rows (count=6, matches_snapshot=True)

Summary: 5/5 checks passed.
```

### 2. Browser UI Tests (`tests/ui_check.py`)

> **Note:** Playwright is a dev/test tool and is intentionally not listed in `requirements.txt`. To run UI tests locally:
> `pip install playwright` followed by `python -m playwright install chromium`

```powershell
python tests/ui_check.py
```

`tests/ui_check.py` verified:
- Skeleton placeholder cards render while `GET /items` is in flight, followed by 6 sorted coffee cards.
- Clicking **Vote** once updates the UI from the server reply and matches `GET /items`.
- Rapidly clicking **Vote** 15 times in succession counts every vote and matches `GET /items`.
- The `"Leading"` badge and rank order move to the new leader when another coffee overtakes `#1` (and only the leader displays the badge).
- Reloading the page preserves server-saved vote counts and order.
- A mocked `500` vote response displays a non-blocking error toast without crashing the page.
- Zero uncaught console errors or page errors occur during normal operation.
- Mobile viewport (`390px`) has no horizontal overflow, and `prefers-color-scheme: dark` applies the dark palette.

## Project Structure

```text
coffee-rating-app/
├── app.py
├── database.py
├── requirements.txt
├── README.md
├── .gitignore
├── tests/
│   ├── api_check.py
│   └── ui_check.py
├── screenshots/
│   ├── leaderboard.png
│   ├── mobile.png
│   └── dark-mode.png
└── static/
    ├── index.html
    ├── style.css
    └── app.js
```

## What I Learned

- **Atomic SQL updates prevent lost votes:** Letting SQLite execute `votes = votes + 1` in-place avoids read-modify-write race conditions under concurrent load.
- **Out-of-order HTTP responses in rapid UI interactions:** Never disabling the Vote button means multiple `fetch()` calls are in flight at once; checking `updatedItem.votes > current.votes` ensures stale replies never overwrite newer counts.
- **CSS `[hidden]` specificity:** Setting `display: inline-flex` on a class overrides the browser's default `[hidden] { display: none; }`, so an explicit `.leading-badge[hidden] { display: none; }` rule is essential.

## Ideas for Improvement

- **One vote per visitor (or rate limiting):** Track voter sessions or browser tokens if a poll needs per-user vote limits.
- **Add new coffees:** Provide an input form and `POST /items` endpoint with server-side validation.
- **Live multi-user updates:** Poll `GET /items` periodically or stream updates via Server-Sent Events (SSE) so multiple open tabs stay in sync automatically.

## Credits

- Typography via Google Fonts: [Fraunces](https://fonts.google.com/specimen/Fraunces), [Inter](https://fonts.google.com/specimen/Inter), and [JetBrains Mono](https://fonts.google.com/specimen/JetBrains+Mono).
