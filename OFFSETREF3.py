# roller_fixed_with_export_ref_and_hoverhighlight.py
# DXF Path Generator — Tangency enforcement + fixed wide initial preview
# + explicit Pick Reference Point mode, adjustable sampling resolution,
# + toggle for showing/hiding point number labels, always show all points,
# + lead-out trace line,
# + lead-in path defined by up to 3 user-clicked points (centre path, ordered),
# + hover labels for vertex/region offset vertically so they don't overlap,
# + export reference point on original feature DXF, required before saving;
#   saved path is translated so that the chosen reference vertex becomes (0,0).
#
# Requires: ezdxf, matplotlib, tkinter
import json
import os
import math
import traceback
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

import ezdxf

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CURRENT_JSON = os.path.join(BASE_DIR, "configs", "config", "current.json")

from matplotlib.figure import Figure
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
from matplotlib import patches

# ---------- DXF helpers (safer) ----------
def load_feature_dxf(path):
    """Return list of (x,y) from first polyline in feature DXF or None on failure."""
    try:
        doc = ezdxf.readfile(path)
    except Exception as e:
        tb = traceback.format_exc()
        print("Error reading DXF:", e)
        print(tb)
        messagebox.showerror(
            "DXF load error",
            f"Failed to read DXF file:\n{e}\n\nSee console for details.",
        )
        return None

    try:
        msp = doc.modelspace()
        # Try LWPOLYLINE first
        for e in msp.query("LWPOLYLINE"):
            pts = [(v[0], v[1]) for v in e.get_points("xy")]
            if pts:
                return pts
        # Fallback: classic POLYLINE
        for e in msp.query("POLYLINE"):
            pts = [(v.dxf.location.x, v.dxf.location.y) for v in e.vertices]
            if pts:
                return pts
    except Exception as e:
        tb = traceback.format_exc()
        print("Error parsing DXF entities:", e)
        print(tb)
        messagebox.showerror(
            "DXF parse error",
            f"DXF loaded but failed to parse entities:\n{e}\n\nSee console for details.",
        )
        return None

    messagebox.showerror("DXF error", "No polyline found in feature DXF.")
    return None

def save_offset_dxf_with_reference(path, offset_points, ref_point=None):
    """
    Save path as DXF.

    If ref_point is given (x_ref, y_ref), the path is translated so that
    this reference point from the *original* feature DXF becomes (0, 0)
    in the exported DXF coordinate system.
    """
    if ref_point is not None:
        rx, ry = ref_point
        translated = [(x - rx, y - ry) for (x, y) in offset_points]
    else:
        translated = list(offset_points)

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_lwpolyline(translated)
    doc.saveas(path)

# ---------- Geometry helpers ----------
def unit_left_normal(dx, dy):
    length = math.hypot(dx, dy)
    if length == 0:
        return 0.0, 0.0
    # left-hand normal
    return -dy / length, dx / length

# ---------- Self-intersection trimming ----------
def segment_intersection(p1, p2, p3, p4):
    x1, y1 = p1
    x2, y2 = p2
    x3, y3 = p3
    x4, y4 = p4
    denom = (x1 - x2) * (y3 - y4) - (y1 - y2) * (x3 - x4)
    if abs(denom) < 1e-12:
        return None
    t = ((x1 - x3) * (y3 - y4) - (y1 - y3) * (x3 - x4)) / denom
    u = ((x1 - x3) * (y1 - y2) - (y1 - y3) * (x1 - x2)) / denom
    if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
        ix = x1 + t * (x2 - x1)
        iy = y1 + t * (y2 - y1)
        return ix, iy, t, u
    return None

def trim_polyline_self_intersections(points):
    if len(points) < 3:
        return list(points)
    clean = [points[0]]
    for idx in range(1, len(points)):
        new_pt = points[idx]
        prev = clean[-1]
        hit = None
        last_index = len(clean) - 1
        for j in range(last_index - 1, 0, -1):
            a = clean[j - 1]
            b = clean[j]
            inter = segment_intersection(prev, new_pt, a, b)
            if inter is not None:
                ix, iy, _, _ = inter
                hit = (j, (ix, iy))
                break
        if hit is not None:
            j, ipt = hit
            clean = clean[:j]
            clean.append(ipt)
            prev = ipt
        clean.append(new_pt)
    return clean

# ---------- Arc-length radii interpolation ----------
def cumulative_lengths(points):
    n = len(points)
    if n == 0:
        return []
    s = [0.0]
    for i in range(1, n):
        x0, y0 = points[i - 1]
        x1, y1 = points[i]
        s.append(s[-1] + math.hypot(x1 - x0, y1 - y0))
    return s

def smoothstep(t):
    return 3 * t * t - 2 * t * t * t

def interpolate_radii_across_vertices_arc_length(points, region_points, default_radius=3.0):
    n = len(points)
    radii = [default_radius] * n
    if n == 0 or not region_points:
        return radii
    region_points = sorted(region_points, key=lambda t: t[0])
    s = cumulative_lengths(points)
    reg = []
    for idx, r in region_points:
        idx_clamped = max(0, min(n - 1, idx))
        reg.append((idx_clamped, s[idx_clamped], float(r)))
    if len(reg) == 1:
        return [reg[0][2]] * n
    first_idx, first_s, first_r = reg[0]
    for i in range(0, first_idx + 1):
        radii[i] = first_r
    for (i0, s0, r0), (i1, s1, r1) in zip(reg, reg[1:]):
        if s1 <= s0:
            radii[i1] = r1
            continue
        for k in range(i0, i1 + 1):
            sk = s[k]
            t = (sk - s0) / (s1 - s0)
            t = max(0.0, min(1.0, t))
            te = smoothstep(t)
            radii[k] = r0 + (r1 - r0) * te
    last_idx, last_s, last_r = reg[-1]
    for i in range(last_idx, n):
        radii[i] = last_r
    return radii

# ---------- Sampling utilities ----------
def sample_polyline_at_fraction(points, fraction):
    if not points:
        raise ValueError("No points")
    if fraction <= 0:
        return points[0]
    if fraction >= 1:
        return points[-1]
    s = cumulative_lengths(points)
    total = s[-1]
    if total == 0:
        return points[0]
    target = total * fraction
    for i in range(1, len(points)):
        if s[i] >= target:
            seg_t = (target - s[i - 1]) / max(1e-12, (s[i] - s[i - 1]))
            x0, y0 = points[i - 1]
            x1, y1 = points[i]
            return (x0 + seg_t * (x1 - x0), y0 + seg_t * (y1 - y0))
    return points[-1]

def sample_radius_along_by_arclength(vertices_pts, vertices_radii, target_length):
    if not vertices_pts:
        return 0.0
    s = cumulative_lengths(vertices_pts)
    total = s[-1] if s else 0.0
    if total == 0:
        return vertices_radii[0] if vertices_radii else 0.0
    if target_length <= 0:
        return vertices_radii[0]
    if target_length >= total:
        return vertices_radii[-1]
    for i in range(1, len(s)):
        if s[i] >= target_length:
            t = (target_length - s[i - 1]) / max(1e-12, (s[i] - s[i - 1]))
            r0 = vertices_radii[i - 1]
            r1 = vertices_radii[i]
            return r0 + t * (r1 - r0)
    return vertices_radii[-1]

def sample_feature_and_radii_subpath(sub_pts, sub_radii, samples_per_segment=8):
    """Sample feature subpath + radii more densely (UI-controlled resolution)."""
    if len(sub_pts) < 2:
        return list(sub_pts), list(sub_radii or [])
    samples = []
    radii = []
    m = len(sub_pts)
    for i in range(m - 1):
        x0, y0 = sub_pts[i]
        x1, y1 = sub_pts[i + 1]
        r0 = sub_radii[i]
        r1 = sub_radii[i + 1]
        for j in range(samples_per_segment):
            t = j / float(samples_per_segment)
            x = x0 + t * (x1 - x0)
            y = y0 + t * (y1 - y0)
            r = r0 + t * (r1 - r0)
            samples.append((x, y))
            radii.append(r)
    samples.append(sub_pts[-1])
    radii.append(sub_radii[-1])
    return samples, radii

# ---------- Tangency-enforcing centre computation ----------
def compute_tangential_centers(sample_pts, sample_radii, side=1):
    """
    Compute centre path while enforcing tangency:
    - densify / smooth / optional chaikin / trim
    - project trimmed centres back onto the feature curve and
      rebuild centre = feature_point + normal(feature_tangent) * sampled_radius
    Returns (centres_final, radii_final)
    """

    def cumulative_lengths_pts(pts):
        s = [0.0]
        for k in range(1, len(pts)):
            x0, y0 = pts[k - 1]
            x1, y1 = pts[k]
            s.append(s[-1] + math.hypot(x1 - x0, y1 - y0))
        return s

    def interp_points_along_s(pts, s_pts, new_s_vals):
        res = []
        i = 0
        L = len(s_pts)
        for t in new_s_vals:
            while i + 1 < L and s_pts[i + 1] < t:
                i += 1
            if i + 1 >= L:
                res.append(pts[-1])
                continue
            s0 = s_pts[i]
            s1 = s_pts[i + 1]
            if s1 - s0 <= 1e-12:
                res.append(pts[i])
                continue
            alpha = (t - s0) / (s1 - s0)
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            res.append((x0 + alpha * (x1 - x0), y0 + alpha * (y1 - y0)))
        return res

    def closest_point_on_segment(px, py, ax, ay, bx, by):
        vx = bx - ax
        vy = by - ay
        wx = px - ax
        wy = py - ay
        denom = vx * vx + vy * vy
        if denom == 0:
            return ax, ay, 0.0
        t = (wx * vx + wy * vy) / denom
        if t <= 0:
            return ax, ay, 0.0
        if t >= 1:
            return bx, by, 1.0
        return (ax + t * vx, ay + t * vy, t)

    n = len(sample_pts)
    if n == 0:
        return [], []
    if sample_radii is None or len(sample_radii) == 0:
        sample_radii = [0.0] * n

    # Raw instantaneous centres
    raw_centres = []
    for i in range(n):
        if i < n - 1:
            x0, y0 = sample_pts[i]
            x1, y1 = sample_pts[i + 1]
            dx, dy = x1 - x0, y1 - y0
        else:
            x0, y0 = sample_pts[i - 1]
            x1, y1 = sample_pts[i]
            dx, dy = x1 - x0, y1 - y0
        nx, ny = unit_left_normal(dx, dy)
        nx *= side
        ny *= side
        r = sample_radii[i] if i < len(sample_radii) else sample_radii[-1]
        raw_centres.append((sample_pts[i][0] + nx * r, sample_pts[i][1] + ny * r))

    s_raw = cumulative_lengths_pts(raw_centres)
    total_len = s_raw[-1] if s_raw else 0.0
    if total_len <= 0 or len(raw_centres) < 2:
        return raw_centres, list(sample_radii)

    # Densify with safe caps
    upsample_factor = 3
    approx_by_factor = len(raw_centres) * upsample_factor
    approx_by_length = int(total_len / 0.12) + 3
    target_count = max(approx_by_factor, approx_by_length)
    HARD_CAP = 1500
    if target_count > HARD_CAP:
        print(f"[INFO] densify target {target_count} > HARD_CAP {HARD_CAP}; reducing to cap.")
        target_count = HARD_CAP
    target_count = max(target_count, len(raw_centres))

    new_s = [total_len * (i / float(target_count - 1)) for i in range(target_count)]
    centres_resampled = interp_points_along_s(raw_centres, s_raw, new_s)

    # Resample radii mapped to the feature arc-length
    s_feature = cumulative_lengths(sample_pts)
    feature_total = s_feature[-1] if s_feature else 0.0
    radii_resampled = []
    if feature_total > 0:
        for t in new_s:
            frac = t / total_len if total_len > 0 else 0.0
            target_len_feat = frac * feature_total
            radii_resampled.append(
                sample_radius_along_by_arclength(sample_pts, sample_radii, target_len_feat)
            )
    else:
        radii_resampled = [sample_radii[0]] * len(centres_resampled)

    # Mild moving-average smoothing
    def moving_average(pts, window=3):
        if window <= 1 or len(pts) < window:
            return list(pts)
        half = window // 2
        out = []
        npts = len(pts)
        for k in range(npts):
            xsum = 0.0
            ysum = 0.0
            count = 0
            for m in range(max(0, k - half), min(npts, k + half + 1)):
                xsum += pts[m][0]
                ysum += pts[m][1]
                count += 1
            out.append((xsum / count, ysum / count))
        return out

    win = 3
    if len(centres_resampled) > 2000:
        win = 7
    centres_smoothed = moving_average(centres_resampled, window=win)

    # Chaikin disabled by default
    def chaikin_subdivide(pts, iterations=0):
        if iterations <= 0 or len(pts) < 2:
            return list(pts)
        out = list(pts)
        for _ in range(iterations):
            new_pts = []
            new_pts.append(out[0])
            for i in range(len(out) - 1):
                p0 = out[i]
                p1 = out[i + 1]
                q = (0.75 * p0[0] + 0.25 * p1[0], 0.75 * p0[1] + 0.25 * p1[1])
                r = (0.25 * p0[0] + 0.75 * p1[0], 0.25 * p0[1] + 0.75 * p1[1])
                new_pts.append(q)
                new_pts.append(r)
            new_pts.append(out[-1])
            out = new_pts
        return out

    chaikin_iters = 0
    centres_chaikin = chaikin_subdivide(centres_smoothed, iterations=chaikin_iters)

    # Trim self-intersections
    centres_trimmed = trim_polyline_self_intersections(centres_chaikin)
    if not centres_trimmed or len(centres_trimmed) < 2:
        centres_trimmed = centres_chaikin if len(centres_chaikin) >= 2 else centres_smoothed

    # Project trimmed centres back onto feature
    seg_lengths = []
    for i in range(len(sample_pts) - 1):
        ax, ay = sample_pts[i]
        bx, by = sample_pts[i + 1]
        seg_lengths.append(math.hypot(bx - ax, by - ay))
    feature_s = s_feature

    adjusted_centres = []
    adjusted_radii = []

    for cx, cy in centres_trimmed:
        best_d = float("inf")
        best_proj = None
        best_seg_index = None
        best_t_on_seg = 0.0

        for i in range(len(sample_pts) - 1):
            ax, ay = sample_pts[i]
            bx, by = sample_pts[i + 1]
            qx, qy, t = closest_point_on_segment(cx, cy, ax, ay, bx, by)
            d = math.hypot(qx - cx, qy - cy)
            if d < best_d:
                best_d = d
                best_proj = (qx, qy)
                best_seg_index = i
                best_t_on_seg = t

        if best_proj is None:
            adjusted_centres.append((cx, cy))
            adjusted_radii.append(sample_radii[0] if sample_radii else 0.0)
            continue

        seg_i = best_seg_index
        s_at_seg_start = feature_s[seg_i] if seg_i < len(feature_s) else (
            feature_s[-1] if feature_s else 0.0
        )
        seg_len = seg_lengths[seg_i] if seg_i < len(seg_lengths) else 0.0
        arc_len_proj = s_at_seg_start + best_t_on_seg * seg_len

        r_at_proj = sample_radius_along_by_arclength(
            sample_pts, sample_radii, arc_len_proj
        )

        ax, ay = sample_pts[seg_i]
        bx, by = sample_pts[seg_i + 1]
        tx, ty = bx - ax, by - ay
        nx, ny = unit_left_normal(tx, ty)
        nx *= side
        ny *= side

        qx, qy = best_proj
        new_cx = qx + nx * r_at_proj
        new_cy = qy + ny * r_at_proj

        adjusted_centres.append((new_cx, new_cy))
        adjusted_radii.append(r_at_proj)

    cleaned_centres = []
    cleaned_radii = []
    last = None
    for p, r in zip(adjusted_centres, adjusted_radii):
        if last is None or math.hypot(p[0] - last[0], p[1] - last[1]) > 1e-12:
            cleaned_centres.append(p)
            cleaned_radii.append(r)
            last = p

    if len(cleaned_centres) < 2:
        fallback_radii = []
        for cx, cy in centres_trimmed:
            best_idx = 0
            best_d = float("inf")
            for i, (vx, vy) in enumerate(sample_pts):
                d = math.hypot(vx - cx, vy - cy)
                if d < best_d:
                    best_d = d
                    best_idx = i
            fallback_radii.append(sample_radii[best_idx] if sample_radii else 0.0)
        return centres_trimmed, fallback_radii

    return cleaned_centres, cleaned_radii

def closest_point_on_segment(px, py, ax, ay, bx, by):
    vx = bx - ax
    vy = by - ay
    wx = px - ax
    wy = py - ay
    denom = vx * vx + vy * vy
    if denom == 0:
        return ax, ay, 0.0
    t = (wx * vx + wy * vy) / denom
    if t <= 0:
        return ax, ay, 0.0
    if t >= 1:
        return bx, by, 1.0
    return (ax + t * vx, ay + t * vy, t)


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

        app._last_loaded_json_path = json_path
        app._browse_from_json_path(json_path)

    except Exception as e:
        print("[OFFSETREF3] Autoload failed:", e)

# ---------- GUI ----------
class App:

    def launch_main(self):
        import subprocess, sys, os
        launcher = os.path.join(BASE_DIR, "main.py")
        if os.path.isfile(launcher):
            subprocess.Popen(
                [sys.executable, launcher],
                close_fds=True,
                start_new_session=True
            )
        self.root.after(2000, self.root.destroy)

    def launch_offset_menu(self):
        import subprocess, sys, os
        launcher = os.path.join(BASE_DIR, "OFFSETSIMP43.py")
        if os.path.isfile(launcher):
            subprocess.Popen(
                [sys.executable, launcher],
                close_fds=True,
                start_new_session=True
            )
        self.root.after(2000, self.root.destroy)

    def save_current_path_and_exit(self):
        result = messagebox.askyesnocancel(
            "Save and Exit",
            "Do you really want to save and exit?"
        )

        if result is None:
            return

        if result is True:
            self._save_current_path_guard()
            self.launch_offset_menu()
            return

        self.launch_main()

    def _enable_only_start_point(self):
        self.disable_ui()
        try:
            self.browse_button.config(state="normal")
            self.start_point_button.config(state="normal")
        except Exception:
            pass

    def _enable_only_end_point(self):
        self.disable_ui()
        try:
            self.browse_button.config(state="normal")
            self.end_point_button.config(state="normal")
        except Exception:
            pass

    def disable_ui(self):
        # Disable all widgets except Browse
        try:
            def walk(w):
                for c in getattr(w, "winfo_children", lambda: [])():
                    yield c
                    yield from walk(c)
            for w in walk(self.root):
                if w is self.browse_button:
                    continue
                try:
                    w.config(state=tk.DISABLED)
                except Exception:
                    pass
        except Exception:
            pass

    def enable_ui(self):
        # Enable all widgets except Browse
        try:
            def walk(w):
                for c in getattr(w, "winfo_children", lambda: [])():
                    yield c
                    yield from walk(c)
            for w in walk(self.root):
                if w is self.browse_button:
                    continue
                try:
                    w.config(state=tk.NORMAL)
                except Exception:
                    pass
        except Exception:
            pass

    def __init__(self, root):
        self.root = root
        self.root.protocol("WM_DELETE_WINDOW", self.launch_main)
        self.root.title("Roller 3 Offset Generator")

        self.feature_path = tk.StringVar()

        self.feature_pts = None
        self.base_radius = 3.0
        self.radii_at_vertices = None

        self.center_path_full = None
        self.center_path_full_radii = None
        self.center_path_trimmed = None

        self.ref_offset = None
        self.chosen_path = None
        self._last_offset_points = None

        self.region_points = []

        self.display_mode = tk.StringVar(value="line")
        self.trace_side_var = tk.IntVar(value=-1)

        self._defining_regions = False
        self._setting_start = False
        self._setting_end = False
        self.start_idx = None
        self.end_idx = None

        # Export reference point (on original feature)
        self._setting_export_ref = False
        self.export_ref_idx = None

        self._hover_vertex = None
        self._hover_region = None
        self._scrolling = False
        self._scroll_after_id = None

        self._suspend_autoscale = True
        self._user_has_interacted = False
        self._user_view_xlim = None
        self._user_view_ylim = None

        self._initial_view_xlim = None
        self._initial_view_ylim = None
        self._initial_view_set = False
        self._initial_aspect_ratio = 1  # width / height

        self.preview_frac = 0.0

        self._picking_ref = False

        self.samples_per_segment = 8

        self.show_point_numbers = tk.BooleanVar(value=False)

        self.lead_out_length = 0.0
        self.lead_out_var = tk.StringVar(value="0.0")

        # lead-in support
        self.lead_in_points = []
        self._adding_lead_in = False

        # ------------- UI -------------
        self.feature_label = tk.Label(root, text="Current Subject:")
        self.feature_label.grid(
            row=0, column=0, sticky="w", padx=5, pady=5
        )
        entry = tk.Entry(root, textvariable=self.feature_path, width=50)
        entry.grid(
            row=0, column=1, padx=5, pady=5)
        entry.grid_remove()
        self.browse_button = tk.Button(root, text="Browse", command=self.browse_feature)
        self.browse_button.grid_remove()
        self.browse_button.grid(
            row=0, column=2, padx=5, pady=5
        )

        self.browse_button.grid_remove()
        tk.Label(root, text="Base circle radius:").grid(
            row=1, column=0, sticky="w", padx=5
        )
        self.base_radius_var = tk.StringVar(value=str(self.base_radius))
        tk.Entry(root, textvariable=self.base_radius_var, width=12).grid(
            row=1, column=0, sticky="e", padx=(10, 0)
        )

        side_frame = tk.Frame(root)
        side_frame.grid(row=1, column=2, padx=5, sticky="w")
        tk.Label(side_frame, text="Trace side:").pack(side=tk.LEFT)
        tk.Radiobutton(
            side_frame,
            text="Outside",
            variable=self.trace_side_var,
            value=1,
            command=self.on_side_change,
        ).pack(side=tk.LEFT)
        tk.Radiobutton(
            side_frame,
            text="Inside",
            variable=self.trace_side_var,
            value=-1,
            command=self.on_side_change,
        ).pack(side=tk.LEFT)

        tk.Button(
            root,
            text="Define Regions (click on feature)",
            command=self.start_defining_regions,
        ).grid(row=2, column=0, padx=5, pady=5)
        tk.Button(
            root, text="Finish Regions", command=self.finish_defining_regions
        ).grid(row=2, column=1, padx=5, pady=5, sticky="w")
        tk.Button(root, text="Clear Regions", command=self.clear_regions).grid(
            row=2, column=2, padx=5, pady=5
        )

        self.start_point_button = tk.Button(root, text="Set Start Point", command=self.enable_set_start)
        self.start_point_button.grid(
            row=3, column=0, padx=5, pady=5
        )

        self.end_point_button = tk.Button(
            root, text="Set End Point", command=self.enable_set_end
        )
        self.end_point_button.grid(row=3, column=1, padx=5, pady=5)

        self.clear_start_end_button = tk.Button(
            root, text="Clear Start & End", command=self.clear_start_end
        )
        self.clear_start_end_button.grid(row=3, column=2, padx=5, pady=5)
        self.clear_start_end_button.config(state=tk.DISABLED)
        self.clear_start_end_button = tk.Button(
            root,
            text="Clear Start & End",
            command=self.clear_start_end
        )
        self.clear_start_end_button.grid(row=3, column=2, padx=5, pady=5)
        self.clear_start_end_button.config(state=tk.DISABLED)

        self.start_point_button.config(state='disabled')
        self.end_point_button.config(state='disabled')


        tk.Button(
            root, text="Pick Reference Point", command=self.toggle_pick_ref
        ).grid(row=3, column=3, padx=5, pady=5)

        self.start_label = tk.Label(root, text="Start: (not set)")
        self.start_label.grid(row=4, column=0, sticky="w")
        self.end_label = tk.Label(root, text="End: (not set)")
        self.end_label.grid(row=4, column=1, sticky="w")

        # Export reference point controls
        tk.Button(
            root, text="Set Export Ref", command=self.enable_set_export_ref
        ).grid(row=4, column=2, padx=5, pady=5)
        self.export_ref_label = tk.Label(root, text="Export Ref: (not set)")
        self.export_ref_label.grid(row=5, column=0, sticky="w", padx=5)

        # Regions list
        regions_frame = tk.Frame(root, relief=tk.GROOVE, borderwidth=1)
        regions_frame.grid(
            row=6, column=0, columnspan=3, padx=5, pady=5, sticky="we"
        )
        tk.Label(regions_frame, text="Regions (vertex #, radius)").pack(anchor="w")
        self.regions_listbox = tk.Listbox(regions_frame, height=6, width=40)
        self.regions_listbox.pack(side=tk.LEFT, padx=5, pady=3)
        btns_col = tk.Frame(regions_frame)
        btns_col.pack(side=tk.LEFT, padx=5)
        tk.Button(btns_col, text="Edit", command=self.edit_selected_region).pack(
            fill="x", pady=2
        )
        tk.Button(btns_col, text="Delete", command=self.delete_selected_region).pack(
            fill="x", pady=2
        )

        
        mode_frame = tk.Frame(root)
        mode_frame.grid(row=8, column=0, columnspan=3, pady=5, padx=5, sticky="w")
        tk.Label(mode_frame, text="Display / save mode:").pack(
            side=tk.LEFT, padx=(0, 5)
        )
        tk.Radiobutton(
            mode_frame,
            text="Point + Line",
            variable=self.display_mode,
            value="point_line",
            command=self.redraw_preview,
        ).pack(side=tk.LEFT)
        tk.Radiobutton(
            mode_frame,
            text="Point",
            variable=self.display_mode,
            value="point",
            command=self.redraw_preview,
        ).pack(side=tk.LEFT)
        tk.Radiobutton(
            mode_frame,
            text="Line",
            variable=self.display_mode,
            value="line",
            command=self.redraw_preview,
        ).pack(side=tk.LEFT)
        tk.Checkbutton(
            mode_frame,
            text="Show Point Numbers",
            variable=self.show_point_numbers,
            command=self.redraw_preview,
        ).pack(side=tk.LEFT, padx=(8, 0))

        tk.Button(root, text="Fit View", command=self.fit_view).grid(
            row=8, column=2, padx=5
        )

        # Preview slider
        slider_frame = tk.Frame(root)
        slider_frame.grid(row=9, column=0, columnspan=3, sticky="we", padx=5)
        tk.Label(slider_frame, text="Preview:").pack(side=tk.LEFT)
        self.preview_scale = tk.Scale(
            slider_frame,
            from_=0,
            to=100,
            orient=tk.HORIZONTAL,
            length=300,
            command=self.on_preview_slider,
            state=tk.DISABLED,
        )
        self.preview_scale.pack(side=tk.LEFT, padx=5)

        # Sampling resolution control
        tk.Label(root, text="Samples/segment:").grid(
            row=10, column=0, sticky="w", padx=5
        )
        self.samples_spin = tk.Spinbox(
            root, from_=2, to=32, width=6, command=self.on_samples_spin
        )
        self.samples_spin.delete(0, tk.END)
        self.samples_spin.insert(0, str(self.samples_per_segment))
        self.samples_spin.grid(row=10, column=1, sticky="w", padx=5)

        # Lead-out length
        tk.Label(root, text="Lead-out length:").grid(
            row=11, column=0, sticky="w", padx=5
        )
        tk.Entry(root, textvariable=self.lead_out_var, width=12).grid(
            row=11, column=1, sticky="w", padx=5
        )

        # Lead-in frame
        lead_frame = tk.Frame(root, relief=tk.GROOVE, borderwidth=1)
        lead_frame.grid(
            row=12, column=0, columnspan=3, padx=5, pady=5, sticky="we"
        )
        tk.Label(lead_frame, text="Lead-in points (circle centre, max 3):").pack(
            anchor="w"
        )
        list_frame = tk.Frame(lead_frame)
        list_frame.pack(side=tk.LEFT, padx=5, pady=3)
        self.lead_in_listbox = tk.Listbox(list_frame, height=4, width=40)
        self.lead_in_listbox.pack(side=tk.LEFT)

        lead_btns = tk.Frame(lead_frame)
        lead_btns.pack(side=tk.LEFT, padx=5)
        tk.Button(lead_btns, text="Add Point", command=self.enable_add_lead_in).pack(
            fill="x", pady=1
        )
        tk.Button(lead_btns, text="Move Up", command=self.lead_in_move_up).pack(
            fill="x", pady=1
        )
        tk.Button(lead_btns, text="Move Down", command=self.lead_in_move_down).pack(
            fill="x", pady=1
        )
        tk.Button(
            lead_btns, text="Delete", command=self.lead_in_delete_selected
        ).pack(fill="x", pady=1)
        tk.Button(lead_btns, text="Clear", command=self.lead_in_clear).pack(
            fill="x", pady=1
        )

        tk.Button(
            root,
            text="Exit to main menu",
            command=self.save_current_path_and_exit,
        ).grid(row=13, column=0, columnspan=2, pady=5, padx=5)

        tk.Button(
            root,
            text="Save current path",
            command=self._save_current_path_guard,
        ).grid(row=13, column=2, pady=5, padx=5)

        # Matplotlib preview area
        self.figure = Figure(figsize=(8, 7))
        self.ax = self.figure.add_subplot(111)
        self.ax.set_aspect("equal", adjustable="box")
        self.ax.set_title("Preview for Offset for Roller 3")
        self.ax.grid(True)
        self.canvas = FigureCanvasTkAgg(self.figure, master=root)
        self.canvas.get_tk_widget().grid(
            row=0, column=3, rowspan=14, padx=10, pady=10
        )

        self._is_panning = False
        self._pan_start_data = None
        self._pan_xlim = None
        self._pan_ylim = None
        self._autoscale_after_id = None

        # Connect events
        self.canvas.mpl_connect("button_press_event", self.on_mouse_press)
        self.canvas.mpl_connect("button_release_event", self.on_mouse_release)
        self.canvas.mpl_connect("motion_notify_event", self.on_mouse_move)
        self.canvas.mpl_connect("scroll_event", self.on_scroll)
        # Disable UI until a valid DXF polyline is loaded
        self.disable_ui()
        self.root.after(200, lambda: autoload_from_current_json(self))

    # ---------- lead-out helpers ----------
    def update_lead_out_length(self):
        """Read lead-out length from UI (non-negative float)."""
        try:
            L = float(self.lead_out_var.get())
            if L < 0:
                L = 0.0
        except Exception:
            L = 0.0
        self.lead_out_length = L

    def apply_lead_out_extension(self):
        """
        Extend centre paths tangentially by lead_out_length.
        Uses the last segment direction of the path.
        Extends:
        - center_path_full
        - center_path_trimmed
        - center_path_full_radii (with last radius)
        """
        L = self.lead_out_length
        if not self.center_path_full or L <= 1e-9:
            return

        def extend(path):
            if not path or len(path) < 2:
                return path
            idx_last = len(path) - 1
            x_last, y_last = path[idx_last]
            seglen = 0.0
            prev_idx = idx_last - 1
            while prev_idx >= 0:
                x_prev, y_prev = path[prev_idx]
                dx = x_last - x_prev
                dy = y_last - y_prev
                seglen = math.hypot(dx, dy)
                if seglen > 1e-9:
                    break
                prev_idx -= 1
            if prev_idx < 0 or seglen <= 1e-9:
                return path
            ux = (x_last - x_prev) / seglen
            uy = (y_last - y_prev) / seglen
            if seglen > 0:
                n_seg = int(max(2, min(50, L / seglen)))
            else:
                n_seg = 10
            if n_seg < 2:
                n_seg = 2
            step = L / n_seg
            ext = []
            for i in range(1, n_seg + 1):
                ext.append((x_last + ux * step * i, y_last + uy * step * i))
            return path + ext

        self.center_path_full = extend(self.center_path_full)
        if self.center_path_trimmed:
            self.center_path_trimmed = extend(self.center_path_trimmed)

        if self.center_path_full_radii:
            last_r = self.center_path_full_radii[-1]
            needed_extra = len(self.center_path_full) - len(
                self.center_path_full_radii
            )
            if needed_extra > 0:
                self.center_path_full_radii.extend([last_r] * needed_extra)

    # ---------- lead-in helpers ----------
    def enable_add_lead_in(self):
        if len(self.lead_in_points) >= 3:
            messagebox.showinfo(
                "Lead-in", "You can define at most 3 lead-in points."
            )
            return
        self._adding_lead_in = True
        messagebox.showinfo(
            "Lead-in",
            "Lead-in add mode ON.\n\n"
            "Left-click in the preview to add up to 3 centre points.\n"
            "Their order (1..n) defines the lead-in path sequence.\n"
            "You can reorder them in the list.",
        )

    def add_lead_in_point(self, xdata, ydata):
        if len(self.lead_in_points) >= 3:
            self._adding_lead_in = False
            return
        self.lead_in_points.append((float(xdata), float(ydata)))
        self.update_lead_in_listbox()
        if len(self.lead_in_points) >= 3:
            self._adding_lead_in = False
            messagebox.showinfo("Lead-in", "Maximum of 3 lead-in points reached.")
        if self.feature_pts:
            self.generate_center_path_and_preview()

    def update_lead_in_listbox(self):
        self.lead_in_listbox.delete(0, tk.END)
        for i, (x, y) in enumerate(self.lead_in_points):
            self.lead_in_listbox.insert(tk.END, f"{i+1}: ({x:.3g}, {y:.3g})")

    def lead_in_move_up(self):
        sel = self.lead_in_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx <= 0:
            return
        self.lead_in_points[idx - 1], self.lead_in_points[idx] = (
            self.lead_in_points[idx],
            self.lead_in_points[idx - 1],
        )
        self.update_lead_in_listbox()
        self.lead_in_listbox.selection_set(idx - 1)
        if self.feature_pts:
            self.generate_center_path_and_preview()

    def lead_in_move_down(self):
        sel = self.lead_in_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        if idx >= len(self.lead_in_points) - 1:
            return
        self.lead_in_points[idx + 1], self.lead_in_points[idx] = (
            self.lead_in_points[idx],
            self.lead_in_points[idx + 1],
        )
        self.update_lead_in_listbox()
        self.lead_in_listbox.selection_set(idx + 1)
        if self.feature_pts:
            self.generate_center_path_and_preview()

    def lead_in_delete_selected(self):
        sel = self.lead_in_listbox.curselection()
        if not sel:
            return
        idx = sel[0]
        self.lead_in_points.pop(idx)
        self.update_lead_in_listbox()
        if self.feature_pts:
            self.generate_center_path_and_preview()

    def lead_in_clear(self):
        self.lead_in_points = []
        self.update_lead_in_listbox()
        if self.feature_pts:
            self.generate_center_path_and_preview()

    def apply_lead_in(self, centres, centre_radii):
        """
        Prepend lead-in points to the centre path.
        Lead-in points are treated as *centre* positions,
        and joined to the first main centre point.
        The radius along lead-in is constant = first main path radius.
        """
        if not centres or not self.lead_in_points:
            return centres, centre_radii

        r0 = centre_radii[0] if centre_radii else self.base_radius

        lead_poly = list(self.lead_in_points) + [centres[0]]
        lead_radii = [r0] * len(lead_poly)

        new_centres = lead_poly + centres[1:]
        if centre_radii:
            new_radii = lead_radii + centre_radii[1:]
        else:
            new_radii = [r0] * len(new_centres)

        return new_centres, new_radii

    # ---------- file / region handlers ----------

    
    def _browse_from_json_path(self, json_path):
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            messagebox.showerror("JSON Error", f"Failed to read JSON: {e}")
            return

        try:
            dxf_path = data["files"]["Profile POLN"]
        except Exception:
            messagebox.showerror("JSON Error", "JSON missing files → Profile POLN")
            return

        if not os.path.isfile(dxf_path):
            messagebox.showerror("File Not Found", dxf_path)
            return

        feature_pts = load_feature_dxf(dxf_path)
        if not feature_pts or len(feature_pts) < 2:
            messagebox.showerror("DXF Error", "Invalid Profile POLN")
            return

        self.feature_path.set(dxf_path)
        try:
            self.feature_label.config(text="Current Subject: " + os.path.basename(dxf_path))
        except Exception:
            pass
        self.feature_pts = feature_pts
        self._enable_only_start_point()
        self.generate_and_preview()

    def browse_feature(self):
        pass

        self._enable_only_start_point()
        self.generate_and_preview()

    def start_defining_regions(self):
        if not self.feature_pts:
            messagebox.showinfo(
                "Info",
                "Load/generate the feature first (Generate & Preview) before defining regions.",
            )
            return
        self._defining_regions = True
        messagebox.showinfo(
            "Define Regions",
            "Region mode activated.\n"
            "Left-click on the feature to pick a region vertex.\n"
            "Finish Regions when done.",
        )

    def finish_defining_regions(self):
        if not self.feature_pts:
            messagebox.showinfo(
                "Info",
                "Load/generate the feature first (Generate & Preview) before finishing regions.",
            )
            return
        n_vertices = len(self.feature_pts)
        try:
            base_r = float(self.base_radius_var.get())
            if base_r <= 0:
                raise ValueError
        except Exception:
            messagebox.showerror("Error", "Enter a positive numeric base radius.")
            return
        if self.start_idx is not None and self.start_idx not in [
            i for i, _ in self.region_points
        ]:
            self.region_points.append((self.start_idx, base_r))
        if self.end_idx is not None and self.end_idx not in [
            i for i, _ in self.region_points
        ]:
            self.region_points.append((self.end_idx, base_r))
        if self.region_points:
            self.region_points.sort(key=lambda t: t[0])
            self.radii_at_vertices = interpolate_radii_across_vertices_arc_length(
                self.feature_pts, self.region_points, default_radius=base_r
            )
        else:
            self.radii_at_vertices = [base_r] * n_vertices
        self.update_regions_listbox()
        self._defining_regions = False
        self.generate_center_path_and_preview()

    def clear_regions(self):
        if not messagebox.askyesno(
            "Confirm Clear",
            "Do you really want to clear all regions?"
        ):
            return

        self.region_points = []
        self.radii_at_vertices = None
        self.update_regions_listbox()
        messagebox.showinfo(
            "Regions cleared", "Defined regions cleared. Base radius will be used."
        )
        self.generate_center_path_and_preview()

    def add_region_at_click(self, xdata, ydata):
        if not self.feature_pts:
            return
        min_d = float("inf")
        min_i = 0
        for i, (x, y) in enumerate(self.feature_pts):
            d = math.hypot(x - xdata, y - ydata)
            if d < min_d:
                min_d = d
                min_i = i
        r = simpledialog.askfloat(
            "Region radius",
            f"Radius at region (vertex #{min_i+1}):",
            parent=self.root,
            initialvalue=float(self.base_radius_var.get()),
            minvalue=0.0,
        )
        if r is None:
            return
        replaced = False
        for k, (idx, _) in enumerate(self.region_points):
            if idx == min_i:
                self.region_points[k] = (min_i, float(r))
                replaced = True
                break
        if not replaced:
            self.region_points.append((min_i, float(r)))
            self.region_points.sort(key=lambda t: t[0])
        self.update_regions_listbox()

    def update_regions_listbox(self):
        self.regions_listbox.delete(0, tk.END)
        for idx, r in self.region_points:
            self.regions_listbox.insert(tk.END, f"{idx + 1}: r = {r:g}")

    def edit_selected_region(self):
        sel = self.regions_listbox.curselection()
        if not sel:
            messagebox.showinfo(
                "Edit region", "Select a region in the list to edit."
            )
            return
        i = sel[0]
        idx, current_r = self.region_points[i]
        new_r = simpledialog.askfloat(
            "Edit region radius",
            f"New radius for vertex #{idx+1}:",
            parent=self.root,
            initialvalue=current_r,
            minvalue=0.0,
        )
        if new_r is None:
            return
        self.region_points[i] = (idx, float(new_r))
        self.region_points.sort(key=lambda t: t[0])
        self.update_regions_listbox()
        if self.feature_pts:
            try:
                base_r = float(self.base_radius_var.get())
            except Exception:
                base_r = self.base_radius
            self.radii_at_vertices = interpolate_radii_across_vertices_arc_length(
                self.feature_pts, self.region_points, default_radius=base_r
            )
            self.generate_center_path_and_preview()

    def delete_selected_region(self):
        sel = self.regions_listbox.curselection()
        if not sel:
            messagebox.showinfo(
                "Delete region", "Select a region in the list to delete."
            )
            return
        i = sel[0]
        self.region_points.pop(i)
        self.update_regions_listbox()
        if self.feature_pts:
            try:
                base_r = float(self.base_radius_var.get())
            except Exception:
                base_r = self.base_radius
            if self.region_points:
                self.radii_at_vertices = interpolate_radii_across_vertices_arc_length(
                    self.feature_pts, self.region_points, default_radius=base_r
                )
            else:
                self.radii_at_vertices = None
            self.generate_center_path_and_preview()

    def enable_set_start(self):
        if not self.feature_pts:
            messagebox.showinfo(
                "Info",
                "Load/generate the feature first (Generate & Preview) before setting start.",
            )
            return
        self._setting_start = True
        self._setting_end = False
        self._setting_export_ref = False
        messagebox.showinfo(
            "Set Start Point",
            "Click on the preview near the feature to choose the Start vertex.",
        )

    def enable_set_end(self):
        if not self.feature_pts:
            messagebox.showinfo(
                "Info",
                "Load/generate the feature first (Generate & Preview) before setting end.",
            )
            return
        self._setting_end = True
        self._setting_start = False
        self._setting_export_ref = False
        messagebox.showinfo(
            "Set End Point",
            "Click on the preview near the feature to choose the End vertex.",
        )

    def enable_set_export_ref(self):
        if not self.feature_pts:
            messagebox.showinfo(
                "Info",
                "Load/generate the feature first (Generate & Preview) before setting export reference.",
            )
            return
        self._setting_export_ref = True
        self._setting_start = False
        self._setting_end = False
        messagebox.showinfo(
            "Set Export Reference",
            "Click on the preview near the feature to choose the export reference vertex.\n"
            "This point will become (0,0) in the exported DXF.",
        )

    def _set_start_or_end_at_click(self, xdata, ydata):
        if not self.feature_pts:
            return
        min_d = float("inf")
        min_i = 0
        for i, (x, y) in enumerate(self.feature_pts):
            d = math.hypot(x - xdata, y - ydata)
            if d < min_d:
                min_d = d
                min_i = i
        if self._setting_start:
            self.start_idx = min_i
            self.start_label.config(text=f"Start: #{self.start_idx + 1}")
            self._setting_start = False

            # UI transition: Start defined -> enable End only
            try:
                self.start_point_button.config(state=tk.DISABLED)
                self.end_point_button.config(state=tk.NORMAL)
            except Exception:
                pass
            return
        elif self._setting_end:
            self.end_idx = min_i
            self.end_label.config(text=f"End: #{self.end_idx + 1}")
            self._setting_end = False

            # Auto-generate path immediately
            try:
                self.preview_frac = 0.0  # ball at start
                self.generate_center_path_and_preview()
            except Exception:
                pass

            # UI transition: End defined -> enable remaining controls
            try:
                self.end_point_button.config(state=tk.DISABLED)
                self.enable_ui()
                self.clear_start_end_button.config(state=tk.NORMAL)
                self.start_point_button.config(state=tk.DISABLED)
                self.end_point_button.config(state=tk.DISABLED)
            except Exception:
                pass
            return
        if self.region_points:
            indices = [idx for idx, _ in self.region_points]
            changed = False
            try:
                base_r = float(self.base_radius_var.get())
            except Exception:
                base_r = self.base_radius
            if self.start_idx is not None and self.start_idx not in indices:
                self.region_points.append((self.start_idx, base_r))
                changed = True
            if self.end_idx is not None and self.end_idx not in indices:
                self.region_points.append((self.end_idx, base_r))
                changed = True
            if changed:
                self.region_points.sort(key=lambda t: t[0])
                self.update_regions_listbox()
        self.generate_center_path_and_preview()

    def _set_export_ref_at_click(self, xdata, ydata):
        if not self.feature_pts:
            return
        min_d = float("inf")
        min_i = 0
        for i, (x, y) in enumerate(self.feature_pts):
            d = math.hypot(x - xdata, y - ydata)
            if d < min_d:
                min_d = d
                min_i = i
        self.export_ref_idx = min_i
        self.export_ref_label.config(
            text=f"Export Ref: vertex #{self.export_ref_idx + 1}"
        )
        self._setting_export_ref = False
        self.redraw_preview()

    def generate_and_preview(self):
        feature = self.feature_path.get()
        if not feature:
            messagebox.showerror("Error", "Please select a feature DXF file.")
            return
        try:
            feature_pts = load_feature_dxf(feature)
            if feature_pts is None:
                return
            self.feature_pts = feature_pts
            # Valid feature loaded; enable UI

            try:
                self.base_radius = float(self.base_radius_var.get())
                if self.base_radius <= 0:
                    raise ValueError
            except Exception:
                messagebox.showerror("Error", "Enter a positive numeric base radius.")
                return

            self.update_lead_out_length()

            if self.region_points:
                self.radii_at_vertices = interpolate_radii_across_vertices_arc_length(
                    self.feature_pts,
                    self.region_points,
                    default_radius=self.base_radius,
                )
            else:
                self.radii_at_vertices = [self.base_radius] * len(self.feature_pts)

            sub_pts, sub_radii = self._slice_feature_and_radii_for_subpath()
            if len(sub_pts) < 2:
                raise RuntimeError(
                    "Selected subpath is too short (need at least two vertices)."
                )

            try:
                sps = int(self.samples_spin.get())
                sps = max(1, min(64, sps))
            except Exception:
                sps = self.samples_per_segment
            samples, radii_samples = sample_feature_and_radii_subpath(
                sub_pts, sub_radii, samples_per_segment=sps
            )

            side = int(self.trace_side_var.get())
            centres, centre_radii = compute_tangential_centers(
                samples, radii_samples, side=side
            )

            centres, centre_radii = self.apply_lead_in(centres, centre_radii)

            self.center_path_full = centres
            self.center_path_full_radii = centre_radii
            self.center_path_trimmed = trim_polyline_self_intersections(list(centres))

            self.apply_lead_out_extension()

            self.ref_offset = None
            self.chosen_path = None
            self._last_offset_points = self.center_path_trimmed or self.center_path_full

            self.preview_scale.config(state=tk.NORMAL)
            self.preview_scale.set(0)
            self.preview_frac = 0.0

            self.update_regions_listbox()
            self.update_lead_in_listbox()

            if not self._initial_view_set:
                fx, fy = zip(*self.feature_pts)
                all_x = list(fx)
                all_y = list(fy)
                if self.center_path_full:
                    cx_all, cy_all = zip(*self.center_path_full)
                    all_x += list(cx_all)
                    all_y += list(cy_all)
                pad = max(
                    self.base_radius,
                    max(self.radii_at_vertices)
                    if self.radii_at_vertices
                    else self.base_radius,
                ) * 2
                xmin = min(all_x) - pad
                xmax = max(all_x) + pad
                ymin = min(all_y) - pad
                ymax = max(all_y) + pad

                min_span = max(1.0, max(xmax - xmin, ymax - ymin) * 0.18)
                if (xmax - xmin) < min_span:
                    cx = 0.5 * (xmin + xmax)
                    xmin = cx - 0.5 * min_span
                    xmax = cx + 0.5 * min_span
                if (ymax - ymin) < min_span:
                    cy = 0.5 * (ymin + ymax)
                    ymin = cy - 0.5 * min_span
                    ymax = cy + 0.5 * min_span

                aspect = float(self._initial_aspect_ratio)
                xspan = xmax - xmin
                yspan = ymax - ymin
                if xspan < aspect * yspan:
                    cx = 0.5 * (xmin + xmax)
                    new_xspan = aspect * yspan
                    xmin = cx - 0.5 * new_xspan
                    xmax = cx + 0.5 * new_xspan
                elif yspan < xspan / aspect:
                    cy = 0.5 * (ymin + ymax)
                    new_yspan = xspan / aspect
                    ymin = cy - 0.5 * new_yspan
                    ymax = cy + 0.5 * new_yspan

                self._initial_view_xlim = (xmin, xmax)
                self._initial_view_ylim = (ymin, ymax)
                self._initial_view_set = True

            self._user_has_interacted = False
            self._user_view_xlim = None
            self._user_view_ylim = None
            self._suspend_autoscale = False
            self.reset_view()
            self.redraw_preview()
            self._suspend_autoscale = True

        except Exception as e:
            tb = traceback.format_exc()
            print("Unhandled exception in generate_and_preview():", e)
            print(tb)
            messagebox.showerror(
                "Error",
                f"An unexpected error occurred:\n{e}\n\nSee console for details.",
            )

    def _slice_feature_and_radii_for_subpath(self):
        if not self.feature_pts:
            return [], []
        n = len(self.feature_pts)
        if not self.radii_at_vertices or len(self.radii_at_vertices) != n:
            self.radii_at_vertices = [self.base_radius] * n
        s = self.start_idx
        e = self.end_idx
        if s is None and e is None:
            return list(self.feature_pts), list(self.radii_at_vertices)
        if s is None:
            s = 0
        if e is None:
            e = n - 1
        s = max(0, min(n - 1, s))
        e = max(0, min(n - 1, e))
        if s <= e:
            sub_pts = self.feature_pts[s : e + 1]
            sub_radii = self.radii_at_vertices[s : e + 1]
        else:
            sub_pts = list(reversed(self.feature_pts[e : s + 1]))
            sub_radii = list(reversed(self.radii_at_vertices[e : s + 1]))
        return sub_pts, sub_radii

    def generate_center_path_and_preview(self):
        if not self.feature_pts:
            return
        try:
            self.base_radius = float(self.base_radius_var.get())
            if self.base_radius <= 0:
                raise ValueError
        except Exception:
            messagebox.showerror("Error", "Enter a positive numeric base radius.")
            return

        self.update_lead_out_length()

        if not self.radii_at_vertices:
            self.radii_at_vertices = [self.base_radius] * len(self.feature_pts)

        sub_pts, sub_radii = self._slice_feature_and_radii_for_subpath()
        if len(sub_pts) >= 2:
            try:
                sps = int(self.samples_spin.get())
                sps = max(1, min(64, sps))
            except Exception:
                sps = self.samples_per_segment
            samples, radii_samples = sample_feature_and_radii_subpath(
                sub_pts, sub_radii, samples_per_segment=sps
            )
            side = int(self.trace_side_var.get())
            centres, centre_radii = compute_tangential_centers(
                samples, radii_samples, side=side
            )

            centres, centre_radii = self.apply_lead_in(centres, centre_radii)

            self.center_path_full = centres
            self.center_path_full_radii = centre_radii
            self.center_path_trimmed = trim_polyline_self_intersections(list(centres))

            self.apply_lead_out_extension()

            self._last_offset_points = self.center_path_trimmed or self.center_path_full
            self.preview_scale.config(state=tk.NORMAL)
            self.preview_scale.set(int(self.preview_frac * 100))
        else:
            self.center_path_full = None
            self.center_path_full_radii = None
            self.center_path_trimmed = None
            self._last_offset_points = None
            self.preview_scale.config(state=tk.DISABLED)

        self.redraw_preview()

    def _save_current_path_guard(self):
        if not self._last_offset_points:
            messagebox.showerror("Save Error", "No path available to save.")
            return

        json_path = getattr(self, "_last_loaded_json_path", None)
        if not json_path:
            messagebox.showerror("Save Error", "No JSON file context found.")
            return

        # Load JSON
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                json_data = json.load(f)
        except Exception as e:
            messagebox.showerror("JSON Error", f"Failed to read JSON:\n{e}")
            return

        base_dir = os.path.dirname(json_path)
        out_dir = os.path.join(base_dir, "poly-entities")
        os.makedirs(out_dir, exist_ok=True)

        # Build output filename from Profile POLN
        try:
            profile_poln = json_data["files"]["Profile POLN"]
            profile_base = os.path.splitext(os.path.basename(profile_poln))[0]
        except Exception:
            messagebox.showerror(
                "JSON Error",
                "JSON does not contain files → Profile POLN",
            )
            return

        out_filename = f"{profile_base}_offset-3_hvy.dxf"
        out_path = os.path.join(out_dir, out_filename)

        try:
            save_offset_dxf_with_reference(
                out_path,
                self._last_offset_points,
                ref_point=None,
            )
        except Exception as e:
            messagebox.showerror("Save Error", f"Failed to save file:\n{e}")
            return

        # Update JSON
        json_data.setdefault("files", {})
        json_data["files"]["Offset 3 Heavy"] = os.path.normpath(out_path)

        try:
            with open(json_path, "w", encoding="utf-8") as f:
                json.dump(json_data, f, indent=4)
        except Exception as e:
            messagebox.showerror("JSON Error", f"Failed to update JSON:\n{e}")
            return

        messagebox.showinfo(
            "Path Saved",
            f"Path saved to:\n{out_path}\n\nJSON updated with 'offset-3'."
        )

    def fit_view(self):
        if self._initial_view_set:
            self._user_has_interacted = False
            self._user_view_xlim = None
            self._user_view_ylim = None
            self._suspend_autoscale = True
            try:
                self.ax.set_xlim(self._initial_view_xlim)
                self.ax.set_ylim(self._initial_view_ylim)
            except Exception:
                pass
            self.canvas.draw_idle()
        else:
            self._user_has_interacted = False
            self._user_view_xlim = None
            self._user_view_ylim = None
            self._suspend_autoscale = False
            self.redraw_preview()
            self._suspend_autoscale = True

    def reset_view(self):
        self.ax.clear()
        self.ax.set_aspect("equal", adjustable="box")
        self.ax.set_title("Offset for Roller 3")
        self.ax.grid(True)
        self.ax.margins(0.05)
        self.canvas.draw_idle()

    def on_side_change(self):
        if not self.feature_pts:
            return
        self.generate_center_path_and_preview()

    def on_samples_spin(self):
        try:
            self.samples_per_segment = int(self.samples_spin.get())
        except Exception:
            pass
        if self.feature_pts:
            self.generate_center_path_and_preview()

    def toggle_pick_ref(self):
        self._picking_ref = not self._picking_ref
        if self._picking_ref:
            messagebox.showinfo(
                "Pick Reference",
                "Pick mode ON: left-click in preview to choose reference point.\n"
                "Click the button again to cancel.",
            )
        else:
            messagebox.showinfo("Pick Reference", "Pick mode OFF.")

    def redraw_preview(self):
        self.ax.clear()
        self.ax.set_aspect("equal", adjustable="box")
        self.ax.set_title("Preview for Offset for Roller 3")
        self.ax.grid(True)
        if not self.feature_pts:
            self.canvas.draw()
            return

        fx, fy = zip(*self.feature_pts)
        mode = self.display_mode.get()

        # feature
        if mode in ("point_line", "line"):
            self.ax.plot(fx, fy, linewidth=1.2)

        # ghosted full centre path
        if self.center_path_full and mode in ("point_line", "line"):
            cx_all, cy_all = zip(*self.center_path_full)
            self.ax.plot(cx_all, cy_all, linestyle="--", linewidth=1.0, alpha=0.45)

        # lead-in points (centre)
        if self.lead_in_points:
            lx, ly = zip(*self.lead_in_points)
            self.ax.plot(
                lx,
                ly,
                linestyle="--",
                linewidth=1.0,
                color="gray",
                marker="^",
                markersize=6,
            )
            for i, (x, y) in enumerate(self.lead_in_points):
                self.ax.text(x, y, f" L{i+1}", fontsize=7, color="gray")

        # start/end markers
        if self.start_idx is not None:
            sx, sy = self.feature_pts[self.start_idx]
            self.ax.plot(
                sx,
                sy,
                marker="o",
                markersize=8,
                markeredgecolor="green",
                markerfacecolor="none",
            )
            self.ax.text(
                sx,
                sy,
                f" Start #{self.start_idx+1}",
                color="green",
                fontsize=8,
            )
        if self.end_idx is not None:
            ex, ey = self.feature_pts[self.end_idx]
            self.ax.plot(
                ex,
                ey,
                marker="o",
                markersize=8,
                markeredgecolor="red",
                markerfacecolor="none",
            )
            self.ax.text(
                ex, ey, f" End #{self.end_idx+1}", color="red", fontsize=8
            )

        # export reference marker
        if self.export_ref_idx is not None:
            rx, ry = self.feature_pts[self.export_ref_idx]
            self.ax.plot(
                rx,
                ry,
                marker="x",
                markersize=10,
                markeredgecolor="cyan",
                markerfacecolor="none",
            )
            self.ax.text(
                rx,
                ry,
                f" Ref #{self.export_ref_idx+1}",
                color="cyan",
                fontsize=8,
            )

        # region markers
        for (idx, r) in self.region_points:
            if 0 <= idx < len(self.feature_pts):
                fxp, fyp = self.feature_pts[idx]
                self.ax.plot(fxp, fyp, marker="s", markersize=7, color="blue")
                self.ax.text(fxp, fyp, f" r={r:.3g}", fontsize=8)

        # feature vertices + labels
        if mode in ("point_line", "point"):
            for k, (vx, vy) in enumerate(self.feature_pts):
                self.ax.plot(vx, vy, marker=".", markersize=6)
                if self.show_point_numbers.get():
                    self.ax.text(vx, vy, f" {k+1}", fontsize=7, color="blue")

        # hover highlights with vertical offset
        if not self._scrolling:
            try:
                ylim = self.ax.get_ylim()
                dy = (ylim[1] - ylim[0]) * 0.02
            except Exception:
                dy = 0.0

            if self._hover_vertex is not None:
                vx, vy = self.feature_pts[self._hover_vertex]
                self.ax.plot(
                    vx,
                    vy,
                    marker="o",
                    markersize=10,
                    markerfacecolor="none",
                    markeredgewidth=1.5,
                    color="red",
                )
                self.ax.text(
                    vx,
                    vy + dy,
                    f"  V{self._hover_vertex + 1}",
                    fontsize=8,
                    color="red",
                )

            if self._hover_region is not None and 0 <= self._hover_region < len(
                self.region_points
            ):
                ridx, rval = self.region_points[self._hover_region]
                vx, vy = self.feature_pts[ridx]
                self.ax.plot(
                    vx,
                    vy,
                    marker="s",
                    markersize=12,
                    markerfacecolor="none",
                    markeredgewidth=1.5,
                    color="red",
                )
                self.ax.text(
                    vx,
                    vy - dy,
                    f"  R{self._hover_region + 1}: r={rval:g}",
                    fontsize=8,
                    color="red",
                )

        # chosen reference path (tool point)
        if self.ref_offset is not None and self.center_path_full:
            raw_chosen = [
                (x + self.ref_offset[0], y + self.ref_offset[1])
                for x, y in self.center_path_full
            ]
            self.chosen_path = trim_polyline_self_intersections(raw_chosen)
        else:
            self.chosen_path = None

        pf = max(0.0, min(1.0, float(self.preview_frac)))

        # partial/full centre (orange)
        if self.center_path_full and mode in ("point_line", "line"):
            if pf > 0:
                s = cumulative_lengths(self.center_path_full)
                total = s[-1] if s else 0.0
                if total == 0 or pf >= 1:
                    cxp_x, cxp_y = zip(*self.center_path_full)
                    self.ax.plot(
                        cxp_x, cxp_y, linestyle="-", linewidth=2.0, color="orange"
                    )
                else:
                    target = total * pf
                    idx = 0
                    while idx + 1 < len(s) and s[idx + 1] < target:
                        idx += 1
                    partial = self.center_path_full[: idx + 1]
                    if idx + 1 < len(self.center_path_full):
                        t = (target - s[idx]) / max(
                            1e-12, (s[idx + 1] - s[idx])
                        )
                        x0, y0 = self.center_path_full[idx]
                        x1, y1 = self.center_path_full[idx + 1]
                        px = x0 + t * (x1 - x0)
                        py = y0 + t * (y1 - y0)
                        partial = partial + [(px, py)]
                    if partial:
                        cxp_x, cxp_y = zip(*partial)
                        self.ax.plot(
                            cxp_x, cxp_y, linestyle="-", linewidth=2.0, color="orange"
                        )

        # chosen point path (magenta)
        if self.chosen_path and mode in ("point_line", "point"):
            if pf > 0:
                s = cumulative_lengths(self.chosen_path)
                total = s[-1] if s else 0.0
                if total == 0 or pf >= 1:
                    rx_all, ry_all = zip(*self.chosen_path)
                    self.ax.plot(rx_all, ry_all, linewidth=1.8, color="magenta")
                else:
                    target = total * pf
                    idx = 0
                    while idx + 1 < len(s) and s[idx + 1] < target:
                        idx += 1
                    partial = self.chosen_path[: idx + 1]
                    if idx + 1 < len(self.chosen_path):
                        t = (target - s[idx]) / max(
                            1e-12, (s[idx + 1] - s[idx])
                        )
                        x0, y0 = self.chosen_path[idx]
                        x1, y1 = self.chosen_path[idx + 1]
                        px = x0 + t * (x1 - x0)
                        py = y0 + t * (y1 - y0)
                        partial = partial + [(px, py)]
                    if partial:
                        rx_partial, ry_partial = zip(*partial)
                        self.ax.plot(
                            rx_partial, ry_partial, linewidth=1.8, color="magenta"
                        )

        # rolling circle
        if self.center_path_full:
            center_pos = sample_polyline_at_fraction(self.center_path_full, pf)
            if self.center_path_full_radii:
                s = cumulative_lengths(self.center_path_full)
                total = s[-1] if s else 0.0
                if total == 0:
                    rad = self.center_path_full_radii[0]
                else:
                    target_len = total * pf
                    rad = sample_radius_along_by_arclength(
                        self.center_path_full,
                        self.center_path_full_radii,
                        target_len,
                    )
            else:
                rad = self.base_radius
            circle_patch = patches.Circle(
                center_pos, rad, fill=False, linewidth=1.2, edgecolor="black"
            )
            self.ax.add_patch(circle_patch)
            if self.ref_offset is not None:
                tp_x = center_pos[0] + self.ref_offset[0]
                tp_y = center_pos[1] + self.ref_offset[1]
                self.ax.plot(tp_x, tp_y, marker="o", markersize=6, color="black")
                self.ax.plot(
                    [center_pos[0], tp_x],
                    [center_pos[1], tp_y],
                    linewidth=0.8,
                    linestyle=":",
                )

        if mode == "line":
            self._last_offset_points = self.center_path_trimmed or self.center_path_full
        else:
            self._last_offset_points = self.chosen_path or (
                self.center_path_trimmed or self.center_path_full
            )

        if self._initial_view_set and not self._user_has_interacted:
            try:
                self.ax.set_xlim(self._initial_view_xlim)
                self.ax.set_ylim(self._initial_view_ylim)
            except Exception:
                pass
        else:
            if (
                self._user_has_interacted
                and self._user_view_xlim is not None
                and self._user_view_ylim is not None
            ):
                try:
                    self.ax.set_xlim(self._user_view_xlim)
                    self.ax.set_ylim(self._user_view_ylim)
                except Exception:
                    pass
            else:
                try:
                    self.ax.relim()
                    self.ax.autoscale_view()
                    all_x = []
                    all_y = []
                    for line in self.ax.get_lines():
                        xd = line.get_xdata()
                        yd = line.get_ydata()
                        if len(xd):
                            all_x.extend(xd)
                            all_y.extend(yd)
                    if not all_x or not all_y:
                        fx2, fy2 = zip(*self.feature_pts)
                        all_x = list(fx2)
                        all_y = list(fy2)
                    xspan = max(1e-9, max(all_x) - min(all_x))
                    yspan = max(1e-9, max(all_y) - min(all_y))
                    span = max(xspan, yspan)
                    pad = max(
                        self.base_radius,
                        max(self.radii_at_vertices)
                        if self.radii_at_vertices
                        else self.base_radius,
                    ) * 2
                    margin_frac = min(0.45, max(0.01, pad / span))
                    self.ax.margins(margin_frac)
                except Exception:
                    pass

        self.canvas.draw()

    # ---------- Mouse interaction ----------
    def on_mouse_press(self, event):
        if event.inaxes != self.ax:
            return
        if event.button == 1:
            # region mode
            if self._defining_regions:
                if event.xdata is None or event.ydata is None:
                    return
                self.add_region_at_click(event.xdata, event.ydata)
                self.redraw_preview()
                return

            # start/end mode
            if self._setting_start or self._setting_end:
                if event.xdata is None or event.ydata is None:
                    return
                self._set_start_or_end_at_click(event.xdata, event.ydata)
                self.redraw_preview()
                return

            # export reference mode
            if self._setting_export_ref:
                if event.xdata is None or event.ydata is None:
                    return
                self._set_export_ref_at_click(event.xdata, event.ydata)
                return

            # pick reference for tool trace
            if self._picking_ref:
                if event.xdata is None or event.ydata is None:
                    return
                self.pick_reference_point(event)
                self._picking_ref = False
                return

            # lead-in add mode
            if self._adding_lead_in:
                if event.xdata is None or event.ydata is None:
                    return
                self.add_lead_in_point(event.xdata, event.ydata)
                self.redraw_preview()
                return

            # otherwise ignore left-click
            return

        # Right-click -> pan
        if event.button == 3 and event.xdata is not None and event.ydata is not None:
            self._is_panning = True
            self._user_has_interacted = True
            try:
                self._user_view_xlim = self.ax.get_xlim()
                self._user_view_ylim = self.ax.get_ylim()
            except Exception:
                self._user_view_xlim = None
                self._user_view_ylim = None
            self._pan_start_data = (event.xdata, event.ydata)
            self._pan_xlim = self.ax.get_xlim()
            self._pan_ylim = self.ax.get_ylim()

    def on_mouse_release(self, event):
        if event.button == 3:
            self._is_panning = False
            self._pan_start_data = None
            try:
                self._user_view_xlim = self.ax.get_xlim()
                self._user_view_ylim = self.ax.get_ylim()
            except Exception:
                pass

    def on_mouse_move(self, event):
        if self._scrolling:
            return
        if self._is_panning and event.inaxes == self.ax:
            if event.xdata is None or event.ydata is None:
                return
            self._user_has_interacted = True
            x0, y0 = self._pan_start_data
            dx = event.xdata - x0
            dy = event.ydata - y0
            xlim0, xlim1 = self._pan_xlim
            ylim0, ylim1 = self._pan_ylim
            new_x0 = xlim0 - dx
            new_x1 = xlim1 - dx
            new_y0 = ylim0 - dy
            new_y1 = ylim1 - dy
            self.ax.set_xlim(new_x0, new_x1)
            self.ax.set_ylim(new_y0, new_y1)
            try:
                self._user_view_xlim = (new_x0, new_x1)
                self._user_view_ylim = (new_y0, new_y1)
            except Exception:
                pass
            self.canvas.draw_idle()
            return

        if (
            event.inaxes == self.ax
            and event.xdata is not None
            and event.ydata is not None
            and self.feature_pts
        ):
            xlim = self.ax.get_xlim()
            xrange = abs(xlim[1] - xlim[0]) if xlim else 1.0
            threshold = xrange * 0.018
            mx, my = event.xdata, event.ydata

            nearest_idx = None
            nearest_d = float("inf")
            for i, (x, y) in enumerate(self.feature_pts):
                d = math.hypot(x - mx, y - my)
                if d < nearest_d:
                    nearest_d = d
                    nearest_idx = i
            new_hover_vertex = nearest_idx if nearest_d <= threshold else None

            hover_region = None
            if self.region_points:
                nearest_rd = float("inf")
                nearest_ridx = None
                for j, (vidx, rval) in enumerate(self.region_points):
                    vx, vy = self.feature_pts[vidx]
                    d = math.hypot(vx - mx, vy - my)
                    if d < nearest_rd:
                        nearest_rd = d
                        nearest_ridx = j
                if nearest_rd <= threshold:
                    hover_region = nearest_ridx

            if (
                new_hover_vertex != self._hover_vertex
                or hover_region != self._hover_region
            ):
                self._hover_vertex = new_hover_vertex
                self._hover_region = hover_region
                self.redraw_preview()

    def on_scroll(self, event):
        if event.inaxes != self.ax or event.xdata is None or event.ydata is None:
            return
        self._user_has_interacted = True
        self._scrolling = True
        if self._scroll_after_id is not None:
            try:
                self.root.after_cancel(self._scroll_after_id)
            except Exception:
                pass
            self._scroll_after_id = None

        def _end_scroll():
            self._scrolling = False
            self._scroll_after_id = None
            try:
                self._user_view_xlim = self.ax.get_xlim()
                self._user_view_ylim = self.ax.get_ylim()
            except Exception:
                pass
            self.redraw_preview()

        self._scroll_after_id = self.root.after(180, _end_scroll)

        if event.button == "up":
            scale = 1.0 / 1.2
        elif event.button == "down":
            scale = 1.2
        else:
            return

        xdata, ydata = event.xdata, event.ydata
        xlim = self.ax.get_xlim()
        ylim = self.ax.get_ylim()
        new_width = (xlim[1] - xlim[0]) * scale
        new_height = (ylim[1] - ylim[0]) * scale
        relx = (
            (xdata - xlim[0]) / (xlim[1] - xlim[0])
            if (xlim[1] - xlim[0]) != 0
            else 0.5
        )
        rely = (
            (ydata - ylim[0]) / (ylim[1] - ylim[0])
            if (ylim[1] - ylim[0]) != 0
            else 0.5
        )
        new_x0 = xdata - new_width * relx
        new_x1 = new_x0 + new_width
        new_y0 = ydata - new_height * rely
        new_y1 = new_y0 + new_height
        self.ax.set_xlim(new_x0, new_x1)
        self.ax.set_ylim(new_y0, new_y1)
        try:
            self._user_view_xlim = (new_x0, new_x1)
            self._user_view_ylim = (new_y0, new_y1)
        except Exception:
            pass
        self.canvas.draw_idle()

    # ---------- Reference point picking (tool trace point) ----------
    
    def clear_start_end(self):
        if not messagebox.askyesno(
            "Confirm Clear",
            "Do you really want to clear the Start and End points?"
        ):
            return

        self.start_idx = None
        self.end_idx = None

        self.start_label.config(text="Start: (not set)")
        self.end_label.config(text="End: (not set)")

        self.center_path_full = None
        self.center_path_trimmed = None
        self._last_offset_points = None
        self.preview_frac = 0.0

        self.disable_ui()
        self.start_point_button.config(state=tk.NORMAL)
        self.end_point_button.config(state=tk.DISABLED)
        self.clear_start_end_button.config(state=tk.DISABLED)

        self.redraw_preview()

    def pick_reference_point(self, event):
        if not self.center_path_full or not self.center_path_full_radii:
            return
        if event.xdata is None or event.ydata is None:
            return
        start_cx, start_cy = self.center_path_full[0]
        clicked_x, clicked_y = event.xdata, event.ydata
        ox = clicked_x - start_cx
        oy = clicked_y - start_cy
        self.ref_offset = (ox, oy)
        self.preview_scale.set(int(self.preview_frac * 100))
        self.redraw_preview()

    def on_preview_slider(self, val):
        try:
            v = float(val)
        except Exception:
            v = 0.0
        self.preview_frac = max(0.0, min(1.0, v / 100.0))
        self.redraw_preview()

if __name__ == "__main__":
    root = tk.Tk()

# ---- AUTO-CENTER GUI PATCH ----
# Center entire GUI on screen

root.update_idletasks()
screen_w = root.winfo_screenwidth()
screen_h = root.winfo_screenheight()

root.grid_rowconfigure(0, weight=1)
root.grid_columnconfigure(0, weight=1)

try:
    main_container = tk.Frame(root)
    main_container.grid(row=0, column=0, sticky="nsew")
    main_container.grid_rowconfigure(0, weight=1)
    main_container.grid_columnconfigure(0, weight=1)
except Exception:
    main_container = root
# ---- END AUTO-CENTER GUI PATCH ----

# ---- Force borderless fullscreen & always-on-top ----
root.overrideredirect(True)
root.attributes("-topmost", True)
root.update_idletasks()
screen_w = root.winfo_screenwidth()
screen_h = root.winfo_screenheight()
root.geometry(f"{screen_w}x{screen_h}+0+0")

app = App(root)
root.mainloop()