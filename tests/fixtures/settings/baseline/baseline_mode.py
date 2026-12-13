# Frozen copy of the reader functions of scripts/mode.py at dev/v0.4.0 (858eea53).
# Test fixture for tests/test_settings_parity.py (docs/specs/settings-file.md part 8.3); not imported by product code.
import datetime
import math
import os
import re
import shlex
import stat
import sys
from pathlib import Path

import data_root
import data_root as dr


DEFAULTS = {"delegation_mode": "suggest", "routing": "on", "auto_gate": "off"}


SETTINGS = {"delegation_mode": ("Delegation mode", "FNL_DELEGATION_MODE", {"manual", "suggest", "auto"}),
            "routing": ("Routing", "FNL_ROUTING", {"on", "off"}),
            "auto_gate": ("Auto gate", "FNL_AUTO_GATE", {"on", "off"})}


MAX_BYTES = 262144


def config_path():
    """The explicit override remains available for non-consent settings only."""
    explicit = os.environ.get("ORCHESTRATION_HOST_CONFIG")
    return Path(os.path.abspath(os.path.expanduser(explicit))) if explicit else dr.data_root()[0] / "host.md"


def host_text():
    """Bounded regular Markdown file only; refuse symlinks in every component."""
    path = config_path()
    if path.suffix.lower() != ".md" or any(
        p.lower().startswith((".env", "credentials", "secrets")) or
        p.lower() in {".aws", ".ssh", ".gnupg"} for p in path.parts
    ):
        return ""
    fd = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for index, part in enumerate(path.parts[1:]):
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            if index < len(path.parts) - 2:
                flags |= os.O_DIRECTORY
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_BYTES:
            return ""
        data = os.read(fd, MAX_BYTES + 1)
        return data.decode("utf-8") if len(data) <= MAX_BYTES else ""
    finally:
        os.close(fd)


def gate_host_text():
    """Read consent-bearing settings only from the resolved root."""
    if dr.consent_root() is None:
        return ""
    return dr.read_data("host.md", MAX_BYTES).decode("utf-8")


def effective(details=False, keys=None, gate_opt_in=False, environment=True):
    values = {key: DEFAULTS[key] for key in (DEFAULTS if keys is None else keys)}
    sources = {}
    overridden = {}
    try:
        text = gate_host_text() if gate_opt_in else host_text()
    except (OSError, UnicodeError, ValueError):
        text = ""
    try:
        consent_text = gate_host_text()
    except (OSError, UnicodeError, ValueError):
        consent_text = ""
    # Ignore examples in fenced blocks, then collect complete second-level sections.
    for key in values:
        selected = consent_text if key in {"auto_gate", "routing"} else text
        selected = re.sub(r"^```.*?^```[^\n]*$", "", selected, flags=re.M | re.S)
        parts = re.split(r"^## (.+?)\s*$", selected, flags=re.M)
        heading, variable, allowed = SETTINGS[key]
        sections = [parts[i + 1].strip() for i in range(1, len(parts), 2) if parts[i] == heading]
        override = environment and variable in os.environ
        env_value = os.environ.get(variable, "")
        if key == "auto_gate":
            # The environment is an off switch, never an opt-in.
            override = env_value.lower() in {"off", "0", "false", "no"}
            env_value = "off"
        overridden[key] = override
        raw = env_value if override else sections[0] if len(sections) == 1 else ""
        if raw in allowed:
            values[key] = raw
        sources[key] = (variable + (" (invalid; default used)" if raw not in allowed else "")
                        if override else "host config" if raw in allowed else "default")
    return {key: {"value": value, "source": sources[key],
                  "file_overridden": overridden[key]}
            for key, value in values.items()} if details else values
