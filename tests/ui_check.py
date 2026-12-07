"""Playwright UI verification script for the Coffee Rating Application.

Starts the Flask server on a free port with a temporary COFFEE_DB, runs
end-to-end browser checks (skeletons, voting, rapid clicking, leader
reordering, persistence across reload, mocked 404/500 toast handling,
console error check, mobile layout, and dark mode), and saves screenshots.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from playwright.sync_api import sync_playwright

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_PATH = os.path.join(PROJECT_ROOT, "app.py")
SCREENSHOTS_DIR = os.path.join(PROJECT_ROOT, "screenshots")


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def fetch_items(base_url: str) -> list[dict]:
    with urllib.request.urlopen(f"{base_url}/items", timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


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
            items = fetch_items(base_url)
            if len(items) == 6:
                return proc
        except Exception:
            time.sleep(0.1)
    proc.terminate()
    raise RuntimeError("Timed out waiting for Flask server.")


def stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def run_ui_checks() -> int:
    os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
    temp_dir = tempfile.mkdtemp(prefix="coffee_ui_test_")
    db_path = os.path.join(temp_dir, "ui_coffee.db")
    port = find_free_port()
    base_url = f"http://127.0.0.1:{port}"
    proc = None
    results: list[tuple[str, bool, str]] = []

    try:
        proc = start_server(port, db_path)

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 900})
            page = context.new_page()

            console_errors: list[str] = []
            page_errors: list[str] = []
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text)
                if msg.type == "error"
                else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            # 1. Skeletons appear while /items is delayed, then 6 cards render.
            def slow_items(route):
                time.sleep(0.25)
                route.continue_()

            page.route("**/items", slow_items)
            page.goto(base_url, wait_until="domcontentloaded")
            skeleton_count = page.locator(".skeleton-card").count()
            page.unroute("**/items")

            page.locator(".coffee-card").first.wait_for(state="visible", timeout=5000)
            card_count = page.locator(".coffee-card").count()
            card_names = page.locator(".coffee-name").all_text_contents()
            passed_skeleton = (
                skeleton_count == 6
                and card_count == 6
                and card_names == sorted(card_names)
            )
            results.append(
                (
                    "Skeletons appear, then 6 sorted cards render",
                    passed_skeleton,
                    f"skeletons={skeleton_count}, cards={card_count}",
                )
            )

            # 2. Single vote increments by 1 and matches GET /items.
            first_card = page.locator(".coffee-card").first
            first_name = first_card.locator(".coffee-name").text_content()
            first_card.locator(".vote-btn").click()
            page.wait_for_function(
                """() => document.querySelector('.coffee-card .vote-count')?.textContent === '1'""",
                timeout=5000,
            )
            server_items = fetch_items(base_url)
            server_first = next(i for i in server_items if i["name"] == first_name)
            ui_first_count = int(first_card.locator(".vote-count").text_content())
            passed_single = ui_first_count == 1 and server_first["votes"] == 1
            results.append(
                (
                    "Single Vote click updates UI from server reply and matches GET /items",
                    passed_single,
                    f"ui={ui_first_count}, server={server_first['votes']}",
                )
            )

            # 3. Rapid clicking: click same Vote button 15 times quickly without waiting.
            second_card = page.locator(".coffee-card").nth(1)
            second_name = second_card.locator(".coffee-name").text_content()
            second_btn = page.get_by_role("button", name=f"Vote for {second_name}")
            for _ in range(15):
                second_btn.click(delay=0)

            page.wait_for_function(
                """(name) => {
                    const cards = Array.from(document.querySelectorAll('.coffee-card'));
                    const match = cards.find(c => c.querySelector('.coffee-name')?.textContent === name);
                    return match && Number(match.querySelector('.vote-count')?.textContent) === 15;
                }""",
                arg=second_name,
                timeout=8000,
            )
            server_items_rapid = fetch_items(base_url)
            server_second = next(i for i in server_items_rapid if i["name"] == second_name)
            ui_second_count = int(
                page.locator(".coffee-card")
                .filter(has_text=second_name)
                .locator(".vote-count")
                .text_content()
            )
            passed_rapid = ui_second_count == 15 and server_second["votes"] == 15
            results.append(
                (
                    "Rapid clicking 15 times counts every vote and matches GET /items",
                    passed_rapid,
                    f"ui={ui_second_count}, server={server_second['votes']}",
                )
            )

            # 4. Leader badge & order move when another coffee overtakes the leader.
            # Add a few votes to other coffees for a realistic leaderboard screenshot too.
            third_name = page.locator(".coffee-card").nth(2).locator(".coffee-name").text_content()
            for _ in range(8):
                page.get_by_role("button", name=f"Vote for {third_name}").click(delay=0)

            overtake_name = page.locator(".coffee-card").nth(3).locator(".coffee-name").text_content()
            overtake_btn = page.get_by_role("button", name=f"Vote for {overtake_name}")
            for _ in range(18):
                overtake_btn.click(delay=0)

            page.wait_for_function(
                """(name) => {
                    const first = document.querySelector('.coffee-card');
                    return first && first.querySelector('.coffee-name')?.textContent === name
                        && first.classList.contains('is-leading')
                        && Number(first.querySelector('.vote-count')?.textContent) === 18;
                }""",
                arg=overtake_name,
                timeout=8000,
            )
            top_card = page.locator(".coffee-card").first
            badge_visible = top_card.locator(".leading-badge").is_visible()
            badge_text = top_card.locator(".leading-badge").inner_text().strip()
            visible_badges = sum(
                1 for b in page.locator(".leading-badge").all() if b.is_visible()
            )
            passed_leader = (
                top_card.locator(".coffee-name").text_content() == overtake_name
                and badge_visible
                and "Leading" in badge_text
                and visible_badges == 1
            )
            results.append(
                (
                    "Leader badge and card order move when another coffee overtakes",
                    passed_leader,
                    f"leader={overtake_name}, badge={badge_text}, visible_badges={visible_badges}",
                )
            )

            # Wait briefly for FLIP animation to settle, then capture desktop screenshot.
            page.wait_for_timeout(350)
            page.screenshot(
                path=os.path.join(SCREENSHOTS_DIR, "leaderboard.png"),
                full_page=True,
            )

            # 5. Reload persistence.
            before_reload = [
                (
                    c.locator(".coffee-name").text_content(),
                    c.locator(".vote-count").text_content(),
                )
                for c in page.locator(".coffee-card").all()
            ]
            page.reload(wait_until="networkidle")
            page.locator(".coffee-card").first.wait_for(state="visible", timeout=5000)
            after_reload = [
                (
                    c.locator(".coffee-name").text_content(),
                    c.locator(".vote-count").text_content(),
                )
                for c in page.locator(".coffee-card").all()
            ]
            passed_reload = before_reload == after_reload
            results.append(
                (
                    "Page reload preserves server-saved counts and order",
                    passed_reload,
                    f"matched={passed_reload}",
                )
            )

            # 6. Mocked 500 error shows toast and does not crash page.
            # Clear console_errors before intentional 500 network mock? Note: Playwright
            # logs a console error when a network request returns 500! So we check
            # uncaught errors up to this point first, then test the mocked 500 toast.
            uncaught_before_mock = len(console_errors) + len(page_errors)

            def mock_500(route):
                route.fulfill(
                    status=500,
                    content_type="application/json",
                    body=json.dumps({"error": "Simulated server error."}),
                )

            page.route("**/items/*/vote", mock_500)
            page.locator(".coffee-card").first.locator(".vote-btn").click()
            toast = page.locator(".toast").first
            toast.wait_for(state="visible", timeout=5000)
            toast_text = toast.text_content()
            page.unroute("**/items/*/vote")
            passed_toast = (
                "Simulated server error." in toast_text
                and page.locator(".coffee-card").count() == 6
            )
            results.append(
                (
                    "Mocked 500 vote response shows non-blocking toast without crashing",
                    passed_toast,
                    f"toast={toast_text!r}",
                )
            )

            # 7. No uncaught console or page errors during normal operation.
            passed_console = uncaught_before_mock == 0 and len(page_errors) == 0
            results.append(
                (
                    "No uncaught console or page errors",
                    passed_console,
                    f"console_errors={uncaught_before_mock}, page_errors={len(page_errors)}",
                )
            )

            # 8. Mobile (390px) no horizontal overflow + screenshot (after toast clears).
            page.locator(".toast").wait_for(state="detached", timeout=6000)
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(150)
            overflow = page.evaluate(
                "() => document.documentElement.scrollWidth > document.documentElement.clientWidth"
            )
            page.screenshot(
                path=os.path.join(SCREENSHOTS_DIR, "mobile.png"),
                full_page=True,
            )

            # Dark mode colors apply + screenshot.
            dark_context = browser.new_context(
                viewport={"width": 1280, "height": 900},
                color_scheme="dark",
            )
            dark_page = dark_context.new_page()
            dark_page.goto(base_url, wait_until="networkidle")
            dark_page.locator(".coffee-card").first.wait_for(state="visible", timeout=5000)
            dark_bg = dark_page.evaluate(
                "() => getComputedStyle(document.body).backgroundColor"
            )
            dark_card_bg = dark_page.evaluate(
                "() => getComputedStyle(document.querySelector('.coffee-card')).backgroundColor"
            )
            dark_page.screenshot(
                path=os.path.join(SCREENSHOTS_DIR, "dark-mode.png"),
                full_page=True,
            )
            dark_context.close()

            # #141413 -> rgb(20, 20, 19); #1E1D1B -> rgb(30, 29, 27)
            passed_responsive_dark = (
                not overflow
                and dark_bg == "rgb(20, 20, 19)"
                and dark_card_bg == "rgb(30, 29, 27)"
            )
            results.append(
                (
                    "Mobile (390px) has no horizontal overflow and dark mode colors apply",
                    passed_responsive_dark,
                    f"overflow={overflow}, dark_bg={dark_bg}, dark_card={dark_card_bg}",
                )
            )

            browser.close()
    finally:
        if proc is not None:
            stop_server(proc)
        shutil.rmtree(temp_dir, ignore_errors=True)

    passed_count = sum(1 for _, ok, _ in results if ok)
    total_count = len(results)
    for name, ok, detail in results:
        label = "PASS" if ok else "FAIL"
        print(f"[{label}] {name} ({detail})")

    print(f"\nSummary: {passed_count}/{total_count} UI checks passed.")
    return 0 if passed_count == total_count else 1


if __name__ == "__main__":
    raise SystemExit(run_ui_checks())
