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
import getpass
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
SKILL_BODY_BYTE_CAP = 24000
MAX_RULE_INCLUDE_VISITS = 256
MAX_RULE_INCLUDE_INPUT_BYTES = 256 * 1024
MAX_MANIFEST_VISITS = 64
AGGREGATE_RULES_TOKEN_BUDGET = 20000
AGGREGATE_CUSTOMIZATION_TOKEN_BUDGET = 20000
VALID_RULE_TRIGGERS = frozenset({"always_on", "model_decision", "glob", "manual"})
STANDALONE_ALLOWED_FM_KEYS = frozenset({"description", "summary"})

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
    ".antigravity-plugin/plugin.json",
    "plugin.json",
    ".gemini-plugin/plugin.json",
    ".plugin/plugin.json",
)
PORTABLE_HOOKS_METADATA_KEYS = frozenset(
    {"$schema", "description", "name", "version", "enabled"}
)
PORTABLE_HOOK_EVENTS = frozenset(
    {
        "SessionStart",
        "UserPromptSubmit",
        "PreToolUse",
        "PostToolUse",
        "PreCompact",
        "Stop",
        "SubagentStop",
        "Notification",
    }
)
VALID_SIDECAR_BUILTINS = frozenset({"schedule"})
SIDECAR_RUNTIME_PROVIDED_BINARIES = frozenset({"agentapi"})
AGENT_PLUGINS_MANIFEST_SCHEMA_RE = re.compile(
    r"^https?://agent-plugins\.org/schemas/(?:1\.0\.0|1\.1\.0)/plugin\.schema\.json$",
    re.IGNORECASE,
)
AGENT_PLUGINS_HOOKS_SCHEMA_RE = re.compile(
    r"^https?://agent-plugins\.org/schemas/(?:1\.0\.0|1\.1\.0)/hooks\.schema\.json$",
    re.IGNORECASE,
)
MULTI_TOOL_PLUGIN_MARKERS = (
    ".claude-plugin",
    ".cursor-plugin",
    "gemini-extension.json",
)


def _strip_jsonc(raw_text):
    """Strip JSONC // line comments, /* */ block comments, and trailing commas outside string literals."""
    out = []
    non_str_commas = set()
    in_str = False
    i = 0
    n = len(raw_text)
    while i < n:
        ch = raw_text[i]
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(raw_text[i + 1])
                i += 2
                continue
            if ch == '"':
                in_str = False
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append(ch)
            i += 1
            continue
        if ch == "/" and i + 1 < n and raw_text[i + 1] == "/":
            i += 2
            while i < n and raw_text[i] != "\n":
                i += 1
            continue
        if ch == "/" and i + 1 < n and raw_text[i + 1] == "*":
            end = raw_text.find("*/", i + 2)
            if end == -1:
                raise ValueError("Unterminated block comment in JSONC")
            newlines = raw_text[i + 2 : end].count("\n")
            if newlines:
                out.extend(["\n"] * newlines)
            else:
                out.append(" ")
            i = end + 2
            continue
        if ch in ("}", "]"):
            j = len(out) - 1
            while j >= 0 and out[j] in (" ", "\t", "\r", "\n"):
                j -= 1
            if j in non_str_commas:
                out[j] = " "
                non_str_commas.discard(j)
            out.append(ch)
            i += 1
            continue
        if ch == ",":
            k = len(out) - 1
            while k >= 0 and out[k] in (" ", "\t", "\r", "\n"):
                k -= 1
            prev_sig = out[k] if k >= 0 else ""
            if prev_sig not in ("", "{", "[", ",", ":"):
                non_str_commas.add(len(out))
        out.append(ch)
        i += 1
    return "".join(out)


def _loads_jsonc(raw_text):
    """Parse JSON or JSONC (comments and trailing commas), preferring fast stdlib json.loads."""
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError:
        return json.loads(_strip_jsonc(raw_text))


def _is_agent_plugins_spec(manifest_dict, manifest_relpath=""):
    """Return True when a plugin manifest uses supported Agent Plugins 1.0/1.1 identifiers or legacy .plugin layout."""
    if manifest_relpath == ".plugin/plugin.json":
        return True
    if not isinstance(manifest_dict, dict):
        return False
    schema_url = str(manifest_dict.get("$schema") or "").strip()
    return bool(AGENT_PLUGINS_MANIFEST_SCHEMA_RE.match(schema_url))


def _active_platform_username():
    """Return active username using USERNAME on Windows and USER on POSIX, falling back to OS account."""
    env_key = "USERNAME" if platform.system() == "Windows" else "USER"
    user_val = (os.environ.get(env_key) or "").strip()
    if not user_val:
        try:
            user_val = getpass.getuser().strip()
        except Exception:
            user_val = ""
    return user_val


def _resolve_personal_customization_dir(
    repo_root, discrepancies=None, return_status=False
):
    """Resolve <repo_root>/.gemini/config.json personal_customization_dir safely inside repo_root."""

    def _ret(val, had_error=False):
        return (val, had_error) if return_status else val

    if not repo_root:
        return _ret(None, False)
    try:
        root_path = Path(repo_root).resolve()
    except OSError:
        return _ret(None, False)
    cfg_file = root_path / ".gemini" / "config.json"
    if not cfg_file.exists() and not cfg_file.is_symlink():
        return _ret(None, False)
    if not cfg_file.is_file():
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "repo_gemini_config_error",
                    "file": str(cfg_file),
                    "finding": f"Repository config '{cfg_file}' is unreadable or a broken symlink.",
                    "remediation": f"Fix or remove '{cfg_file}'.",
                }
            )
        return _ret(None, True)
    try:
        raw_cfg = cfg_file.read_text(encoding="utf-8")
        data = _loads_jsonc(raw_cfg)
    except Exception as exc:
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "repo_gemini_config_error",
                    "file": str(cfg_file),
                    "finding": f"Could not parse repository '{cfg_file}': {exc}",
                    "remediation": f"Fix JSON syntax in '{cfg_file}'.",
                }
            )
        return _ret(None, True)
    if not isinstance(data, dict):
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "repo_gemini_config_error",
                    "file": str(cfg_file),
                    "finding": f"Repository '{cfg_file}' root must be a JSON object.",
                    "remediation": f"Replace root value in '{cfg_file}' with a JSON object.",
                }
            )
        return _ret(None, True)
    if "personal_customization_dir" not in data:
        return _ret(None, False)
    raw_dir = data.get("personal_customization_dir")
    if not isinstance(raw_dir, str) or not raw_dir.strip():
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "invalid_personal_customization_dir",
                    "file": str(cfg_file),
                    "finding": "'personal_customization_dir' in .gemini/config.json must be a non-empty relative path string.",
                    "remediation": "Set 'personal_customization_dir' to a relative directory inside the repository (e.g. \"people/{user}\").",
                }
            )
        return _ret(None, True)
    tpl = raw_dir.strip()
    if "{user}" in tpl:
        user_val = _active_platform_username()
        if not user_val or "/" in user_val or "\\" in user_val or ".." in user_val:
            if discrepancies is not None:
                discrepancies.append(
                    {
                        "type": "invalid_personal_customization_dir",
                        "file": str(cfg_file),
                        "finding": "Could not resolve a safe platform username for '{user}' in personal_customization_dir.",
                        "remediation": "Ensure USER (POSIX) or USERNAME (Windows) is set to a valid account name without path separators.",
                    }
                )
            return _ret(None, True)
        tpl = tpl.replace("{user}", user_val)
    if os.path.isabs(tpl) or tpl.startswith("~"):
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "invalid_personal_customization_dir",
                    "file": str(cfg_file),
                    "finding": f"personal_customization_dir '{raw_dir}' must be relative to the repository root, not absolute or tilde-prefixed.",
                    "remediation": "Use a repository-relative path such as 'people/{user}'.",
                }
            )
        return _ret(None, True)
    try:
        cand = (root_path / tpl).resolve()
        cand.relative_to(root_path)
    except (OSError, ValueError, RuntimeError):
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "invalid_personal_customization_dir",
                    "file": str(cfg_file),
                    "finding": f"personal_customization_dir '{raw_dir}' resolves outside the repository root.",
                    "remediation": "Keep personal_customization_dir strictly inside the repository root.",
                }
            )
        return _ret(None, True)
    if cand == root_path:
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "invalid_personal_customization_dir",
                    "file": str(cfg_file),
                    "finding": "personal_customization_dir cannot point to the repository root itself.",
                    "remediation": "Point personal_customization_dir to a dedicated subdirectory such as 'people/{user}'.",
                }
            )
        return _ret(None, True)
    if not cand.exists():
        return _ret(None, False)
    if not cand.is_dir():
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "invalid_personal_customization_dir",
                    "file": str(cfg_file),
                    "finding": f"personal_customization_dir '{cand}' exists but is not a directory.",
                    "remediation": f"Replace '{cand}' with a directory.",
                }
            )
        return _ret(None, True)
    return _ret(cand, False)


def _strip_yaml_trailing_comment(val):
    """Strip an unquoted trailing YAML comment (# ...) while preserving # inside quotes."""
    if not val:
        return val
    in_quote = None
    i = 0
    n = len(val)
    while i < n:
        ch = val[i]
        if in_quote:
            if in_quote == '"' and ch == "\\" and i + 1 < n:
                i += 2
                continue
            if in_quote == "'" and ch == "'" and i + 1 < n and val[i + 1] == "'":
                i += 2
                continue
            if ch == in_quote:
                in_quote = None
        else:
            if ch in ('"', "'") and (i == 0 or val[i - 1].isspace()):
                in_quote = ch
            elif ch == "#" and (i == 0 or val[i - 1].isspace()):
                return val[:i].rstrip()
        i += 1
    return val.rstrip()


def _strip_unquoted_yaml_comment(val):
    if not val:
        return val
    cleaned = _strip_yaml_trailing_comment(val).strip()
    if len(cleaned) >= 2 and cleaned[0] in ('"', "'") and cleaned[-1] == cleaned[0]:
        return cleaned[1:-1]
    return cleaned.strip("\"'")


def _extract_frontmatter_info(text):
    """Parse lightweight YAML frontmatter keys and list items without external dependencies."""
    m = FRONTMATTER_BLOCK_RE.match(text or "")
    if not m:
        return False, {}, []
    raw_fm = m.group(1)
    scalars = {}
    declared_keys = set()
    tools_list = []
    active_list_key = None
    block_scalar_indent = None
    block_scalar_key = None
    block_scalar_lines = []

    def _flush_block_scalar():
        nonlocal block_scalar_indent, block_scalar_key, block_scalar_lines
        if block_scalar_key is not None:
            scalars[block_scalar_key] = " ".join(block_scalar_lines).strip()
        block_scalar_indent = None
        block_scalar_key = None
        block_scalar_lines = []

    for line in raw_fm.splitlines():
        stripped = line.strip()
        if block_scalar_indent is not None:
            if not stripped:
                continue
            indent = len(line) - len(line.lstrip(" "))
            if indent > block_scalar_indent:
                block_scalar_lines.append(stripped)
                continue
            _flush_block_scalar()
        if not stripped or stripped.startswith("#"):
            continue
        if active_list_key is not None:
            if stripped.startswith("- "):
                item = _strip_unquoted_yaml_comment(stripped[2:].strip())
                if active_list_key == "tools" and item:
                    tools_list.append(item)
                elif active_list_key in ("globs", "glob"):
                    scalars["__globs_is_list__"] = "true"
                continue
            elif not line[:1].isspace():
                active_list_key = None
        if ":" in stripped and not stripped.startswith("- ") and not line[:1].isspace():
            k, v = stripped.split(":", 1)
            key = k.strip().lower()
            raw_val = _strip_yaml_trailing_comment(v.strip())
            if key:
                declared_keys.add(key)
            if raw_val and raw_val[0] in (">", "|") and len(raw_val) <= 3:
                block_scalar_indent = len(line) - len(line.lstrip(" "))
                block_scalar_key = key
                block_scalar_lines = []
                scalars[key] = ""
                continue
            if key == "tools":
                if raw_val.startswith("[") and raw_val.endswith("]"):
                    for part in raw_val[1:-1].split(","):
                        p_clean = part.strip().strip("\"'")
                        if p_clean:
                            tools_list.append(p_clean)
                elif not raw_val:
                    active_list_key = "tools"
            elif key in ("globs", "glob") and (
                (raw_val.startswith("[") and raw_val.endswith("]")) or not raw_val
            ):
                if raw_val.startswith("[") and raw_val.endswith("]"):
                    scalars["__globs_is_list__"] = "true"
                    scalars[key] = raw_val
                else:
                    scalars[key] = ""
                    active_list_key = key
            else:
                is_quoted = (
                    len(raw_val) >= 2
                    and raw_val[0] in ('"', "'")
                    and raw_val[-1] == raw_val[0]
                )
                is_yaml_num = (
                    not is_quoted
                    and re.fullmatch(
                        r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?", raw_val
                    )
                    is not None
                )
                if key in ("globs", "glob") and (
                    raw_val.lower() in ("null", "~", "true", "false")
                    or (raw_val.startswith("{") and raw_val.endswith("}"))
                    or is_yaml_num
                ):
                    scalars["__globs_non_string__"] = "true"
                    scalars[key] = ""
                else:
                    scalars[key] = _strip_unquoted_yaml_comment(v.strip())
    _flush_block_scalar()
    if declared_keys:
        scalars["__declared_keys__"] = sorted(declared_keys)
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

        if rel_raw == "~":
            candidates = [Path.home()]
        elif rel_raw.startswith("~/") or rel_raw.startswith("~\\"):
            candidates = [Path.home() / rel_raw[2:]]
        else:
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
                m_inc_fm = FRONTMATTER_BLOCK_RE.match(inc_text)
                if m_inc_fm:
                    inc_text = inc_text[m_inc_fm.end() :]
                elif hit_input_limit and (
                    inc_text == "---" or inc_text.startswith("---\n")
                ):
                    state["input_limit_exceeded"] = True
                    matched_cand = True
                    break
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


_SEMVER_SKILL_DIR_RE = re.compile(
    r"^v?(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?(?:\+([0-9A-Za-z.-]+))?$"
)


def _semver_sort_key(ver_str):
    """Return SemVer comparison key (release > pre-release) or None if not a valid SemVer directory name."""
    m = _SEMVER_SKILL_DIR_RE.match(ver_str or "")
    if not m:
        return None
    major, minor, patch = int(m.group(1)), int(m.group(2)), int(m.group(3))
    prerelease = m.group(4)
    if not prerelease:
        return (major, minor, patch, 1, ())
    pre_parts = []
    for tok in prerelease.split("."):
        if tok.isdigit():
            pre_parts.append((0, int(tok), ""))
        else:
            pre_parts.append((1, 0, tok))
    return (major, minor, patch, 0, tuple(pre_parts))


def _resolve_skill_md_in_dir(pkg_dir):
    """Resolve SKILL.md inside a skill folder, supporting direct SKILL.md and versioned <pkg>/<stable|semver>/SKILL.md."""
    if pkg_dir is None or not pkg_dir.exists() or not pkg_dir.is_dir():
        return None
    direct_md = pkg_dir / "SKILL.md"
    if direct_md.is_file():
        return direct_md
    stable_md = pkg_dir / "stable" / "SKILL.md"
    if (pkg_dir / "stable").is_dir() and stable_md.is_file():
        return stable_md
    best_key = None
    best_md = None
    try:
        sub_entries = sorted(pkg_dir.iterdir())
    except OSError:
        return None
    for vdir in sub_entries:
        if not vdir.is_dir():
            continue
        skey = _semver_sort_key(vdir.name)
        if skey is None:
            continue
        vmd = vdir / "SKILL.md"
        if vmd.is_file() and (best_key is None or skey >= best_key):
            best_key = skey
            best_md = vmd
    return best_md


def _iter_skills_in_root(skills_root):
    """Yield (logical_skill_name, skill_pkg_dir, skill_md_path) across direct and versioned skill directories."""
    if skills_root is None or not skills_root.exists() or not skills_root.is_dir():
        return
    try:
        children = sorted(skills_root.iterdir())
    except OSError:
        return
    for pkg_dir in children:
        if not pkg_dir.is_dir():
            continue
        resolved_md = _resolve_skill_md_in_dir(pkg_dir)
        if resolved_md is not None:
            yield (pkg_dir.name, pkg_dir, resolved_md)


def _infer_manifest_home_dir(manifest_file, home_dir=None):
    if home_dir is not None:
        return Path(home_dir)
    if manifest_file is not None:
        for anc in [manifest_file.parent] + list(manifest_file.parents):
            if anc.name == "config" and anc.parent.name == ".gemini":
                return anc.parent.parent
    return Path.home()


def _is_ignored_entry_include_pattern(pat):
    if not isinstance(pat, str):
        return True
    norm = pat.replace("\\", "/")
    if not norm or norm.startswith("/"):
        return True
    return ".." in [seg for seg in norm.split("/") if seg]


def _match_manifest_dir_filter(dpath, labels, patterns, exact_match=False):
    """Match a customization directory against manifest include_only/exclude patterns (supporting /segment anchor and raw suffix)."""
    lbl_tuple = tuple(labels or ((dpath.name,) if dpath is not None else ()))
    if not exact_match:
        return any(_matches_any_pattern(lbl, patterns) for lbl in lbl_tuple)
    plain_names = set()
    path_cands = []
    if dpath is not None:
        plain_names.add(dpath.name)
        dp_posix = dpath.as_posix().rstrip("/")
        if dp_posix:
            path_cands.append(dp_posix)
    for lbl in lbl_tuple:
        if not isinstance(lbl, str):
            continue
        clean_lbl = lbl.replace("\\", "/").strip("/")
        if not clean_lbl:
            continue
        path_cands.append(clean_lbl)
        if "/" not in clean_lbl:
            plain_names.add(clean_lbl)
    for pat in patterns or ():
        if not isinstance(pat, str):
            continue
        p_raw = pat.replace("\\", "/").rstrip("/")
        if not p_raw:
            continue
        if "/" not in p_raw:
            if p_raw in plain_names:
                return True
        elif p_raw.startswith("/"):
            for pc in path_cands:
                anchored = pc if pc.startswith("/") else f"/{pc}"
                if anchored.endswith(p_raw):
                    return True
        else:
            for pc in path_cands:
                if pc.endswith(p_raw):
                    return True
    return False


def _resolve_manifest_path(
    raw_path,
    manifest_file,
    fallback_root=None,
    discrepancies=None,
    base_root=None,
    home_dir=None,
):
    if not isinstance(raw_path, str) or not raw_path.strip():
        return None
    p_str = raw_path.strip()
    if p_str == "~":
        return _infer_manifest_home_dir(manifest_file, home_dir)
    if p_str.startswith("~/") or p_str.startswith("~\\"):
        rel_tail = p_str[2:].replace("\\", "/").lstrip("/")
        h_dir = _infer_manifest_home_dir(manifest_file, home_dir)
        return (h_dir / rel_tail) if rel_tail else h_dir
    if p_str.startswith("~"):
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "manifest_tilde_path_unsupported",
                    "file": str(manifest_file),
                    "path": p_str,
                    "finding": f"{manifest_file.name} uses '~user' tilde path '{p_str}', which Antigravity discovery manifests do not expand (only '~' and '~/' expand to home).",
                    "remediation": f"Replace '{p_str}' in {manifest_file.name} with '~/...' or an absolute path.",
                }
            )
        return None
    p_obj = Path(p_str)
    if p_obj.is_absolute():
        return p_obj
    if base_root is not None:
        return Path(base_root) / p_obj
    base_parent = manifest_file.parent
    if base_parent.name in WORKSPACE_DOT_DIRS:
        cand = base_parent.parent / p_obj
        if cand.exists():
            return cand
    cand_direct = base_parent / p_obj
    if cand_direct.exists() or fallback_root is None:
        return cand_direct
    return Path(fallback_root) / p_obj


def _is_versioned_skill_package_dir(target_dir):
    if target_dir is None or not target_dir.is_dir():
        return False
    if (target_dir / "SKILL.md").is_file():
        return False
    if _resolve_skill_md_in_dir(target_dir) is None:
        return False
    try:
        sub_entries = sorted(target_dir.iterdir())
    except OSError:
        return False
    for child in sub_entries:
        if not child.is_dir():
            continue
        if child.name == "stable" or _semver_sort_key(child.name) is not None:
            continue
        if (child / "SKILL.md").is_file() or _resolve_skill_md_in_dir(
            child
        ) is not None:
            return False
    return True


def _has_customization_marker(target_dir, marker_relpaths):
    if not marker_relpaths:
        return False
    if any((target_dir / rel).is_file() for rel in marker_relpaths):
        return True
    if "SKILL.md" in marker_relpaths and _is_versioned_skill_package_dir(target_dir):
        return True
    return False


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
    exact_match=False,
    _return_records=False,
    base_root=None,
    return_excludes=False,
):
    """Resolve customization directories declared in plugins.json or skills.json (entries/inherits/include_only/exclude)."""
    if _state is None:
        _state = {
            "visits": 0,
            "max_visits": max_visits,
            "budget_exceeded": False,
            "reported_budget_exceeded": False,
            "cache": {},
        }

    def _ret_empty():
        if _return_records:
            return []
        return ([], []) if return_excludes else []

    if _depth > 8:
        _state["hit_depth_limit"] = True
        return _ret_empty()
    if (
        _state["budget_exceeded"]
        or not manifest_file.exists()
        or not manifest_file.is_file()
    ):
        return _ret_empty()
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
        return _ret_empty()
    _state["visits"] += 1

    active_visited = set(_visited or ())
    try:
        resolved_mf = str(manifest_file.resolve())
    except OSError:
        resolved_mf = str(manifest_file)
    if resolved_mf in active_visited:
        _state["hit_cycle"] = True
        return _ret_empty()

    cache_key = (
        resolved_mf,
        str(manifest_file.parent),
        _depth,
        str(fallback_root) if fallback_root is not None else "",
        str(base_root) if base_root is not None else "",
        tuple(marker_relpaths or ()),
        frozenset(active_visited),
        bool(exact_match),
    )
    if cache_key in _state["cache"]:
        cached_recs, cached_exc = _state["cache"][cache_key]
        cached_recs = list(cached_recs)
        if _return_records:
            return cached_recs
        dirs_out = [d for d, _lbls in cached_recs]
        return (dirs_out, list(cached_exc)) if return_excludes else dirs_out

    active_visited.add(resolved_mf)

    try:
        data = json.loads(manifest_file.read_text(encoding="utf-8", errors="ignore"))
    except Exception as exc:
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "manifest_parse_error",
                    "file": str(manifest_file),
                    "finding": f"Could not parse {manifest_file.name}: {exc}",
                    "remediation": f"Fix JSON syntax in {manifest_file.name}.",
                }
            )
        return _ret_empty()
    if not isinstance(data, dict):
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "invalid_manifest_field",
                    "file": str(manifest_file),
                    "finding": f"{manifest_file.name} must contain a top-level JSON object.",
                    "remediation": f"Update {manifest_file.name} to a JSON object with 'entries'/'inherits'.",
                }
            )
        return []

    prev_hit_cycle = _state.get("hit_cycle", False)
    prev_hit_depth_limit = _state.get("hit_depth_limit", False)
    _state["hit_cycle"] = False
    _state["hit_depth_limit"] = False
    discovered = []
    seen_discovered = {}

    def _add_discovered(dpath, labels=None):
        try:
            rd = str(dpath.resolve())
        except OSError:
            rd = str(dpath)
        lbls = tuple(dict.fromkeys(labels if labels else (dpath.name,)))
        key = (dpath.name, rd)
        if key not in seen_discovered:
            seen_discovered[key] = len(discovered)
            discovered.append((dpath, lbls))
        else:
            idx = seen_discovered[key]
            prev_d, prev_lbls = discovered[idx]
            discovered[idx] = (prev_d, tuple(dict.fromkeys(prev_lbls + lbls)))

    def _match_filter(name, pats):
        if exact_match:
            norm = (name or "").replace("\\", "/").strip("/")
            return any(
                isinstance(p, str) and p.replace("\\", "/").strip("/") == norm
                for p in (pats or ())
            )
        return _matches_any_pattern(name, pats)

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

    top_exclude, _ = _validate_filter_field(data, "exclude")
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
        raw_inh_path = inh.get("path")
        if not isinstance(raw_inh_path, str) or not raw_inh_path.strip():
            _state["incomplete"] = True
            if discrepancies is not None:
                discrepancies.append(
                    {
                        "type": "invalid_manifest_field",
                        "file": str(manifest_file),
                        "finding": f"{manifest_file.name} inherits entry is missing required non-empty string 'path'.",
                        "remediation": f"Provide a valid 'path' string for every object in 'inherits' in {manifest_file.name}.",
                    }
                )
            continue
        inh_path = _resolve_manifest_path(
            raw_inh_path,
            manifest_file,
            fallback_root=fallback_root,
            discrepancies=discrepancies,
            base_root=base_root,
        )
        if inh_path is None:
            _state["incomplete"] = True
            continue
        for child_dir, child_labels in _collect_json_manifest_dirs(
            inh_path,
            fallback_root=fallback_root,
            marker_relpaths=marker_relpaths,
            _visited=active_visited,
            _depth=_depth + 1,
            discrepancies=discrepancies,
            _state=_state,
            max_visits=max_visits,
            exact_match=exact_match,
            _return_records=True,
        ):
            if inc_only and not _match_manifest_dir_filter(
                child_dir, child_labels, inc_only, exact_match=exact_match
            ):
                continue
            if exc_list and _match_manifest_dir_filter(
                child_dir, child_labels, exc_list, exact_match=exact_match
            ):
                continue
            if top_exclude and _match_manifest_dir_filter(
                child_dir, child_labels, top_exclude, exact_match=exact_match
            ):
                continue
            _add_discovered(child_dir, child_labels)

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
        had_inc_only = bool(inc_only)
        valid_inc_only = []
        for raw_pat in inc_only or ():
            if _is_ignored_entry_include_pattern(raw_pat):
                if (
                    discrepancies is not None
                    and isinstance(raw_pat, str)
                    and raw_pat.strip()
                ):
                    discrepancies.append(
                        {
                            "type": "ignored_manifest_include_pattern",
                            "file": str(manifest_file),
                            "pattern": raw_pat,
                            "finding": f"{manifest_file.name} entries[].include_only pattern '{raw_pat}' starts with '/' or contains '..', which Antigravity ignores.",
                            "remediation": f"Use a relative subpath under 'path' without leading '/' or '..' in {manifest_file.name}.",
                        }
                    )
                continue
            valid_inc_only.append(raw_pat)
        ent_raw = _resolve_manifest_path(
            ent.get("path"),
            manifest_file,
            fallback_root=fallback_root,
            discrepancies=discrepancies,
            base_root=base_root,
        )
        ent_dir = _normalize_manifest_entry_dir(ent_raw, marker_relpaths)
        if ent_dir is None or not ent_dir.exists() or not ent_dir.is_dir():
            continue
        has_direct_marker = bool(
            marker_relpaths
            and any((ent_dir / rel).is_file() for rel in marker_relpaths)
        )
        has_pkg_marker = has_direct_marker or _has_customization_marker(
            ent_dir, marker_relpaths
        )
        rel_inc_matches_child = False
        if has_pkg_marker and not has_direct_marker and valid_inc_only:
            for raw_inc in valid_inc_only:
                if not isinstance(raw_inc, str):
                    continue
                if "/" in raw_inc or "\\" in raw_inc:
                    rel_norm = raw_inc.replace("\\", "/").strip("/")
                    if rel_norm:
                        cand_c = ent_dir / rel_norm
                        if cand_c.is_dir() and _has_customization_marker(
                            cand_c, marker_relpaths
                        ):
                            rel_inc_matches_child = True
                            break
                else:
                    try:
                        for cdir in ent_dir.iterdir():
                            if (
                                cdir.is_dir()
                                and _match_filter(cdir.name, (raw_inc,))
                                and _has_customization_marker(cdir, marker_relpaths)
                            ):
                                rel_inc_matches_child = True
                                break
                    except OSError:
                        pass
                    if rel_inc_matches_child:
                        break
        if has_direct_marker or (has_pkg_marker and not rel_inc_matches_child):
            ename = ent_dir.name
            if had_inc_only and not (
                valid_inc_only and _match_filter(ename, valid_inc_only)
            ):
                continue
            if exc_list and _match_manifest_dir_filter(
                ent_dir, (ename,), exc_list, exact_match=exact_match
            ):
                continue
            if top_exclude and _match_manifest_dir_filter(
                ent_dir, (ename,), top_exclude, exact_match=exact_match
            ):
                continue
            discovered.append((ent_dir, (ename,)))
            continue

        seen_ent = set()
        nested_inc = [
            p for p in valid_inc_only if isinstance(p, str) and ("/" in p or "\\" in p)
        ]
        flat_inc = [
            p
            for p in valid_inc_only
            if isinstance(p, str) and "/" not in p and "\\" not in p
        ]

        if not had_inc_only or flat_inc:
            try:
                sub_entries = sorted(ent_dir.iterdir())
            except OSError:
                sub_entries = []
            for child_dir in sub_entries:
                if not child_dir.is_dir():
                    continue
                if (
                    has_pkg_marker
                    and marker_relpaths
                    and not _has_customization_marker(child_dir, marker_relpaths)
                ):
                    continue
                cname = child_dir.name
                if had_inc_only and not _match_filter(cname, flat_inc):
                    continue
                if exc_list and _match_manifest_dir_filter(
                    child_dir, (cname,), exc_list, exact_match=exact_match
                ):
                    continue
                if top_exclude and _match_manifest_dir_filter(
                    child_dir, (cname,), top_exclude, exact_match=exact_match
                ):
                    continue
                try:
                    rc = str(child_dir.resolve())
                except OSError:
                    rc = str(child_dir)
                ent_key = (cname, rc)
                if ent_key not in seen_ent:
                    seen_ent.add(ent_key)
                    discovered.append((child_dir, (cname,)))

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
                if exc_list and _match_manifest_dir_filter(
                    cand_dir, (cname, rel_norm), exc_list, exact_match=exact_match
                ):
                    continue
                if top_exclude and _match_manifest_dir_filter(
                    cand_dir, (cname, rel_norm), top_exclude, exact_match=exact_match
                ):
                    continue
                rc = str(cand_resolved)
                ent_key = (cname, rc)
                if ent_key not in seen_ent:
                    seen_ent.add(ent_key)
                    discovered.append(
                        (cand_dir, tuple(dict.fromkeys((cname, rel_norm))))
                    )

    subtree_hit_cycle = _state.get("hit_cycle", False)
    subtree_hit_depth_limit = _state.get("hit_depth_limit", False)
    if (
        not _state["budget_exceeded"]
        and not subtree_hit_cycle
        and not subtree_hit_depth_limit
    ):
        _state["cache"][cache_key] = (list(discovered), list(top_exclude))
    _state["hit_cycle"] = prev_hit_cycle or subtree_hit_cycle
    _state["hit_depth_limit"] = prev_hit_depth_limit or subtree_hit_depth_limit
    if _return_records:
        return discovered
    dirs_out = [d for d, _lbls in discovered]
    return (dirs_out, list(top_exclude)) if return_excludes else dirs_out


def _read_native_plugin_manifest(plugin_dir):
    """Return (has_native_manifest, manifest_dict) for a plugin directory (supporting JSONC and Agent Plugins 1.0/1.1)."""
    for rel in NATIVE_PLUGIN_MANIFEST_RELPATHS:
        cand = plugin_dir / rel
        if cand.exists() and cand.is_file():
            try:
                data = _loads_jsonc(cand.read_text(encoding="utf-8", errors="ignore"))
                if isinstance(data, dict):
                    copied = dict(data)
                    copied["__manifest_relpath__"] = rel
                    return True, copied
            except Exception:
                return True, {"__manifest_relpath__": rel}
    return False, {}


def _discover_plugins_and_discrepancies(
    config_root,
    workspace_roots,
    discrepancies,
    marketplace_notes=None,
    return_details=False,
    personal_roots=None,
):
    """Discover enabled plugins and flag native plugins with misplaced hooks/hooks.json or ignored mcp.json."""
    config_overrides = {}
    marketplace_names = set()
    config_json = config_root / "config.json"
    if config_json.exists():
        try:
            cdata = json.loads(config_json.read_text(encoding="utf-8", errors="ignore"))
            raw_plugins = cdata.get("plugins") if isinstance(cdata, dict) else None
            if isinstance(raw_plugins, dict):
                for pname, pcfg in raw_plugins.items():
                    if isinstance(pcfg, bool):
                        config_overrides[pname] = pcfg
                    elif isinstance(pcfg, dict):
                        if "enabled" in pcfg:
                            config_overrides[pname] = bool(pcfg["enabled"])
                        inst_from = pcfg.get("installedFrom")
                        if isinstance(inst_from, dict) and inst_from.get("marketplace"):
                            marketplace_names.add(pname)
        except Exception:
            pass

    candidate_plugin_dirs = []
    plugin_parent_dirs = [config_root / "plugins"]
    for p_dir_pair in personal_roots or ():
        p_custom_dir, _repo_root = p_dir_pair
        for dot in WORKSPACE_DOT_DIRS:
            plugin_parent_dirs.append(p_custom_dir / dot / "plugins")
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
    for p_custom_dir, repo_root in personal_roots or ():
        for dot in WORKSPACE_DOT_DIRS:
            candidate_plugin_dirs.extend(
                _collect_json_manifest_dirs(
                    p_custom_dir / dot / "plugins.json",
                    fallback_root=repo_root,
                    base_root=repo_root,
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
    marketplace_plugin_dirs = set()
    plugin_manifests = {}
    seen_pdirs = set()
    global_plugins_parent = config_root / "plugins"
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
        manifest_rel = str(pj_data.get("__manifest_relpath__") or "")
        raw_decl_name = pj_data.get("name")
        declared_name = (
            raw_decl_name.strip()
            if isinstance(raw_decl_name, str) and raw_decl_name.strip()
            else pname
        )
        is_agent_plugins = _is_agent_plugins_spec(pj_data, manifest_rel)
        if declared_name in config_overrides:
            is_enabled = config_overrides[declared_name]
        elif pname in config_overrides:
            is_enabled = config_overrides[pname]
        else:
            is_enabled = not bool(pj_data.get("disabled", False))

        is_marketplace = (
            pname in marketplace_names or declared_name in marketplace_names
        ) and pdir.parent == global_plugins_parent
        sink = (
            marketplace_notes
            if (is_marketplace and marketplace_notes is not None)
            else discrepancies
        )

        if (
            is_enabled
            and is_native
            and not is_agent_plugins
            and (pdir / "hooks" / "hooks.json").exists()
            and not (pdir / "hooks.json").exists()
        ):
            sink.append(
                {
                    "type": "native_plugin_misplaced_hooks_json",
                    "file": str(pdir / "hooks" / "hooks.json"),
                    "finding": f"Native plugin '{pname}' places hooks.json inside hooks/hooks.json; Antigravity 2.0 only loads <plugin_dir>/hooks.json for native plugins.",
                    "remediation": f"Move hooks/hooks.json to {pdir / 'hooks.json'}.",
                }
            )

        if (
            is_enabled
            and is_native
            and not is_agent_plugins
            and not (pdir / "mcp_config.json").exists()
            and not any((pdir / m).exists() for m in MULTI_TOOL_PLUGIN_MARKERS)
        ):
            for ignored_name in ("mcp.json", ".mcp.json"):
                ignored_mcp = pdir / ignored_name
                if ignored_mcp.exists() and ignored_mcp.is_file():
                    sink.append(
                        {
                            "type": "ignored_plugin_mcp_file",
                            "file": str(ignored_mcp),
                            "finding": f"Native plugin '{pname}' ships '{ignored_name}' without 'mcp_config.json'; Antigravity ignores '{ignored_name}' unless the plugin declares the Agent Plugins $schema.",
                            "remediation": f"Rename '{ignored_name}' to 'mcp_config.json' (or declare the Agent Plugins $schema in plugin.json).",
                        }
                    )
                    break

        if is_enabled:
            enabled_plugin_dirs.append(pdir)
            plugin_manifests[resolved_pdir] = pj_data
            if is_marketplace:
                marketplace_plugin_dirs.add(resolved_pdir)

    if return_details:
        return enabled_plugin_dirs, marketplace_plugin_dirs, plugin_manifests
    return enabled_plugin_dirs


def _resolve_workspace_chain(workspace_dir):
    """Return ancestor directories from workspace_dir up to enclosing git or Jujutsu (.jj) root."""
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

    repo_root = None
    for cand in [start] + list(start.parents):
        if (cand / ".git").exists() or (cand / ".jj").exists():
            repo_root = cand
            break

    if repo_root is None:
        return [start]

    chain = []
    curr = start
    while True:
        chain.append(curr)
        if curr == repo_root or curr.parent == curr:
            break
        curr = curr.parent
    return chain


def _audit_hooks_file(
    hooks_path, discrepancies, is_plugin_hook=False, is_agent_plugins=False
):
    """Validate an Antigravity 2.0 or Agent Plugins 1.0/1.1 hooks.json file."""
    try:
        raw = hooks_path.read_text(encoding="utf-8", errors="ignore")
        data = _loads_jsonc(raw)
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

    def _check_hook_cmd_warnings(cmd_str, hook_name, ev_key, portable_mode=False):
        if "ephemeralMessage" in cmd_str:
            discrepancies.append(
                {
                    "type": "deprecated_ephemeral_message_hook",
                    "file": str(hooks_path),
                    "finding": f"Hook '{hook_name}' ({ev_key}) emits deprecated ephemeralMessage.",
                    "remediation": "Use systemMessage ({'systemMessage': {'systemMessage': '...'}}) instead of deprecated ephemeralMessage.",
                }
            )
        if is_plugin_hook:
            has_plugin_root_tpl = "${PLUGIN_ROOT}" in cmd_str
            has_unexpanded_plugin_data = "${PLUGIN_DATA}" in cmd_str and (
                os.name == "nt"
                or portable_mode
                or re.search(r"'[^']*\$\{PLUGIN_DATA\}[^']*'", cmd_str) is not None
            )
            if has_plugin_root_tpl or has_unexpanded_plugin_data:
                if portable_mode:
                    finding_msg = (
                        f"Portable plugin hook '{hook_name}' ({ev_key}) embeds ${{PLUGIN_ROOT}} or ${{PLUGIN_DATA}} in 'command'; "
                        "Agent Plugins 1.1 requires a bare executable or './' plugin-relative path in 'command' and expands placeholders in 'args'."
                    )
                    remediation_msg = "Use a bare executable or relative path (e.g., \"./scripts/check.sh\") in 'command' and pass placeholders such as \"${PLUGIN_DATA}\" in 'args'."
                else:
                    finding_msg = (
                        f"Native plugin hook '{hook_name}' ({ev_key}) embeds literal ${{PLUGIN_ROOT}} or unexpanded ${{PLUGIN_DATA}} in 'command'; "
                        "Antigravity executes native plugin hooks with cwd=<plugin_dir> without template substitution."
                    )
                    remediation_msg = 'Use a plugin-relative shell command (e.g., "node ./scripts/policy.mjs" or "./scripts/check.sh") and read $PLUGIN_DATA (or %PLUGIN_DATA% on Windows) from the shell environment.'
                discrepancies.append(
                    {
                        "type": "plugin_hook_literal_plugin_root",
                        "file": str(hooks_path),
                        "finding": finding_msg,
                        "remediation": remediation_msg,
                    }
                )

    def _check_matcher_warnings(matcher, hook_name, ev_key):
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

    raw_schema = data.get("$schema")
    if raw_schema is not None and not isinstance(raw_schema, str):
        discrepancies.append(
            {
                "type": "invalid_hook_event_structure",
                "file": str(hooks_path),
                "finding": f"'$schema' in {hooks_path.name} must be a string URL.",
                "remediation": "Set '$schema' to a valid schema URL string or remove it.",
            }
        )
        return

    has_portable_schema = bool(
        isinstance(raw_schema, str)
        and AGENT_PLUGINS_HOOKS_SCHEMA_RE.match(raw_schema.strip())
    )
    raw_hooks_wrapper = data.get("hooks")
    is_canonical_portable = isinstance(raw_hooks_wrapper, dict) and (
        has_portable_schema
        or (
            is_agent_plugins
            and set(data.keys()).issubset(PORTABLE_HOOKS_METADATA_KEYS | {"hooks"})
        )
    )

    if is_canonical_portable:
        if data.get("enabled") is False:
            return
        allowed_portable_events = (
            PORTABLE_HOOK_EVENTS | GROUPED_HOOK_EVENTS | FLAT_HOOK_EVENTS
        )
        for ev_key, ev_val in raw_hooks_wrapper.items():
            if ev_key == "enabled":
                continue
            if ev_key not in allowed_portable_events:
                discrepancies.append(
                    {
                        "type": "invalid_hook_event_structure",
                        "file": str(hooks_path),
                        "finding": f"Unsupported portable lifecycle event '{ev_key}' in {hooks_path.name}.",
                        "remediation": f"Use a supported Agent Plugins 1.1 event ({', '.join(sorted(PORTABLE_HOOK_EVENTS))}).",
                    }
                )
                continue
            if not isinstance(ev_val, list):
                discrepancies.append(
                    {
                        "type": "invalid_hook_event_structure",
                        "file": str(hooks_path),
                        "finding": f"{ev_key} in portable {hooks_path.name} must map to a list of hook handler entries.",
                        "remediation": f'Provide handler objects [{{"type": "command", "command": "./scripts/..."}}] under {ev_key}.',
                    }
                )
                continue
            for entry in ev_val:
                if not isinstance(entry, dict):
                    discrepancies.append(
                        {
                            "type": "invalid_hook_event_structure",
                            "file": str(hooks_path),
                            "finding": f"{ev_key} entry in portable {hooks_path.name} must be a JSON object.",
                            "remediation": f"Use handler objects with 'command' under {ev_key}.",
                        }
                    )
                    continue
                if "hooks" not in entry and "command" in entry:
                    raw_p_cmd = entry.get("command")
                    if not isinstance(raw_p_cmd, str) or not raw_p_cmd.strip():
                        discrepancies.append(
                            {
                                "type": "invalid_hook_event_structure",
                                "file": str(hooks_path),
                                "finding": f"{ev_key} entry in portable {hooks_path.name} must specify a non-empty executable 'command'.",
                                "remediation": f"Provide a non-empty executable path (e.g., \"./scripts/check.sh\") in 'command' under {ev_key}.",
                            }
                        )
                        continue
                    if ev_key in GROUPED_HOOK_EVENTS:
                        _check_matcher_warnings(
                            str(entry.get("matcher", "") or ""),
                            "portable-hooks",
                            ev_key,
                        )
                    _check_hook_cmd_warnings(
                        raw_p_cmd, "portable-hooks", ev_key, portable_mode=True
                    )
                elif isinstance(entry.get("hooks"), list):
                    if ev_key in GROUPED_HOOK_EVENTS:
                        _check_matcher_warnings(
                            str(entry.get("matcher", "") or ""),
                            "portable-hooks-compat",
                            ev_key,
                        )
                    for inner_h in entry["hooks"]:
                        if (
                            not isinstance(inner_h, dict)
                            or not isinstance(inner_h.get("command"), str)
                            or not inner_h.get("command", "").strip()
                        ):
                            discrepancies.append(
                                {
                                    "type": "invalid_hook_event_structure",
                                    "file": str(hooks_path),
                                    "finding": f"{ev_key} grouped compatibility entry in {hooks_path.name} lacks a non-empty string 'command'.",
                                    "remediation": f'Provide {{"command": "./scripts/..."}} handler entries in {ev_key}.',
                                }
                            )
                            continue
                        _check_hook_cmd_warnings(
                            inner_h["command"],
                            "portable-hooks-compat",
                            ev_key,
                            portable_mode=True,
                        )
                else:
                    discrepancies.append(
                        {
                            "type": "invalid_hook_event_structure",
                            "file": str(hooks_path),
                            "finding": f"{ev_key} entry in portable {hooks_path.name} lacks a non-empty string 'command'.",
                            "remediation": f'Provide {{"command": "./scripts/..."}} in {ev_key}.',
                        }
                    )
        return

    hook_groups = {k: v for k, v in data.items() if k != "$schema"}

    for hook_name, spec in hook_groups.items():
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
                    _check_matcher_warnings(
                        str(grp.get("matcher", "") or ""), hook_name, ev_key
                    )
                    for h in grp.get("hooks", []):
                        if isinstance(h, dict):
                            _check_hook_cmd_warnings(
                                str(h.get("command", "")), hook_name, ev_key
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
                    _check_hook_cmd_warnings(h.get("command", ""), hook_name, ev_key)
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


def _audit_mcp_servers_map(
    servers,
    mcp_path,
    binaries,
    discrepancies,
    plugin_root=None,
    is_agent_plugins=False,
    key_present=False,
):
    """Audit an mcpServers mapping for unsupported SSE endpoints and missing Stdio binaries."""
    if not isinstance(servers, dict):
        if key_present or servers is not None:
            got_type = "null" if servers is None else type(servers).__name__
            discrepancies.append(
                {
                    "type": "invalid_mcp_servers_field",
                    "file": str(mcp_path),
                    "finding": f"'mcpServers' in {mcp_path.name} must be a JSON object mapping server names to configurations, got {got_type}.",
                    "remediation": f"Set 'mcpServers' in {mcp_path.name} to a JSON object (e.g. {{}}).",
                }
            )
        return 0
    active_meta_bytes = 0
    for sname, scfg in servers.items():
        if not isinstance(sname, str):
            continue
        try:
            sname_bytes = f"mcp:{sname}\n".encode("utf-8")
        except UnicodeEncodeError:
            safe_label = sname.encode("utf-8", errors="backslashreplace").decode(
                "utf-8"
            )
            discrepancies.append(
                {
                    "type": "invalid_mcp_server_name",
                    "file": str(mcp_path),
                    "server": safe_label,
                    "finding": f"MCP server name '{safe_label}' in {mcp_path.name} contains invalid Unicode surrogates.",
                    "remediation": f"Rename MCP server '{safe_label}' in {mcp_path.name} to valid UTF-8 text.",
                }
            )
            continue
        if not isinstance(scfg, dict) or scfg.get("disabled") is True:
            continue
        active_meta_bytes += len(sname_bytes)
        portable_type = (
            scfg.get("type").strip().lower()
            if (is_agent_plugins and isinstance(scfg.get("type"), str))
            else ""
        )
        if is_agent_plugins and portable_type == "sse":
            discrepancies.append(
                {
                    "type": "unsupported_mcp_sse_transport",
                    "file": str(mcp_path),
                    "server": sname,
                    "finding": f"Portable MCP server '{sname}' declares 'type': 'sse', which Antigravity 2.0 does not support.",
                    "remediation": "Use 'type': 'streamable-http' (or 'http') with a Streamable HTTP endpoint or bridge via 'mcp-remote' over 'stdio'.",
                }
            )
        legacy_key = next((k for k in ("sseUrl", "httpUrl") if scfg.get(k)), None)
        if legacy_key is not None:
            discrepancies.append(
                {
                    "type": "unsupported_mcp_sse_transport",
                    "file": str(mcp_path),
                    "server": sname,
                    "finding": f"MCP server '{sname}' configures legacy '{legacy_key}' field, which Antigravity 2.0 does not support.",
                    "remediation": "Replace 'sseUrl'/'httpUrl' with 'url' (or 'serverUrl') pointing to a Streamable HTTP endpoint (typically '/mcp').",
                }
            )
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
            check_url_sse_suffix = not (
                is_agent_plugins and portable_type in ("streamable-http", "http", "sse")
            )
            if check_url_sse_suffix and parsed.path.rstrip("/").lower().endswith(
                "/sse"
            ):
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
            raw_cmd = cmd.strip()
            if plugin_root is not None and (
                "${PLUGIN_ROOT}" in raw_cmd or "${PLUGIN_DATA}" in raw_cmd
            ):
                remediation_msg = (
                    f"Use a bare executable or plugin-relative path (e.g. './scripts/server' or 'node') in 'command' and pass placeholders in 'args'/'env' for server '{sname}'."
                    if is_agent_plugins
                    else f"Invoke a runtime binary (e.g. 'python3' or 'node') in 'command' and pass '${{PLUGIN_ROOT}}/...' in 'args' for server '{sname}'."
                )
                discrepancies.append(
                    {
                        "type": "plugin_mcp_unsupported_command_placeholder",
                        "file": str(mcp_path),
                        "server": sname,
                        "tool": raw_cmd,
                        "finding": f"Plugin MCP server '{sname}' uses ${{PLUGIN_ROOT}}/${{PLUGIN_DATA}} in 'command'; neither Antigravity nor Agent Plugins 1.1 expands plugin path placeholders in 'command'.",
                        "remediation": remediation_msg,
                    }
                )
                continue
            if "${" in raw_cmd:
                continue
            expanded = os.path.expanduser(raw_cmd)
            if os.path.sep in expanded or (
                os.path.altsep and os.path.altsep in expanded
            ):
                cand_path = Path(expanded)
                if not cand_path.is_absolute() and plugin_root is not None:
                    cand_path = Path(plugin_root) / cand_path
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
    return active_meta_bytes


def _audit_mcp_config(
    mcp_path, binaries, discrepancies, plugin_root=None, is_agent_plugins=False
):
    """Audit mcp_config.json or Agent Plugins mcp.json for unsupported SSE endpoints and missing Stdio binaries."""
    try:
        data = _loads_jsonc(mcp_path.read_text(encoding="utf-8", errors="ignore"))
    except Exception as exc:
        discrepancies.append(
            {
                "type": "mcp_config_parse_error",
                "file": str(mcp_path),
                "finding": f"Could not parse {mcp_path.name}: {exc}",
                "remediation": f"Fix JSON syntax in {mcp_path.name}.",
            }
        )
        return 0
    if not isinstance(data, dict):
        discrepancies.append(
            {
                "type": "mcp_config_parse_error",
                "file": str(mcp_path),
                "finding": f"{mcp_path.name} must contain a top-level JSON object.",
                "remediation": f"Update {mcp_path.name} to a JSON object containing 'mcpServers'.",
            }
        )
        return 0
    has_mcp_key = "mcpServers" in data
    servers = data.get("mcpServers")
    if not has_mcp_key and is_agent_plugins:
        if any(
            isinstance(v, dict)
            and any(
                k in v
                for k in ("type", "command", "url", "serverUrl", "sseUrl", "httpUrl")
            )
            for k, v in data.items()
            if k != "$schema"
        ):
            servers = {k: v for k, v in data.items() if k != "$schema"}
    return _audit_mcp_servers_map(
        servers,
        mcp_path,
        binaries,
        discrepancies,
        plugin_root=plugin_root,
        is_agent_plugins=is_agent_plugins,
        key_present=has_mcp_key,
    )


def _iter_agent_md_files(adir, discrepancies=None):
    """Yield custom agent Markdown files from adir/*.md and adir/*/agent.md."""
    if not adir.exists() or not adir.is_dir():
        return
    try:
        children = sorted(adir.iterdir())
    except OSError as exc:
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "agent_dir_read_error",
                    "file": str(adir),
                    "finding": f"Could not list custom agents directory '{adir}': {exc}",
                    "remediation": f"Check directory permissions on '{adir}' so custom agents can be audited.",
                }
            )
        return
    for child in children:
        try:
            if child.is_file() and child.suffix.lower() == ".md":
                yield child
            elif child.is_dir():
                nested = child / "agent.md"
                if nested.exists() and nested.is_file():
                    yield nested
        except OSError:
            continue


def _audit_custom_agent_files(
    agent_files, discrepancies, seen=None, seen_agent_names=None
):
    """Audit custom agent Markdown files for built-in tool conflicts, legacy tool names, and budget footprint."""
    if seen is None:
        seen = set()
    if seen_agent_names is None:
        seen_agent_names = set()
    meta_bytes = 0
    for af in agent_files:
        if not af.exists() or not af.is_file():
            continue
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
        has_fm, scalars, tools_list = _extract_frontmatter_info(text)
        agent_label = scalars.get("name") or (
            af.parent.name if af.name.lower() == "agent.md" else af.stem
        )
        if has_fm and scalars.get("subagent", "true").strip().lower() != "false":
            if agent_label not in seen_agent_names:
                seen_agent_names.add(agent_label)
                desc = scalars.get("description", "")
                meta_bytes += len(
                    f"- {agent_label}: {desc}\n".encode("utf-8", errors="replace")
                )
        if not has_fm or not tools_list:
            continue
        conflicts = sorted({t for t in tools_list if t in AGENT_BUILTIN_CONFLICT_TOOLS})
        if conflicts:
            discrepancies.append(
                {
                    "type": "agent_builtin_tool_conflict",
                    "file": str(af),
                    "finding": f"Custom agent '{agent_label}' explicitly declares built-in tool(s) {conflicts}, which can cause 'multiple tools resolved with name' executor failures on builds where Cortex capability flags already inject them (note: build-plugins.md/subagents.md also document 'tools' as a read-only allowlist).",
                    "remediation": f"Verify on your target Antigravity build whether '{af.name}' fails with a duplicate-tool error; if so, remove {conflicts} from its frontmatter tools list and rely on built-in capability flags instead.",
                }
            )
        legacy = sorted({t for t in tools_list if t in AGENT_LEGACY_TOOLS})
        if legacy:
            discrepancies.append(
                {
                    "type": "agent_legacy_tool_name",
                    "file": str(af),
                    "finding": f"Custom agent '{agent_label}' references legacy 1.x tool name(s) {legacy}.",
                    "remediation": f"Update '{af.name}' to Antigravity 2.0 tool names (read_file, edit_file, write_file, manage_task) via capability flags.",
                }
            )
    return meta_bytes


def _audit_custom_agents(agent_dirs, discrepancies):
    """Audit custom agent definitions for Antigravity 2.0 built-in tool conflicts and legacy tool names."""
    files = []
    for adir in agent_dirs:
        files.extend(_iter_agent_md_files(adir))
    _audit_custom_agent_files(files, discrepancies)


def _matches_md_item(rel_or_name, patterns):
    """Match a Markdown rule/agent file or path against manifest filter patterns with or without .md (supporting /segment anchor and raw suffix)."""
    raw_norm = (rel_or_name or "").replace("\\", "/").rstrip("/")
    norm = raw_norm.strip("/")
    if not norm:
        return False
    base = Path(norm).name
    plain_cands = {base}
    if base.lower().endswith(".md"):
        plain_cands.add(base[:-3])
    if "/" not in norm:
        plain_cands.add(norm)
        if norm.lower().endswith(".md"):
            plain_cands.add(norm[:-3])
    path_cands = [raw_norm] if raw_norm else [norm]
    if raw_norm.lower().endswith(".md"):
        path_cands.append(raw_norm[:-3])
    for pat in patterns or ():
        if not isinstance(pat, str):
            continue
        p_raw = pat.replace("\\", "/").rstrip("/")
        if not p_raw:
            continue
        p_variants = [p_raw]
        if p_raw.lower().endswith(".md"):
            p_variants.append(p_raw[:-3])
        if "/" not in p_raw:
            if any(pv in plain_cands for pv in p_variants if pv):
                return True
        elif p_raw.startswith("/"):
            for pc in path_cands:
                anchored = pc if pc.startswith("/") else f"/{pc}"
                if any(anchored.endswith(pv) for pv in p_variants if pv):
                    return True
        else:
            for pc in path_cands:
                if any(pc.endswith(pv) for pv in p_variants if pv):
                    return True
    return False


def _matches_md_labels(labels, patterns, fpath=None):
    all_cands = list(labels or ())
    if isinstance(fpath, (tuple, list)):
        for fp in fpath:
            if fp is not None:
                all_cands.append(fp.as_posix())
    elif fpath is not None:
        all_cands.append(fpath.as_posix())
    return any(_matches_md_item(lbl, patterns) for lbl in all_cands if lbl)


def _collect_md_manifest_entries(
    manifest_file,
    fallback_root=None,
    allow_agent_subdirs=False,
    _visited=None,
    _depth=0,
    discrepancies=None,
    _state=None,
    max_visits=MAX_MANIFEST_VISITS,
    base_root=None,
):
    """Resolve (Path, labels) entries from rules.json or agents.json, preserving relative paths across inherits."""
    if _state is None:
        _state = {
            "visits": 0,
            "max_visits": max_visits,
            "budget_exceeded": False,
            "reported_budget_exceeded": False,
            "reported_depth_exceeded": False,
            "incomplete": False,
        }
    if _depth > 8:
        _state["incomplete"] = True
        if discrepancies is not None and not _state["reported_depth_exceeded"]:
            _state["reported_depth_exceeded"] = True
            discrepancies.append(
                {
                    "type": "manifest_inheritance_depth_exceeded",
                    "file": str(manifest_file),
                    "finding": f"{manifest_file.name} exceeded the 8-level manifest inheritance depth limit; discovery is incomplete.",
                    "remediation": f"Flatten nested 'inherits' chains in {manifest_file.name} to <= 8 levels.",
                }
            )
        return [], []
    if _state["budget_exceeded"]:
        return [], []
    if not manifest_file.exists() or not manifest_file.is_file():
        if _depth > 0:
            _state["incomplete"] = True
            if discrepancies is not None:
                discrepancies.append(
                    {
                        "type": "missing_inherited_manifest",
                        "file": str(manifest_file),
                        "finding": f"Inherited manifest '{manifest_file}' does not exist; discovery is incomplete.",
                        "remediation": f"Fix or remove the broken 'inherits' path referencing '{manifest_file}'.",
                    }
                )
        return [], []
    if _state["visits"] >= _state["max_visits"]:
        _state["budget_exceeded"] = True
        _state["incomplete"] = True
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
        return [], []
    _state["visits"] += 1

    active_visited = set(_visited or ())
    try:
        resolved_mf = str(manifest_file.resolve())
    except OSError:
        resolved_mf = str(manifest_file)
    if resolved_mf in active_visited:
        return [], []
    active_visited.add(resolved_mf)

    try:
        data = json.loads(manifest_file.read_text(encoding="utf-8", errors="ignore"))
    except Exception as exc:
        _state["incomplete"] = True
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "manifest_json_parse_error",
                    "file": str(manifest_file),
                    "finding": f"Could not parse {manifest_file.name}: {exc}",
                    "remediation": f"Fix JSON syntax in {manifest_file.name}.",
                }
            )
        return [], []
    if not isinstance(data, dict):
        _state["incomplete"] = True
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "manifest_json_parse_error",
                    "file": str(manifest_file),
                    "finding": f"{manifest_file.name} root must be a JSON object.",
                    "remediation": f"Replace root value in {manifest_file.name} with a JSON object.",
                }
            )
        return [], []

    def _validate_list(obj, key, label):
        if key not in obj:
            return [], True
        val = obj[key]
        if isinstance(val, list) and all(isinstance(x, str) for x in val):
            return val, True
        _state["incomplete"] = True
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "invalid_manifest_field",
                    "file": str(manifest_file),
                    "finding": f"{manifest_file.name} field '{label}' must be a JSON array of strings.",
                    "remediation": f"Update '{label}' in {manifest_file.name} to a JSON array of strings.",
                }
            )
        return [], False

    def _validate_object_array(obj, key):
        if key not in obj:
            return []
        val = obj[key]
        if isinstance(val, list):
            valid_items = []
            has_bad = False
            for item in val:
                if isinstance(item, dict):
                    valid_items.append(item)
                else:
                    has_bad = True
            if has_bad:
                _state["incomplete"] = True
                if discrepancies is not None:
                    discrepancies.append(
                        {
                            "type": "invalid_manifest_field",
                            "file": str(manifest_file),
                            "finding": f"{manifest_file.name} field '{key}' contains non-object item(s).",
                            "remediation": f"Ensure every element in '{key}' in {manifest_file.name} is a JSON object.",
                        }
                    )
            return valid_items
        _state["incomplete"] = True
        if discrepancies is not None:
            discrepancies.append(
                {
                    "type": "invalid_manifest_field",
                    "file": str(manifest_file),
                    "finding": f"{manifest_file.name} field '{key}' must be a JSON array of objects.",
                    "remediation": f"Update '{key}' in {manifest_file.name} to a JSON array.",
                }
            )
        return []

    top_exclude, _ = _validate_list(data, "exclude", "exclude")
    discovered = []
    seen = {}

    def _add_file(fpath, labels):
        try:
            rf = str(fpath.resolve())
        except OSError:
            rf = str(fpath)
        clean_labels = tuple(dict.fromkeys(lbl for lbl in labels if lbl))
        if rf not in seen:
            idx = len(discovered)
            seen[rf] = idx
            discovered.append((fpath, clean_labels))
        else:
            idx = seen[rf]
            prev_path, prev_labels = discovered[idx]
            merged = tuple(dict.fromkeys(prev_labels + clean_labels))
            discovered[idx] = (prev_path, merged)

    inherits_list = _validate_object_array(data, "inherits")
    for inh in inherits_list:
        if _state["budget_exceeded"] or not isinstance(inh, dict):
            continue
        inc_only, ok1 = _validate_list(inh, "include_only", "inherits[].include_only")
        exc_list, ok2 = _validate_list(inh, "exclude", "inherits[].exclude")
        if not ok1 or not ok2:
            continue
        raw_inh_path = inh.get("path")
        if not isinstance(raw_inh_path, str) or not raw_inh_path.strip():
            _state["incomplete"] = True
            if discrepancies is not None:
                discrepancies.append(
                    {
                        "type": "invalid_manifest_field",
                        "file": str(manifest_file),
                        "finding": f"{manifest_file.name} inherits entry is missing required non-empty string 'path'.",
                        "remediation": f"Provide a valid 'path' string for every object in 'inherits' in {manifest_file.name}.",
                    }
                )
            continue
        inh_path = _resolve_manifest_path(
            raw_inh_path,
            manifest_file,
            fallback_root=fallback_root,
            discrepancies=discrepancies,
            base_root=base_root,
        )
        if inh_path is None:
            _state["incomplete"] = True
            continue
        child_entries, _ = _collect_md_manifest_entries(
            inh_path,
            fallback_root=fallback_root,
            allow_agent_subdirs=allow_agent_subdirs,
            _visited=active_visited,
            _depth=_depth + 1,
            discrepancies=discrepancies,
            _state=_state,
            max_visits=max_visits,
        )
        for cf, child_labels in child_entries:
            is_agent_subdir_md = allow_agent_subdirs and cf.name.lower() == "agent.md"
            base_label = cf.parent.name if is_agent_subdir_md else cf.name
            f_target = (cf.parent, cf) if is_agent_subdir_md else cf
            all_labels = tuple(dict.fromkeys((base_label,) + tuple(child_labels)))
            if inc_only and not _matches_md_labels(
                all_labels, inc_only, fpath=f_target
            ):
                continue
            if exc_list and _matches_md_labels(all_labels, exc_list, fpath=f_target):
                continue
            if top_exclude and _matches_md_labels(
                all_labels, top_exclude, fpath=f_target
            ):
                continue
            _add_file(cf, all_labels)

    entries_list = _validate_object_array(data, "entries")
    for ent in entries_list:
        if not isinstance(ent, dict):
            continue
        inc_only, ok1 = _validate_list(ent, "include_only", "entries[].include_only")
        exc_list, ok2 = _validate_list(ent, "exclude", "entries[].exclude")
        if not ok1 or not ok2:
            continue
        had_inc_only = bool(inc_only)
        valid_inc_only = []
        for raw_pat in inc_only:
            if _is_ignored_entry_include_pattern(raw_pat):
                if (
                    discrepancies is not None
                    and isinstance(raw_pat, str)
                    and raw_pat.strip()
                ):
                    discrepancies.append(
                        {
                            "type": "ignored_manifest_include_pattern",
                            "file": str(manifest_file),
                            "pattern": raw_pat,
                            "finding": f"{manifest_file.name} entries[].include_only pattern '{raw_pat}' starts with '/' or contains '..', which Antigravity ignores.",
                            "remediation": f"Use a relative subpath under 'path' without leading '/' or '..' in {manifest_file.name}.",
                        }
                    )
                continue
            valid_inc_only.append(raw_pat)
        raw_ent_path = ent.get("path")
        if not isinstance(raw_ent_path, str) or not raw_ent_path.strip():
            _state["incomplete"] = True
            if discrepancies is not None:
                discrepancies.append(
                    {
                        "type": "invalid_manifest_field",
                        "file": str(manifest_file),
                        "finding": f"{manifest_file.name} entry is missing required non-empty string 'path'.",
                        "remediation": f"Provide a valid 'path' string for every object in 'entries' in {manifest_file.name}.",
                    }
                )
            continue
        ent_path = _resolve_manifest_path(
            raw_ent_path,
            manifest_file,
            fallback_root=fallback_root,
            discrepancies=discrepancies,
            base_root=base_root,
        )
        if ent_path is None:
            _state["incomplete"] = True
            continue
        if not ent_path.exists():
            _state["incomplete"] = True
            if discrepancies is not None:
                discrepancies.append(
                    {
                        "type": "unresolved_manifest_path",
                        "file": str(manifest_file),
                        "path": raw_ent_path.strip(),
                        "finding": f"{manifest_file.name} entry path '{raw_ent_path.strip()}' does not exist.",
                        "remediation": f"Fix or remove missing entry path '{raw_ent_path.strip()}' in {manifest_file.name}.",
                    }
                )
            continue
        if ent_path.is_file() and ent_path.suffix.lower() == ".md":
            label = (
                ent_path.parent.name
                if (allow_agent_subdirs and ent_path.name.lower() == "agent.md")
                else ent_path.name
            )
            labels = [label]
            raw_ent_str = str(ent.get("path") or "").replace("\\", "/").strip("/")
            if "/" in raw_ent_str:
                labels.append(raw_ent_str)
                for marker in ("rules/", "agents/"):
                    idx = raw_ent_str.lower().find(marker)
                    if idx != -1:
                        sub_rel = raw_ent_str[idx + len(marker) :]
                        if sub_rel:
                            labels.append(sub_rel)
            labels = tuple(dict.fromkeys(labels))
            if had_inc_only and not (
                valid_inc_only and _matches_md_labels(labels, valid_inc_only)
            ):
                continue
            if exc_list and _matches_md_labels(labels, exc_list, fpath=ent_path):
                continue
            if top_exclude and _matches_md_labels(labels, top_exclude, fpath=ent_path):
                continue
            _add_file(ent_path, labels)
            continue
        if not ent_path.is_dir():
            continue
        if allow_agent_subdirs and (ent_path / "agent.md").is_file():
            af = ent_path / "agent.md"
            labels = (ent_path.name, f"{ent_path.name}/{af.name}")
            f_pair = (ent_path, af)
            if (
                (
                    not had_inc_only
                    or (valid_inc_only and _matches_md_labels(labels, valid_inc_only))
                )
                and not (
                    exc_list and _matches_md_labels(labels, exc_list, fpath=f_pair)
                )
                and not (
                    top_exclude
                    and _matches_md_labels(labels, top_exclude, fpath=f_pair)
                )
            ):
                _add_file(af, labels)
            continue

        nested_inc = [p for p in valid_inc_only if "/" in p or "\\" in p]
        flat_inc = [p for p in valid_inc_only if "/" not in p and "\\" not in p]
        if not had_inc_only or flat_inc:
            if allow_agent_subdirs:
                cands = list(
                    _iter_agent_md_files(ent_path, discrepancies=discrepancies)
                )
            else:
                try:
                    cands = sorted(f for f in ent_path.glob("*.md") if f.is_file())
                except OSError:
                    cands = []
            for cf in cands:
                if allow_agent_subdirs and cf.name.lower() == "agent.md":
                    labels = (cf.parent.name, f"{cf.parent.name}/{cf.name}")
                    f_target = (cf.parent, cf)
                else:
                    labels = (cf.name,)
                    f_target = cf
                if had_inc_only and not _matches_md_labels(labels, flat_inc):
                    continue
                if exc_list and _matches_md_labels(labels, exc_list, fpath=f_target):
                    continue
                if top_exclude and _matches_md_labels(
                    labels, top_exclude, fpath=f_target
                ):
                    continue
                _add_file(cf, labels)

        if nested_inc:
            try:
                ent_resolved = ent_path.resolve()
            except OSError:
                ent_resolved = ent_path
            for rel_pat in nested_inc:
                rel_norm = rel_pat.replace("\\", "/").strip("/")
                if not rel_norm:
                    continue
                cand = ent_path / rel_norm
                if not cand.exists() and not rel_norm.lower().endswith(".md"):
                    cand_md = ent_path / f"{rel_norm}.md"
                    if cand_md.exists():
                        cand = cand_md
                if (
                    allow_agent_subdirs
                    and cand.is_dir()
                    and (cand / "agent.md").is_file()
                ):
                    cand = cand / "agent.md"
                try:
                    cand_res = cand.resolve()
                    cand_res.relative_to(ent_resolved)
                except (OSError, ValueError):
                    continue
                if not cand.is_file() or cand.suffix.lower() != ".md":
                    continue
                base_label = (
                    cand.parent.name
                    if (allow_agent_subdirs and cand.name.lower() == "agent.md")
                    else cand.name
                )
                f_target = (
                    (cand.parent, cand)
                    if (allow_agent_subdirs and cand.name.lower() == "agent.md")
                    else cand
                )
                labels = (rel_norm, base_label)
                if exc_list and _matches_md_labels(labels, exc_list, fpath=f_target):
                    continue
                if top_exclude and _matches_md_labels(
                    labels, top_exclude, fpath=f_target
                ):
                    continue
                _add_file(cand, labels)

    return discovered, top_exclude


def _collect_md_manifest_files(
    manifest_file,
    fallback_root=None,
    allow_agent_subdirs=False,
    _visited=None,
    _depth=0,
    discrepancies=None,
    _state=None,
    max_visits=MAX_MANIFEST_VISITS,
    return_status=False,
    base_root=None,
):
    """Resolve .md files (and optional <name>/agent.md folders) from rules.json or agents.json."""
    if _state is None:
        _state = {
            "visits": 0,
            "max_visits": max_visits,
            "budget_exceeded": False,
            "reported_budget_exceeded": False,
            "reported_depth_exceeded": False,
            "incomplete": False,
        }
    entries, top_exclude = _collect_md_manifest_entries(
        manifest_file,
        fallback_root=fallback_root,
        allow_agent_subdirs=allow_agent_subdirs,
        _visited=_visited,
        _depth=_depth,
        discrepancies=discrepancies,
        _state=_state,
        max_visits=max_visits,
        base_root=base_root,
    )
    files = [fp for fp, _ in entries]
    if return_status:
        return files, top_exclude, bool(_state.get("incomplete"))
    return files, top_exclude


def _check_broken_symlinks(file_candidates, dir_candidates, discrepancies):
    """Detect dangling customization symlinks across rules, skills, agents, and plugins."""
    seen = set()

    def _inspect(p):
        key = str(p)
        if key in seen:
            return
        seen.add(key)
        try:
            if p.is_symlink() and not p.exists():
                target = str(os.readlink(p))
                discrepancies.append(
                    {
                        "type": "broken_customization_symlink",
                        "file": key,
                        "target": target,
                        "finding": f"Customization symlink '{p}' points to missing target '{target}'.",
                        "remediation": f"Repair or remove dangling symlink '{p}'.",
                    }
                )
        except OSError:
            pass

    for fc in file_candidates:
        _inspect(fc)
    for dc in dir_candidates:
        _inspect(dc)
        if dc.exists() and dc.is_dir():
            is_skills_root = dc.name == "skills"
            is_agents_root = dc.name == "agents"
            try:
                for child in sorted(dc.iterdir()):
                    _inspect(child)
                    if child.exists() and child.is_dir():
                        if is_skills_root:
                            _inspect(child / "SKILL.md")
                        elif is_agents_root:
                            _inspect(child / "agent.md")
            except OSError:
                pass


def _audit_skill_body_caps(skill_md_entries, discrepancies, marketplace_notes):
    """Audit SKILL.md 24,000-byte body limit, plugin folder-name alignment, and partial customization token budget."""
    parsed_cache = {}
    seen_plugin_checks = set()
    seen_skill_keys = set()
    active_skill_meta_bytes = 0
    for entry in skill_md_entries:
        smd = entry[0]
        from_marketplace = bool(entry[1]) if len(entry) > 1 else False
        plugin_scope = entry[2] if len(entry) > 2 else None
        is_active = bool(entry[3]) if len(entry) > 3 else True
        logical_folder = (
            str(entry[4]).strip() if len(entry) > 4 and entry[4] else smd.parent.name
        )
        if not smd.exists() or not smd.is_file():
            continue
        try:
            rs = str(smd.resolve())
        except OSError:
            rs = str(smd)
        sink = marketplace_notes if from_marketplace else discrepancies
        if rs not in parsed_cache:
            try:
                raw = smd.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            has_fm, scalars, _ = _extract_frontmatter_info(raw)
            m = FRONTMATTER_BLOCK_RE.match(raw)
            body = raw[m.end() :] if m else raw
            body_bytes = len(body.encode("utf-8", errors="replace"))
            parsed_cache[rs] = (has_fm, scalars, body_bytes)
            if body_bytes > SKILL_BODY_BYTE_CAP:
                sink.append(
                    {
                        "type": "skill_body_over_24kb_cap",
                        "file": str(smd),
                        "finding": f"Skill '{logical_folder}' Markdown body is {body_bytes} bytes, exceeding Antigravity's {SKILL_BODY_BYTE_CAP}-byte preloaded body limit.",
                        "remediation": f"Move bulky tables or examples from '{smd.name}' into references/ so the body stays <= 24,000 bytes.",
                    }
                )
        else:
            has_fm, scalars, _body_bytes = parsed_cache[rs]

        fm_name = scalars.get("name", "").strip() if has_fm else ""
        folder_name = logical_folder
        if plugin_scope and fm_name and fm_name != folder_name:
            plug_check_key = (rs, plugin_scope, folder_name)
            if plug_check_key not in seen_plugin_checks:
                seen_plugin_checks.add(plug_check_key)
                sink.append(
                    {
                        "type": "skill_name_folder_mismatch",
                        "file": str(smd),
                        "finding": f"Plugin skill '{fm_name}' in '{plugin_scope}' does not match its parent folder '{folder_name}' (flagged by 'agy plugin validate').",
                        "remediation": f"Align YAML frontmatter 'name' and directory name under 'skills/{fm_name}/SKILL.md'.",
                    }
                )
        disabled_auto = (
            has_fm
            and scalars.get("disable-model-invocation", "").strip().lower() == "true"
        )
        if is_active:
            eff_name = fm_name or folder_name
            budget_key = f"{plugin_scope}:{eff_name}" if plugin_scope else eff_name
            if budget_key not in seen_skill_keys:
                seen_skill_keys.add(budget_key)
                if not disabled_auto:
                    desc = scalars.get("description", "") if has_fm else ""
                    active_skill_meta_bytes += len(
                        f"- {budget_key} ({smd}): {desc}\n".encode(
                            "utf-8", errors="replace"
                        )
                    )
    return active_skill_meta_bytes


def _audit_sidecars(sidecar_roots, binaries, discrepancies, marketplace_notes):
    """Audit ~/.gemini/config/sidecars and plugin sidecars/*/sidecar.json configurations."""
    seen = set()
    for sroot, from_mp in sidecar_roots:
        sink = marketplace_notes if from_mp else discrepancies
        if sroot.is_symlink() and not sroot.exists():
            _check_broken_symlinks([sroot], [], sink)
            continue
        if not sroot.exists() or not sroot.is_dir():
            continue
        try:
            children = sorted(sroot.iterdir())
        except OSError:
            continue
        for child in children:
            if child.is_symlink() and not child.exists():
                _check_broken_symlinks([child], [], sink)
                continue
            if not child.is_dir():
                continue
            sc_json = child / "sidecar.json"
            if sc_json.is_symlink() and not sc_json.exists():
                _check_broken_symlinks([sc_json], [], sink)
                continue
            if not sc_json.exists() or not sc_json.is_file():
                continue
            try:
                resolved = str(sc_json.resolve())
            except OSError:
                resolved = str(sc_json)
            if resolved in seen:
                continue
            seen.add(resolved)
            try:
                sdata = _loads_jsonc(
                    sc_json.read_text(encoding="utf-8", errors="ignore")
                )
            except Exception as exc:
                sink.append(
                    {
                        "type": "sidecar_json_parse_error",
                        "file": str(sc_json),
                        "finding": f"Could not parse sidecar.json in '{child.name}': {exc}",
                        "remediation": f"Fix JSON syntax in {sc_json}.",
                    }
                )
                continue
            if not isinstance(sdata, dict):
                sink.append(
                    {
                        "type": "invalid_sidecar_config",
                        "file": str(sc_json),
                        "finding": f"Sidecar '{child.name}' sidecar.json must contain a JSON object.",
                        "remediation": "Define an object with 'command' or 'builtin' in sidecar.json.",
                    }
                )
                continue
            has_cmd = isinstance(sdata.get("command"), str) and bool(
                sdata.get("command", "").strip()
            )
            has_builtin = isinstance(sdata.get("builtin"), str) and bool(
                sdata.get("builtin", "").strip()
            )
            if has_cmd == has_builtin:
                sink.append(
                    {
                        "type": "invalid_sidecar_config",
                        "file": str(sc_json),
                        "finding": f"Sidecar '{child.name}' must set exactly one of 'command' or 'builtin' (mutually exclusive).",
                        "remediation": f"Configure either 'command' or 'builtin' (e.g. 'schedule') in {sc_json}.",
                    }
                )
                continue
            if has_builtin:
                builtin_val = sdata["builtin"].strip()
                if builtin_val not in VALID_SIDECAR_BUILTINS:
                    sink.append(
                        {
                            "type": "unsupported_sidecar_builtin",
                            "file": str(sc_json),
                            "finding": f"Sidecar '{child.name}' specifies unsupported builtin '{builtin_val}' (only 'schedule' is documented).",
                            "remediation": f"Set 'builtin' to 'schedule' or configure 'command' in {sc_json}.",
                        }
                    )
                    continue
                if builtin_val == "schedule":
                    raw_args = sdata.get("args")
                    if (
                        not isinstance(raw_args, list)
                        or len(raw_args) < 2
                        or not isinstance(raw_args[0], str)
                        or not raw_args[0].strip()
                        or not isinstance(raw_args[1], str)
                        or not raw_args[1].strip()
                    ):
                        sink.append(
                            {
                                "type": "invalid_sidecar_config",
                                "file": str(sc_json),
                                "finding": f"Sidecar '{child.name}' uses 'builtin': 'schedule' without a cron expression and scheduled command in 'args'.",
                                "remediation": f"Pass ['<cron_expr>', '<command>', ...] in 'args' in {sc_json}.",
                            }
                        )
                continue
            if has_cmd:
                raw_cmd = sdata["command"].strip()
                if "${" in raw_cmd:
                    continue
                expanded = os.path.expanduser(raw_cmd)
                if os.path.sep in expanded or (
                    os.path.altsep and os.path.altsep in expanded
                ):
                    cand = Path(expanded)
                    if not cand.is_absolute():
                        cand = child / cand
                    installed = cand.is_file() and os.access(cand, os.X_OK)
                elif expanded in SIDECAR_RUNTIME_PROVIDED_BINARIES:
                    installed = True
                elif expanded in binaries:
                    installed = bool(binaries[expanded].get("installed"))
                else:
                    installed = shutil.which(expanded) is not None
                if not installed:
                    sink.append(
                        {
                            "type": "missing_sidecar_command_binary",
                            "file": str(sc_json),
                            "tool": raw_cmd,
                            "finding": f"Sidecar '{child.name}' requires command '{raw_cmd}', which was not found.",
                            "remediation": f"Install '{raw_cmd}' or fix 'command' in {sc_json}.",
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
    """Cross-references active rules, hooks.json, mcp_config.json, skills, and custom agents against Antigravity 2.0 specs."""
    discrepancies = []
    marketplace_notes = []
    home_dir = Path.home()
    gemini_home = home_dir / ".gemini"
    config_root = gemini_home / "config"
    root_gemini_path = gemini_home / "GEMINI.md"
    root_agents_path = gemini_home / "AGENTS.md"
    gemini_config_path = config_root / "GEMINI.md"
    agents_config_path = config_root / "AGENTS.md"
    hooks_config_path = config_root / "hooks.json"

    workspace_chain = _resolve_workspace_chain(workspace_dir)
    ws_roots = [workspace_chain[-1]] if workspace_chain else []
    personal_roots = []
    personal_config_incomplete_files = []
    for repo_root in ws_roots:
        p_custom, p_err = _resolve_personal_customization_dir(
            repo_root, discrepancies=discrepancies, return_status=True
        )
        if p_err:
            personal_config_incomplete_files.append(
                str(Path(repo_root) / ".gemini" / "config.json")
            )
        if p_custom is not None:
            personal_roots.append((p_custom, repo_root))

    symlink_files = [
        root_gemini_path,
        root_agents_path,
        gemini_config_path,
        agents_config_path,
        config_root / "rules.json",
        config_root / "skills.json",
        config_root / "agents.json",
        config_root / "plugins.json",
        config_root / "hooks.json",
        config_root / "mcp_config.json",
    ]
    symlink_dirs = [
        config_root / "rules",
        config_root / "skills",
        config_root / "plugins",
        config_root / "agents",
        config_root / "sidecars",
        home_dir / ".agents" / "skills",
        gemini_home / "antigravity-cli" / "skills",
        gemini_home / "skills",
    ]
    for p_custom, _repo_root in personal_roots:
        for dot in WORKSPACE_DOT_DIRS:
            symlink_files.extend(
                [
                    p_custom / dot / "GEMINI.md",
                    p_custom / dot / "AGENTS.md",
                    p_custom / dot / "rules.json",
                    p_custom / dot / "skills.json",
                    p_custom / dot / "agents.json",
                    p_custom / dot / "plugins.json",
                    p_custom / dot / "hooks.json",
                    p_custom / dot / "mcp_config.json",
                ]
            )
            symlink_dirs.extend(
                [
                    p_custom / dot / "rules",
                    p_custom / dot / "skills",
                    p_custom / dot / "plugins",
                    p_custom / dot / "agents",
                ]
            )
    for ws_anc in workspace_chain:
        symlink_files.extend([ws_anc / "GEMINI.md", ws_anc / "AGENTS.md"])
        for dot in WORKSPACE_DOT_DIRS:
            symlink_files.extend(
                [
                    ws_anc / dot / "GEMINI.md",
                    ws_anc / dot / "AGENTS.md",
                    ws_anc / dot / "rules.json",
                    ws_anc / dot / "skills.json",
                    ws_anc / dot / "agents.json",
                    ws_anc / dot / "plugins.json",
                    ws_anc / dot / "hooks.json",
                    ws_anc / dot / "mcp_config.json",
                ]
            )
            symlink_dirs.extend(
                [
                    ws_anc / dot / "rules",
                    ws_anc / dot / "skills",
                    ws_anc / dot / "plugins",
                    ws_anc / dot / "agents",
                ]
            )
    _check_broken_symlinks(symlink_files, symlink_dirs, discrepancies)

    enabled_plugin_dirs, marketplace_plugin_dirs, plugin_manifests = (
        _discover_plugins_and_discrepancies(
            config_root,
            workspace_chain,
            discrepancies,
            marketplace_notes=marketplace_notes,
            return_details=True,
            personal_roots=personal_roots,
        )
    )

    def _is_mp_dir(pdir):
        try:
            return str(pdir.resolve()) in marketplace_plugin_dirs
        except OSError:
            return str(pdir) in marketplace_plugin_dirs

    # Collect (path, is_standalone, from_marketplace) rule entries with path deduplication
    rule_entries = []
    seen_paths = set()
    global_rule_excludes = []
    manifest_incomplete_files = list(personal_config_incomplete_files)

    def _add_rule(cand, is_standalone, from_marketplace=False):
        if cand.exists() and cand.is_file():
            try:
                resolved = str(cand.resolve())
            except OSError:
                resolved = str(cand)
            if resolved not in seen_paths:
                seen_paths.add(resolved)
                rule_entries.append((cand, is_standalone, from_marketplace))

    for candidate in (
        root_gemini_path,
        root_agents_path,
        gemini_config_path,
        agents_config_path,
    ):
        _add_rule(candidate, True, False)

    rules_dir = config_root / "rules"
    if rules_dir.exists() and rules_dir.is_dir():
        for rf_cand in sorted(rules_dir.glob("*.md")):
            is_std = rf_cand.name.upper() in ("AGENTS.MD", "GEMINI.MD")
            _add_rule(rf_cand, is_std, False)

    manifest_rules, g_exc, g_rules_incomplete = _collect_md_manifest_files(
        config_root / "rules.json",
        fallback_root=config_root,
        discrepancies=discrepancies,
        return_status=True,
    )
    if g_rules_incomplete:
        manifest_incomplete_files.append(str(config_root / "rules.json"))
    global_rule_excludes.extend(g_exc)
    for rf_cand in manifest_rules:
        is_std = rf_cand.name.upper() in ("AGENTS.MD", "GEMINI.MD")
        _add_rule(rf_cand, is_std, False)

    for pdir in enabled_plugin_dirs:
        from_mp = _is_mp_dir(pdir)
        p_rules = pdir / "rules"
        if p_rules.exists() and p_rules.is_dir():
            for rf_cand in sorted(p_rules.glob("*.md")):
                is_std = rf_cand.name.upper() in ("AGENTS.MD", "GEMINI.MD")
                _add_rule(rf_cand, is_std, from_mp)

    for p_custom, repo_root in personal_roots:
        for dot in WORKSPACE_DOT_DIRS:
            _add_rule(p_custom / dot / "GEMINI.md", True, False)
            _add_rule(p_custom / dot / "AGENTS.md", True, False)
            p_rules_dir = p_custom / dot / "rules"
            if p_rules_dir.exists() and p_rules_dir.is_dir():
                for rf_cand in sorted(p_rules_dir.glob("*.md")):
                    is_std = rf_cand.name.upper() in ("AGENTS.MD", "GEMINI.MD")
                    _add_rule(rf_cand, is_std, False)
            p_rules_manifest = p_custom / dot / "rules.json"
            p_manifest_rules, p_exc, p_rules_incomplete = _collect_md_manifest_files(
                p_rules_manifest,
                fallback_root=repo_root,
                base_root=repo_root,
                discrepancies=discrepancies,
                return_status=True,
            )
            if p_rules_incomplete:
                manifest_incomplete_files.append(str(p_rules_manifest))
            global_rule_excludes.extend(p_exc)
            for rf_cand in p_manifest_rules:
                is_std = rf_cand.name.upper() in ("AGENTS.MD", "GEMINI.MD")
                _add_rule(rf_cand, is_std, False)

    for ws_anc in workspace_chain:
        _add_rule(ws_anc / "GEMINI.md", True, False)
        _add_rule(ws_anc / "AGENTS.md", True, False)
        for dot in WORKSPACE_DOT_DIRS:
            _add_rule(ws_anc / dot / "GEMINI.md", True, False)
            _add_rule(ws_anc / dot / "AGENTS.md", True, False)
            ws_rules_dir = ws_anc / dot / "rules"
            if ws_rules_dir.exists() and ws_rules_dir.is_dir():
                for rf_cand in sorted(ws_rules_dir.glob("*.md")):
                    is_std = rf_cand.name.upper() in ("AGENTS.MD", "GEMINI.MD")
                    _add_rule(rf_cand, is_std, False)
            ws_rules_manifest = ws_anc / dot / "rules.json"
            ws_manifest_rules, ws_exc, ws_rules_incomplete = _collect_md_manifest_files(
                ws_rules_manifest,
                fallback_root=ws_roots[0] if ws_roots else ws_anc,
                discrepancies=discrepancies,
                return_status=True,
            )
            if ws_rules_incomplete:
                manifest_incomplete_files.append(str(ws_rules_manifest))
            global_rule_excludes.extend(ws_exc)
            for rf_cand in ws_manifest_rules:
                is_std = rf_cand.name.upper() in ("AGENTS.MD", "GEMINI.MD")
                _add_rule(rf_cand, is_std, False)

    if global_rule_excludes:

        def _rule_matches_exclude(rf_path):
            cands = [rf_path.name]
            rf_posix = str(rf_path).replace("\\", "/")
            idx = rf_posix.lower().rfind("/rules/")
            if idx != -1:
                cands.append(rf_posix[idx + len("/rules/") :])
            return _matches_md_labels(cands, global_rule_excludes)

        rule_entries = [
            (rf, is_std, from_mp)
            for (rf, is_std, from_mp) in rule_entries
            if is_std or not _rule_matches_exclude(rf)
        ]

    def _is_agent_plugins_dir(pdir):
        try:
            rp_key = str(pdir.resolve())
        except OSError:
            rp_key = str(pdir)
        pj_meta = plugin_manifests.get(rp_key) or {}
        return _is_agent_plugins_spec(
            pj_meta, str(pj_meta.get("__manifest_relpath__") or "")
        )

    # Audit lifecycle hooks across global, enabled plugins, personal dir, and workspace roots
    hook_specs = [(hooks_config_path, False, False, False)]
    for p in enabled_plugin_dirs:
        is_ap = _is_agent_plugins_dir(p)
        hook_specs.append((p / "hooks.json", True, _is_mp_dir(p), is_ap))
        if is_ap and not (p / "hooks.json").exists():
            hook_specs.append((p / "hooks" / "hooks.json", True, _is_mp_dir(p), True))
    for p_custom, _repo_root in personal_roots:
        for dot in WORKSPACE_DOT_DIRS:
            hook_specs.append((p_custom / dot / "hooks.json", False, False, False))
    for ws_anc in workspace_chain:
        for dot in WORKSPACE_DOT_DIRS:
            hook_specs.append((ws_anc / dot / "hooks.json", False, False, False))
    merged_hooks = {}
    for hf, is_plug_hook, from_mp, is_ap in hook_specs:
        if hf.exists() and hf.is_file():
            try:
                rhf = str(hf.resolve())
            except OSError:
                rhf = str(hf)
            if rhf not in merged_hooks:
                merged_hooks[rhf] = [hf, is_plug_hook, from_mp, is_ap]
            else:
                merged_hooks[rhf][1] = merged_hooks[rhf][1] or is_plug_hook
                merged_hooks[rhf][2] = merged_hooks[rhf][2] and from_mp
                merged_hooks[rhf][3] = merged_hooks[rhf][3] or is_ap
    active_hook_files = []
    for hf, is_plug_hook, from_mp, is_ap in merged_hooks.values():
        active_hook_files.append(hf)
        sink = marketplace_notes if from_mp else discrepancies
        _audit_hooks_file(hf, sink, is_plugin_hook=is_plug_hook, is_agent_plugins=is_ap)

    # Audit MCP configs across global, enabled plugins (including Agent Plugins mcp.json / inline mcpServers), personal dir, and workspace roots
    mcp_specs = [(config_root / "mcp_config.json", None, False, False)]
    customization_meta_bytes = 0
    for p in enabled_plugin_dirs:
        from_mp = _is_mp_dir(p)
        is_ap = _is_agent_plugins_dir(p)
        mcp_specs.append((p / "mcp_config.json", p, from_mp, is_ap))
        if is_ap:
            mcp_specs.append((p / "mcp.json", p, from_mp, True))
            mcp_specs.append((p / ".mcp.json", p, from_mp, True))
            try:
                rp_key = str(p.resolve())
            except OSError:
                rp_key = str(p)
            pj_meta = plugin_manifests.get(rp_key) or {}
            inline_mcp = pj_meta.get("mcpServers")
            if "mcpServers" in pj_meta:
                rel_mf = str(pj_meta.get("__manifest_relpath__") or "plugin.json")
                customization_meta_bytes += _audit_mcp_servers_map(
                    inline_mcp,
                    p / rel_mf,
                    binaries,
                    marketplace_notes if from_mp else discrepancies,
                    plugin_root=p,
                    is_agent_plugins=True,
                    key_present=True,
                )
    for p_custom, _repo_root in personal_roots:
        for dot in WORKSPACE_DOT_DIRS:
            mcp_specs.append((p_custom / dot / "mcp_config.json", None, False, False))
    for ws_anc in workspace_chain:
        for dot in WORKSPACE_DOT_DIRS:
            mcp_specs.append((ws_anc / dot / "mcp_config.json", None, False, False))
    merged_mcp = {}
    for mf, plug_root, from_mp, is_ap in mcp_specs:
        if mf.exists() and mf.is_file():
            try:
                rmf = str(mf.resolve())
            except OSError:
                rmf = str(mf)
            if rmf not in merged_mcp:
                merged_mcp[rmf] = [mf, plug_root, from_mp, is_ap]
            else:
                if merged_mcp[rmf][1] is None and plug_root is not None:
                    merged_mcp[rmf][1] = plug_root
                merged_mcp[rmf][2] = merged_mcp[rmf][2] and from_mp
                merged_mcp[rmf][3] = merged_mcp[rmf][3] or is_ap
    for mf, plug_root, from_mp, is_ap in merged_mcp.values():
        mcp_sink = marketplace_notes if from_mp else discrepancies
        customization_meta_bytes += _audit_mcp_config(
            mf,
            binaries,
            mcp_sink,
            plugin_root=plug_root,
            is_agent_plugins=is_ap,
        )

    # Audit global and plugin sidecars (sidecars/*/sidecar.json)
    sidecar_roots = [(config_root / "sidecars", False)]
    for p in enabled_plugin_dirs:
        sidecar_roots.append((p / "sidecars", _is_mp_dir(p)))
    _audit_sidecars(sidecar_roots, binaries, discrepancies, marketplace_notes)

    # Audit custom agent definitions (separating read-only Marketplace bundles from user/workspace/local agents)
    seen_agents = set()
    seen_agent_names = set()
    agent_top_excludes = []
    local_agent_files = []
    for p_custom, repo_root in personal_roots:
        for dot in WORKSPACE_DOT_DIRS:
            local_agent_files.extend(
                _iter_agent_md_files(
                    p_custom / dot / "agents", discrepancies=discrepancies
                )
            )
            p_manifest_agents, p_agent_exc = _collect_md_manifest_files(
                p_custom / dot / "agents.json",
                fallback_root=repo_root,
                base_root=repo_root,
                allow_agent_subdirs=True,
                discrepancies=discrepancies,
            )
            agent_top_excludes.extend(p_agent_exc)
            local_agent_files.extend(p_manifest_agents)
    for ws_anc in workspace_chain:
        for dot in WORKSPACE_DOT_DIRS:
            local_agent_files.extend(
                _iter_agent_md_files(
                    ws_anc / dot / "agents", discrepancies=discrepancies
                )
            )
            ws_manifest_agents, ws_agent_exc = _collect_md_manifest_files(
                ws_anc / dot / "agents.json",
                fallback_root=ws_roots[0] if ws_roots else ws_anc,
                allow_agent_subdirs=True,
                discrepancies=discrepancies,
            )
            agent_top_excludes.extend(ws_agent_exc)
            local_agent_files.extend(ws_manifest_agents)
    local_agent_files.extend(
        _iter_agent_md_files(config_root / "agents", discrepancies=discrepancies)
    )
    cfg_manifest_agents, cfg_agent_exc = _collect_md_manifest_files(
        config_root / "agents.json",
        fallback_root=config_root,
        allow_agent_subdirs=True,
        discrepancies=discrepancies,
    )
    agent_top_excludes.extend(cfg_agent_exc)
    local_agent_files.extend(cfg_manifest_agents)
    mp_agent_files = []
    for p in enabled_plugin_dirs:
        from_mp = _is_mp_dir(p)
        p_agents = list(
            _iter_agent_md_files(
                p / "agents",
                discrepancies=marketplace_notes if from_mp else discrepancies,
            )
        )
        if from_mp:
            mp_agent_files.extend(p_agents)
        else:
            local_agent_files.extend(p_agents)
    if agent_top_excludes:

        def _agent_not_excluded(af_path):
            if af_path.name.lower() == "agent.md":
                labels = (
                    af_path.parent.name,
                    f"{af_path.parent.name}/{af_path.name}",
                )
            else:
                labels = (af_path.name,)
            return not _matches_md_labels(labels, agent_top_excludes)

        local_agent_files = [af for af in local_agent_files if _agent_not_excluded(af)]
        mp_agent_files = [af for af in mp_agent_files if _agent_not_excluded(af)]
    customization_meta_bytes += _audit_custom_agent_files(
        local_agent_files,
        discrepancies,
        seen=seen_agents,
        seen_agent_names=seen_agent_names,
    )
    customization_meta_bytes += _audit_custom_agent_files(
        mp_agent_files,
        marketplace_notes,
        seen=seen_agents,
        seen_agent_names=seen_agent_names,
    )

    # Audit SKILL.md 24,000-byte preloaded body limit, plugin folder alignment, and partial 20,000-token customization budget
    raw_non_plugin_skills = []
    non_cli_skill_excludes = []
    for p_custom, repo_root in personal_roots:
        for dot in WORKSPACE_DOT_DIRS:
            p_sroot = p_custom / dot / "skills"
            for sname, spkg_dir, smd in _iter_skills_in_root(p_sroot):
                raw_non_plugin_skills.append((smd, False, spkg_dir, sname))
            p_sdirs, p_sexc = _collect_json_manifest_dirs(
                p_custom / dot / "skills.json",
                fallback_root=repo_root,
                base_root=repo_root,
                marker_relpaths=("SKILL.md",),
                discrepancies=discrepancies,
                exact_match=True,
                return_excludes=True,
            )
            non_cli_skill_excludes.extend(
                pat for pat in p_sexc if isinstance(pat, str) and pat.strip()
            )
            for sdir in p_sdirs:
                smd = _resolve_skill_md_in_dir(sdir)
                if smd is not None:
                    raw_non_plugin_skills.append((smd, False, sdir, sdir.name))
    for ws_anc in workspace_chain:
        for dot in WORKSPACE_DOT_DIRS:
            ws_sroot = ws_anc / dot / "skills"
            for sname, spkg_dir, smd in _iter_skills_in_root(ws_sroot):
                raw_non_plugin_skills.append((smd, False, spkg_dir, sname))
            ws_sdirs, ws_sexc = _collect_json_manifest_dirs(
                ws_anc / dot / "skills.json",
                fallback_root=ws_roots[0] if ws_roots else ws_anc,
                marker_relpaths=("SKILL.md",),
                discrepancies=discrepancies,
                exact_match=True,
                return_excludes=True,
            )
            non_cli_skill_excludes.extend(
                pat
                for pat in ws_sexc
                if isinstance(pat, str) and ws_sexc and pat.strip()
            )
            for sdir in ws_sdirs:
                smd = _resolve_skill_md_in_dir(sdir)
                if smd is not None:
                    raw_non_plugin_skills.append((smd, False, sdir, sdir.name))
    for s_root, is_cli_only in (
        (config_root / "skills", False),
        (home_dir / ".agents" / "skills", False),
        (gemini_home / "antigravity-cli" / "skills", True),
        (gemini_home / "skills", True),
    ):
        for sname, spkg_dir, smd in _iter_skills_in_root(s_root):
            raw_non_plugin_skills.append((smd, is_cli_only, spkg_dir, sname))
    cfg_sdirs, cfg_sexc = _collect_json_manifest_dirs(
        config_root / "skills.json",
        fallback_root=config_root,
        marker_relpaths=("SKILL.md",),
        discrepancies=discrepancies,
        exact_match=True,
        return_excludes=True,
    )
    non_cli_skill_excludes.extend(
        pat for pat in cfg_sexc if isinstance(pat, str) and pat.strip()
    )
    for sdir in cfg_sdirs:
        smd = _resolve_skill_md_in_dir(sdir)
        if smd is not None:
            raw_non_plugin_skills.append((smd, False, sdir, sdir.name))

    skill_md_entries = []
    for smd, is_cli_only, spkg_dir, sname in raw_non_plugin_skills:
        is_excluded = bool(
            non_cli_skill_excludes
            and _match_manifest_dir_filter(
                spkg_dir, (sname,), non_cli_skill_excludes, exact_match=True
            )
        )
        is_act = (not is_cli_only) and (not is_excluded)
        skill_md_entries.append((smd, False, None, is_act, sname))

    for pdir in enabled_plugin_dirs:
        from_mp = _is_mp_dir(pdir)
        try:
            rp_key = str(pdir.resolve())
        except OSError:
            rp_key = str(pdir)
        pj_meta = plugin_manifests.get(rp_key) or {}
        extra_sdirs = []
        raw_pskills = pj_meta.get("skills")
        if isinstance(raw_pskills, str) and raw_pskills.strip():
            extra_sdirs.append(raw_pskills.strip())
        elif isinstance(raw_pskills, list):
            extra_sdirs.extend(
                s.strip() for s in raw_pskills if isinstance(s, str) and s.strip()
            )
        plug_label = str(pj_meta.get("name") or pdir.name)
        for rel_sdir in ["skills"] + extra_sdirs:
            cand_sroot = pdir / rel_sdir
            if cand_sroot.is_symlink() and not cand_sroot.exists():
                _check_broken_symlinks(
                    [cand_sroot],
                    [],
                    marketplace_notes if from_mp else discrepancies,
                )
                continue
            try:
                cand_sroot.resolve().relative_to(pdir.resolve())
            except (OSError, ValueError, RuntimeError):
                continue
            if cand_sroot.exists() and cand_sroot.is_dir():
                plugin_skill_candidates = []
                try:
                    for child in sorted(cand_sroot.iterdir()):
                        plugin_skill_candidates.append(child)
                        if child.exists() and child.is_dir():
                            plugin_skill_candidates.append(child / "SKILL.md")
                except OSError:
                    pass
                _check_broken_symlinks(
                    plugin_skill_candidates,
                    [],
                    marketplace_notes if from_mp else discrepancies,
                )
                for sname, _spkg_dir, smd in _iter_skills_in_root(cand_sroot):
                    skill_md_entries.append((smd, from_mp, plug_label, True, sname))
    customization_meta_bytes += _audit_skill_body_caps(
        skill_md_entries, discrepancies, marketplace_notes
    )
    est_customization_tokens = round(customization_meta_bytes / 4)
    if est_customization_tokens > AGGREGATE_CUSTOMIZATION_TOKEN_BUDGET:
        discrepancies.append(
            {
                "type": "aggregate_customizations_over_token_budget",
                "finding": f"Active skills, custom agents, and MCP declarations estimate ~{est_customization_tokens} tokens, exceeding Antigravity's 20,000-token customization budget (risking largest-item description eviction).",
                "remediation": "Shorten verbose SKILL.md descriptions, set 'disable-model-invocation: true' on manual-only skills, or disable unused plugins.",
            }
        )

    rule_files = [rf for rf, _, _ in rule_entries]
    if gemini_config_path.exists():
        primary_config_path = gemini_config_path
    elif root_gemini_path.exists():
        primary_config_path = root_gemini_path
    elif rule_files:
        primary_config_path = rule_files[0]
    else:
        primary_config_path = gemini_config_path

    if not rule_files:
        res_empty = {
            "config_found": False,
            "config_path": str(primary_config_path),
            "hooks_configured": bool(active_hook_files),
            "total_rule_bytes": 0,
            "always_on_rule_bytes": 0,
            "conditional_rule_bytes": 0,
            "estimated_rule_tokens": 0,
            "estimated_customization_tokens": est_customization_tokens,
            "rule_totals_incomplete": bool(manifest_incomplete_files),
            "discrepancies": discrepancies,
        }
        if manifest_incomplete_files:
            res_empty["incomplete_rule_files"] = manifest_incomplete_files
        if marketplace_notes:
            res_empty["marketplace_plugin_notes"] = marketplace_notes
        return res_empty

    search_roots = [config_root, gemini_home] + ws_roots
    local_combined_content = ""
    mp_combined_content = ""
    total_rule_bytes = 0
    always_on_rule_bytes = 0
    conditional_rule_bytes = 0
    incomplete_rule_files = list(manifest_incomplete_files)

    for rf, is_standalone, from_mp in rule_entries:
        rule_sink = marketplace_notes if from_mp else discrepancies
        try:
            raw_text = rf.read_text(encoding="utf-8", errors="ignore")
            has_fm, fm_scalars, fm_tools = _extract_frontmatter_info(raw_text)
            if is_standalone and has_fm:
                declared = fm_scalars.get("__declared_keys__")
                fm_keys = (
                    set(declared)
                    if isinstance(declared, list)
                    else {k for k in fm_scalars if not k.startswith("__")}
                )
                if fm_tools or not fm_keys.issubset(STANDALONE_ALLOWED_FM_KEYS):
                    rule_sink.append(
                        {
                            "type": "standalone_rule_frontmatter_unsupported",
                            "file": str(rf),
                            "finding": f"Standalone {rf.name} includes unsupported YAML frontmatter keys (only optional description/summary are recognized; standalone GEMINI.md/AGENTS.md are always active).",
                            "remediation": f"Move conditional rules with 'trigger' into rules/*.md and remove unsupported frontmatter keys from {rf.name}.",
                        }
                    )

            modular_discarded = False
            raw_trigger = fm_scalars.get("trigger", "")
            if not is_standalone:
                invalid_reason = None
                if not has_fm or not raw_trigger:
                    invalid_reason = "omits required YAML frontmatter 'trigger' (must be always_on, model_decision, glob, or manual)"
                elif raw_trigger not in VALID_RULE_TRIGGERS:
                    invalid_reason = f"declares unrecognized trigger '{raw_trigger}' (must be lowercase always_on, model_decision, glob, or manual)"
                elif (
                    raw_trigger == "model_decision"
                    and not fm_scalars.get("description", "").strip()
                ):
                    invalid_reason = "uses 'trigger: model_decision' without a non-empty 'description'"
                elif raw_trigger == "glob":
                    glob_str = (
                        fm_scalars.get("globs") or fm_scalars.get("glob") or ""
                    ).strip()
                    if fm_scalars.get("__globs_is_list__") == "true":
                        invalid_reason = "declares 'globs' as a YAML array instead of a comma-separated string"
                    elif fm_scalars.get("__globs_non_string__") == "true":
                        invalid_reason = "declares a non-string YAML value for 'globs' instead of a comma-separated string"
                    elif not glob_str:
                        invalid_reason = "uses 'trigger: glob' without a comma-separated 'globs' string"
                if invalid_reason is not None:
                    modular_discarded = True
                    rule_sink.append(
                        {
                            "type": "invalid_modular_rule_frontmatter",
                            "file": str(rf),
                            "finding": f"Modular rule '{rf.name}' {invalid_reason}; Antigravity silently discards malformed rules/*.md files.",
                            "remediation": f"Add valid YAML frontmatter (trigger: always_on | model_decision | glob | manual, plus description or comma-separated globs) to '{rf.name}'.",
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

            if is_standalone:
                always_on_rule_bytes += expanded_bytes
            elif not modular_discarded:
                if raw_trigger == "always_on":
                    always_on_rule_bytes += expanded_bytes
                else:
                    conditional_rule_bytes += expanded_bytes

            if over_cap or expanded_bytes > RULE_FILE_BYTE_CAP:
                if str(rf) not in incomplete_rule_files:
                    incomplete_rule_files.append(str(rf))
                rule_sink.append(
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
                rule_sink.append(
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
                rule_sink.append(
                    {
                        "type": "rule_file_read_error",
                        "file": str(rf),
                        "finding": f"{rf.name} could not read one or more @[label](path) include targets; reported byte and token totals are lower bounds.",
                        "remediation": "Check file permissions and paths for included rule files.",
                    }
                )
            if from_mp:
                mp_combined_content += "\n" + expanded_text
            else:
                local_combined_content += "\n" + expanded_text
        except Exception as exc:
            if str(rf) not in incomplete_rule_files:
                incomplete_rule_files.append(str(rf))
            rule_sink.append(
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
    local_lower = local_combined_content.lower()
    mp_lower = mp_combined_content.lower()
    if (
        "gh cli is not installed" in local_lower
        or "gh cli is not installed" in mp_lower
    ):
        if binaries.get("gh", {}).get("installed"):
            gh_sink = (
                discrepancies
                if "gh cli is not installed" in local_lower
                else marketplace_notes
            )
            gh_sink.append(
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
        in_local = (
            f"`{tool_name}`" in local_combined_content
            or f" {tool_name} " in local_combined_content
        )
        in_mp = (
            f"`{tool_name}`" in mp_combined_content
            or f" {tool_name} " in mp_combined_content
        )
        if in_local or in_mp:
            if tool_name in binaries and not binaries.get(tool_name, {}).get(
                "installed"
            ):
                bin_sink = discrepancies if in_local else marketplace_notes
                bin_sink.append(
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
        "estimated_customization_tokens": est_customization_tokens,
        "rule_totals_incomplete": bool(incomplete_rule_files),
        "discrepancies": discrepancies,
    }
    if incomplete_rule_files:
        result["incomplete_rule_files"] = incomplete_rule_files
    if marketplace_notes:
        result["marketplace_plugin_notes"] = marketplace_notes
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
