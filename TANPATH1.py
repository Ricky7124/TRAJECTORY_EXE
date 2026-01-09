import math
import tkinter as tk
from tkinter import filedialog, ttk, messagebox
import ezdxf
import json
import os

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CURRENT_JSON = os.path.join(BASE_DIR, "configs", "config", "current.json")

from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib.lines import Line2D


# ===================== DXF PART =====================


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
        else:
            json_path = project_path

        # 🔴 NEW: priority Roller 1 / Offset 1
        if app._resolve_Roller2_offset3_from_json(json_path):
            return

        # 🔵 FALLBACK: existing logic untouched
        app._last_loaded_json_path = json_path
        app._browse_from_json_path(json_path)

    except Exception as e:
        print("[TANPATH] Autoload failed:", e)


class DXFPart:
    def __init__(self, entities, resolution=32):
        self.entities = entities          # original DXF entities (for reference)
        self.tx = 0.0
        self.ty = 0.0
        self.angle_deg = 0.0
        self.artists = []                 # Matplotlib Line2D objects
        self.local_segments = []          # precomputed segments in local coordinates
        self.resolution = resolution      # curve segment count

        # feature / pick points (local coords)
        self.feature_points_local = []

        # cache for world-space segments
        self._cached_world_segments = None
        self._cache_tx = None
        self._cache_ty = None
        self._cache_angle_deg = None

        # trace data
        self.trace_point_local = None     # (x, y) in local coords
        self.trace_path = []              # list of (x, y) world coords
        self.trace_artist = None          # Line2D for trace path

        # hard limit points (local coords) for this part
        self.limit1_local = None
        self.limit2_local = None
        self.limit1_artist = None
        self.limit2_artist = None

        # line/path between limits to show usable segment
        self.limit_segment_artist = None

        self._build_local_segments()

    def _rotate(self, x, y, a):
        c = math.cos(a)
        s = math.sin(a)
        return x * c - y * s, x * s + y * c

    def world_point(self, x, y):
        rx, ry = self._rotate(x, y, math.radians(self.angle_deg))
        return rx + self.tx, ry + self.ty

    def rebuild_segments(self, resolution):
        """Rebuild local segments with a new resolution."""
        self.resolution = max(4, int(resolution))
        self._build_local_segments()

    def feature_points_world(self):
        """Return feature points in world coordinates."""
        return [self.world_point(x, y) for (x, y) in self.feature_points_local]

    # ---- core per-entity segment builder (local coords) ----

    def _add_entity_segments_basic(self, e, segs):
        if not hasattr(e, "dxftype") or not hasattr(e, "dxf"):
            return
        t = e.dxftype()
        steps = self.resolution

        # ---------- LINE ----------
        if t == "LINE":
            x1, y1, _ = e.dxf.start
            x2, y2, _ = e.dxf.end
            x1 = float(x1)
            y1 = float(y1)
            x2 = float(x2)
            y2 = float(y2)
            segs.append(((x1, y1), (x2, y2)))
            # feature points: endpoints
            self.feature_points_local.append((x1, y1))
            self.feature_points_local.append((x2, y2))

        # ---------- ARC ----------
        elif t == "ARC":
            c = e.dxf.center
            try:
                cx = float(c.x)
                cy = float(c.y)
            except Exception:
                cx = float(c[0])
                cy = float(c[1])
            r = float(e.dxf.radius)
            sa = math.radians(float(e.dxf.start_angle))
            ea = math.radians(float(e.dxf.end_angle))
            if ea < sa:
                ea += 2 * math.pi
            pts = [
                (
                    cx + r * math.cos(sa + (ea - sa) * i / steps),
                    cy + r * math.sin(sa + (ea - sa) * i / steps),
                )
                for i in range(steps + 1)
            ]
            for i in range(len(pts) - 1):
                segs.append((pts[i], pts[i + 1]))
            # feature point: arc center
            self.feature_points_local.append((cx, cy))

        # ---------- CIRCLE ----------
        elif t == "CIRCLE":
            c = e.dxf.center
            try:
                cx = float(c.x)
                cy = float(c.y)
            except Exception:
                cx = float(c[0])
                cy = float(c[1])
            r = float(e.dxf.radius)
            pts = [
                (
                    cx + r * math.cos(2.0 * math.pi * i / steps),
                    cy + r * math.sin(2.0 * math.pi * i / steps),
                )
                for i in range(steps + 1)
            ]
            for i in range(len(pts) - 1):
                segs.append((pts[i], pts[i + 1]))
            # feature point: circle center
            self.feature_points_local.append((cx, cy))

        # ---------- ELLIPSE ----------
        elif t == "ELLIPSE":
            try:
                tool = e.construction_tool()
                pts = list(tool.approximate(steps))
                pts = [(float(p[0]), float(p[1])) for p in pts]
            except Exception as ex_ell:
                print("Ellipse tool error:", ex_ell)
                c = e.dxf.center
                try:
                    cx = float(c.x)
                    cy = float(c.y)
                except Exception:
                    cx = float(c[0])
                    cy = float(c[1])
                major = e.dxf.major_axis
                mx, my = float(major[0]), float(major[1])
                ratio = float(e.dxf.ratio)
                sa = float(e.dxf.start_param)
                ea = float(e.dxf.end_param)
                if ea < sa:
                    ea += 2 * math.pi

                maj_len = math.hypot(mx, my)
                pts = []
                if maj_len >= 1e-9:
                    ux = mx / maj_len
                    uy = my / maj_len
                    a = maj_len
                    b = maj_len * ratio
                    for i in range(steps + 1):
                        tpar = sa + (ea - sa) * i / steps
                        ex = a * math.cos(tpar)
                        ey = b * math.sin(tpar)
                        x = cx + ex * ux - ey * uy
                        y = cy + ex * uy + ey * ux
                        pts.append((x, y))

            for i in range(len(pts) - 1):
                segs.append((pts[i], pts[i + 1]))
            # feature point: ellipse center
            c = e.dxf.center
            try:
                cx = float(c.x)
                cy = float(c.y)
            except Exception:
                cx = float(c[0])
                cy = float(c[1])
            self.feature_points_local.append((cx, cy))

        # ---------- SPLINE ----------
        elif t == "SPLINE":
            pts = []
            # Use construction_tool when possible, with higher sampling
            spline_steps = max(self.resolution * 4, 32)
            try:
                tool = e.construction_tool()
                pts = list(tool.approximate(spline_steps))
            except Exception:
                try:
                    pts = e.approximate(spline_steps)
                except Exception as ex_spl:
                    print("Spline error:", ex_spl)
                    pts = []

            pts = [(float(p[0]), float(p[1])) for p in pts]
            for i in range(len(pts) - 1):
                segs.append((pts[i], pts[i + 1]))
            # (optionally, could add endpoints as feature points)

        # ---------- LWPOLYLINE / POLYLINE fallback (no virtual_entities) ----------
        elif t in ("LWPOLYLINE", "POLYLINE"):
            pts = []
            if t == "LWPOLYLINE":
                try:
                    for p in e.get_points():
                        x = float(p[0])
                        y = float(p[1])
                        pts.append((x, y))
                except Exception:
                    for v in e:
                        if hasattr(v, "dxf") and hasattr(v.dxf, "x"):
                            x = float(v.dxf.x)
                            y = float(v.dxf.y)
                        else:
                            x = float(v[0])
                            y = float(v[1])
                        pts.append((x, y))
                closed = bool(e.closed)
            else:  # POLYLINE
                for v in e.vertices:
                    if hasattr(v, "dxf") and hasattr(v.dxf, "location"):
                        x, y, _ = v.dxf.location
                    else:
                        x = float(v[0])
                        y = float(v[1])
                    pts.append((x, y))
                closed = e.is_closed

            # feature points: vertices
            for (vx, vy) in pts:
                self.feature_points_local.append((vx, vy))

            n = len(pts)
            if n >= 2:
                count = n if closed else (n - 1)
                for i in range(count):
                    p1 = pts[i]
                    p2 = pts[(i + 1) % n]
                    segs.append((p1, p2))

    def _build_local_segments(self):
        """
        Build all segments ONCE in local coordinates.
        LWPOLYLINE and POLYLINE are expanded using virtual_entities()
        so bulge arcs become proper ARCs that stay attached.
        """
        segs = []
        self.local_segments = []
        self.feature_points_local = []

        for e in self.entities:
            if not hasattr(e, "dxftype") or not hasattr(e, "dxf"):
                continue
            try:
                t = e.dxftype()

                # Use virtual_entities for polyline-like objects to get real ARC entities
                if t in ("LWPOLYLINE", "POLYLINE"):
                    try:
                        for ve in e.virtual_entities():
                            self._add_entity_segments_basic(ve, segs)
                        continue  # done with this polyline
                    except Exception as exv:
                        print(f"virtual_entities error for {t}: {exv}")
                        # fall through to basic handling (straight segments)

                # normal entities
                self._add_entity_segments_basic(e, segs)

            except Exception as ex:
                try:
                    name = e.dxftype()
                except Exception:
                    name = "?"
                print(f"Entity error for {name}: {ex}")

        self.local_segments = segs

        # any change to local geometry invalidates world-segment cache
        self._cached_world_segments = None
        self._cache_tx = None
        self._cache_ty = None
        self._cache_angle_deg = None

    def segments(self):
        """
        Transform precomputed local segments into WORLD space.
        Cached per (tx, ty, angle_deg) to avoid recomputing on every call.
        """
        if (
            self._cached_world_segments is not None
            and self._cache_tx == self.tx
            and self._cache_ty == self.ty
            and self._cache_angle_deg == self.angle_deg
        ):
            return self._cached_world_segments

        segs = []
        for (p1, p2) in self.local_segments:
            x1, y1 = self.world_point(*p1)
            x2, y2 = self.world_point(*p2)
            segs.append(((x1, y1), (x2, y2)))

        self._cached_world_segments = segs
        self._cache_tx = self.tx
        self._cache_ty = self.ty
        self._cache_angle_deg = self.angle_deg

        return segs

    def bounds(self):
        segs = self.segments()
        if not segs:
            return None
        xs = [p[0] for s in segs for p in s]
        ys = [p[1] for s in segs for p in s]
        return min(xs), min(ys), max(xs), max(ys)


# ===================== COLLISION HELPERS =====================

def seg_intersect(p1, p2, p3, p4):
    def orient(a, b, c):
        return ((b[0] - a[0]) * (c[1] - a[1])
                - (b[1] - a[1]) * (c[0] - a[0]))

    def on_seg(a, b, c):
        return (min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and
                min(a[1], b[1]) <= c[1] <= max(a[1], b[1]))

    o1 = orient(p1, p2, p3)
    o2 = orient(p1, p2, p4)
    o3 = orient(p3, p4, p1)
    o4 = orient(p3, p4, p2)

    if o1 * o2 < 0 and o3 * o4 < 0:
        return True

    if o1 == 0 and on_seg(p1, p2, p3):
        return True
    if o2 == 0 and on_seg(p1, p2, p4):
        return True
    if o3 == 0 and on_seg(p3, p4, p1):
        return True
    if o4 == 0 and on_seg(p3, p4, p2):
        return True
    return False


def parts_touch(a, b):
    if not a or not b:
        return False
    ba = a.bounds()
    bb = b.bounds()
    if not ba or not bb:
        return False
    # quick bbox reject
    if ba[2] < bb[0] or bb[2] < ba[0] or ba[3] < bb[1] or bb[3] < ba[1]:
        return False

    segs_a = a.segments()
    segs_b = b.segments()

    for s1 in segs_a:
        for s2 in segs_b:
            if seg_intersect(s1[0], s1[1], s2[0], s2[1]):
                return True
    return False


# ---------- Contact normal & gap from closest segments ----------

def closest_points_on_segment(p, q, r):
    px, py = p
    qx, qy = q
    rx, ry = r
    vx, vy = qx - px, qy - py
    v2 = vx * vx + vy * vy
    if v2 < 1e-12:
        return p
    t = ((rx - px) * vx + (ry - py) * vy) / v2
    if t < 0.0:
        t = 0.0
    elif t > 1.0:
        t = 1.0
    return (px + t * vx, py + t * vy)


def closest_points_seg_seg(p1, p2, q1, q2):
    candidates = []
    cp = closest_points_on_segment(q1, q2, p1)
    candidates.append((p1, cp))
    cp = closest_points_on_segment(q1, q2, p2)
    candidates.append((p2, cp))
    cq = closest_points_on_segment(p1, p2, q1)
    candidates.append((cq, q1))
    cq = closest_points_on_segment(p1, p2, q2)
    candidates.append((cq, q2))

    best = None
    best_d2 = float("inf")
    for a, b in candidates:
        dx = a[0] - b[0]
        dy = a[1] - b[1]
        d2 = dx * dx + dy * dy
        if d2 < best_d2:
            best_d2 = d2
            best = (a, b)
    return best, best_d2


def contact_normal(a, b, fallback_dir):
    """
    Compute normal from b→a using closest segment pair.
    Returns (nx, ny, gap) where gap is the closest distance between profiles.
    """
    segs_a = a.segments()
    segs_b = b.segments()

    best_d2 = float("inf")
    best_vec = None

    for s1 in segs_a:
        for s2 in segs_b:
            (pa, pb), d2 = closest_points_seg_seg(s1[0], s1[1], s2[0], s2[1])
            if d2 < best_d2:
                best_d2 = d2
                best_vec = (pa[0] - pb[0], pa[1] - pb[1])

    if best_vec is None:
        fx, fy = fallback_dir
        nmag = math.hypot(fx, fy)
        if nmag < 1e-12:
            return (1.0, 0.0, 0.0)
        return (fx / nmag, fy / nmag, 0.0)

    gap = math.sqrt(best_d2)
    if gap < 1e-12:
        gap = 0.0
        fx, fy = best_vec
        nmag = math.hypot(fx, fy)
        if nmag < 1e-12:
            fx, fy = fallback_dir
            nmag = math.hypot(fx, fy)
            if nmag < 1e-12:
                return (1.0, 0.0, 0.0)
        return (fx / nmag, fy / nmag, gap)

    nx = best_vec[0] / gap
    ny = best_vec[1] / gap
    return (nx, ny, gap)


def contact_point_on_other(a, b):
    """
    Return closest point on 'b' to 'a' (world coords) and the distance.
    """
    segs_a = a.segments()
    segs_b = b.segments()

    best_d2 = float("inf")
    best_pb = None

    for s1 in segs_a:
        for s2 in segs_b:
            (pa, pb), d2 = closest_points_seg_seg(s1[0], s1[1], s2[0], s2[1])
            if d2 < best_d2:
                best_d2 = d2
                best_pb = pb

    if best_pb is None:
        return None
    return best_pb, math.sqrt(best_d2)


# ===================== GUI APP =====================

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Roller Tracing Tool")

        # --- Early 2000s / classic Windows look ---
        self.ui_bg = "#C0C0C0"          # main background
        self.ui_panel_bg = "#D4D0C8"    # panel background (Win2k/XP-ish)
        self.ui_button_bg = "#E0E0E0"   # button background
        self.ui_font = ("MS Sans Serif", 8)
        self.configure(bg=self.ui_bg)

        # --- Borderless fullscreen ---
        # --- Borderless fullscreen (Windows-safe) ---
        self.overrideredirect(True)

        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        self.geometry(f"{screen_w}x{screen_h}+0+0")

        self.focus_force()


        self.part1 = None
        self.part2 = None
        self.active_var = tk.IntVar(value=1)  # locked: Roller always active

        # dragging part (mouse)
        self.dragging = False
        self.drag_start_world = None
        self.drag_start_tx_ty = None

        # panning with middle mouse
        self.panning = False
        self.pan_start_data = None
        self.pan_start_xlim = None
        self.pan_start_ylim = None

        # snap state
        self.snap_enabled = tk.BooleanVar(value=False)
        self.snapped = False

        # keyboard movement state
        self.key_states = {"w": False, "a": False, "s": False, "d": False}
        self.key_move_job = None

        # trace / limit picking state
        self.pick_trace_mode = False
        self.pick_limit1_mode = False
        self.pick_limit2_mode = False

        self.hover_artist = None   # highlighted point marker

        # detail / resolution control for active part
        self.detail_var = tk.StringVar(value="LOW")

        # indicator lights
        self.trace_set_var = tk.BooleanVar(value=False)
        self.limit1_set_var = tk.BooleanVar(value=False)
        self.limit2_set_var = tk.BooleanVar(value=False)

        # allowed region mode for hard limits: "Between" or "Outside"
        self.limit_mode_var = tk.StringVar(value="Between")

        # avoid spamming warnings when hitting hard limits
        self.limit_warning_shown = False

        # cache for smoothed contact normals (per part pair)
        self.normal_cache = {}

        # active tracking of contact point
        self.track_contact = tk.BooleanVar(value=False)
        self.track_window_half = 20.0  # mm half-window around contact

        # ---------- Undo / Redo ----------
        self.undo_stack = []
        self.redo_stack = []
        self._wasd_snapshot_taken = False

        self._build_ui()

        # collect all UI controls for enable/disable logic
        self._all_controls = []
        for child in self.winfo_children():
            self._collect_controls(child)

        self._setup_mpl()
        self._bind_events()

        # Wire detail_var changes to on_detail_change (fixes Low/Med/High)
        self.detail_var.trace_add("write", self._detail_trace)

        # bind key press/release for WASD
        self.bind("<KeyPress>", self.on_key_press)
        self.bind("<KeyRelease>", self.on_key_release)
        self.protocol("WM_DELETE_WINDOW", self.exit_to_main_menu)
        self.after(200, lambda: autoload_from_current_json(self))


    # ---------- UI ----------

    def _classic_button(self, master, **kwargs):
        kw = dict(
            bg=self.ui_button_bg,
            fg="black",
            relief=tk.RAISED,
            bd=2,
            font=self.ui_font,
            activebackground="#F0F0F0",
            activeforeground="black",
        )
        kw.update(kwargs)
        return tk.Button(master, **kw)

    def _classic_label(self, master, **kwargs):
        kw = dict(
            bg=self.ui_panel_bg,
            fg="black",
            font=self.ui_font,
        )
        kw.update(kwargs)
        return tk.Label(master, **kw)

    def _classic_checkbutton(self, master, **kwargs):
        kw = dict(
            bg=self.ui_panel_bg,
            fg="black",
            font=self.ui_font,
            activebackground=self.ui_panel_bg,
            activeforeground="black",
            selectcolor=self.ui_panel_bg,
        )
        kw.update(kwargs)
        return tk.Checkbutton(master, **kw)

    def _classic_radiobutton(self, master, **kwargs):
        kw = dict(
            bg=self.ui_panel_bg,
            fg="black",
            font=self.ui_font,
            activebackground=self.ui_panel_bg,
            activeforeground="black",
            selectcolor=self.ui_panel_bg,
        )
        kw.update(kwargs)
        return tk.Radiobutton(master, **kw)

    def _classic_scale(self, master, **kwargs):
        kw = dict(
            bg=self.ui_panel_bg,
            fg="black",
            troughcolor="#808080",
            highlightthickness=0,
            font=self.ui_font,
        )
        kw.update(kwargs)
        return tk.Scale(master, **kw)

    def _classic_optionmenu(self, master, variable, default, *values, **kwargs):
        om = tk.OptionMenu(master, variable, default, *values)
        om.config(
            bg=self.ui_button_bg,
            fg="black",
            activebackground="#F0F0F0",
            activeforeground="black",
            relief=tk.RAISED,
            bd=2,
            font=self.ui_font,
            highlightthickness=0,
        )
        m = om["menu"]
        m.config(
            bg=self.ui_button_bg,
            fg="black",
            activebackground="#0A246A",
            activeforeground="white",
            tearoff=0,
            font=self.ui_font,
        )
        for k, v in kwargs.items():
            om.config(**{k: v})
        return om

    def _build_ui(self):
        # Container for multiple rows, classic border
        bar = tk.Frame(self, bg=self.ui_bg, bd=2, relief=tk.RIDGE)
        bar.pack(side=tk.TOP, fill=tk.X, pady=2)

        top1 = tk.Frame(bar, bg=self.ui_panel_bg, bd=2, relief=tk.GROOVE)
        top1.pack(side=tk.TOP, fill=tk.X)
        top2 = tk.Frame(bar, bg=self.ui_panel_bg, bd=2, relief=tk.GROOVE)
        top2.pack(side=tk.TOP, fill=tk.X, pady=(1, 0))

        # ===== Row 1: loading, active, rotation, view, snap, detail =====


        self._classic_button(top1, text="Fit All",
                             command=self.view_fit_all).pack(side=tk.LEFT, padx=4)

        self._classic_button(top1, text="Bring Together",
                             command=self.bring_together).pack(side=tk.LEFT, padx=4)

        #self._classic_button(top1, text="Load JSON", command=self.load_json).pack(side=tk.LEFT, padx=4)
        self._classic_button(top1, text="Undo",
                             command=self.undo).pack(side=tk.LEFT, padx=(20, 4))
        self._classic_button(top1, text="Redo",
                             command=self.redo).pack(side=tk.LEFT, padx=4)

        self._classic_checkbutton(
            top1,
            text="Snap Mode",
            variable=self.snap_enabled,
            command=self.on_snap_toggle
        ).pack(side=tk.LEFT, padx=(10, 4))

        # Detail dropdown for active part
        self._classic_label(top1, text="Detail:").pack(side=tk.LEFT, padx=(10, 2))
        detail_menu = self._classic_optionmenu(
            top1, self.detail_var, "Low", "Medium", "High"
        )
        detail_menu.pack(side=tk.LEFT, padx=2)

        # ===== Row 2: trace, limits, region mode, zoom, tracking, WASD speed, hint =====

        self.pick_trace_btn = self._classic_button(
            top2, text="Pick Trace Point", command=self.enable_pick_trace
        )
        self.pick_trace_btn.pack(side=tk.LEFT, padx=4)
        self.pick_trace_btn.config(state=tk.DISABLED)
        self.trace_light = self._classic_label(top2, text="●")
        self.trace_light.config(fg="red")
        self.trace_light.pack(side=tk.LEFT, padx=(0, 8))
        self.clear_path_btn = self._classic_button(
            top2, text="Clear Path", command=self.clear_trace
        )
        self.clear_path_btn.pack(side=tk.LEFT, padx=4)
        self.clear_path_btn.config(state=tk.DISABLED)
        self._classic_button(
            top2, text="Save Current", command=self.finish_path
        ).pack(side=tk.LEFT, padx=4)
        self._classic_button(
            top2, text="Exit to main menu",
            command=self.save_current_path_and_exit
        ).pack(side=tk.LEFT, padx=4)

        self._classic_button(top2, text="Set Limit 1",
                             command=self.enable_pick_limit1).pack(side=tk.LEFT, padx=4)
        self.limit1_light = self._classic_label(top2, text="●")
        self.limit1_light.config(fg="red")
        self.limit1_light.pack(side=tk.LEFT, padx=(0, 4))

        self._classic_button(top2, text="Set Limit 2",
                             command=self.enable_pick_limit2).pack(side=tk.LEFT, padx=4)
        self.limit2_light = self._classic_label(top2, text="●")
        self.limit2_light.config(fg="red")
        self.limit2_light.pack(side=tk.LEFT, padx=(0, 8))

        self._classic_label(top2, text="Allowed region:").pack(side=tk.LEFT, padx=(4, 2))
        region_menu = self._classic_optionmenu(
            top2, self.limit_mode_var, "Between", "Between", "Outside"
        )
        region_menu.pack(side=tk.LEFT, padx=2)

        self._classic_button(top2, text="Zoom To Contact",
                             command=self.zoom_to_contact).pack(side=tk.LEFT, padx=4)

        # Active tracking checkbox
        self._classic_checkbutton(
            top2,
            text="Track Contact",
            variable=self.track_contact
        ).pack(side=tk.LEFT, padx=(4, 10))

        # WASD tick speed control (ms)
        self._classic_label(top2, text="WASD tick (ms):").pack(side=tk.LEFT, padx=(4, 2))
        self.wasd_tick_scale = self._classic_scale(
            top2,
            from_=5,
            to=150,
            orient=tk.HORIZONTAL,
            showvalue=True,
            length=100
        )
        self.wasd_tick_scale.set(30)  # default 30 ms per tick
        self.wasd_tick_scale.pack(side=tk.LEFT, padx=(0, 6))

        # WASD step (mm) control – makes motion faster/slower
        self._classic_label(top2, text="WASD step (mm):").pack(side=tk.LEFT, padx=(4, 2))
        self.wasd_step_scale = self._classic_scale(
            top2,
            from_=0.5,
            to=5.0,
            resolution=0.1,
            orient=tk.HORIZONTAL,
            showvalue=True,
            length=100
        )
        self.wasd_step_scale.set(2.0)  # faster default step than old 0.5
        self.wasd_step_scale.pack(side=tk.LEFT, padx=(0, 6))

        self._classic_label(
            top2,
            text="WASD: move active | drag: move | mid-drag: pan | wheel: zoom",
        ).pack(side=tk.LEFT, padx=10)

        main = tk.Frame(self, bg=self.ui_bg, bd=2, relief=tk.SUNKEN)
        main.pack(side=tk.TOP, fill=tk.BOTH, expand=True, padx=2, pady=2)
        self.mpl_frame = main

    def _setup_mpl(self):
        fig = Figure(figsize=(10, 8), dpi=100)
        fig.patch.set_facecolor(self.ui_bg)
        self.ax = fig.add_subplot(111)
        self.ax.grid(True)
        self.ax.set_aspect("equal")
        self.ax.set_facecolor("white")
        self.ax.set_xlim(-200, 200)
        self.ax.set_ylim(-200, 200)
        self.ax.set_xlabel("X (mm)")
        self.ax.set_ylabel("Y (mm)")

        self.canvas = FigureCanvasTkAgg(fig, master=self.mpl_frame)
        widget = self.canvas.get_tk_widget()
        widget.configure(bg=self.ui_bg, highlightthickness=0, bd=0)
        widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.fig = fig

    def _bind_events(self):
        self.canvas.mpl_connect("button_press_event", self.on_press)
        self.canvas.mpl_connect("button_release_event", self.on_release)
        self.canvas.mpl_connect("motion_notify_event", self.on_motion)
        self.canvas.mpl_connect("scroll_event", self.on_scroll)

    # ---------- detail trace hook ----------

    def _detail_trace(self, *args):
        # Called whenever detail_var changes
        self.on_detail_change(self.detail_var.get())


    
    def save_current_path_and_exit(self):
        result = messagebox.askyesnocancel(
            "Save and Exit",
            "Do you really want to save and exit?"
        )
        if result is None:
            return

        do_save = result is True
        if result is False:
            do_save = messagebox.askyesno(
                "Confirm Exit",
                "Unsaved progress will be lost.\n\nSave before exiting?",
                icon="warning"
            )

        if do_save:
            self._save_current_path_guard()

        self.exit_to_main_menu()

    
    def _save_current_path_guard(self):
        part = self.active_part()
        if not part or not getattr(part, "trace_path", None):
            messagebox.showerror("Save Error", "No current path to save.")
            return

        # Always use the CURRENT trace path (undo/redo safe)
        points = list(part.trace_path)

        json_path = getattr(self, "_last_loaded_json_path", None)
        if not json_path:
            json_path = filedialog.askopenfilename(
                title="Locate JSON file",
                filetypes=[("JSON files", "*.json")]
            )
            if not json_path:
                messagebox.showerror("Save Error", "No JSON file context found.")
                return
            self._last_loaded_json_path = json_path

        try:
            with open(json_path, "r", encoding="utf-8") as f:
                json_data = json.load(f)
        except Exception as e:
            messagebox.showerror("JSON Error", f"Failed to read JSON:{e}")
            return

        base_dir = os.path.dirname(json_path)
        out_dir = os.path.join(base_dir, "paths", "path-1")
        os.makedirs(out_dir, exist_ok=True)

        try:
            profile_poln = json_data["files"]["Profile POLN"]
            profile_base = os.path.splitext(os.path.basename(profile_poln))[0]
        except Exception:
            messagebox.showerror(
                "JSON Error",
                "JSON does not contain files → Profile POLN",
            )
            return

        out_filename = f"{profile_base}_path-1.dxf"
        out_path = os.path.join(out_dir, out_filename)

        try:
            save_offset_dxf_with_reference(
                out_path,
                points,
                ref_point=None,
            )
        except Exception as e:
            messagebox.showerror("Save Error", f"Failed to save file:{e}")
            return

        json_data.setdefault("files", {})
        json_data["files"]["Path 1"] = os.path.normpath(out_path)

        try:
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(json_data, f, indent=4)
        except Exception as e:
            messagebox.showerror("JSON Error", f"Failed to update JSON:{e}")
            return

        messagebox.showinfo(
            "Path Saved",
            f"Path saved to:{out_path}JSON updated with 'path-1'."
        )


    def finish_path(self):
        """Save current path (replacement for old Finish Path button)."""
        self._save_current_path_guard()
    
# ---------- Undo / Redo helpers ----------

    def _snapshot_state(self):
        """Save current state for undo."""
        part = self.active_part()
        other = self.other_part()
        if not part:
            return
        state = {
            "tx": part.tx,
            "ty": part.ty,
            "trace_point": part.trace_point_local,
            "trace_path": list(part.trace_path),
            "other_tx": other.tx if other else None,
            "other_ty": other.ty if other else None,
        }
        self.undo_stack.append(state)
        self.redo_stack.clear()

    def _restore_state(self, state):
        # preserve current view
        xlim = self.ax.get_xlim()
        ylim = self.ax.get_ylim()

        part = self.active_part()
        other = self.other_part()
        if not part:
            return
        part.tx = state["tx"]
        part.ty = state["ty"]
        part.trace_point_local = state["trace_point"]
        part.trace_path = list(state["trace_path"])
        if other and state["other_tx"] is not None:
            other.tx = state["other_tx"]
            other.ty = state["other_ty"]
        self.draw_full()
        # restore view (avoid jump to origin)
        self.ax.set_xlim(xlim)
        self.ax.set_ylim(ylim)
        self.refresh_lights()

    def undo(self):
        if not self.undo_stack:
            return
        state = self.undo_stack.pop()
        self.redo_stack.append(state)
        self._restore_state(state)

    def redo(self):
        if not self.redo_stack:
            return
        state = self.redo_stack.pop()
        self.undo_stack.append(state)
        self._restore_state(state)
    # ---------- UI enable / disable helpers ----------

    def _resolve_Roller2_offset3_from_json(self, json_path):
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)

            files = data.get("files", {})
            roller = files.get("Roller 1")
            profile = files.get("Offset 1 Heavy")

            if not roller or not profile:
                return False

            base = os.path.dirname(json_path)
            roller = roller if os.path.isabs(roller) else os.path.join(base, roller)
            profile = profile if os.path.isabs(profile) else os.path.join(base, profile)

            self.load_part_from_path(roller, idx=1)
            self.load_part_from_path(profile, idx=2)

            self._last_loaded_json_path = json_path
            return True

        except Exception as e:
            print("[TANPATH] Roller2/Offset3 resolve failed:", e)
            return False



    def _set_controls_state(self, enabled: bool):
        """Enable or disable all interactive controls except trace picking."""
        state = tk.NORMAL if enabled else tk.DISABLED
        for w in self._all_controls:
            try:
                w.config(state=state)
            except Exception:
                pass

    def _collect_controls(self, widget):
        if isinstance(widget, (tk.Button, tk.Scale, tk.Checkbutton, tk.Radiobutton, tk.OptionMenu)):
            self._all_controls.append(widget)
        for c in widget.winfo_children():
            self._collect_controls(c)

    # ---------- Indicator lights ----------

    def refresh_lights(self):
        # Trace light is for active part
        ap = self.active_part()
        self.trace_set_var.set(bool(ap and ap.trace_point_local is not None))
        self.trace_light.config(fg="green" if self.trace_set_var.get() else "red")

        # Limits belong to non-active part
        other = self.other_part()
        if other and other.limit1_local is not None:
            self.limit1_set_var.set(True)
        else:
            self.limit1_set_var.set(False)
        if other and other.limit2_local is not None:
            self.limit2_set_var.set(True)
        else:
            self.limit2_set_var.set(False)

        self.limit1_light.config(fg="green" if self.limit1_set_var.get() else "red")
        self.limit2_light.config(fg="green" if self.limit2_set_var.get() else "red")

    # ---------- Smoothed contact normal cache ----------

    def reset_normals(self):
        """Clear cached normals when geometry / active pair changes."""
        self.normal_cache.clear()

    def get_smoothed_normal(self, part, other, fallback_dir):
        """
        Wrap contact_normal() with temporal smoothing to avoid
        sudden normal flips in tight corners.
        (alpha currently 1.0 -> no smoothing; keep as in your code.)
        """
        nx, ny, gap = contact_normal(part, other, fallback_dir)

        key = (id(part), id(other))
        prev = self.normal_cache.get(key)

        if prev is not None:
            px, py = prev

            # If the new normal is almost opposite direction, flip it
            dot = nx * px + ny * py
            if dot < 0.0:
                nx, ny = -nx, -ny

            # Low-pass filter: blend old and new
            alpha = 1.0  # your original setting
            nx = (1.0 - alpha) * px + alpha * nx
            ny = (1.0 - alpha) * py + alpha * ny
            nmag = math.hypot(nx, ny)
            if nmag > 1e-8:
                nx /= nmag
                ny /= nmag

        # Store for next frame
        self.normal_cache[key] = (nx, ny)
        return nx, ny, gap

    # ---------- Hard limit enforcement ----------

    def check_hard_limits(self, part, other, move_dir):
        """
        Enforce hard sliding limits only when:
        - snap mode is enabled
        - we are currently snapped
        - non-active part has both limit points defined
        """
        if not (self.snap_enabled.get() and self.snapped):
            return True
        if other is None or other.limit1_local is None or other.limit2_local is None:
            return True

        # world coords of limit points on the non-active part
        L1 = other.world_point(*other.limit1_local)
        L2 = other.world_point(*other.limit2_local)

        cp_info = contact_point_on_other(part, other)
        if cp_info is None:
            return True
        (cx, cy), _ = cp_info

        vx = L2[0] - L1[0]
        vy = L2[1] - L1[1]
        denom = vx * vx + vy * vy
        if denom < 1e-9:
            return True

        t = ((cx - L1[0]) * vx + (cy - L1[1]) * vy) / denom
        tol = 0.01  # small tolerance on bounds

        mode = self.limit_mode_var.get()
        if mode == "Between":
            allowed = (-tol <= t <= 1.0 + tol)
        else:  # "Outside"
            allowed = (t < -tol) or (t > 1.0 + tol)

        if not allowed:
            if not self.limit_warning_shown:
                self.limit_warning_shown = True
                messagebox.showwarning(
                    "Hard limit reached",
                    "Hard point reached in Snap Mode.\n"
                    "The roller cannot move further along this curve.\n\n"
                    "Disable Snap Mode to move beyond this limit."
                )
            return False

        # back inside allowed region -> allow and reset warning
        self.limit_warning_shown = False
        return True

    # ---------- Detail change (resolution) ----------

    def on_detail_change(self, value):
        part = self.active_part()
        if not part:
            return

        if value == "Low":
            res = 4
        elif value == "High":
            res = 32
        else:  # Medium
            res = 12

        # Preserve current view while changing detail
        xlim = self.ax.get_xlim()
        ylim = self.ax.get_ylim()

        part.rebuild_segments(resolution=res)
        self.reset_normals()
        self.draw_full()

        # Restore view (avoid snapping back to origin)
        self.ax.set_xlim(xlim)
        self.ax.set_ylim(ylim)

        self.refresh_lights()

    # ---------- Trace helpers ----------

    def record_trace(self, part):
        """Append current trace point (if any) to path."""
        if part is None or part.trace_point_local is None:
            return
        wx, wy = part.world_point(*part.trace_point_local)
        if part.trace_path:
            lx, ly = part.trace_path[-1]
            if math.hypot(wx - lx, wy - ly) < 1e-4:
                return
        part.trace_path.append((wx, wy))
        if hasattr(self, 'clear_path_btn'):
            self.clear_path_btn.config(state=tk.NORMAL)

    def enable_pick_trace(self):
        part = self.active_part()
        if part and part.trace_point_local is not None:
            # First confirmation
            if not messagebox.askyesno(
                "Reset Trace Point",
                "This will cause the trace point to reset.\nDo you want to go ahead with it?"
            ):
                return

            # Second confirmation
            if not messagebox.askyesno(
                "Delete Trace Path",
                "This will delete any paths that you made with the current trace point.\n"
                "The path will be gone forever.\n\n"
                "Should I reset the point?"
            ):
                return

            # Clear existing trace point and path
            part.trace_point_local = None
            part.trace_path = []
        if hasattr(self, 'clear_path_btn'):
            self.clear_path_btn.config(state=tk.DISABLED)
            if part.trace_artist is not None:
                try:
                    part.trace_artist.remove()
                except Exception:
                    pass
                part.trace_artist = None
            self.refresh_lights()
            self.canvas.draw_idle()

        # Enter trace picking mode
        self.pick_trace_mode = True
        self.pick_limit1_mode = False
        self.pick_limit2_mode = False
        self._set_controls_state(False)
        messagebox.showinfo(
            "Trace",
            "Hover near a point on the active part and left-click to set the trace point."
        )

    def clear_trace(self):
        part = self.active_part()
        if not part:
            return
        # Clear only the trace path, keep trace point
        part.trace_path = []
        if part.trace_artist is not None:
            try:
                part.trace_artist.remove()
            except Exception:
                pass
            part.trace_artist = None
        if hasattr(self, 'clear_path_btn'):
            self.clear_path_btn.config(state=tk.DISABLED)
        self.refresh_lights()
        self.canvas.draw_idle()
        self.canvas.draw_idle()

    def export_trace_dxf(self):
        part = self.active_part()
        if not part or len(part.trace_path) < 2:
            messagebox.showwarning("Export", "No trace path to export for the active part.")
            return

        fname = filedialog.asksaveasfilename(
            defaultextension=".dxf",
            filetypes=[("DXF files", "*.dxf")],
            title="Save trace path as DXF"
        )
        if not fname:
            return

        # Use non-active part origin as (0,0) in exported DXF if available
        other = self.other_part()
        if other is not None:
            ox, oy = other.world_point(0.0, 0.0)
        else:
            ox, oy = 0.0, 0.0

        export_path = [(x - ox, y - oy) for (x, y) in part.trace_path]

        try:
            doc = ezdxf.new("R2010")
            msp = doc.modelspace()
            msp.add_lwpolyline(export_path, format="xy")
            doc.saveas(fname)
            messagebox.showinfo("Export", f"Trace path exported to:\n{fname}")
        except Exception as ex:
            messagebox.showerror("Export error", f"Could not export DXF:\n{ex}")

    # ---------- Hard limit picking ----------

    def enable_pick_limit1(self):
        if self.other_part() is None:
            messagebox.showinfo("Hard Limits", "Load both Roller and Curve first.\nLimits are placed on the non-active part.")
            return
        self.pick_limit1_mode = True
        self.pick_limit2_mode = False
        self.pick_trace_mode = False
        messagebox.showinfo("Hard Limit 1", "Hover near a point on the non-active part and left-click to set Limit 1.")

    def enable_pick_limit2(self):
        if self.other_part() is None:
            messagebox.showinfo("Hard Limits", "Load both Roller and Curve first.\nLimits are placed on the non-active part.")
            return
        self.pick_limit2_mode = True
        self.pick_limit1_mode = False
        self.pick_trace_mode = False
        messagebox.showinfo("Hard Limit 2", "Hover near a point on the non-active part and left-click to set Limit 2.")

    # ---------- Hover highlight ----------

    def update_hover_point(self, xw, yw):
        """Hover highlight on ACTIVE part (normal mode)."""
        part = self.active_part()
        if not part:
            # clear hover
            if self.hover_artist is not None:
                self.hover_artist.set_data([], [])
                self.canvas.draw_idle()
            return

        pts = part.feature_points_world()
        if not pts:
            if self.hover_artist is not None:
                self.hover_artist.set_data([], [])
                self.canvas.draw_idle()
            return

        tol = 5.0  # mm tolerance in world units
        tol2 = tol * tol
        best_idx = None
        best_d2 = tol2

        for i, (px, py) in enumerate(pts):
            d2 = (px - xw) ** 2 + (py - yw) ** 2
            if d2 < best_d2:
                best_d2 = d2
                best_idx = i

        if best_idx is None:
            # no highlight
            if self.hover_artist is not None:
                self.hover_artist.set_data([], [])
                self.canvas.draw_idle()
            return

        hx, hy = pts[best_idx]
        if self.hover_artist is None:
            self.hover_artist = Line2D(
                [hx], [hy],
                marker="o",
                markersize=6,
                markeredgecolor="black",
                markerfacecolor="yellow",
                linestyle="None",
                zorder=10,
            )
            self.ax.add_line(self.hover_artist)
        else:
            self.hover_artist.set_data([hx], [hy])

        self.canvas.draw_idle()

    def update_hover_limit_point(self, xw, yw):
        """Hover highlight on NON-active part when picking hard limits."""
        other = self.other_part()
        if not other:
            if self.hover_artist is not None:
                self.hover_artist.set_data([], [])
                self.canvas.draw_idle()
            return

        pts = other.feature_points_world()
        if not pts:
            if self.hover_artist is not None:
                self.hover_artist.set_data([], [])
                self.canvas.draw_idle()
            return

        tol = 5.0
        tol2 = tol * tol
        best_idx = None
        best_d2 = tol2

        for i, (px, py) in enumerate(pts):
            d2 = (px - xw) ** 2 + (py - yw) ** 2
            if d2 < best_d2:
                best_d2 = d2
                best_idx = i

        if best_idx is None:
            if self.hover_artist is not None:
                self.hover_artist.set_data([], [])
                self.canvas.draw_idle()
            return

        hx, hy = pts[best_idx]
        if self.hover_artist is None:
            self.hover_artist = Line2D(
                [hx], [hy],
                marker="o",
                markersize=6,
                markeredgecolor="black",
                markerfacecolor="yellow",
                linestyle="None",
                zorder=11,
            )
            self.ax.add_line(self.hover_artist)
        else:
            self.hover_artist.set_data([hx], [hy])

        self.canvas.draw_idle()

    # ---------- Keyboard WASD movement (continuous, diagonal, tangential) ----------

    def on_key_press(self, event):
        key = event.keysym.lower()
        if key in self.key_states:
            if not self.key_states[key]:
                # snapshot once at start of WASD burst
                if not self._wasd_snapshot_taken:
                    self._snapshot_state()
                    self._wasd_snapshot_taken = True
                self.key_states[key] = True
                if self.key_move_job is None:
                    self._key_move_step()

    def on_key_release(self, event):
        key = event.keysym.lower()
        if key in self.key_states:
            self.key_states[key] = False
            if not any(self.key_states.values()):
                self._wasd_snapshot_taken = False
                if self.key_move_job is not None:
                    self.after_cancel(self.key_move_job)
                    self.key_move_job = None

    def _key_move_step(self):
        # compute direction from pressed keys
        dx_raw = 0.0
        dy_raw = 0.0
        if self.key_states["w"]:
            dy_raw += 1.0   # up
        if self.key_states["s"]:
            dy_raw -= 1.0   # down
        if self.key_states["a"]:
            dx_raw -= 1.0   # left
        if self.key_states["d"]:
            dx_raw += 1.0   # right

        if dx_raw == 0.0 and dy_raw == 0.0:
            self.key_move_job = None
            return

        # normalize, then apply step length (controlled by slider)
        mag = math.hypot(dx_raw, dy_raw)
        dxn = dx_raw / mag
        dyn = dy_raw / mag
        if hasattr(self, "wasd_step_scale"):
            step = float(self.wasd_step_scale.get())
        else:
            step = 0.5
        dx = dxn * step
        dy = dyn * step

        self._move_active_part_vector(dx, dy)

        # schedule next tick; speed also controlled by tick interval (ms)
        if hasattr(self, "wasd_tick_scale"):
            delay = max(5, int(self.wasd_tick_scale.get()))
        else:
            delay = 30
        self.key_move_job = self.after(delay, self._key_move_step)

    def _move_active_part_vector(self, dx, dy):

        """
        Core movement logic shared by keyboard sliding:
        - respects collision
        - uses tangent sliding when in contact (if snap mode on)
        - tangency follows curvature (contact_normal recomputed after moves)
        - respects hard limits on non-active part when snapped
        """
        part = self.active_part()
        other = self.other_part()
        if not part:
            return

        old_tx, old_ty = part.tx, part.ty

        # If no other part: free translation
        if not other:
            part.tx += dx
            part.ty += dy
            self.snapped = False
            self.limit_warning_shown = False
            self.record_trace(part)
            self.update_active_part()
            self.refresh_lights()
            self.update_contact_view()
            return

        mag = math.hypot(dx, dy)
        if mag < 1e-8:
            return
        dxn, dyn = dx / mag, dy / mag

        # Case 1: snapped & snap mode ON -> tangential slide
        if self.snap_enabled.get() and self.snapped:
            nx, ny, _ = self.get_smoothed_normal(part, other, (dxn, dyn))
            dot = dxn * nx + dyn * ny
            txv, tyv = dxn - dot * nx, dyn - dot * ny
            tmag = math.hypot(txv, tyv)
            if tmag < 1e-8:
                return
            txv /= tmag
            tyv /= tmag

            # move fully along tangent
            part.tx = old_tx + txv * mag
            part.ty = old_ty + tyv * mag

            # small correction: keep them touching but not intersecting
            max_corr = 10
            for _ in range(max_corr):
                nx2, ny2, gap = self.get_smoothed_normal(part, other, (dxn, dyn))
                if parts_touch(part, other):
                    # push out slightly
                    part.tx += nx2 * 0.1
                    part.ty += ny2 * 0.1
                elif gap > 0.5:  # too far -> pull in
                    part.tx -= nx2 * (gap - 0.5)
                    part.ty -= ny2 * (gap - 0.5)
                else:
                    break

            # enforce hard limits
            if not self.check_hard_limits(part, other, (dxn, dyn)):
                part.tx, part.ty = old_tx, old_ty
                return

            self.record_trace(part)
            self.update_active_part()
            self.refresh_lights()
            self.update_contact_view()
            return

        # Case 2: not snapped (or snap off) -> try free, then tangential

        # Try direct move
        part.tx = old_tx + dx
        part.ty = old_ty + dy
        if not parts_touch(part, other):
            self.snapped = False
            self.limit_warning_shown = False
            self.record_trace(part)
            self.update_active_part()
            self.refresh_lights()
            self.update_contact_view()
            return

        # direct collides -> revert and try tangential slide
        part.tx, part.ty = old_tx, old_ty

        nx, ny, _ = self.get_smoothed_normal(part, other, (dxn, dyn))
        dot = dxn * nx + dyn * ny
        txv, tyv = dxn - dot * nx, dyn - dot * ny
        tmag = math.hypot(txv, tyv)
        if tmag < 1e-8:
            return
        txv, tyv = txv / tmag, tyv / tmag

        part.tx = old_tx + txv * mag
        part.ty = old_ty + tyv * mag

        # small correction loop to avoid interpenetration / large gap
        max_corr = 10
        for _ in range(max_corr):
            nx2, ny2, gap = self.get_smoothed_normal(part, other, (dxn, dyn))
            if parts_touch(part, other):
                part.tx += nx2 * 0.1
                part.ty += ny2 * 0.1
            elif gap > 0.5:
                part.tx -= nx2 * (gap - 0.5)
                part.ty -= ny2 * (gap - 0.5)
            else:
                break

        if not parts_touch(part, other):
            # Enforce hard limits only if we end up snapped
            if self.snap_enabled.get():
                self.snapped = True
                if not self.check_hard_limits(part, other, (dxn, dyn)):
                    self.snapped = False
                    part.tx, part.ty = old_tx, old_ty
                    return
            self.record_trace(part)
            self.update_active_part()
            self.refresh_lights()
            self.update_contact_view()
        else:
            part.tx, part.ty = old_tx, old_ty

    # ---------- View helpers ----------

    def focus_on_part(self, part, margin=0.25):
        if not part:
            return
        b = part.bounds()
        if not b:
            return
        x1, y1, x2, y2 = b
        cx = 0.5 * (x1 + x2)
        cy = 0.5 * (y1 + y2)
        w = max(x2 - x1, 1e-3)
        h = max(y2 - y1, 1e-3)
        w *= (1 + margin)
        h *= (1 + margin)
        self.ax.set_xlim(cx - w * 0.5, cx + w * 0.5)
        self.ax.set_ylim(cy - h * 0.5, cy + h * 0.5)
        self.canvas.draw_idle()

    def view_home(self):
        self.ax.set_xlim(-200, 200)
        self.ax.set_ylim(-200, 200)
        self.canvas.draw_idle()

    def view_fit_all(self):
        bounds_list = []
        for p in (self.part1, self.part2):
            if p:
                b = p.bounds()
                if b:
                    bounds_list.append(b)
        if not bounds_list:
            self.view_home()
            return
        xmins = [b[0] for b in bounds_list]
        ymins = [b[1] for b in bounds_list]
        xmaxs = [b[2] for b in bounds_list]
        ymaxs = [b[3] for b in bounds_list]

        x1 = min(xmins)
        y1 = min(ymins)
        x2 = max(xmaxs)
        y2 = max(ymaxs)

        cx = 0.5 * (x1 + x2)
        cy = 0.5 * (y1 + y2)
        w = max(x2 - x1, 1e-3)
        h = max(y2 - y1, 1e-3)
        w *= 1.3
        h *= 1.3
        self.ax.set_xlim(cx - w * 0.5, cx + w * 0.5)
        self.ax.set_ylim(cy - h * 0.5, cy + h * 0.5)
        self.canvas.draw_idle()

    def zoom_to_contact(self):
        """
        Zoom in around the current tangency/contact region between the parts.
        """
        part = self.active_part()
        other = self.other_part()
        if not part or not other:
            messagebox.showinfo("Zoom To Contact", "Need both Roller and Curve loaded.")
            return
        cp_info = contact_point_on_other(part, other)
        if cp_info is None:
            messagebox.showinfo("Zoom To Contact", "No contact region could be found.")
            return
        (cx, cy), _ = cp_info
        half = self.track_window_half  # 40 mm window by default
        self.ax.set_xlim(cx - half, cx + half)
        self.ax.set_ylim(cy - half, cy + half)
        self.canvas.draw_idle()

    def update_contact_view(self):
        """
        If Track Contact is enabled, keep the view centered on the
        current contact point between active and other part.
        """
        if not self.track_contact.get():
            return
        part = self.active_part()
        other = self.other_part()
        if not part or not other:
            return
        cp_info = contact_point_on_other(part, other)
        if cp_info is None:
            return
        (cx, cy), _ = cp_info
        half = self.track_window_half
        self.ax.set_xlim(cx - half, cx + half)
        self.ax.set_ylim(cy - half, cy + half)
        self.canvas.draw_idle()

    # ---------- Snap toggle ----------

    def on_snap_toggle(self):
        if not self.snap_enabled.get():
            self.snapped = False
        self.limit_warning_shown = False
        self.reset_normals()
        self.refresh_lights()

    # ---------- Bring Together ----------

    def bring_together(self):

        p = self.active_part()
        o = self.other_part()
        if not p or not o:
            messagebox.showinfo("Info", "Need both Roller and Curve loaded.")
            return

        ba = p.bounds()
        bb = o.bounds()
        if not ba or not bb:
            return

        cx_p = 0.5 * (ba[0] + ba[2])
        cy_p = 0.5 * (ba[1] + ba[3])
        cx_o = 0.5 * (bb[0] + bb[2])
        cy_o = 0.5 * (bb[1] + bb[3])

        dx = cx_o - cx_p
        dy = cy_o - cy_p
        dist = math.hypot(dx, dy)
        if dist < 1e-6:
            return

        ux = dx / dist
        uy = dy / dist

        orig_tx = p.tx
        orig_ty = p.ty

        step = 10.0  # larger step, fewer iterations
        max_steps = 400
        last_safe_tx = orig_tx
        last_safe_ty = orig_ty

        for i in range(1, max_steps + 1):
            t = step * i
            p.tx = orig_tx + ux * t
            p.ty = orig_ty + uy * t

            if parts_touch(p, o):
                clearance = 1.0  # mm
                p.tx = last_safe_tx - ux * clearance
                p.ty = last_safe_ty - uy * clearance
                break
            else:
                last_safe_tx = p.tx
                last_safe_ty = p.ty
        else:
            p.tx = last_safe_tx
            p.ty = last_safe_ty

        # Only the ACTIVE part moves – non-active remains fixed as requested

        self.record_trace(p)
        self.update_active_part()
        self.focus_on_part(p)

        if self.snap_enabled.get() and parts_touch(p, o):
            self.snapped = True
        else:
            self.snapped = False

        self.limit_warning_shown = False
        self.reset_normals()
        self.refresh_lights()
        self.update_contact_view()

    # ---------- Helper: build curve path between limits ----------

    def build_limit_segment_path(self, part):
        """
        Build a polyline following the actual curve between Limit 1 and Limit 2
        on the given part (in world coordinates).
        Returns (xs, ys) or None if not possible.
        """
        if part.limit1_local is None or part.limit2_local is None:
            return None

        segs = part.segments()
        if not segs:
            return None

        # world limit points
        L1 = part.world_point(*part.limit1_local)
        L2 = part.world_point(*part.limit2_local)

        # find closest segment + point for each limit
        def closest_to_point(P):
            best_i = None
            best_d2 = float("inf")
            best_cp = None
            for i, (a, b) in enumerate(segs):
                cp = closest_points_on_segment(a, b, P)
                dx = cp[0] - P[0]
                dy = cp[1] - P[1]
                d2 = dx * dx + dy * dy
                if d2 < best_d2:
                    best_d2 = d2
                    best_i = i
                    best_cp = cp
            return best_i, best_cp

        idx1, p1c = closest_to_point(L1)
        idx2, p2c = closest_to_point(L2)
        if idx1 is None or idx2 is None or p1c is None or p2c is None:
            return None

        # enforce idx1 <= idx2 so we always go "forward" along seg list
        if idx1 > idx2:
            idx1, idx2 = idx2, idx1
            p1c, p2c = p2c, p1c

        xs = [p1c[0]]
        ys = [p1c[1]]

        if idx1 == idx2:
            # both limits on same segment -> just a straight sub-segment
            xs.append(p2c[0])
            ys.append(p2c[1])
            return xs, ys

        # add intermediate segment start points
        for i in range(idx1 + 1, idx2 + 1):
            xs.append(segs[i][0][0])
            ys.append(segs[i][0][1])

        xs.append(p2c[0])
        ys.append(p2c[1])

        return xs, ys

    
    
    def load_json(self):
        path = filedialog.askopenfilename(
            title="Load JSON",
            filetypes=[("JSON files", "*.json")]
        )
        if not path:
            return

        # store JSON context for later saves
        self._last_loaded_json_path = path


        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            messagebox.showerror("JSON Error", f"Failed to read JSON: {e}")
            return

        if "files" not in data:
            messagebox.showerror(
                "JSON Error",
                "JSON must contain a top-level 'files' object."
            )
            return

        files = data["files"]

        if "Roller 1" not in files or "Offset 1" not in files:
            messagebox.showerror(
                "JSON Error",
                "JSON must contain under 'files': - Roller 1 - Offset 1"
            )
            return

        roller_path = files["Roller 1"]
        profile_path = files["Offset 1"]

        if not os.path.isfile(roller_path):
            messagebox.showerror("File Error", f"Roller file not found: {roller_path}")
            return
        if not os.path.isfile(profile_path):
            messagebox.showerror("File Error", f"Profile file not found: {profile_path}")
            return

        self.load_part_from_path(roller_path, idx=1)
        self.load_part_from_path(profile_path, idx=2)


    def load_part_from_path(self, path, idx):
        try:
            doc = ezdxf.readfile(path)
        except Exception as ex:
            messagebox.showerror("Error", f"Cannot load DXF:\n{ex}")
            return

        msp = doc.modelspace()
        curve_types = ("LINE", "LWPOLYLINE", "POLYLINE", "ARC",
                       "SPLINE", "CIRCLE", "ELLIPSE")

        curve_ents = [
            e for e in msp
            if hasattr(e, "dxftype") and e.dxftype() in curve_types
        ]

        if not curve_ents:
            messagebox.showwarning("No geometry", "No supported curve entities found.")
            return

                # --- PROFILE DEFINES GLOBAL ORIGIN (DXF 0,0) ---
        if idx == 2:
            # Profile DXF origin IS global origin
            self._profile_origin = (0.0, 0.0)
        
        part = DXFPart(curve_ents, resolution=32)
        if idx == 1:
            self.part1 = part
            if hasattr(self, "pick_trace_btn"):
                self.pick_trace_btn.config(state=tk.NORMAL)
        else:
            self.part2 = part

        self.snapped = False
        self.limit_warning_shown = False
        self.reset_normals()
        self.draw_full()
        self.view_fit_all()
        self.refresh_lights()


    def _compute_dxf_origin(self, ents):
        xs = []
        ys = []
        for e in ents:
            try:
                t = e.dxftype()
                if t == "LINE":
                    xs.extend([e.dxf.start.x, e.dxf.end.x])
                    ys.extend([e.dxf.start.y, e.dxf.end.y])
                elif t in ("LWPOLYLINE", "POLYLINE"):
                    for x, y, *_ in e.get_points():
                        xs.append(x)
                        ys.append(y)
                elif t == "CIRCLE":
                    xs.extend([e.dxf.center.x - e.dxf.radius,
                               e.dxf.center.x + e.dxf.radius])
                    ys.extend([e.dxf.center.y - e.dxf.radius,
                               e.dxf.center.y + e.dxf.radius])
                elif t == "ARC":
                    xs.append(e.dxf.center.x)
                    ys.append(e.dxf.center.y)
                elif t == "SPLINE":
                    for x, y, *_ in e.control_points:
                        xs.append(x)
                        ys.append(y)
            except Exception:
                continue

        if not xs or not ys:
            return 0.0, 0.0
        return min(xs), min(ys)

    def _translate_dxf_ents_UNUSED(self, ents, dx, dy):
        for e in ents:
            try:
                e.translate(-dx, -dy)
            except Exception:
                pass

# ---------- DXF loading ----------

    def load_part(self, idx):
        f = filedialog.askopenfilename(filetypes=[("DXF files", "*.dxf")])
        if not f:
            return
        try:
            doc = ezdxf.readfile(f)
        except Exception as ex:
            messagebox.showerror("Error", f"Cannot load DXF:\n{ex}")
            return

        msp = doc.modelspace()
        curve_types = ("LINE", "LWPOLYLINE", "POLYLINE", "ARC",
                       "SPLINE", "CIRCLE", "ELLIPSE")

        curve_ents = [
            e for e in msp
            if hasattr(e, "dxftype") and e.dxftype() in curve_types
        ]

        if not curve_ents:
            messagebox.showwarning("No geometry", "No supported curve entities found.")
            return

        # default resolution when loading: 32
        part = DXFPart(curve_ents, resolution=32)
        if idx == 1:
            self.part1 = part
            # enable trace picking once roller is loaded
            if hasattr(self, "pick_trace_btn"):
                self.pick_trace_btn.config(state=tk.NORMAL)
        else:
            self.part2 = part

        self.snapped = False
        self.limit_warning_shown = False
        self.reset_normals()
        self.draw_full()
        self.focus_on_part(part)
        self.refresh_lights()

    # ---------- Drawing ----------

    def draw_full(self):
        self.ax.cla()
        self.ax.grid(True)
        self.ax.set_aspect("equal")
        self.ax.set_facecolor("white")
        self.ax.set_xlabel("X (mm)")
        self.ax.set_ylabel("Y (mm)")

        xlim = self.ax.get_xlim()
        ylim = self.ax.get_ylim()

        for part, color in ((self.part1, "b"), (self.part2, "r")):
            if not part:
                continue
            segs = part.segments()
            part.artists = []
            for (p1, p2) in segs:
                ln = Line2D([p1[0], p2[0]], [p1[1], p2[1]],
                            color=color, linewidth=1.0)
                self.ax.add_line(ln)
                part.artists.append(ln)

            # redraw trace path if exists
            if part.trace_path:
                xs = [p[0] for p in part.trace_path]
                ys = [p[1] for p in part.trace_path]
                ln_t = Line2D(xs, ys, color="g", linewidth=1.0, linestyle="--")
                self.ax.add_line(ln_t)
                part.trace_artist = ln_t
            else:
                part.trace_artist = None

            # redraw hard limit markers if set
            # Limit 1
            if part.limit1_local is not None:
                w1x, w1y = part.world_point(*part.limit1_local)
                ln_l1 = Line2D(
                    [w1x], [w1y],
                    marker="o",
                    markersize=7,
                    markeredgecolor="black",
                    markerfacecolor="yellow",
                    linestyle="None",
                    zorder=9,
                )
                self.ax.add_line(ln_l1)
                part.limit1_artist = ln_l1
            else:
                part.limit1_artist = None

            # Limit 2
            if part.limit2_local is not None:
                w2x, w2y = part.world_point(*part.limit2_local)
                ln_l2 = Line2D(
                    [w2x], [w2y],
                    marker="o",
                    markersize=7,
                    markeredgecolor="black",
                    markerfacecolor="yellow",
                    linestyle="None",
                    zorder=9,
                )
                self.ax.add_line(ln_l2)
                part.limit2_artist = ln_l2
            else:
                part.limit2_artist = None

            # Usable region between limits (visualization) following curve
            if (
                part.limit1_local is not None
                and part.limit2_local is not None
                and self.limit_mode_var.get() == "Between"
            ):
                path = self.build_limit_segment_path(part)
                if path is not None:
                    xs, ys = path
                    ln_seg = Line2D(
                        xs,
                        ys,
                        color="lightblue",
                        linewidth=2.0,
                        zorder=8,
                    )
                    self.ax.add_line(ln_seg)
                    part.limit_segment_artist = ln_seg
                else:
                    part.limit_segment_artist = None
            else:
                part.limit_segment_artist = None

        # hover marker may need to be re-added after cla()
        if self.hover_artist is not None:
            self.ax.add_line(self.hover_artist)

        self.ax.set_xlim(xlim)
        self.ax.set_ylim(ylim)
        self.canvas.draw_idle()

    def update_active_part(self):
        part = self.active_part()
        if not part:
            return
        segs = part.segments()
        if len(segs) != len(part.artists):
            return self.draw_full()
        for (p1, p2), ln in zip(segs, part.artists):
            ln.set_data([p1[0], p2[0]], [p1[1], p2[1]])

        # update trace line if present
        if part.trace_path:
            xs = [p[0] for p in part.trace_path]
            ys = [p[1] for p in part.trace_path]
            if part.trace_artist is None:
                ln_t = Line2D(xs, ys, color="g", linewidth=1.0, linestyle="--")
                self.ax.add_line(ln_t)
                part.trace_artist = ln_t
            else:
                part.trace_artist.set_data(xs, ys)

        # update limit markers for the active part (they move with it)
        if part.limit1_local is not None:
            w1x, w1y = part.world_point(*part.limit1_local)
            if part.limit1_artist is None:
                ln_l1 = Line2D(
                    [w1x], [w1y],
                    marker="o",
                    markersize=7,
                    markeredgecolor="black",
                    markerfacecolor="yellow",
                    linestyle="None",
                    zorder=9,
                )
                self.ax.add_line(ln_l1)
                part.limit1_artist = ln_l1
            else:
                part.limit1_artist.set_data([w1x], [w1y])
        else:
            if part.limit1_artist is not None:
                try:
                    part.limit1_artist.remove()
                except Exception:
                    pass
                part.limit1_artist = None

        if part.limit2_local is not None:
            w2x, w2y = part.world_point(*part.limit2_local)
            if part.limit2_artist is None:
                ln_l2 = Line2D(
                    [w2x], [w2y],
                    marker="o",
                    markersize=7,
                    markeredgecolor="black",
                    markerfacecolor="yellow",
                    linestyle="None",
                    zorder=9,
                )
                self.ax.add_line(ln_l2)
                part.limit2_artist = ln_l2
            else:
                part.limit2_artist.set_data([w2x], [w2y])
        else:
            if part.limit2_artist is not None:
                try:
                    part.limit2_artist.remove()
                except Exception:
                    pass
                part.limit2_artist = None

        # update usable segment path between limits following curve
        if (
            part.limit1_local is not None
            and part.limit2_local is not None
            and self.limit_mode_var.get() == "Between"
        ):
            path = self.build_limit_segment_path(part)
            if path is not None:
                xs, ys = path
                if part.limit_segment_artist is None:
                    ln_seg = Line2D(
                        xs,
                        ys,
                        color="lightblue",
                        linewidth=2.0,
                        zorder=8,
                    )
                    self.ax.add_line(ln_seg)
                    part.limit_segment_artist = ln_seg
                else:
                    part.limit_segment_artist.set_data(xs, ys)
            else:
                if part.limit_segment_artist is not None:
                    try:
                        part.limit_segment_artist.remove()
                    except Exception:
                        pass
                    part.limit_segment_artist = None
        else:
            if part.limit_segment_artist is not None:
                try:
                    part.limit_segment_artist.remove()
                except Exception:
                    pass
                part.limit_segment_artist = None

        self.canvas.draw_idle()

    def active_part(self):
        return self.part1

    def other_part(self):
        return self.part2

    # ---------- Active toggle ----------

    def on_press(self, ev):
        # snapshot once at start of user interaction (drag)
        self._snapshot_state()

        if ev.inaxes is not self.ax:
            return

        # Middle button -> start panning
        if ev.button == 2:
            if ev.xdata is None or ev.ydata is None:
                return
            self.panning = True
            self.pan_start_data = (ev.xdata, ev.ydata)
            self.pan_start_xlim = self.ax.get_xlim()
            self.pan_start_ylim = self.ax.get_ylim()
            return

        # Left button -> limit picking, trace picking, or start dragging
        if ev.button == 1 and ev.xdata is not None:
            # ----- Hard limit picking on non-active part -----
            if self.pick_limit1_mode or self.pick_limit2_mode:
                other = self.other_part()
                if not other:
                    return
                pts_world = other.feature_points_world()
                if not pts_world:
                    return
                tol = 5.0
                tol2 = tol * tol
                best_idx = None
                best_d2 = tol2
                for i, (px, py) in enumerate(pts_world):
                    d2 = (px - ev.xdata) ** 2 + (py - ev.ydata) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                        best_idx = i
                if best_idx is not None:
                    if self.pick_limit1_mode:
                        other.limit1_local = other.feature_points_local[best_idx]
                    if self.pick_limit2_mode:
                        other.limit2_local = other.feature_points_local[best_idx]
                    self.pick_limit1_mode = False
                    self.pick_limit2_mode = False
                    self.limit_warning_shown = False
                    self.refresh_lights()
                    self.draw_full()
                return  # don't start dragging in limit pick mode

            part = self.active_part()
            if not part:
                return

            # ----- Trace point picking on active part -----
            if self.pick_trace_mode:
                pts_world = part.feature_points_world()
                if not pts_world:
                    return
                tol = 5.0
                tol2 = tol * tol
                best_idx = None
                best_d2 = tol2
                for i, (px, py) in enumerate(pts_world):
                    d2 = (px - ev.xdata) ** 2 + (py - ev.ydata) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                        best_idx = i
                if best_idx is not None:
                    # set trace point (local coords) and reset path
                    part.trace_point_local = part.feature_points_local[best_idx]
                    part.trace_path = []
        if hasattr(self, 'clear_path_btn'):
            self.clear_path_btn.config(state=tk.DISABLED)
            if part.trace_artist is not None:
                try:
                    part.trace_artist.remove()
                except Exception:
                    pass
                part.trace_artist = None
            # record initial position
            self.record_trace(part)
            self.pick_trace_mode = False
            self._set_controls_state(True)
            self.update_active_part()
            self.refresh_lights()
            return  # don't start dragging in trace pick mode

            # ----- Normal drag start -----
            b = part.bounds()
            if not b:
                return
            x1, y1, x2, y2 = b
            if x1 - 5 <= ev.xdata <= x2 + 5 and y1 - 5 <= ev.ydata <= y2 + 5:
                self.dragging = True
                self.drag_start_world = (ev.xdata, ev.ydata)
                self.drag_start_tx_ty = (part.tx, part.ty)

    def on_release(self, ev):
        if ev.button == 1:
            self.dragging = False
        if ev.button == 2:
            self.panning = False

    def on_motion(self, ev):
        if ev.inaxes is not self.ax:
            return

        # Panning with middle mouse
        if self.panning and ev.xdata is not None and self.pan_start_data is not None:
            dx = ev.xdata - self.pan_start_data[0]
            dy = ev.ydata - self.pan_start_data[1]
            x0, x1 = self.pan_start_xlim
            y0, y1 = self.pan_start_ylim
            self.ax.set_xlim(x0 - dx, x1 - dx)
            self.ax.set_ylim(y0 - dy, y1 - dy)
            self.canvas.draw_idle()
            return

        # Dragging part with left mouse
        if self.dragging and ev.xdata is not None:
            part = self.active_part()
            other = self.other_part()
            if not part:
                return

            dx = ev.xdata - self.drag_start_world[0]
            dy = ev.ydata - self.drag_start_world[1]
            old_tx, old_ty = self.drag_start_tx_ty

            # If no other part, just move freely
            if not other:
                part.tx, part.ty = old_tx + dx, old_ty + dy
                self.drag_start_world = (ev.xdata, ev.ydata)
                self.drag_start_tx_ty = (part.tx, part.ty)
                self.snapped = False
                self.limit_warning_shown = False
                self.record_trace(part)
                self.update_active_part()
                self.refresh_lights()
                self.update_contact_view()
            else:
                mag = math.hypot(dx, dy)
                if mag >= 1e-8:
                    dxn, dyn = dx / mag, dy / mag

                    # ---------- Case 1: snapped & snap mode ON -> tangential slide ----------
                    if self.snap_enabled.get() and self.snapped:
                        nx, ny, _ = self.get_smoothed_normal(part, other, (dxn, dyn))
                        dot = dxn * nx + dyn * ny
                        txv, tyv = dxn - dot * nx, dyn - dot * ny
                        tmag = math.hypot(txv, tyv)
                        if tmag >= 1e-8:
                            txv /= tmag
                            tyv /= tmag

                            # Move full distance along tangent
                            part.tx = old_tx + txv * mag
                            part.ty = old_ty + tyv * mag

                            # small correction loop: keep contact but avoid big gap
                            max_corr = 10
                            for _ in range(max_corr):
                                nx2, ny2, gap = self.get_smoothed_normal(part, other, (dxn, dyn))
                                if parts_touch(part, other):
                                    # if overlapping, push out slightly
                                    part.tx += nx2 * 0.1
                                    part.ty += ny2 * 0.1
                                elif gap > 0.5:  # too far, pull back a bit
                                    part.tx -= nx2 * (gap - 0.5)
                                    part.ty -= ny2 * (gap - 0.5)
                                else:
                                    break

                            # enforce hard limits
                            if not self.check_hard_limits(part, other, (dxn, dyn)):
                                part.tx, part.ty = old_tx, old_ty
                            else:
                                self.drag_start_world = (ev.xdata, ev.ydata)
                                self.drag_start_tx_ty = (part.tx, part.ty)
                                self.record_trace(part)
                                self.update_active_part()
                                self.refresh_lights()
                                self.update_contact_view()
                    else:
                        # ---------- Case 2: not snapped (or snap off) -> collision-avoid sliding (1-step) ----------
                        part.tx, part.ty = old_tx + dx, old_ty + dy
                        if not parts_touch(part, other):
                            self.drag_start_world = (ev.xdata, ev.ydata)
                            self.drag_start_tx_ty = (part.tx, part.ty)
                            self.snapped = False
                            self.limit_warning_shown = False
                            self.record_trace(part)
                            self.update_active_part()
                            self.refresh_lights()
                            self.update_contact_view()
                        else:
                            # Direct move collides -> revert and try one tangential slide
                            part.tx, part.ty = old_tx, old_ty

                            nx, ny, _ = self.get_smoothed_normal(part, other, (dxn, dyn))

                            dot = dxn * nx + dyn * ny
                            txv, tyv = dxn - dot * nx, dyn - dot * ny
                            tmag = math.hypot(txv, tyv)
                            if tmag >= 1e-8:
                                txv, tyv = txv / tmag, tyv / tmag

                                part.tx = old_tx + txv * mag
                                part.ty = old_ty + tyv * mag

                                # small correction loop to avoid interpenetration / large gap
                                max_corr = 10
                                for _ in range(max_corr):
                                    nx2, ny2, gap = self.get_smoothed_normal(part, other, (dxn, dyn))
                                    if parts_touch(part, other):
                                        # push out
                                        part.tx += nx2 * 0.1
                                        part.ty += ny2 * 0.1
                                    elif gap > 0.5:
                                        # pull in
                                        part.tx -= nx2 * (gap - 0.5)
                                        part.ty -= ny2 * (gap - 0.5)
                                    else:
                                        break

                                if not parts_touch(part, other):
                                    if self.snap_enabled.get():
                                        self.snapped = True
                                        if not self.check_hard_limits(part, other, (dxn, dyn)):
                                            self.snapped = False
                                            part.tx, part.ty = old_tx, old_ty
                                        else:
                                            self.drag_start_world = (ev.xdata, ev.ydata)
                                            self.drag_start_tx_ty = (part.tx, part.ty)
                                            self.record_trace(part)
                                            self.update_active_part()
                                            self.refresh_lights()
                                            self.update_contact_view()
                                    else:
                                        self.drag_start_world = (ev.xdata, ev.ydata)
                                        self.drag_start_tx_ty = (part.tx, part.ty)
                                        self.record_trace(part)
                                        self.update_active_part()
                                        self.refresh_lights()
                                        self.update_contact_view()
                                else:
                                    # couldn't find a non-intersecting spot, revert
                                    part.tx, part.ty = old_tx, old_ty

        # Hover highlight when not panning
        if not self.panning and ev.xdata is not None and ev.ydata is not None:
            if self.pick_limit1_mode or self.pick_limit2_mode:
                self.update_hover_limit_point(ev.xdata, ev.ydata)
            else:
                self.update_hover_point(ev.xdata, ev.ydata)

    def exit_to_main_menu(self):
        try:
            import subprocess, sys
            launcher = os.path.join(BASE_DIR, "main.py")
            if os.path.isfile(launcher):
                subprocess.Popen([sys.executable, launcher])
        finally:
            self.after(2000, self.destroy)


    def on_scroll(self, ev):
        if ev.inaxes is not self.ax:
            return
        if ev.xdata is None or ev.ydata is None:
            return
        # Smooth exponential zoom centered at cursor
        zoom_sensitivity = 0.15  # smaller = smoother
        direction = 1 if ev.button == 'up' else -1
        factor = math.exp(direction * zoom_sensitivity)

        xlim = self.ax.get_xlim()
        ylim = self.ax.get_ylim()
        cx, cy = ev.xdata, ev.ydata

        new_xmin = cx + (xlim[0] - cx) * factor
        new_xmax = cx + (xlim[1] - cx) * factor
        new_ymin = cy + (ylim[0] - cy) * factor
        new_ymax = cy + (ylim[1] - cy) * factor

        self.ax.set_xlim(new_xmin, new_xmax)
        self.ax.set_ylim(new_ymin, new_ymax)
        self.canvas.draw_idle()


def save_offset_dxf_with_reference(out_path, points, ref_point=None):
    """
    Save offset points as a DXF polyline.
    Minimal, self-contained implementation.
    """
    if not points:
        raise ValueError("No points to save")

    doc = ezdxf.new()
    msp = doc.modelspace()

    msp.add_lwpolyline(
        [(float(x), float(y)) for x, y in points],
        close=False
    )

    doc.saveas(out_path)


if __name__ == "__main__":
    App().mainloop()
