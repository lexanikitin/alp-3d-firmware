#!/usr/bin/env python3
"""Безопасная раскатка конфигов alp-3d-firmware по парку принтеров по SSH (:52122).

Перед обновлением каждого станка проверяет Moonraker /printer/objects/query?print_stats,
чтобы не сорвать активную печать.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
DEFAULT_FLEET_PATH = REPO_ROOT.parent / "alp-3d-profiles" / "fleet.yaml"

FALLBACK_SSH_SETTINGS = {"port": 52122, "user": "aniki"}
FALLBACK_PRINTERS: List[Dict[str, Any]] = [
    {"id": "ender-a", "name": "Ender 3 S1 Pro (A)", "status": "active", "host": "10.10.10.55", "port": 7125},
    {"id": "ender-b", "name": "Ender 3 S1 Pro (B)", "status": "active", "host": "10.10.10.56", "port": 7125},
    {"id": "ender-c", "name": "Ender 3 S1 Pro (C)", "status": "active", "host": "10.10.10.57", "port": 7125},
    {"id": "voron-a", "name": "Voron 2.4 350 (A)", "status": "assembly", "host": "10.10.10.51", "port": 7125},
    {"id": "voron-b", "name": "Voron 2.4 350 (B)", "status": "assembly", "host": "10.10.10.52", "port": 7125},
    {"id": "voron-c", "name": "Voron 2.4 350 (C)", "status": "assembly", "host": "10.10.10.53", "port": 7125},
    {"id": "voron-d", "name": "Voron 2.4 350 (D)", "status": "active", "host": "10.10.10.54", "port": 7125},
]


def _strip_yaml_scalar(raw: str) -> Any:
    val = raw.split("#", 1)[0].strip() if not raw.lstrip().startswith(('"', "'")) else raw.strip()
    if raw.lstrip().startswith(('"', "'")):
        quote_char = raw.lstrip()[0]
        end_idx = raw.find(quote_char, raw.find(quote_char) + 1)
        if end_idx != -1:
            val = raw[raw.find(quote_char) + 1 : end_idx]
    if val == "":
        return ""
    if val.isdigit():
        return int(val)
    return val


def _parse_minimal_fleet_yaml(text: str) -> Dict[str, Any]:
    """Минимальный парсер fleet.yaml без внешних зависимостей."""
    ssh_defaults: Dict[str, Any] = dict(FALLBACK_SSH_SETTINGS)
    printers: List[Dict[str, Any]] = []
    section: Optional[str] = None
    in_settings_ssh = False
    current: Optional[Dict[str, Any]] = None
    in_printer_ssh = False

    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        stripped = raw_line.strip()

        if indent == 0 and stripped.endswith(":"):
            section = stripped[:-1]
            in_settings_ssh = False
            in_printer_ssh = False
            continue

        if section == "settings":
            if indent == 2 and stripped == "ssh:":
                in_settings_ssh = True
                continue
            if indent == 2 and ":" in stripped:
                in_settings_ssh = False
                continue
            if in_settings_ssh and indent >= 4 and ":" in stripped:
                k, v = stripped.split(":", 1)
                ssh_defaults[k.strip()] = _strip_yaml_scalar(v)

        elif section == "printers":
            if stripped.startswith("- ") and ":" in stripped[2:]:
                k, v = stripped[2:].split(":", 1)
                current = {
                    "ssh_port": ssh_defaults.get("port", 52122),
                    "ssh_user": ssh_defaults.get("user", "aniki"),
                    "port": 7125,
                }
                current[k.strip()] = _strip_yaml_scalar(v)
                printers.append(current)
                in_printer_ssh = False
                continue

            if current is None:
                continue

            if indent == 4 and stripped == "ssh:":
                in_printer_ssh = True
                continue

            if indent == 4 and ":" in stripped:
                in_printer_ssh = False
                k, v = stripped.split(":", 1)
                current[k.strip()] = _strip_yaml_scalar(v)
            elif in_printer_ssh and indent >= 6 and ":" in stripped:
                k, v = stripped.split(":", 1)
                key_name = k.strip()
                if key_name == "port":
                    current["ssh_port"] = _strip_yaml_scalar(v)
                elif key_name == "user":
                    current["ssh_user"] = _strip_yaml_scalar(v)

    return {"ssh": ssh_defaults, "printers": printers}


def load_fleet_inventory(fleet_path: Optional[Path] = None) -> List[Dict[str, Any]]:
    """Загружает реестр станков из fleet.yaml (или встроенного fallback)."""
    path = Path(fleet_path) if fleet_path else DEFAULT_FLEET_PATH
    if not path.is_file():
        return [
            {**p, "ssh_port": FALLBACK_SSH_SETTINGS["port"], "ssh_user": FALLBACK_SSH_SETTINGS["user"]}
            for p in FALLBACK_PRINTERS
        ]

    raw_text = path.read_text(encoding="utf-8")
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(raw_text) or {}
        ssh_cfg = ((data.get("settings") or {}).get("ssh") or {})
        default_ssh_port = int(ssh_cfg.get("port") or 52122)
        default_ssh_user = str(ssh_cfg.get("user") or "aniki")
        result: List[Dict[str, Any]] = []
        for item in data.get("printers") or []:
            if not isinstance(item, dict):
                continue
            p_ssh = item.get("ssh") or {}
            result.append(
                {
                    "id": str(item.get("id") or ""),
                    "name": str(item.get("name") or item.get("id") or ""),
                    "status": str(item.get("status") or "active"),
                    "host": str(item.get("host") or ""),
                    "port": int(item.get("port") or 7125),
                    "ssh_port": int(p_ssh.get("port") or default_ssh_port),
                    "ssh_user": str(p_ssh.get("user") or default_ssh_user),
                }
            )
        return result
    except ImportError:
        parsed = _parse_minimal_fleet_yaml(raw_text)
        return list(parsed["printers"])


def query_moonraker_print_state(host: str, port: int, timeout: float = 4.0) -> Tuple[bool, Optional[str], Optional[str]]:
    """Возвращает (online, print_state, error_message)."""
    url = f"http://{host}:{port}/printer/objects/query?print_stats"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        ps = ((payload.get("result") or {}).get("status") or {}).get("print_stats") or {}
        return True, str(ps.get("state") or "standby"), None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        return False, None, str(exc)


def decide_printer_action(
    online: bool,
    print_state: Optional[str],
    *,
    ui_only: bool = False,
    force: bool = False,
) -> Tuple[bool, str]:
    """Определяет, безопасно ли обновлять станок в текущем состоянии."""
    if not online:
        return False, "offline"
    is_printing = print_state in ("printing", "paused")
    if is_printing and not ui_only and not force:
        return False, "skipped_printing"
    return True, "proceed"


def build_remote_command(
    printer_id: str,
    *,
    branch: str,
    dry_run: bool,
    ui_only: bool,
    system: bool,
) -> str:
    """Формирует shell-команду для выполнения на хосте принтера по SSH."""
    if dry_run:
        return (
            "if [ -d ~/alp-3d-firmware/.git ]; then "
            "git -C ~/alp-3d-firmware rev-parse --short HEAD; "
            "else echo 'no-repo'; fi"
        )

    q_branch = shlex.quote(branch)
    steps = [
        "set -euo pipefail",
        "cd ~/alp-3d-firmware",
        f"git fetch --quiet origin {q_branch}",
        f"git reset --hard origin/{q_branch}",
        "ln -sfn ~/alp-3d-firmware/ALP ~/printer_data/config/ALP",
    ]

    if system:
        steps.extend(
            [
                "sudo cp ~/alp-3d-firmware/ALP/ender/common/systemd/alp-firmware-sync.service /etc/systemd/system/alp-firmware-sync.service",
                "sudo systemctl daemon-reload",
                "sudo systemctl enable alp-firmware-sync.service >/dev/null 2>&1 || true",
            ]
        )
        if printer_id == "ender-c":
            steps.extend(
                [
                    "ln -sf ~/alp-3d-firmware/ALP/ender/ender_c/KlipperScreen.conf ~/printer_data/config/KlipperScreen.conf",
                    "ASVC=~/printer_data/moonraker.asvc; [ -f \"$ASVC\" ] && ! grep -qx 'KlipperScreen' \"$ASVC\" && echo 'KlipperScreen' >> \"$ASVC\" || true",
                    (
                        "python3 - ~/printer_data/config/moonraker.conf <<'PY'\n"
                        "import os, sys\n"
                        "p = os.path.expanduser(sys.argv[1])\n"
                        "if not os.path.isfile(p): sys.exit(0)\n"
                        "lines = open(p, encoding='utf-8').readlines()\n"
                        "in_sec, chg = False, False\n"
                        "for i, l in enumerate(lines):\n"
                        "    s = l.strip()\n"
                        "    if s.startswith('['): in_sec = (s.lower() == '[update_manager alp-3d-firmware]'); continue\n"
                        "    if in_sec and s.startswith('managed_services:'):\n"
                        "        toks = s.split(':', 1)[1].strip().split()\n"
                        "        if 'KlipperScreen' not in toks:\n"
                        "            toks.append('KlipperScreen')\n"
                        "            lines[i] = f\"managed_services: {' '.join(toks)}\\n\"\n"
                        "            chg = True\n"
                        "        break\n"
                        "if chg: open(p, 'w', encoding='utf-8').writelines(lines)\n"
                        "PY"
                    ),
                ]
            )

    if ui_only:
        steps.append(
            "if systemctl is-active --quiet KlipperScreen.service; then sudo systemctl restart KlipperScreen.service; fi"
        )
    else:
        steps.append("sudo systemctl restart klipper")
        if system and printer_id == "ender-c":
            steps.append("sudo systemctl restart moonraker")
        steps.append(
            "if systemctl is-active --quiet KlipperScreen.service; then sudo systemctl restart KlipperScreen.service; fi"
        )

    steps.append("git -C ~/alp-3d-firmware rev-parse --short HEAD")
    return "\n".join(steps)


def run_ssh_command(host: str, port: int, user: str, remote_cmd: str, timeout: int = 20) -> Tuple[int, str, str]:
    proc = subprocess.run(
        [
            "ssh",
            "-p",
            str(port),
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=5",
            f"{user}@{host}",
            "bash -s",
        ],
        input=remote_cmd,
        text=True,
        capture_output=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout.strip(), proc.stderr.strip()


def rollout_fleet(args: argparse.Namespace) -> int:
    printers = load_fleet_inventory(Path(args.fleet) if args.fleet else None)
    only_ids = {x.strip() for x in args.only.split(",") if x.strip()} if args.only else None

    targets = []
    for p in printers:
        pid = p.get("id", "")
        if only_ids is not None:
            if pid in only_ids:
                targets.append(p)
        elif args.all or p.get("status") == "active":
            targets.append(p)

    if not targets:
        print("Нет подходящих принтеров для раскатки.", file=sys.stderr)
        return 1

    rows: List[Tuple[str, str, str, str]] = []
    had_error = False

    for p in targets:
        pid = str(p["id"])
        host = str(p["host"])
        m_port = int(p.get("port") or 7125)
        ssh_port = int(p.get("ssh_port") or 52122)
        ssh_user = str(p.get("ssh_user") or "aniki")

        online, print_state, m_err = query_moonraker_print_state(host, m_port, timeout=args.timeout)
        allowed, reason = decide_printer_action(
            online,
            print_state,
            ui_only=args.ui_only,
            force=args.force,
        )
        if not allowed:
            detail = m_err or f"print_state={print_state}"
            rows.append((pid, host, reason, detail))
            continue

        cmd = build_remote_command(
            pid,
            branch=args.branch,
            dry_run=args.dry_run,
            ui_only=args.ui_only,
            system=args.system,
        )
        try:
            rc, out, err = run_ssh_command(host, ssh_port, ssh_user, cmd, timeout=30)
            if rc != 0:
                had_error = True
                rows.append((pid, host, "ssh_error", err or f"exit={rc}"))
            else:
                last_line = out.splitlines()[-1] if out else "ok"
                status_tag = "dry_run" if args.dry_run else ("ui_restarted" if args.ui_only else "updated")
                rows.append((pid, host, status_tag, f"state={print_state} commit={last_line}"))
        except Exception as exc:
            had_error = True
            rows.append((pid, host, "ssh_error", str(exc)))

    print(f"{'PRINTER':<10} {'HOST':<14} {'RESULT':<18} DETAIL")
    print("-" * 72)
    for pid, host, status_tag, detail in rows:
        print(f"{pid:<10} {host:<14} {status_tag:<18} {detail}")
    return 1 if had_error else 0


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Безопасная раскатка конфигов alp-3d-firmware по парку принтеров по SSH (:52122)."
    )
    parser.add_argument("--fleet", help="Путь к fleet.yaml (по умолчанию ../alp-3d-profiles/fleet.yaml)")
    parser.add_argument("--only", help="Список ID принтеров через запятую (например: ender-a,ender-c)")
    parser.add_argument("--all", action="store_true", help="Включить станки в статусе assembly")
    parser.add_argument("--branch", default="main", help="Ветка Git для синхронизации (по умолчанию main)")
    parser.add_argument("--dry-run", action="store_true", help="Только проверить Moonraker и текущий коммит без правок")
    parser.add_argument("--ui-only", action="store_true", help="Обновить реп и перезапустить только KlipperScreen (не трогая Klipper)")
    parser.add_argument("--system", action="store_true", help="Также обновить systemd-юнит, симлинки и moonraker.asvc")
    parser.add_argument("--force", action="store_true", help="Разрешить рестарт Klipper даже при статусе printing/paused")
    parser.add_argument("--timeout", type=float, default=4.0, help="Таймаут опроса Moonraker (сек)")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(rollout_fleet(parse_args()))
