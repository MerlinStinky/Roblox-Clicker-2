import base64
import ctypes
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk

import cv2
import mss
import numpy as np

import purple_clicker
import updater
from build_info import VERSION

BG, CARD, HOVER = "#111218", "#1b1d27", "#272a38"
TEXT, MUTED, ACCENT = "#f4f5fa", "#8a8fa6", "#8b5cf6"
GREEN, RED = "#22c55e", "#ef4444"
FONT = "Segoe UI"

CONFIG = os.path.join(os.getenv("APPDATA", os.path.expanduser("~")),
                      "PurpleClicker", "config.json")
DEFAULT_KEYS = {"toggle": [0x77, "F8"], "quit": [0x78, "F9"]}   # [Windows key code, name]

def load_keys():
    keys = dict(DEFAULT_KEYS)
    try:
        with open(CONFIG) as f:
            saved = json.load(f)
        for action in keys:
            if action in saved:
                keys[action] = [int(saved[action][0]), str(saved[action][1])]
    except (OSError, ValueError, TypeError, KeyError, IndexError):
        pass
    return keys

def save_keys(keys):
    os.makedirs(os.path.dirname(CONFIG), exist_ok=True)
    with open(CONFIG, "w") as f:
        json.dump(keys, f)

def key_pressed(code):
    return sys.platform == "win32" and ctypes.windll.user32.GetAsyncKeyState(code) & 1

def grab(screen):
    return np.array(screen.grab(screen.monitors[1]))[:, :, :3]

def button(parent, text, command, color=CARD, hover=HOVER, size=10, **pack):
    b = tk.Label(parent, text=text, bg=color, fg=TEXT, cursor="hand2",
                 font=(FONT, size, "bold"), padx=14, pady=8)
    b.color, b.hover = color, hover
    b.bind("<Enter>", lambda e: b.config(bg=b.hover))
    b.bind("<Leave>", lambda e: b.config(bg=b.color))
    b.bind("<Button-1>", lambda e: command())
    b.pack(**pack)
    return b

def label(parent, text, size=10, color=TEXT, weight="normal", **pack):
    w = tk.Label(parent, text=text, bg=parent["bg"], fg=color, font=(FONT, size, weight))
    w.pack(**pack)
    return w

class App:
    def __init__(self, root):
        self.root = root
        self.keys = load_keys()
        self.running = threading.Event()
        self.events = queue.Queue()     # background threads -> window
        self.clicks = 0
        self.capturing = None           # which keybind is being changed
        self.busy = False               # checking or installing an update
        self.release = None

        root.title("Purple Clicker")
        root.configure(bg=BG, padx=20, pady=18)
        root.resizable(False, False)
        root.attributes("-topmost", True)
        root.bind("<KeyPress>", self.on_key)

        head = tk.Frame(root, bg=BG)
        head.pack(fill="x")
        label(head, "Purple Clicker", 16, weight="bold", side="left")
        label(head, VERSION, 9, MUTED, side="right")

        card = tk.Frame(root, bg=CARD, padx=60, pady=14)
        card.pack(fill="x", pady=(14, 10))
        self.status = label(card, "", 10, MUTED, "bold")
        self.count = label(card, "0", 34, weight="bold")
        label(card, "clicks this session", 9, MUTED)

        self.start = button(root, "Start", self.toggle, GREEN, GREEN, 12, fill="x")
        button(root, "Show what it sees", self.preview, fill="x", pady=(8, 0))

        label(root, "KEYBINDS", 8, MUTED, "bold", anchor="w", pady=(16, 4))
        self.key_buttons = {}
        for action, title in (("toggle", "Start / pause"), ("quit", "Quit")):
            row = tk.Frame(root, bg=BG)
            row.pack(fill="x", pady=2)
            label(row, title, side="left")
            self.key_buttons[action] = button(
                row, self.keys[action][1], lambda a=action: self.capture(a), side="right")

        self.update_button = button(root, "Check for updates", self.update_clicked,
                                    fill="x", pady=(14, 0))
        self.message = label(root, "", 9, MUTED, pady=(6, 0))
        self.message.config(wraplength=260)

        self.show_state()
        threading.Thread(target=self.click_loop, daemon=True).start()
        self.check_updates(quiet=True)
        self.tick()

    # ---- clicking ----
    def toggle(self):
        if self.running.is_set():
            self.running.clear()
        elif not self.busy:
            self.running.set()
        self.show_state()

    def show_state(self):
        on = self.running.is_set()
        self.start.color = self.start.hover = RED if on else GREEN
        self.start.config(text="Pause" if on else "Start", bg=self.start.color)
        self.status.config(text="● WATCHING" if on else "● PAUSED", fg=GREEN if on else MUTED)

    def click_loop(self):               # background thread, never touches the window
        while True:
            self.running.wait()
            try:
                with mss.mss() as screen:
                    monitor = screen.monitors[1]
                    while self.running.is_set():
                        pos = purple_clicker.find_button(grab(screen))
                        if pos and self.running.is_set():
                            purple_clicker.click(monitor["left"] + pos[0], monitor["top"] + pos[1])
                            self.clicks += 1
                            time.sleep(0.3)
                        time.sleep(0.05)
            except Exception as e:
                self.running.clear()
                self.events.put(("error", f"Clicking stopped: {e}"))

    # ---- preview ----
    def preview(self):
        self.running.clear()
        self.show_state()
        self.root.withdraw()            # keep our window out of the screenshot
        self.root.after(300, self.show_preview)

    def show_preview(self):
        try:
            with mss.mss() as screen:
                img = np.ascontiguousarray(grab(screen))
            pos = purple_clicker.find_button(img)
        except Exception as e:
            self.message.config(text=f"Screenshot failed: {e}")
            return
        finally:
            self.root.deiconify()
        if pos:
            cv2.circle(img, pos, 40, (0, 0, 0), 9)
            cv2.circle(img, pos, 40, (0, 255, 0), 4)
            cv2.drawMarker(img, pos, (0, 255, 0), cv2.MARKER_CROSS, 30, 4)
        scale = min(1, self.root.winfo_screenwidth() * 0.6 / img.shape[1],
                    self.root.winfo_screenheight() * 0.6 / img.shape[0])
        small = cv2.resize(img, None, fx=scale, fy=scale)
        png = cv2.imencode(".png", small)[1]
        photo = tk.PhotoImage(data=base64.b64encode(png.tobytes()))

        window = tk.Toplevel(self.root, bg=BG, padx=12, pady=12)
        window.title("What it sees")
        window.attributes("-topmost", True)
        text = "Button found. It would click the green cross." if pos else "No button found."
        label(window, text, 11, GREEN if pos else RED, "bold", pady=(0, 8))
        picture = tk.Label(window, image=photo, bd=0)
        picture.image = photo           # keep a reference or Tk drops the picture
        picture.pack()

    # ---- keybinds ----
    def capture(self, action):
        if self.capturing:
            self.key_buttons[self.capturing].config(text=self.keys[self.capturing][1])
        self.capturing = action
        self.key_buttons[action].config(text="Press a key...")
        self.message.config(text="Esc cancels")
        self.root.focus_force()

    def on_key(self, event):
        action = self.capturing
        if not action:
            return
        other = "quit" if action == "toggle" else "toggle"
        note = ""
        if event.keysym != "Escape":
            if event.keycode == self.keys[other][0]:
                note = "That key is already used."
            else:
                name = event.keysym.upper() if len(event.keysym) == 1 else event.keysym
                self.keys[action] = [event.keycode, name]
                try:
                    save_keys(self.keys)
                except OSError:
                    note = "Couldn't save the keybind."
        self.capturing = None
        self.key_buttons[action].config(text=self.keys[action][1])
        self.message.config(text=note)
        key_pressed(self.keys[action][0])   # forget this press so it doesn't fire

    # ---- updates ----
    def update_clicked(self):
        if self.busy:
            return
        if self.release:
            self.install_update()
        else:
            self.check_updates()

    def check_updates(self, quiet=False):
        if not getattr(sys, "frozen", False):
            if not quiet:
                self.message.config(text="Updates only work in the built .exe.")
            return
        self.busy = True
        if not quiet:
            self.message.config(text="Checking...")

        def work():
            try:
                self.events.put(("checked", updater.check(), quiet))
            except Exception as e:
                self.events.put(("error", "" if quiet else f"Update check failed: {e}"))

        threading.Thread(target=work, daemon=True).start()

    def install_update(self):
        self.busy = True
        self.running.clear()
        self.message.config(text="Downloading update...")

        def work():
            try:
                updater.install(self.release)
                self.events.put(("installed",))
            except Exception as e:
                self.events.put(("error", f"Update failed: {e}"))

        threading.Thread(target=work, daemon=True).start()

    # ---- main loop ----
    def tick(self):
        while not self.events.empty():
            kind, *data = self.events.get()
            if kind == "installed":
                self.root.destroy()
                return
            self.busy = False
            if kind == "error":
                self.message.config(text=data[0])
            elif data[0]:               # a newer release exists
                self.release = data[0]
                self.update_button.color, self.update_button.hover = ACCENT, ACCENT
                self.update_button.config(text=f"Install {self.release['tag_name']}", bg=ACCENT)
                self.message.config(text="A new version is available.")
            elif not data[1]:
                self.message.config(text="You're up to date.")
        if not self.capturing:
            if key_pressed(self.keys["quit"][0]):
                self.root.destroy()
                return
            if key_pressed(self.keys["toggle"][0]):
                self.toggle()
        self.count.config(text=str(self.clicks))
        self.show_state()
        self.root.after(50, self.tick)

if __name__ == "__main__":
    if sys.platform == "win32":
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    App(root)
    root.mainloop()
