"""FB Marketplace Poster — friendly desktop app.

Double-click FBPoster.exe (or run: python gui.py). No commands needed:
pick a CSV from your database, pick an outlet, choose how many items
per day, press Start. The app opens Facebook in a browser window and
posts one listing per product, with photos, price and description.

Everything is remembered: what was posted, how many went up today, and
where it stopped — so if it crashes or you close it, the next run picks
up exactly where it left off.

The Dashboard tab shows the reporting: per outlet how many products
there are, how many are posted, how many went up today, how many are
left, and how many failed — plus the list of posted listings with links.
"""

from __future__ import annotations

import csv
import json
import queue
import re
import shutil
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

import poster

BASE_DIR = Path(__file__).resolve().parent
SETTINGS_PATH = BASE_DIR / "settings.json"
LOG_PATH = BASE_DIR / "poster.log"


def load_settings() -> dict:
    if SETTINGS_PATH.exists():
        try:
            return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return {}
    return {}


def save_settings(data: dict) -> None:
    SETTINGS_PATH.write_text(json.dumps(data, indent=2), encoding="utf-8")


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("FB Marketplace Poster")
        self.geometry("820x680")
        self.minsize(720, 560)
        self.settings = load_settings()
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.stop_event = threading.Event()
        self.worker: threading.Thread | None = None
        self._build_ui()
        self._refresh_lists()
        self._refresh_dashboard()
        self.after(150, self._pump_log)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=10, pady=10)
        self._build_post_tab()
        self._build_dashboard_tab()

    def _build_post_tab(self):
        main = ttk.Frame(self.notebook)
        self.notebook.add(main, text="Post")
        pad = {"padx": 10, "pady": 5}

        ttk.Label(main, text="FB Marketplace Poster",
                  font=("Segoe UI", 16, "bold")).pack(anchor="w")
        ttk.Label(main, text="Post your products to Facebook Marketplace — "
                  "one listing per product, with photos.",
                  foreground="gray").pack(anchor="w", pady=(0, 8))

        # --- Database (CSV) ------------------------------------------- #
        db_row = ttk.LabelFrame(main, text="1. Product database (CSV file)")
        db_row.pack(fill="x", **pad)
        self.csv_var = tk.StringVar()
        self.csv_box = ttk.Combobox(db_row, textvariable=self.csv_var,
                                    state="readonly", width=58)
        self.csv_box.pack(side="left", padx=6, pady=8)
        ttk.Button(db_row, text="Upload new CSV…",
                   command=self._upload_csv).pack(side="left", padx=4)
        ttk.Button(db_row, text="Refresh",
                   command=self._refresh_lists).pack(side="left", padx=4)

        # --- Outlet ---------------------------------------------------- #
        out_row = ttk.LabelFrame(main, text="2. Outlet (each outlet posts its own listings)")
        out_row.pack(fill="x", **pad)
        self.outlet_var = tk.StringVar()
        self.outlet_box = ttk.Combobox(out_row, textvariable=self.outlet_var,
                                       state="readonly", width=58)
        self.outlet_box.pack(side="left", padx=6, pady=8)
        ttk.Button(out_row, text="Add outlet…",
                   command=self._add_outlet).pack(side="left", padx=4)

        # --- Daily limit + actions ------------------------------------- #
        run_row = ttk.LabelFrame(main, text="3. How many per day?")
        run_row.pack(fill="x", **pad)
        ttk.Label(run_row, text="Items per day:").pack(side="left", padx=6, pady=8)
        self.daily_var = tk.StringVar(value=str(self.settings.get("daily_limit", 5)))
        spin = ttk.Spinbox(run_row, from_=1, to=50, width=5,
                           textvariable=self.daily_var)
        spin.pack(side="left", padx=2)
        ttk.Label(run_row, text="(e.g. 3, 5 or 6 — the app stops at this "
                  "many each day and continues tomorrow)",
                  foreground="gray").pack(side="left", padx=6)
        self.login_btn = ttk.Button(run_row, text="Facebook login",
                                    command=self._login_only)
        self.login_btn.pack(side="right", padx=4)
        self.stop_btn = ttk.Button(run_row, text="Stop", command=self._stop,
                                   state="disabled")
        self.stop_btn.pack(side="right", padx=4)
        self.start_btn = ttk.Button(run_row, text="Start posting",
                                    command=self._start)
        self.start_btn.pack(side="right", padx=4)

        # --- Progress --------------------------------------------------- #
        prog_row = ttk.Frame(main)
        prog_row.pack(fill="x", **pad)
        self.status_var = tk.StringVar(value="Ready.")
        ttk.Label(prog_row, textvariable=self.status_var).pack(anchor="w")
        self.progress = ttk.Progressbar(prog_row, mode="determinate")
        self.progress.pack(fill="x", pady=4)

        # --- Log -------------------------------------------------------- #
        log_row = ttk.LabelFrame(main, text="What is happening")
        log_row.pack(fill="both", expand=True, **pad)
        self.log_box = scrolledtext.ScrolledText(log_row, height=14,
                                                 font=("Consolas", 10),
                                                 state="disabled")
        self.log_box.pack(fill="both", expand=True, padx=6, pady=6)

    def _build_dashboard_tab(self):
        dash = ttk.Frame(self.notebook)
        self.notebook.add(dash, text="Dashboard")
        pad = {"padx": 10, "pady": 5}

        ttk.Label(dash, text="Reporting — how many items are posted",
                  font=("Segoe UI", 14, "bold")).pack(anchor="w", padx=10, pady=(8, 2))
        ttk.Label(dash, text="One row per outlet. Select a row to see its posted listings below.",
                  foreground="gray").pack(anchor="w", padx=10)

        cols = ("outlet", "csv", "total", "posted", "today", "remaining",
                "failed", "limit")
        self.stats_tree = ttk.Treeview(dash, columns=cols, show="headings",
                                       height=8)
        headings = {"outlet": "Outlet", "csv": "CSV file", "total": "Products",
                    "posted": "Posted", "today": "Posted today",
                    "remaining": "Remaining", "failed": "Failed",
                    "limit": "Per day"}
        widths = {"outlet": 110, "csv": 220, "total": 70, "posted": 70,
                  "today": 90, "remaining": 80, "failed": 60, "limit": 60}
        for c in cols:
            self.stats_tree.heading(c, text=headings[c])
            self.stats_tree.column(c, width=widths[c], anchor="center")
        self.stats_tree.pack(fill="x", padx=10, pady=8)
        self.stats_tree.bind("<<TreeviewSelect>>", self._on_outlet_selected)

        btn_row = ttk.Frame(dash)
        btn_row.pack(fill="x", **pad)
        ttk.Button(btn_row, text="Refresh",
                   command=self._refresh_dashboard).pack(side="left", padx=4)
        ttk.Button(btn_row, text="Export report (CSV)…",
                   command=self._export_report).pack(side="left", padx=4)

        ttk.Label(dash, text="Posted listings for the selected outlet:",
                  font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=10)
        self.items_tree = ttk.Treeview(dash, columns=("title", "link"),
                                       show="headings", height=10)
        self.items_tree.heading("title", text="Product")
        self.items_tree.heading("link", text="Marketplace link")
        self.items_tree.column("title", width=340)
        self.items_tree.column("link", width=420)
        self.items_tree.pack(fill="both", expand=True, padx=10, pady=6)
        self.items_tree.bind("<Double-1>", self._copy_link)

    # ------------------------------------------------------------ helpers
    def _log(self, text: str):
        line = text if text.endswith("\n") else text + "\n"
        self.log_queue.put(line)
        try:
            with open(LOG_PATH, "a", encoding="utf-8") as fh:
                fh.write(line)
        except Exception:  # noqa: BLE001
            pass

    def _pump_log(self):
        while True:
            try:
                line = self.log_queue.get_nowait()
            except queue.Empty:
                break
            self.log_box.configure(state="normal")
            self.log_box.insert("end", line)
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.after(150, self._pump_log)

    def _refresh_lists(self):
        csvs = poster.list_csvs()
        self.csv_box["values"] = csvs
        last_csv = self.settings.get("csv", "")
        self.csv_var.set(last_csv if last_csv in csvs else (csvs[0] if csvs else ""))
        outlets = poster.list_outlets()
        self.outlet_box["values"] = outlets
        last_out = self.settings.get("outlet", "")
        self.outlet_var.set(last_out if last_out in outlets else
                            (outlets[0] if outlets else ""))
        self._update_status()

    def _refresh_dashboard(self):
        for row in self.stats_tree.get_children():
            self.stats_tree.delete(row)
        self._stats = poster.get_stats()
        for s in self._stats:
            self.stats_tree.insert("", "end", iid=s["outlet"], values=(
                s["name"], s["csv"], s["total"], s["posted"], s["today"],
                s["remaining"], s["failed"],
                s["daily_limit"] or "no limit"))
        # Keep the detail list in sync with the selected outlet.
        selected = self.stats_tree.selection()
        if selected:
            self._show_outlet_items(selected[0])
        elif self._stats:
            self.stats_tree.selection_set(self._stats[0]["outlet"])
            self._show_outlet_items(self._stats[0]["outlet"])

    def _on_outlet_selected(self, _event):
        selected = self.stats_tree.selection()
        if selected:
            self._show_outlet_items(selected[0])

    def _show_outlet_items(self, outlet: str):
        for row in self.items_tree.get_children():
            self.items_tree.delete(row)
        for s in getattr(self, "_stats", []):
            if s["outlet"] == outlet:
                for title, link in sorted(s["posted_items"].items()):
                    self.items_tree.insert("", "end", values=(title, link))
                if s["failed_items"]:
                    for title, why in sorted(s["failed_items"].items()):
                        self.items_tree.insert("", "end",
                                               values=(f"FAILED: {title}", why))
                break

    def _copy_link(self, _event):
        selected = self.items_tree.selection()
        if not selected:
            return
        link = self.items_tree.item(selected[0], "values")[1]
        self.clipboard_clear()
        self.clipboard_append(link)
        self._log(f"Link copied: {link}")

    def _export_report(self):
        path = filedialog.asksaveasfilename(
            title="Save report as CSV",
            defaultextension=".csv",
            filetypes=[("CSV files", "*.csv")],
            initialfile="marketplace-report.csv")
        if not path:
            return
        stats = poster.get_stats()
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["Outlet", "CSV file", "Products", "Posted",
                        "Posted today", "Remaining", "Failed", "Per day"])
            for s in stats:
                w.writerow([s["name"], s["csv"], s["total"], s["posted"],
                            s["today"], s["remaining"], s["failed"],
                            s["daily_limit"] or ""])
            w.writerow([])
            w.writerow(["Outlet", "Product", "Marketplace link"])
            for s in stats:
                for title, link in sorted(s["posted_items"].items()):
                    w.writerow([s["name"], title, link])
        messagebox.showinfo("Report saved", f"Report saved to:\n{path}")

    def _update_status(self, posted_today=None, daily_limit=None):
        outlet = self.outlet_var.get()
        total = 0
        if outlet:
            state_path = poster.BASE_DIR / f"state-{outlet}.json"
            if state_path.exists():
                try:
                    state = json.loads(state_path.read_text(encoding="utf-8"))
                    total = len(state.get("posted", {}))
                    if posted_today is None:
                        posted_today = int(state.get("daily", {}).get(
                            poster.today_str(), 0))
                except Exception:  # noqa: BLE001
                    pass
        if posted_today is None:
            posted_today = 0
        limit = daily_limit if daily_limit is not None else self._daily_limit()
        self.status_var.set(
            f"Posted today: {posted_today} / {limit or 'no limit'}"
            f"    •    Total posted for this outlet: {total}")

    def _daily_limit(self) -> int:
        try:
            return max(0, int(self.daily_var.get()))
        except ValueError:
            return 5

    def _save_choices(self):
        self.settings["csv"] = self.csv_var.get()
        self.settings["outlet"] = self.outlet_var.get()
        self.settings["daily_limit"] = self._daily_limit()
        save_settings(self.settings)

    # ------------------------------------------------------------ actions
    def _upload_csv(self):
        path = filedialog.askopenfilename(
            title="Choose a product CSV file",
            filetypes=[("CSV files", "*.csv"), ("All files", "*.*")])
        if not path:
            return
        src = Path(path)
        poster.DATABASE_DIR.mkdir(exist_ok=True)
        dest = poster.DATABASE_DIR / src.name
        n = 2
        while dest.exists():
            dest = poster.DATABASE_DIR / f"{src.stem}_{n}{src.suffix}"
            n += 1
        shutil.copyfile(src, dest)
        self._log(f"Added to database: {dest.name}")
        self._refresh_lists()
        self.csv_var.set(dest.name)
        self._refresh_dashboard()
        messagebox.showinfo("CSV added",
                            f"{dest.name} is now in your product database.\n"
                            "Pick it in step 1 and press Start posting.")

    def _add_outlet(self):
        win = tk.Toplevel(self)
        win.title("Add outlet")
        win.geometry("380x220")
        win.transient(self)
        ttk.Label(win, text="Outlet name (e.g. Atlanta):").pack(anchor="w",
                                                                padx=12, pady=(12, 2))
        name_var = tk.StringVar()
        ttk.Entry(win, textvariable=name_var, width=40).pack(padx=12, fill="x")
        ttk.Label(win, text="City as written in the CSV (e.g. Marietta):").pack(
            anchor="w", padx=12, pady=(10, 2))
        city_var = tk.StringVar()
        ttk.Entry(win, textvariable=city_var, width=40).pack(padx=12, fill="x")
        ttk.Label(win, text="This outlet will only post products from that city.",
                  foreground="gray").pack(anchor="w", padx=12, pady=(8, 0))

        def save():
            name = name_var.get().strip()
            city = city_var.get().strip()
            if not name or not city:
                messagebox.showwarning("Missing info",
                                       "Please fill in both the name and the city.")
                return
            slug = re.sub(r"[^A-Za-z0-9_-]", "_", name.lower())
            data = {
                "name": f"{name} outlet",
                "csv": self.csv_var.get() or "FB_Poster_Vanities_3.23.26.csv",
                "address_filter": city,
                "category": "Furniture",
                "condition_map": {"0": "New", "1": "Used - Like New",
                                  "2": "Used - Good", "New": "New"},
                "default_location_suffix": ", Georgia",
                "profile_dir": f"fb-profile-{slug}",
                "state_file": f"state-{slug}.json",
                "daily_limit": self._daily_limit(),
            }
            poster.OUTLETS_DIR.mkdir(exist_ok=True)
            (poster.OUTLETS_DIR / f"{slug}.json").write_text(
                json.dumps(data, indent=2), encoding="utf-8")
            self._refresh_lists()
            self.outlet_var.set(slug)
            self._refresh_dashboard()
            self._log(f"Outlet added: {name} (city: {city})")
            win.destroy()

        ttk.Button(win, text="Save outlet", command=save).pack(pady=16)

    def _login_only(self):
        outlet = self.outlet_var.get()
        if not outlet:
            messagebox.showwarning("No outlet", "Pick an outlet first.")
            return
        self._run_thread(login_only=True)

    def _start(self):
        csv_name = self.csv_var.get()
        outlet = self.outlet_var.get()
        if not csv_name:
            messagebox.showwarning("No CSV",
                                   "Upload a product CSV first (step 1).")
            return
        if not outlet:
            messagebox.showwarning("No outlet", "Pick an outlet (step 2).")
            return
        self._save_choices()
        # Remember the daily limit on the outlet itself.
        try:
            data = poster.load_outlet(outlet)
            data["daily_limit"] = self._daily_limit()
            Path(data["_file"]).write_text(json.dumps(data, indent=2),
                                           encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
        self._log(f"Starting with CSV: {csv_name}  •  Outlet: {outlet}  •  "
                  f"Items per day: {self._daily_limit()}")
        self._run_thread()

    def _run_thread(self, login_only=False):
        if self.worker and self.worker.is_alive():
            return
        self.stop_event.clear()
        self.start_btn.configure(state="disabled")
        self.login_btn.configure(state="disabled")
        self.stop_btn.configure(state="normal")
        csv_path = poster.DATABASE_DIR / self.csv_var.get()
        outlet = self.outlet_var.get()
        daily = self._daily_limit()
        self.progress["value"] = 0

        def work():
            def progress(done, total, posted_today, daily_limit):
                self.after(0, self._on_progress, done, total,
                           posted_today, daily_limit)

            result = poster.run_poster(
                csv_path=csv_path, outlet_name=outlet, daily_limit=daily,
                login_only=login_only, headed=True,
                log=self._log, progress=progress,
                stop_check=self.stop_event.is_set)
            self.after(0, self._on_done, result)

        self.worker = threading.Thread(target=work, daemon=True)
        self.worker.start()

    def _on_progress(self, done, total, posted_today, daily_limit):
        if total:
            self.progress["maximum"] = total
            self.progress["value"] = done
        self._update_status(posted_today, daily_limit)

    def _on_done(self, result):
        self.start_btn.configure(state="normal")
        self.login_btn.configure(state="normal")
        self.stop_btn.configure(state="disabled")
        self._update_status()
        self._refresh_dashboard()
        if result.get("reason") == "daily limit reached":
            messagebox.showinfo("Daily limit reached",
                                "Today's limit is done. The rest will continue "
                                "tomorrow from exactly where it stopped.")
        elif not result.get("ok"):
            messagebox.showwarning("Stopped",
                                   f"The run stopped: {result.get('reason')}. "
                                   "Check the log — your progress is saved.")
        else:
            self._log("Finished. Progress is saved — run again to continue.")

    def _stop(self):
        self.stop_event.set()
        self._log("Stopping after the current item…")


if __name__ == "__main__":
    App().mainloop()
