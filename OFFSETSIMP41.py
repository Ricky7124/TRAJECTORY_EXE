import json
import os

# ---------------- AUTO LOAD FROM current.json ----------------
from pathlib import Path
BASE_DIR = Path(__file__).resolve().parent

CURRENT_JSON = Path(__file__).resolve().parent / "configs" / "config" / "current.json"

def load_from_current_json(app):
    if not CURRENT_JSON.exists():
        print("current.json not found")
        return

    try:
        with open(CURRENT_JSON, "r", encoding="utf-8") as f:
            current = json.load(f)
        project_path = current.get("path")
        if not project_path:
            print("No path in current.json")
            return
    except Exception as e:
        print(f"Invalid current.json: {e}")
        return

    if not Path(project_path).exists():
        print(f"Project JSON not found: {project_path}")
        return

    # Expected existing method
    app.open_from_json(project_path)

"""
DXF Exploded Shape -> Points + Polyline Simplifier
Early-2000s style Tkinter UI

Features:
- Open JSON, show exploded entities (lines, arcs, circles, ellipses, splines)
- Convert entities to points (user-defined sampling count)
- Build a loop by nearest-neighbor connection
- Crop-to-zoom with left-drag + Fit View
- Polyline simplification:
    * Picks densest polyline
    * Slider controls percentage of points kept
    * Shape-preserving resampling along the original polyline
    * Curved regions get higher point density
    * Straight regions are thinned, but thinning strength depends on slider
    * Up to 85% reduction: never go below 50 total points
- Export:
    * Loop polyline DXF
    * Sampled points as POINT entities DXF
    * Current simplified polyline DXF
"""

import math
import tkinter as tk
from tkinter import filedialog, messagebox
from pathlib import Path

try:
    import ezdxf
except ImportError:
    ezdxf = None


# ---------------------------------------------------------------------------
# Splash Screen
# ---------------------------------------------------------------------------

class SplashScreen(tk.Toplevel):
    def __init__(self, parent):
        super().__init__(parent)
        self.overrideredirect(True)

        # Reassert topmost on focus changes (Windows safety)
        self.bind("<FocusIn>", lambda e: self.attributes("-topmost", True))
        self.bind("<Map>", lambda e: self.attributes("-topmost", True))

        bg = "#d4d0c8"
        self.configure(bg=bg)

        width, height = 420, 180
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        x = (screen_w // 2) - (width // 2)
        y = (screen_h // 2) - (height // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")

        frame = tk.Frame(self, bg=bg, bd=2, relief="ridge")
        frame.pack(fill="both", expand=True, padx=2, pady=2)

        tk.Label(
            frame,
            text="Offset 1 Detailing Terminal",
            font=("MS Sans Serif", 16, "bold"),
            fg="black",
            bg=bg,
        ).pack(pady=(25, 5))

        tk.Label(
            frame,
            text="Loading...",
            font=("MS Sans Serif", 10),
            fg="black",
            bg=bg,
        ).pack(pady=(0, 10))

        tk.Frame(frame, bg="#808080", height=2, bd=1, relief="sunken") \
            .pack(fill="x", padx=30, pady=(0, 10))

        tk.Label(
            frame,
            text="Customise the Offset 1's Detailing",
            font=("MS Sans Serif", 8),
            fg="black",
            bg=bg,
        ).pack(pady=(0, 15))


# ---------------------------------------------------------------------------
# Main Application
# ---------------------------------------------------------------------------

class DXFPointSamplerApp(tk.Tk):
    def __init__(self):
        # Auto-load project from main.py
        # auto-load deferred until UI ready
        self.original_profile_stem = None
        super().__init__()
        self.protocol('WM_DELETE_WINDOW', self.exit_to_main_menu)

        # ---- FORCE FULLSCREEN / TOPMOST ----
        self.attributes("-fullscreen", True)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        # keep window always on top

        # Fit to any resolution (fallback safety)
        try:
            sw = self.winfo_screenwidth()
            sh = self.winfo_screenheight()
            self.geometry(f"{sw}x{sh}+0+0")
        except Exception:
            pass


        self.title("Offset 1 Detailing Terminal")
        self.geometry("1200x700")
        self.minsize(1000, 600)
        self.configure(bg="#d4d0c8")

        # Data containers
        self.dxf_doc = None
        self.dxf_path = None

        self.entities = []            # LINE/ARC/CIRCLE/ELLIPSE/SPLINE primitives
        self.original_segments = []   # for preview
        self.sampled_points = []      # final sampled points
        self.loop_points = []         # ordered loop
        self.loop_segments = []       # segments for loop

        self.show_points_only = False

        # View transform
        self.view_padding = 20
        self.scale = 1.0
        self.offset_x = 0.0
        self.offset_y = 0.0
        self.auto_fit = True
        self.manual_view_rect = None

        # Zoom rectangle
        self.zoom_rect_id = None
        self.drag_start = None

        # Polyline simplifier state
        self.simplify_entity = None
        self.simplify_original_pts = None
        self.simplify_original_closed = False
        self.simplify_entity_type = None
        self.simplify_base_vertices = 0

        # Show vertices toggle (density view)
        self.show_simplify_vertices_var = tk.IntVar(value=1)

        # self._build_menu()  # menu disabled
        self._build_layout()
        self._bind_resize()
        self._bind_mouse()

    # ------------------------------------------------------------------ UI

    def _build_layout(self):
        left_bg = "#d4d0c8"
        control_frame = tk.Frame(self, bg=left_bg, bd=2, relief="ridge", width=280)
        control_frame.pack(side="left", fill="y")
        self.control_frame = control_frame

        tk.Label(
            control_frame,
            text="Offset 1 Detailing Terminal",
            font=("MS Sans Serif", 12, "bold"),
            bg=left_bg,
            anchor="w",
            padx=6,
            pady=4,
        ).pack(fill="x")

        self.file_label = tk.Label(
            control_frame,
            text="No file loaded",
            font=("MS Sans Serif", 8),
            bg=left_bg,
            anchor="w",
            justify="left",
            wraplength=240,
        )
        self.file_label.pack(fill="x", padx=6, pady=(0, 4))

        tk.Frame(control_frame, bg="#808080", height=2, bd=1, relief="sunken") \
            .pack(fill="x", padx=4, pady=4)

        tk.Button(
            control_frame,
            text="Fit View",
            font=("MS Sans Serif", 9, "bold"),
            command=self.fit_view,
            bd=2,
            relief="raised",
            padx=4,
            pady=2,
        ).pack(fill="x", padx=10, pady=(2, 8))

        # Polyline simplifier
        simpl_group = tk.LabelFrame(
            control_frame,
            text="Offset 1 Detail Settings",
            font=("MS Sans Serif", 8, "bold"),
            bg=left_bg,
            fg="black",
            bd=1,
            relief="groove",
            labelanchor="n",
        )
        simpl_group.pack(fill="x", padx=6, pady=6)

        tk.Label(
            simpl_group,
            text="Point reduction (%):",
            font=("MS Sans Serif", 8),
            bg=left_bg,
            anchor="w",
        ).pack(fill="x", padx=6, pady=(4, 0))

        # 0% = keep all points
        self.simplify_reduction = tk.IntVar(value=50)
        self.simplify_scale = tk.Scale(
            simpl_group,
            from_=0,
            to=90,
            orient="horizontal",
            variable=self.simplify_reduction,
            resolution=1,
            length=220,
            showvalue=True,
            command=self._on_simplify_scale_change,
        )
        self.simplify_scale.pack(fill="x", padx=6, pady=(2, 4))

        self.simplify_info_var = tk.StringVar(value="Base: -, Current: -")
        tk.Label(
            simpl_group,
            textvariable=self.simplify_info_var,
            font=("MS Sans Serif", 7),
            bg=left_bg,
            anchor="w",
            justify="left",
            wraplength=230,
        ).pack(fill="x", padx=6, pady=(0, 4))

        tk.Checkbutton(
            simpl_group,
            text="Show Detail Points",
            variable=self.show_simplify_vertices_var,
            font=("MS Sans Serif", 8),
            bg=left_bg,
            anchor="w",
            padx=6,
        ).pack(fill="x", padx=6, pady=(2, 4))

        tk.Button(
            simpl_group,
            text="Start Detail Process/Accelerate Detail Process",
            font=("MS Sans Serif", 9),
            command=self.simplify_dense_polyline,
            bd=2,
            relief="raised",
            padx=4,
            pady=2,
        ).pack(fill="x", padx=6, pady=(2, 6))

        # Export
        export_group = tk.LabelFrame(
            control_frame,
            text="Export",
            font=("MS Sans Serif", 8, "bold"),
            bg=left_bg,
            fg="black",
            bd=1,
            relief="groove",
            labelanchor="n",
        )
        export_group.pack(fill="x", padx=6, pady=6)
        
        tk.Button(
            export_group,
            text="Save current path",
            font=("MS Sans Serif", 9),
            command=self._save_current_path_guard,
            bd=2,
            relief="raised",
            padx=4,
            pady=2,
        ).pack(fill="x", padx=6, pady=(2, 2))

        tk.Button(
            export_group,
            text="Exit to Main Menu",
            font=("MS Sans Serif", 9),
            command=self.save_current_path_and_exit,
            bd=2,
            relief="raised",
            padx=4,
            pady=2,
        ).pack(fill="x", padx=6, pady=(2, 4))


        # Right preview
        right_bg = "#d4d0c8"
        preview_outer = tk.Frame(self, bg=right_bg, bd=0)
        preview_outer.pack(side="right", fill="both", expand=True)

        preview_frame = tk.Frame(preview_outer, bg=right_bg, bd=2, relief="sunken")
        preview_frame.pack(fill="both", expand=True, padx=6, pady=6)

        tk.Label(
            preview_frame,
            text="Offset 1 Preview",
            font=("MS Sans Serif", 9, "bold"),
            bg=right_bg,
            anchor="w",
            padx=6,
            pady=2,
        ).pack(fill="x")

        self.canvas = tk.Canvas(
            preview_frame,
            bg="white",
            highlightthickness=0,
            bd=1,
            relief="sunken",
        )
        self.canvas.pack(fill="both", expand=True, padx=6, pady=(0, 4))

        self.status_var = tk.StringVar(value="Ready")
        tk.Label(
            preview_frame,
            textvariable=self.status_var,
            font=("MS Sans Serif", 8),
            bg=right_bg,
            anchor="w",
            padx=6,
            bd=1,
            relief="sunken",
        ).pack(fill="x")

    def _bind_resize(self):
        def on_resize(event):
            if not self.auto_fit and self.manual_view_rect is not None:
                min_x, max_x, min_y, max_y = self.manual_view_rect
                self._compute_view_bounds([min_x, max_x], [min_y, max_y])
            self.redraw()

        self.canvas.bind("<Configure>", on_resize)

    def _bind_mouse(self):
        self.canvas.bind("<ButtonPress-1>", self._on_canvas_press)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)

    # ------------------------------------------------------------------ File handling

    def open_dxf(self):
        # JSON is now the primary input
        path = filedialog.askopenfilename(
            title="Open JSON Input",
            filetypes=[("JSON Files", "*.json")]
        )
        if not path:
            return
        self.open_from_json(path)

    
    def _load_flattened_entities(self):
        if self.dxf_doc is None:
            return

        msp = self.dxf_doc.modelspace()
        primitives = []

        for e in msp:
            etype = e.dxftype()

            if etype in {"LWPOLYLINE", "POLYLINE"}:
                try:
                    for sub in e.virtual_entities():
                        if sub.dxftype() in {"LINE", "ARC", "CIRCLE", "ELLIPSE"}:
                            primitives.append(sub)
                except Exception:
                    continue

            elif etype in {"LINE", "ARC", "CIRCLE", "ELLIPSE", "SPLINE"}:
                primitives.append(e)

        self.entities = primitives

        segments = []

        for e in self.entities:
            etype = e.dxftype()
            try:
                if etype == "LINE":
                    start = e.dxf.start
                    end = e.dxf.end
                    segments.append(((start[0], start[1]), (end[0], end[1])))

                elif etype in {"ARC", "CIRCLE"}:
                    pts = self._approx_arc_or_circle_points(e, steps=72)
                    for i in range(len(pts) - 1):
                        segments.append((pts[i], pts[i + 1]))

                elif etype == "ELLIPSE":
                    pts = self._approx_ellipse_points(e, steps=96)
                    for i in range(len(pts) - 1):
                        segments.append((pts[i], pts[i + 1]))

                elif etype == "SPLINE":
                    pts = self._approx_spline_points(e, segments=300)
                    if len(pts) > 1:
                        for i in range(len(pts) - 1):
                            segments.append((pts[i], pts[i + 1]))

            except Exception:
                continue

        self.original_segments = segments

    # ------------------------------------------------------------------ Geometry approximation helpers

    def _approx_arc_or_circle_points(self, e, steps=72):
        center = e.dxf.center
        radius = e.dxf.radius
        cx, cy = center[0], center[1]

        if e.dxftype() == "ARC":
            sa = math.radians(e.dxf.start_angle)
            ea = math.radians(e.dxf.end_angle)
            if ea <= sa:
                ea += 2 * math.pi
        else:
            sa = 0.0
            ea = 2 * math.pi

        pts = []
        for i in range(steps + 1):
            t = i / steps
            angle = sa + t * (ea - sa)
            x = cx + radius * math.cos(angle)
            y = cy + radius * math.sin(angle)
            pts.append((x, y))
        return pts

    def _approx_ellipse_points(self, e, steps=96):
        try:
            center = e.dxf.center
            major = e.dxf.major_axis
            ratio = float(e.dxf.ratio)
            start_param = float(e.dxf.start_param)
            end_param = float(e.dxf.end_param)
        except Exception:
            return []

        cx, cy = center[0], center[1]
        mx, my = major[0], major[1]
        a = math.hypot(mx, my)
        if a == 0:
            return []

        ux, uy = mx / a, my / a
        b = a * ratio
        vx, vy = -uy, ux

        if end_param <= start_param:
            end_param += 2 * math.pi

        pts = []
        for i in range(steps + 1):
            t = i / steps
            angle = start_param + t * (end_param - start_param)
            cos_t = math.cos(angle)
            sin_t = math.sin(angle)
            x = cx + ux * (a * cos_t) + vx * (b * sin_t)
            y = cy + uy * (a * cos_t) + vy * (b * sin_t)
            pts.append((x, y))
        return pts

    def _approx_spline_points(self, e, segments=300):
        pts3d = []
        try:
            pts3d = list(e.approximate(segments))
        except TypeError:
            try:
                pts3d = list(e.approximate(segments=segments))
            except Exception:
                pts3d = []
        except Exception:
            pts3d = []

        if pts3d:
            return [(p[0], p[1]) for p in pts3d]

        try:
            fit = list(e.fit_points)
        except Exception:
            fit = []
        if fit:
            return [(p[0], p[1]) for p in fit]

        try:
            ctrl = list(e.control_points)
        except Exception:
            ctrl = []
        if ctrl:
            return [(p[0], p[1]) for p in ctrl]

        return []

    # ------------------------------------------------------------------ Sampling entities to points + loop

    def sample_to_points(self):
        if not self.entities:
            messagebox.showinfo("No entities", "Load the Offset 1 first")
            return

        try:
            n_points = 2
            if n_points <= 0:
                raise ValueError
        except ValueError:
            messagebox.showerror(
                "Invalid value",
                "Points per entity must be a positive integer."
            )
            return

        all_points = []

        for e in self.entities:
            etype = e.dxftype()
            try:
                if etype == "LINE":
                    pts = self._sample_line(e, n_points)
                elif etype in {"ARC", "CIRCLE"}:
                    pts = self._sample_arc_or_circle(e, n_points)
                elif etype == "ELLIPSE":
                    pts = self._sample_ellipse(e, n_points)
                elif etype == "SPLINE":
                    pts = self._sample_spline(e, n_points)
                else:
                    pts = []
            except Exception:
                pts = []
            all_points.extend(pts)

        if not all_points:
            messagebox.showwarning(
                "No pointers generated",
                "Could not sample any pointers"
            )
            return

        self.sampled_points = all_points
        self.entities.clear()
        self.original_segments.clear()

        #self._build_loop_from_points()

        self.show_points_only = True        
        self.auto_fit = True
        self.manual_view_rect = None

        self._compute_view_from_points()
        self.status_var.set(
            f"Converted to {len(self.sampled_points)} pointers."
        )
        self.redraw()

    @staticmethod
    def _lerp(a, b, t):
        return a + (b - a) * t

    def _resample_polyline(self, pts, n):
        """Resample a polyline to n points using arc-length parametrization."""
        if not pts:
            return []
        if n <= 1:
            mid_idx = len(pts) // 2
            return [pts[mid_idx]]

        lengths = [0.0]
        total = 0.0
        for i in range(len(pts) - 1):
            x1, y1 = pts[i]
            x2, y2 = pts[i + 1]
            d = math.hypot(x2 - x1, y2 - y1)
            total += d
            lengths.append(total)

        if total == 0.0:
            return [pts[0]] * n

        resampled = []
        step = total / (n - 1)
        idx = 0

        for k in range(n):
            target = step * k
            if target > total:
                target = total

            while idx < len(lengths) - 2 and lengths[idx + 1] < target:
                idx += 1

            l0 = lengths[idx]
            l1 = lengths[idx + 1]
            p0 = pts[idx]
            p1 = pts[idx + 1]

            if l1 == l0:
                t = 0.0
            else:
                t = (target - l0) / (l1 - l0)

            x = p0[0] + (p1[0] - p0[0]) * t
            y = p0[1] + (p1[1] - p0[1]) * t
            resampled.append((x, y))

        return resampled

    def _sample_line(self, e, n):
        start = e.dxf.start
        end = e.dxf.end
        x1, y1 = start[0], start[1]
        x2, y2 = end[0], end[1]

        if n == 1:
            return [((x1 + x2) / 2.0, (y1 + y2) / 2.0)]

        pts = []
        for i in range(n):
            t = i / (n - 1)
            x = self._lerp(x1, x2, t)
            y = self._lerp(y1, y2, t)
            pts.append((x, y))
        return pts

    def _sample_arc_or_circle(self, e, n):
        center = e.dxf.center
        radius = e.dxf.radius
        cx, cy = center[0], center[1]

        if e.dxftype() == "ARC":
            sa = math.radians(e.dxf.start_angle)
            ea = math.radians(e.dxf.end_angle)
            if ea <= sa:
                ea += 2 * math.pi
        else:
            sa = 0.0
            ea = 2 * math.pi

        if n == 1:
            mid_angle = (sa + ea) / 2.0
            return [(cx + radius * math.cos(mid_angle),
                     cy + radius * math.sin(mid_angle))]

        pts = []
        for i in range(n):
            t = i / (n - 1)
            angle = sa + t * (ea - sa)
            x = cx + radius * math.cos(angle)
            y = cy + radius * math.sin(angle)
            pts.append((x, y))
        return pts

    def _sample_ellipse(self, e, n):
        pts = self._approx_ellipse_points(e, steps=max(n * 2, 64))
        if not pts:
            return []
        return self._resample_polyline(pts, n)

    def _sample_spline(self, e, n):
        base_pts = self._approx_spline_points(e, segments=max(n * 5, 300))
        if not base_pts:
            return []
        return self._resample_polyline(base_pts, n)

    def _build_loop_from_points(self):
        pts = self.sampled_points
        self.loop_points = []
        self.loop_segments = []

        if len(pts) < 2:
            return

        unvisited = list(range(len(pts)))
        start_idx = min(unvisited, key=lambda i: (pts[i][0], pts[i][1]))
        order = [start_idx]
        unvisited.remove(start_idx)
        current = start_idx

        while unvisited:
            cx, cy = pts[current]
            best_idx = min(
                unvisited,
                key=lambda i: (pts[i][0] - cx) ** 2 + (pts[i][1] - cy) ** 2
            )
            order.append(best_idx)
            unvisited.remove(best_idx)
            current = best_idx

        self.loop_points = [pts[i] for i in order]

        segs = []
        for i in range(len(self.loop_points)):
            p1 = self.loop_points[i]
            p2 = self.loop_points[(i + 1) % len(self.loop_points)]
            segs.append((p1, p2))
        self.loop_segments = segs

    # ------------------------------------------------------------------ Curvature & weighted resampling helpers

    def _compute_curvature_list(self, pts):
        """
        Approximate curvature-like measure at each vertex:
        perpendicular distance from point to the chord through its neighbours.
        """
        n = len(pts)
        curv = [0.0] * n
        if n < 3:
            return curv

        for i in range(1, n - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i - 1]
            x2, y2 = pts[i + 1]

            dx = x2 - x1
            dy = y2 - y1
            denom = dx * dx + dy * dy
            if denom == 0.0:
                continue
            t = ((x0 - x1) * dx + (y0 - y1) * dy) / denom
            projx = x1 + t * dx
            projy = y1 + t * dy
            d = math.hypot(x0 - projx, y0 - projy)
            curv[i] = d

        return curv

    def _resample_polyline_weighted(self, pts, n, alpha=2.5):
        """
        Resample polyline to n points, with more points in high-curvature
        regions and fewer in straight segments.

        alpha controls how strongly curvature affects density.
        """
        if not pts:
            return []
        if n <= 1:
            mid_idx = len(pts) // 2
            return [pts[mid_idx]]

        n_pts = len(pts)
        if n_pts == 1:
            return [pts[0]] * n

        curv = self._compute_curvature_list(pts)

        # segment lengths
        seg_len = []
        for i in range(n_pts - 1):
            x1, y1 = pts[i]
            x2, y2 = pts[i + 1]
            seg_len.append(math.hypot(x2 - x1, y2 - y1))

        max_curv = max(curv) if curv else 0.0
        if max_curv <= 0.0:
            # no curvature -> fall back to uniform
            return self._resample_polyline(pts, n)

        # weighted cumulative parameter
        cum = [0.0]
        total = 0.0
        tiny = 1e-12
        for i in range(n_pts - 1):
            local_curv = max(curv[i], curv[i + 1])
            factor = 1.0 + alpha * (local_curv / (max_curv + tiny))
            w = seg_len[i] * factor
            total += w
            cum.append(total)

        if total == 0.0:
            return [pts[0]] * n

        resampled = []
        step = total / (n - 1)
        idx = 0

        for k in range(n):
            target = step * k
            if target > total:
                target = total

            while idx < len(cum) - 2 and cum[idx + 1] < target:
                idx += 1

            w0 = cum[idx]
            w1 = cum[idx + 1]
            p0 = pts[idx]
            p1 = pts[idx + 1]

            if w1 == w0:
                t = 0.0
            else:
                t = (target - w0) / (w1 - w0)

            x = p0[0] + (p1[0] - p0[0]) * t
            y = p0[1] + (p1[1] - p0[1]) * t
            resampled.append((x, y))

        return resampled

    def _thin_straight_runs(self, pts, max_points_per_run=6, curv_thresh=1e-6):
        """
        Post-process a polyline:
        - Detect straight runs (very low curvature).
        - In each straight run, keep at most max_points_per_run vertices
          (including endpoints of the run), preserving the line.
        """
        n = len(pts)
        if n <= max_points_per_run or n < 3:
            return pts

        curv = self._compute_curvature_list(pts)
        runs = []

        # Find contiguous ranges where curvature is effectively zero
        i = 1
        while i < n - 1:
            if curv[i] <= curv_thresh:
                start = i
                while i + 1 < n - 1 and curv[i + 1] <= curv_thresh:
                    i += 1
                end = i
                # Extend run to include endpoints around the straight center
                s = max(0, start - 1)
                e = min(n - 1, end + 1)
                runs.append((s, e))
            i += 1

        if not runs:
            return pts

        # Merge overlapping/adjacent runs
        runs.sort()
        merged = []
        for s, e in runs:
            if not merged or s > merged[-1][1]:
                merged.append([s, e])
            else:
                merged[-1][1] = max(merged[-1][1], e)

        keep_mask = [True] * n

        for s, e in merged:
            length = e - s + 1
            if length <= max_points_per_run or length <= 2:
                continue

            # Choose indices in this run to keep: endpoints + evenly spaced interior
            num_keep = max_points_per_run
            indices_to_keep = set()
            for j in range(num_keep):
                t = j / (num_keep - 1)
                idx = int(round(s + t * (e - s)))
                idx = max(s, min(e, idx))
                indices_to_keep.add(idx)

            # Ensure endpoints always kept
            indices_to_keep.add(s)
            indices_to_keep.add(e)

            for idx in range(s, e + 1):
                if idx not in indices_to_keep:
                    keep_mask[idx] = False

        thinned = [p for i, p in enumerate(pts) if keep_mask[i]]
        return thinned

    # ------------------------------------------------------------------ Polyline simplifier (shape-preserving, curve-weighted)

    def simplify_dense_polyline(self):
        """
        Pick densest polyline and initialise simplification.
        Simplification is shape-preserving:
        - Weighted resampling along the original polyline (more points in curves).
        - Straight regions thinned with a strength depending on slider.
        """
        if ezdxf is None:
            messagebox.showerror(
                "Missing dependency",
                "Some libraries are not installed."
            )
            return

        if self.dxf_doc is None:
            messagebox.showinfo("No Offset 1", "Load a Offset 1 file first.")
            return

        msp = self.dxf_doc.modelspace()
        lwps = list(msp.query("LWPOLYLINE"))
        polys = list(msp.query("POLYLINE"))

        candidates = []
        for e in lwps:
            try:
                n = len(e)
                candidates.append((n, e))
            except Exception:
                continue
        for e in polys:
            try:
                n = len(list(e.vertices))
                candidates.append((n, e))
            except Exception:
                continue

        if not candidates:
            messagebox.showinfo(
                "No poly-entities found",
            )
            return

        candidates.sort(reverse=True, key=lambda t: t[0])
        _, entity = candidates[0]

        if entity.dxftype() == "LWPOLYLINE":
            try:
                pts = list(entity.get_points(format="xy"))
            except Exception:
                pts = [(p[0], p[1]) for p in entity]
            closed = bool(entity.closed)
            etype = "LWPOLYLINE"
        else:
            verts = list(entity.vertices)
            pts = [(v.dxf.location[0], v.dxf.location[1]) for v in verts]
            closed = entity.is_closed
            etype = "POLYLINE"

        if not pts:
            messagebox.showinfo("Empty featured file", "Selected poly-entities have no vertices.")
            return

        self.simplify_entity = entity
        self.simplify_original_pts = pts[:]
        self.simplify_original_closed = closed
        self.simplify_entity_type = etype
        self.simplify_base_vertices = len(pts)

        self.simplify_info_var.set(
            f"Base: {self.simplify_base_vertices}, Current: {self.simplify_base_vertices}"
        )

        self._apply_polyline_simplification()
        self.status_var.set(
            "Initialized customization on desired Offset 1. Adjust slider to change detail."
        )

    def _apply_polyline_simplification(self):
        """
        Slider → percentage of points kept.

        Implementation:
        - Compute target_n from slider.
        - Up to 85% reduction, never go below 50 points (if base >= 50).
        - Resample original polyline with curvature weighting (more points in curves).
        - Then thin straight runs with a strength that depends on reduction:
            * very mild thinning at small percentages
            * stronger thinning only at higher reductions
        - Write back into entity.
        - Preserve current zoom/pan.
        """
        if self.simplify_entity is None or not self.simplify_original_pts:
            return

        base = self.simplify_base_vertices
        if base < 2:
            return

        reduction = self.simplify_reduction.get()

        # 0% → original points
        if reduction <= 0:
            simplified = self.simplify_original_pts[:]
        else:
            keep_fraction = max(0.0, 1.0 - reduction / 100.0)
            target_n = int(round(base * keep_fraction))

            # Clamp basic bounds
            target_n = max(2, min(base, target_n))

            # Up to 85% reduction, enforce at least 50 points total
            MIN_POINTS_BEFORE_85 = 50
            if reduction < 85 and base >= MIN_POINTS_BEFORE_85:
                if target_n < MIN_POINTS_BEFORE_85:
                    target_n = MIN_POINTS_BEFORE_85

            # First: curvature-weighted resampling (curves denser)
            simplified = self._resample_polyline_weighted(
                self.simplify_original_pts, target_n, alpha=2.5
            )

            # Second: thin straight runs, but with slider-dependent strength
            if reduction < 5:
                max_run = 1000000   # effectively no thinning at very low %
            elif reduction < 15:
                max_run = 120       # gentle thinning on very long straights
            elif reduction < 30:
                max_run = 60
            elif reduction < 60:
                max_run = 25
            elif reduction < 85:
                max_run = 12
            else:
                max_run = 6         # maximum thinning at the top end

            simplified = self._thin_straight_runs(
                simplified, max_points_per_run=max_run, curv_thresh=1e-6
            )

        after = len(simplified)

        # Write back to DXF entity
        if self.simplify_entity_type == "LWPOLYLINE":
            ent = self.simplify_entity
            ent.set_points(simplified, format="xy")
            ent.closed = bool(self.simplify_original_closed and after > 2)
        else:
            ent = self.simplify_entity
            verts = list(ent.vertices)
            for v in verts:
                v.destroy()
            for x, y in simplified:
                ent.append_vertex((x, y))
            if self.simplify_original_closed and after > 2:
                ent.close(True)
            else:
                ent.close(False)

        self.simplify_info_var.set(f"Base: {base}, Current: {after}")

        # Rebuild preview geometry but DO NOT reset zoom / view
        self.entities.clear()
        self.original_segments.clear()
        self.sampled_points.clear()
        self.loop_points.clear()
        self.loop_segments.clear()
        self.show_points_only = False
        self._load_flattened_entities()
        self.redraw()

        self.status_var.set(
            f"Simplified Offset 1: {base} → {after} pointers (reduction {reduction}%)."
        )

    def _on_simplify_scale_change(self, value):
        if self.simplify_entity is not None and self.simplify_original_pts:
            self._apply_polyline_simplification()

    
    def _save_and_reload_temp_profile(self):
        """Save sampled loop to ./configs/temp/offset_1_temp.dxf and reload it."""
        if ezdxf is None or not self.loop_points:
            return

        temp_dir = Path("./configs/temp")
        temp_dir.mkdir(parents=True, exist_ok=True)
        temp_path = temp_dir / "offset_1_temp.dxf"

        doc = ezdxf.new(dxfversion="R2010")
        msp = doc.modelspace()
        msp.add_lwpolyline(
            self.loop_points,
            format="xy",
            dxfattribs={"closed": True}
        )
        doc.saveas(temp_path)

        # Reload saved DXF
        self.dxf_doc = ezdxf.readfile(temp_path)
        self.dxf_path = temp_path

        # Reset state for simplifier
        self.entities.clear()
        self.original_segments.clear()
        self.sampled_points.clear()
        self.loop_points.clear()
        self.loop_segments.clear()

        self._load_flattened_entities()


    def open_from_json(self, json_path):
        self.json_path = Path(json_path)
        """Load Offset 1 DXF from JSON descriptor."""
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            messagebox.showerror("Error", f"Failed to read JSON file:\n{e}")
            return

        try:
            profile_path = Path(data["files"]["Offset 1 Heavy"])
        except Exception:
            messagebox.showerror(
                "Error",
                "Invalid JSON format. Expected: files -> Offset 1"
            )
            return

        if not profile_path.exists():
            messagebox.showerror(
                "Error",
                f"Profile DXF not found:\n{profile_path}"
            )
            return

        # Reuse existing DXF loading pipeline
        self._load_dxf_from_path(profile_path)


    def _load_dxf_from_path(self, dxf_path):
        """Internal DXF loader without any file dialogs."""
        try:
            self.dxf_doc = ezdxf.readfile(dxf_path)
            self.dxf_path = dxf_path
        except Exception as e:
            messagebox.showerror("Error", f"Failed to load DXF:\n{e}")
            return

        self.entities.clear()
        self.original_segments.clear()
        self.sampled_points.clear()
        self.loop_points.clear()
        self.loop_segments.clear()

        self._load_flattened_entities()

        # Auto sampling + temp pipeline
        if self.entities:
            self.sample_to_points()
            self._save_and_reload_temp_profile()

        self.redraw()

# ------------------------------------------------------------------ View / drawing

    def _compute_view_from_segments(self):
        if not self.original_segments:
            return
        xs, ys = [], []
        for (x1, y1), (x2, y2) in self.original_segments:
            xs.extend([x1, x2])
            ys.extend([y1, y2])
        self._compute_view_bounds(xs, ys)
        self.manual_view_rect = (min(xs), max(xs), min(ys), max(ys))

    def _compute_view_from_points(self):
        if not self.sampled_points:
            return
        xs = [p[0] for p in self.sampled_points]
        ys = [p[1] for p in self.sampled_points]
        self._compute_view_bounds(xs, ys)
        self.manual_view_rect = (min(xs), max(xs), min(ys), max(ys))

    def _compute_view_bounds(self, xs, ys):
        if not xs or not ys:
            return

        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)

        width = max_x - min_x
        height = max_y - min_y
        if width == 0:
            width = 1
        if height == 0:
            height = 1

        c_w = max(self.canvas.winfo_width(), 1)
        c_h = max(self.canvas.winfo_height(), 1)

        scale_x = (c_w - 2 * self.view_padding) / width
        scale_y = (c_h - 2 * self.view_padding) / height
        self.scale = min(scale_x, scale_y) * 0.95

        self.offset_x = min_x
        self.offset_y = min_y

    def _world_to_screen(self, x, y):
        c_w = self.canvas.winfo_width()
        c_h = self.canvas.winfo_height()

        sx = (x - self.offset_x) * self.scale + self.view_padding
        sy = (y - self.offset_y) * self.scale + self.view_padding
        sy = c_h - sy
        return sx, sy

    def _screen_to_world(self, sx, sy):
        c_h = self.canvas.winfo_height()
        if self.scale == 0:
            return self.offset_x, self.offset_y
        x = (sx - self.view_padding) / self.scale + self.offset_x
        y_canvas = c_h - sy
        y = (y_canvas - self.view_padding) / self.scale + self.offset_y
        return x, y

    def redraw(self):
        if self.auto_fit:
            if self.show_points_only and self.sampled_points:
                self._compute_view_from_points()
            elif self.original_segments:
                self._compute_view_from_segments()
            elif self.sampled_points:
                self._compute_view_from_points()

        self.canvas.delete("all")

        if self.show_points_only and self.sampled_points:
            r = 2
            for (x, y) in self.sampled_points:
                sx, sy = self._world_to_screen(x, y)
                self.canvas.create_oval(
                    sx - r, sy - r, sx + r, sy + r,
                    outline="black", fill="black"
                )
            if self.loop_segments:
                for (x1, y1), (x2, y2) in self.loop_segments:
                    sx1, sy1 = self._world_to_screen(x1, y1)
                    sx2, sy2 = self._world_to_screen(x2, y2)
                    self.canvas.create_line(sx1, sy1, sx2, sy2, width=1)
        elif self.original_segments:
            for (x1, y1), (x2, y2) in self.original_segments:
                sx1, sy1 = self._world_to_screen(x1, y1)
                sx2, sy2 = self._world_to_screen(x2, y2)
                self.canvas.create_line(sx1, sy1, sx2, sy2, width=1)
        else:
            c_w = self.canvas.winfo_width()
            c_h = self.canvas.winfo_height()
            self.canvas.create_text(
                c_w / 2,
                c_h / 2,
                text="Open the Offset 1 file first.",
                font=("MS Sans Serif", 9),
                fill="#808080"
            )

        # Overlay: show simplified polyline vertices
        if self.show_simplify_vertices_var.get() and self.simplify_entity is not None:
            try:
                if self.simplify_entity_type == "LWPOLYLINE":
                    pts = list(self.simplify_entity.get_points(format="xy"))
                elif self.simplify_entity_type == "POLYLINE":
                    pts = [(v.dxf.location[0], v.dxf.location[1])
                           for v in self.simplify_entity.vertices]
                else:
                    pts = []
            except Exception:
                pts = []

            r = 2
            for x, y in pts:
                sx, sy = self._world_to_screen(x, y)
                self.canvas.create_oval(
                    sx - r, sy - r, sx + r, sy + r,
                    outline="red", fill="red"
                )

    # ------------------------------------------------------------------ Fit view / zoom / toggle

    def fit_view(self):
        self.auto_fit = True
        self.manual_view_rect = None
        self.status_var.set("View fit to extents.")
        self.redraw()

    def _on_canvas_press(self, event):
        self.drag_start = (event.x, event.y)
        if self.zoom_rect_id is not None:
            self.canvas.delete(self.zoom_rect_id)
            self.zoom_rect_id = None
        self.zoom_rect_id = self.canvas.create_rectangle(
            event.x, event.y, event.x, event.y,
            outline="red", dash=(2, 2)
        )

    def _on_canvas_drag(self, event):
        if self.drag_start is None or self.zoom_rect_id is None:
            return
        x0, y0 = self.drag_start
        x1, y1 = event.x, event.y
        self.canvas.coords(self.zoom_rect_id, x0, y0, x1, y1)

    def _on_canvas_release(self, event):
        if self.drag_start is None or self.zoom_rect_id is None:
            return

        x0, y0 = self.drag_start
        x1, y1 = event.x, event.y

        sx0, sx1 = sorted([x0, x1])
        sy0, sy1 = sorted([y0, y1])

        if abs(sx1 - sx0) < 5 or abs(sy1 - sy0) < 5:
            self.canvas.delete(self.zoom_rect_id)
            self.zoom_rect_id = None
            self.drag_start = None
            return

        wx0, wy0 = self._screen_to_world(sx0, sy1)
        wx1, wy1 = self._screen_to_world(sx1, sy0)

        min_x, max_x = sorted([wx0, wx1])
        min_y, max_y = sorted([wy0, wy1])

        self._compute_view_bounds([min_x, max_x], [min_y, max_y])
        self.manual_view_rect = (min_x, max_x, min_y, max_y)
        self.auto_fit = False
        self.status_var.set("Zoomed to selection.")
        self.redraw()

        self.canvas.delete(self.zoom_rect_id)
        self.zoom_rect_id = None
        self.drag_start = None

    def save_polyline_dxf(self):
        """Save the loop polyline (from sampled points) as a DXF."""
        if ezdxf is None:
            messagebox.showerror(
                "Missing dependency",
                "The required libraries are not installed."
            )
            return

        if not self.loop_points:
            messagebox.showinfo(
                "No loop available",
                "No loop has been built."
            )
            return

        # ------------------------------------------------------------------
        # NEW: confirmation dialog BEFORE file naming
        # ------------------------------------------------------------------
        confirm = messagebox.askyesno(
            "Confirm Save",
            "Do you really want to save the loop polyline as a DXF file?"
        )
        if not confirm:
            self.status_var.set("Save cancelled.")
            return
        # ------------------------------------------------------------------

        save_path = filedialog.asksaveasfilename(
            title="Save Polyline DXF",
            defaultextension=".dxf",
            filetypes=[("DXF files", "*.dxf"), ("All files", "*.*")]
        )
        if not save_path:
            return

        try:
            doc = ezdxf.new(dxfversion="R2010")
            msp = doc.modelspace()
            msp.add_lwpolyline(
                self.loop_points,
                format="xy",
                dxfattribs={"closed": True}
            )
            doc.saveas(save_path)
            self.status_var.set(f"Saved polyline DXF: {Path(save_path).name}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save polyline DXF:\n{e}")

        """Save the loop polyline (from sampled points) as a DXF."""
        if ezdxf is None:
            messagebox.showerror(
                "Missing dependency",
                "The required libraries are not installed."
            )
            return

        if not self.loop_points:
            messagebox.showinfo(
                "No loop available",
                "No loop polyline has been built."
            )
            return

        save_path = filedialog.asksaveasfilename(
            title="Save Polyline DXF",
            defaultextension=".dxf",
            filetypes=[("DXF files", "*.dxf"), ("All files", "*.*")]
        )
        if not save_path:
            return

        # ------------------------------------------------------------------
        # NEW: confirmation dialog
        # ------------------------------------------------------------------
        confirm = messagebox.askyesno(
            "Confirm Save",
            "Do you really want to save the loop?\n\n"
            f"File:\n{Path(save_path).name}"
        )
        if not confirm:
            self.status_var.set("Save cancelled.")
            return
        # ------------------------------------------------------------------

        try:
            doc = ezdxf.new(dxfversion="R2010")
            msp = doc.modelspace()
            msp.add_lwpolyline(
                self.loop_points,
                format="xy",
                dxfattribs={"closed": True}
            )
            doc.saveas(save_path)
            self.status_var.set(f"Saved polyline DXF: {Path(save_path).name}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save polyline DXF:\n{e}")



    def save_points_dxf(self):
        """Save sampled points as POINT entities."""
        if ezdxf is None:
            messagebox.showerror(
                "Missing dependency",
                "The requested libraries are not installed."
            )
            return

        if not self.sampled_points:
            messagebox.showinfo(
                "No points",
                "No sampled points available. Convert entities to points first."
            )
            return

        save_path = filedialog.asksaveasfilename(
            title="Save Points DXF",
            defaultextension=".dxf",
            filetypes=[("DXF files", "*.dxf"), ("All files", "*.*")]
        )
        if not save_path:
            return

        try:
            doc = ezdxf.new(dxfversion="R2010")
            msp = doc.modelspace()
            for x, y in self.sampled_points:
                msp.add_point((x, y))
            doc.saveas(save_path)
            self.status_var.set(f"Saved points DXF: {Path(save_path).name}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save points DXF:\n{e}")

    def save_simplified_polyline_dxf(self):
        """
        Save the CURRENT simplified polyline (the densest one you simplified)
        as a new DXF with a single LWPOLYLINE.
        """
        if ezdxf is None:
            messagebox.showerror(
                "Missing dependency",
                "The required libraries are not installed on this system"
            )
            return

        if self.simplify_entity is None:
            messagebox.showinfo(
                "No Offset 1 has been customized yet."
            )
            return

        try:
            if self.simplify_entity_type == "LWPOLYLINE":
                pts = list(self.simplify_entity.get_points(format="xy"))
                closed = bool(self.simplify_entity.closed)
            elif self.simplify_entity_type == "POLYLINE":
                pts = [(v.dxf.location[0], v.dxf.location[1])
                       for v in self.simplify_entity.vertices]
                closed = self.simplify_entity.is_closed
            else:
                pts = []
                closed = False
        except Exception:
            pts = []
            closed = False

        if not pts:
            messagebox.showinfo(
                "Empty Offset 1 entities",
                "The current Offset 1 has no pointers."
            )
            return

        save_path = filedialog.asksaveasfilename(
            title="Save Offset 1",
            defaultextension=".dxf",
            filetypes=[("DXF files", "*.dxf"), ("All files", "*.*")]
        )
        if not save_path:
            return

        try:
            doc = ezdxf.new(dxfversion="R2010")
            msp = doc.modelspace()
            msp.add_lwpolyline(pts, format="xy", dxfattribs={"closed": bool(closed)})
            doc.saveas(save_path)
            self.status_var.set(f"Saved Offset 1: {Path(save_path).name}")
        except Exception as e:
            messagebox.showerror("Error", f"Failed to save Offset 1:\n{e}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


    def _finalise_profile_detail_confirmed(self):
        """Save the CURRENT accelerated Offset 1 (latest simplification)."""

        if not messagebox.askyesno(
            "Confirm Save",
            "Do you really want to save the final simplified Offset 1?"
        ):
            return

        if self.simplify_entity is None:
            messagebox.showerror("Error", "No simplified Offset 1 available.")
            return

        if not hasattr(self, "json_path"):
            messagebox.showerror("Error", "JSON path not available.")
            return

        json_dir = Path(self.json_path).parent
        out_dir = json_dir / "offsets" / "offset-1"
        out_dir.mkdir(parents=True, exist_ok=True)

        # Resolve original profile name from JSON
        try:
            with open(self.json_path, "r", encoding="utf-8") as jf:
                data = json.load(jf)
            profile_path = data.get("files", {}).get("Offset 1 Heavy")
            if not profile_path:
                raise ValueError("Offset 1 entry missing in JSON")
            stem = Path(profile_path).stem
        except Exception as e:
            messagebox.showerror("Error", f"Cannot determine Offset 1 name: {e}")
            return

        out_path = out_dir / f"{stem}_offset-1.dxf"

        # --- extract CURRENT simplified polyline from entity ---
        try:
            if self.simplify_entity_type == "LWPOLYLINE":
                pts = list(self.simplify_entity.get_points(format="xy"))
                closed = bool(self.simplify_entity.closed)
            else:
                verts = list(self.simplify_entity.vertices)
                pts = [(v.dxf.location[0], v.dxf.location[1]) for v in verts]
                closed = self.simplify_entity.is_closed
        except Exception as e:
            messagebox.showerror("Error", f"Failed to read simplified Offset 1: {e}")
            return

        if not pts:
            messagebox.showerror("Error", "No Offset 1 data to save.")
            return

        try:
            if out_path.exists():
                out_path.unlink()

            doc = ezdxf.new(dxfversion="R2010")
            msp = doc.modelspace()
            msp.add_lwpolyline(pts, format="xy", dxfattribs={"closed": closed})
            doc.saveas(str(out_path))

        except Exception as e:
            messagebox.showerror("Error", f"Failed to save DXF: {e}")
            return

        # Update JSON with POLN path
        try:
            with open(self.json_path, "r", encoding="utf-8") as jf:
                json_data = json.load(jf)

            files_section = json_data.setdefault("files", {})
            files_section["Offset 1"] = str(out_path)

            with open(self.json_path, "w", encoding="utf-8") as jf:
                json.dump(json_data, jf, indent=4)

        except Exception as e:
            messagebox.showwarning(
                "Warning",
                f"Offset 1 saved, but JSON could not be updated: {e}"
            )

        messagebox.showinfo(
            "Saved",
            f"Final Offset 1 saved successfully: {out_path}"
        )



    def _save_current_path_guard(self):
        """Save the current Offset 3 path without exiting."""
        if self.simplify_entity is None:
            messagebox.showinfo("Nothing to save", "No current path available.")
            return
        self._finalise_profile_detail_confirmed()

    def save_current_path_and_exit(self):
        """Exit to main menu with save confirmation."""
        result = messagebox.askyesnocancel(
            "Save and Exit",
            "Do you really want to save and exit?"
        )

        if result is None:
            return

        if result is True:
            self._finalise_profile_detail_confirmed()
            self.exit_to_main_menu()
            return

        second = messagebox.askquestion(
            "Confirm Exit",
            "Exit without saving?",
            icon="warning"
        )

        if second == "yes":
            self.exit_to_main_menu()
        else:
            self._finalise_profile_detail_confirmed()
            self.exit_to_main_menu()



    def exit_to_main_menu(self):
        try:
            import subprocess, sys
            launcher = os.path.join(BASE_DIR, "main.py")
            if os.path.isfile(launcher):
                subprocess.Popen([sys.executable, launcher])
        finally:
            self.after(2000, self.destroy)


def main():
    app = DXFPointSamplerApp()
    app.after(300, lambda: load_from_current_json(app))  # load AFTER window shows
    app.withdraw()


    # --- BLUE STARTUP BACKGROUND ---
    startup_bg = tk.Toplevel(app)
    startup_bg.overrideredirect(True)
    sw = startup_bg.winfo_screenwidth()
    sh = startup_bg.winfo_screenheight()
    startup_bg.geometry(f"{sw}x{sh}+0+0")
    startup_bg.configure(bg='blue')
    startup_bg.lift()
    startup_bg.update()

    splash = SplashScreen(app)

    def close_splash():
        splash.destroy()
        if 'startup_bg' in locals():
            startup_bg.destroy()
        app.deiconify()


    app.after(100, close_splash)
    app.mainloop()


if __name__ == "__main__":
    main()
