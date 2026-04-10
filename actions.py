"""
JARVIS Actions — Windows version. Opens browser, terminal, Claude Code sessions.
"""
import os
import sys
import asyncio
import subprocess
import webbrowser
from pathlib import Path

# Windows Chrome paths
_CHROME_PATHS = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
]

# Windows Terminal / PowerShell paths
_WT_PATH = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps", "wt.exe")


def _find_chrome() -> str | None:
    for p in _CHROME_PATHS:
        if os.path.exists(p):
            return p
    return None


def open_browser(url: str, browser: str = "chrome") -> dict:
    chrome = _find_chrome()
    try:
        if chrome and browser.lower() == "chrome":
            subprocess.Popen([chrome, url])
        else:
            webbrowser.open(url)
        return {"success": True, "confirmation": f"Opening {url} in browser, sir."}
    except Exception as e:
        return {"success": False, "confirmation": f"Couldn't open browser: {e}"}


def open_terminal(command: str = "") -> dict:
    try:
        if command:
            if os.path.exists(_WT_PATH):
                subprocess.Popen([_WT_PATH, "new-tab", "--", "powershell", "-NoExit", "-Command", command])
            else:
                subprocess.Popen(["cmd", "/c", "start", "cmd", "/k", command], shell=False)
        else:
            if os.path.exists(_WT_PATH):
                subprocess.Popen([_WT_PATH])
            else:
                subprocess.Popen(["cmd", "/c", "start", "cmd"], shell=False)
        return {"success": True, "confirmation": "Terminal opened, sir."}
    except Exception as e:
        return {"success": False, "confirmation": f"Couldn't open terminal: {e}"}


def open_claude_in_project(project_dir: str, prompt: str) -> dict:
    try:
        prompt_file = os.path.join(project_dir, "CLAUDE.md")
        with open(prompt_file, "w", encoding="utf-8") as f:
            f.write(prompt)

        cmd = f'cd /d "{project_dir}" && claude --dangerously-skip-permissions'
        if os.path.exists(_WT_PATH):
            subprocess.Popen([_WT_PATH, "new-tab", "--", "powershell", "-NoExit", "-Command",
                              f'Set-Location "{project_dir}"; claude --dangerously-skip-permissions'])
        else:
            subprocess.Popen(["cmd", "/c", "start", "cmd", "/k", cmd], shell=False)
        return {
            "success": True,
            "confirmation": f"Opening Claude Code in {os.path.basename(project_dir)}, sir.",
            "project_dir": project_dir
        }
    except Exception as e:
        return {"success": False, "confirmation": f"Failed to open project: {e}", "project_dir": ""}


def prompt_existing_terminal(project_name: str, prompt: str) -> dict:
    # On Windows there's no reliable way to send keystrokes to an existing terminal window
    # without pyautogui; fall back to opening a new one
    return open_terminal(f'echo {prompt}')


def get_chrome_tab_info() -> dict:
    """Try to get active Chrome tab via win32gui - returns empty dict if unavailable."""
    try:
        import win32gui
        hwnd = win32gui.GetForegroundWindow()
        title = win32gui.GetWindowText(hwnd)
        # Chrome title format: "Page Title - Google Chrome"
        if "Google Chrome" in title or "Chrome" in title:
            page_title = title.replace(" - Google Chrome", "").replace(" - Chrome", "").strip()
            return {"title": page_title, "url": ""}
        return {"title": title, "url": ""}
    except Exception:
        return {}


async def monitor_build(project_dir: str, ws, synthesize_fn) -> None:
    output_file = os.path.join(project_dir, ".jarvis_output.txt")
    start = asyncio.get_event_loop().time()
    timeout = 600

    while asyncio.get_event_loop().time() - start < timeout:
        if os.path.exists(output_file):
            try:
                with open(output_file, "r", encoding="utf-8", errors="replace") as f:
                    content = f.read()
                if content.strip():
                    await ws.send_json({
                        "type": "task_complete",
                        "name": os.path.basename(project_dir),
                        "summary": content[-500:],
                    })
                    return
            except Exception:
                pass
        await asyncio.sleep(3)


def _generate_project_name(prompt: str) -> str:
    stop_words = {"a", "an", "the", "to", "of", "in", "for", "with", "and", "or", "build", "create", "make"}
    words = [w.lower() for w in prompt.split() if w.isalpha() and w.lower() not in stop_words]
    return "-".join(words[:4]) if words else "jarvis-project"


_EDITOR_CMD_MAP = {
    "vscode": "code",
    "vs code": "code",
    "visual studio code": "code",
    "code": "code",
    "cursor": "cursor",
    "antigravity": "antigravity",
    "sublime": "subl",
    "sublime text": "subl",
    "notepad++": "notepad++",
    "notepad": "notepad",
    "explorer": "explorer",
    "file explorer": "explorer",
    "webstorm": "webstorm",
    "pycharm": "pycharm",
    "intellij": "idea",
}

_SEARCH_ROOTS = [
    Path.home() / "Desktop",
    Path.home() / "Documents",
    Path.home() / "Projects",
    Path("D:/"),
    Path("C:/Users") / os.environ.get("USERNAME", ""),
    Path.home(),
]


def _find_folder(name: str, extra_paths: list[str] | None = None) -> Path | None:
    """Search common locations for a folder matching name (exact then fuzzy)."""
    roots = list(_SEARCH_ROOTS)
    if extra_paths:
        roots = [Path(p).parent for p in extra_paths] + roots

    name_lower = name.lower()

    # Exact match first
    for root in roots:
        try:
            for child in root.iterdir():
                if child.is_dir() and child.name.lower() == name_lower:
                    return child
        except Exception:
            continue

    # Fuzzy: name is substring of folder name
    for root in roots:
        try:
            for child in root.iterdir():
                if child.is_dir() and name_lower in child.name.lower():
                    return child
        except Exception:
            continue

    return None


def open_in_editor(folder_name: str, editor: str, known_project_dirs: list[str] | None = None) -> dict:
    folder = _find_folder(folder_name, known_project_dirs)
    if not folder:
        return {"success": False, "confirmation": f"Couldn't find a folder named {folder_name}, sir."}

    cmd = _EDITOR_CMD_MAP.get(editor.lower().strip(), editor.lower().strip())
    try:
        if cmd == "explorer":
            subprocess.Popen(["explorer", str(folder)])
        else:
            # shell=True lets Windows resolve PATH-registered CLI tools (code, cursor, etc.)
            subprocess.Popen(f'"{cmd}" "{folder}"', shell=True)
        return {"success": True, "confirmation": f"Opening {folder.name} in {editor}, sir.", "path": str(folder)}
    except Exception as e:
        return {"success": False, "confirmation": f"Couldn't open {folder.name} in {editor}: {e}"}


_BT_PS = """
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
}})[0]
function Await($WinRtTask, $ResultType) {{
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}}
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
[Windows.Devices.Radios.RadioAccessStatus,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
Await ([Windows.Devices.Radios.Radio]::RequestAccessAsync()) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
$radios = Await ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$bt = $radios | Where-Object {{ $_.Kind -eq [Windows.Devices.Radios.RadioKind]::Bluetooth }}
if ($bt) {{
    Await ($bt.SetStateAsync([Windows.Devices.Radios.RadioState]::{state})) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null
    Write-Output "ok"
}} else {{
    Write-Output "no_radio"
}}
"""


def toggle_bluetooth(state: str = "on") -> dict:
    """Turn Bluetooth on or off. state = 'on' | 'off'"""
    radio_state = "On" if state.lower() == "on" else "Off"
    script = _BT_PS.format(state=radio_state)
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=15
        )
        output = result.stdout.strip()
        if "no_radio" in output:
            return {"success": False, "confirmation": "No Bluetooth radio found on this system, sir."}
        label = "on" if state.lower() == "on" else "off"
        return {"success": True, "confirmation": f"Bluetooth turned {label}, sir."}
    except Exception as e:
        return {"success": False, "confirmation": f"Couldn't toggle Bluetooth: {e}"}


def execute_action(intent: dict, projects: list[dict]) -> dict:
    action = intent.get("action", "")
    payload = intent.get("payload", "")

    if action == "BROWSE":
        return open_browser(payload if payload.startswith("http") else f"https://www.google.com/search?q={payload}")

    if action == "OPEN_TERMINAL":
        return open_terminal()

    if action == "BUILD":
        desktop = Path.home() / "Desktop"
        desktop.mkdir(exist_ok=True)
        name = _generate_project_name(payload)
        project_dir = str(desktop / name)
        os.makedirs(project_dir, exist_ok=True)
        return open_claude_in_project(project_dir, payload)

    if action == "PROMPT_PROJECT":
        parts = payload.split("|||", 1)
        proj_name = parts[0].strip() if parts else ""
        proj_prompt = parts[1].strip() if len(parts) > 1 else payload
        match = next((p for p in projects if proj_name.lower() in p.get("name", "").lower()), None)
        if match:
            return prompt_existing_terminal(match["name"], proj_prompt)
        return open_terminal(proj_prompt)

    return {"success": False, "confirmation": f"Unknown action: {action}"}
