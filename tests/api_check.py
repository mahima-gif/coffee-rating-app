"""Standard-library API verification script for the Coffee Rating Application.

Starts the Flask app as a subprocess on a free local port using a temporary
COFFEE_DB file, runs all functional, concurrency, error-handling, and
persistence checks, and prints PASS/FAIL per check plus a summary.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_PATH = os.path.join(PROJECT_ROOT, "app.py")


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def request_json(url: str, method: str = "GET") -> tuple[int, dict | list]:
    req = urllib.request.Request(url, method=method)
    if method == "POST":
        req.data = b""
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8")
        return err.code, json.loads(body)


def start_server(port: int, db_path: str) -> subprocess.Popen:
    env = os.environ.copy()
    env["COFFEE_DB"] = db_path
    env["PORT"] = str(port)
    proc = subprocess.Popen(
        [sys.executable, APP_PATH],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Server exited early with code {proc.returncode}")
        try:
            status, _ = request_json(f"{base_url}/items")
            if status == 200:
                return proc
        except Exception:
            time.sleep(0.1)

    proc.terminate()
    raise RuntimeError("Timed out waiting for Flask server to start.")


def stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def run_checks() -> int:
    temp_dir = tempfile.mkdtemp(prefix="coffee_api_test_")
    db_path = os.path.join(temp_dir, "test_coffee.db")
    port = find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    results: list[tuple[str, bool, str]] = []
    proc = None

    try:
        proc = start_server(port, db_path)

        # 1. Fresh database seeds 6 coffees sorted by votes DESC, name ASC.
        status, items = request_json(f"{base_url}/items")
        expected_names = sorted(
            ["Filter Coffee", "Espresso", "Cappuccino", "Latte", "Flat White", "Cold Brew"]
        )
        actual_names = [item["name"] for item in items]
        passed_seed = (
            status == 200
            and isinstance(items, list)
            and len(items) == 6
            and actual_names == expected_names
            and all(item["votes"] == 0 for item in items)
        )
        results.append(
            (
                "Fresh database seeds 6 coffees sorted by votes DESC, name ASC",
                passed_seed,
                f"status={status}, count={len(items)}",
            )
        )

        # 2. Single vote increases count by 1 and matches GET /items.
        target = items[0]
        vote_status, vote_reply = request_json(
            f"{base_url}/items/{target['id']}/vote", method="POST"
        )
        _, after_items = request_json(f"{base_url}/items")
        after_target = next(i for i in after_items if i["id"] == target["id"])
        passed_single = (
            vote_status == 200
            and vote_reply["votes"] == target["votes"] + 1
            and after_target["votes"] == vote_reply["votes"]
            and after_items[0]["id"] == target["id"]
        )
        results.append(
            (
                "Single vote increments by 1 and matches GET /items",
                passed_single,
                f"reply_votes={vote_reply.get('votes')}, get_votes={after_target['votes']}",
            )
        )

        # 3. Concurrency: 50 simultaneous votes for one item -> previous + 50.
        concurrent_target = after_items[1]
        previous_votes = concurrent_target["votes"]
        thread_errors: list[str] = []
        barrier = threading.Barrier(50)

        def worker():
            try:
                barrier.wait(timeout=5)
                st, _ = request_json(
                    f"{base_url}/items/{concurrent_target['id']}/vote", method="POST"
                )
                if st != 200:
                    thread_errors.append(f"unexpected status {st}")
            except Exception as exc:
                thread_errors.append(str(exc))

        threads = [threading.Thread(target=worker) for _ in range(50)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=15)

        _, post_conc_items = request_json(f"{base_url}/items")
        post_conc_target = next(
            i for i in post_conc_items if i["id"] == concurrent_target["id"]
        )
        passed_conc = (
            len(thread_errors) == 0
            and post_conc_target["votes"] == previous_votes + 50
            and post_conc_items[0]["id"] == concurrent_target["id"]
        )
        results.append(
            (
                "50 concurrent votes all counted without lost updates",
                passed_conc,
                f"expected={previous_votes + 50}, actual={post_conc_target['votes']}, errors={len(thread_errors)}",
            )
        )

        # 4. 404 JSON responses for unknown id and non-integer id.
        s_9999, b_9999 = request_json(f"{base_url}/items/9999/vote", method="POST")
        s_abc, b_abc = request_json(f"{base_url}/items/abc/vote", method="POST")
        passed_404 = (
            s_9999 == 404
            and isinstance(b_9999, dict)
            and "error" in b_9999
            and s_abc == 404
            and isinstance(b_abc, dict)
            and "error" in b_abc
        )
        results.append(
            (
                "404 JSON error for missing ID (9999) and non-integer ID (abc)",
                passed_404,
                f"9999->{s_9999}, abc->{s_abc}",
            )
        )

        # 5. Persistence across server restart with the same COFFEE_DB.
        expected_snapshot = [(i["id"], i["name"], i["votes"]) for i in post_conc_items]
        stop_server(proc)
        proc = None

        port2 = find_free_port()
        base_url2 = f"http://127.0.0.1:{port2}"
        proc = start_server(port2, db_path)
        s_persist, persist_items = request_json(f"{base_url2}/items")
        actual_snapshot = [(i["id"], i["name"], i["votes"]) for i in persist_items]
        passed_persist = (
            s_persist == 200
            and len(persist_items) == 6
            and actual_snapshot == expected_snapshot
        )
        results.append(
            (
                "Persistence across restart preserves votes without duplicating seed rows",
                passed_persist,
                f"count={len(persist_items)}, matches_snapshot={actual_snapshot == expected_snapshot}",
            )
        )

    finally:
        if proc is not None:
            stop_server(proc)
        shutil.rmtree(temp_dir, ignore_errors=True)

    passed_count = sum(1 for _, ok, _ in results if ok)
    total_count = len(results)
    for name, ok, detail in results:
        label = "PASS" if ok else "FAIL"
        print(f"[{label}] {name} ({detail})")

    print(f"\nSummary: {passed_count}/{total_count} checks passed.")
    return 0 if passed_count == total_count else 1


if __name__ == "__main__":
    raise SystemExit(run_checks())
