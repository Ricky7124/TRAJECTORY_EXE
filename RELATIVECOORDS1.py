import json
import math
import os
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog


import ezdxf

MIN_SCALE = 0.05
MAX_SCALE = 600.0
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CURRENT_JSON = os.path.join(BASE_DIR, "configs", "config", "current.json")

class DXFObject:
    def __init__(self, path, color="black", movable=False):
        self.path = path
        self.color = color
        self.movable = movable

        # World position of the chosen reference point
        self.x = 0.0
        self.z = 0.0

        # Local DXF coordinates of the chosen reference point
        self.ref_x = 0.0
        self.ref_z = 0.0
        self.has_ref = False

        # Geometry:
        #  - ("LINE", (x1, z1, x2, z2))
        #  - ("POLY", ([(x,z), ...], closed))
        #  - ("CIRCLE", (cx, cz, r))
        self.entities = []
        # Pickable points (vertices, midpoints, centers, sampled curves)
        self.vertices = []
        self.bbox = None

        self.load_dxf()

    def load_dxf(self):
        try:
            doc = ezdxf.readfile(self.path)
        except Exception as e:
            raise RuntimeError(f"Failed to read DXF: {e}")

        msp = doc.modelspace()
        minx = minz = float("inf")
        maxx = maxz = float("-inf")

        def update_bbox(x, z):
            nonlocal minx, minz, maxx, maxz
            minx = min(minx, x)
            maxx = max(maxx, x)
            minz = min(minz, z)
            maxz = max(maxz, z)

        def add_polyline_points(pts, closed=False):
            """Store polyline geometry + vertices + midpoints, update bbox."""
            if len(pts) < 2:
                return
            self.entities.append(("POLY", (pts, closed)))
            # vertices
            for (x, z) in pts:
                self.vertices.append((x, z))
                update_bbox(x, z)
            # midpoints
            for i in range(len(pts) - 1):
                x1, z1 = pts[i]
                x2, z2 = pts[i + 1]
                mx = 0.5 * (x1 + x2)
                mz = 0.5 * (z1 + z2)
                self.vertices.append((mx, mz))
                update_bbox(mx, mz)
            if closed:
                x1, z1 = pts[-1]
                x2, z2 = pts[0]
                mx = 0.5 * (x1 + x2)
                mz = 0.5 * (z1 + z2)
                self.vertices.append((mx, mz))
                update_bbox(mx, mz)

        def process_entity(e):
            dxftype = e.dxftype()

            # Expand bulged polylines into virtual entities (LINE, ARC, etc.)
            if dxftype in ("LWPOLYLINE", "POLYLINE"):
                if hasattr(e, "virtual_entities"):
                    try:
                        for ve in e.virtual_entities():
                            process_entity(ve)
                        return
                    except Exception:
                        pass

                # simple fallback polyline treatment (no bulge support)
                pts = []
                try:
                    points = list(e.get_points()) if hasattr(e, "get_points") else list(e.points())
                except Exception:
                    points = []
                for p in points:
                    x = p[0]
                    y = p[1]
                    z = y
                    pts.append((x, z))
                add_polyline_points(pts, closed=bool(getattr(e, "closed", False)))
                return

            if dxftype == "LINE":
                x1, y1, _ = e.dxf.start
                x2, y2, _ = e.dxf.end
                z1 = y1
                z2 = y2
                self.entities.append(("LINE", (x1, z1, x2, z2)))
                # endpoints
                self.vertices.append((x1, z1))
                self.vertices.append((x2, z2))
                # midpoint
                mx = 0.5 * (x1 + x2)
                mz = 0.5 * (z1 + z2)
                self.vertices.append((mx, mz))
                update_bbox(x1, z1)
                update_bbox(x2, z2)
                update_bbox(mx, mz)

            elif dxftype == "CIRCLE":
                cx, cy, _ = e.dxf.center
                cz = cy
                r = float(e.dxf.radius)
                self.entities.append(("CIRCLE", (cx, cz, r)))
                self.vertices.append((cx, cz))  # center pickable
                update_bbox(cx - r, cz - r)
                update_bbox(cx + r, cz + r)

            elif dxftype == "ARC":
                # Sample ARC with many small segments so it looks curved
                cx, cy, _ = e.dxf.center
                cz = cy
                r = float(e.dxf.radius)
                start_deg = float(e.dxf.start_angle)
                end_deg = float(e.dxf.end_angle)
                start = math.radians(start_deg)
                end = math.radians(end_deg)
                if end < start:
                    end += 2 * math.pi

                steps = 256
                pts = []
                for i in range(steps + 1):
                    t = start + (end - start) * i / steps
                    x = cx + r * math.cos(t)
                    z = cz + r * math.sin(t)
                    pts.append((x, z))
                add_polyline_points(pts, closed=False)
                self.vertices.append((cx, cz))  # radius center
                update_bbox(cx - r, cz - r)
                update_bbox(cx + r, cz + r)

            elif dxftype in ("SPLINE", "ELLIPSE"):
                pts = []
                try:
                    tool = e.construction_tool()
                    for v in tool.approximate(200):
                        x = float(v[0])
                        y = float(v[1])
                        z = y
                        pts.append((x, z))
                except Exception:
                    try:
                        for v in e.approximate(segments=200):
                            x = float(v[0])
                            y = float(v[1])
                            z = y
                            pts.append((x, z))
                    except Exception:
                        pts = []
                add_polyline_points(pts, closed=False)

            else:
                return

        for e in msp:
            process_entity(e)

        if minx == float("inf"):
            self.bbox = (0, 0, 0, 0)
        else:
            self.bbox = (minx, minz, maxx, maxz)

    def world_bbox(self):
        minx, minz, maxx, maxz = self.bbox
        minx_w = minx - self.ref_x + self.x
        maxx_w = maxx - self.ref_x + self.x
        minz_w = minz - self.ref_z + self.z
        maxz_w = maxz - self.ref_z + self.z
        return (minx_w, minz_w, maxx_w, maxz_w)


class DXFViewerApp(tk.Tk):

    def _remove_aux_by_tag(self, tag):
        to_remove = []
        for obj in list(self.aux_objects):
            if getattr(obj, "role", None) == tag:
                to_remove.append(obj)

        for obj in to_remove:
            try:
                self.aux_objects.remove(obj)
            except ValueError:
                pass


    def _get_profile_name_for_gcode(self):
        try:
            profile_path = self.json_files.get("Profile")
            if not profile_path:
                return "profile"
            return os.path.splitext(os.path.basename(profile_path))[0]
        except Exception:
            return "profile"

    def _get_gcode_output_path(self):
        json_path = getattr(self, "_last_loaded_json_path", None)
        if not json_path:
            raise RuntimeError("JSON path not available for GCODE output")

        base_dir = os.path.dirname(json_path)
        out_dir = os.path.join(base_dir, "out", "GCODE 1")
        os.makedirs(out_dir, exist_ok=True)

        name = self._get_profile_name_for_gcode()
        return os.path.join(out_dir, f"{name}_gcode-1.gcode")


    def _safe_finalise_profile(self):
        fn = getattr(self, "_finalise_profile_detail_confirmed", None)
        if callable(fn):
            fn()


    def _get_gcode_output_dir(self):
        # Determine base JSON directory
        json_path = getattr(self, "_last_loaded_json_path", None)
        if not json_path:
            raise RuntimeError("No JSON file loaded; cannot determine GCODE output directory.")

        base_dir = os.path.dirname(json_path)
        out_dir = os.path.join(base_dir, "out", "GCODE 1")
        os.makedirs(out_dir, exist_ok=True)
        return out_dir


    
    
    def load_profile_dialog(self):
        if "Profile" not in self.json_files:
            messagebox.showerror("Error", "Profile path not found in loaded JSON.")
            return

        path = self.json_files["Profile"]
        if not os.path.isfile(path):
            messagebox.showerror("Error", f"Profile DXF not found:{path}")
            return

        # 🔒 SINGLETON: remove existing Profile
        self._remove_aux_by_tag("profile")

        try:
            profile = DXFObject(path, color="purple", movable=False)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load Profile DXF:{e}")
            return

        profile.role = "profile"
        profile.x = profile.z = 0.0
        profile.ref_x = profile.ref_z = 0.0
        profile.has_ref = False
        # AUTO-REFERENCE Profile at preview origin (0,0)
        profile.ref_x = 0.0
        profile.ref_z = 0.0
        profile.has_ref = True

        # Same inline logic as manual click
        if self.obj1 and self.obj1.has_ref:
            profile.x = self.obj1.x
            profile.z = self.obj1.z

        # Ensure no further reference selection occurs
        self.pending_ref_obj = None
        self.pending_ref_label = ""
        self.ref_select_active = False



        self.aux_objects.append(profile)

        self.fit_view()
        self.redraw_all()
        self.update_object_list_label()

        # 🔒 Disable Load Profile after first successful load
        if hasattr(self, "btn_load_profile"):
            self.profile_locked = True
        self.btn_load_profile.config(state="disabled")

    def __init__(self):
        super().__init__()
        # Permanent load locks

        # --- TRUE Borderless Fullscreen (Windows-safe) ---
        self.update_idletasks()

        try:
            self.state('zoomed')  # maximize first (Windows requirement)
        except Exception:
            pass

        self.overrideredirect(True)        # remove window chrome
        self.attributes('-topmost', True)  # always on top

        self.update_idletasks()
        w = self.winfo_screenwidth()
        h = self.winfo_screenheight()
        self.geometry(f"{w}x{h}+0+0")

        self.focus_force()


        self.mandril_locked = False
        self.path_locked = False
        self.profile_locked = False
        self.offset_locked = False

        self.base_title = "DXF Align Viewer V2"
        self.title(self.base_title)
        self.geometry("1200x750")

        # Early 2000s vibes
        self.configure(bg="#c0c0c0")
        self.option_add("*Font", "Tahoma 9")
        self.option_add("*Button.relief", "raised")
        self.option_add("*Button.borderWidth", 2)
        self.option_add("*Button.background", "#d9d9d9")
        self.option_add("*Button.activeBackground", "#e5e5e5")

        # Objects
        self.obj1 = None
        self.obj2 = None
        self.aux_objects = []

        # JSON params
        self.params = {}
        self.json_files = {}
        self.D11 = 0.0
        self.D21 = 0.0
        self.D31 = 0.0
        self.D41 = 0.0
        self.R11 = 0.0
        self.R21 = 0.0
        self.has_D41 = False
        self.has_R11 = False
        self.has_R21 = False

        # View transform
        self.scale = 50.0
        self.center_x = 0.0
        self.center_z = 0.0

        # Dragging Obj2
        self.dragging_obj2 = False
        self.drag_start_screen = (0, 0)
        self.drag_start_world = (0.0, 0.0)

        # Panning
        self.panning = False
        self.pan_start_screen = (0, 0)
        self.pan_start_center = (0.0, 0.0)

        # Keyboard
        self.keyboard_step = 1.0
        self.keys_down = set()

        # Ref-pick mode
        self.pending_ref_obj = None
        self.pending_ref_label = ""

        # Hover
        self.vertex_hover_obj = None
        self.vertex_hover_local = None

        # Zeroing for Obj2 ref1 (and implicitly ref2)
        self.obj2_zero_active = False
        self.obj2_zero_origin_x = 0.0
        self.obj2_zero_origin_z = 0.0

        # Ref2 offset in world coords (ref2 = ref1 + (dx,dz))
        self.obj2_ref2_dx = 0.0
        self.obj2_ref2_dz = 0.0
        self.obj2_ref2_valid = False

        # For listing items
        self.object_list_label = None

        # Path/G-code from Aux
        self.path_points = None           # world path for ref2
        self.path_positions_ref1 = None   # world positions for ref1
        self.gcode_lines = None
        self.path_window = None
        self.path_scale = None
        self.gcode_text = None
        self.gcode_export_mode = "zero"   # "zero" or "double"

        # Loaded G-code preview
        self.loaded_gcode_points_ref1 = None
        self.loaded_gcode_points_ref2 = None
        self.gcode_file_lines = None
        self.gcode_point_line_indices = None
        self.gcode_preview_window = None
        self.gcode_preview_scale = None
        self.gcode_preview_text = None


        # Trace of Ref2
        self.ref2_trace_points = []

        self.build_ui()
        self.bind_events()

        self.after(30, self.key_move_loop)    # -------------------- UI --------------------

    def build_ui(self):
        self.toolbar_buttons = []
        toolbar_container = tk.Frame(self, bg="#c0c0c0", bd=2, relief="ridge")
        toolbar_container.pack(side="top", fill="x")

        toolbar1 = tk.Frame(toolbar_container, bg="#c0c0c0")
        toolbar1.pack(side="top", fill="x")

        toolbar2 = tk.Frame(toolbar_container, bg="#c0c0c0")
        toolbar2.pack(side="top", fill="x")

        # Row 1
        self.btn_load_json = tk.Button(toolbar1, text="Load JSON", command=self.load_json_dialog)
        # self.btn_load_json.pack(side="left", padx=4, pady=2)  # commented out: JSON is autoloaded from current.json
        self.toolbar_buttons.append(self.btn_load_json)

        self.btn_load_obj1 = tk.Button(toolbar1, text="Load Mandril", command=self.load_obj1_dialog)
        self.btn_load_obj1.pack(side="left", padx=4, pady=2)
        self.toolbar_buttons.append(self.btn_load_obj1)

        self.btn_load_obj2 = tk.Button(toolbar1, text="Load Roller", command=self.load_obj2_dialog)
        self.btn_load_obj2.pack(side="left", padx=4, pady=2)
        self.btn_load_profile = tk.Button(toolbar1, text="Load Profile", command=self.load_profile_dialog)
        self.btn_load_profile.config(state="disabled")
        self.btn_load_profile.pack(side="left", padx=4, pady=2)
        self.toolbar_buttons.append(self.btn_load_profile)

        self.toolbar_buttons.append(self.btn_load_obj2)

        self.btn_load_aux = tk.Button(toolbar1, text="Load Offset", command=self.load_aux_dialog)
        self.btn_load_aux.config(state="disabled")
        self.btn_load_aux.pack(side="left", padx=4, pady=2)
        self.toolbar_buttons.append(self.btn_load_aux)
        self.btn_load_path = tk.Button(toolbar1, text="Load Path", command=self.load_path_dialog)
        self.btn_load_path.config(state="disabled")
        self.btn_load_path.pack(side="left", padx=4, pady=2)
        self.toolbar_buttons.append(self.btn_load_path)

        #self.btn_remove_aux = tk.Button(toolbar1, text="Remove Auxilliary", command=self.remove_aux_dialog)
        #self.btn_remove_aux.pack(side="left", padx=4, pady=2)

        self.btn_export_dxf = tk.Button(toolbar1, text="Export View as DXF", command=self.export_view_as_dxf)
        self.btn_export_dxf.pack(side="left", padx=4, pady=2)
        self.toolbar_buttons.append(self.btn_export_dxf)

        # Row 2
        self.btn_zero_obj2 = tk.Button(toolbar2, text="Zero Roller", command=self.zero_obj2_position)
        self.btn_zero_obj2.pack(side="left", padx=4, pady=2)
        self.toolbar_buttons.append(self.btn_zero_obj2)

        self.btn_goto_zero_obj2 = tk.Button(toolbar2, text="Go to Roller zero", command=self.goto_zero_obj2)
        self.btn_goto_zero_obj2.pack(side="left", padx=4, pady=2)
        self.toolbar_buttons.append(self.btn_goto_zero_obj2)

        self.btn_remove_zero_obj2 = tk.Button(toolbar2, text="Remove Roller zero", command=self.remove_zero_obj2)
        self.btn_remove_zero_obj2.pack(side="left", padx=4, pady=2)
        self.toolbar_buttons.append(self.btn_remove_zero_obj2)

        self.btn_origin_obj1 = tk.Button(
            toolbar2, text="Center View at Mandril Ref", command=self.center_view_at_obj1_ref
        )
        self.btn_origin_obj1.pack(side="left", padx=4, pady=2)
        self.toolbar_buttons.append(self.btn_origin_obj1)

        self.btn_path_gcode = tk.Button(toolbar2, text="Path / G-code from Aux", command=self.path_gcode_dialog)
        self.btn_path_gcode.config(state="disabled")
        self.btn_path_gcode.pack(side="left", padx=4, pady=2)
        self.toolbar_buttons.append(self.btn_path_gcode)


        #self.btn_load_gcode = tk.Button(toolbar2, text="Load G-code Preview", command=self.load_gcode_preview_dialog)
        #self.btn_load_gcode.pack(side="left", padx=4, pady=2)

        #self.btn_clear_gcode = tk.Button(toolbar2, text="Clear G-code/Trace", command=self.clear_gcode_and_trace)
        #self.btn_clear_gcode.pack(side="left", padx=4, pady=2)

        self.btn_goto_zero_obj2.config(state="disabled")
        self.btn_remove_zero_obj2.config(state="disabled")

        self.canvas = tk.Canvas(
            self, bg="#ffffff", bd=2, relief="sunken", highlightthickness=0
        )
        self.canvas.pack(fill="both", expand=True, padx=6, pady=(2, 0))

        status_frame = tk.Frame(self, bg="#c0c0c0", bd=2, relief="ridge")
        status_frame.pack(side="bottom", fill="x")

        left_box = tk.Frame(status_frame, bg="#c0c0c0")
        left_box.pack(side="left", padx=4)

        self.ref2_label = tk.Label(
            left_box, text="Roller Ref2 (global): X = --, Z = --", bg="#c0c0c0", anchor="w"
        )
        self.ref2_label.pack(anchor="w")

        self.coord_label = tk.Label(
            left_box, text="Roller Ref1 (global): X = --, Z = --", bg="#c0c0c0", anchor="w"
        )
        self.coord_label.pack(anchor="w")

        self.zero_label = tk.Label(
            left_box, text="Roller Ref1 (zeroed): X = --, Z = --", bg="#c0c0c0", anchor="w"
        )
        self.zero_label.pack(anchor="w")

        self.ref2_zero2_label = tk.Label(
            left_box, text="Roller Ref2 (zeroed x2): X = --, Z = --", bg="#c0c0c0", anchor="w"
        )
        self.ref2_zero2_label.pack(anchor="w")

        self.object_list_label = tk.Label(
            status_frame, text="Items: None", bg="#c0c0c0", anchor="w"
        )
        self.object_list_label.pack(side="left", padx=10)

        self.mode_label = tk.Label(
            status_frame, text="", bg="#c0c0c0", anchor="center"
        )
        self.mode_label.pack(side="left", padx=4)

        self.hover_label = tk.Label(
            status_frame, text="", bg="#c0c0c0", anchor="e"
        )
        self.hover_label.pack(side="right", padx=4)

    
    def set_toolbar_enabled(self, enabled: bool):
        state = "normal" if enabled else "disabled"

        for btn in getattr(self, "toolbar_buttons", []):
            btn.config(state=state)

        # --- Enforce permanent locks ---
        if getattr(self, "mandril_locked", False):
            self.btn_load_obj1.config(state="disabled")

        if getattr(self, "path_locked", False):
            self.btn_load_path.config(state="disabled")

        if getattr(self, "profile_locked", False):
            self.btn_load_profile.config(state="disabled")

        if getattr(self, "offset_locked", False):
            self.btn_load_aux.config(state="disabled")

        if not enabled:
            self.btn_zero_obj2.config(state="disabled")
            self.btn_goto_zero_obj2.config(state="disabled")
            self.btn_remove_zero_obj2.config(state="disabled")
        else:
            if self.obj2_zero_active:
                self.btn_zero_obj2.config(state="disabled")
                self.btn_goto_zero_obj2.config(state="normal")
                self.btn_remove_zero_obj2.config(state="normal")
            else:
                self.btn_zero_obj2.config(state="normal")
                self.btn_goto_zero_obj2.config(state="disabled")
                self.btn_remove_zero_obj2.config(state="disabled")

    def begin_ref_selection(self, obj: DXFObject, label: str):
        self.pending_ref_obj = obj
        self.pending_ref_label = label
        self.set_toolbar_enabled(False)
        self.mode_label.config(
            text=f"Click to set reference for {label} (snaps to vertices, origin, refs)"
        )
        self.title(self.base_title + f" - Pick reference for {label}")

    def end_ref_selection(self):
        self.pending_ref_obj = None
        self.pending_ref_label = ""
        self.set_toolbar_enabled(True)
        self.mode_label.config(text="")
        self.title(self.base_title)

    # ---------------- JSON & DXF LOADING ----------------

    def _to_float(self, value, default=0.0):
        if value is None or value == "":
            return default
        try:
            return float(value)
        except (ValueError, TypeError):
            return default

    def load_json_dialog(self):
        path = filedialog.askopenfilename(filetypes=[("JSON files", "*.json")])
        self._last_loaded_json_path = path
        if not path:
            return
        try:
            with open(path, "r") as f:
                data = json.load(f)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load JSON:{e}")
            return

        # ---- AUTHORITATIVE JSON STATE ----
        self.json_files = data.get("files", {}).copy()
        self.params = data.get("parameters", {}).copy()

        # ---- PARAMETER EXTRACTION ----
        p = self.params
        self.D11 = self._to_float(p.get("D11"))
        self.D21 = self._to_float(p.get("D21"))
        self.D31 = self._to_float(p.get("D31"))
        self.D41 = self._to_float(p.get("D41"))
        self.R11 = self._to_float(p.get("R11"))
        self.R21 = self._to_float(p.get("R21"))

        self.has_D41 = "D41" in p
        self.has_R11 = "R11" in p
        self.has_R21 = "R21" in p

        self.current_json_path = path
        self.mode_label.config(text=f"JSON loaded: {os.path.basename(path)}")

    def load_obj1_dialog(self):
        
        if "Mandril" not in self.json_files:
            messagebox.showerror("Error", "Mandril path not found in loaded JSON.")
            return

        path = self.json_files["Mandril"]
        if not os.path.isfile(path):
            messagebox.showerror("Error", f"Mandril DXF not found:{path}")
            return

        # Remove existing Mandril (singleton)
        if self.obj1 is not None:
            self.obj1 = None

        try:
            mandril = DXFObject(path, color="red", movable=False)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load Mandril DXF:{e}")
            return

        # AUTO-REFERENCE Mandril at (0,0)
        mandril.x = 0.0
        mandril.z = 0.0
        mandril.ref_x = 0.0
        mandril.ref_z = 0.0
        mandril.has_ref = True

        self.obj1 = mandril

        # Apply parameter-based transforms (same as manual ref pick)
        self.apply_json_positions()


        self.fit_view()
        self.redraw_all()
        self.update_object_list_label()

        # 🔒 Permanently disable Load Mandril after first successful load
        if hasattr(self, "btn_load_obj1"):
            self.mandril_locked = True
        self.btn_load_obj1.config(state="disabled")

        # ✅ Enable Offset and Path now that Mandril is loaded
        if hasattr(self, "btn_load_aux"):
            self.btn_load_aux.config(state="normal")
        if hasattr(self, "btn_load_path"):
            self.btn_load_path.config(state="normal")

        # ✅ Enable Profile now that Mandril is loaded
        if hasattr(self, "btn_load_profile"):
            self.btn_load_profile.config(state="normal")

        # 🔒 Permanently disable Load Mandril after first successful load
        if hasattr(self, "btn_load_obj1"):
            self.btn_load_obj1.config(state="disabled")






    def load_obj2_dialog(self):
        if "Roller 1" not in self.json_files:
            messagebox.showerror("Error", "Roller 1 path not found in loaded JSON.")
            return
        path = self.json_files["Roller 1"]
        if not os.path.isfile(path):
            messagebox.showerror("Error", f"Roller 1 DXF not found:{path}")
            return
        try:
            self.obj2 = DXFObject(path, color="red", movable=True)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load Roller DXF:{e}")
            return

        self.obj2.x = 0.0
        self.obj2.z = 0.0
        self.obj2.ref_x = 0.0
        self.obj2.ref_z = 0.0
        self.obj2.has_ref = False

        self.obj2_zero_active = False
        self.obj2_ref2_valid = False

        self.fit_view_single(self.obj2)
        self.redraw_all()
        self.update_object_list_label()
        self.begin_ref_selection(self.obj2, "Object 2")

    def load_aux_dialog(self):
        # Ensure JSON is loaded
        if not hasattr(self, "json_files") or not isinstance(self.json_files, dict):
            messagebox.showerror(
                "Error",
                "No JSON file loaded."
            )
            return

        # Debug-safe key lookup
        key = "Offset 1 Heavy"
        if key not in self.json_files:
            messagebox.showerror(
                "Error",
                f"'{key}' not found in JSON files. Available keys: + ".join(self.json_files.keys())
            )
            return

        path = self.json_files[key]
        if not os.path.isfile(path):
            messagebox.showerror(
                "Error",
                f"Offset 1 Heavy DXF not found:{path}"
            )
            return

        try:
            aux = DXFObject(path, color="darkgreen", movable=False)
        except Exception as e:
            messagebox.showerror(
                "Error",
                f"Failed to load auxiliary DXF:{e}"
            )
            return

        aux.x = 0.0
        aux.z = 0.0
        aux.ref_x = 0.0
        aux.ref_z = 0.0
        aux.has_ref = False
        # AUTO-REFERENCE Offset at preview origin (0,0)
        aux.ref_x = 0.0
        aux.ref_z = 0.0
        aux.has_ref = True

        # Same inline logic as manual click
        if self.obj1 and self.obj1.has_ref:
            aux.x = self.obj1.x
            aux.z = self.obj1.z

        # Ensure no further reference selection occurs
        self.pending_ref_obj = None
        self.pending_ref_label = ""
        self.ref_select_active = False


        self.aux_objects.append(aux)

        self.fit_view()
        self.redraw_all()
        self.update_object_list_label()

        # 🔒 Disable Load Offset after first successful load
        if hasattr(self, "btn_load_aux"):
            self.offset_locked = True
        self.btn_load_aux.config(state="disabled")
        label = f"Aux Object {len(self.aux_objects)}"



    def load_path_dialog(self):
        # Ensure JSON is loaded
        if not hasattr(self, "json_files") or not isinstance(self.json_files, dict):
            messagebox.showerror(
                "Error",
                "No JSON file loaded."
            )
            return

        # Debug-safe key lookup
        key = "Path 1"
        if key not in self.json_files:
            messagebox.showerror(
                "Error",
                f"'{key}' not found in JSON files. Available keys: + ".join(self.json_files.keys())
            )
            return

        path = self.json_files[key]
        if not os.path.isfile(path):
            messagebox.showerror(
                "Error",
                f"Path 1 DXF not found:{path}"
            )
            return

        try:
            aux = DXFObject(path, color="darkgreen", movable=False)
        except Exception as e:
            messagebox.showerror(
                "Error",
                f"Failed to load Path 1 DXF:{e}"
            )
            return

        aux.x = 0.0
        aux.z = 0.0
        aux.ref_x = 0.0
        aux.ref_z = 0.0
        aux.has_ref = False
        # AUTO-REFERENCE Path at preview origin (0,0)
        aux.ref_x = 0.0
        aux.ref_z = 0.0
        aux.has_ref = True

        # Same inline logic as manual click
        if self.obj1 and self.obj1.has_ref:
            aux.x = self.obj1.x
            aux.z = self.obj1.z

        # Ensure no further reference selection occurs
        self.pending_ref_obj = None
        self.pending_ref_label = ""
        self.ref_select_active = False


        self.aux_objects.append(aux)

        self.fit_view()
        self.redraw_all()
        self.update_object_list_label()

        # 🔒 Disable Load Path after first successful load
        if hasattr(self, "btn_load_path"):
            self.path_locked = True
        self.btn_load_path.config(state="disabled")

        # Track currently loaded Path explicitly
        self.loaded_path = aux

        # Enable Path G-code button now that Path exists
        if hasattr(self, "btn_path_gcode"):
            self.btn_path_gcode.config(state="normal")

        label = f"Aux Object {len(self.aux_objects)}"




    def remove_aux_dialog(self):
        if not self.aux_objects:
            messagebox.showinfo("Remove Aux", "No auxiliary objects to remove.")
            return

        desc = "\n".join(
            f"{i+1}: {aux.path}" for i, aux in enumerate(self.aux_objects)
        )
        idx = simpledialog.askinteger(
            "Remove Aux",
            f"Auxiliary objects:\n{desc}\n\nEnter index to remove (1-{len(self.aux_objects)}):",
            minvalue=1,
            maxvalue=len(self.aux_objects),
        )
        if idx is None:
            return
        if 1 <= idx <= len(self.aux_objects):
            self.aux_objects.pop(idx - 1)
            self.fit_view()
            self.redraw_all()
            self.update_object_list_label()
        else:
            messagebox.showerror("Remove Aux", "Invalid index.")

    def apply_json_positions(self):
        if self.obj1 and self.obj1.has_ref:
            self.obj1.x = 0.0
            self.obj1.z = self.D21

        if self.obj2 and self.obj2.has_ref:
            self.obj2.x = -abs(self.D31)
            self.obj2.z = self.D11

        if self.obj1 and self.obj1.has_ref:
            for aux in self.aux_objects:
                if aux.has_ref:
                    aux.x = self.obj1.x
                    aux.z = self.obj1.z

        self.compute_obj2_ref2_offset()

    # -------- Ref2 math --------

    def get_obj2_ref2_coords(self):
        """
        Ref point 2 equation (display space):
            (X, Z) = (D31 - R11 + R21, D11 - D41)
        plus movement delta based on Roller world.
        """
        if not (self.obj2 and self.obj2.has_ref):
            return None
        if not (self.has_D41 and self.has_R11 and self.has_R21):
            return None

        current_D31_eff = abs(self.obj2.x)
        current_z_obj2 = self.obj2.z

        base_x2 = self.D31 - self.R11 + self.R21
        base_z2 = self.D11 - self.D41

        dx = current_D31_eff - self.D31
        dz = current_z_obj2 - self.D11

        x2 = base_x2 + dx
        z2 = base_z2 + dz
        return (x2, z2)

    def compute_obj2_ref2_offset(self):
        self.obj2_ref2_valid = False
        if not (self.obj2 and self.obj2.has_ref):
            return
        ref2 = self.get_obj2_ref2_coords()
        if ref2 is None:
            return
        x2_disp, z2 = ref2
        if self.obj2.x >= 0:
            world_x2 = abs(x2_disp)
        else:
            world_x2 = -abs(x2_disp)
        world_z2 = z2
        self.obj2_ref2_dx = world_x2 - self.obj2.x
        self.obj2_ref2_dz = world_z2 - self.obj2.z
        self.obj2_ref2_valid = True

    # -------- Zeroing Obj2 --------

    def zero_obj2_position(self):
        if not (self.obj2 and self.obj2.has_ref):
            messagebox.showinfo("Zero Roller", "Load Roller and pick its reference first.")
            return
        if self.obj2_zero_active:
            return
        self.obj2_zero_origin_x = self.obj2.x
        self.obj2_zero_origin_z = self.obj2.z
        self.obj2_zero_active = True
        self.mode_label.config(text="Roller zeroed at current position.")
        self.set_toolbar_enabled(True)
        self.update_obj2_label()

    def goto_zero_obj2(self):
        if not (self.obj2 and self.obj2.has_ref and self.obj2_zero_active):
            return
        self.obj2.x = self.obj2_zero_origin_x
        self.obj2.z = self.obj2_zero_origin_z
        self.redraw_all()

    def remove_zero_obj2(self):
        self.obj2_zero_active = False
        self.obj2_zero_origin_x = 0.0
        self.obj2_zero_origin_z = 0.0
        self.mode_label.config(text="Roller zero removed.")
        self.set_toolbar_enabled(True)
        self.update_obj2_label()

    # -------- Center view --------

    def center_view_at_obj1_ref(self):
        if not (self.obj1 and self.obj1.has_ref):
            messagebox.showinfo(
                "Center View",
                "Load Object 1 and pick its reference point first.",
            )
            return
        self.center_x = self.obj1.x
        self.center_z = self.obj1.z
        self.redraw_all()

    # -------- Coordinate transforms --------

    def world_to_screen(self, x, z):
        w = self.canvas.winfo_width() or 1
        h = self.canvas.winfo_height() or 1
        sx = (w / 2.0) + (x - self.center_x) * self.scale
        sy = (h / 2.0) - (z - self.center_z) * self.scale
        return sx, sy

    def screen_to_world(self, sx, sy):
        w = self.canvas.winfo_width() or 1
        h = self.canvas.winfo_height() or 1
        x = self.center_x + (sx - w / 2.0) / self.scale
        z = self.center_z - (sy - h / 2.0) / self.scale
        return x, z

    # -------- Drawing --------

    def redraw_all(self):
        self.canvas.delete("all")
        self.draw_axes()

        if self.obj1:
            self.draw_dxf_object(self.obj1)
        for aux in self.aux_objects:
            self.draw_dxf_object(aux)
        if self.obj2:
            self.draw_dxf_object(self.obj2)

        if self.ref2_trace_points:
            pts = []
            for (wx, wz) in self.ref2_trace_points:
                sx, sy = self.world_to_screen(wx, wz)
                pts.extend([sx, sy])
            if len(pts) >= 4:
                self.canvas.create_line(*pts, fill="orange")

        self.draw_vertex_highlight()
        self.update_obj2_label()
        self.update_object_list_label()

    def draw_axes(self):
        w = self.canvas.winfo_width() or 1
        h = self.canvas.winfo_height() or 1
        length = max(w, h) / self.scale

        x1_world, z1_world = self.center_x - length, 0.0
        x2_world, z2_world = self.center_x + length, 0.0
        sx1, sy1 = self.world_to_screen(x1_world, z1_world)
        sx2, sy2 = self.world_to_screen(x2_world, z2_world)
        self.canvas.create_line(sx1, sy1, sx2, sy2, fill="#808080")

        x1_world, z1_world = 0.0, self.center_z - length
        x2_world, z2_world = 0.0, self.center_z + length
        sx1, sy1 = self.world_to_screen(x1_world, z1_world)
        sx2, sy2 = self.world_to_screen(x2_world, z2_world)
        self.canvas.create_line(sx1, sy1, sx2, sy2, fill="#808080")

        sx0, sy0 = self.world_to_screen(0, 0)
        self.canvas.create_text(sx0 + 10, sy0 - 10, text="(0,0)", fill="#606060", anchor="nw")
        sxX, syX = self.world_to_screen(1, 0)
        self.canvas.create_text(sxX, syX - 15, text="X+", fill="#404040")
        sxZ, syZ = self.world_to_screen(0, 1)
        self.canvas.create_text(sxZ + 10, syZ, text="Z+", fill="#404040")

    def draw_dxf_object(self, obj: DXFObject):
        for ent in obj.entities:
            kind, data = ent
            if kind == "LINE":
                x1, z1, x2, z2 = data
                sx1, sy1 = self.world_to_screen(
                    x1 - obj.ref_x + obj.x, z1 - obj.ref_z + obj.z
                )
                sx2, sy2 = self.world_to_screen(
                    x2 - obj.ref_x + obj.x, z2 - obj.ref_z + obj.z
                )
                self.canvas.create_line(sx1, sy1, sx2, sy2, fill=obj.color)

            elif kind == "POLY":
                pts, closed = data
                if len(pts) < 2:
                    continue
                screen_pts = []
                for (x, z) in pts:
                    sx, sy = self.world_to_screen(
                        x - obj.ref_x + obj.x, z - obj.ref_z + obj.z
                    )
                    screen_pts.extend([sx, sy])
                self.canvas.create_line(*screen_pts, fill=obj.color)
                if closed:
                    sx1, sy1 = self.world_to_screen(
                        pts[-1][0] - obj.ref_x + obj.x,
                        pts[-1][1] - obj.ref_z + obj.z,
                    )
                    sx2, sy2 = self.world_to_screen(
                        pts[0][0] - obj.ref_x + obj.x,
                        pts[0][1] - obj.ref_z + obj.z,
                    )
                    self.canvas.create_line(sx1, sy1, sx2, sy2, fill=obj.color)

            elif kind == "CIRCLE":
                cx, cz, r = data
                sx1, sy1 = self.world_to_screen(
                    cx - r - obj.ref_x + obj.x,
                    cz - r - obj.ref_z + obj.z,
                )
                sx2, sy2 = self.world_to_screen(
                    cx + r - obj.ref_x + obj.x,
                    cz + r - obj.ref_z + obj.z,
                )
                self.canvas.create_oval(sx1, sy1, sx2, sy2, outline=obj.color)

        sx, sy = self.world_to_screen(obj.x, obj.z)
        self.canvas.create_line(sx - 5, sy, sx + 5, sy, fill=obj.color)
        self.canvas.create_line(sx, sy - 5, sx, sy + 5, fill=obj.color)

        if obj is self.obj2:
            ref2 = self.get_obj2_ref2_coords()
            if ref2 is not None:
                x2_disp, z2 = ref2
                if self.obj2.x >= 0:
                    world_x2 = abs(x2_disp)
                else:
                    world_x2 = -abs(x2_disp)
                sx2, sy2 = self.world_to_screen(world_x2, z2)
                r = 4
                self.canvas.create_oval(
                    sx2 - r, sy2 - r, sx2 + r, sy2 + r,
                    outline="green", fill="", width=1
                )

    def draw_vertex_highlight(self):
        if not self.vertex_hover_obj or not self.vertex_hover_local:
            return
        obj = self.vertex_hover_obj
        vx_local, vz_local = self.vertex_hover_local
        wx = vx_local - obj.ref_x + obj.x
        wz = vz_local - obj.ref_z + obj.z
        sx, sy = self.world_to_screen(wx, wz)
        r = 4
        self.canvas.create_oval(
            sx - r, sy - r, sx + r, sy + r,
            outline="magenta", fill="", tags="vertex_highlight"
        )

    # -------- Fit view --------

    def fit_view(self):
        if not self.canvas.winfo_ismapped():
            return

        objs = []
        if self.obj1:
            objs.append(self.obj1)
        objs.extend(self.aux_objects)
        if self.obj2:
            objs.append(self.obj2)

        if not objs:
            self.center_x = 0.0
            self.center_z = 0.0
            self.scale = 50.0
            return

        first = True
        for obj in objs:
            minx, minz, maxx, maxz = obj.world_bbox()
            if first:
                mins = [minx, minz]
                maxs = [maxx, maxz]
                first = False
            else:
                mins[0] = min(mins[0], minx)
                mins[1] = min(mins[1], minz)
                maxs[0] = max(maxs[0], maxx)
                maxs[1] = max(maxs[1], maxz)

        if first:
            self.center_x = 0.0
            self.center_z = 0.0
            self.scale = 50.0
            return

        minx, minz = mins
        maxx, maxz = maxs
        cx = (minx + maxx) / 2.0
        cz = (minz + maxz) / 2.0

        w = max(self.canvas.winfo_width(), 1)
        h = max(self.canvas.winfo_height(), 1)
        width_world = max(maxx - minx, 1e-3)
        height_world = max(maxz - minz, 1e-3)

        margin = 0.8
        scale_x = (w * margin) / width_world
        scale_z = (h * margin) / height_world
        new_scale = min(scale_x, scale_z)
        new_scale = max(MIN_SCALE, min(new_scale, MAX_SCALE))

        self.center_x = cx
        self.center_z = cz
        self.scale = new_scale

    def fit_view_single(self, obj):
        if not self.canvas.winfo_ismapped() or not obj:
            return
        minx, minz, maxx, maxz = obj.world_bbox()
        cx = (minx + maxx) / 2.0
        cz = (minz + maxz) / 2.0
        w = max(self.canvas.winfo_width(), 1)
        h = max(self.canvas.winfo_height(), 1)
        width_world = max(maxx - minx, 1e-3)
        height_world = max(maxz - minz, 1e-3)
        margin = 0.8
        scale_x = (w * margin) / width_world
        scale_z = (h * margin) / height_world
        new_scale = min(scale_x, scale_z)
        new_scale = max(MIN_SCALE, min(new_scale, MAX_SCALE))
        self.center_x = cx
        self.center_z = cz
        self.scale = new_scale

    # -------- Events --------

    def bind_events(self):
        self.canvas.bind("<Configure>", lambda e: self.redraw_all())

        self.canvas.bind("<MouseWheel>", self.on_mouse_wheel)
        self.bind_all("<MouseWheel>", self.on_mouse_wheel)
        self.canvas.bind("<Button-4>", self.on_mouse_wheel)
        self.canvas.bind("<Button-5>", self.on_mouse_wheel)
        self.bind_all("<Button-4>", self.on_mouse_wheel)
        self.bind_all("<Button-5>", self.on_mouse_wheel)

        self.canvas.bind("<Button-2>", self.on_middle_click)

        self.canvas.bind("<ButtonPress-3>", self.on_right_press)
        self.canvas.bind("<B3-Motion>", self.on_right_drag)
        self.canvas.bind("<ButtonRelease-3>", self.on_right_release)

        self.canvas.bind("<ButtonPress-1>", self.on_left_press)
        self.canvas.bind("<B1-Motion>", self.on_left_drag)
        self.canvas.bind("<ButtonRelease-1>", self.on_left_release)

        self.canvas.bind("<Motion>", self.on_mouse_move)

        for key in ("w", "a", "s", "d", "W", "A", "S", "D"):
            self.bind_all(f"<KeyPress-{key}>", self.on_key_press)
            self.bind_all(f"<KeyRelease-{key}>", self.on_key_release)

    def on_mouse_wheel(self, event):
        if getattr(event, "num", None) == 4 or getattr(event, "delta", 0) > 0:
            factor = 1.1
        else:
            factor = 1 / 1.1

        world_x, world_z = self.screen_to_world(event.x, event.y)
        old_scale = self.scale
        new_scale = max(MIN_SCALE, min(self.scale * factor, MAX_SCALE))
        if abs(new_scale - old_scale) < 1e-9:
            return
        self.scale = new_scale

        w = self.canvas.winfo_width() or 1
        h = self.canvas.winfo_height() or 1
        self.center_x = world_x - (event.x - w / 2.0) / self.scale
        self.center_z = world_z - (h / 2.0 - event.y) / self.scale
        self.redraw_all()

    def on_middle_click(self, event):
        self.fit_view()
        self.redraw_all()

    def on_right_press(self, event):
        self.panning = True
        self.pan_start_screen = (event.x, event.y)
        self.pan_start_center = (self.center_x, self.center_z)

    def on_right_drag(self, event):
        if not self.panning:
            return
        sx0, sy0 = self.pan_start_screen
        dx_screen = event.x - sx0
        dy_screen = event.y - sy0
        self.center_x = self.pan_start_center[0] - dx_screen / self.scale
        self.center_z = self.pan_start_center[1] + dy_screen / self.scale
        self.redraw_all()

    def on_right_release(self, event):
        self.panning = False

    def on_left_press(self, event):
        if self.pending_ref_obj is not None:
            obj = self.pending_ref_obj

            vx_local = vz_local = None
            vertex_d = None
            if obj.vertices:
                vx_local, vz_local = self.find_nearest_vertex_screen(
                    obj, event.x, event.y, max_dist_px=10
                )
                if vx_local is not None:
                    wx_v = vx_local - obj.ref_x + obj.x
                    wz_v = vz_local - obj.ref_z + obj.z
                    sx_v, sy_v = self.world_to_screen(wx_v, wz_v)
                    vertex_d = math.hypot(event.x - sx_v, event.y - sy_v)

            world_snap = None
            world_d = None
            max_snap = 10.0

            def consider_world_snap(wx, wz):
                nonlocal world_snap, world_d
                sx, sy = self.world_to_screen(wx, wz)
                d = math.hypot(event.x - sx, event.y - sy)
                if d <= max_snap and (world_d is None or d < world_d):
                    world_d = d
                    world_snap = (wx, wz)

            consider_world_snap(0.0, 0.0)
            if self.obj1 and self.obj1.has_ref:
                consider_world_snap(self.obj1.x, self.obj1.z)
            if self.obj2 and self.obj2.has_ref:
                consider_world_snap(self.obj2.x, self.obj2.z)
            for aux in self.aux_objects:
                if aux.has_ref:
                    consider_world_snap(aux.x, aux.z)

            chosen_local = None
            if vx_local is not None and world_snap is not None:
                if world_d < vertex_d:
                    wx, wz = world_snap
                    local_x = wx + obj.ref_x - obj.x
                    local_z = wz + obj.ref_z - obj.z
                    chosen_local = (local_x, local_z)
                else:
                    chosen_local = (vx_local, vz_local)
            elif vx_local is not None:
                chosen_local = (vx_local, vz_local)
            elif world_snap is not None:
                wx, wz = world_snap
                local_x = wx + obj.ref_x - obj.x
                local_z = wz + obj.ref_z - obj.z
                chosen_local = (local_x, local_z)

            if chosen_local is not None:
                obj.ref_x, obj.ref_z = chosen_local
            else:
                world_x, world_z = self.screen_to_world(event.x, event.y)
                local_x = world_x + obj.ref_x - obj.x
                local_z = world_z + obj.ref_z - obj.z
                obj.ref_x = local_x
                obj.ref_z = local_z

            obj.has_ref = True

            if obj is self.obj1 or obj is self.obj2:
                self.apply_json_positions()
            else:
                if self.obj1 and self.obj1.has_ref:
                    obj.x = self.obj1.x
                    obj.z = self.obj1.z

            self.end_ref_selection()
            self.fit_view()
            self.redraw_all()
            return

        if not self.obj2 or not self.obj2.has_ref:
            return
        sx, sy = self.world_to_screen(self.obj2.x, self.obj2.z)
        dist = math.hypot(event.x - sx, event.y - sy)
        if dist <= 15:
            self.dragging_obj2 = True
            self.drag_start_screen = (event.x, event.y)
            self.drag_start_world = (self.obj2.x, self.obj2.z)

    def on_left_drag(self, event):
        if self.pending_ref_obj is not None:
            return
        if not self.dragging_obj2 or not self.obj2:
            return
        sx0, sy0 = self.drag_start_screen
        dx_screen = event.x - sx0
        dy_screen = event.y - sy0
        self.obj2.x = self.drag_start_world[0] + dx_screen / self.scale
        self.obj2.z = self.drag_start_world[1] - dy_screen / self.scale
        self.redraw_all()

    def on_left_release(self, event):
        self.dragging_obj2 = False

    def find_nearest_vertex_screen(self, obj, sx_mouse, sy_mouse, max_dist_px=10):
        best_d = None
        best = None
        for (vx, vz) in obj.vertices:
            wx = vx - obj.ref_x + obj.x
            wz = vz - obj.ref_z + obj.z
            sx, sy = self.world_to_screen(wx, wz)
            d = math.hypot(sx_mouse - sx, sy_mouse - sy)
            if best_d is None or d < best_d:
                best_d = d
                best = (vx, vz)
        if best_d is not None and best_d <= max_dist_px:
            return best
        return (None, None)

    def on_mouse_move(self, event):
        self.vertex_hover_obj = None
        self.vertex_hover_local = None
        self.canvas.delete("vertex_highlight")

        hover_text = ""
        best_d = None
        best_obj = None
        best_v = None

        objs = []
        if self.obj1:
            objs.append(self.obj1)
        objs.extend(self.aux_objects)
        if self.obj2:
            objs.append(self.obj2)

        for obj in objs:
            if not obj.vertices:
                continue
            vx_local, vz_local = self.find_nearest_vertex_screen(
                obj, event.x, event.y, max_dist_px=8
            )
            if vx_local is not None:
                wx = vx_local - obj.ref_x + obj.x
                wz = vz_local - obj.ref_z + obj.z
                sx, sy = self.world_to_screen(wx, wz)
                d = math.hypot(event.x - sx, event.y - sy)
                if best_d is None or d < best_d:
                    best_d = d
                    best_obj = obj
                    best_v = (vx_local, vz_local)

        if best_obj is not None:
            self.vertex_hover_obj = best_obj
            self.vertex_hover_local = best_v
            vx_local, vz_local = best_v
            wx = vx_local - best_obj.ref_x + best_obj.x
            wz = vz_local - best_obj.ref_z + best_obj.z
            disp_x = abs(wx)
            disp_z = wz
            if best_obj is self.obj1:
                name = "Obj1"
            elif best_obj is self.obj2:
                name = "Obj2"
            else:
                idx = self.aux_objects.index(best_obj) + 1
                name = f"Aux{idx}"
            hover_text = f"{name} pickable point: X = {disp_x:.3f}, Z = {disp_z:.3f}"
        else:
            def near_obj(obj, name):
                if obj is None:
                    return None
                sx, sy = self.world_to_screen(obj.x, obj.z)
                d = math.hypot(event.x - sx, event.y - sy)
                if d <= 15:
                    return f"{name} ref: X = {abs(obj.x):.3f}, Z = {obj.z:.3f}"
                return None

            txts = []
            if self.obj1:
                txt = near_obj(self.obj1, "Obj1")
                if txt:
                    txts.append(txt)
            for i, aux in enumerate(self.aux_objects, start=1):
                txt = near_obj(aux, f"Aux{i}")
                if txt:
                    txts.append(txt)
            if self.obj2:
                txt = near_obj(self.obj2, "Obj2")
                if txt:
                    txts.append(txt)
            hover_text = " | ".join(txts)

        self.hover_label.config(text=hover_text)
        self.draw_vertex_highlight()

    def on_key_press(self, event):
        key = event.keysym.lower()
        if key in ("w", "a", "s", "d"):
            self.keys_down.add(key)

    def on_key_release(self, event):
        key = event.keysym.lower()
        if key in ("w", "a", "s", "d"):
            self.keys_down.discard(key)

    def key_move_loop(self):
        if self.pending_ref_obj is None and self.obj2 and self.obj2.has_ref and self.keys_down:
            dx = dz = 0.0
            if "w" in self.keys_down:
                dz += self.keyboard_step
            if "s" in self.keys_down:
                dz -= self.keyboard_step
            if "d" in self.keys_down:
                dx += self.keyboard_step
            if "a" in self.keys_down:
                dx -= self.keyboard_step
            if dx or dz:
                self.obj2.x += dx
                self.obj2.z += dz
                self.redraw_all()
        self.after(30, self.key_move_loop)

    # -------- Path / G-code from Aux --------

    def path_gcode_dialog(self):
        # Auto-use loaded Path, but KEEP user options
        if not hasattr(self, "loaded_path") or self.loaded_path is None:
            messagebox.showerror(
                "Path / G-code",
                "No Path loaded. Load Path first."
            )
            return

        # Ask direction
        direction = messagebox.askquestion(
            "Path Direction",
            "Choose path direction:\n"
            "Yes = Forward\n"
            "No = Backward",
            icon="question",
            parent=self
        )
        forward = (direction == "yes")

        # Ask double X mode
        doubled = messagebox.askyesno(
            "X Axis Mode",
            "Use doubled X values for G-code?",
            parent=self
        )

        if not (self.obj2 and self.obj2.has_ref):
            messagebox.showinfo(
                "Path / G-code",
                "Load Roller and pick its reference first."
            )
            return

        if not self.obj2_ref2_valid:
            self.compute_obj2_ref2_offset()
        if not self.obj2_ref2_valid:
            messagebox.showerror(
                "Path / G-code",
                "Roller Ref2 is not fully defined (check D41, R11, R21 in JSON).",
            )
            return

        if not self.obj2_zero_active:
            messagebox.showerror(
                "Path / G-code",
                "Please zero Roller first (Zero Roller button) before generating G-code.",
            )
            return

        aux = self.loaded_path

        # Extract paths (same logic as before)
        paths = []
        for ent in aux.entities:
            kind, data = ent
            if kind == "POLY":
                pts, closed = data
                if len(pts) >= 2:
                    paths.append((pts, closed))

        if not paths:
            line_pts = []
            eps = 1e-6
            for ent in aux.entities:
                kind, data = ent
                if kind == "LINE":
                    x1, z1, x2, z2 = data
                    if not line_pts:
                        line_pts.append((x1, z1))
                        line_pts.append((x2, z2))
                    else:
                        last_x, last_z = line_pts[-1]
                        d1 = math.hypot(x1 - last_x, z1 - last_z)
                        d2 = math.hypot(x2 - last_x, z2 - last_z)
                        if d1 <= eps:
                            line_pts.append((x2, z2))
                        elif d2 <= eps:
                            line_pts.append((x1, z1))
                        else:
                            line_pts.append((x1, z1))
                            line_pts.append((x2, z2))
            if len(line_pts) >= 2:
                paths.append((line_pts, False))

        if not paths:
            messagebox.showerror(
                "Path / G-code",
                "Loaded Path has no usable geometry.",
            )
            return

        pts_local, _ = paths[0]
        if not forward:
            pts_local = list(reversed(pts_local))

        path_world = []
        for (lx, lz) in pts_local:
            wx = lx - aux.ref_x + aux.x
            wz = lz - aux.ref_z + aux.z
            path_world.append((wx, wz))

        if len(path_world) < 2:
            messagebox.showerror(
                "Path / G-code",
                "Path must have at least 2 points.",
            )
            return

        self.gcode_export_mode = "double" if doubled else "single"

        path_positions_ref1 = []
        gcode_lines = []

        gcode_lines.append("%")
        gcode_lines.append("M21P70.0A70.0B15.0")
        gcode_lines.append("M03S250")
        gcode_lines.append("M25")
        gcode_lines.append("M23")
        gcode_lines.append("M08")
        gcode_lines.append("G98")
        gcode_lines.append("G00Z1=-46.300")
        gcode_lines.append("G00X1=-187.700")
        gcode_lines.append("G04X3.5")

        def fmt_axis(v: float) -> str:
            sign = "-" if v < 0 else ""
            v_abs = abs(v)
            iv = int(round(v_abs * 1000)) // 1000
            frac = v_abs - iv
            frac_str = f"{frac:.3f}"[1:]
            return sign + f"{iv:03d}{frac_str}"

        for (px, pz) in path_world:
            x1_world = px - self.obj2_ref2_dx
            z1_world = pz - self.obj2_ref2_dz
            path_positions_ref1.append((x1_world, z1_world))

            dx_world = x1_world - self.obj2_zero_origin_x
            dz_world = z1_world - self.obj2_zero_origin_z

            x0 = -dx_world
            z0 = dz_world

            x_used = (2.0 * x0) if doubled else x0
            z_used = z0

            gcode_lines.append(f"G01X1={fmt_axis(x_used)}Z1={fmt_axis(z_used)};")


        self.path_points = path_world
        self.path_positions_ref1 = path_positions_ref1
        self.gcode_lines = gcode_lines

        self.open_path_preview_window()



        def fmt_axis(v: float) -> str:
            sign = "-" if v < 0 else ""
            v_abs = abs(v)
            iv = int(round(v_abs * 1000)) // 1000  # integer part
            frac = v_abs - iv
            frac_str = f"{frac:.3f}"[1:]  # ".xyz"
            return sign + f"{iv:03d}{frac_str}"

            gcode_lines.append(line)

        self.path_points = path_world
        self.path_positions_ref1 = path_positions_ref1
        
                # --- GCODE FOOTER (post-path only) ---
        gcode_lines.append("M24")
        gcode_lines.append("M26")
        gcode_lines.append("M09")
        gcode_lines.append("M22P50.0Q100.0")
        gcode_lines.append("M10")
        gcode_lines.append("M30")
        gcode_lines.append("%")        
        self.gcode_lines = gcode_lines

        self.open_path_preview_window()

    def open_path_preview_window(self):
        if self.path_window is not None and tk.Toplevel.winfo_exists(self.path_window):
            self.path_window.destroy()
        self.path_window = tk.Toplevel(self)
        self.path_window.title("Aux Path preview & G-code")

        self.path_window.transient(self)
        self.path_window.grab_set()
        self.path_window.attributes("-topmost", True)

        self.path_window.configure(bg="#c0c0c0")

        top_frame = tk.Frame(self.path_window, bg="#c0c0c0")
        top_frame.pack(side="top", fill="x", padx=5, pady=5)

        tk.Label(top_frame, text="Path position:", bg="#c0c0c0").pack(side="left")

        max_index = len(self.path_points) - 1
        self.path_scale = tk.Scale(
            top_frame,
            from_=0,
            to=max_index,
            orient="horizontal",
            length=400,
            showvalue=True,
            command=self.on_path_slider,
            bg="#c0c0c0",
            troughcolor="#d0d0d0",
            highlightthickness=0,
        )
        self.path_scale.pack(side="left", padx=5)

        btn_save = tk.Button(top_frame, text="Save G-code...", command=self.save_current_path_and_exit)
        btn_save.pack(side="left", padx=5)

        text_frame = tk.Frame(self.path_window, bg="#c0c0c0")
        text_frame.pack(side="top", fill="both", expand=True, padx=5, pady=5)

        self.gcode_text = tk.Text(
            text_frame,
            width=80,
            height=25,
            bg="#ffffff",
            fg="#000000",
            insertbackground="#000000",
        )
        self.gcode_text.pack(side="left", fill="both", expand=True)

        scrollbar = tk.Scrollbar(text_frame, command=self.gcode_text.yview)
        scrollbar.pack(side="right", fill="y")
        self.gcode_text.config(yscrollcommand=scrollbar.set)

        self.gcode_text.delete("1.0", "end")
        for line in self.gcode_lines:
            self.gcode_text.insert("end", line + "\n")

        self.gcode_text.tag_configure("current_line", background="#c0ffc0")
        self.on_path_slider("0")

    def on_path_slider(self, value):
        if self.path_points is None or self.path_positions_ref1 is None:
            return
        try:
            idx = int(float(value))
        except ValueError:
            return
        idx = max(0, min(idx, len(self.path_positions_ref1) - 1))
        x_ref1, z_ref1 = self.path_positions_ref1[idx]
        if self.obj2:
            self.obj2.x = x_ref1
            self.obj2.z = z_ref1
            self.redraw_all()
        if self.gcode_text is not None:
            self.gcode_text.tag_remove("current_line", "1.0", "end")
            line_no = 11 + idx
            start = f"{line_no}.0"
            end = f"{line_no}.end"
            self.gcode_text.tag_add("current_line", start, end)
            self.gcode_text.see(start)

    def save_gcode_dialog(self):
        if not self.gcode_lines:
            messagebox.showinfo("Save G-code", "No G-code to save.")
            return
        path = os.path.join(self._get_gcode_output_dir(), "output_gcode.nc"), ("All Files", "*.*")
        if not path:
            return
        try:
            with open(path, "w") as f:
                f.write("\n".join(self.gcode_lines))
            messagebox.showinfo("Save G-code", f"G-code saved to:\n{path}")
        except Exception as e:
            messagebox.showerror("Save G-code", f"Failed to save file:\n{e}")

    # -------- Load G-code preview (with coord-mode choice) --------

    def load_gcode_preview_dialog(self):
        if not (self.obj2 and self.obj2.has_ref):
            messagebox.showinfo(
                "Load G-code",
                "Load Object 2 and pick its reference first.",
            )
            return
        if not self.obj2_ref2_valid:
            self.compute_obj2_ref2_offset()
        if not self.obj2_ref2_valid:
            messagebox.showerror(
                "Load G-code",
                "Roller Ref2 is not fully defined (check D41, R11, R21 in JSON).",
            )
            return
        if not self.obj2_zero_active:
            messagebox.showerror(
                "Load G-code",
                "Zero Roller first before replaying G-code (Zero Roller button).",
            )
            return

        path = filedialog.askopenfilename(
            title="Select G-code file for preview",
            filetypes=[
                ("G-code files", "*.gcode *.nc *.tap *.ngc"),
                ("Text files", "*.txt"),
                ("All Files", "*.*"),
            ],
        )
        if not path:
            return

        # Ask how to interpret coordinates
        coord_mode = simpledialog.askstring(
            "G-code coordinate mode",
            "This G-code uses which reference?\n"
            "Z = Roller Ref2 zeroed coordinates\n"
            "D = Roller Ref2 zeroed * 2 (X doubled)",
            initialvalue="Z",
        )
        if coord_mode is None:
            return
        coord_mode = coord_mode.strip().upper()
        if coord_mode == "Z":
            import_mode = "zero"
        elif coord_mode == "D":
            import_mode = "double"
        else:
            messagebox.showerror("G-code mode", "Invalid choice (use Z or D).")
            return

        try:
            with open(path, "r") as f:
                lines = f.readlines()
        except Exception as e:
            messagebox.showerror("Load G-code", f"Failed to read file:\n{e}")
            return

        points_ref1 = []
        point_line_indices = []

        zero_x1 = self.obj2_zero_origin_x
        zero_z1 = self.obj2_zero_origin_z

        def parse_gcode_line(line: str):
            """
            Parse X/Z from lines like G01X000.000Z000.000;
            returns (x, z) or (None, None) if none found.
            """
            line = line.strip().upper()
            if not line or line.startswith("("):
                return (None, None)
            if ";" in line:
                line = line.split(";", 1)[0]
            x_val = None
            z_val = None

            # Scan for 'X' and 'Z'
            i = 0
            while i < len(line):
                ch = line[i]
                if ch == "X" or ch == "Z":
                    axis = ch
                    j = i + 1
                    while j < len(line) and (line[j].isdigit() or line[j] in ".-+"):
                        j += 1
                    num_str = line[i+1:j]
                    try:
                        val = float(num_str)
                    except ValueError:
                        val = None
                    if axis == "X":
                        x_val = val
                    else:
                        z_val = val
                    i = j
                else:
                    i += 1
            return (x_val, z_val)

        for i, raw_line in enumerate(lines):
            line = raw_line.rstrip("\n")
            x_raw, z_raw = parse_gcode_line(line)
            if x_raw is None and z_raw is None:
                continue

            # Interpret as zeroed ref2 coords:
            if import_mode == "double":
                x0 = (x_raw if x_raw is not None else 0.0) / 2.0
            else:
                x0 = x_raw if x_raw is not None else 0.0
            z0 = z_raw if z_raw is not None else 0.0

            # Inverse of zeroed transform for ref1:
            x1_world = zero_x1 - x0
            z1_world = zero_z1 + z0

            points_ref1.append((x1_world, z1_world))
            point_line_indices.append(i)

        if not points_ref1:
            messagebox.showerror(
                "Load G-code",
                "No X/Z moves found in this G-code file.",
            )
            return

        points_ref2 = []
        for (x1, z1) in points_ref1:
            x2 = x1 + self.obj2_ref2_dx
            z2 = z1 + self.obj2_ref2_dz
            points_ref2.append((x2, z2))

        self.loaded_gcode_points_ref1 = points_ref1
        self.loaded_gcode_points_ref2 = points_ref2
        self.gcode_file_lines = lines
        self.gcode_point_line_indices = point_line_indices

        self.ref2_trace_points = []
        self.open_loaded_gcode_preview_window()

    def open_loaded_gcode_preview_window(self):
        if self.gcode_preview_window is not None and tk.Toplevel.winfo_exists(self.gcode_preview_window):
            self.gcode_preview_window.destroy()

        self.gcode_preview_window = tk.Toplevel(self)
        self.gcode_preview_window.title("Loaded G-code preview (Roller Ref2)")
        self.gcode_preview_window.configure(bg="#c0c0c0")

        top_frame = tk.Frame(self.gcode_preview_window, bg="#c0c0c0")
        top_frame.pack(side="top", fill="x", padx=5, pady=5)

        tk.Label(top_frame, text="G-code position:", bg="#c0c0c0").pack(side="left")

        max_index = len(self.loaded_gcode_points_ref1) - 1
        self.gcode_preview_scale = tk.Scale(
            top_frame,
            from_=0,
            to=max_index,
            orient="horizontal",
            length=400,
            showvalue=True,
            command=self.on_loaded_gcode_slider,
            bg="#c0c0c0",
            troughcolor="#d0d0d0",
            highlightthickness=0,
        )
        self.gcode_preview_scale.pack(side="left", padx=5)

        text_frame = tk.Frame(self.gcode_preview_window, bg="#c0c0c0")
        text_frame.pack(side="top", fill="both", expand=True, padx=5, pady=5)

        self.gcode_preview_text = tk.Text(
            text_frame,
            width=80,
            height=25,
            bg="#ffffff",
            fg="#000000",
            insertbackground="#000000",
        )
        self.gcode_preview_text.pack(side="left", fill="both", expand=True)

        scrollbar = tk.Scrollbar(text_frame, command=self.gcode_preview_text.yview)
        scrollbar.pack(side="right", fill="y")
        self.gcode_preview_text.config(yscrollcommand=scrollbar.set)

        self.gcode_preview_text.delete("1.0", "end")
        for line in self.gcode_file_lines:
            self.gcode_preview_text.insert("end", line)

        self.gcode_preview_text.tag_configure("current_line", background="#c0ffc0")
        self.on_loaded_gcode_slider("0")

    def on_loaded_gcode_slider(self, value):
        if self.loaded_gcode_points_ref1 is None or self.loaded_gcode_points_ref2 is None:
            return
        try:
            idx = int(float(value))
        except ValueError:
            return
        idx = max(0, min(idx, len(self.loaded_gcode_points_ref1) - 1))

        x1, z1 = self.loaded_gcode_points_ref1[idx]
        x2, z2 = self.loaded_gcode_points_ref2[idx]

        if self.obj2:
            self.obj2.x = x1
            self.obj2.z = z1

        if not self.ref2_trace_points or self.ref2_trace_points[-1] != (x2, z2):
            self.ref2_trace_points.append((x2, z2))

        self.redraw_all()

        if (
            self.gcode_preview_text is not None
            and self.gcode_point_line_indices is not None
            and idx < len(self.gcode_point_line_indices)
        ):
            self.gcode_preview_text.tag_remove("current_line", "1.0", "end")
            line_idx = self.gcode_point_line_indices[idx] + 1
            start = f"{line_idx}.0"
            end = f"{line_idx}.end"
            self.gcode_preview_text.tag_add("current_line", start, end)
            self.gcode_preview_text.see(start)

    def clear_gcode_and_trace(self):
        self.loaded_gcode_points_ref1 = None
        self.loaded_gcode_points_ref2 = None
        self.gcode_file_lines = None
        self.gcode_point_line_indices = None
        self.ref2_trace_points = []
        if self.gcode_preview_window is not None and tk.Toplevel.winfo_exists(self.gcode_preview_window):
            self.gcode_preview_window.destroy()
        self.gcode_preview_window = None
        self.gcode_preview_text = None
        self.gcode_preview_scale = None
        self.redraw_all()

    # -------- Export view as DXF --------

    def export_view_as_dxf(self):
        path = os.path.join(self._get_gcode_output_dir(), "output_gcode.nc"), ("All Files", "*.*")
        if not path:
            return

        try:
            doc = ezdxf.new("R2010")
            msp = doc.modelspace()

            def export_obj(obj: DXFObject):
                for ent in obj.entities:
                    kind, data = ent
                    if kind == "LINE":
                        x1, z1, x2, z2 = data
                        wx1 = x1 - obj.ref_x + obj.x
                        wz1 = z1 - obj.ref_z + obj.z
                        wx2 = x2 - obj.ref_x + obj.x
                        wz2 = z2 - obj.ref_z + obj.z
                        msp.add_line((wx1, wz1, 0), (wx2, wz2, 0))
                    elif kind == "POLY":
                        pts, closed = data
                        if len(pts) >= 2:
                            world_pts = [
                                (x - obj.ref_x + obj.x, z - obj.ref_z + obj.z, 0)
                                for (x, z) in pts
                            ]
                            msp.add_lwpolyline(world_pts, close=closed)
                    elif kind == "CIRCLE":
                        cx, cz, r = data
                        wx = cx - obj.ref_x + obj.x
                        wz = cz - obj.ref_z + obj.z
                        msp.add_circle((wx, wz, 0), r)

            if self.obj1:
                export_obj(self.obj1)
            for aux in self.aux_objects:
                export_obj(aux)
            if self.obj2:
                export_obj(self.obj2)

            if self.ref2_trace_points:
                world_pts = [(x, z, 0) for (x, z) in self.ref2_trace_points]
                if len(world_pts) >= 2:
                    msp.add_lwpolyline(world_pts, close=False)

            doc.saveas(path)
            messagebox.showinfo("Export DXF", f"Exported current view to:\n{path}")
        except Exception as e:
            messagebox.showerror("Export DXF", f"Failed to export DXF:\n{e}")

    # -------- Status labels --------

    def update_obj2_label(self):
        if not self.obj2 or not self.obj2.has_ref:
            self.coord_label.config(text="Roller Ref1 (global): X = --, Z = --")
            self.ref2_label.config(text="Roller Ref2 (global): X = --, Z = --")
            self.zero_label.config(text="Roller Ref1 (zeroed): X = --, Z = --")
            self.ref2_zero2_label.config(text="Roller Ref2 (zeroed x2): X = --, Z = --")
            return

        disp_x = abs(self.obj2.x)
        disp_z = self.obj2.z
        self.coord_label.config(
            text=f"Roller Ref1 (global): X = {disp_x:.3f}, Z = {disp_z:.3f}"
        )

        ref2 = self.get_obj2_ref2_coords()
        if ref2 is None:
            self.ref2_label.config(text="Roller Ref2 (global): X = --, Z = --")
        else:
            x2, z2 = ref2
            disp_x2 = abs(x2)
            disp_z2 = z2
            self.ref2_label.config(
                text=f"Roller Ref2 (global): X = {disp_x2:.3f}, Z = {disp_z2:.3f}"
            )

        if self.obj2_zero_active:
            dx0 = self.obj2.x - self.obj2_zero_origin_x
            dz0 = self.obj2.z - self.obj2_zero_origin_z
            x0 = -dx0
            z0 = dz0
            self.zero_label.config(
                text=f"Roller Ref1 (zeroed): X = {x0:.3f}, Z = {z0:.3f}"
            )

            x0_2 = 2.0 * x0
            z0_2 = z0
            self.ref2_zero2_label.config(
                text=f"Roller Ref2 (zeroed x2): X = {x0_2:.3f}, Z = {z0_2:.3f}"
            )
        else:
            self.zero_label.config(text="Roller Ref1 (zeroed): X = --, Z = --")
            self.ref2_zero2_label.config(text="Roller Ref2 (zeroed x2): X = --, Z = --")


    def _save_current_path_guard(self):
        """Save the current Offset 1 path without exiting."""
        if self.simplify_entity is None:
            messagebox.showinfo("Nothing to save", "No current path available.")
            return
        self._safe_finalise_profile()

    
    def _get_gcode_output_path(self):
        json_path = getattr(self, "_last_loaded_json_path", None)
        if not json_path:
            raise RuntimeError("JSON path not available for GCODE output")

        base_dir = os.path.dirname(json_path)
        out_dir = os.path.join(base_dir, "out", "GCODE 1")
        os.makedirs(out_dir, exist_ok=True)

        name = getattr(self, "loaded_profile_name", "profile")
        return os.path.join(out_dir, f"{name}_gcode-3.gcode")


    
    def save_current_path_and_exit(self):
        self.set_toolbar_enabled(False)
        self.update_idletasks()
        if not self.gcode_lines:
            messagebox.showinfo("Save G-Code", "No G-code to save.")
            return

        try:
            out_path = self._get_gcode_output_path()

            final_lines = list(self.gcode_lines)

            with open(out_path, "w", encoding="utf-8") as f:
                f.write("\n".join(final_lines))

            # --- FORCE JSON UPDATE (GCODE 1) ---
            json_path = getattr(self, "_last_loaded_json_path", None)
            if json_path and os.path.isfile(json_path):
                try:
                    with open(json_path, "r", encoding="utf-8") as jf:
                        data = json.load(jf)

                    if not isinstance(data, dict):
                        raise RuntimeError("Invalid JSON root")

                    files = data.get("files")
                    if not isinstance(files, dict):
                        files = {}

                    files["GCODE 1"] = out_path
                    data["files"] = files

                    with open(json_path, "w", encoding="utf-8") as jf:
                        json.dump(data, jf, indent=4)
                except Exception as je:
                    print("[RELATIVECOORDS] JSON update failed:", je)
            else:
                print("[RELATIVECOORDS] No JSON path available for GCODE 1 update")

            messagebox.showinfo(
                "Save G-Code",
                f"G-code saved to:\n{out_path}"
            )

        except Exception as e:
            messagebox.showerror(
                "Save G-Code",
                f"Failed to save file:\n{e}"
            )
            return

        fn = getattr(self, "_finalise_profile_detail_confirmed", None)
        if callable(fn):
            fn()
        self.exit_to_main_menu()



    def exit_to_main_menu(self):
        try:
            import subprocess, sys
            launcher = os.path.join(BASE_DIR, "main.py")
            if os.path.isfile(launcher):
                subprocess.Popen([sys.executable, launcher])
        finally:
            self.after(2000, self.destroy)

    def update_object_list_label(self):
        names = []
        if self.obj1:
            names.append("Obj1")
        if self.obj2:
            names.append("Obj2")
        for i in range(len(self.aux_objects)):
            names.append(f"Aux{i+1}")
        txt = "Items: " + (", ".join(names) if names else "None")
        self.object_list_label.config(text=txt)




def autoload_from_current_json(app):
    try:
        with open(CURRENT_JSON, "r", encoding="utf-8") as f:
            cur = json.load(f)

        project_path = cur.get("path")
        project_name = cur.get("name")

        if not project_path:
            raise RuntimeError("Missing path in current.json")

        if project_name and os.path.isdir(project_path):
            json_path = os.path.join(project_path, project_name)
            app._last_loaded_json_path = json_path
        else:
            json_path = project_path
            app._last_loaded_json_path = json_path

        # FORCE use of existing Load JSON logic
        from tkinter import filedialog
        if not hasattr(app, "load_json_dialog"):
            raise RuntimeError("load_json_dialog not found on app")

        _orig = filedialog.askopenfilename
        try:
            filedialog.askopenfilename = lambda **kwargs: json_path
            app.load_json_dialog()
            print("[RELATIVECOORDS] Autoloaded JSON:", json_path)
        finally:
            filedialog.askopenfilename = _orig

    except Exception as e:
        print("[RELATIVECOORDS] Autoload failed:", e)


        # 🔵 FALLBACK: safe generic JSON load
        # Prefer a public loader if present
        loader = None
        for name in (
            "load_json_from_path",
            "load_json_file",
            "load_json",
        ):
            fn = getattr(app, name, None)
            if callable(fn):
                loader = fn
                break

        if loader is not None:
            loader(json_path)
            return

        # Absolute fallback: set last path and prompt user flow
        if hasattr(app, "_last_loaded_json_path"):
            app._last_loaded_json_path = json_path
        else:
            try:
                app._last_loaded_json_path = json_path
            except Exception:
                pass

        print("[RELATIVECOORDS] Autoload fallback used for:", json_path)

    except Exception as e:

        print("[RELATIVECOORDS] Autoload failed:", e)


if __name__ == "__main__":
    app = DXFViewerApp()
    autoload_from_current_json(app)

    
    app.mainloop()