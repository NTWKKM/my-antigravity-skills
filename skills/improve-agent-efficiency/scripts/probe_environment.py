#!/usr/bin/env python3
"""
Host Environment & Tooling Probe.
Cross-platform, zero-dependency diagnostics utility that inspects the live host
environment, verifies binary presence, tests console encoding streams, and detects
discrepancies between global agent rules and actual system capabilities.
"""

import os
import sys
import json
import re
import shutil
import stat
import platform
import subprocess
from pathlib import Path
from urllib.parse import urlparse
from datetime import datetime

# Enforce UTF-8 for console output
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


def probe_python_environment():
    """Evaluates Python interpreter, standard stream encoding, and environment flags."""
    stdout_enc = getattr(sys.stdout, "encoding", None) or "utf-8"
    default_enc = sys.getdefaultencoding()
    fs_enc = sys.getfilesystemencoding()
    py_io_encoding = os.environ.get("PYTHONIOENCODING", "")

    # Test encoding resilience in-memory without polluting stdout
    test_str = "Test: ä, ö, å, €, ✓, →"
    encoding_error = None
    try:
        encoded = test_str.encode(stdout_enc)
        decoded = encoded.decode(stdout_enc)
        if decoded != test_str:
            encoding_error = f"Roundtrip mismatch under {stdout_enc}"
    except Exception as exc:
        encoding_error = str(exc)

    return {
        "version": platform.python_version(),
        "executable": sys.executable,
        "stdout_encoding": stdout_enc,
        "default_encoding": default_enc,
        "filesystem_encoding": fs_enc,
        "env_pythonioencoding": py_io_encoding,
        "stdout_test_passed": encoding_error is None,
        "encoding_error": encoding_error,
    }


def probe_binary(name, args=("--version",), timeout=3):
    """Probes executable availability, resolves absolute path, and retrieves version."""
    path_str = shutil.which(name)
    if not path_str:
        return {"name": name, "installed": False, "path": None, "version": None}

    version_str = None
    try:
        cmd = [path_str] + list(args)
        res = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        output = (res.stdout or res.stderr or "").strip().splitlines()
        if output:
            version_str = output[0].strip()
    except Exception:
        pass

    return {"name": name, "installed": True, "path": path_str, "version": version_str}


def probe_host_binaries():
    """Probes core engineering CLI tools and runtimes across platforms."""
    tools_to_check = [
        ("git", ["--version"]),
        ("gh", ["--version"]),
        ("rg", ["--version"]),
        ("fd", ["--version"]),
        ("jq", ["--version"]),
        ("curl", ["--version"]),
        ("python", ["--version"]),
        ("python3", ["--version"]),
        ("uv", ["--version"]),
        ("node", ["--version"]),
        ("pnpm", ["--version"]),
        ("npm", ["--version"]),
        ("cargo", ["--version"]),
        ("go", ["version"]),
        ("dotnet", ["--version"]),
        ("agy", ["--version"]),
    ]

    sys_name = platform.system()
    if sys_name == "Windows":
        tools_to_check.extend(
            [
                ("py", ["--version"]),
                ("pwsh", ["--version"]),
                ("winget", ["--version"]),
            ]
        )
    elif sys_name == "Darwin":
        tools_to_check.append(("brew", ["--version"]))
    else:
        tools_to_check.append(("apt", ["--version"]))

    results = {}
    for name, args in tools_to_check:
        results[name] = probe_binary(name, args)

    return results


RULE_FILE_BYTE_CAP = 24000
MAX_RULE_INCLUDE_VISITS = 256
MAX_RULE_INCLUDE_INPUT_BYTES = 256 * 1024
MAX_MANIFEST_VISITS = 64
AGGREGATE_RULES_TOKEN_BUDGET = 20000

RULE_INCLUDE_RE = re.compile(
    r"(?<!!)\B@\[[^\]]*\]\(([^)]+)\)|^@\[[^\]]*\]\(([^)]+)\)", re.MULTILINE
)
FRONTMATTER_BLOCK_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)

GROUPED_HOOK_EVENTS = frozenset({"PreToolUse", "PostToolUse"})
FLAT_HOOK_EVENTS = frozenset(
    {"SessionStart", "PreInvocation", "PostInvocation", "Stop"}
)
LEGACY_TO_V2_HOOK_TOOLS = (
    ("replace_file_content", "edit_file"),
    ("multi_replace_file_content", "edit_file"),
    ("write_to_file", "write_file"),
    ("view_file", "read_file"),
    ("command_status", "manage_task"),
)
AGENT_BUILTIN_CONFLICT_TOOLS = frozenset(
    {"read_file", "write_file", "edit_file", "run_command", "send_message"}
)
AGENT_LEGACY_TOOLS = frozenset(
    {
        "view_file",
        "write_to_file",
        "replace_file_content",
        "multi_replace_file_content",
        "grep_search",
        "find_by_name",
        "list_dir",
        "command_status",
        "send_command_input",
    }
)
WORKSPACE_DOT_DIRS = (".agents", ".agent", "_agents", "_agent")
NATIVE_PLUGIN_MANIFEST_RELPATHS = (
    "plugin.json",
    ".antigravity-plugin/plugin.json",
    ".gemini-plugin/plugin.json",
)


def _extract_frontmatter_info(text):
    """Parse lightweight YAML frontmatter keys and list items without external dependencies."""
    m = FRONTMATTER_BLOCK_RE.match(text or "")
    if not m:
        return False, {}, []
    raw_fm = m.group(1)
    scalars = {}
    tools_list = []
    in_tools_list = False
    for line in raw_fm.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if in_tools_list:
            if stripped.startswith("- "):
                item = stripped[2:].strip().strip("\"'")
                if item:
                    tools_list.append(item)
                continue
            elif not line[:1].isspace():
                in_tools_list = False
        if ":" in stripped and not stripped.startswith("- "):
            k, v = stripped.split(":", 1)
            key = k.strip().lower()
            val = v.strip()
            if key == "tools":
                if val.startswith("[") and val.endswith("]"):
                    for part in val[1:-1].split(","):
                        p_clean = part.strip().strip("\"'")
                        if p_clean:
                            tools_list.append(p_clean)
                elif not val:
                    in_tools_list = True
            else:
                scalars[key] = val.strip("\"'")
    return True, scalars, tools_list


RULE_INCLUDE_RE = re.compile(r"(?<!!)\@\[[^\]]*\]\(([^)]+)\)")


def _truncate_utf8_to_bytes(text, max_bytes):
    if max_bytes <= 0:
        return ""
    raw = text.encode("utf-8")
    if len(raw) <= max_bytes:
        return text
    return raw[:max_bytes].decode("utf-8", errors="ignore")


def _expand_rule_includes_impl(
    text,
    rule_file,
    search_roots,
    visited,
    depth,
    max_bytes,
    max_visits,
    max_input_bytes,
    state,
):
    if (
        state["exceeded"]
        or state["visit_limit_exceeded"]
        or state["input_limit_exceeded"]
        or not text
    ):
        return ""

    def _append_chunk(parts, chunk):
        if (
            not chunk
            or state["exceeded"]
            or state["visit_limit_exceeded"]
            or state["input_limit_exceeded"]
        ):
            return
        chunk_bytes = len(chunk.encode("utf-8"))
        if max_bytes is not None and state["bytes"] + chunk_bytes > max_bytes:
            remaining = max(0, max_bytes - state["bytes"])
            if remaining > 0:
                parts.append(_truncate_utf8_to_bytes(chunk, remaining))
            state["bytes"] = max_bytes + 1
            state["exceeded"] = True
            return
        parts.append(chunk)
        state["bytes"] += chunk_bytes

    if depth >= 5 or "@[" not in text:
        parts = []
        _append_chunk(parts, text)
        return "".join(parts)

    next_base_visited = set(visited or ())
    try:
        next_base_visited.add(str(rule_file.resolve()))
    except OSError:
        pass

    parts = []
    pos = 0
    for match in RULE_INCLUDE_RE.finditer(text):
        _append_chunk(parts, text[pos : match.start()])
        pos = match.end()
        if (
            state["exceeded"]
            or state["visit_limit_exceeded"]
            or state["input_limit_exceeded"]
        ):
            break

        rel_raw = (match.group(1) or "").strip().strip("\"'")
        if not rel_raw or "://" in rel_raw or rel_raw.startswith("#"):
            _append_chunk(parts, match.group(0))
            continue

        if max_visits is not None:
            if state["visits"] >= max_visits:
                state["visit_limit_exceeded"] = True
                break
            state["visits"] += 1

        candidates = [rule_file.parent / rel_raw] + [
            root / rel_raw for root in search_roots if root is not None
        ]
        matched_cand = False
        unreadable_cand = False
        for cand in candidates:
            try:
                st = cand.stat()
            except (FileNotFoundError, NotADirectoryError):
                continue
            except OSError:
                unreadable_cand = True
                continue
            if not stat.S_ISREG(st.st_mode):
                continue
            try:
                resolved = str(cand.resolve())
                if resolved in next_base_visited:
                    _append_chunk(parts, match.group(0))
                    matched_cand = True
                    break
                hit_input_limit = False
                if max_input_bytes is not None:
                    input_remaining = max(0, max_input_bytes - state["input_bytes"])
                    if input_remaining <= 0:
                        state["input_limit_exceeded"] = True
                        matched_cand = True
                        break
                    with cand.open("rb") as f:
                        raw_bytes = f.read(input_remaining + 1)
                    if len(raw_bytes) > input_remaining:
                        hit_input_limit = True
                        raw_bytes = raw_bytes[:input_remaining]
                    state["input_bytes"] += len(raw_bytes)
                    inc_text = (
                        raw_bytes.decode("utf-8", errors="ignore")
                        .replace("\r\n", "\n")
                        .replace("\r", "\n")
                    )
                    if hit_input_limit:
                        last_match_end = 0
                        for m_inc in RULE_INCLUDE_RE.finditer(inc_text):
                            last_match_end = m_inc.end()
                        unclosed_idx = inc_text.find("@[", last_match_end)
                        if unclosed_idx != -1:
                            inc_text = inc_text[:unclosed_idx]
                        elif inc_text.endswith("@") and len(inc_text) > last_match_end:
                            inc_text = inc_text[:-1]
                else:
                    inc_text = cand.read_text(encoding="utf-8", errors="ignore")
                next_visited = set(next_base_visited)
                next_visited.add(resolved)
                expanded = _expand_rule_includes_impl(
                    inc_text,
                    cand,
                    search_roots,
                    next_visited,
                    depth + 1,
                    max_bytes,
                    max_visits,
                    max_input_bytes,
                    state,
                )
                if expanded:
                    parts.append(expanded)
                if hit_input_limit and not state["exceeded"]:
                    state["input_limit_exceeded"] = True
                matched_cand = True
                break
            except OSError:
                unreadable_cand = True
                continue
        if not matched_cand:
            if unreadable_cand:
                state["read_error"] = True
            else:
                _append_chunk(parts, match.group(0))
        if (
            state["exceeded"]
            or state["visit_limit_exceeded"]
            or state["input_limit_exceeded"]
        ):
            break

    if (
        not state["exceeded"]
        and not state["visit_limit_exceeded"]
        and not state["input_limit_exceeded"]
        and pos < len(text)
    ):
        _append_chunk(parts, text[pos:])
    return "".join(parts)


def _expand_rule_includes(
    text,
    rule_file,
    search_roots,
    _visited=None,
    _depth=0,
    max_bytes=None,
    max_visits=MAX_RULE_INCLUDE_VISITS,
    max_input_bytes=MAX_RULE_INCLUDE_INPUT_BYTES,
    return_over_cap=False,
    return_status=False,
):
    """Expand @[label](path) includes up to 5 levels deep with optional byte, visit, and input caps."""
    state = {
        "bytes": 0,
        "exceeded": False,
        "visits": 0,
        "visit_limit_exceeded": False,
        "input_bytes": 0,
        "input_limit_exceeded": False,
        "read_error": False,
    }
    expanded = _expand_rule_includes_impl(
        text,
        rule_file,
        search_roots,
        _visited,
        _depth,
        max_bytes,
        max_visits,
        max_input_bytes,
        state,
    )
    if return_status:
        return (
            expanded,
            state["exceeded"],
            state["visit_limit_exceeded"] or state["input_limit_exceeded"],
            state["read_error"],
        )
    if return_over_cap:
        return expanded, state["exceeded"]
    return expanded


def _glob_match(text, pattern):
    """Bounded-time iterative glob matcher supporting '*' and '?' without regex backtracking."""
    ti = pi = 0
    star_pi = -1
    star_ti = 0
    t_len = len(text)
    p_len = len(pattern)
    while ti < t_len:
        if pi < p_len and pattern[pi] == "*":
            star_pi = pi
            star_ti = ti
            pi += 1
        elif pi < p_len and (pattern[pi] == "?" or pattern[pi] == text[ti]):
            ti += 1
            pi += 1
        elif star_pi != -1:
            pi = star_pi + 1
            star_ti += 1
            ti = star_ti
        else:
            return False
    while pi < p_len and pattern[pi] == "*":
        pi += 1
    return pi == p_len


def _matches_any_pattern(name, patterns):
    for pat in patterns or ():
        if not isinstance(pat, str) or not pat:
            continue
        if _glob_match(name, pat):
            return True
    return False


def _resolve_manifest_path(raw_path, manifest_file, fallback_root=None):
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None
    p_str = raw_path.strip()
    if p_str.startswith("~/") or p_str == "~":
        return Path(os.path.expanduser(p_str))
    p_obj = Path(p_str)
    if p_obj.is_absolute():
        return p_obj
    base_parent = manifest_file.parent
    if base_parent.name in WORKSPACE_DOT_DIRS:
        cand = base_parent.parent / p_obj
        if cand.exists():
            return cand
    cand_direct = base_parent / p_obj
    if cand_direct.exists() or fallback_root is None:
        return cand_direct
    return Path(fallback_root) / p_obj


def _has_customization_marker(target_dir, marker_relpaths):
    if not marker_relpaths:
        return False
    return any((target_dir / rel).is_file() for rel in marker_relpaths)


def _normalize_manifest_entry_dir(ent_path, marker_relpaths):
    """Normalize a manifest entry path to its customization directory, handling marker files."""
    if ent_path is None or not ent_path.exists():
        return None
    if ent_path.is_dir():
        return ent_path
    if ent_path.is_file() and marker_relpaths:
        ent_parts = ent_path.parts
        ordered_markers = sorted(
            (Path(rel).parts for rel in marker_relpaths if rel),
            key=len,
            reverse=True,
        )
        for rel_parts in ordered_markers:
            if len(ent_parts) >= len(rel_parts) and tuple(
                p.lower() for p in ent_parts[-len(rel_parts) :]
            ) == tuple(p.lower() for p in rel_parts):
                root = ent_path
                for _ in rel_parts:
                    root = root.parent
                return root
    return None


def _collect_json_manifest_dirs(
    manifest_file,
    fallback_root=None,
    marker_relpaths=None,
    _visited=None,
    _depth=0,
    discrepancies=None,
    _state=None,
    max_visits=MAX_MANIFEST_VISITS,
):
    """Resolve customization directories declared in plugins.json (entries/inherits/include_only/exclude)."""
    if _state is None:
        _state = {
            "visits": 0,
            "max_visits": max_visits,
            "budget_exceeded": False,
            "reported_budget_exceeded": False,
            "cache": {},
        }
    if _depth > 8:
        _state["hit_depth_limit"] = True
        return []
    if (
        _state["budget_exceeded"]
        or not manifest_file.exists()
        or not manifest_file.is_file()
    ):
        return []
    if _state["visits"] >= _state["max_visits"]:
        _state["budget_exceeded"] = True
        if discrepancies is not None and not _state["reported_budget_exceeded"]:
            _state["reported_budget_exceeded"] = True
            discrepancies.append(
                {
                    "type": "manifest_inheritance_limit_exceeded",
                    "file": str(manifest_file),
                    "finding": f"{manifest_file.name} exceeded the {max_visits}-manifest traversal budget while resolving recursive inherits.",
                    "remediation": f"Flatten or reduce recursive manifest inheritance fan-out in {manifest_file.name}.",
                }
            )
        return []
    _state["visits"] += 1

    active_visited = set(_visited or ())
    try:
        resolved_mf = str(manifest_file.resolve())
    except OSError:
        resolved_mf = str(manifest_file)
    if resolved_mf in active_visited:
        _state["hit_cycle"] = True
        return []

    cache_key = (
        resolved_mf,
        str(manifest_file.parent),
        _depth,
        str(fallback_root) if fallback_root is not None else "",
        tuple(marker_relpaths or ()),
        frozenset(active_visited),
    )
    if cache_key in _state["cache"]:
        return list(_state["cache"][cache_key])

    active_visited.add(resolved_mf)

    try:
        data = json.loads(manifest_file.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return []
    if not isinstance(data, dict):
        return []

    prev_hit_cycle = _state.get("hit_cycle", False)
    prev_hit_depth_limit = _state.get("hit_depth_limit", False)
    _state["hit_cycle"] = False
    _state["hit_depth_limit"] = False
    discovered = []
    seen_discovered = set()

    def _add_discovered(dpath):
        try:
            rd = str(dpath.resolve())
        except OSError:
            rd = str(dpath)
        key = (dpath.name, rd)
        if key not in seen_discovered:
            seen_discovered.add(key)
            discovered.append(dpath)

    def _validate_filter_field(obj, field_name, field_label=None):
        if field_name not in obj:
            return [], True
        raw_val = obj[field_name]
        if isinstance(raw_val, list) and all(isinstance(item, str) for item in raw_val):
            return raw_val, True
        if discrepancies is not None:
            label = field_label or field_name
            if isinstance(raw_val, list):
                bad_item = next(item for item in raw_val if not isinstance(item, str))
                got_desc = f"array containing {'null' if bad_item is None else type(bad_item).__name__}"
            else:
                got_desc = "null" if raw_val is None else type(raw_val).__name__
            discrepancies.append(
                {
                    "type": "invalid_manifest_field",
                    "file": str(manifest_file),
                    "finding": f"{manifest_file.name} field '{label}' must be a JSON array of strings, got {got_desc}.",
                    "remediation": f"Update '{label}' in {manifest_file.name} to a JSON array of pattern strings.",
                }
            )
        return [], False

    if "inherits" not in data:
        inherits_list = []
    elif isinstance(data["inherits"], list):
        inherits_list = data["inherits"]
    else:
        inherits_list = []
        if discrepancies is not None:
            raw_inherits = data["inherits"]
            discrepancies.append(
                {
                    "type": "invalid_manifest_field",
                    "file": str(manifest_file),
                    "finding": f"{manifest_file.name} field 'inherits' must be a JSON array, got {'null' if raw_inherits is None else type(raw_inherits).__name__}.",
                    "remediation": f"Update 'inherits' in {manifest_file.name} to a JSON array of inheritance objects.",
                }
            )

    for inh in inherits_list:
        if _state["budget_exceeded"]:
            break
        if not isinstance(inh, dict):
            continue
        inc_only, inc_valid = _validate_filter_field(
            inh, "include_only", "inherits[].include_only"
        )
        exc_list, exc_valid = _validate_filter_field(
            inh, "exclude", "inherits[].exclude"
        )
        if not inc_valid or not exc_valid:
            continue
        inh_path = _resolve_manifest_path(
            inh.get("path"), manifest_file, fallback_root=fallback_root
        )
        if inh_path is None:
            continue
        for child_dir in _collect_json_manifest_dirs(
            inh_path,
            fallback_root=fallback_root,
            marker_relpaths=marker_relpaths,
            _visited=active_visited,
            _depth=_depth + 1,
            discrepancies=discrepancies,
            _state=_state,
            max_visits=max_visits,
        ):
            cname = child_dir.name
            if inc_only and not _matches_any_pattern(cname, inc_only):
                continue
            if exc_list and _matches_any_pattern(cname, exc_list):
                continue
            _add_discovered(child_dir)

    top_exclude, _ = _validate_filter_field(data, "exclude")
    if "entries" not in data:
        entries_list = []
    elif isinstance(data["entries"], list):
        entries_list = data["entries"]
    else:
        entries_list = []
        if discrepancies is not None:
            raw_entries = data["entries"]
            discrepancies.append(
                {
                    "type": "invalid_manifest_field",
                    "file": str(manifest_file),
                    "finding": f"{manifest_file.name} field 'entries' must be a JSON array, got {'null' if raw_entries is None else type(raw_entries).__name__}.",
                    "remediation": f"Update 'entries' in {manifest_file.name} to a JSON array of entry objects.",
                }
            )

    for ent in entries_list:
        if not isinstance(ent, dict):
            continue
        inc_only, inc_valid = _validate_filter_field(
            ent, "include_only", "entries[].include_only"
        )
        exc_list, exc_valid = _validate_filter_field(
            ent, "exclude", "entries[].exclude"
        )
        if not inc_valid or not exc_valid:
            continue
        ent_raw = _resolve_manifest_path(
            ent.get("path"), manifest_file, fallback_root=fallback_root
        )
        ent_dir = _normalize_manifest_entry_dir(ent_raw, marker_relpaths)
        if ent_dir is None or not ent_dir.exists() or not ent_dir.is_dir():
            continue
        if _has_customization_marker(ent_dir, marker_relpaths):
            ename = ent_dir.name
            if inc_only and not _matches_any_pattern(ename, inc_only):
                continue
            if exc_list and _matches_any_pattern(ename, exc_list):
                continue
            if top_exclude and _matches_any_pattern(ename, top_exclude):
                continue
            discovered.append(ent_dir)
            continue

        seen_ent = set()
        nested_inc = [
            p
            for p in (inc_only or ())
            if isinstance(p, str) and ("/" in p or "\\" in p)
        ]
        flat_inc = [
            p
            for p in (inc_only or ())
            if isinstance(p, str) and "/" not in p and "\\" not in p
        ]

        if not inc_only or flat_inc:
            try:
                sub_entries = sorted(ent_dir.iterdir())
            except OSError:
                sub_entries = []
            for child_dir in sub_entries:
                if not child_dir.is_dir():
                    continue
                cname = child_dir.name
                if inc_only and not _matches_any_pattern(cname, flat_inc):
                    continue
                if exc_list and _matches_any_pattern(cname, exc_list):
                    continue
                if top_exclude and _matches_any_pattern(cname, top_exclude):
                    continue
                try:
                    rc = str(child_dir.resolve())
                except OSError:
                    rc = str(child_dir)
                ent_key = (cname, rc)
                if ent_key not in seen_ent:
                    seen_ent.add(ent_key)
                    discovered.append(child_dir)

        if nested_inc:
            try:
                ent_resolved = ent_dir.resolve()
            except OSError:
                ent_resolved = ent_dir
            for rel_pat in nested_inc:
                rel_norm = rel_pat.replace("\\", "/").strip("/")
                if not rel_norm:
                    continue
                cand_dir = ent_dir / rel_norm
                try:
                    cand_resolved = cand_dir.resolve()
                    cand_resolved.relative_to(ent_resolved)
                except (OSError, ValueError):
                    continue
                if not cand_dir.is_dir():
                    continue
                if marker_relpaths and not _has_customization_marker(
                    cand_dir, marker_relpaths
                ):
                    continue
                cname = cand_dir.name
                if exc_list and (
                    _matches_any_pattern(rel_norm, exc_list)
                    or _matches_any_pattern(cname, exc_list)
                ):
                    continue
                if top_exclude and (
                    _matches_any_pattern(rel_norm, top_exclude)
                    or _matches_any_pattern(cname, top_exclude)
                ):
                    continue
                rc = str(cand_resolved)
                ent_key = (cname, rc)
                if ent_key not in seen_ent:
                    seen_ent.add(ent_key)
                    discovered.append(cand_dir)

    subtree_hit_cycle = _state.get("hit_cycle", False)
    subtree_hit_depth_limit = _state.get("hit_depth_limit", False)
    if (
        not _state["budget_exceeded"]
        and not subtree_hit_cycle
        and not subtree_hit_depth_limit
    ):
        _state["cache"][cache_key] = list(discovered)
    _state["hit_cycle"] = prev_hit_cycle or subtree_hit_cycle
    _state["hit_depth_limit"] = prev_hit_depth_limit or subtree_hit_depth_limit
    return discovered


def _read_native_plugin_manifest(plugin_dir):
    """Return (has_native_manifest, manifest_dict) for a plugin directory."""
    for rel in NATIVE_PLUGIN_MANIFEST_RELPATHS:
        cand = plugin_dir / rel
        if cand.exists() and cand.is_file():
            try:
                data = json.loads(cand.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(data, dict):
                    return True, data
            except Exception:
                return True, {}
    return False, {}


def _discover_plugins_and_discrepancies(config_root, workspace_roots, discrepancies):
    """Discover enabled plugins and flag native plugins with misplaced hooks/hooks.json."""
    config_overrides = {}
    config_json = config_root / "config.json"
    if config_json.exists():
        try:
            cdata = json.loads(config_json.read_text(encoding="utf-8", errors="ignore"))
            raw_plugins = cdata.get("plugins") if isinstance(cdata, dict) else None
            if isinstance(raw_plugins, dict):
                for pname, pcfg in raw_plugins.items():
                    if isinstance(pcfg, bool):
                        config_overrides[pname] = pcfg
                    elif isinstance(pcfg, dict) and "enabled" in pcfg:
                        config_overrides[pname] = bool(pcfg["enabled"])
        except Exception:
            pass

    candidate_plugin_dirs = []
    plugin_parent_dirs = [config_root / "plugins"]
    for ws_dir in workspace_roots:
        for dot in WORKSPACE_DOT_DIRS:
            plugin_parent_dirs.append(ws_dir / dot / "plugins")

    for p_parent in plugin_parent_dirs:
        if not p_parent.exists() or not p_parent.is_dir():
            continue
        try:
            entries = sorted(p_parent.iterdir())
        except OSError:
            continue
        for pdir in entries:
            if pdir.is_dir():
                candidate_plugin_dirs.append(pdir)

    candidate_plugin_dirs.extend(
        _collect_json_manifest_dirs(
            config_root / "plugins.json",
            fallback_root=config_root,
            marker_relpaths=NATIVE_PLUGIN_MANIFEST_RELPATHS,
            discrepancies=discrepancies,
        )
    )
    for ws_dir in workspace_roots:
        for dot in WORKSPACE_DOT_DIRS:
            candidate_plugin_dirs.extend(
                _collect_json_manifest_dirs(
                    ws_dir / dot / "plugins.json",
                    fallback_root=ws_dir,
                    marker_relpaths=NATIVE_PLUGIN_MANIFEST_RELPATHS,
                    discrepancies=discrepancies,
                )
            )

    enabled_plugin_dirs = []
    seen_pdirs = set()
    for pdir in candidate_plugin_dirs:
        if not pdir.is_dir():
            continue
        try:
            resolved_pdir = str(pdir.resolve())
        except OSError:
            resolved_pdir = str(pdir)
        if resolved_pdir in seen_pdirs:
            continue
        seen_pdirs.add(resolved_pdir)

        pname = pdir.name
        is_native, pj_data = _read_native_plugin_manifest(pdir)
        if pname in config_overrides:
            is_enabled = config_overrides[pname]
        else:
            is_enabled = not bool(pj_data.get("disabled", False))

        if (
            is_enabled
            and is_native
            and (pdir / "hooks" / "hooks.json").exists()
            and not (pdir / "hooks.json").exists()
        ):
            discrepancies.append(
                {
                    "type": "native_plugin_misplaced_hooks_json",
                    "file": str(pdir / "hooks" / "hooks.json"),
                    "finding": f"Native plugin '{pname}' places hooks.json inside hooks/hooks.json; Antigravity 2.0 only loads <plugin_dir>/hooks.json for native plugins.",
                    "remediation": f"Move hooks/hooks.json to {pdir / 'hooks.json'}.",
                }
            )

        if is_enabled:
            enabled_plugin_dirs.append(pdir)

    return enabled_plugin_dirs


def _resolve_workspace_chain(workspace_dir):
    """Return ancestor directories from workspace_dir up to enclosing git root."""
    if not workspace_dir:
        return []
    try:
        start = Path(workspace_dir).resolve()
    except OSError:
        return []
    if not start.exists():
        return []
    if start.is_file():
        start = start.parent

    git_root = None
    for cand in [start] + list(start.parents):
        if (cand / ".git").exists():
            git_root = cand
            break

    if git_root is None:
        return [start]

    chain = []
    curr = start
    while True:
        chain.append(curr)
        if curr == git_root or curr.parent == curr:
            break
        curr = curr.parent
    return chain


def _audit_hooks_file(hooks_path, discrepancies):
    """Validate an Antigravity 2.0 hooks.json file for event structures, matchers, and deprecated step types."""
    try:
        raw = hooks_path.read_text(encoding="utf-8", errors="ignore")
        data = json.loads(raw)
    except Exception as exc:
        discrepancies.append(
            {
                "type": "hooks_json_parse_error",
                "file": str(hooks_path),
                "finding": f"Could not parse {hooks_path.name}: {exc}",
                "remediation": "Fix JSON syntax in hooks.json.",
            }
        )
        return

    if not isinstance(data, dict):
        discrepancies.append(
            {
                "type": "invalid_hook_event_structure",
                "file": str(hooks_path),
                "finding": f"{hooks_path} must contain a top-level JSON object mapping hook names to event specs.",
                "remediation": "Wrap hook definitions in named top-level keys.",
            }
        )
        return

    for hook_name, spec in data.items():
        if not isinstance(spec, dict):
            discrepancies.append(
                {
                    "type": "invalid_hook_event_structure",
                    "file": str(hooks_path),
                    "finding": f"Hook '{hook_name}' in {hooks_path.name} must map to an object.",
                    "remediation": "Use an object containing event keys (PreToolUse, PostToolUse, SessionStart, etc.).",
                }
            )
            continue
        if spec.get("enabled") is False:
            continue

        for ev_key, ev_val in spec.items():
            if ev_key == "enabled":
                continue
            if ev_key in GROUPED_HOOK_EVENTS:
                if not isinstance(ev_val, list):
                    discrepancies.append(
                        {
                            "type": "invalid_hook_event_structure",
                            "file": str(hooks_path),
                            "finding": f"{ev_key} in hook '{hook_name}' must be a list of grouped matcher objects.",
                            "remediation": f'Wrap {ev_key} handlers in [{{"matcher": "...", "hooks": [...]}}].',
                        }
                    )
                    continue
                for grp in ev_val:
                    if not isinstance(grp, dict) or not isinstance(
                        grp.get("hooks"), list
                    ):
                        discrepancies.append(
                            {
                                "type": "invalid_hook_event_structure",
                                "file": str(hooks_path),
                                "finding": f'{ev_key} in hook \'{hook_name}\' requires grouped {{"matcher": "...", "hooks": [...]}} entries.',
                                "remediation": f"Wrap handlers under a 'hooks' array with a 'matcher' regex for {ev_key}.",
                            }
                        )
                        continue
                    matcher = str(grp.get("matcher", "") or "")
                    if matcher not in ("*", ""):
                        missing_pairs = []
                        for legacy_t, v2_t in LEGACY_TO_V2_HOOK_TOOLS:
                            if legacy_t in matcher and v2_t not in matcher:
                                missing_pairs.append(f"{legacy_t} -> {v2_t}")
                        if missing_pairs:
                            discrepancies.append(
                                {
                                    "type": "legacy_only_hook_matcher",
                                    "file": str(hooks_path),
                                    "finding": f"{ev_key} matcher '{matcher}' in '{hook_name}' targets legacy tool names without Antigravity 2.0 counterparts ({', '.join(missing_pairs)}).",
                                    "remediation": "Include Antigravity 2.0 tool names (edit_file, write_file, read_file, manage_task) in the matcher regex.",
                                }
                            )
                    for h in grp.get("hooks", []):
                        if isinstance(h, dict) and "ephemeralMessage" in str(
                            h.get("command", "")
                        ):
                            discrepancies.append(
                                {
                                    "type": "deprecated_ephemeral_message_hook",
                                    "file": str(hooks_path),
                                    "finding": f"Hook '{hook_name}' ({ev_key}) emits deprecated ephemeralMessage.",
                                    "remediation": "Use systemMessage ({'systemMessage': {'systemMessage': '...'}}) instead of deprecated ephemeralMessage.",
                                }
                            )
            elif ev_key in FLAT_HOOK_EVENTS:
                if not isinstance(ev_val, list):
                    discrepancies.append(
                        {
                            "type": "invalid_hook_event_structure",
                            "file": str(hooks_path),
                            "finding": f"{ev_key} in hook '{hook_name}' must be a flat list of handler objects.",
                            "remediation": f'Provide handler objects [{{"command": "..."}}] directly under {ev_key}.',
                        }
                    )
                    continue
                for h in ev_val:
                    if (
                        not isinstance(h, dict)
                        or "hooks" in h
                        or not isinstance(h.get("command"), str)
                    ):
                        discrepancies.append(
                            {
                                "type": "invalid_hook_event_structure",
                                "file": str(hooks_path),
                                "finding": f"{ev_key} in hook '{hook_name}' uses a grouped wrapper or lacks 'command'; {ev_key} requires a flat handler list.",
                                "remediation": f"Remove 'matcher'/'hooks' wrapper and place {{\"command\": \"...\"}} directly in {ev_key}.",
                            }
                        )
                        continue
                    if "ephemeralMessage" in h.get("command", ""):
                        discrepancies.append(
                            {
                                "type": "deprecated_ephemeral_message_hook",
                                "file": str(hooks_path),
                                "finding": f"Hook '{hook_name}' ({ev_key}) emits deprecated ephemeralMessage.",
                                "remediation": "Use systemMessage ({'systemMessage': {'systemMessage': '...'}}) instead of deprecated ephemeralMessage.",
                            }
                        )
            else:
                discrepancies.append(
                    {
                        "type": "invalid_hook_event_structure",
                        "file": str(hooks_path),
                        "finding": f"Unsupported lifecycle event '{ev_key}' in hook '{hook_name}'.",
                        "remediation": "Use SessionStart, PreToolUse, PostToolUse, PreInvocation, PostInvocation, or Stop.",
                    }
                )


def _sanitize_mcp_endpoint(parsed):
    """Return a sanitized endpoint string excluding userinfo, query parameters, and fragments."""
    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = parsed.port
    netloc = f"{host}:{port}" if port is not None else host
    path = parsed.path or ""
    if parsed.scheme and netloc:
        return f"{parsed.scheme}://{netloc}{path}"
    return path or "<endpoint>"


def _audit_mcp_config(mcp_path, binaries, discrepancies):
    """Audit mcp_config.json for unsupported legacy HTTP+SSE endpoints and missing Stdio binaries."""
    try:
        data = json.loads(mcp_path.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        return
    if not isinstance(data, dict):
        return
    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        return

    for sname, scfg in servers.items():
        if not isinstance(scfg, dict) or scfg.get("disabled") is True:
            continue
        url = scfg.get("url") or scfg.get("serverUrl")
        if isinstance(url, str) and url.strip():
            try:
                parsed = urlparse(url.strip())
                sanitized_url = _sanitize_mcp_endpoint(parsed)
            except ValueError:
                discrepancies.append(
                    {
                        "type": "invalid_mcp_server_url",
                        "file": str(mcp_path),
                        "server": sname,
                        "finding": f"MCP server '{sname}' configures a malformed endpoint URL.",
                        "remediation": f"Fix the 'url' value for server '{sname}' in {mcp_path.name}.",
                    }
                )
                continue
            if parsed.path.rstrip("/").lower().endswith("/sse"):
                discrepancies.append(
                    {
                        "type": "unsupported_mcp_sse_transport",
                        "file": str(mcp_path),
                        "server": sname,
                        "finding": f"MCP server '{sname}' configures legacy SSE endpoint '{sanitized_url}', which Antigravity 2.0 does not support.",
                        "remediation": "Point 'url' to the server's Streamable HTTP endpoint (typically '/mcp') or bridge via 'mcp-remote' over Stdio.",
                    }
                )
        cmd = scfg.get("command")
        if isinstance(cmd, str) and cmd.strip():
            expanded = os.path.expanduser(cmd.strip())
            if os.path.sep in expanded or (
                os.path.altsep and os.path.altsep in expanded
            ):
                cand_path = Path(expanded)
                installed = cand_path.is_file() and os.access(cand_path, os.X_OK)
            elif expanded in binaries:
                installed = bool(binaries[expanded].get("installed"))
            else:
                installed = shutil.which(expanded) is not None
            if not installed:
                discrepancies.append(
                    {
                        "type": "missing_mcp_command_binary",
                        "file": str(mcp_path),
                        "server": sname,
                        "tool": cmd.strip(),
                        "finding": f"MCP Stdio server '{sname}' requires executable '{cmd.strip()}', which was not found on PATH.",
                        "remediation": f"Install '{cmd.strip()}' or update command path in {mcp_path.name}.",
                    }
                )


def _audit_custom_agents(agent_dirs, discrepancies):
    """Audit custom agent definitions for Antigravity 2.0 built-in tool conflicts and legacy tool names."""
    seen = set()
    for adir in agent_dirs:
        if not adir.exists() or not adir.is_dir():
            continue
        for af in sorted(adir.glob("*.md")):
            try:
                resolved = str(af.resolve())
            except OSError:
                resolved = str(af)
            if resolved in seen:
                continue
            seen.add(resolved)
            try:
                text = af.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            has_fm, _, tools_list = _extract_frontmatter_info(text)
            if not has_fm or not tools_list:
                continue
            conflicts = sorted(
                {t for t in tools_list if t in AGENT_BUILTIN_CONFLICT_TOOLS}
            )
            if conflicts:
                discrepancies.append(
                    {
                        "type": "agent_builtin_tool_conflict",
                        "file": str(af),
                        "finding": f"Custom agent '{af.stem}' explicitly declares built-in tool(s) {conflicts}, which can cause Antigravity 2.0 'multiple tools resolved with name' executor failures.",
                        "remediation": f"Remove {conflicts} from '{af.name}' frontmatter tools list and use built-in capability flags instead.",
                    }
                )
            legacy = sorted({t for t in tools_list if t in AGENT_LEGACY_TOOLS})
            if legacy:
                discrepancies.append(
                    {
                        "type": "agent_legacy_tool_name",
                        "file": str(af),
                        "finding": f"Custom agent '{af.stem}' references legacy 1.x tool name(s) {legacy}.",
                        "remediation": f"Update '{af.name}' to Antigravity 2.0 tool names (read_file, edit_file, write_file, manage_task) via capability flags.",
                    }
                )


def probe_antigravity_surfaces():
    """Report installed Antigravity 2.0, IDE, and CLI state directories."""
    gemini_home = Path.home() / ".gemini"
    return {
        "antigravity_2_0_dir": str(gemini_home / "antigravity"),
        "antigravity_2_0_present": (gemini_home / "antigravity").exists(),
        "antigravity_ide_dir": str(gemini_home / "antigravity-ide"),
        "antigravity_ide_present": (gemini_home / "antigravity-ide").exists(),
        "antigravity_cli_settings": str(
            gemini_home / "antigravity-cli" / "settings.json"
        ),
        "antigravity_cli_configured": (
            gemini_home / "antigravity-cli" / "settings.json"
        ).exists(),
    }


def probe_global_configuration_discrepancies(binaries, workspace_dir=None):
    """Cross-references active rules, hooks.json, mcp_config.json, and custom agents against Antigravity 2.0 specs."""
    discrepancies = []
    gemini_home = Path.home() / ".gemini"
    config_root = gemini_home / "config"
    root_gemini_path = gemini_home / "GEMINI.md"
    root_agents_path = gemini_home / "AGENTS.md"
    gemini_config_path = config_root / "GEMINI.md"
    agents_config_path = config_root / "AGENTS.md"
    hooks_config_path = config_root / "hooks.json"

    workspace_chain = _resolve_workspace_chain(workspace_dir)
    ws_roots = [workspace_chain[-1]] if workspace_chain else []

    enabled_plugin_dirs = _discover_plugins_and_discrepancies(
        config_root, workspace_chain, discrepancies
    )

    # Collect (path, is_standalone) rule entries with path deduplication
    rule_entries = []
    seen_paths = set()

    def _add_rule(cand, is_standalone):
        if cand.exists() and cand.is_file():
            try:
                resolved = str(cand.resolve())
            except OSError:
                resolved = str(cand)
            if resolved not in seen_paths:
                seen_paths.add(resolved)
                rule_entries.append((cand, is_standalone))

    for candidate in (
        root_gemini_path,
        root_agents_path,
        gemini_config_path,
        agents_config_path,
    ):
        _add_rule(candidate, True)

    rules_dir = config_root / "rules"
    if rules_dir.exists() and rules_dir.is_dir():
        for rf_cand in sorted(rules_dir.glob("*.md")):
            _add_rule(rf_cand, False)

    for pdir in enabled_plugin_dirs:
        p_rules = pdir / "rules"
        if p_rules.exists() and p_rules.is_dir():
            for rf_cand in sorted(p_rules.glob("*.md")):
                _add_rule(rf_cand, False)

    for ws_anc in workspace_chain:
        _add_rule(ws_anc / "GEMINI.md", True)
        _add_rule(ws_anc / "AGENTS.md", True)
        for dot in WORKSPACE_DOT_DIRS:
            ws_rules_dir = ws_anc / dot / "rules"
            if ws_rules_dir.exists() and ws_rules_dir.is_dir():
                for rf_cand in sorted(ws_rules_dir.glob("*.md")):
                    _add_rule(rf_cand, False)

    # Audit lifecycle hooks across global, enabled plugins, and workspace roots
    hook_files = [hooks_config_path] + [p / "hooks.json" for p in enabled_plugin_dirs]
    for ws_anc in workspace_chain:
        for dot in WORKSPACE_DOT_DIRS:
            hook_files.append(ws_anc / dot / "hooks.json")
    seen_hooks = set()
    active_hook_files = []
    for hf in hook_files:
        if hf.exists() and hf.is_file():
            try:
                rhf = str(hf.resolve())
            except OSError:
                rhf = str(hf)
            if rhf not in seen_hooks:
                seen_hooks.add(rhf)
                active_hook_files.append(hf)
                _audit_hooks_file(hf, discrepancies)

    # Audit MCP configs across global and enabled plugins
    mcp_files = [config_root / "mcp_config.json"] + [
        p / "mcp_config.json" for p in enabled_plugin_dirs
    ]
    seen_mcp = set()
    for mf in mcp_files:
        if mf.exists() and mf.is_file():
            try:
                rmf = str(mf.resolve())
            except OSError:
                rmf = str(mf)
            if rmf not in seen_mcp:
                seen_mcp.add(rmf)
                _audit_mcp_config(mf, binaries, discrepancies)

    # Audit custom agent definitions
    agent_dirs = [config_root / "agents"] + [p / "agents" for p in enabled_plugin_dirs]
    for ws_anc in workspace_chain:
        for dot in WORKSPACE_DOT_DIRS:
            agent_dirs.append(ws_anc / dot / "agents")
    _audit_custom_agents(agent_dirs, discrepancies)

    rule_files = [rf for rf, _ in rule_entries]
    if gemini_config_path.exists():
        primary_config_path = gemini_config_path
    elif root_gemini_path.exists():
        primary_config_path = root_gemini_path
    elif rule_files:
        primary_config_path = rule_files[0]
    else:
        primary_config_path = gemini_config_path

    if not rule_files:
        return {
            "config_found": False,
            "config_path": str(primary_config_path),
            "hooks_configured": bool(active_hook_files),
            "total_rule_bytes": 0,
            "always_on_rule_bytes": 0,
            "conditional_rule_bytes": 0,
            "estimated_rule_tokens": 0,
            "rule_totals_incomplete": False,
            "discrepancies": discrepancies,
        }

    search_roots = [config_root, gemini_home] + ws_roots
    combined_content = ""
    total_rule_bytes = 0
    always_on_rule_bytes = 0
    conditional_rule_bytes = 0
    incomplete_rule_files = []

    for rf, is_standalone in rule_entries:
        try:
            raw_text = rf.read_text(encoding="utf-8", errors="ignore")
            has_fm, fm_scalars, _ = _extract_frontmatter_info(raw_text)
            if is_standalone and has_fm:
                discrepancies.append(
                    {
                        "type": "standalone_rule_frontmatter_unsupported",
                        "file": str(rf),
                        "finding": f"Standalone {rf.name} includes YAML frontmatter, which Antigravity ignores (standalone GEMINI.md/AGENTS.md are always active).",
                        "remediation": f"Move conditional rules with 'trigger: model_decision' into rules/*.md and keep {rf.name} frontmatter-free.",
                    }
                )

            (
                expanded_text,
                over_cap,
                visit_limit_exceeded,
                include_read_error,
            ) = _expand_rule_includes(
                raw_text,
                rf,
                search_roots,
                max_bytes=RULE_FILE_BYTE_CAP,
                max_visits=MAX_RULE_INCLUDE_VISITS,
                return_status=True,
            )
            expanded_bytes = (
                RULE_FILE_BYTE_CAP + 1
                if over_cap
                else len(expanded_text.encode("utf-8"))
            )
            total_rule_bytes += expanded_bytes

            is_conditional = (
                not is_standalone
                and has_fm
                and fm_scalars.get("trigger", "").lower() == "model_decision"
            )
            if is_conditional:
                conditional_rule_bytes += expanded_bytes
            else:
                always_on_rule_bytes += expanded_bytes

            if over_cap or expanded_bytes > RULE_FILE_BYTE_CAP:
                if str(rf) not in incomplete_rule_files:
                    incomplete_rule_files.append(str(rf))
                discrepancies.append(
                    {
                        "type": "rule_file_over_24kb_cap",
                        "file": str(rf),
                        "finding": f"{rf.name} expands beyond {RULE_FILE_BYTE_CAP} bytes (including @[label](path) includes), exceeding Antigravity's 24,000-byte per-file truncation limit.",
                        "remediation": f"Prune or split {rf.name} below 24,000 expanded bytes so trailing instructions are not truncated.",
                    }
                )
            if visit_limit_exceeded:
                if str(rf) not in incomplete_rule_files:
                    incomplete_rule_files.append(str(rf))
                discrepancies.append(
                    {
                        "type": "rule_include_expansion_limit_exceeded",
                        "file": str(rf),
                        "finding": f"{rf.name} stopped expanding at the include traversal/input limit while resolving @[label](path) directives; reported byte and token totals are lower bounds.",
                        "remediation": f"Reduce nested or repeated @[label](path) include fan-out in {rf.name} so rule expansion completes predictably.",
                    }
                )
            if include_read_error:
                if str(rf) not in incomplete_rule_files:
                    incomplete_rule_files.append(str(rf))
                discrepancies.append(
                    {
                        "type": "rule_file_read_error",
                        "file": str(rf),
                        "finding": f"{rf.name} could not read one or more @[label](path) include targets; reported byte and token totals are lower bounds.",
                        "remediation": "Check file permissions and paths for included rule files.",
                    }
                )
            combined_content += "\n" + expanded_text
        except Exception as exc:
            if str(rf) not in incomplete_rule_files:
                incomplete_rule_files.append(str(rf))
            discrepancies.append(
                {
                    "type": "rule_file_read_error",
                    "file": str(rf),
                    "finding": f"Could not read {rf.name}: {exc}",
                    "remediation": "Check file permissions and UTF-8 encoding.",
                }
            )

    est_rule_tokens = round(always_on_rule_bytes / 4)
    if est_rule_tokens > AGGREGATE_RULES_TOKEN_BUDGET:
        discrepancies.append(
            {
                "type": "aggregate_rules_over_token_budget",
                "finding": f"Always-on rules estimate ~{est_rule_tokens} tokens, exceeding Antigravity's 20,000-token defaultRulesBudget.",
                "remediation": "Disclose domain-specific rules in rules/*.md with 'trigger: model_decision' to prevent automatic demotion.",
            }
        )

    # Check for 'gh CLI is not installed' false negative
    if "gh cli is not installed" in combined_content.lower():
        if binaries.get("gh", {}).get("installed"):
            discrepancies.append(
                {
                    "type": "false_negative",
                    "tool": "gh",
                    "finding": "Rules declare gh CLI is not installed, but gh is actively present on PATH.",
                    "remediation": "Update GEMINI.md to authorize direct gh CLI operations.",
                }
            )

    # Check for missing tools that rules require or authorize
    for tool_name in (
        "rg",
        "fd",
        "jq",
        "gh",
        "git",
        "dotnet",
        "curl",
        "python",
        "python3",
        "uv",
        "node",
        "pnpm",
        "npm",
        "cargo",
        "go",
        "agy",
    ):
        if f"`{tool_name}`" in combined_content or f" {tool_name} " in combined_content:
            if tool_name in binaries and not binaries.get(tool_name, {}).get(
                "installed"
            ):
                discrepancies.append(
                    {
                        "type": "missing_required_binary",
                        "tool": tool_name,
                        "finding": f"Rules reference {tool_name}, but the executable is absent from PATH.",
                        "remediation": f"Install {tool_name} via native package manager.",
                    }
                )

    result = {
        "config_found": True,
        "config_path": str(primary_config_path),
        "hooks_configured": bool(active_hook_files),
        "hook_files_checked": [str(p) for p in active_hook_files],
        "total_rule_bytes": total_rule_bytes,
        "always_on_rule_bytes": always_on_rule_bytes,
        "conditional_rule_bytes": conditional_rule_bytes,
        "estimated_rule_tokens": est_rule_tokens,
        "rule_totals_incomplete": bool(incomplete_rule_files),
        "discrepancies": discrepancies,
    }
    if incomplete_rule_files:
        result["incomplete_rule_files"] = incomplete_rule_files
    return result


def run_probe(output_dir=None, workspace_dir=None):
    """Executes the host environment probe and writes a structured summary."""
    sys_info = {
        "os": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "timestamp": datetime.now().isoformat(),
    }

    py_info = probe_python_environment()
    binaries = probe_host_binaries()
    surfaces = probe_antigravity_surfaces()
    config_audit = probe_global_configuration_discrepancies(
        binaries, workspace_dir=workspace_dir
    )

    summary = {
        "system": sys_info,
        "python": py_info,
        "antigravity_surfaces": surfaces,
        "binaries": binaries,
        "configuration_audit": config_audit,
    }

    out_path = Path(output_dir) if output_dir else Path.cwd()
    out_path.mkdir(parents=True, exist_ok=True)
    target_file = out_path / "host_environment_probe.json"
    with open(target_file, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)

    # Print human-readable summary
    print("=== Host Environment & Tooling Probe ===")
    print(f"OS: {sys_info['os']} {sys_info['release']} ({sys_info['machine']})")
    print(
        f"Python: {py_info['version']} (stdout: {py_info['stdout_encoding']}, env: {py_info['env_pythonioencoding'] or 'unset'})"
    )
    print(
        f"Stdout Test: {'PASSED' if py_info['stdout_test_passed'] else 'FAILED: ' + str(py_info['encoding_error'])}"
    )
    print("\nPlatform Binaries:")
    for b_name, b_data in binaries.items():
        status = "INSTALLED" if b_data.get("installed") else "MISSING"
        ver = f"({b_data.get('version')})" if b_data.get("version") else ""
        print(f"  - {b_name:<10}: {status:<10} {ver}")

    if config_audit["discrepancies"]:
        print("\nRule Discrepancies Detected:")
        for disc in config_audit["discrepancies"]:
            print(f"  - [{disc['type']}] {disc['finding']}")
    else:
        print("\nRule Discrepancies: None detected.")

    print(f"\nProbe report written to: {target_file}")
    return target_file


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="Host Environment & Tooling Probe")
    parser.add_argument(
        "output_dir",
        nargs="?",
        default=None,
        help="Directory to save host_environment_probe.json",
    )
    parser.add_argument(
        "--workspace",
        default=None,
        help="Optional workspace directory to audit project-scoped rules, .agents/hooks.json, and custom agents",
    )
    args = parser.parse_args()
    run_probe(args.output_dir, workspace_dir=args.workspace)
