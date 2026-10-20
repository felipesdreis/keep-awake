import ctypes
import csv
import json
import os
import struct
import threading
import time
from dataclasses import dataclass
from datetime import datetime, date, timedelta
import tkinter as tk
from tkinter import messagebox, filedialog
from tkinter import ttk

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# Paleta escura: verde/vinho vêm de contrasting-palette-2.txt, o resto são neutros sólidos (Tk não tem alpha).
UI = {
    "bg": "#232323", "side": "#1b1b1b", "surface": "#2b2b2b", "field": "#1b1b1b",
    "text": "#ffffff", "muted": "#b8b8b8", "line": "#454545", "off": "#8a8a8a", "hover": "#353535",
    "ok": "#135000", "ok_deep": "#112e06", "danger": "#68131b", "danger_deep": "#4a0e14",
}


def set_execution_state(flags: int) -> int:
    prev = kernel32.SetThreadExecutionState(ctypes.c_uint(flags))
    if prev == 0:
        err = ctypes.get_last_error()
        raise OSError(f"SetThreadExecutionState failed. WinError={err}")
    return prev


def default_data_path() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "KeepAwakeTimeTracker")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "worklog.json")


def default_projects_path() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "KeepAwakeTimeTracker")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "projects.json")


def default_settings_path() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    folder = os.path.join(base, "KeepAwakeTimeTracker")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "settings.json")


class ProjectHistoryStore:
    def __init__(self, path: str):
        self.path = path
        self.projects: list[str] = []
        self.load()

    def load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        self.projects = [str(x) for x in data]
                    else:
                        self.projects = []
            else:
                self.projects = []
        except Exception:
            self.projects = []

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.projects, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def add(self, name: str):
        name = name.strip()
        if name and name not in self.projects:
            self.projects.append(name)
            self.save()

    def remove(self, name: str):
        if name in self.projects:
            self.projects.remove(name)
            self.save()


class SettingsStore:
    DEFAULTS = {
        "water_reminder_minutes": 30,
        "water_reminder_enabled": True,
    }

    def __init__(self, path: str):
        self.path = path
        self.data: dict = {}
        self.load()

    def load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                    if isinstance(loaded, dict):
                        self.data = loaded
                    else:
                        self.data = {}
            else:
                self.data = {}
        except Exception:
            self.data = {}

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def get(self, key):
        return self.data.get(key, self.DEFAULTS.get(key))

    def set(self, key, value):
        self.data[key] = value
        self.save()


def seconds_to_hhmmss(seconds: int) -> str:
    seconds = max(0, int(seconds))
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h > 0:
        return f"{h:02d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def seconds_to_hours_str(seconds: int) -> str:
    seconds = max(0, int(seconds))
    h = seconds // 3600
    m = (seconds % 3600) // 60
    if h and m:
        return f"{h}h {m}m"
    if h:
        return f"{h}h"
    return f"{m}m"


@dataclass
class WorkLogEntry:
    project: str
    activity: str
    planned_seconds: int
    spent_seconds: int
    started_at: str
    finished_at: str
    notes: str = ""


class WorkLogStore:
    def __init__(self, path: str):
        self.path = path
        self.data = {}
        self.load()

    def load(self):
        try:
            if os.path.exists(self.path):
                with open(self.path, "r", encoding="utf-8") as f:
                    self.data = json.load(f)
            else:
                self.data = {}
        except Exception:
            try:
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                backup = self.path + f".backup_{ts}"
                if os.path.exists(self.path):
                    os.replace(self.path, backup)
            except Exception:
                pass
            self.data = {}

        changed = False
        for _, entries in list(self.data.items()):
            if not isinstance(entries, list):
                continue
            for e in entries:
                if isinstance(e, dict) and "project" not in e:
                    e["project"] = "(sem projeto)"
                    changed = True
                if isinstance(e, dict) and "notes" not in e:
                    e["notes"] = ""
                    changed = True
        if changed:
            self.save()

    def save(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)

    def add_entry(self, d: date, entry: WorkLogEntry):
        key = d.isoformat()
        self.data.setdefault(key, [])
        self.data[key].append(
            {
                "project": entry.project,
                "activity": entry.activity,
                "planned_seconds": int(entry.planned_seconds),
                "spent_seconds": int(entry.spent_seconds),
                "started_at": entry.started_at,
                "finished_at": entry.finished_at,
                "notes": entry.notes,
            }
        )
        self.save()

    def list_days(self):
        return sorted(self.data.keys(), reverse=True)

    def get_day(self, day_key: str):
        return list(self.data.get(day_key, []))

    def update_entry(self, day_key: str, index: int, updated: dict):
        entries = self.data.get(day_key)
        if not entries or index < 0 or index >= len(entries):
            return
        entries[index] = updated
        self.save()

    def delete_entry(self, day_key: str, index: int):
        entries = self.data.get(day_key)
        if not entries or index < 0 or index >= len(entries):
            return
        del entries[index]
        if len(entries) == 0:
            del self.data[day_key]
        self.save()

    def delete_day(self, day_key: str):
        if day_key in self.data:
            del self.data[day_key]
            self.save()


def center_window(win: tk.Toplevel | tk.Tk, w: int, h: int):
    win.update_idletasks()
    sw = win.winfo_screenwidth()
    sh = win.winfo_screenheight()
    x = (sw // 2) - (w // 2)
    y = (sh // 2) - (h // 2)
    win.geometry(f"{w}x{h}+{x}+{y}")


class FlashingAlert(tk.Toplevel):
    def __init__(self, parent: tk.Tk, title: str, message: str):
        super().__init__(parent)
        self.title(title)
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self._is_red = False
        self._running = True

        self.configure(bg="white")
        frm = tk.Frame(self, bg="white")
        frm.pack(expand=True, fill="both")

        lbl = tk.Label(
            frm,
            text=message,
            font=("Segoe UI", 14, "bold"),
            justify="center",
            bg="white",
            padx=18,
            pady=18,
        )
        lbl.pack(expand=True, fill="both")

        btn = ttk.Button(frm, text="OK", command=self.close)
        btn.pack(pady=(0, 16))

        center_window(self, 440, 240)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(0, self._flash)

    def _flash(self):
        if not self._running:
            return
        self._is_red = not self._is_red
        bg = "#ff2d2d" if self._is_red else "white"
        fg = "white" if self._is_red else "#111"

        self.configure(bg=bg)
        for child in self.winfo_children():
            if isinstance(child, tk.Frame):
                child.configure(bg=bg)
                for g in child.winfo_children():
                    if isinstance(g, tk.Label):
                        g.configure(bg=bg, fg=fg)
        self.after(420, self._flash)

    def close(self):
        self._running = False
        self.destroy()


class EditEntryDialog(tk.Toplevel):
    def __init__(self, parent: tk.Tk, day_key: str, entry: dict):
        super().__init__(parent)
        self.title("Editar registro")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.result = None

        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text=f"Dia: {day_key}", font=("Segoe UI", 10, "bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 10)
        )

        ttk.Label(frm, text="Projeto/Cliente:").grid(row=1, column=0, sticky="w", pady=6)
        self.project_var = tk.StringVar(value=entry.get("project", ""))
        ttk.Entry(frm, textvariable=self.project_var, width=36).grid(row=1, column=1, sticky="ew", pady=6)

        ttk.Label(frm, text="Atividade:").grid(row=2, column=0, sticky="w", pady=6)
        self.activity_var = tk.StringVar(value=entry.get("activity", ""))
        ttk.Entry(frm, textvariable=self.activity_var, width=36).grid(row=2, column=1, sticky="ew", pady=6)

        ttk.Label(frm, text="Notas:").grid(row=3, column=0, sticky="nw", pady=6)
        self.notes_text = tk.Text(frm, height=2, width=36, font=("Segoe UI", 10))
        self.notes_text.grid(row=3, column=1, sticky="ew", pady=6)
        self.notes_text.insert("1.0", entry.get("notes", ""))

        ttk.Label(frm, text="Planejado (min):").grid(row=4, column=0, sticky="w", pady=6)
        self.planned_var = tk.StringVar(value=str(int(entry.get("planned_seconds", 0) // 60)))
        ttk.Entry(frm, textvariable=self.planned_var, width=10).grid(row=4, column=1, sticky="w", pady=6)

        ttk.Label(frm, text="Gasto (min):").grid(row=5, column=0, sticky="w", pady=6)
        self.spent_var = tk.StringVar(value=str(int(entry.get("spent_seconds", 0) // 60)))
        ttk.Entry(frm, textvariable=self.spent_var, width=10).grid(row=5, column=1, sticky="w", pady=6)

        btns = ttk.Frame(frm)
        btns.grid(row=6, column=0, columnspan=2, sticky="e", pady=(14, 0))
        ttk.Button(btns, text="Cancelar", command=self._cancel).pack(side="right", padx=(8, 0))
        ttk.Button(btns, text="Salvar", command=self._save).pack(side="right")

        frm.columnconfigure(1, weight=1)
        center_window(self, 520, 400)
        self.grab_set()

    def _cancel(self):
        self.result = None
        self.destroy()

    def _save(self):
        project = (self.project_var.get() or "").strip() or "(sem projeto)"
        activity = (self.activity_var.get() or "").strip()
        if not activity:
            messagebox.showwarning("Atenção", "A atividade não pode ficar vazia.")
            return
        try:
            planned_min = int((self.planned_var.get() or "0").strip())
            spent_min = int((self.spent_var.get() or "0").strip())
        except Exception:
            messagebox.showwarning("Atenção", "Planejado/Gasto precisam ser números inteiros (minutos).")
            return
        if planned_min < 0 or spent_min < 0:
            messagebox.showwarning("Atenção", "Planejado/Gasto não podem ser negativos.")
            return

        notes = self.notes_text.get("1.0", "end-1c").strip()
        self.result = {
            "project": project,
            "activity": activity,
            "planned_seconds": planned_min * 60,
            "spent_seconds": spent_min * 60,
            "notes": notes,
        }
        self.destroy()


class ManageProjectsDialog(tk.Toplevel):
    def __init__(self, parent, project_store: ProjectHistoryStore):
        super().__init__(parent)
        self.title("Gerenciar Projetos")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.project_store = project_store
        self.changed = False

        frm = ttk.Frame(self, padding=14)
        frm.pack(fill="both", expand=True)

        ttk.Label(frm, text="Projetos salvos:").pack(anchor="w", pady=(0, 6))

        list_frame = ttk.Frame(frm)
        list_frame.pack(fill="both", expand=True)

        scrollbar = ttk.Scrollbar(list_frame, orient="vertical")
        self.listbox = tk.Listbox(list_frame, yscrollcommand=scrollbar.set, selectmode="single", width=40, height=12)
        scrollbar.config(command=self.listbox.yview)
        self.listbox.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        btns = ttk.Frame(frm)
        btns.pack(fill="x", pady=(12, 0))
        ttk.Button(btns, text="Excluir selecionado", command=self._delete_selected).pack(side="left")
        ttk.Button(btns, text="Fechar", command=self.destroy).pack(side="right")

        self._populate_list()
        center_window(self, 400, 340)
        self.grab_set()

    def _populate_list(self):
        self.listbox.delete(0, "end")
        for name in sorted(self.project_store.projects, key=str.lower):
            self.listbox.insert("end", name)

    def _delete_selected(self):
        sel = self.listbox.curselection()
        if not sel:
            return
        name = self.listbox.get(sel[0])
        if messagebox.askyesno("Confirmar exclusão", f'Excluir o projeto "{name}"?', parent=self):
            self.project_store.remove(name)
            self.changed = True
            self._populate_list()


class SystemTrayIcon:
    WM_TRAYICON = 0x8001  # WM_USER + 1
    WM_RBUTTONUP = 0x0205
    WM_LBUTTONDBLCLK = 0x0203
    WM_COMMAND = 0x0111
    WM_DESTROY = 0x0002
    NIM_ADD = 0
    NIM_MODIFY = 1
    NIM_DELETE = 2
    NIF_MESSAGE = 1
    NIF_ICON = 2
    NIF_TIP = 4
    IDM_OPEN = 1001
    IDM_EXIT = 1002
    IDM_STARTSTOP = 1003

    def __init__(self, app):
        self.app = app
        self._hwnd = None
        self._icon = None
        self._running = False
        self._thread = None
        self._menu = None
        self._setup()

    def _setup(self):
        user32 = ctypes.windll.user32
        kernel32_local = ctypes.windll.kernel32
        hinstance = kernel32_local.GetModuleHandleW(None)

        WNDPROCTYPE = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.c_uint,
            ctypes.c_uint, ctypes.c_long
        )
        self._wndproc_ref = WNDPROCTYPE(self._wnd_proc)

        class WNDCLASSEX(ctypes.Structure):
            _fields_ = [
                ("cbSize", ctypes.c_uint),
                ("style", ctypes.c_uint),
                ("lpfnWndProc", WNDPROCTYPE),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", ctypes.c_void_p),
                ("hIcon", ctypes.c_void_p),
                ("hCursor", ctypes.c_void_p),
                ("hbrBackground", ctypes.c_void_p),
                ("lpszMenuName", ctypes.c_wchar_p),
                ("lpszClassName", ctypes.c_wchar_p),
                ("hIconSm", ctypes.c_void_p),
            ]

        class_name = "KeepAwakeTray_" + str(id(self))
        wc = WNDCLASSEX()
        wc.cbSize = ctypes.sizeof(WNDCLASSEX)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinstance
        wc.lpszClassName = class_name

        user32.RegisterClassExW(ctypes.byref(wc))

        self._hwnd = user32.CreateWindowExW(
            0, class_name, "KATray", 0,
            0, 0, 0, 0,
            ctypes.c_void_p(-3),  # HWND_MESSAGE
            None, hinstance, None
        )

        # Load icon from shell32.dll (icon index 16 = network drive, generic but visible)
        shell32 = ctypes.windll.shell32
        self._icon = shell32.ExtractIconW(hinstance, "shell32.dll", 16)
        if not self._icon or self._icon == 1:
            # Fallback to default app icon
            self._icon = user32.LoadIconW(None, ctypes.c_wchar_p(32512))  # IDI_APPLICATION

        self._add_tray_icon("Keep Awake + Time Tracker")
        self._running = True
        self._thread = threading.Thread(target=self._message_loop, daemon=True)
        self._thread.start()

    def _add_tray_icon(self, tooltip: str = "Keep Awake + Time Tracker"):
        try:
            self._notify(self.NIM_ADD, tooltip)
        except Exception:
            pass

    def _notify(self, msg: int, tooltip: str = "Keep Awake + Time Tracker"):
        try:
            class NOTIFYICONDATA(ctypes.Structure):
                _fields_ = [
                    ("cbSize", ctypes.c_ulong),
                    ("hWnd", ctypes.c_void_p),
                    ("uID", ctypes.c_uint),
                    ("uFlags", ctypes.c_uint),
                    ("uCallbackMessage", ctypes.c_uint),
                    ("hIcon", ctypes.c_void_p),
                    ("szTip", ctypes.c_wchar * 128),
                    ("dwState", ctypes.c_ulong),
                    ("dwStateMask", ctypes.c_ulong),
                    ("szInfo", ctypes.c_wchar * 256),
                    ("uVersion", ctypes.c_uint),
                    ("szInfoTitle", ctypes.c_wchar * 64),
                    ("dwInfoFlags", ctypes.c_ulong),
                ]

            nid = NOTIFYICONDATA()
            nid.cbSize = ctypes.sizeof(NOTIFYICONDATA)
            nid.hWnd = self._hwnd
            nid.uID = 1
            nid.uFlags = self.NIF_MESSAGE | self.NIF_ICON | self.NIF_TIP
            nid.uCallbackMessage = self.WM_TRAYICON
            nid.hIcon = self._icon
            nid.szTip = tooltip[:127]
            ctypes.windll.shell32.Shell_NotifyIconW(msg, ctypes.byref(nid))
        except Exception:
            pass

    def update_tooltip(self, tooltip: str):
        self._notify(self.NIM_MODIFY, tooltip)

    def remove(self):
        self._running = False
        try:
            self._notify(self.NIM_DELETE)
        except Exception:
            pass

    def _message_loop(self):
        user32 = ctypes.windll.user32

        class MSG(ctypes.Structure):
            _fields_ = [
                ("hwnd", ctypes.c_void_p),
                ("message", ctypes.c_uint),
                ("wParam", ctypes.c_uint),
                ("lParam", ctypes.c_long),
                ("time", ctypes.c_ulong),
                ("pt", ctypes.c_long * 2),
            ]

        msg = MSG()
        while self._running:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret == 0 or ret == -1:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _wnd_proc(self, hwnd, msg, wparam, lparam):
        user32 = ctypes.windll.user32
        if msg == self.WM_TRAYICON:
            if lparam == self.WM_RBUTTONUP:
                self._show_context_menu(hwnd)
                return 0
            elif lparam == self.WM_LBUTTONDBLCLK:
                self.app.after(0, self._open_app)
                return 0
        elif msg == self.WM_COMMAND:
            cmd = wparam & 0xFFFF
            if cmd == self.IDM_OPEN:
                self.app.after(0, self._open_app)
            elif cmd == self.IDM_STARTSTOP:
                self.app.after(0, self._toggle_timer)
            elif cmd == self.IDM_EXIT:
                self.app.after(0, self.app.on_close)
            return 0
        elif msg == self.WM_DESTROY:
            self._running = False
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _open_app(self):
        self.app.deiconify()
        self.app.lift()
        self.app.focus_force()

    def _toggle_timer(self):
        if self.app.timer_running:
            self.app.stop_and_save()
        else:
            self.app.start_timer()

    def _show_context_menu(self, hwnd):
        user32 = ctypes.windll.user32
        menu = user32.CreatePopupMenu()
        MF_STRING = 0x00000000
        MF_SEPARATOR = 0x00000800

        user32.AppendMenuW(menu, MF_STRING, self.IDM_OPEN, "Abrir")
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        timer_text = "Parar timer" if self.app.timer_running else "Iniciar timer"
        user32.AppendMenuW(menu, MF_STRING, self.IDM_STARTSTOP, timer_text)
        user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
        user32.AppendMenuW(menu, MF_STRING, self.IDM_EXIT, "Sair")

        class POINT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        pt = POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(hwnd)
        TPM_RETURNCMD = 0x0100
        TPM_NONOTIFY = 0x0080
        cmd = user32.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_NONOTIFY, pt.x, pt.y, 0, hwnd, None)
        user32.DestroyMenu(menu)
        if cmd == self.IDM_OPEN:
            self.app.after(0, self._open_app)
        elif cmd == self.IDM_STARTSTOP:
            self.app.after(0, self._toggle_timer)
        elif cmd == self.IDM_EXIT:
            self.app.after(0, self.app.on_close)


class ToggleSwitch(tk.Canvas):
    W, H = 40, 20

    def __init__(self, parent, command, bg):
        super().__init__(parent, width=self.W, height=self.H, bg=bg, highlightthickness=0, cursor="hand2")
        self.on = False
        self._draw()
        self.bind("<Button-1>", lambda e: command(not self.on))

    def set(self, on: bool):
        self.on = on
        self._draw()

    def _draw(self):
        self.delete("all")
        if self.on:
            track, border, knob, x = UI["ok"], UI["text"], UI["text"], 23
        else:
            track, border, knob, x = UI["field"], UI["off"], UI["off"], 3
        self.create_rectangle(1, 1, self.W - 1, self.H - 1, fill=track, outline=border)
        self.create_rectangle(x, 4, x + 12, 16, fill=knob, outline="")


class KeepAwakeTimeTracker(tk.Tk):
    WATER_POPUP_AUTO_CLOSE_MS = 30 * 1000

    MODE_COUNTDOWN = "countdown"
    MODE_STOPWATCH = "stopwatch"

    def __init__(self):
        super().__init__()
        self.title("Keep Awake + Time Tracker")
        self.geometry("1080x650")
        self.minsize(940, 600)

        self.active_keepawake = False
        self.store = WorkLogStore(default_data_path())
        self.project_store = ProjectHistoryStore(default_projects_path())
        self.settings = SettingsStore(default_settings_path())
        self._water_job = None

        self.timer_running = False
        self.timer_planned_seconds = 0
        self.timer_project_name = ""
        self.timer_activity_name = ""
        self.timer_started_iso = None
        self._timer_start_monotonic = None
        self._timer_target_monotonic = None
        self._tick_job = None

        self._selected_day_key = None
        self._tooltip_win = None
        self._tooltip_item = None

        self.tray = None
        self.water_enabled_var = tk.BooleanVar(value=self.settings.get("water_reminder_enabled"))
        self.water_interval_var = tk.StringVar(value=str(self.settings.get("water_reminder_minutes")))

        self._setup_style()
        self._build_ui()

        self._water_job = self.after(self._water_interval_ms(), self._water_reminder_loop)

        try:
            self.tray = SystemTrayIcon(self)
        except Exception:
            self.tray = None

        self.protocol("WM_DELETE_WINDOW", self.on_close)

        self.refresh_days_list(select_today=True)

    def _setup_style(self):
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        self.option_add("*Font", ("Segoe UI", 10))
        self.configure(bg=UI["bg"])

        # widgets tk "puros" (Text, Listbox, lista do Combobox) não passam pelo ttk.Style
        for key, value in {
            "*Text.background": UI["field"], "*Text.foreground": UI["text"], "*Text.insertBackground": UI["text"],
            "*Text.relief": "flat", "*Text.highlightThickness": 1,
            "*Text.highlightBackground": UI["line"], "*Text.highlightColor": UI["text"],
            "*Listbox.background": UI["surface"], "*Listbox.foreground": UI["text"], "*Listbox.relief": "flat",
            "*Listbox.highlightThickness": 1, "*Listbox.highlightBackground": UI["line"],
            "*Listbox.selectBackground": UI["text"], "*Listbox.selectForeground": UI["bg"],
            "*TCombobox*Listbox.background": UI["field"], "*TCombobox*Listbox.foreground": UI["text"],
            "*TCombobox*Listbox.selectBackground": UI["text"], "*TCombobox*Listbox.selectForeground": UI["bg"],
        }.items():
            self.option_add(key, value)

        style.configure(
            ".", background=UI["bg"], foreground=UI["text"], fieldbackground=UI["field"],
            bordercolor=UI["line"], lightcolor=UI["line"], darkcolor=UI["line"],
            troughcolor=UI["field"], focuscolor=UI["bg"], insertcolor=UI["text"],
        )
        style.configure("TLabelframe.Label", font=("Segoe UI", 10, "bold"))
        style.configure("Header.TLabel", font=("Segoe UI", 12, "bold"))
        style.configure("Subtle.TLabel", foreground=UI["muted"])

        style.configure("TButton", background=UI["surface"], padding=(14, 6), relief="flat")
        style.map("TButton", background=[("disabled", UI["bg"]), ("active", UI["hover"])], foreground=[("disabled", UI["off"])])
        for name, base, deep in (("Primary", UI["ok"], UI["ok_deep"]), ("Danger", UI["danger"], UI["danger_deep"])):
            style.configure(f"{name}.TButton", background=base)
            style.map(f"{name}.TButton", background=[("disabled", UI["bg"]), ("active", deep)], foreground=[("disabled", UI["off"])])

        for widget in ("TEntry", "TCombobox", "TSpinbox"):
            style.configure(widget, padding=6)
            style.map(
                widget,
                fieldbackground=[("disabled", UI["bg"])],
                foreground=[("disabled", UI["off"])],
                bordercolor=[("focus", UI["text"])],
                lightcolor=[("focus", UI["text"])],
            )
        style.configure("TCombobox", arrowcolor=UI["text"], background=UI["surface"])

        style.map("TCheckbutton", indicatorcolor=[("selected", UI["ok"]), ("!selected", UI["field"])])
        style.configure(
            "Seg.Toolbutton", padding=(18, 6), background=UI["surface"], foreground=UI["muted"],
            bordercolor=UI["line"], relief="flat",
        )
        style.map(
            "Seg.Toolbutton",
            background=[("disabled", "selected", UI["off"]), ("selected", UI["text"]), ("active", UI["hover"])],
            foreground=[("selected", UI["bg"])],
        )

        # abas escondidas: a navegação é a sidebar
        style.layout("Plain.TNotebook.Tab", [])
        style.configure("Plain.TNotebook", borderwidth=0, tabmargins=0, padding=0)

        style.configure(
            "Treeview", background=UI["surface"], fieldbackground=UI["surface"],
            rowheight=28, font=("Segoe UI", 10),
        )
        style.map("Treeview", background=[("selected", UI["text"])], foreground=[("selected", UI["bg"])])
        style.configure("Treeview.Heading", background=UI["side"], relief="flat", font=("Segoe UI", 10, "bold"))
        style.map("Treeview.Heading", background=[("active", UI["hover"])])
        for orient in ("Vertical", "Horizontal"):
            style.configure(f"{orient}.TScrollbar", background=UI["surface"], arrowcolor=UI["text"])

    def _build_ui(self):
        body = tk.Frame(self, bg=UI["bg"])
        body.pack(expand=True, fill="both")

        side = tk.Frame(body, bg=UI["side"], width=200)
        side.pack(side="left", fill="y")
        side.pack_propagate(False)
        tk.Frame(body, bg=UI["line"], width=1).pack(side="left", fill="y")

        tk.Label(side, text="Keep Awake", bg=UI["side"], fg=UI["text"], font=("Segoe UI", 12, "bold"), anchor="w").pack(
            fill="x", padx=16, pady=(16, 14)
        )
        self._nav = {}
        self._nav_current = "timer"
        for key, text in (("timer", "Timer"), ("log", "Worklog"), ("report", "Relatório")):
            self._add_nav_item(side, key, text)
        self._add_nav_item(side, "settings", "⚙  Ajustes", bottom=True)
        self._build_keepawake_card(side)

        content = tk.Frame(body, bg=UI["bg"])
        content.pack(side="left", expand=True, fill="both")

        nb = ttk.Notebook(content, style="Plain.TNotebook")
        nb.pack(expand=True, fill="both")
        self.nb = nb

        self.tab_timer = ttk.Frame(nb)
        self.tab_log = ttk.Frame(nb)
        self.tab_report = ttk.Frame(nb)
        self.tab_home = ttk.Frame(nb)
        for tab in (self.tab_timer, self.tab_log, self.tab_report, self.tab_home):
            nb.add(tab)
        self._tabs = {"timer": self.tab_timer, "log": self.tab_log, "report": self.tab_report, "settings": self.tab_home}

        home = ttk.Frame(self.tab_home, padding=28)
        home.pack(expand=True, fill="both")
        tk.Label(home, text="Ajustes", bg=UI["bg"], fg=UI["text"], font=("Segoe UI", 20, "bold")).pack(anchor="w", pady=(0, 16))

        settings_box = ttk.Labelframe(home, text="Configurações", padding=12)
        settings_box.pack(fill="x")

        water_row = ttk.Frame(settings_box)
        water_row.pack(fill="x", anchor="w")
        ttk.Checkbutton(
            water_row,
            text="Lembrete de hidratação",
            variable=self.water_enabled_var,
        ).pack(side="left")

        interval_row = ttk.Frame(settings_box)
        interval_row.pack(fill="x", anchor="w", pady=(6, 0))
        ttk.Label(interval_row, text="Intervalo (min):").pack(side="left")
        ttk.Spinbox(
            interval_row,
            from_=1,
            to=120,
            textvariable=self.water_interval_var,
            width=6,
        ).pack(side="left", padx=(8, 0))

        ttk.Button(settings_box, text="Salvar configurações", command=self._save_settings).pack(
            anchor="w", pady=(10, 0)
        )

        self._build_timer_tab()

        log = ttk.Frame(self.tab_log, padding=10)
        log.pack(expand=True, fill="both")

        top = ttk.Frame(log)
        top.pack(fill="x")

        self.selected_day_var = tk.StringVar(value="Dia: —")
        ttk.Label(top, textvariable=self.selected_day_var, style="Header.TLabel").pack(side="left")

        self.btn_edit_row = ttk.Button(top, text="Editar registro", command=self.edit_selected_entry)
        self.btn_edit_row.pack(side="right")

        self.btn_delete_row = ttk.Button(top, text="Excluir registro", command=self.delete_selected_entry)
        self.btn_delete_row.pack(side="right", padx=10)

        self.btn_export_csv = ttk.Button(top, text="Exportar CSV", command=self.export_selected_day_csv)
        self.btn_export_csv.pack(side="right", padx=10)

        self.btn_delete_day = ttk.Button(top, text="Excluir selecionados", command=self.delete_selected_day, state="disabled")
        self.btn_delete_day.pack(side="right", padx=10)

        self.selected_days_label = ttk.Label(top, text="")
        self.selected_days_label.pack(side="right", padx=(0, 6))

        content = ttk.Frame(log)
        content.pack(expand=True, fill="both", pady=(10, 0))

        left = ttk.Frame(content)
        left.pack(side="left", fill="y", expand=False, padx=(0, 12))

        ttk.Label(left, text="Dias", style="Subtle.TLabel").pack(anchor="w")
        self.days_list = tk.Listbox(left, width=14, height=20, selectmode="extended")
        self.days_list.pack(fill="y", expand=True)
        self.days_list.bind("<<ListboxSelect>>", lambda e: self.on_day_selected())
        self.days_list.bind("<<ListboxSelect>>", lambda e: self._on_days_selection_change(), add="+")

        right = ttk.Frame(content)
        right.pack(side="left", fill="both", expand=True)

        cols = ("project", "activity", "planned", "spent", "started", "finished")
        self.log_tree = ttk.Treeview(right, columns=cols, show="headings", height=9, selectmode="browse")

        self.log_tree.heading("project", text="Projeto/Cliente")
        self.log_tree.heading("activity", text="Atividade")
        self.log_tree.heading("planned", text="Planejado")
        self.log_tree.heading("spent", text="Gasto")
        self.log_tree.heading("started", text="Início")
        self.log_tree.heading("finished", text="Fim")

        self.log_tree.column("project", width=180, minwidth=120, anchor="w")
        self.log_tree.column("activity", width=260, minwidth=160, anchor="w")
        self.log_tree.column("planned", width=110, anchor="center", stretch=False)
        self.log_tree.column("spent", width=110, anchor="center", stretch=False)
        self.log_tree.column("started", width=90, anchor="center", stretch=False)
        self.log_tree.column("finished", width=90, anchor="center", stretch=False)

        self.log_tree.pack(fill="both", expand=True)
        self.log_tree.bind("<Motion>", self._on_tree_motion)
        self.log_tree.bind("<Leave>", self._on_tree_leave)

        self.total_var = tk.StringVar(value="Total do dia: —")
        ttk.Label(right, textvariable=self.total_var, font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(10, 0))

        self.project_totals_var = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.project_totals_var, style="Subtle.TLabel").pack(anchor="w", pady=(2, 0))

        ttk.Label(log, text=f"Arquivo do worklog: {self.store.path}", style="Subtle.TLabel").pack(anchor="w", pady=(10, 0))

        self._build_report_tab()
        self._on_mode_change()
        self._select_tab("timer")

    def _add_nav_item(self, parent, key: str, text: str, bottom: bool = False):
        row = tk.Frame(parent, bg=UI["side"])
        row.pack(side="bottom" if bottom else "top", fill="x")
        bar = tk.Frame(row, width=3, bg=UI["side"])
        bar.pack(side="left", fill="y")
        lbl = tk.Label(row, text=text, anchor="w", padx=13, pady=9, bg=UI["side"], fg=UI["muted"], cursor="hand2")
        lbl.pack(side="left", fill="x", expand=True)
        for w in (row, lbl):
            w.bind("<Button-1>", lambda e, k=key: self._select_tab(k))
            w.bind("<Enter>", lambda e, k=key: self._paint_nav(hover=k))
            w.bind("<Leave>", lambda e: self._paint_nav())
        self._nav[key] = (row, bar, lbl)

    def _paint_nav(self, hover: str | None = None):
        for key, (row, bar, lbl) in self._nav.items():
            selected = key == self._nav_current
            bg = UI["bg"] if selected else UI["hover"] if key == hover else UI["side"]
            row.config(bg=bg)
            lbl.config(bg=bg, fg=UI["text"] if selected else UI["muted"])
            bar.config(bg=UI["text"] if selected else bg)

    def _select_tab(self, key: str):
        self._nav_current = key
        self.nb.select(self._tabs[key])
        self._paint_nav()

    def _build_keepawake_card(self, parent):
        card = tk.Frame(parent, bg=UI["surface"], highlightbackground=UI["line"], highlightthickness=1, padx=10, pady=10)
        card.pack(side="bottom", fill="x", padx=12, pady=(0, 10))
        row = tk.Frame(card, bg=UI["surface"])
        row.pack(fill="x")
        txt = tk.Frame(row, bg=UI["surface"])
        txt.pack(side="left")
        title = tk.Label(txt, text="Manter ativo", bg=UI["surface"], fg=UI["text"], font=("Segoe UI", 10, "bold"))
        title.pack(anchor="w")
        self.ka_status_var = tk.StringVar(value="Desativado")
        status = tk.Label(txt, textvariable=self.ka_status_var, bg=UI["surface"], fg=UI["muted"], font=("Segoe UI", 9))
        status.pack(anchor="w")
        self.ka_switch = ToggleSwitch(row, self._toggle_keepawake, bg=UI["surface"])
        self.ka_switch.pack(side="right")
        self._ka_card = card
        self._ka_widgets = (card, row, txt, title, status, self.ka_switch)

    def _toggle_keepawake(self, on: bool):
        (self.activate_keepawake if on else self.deactivate_keepawake)()
        self._refresh_keepawake_card()

    def _refresh_keepawake_card(self):
        on = self.active_keepawake
        bg = UI["ok_deep"] if on else UI["surface"]
        for w in self._ka_widgets:
            w.config(bg=bg)
        self._ka_card.config(highlightbackground=UI["ok"] if on else UI["line"])
        self.ka_status_var.set("Tela não apaga" if on else "Desativado")
        self.ka_switch.set(on)

    @staticmethod
    def _card(parent):
        return tk.Frame(parent, bg=UI["surface"], highlightbackground=UI["line"], highlightthickness=1, padx=18, pady=18)

    def _chip(self, parent, text: str, command):
        chip = tk.Label(
            parent, text=text, cursor="hand2", bg=UI["surface"], fg=UI["muted"],
            highlightbackground=UI["line"], highlightthickness=1, padx=10, pady=2, font=("Segoe UI", 9),
        )
        chip.bind("<Button-1>", lambda e: command())
        chip.bind("<Enter>", lambda e: chip.config(bg=UI["hover"], fg=UI["text"]))
        chip.bind("<Leave>", lambda e: chip.config(bg=UI["surface"], fg=UI["muted"]))
        chip.pack(side="left", padx=(0, 6))

    def _pick_project(self, name: str):
        if not self.timer_running:
            self.project_entry.set(name)

    def _build_timer_tab(self):
        root = tk.Frame(self.tab_timer, bg=UI["bg"], padx=28, pady=22)
        root.pack(expand=True, fill="both")
        tk.Label(root, text="Timer", bg=UI["bg"], fg=UI["text"], font=("Segoe UI", 20, "bold")).pack(anchor="w", pady=(0, 16))

        cols = tk.Frame(root, bg=UI["bg"])
        cols.pack(expand=True, fill="both")
        cols.columnconfigure(0, weight=10, uniform="timer")
        cols.columnconfigure(1, weight=11, uniform="timer")

        dial = self._card(cols)
        dial.grid(row=0, column=0, sticky="new", padx=(0, 8))
        form = self._card(cols)
        form.grid(row=0, column=1, sticky="new", padx=(8, 0))

        # anel: trilho + arco (create_arc não tem antialiasing no Windows)
        c = tk.Canvas(dial, width=220, height=220, bg=UI["surface"], highlightthickness=0)
        c.pack(pady=(6, 0))
        box = (14, 14, 206, 206)
        c.create_arc(*box, start=90, extent=-359.99, style="arc", width=14, outline=UI["field"])
        self._dial_arc = c.create_arc(*box, start=90, extent=0, style="arc", width=14, outline=UI["text"])
        self._dial_time = c.create_text(110, 104, text="00:00", fill=UI["text"], font=("Segoe UI Light", 32))
        self._dial_caption = c.create_text(110, 142, text="pronto para iniciar", fill=UI["muted"], font=("Segoe UI", 9))
        self._dial = c

        self.timer_project_var = tk.StringVar(value="Nenhum timer ativo")
        self.timer_activity_var = tk.StringVar(value="")
        tk.Label(dial, textvariable=self.timer_project_var, bg=UI["surface"], fg=UI["text"],
                 font=("Segoe UI", 12, "bold"), wraplength=280).pack(pady=(14, 0))
        tk.Label(dial, textvariable=self.timer_activity_var, bg=UI["surface"], fg=UI["muted"], wraplength=280).pack()

        controls = tk.Frame(dial, bg=UI["surface"])
        controls.pack(pady=(18, 4))
        self.btn_start = ttk.Button(controls, text="Iniciar", style="Primary.TButton", command=self.start_timer)
        self.btn_stop = ttk.Button(controls, text="Parar e salvar", style="Primary.TButton", command=self.stop_and_save, state="disabled")
        self.btn_cancel = ttk.Button(controls, text="Cancelar", style="Danger.TButton", command=self.cancel_timer, state="disabled")
        for btn in (self.btn_start, self.btn_stop, self.btn_cancel):
            btn.pack(side="left", padx=4)

        def field(label: str):
            tk.Label(form, text=label, bg=UI["surface"], fg=UI["muted"], font=("Segoe UI", 9), anchor="w").pack(fill="x", pady=(0, 4))

        field("Projeto/Cliente")
        self.project_entry = ttk.Combobox(form, state="normal")
        self.project_entry.pack(fill="x")
        self.project_entry.bind("<KeyRelease>", self._on_project_key)
        self._chips = tk.Frame(form, bg=UI["surface"])
        self._chips.pack(fill="x", pady=(6, 14))
        self._refresh_project_combobox()

        field("Atividade")
        self.activity_entry = ttk.Entry(form)
        self.activity_entry.pack(fill="x", pady=(0, 14))

        field("Notas (opcional)")
        self.notes_text = tk.Text(form, height=3, width=40, font=("Segoe UI", 10))
        self.notes_text.pack(fill="x", pady=(0, 14))

        field("Modo")
        seg = tk.Frame(form, bg=UI["surface"])
        seg.pack(anchor="w", pady=(0, 14))
        self.timer_mode_var = tk.StringVar(value=self.MODE_COUNTDOWN)
        self.rb_countdown = ttk.Radiobutton(
            seg, text="Timer", style="Seg.Toolbutton", variable=self.timer_mode_var,
            value=self.MODE_COUNTDOWN, command=self._on_mode_change,
        )
        self.rb_stopwatch = ttk.Radiobutton(
            seg, text="Cronômetro", style="Seg.Toolbutton", variable=self.timer_mode_var,
            value=self.MODE_STOPWATCH, command=self._on_mode_change,
        )
        self.rb_countdown.pack(side="left")
        self.rb_stopwatch.pack(side="left")

        field("Duração (min)")
        self.minutes_var = tk.StringVar(value="")
        self.minutes_entry = ttk.Entry(form, width=10, textvariable=self.minutes_var)
        self.minutes_entry.pack(anchor="w")

    def _set_dial(self, text: str, fraction: float, caption: str | None = None):
        self._dial.itemconfig(self._dial_time, text=text)
        if caption is not None:
            self._dial.itemconfig(self._dial_caption, text=caption)
        self._dial.itemconfig(self._dial_arc, extent=-359.99 * max(0.0, min(1.0, fraction)))

    def _on_mode_change(self):
        if self.timer_running:
            return
        mode = self.timer_mode_var.get()
        if mode == self.MODE_STOPWATCH:
            self.minutes_var.set("")
            self.minutes_entry.config(state="disabled")
        else:
            self.minutes_entry.config(state="normal")

    def _refresh_project_combobox(self):
        self.project_entry.configure(values=sorted(self.project_store.projects, key=str.lower))
        for w in self._chips.winfo_children():
            w.destroy()
        for name in reversed(self.project_store.projects[-3:]):
            label = name if len(name) <= 14 else name[:13] + "…"
            self._chip(self._chips, label, lambda n=name: self._pick_project(n))
        self._chip(self._chips, "Gerenciar…", self._open_manage_projects)

    def _on_project_key(self, event=None):
        typed = self.project_entry.get().lower()
        all_projects = sorted(self.project_store.projects, key=str.lower)
        filtered = [p for p in all_projects if typed in p.lower()] if typed else all_projects
        self.project_entry.configure(values=filtered)

    def _open_manage_projects(self):
        dlg = ManageProjectsDialog(self, self.project_store)
        self.wait_window(dlg)
        if dlg.changed:
            self._refresh_project_combobox()

    def activate_keepawake(self):
        try:
            set_execution_state(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED)
            self.active_keepawake = True
        except Exception as e:
            messagebox.showerror("Erro", str(e))

    def deactivate_keepawake(self):
        try:
            set_execution_state(ES_CONTINUOUS)
            self.active_keepawake = False
        except Exception as e:
            messagebox.showerror("Erro", str(e))

    def _water_interval_ms(self) -> int:
        return int(self.settings.get("water_reminder_minutes")) * 60 * 1000

    def _water_reminder_loop(self):
        try:
            if self.settings.get("water_reminder_enabled"):
                self._show_water_popup()
        finally:
            self._water_job = self.after(self._water_interval_ms(), self._water_reminder_loop)

    def _show_water_popup(self):
        popup = tk.Toplevel(self)
        popup.title("Lembrete")
        popup.resizable(False, False)
        popup.attributes("-topmost", True)

        frm = ttk.Frame(popup, padding=14)
        frm.pack(expand=True, fill="both")

        ttk.Label(frm, text="💧 Hora de tomar água!", font=("Segoe UI", 12, "bold")).pack(anchor="center")
        ttk.Label(frm, text="Beba agora 🙂", style="Subtle.TLabel").pack(anchor="center", pady=(6, 0))

        center_window(popup, 320, 140)
        popup.after(self.WATER_POPUP_AUTO_CLOSE_MS, popup.destroy)

    def _cancel_tick(self):
        if self._tick_job is not None:
            try:
                self.after_cancel(self._tick_job)
            except Exception:
                pass
            self._tick_job = None

    def _set_inputs_state(self, running: bool):
        if running:
            self.project_entry.config(state="disabled")
            self.activity_entry.config(state="disabled")
            self.notes_text.config(state="disabled")
            self.rb_countdown.config(state="disabled")
            self.rb_stopwatch.config(state="disabled")
            if self.timer_mode_var.get() == self.MODE_COUNTDOWN:
                self.minutes_entry.config(state="disabled")
        else:
            self.project_entry.config(state="normal")
            self.activity_entry.config(state="normal")
            self.notes_text.config(state="normal")
            self.rb_countdown.config(state="normal")
            self.rb_stopwatch.config(state="normal")
            self._on_mode_change()

    def _elapsed_seconds(self, now_monotonic: float | None = None) -> int:
        if self._timer_start_monotonic is None:
            return 0
        now = now_monotonic if now_monotonic is not None else time.monotonic()
        return max(0, int(now - self._timer_start_monotonic))

    def start_timer(self):
        if self.timer_running:
            return

        project = (self.project_entry.get() or "").strip() or "(sem projeto)"
        activity = (self.activity_entry.get() or "").strip()
        if not activity:
            messagebox.showwarning("Atenção", "Informe o nome da atividade.")
            return

        mode = self.timer_mode_var.get()

        planned_seconds = 0
        if mode == self.MODE_COUNTDOWN:
            minutes_raw = (self.minutes_var.get() or "").strip()
            try:
                minutes = int(minutes_raw)
            except Exception:
                messagebox.showwarning("Atenção", "Informe a duração em minutos (número inteiro).")
                return
            if minutes <= 0:
                messagebox.showwarning("Atenção", "A duração precisa ser maior que 0 minuto.")
                return
            planned_seconds = minutes * 60

        self.timer_project_name = project
        self.timer_activity_name = activity
        self.timer_planned_seconds = planned_seconds
        self.timer_started_iso = datetime.now().isoformat(timespec="seconds")

        now_m = time.monotonic()
        self._timer_start_monotonic = now_m
        self._timer_target_monotonic = now_m + planned_seconds if planned_seconds > 0 else None

        self.timer_running = True
        self._update_worklog_tab_indicator()
        self._cancel_tick()

        self.timer_project_var.set(project)
        self.timer_activity_var.set(activity)

        if mode == self.MODE_STOPWATCH:
            self._set_dial("00:00", 1.0, "cronômetro")
        else:
            self._set_dial(seconds_to_hhmmss(planned_seconds), 1.0, f"restantes de {planned_seconds // 60} min")

        self.btn_start.config(state="disabled")
        self.btn_stop.config(state="normal")
        self.btn_cancel.config(state="normal")

        self._set_inputs_state(True)
        self._schedule_next_tick()

    def _schedule_next_tick(self):
        if not self.timer_running:
            return
        now = time.monotonic()
        next_boundary = (int(now) + 1)
        delay_ms = max(1, int((next_boundary - now) * 1000))
        self._tick_job = self.after(delay_ms, self._tick)

    def _tick(self):
        self._tick_job = None
        if not self.timer_running:
            return

        now = time.monotonic()
        elapsed = self._elapsed_seconds(now)

        mode = self.timer_mode_var.get()

        if mode == self.MODE_STOPWATCH:
            self._set_dial(seconds_to_hhmmss(elapsed), 1.0)
            self._schedule_next_tick()
            return

        remaining = max(0, self.timer_planned_seconds - elapsed)
        self._set_dial(seconds_to_hhmmss(remaining), remaining / self.timer_planned_seconds)

        if remaining <= 0:
            self._timer_finished()
            return

        self._schedule_next_tick()

    def _timer_finished(self):
        if not self.timer_running:
            return

        self.timer_running = False
        self._update_worklog_tab_indicator()
        self._cancel_tick()

        self._save_current_timer_entry(spent_seconds=self.timer_planned_seconds)

        FlashingAlert(
            self,
            title="Tempo acabou!",
            message=f"⏰ Tempo acabou!\n\n{self.timer_project_name}\n{self.timer_activity_name}",
        )

        self._reset_timer_ui(keep_inputs_text=True)
        self.refresh_days_list(select_today=True)

    def stop_and_save(self):
        if not self.timer_running:
            return

        self.timer_running = False
        self._update_worklog_tab_indicator()
        self._cancel_tick()

        spent = self._elapsed_seconds()
        self._save_current_timer_entry(spent_seconds=spent)

        self.project_store.add(self.timer_project_name)
        self._refresh_project_combobox()
        self._reset_timer_ui(keep_inputs_text=False)
        self.refresh_days_list(select_today=True)

    def cancel_timer(self):
        if not self.timer_running:
            return
        if messagebox.askyesno("Cancelar", "Cancelar? (não salva no worklog)"):
            self.timer_running = False
            self._update_worklog_tab_indicator()
            self._cancel_tick()
            self._reset_timer_ui(keep_inputs_text=True)

    def _save_current_timer_entry(self, spent_seconds: int):
        started_at = self.timer_started_iso or datetime.now().isoformat(timespec="seconds")
        finished_at = datetime.now().isoformat(timespec="seconds")
        notes = self.notes_text.get("1.0", "end-1c").strip()

        entry = WorkLogEntry(
            project=self.timer_project_name or "(sem projeto)",
            activity=self.timer_activity_name,
            planned_seconds=int(self.timer_planned_seconds),
            spent_seconds=int(max(0, spent_seconds)),
            started_at=started_at,
            finished_at=finished_at,
            notes=notes,
        )
        self.store.add_entry(date.today(), entry)

    def _reset_timer_ui(self, keep_inputs_text: bool):
        self.btn_start.config(state="normal")
        self.btn_stop.config(state="disabled")
        self.btn_cancel.config(state="disabled")

        self._set_inputs_state(False)

        self.notes_text.delete("1.0", "end")
        if not keep_inputs_text:
            self.project_entry.set("")
            self.activity_entry.delete(0, "end")

        self.timer_project_name = ""
        self.timer_activity_name = ""
        self.timer_planned_seconds = 0
        self.timer_started_iso = None
        self._timer_start_monotonic = None
        self._timer_target_monotonic = None

        self.timer_project_var.set("Nenhum timer ativo")
        self.timer_activity_var.set("")
        self._set_dial("00:00", 0.0, "pronto para iniciar")

        self._on_mode_change()

    def refresh_days_list(self, select_today: bool = False):
        days = self.store.list_days()
        today = date.today().isoformat()

        self.days_list.delete(0, "end")
        for d in days:
            self.days_list.insert("end", d)

        if not days:
            self._selected_day_key = None
            self.selected_day_var.set("Dia: —")
            self._render_day(None)
            return

        idx = 0
        if select_today and today in days:
            idx = days.index(today)

        self.days_list.selection_clear(0, "end")
        self.days_list.selection_set(idx)
        self.days_list.activate(idx)
        self.on_day_selected()

    def on_day_selected(self):
        sel = self.days_list.curselection()
        if not sel:
            self._selected_day_key = None
            self.selected_day_var.set("Dia: —")
            self._render_day(None)
            return

        day_key = self.days_list.get(sel[0])
        self._selected_day_key = day_key
        self.selected_day_var.set(f"Dia: {day_key}")
        self._render_day(day_key)

    def _render_day(self, day_key: str | None):
        for item in self.log_tree.get_children():
            self.log_tree.delete(item)

        if not day_key:
            self.total_var.set("Total do dia: —")
            self.project_totals_var.set("")
            return

        entries = self.store.get_day(day_key)
        total_spent = 0

        def time_only(iso_str: str) -> str:
            try:
                dt = datetime.fromisoformat(iso_str)
                return dt.strftime("%H:%M:%S")
            except Exception:
                return "—"

        for idx, e in enumerate(entries):
            total_spent += int(e.get("spent_seconds", 0))
            iid = str(idx)
            planned = int(e.get("planned_seconds", 0))
            planned_str = "—" if planned <= 0 else seconds_to_hhmmss(planned)
            self.log_tree.insert(
                "",
                "end",
                iid=iid,
                values=(
                    e.get("project", "(sem projeto)"),
                    e.get("activity", ""),
                    planned_str,
                    seconds_to_hhmmss(e.get("spent_seconds", 0)),
                    time_only(e.get("started_at", "")),
                    time_only(e.get("finished_at", "")),
                ),
            )

        self.total_var.set(f"Total do dia: {seconds_to_hours_str(total_spent)}")
        project_map = {}
        for e in entries:
            p = e.get("project", "(sem projeto)")
            project_map[p] = project_map.get(p, 0) + int(e.get("spent_seconds", 0))
        parts = [f"{p}: {seconds_to_hours_str(s)}" for p, s in sorted(project_map.items())]
        self.project_totals_var.set("  |  ".join(parts) if parts else "")

    def _selected_entry_index(self):
        sel = self.log_tree.selection()
        if not sel:
            return None
        try:
            return int(sel[0])
        except Exception:
            return None

    def edit_selected_entry(self):
        day_key = self._selected_day_key
        if not day_key:
            messagebox.showinfo("Info", "Selecione um dia.")
            return
        idx = self._selected_entry_index()
        if idx is None:
            messagebox.showinfo("Info", "Selecione um registro na tabela para editar.")
            return

        entries = self.store.get_day(day_key)
        if idx < 0 or idx >= len(entries):
            messagebox.showwarning("Atenção", "Registro inválido.")
            return

        dialog = EditEntryDialog(self, day_key, entries[idx])
        self.wait_window(dialog)

        if dialog.result is None:
            return

        updated = dict(entries[idx])
        updated["project"] = dialog.result["project"]
        updated["activity"] = dialog.result["activity"]
        updated["planned_seconds"] = int(dialog.result["planned_seconds"])
        updated["spent_seconds"] = int(dialog.result["spent_seconds"])
        updated["notes"] = dialog.result.get("notes", "")

        self.store.update_entry(day_key, idx, updated)
        self._render_day(day_key)

    def delete_selected_entry(self):
        day_key = self._selected_day_key
        if not day_key:
            messagebox.showinfo("Info", "Selecione um dia.")
            return
        idx = self._selected_entry_index()
        if idx is None:
            messagebox.showinfo("Info", "Selecione um registro na tabela para excluir.")
            return

        if messagebox.askyesno("Excluir", "Excluir este registro? Essa ação não pode ser desfeita."):
            self.store.delete_entry(day_key, idx)
            self.refresh_days_list(select_today=(day_key == date.today().isoformat()))

    def _on_days_selection_change(self):
        sel = self.days_list.curselection()
        n = len(sel)
        if n == 0:
            self.selected_days_label.config(text="")
            self.btn_delete_day.config(state="disabled")
        elif n == 1:
            self.selected_days_label.config(text="1 dia selecionado")
            self.btn_delete_day.config(state="normal")
        else:
            self.selected_days_label.config(text=f"{n} dias selecionados")
            self.btn_delete_day.config(state="normal")

    def delete_selected_day(self):
        sel = self.days_list.curselection()
        if not sel:
            return

        day_keys = [self.days_list.get(i) for i in sel]
        n = len(day_keys)

        if n == 1:
            msg = f"Deseja excluir o dia {day_keys[0]}?\n\nEssa ação não pode ser desfeita."
        else:
            msg = f"Deseja excluir {n} dias selecionados?\n\nEssa ação não pode ser desfeita."

        if messagebox.askyesno("Excluir dias", msg):
            for day_key in day_keys:
                self.store.delete_day(day_key)
            self.refresh_days_list(select_today=True)

    def export_selected_day_csv(self):
        day_key = self._selected_day_key
        if not day_key:
            messagebox.showinfo("Info", "Selecione um dia para exportar.")
            return

        entries = self.store.get_day(day_key)
        if not entries:
            messagebox.showinfo("Info", "Este dia não tem registros.")
            return

        default_name = f"worklog_{day_key}.csv"
        path = filedialog.asksaveasfilename(
            title="Salvar CSV",
            defaultextension=".csv",
            initialfile=default_name,
            filetypes=[("CSV", "*.csv"), ("Todos", "*.*")],
        )
        if not path:
            return

        total_spent = sum(int(e.get("spent_seconds", 0)) for e in entries)

        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["Dia", day_key])
            w.writerow(["Total", seconds_to_hours_str(total_spent)])
            w.writerow([])
            w.writerow(["Projeto/Cliente", "Atividade", "Planejado (hh:mm:ss)", "Gasto (hh:mm:ss)", "Início", "Fim"])

            for e in entries:
                def fmt_time(iso_str: str) -> str:
                    try:
                        return datetime.fromisoformat(iso_str).strftime("%H:%M:%S")
                    except Exception:
                        return ""

                planned = int(e.get("planned_seconds", 0))
                planned_str = "" if planned <= 0 else seconds_to_hhmmss(planned)

                w.writerow(
                    [
                        e.get("project", "(sem projeto)"),
                        e.get("activity", ""),
                        planned_str,
                        seconds_to_hhmmss(e.get("spent_seconds", 0)),
                        fmt_time(e.get("started_at", "")),
                        fmt_time(e.get("finished_at", "")),
                    ]
                )

        messagebox.showinfo("Exportado", f"CSV salvo em:\n{path}")

    def _update_worklog_tab_indicator(self):
        text = "Worklog ⏱" if self.timer_running else "Worklog"
        self._nav["log"][2].config(text=text)
        if self.tray:
            try:
                tooltip = "⏱ Timer ativo — Keep Awake" if self.timer_running else "Keep Awake + Time Tracker"
                self.tray.update_tooltip(tooltip)
            except Exception:
                pass

    def _on_tree_motion(self, event):
        item = self.log_tree.identify_row(event.y)
        if item == self._tooltip_item:
            if self._tooltip_win:
                self._tooltip_win.geometry(f"+{event.x_root + 14}+{event.y_root + 14}")
            return
        self._destroy_tooltip()
        self._tooltip_item = item
        if not item:
            return
        try:
            idx = int(item)
        except Exception:
            return
        if not self._selected_day_key:
            return
        entries = self.store.get_day(self._selected_day_key)
        if idx < 0 or idx >= len(entries):
            return
        notes = entries[idx].get("notes", "").strip()
        if not notes:
            return
        self._tooltip_win = tk.Toplevel(self)
        self._tooltip_win.overrideredirect(True)
        self._tooltip_win.attributes("-topmost", True)
        frm = tk.Frame(self._tooltip_win, background="#ffffcc", relief="solid", borderwidth=1)
        frm.pack()
        tk.Label(frm, text=notes, background="#ffffcc", font=("Segoe UI", 9),
                 justify="left", wraplength=300, padx=6, pady=4).pack()
        self._tooltip_win.geometry(f"+{event.x_root + 14}+{event.y_root + 14}")

    def _on_tree_leave(self, event=None):
        self._destroy_tooltip()

    def _destroy_tooltip(self):
        self._tooltip_item = None
        if self._tooltip_win:
            try:
                self._tooltip_win.destroy()
            except Exception:
                pass
            self._tooltip_win = None

    def _save_settings(self):
        try:
            minutes = int(self.water_interval_var.get())
        except ValueError:
            messagebox.showwarning("Atenção", "Intervalo deve ser um número inteiro.")
            return
        if not (1 <= minutes <= 120):
            messagebox.showwarning("Atenção", "Intervalo deve estar entre 1 e 120 minutos.")
            return
        self.settings.set("water_reminder_minutes", minutes)
        self.settings.set("water_reminder_enabled", self.water_enabled_var.get())
        if self._water_job is not None:
            try:
                self.after_cancel(self._water_job)
            except Exception:
                pass
            self._water_job = None
        self._water_job = self.after(self._water_interval_ms(), self._water_reminder_loop)
        messagebox.showinfo("Salvo", "Configurações salvas com sucesso.")

    def _build_report_tab(self):
        report = ttk.Frame(self.tab_report, padding=10)
        report.pack(expand=True, fill="both")

        # Controls
        ctrl = ttk.Labelframe(report, text="Período", padding=10)
        ctrl.pack(fill="x")

        self.report_period_var = tk.StringVar(value="month")
        periods = [
            ("Esta semana", "week"),
            ("Este mês", "month"),
            ("Personalizado", "custom"),
        ]
        for label, val in periods:
            ttk.Radiobutton(
                ctrl, text=label, variable=self.report_period_var,
                value=val, command=self._on_report_period_change
            ).pack(side="left", padx=(0, 12))

        custom_row = ttk.Frame(ctrl)
        custom_row.pack(side="left", padx=(16, 0))
        ttk.Label(custom_row, text="De:").pack(side="left")
        self.report_from_var = tk.StringVar(value=date.today().replace(day=1).isoformat())
        self.report_from_entry = ttk.Entry(custom_row, textvariable=self.report_from_var, width=12)
        self.report_from_entry.pack(side="left", padx=(4, 8))
        ttk.Label(custom_row, text="Até:").pack(side="left")
        self.report_to_var = tk.StringVar(value=date.today().isoformat())
        self.report_to_entry = ttk.Entry(custom_row, textvariable=self.report_to_var, width=12)
        self.report_to_entry.pack(side="left", padx=(4, 0))

        ttk.Button(ctrl, text="Gerar", command=self._render_report).pack(side="left", padx=(16, 0))

        self._on_report_period_change()

        # Table
        table_frame = ttk.Labelframe(report, text="Total por projeto", padding=8)
        table_frame.pack(fill="x", pady=(10, 0))

        cols_r = ("project", "total", "count")
        self.report_tree = ttk.Treeview(table_frame, columns=cols_r, show="headings", height=6, selectmode="none")
        self.report_tree.heading("project", text="Projeto/Cliente")
        self.report_tree.heading("total", text="Total")
        self.report_tree.heading("count", text="Atividades")
        self.report_tree.column("project", width=280, minwidth=180, anchor="w")
        self.report_tree.column("total", width=120, anchor="center", stretch=False)
        self.report_tree.column("count", width=90, anchor="center", stretch=False)
        self.report_tree.pack(fill="both", expand=True)

        # Chart
        chart_frame = ttk.Labelframe(report, text="Gráfico de horas", padding=8)
        chart_frame.pack(fill="both", expand=True, pady=(10, 0))

        self.report_canvas = tk.Canvas(chart_frame, background=UI["bg"], highlightthickness=0, height=200)
        self.report_canvas.pack(fill="both", expand=True)
        self.report_canvas.bind("<Configure>", self._on_report_canvas_resize)

    def _on_report_period_change(self):
        is_custom = self.report_period_var.get() == "custom"
        state = "normal" if is_custom else "disabled"
        self.report_from_entry.config(state=state)
        self.report_to_entry.config(state=state)

    def _render_report(self):
        period = self.report_period_var.get()
        today = date.today()

        if period == "week":
            start = today - timedelta(days=today.weekday())
            end = today
        elif period == "month":
            start = today.replace(day=1)
            end = today
        else:
            try:
                start = date.fromisoformat(self.report_from_var.get().strip())
                end = date.fromisoformat(self.report_to_var.get().strip())
            except ValueError:
                messagebox.showwarning("Atenção", "Datas inválidas. Use o formato AAAA-MM-DD.")
                return
            if start > end:
                messagebox.showwarning("Atenção", "A data inicial deve ser anterior à data final.")
                return

        # Aggregate
        project_map: dict = {}
        project_count: dict = {}
        for day_key, entries in self.store.data.items():
            try:
                d = date.fromisoformat(day_key)
            except ValueError:
                continue
            if not (start <= d <= end):
                continue
            for e in entries:
                p = e.get("project", "(sem projeto)")
                project_map[p] = project_map.get(p, 0) + int(e.get("spent_seconds", 0))
                project_count[p] = project_count.get(p, 0) + 1

        # Sort by total desc
        sorted_projects = sorted(project_map.items(), key=lambda x: x[1], reverse=True)

        # Populate table
        for item in self.report_tree.get_children():
            self.report_tree.delete(item)
        for proj, secs in sorted_projects:
            self.report_tree.insert("", "end", values=(
                proj,
                seconds_to_hours_str(secs),
                project_count.get(proj, 0),
            ))

        # Draw chart
        self._draw_bar_chart(sorted_projects)

    def _on_report_canvas_resize(self, event=None):
        if hasattr(self, "_last_chart_data"):
            self._draw_bar_chart(self._last_chart_data)

    def _draw_bar_chart(self, data: list):
        self._last_chart_data = data
        canvas = self.report_canvas
        canvas.delete("all")
        canvas.update_idletasks()

        cw = canvas.winfo_width() or 600
        ch = canvas.winfo_height() or 200

        if not data:
            canvas.create_text(cw // 2, ch // 2, text="Sem dados para o período selecionado",
                               fill=UI["muted"], font=("Segoe UI", 11))
            return

        margin_left = 60
        margin_right = 20
        margin_top = 20
        margin_bottom = 50

        plot_w = cw - margin_left - margin_right
        plot_h = ch - margin_top - margin_bottom

        max_secs = max(s for _, s in data) or 1
        bar_count = len(data)
        bar_width = max(8, min(60, (plot_w // bar_count) - 6))
        spacing = max(2, (plot_w - bar_width * bar_count) // (bar_count + 1))

        colors = ["#4a90d9", "#5ba85a", "#e8882a", "#b44fd8", "#d95555",
                  "#3ab8c8", "#e8c62a", "#7b6ed6", "#e86285", "#58b89a"]

        # Y-axis labels (0h, max/2, max)
        max_hours = max_secs / 3600
        for frac, label in [(0, "0h"), (0.5, f"{max_hours/2:.1f}h"), (1.0, f"{max_hours:.1f}h")]:
            y = margin_top + plot_h - int(frac * plot_h)
            canvas.create_line(margin_left - 4, y, margin_left, y, fill="#aaa")
            canvas.create_text(margin_left - 6, y, text=label, anchor="e",
                               font=("Segoe UI", 8), fill=UI["muted"])

        # X axis line
        canvas.create_line(margin_left, margin_top + plot_h, margin_left + plot_w, margin_top + plot_h,
                           fill="#ccc")
        # Y axis line
        canvas.create_line(margin_left, margin_top, margin_left, margin_top + plot_h, fill="#ccc")

        for i, (proj, secs) in enumerate(data):
            bar_h = int((secs / max_secs) * plot_h)
            x0 = margin_left + spacing + i * (bar_width + spacing)
            y0 = margin_top + plot_h - bar_h
            x1 = x0 + bar_width
            y1 = margin_top + plot_h

            color = colors[i % len(colors)]
            canvas.create_rectangle(x0, y0, x1, y1, fill=color, outline="")

            # Value label on top of bar
            canvas.create_text((x0 + x1) // 2, y0 - 4, text=seconds_to_hours_str(secs),
                                font=("Segoe UI", 8), fill=UI["text"], anchor="s")

            # Project label (truncated)
            short_name = proj[:10] + "…" if len(proj) > 10 else proj
            canvas.create_text((x0 + x1) // 2, y1 + 6, text=short_name,
                                font=("Segoe UI", 8), fill=UI["text"], anchor="n", angle=0)

    def on_close(self):
        try:
            if self.timer_running:
                choice = messagebox.askyesnocancel(
                    "Sair",
                    "O timer está em execução.\n\nSim: parar e salvar\nNão: cancelar sem salvar\nCancelar: voltar",
                )
                if choice is None:
                    return
                if choice:
                    self.stop_and_save()
                else:
                    self.timer_running = False
                    self._cancel_tick()
            set_execution_state(ES_CONTINUOUS)
        except Exception:
            try:
                set_execution_state(ES_CONTINUOUS)
            except Exception:
                pass
        if self.tray:
            try:
                self.tray.remove()
            except Exception:
                pass
        self.destroy()


if __name__ == "__main__":
    app = KeepAwakeTimeTracker()
    app.mainloop()
