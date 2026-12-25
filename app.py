import ctypes
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox

import mss
import numpy as np

import purple_clicker
import updater
from build_info import VERSION

BG, CARD, TEXT, MUTED = "#15161c", "#21232d", "#f2f3f7", "#8b8fa3"
GREEN, RED = "#2fbf71", "#e5484d"

def key_pressed(key):
    return sys.platform == "win32" and ctypes.windll.user32.GetAsyncKeyState(key) & 1

class App:
    def __init__(self, root):
        self.root = root
        self.running = threading.Event()
        self.clicks = 0
        self.error = None
        self.release = None

        root.title("Purple Clicker")
        root.configure(bg=BG, padx=24, pady=18)
        root.resizable(False, False)
        root.attributes("-topmost", True)

        self.label("Purple Clicker", 18, TEXT, "bold").pack()
        self.label(f"Version {VERSION}", 9, MUTED).pack()
        card = tk.Frame(root, bg=CARD, padx=40, pady=12)
        card.pack(fill="x", pady=14)
        self.status = self.label("Paused", 13, MUTED, "bold", card)
        self.status.pack()
        self.count = self.label("0", 30, TEXT, "bold", card)
        self.count.pack()
        self.label("clicks", 9, MUTED, parent=card).pack()
        self.button = tk.Button(root, command=self.toggle, fg="white", relief="flat",
                                activeforeground="white", bd=0, cursor="hand2",
                                font=("Segoe UI", 12, "bold"), pady=8)
        self.button.pack(fill="x")
        self.label("F8 start / pause     F9 quit", 9, MUTED).pack(pady=(10, 0))
        self.show_state()

        threading.Thread(target=self.click_loop, daemon=True).start()
        threading.Thread(target=self.check_update, daemon=True).start()
        self.tick()

    def label(self, text, size, color, weight="normal", parent=None):
        parent = parent or self.root
        return tk.Label(parent, text=text, fg=color, bg=parent["bg"],
                        font=("Segoe UI", size, weight))

    def toggle(self):
        if self.running.is_set():
            self.running.clear()
        else:
            self.error = None
            self.running.set()
        self.show_state()

    def show_state(self):
        on = self.running.is_set()
        color = RED if on else GREEN
        self.button.config(text="Pause" if on else "Start", bg=color, activebackground=color)
        if self.error:
            self.status.config(text="Error, see message", fg=RED)
        else:
            self.status.config(text="Watching" if on else "Paused", fg=GREEN if on else MUTED)

    def click_loop(self):          # background thread, never touches the window
        while True:
            self.running.wait()
            try:
                with mss.mss() as screen:
                    monitor = screen.monitors[1]
                    while self.running.is_set():
                        img = np.array(screen.grab(monitor))[:, :, :3]
                        pos = purple_clicker.find_button(img)
                        if pos and self.running.is_set():
                            purple_clicker.click(monitor["left"] + pos[0], monitor["top"] + pos[1])
                            self.clicks += 1
                            time.sleep(0.3)
                        time.sleep(0.05)
            except Exception as e:
                self.error = str(e)
                self.running.clear()

    def check_update(self):
        try:
            self.release = updater.check()
        except Exception:
            pass                   # offline or no release yet

    def tick(self):
        if key_pressed(0x78):      # F9
            self.root.destroy()
            return
        if key_pressed(0x77):      # F8
            self.toggle()
        self.count.config(text=str(self.clicks))
        self.show_state()
        if self.error:
            message, self.error = self.error, None
            messagebox.showerror("Purple Clicker", message)
        if self.release:
            self.offer_update()
            if not self.root.winfo_exists():
                return
        self.root.after(50, self.tick)

    def offer_update(self):
        release, self.release = self.release, None
        if not messagebox.askyesno("Update", f"Version {release['tag_name']} is available. Update now?"):
            return
        self.running.clear()
        try:
            updater.install(release)
        except Exception as e:
            messagebox.showerror("Update failed", str(e))
            return
        self.root.quit()

if __name__ == "__main__":
    if sys.platform == "win32":
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    App(root)
    root.mainloop()
