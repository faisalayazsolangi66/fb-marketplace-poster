"""
FB Marketplace Poster — upload products from a CSV to Facebook Marketplace.

Runs on YOUR computer (localhost). It opens a real Chromium browser with a
saved profile, so you log in to Facebook once by hand and the tool reuses
that session. Then it reads the CSV row by row and creates one Marketplace
listing per product: title, price, description, photos (downloaded from the
URLs in the CSV), condition, category and location.

This file is the engine. It works from the command line AND from the
graphical app (gui.py) — the GUI just calls run_poster() in this file.

Command line:
    python poster.py --csv database/products.csv --login-only  (log in once)
    python poster.py --csv database/products.csv --limit 2     (test 2)
    python poster.py --csv database/products.csv               (full run)
    python poster.py --outlet marietta                         (one outlet)
    python poster.py --outlet marietta --daily-limit 5         (max 5 today)

One build, every outlet: the exe is built once (build.bat) and every outlet
is just a small settings file in outlets/. No rebuild per outlet.

Resume: every posted listing is saved in state-<outlet>.json right after it
goes up, together with how many were posted today. If the tool crashes or
you stop it, the next run skips everything already posted and continues
with the next product — and it remembers today's count, so the daily
limit is kept even across restarts.

CSV columns (header row required):
    action, sleep, address, category, condition, title, price, images, description
- images: one or more URLs separated by " | " (pipe). At least 1 working
  photo is required per listing.
- price: "699" or "$699.00" both work.
- condition: mapped in config.json (0 = New, 1 = Used - Like New,
  2 = Used - Good). Change the mapping there if your file means otherwise.
- address: city, e.g. "Marietta" or "Roswell" (", Georgia" is appended
  automatically — see config.json).
- category: the CSV value is noted in the log; the Marketplace category used
  is config.json "category" (default "Furniture", which is where vanities go).
- action: only rows with action "post" are posted; anything else is skipped.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import random
import re
import sys
import time
from datetime import date
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
OUTLETS_DIR = BASE_DIR / "outlets"
DATABASE_DIR = BASE_DIR / "database"
SHOTS_DIR = BASE_DIR / "screenshots"

# If a portable browsers/ folder sits next to the exe/script, use it so the
# tool works on PCs without Python/Playwright installed.
if (BASE_DIR / "browsers").exists():
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(BASE_DIR / "browsers"))


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
def load_config() -> dict:
    with open(CONFIG_PATH, encoding="utf-8") as fh:
        return json.load(fh)


def list_outlets() -> list[str]:
    OUTLETS_DIR.mkdir(exist_ok=True)
    return sorted(p.stem for p in OUTLETS_DIR.glob("*.json")
                  if not p.stem.startswith("_"))


def load_outlet(name: str) -> dict:
    """Load outlets/<name>.json (plain name, or a path to a JSON file)."""
    path = Path(name)
    if not path.exists():
        path = OUTLETS_DIR / f"{name}.json"
    if not path.exists():
        raise FileNotFoundError(
            f"Outlet not found: {name} (looked for {path}). "
            "Create it from outlets/_template.json or use the GUI's Add outlet.")
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    data["_file"] = str(path)
    return data


def list_csvs() -> list[str]:
    DATABASE_DIR.mkdir(exist_ok=True)
    return sorted(p.name for p in DATABASE_DIR.glob("*.csv"))


def load_state(state_path: Path) -> dict:
    if state_path.exists():
        with open(state_path, encoding="utf-8") as fh:
            state = json.load(fh)
    else:
        state = {}
    state.setdefault("posted", {})
    state.setdefault("failed", {})
    state.setdefault("daily", {})  # {"2026-12-08": 3}
    return state


def save_state(state_path: Path, state: dict) -> None:
    with open(state_path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)


def today_str() -> str:
    return date.today().isoformat()


def clean_price(raw: str) -> str:
    """'$699.00 ' -> '699'; '699' -> '699'. Marketplace takes whole dollars."""
    text = (raw or "").strip().replace("$", "").replace(",", "")
    try:
        return str(int(round(float(text))))
    except ValueError:
        return text


def parse_images(raw: str) -> list[str]:
    urls = []
    for part in (raw or "").split("|"):
        url = part.strip()
        if url.startswith("http"):
            urls.append(url)
    # De-duplicate, keep order.
    return list(dict.fromkeys(urls))


def read_products(csv_path: Path) -> list[dict]:
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        rows = []
        for i, row in enumerate(reader, start=2):  # line 1 is the header
            row = {(k or "").strip(): (v or "") for k, v in row.items() if k}
            if not row.get("title"):
                continue
            rows.append({
                "row": i,
                "action": (row.get("action") or "").strip().lower(),
                "sleep": row.get("sleep") or "10",
                "address": (row.get("address") or "").strip(),
                "category_csv": (row.get("category") or "").strip(),
                "condition_raw": (row.get("condition") or "").strip(),
                "title": row.get("title", "").strip(),
                "price": clean_price(row.get("price", "")),
                "images": parse_images(row.get("images", "")),
                "description": (row.get("description") or "").strip(),
            })
        return rows


def download_images(product: dict, cfg: dict, images_dir: Path) -> list[Path]:
    """Download a product's photos. Returns the local files that worked."""
    folder = images_dir / f"row-{product['row']}"
    folder.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    timeout = cfg.get("image_timeout_seconds", 30)
    for idx, url in enumerate(product["images"][: cfg.get("max_photos", 10)], start=1):
        dest = folder / f"{idx}.jpg"
        if dest.exists() and dest.stat().st_size > 5000:
            saved.append(dest)
            continue
        try:
            resp = requests.get(url, timeout=timeout,
                                headers={"User-Agent": "Mozilla/5.0"})
            if resp.status_code == 200 and len(resp.content) > 5000:
                dest.write_bytes(resp.content)
                saved.append(dest)
            else:
                print(f"    ! photo {idx} bad ({resp.status_code}, "
                      f"{len(resp.content)} bytes): {url[:90]}")
        except Exception as exc:  # noqa: BLE001 - report and move on
            print(f"    ! photo {idx} failed: {exc} — {url[:90]}")
    return saved


# --------------------------------------------------------------------------- #
# Browser work (Playwright, imported lazily so --dry-run works without it)
# --------------------------------------------------------------------------- #
def open_browser(profile_dir: Path, headed: bool):
    from playwright.sync_api import sync_playwright

    pw = sync_playwright().start()
    browser = pw.chromium.launch_persistent_context(
        user_data_dir=str(profile_dir),
        headless=not headed,
        viewport={"width": 1280, "height": 900},
        args=["--disable-blink-features=AutomationControlled"],
    )
    return pw, browser


def is_logged_in(page) -> bool:
    page.goto("https://www.facebook.com/", wait_until="domcontentloaded")
    page.wait_for_timeout(3000)
    url = page.url
    if "/login" in url or "checkpoint" in url or "challengepicker" in url:
        return False
    # The top bar search box only exists when signed in.
    try:
        page.get_by_placeholder("Search Facebook").first.wait_for(timeout=5000)
        return True
    except Exception:  # noqa: BLE001
        return "facebook.com" in url and "/login" not in url


def wait_for_human_check(page, log=print) -> None:
    """Pause when Facebook asks to confirm identity; resume on Enter."""
    body = page.locator("body").inner_text(timeout=5000).lower()
    if "confirm it's you" in body or "choose a way to confirm" in body:
        log("\n  !! Facebook is asking to confirm it's you.")
        log("     Complete the check in the browser window, then press Enter here.")
        input("     Press Enter when you are past the check... ")
        page.wait_for_timeout(2000)


def fill_text(page, label: str, value: str, log=print) -> bool:
    """Fill a labelled textbox, trying the label then a placeholder fallback."""
    try:
        field = page.get_by_label(label, exact=False).first
        field.click(timeout=5000)
        field.fill(value)
        return True
    except Exception:  # noqa: BLE001
        pass
    try:
        field = page.get_by_placeholder(label).first
        field.click(timeout=5000)
        field.fill(value)
        return True
    except Exception as exc:  # noqa: BLE001
        log(f"    ! could not fill '{label}': {exc}")
        return False


def pick_option(page, field_label: str, option: str, log=print) -> bool:
    """Open a dropdown/combobox labelled field_label and choose option."""
    try:
        field = page.get_by_label(field_label, exact=False).first
        field.click(timeout=5000)
        page.wait_for_timeout(800)
    except Exception:  # noqa: BLE001
        # Some fields are buttons with the label as text.
        try:
            page.get_by_text(field_label, exact=True).first.click(timeout=5000)
            page.wait_for_timeout(800)
        except Exception as exc:  # noqa: BLE001
            log(f"    ! could not open '{field_label}': {exc}")
            return False
    for locator in (
        page.get_by_role("option", name=option, exact=False),
        page.get_by_text(option, exact=True),
    ):
        try:
            locator.first.click(timeout=4000)
            return True
        except Exception:  # noqa: BLE001
            continue
    log(f"    ! option '{option}' not found under '{field_label}'")
    return False


def resolve_category(page, candidates: list[str], log=print) -> str | None:
    """Pick the best matching Marketplace category.

    Facebook renames and reshuffles its categories. Instead of trusting one
    fixed name, try each candidate in order — "Vanities" first, then
    "Bathroom Vanities", then "Furniture" and so on — and use the first one
    Facebook actually offers. The list lives in config.json
    ("category_candidates") so it can be updated without touching code.
    Returns the name that was picked, or None.
    """
    for cand in candidates:
        try:
            field = page.get_by_label("Category", exact=False).first
            field.click(timeout=5000)
            page.wait_for_timeout(600)
            try:
                search = page.get_by_placeholder("Search").first
                search.fill(cand)
                page.wait_for_timeout(800)
            except Exception:  # noqa: BLE001
                pass
            for locator in (
                page.get_by_role("option", name=cand, exact=False),
                page.get_by_text(cand, exact=True),
            ):
                try:
                    locator.first.click(timeout=3000)
                    log(f"    category: {cand}")
                    return cand
                except Exception:  # noqa: BLE001
                    continue
        except Exception:  # noqa: BLE001
            continue
        try:
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
        except Exception:  # noqa: BLE001
            pass
    log("    ! no matching category found — tried: " + ", ".join(candidates))
    return None


def post_one(page, product: dict, photos: list[Path], cfg: dict,
             log=print) -> str | None:
    """Create one listing. Returns the listing URL on success, else None."""
    page.goto(cfg.get("create_url",
                      "https://www.facebook.com/marketplace/create/item"),
              wait_until="domcontentloaded")
    page.wait_for_timeout(2500)
    wait_for_human_check(page, log)
    SHOTS_DIR.mkdir(exist_ok=True)

    # --- Photos ---------------------------------------------------------- #
    try:
        file_input = page.locator('input[type="file"][accept*="image"]').first
        file_input.set_input_files([str(p) for p in photos])
        page.wait_for_timeout(3000)
    except Exception as exc:  # noqa: BLE001
        log(f"    ! photo upload failed: {exc}")
        page.screenshot(path=str(SHOTS_DIR / f"row-{product['row']}-photos.png"))
        return None

    # --- Title / Price / Description ------------------------------------- #
    if not fill_text(page, "Title", product["title"], log):
        return None
    if not fill_text(page, "Price", product["price"], log):
        return None
    if product["description"]:
        fill_text(page, "Description", product["description"], log)

    # --- Condition -------------------------------------------------------- #
    condition = cfg.get("condition_map", {}).get(
        product["condition_raw"], product["condition_raw"] or "New")
    pick_option(page, "Condition", condition, log)

    # --- Category --------------------------------------------------------- #
    # Facebook renames categories; try each candidate until one matches.
    candidates = cfg.get("category_candidates") or [cfg.get("category", "Furniture")]
    if not resolve_category(page, candidates, log):
        log("    ! continuing without a category")

    # --- Location --------------------------------------------------------- #
    location = product["address"]
    suffix = cfg.get("default_location_suffix", "")
    if location and suffix and not location.endswith("Georgia"):
        location = location + suffix
    if location:
        try:
            loc = page.get_by_label("Location", exact=False).first
            loc.click(timeout=5000)
            loc.fill(location)
            page.wait_for_timeout(1500)
            page.get_by_role("option").first.click(timeout=5000)
            page.wait_for_timeout(800)
        except Exception as exc:  # noqa: BLE001
            log(f"    ! location '{location}' not set: {exc}")

    # --- Publish ---------------------------------------------------------- #
    wait_for_human_check(page, log)
    try:
        page.get_by_role("button", name="Publish", exact=False).first.click(timeout=5000)
    except Exception as exc:  # noqa: BLE001
        log(f"    ! Publish button not found: {exc}")
        page.screenshot(path=str(SHOTS_DIR / f"row-{product['row']}-publish.png"))
        return None

    try:
        page.wait_for_url("**/marketplace/item/**",
                          timeout=cfg.get("publish_wait_seconds", 20) * 1000)
        return page.url
    except Exception:  # noqa: BLE001
        # Sometimes it stays on the form while the listing goes to review.
        page.wait_for_timeout(5000)
        body = page.locator("body").inner_text(timeout=5000).lower()
        if "pending review" in body or "your listing" in body:
            return page.url
        page.screenshot(path=str(SHOTS_DIR / f"row-{product['row']}-after-publish.png"))
        log("    ! publish did not confirm — check the screenshot")
        return None


def get_stats() -> list[dict]:
    """Per-outlet reporting for the dashboard: totals, posted, today, left."""
    stats: list[dict] = []
    for outlet in list_outlets():
        try:
            o = load_outlet(outlet)
        except Exception:  # noqa: BLE001
            continue
        csv_name = o.get("csv", "")
        total = 0
        if csv_name:
            try:
                products = read_products(resolve(csv_name))
                rows = [p for p in products if p["action"] == "post"]
                address_filter = (o.get("address_filter") or "").strip().lower()
                if address_filter:
                    rows = [p for p in rows
                            if address_filter in p["address"].lower()]
                total = len(rows)
            except Exception:  # noqa: BLE001
                total = 0
        state = load_state(BASE_DIR / (o.get("state_file")
                                       or f"state-{outlet}.json"))
        posted_items = state.get("posted", {})
        stats.append({
            "outlet": outlet,
            "name": o.get("name", outlet),
            "csv": Path(csv_name).name if csv_name else "—",
            "total": total,
            "posted": len(posted_items),
            "today": int(state.get("daily", {}).get(today_str(), 0)),
            "remaining": max(0, total - len(posted_items)),
            "failed": len(state.get("failed", {})),
            "daily_limit": int(o.get("daily_limit") or 0),
            "posted_items": posted_items,
            "failed_items": state.get("failed", {}),
        })
    return stats


# --------------------------------------------------------------------------- #
# The run — used by the CLI and by the GUI
# --------------------------------------------------------------------------- #
def resolve(p: str, base: Path = BASE_DIR) -> Path:
    path = Path(p)
    return path if path.is_absolute() or path.exists() else base / path


def run_poster(csv_path=None, outlet_name=None, limit=0, daily_limit=0,
               dry_run=False, login_only=False, headed=True, sleep_mult=1.0,
               start_row=0, log=print, progress=None,
               stop_check=lambda: False):
    """Post products. Returns a result dict.

    progress(done, total, posted_today, daily_limit) is called after each item
    so a GUI can update its bar. stop_check() is polled between items.
    daily_limit caps how many listings go up today (0 = no cap). The count
    is kept in the outlet's state file, so it survives crashes and restarts.
    """
    def emit(*a, **k):
        if progress:
            progress(*a, **k)

    cfg = load_config()
    outlet: dict = {}
    outlet_slug = "default"
    if outlet_name:
        outlet_slug = re.sub(r"[^A-Za-z0-9_-]", "_", outlet_name)
        outlet = load_outlet(outlet_name)
        for key in ("category", "condition_map", "default_location_suffix",
                    "create_url", "delivery", "max_photos", "min_photos",
                    "daily_limit"):
            if key in outlet:
                cfg[key] = outlet[key]
        log(f"Outlet: {outlet.get('name', outlet_name)}")
        if not daily_limit:
            daily_limit = int(outlet.get("daily_limit") or 0)

    if csv_path is None:
        csv_path = outlet.get("csv", "") if outlet else ""
    csv_path = resolve(str(csv_path)) if csv_path else Path()
    if not csv_path.exists():
        log("CSV not found. Pick a CSV in the GUI or pass --csv file.csv.")
        return {"ok": False, "reason": "csv not found"}

    profile_dir = BASE_DIR / (outlet.get("profile_dir") or f"fb-profile-{outlet_slug}")
    state_path = BASE_DIR / (outlet.get("state_file") or f"state-{outlet_slug}.json")
    images_dir = BASE_DIR / (outlet.get("images_dir") or "images")

    products = read_products(csv_path)
    to_post = [p for p in products if p["action"] == "post"]
    address_filter = (outlet.get("address_filter") or "").strip().lower()
    if address_filter:
        before = len(to_post)
        to_post = [p for p in to_post if address_filter in p["address"].lower()]
        log(f"Address filter '{outlet['address_filter']}': "
            f"{len(to_post)} of {before} rows belong to this outlet")
    log(f"CSV: {csv_path.name} — {len(products)} products, "
        f"{len(to_post)} to post for this outlet")
    if not to_post:
        return {"ok": True, "posted_now": 0, "reason": "nothing to post"}

    state = load_state(state_path)
    today = today_str()
    posted_today = int(state.get("daily", {}).get(today, 0))
    already = set(state.get("posted", {}))
    pending = [p for p in to_post
               if p["title"] not in already and p["row"] >= start_row]
    if daily_limit and daily_limit > 0:
        remaining = max(0, daily_limit - posted_today)
        log(f"Daily limit: {daily_limit} per day — already posted {posted_today} "
            f"today, {remaining} left")
        pending = pending[:remaining]
        if not pending and posted_today >= daily_limit:
            return {"ok": True, "posted_now": 0, "posted_today": posted_today,
                    "daily_limit": daily_limit,
                    "reason": "daily limit reached"}
    if limit:
        pending = pending[:limit]
    log(f"Already posted (skipped): {len(already)} — to do now: {len(pending)}")
    emit(0, len(pending), posted_today, daily_limit)

    if dry_run:
        ok = 0
        for p in pending:
            if stop_check():
                break
            photos = download_images(p, cfg, images_dir)
            status = "OK" if len(photos) >= cfg.get("min_photos", 1) else "NO PHOTOS"
            log(f"  row {p['row']}: {p['title'][:60]} | ${p['price']} | "
                f"{p['address']} | {len(photos)}/{len(p['images'])} photos — {status}")
            ok += 1 if status == "OK" else 0
        log(f"Dry run done: {ok}/{len(pending)} ready to post.")
        return {"ok": True, "posted_now": 0, "reason": "dry run"}

    pw, browser = open_browser(profile_dir, headed=headed)
    page = browser.new_page() if browser.pages == [] else browser.pages[0]
    posted_now = 0
    failed_streak = 0
    stopped = False
    try:
        if not is_logged_in(page):
            log("\nYou are not logged in to Facebook in this browser.")
            log("Log in now in the browser window, then press Enter here.")
            input("Press Enter after logging in... ")
            if not is_logged_in(page):
                log("Still not logged in. Exiting — run again after logging in.")
                return {"ok": False, "reason": "not logged in"}
        log("Logged in to Facebook. Starting posts...\n")
        if login_only:
            log("Login saved. Close the browser window when ready.")
            return {"ok": True, "posted_now": 0, "reason": "login saved"}

        for idx, product in enumerate(pending, start=1):
            if stop_check():
                log("Stopped by you — progress is saved, re-run to continue.")
                stopped = True
                break
            log(f"[{idx}/{len(pending)}] row {product['row']}: "
                f"{product['title'][:70]} — ${product['price']}")
            photos = download_images(product, cfg, images_dir)
            if len(photos) < cfg.get("min_photos", 1):
                log("    ! skipped — no usable photos")
                state.setdefault("failed", {})[product["title"]] = "no photos"
                save_state(state_path, state)
                failed_streak += 1
            else:
                url = post_one(page, product, photos, cfg, log)
                if url:
                    log(f"    posted: {url}")
                    state.setdefault("posted", {})[product["title"]] = url
                    state.setdefault("daily", {})[today] = \
                        int(state["daily"].get(today, 0)) + 1
                    posted_today += 1
                    save_state(state_path, state)
                    posted_now += 1
                    failed_streak = 0
                else:
                    log("    ! failed — see screenshots/ for what the page showed")
                    state.setdefault("failed", {})[product["title"]] = "publish failed"
                    save_state(state_path, state)
                    failed_streak += 1
            emit(idx, len(pending), posted_today, daily_limit)

            if failed_streak >= 3:
                log("\n3 failures in a row — stopping so nothing gets flagged. "
                    "Fix the issue and re-run; posted rows are remembered.")
                stopped = True
                break

            if daily_limit and posted_today >= daily_limit:
                log(f"\nDaily limit reached ({daily_limit} today). "
                    "Come back tomorrow — the rest will continue from here.")
                stopped = True
                break

            if idx < len(pending):
                try:
                    sleep_s = float(product["sleep"]) * sleep_mult
                except ValueError:
                    sleep_s = 10
                sleep_s += random.uniform(0, 5)  # small human-like jitter
                log(f"    waiting {sleep_s:.0f}s before the next one...")
                waited = 0.0
                while waited < sleep_s:
                    if stop_check():
                        stopped = True
                        break
                    time.sleep(min(1.0, sleep_s - waited))
                    waited += 1.0
                if stopped:
                    log("Stopped by you — progress is saved, re-run to continue.")
                    break

        log(f"\nDone. Posted this run: {posted_now}. "
            f"Total posted overall: {len(state.get('posted', {}))}.")
        return {"ok": True, "posted_now": posted_now,
                "posted_today": posted_today, "daily_limit": daily_limit,
                "total_posted": len(state.get("posted", {})),
                "stopped": stopped}
    finally:
        browser.close()
        pw.stop()


def main() -> int:
    ap = argparse.ArgumentParser(description="Post CSV products to Facebook Marketplace")
    ap.add_argument("--csv", help="CSV file with the products")
    ap.add_argument("--outlet", help="Outlet name (outlets/<name>.json) — "
                    "each outlet has its own CSV, location and Facebook login")
    ap.add_argument("--limit", type=int, default=0, help="Post at most N listings (0 = all)")
    ap.add_argument("--daily-limit", type=int, default=0,
                    help="Max listings per day (0 = no cap)")
    ap.add_argument("--dry-run", action="store_true",
                    help="Validate the CSV and download photos only — post nothing")
    ap.add_argument("--login-only", action="store_true",
                    help="Open the browser so you can log in, then exit")
    ap.add_argument("--headless", action="store_true", help="Run the browser hidden")
    ap.add_argument("--start-row", type=int, default=0,
                    help="Skip CSV rows before this row number")
    ap.add_argument("--sleep-mult", type=float, default=1.0,
                    help="Multiply the CSV sleep seconds (e.g. 2 = twice as slow)")
    args = ap.parse_args()
    result = run_poster(
        csv_path=args.csv, outlet_name=args.outlet, limit=args.limit,
        daily_limit=args.daily_limit, dry_run=args.dry_run,
        login_only=args.login_only, headed=not args.headless,
        sleep_mult=args.sleep_mult, start_row=args.start_row)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
