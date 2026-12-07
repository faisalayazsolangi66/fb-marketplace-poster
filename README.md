# FB Marketplace Poster

Post products from a CSV file to Facebook Marketplace, from your own computer.
It opens a real Chrome browser, uses the Facebook login **you** do by hand,
and creates one listing per product: title, price, description, photos,
condition, category and location.

No commands needed — it is a normal app window: pick a CSV, pick an outlet,
choose how many items per day, press **Start posting**.

## One build, all 4 outlets

The app is built **once**. Every outlet is just a small settings file in
`outlets/` — no separate build per outlet, ever.

- `outlets/marietta.json` — already made (90 vanities, Marietta)
- `outlets/roswell.json` — already made (78 vanities, Roswell)
- Outlets 3 and 4: in the app, press **Add outlet…**, type the name and
  the city as written in the CSV. Done — no rebuild, no reinstall.

Each outlet keeps **its own** Facebook login (`fb-profile-<outlet>/`)
and **its own** posted list (`state-<outlet>.json`), and only posts the
CSV rows matching its own city — outlets never post each other's products.

## Setup (one time, on one Windows PC)

1. Copy this whole folder to the PC, e.g. `C:\fb-poster\`.
2. Install Python from https://www.python.org/downloads/ — **tick
   "Add python.exe to PATH"** during install.
3. Double-click **`build.bat`**. It installs the packages, builds
   `dist\FBPoster.exe`, downloads Chromium, and copies the browser into
   a `browsers\` folder so the app is portable.
4. That PC no longer needs Python afterwards — the exe is standalone.

## Using the app

1. Double-click **`FBPoster.exe`** (or `dist\FBPoster.exe` after the build).
2. **Step 1 — Product database:** your CSVs live in the `database/`
   folder. The vanity file is already there. To add a new one, press
   **Upload new CSV…** and pick the file — it is copied into the
   database and appears in the list. **The CSV you pick here is the one
   used when you press Start** — the app shows its name in the log when
   a run begins, so you always know which file is posting.
3. **Step 2 — Outlet:** pick the outlet. First time for an outlet, press
   **Facebook login** and log in to that outlet's Facebook account in the
   browser window that opens. The login is saved — you do it once.
4. **Step 3 — How many per day:** set the number, e.g. 3, 5 or 6. The app
   posts at most that many today, then stops by itself and continues
   tomorrow from exactly where it stopped.
5. Press **Start posting**. Watch the progress and the log. Press **Stop**
   any time — progress is saved.

## Dashboard (reporting)

The **Dashboard** tab shows, one row per outlet: which CSV it uses, how
many products there are, how many are posted, how many went up today,
how many are left, how many failed, and the per-day limit. Click an
outlet row to see its posted listings with their Marketplace links
(double-click a link to copy it). **Export report (CSV)…** saves the
whole report to a file you can share or keep.

## Facebook keeps changing its form — how this stays working

Facebook renames its Marketplace categories and moves fields around.
Two things protect against that:

1. **Smart categories.** The app does not trust one fixed category name.
   It tries, in order: Vanities → Bathroom Vanities → Furniture →
   Home Goods → Bathroom, and uses the first one Facebook actually
   offers. The list is in `config.json` (`category_candidates`) — add a
   name there if Facebook introduces a new one.
2. **Daily form check.** A scheduled check loads the real Marketplace
   create-listing form and compares its fields (Title, Price,
   Description, Condition, Category, Location, Publish, photo upload)
   with what the code expects (`check_form.py`). If Facebook changed
   something, the code is updated and pushed to GitHub, and you are told
   to rebuild the exe. That is the fix for the old problem where a
   Facebook update crashed the script with no warning.

GitHub repo (the code lives here — pull or download to rebuild):
https://github.com/faisalayazsolangi66/fb-marketplace-poster

Rebuild after an update: copy the changed files (or `git pull` if you
cloned it), run `build.bat` again, and copy the new `dist\FBPoster.exe`
to the outlet PCs.

## If it crashes or stops

Just start it again. Everything is remembered in `state-<outlet>.json`:
which products were posted (with their listing links) and how many went
up today. The next run **skips everything already posted** and continues
with the next product — and today's count is kept, so the daily limit
still holds even after a crash or restart.

## If Facebook asks "confirm it's you"

The app pauses and waits. Complete the check in the browser window
yourself (passkey / Google prompt on your phone), then press Enter in the
window it asks you in, and it carries on. This is normal — Facebook does
it when a new browser signs in.

## Your files

- `database/FB_Poster_Vanities_3.23.26.csv` — 168 vanities, prices like
  `699`, promo code **FB10**, cities `Marietta` / `Roswell`. **Use this one.**
- The `10.4.25` file (same 168 vanities, prices like `$699.00`, promo
  code **FB15**) is not included — press **Upload new CSV…** and pick it
  if FB15 is the current offer.
- `FB_Poster_Vanities_3.23.26.UTF_Test_i_image_only.csv` — only 12 real
  rows, a test file. Not for a full run.

Listings go to **Furniture** category, condition **New** (the CSV `0` =
New, `1` = Used - Like New, `2` = Used - Good — change the mapping in
`config.json` if that is wrong for your file), location Marietta or
Roswell, Georgia, with 4–12 photos each from globalvaluesupply.com.

## Copying it to the other outlet PCs

Copy the **whole folder** to each outlet PC:

```text
fb-poster\
  FBPoster.exe            (from dist\, after the build)
  outlets\                (marietta.json, roswell.json, ...)
  database\               (your CSVs)
  browsers\               (Chromium, copied by build.bat)
  config.json
```

On each PC: double-click `FBPoster.exe`, pick that outlet, press
**Facebook login** once with that outlet's account, then Start.

## Be careful with

- **Don't post all 168 in one go on day one.** Facebook flags accounts
  that suddenly list hundreds of items. Start with 2, then use the daily
  limit (3–6 a day is sensible). The app waits the CSV's own `sleep`
  seconds (10s) between listings.
- **Facebook changes its page layout sometimes.** If a step fails, check
  `screenshots/` — the fix is usually a changed button label in
  `poster.py` (search for `get_by_label` / `get_by_role`).
- **Listings go to review.** A posted listing is not visible to buyers
  until Facebook approves it. The app saves the listing link either way.
- **The app stops after 3 failures in a row** instead of hammering on.
  Fix the problem, re-run, and it resumes where it left off.
- This automates the same clicks you would do by hand, in your own
  logged-in browser. It does not use any Facebook API or fake account.

## For the technically curious (command line still works)

```bat
python poster.py --outlet marietta --login-only
python poster.py --outlet marietta --daily-limit 5 --limit 2
python poster.py --outlet marietta --daily-limit 5
python poster.py --csv database/other.csv --dry-run
```

## Files in this folder

- `FBPoster.exe` — the app (after running build.bat; in `dist/`)
- `gui.py` — the app window; `poster.py` — the posting engine
- `config.json` — category, condition mapping, location, photo limits
- `requirements.txt` — Python packages to install
- `outlets/` — one settings file per outlet
- `database/` — your product CSVs (upload new ones from the app)
- `state-<outlet>.json` — created on first run (posted/failed + daily counts)
- `settings.json` — created by the app (remembers your last choices)
- `fb-profile-<outlet>/` — created on first login (Facebook session)
- `images/` — downloaded product photos; `screenshots/` — failure screenshots
- `poster.log` — the app's log
