import tkinter as tk
from tkinter import filedialog, messagebox
import json
import shutil
import os
import math

try:
    import ezdxf
except ImportError:
    ezdxf = None


# ===================== PATHS ===================== #

def get_base_dir():
    try:
        return os.path.dirname(os.path.abspath(__file__))
    except NameError:
        return os.getcwd()


BASE_DIR = get_base_dir()
CONFIGS_DIR = os.path.join(BASE_DIR, "configs")
CURRENT_JSON = os.path.join(
    BASE_DIR, "configs", "config", "current.json"
)

DEFAULT_TOOL_PARAMS = {
    "D11": "345",
    "D21": "349",
    "D31": "566.5",
    "D41": "15",
    "R11": "162.5",
    "R21": "12.5",

    "D12": "345",
    "D22": "349",
    "D32": "566.5",
    "D42": "15",
    "R12": "162.5",
    "R22": "7.5",

    "D13": "345",
    "D23": "349",
    "D33": "566.5",
    "D43": "15",
    "R13": "162.5",
    "R23": "5.5",
}



# DXF templates live here
TOOL_WINDOW_DIR = os.path.join(BASE_DIR, "resource")

# Saved user configurations live here (per-project folders)
PROJECTS_DIR = os.path.join(CONFIGS_DIR, "project")

# Current project pointer
CURRENT_DIR = os.path.join(CONFIGS_DIR, "config")
CURRENT_FILE = os.path.join(CURRENT_DIR, "current.json")

os.makedirs(TOOL_WINDOW_DIR, exist_ok=True)
os.makedirs(PROJECTS_DIR, exist_ok=True)
os.makedirs(CURRENT_DIR, exist_ok=True)


def next_config_filename(project_name: str):
    safe = project_name.replace(" ", "_").upper()

    # each project has its own folder
    project_dir = os.path.join(PROJECTS_DIR, safe)
    os.makedirs(project_dir, exist_ok=True)

    path = os.path.join(project_dir, f"{safe}.json")
    return path


# ===================== DXF CANVAS ===================== #

class DXFCanvas(tk.Canvas):
    def __init__(self, master):
        super().__init__(master, bg="white")
        self.world_lines = []
        self.world_texts = []
        self.world_bbox = None
        self.view_bbox = None
        self.bind("<Configure>", lambda e: self.redraw())

    # ---------- VIEW CONTROLS ---------- #

    def reset_view(self):
        self.view_bbox = None
        self.redraw()

    def zoom(self, factor):
        if not self.world_bbox:
            return
        minx, miny, maxx, maxy = self.view_bbox or self.world_bbox
        cx = (minx + maxx) / 2
        cy = (miny + maxy) / 2
        w = (maxx - minx) * factor
        h = (maxy - miny) * factor
        self.view_bbox = (
            cx - w / 2, cy - h / 2,
            cx + w / 2, cy + h / 2
        )
        self.redraw()

    def pan(self, dx, dy):
        if not self.view_bbox:
            self.view_bbox = self.world_bbox
        minx, miny, maxx, maxy = self.view_bbox
        w = maxx - minx
        h = maxy - miny
        self.view_bbox = (
            minx + dx * w, miny + dy * h,
            maxx + dx * w, maxy + dy * h
        )
        self.redraw()

    # ---------- DXF LOAD ---------- #

    def load_dxf(self, path):
        self.delete("all")
        self.world_lines.clear()
        self.world_texts.clear()
        self.world_bbox = None
        self.view_bbox = None

        if not ezdxf or not os.path.isfile(path):
            return

        doc = ezdxf.readfile(path)
        msp = doc.modelspace()

        xs, ys = [], []

        def add(x, y):
            xs.append(x)
            ys.append(y)

        def seg(x1, y1, x2, y2):
            self.world_lines.append((x1, y1, x2, y2))
            add(x1, y1)
            add(x2, y2)

        for e in msp.query("LINE"):
            seg(e.dxf.start.x, e.dxf.start.y,
                e.dxf.end.x, e.dxf.end.y)

        for e in msp.query("LWPOLYLINE POLYLINE"):
            pts = [(p[0], p[1]) for p in e] if e.dxftype() == "LWPOLYLINE" \
                else [(v.dxf.x, v.dxf.y) for v in e.vertices]
            closed = e.closed if e.dxftype() == "LWPOLYLINE" else bool(e.dxf.flags & 1)
            for i in range(len(pts) - 1):
                seg(*pts[i], *pts[i + 1])
            if closed and len(pts) > 2:
                seg(*pts[-1], *pts[0])

        for e in msp.query("CIRCLE"):
            cx, cy, r = e.dxf.center.x, e.dxf.center.y, e.dxf.radius
            for i in range(64):
                a1 = 2 * math.pi * i / 64
                a2 = 2 * math.pi * (i + 1) / 64
                seg(cx + r * math.cos(a1), cy + r * math.sin(a1),
                    cx + r * math.cos(a2), cy + r * math.sin(a2))

        for e in msp.query("ARC"):
            cx, cy, r = e.dxf.center.x, e.dxf.center.y, e.dxf.radius
            sa, ea = e.dxf.start_angle, e.dxf.end_angle
            if ea < sa:
                ea += 360
            step = (ea - sa) / 64
            for i in range(64):
                a1 = math.radians(sa + step * i)
                a2 = math.radians(sa + step * (i + 1))
                seg(cx + r * math.cos(a1), cy + r * math.sin(a1),
                    cx + r * math.cos(a2), cy + r * math.sin(a2))

        for e in msp.query("SPLINE ELLIPSE"):
            try:
                pts = list(e.construction_tool().approximate(100))
                for i in range(len(pts) - 1):
                    seg(pts[i][0], pts[i][1],
                        pts[i + 1][0], pts[i + 1][1])
            except Exception:
                pass

        for e in msp.query("TEXT"):
            self.world_texts.append(
                (e.dxf.insert.x, e.dxf.insert.y,
                 e.dxf.text, float(e.dxf.height or 2.5), "center")
            )
            add(e.dxf.insert.x, e.dxf.insert.y)

        for e in msp.query("MTEXT"):
            self.world_texts.append(
                (e.dxf.insert.x, e.dxf.insert.y,
                 e.plain_text(), float(e.dxf.char_height or 2.5), "center")
            )
            add(e.dxf.insert.x, e.dxf.insert.y)

        if xs and ys:
            self.world_bbox = (min(xs), min(ys), max(xs), max(ys))

        self.redraw()

    def redraw(self):
        self.delete("all")
        bbox = self.view_bbox or self.world_bbox
        if not bbox:
            return

        minx, miny, maxx, maxy = bbox
        w, h = self.winfo_width(), self.winfo_height()
        margin = 20

        scale = min(
            (w - 2 * margin) / (maxx - minx),
            (h - 2 * margin) / (maxy - miny)
        )

        def wc(x, y):
            return (
                margin + (x - minx) * scale,
                h - margin - (y - miny) * scale
            )

        for x1, y1, x2, y2 in self.world_lines:
            self.create_line(*wc(x1, y1), *wc(x2, y2))

        for x, y, txt, hgt, anchor in self.world_texts:
            px = max(6, min(int(hgt * scale), 40))
            self.create_text(*wc(x, y),
                             text=txt,
                             font=("Helvetica", px),
                             anchor=anchor)


# ===================== UI SCREENS ===================== #

class MainMenuScreen(tk.Frame):
    def __init__(self, master):
        super().__init__(master)
        tk.Label(self, text="Tool Parameter Configrator Terminal",
                 font=("Helvetica", 18, "bold")).pack(pady=30)

        tk.Button(self, text="Start New", width=25,
                  command=master.start_new).pack(pady=5)
        tk.Button(self, text="Open Last Viewed", width=25,
                  command=master.open_last_viewed).pack(pady=5)
        tk.Button(self, text="Open from File", width=25,
                  command=master.open_from_file).pack(pady=5)

        # ===== GEOMETRY FIX (PATCHED) =====
        self.geom_btn = tk.Button(
            self,
            text="To Drawing",
            width=25,
            command=master.take_to_geometry_fix,
            state="normal" if master.is_legitimate_project() else "disabled"
        )
        self.geom_btn.pack(pady=12)

        

        tk.Button(
            self,
            text="Back to Previous Screen",
            width=25,
            command=master.exit_to_main_menu
        ).pack(pady=5)

        




class FileSelectionScreen(tk.Frame):
    REQUIRED = ["Mandril", "Profile", "Roller 1", "Roller 2", "Roller 3"]

    def _update_json_status(self):
        path = getattr(self.master, 'config_path', None)
        if path:
            self._json_status_label.config(text=f"Active JSON: {path}")
        else:
            self._json_status_label.config(text="Active JSON: <no project JSON loaded>")

    def _reload_from_json(self):
        # Re-read current.json and project JSON, then refresh UI
        try:
            self.master._load_current()
            # ensure config_path reflects current.json
            try:
                import json, os
                with open(CURRENT_JSON, 'r', encoding='utf-8') as cf:
                    info = json.load(cf)
                self.master.config_path = info.get('path')
            except Exception:
                self.master.config_path = None
            if isinstance(getattr(self.master, 'project_data', None), dict):
                loaded = self.master.project_data.get('files', {}) or {}
                self.files.clear()
                for k in self.REQUIRED:
                    if k in loaded:
                        self.files[k] = loaded[k]
        except Exception:
            pass
        self._refresh()
        self._update_json_status()

    REQUIRED = ["Mandril", "Profile", "Roller 1", "Roller 2", "Roller 3"]

    def __init__(self, master):
        super().__init__(master)
        self.master = master

        # --- normalize loaded files from project JSON ---
        self.files = {}
        if isinstance(getattr(master, "project_data", None), dict):
            loaded = master.project_data.get("files", {}) or {}
            for k in self.REQUIRED:
                if k in loaded:
                    self.files[k] = loaded[k]

        container = tk.Frame(self)
        container.pack(expand=True)

        tk.Label(
            container,
            text="Select Required Files",
            font=("Helvetica", 14, "bold")
        ).pack(pady=10)

        self.rows = {}

        for name in self.REQUIRED:
            row = tk.Frame(container)
            row.pack(anchor="center", pady=6)

            tk.Label(row, text=name, width=15, anchor="w").pack(side="left")

            indicator = tk.Label(row, width=2)
            indicator.pack(side="left", padx=4)

            tk.Button(
                row,
                text="Browse",
                command=lambda n=name: self.select_file(n)
            ).pack(side="left", padx=6)

            self.rows[name] = indicator

        self.next_btn = tk.Button(container, text="Next", command=self.finish)

        tk.Button(
            container,
            text="Refresh",
            command=self._reload_from_json
        ).pack(pady=6)

        tk.Button(
            container,
            text="Back to Main Menu",
            command=self.back_to_menu
        ).pack(pady=10)

        # IMPORTANT: force refresh AFTER full UI build
        self.after(0, self._refresh)

        # --- status bar showing active JSON ---
        status = tk.Frame(self, relief="sunken", bd=1)
        status.pack(side="bottom", fill="x")
        self._json_status_label = tk.Label(
            status,
            text="",
            anchor="w"
        )
        self._json_status_label.pack(fill="x", padx=6)
        self._update_json_status()


    def _refresh(self):
        all_valid = True
        for name, lbl in self.rows.items():
            path = self.files.get(name)
            if path and isinstance(path, str) and os.path.isfile(path):
                lbl.config(text="✔", fg="green")
            else:
                lbl.config(text="❌", fg="red")
                all_valid = False

        if all_valid:
            self.next_btn.pack(pady=16)
        else:
            self.next_btn.pack_forget()

    def select_file(self, name):
        path = filedialog.askopenfilename(filetypes=[("DXF Files", "*.dxf")])
        if not path:
            return
        self.files[name] = path
        self._refresh()
        self._update_json_status()

    
    def finish(self):
        # If files already loaded from project JSON and valid, proceed directly
        files = self.files
        all_valid = True
        for key in self.REQUIRED:
            path = files.get(key)
            if not path or not os.path.isfile(path):
                all_valid = False
                break

        if all_valid and self.master.config_path:
            # Project already exists, do not recopy files
            self.master.project_data["files"] = files
            self.master.project_data.setdefault("parameters", {})
            self.master.open_tool(1)
            return

        # Fresh project flow (copy files)
        project_name = os.path.splitext(
            os.path.basename(self.files["Profile"])
        )[0]

        safe = project_name.replace(" ", "_").upper()
        project_dir = os.path.join(PROJECTS_DIR, safe)
        originals_dir = os.path.join(project_dir, "original-files")
        os.makedirs(originals_dir, exist_ok=True)

        copied_files = {}
        for label, src_path in self.files.items():
            dst = os.path.join(originals_dir, os.path.basename(src_path))
            shutil.copy2(src_path, dst)
            copied_files[label] = dst

        self.master.project_data["files"] = copied_files
        self.master.project_data.setdefault("parameters", {})
        self.master.config_path = next_config_filename(project_name)
        self.master.current_project_name = project_name

        self.master.save_progress()
        self.master.open_tool(1)


    def back_to_menu(self):
        self.master.project_data = {}
        self.master.config_path = None
        self.master.exit_to_main_menu()


class ToolScreen(tk.Frame):
    PARAMS = [
        ("D1", "Distance from Roller Spindle Z-Zero to Base"),
        ("D2", "Distance from Mandril Z-Zero to Base"),
        ("D3", "Distance from Mandril X-Zero to Roller Spindle X-Zero"),
        ("D4", "Distance from Roller Spindle Z-Zero to Roller Top"),
        ("R1", "Radius of Roller"),
        ("R2", "Radius of Roller Working Tip"),
    ]

    

    def __init__(self, master, tool_index, project_data, config_path):
        super().__init__(master)
        self.master = master
        self.tool_index = tool_index
        self.project_data = project_data

        left = tk.Frame(self)
        left.pack(side="left", fill="both", expand=True)

        canvas = DXFCanvas(left)
        canvas.pack(fill="both", expand=True)
        
        dxf_path = os.path.join(TOOL_WINDOW_DIR, f"CONFIGR{tool_index}.dxf")
        try:
            canvas.load_dxf(dxf_path)
        except Exception:
            # DXF missing or invalid — still render UI
            pass

        right = tk.Frame(self, width=260, relief="sunken", bd=1)
        right.pack(side="right", fill="y")

        self.entries = {}

        for code, desc in self.PARAMS:
            key = f"{code}{tool_index}"
            tk.Label(right, text=key).pack(anchor="w", padx=5)

            e = tk.Entry(right)

            params = master.project_data.get("parameters")
            if not isinstance(params, dict):
                params = {}

            e.insert(0, params.get(key, ""))

            e.pack(anchor="w", padx=5)

            # ===== ADDED: LIVE VALIDATION =====
            e.bind("<KeyRelease>", lambda ev, ent=e: self._validate_entry(ent))

            tk.Label(right, text=desc, font=("Helvetica", 7),
                     wraplength=230, justify="left").pack(anchor="w", padx=5)

            self.entries[key] = e

        # ===== ADDED: COPY PARAMETER BUTTONS =====
        if tool_index == 2:
            tk.Button(
                right,
                text="Copy Parameters from Tool 1",
                command=lambda: self._copy_from_tool(1)
            ).pack(pady=5)

        if tool_index == 3:
            tk.Button(
                right,
                text="Copy Parameters from Tool 2",
                command=lambda: self._copy_from_tool(2)
            ).pack(pady=5)
            tk.Button(
                right,
                text="Copy Parameters from Tool 1",
                command=lambda: self._copy_from_tool(1)
            ).pack(pady=5)

        nav = tk.Frame(right)
        nav.pack(pady=10)

        tk.Button(
            right,
            text="Default Values",
            command=self._apply_default_values
        ).pack(pady=6)


        if tool_index in (1, 2, 3):
            tk.Button(nav, text="Back to File Selection",
                      command=self.back).pack(side="left", padx=5)
        else:
            tk.Button(nav, text=f"Back to Tool {tool_index - 1}",
                      command=self.back).pack(side="left", padx=5)

        tk.Button(
            nav,
            text="Save Config" if tool_index == 3 else f"To Tool {tool_index + 1}",
            command=self.next
        ).pack(side="left", padx=5)

    # ===== ADDED: VALIDATION HELPERS =====

    def _is_valid_number(self, value: str) -> bool:
        try:
            float(value)
            return True
        except ValueError:
            return False

    def _validate_entry(self, entry: tk.Entry) -> bool:
        val = entry.get().strip()
        if not val:
            entry.config(fg="red")
            return False
        if self._is_valid_number(val):
            entry.config(fg="black")
            return True
        entry.config(fg="red")
        return False

    def _all_params_valid(self) -> bool:
        ok = True
        for e in self.entries.values():
            if not self._validate_entry(e):
                ok = False
        return ok

    def _copy_from_tool(self, source_tool_index: int):
        for code, _ in self.PARAMS:
            src = f"{code}{source_tool_index}"
            dst = f"{code}{self.tool_index}"

            if src in self.project_data.get("parameters", {}):
                val = self.project_data["parameters"][src]
                ent = self.entries.get(dst)
                if ent:
                    ent.delete(0, tk.END)
                    ent.insert(0, val)
                    self._validate_entry(ent)

    def _apply_default_values(self):
        for code, _ in self.PARAMS:
            key = f"{code}{self.tool_index}"

            if key in DEFAULT_TOOL_PARAMS:
                val = DEFAULT_TOOL_PARAMS[key]

                ent = self.entries.get(key)
                if ent:
                    ent.delete(0, tk.END)
                    ent.insert(0, val)
                    self._validate_entry(ent)

                # keep project_data in sync
                self.project_data.setdefault("parameters", {})[key] = val


    def back(self):
        for k, e in self.entries.items():
            self.project_data["parameters"][k] = e.get()
        self.master.save_progress()

        if self.tool_index == 1:
            self.master.clear_screen()
            self.master.current_screen = FileSelectionScreen(self.master)
            self.master.current_screen.pack(fill="both", expand=True)
        else:
            self.master.open_tool(self.tool_index - 1)

    def next(self):
        # ===== ADDED: BLOCK INVALID NAVIGATION =====
        if not self._all_params_valid():
            messagebox.showerror(
                "Invalid Input",
                "All parameters must be filled with valid numeric values."
            )
            return

        for k, e in self.entries.items():
            self.project_data["parameters"][k] = e.get()

        self.master.save_progress()

        if self.tool_index < 3:
            self.master.open_tool(self.tool_index + 1)
        else:
            messagebox.showinfo("Saved", "Configuration saved.")
            self.master.exit_to_main_menu()


# ===================== APP ===================== #

class App(tk.Tk):
    def _load_current(self):
        """Load current.json pointer and project JSON."""
        if not os.path.isfile(CURRENT_JSON):
            return
        try:
            with open(CURRENT_JSON, "r", encoding="utf-8") as f:
                info = json.load(f)
            path = info.get("path")
            if path and os.path.isfile(path):
                with open(path, "r", encoding="utf-8") as pf:
                    self.project_data = json.load(pf)
                # strip pointer keys
                self.project_data.pop("path", None)
                self.project_data.pop("name", None)
                self.config_path = path
                self.current_project_name = os.path.basename(os.path.dirname(path))
        except Exception:
            pass


    def exit_to_main_menu(self):
        try:
            import subprocess, sys
            launcher = os.path.join(BASE_DIR, "main.py")
            if os.path.isfile(launcher):
                subprocess.Popen([sys.executable, launcher])
        finally:
            self.after(2000, self.destroy)


    def __init__(self):
        super().__init__()
        # --- True borderless fullscreen ---
        self.attributes('-fullscreen', True)
        # Ensure window opens in front
        self.attributes('-topmost', True)
        self.after(100, lambda: self.attributes('-topmost', False))
        # --- Borderless fullscreen (geometry-based, safe) ---
        self.update_idletasks()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        self.overrideredirect(True)
        self.geometry(f"{sw}x{sh}+0+0")
        # ===== EARLY 2000s UI LOOK =====
        self.option_add("*Font", ("MS Sans Serif", 9))
        # --- match LINE2PNT2POLN classic look ---
        self.option_add("*Button.Background", "#d4d0c8")
        self.option_add("*Label.Background", "#d4d0c8")
        self.option_add("*Frame.Background", "#d4d0c8")
        self.option_add("*Button.Relief", "raised")
        self.option_add("*Label.Relief", "flat")
        self.configure(bg="#d4d0c8")
        self.title("Tool Parameter Configrator Terminal")
        self.geometry("1000x650")
        self.minsize(900, 600)

        self.current_screen = None
        self.project_data = {}
        self.config_path = None

        # ===== CURRENT PROJECT STATUS =====
        # ===== CURRENT PROJECT STATUS =====
        self.current_project_name = None

        # ----- HYBRID STARTUP: show last viewed name only -----
        last_viewed = os.path.join(CURRENT_DIR, "last_viewed.json")
        if os.path.isfile(last_viewed):
            try:
                with open(last_viewed, "r", encoding="utf-8") as f:
                    info = json.load(f)
                # show name only, do NOT load project
                self.current_project_name = info.get("name")
            except Exception:
                self.current_project_name = None

        # ===== SCREEN HISTORY =====
        self._screen_stack = []

        self.status_bar = tk.Label(self, text="", anchor="e", relief="sunken")
        self.status_bar.pack(side="bottom", fill="x")

        self._load_current()
        self.clear_screen()
        self.current_screen = FileSelectionScreen(self)
        self.current_screen.pack(fill="both", expand=True)

    # ---------- PROJECT VALIDATION ----------

    def is_legitimate_project(self) -> bool:
        """
        A legitimate project means:
        - config_path exists
        - project_data has files loaded
        - at least one parameter has been edited/saved
        """
        if not self.config_path:
            return False
        if not isinstance(self.project_data.get("files"), dict):
            return False
        params = self.project_data.get("parameters", {})
        return any(v not in ("", None) for v in params.values())

    # ---------- NAV HELPERS ----------

    def take_to_geometry_fix(self):
        """Close TOOLCONFIG and launch LINE2PNT2POLN."""
        if not self.is_legitimate_project():
            messagebox.showerror(
                "Invalid Project",
                "No valid project is loaded or worked on. Geometry Fix cannot be started."
            )
            return

        # Ensure session pointer is written
        self._write_current_project()

        import sys, subprocess
        tool_path = os.path.join(BASE_DIR, "LINE2PNT2POLN.py")

        if not os.path.isfile(tool_path):
            messagebox.showerror(
                "Missing Tool",
                f"LINE2PNT2POLN.py not found at:\n{tool_path}"
            )
            return

        try:
            # Close TOOLCONFIG window first
            self.destroy()

            # Launch Geometry Fix tool
            subprocess.Popen([sys.executable, tool_path])
        except Exception as e:
            messagebox.showerror(
                "Launch Failed",
                f"Failed to launch Geometry Fix tool:\n{e}"
            )



    
    def _push_screen(self):
        if self.current_screen:
            self._screen_stack.append(self.current_screen)

    # ---------- CORE UI ----------

    def _update_status(self):
        if self.current_project_name:
            self.status_bar.config(text=f"Current Project: {self.current_project_name}")
        else:
            self.status_bar.config(text="No project selected")

    def _write_current_project(self):
        if not self.current_project_name or not self.config_path:
            return
        data = {
            "name": self.current_project_name,
            "path": os.path.abspath(self.config_path)
        }
        with open(CURRENT_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4)

    def clear_screen(self):
        if self.current_screen:
            self.current_screen.destroy()
            self.current_screen = None

    def show_main_menu(self):
        self.clear_screen()
        self._update_status()
        self.current_screen = MainMenuScreen(self)
        # enable/disable To Drawing button based on project validity
        if hasattr(self.current_screen, "geom_btn"):
            if self.is_legitimate_project():
                self.current_screen.geom_btn.config(state="normal")
            else:
                self.current_screen.geom_btn.config(state="disabled")
        self.current_screen.pack(fill="both", expand=True)

    def start_new(self):
        self.project_data = {}
        self.config_path = None
        self.current_project_name = None
        self._update_status()
        self._load_current()
        self.clear_screen()
        self.current_screen = FileSelectionScreen(self)
        self.current_screen.pack(fill="both", expand=True)

    def open_last_viewed(self):
        last = os.path.join(CURRENT_DIR, "last_viewed.json")
        if not os.path.isfile(last):
            messagebox.showerror("Error", "No last viewed configuration.")
            return

        with open(last, "r", encoding="utf-8") as f:
            info = json.load(f)

        path = info.get("path")
        if not path or not os.path.isfile(path):
            messagebox.showerror("Error", "Last viewed project not found.")
            return

        with open(path, "r", encoding="utf-8") as f:
            self.project_data = json.load(f)
        # project_data must be PURE config, not another pointer
        self.project_data.pop("path", None)
        self.project_data.pop("name", None)


        self.config_path = path
        self.current_project_name = os.path.basename(os.path.dirname(path))

        self._write_current_project()
        self._update_status()
        self.open_tool(1)

    def open_from_file(self):
        path = filedialog.askopenfilename(filetypes=[("JSON Files", "*.json")])
        if not path:
            return
        with open(path, "r", encoding="utf-8") as f:
            self.project_data = json.load(f)
        # project_data must be PURE config, not another pointer
        self.project_data.pop("path", None)
        self.project_data.pop("name", None)

        self.config_path = path
        self.current_project_name = os.path.basename(os.path.dirname(path))
        self._write_current_project()
        self._update_status()
        self.open_tool(1)

    def open_tool(self, tool_index):
        # Clear existing screen
        if self.current_screen is not None:
            self.current_screen.destroy()
            self.current_screen = None

        # Create and show tool screen
        self.current_screen = ToolScreen(
            self,
            tool_index=tool_index,
            project_data=self.project_data,
            config_path=self.config_path
        )
        self.current_screen.pack(fill="both", expand=True)
    
    def save_progress(self):
        if not self.config_path:
            return

        # ensure project folder exists
        os.makedirs(os.path.dirname(self.config_path), exist_ok=True)

        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(self.project_data, f, indent=4)

        # write last_viewed as POINTER ONLY
        with open(os.path.join(CURRENT_DIR, "last_viewed.json"), "w", encoding="utf-8") as f:
            json.dump({"name": self.current_project_name, "path": os.path.abspath(self.config_path)}, f, indent=4)

        self.current_project_name = os.path.basename(
            os.path.dirname(self.config_path)
        )

        self._write_current_project()
        self._update_status()

if __name__ == "__main__":
    App().mainloop()

