"""Windows UI Automation & Accessibility helper for detecting and operating desktop controls."""

from __future__ import annotations

import json
import os
import subprocess
from typing import Any


def inspect_foreground_ui(max_elements: int = 25) -> dict[str, Any]:
    """Inspect active window's UI Automation tree (buttons, text fields, menus)."""
    if os.name != "nt":
        return {"supported": False, "elements": []}
    ps = f"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FocusedElement
if (-not $root) {{
  $root = [System.Windows.Automation.AutomationElement]::RootElement
}}
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$win = $root
while ($win -and $win.Current.ControlType.ProgrammaticName -ne 'ControlType.Window') {{
  $p = $walker.GetParent($win)
  if (-not $p -or $p -eq [System.Windows.Automation.AutomationElement]::RootElement) {{ break }}
  $win = $p
}}
$cond = [System.Windows.Automation.Condition]::TrueCondition
$items = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
$out = @()
foreach ($el in $items) {{
  $ct = $el.Current.ControlType.ProgrammaticName -replace '^ControlType\\.', ''
  $nm = ($el.Current.Name | Out-String).Trim()
  if ($ct -in @('Button','Edit','MenuItem','TabItem','ComboBox','CheckBox') -and $nm) {{
    $r = $el.Current.BoundingRectangle
    $out += [PSCustomObject]@{{
      type = $ct
      name = $nm.Substring(0, [Math]::Min(60, $nm.Length))
      x = [int]($r.Left + $r.Width / 2)
      y = [int]($r.Top + $r.Height / 2)
    }}
    if ($out.Count -ge {int(max_elements)}) {{ break }}
  }}
}}
[PSCustomObject]@{{
  window = $win.Current.Name
  elements = $out
}} | ConvertTo-Json -Compress -Depth 4
"""
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        raw = (proc.stdout or "").strip()
        if raw:
            data = json.loads(raw)
            if isinstance(data, dict):
                data["supported"] = True
                return data
    except Exception as exc:  # noqa: BLE001
        return {"supported": True, "window": "", "elements": [], "error": str(exc)}
    return {"supported": True, "window": "", "elements": []}


def invoke_ui_element(name_query: str) -> dict[str, Any]:
    """Find a visible UI Automation button/menu/edit by name and invoke or focus it."""
    if os.name != "nt":
        return {"verified": False, "error": "Windows only"}
    safe_q = name_query.replace("'", "''").strip()
    ps = f"""
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$root = [System.Windows.Automation.AutomationElement]::FocusedElement
$walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
$win = $root
while ($win -and $win.Current.ControlType.ProgrammaticName -ne 'ControlType.Window') {{
  $p = $walker.GetParent($win)
  if (-not $p -or $p -eq [System.Windows.Automation.AutomationElement]::RootElement) {{ break }}
  $win = $p
}}
$items = $win.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
foreach ($el in $items) {{
  $nm = ($el.Current.Name | Out-String).Trim()
  if ($nm -like '*{safe_q}*') {{
    try {{
      $pat = $el.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
      $pat.Invoke()
      Write-Output "INVOKED:$nm"
      exit 0
    }} catch {{
      try {{
        $el.SetFocus()
        Write-Output "FOCUSED:$nm"
        exit 0
      }} catch {{}}
    }}
  }}
}}
Write-Output "NOT_FOUND"
"""
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps],
        capture_output=True,
        text=True,
        timeout=6,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    out = (proc.stdout or "").strip()
    return {"result": out, "verified": out.startswith(("INVOKED:", "FOCUSED:"))}
