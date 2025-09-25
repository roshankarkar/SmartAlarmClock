"""
Smart Alarm Clock (single-file)
Features:
- Add / Edit / Delete alarms
- Enable math challenge to dismiss
- Snooze support
- Persistent storage in alarms.json
- Cross-platform alert using Tkinter's bell()

Usage:
    python smart_alarm_clock.py

No external libraries required.
"""

import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import threading
import time
import json
import os
from datetime import datetime, timedelta
import random

ALARM_FILE = "alarms.json"
CHECK_INTERVAL_SECONDS = 1  # background check interval


def load_alarms():
    if not os.path.exists(ALARM_FILE):
        return []
    try:
        with open(ALARM_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            # normalize: ensure required keys exist and convert times to strings
            for a in data:
                a.setdefault("enabled", True)
                a.setdefault("snooze_minutes", 5)
                a.setdefault("math_challenge", False)
            return data
    except Exception:
        return []


def save_alarms(alarms):
    try:
        with open(ALARM_FILE, "w", encoding="utf-8") as f:
            json.dump(alarms, f, indent=2)
    except Exception as e:
        print("Failed to save alarms:", e)


def parse_time_hhmm(text):
    """Return (hour, minute) if valid string 'HH:MM' else None"""
    try:
        parts = text.strip().split(":")
        if len(parts) != 2:
            return None
        h = int(parts[0])
        m = int(parts[1])
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except Exception:
        return None
    return None


def next_alarm_datetime(h, m, base=None):
    """Return the next datetime for given hour,minute relative to base (now by default)."""
    if base is None:
        base = datetime.now()
    candidate = base.replace(hour=h, minute=m, second=0, microsecond=0)
    if candidate <= base:
        candidate += timedelta(days=1)
    return candidate


class AlarmChecker(threading.Thread):
    """Thread to monitor alarms and notify main UI via callbacks."""

    def __init__(self, get_alarms_callback, trigger_callback, stop_event):
        super().__init__(daemon=True)
        self.get_alarms = get_alarms_callback
        self.trigger_callback = trigger_callback
        self.stop_event = stop_event

    def run(self):
        while not self.stop_event.is_set():
            now = datetime.now()
            alarms = self.get_alarms()
            for alarm in alarms:
                try:
                    if not alarm.get("enabled", True):
                        continue
                    # each alarm has "time" like "07:30" and optionally "next_trigger" in ISO format
                    # We'll compute next trigger lazily
                    # If next_trigger exists and <= now -> trigger
                    nt = alarm.get("next_trigger")
                    if nt:
                        nt_dt = datetime.fromisoformat(nt)
                    else:
                        hhmm = parse_time_hhmm(alarm["time"])
                        if hhmm is None:
                            continue
                        hh, mm = hhmm
                        nt_dt = next_alarm_datetime(hh, mm)
                        # store to persist, but we need UI thread to save
                        alarm["next_trigger"] = nt_dt.isoformat()
                    # allow a small window: trigger if now >= nt_dt and not already triggered
                    if now >= nt_dt and not alarm.get("_triggering", False):
                        # mark triggering to avoid duplicate triggers within same check window
                        alarm["_triggering"] = True
                        # call trigger callback (UI thread must handle)
                        self.trigger_callback(alarm)
                except Exception:
                    continue
            # cleanup _triggering flags for alarms (so next day they can trigger again)
            # We'll do that by clearing flags when next_trigger is updated (handled in UI)
            # Sleep for a short period
            for _ in range(int(CHECK_INTERVAL_SECONDS * 5)):
                if self.stop_event.is_set():
                    break
                time.sleep(CHECK_INTERVAL_SECONDS / 5)


class AlarmWindow(tk.Toplevel):
    """Window displayed when alarm fires. Presents Dismiss or Snooze options and math challenge if enabled."""

    def __init__(self, parent, alarm, on_dismiss, on_snooze):
        super().__init__(parent)
        self.parent = parent
        self.alarm = alarm
        self.on_dismiss = on_dismiss
        self.on_snooze = on_snooze
        self.title("⏰ Alarm - " + (alarm.get("label") or alarm["time"]))
        self.protocol("WM_DELETE_WINDOW", lambda: None)  # prevent closing via X
        self.resizable(False, False)
        self.attributes("-topmost", True)
        # Layout
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)

        lbl = ttk.Label(frame, text=f"Alarm: {alarm.get('label') or alarm['time']}", font=("Helvetica", 14, "bold"))
        lbl.pack(pady=(0, 8))

        ttk.Label(frame, text=f"Time: {alarm['time']}").pack()

        # visual flashing & bell
        self.bell_job = None
        self.flash_job = None
        self.flash_state = False
        self.start_alerts()

        # challenge or direct buttons
        if alarm.get("math_challenge"):
            ttk.Label(frame, text="Solve the math challenge to dismiss:", foreground="darkred").pack(pady=(8, 4))
            self.problem, self.answer = self.generate_math_problem()
            ttk.Label(frame, text=self.problem, font=("Courier", 16)).pack(pady=(0, 6))
            self.answer_var = tk.StringVar()
            ttk.Entry(frame, textvariable=self.answer_var, width=12).pack()
            ttk.Button(frame, text="Submit Answer", command=self.submit_answer).pack(pady=(8, 4))
            ttk.Button(frame, text="Snooze", command=self.do_snooze).pack()
        else:
            btn_frame = ttk.Frame(frame)
            btn_frame.pack(pady=8)
            ttk.Button(btn_frame, text="Dismiss", command=self.do_dismiss).grid(row=0, column=0, padx=8)
            ttk.Button(btn_frame, text="Snooze", command=self.do_snooze).grid(row=0, column=1, padx=8)

        # ensure window is centered
        self.center_window()
        # ensure keyboard focus
        self.lift()
        self.focus_force()

    def center_window(self):
        self.update_idletasks()
        w = self.winfo_width()
        h = self.winfo_height()
        ws = self.winfo_screenwidth()
        hs = self.winfo_screenheight()
        x = (ws // 2) - (w // 2)
        y = (hs // 2) - (h // 2)
        self.geometry(f"+{x}+{y}")

    def start_alerts(self):
        # ring bell repeatedly and flash background
        self._ring()
        self._flash()

    def _ring(self):
        try:
            # cross-platform simple bell
            self.bell()
        except Exception:
            pass
        # schedule next ring
        self.bell_job = self.after(1000, self._ring)

    def _flash(self):
        # alternate background color for attention
        self.flash_state = not self.flash_state
        bg = "red" if self.flash_state else "SystemButtonFace"
        try:
            self.configure(bg=bg)
        except Exception:
            pass
        self.flash_job = self.after(600, self._flash)

    def stop_alerts(self):
        if self.bell_job:
            self.after_cancel(self.bell_job)
            self.bell_job = None
        if self.flash_job:
            self.after_cancel(self.flash_job)
            self.flash_job = None
        try:
            self.configure(bg="SystemButtonFace")
        except Exception:
            pass

    def generate_math_problem(self):
        # generate simple arithmetic problem: +, -, * with small numbers, sometimes division with integer result
        ops = ["+", "-", "*"]
        op = random.choice(ops)
        if op == "+":
            a = random.randint(10, 99)
            b = random.randint(10, 99)
            return f"{a} + {b} = ?", a + b
        elif op == "-":
            a = random.randint(50, 99)
            b = random.randint(10, 49)
            return f"{a} - {b} = ?", a - b
        else:
            a = random.randint(5, 20)
            b = random.randint(2, 9)
            return f"{a} × {b} = ?", a * b

    def submit_answer(self):
        try:
            val = int(self.answer_var.get().strip())
        except Exception:
            messagebox.showwarning("Try again", "Please enter a valid integer answer.")
            return
        if val == self.answer:
            self.stop_alerts()
            messagebox.showinfo("Good job!", "Correct — alarm dismissed.")
            self.on_dismiss(self.alarm)
            self.destroy()
        else:
            messagebox.showwarning("Incorrect", "Wrong answer. Try again!")

    def do_dismiss(self):
        self.stop_alerts()
        self.on_dismiss(self.alarm)
        self.destroy()

    def do_snooze(self):
        self.stop_alerts()
        self.on_snooze(self.alarm)
        self.destroy()


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Smart Alarm Clock")
        self.geometry("780x460")
        self.resizable(False, False)

        # load alarms
        self.alarms = load_alarms()  # list of dicts
        # ensure each alarm has 'next_trigger' if possible
        self.normalize_alarms()

        # UI
        self.create_widgets()

        # background checker thread
        self.stop_event = threading.Event()
        self.checker = AlarmChecker(self.get_alarms_for_checker, self.schedule_trigger_on_main_thread, self.stop_event)
        self.checker.start()

        # safe shutdown
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    def normalize_alarms(self):
        now = datetime.now()
        for alarm in self.alarms:
            if "time" not in alarm:
                continue
            if "next_trigger" not in alarm or not alarm["next_trigger"]:
                parsed = parse_time_hhmm(alarm["time"])
                if parsed:
                    hh, mm = parsed
                    alarm["next_trigger"] = next_alarm_datetime(hh, mm, now).isoformat()
        save_alarms(self.alarms)

    def create_widgets(self):
        top = ttk.LabelFrame(self, text="Add / Edit Alarm", padding=10)
        top.place(x=8, y=8, width=764, height=150)

        ttk.Label(top, text="Time (HH:MM):").grid(row=0, column=0, sticky="w")
        self.time_var = tk.StringVar(value=datetime.now().strftime("%H:%M"))
        ttk.Entry(top, textvariable=self.time_var, width=10).grid(row=0, column=1, padx=6)

        ttk.Label(top, text="Label:").grid(row=0, column=2, sticky="w")
        self.label_var = tk.StringVar()
        ttk.Entry(top, textvariable=self.label_var, width=30).grid(row=0, column=3, padx=6, columnspan=2, sticky="w")

        ttk.Label(top, text="Snooze (min):").grid(row=1, column=0, sticky="w")
        self.snooze_var = tk.IntVar(value=5)
        ttk.Spinbox(top, from_=1, to=60, textvariable=self.snooze_var, width=8).grid(row=1, column=1, padx=6)

        self.math_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="Require math challenge to dismiss", variable=self.math_var).grid(row=1, column=2, columnspan=3, sticky="w")

        self.add_btn = ttk.Button(top, text="Add Alarm", command=self.add_alarm)
        self.add_btn.grid(row=2, column=0, pady=(10, 0))
        self.update_btn = ttk.Button(top, text="Update Selected", command=self.update_selected)
        self.update_btn.grid(row=2, column=1, pady=(10, 0))
        self.clear_btn = ttk.Button(top, text="Clear Fields", command=self.clear_fields)
        self.clear_btn.grid(row=2, column=2, pady=(10, 0))

        # help
        help_label = ttk.Label(top, text="Tip: Use 24-hour time, e.g., 07:30 or 19:45. Times are local.")
        help_label.grid(row=3, column=0, columnspan=5, pady=(8, 0), sticky="w")

        # Alarms list
        list_frame = ttk.LabelFrame(self, text="Alarms", padding=8)
        list_frame.place(x=8, y=168, width=520, height=284)

        cols = ("time", "label", "snooze", "math", "enabled", "next_trigger")
        self.tree = ttk.Treeview(list_frame, columns=cols, show="headings", selectmode="browse")
        for c in cols:
            self.tree.heading(c, text=c.replace("_", " ").title())
            # set column widths
        self.tree.column("time", width=80, anchor="center")
        self.tree.column("label", width=180, anchor="w")
        self.tree.column("snooze", width=70, anchor="center")
        self.tree.column("math", width=70, anchor="center")
        self.tree.column("enabled", width=70, anchor="center")
        self.tree.column("next_trigger", width=180, anchor="center")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<<TreeviewSelect>>", self.on_tree_select)

        scroll = ttk.Scrollbar(list_frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="left", fill="y")

        # Right side controls
        ops = ttk.LabelFrame(self, text="Actions", padding=8)
        ops.place(x=540, y=168, width=232, height=284)

        ttk.Button(ops, text="Enable / Disable", command=self.toggle_enabled).pack(fill="x", pady=6)
        ttk.Button(ops, text="Delete Selected", command=self.delete_selected).pack(fill="x", pady=6)
        ttk.Button(ops, text="Snooze Now (selected)", command=self.snooze_selected_now).pack(fill="x", pady=6)
        ttk.Button(ops, text="Export Alarms (JSON)", command=self.export_json).pack(fill="x", pady=6)
        ttk.Button(ops, text="Import Alarms (JSON)", command=self.import_json).pack(fill="x", pady=6)
        ttk.Button(ops, text="Refresh", command=self.refresh_tree).pack(fill="x", pady=6)

        # Status bar
        self.status_var = tk.StringVar(value="Ready")
        ttk.Label(self, textvariable=self.status_var, relief="sunken", anchor="w").place(x=8, y=452, width=764, height=24)

        # initial populate
        self.refresh_tree()

    def set_status(self, text):
        self.status_var.set(text)

    def add_alarm(self):
        time_text = self.time_var.get().strip()
        parsed = parse_time_hhmm(time_text)
        if not parsed:
            messagebox.showwarning("Invalid time", "Please enter time in HH:MM format (24-hour).")
            return
        label = self.label_var.get().strip()
        snooze = int(self.snooze_var.get())
        math_ch = bool(self.math_var.get())
        alarm = {
            "time": f"{parsed[0]:02d}:{parsed[1]:02d}",
            "label": label,
            "snooze_minutes": snooze,
            "math_challenge": math_ch,
            "enabled": True,
        }
        # compute next_trigger
        alarm["next_trigger"] = next_alarm_datetime(parsed[0], parsed[1]).isoformat()
        self.alarms.append(alarm)
        save_alarms(self.alarms)
        self.refresh_tree()
        self.set_status(f"Added alarm {alarm['time']}")

    def clear_fields(self):
        self.time_var.set(datetime.now().strftime("%H:%M"))
        self.label_var.set("")
        self.snooze_var.set(5)
        self.math_var.set(False)
        self.tree.selection_remove(self.tree.selection())

    def refresh_tree(self):
        # refresh tree from self.alarms
        for r in self.tree.get_children():
            self.tree.delete(r)
        # sort by next_trigger
        def nt_key(a):
            try:
                return datetime.fromisoformat(a.get("next_trigger", datetime.max.isoformat()))
            except Exception:
                return datetime.max
        for i, alarm in enumerate(sorted(self.alarms, key=nt_key)):
            self.tree.insert("", "end", iid=str(i), values=(
                alarm.get("time"),
                alarm.get("label", ""),
                alarm.get("snooze_minutes", 5),
                "Yes" if alarm.get("math_challenge") else "No",
                "On" if alarm.get("enabled", True) else "Off",
                alarm.get("next_trigger", "")[:19],
            ))
        self.set_status(f"{len(self.alarms)} alarms loaded")

    def on_tree_select(self, event):
        sel = self.tree.selection()
        if not sel:
            return
        idx = int(sel[0])
        alarm = self.alarms[idx]
        self.time_var.set(alarm.get("time"))
        self.label_var.set(alarm.get("label", ""))
        self.snooze_var.set(alarm.get("snooze_minutes", 5))
        self.math_var.set(alarm.get("math_challenge", False))

    def update_selected(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select", "Please select an alarm to update.")
            return
        idx = int(sel[0])
        alarm = self.alarms[idx]
        parsed = parse_time_hhmm(self.time_var.get().strip())
        if not parsed:
            messagebox.showwarning("Invalid time", "Please enter time in HH:MM format (24-hour).")
            return
        alarm["time"] = f"{parsed[0]:02d}:{parsed[1]:02d}"
        alarm["label"] = self.label_var.get().strip()
        alarm["snooze_minutes"] = int(self.snooze_var.get())
        alarm["math_challenge"] = bool(self.math_var.get())
        alarm["enabled"] = alarm.get("enabled", True)
        # update next_trigger to next occurrence after now
        alarm["next_trigger"] = next_alarm_datetime(parsed[0], parsed[1]).isoformat()
        save_alarms(self.alarms)
        self.refresh_tree()
        self.set_status(f"Updated alarm {alarm['time']}")

    def toggle_enabled(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select", "Please select an alarm to enable/disable.")
            return
        idx = int(sel[0])
        alarm = self.alarms[idx]
        alarm["enabled"] = not alarm.get("enabled", True)
        # if enabling, ensure next_trigger exists
        if alarm["enabled"]:
            parsed = parse_time_hhmm(alarm["time"])
            if parsed:
                alarm["next_trigger"] = next_alarm_datetime(parsed[0], parsed[1]).isoformat()
        save_alarms(self.alarms)
        self.refresh_tree()
        self.set_status(f"{'Enabled' if alarm['enabled'] else 'Disabled'} alarm {alarm['time']}")

    def delete_selected(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select", "Please select an alarm to delete.")
            return
        idx = int(sel[0])
        alarm = self.alarms.pop(idx)
        save_alarms(self.alarms)
        self.refresh_tree()
        self.set_status(f"Deleted alarm {alarm['time']}")

    # manual snooze now
    def snooze_selected_now(self):
        sel = self.tree.selection()
        if not sel:
            messagebox.showinfo("Select", "Please select an alarm to snooze now.")
            return
        idx = int(sel[0])
        alarm = self.alarms[idx]
        self.snooze_alarm(alarm)
        save_alarms(self.alarms)
        self.refresh_tree()
        self.set_status(f"Snoozed alarm {alarm['time']} by {alarm.get('snooze_minutes',5)} minutes")

    def snooze_alarm(self, alarm):
        snooze_min = int(alarm.get("snooze_minutes", 5))
        new_dt = datetime.now() + timedelta(minutes=snooze_min)
        alarm["next_trigger"] = new_dt.isoformat()
        # clear trigger flag
        alarm["_triggering"] = False

    def export_json(self):
        try:
            path = os.path.abspath("alarms_export.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.alarms, f, indent=2)
            messagebox.showinfo("Exported", f"Exported alarms to {path}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to export: {e}")

    def import_json(self):
        # simple import that replaces current alarms with file content
        try:
            path = simpledialog.askstring("Import", "Enter path to JSON file (or leave blank for 'alarms_export.json'):")
            if not path:
                path = os.path.abspath("alarms_export.json")
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            # validate
            valid = []
            for item in data:
                if "time" in item and parse_time_hhmm(item["time"]):
                    item.setdefault("enabled", True)
                    item.setdefault("snooze_minutes", 5)
                    item.setdefault("math_challenge", False)
                    if "next_trigger" not in item or not item["next_trigger"]:
                        hh, mm = parse_time_hhmm(item["time"])
                        item["next_trigger"] = next_alarm_datetime(hh, mm).isoformat()
                    valid.append(item)
            self.alarms = valid
            save_alarms(self.alarms)
            self.refresh_tree()
            messagebox.showinfo("Imported", f"Imported {len(valid)} alarms from {path}")
        except Exception as e:
            messagebox.showerror("Import Error", f"Failed to import: {e}")

    # called by checker thread (non-UI thread) to schedule trigger on main thread
    def schedule_trigger_on_main_thread(self, alarm):
        # mark in memory that it's being triggered (so other checks don't double-trigger)
        alarm["_triggering"] = True
        # schedule the main thread handler
        self.after(10, lambda: self.on_alarm_trigger(alarm))

    # when alarm triggers - main UI thread
    def on_alarm_trigger(self, alarm):
        # open alarm window
        # get index of this alarm in self.alarms (it might move if modified)
        try:
            idx = self.alarms.index(alarm)
        except ValueError:
            # fallback: find by time+label combination
            idx = None
            for i, a in enumerate(self.alarms):
                if a.get("time") == alarm.get("time") and a.get("label") == alarm.get("label"):
                    idx = i
                    break
        # ensure alarm still enabled and next_trigger <= now
        if not alarm.get("enabled", True):
            alarm["_triggering"] = False
            save_alarms(self.alarms)
            return
        # show alarm window
        AlarmWindow(self, alarm, on_dismiss=self.handle_dismiss, on_snooze=self.handle_snooze)
        # note: do not immediately update next_trigger here. Dismiss will schedule next day's trigger; snooze will set new trigger
        save_alarms(self.alarms)
        self.refresh_tree()

    def handle_dismiss(self, alarm):
        # when user dismisses, schedule next occurrence (next day at same time)
        parsed = parse_time_hhmm(alarm["time"])
        if parsed:
            hh, mm = parsed
            alarm["next_trigger"] = next_alarm_datetime(hh, mm, datetime.now() + timedelta(seconds=1)).isoformat()
        alarm["_triggering"] = False
        save_alarms(self.alarms)
        self.refresh_tree()
        self.set_status(f"Dismissed alarm {alarm['time']}")

    def handle_snooze(self, alarm):
        self.snooze_alarm(alarm)
        alarm["_triggering"] = False
        save_alarms(self.alarms)
        self.refresh_tree()
        self.set_status(f"Snoozed alarm {alarm['time']}")

    def get_alarms_for_checker(self):
        # return the actual list reference (checker modifies flags on these dicts)
        return self.alarms

    def on_close(self):
        if messagebox.askokcancel("Quit", "Exit Smart Alarm Clock?"):
            # stop thread
            self.stop_event.set()
            # give thread a moment
            time.sleep(0.1)
            # save alarms
            save_alarms(self.alarms)
            self.destroy()


if __name__ == "__main__":
    app = App()
    app.mainloop()
