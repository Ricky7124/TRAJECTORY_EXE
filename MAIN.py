
import tkinter as tk

def confirm_and_save_parameters(project, entries):
    if not project:
        return
    if not messagebox.askyesno('Confirm', 'Save parameter changes to JSON?'):
        return
    params = project.get('parameters', {})
    for k, ent in entries.items():
        try:
            params[k] = float(ent.get())
        except ValueError:
            pass
    project['parameters'] = params
    try:
        with open(project.get('path'), 'w', encoding='utf-8') as f:
            json.dump(project, f, indent=4)
        messagebox.showinfo('Saved', 'Parameters saved successfully.')
    except Exception as e:
        messagebox.showerror('Save Error', str(e))
import re
import ast
import os
import shutil
import json
import subprocess
import sys
from tkinter import font, messagebox, simpledialog

def confirm_and_save_parameters(project, entries):
    if not project:
        return

    # resolve project path safely from CURRENT_JSON
    try:
        with open(CURRENT_JSON, "r", encoding="utf-8") as f:
            current = json.load(f)
        project_path = current.get("path")
    except Exception:
        project_path = None

    if not project_path:
        messagebox.showerror("Save Error", "No active project path found.")
        return

    # validate all parameters are numeric before saving
    new_params = {}
    for k, ent in entries.items():
        val = ent.get().strip()
        try:
            new_params[k] = float(val)
        except ValueError:
            messagebox.showerror(
                "Invalid Value",
                f"Parameter '{k}' must be numeric."
            )
            return

    if not messagebox.askyesno("Confirm", "Save parameter changes to JSON?"):
        return

    project["parameters"] = new_params

    try:
        with open(project_path, "w", encoding="utf-8") as f:
            json.dump(project, f, indent=4)
        messagebox.showinfo("Saved", "Parameters saved successfully.")
    except Exception as e:
        messagebox.showerror("Save Error", str(e))



# ---------------- PIPELINE ORDER (AUTHORITATIVE) ----------------
PIPELINE_ORDER = [
    "Profile POLN",
    "Offset 3",
    "Offset 2",
    "Offset 1",
    "Path 3",
    "Path 2",
    "Path 1",
    "GCODE 3",
    "GCODE 2",
    "GCODE 1",
]

def confirm_dependency_wipe():
    if not messagebox.askyesno(
        "Warning",
        "Any changes made to previous settings will result in deletion of dependent data.\n\nAre you sure?"
    ):
        return False
    if not messagebox.askyesno(
        "Final Confirmation",
        "All dependent data will be permanently deleted.\n\nIs it okay?"
    ):
        return False
    return True

def prune_dependent_files(edited_key):
    project = load_active_project()
    if not project or edited_key not in PIPELINE_ORDER:
        return True

    files = project.get("files", {})
    idx = PIPELINE_ORDER.index(edited_key)
    downstream = PIPELINE_ORDER[idx + 1:]

    if any(k in files for k in downstream):
        if not confirm_dependency_wipe():
            return False
        for k in downstream:
            files.pop(k, None)
        with open(selected_config_path, "w", encoding="utf-8") as f:
            json.dump(project, f, indent=4)
    return True

def guarded_launch(key, fn):
    if prune_dependent_files(key):
        fn()


# ---------------- AUTHORITATIVE CONDITION (Profile-style) ----------------
def check_condition(required_keys):
    if not os.path.isfile(CURRENT_JSON):
        return False
    try:
        with open(CURRENT_JSON, "r", encoding="utf-8") as f:
            current = json.load(f)
        project_path = current.get("path")
        if not project_path or not os.path.isfile(project_path):
            return False
        with open(project_path, "r", encoding="utf-8") as f:
            project = json.load(f)
        files = project.get("files", {})
        if not isinstance(files, dict):
            return False
        for key in required_keys:
            if not files.get(key):
                return False
        return True
    except Exception:
        return False

BASE_REQ = ["Mandril", "Profile", "Roller 1", "Roller 2", "Roller 3"]
REQ = {
    "profile_define": BASE_REQ,
    "offset_reference": BASE_REQ + ["Profile POLN"],
    "offset_3": BASE_REQ + ["Profile POLN"],
    "offset_2": BASE_REQ + ["Profile POLN", "Offset 3"],
    "offset_1": BASE_REQ + ["Profile POLN", "Offset 2"],
    "roller_path": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1"],
    "path_3": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1"],
    "path_2": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1", "Path 3"],
    "path_1": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1", "Path 3", "Path 2"],
    "interpolator": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1", "Path 3", "Path 2", "Path 1"],
    "gcode_3": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1", "Path 3", "Path 2", "Path 1"],
    "gcode_2": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1", "Path 3", "Path 2", "Path 1", "GCODE 3"],
    "gcode_1": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1", "Path 3", "Path 2", "Path 1", "GCODE 3", "GCODE 2"],
}

# ---------------- PATHS ----------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIGS_DIR = os.path.join(BASE_DIR, "configs")
PROJECTS_DIR = os.path.join(CONFIGS_DIR, "project")
CURRENT_DIR = os.path.join(CONFIGS_DIR, "config")
CURRENT_JSON = os.path.join(CURRENT_DIR, "current.json")
TOOLCONFIG_PATH = os.path.join(BASE_DIR, "toolconfig.py")

OFFSETREF3_PATH = os.path.join(BASE_DIR, "OFFSETREF3.py")
OFFSETREF2_PATH = os.path.join(BASE_DIR, "OFFSETREF2.py")
OFFSETREF1_PATH = os.path.join(BASE_DIR, "OFFSETREF1.py")

TANPATH3_PATH = os.path.join(BASE_DIR, "TANPATH3.py")
TANPATH2_PATH = os.path.join(BASE_DIR, "TANPATH2.py")
TANPATH1_PATH = os.path.join(BASE_DIR, "TANPATH1.py")

RELATIVECOORDS3_PATH = os.path.join(BASE_DIR, "RELATIVECOORDS3.py")
RELATIVECOORDS2_PATH = os.path.join(BASE_DIR, "RELATIVECOORDS2.py")
RELATIVECOORDS1_PATH = os.path.join(BASE_DIR, "RELATIVECOORDS1.py")


def launch_relative3():
    if not os.path.isfile(RELATIVECOORDS3_PATH):
        messagebox.showerror("Error", "RELATIVECOORDS3.py not found")
        return
    subprocess.Popen([sys.executable, RELATIVECOORDS3_PATH])
    root.after(2000, root.destroy)


def launch_relative2():
    if not os.path.isfile(RELATIVECOORDS2_PATH):
        messagebox.showerror("Error", "RELATIVECOORDS2.py not found")
        return
    subprocess.Popen([sys.executable, RELATIVECOORDS2_PATH])
    root.after(2000, root.destroy)

def launch_relative1():
    if not os.path.isfile(RELATIVECOORDS1_PATH):
        messagebox.showerror("Error", "RELATIVECOORDS1.py not found")
        return
    subprocess.Popen([sys.executable, RELATIVECOORDS1_PATH])
    root.after(2000, root.destroy)


def launch_offset3():
    if not os.path.isfile(OFFSETREF3_PATH):
        messagebox.showerror("Error", "OFFSETREF3.py not found")
        return
    subprocess.Popen([sys.executable, OFFSETREF3_PATH])
    root.after(2000, root.destroy)

def launch_offset2():
    if not os.path.isfile(OFFSETREF2_PATH):
        messagebox.showerror("Error", "OFFSETREF2.py not found")
        return
    subprocess.Popen([sys.executable, OFFSETREF2_PATH])
    root.after(2000, root.destroy)

def launch_offset1():
    if not os.path.isfile(OFFSETREF1_PATH):
        messagebox.showerror("Error", "OFFSETREF1.py not found")
        return
    subprocess.Popen([sys.executable, OFFSETREF1_PATH])
    root.after(2000, root.destroy)


def launch_tanpath1():
    if not os.path.isfile(TANPATH1_PATH):
        messagebox.showerror("Error", f"TANPATH1.py not found:\n{TANPATH1_PATH}")
        return
    subprocess.Popen([sys.executable, TANPATH1_PATH], cwd=BASE_DIR)
    root.after(2000, root.destroy)


def launch_tanpath2():
    if not os.path.isfile(TANPATH2_PATH):
        messagebox.showerror("Error", f"TANPATH2.py not found:\n{TANPATH2_PATH}")
        return
    subprocess.Popen([sys.executable, TANPATH2_PATH], cwd=BASE_DIR)
    root.after(2000, root.destroy)


def launch_tanpath3():
    if not os.path.isfile(TANPATH3_PATH):
        messagebox.showerror("Error", f"TANPATH3.py not found:\n{TANPATH3_PATH}")
        return
    subprocess.Popen([sys.executable, TANPATH3_PATH], cwd=BASE_DIR)
    root.after(2000, root.destroy)




# ---------------- PROFILE DETAIL LAUNCH ----------------
LINE2PNT2POLN_PATH = os.path.join(BASE_DIR, "LINE2PNT2POLN.py")

def launch_profile_detail():
    if not os.path.isfile(LINE2PNT2POLN_PATH):
        messagebox.showerror("Error", "LINE2PNT2POLN.py not found")
        return
    subprocess.Popen([sys.executable, LINE2PNT2POLN_PATH])
    root.after(2000, root.destroy)


os.makedirs(CURRENT_DIR, exist_ok=True)


# ---------------- TOOLCFG MENU STATE (AUTHORITATIVE: CURRENT_JSON) ----------------
def refresh_toolcfg_menu_state():
    try:
        if os.path.isfile(CURRENT_JSON):
            with open(CURRENT_JSON, "r", encoding="utf-8") as f:
                current = json.load(f)
            path = current.get("path")
            if path and os.path.isfile(path):
                toolcfg_menu.entryconfig("Edit Parameters", state="normal")
                return
    except Exception:
        pass
    try:
        toolcfg_menu.entryconfig("Edit Parameters", state="disabled")
    except Exception:
        pass

# ---------------- CURRENT.JSON HELPERS ----------------
def _clear_current_json():
    os.makedirs(os.path.dirname(CURRENT_JSON), exist_ok=True)
    with open(CURRENT_JSON, 'w', encoding='utf-8') as f:
        json.dump({"name": "", "path": ""}, f, indent=4)

def _set_current_json(name, path):
    os.makedirs(os.path.dirname(CURRENT_JSON), exist_ok=True)
    with open(CURRENT_JSON, 'w', encoding='utf-8') as f:
        json.dump({"name": name, "path": path}, f, indent=4)

def _boot_sync_from_current_json():

    if not os.path.isfile(CURRENT_JSON):
        return None, None
    try:
        with open(CURRENT_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
        name = data.get("name", "")
        path = data.get("path", "")
        if name and path:
            return name, path
    except Exception:
        pass
    return None, None

# ---------------- TOOLCONFIG CONDITION (UNCHANGED) ----------------
REQUIRED_TOOLCONFIG_FILES = [
    "Mandril",
    "Profile",
    "Roller 1",
    "Roller 2",
    "Roller 3",
]

def check_toolconfig_condition():
    if not os.path.isfile(CURRENT_JSON):
        return False
    try:
        with open(CURRENT_JSON, "r", encoding="utf-8") as f:
            current = json.load(f)

        project_path = current.get("path")
        if not project_path or not os.path.isfile(project_path):
            return False

        with open(project_path, "r", encoding="utf-8") as f:
            project = json.load(f)

        files = project.get("files", {})
        if not isinstance(files, dict):
            return False

        for key in REQUIRED_TOOLCONFIG_FILES:
            if not files.get(key):
                return False

        return True
    except Exception:
        return False

# ---------------- PROJECT LOADER (NEW) ----------------
def load_active_project():
    try:
        with open(CURRENT_JSON, "r", encoding="utf-8") as f:
            current = json.load(f)
        path = current.get("path")
        if not path or not os.path.isfile(path):
            return None
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None

def has_required_entries(project, required):
    if not project:
        return False
    files = project.get("files", {})
    if not isinstance(files, dict):
        return False
    return all(files.get(k) for k in required)

# ---------------- DEPENDENCIES ----------------
BASE_REQ = ["Mandril", "Profile", "Roller 1", "Roller 2", "Roller 3"]

REQ = {
    "profile_define": BASE_REQ,
    "offset_reference": BASE_REQ + ["Profile POLN"],

    "offset_3": BASE_REQ + ["Profile POLN"],
    "offset_2": BASE_REQ + ["Profile POLN", "Offset 3"],
    "offset_1": BASE_REQ + ["Profile POLN", "Offset 2"],

    "roller_path": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1"],

    "path_3": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1"],
    "path_2": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1", "Path 3"],
    "path_1": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1", "Path 3", "Path 2"],

    "interpolator": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1",
                                "Path 3", "Path 2", "Path 1"],

    "gcode_3": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1",
                           "Path 3", "Path 2", "Path 1"],

    "gcode_2": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1",
                           "Path 3", "Path 2", "Path 1", "GCODE 3"],

    "gcode_1": BASE_REQ + ["Profile POLN", "Offset 3", "Offset 2", "Offset 1",
                           "Path 3", "Path 2", "Path 1", "GCODE 3", "GCODE 2"],
}

# ---------------- WINDOW ----------------
root = tk.Tk()
root.attributes('-fullscreen', True)
root.attributes('-topmost', True)
root.after(100, lambda: root.attributes('-topmost', False))

sw = root.winfo_screenwidth()
sh = root.winfo_screenheight()
root.geometry(f"{sw}x{sh}+0+0")
root.configure(bg="#C0C0C0")
root.protocol("WM_DELETE_WINDOW", lambda: None)

# ---------------- FONTS ----------------
def get_font(size, bold=False):
    for fam in ("Tahoma", "Verdana", "Segoe UI", "Arial"):
        try:
            return font.Font(family=fam, size=size,
                             weight="bold" if bold else "normal")
        except:
            continue
    return font.Font(size=size)

base = max(10, sh // 90)
classic_font = get_font(base)
title_font = get_font(base + 3, True)

# ---------------- STATE ----------------
project_map = {}
config_name = tk.StringVar(value="CONFIG: NONE")

_boot_name, _boot_path = _boot_sync_from_current_json()
if _boot_name and _boot_path:
    selected_config_name = _boot_name
    selected_config_path = _boot_path
    config_name.set(f"CONFIG: {_boot_name}")
else:
    selected_config_path = None
    selected_config_name = None


















# ---------------- PARAMETER VIEWER (JSON: parameters, STRING->FLOAT) ----------------
def load_tool_parameters():
    project = load_active_project()
    if not project:
        return {}

    raw = project.get("parameters")
    if not isinstance(raw, dict):
        return {}

    params = {}
    for k, v in raw.items():
        # accept numbers or numeric strings
        if isinstance(v, (int, float)):
            params[k] = float(v)
        elif isinstance(v, str):
            try:
                params[k] = float(v.strip())
            except ValueError:
                pass

    return params






# ---------------- RIGHT SIDE PARAMETER PANEL (FIXED) ----------------
tool_param_frame = None

def show_tool_parameters():
    global tool_param_frame
    project = load_active_project()
    if not project:
        return
    params = project.get("parameters", {})
    # --- editing state ---
    _editing_key = {'key': None}
    _param_entries = {}
    _param_edit_buttons = {}
    if not isinstance(params, dict):
        params = {}


    # destroy old panel to force refresh
    if tool_param_frame and tool_param_frame.winfo_exists():
        tool_param_frame.destroy()

    tool_param_frame = tk.Frame(
        root,
        bg="#D8D8D8",
        relief="groove",
        bd=2
    )
    tool_param_frame.place(relx=0.70, rely=0.05, relwidth=0.28, relheight=0.90)
    # --- bottom button bar (inside parameter window) ---
    bottom_bar = tk.Frame(tool_param_frame, bg=tool_param_frame.cget('bg'))
    bottom_bar.pack(side='bottom', fill='x', pady=8)

    tk.Button(
        bottom_bar,
        text='Save Changes',
        font=classic_font,
        command=lambda: confirm_and_save_parameters(load_active_project(), _param_entries)
    ).pack(side='right', padx=6)

    tk.Button(
        bottom_bar,
        text='Close',
        font=classic_font,
        command=lambda: tool_param_frame.destroy()
    ).pack(side='right', padx=6)

    tk.Label(
        tool_param_frame,
        text="JSON PARAMETERS",
        font=title_font,
        bg="#D8D8D8"
    ).pack(fill="x", pady=6)


    # DEBUG COUNT (critical visibility)
    tk.Label(
        tool_param_frame,
        font=classic_font,
        bg="#D8D8D8"
    ).pack(fill="x", pady=(0,6))

    body = tk.Frame(tool_param_frame, bg="#D8D8D8")
    body.pack(fill="both", expand=True, padx=6)

    
    for key, value in params.items():

        def _validate_numeric(event, entry):
            val = entry.get().strip()
            try:
                float(val)
                entry.config(fg="black")
                return True
            except ValueError:
                entry.config(fg="red")
                return False

        def _toggle_edit(k):
            if _editing_key['key'] is None:
                _editing_key['key'] = k
            elif _editing_key['key'] == k:
                if not _validate_numeric(None, _param_entries[k]):
                    return
                # exiting edit mode
                _editing_key['key'] = None
            for kk, ent in _param_entries.items():
                ent.config(state='normal' if kk == _editing_key['key'] else 'disabled')
            for kk, btn in _param_edit_buttons.items():
                btn.config(state='normal' if kk == _editing_key['key'] else 'disabled')
            if _editing_key['key'] is None:
                for btn in _param_edit_buttons.values():
                    btn.config(state='normal')
        row = tk.Frame(body, bg="#D8D8D8")
        row.pack(fill="x", pady=2)
        tk.Label(
            row,
            text=key,
            font=classic_font,
            width=8,
            anchor="w",
            bg="#D8D8D8"
        ).pack(side="left")
        ent = tk.Entry(row, font=classic_font, width=10)
        ent.bind('<KeyRelease>', lambda e, en=ent: _validate_numeric(e, en))
        ent.insert(0, str(value))
        ent.config(state='disabled')
        _param_entries[key] = ent
        ent.pack(side="right", padx=4)
        edit_btn = tk.Button(row, text='Edit', font=classic_font, command=lambda k=key: _toggle_edit(k))
        edit_btn.pack(side='right')
        _param_edit_buttons[key] = edit_btn

    # ---- Parameter descriptions ----
    desc_text = (
        "D1 : Distance from Roller Spindle Z-Zero to Base\n"
        "D2 : Distance from Mandril Z-Zero to Base\n"
        "D3 : Distance from Mandril X-Zero to Roller Spindle X-Zero\n"
        "D4 : Distance from Roller Spindle Z-Zero to Roller Top\n"
        "R1 : Radius of Roller\n"
        "R2 : Radius of Roller Working Tip"
    )

    tk.Label(
        tool_param_frame,
        text=desc_text,
        font=classic_font,
        justify="left",
        anchor="w",
        bg="#D8D8D8",
        relief="sunken",
        bd=1,
        padx=6,
        pady=6
    ).pack(fill="x", padx=6, pady=(10, 6))


    if not params:
        tk.Label(
            body,
            font=classic_font,
            fg="red",
            bg="#D8D8D8"
        ).pack(pady=10)

    tk.Button(
        tool_param_frame,
        text="Close",
        font=classic_font,
        command=lambda: tool_param_frame.destroy()
    ).pack(pady=6)

# ---------------- ACTIONS ----------------


def launch_toolconfig():
    if not os.path.isfile(TOOLCONFIG_PATH):
        messagebox.showerror("Error", "toolconfig.py not found")
        return
    subprocess.Popen([sys.executable, TOOLCONFIG_PATH])
    root.after(2000, root.destroy)

def disable_all_buttons(widget):
    try:
        widget.config(state="disabled")
    except Exception:
        pass
    for child in widget.winfo_children():
        disable_all_buttons(child)

def confirm_exit():
    if messagebox.askyesno("Confirm Exit", "Exit to desktop?"):
        disable_all_buttons(root)
        root.update_idletasks()
        _clear_current_json()
        root.after(2000, root.destroy)

def _load_configs():
    global selected_config_path, selected_config_name
    simple_list.delete(0, "end")
    project_map.clear()
    selected_config_path = None
    selected_config_name = None
    select_btn.config(state="disabled")
    refresh_toolcfg_menu_state()

    if not os.path.isdir(PROJECTS_DIR):
        return

    for root_dir, _, files in os.walk(PROJECTS_DIR):
        for f in files:
            if f.lower().endswith(".json"):
                name = os.path.splitext(f)[0]
                full = os.path.join(root_dir, f)
                project_map[name] = full
                simple_list.insert("end", name)

def _clear_configs():
    global selected_config_path, selected_config_name
    simple_list.delete(0, "end")
    selected_config_path = None
    selected_config_name = None
    config_name.set("CONFIG: NONE")
    select_btn.config(state="disabled")
    _clear_current_json()
    refresh_button_states()

def _on_list_select(event):
    global selected_config_path, selected_config_name
    sel = simple_list.curselection()
    if not sel:
        return
    name = simple_list.get(sel[0])
    selected_config_name = name
    selected_config_path = project_map.get(name)
    select_btn.config(state="normal")

def _confirm_selected_config():
    refresh_toolcfg_menu_state()
    if not selected_config_path:
        return
    _set_current_json(selected_config_name, selected_config_path)
    config_name.set(f"CONFIG: {selected_config_name}")
    refresh_button_states()
    refresh_toolcfg_menu_state()

# ---------------- LAYOUT ----------------
container = tk.Frame(root, bg="#C0C0C0")
container.place(relx=0.5, rely=0.5, anchor="center")

cfg = tk.Label(container, textvariable=config_name,
               font=classic_font, relief="sunken", bd=2, bg="#C0C0C0")
cfg.pack(fill="x", padx=20, pady=(10,5))

tk.Label(container, text="FLOW FORGING: ROLLER TRAJECTORY GENERATOR",
         font=title_font, relief="sunken", bd=2,
         bg="#C0C0C0").pack(fill="x", padx=20, pady=(5,15))

btn_frame = tk.Frame(container, bg="#C0C0C0", relief="groove", bd=2)
btn_frame.pack(padx=40, pady=10)


# ---------------- DELETE CONFIG ----------------
def _delete_selected_config():
    global selected_config_path, selected_config_name
    if not selected_config_path or not os.path.isfile(selected_config_path):
        messagebox.showwarning("Delete Config", "No config selected.")
        return
    if not messagebox.askyesno(
        "Confirm Delete",
        f"Permanently delete config '{selected_config_name}'?"
    ):
        return

    # second confirmation: require typing config name
    typed = simpledialog.askstring(
        "Confirm Deletion",
        f"Type the config name to confirm deletion:\n\n{selected_config_name}"
    )
    if typed is None or typed.strip() != selected_config_name:
        messagebox.showwarning(
            "Deletion Cancelled",
            "Config name did not match. Deletion aborted."
        )
        return
    # delete entire config folder to remove all data dependency
    config_dir = os.path.dirname(selected_config_path)
    try:
        if os.path.isdir(config_dir):
            shutil.rmtree(config_dir)
        else:
            os.remove(selected_config_path)
    except Exception as e:
        messagebox.showerror("Delete Failed", str(e))
        return
    selected_config_path = None
    selected_config_name = None
    config_name.set("CONFIG: NONE")
    _clear_current_json()
    _load_configs()
    refresh_button_states()
    refresh_toolcfg_menu_state()
    messagebox.showinfo("Deleted", "Config deleted successfully.")

# ---------------- BUTTON STYLES ----------------
btn_style = dict(font=classic_font, width=28,
                 relief="raised", bd=3,
                 bg="#E0E0E0", activebackground="#D0D0D0")

menu_style = dict(tearoff=0, font=classic_font, bg="#E0E0E0")


# ---------------- LIST ----------------
# ---------------- LIST (WITH SCROLLBAR) ----------------
list_container = tk.Frame(container, bg="#C0C0C0")
list_container.pack(fill="x", padx=40, pady=(10, 5))

list_scroll = tk.Scrollbar(list_container, orient="vertical")
list_scroll.pack(side="right", fill="y")

simple_list = tk.Listbox(
    list_container,
    height=6,
    font=classic_font,
    yscrollcommand=list_scroll.set
)
simple_list.pack(side="left", fill="both", expand=True)
list_scroll.config(command=simple_list.yview)
simple_list.bind("<<ListboxSelect>>", _on_list_select)

list_btn_frame = tk.Frame(container, bg="#C0C0C0")
list_btn_frame.pack(padx=40, pady=(5, 10))

tk.Button(list_btn_frame, text="Load Configs",
          font=classic_font, width=18,
          command=_load_configs).pack(side="left", padx=6)

tk.Button(list_btn_frame, text="Clear Configs",
    font=classic_font, width=18,
    command=_clear_configs
    ).pack(side="left", padx=6)

select_btn = tk.Button(btn_frame, text="Select Config",
                       state="disabled",
                       command=_confirm_selected_config,
                       **btn_style)
select_btn.pack(pady=5)

tk.Button(
    list_btn_frame,
    text='Delete Config',
    font=classic_font, width=18,
    command=_delete_selected_config
).pack(side='left', padx=6)










# ---------------- TOOL CONFIG DROPDOWN (FINAL) ----------------
toolcfg_btn = tk.Menubutton(btn_frame, text="Tool Config", **btn_style)
toolcfg_menu = tk.Menu(toolcfg_btn, **menu_style)

toolcfg_menu.add_command(
    label="Tool Config",
    command=launch_toolconfig
)

toolcfg_menu.add_command(
    label="Edit Parameters",
    command=show_tool_parameters,
    state="disabled"
)

toolcfg_btn.configure(menu=toolcfg_menu)
toolcfg_btn.pack(pady=5)

# sync Edit Parameters state after menu creation
refresh_toolcfg_menu_state()



def menu_button(text, items):
    mb = tk.Menubutton(btn_frame, text=text, **btn_style)
    m = tk.Menu(mb, **menu_style)
    for i in items:
        m.add_command(label=i)
    mb.configure(menu=m)
    mb.pack(pady=5)
    return mb, m


profile_btn = tk.Button(btn_frame, text="Profile Detail", command=lambda: guarded_launch("Profile POLN", launch_profile_detail), **btn_style)
profile_btn.pack(pady=5)

offset_btn, offset_menu = menu_button("Offset Reference", ["Offset 3", "Offset 2", "Offset 1"])
roller_btn, path_menu = menu_button("Roller Path", ["Path 3", "Path 2", "Path 1"])
interp_btn, gcode_menu = menu_button("Interpolator", ["GCODE 3", "GCODE 2", "GCODE 1"])
offset_menu.entryconfig("Offset 3", command=lambda: guarded_launch("Offset 3", launch_offset3))
offset_menu.entryconfig("Offset 2", command=lambda: guarded_launch("Offset 2", launch_offset2))
offset_menu.entryconfig("Offset 1", command=lambda: guarded_launch("Offset 1", launch_offset1))
path_menu.entryconfig("Path 3", command=lambda: guarded_launch("Path 3", launch_tanpath3))
path_menu.entryconfig("Path 2", command=lambda: guarded_launch("Path 2", launch_tanpath2))
path_menu.entryconfig("Path 1", command=lambda: guarded_launch("Path 1", launch_tanpath1))
gcode_menu.entryconfig("GCODE 3", command=lambda: guarded_launch("GCODE 3", launch_relative3))
gcode_menu.entryconfig("GCODE 2", command=lambda: guarded_launch("GCODE 2", launch_relative2))
gcode_menu.entryconfig("GCODE 1", command=lambda: guarded_launch("GCODE 1", launch_relative1))


tk.Button(btn_frame, text="EXIT",
          command=confirm_exit, **btn_style).pack(pady=10)

# ---------------- STATE REFRESH ----------------

def refresh_button_states():
    try:
        profile_btn.config(state="normal" if check_condition(REQ["profile_define"]) else "disabled")
    except Exception:
        pass
    try:
        offset_btn.config(state="normal" if check_condition(REQ["offset_reference"]) else "disabled")
    except Exception:
        pass
    try:
        roller_btn.config(state="normal" if check_condition(REQ["roller_path"]) else "disabled")
    except Exception:
        pass
    try:
        interp_btn.config(state="normal" if check_condition(REQ["interpolator"]) else "disabled")
    except Exception:
        pass

    for lbl, key in [("Offset 3","offset_3"),("Offset 2","offset_2"),("Offset 1","offset_1")]:
        try:
            offset_menu.entryconfig(lbl, state="normal" if check_condition(REQ[key]) else "disabled")
        except Exception:
            pass

    for lbl, key in [("Path 3","path_3"),("Path 2","path_2"),("Path 1","path_1")]:
        try:
            path_menu.entryconfig(lbl, state="normal" if check_condition(REQ[key]) else "disabled")
        except Exception:
            pass

    for lbl, key in [("GCODE 3","gcode_3"),("GCODE 2","gcode_2"),("GCODE 1","gcode_1")]:
        try:
            gcode_menu.entryconfig(lbl, state="normal" if check_condition(REQ[key]) else "disabled")
        except Exception:
            pass
    profile_btn.config(state="normal" if check_condition(REQ["profile_define"]) else "disabled")
    offset_btn.config(state="normal" if check_condition(REQ["offset_reference"]) else "disabled")
    roller_btn.config(state="normal" if check_condition(REQ["roller_path"]) else "disabled")
    interp_btn.config(state="normal" if check_condition(REQ["interpolator"]) else "disabled")

    offset_menu.entryconfig("Offset 3", state="normal" if check_condition(REQ["offset_3"]) else "disabled")
    offset_menu.entryconfig("Offset 2", state="normal" if check_condition(REQ["offset_2"]) else "disabled")
    offset_menu.entryconfig("Offset 1", state="normal" if check_condition(REQ["offset_1"]) else "disabled")

    path_menu.entryconfig("Path 3", state="normal" if check_condition(REQ["path_3"]) else "disabled")
    path_menu.entryconfig("Path 2", state="normal" if check_condition(REQ["path_2"]) else "disabled")
    path_menu.entryconfig("Path 1", state="normal" if check_condition(REQ["path_1"]) else "disabled")

    gcode_menu.entryconfig("GCODE 3", state="normal" if check_condition(REQ["gcode_3"]) else "disabled")
    gcode_menu.entryconfig("GCODE 2", state="normal" if check_condition(REQ["gcode_2"]) else "disabled")
    gcode_menu.entryconfig("GCODE 1", state="normal" if check_condition(REQ["gcode_1"]) else "disabled")

# initial state
refresh_button_states()

# original footer
tk.Label(root, text="Ready", anchor="w",
         relief="sunken", bd=2, bg="#C0C0C0",
         font=classic_font).pack(side="bottom", fill="x")




# ---------------- BRAND IMAGE (BOTTOM-RIGHT, NON-INTERACTIVE) ----------------
try:
    from PIL import Image, ImageTk

    logo_path = os.path.join(BASE_DIR, "resource", "poonam_designs.png")
    if os.path.isfile(logo_path):
        logo_img = Image.open(logo_path)

        # scale image relative to screen width (25%)
        max_width = int(sw * 0.25)
        scale = min(1.0, max_width / logo_img.width)
        logo_img = logo_img.resize(
            (
                int(logo_img.width * scale),
                int(logo_img.height * scale)
            ),
            Image.LANCZOS
        )

        logo_tk = ImageTk.PhotoImage(logo_img)

        # --- TEXT ABOVE LOGO ---
        top_text = tk.Label(
            root,
            text="A property of",
            font=("Segoe UI", 10),
            bg="#C0C0C0",
            fg="black"
        )
        top_text.place(
            relx=0.52,
            rely=1.0,
            anchor="s",
            x=-20,
            y=-70 - logo_img.height - 0
        )

        # --- LOGO ---
        logo_label = tk.Label(
            root,
            image=logo_tk,
            bg="#C0C0C0",
            bd=0
        )
        logo_label.image = logo_tk  # keep reference
        logo_label.place(
            relx=0.52,
            rely=1.0,
            anchor="s",
            x=-20,
            y=-70
        )

        # --- TEXT BELOW LOGO ---
        bottom_text = tk.Label(
            root,
            text="M.I.D.C. Bhosari, Pune — 411026",
            font=("Segoe UI", 10),
            bg="#C0C0C0",
            fg="black"
        )
        bottom_text.place(
            relx=0.52,
            rely=1.0,
            anchor="n",
            x=-20,
            y=-70 + 4
        )

        # make all elements non-interactive (click-through)
        for w in (top_text, logo_label, bottom_text):
            w.bind("<Button>", lambda e: "break")
            w.bind("<ButtonRelease>", lambda e: "break")
            w.bind("<Motion>", lambda e: "break")
            w.lower()

except Exception:
    pass





root.mainloop()