"""Check the Facebook Marketplace create-listing form for changes.

Facebook changes its page layout (HTML) from time to time. When it does,
the poster's selectors (Title, Price, Description, Condition, Category,
Location, Publish button, photo upload) can stop matching — that is what
used to crash the old script.

This script loads the real create-listing form in a browser and lists the
fields it actually finds, then compares them with what poster.py expects.

Run:  python check_form.py [--headed]

Exit codes: 0 = form matches what the code expects.
            1 = form CHANGED — poster.py likely needs new selectors.
            2 = could not reach the form (not logged in / checkpoint).

Output: form-check-report.json in this folder, plus a printed summary.

The scheduled job that runs this script is expected to: on CHANGED, update
the selectors in poster.py, run a syntax check and a --dry-run, commit and
push to GitHub, and tell Jack to rebuild the exe.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
REPORT_PATH = BASE_DIR / "form-check-report.json"
PROFILE_DIR = BASE_DIR / "fb-profile-monitor"
CREATE_URL = "https://www.facebook.com/marketplace/create/item"

# What poster.py needs to find on the form. Each entry: a short name and
# the label/text it looks for. If any of these disappear from the page,
# the report says CHANGED and names the missing one.
EXPECTED = [
    ("title field", "Title"),
    ("price field", "Price"),
    ("description field", "Description"),
    ("condition field", "Condition"),
    ("category field", "Category"),
    ("location field", "Location"),
    ("publish button", "Publish"),
    ("photo upload", "input[type=file]"),
]


def main() -> int:
    from playwright.sync_api import sync_playwright

    report: dict = {"url": CREATE_URL, "found": {}, "missing": [],
                    "status": "unknown", "notes": []}
    with sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=True,
            viewport={"width": 1280, "height": 900},
        )
        page = browser.pages[0] if browser.pages else browser.new_page()
        try:
            try:
                page.goto(CREATE_URL, wait_until="domcontentloaded")
            except Exception as exc:  # noqa: BLE001 - network/proxy failure
                report["status"] = "ERROR"
                report["notes"].append(f"Could not load the form page: {exc}")
                print(f"ERROR — could not load the form page: {exc}")
                return 3
            page.wait_for_timeout(5000)
            url = page.url
            body = page.locator("body").inner_text(timeout=5000).lower()
            if "/login" in url or "checkpoint" in url or "challengepicker" in url \
                    or "log into facebook" in body:
                report["status"] = "LOGIN_REQUIRED"
                report["notes"].append(
                    "Not logged in to Facebook in the monitor profile. "
                    "Log in once with: python check_form.py --headed "
                    "(then complete the login by hand in the window).")
                print("LOGIN_REQUIRED — not logged in to Facebook.")
                return 2
            if "confirm it's you" in body or "choose a way to confirm" in body:
                report["status"] = "LOGIN_REQUIRED"
                report["notes"].append(
                    "Facebook is asking to confirm identity. Complete it by "
                    "hand in the browser, then re-run the check.")
                print("LOGIN_REQUIRED — Facebook identity check is showing.")
                return 2

            for name, label in EXPECTED:
                found = False
                if label.startswith("input["):
                    try:
                        found = page.locator(label).count() > 0
                    except Exception:  # noqa: BLE001
                        found = False
                else:
                    for locator in (
                        page.get_by_label(label, exact=False),
                        page.get_by_placeholder(label),
                        page.get_by_text(label, exact=True),
                        page.get_by_role("button", name=label, exact=False),
                    ):
                        try:
                            if locator.count() > 0:
                                found = True
                                break
                        except Exception:  # noqa: BLE001
                            continue
                report["found"][name] = found
                if not found:
                    report["missing"].append(name)

            # Also record every visible label-like text on the form, so a
            # human (or the next run) can see what replaced a missing field.
            labels = page.locator("label").all_inner_texts()
            report["labels_seen"] = sorted({t.strip() for t in labels if t.strip()})[:60]
            buttons = page.get_by_role("button").all_inner_texts()
            report["buttons_seen"] = sorted({t.strip() for t in buttons if t.strip()})[:40]

            if report["missing"]:
                report["status"] = "CHANGED"
                print("CHANGED — form fields missing: " + ", ".join(report["missing"]))
                return 1
            report["status"] = "OK"
            print("OK — all expected form fields are present.")
            return 0
        finally:
            REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
            browser.close()


if __name__ == "__main__":
    headed = "--headed" in sys.argv
    if headed:
        # Headed run: just open the browser so a human can log in.
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch_persistent_context(
                user_data_dir=str(PROFILE_DIR), headless=False,
                viewport={"width": 1280, "height": 900})
            page = browser.pages[0] if browser.pages else browser.new_page()
            page.goto("https://www.facebook.com/", wait_until="domcontentloaded")
            print("Browser open. Log in to Facebook, then close this window.")
            input("Press Enter after logging in... ")
            browser.close()
        sys.exit(0)
    sys.exit(main())
