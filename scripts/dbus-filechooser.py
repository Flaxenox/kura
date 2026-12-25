#!/usr/bin/python3
# org.freedesktop.impl.portal.FileChooser backend for Kura.

import os
import sys
import json
import time
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote

import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

BUS_NAME = "org.freedesktop.impl.portal.desktop.kura"
OBJECT_PATH = "/org/freedesktop/portal/desktop"
KURA_BIN = shutil.which("kura") or str(Path.home() / ".local" / "bin" / "kura")

_FORWARDED_ENV_VARS = (
    "WAYLAND_DISPLAY",
    "DISPLAY",
    "XAUTHORITY",
    "XDG_RUNTIME_DIR",
    "XDG_CURRENT_DESKTOP",
    "XDG_SESSION_TYPE",
    "XDG_SESSION_DESKTOP",
    "QT_QPA_PLATFORM",
    "QT_QPA_PLATFORMTHEME",
    "DBUS_SESSION_BUS_ADDRESS",
)


def _create_kura_launcher():
    """Build a SubprocessLauncher with session display env vars.

    When D-Bus activates this backend early in login before the compositor
    updates the D-Bus activation environment, os.environ lacks WAYLAND_DISPLAY
    and DISPLAY, causing Qt6 to abort with 'could not connect to display'.
    """
    launcher = Gio.SubprocessLauncher.new(Gio.SubprocessFlags.NONE)
    if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"):
        return launcher
    try:
        res = subprocess.run(
            ["systemctl", "--user", "show-environment"],
            capture_output=True,
            text=True,
            timeout=2.0,
            check=False,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                if "=" not in line:
                    continue
                key, val = line.split("=", 1)
                if key in _FORWARDED_ENV_VARS and val and not os.environ.get(key):
                    launcher.setenv(key, val, True)
    except Exception as e:
        print(f"kura FileChooser: failed to read systemd user env: {e}", file=sys.stderr)
    return launcher

INTROSPECTION_XML = """
<node>
  <interface name="org.freedesktop.impl.portal.FileChooser">
    <method name="OpenFile">
      <arg type="o" name="handle" direction="in"/>
      <arg type="s" name="app_id" direction="in"/>
      <arg type="s" name="parent_window" direction="in"/>
      <arg type="s" name="title" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="u" name="response" direction="out"/>
      <arg type="a{sv}" name="results" direction="out"/>
    </method>
    <method name="SaveFile">
      <arg type="o" name="handle" direction="in"/>
      <arg type="s" name="app_id" direction="in"/>
      <arg type="s" name="parent_window" direction="in"/>
      <arg type="s" name="title" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="u" name="response" direction="out"/>
      <arg type="a{sv}" name="results" direction="out"/>
    </method>
    <method name="SaveFiles">
      <arg type="o" name="handle" direction="in"/>
      <arg type="s" name="app_id" direction="in"/>
      <arg type="s" name="parent_window" direction="in"/>
      <arg type="s" name="title" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="u" name="response" direction="out"/>
      <arg type="a{sv}" name="results" direction="out"/>
    </method>
  </interface>
  
  <interface name="org.freedesktop.impl.portal.desktop.kura">
    <method name="SubmitResponse">
      <arg type="s" name="requestId" direction="in"/>
      <arg type="u" name="responseCode" direction="in"/>
      <arg type="s" name="resultsJson" direction="in"/>
    </method>
  </interface>
</node>
"""

REQUEST_INTROSPECTION_XML = """
<node>
  <interface name="org.freedesktop.impl.portal.Request">
    <method name="Close"/>
  </interface>
</node>
"""

loop = GLib.MainLoop()
dbus_connection = None
active_requests = {}

def get_opt(options, key, default=None):
    if key not in options:
        return default
    val = options[key]
    if hasattr(val, 'unpack'):
        return val.unpack()
    return val

def cleanup_request(handle):
    req = active_requests.pop(handle, None)
    if req:
        try:
            dbus_connection.unregister_object(req['registration_id'])
        except Exception as e:
            print(f"kura FileChooser: failed to unregister request object at {handle}: {e}", file=sys.stderr)

# "Re-open window" for the FileChooser portal: the picker remembers the last
# folder it was in, and when opened again within this many seconds it jumps
# straight back to that folder instead of resetting to $HOME (the portal
# default for apps that don't suggest a current_folder, e.g. Brave).
REOPEN_WINDOW_SEC = 4
PICKER_STATE_FILE = Path.home() / ".local" / "state" / "kura" / "filechooser.json"

def load_state():
    try:
        with open(PICKER_STATE_FILE) as _f:
            data = json.load(_f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_state(state):
    try:
        PICKER_STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(PICKER_STATE_FILE, "w") as _f:
            json.dump(state, _f)
    except Exception as e:
        print(f"kura FileChooser: failed to write picker state: {e}", file=sys.stderr)

def resolve_folder(folder_path, state):
    """Folder to open: an existing suggested path as-is; else the picker's
    last-used folder if it was used within REOPEN_WINDOW_SEC; else $HOME."""
    if folder_path and Path(folder_path).exists():
        return folder_path
    now = time.time()
    last_folder = state.get("last_folder")
    last_opened = state.get("last_opened", 0)
    if (last_folder and Path(last_folder).exists()
            and isinstance(last_opened, (int, float))
            and (now - float(last_opened)) < REOPEN_WINDOW_SEC):
        return last_folder
    return str(Path.home())

def uri_folder(uri):
    """Parent folder of a file:// URI ("" -> "/"), or None if not a file URI."""
    try:
        decoded = unquote(str(uri))
    except Exception:
        return None
    if not decoded.startswith("file://"):
        return None
    parent = decoded[len("file://"):].rsplit("/", 1)[0]
    return parent or "/"

def request_method_call(connection, sender, object_path, interface_name, method_name, parameters, invocation):
    if method_name == "Close":
        req = active_requests.get(object_path)
        if req:
            # responseCode 1 = cancelled
            req['invocation'].return_value(GLib.Variant('(ua{sv})', (1, {})))
            cleanup_request(object_path)
        invocation.return_value(None)

def on_filechooser_method_call(connection, sender, object_path, interface_name, method_name, parameters, invocation):
    args = parameters.unpack()
    handle, app_id, parent_window, title, options = args

    # Extract options safely
    multiple = get_opt(options, 'multiple', False)
    directory = get_opt(options, 'directory', False)
    
    # current_folder is ay (array of bytes)
    current_folder_bytes = get_opt(options, 'current_folder', b'')
    folder_path = ""
    if current_folder_bytes:
        try:
            folder_path = current_folder_bytes.decode('utf-8').rstrip('\x00')
        except Exception:
            pass

    # Resolve the folder to show: an existing suggested path wins; but when
    # none is given (or it no longer exists), a quick re-open of the picker
    # (within REOPEN_WINDOW_SEC) jumps back to the last-used folder instead of
    # resetting to $HOME.
    state = load_state()
    folder_path = resolve_folder(folder_path, state)

    suggested_name = get_opt(options, 'current_name', '')
    if not suggested_name:
        # Check current_file ay option
        current_file_bytes = get_opt(options, 'current_file', b'')
        if current_file_bytes:
            try:
                cf = Path(current_file_bytes.decode('utf-8').rstrip('\x00'))
                suggested_name = cf.name
                if not folder_path:
                    folder_path = str(cf.parent)
            except Exception:
                pass

    # Remember the folder being shown so a quick re-open can come back here.
    save_state({"last_folder": folder_path, "last_opened": time.time()})

    # Resolve picker mode
    mode = "open-file"
    if directory:
        mode = "open-dir"
    elif method_name == "SaveFile":
        mode = "save-file"
    elif method_name == "SaveFiles":
        mode = "open-dir" # SaveFiles selects a directory to save multiple files

    multiple_str = "true" if multiple else "false"
    suggested_name_str = suggested_name.replace('\n', '').replace('\r', '') if suggested_name else ""

    # Register the Request object at the handle path
    request_node = Gio.DBusNodeInfo.new_for_xml(REQUEST_INTROSPECTION_XML)
    registration_id = connection.register_object(
        handle,
        request_node.interfaces[0],
        request_method_call,
        None,
        None,
    )

    # Store request
    active_requests[handle] = {
        'invocation': invocation,
        'registration_id': registration_id,
        'multiple': multiple,
    }

    def on_proc_finished(proc, result, req_handle):
        try:
            proc.wait_finish(result)
        except Exception:
            pass
        req = active_requests.get(req_handle)
        if req:
            # Distinguish crashes/abnormal exits (portal error 2) from normal close/cancel (1).
            if proc.get_if_signaled() or (proc.get_if_exited() and proc.get_exit_status() != 0):
                detail = (
                    f"signal {proc.get_term_sig()}"
                    if proc.get_if_signaled()
                    else f"exit code {proc.get_exit_status()}"
                )
                print(f"kura FileChooser: kura exited abnormally ({detail})", file=sys.stderr)
                code = 2
            else:
                code = 1
            req['invocation'].return_value(GLib.Variant('(ua{sv})', (code, {})))
            cleanup_request(req_handle)

    # Summon Kura (single instance) with verified session display environment
    payload = f"{folder_path}\npicker:{handle}:{mode}:{multiple_str}:{suggested_name_str}"
    try:
        launcher = _create_kura_launcher()
        proc = launcher.spawnv([KURA_BIN, payload])
        proc.wait_async(None, on_proc_finished, handle)
    except GLib.Error as e:
        print(f"kura FileChooser: failed to launch kura: {e}", file=sys.stderr)
        # Return error/other code 2
        invocation.return_value(GLib.Variant('(ua{sv})', (2, {})))
        cleanup_request(handle)

def on_submission_method_call(connection, sender, object_path, interface_name, method_name, parameters, invocation):
    if method_name == "SubmitResponse":
        request_id, response_code, results_json = parameters.unpack()
        req = active_requests.pop(request_id, None)
        if req:
            try:
                dbus_connection.unregister_object(req['registration_id'])
            except Exception:
                pass

            try:
                uris = json.loads(results_json)
            except Exception:
                uris = []

            # Strict single-selection guarantee when multiple is False
            if not req.get('multiple', False) and len(uris) > 1:
                uris = [uris[0]]

            # A file being picked means the user worked in its folder --
            # remember it so a quick re-open of the picker lands there too.
            if response_code == 0 and uris:
                folder = uri_folder(uris[0])
                if folder:
                    state = load_state()
                    state["last_folder"] = folder
                    state["last_opened"] = time.time()
                    save_state(state)

            results = {
                'uris': GLib.Variant('as', uris)
            }
            req['invocation'].return_value(GLib.Variant('(ua{sv})', (response_code, results)))
        invocation.return_value(None)

def on_bus_acquired(connection, name):
    global dbus_connection
    dbus_connection = connection

    node_info = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION_XML)
    
    # Register org.freedesktop.impl.portal.FileChooser
    connection.register_object(
        OBJECT_PATH,
        node_info.interfaces[0],
        on_filechooser_method_call,
        None,
        None,
    )

    # Register custom submission interface
    connection.register_object(
        OBJECT_PATH,
        node_info.interfaces[1],
        on_submission_method_call,
        None,
        None,
    )

def on_name_lost(connection, name):
    loop.quit()

Gio.bus_own_name(
    Gio.BusType.SESSION,
    BUS_NAME,
    Gio.BusNameOwnerFlags.NONE,
    on_bus_acquired,
    None,
    on_name_lost,
)

loop.run()
