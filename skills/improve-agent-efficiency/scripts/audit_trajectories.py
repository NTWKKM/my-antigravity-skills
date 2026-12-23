#!/usr/bin/env python3
"""
Trajectory Efficiency Auditor for Antigravity.
Cross-platform, zero-dependency auditor for analyzing Antigravity agent transcripts,
correlating unlabeled conversations to repositories, detecting command execution failures,
mining causal retry chains (initial failure -> retries -> eventual resolution),
measuring token burn and context consumption, evaluating efficiency gains over time,
and synthesizing systemic remediation recommendations.
"""

import os
import sys
import json
import re
import getpass
import platform
from pathlib import Path
from datetime import datetime, timedelta
from collections import defaultdict, Counter
import random

# Ensure UTF-8 output across all environments
if sys.stdout and hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass


def clean_str(val):
    if not val or not isinstance(val, str):
        return ""
    v = val.strip(" \t\r\n\"'")
    if v.startswith("file:///"):
        v = v.replace("file:///", "").replace("%3A", ":")
        if platform.system() == "Windows":
            v = v.replace("/", "\\")
    return v


def norm_path(p_str):
    if not p_str:
        return ""
    cp = clean_str(p_str)
    try:
        res = os.path.abspath(cp)
        return os.path.normcase(res) if platform.system() == "Windows" else res
    except Exception:
        return cp


def _is_repo_root(cand):
    return (cand / ".git").exists() or (cand / ".jj").exists()


def find_git_root(path_str):
    """Ascends directory tree to identify enclosing git or Jujutsu (.jj) repository root."""
    if not path_str:
        return None
    try:
        p = Path(clean_str(path_str))
        if not p.is_dir() and p.parent.exists():
            p = p.parent
        for candidate in [p] + list(p.parents):
            if _is_repo_root(candidate):
                return str(candidate.resolve())
    except Exception:
        pass
    return None


def locate_antigravity_dir():
    custom = os.environ.get("ANTIGRAVITY_DATA_DIR")
    if custom and Path(custom).exists():
        return Path(custom)
    default_dir = Path.home() / ".gemini" / "antigravity"
    if default_dir.exists():
        return default_dir
    default_ide = Path.home() / ".gemini" / "antigravity-ide"
    if default_ide.exists():
        return default_ide
    return Path.home() / ".gemini"


def locate_brain_directories(base_dir=None):
    brain_dirs = []
    custom = os.environ.get("ANTIGRAVITY_DATA_DIR")
    if custom:
        p = Path(custom)
        if (p / "brain").exists() and (p / "brain") not in brain_dirs:
            brain_dirs.append(p / "brain")
        elif p.exists() and p not in brain_dirs:
            brain_dirs.append(p)

    gemini_dir = Path.home() / ".gemini"
    for sub in ["antigravity-ide", "antigravity", "antigravity-cli"]:
        b = gemini_dir / sub / "brain"
        if b.exists() and b not in brain_dirs:
            brain_dirs.append(b)

    b_direct = gemini_dir / "brain"
    if b_direct.exists() and b_direct not in brain_dirs:
        brain_dirs.append(b_direct)

    if (
        base_dir
        and (base_dir / "brain").exists()
        and (base_dir / "brain") not in brain_dirs
    ):
        brain_dirs.append(base_dir / "brain")

    return brain_dirs


def locate_ide_workspace_storage():
    system = platform.system()
    home = Path.home()
    candidates = []

    if system == "Windows":
        appdata = os.environ.get("APPDATA")
        if appdata:
            candidates.append(
                Path(appdata) / "Antigravity IDE" / "User" / "workspaceStorage"
            )
            candidates.append(
                Path(appdata) / "Antigravity" / "User" / "workspaceStorage"
            )
    elif system == "Darwin":
        candidates.append(
            home
            / "Library"
            / "Application Support"
            / "Antigravity IDE"
            / "User"
            / "workspaceStorage"
        )
        candidates.append(
            home
            / "Library"
            / "Application Support"
            / "Antigravity"
            / "User"
            / "workspaceStorage"
        )
    else:  # Linux
        config_dir = os.environ.get("XDG_CONFIG_HOME", str(home / ".config"))
        candidates.append(
            Path(config_dir) / "Antigravity IDE" / "User" / "workspaceStorage"
        )
        candidates.append(
            Path(config_dir) / "Antigravity" / "User" / "workspaceStorage"
        )

    for c in candidates:
        if c.exists():
            return c
    return None


def discover_ide_workspaces(ws_storage_dir):
    workspaces = []
    if not ws_storage_dir or not ws_storage_dir.exists():
        return workspaces

    for item in ws_storage_dir.iterdir():
        ws_json = item / "workspace.json"
        if ws_json.exists():
            try:
                mtime = os.path.getmtime(ws_json)
                with open(ws_json, "r", encoding="utf-8", errors="ignore") as f:
                    data = json.load(f)
                    uri = data.get("folder") or data.get("workspace")
                    if uri:
                        cp = clean_str(uri)
                        workspaces.append(
                            {
                                "storage_id": item.name,
                                "mtime": mtime,
                                "date": datetime.fromtimestamp(mtime).strftime(
                                    "%Y-%m-%d %H:%M:%S"
                                ),
                                "raw_uri": uri,
                                "norm_path": norm_path(cp),
                                "display_path": cp,
                            }
                        )
            except Exception:
                pass

    workspaces.sort(key=lambda x: x["mtime"], reverse=True)
    return workspaces


def discover_git_repositories(ide_workspaces, base_dir):
    repos = {}
    search_dirs = [
        Path.home(),
        Path.home() / "Documents" / "repos",
        Path.home() / "Documents" / "Projects",
        Path.home() / "Projects",
        Path.home() / "src",
        Path.home() / "repos",
        Path.home() / "dev",
        Path.home() / "code",
        Path.home() / "workspace",
        Path.home() / "workspaces",
        Path.home() / "Documents",
        Path.home() / "Desktop",
        base_dir / "scratch",
    ]

    cwd_git = find_git_root(os.getcwd())
    if cwd_git:
        repos[norm_path(cwd_git)] = cwd_git

    for sd in search_dirs:
        if sd.exists():
            if sd != Path.home() and _is_repo_root(sd):
                np = norm_path(str(sd))
                repos[np] = str(sd.resolve())
            else:
                try:
                    for child in sd.iterdir():
                        if (
                            child.is_dir()
                            and not child.name.startswith(".")
                            and _is_repo_root(child)
                        ):
                            np = norm_path(str(child))
                            repos[np] = str(child.resolve())
                except Exception:
                    pass

    for ws in ide_workspaces:
        p_str = ws["display_path"]
        p = Path(p_str)
        if p.exists() and _is_repo_root(p):
            repos[norm_path(p_str)] = str(p.resolve())

    return repos


def is_benign_command_outcome(cmd, exit_code, resp_content):
    """
    Identifies commands where non-zero exit code denotes a normal/expected status
    rather than an execution error or crash.
    """
    cmd_lower = (cmd or "").strip().lower()
    resp_lower = (resp_content or "").lower()

    # 1. Search tools (rg, ripgrep, grep, findstr, diff) returning 1 for zero matches
    if exit_code == 1:
        is_search = bool(
            re.search(r"(^|[|;&\s])(rg|ripgrep|grep|findstr|diff)\b", cmd_lower)
        )
        if is_search:
            error_signals = [
                "error:",
                "fatal:",
                "invalid option",
                "unrecognized option",
                "commandnotfound",
                "the term '",
                "syntaxerror",
                "permission denied",
            ]
            if not any(sig in resp_lower for sig in error_signals):
                return True

    # 2. gh pr checks returning 8 when checks are pending (e.g. CodeRabbit review in progress)
    if exit_code == 8 and "gh pr checks" in cmd_lower:
        if any(
            sig in resp_lower
            for sig in [
                "some checks are still pending",
                "review in progress",
                "pending checks",
            ]
        ):
            return True

    return False


INLINE_PREFIXES = (
    "py -c",
    "python -c",
    "python3 -c",
    "node -e",
    "bash -c",
    "powershell -c",
)

HEREDOC_PYTHON_RE = re.compile(
    r"\bpython3?(?:\.\d+)?\b[^\n;|&]*<<-?\s*['\"]?\w+['\"]?",
    re.IGNORECASE,
)
HEREDOC_BODY_RE = re.compile(
    r"(?:<<-\s*['\"]?(\w+)['\"]?[^\n]*\n.*?\n\t*\1[ \t]*(?:\n|$)|<<\s*['\"]?(\w+)['\"]?[^\n]*\n.*?\n\2[ \t]*(?:\n|$))",
    re.DOTALL,
)
HEREDOC_BODY_MASK_RE = re.compile(
    r"(<<-\s*['\"]?(\w+)['\"]?([^\n]*))\n.*?\n\t*\2[ \t]*(?:\n|$)"
    r"|(<<\s*['\"]?(\w+)['\"]?([^\n]*))\n.*?\n\5[ \t]*(?:\n|$)",
    re.DOTALL,
)


def _strip_heredoc_bodies(cmd_str):
    """Mask here-document bodies and closing delimiters while preserving opening-line commands and trailing newline."""
    return HEREDOC_BODY_MASK_RE.sub(
        lambda m: (m.group(3) if m.group(1) is not None else m.group(6)) + "\n",
        cmd_str,
    )


MODEL_CHANGE_RE = re.compile(
    r"changed setting `Model Selection` from [^\n]*? to ([^\n<]+?)\.(?:\s|<|$)"
)
MODEL_SWITCH_RE = re.compile(
    r"changed setting `Model Selection` from ([^\n]*?) to ([^\n<]+?)\.(?:\s|<|$)"
)
USER_REQUEST_BLOCK_RE = re.compile(r"<USER_REQUEST>.*?</USER_REQUEST>", re.DOTALL)
USER_SETTINGS_CHANGE_RE = re.compile(
    r"<USER_SETTINGS_CHANGE>(.*?)</USER_SETTINGS_CHANGE>", re.DOTALL
)

READ_TOOLS = frozenset({"read_file", "view_file"})
WRITE_TOOLS = frozenset({"write_file", "write_to_file"})
EDIT_TOOLS = frozenset(
    {"edit_file", "replace_file_content", "multi_replace_file_content"}
)
FILE_MODIFY_TOOLS = WRITE_TOOLS | EDIT_TOOLS

HOOK_DENIAL_MARKERS = (
    "tool call denied by pre-tool hook",
    "blocked by pretooluse",
)
HOOK_DENIAL_ENVELOPE_RE = re.compile(
    r"^\s*(?:(?:encountered error in step execution|error|tool execution error|hook denied)\s*:\s*)?"
    r"(?:tool call denied by pre-tool hook|blocked by pretooluse)\b",
    re.IGNORECASE,
)
CMD_EXECUTION_HEADER_RE = re.compile(
    r"(?:^|\n)\s*Command\s+(?:exited with code\s+-?\d+|finished with result:)",
    re.IGNORECASE,
)

PERSISTENT_SYS_MSG_MARKERS = (
    "injected by a preinvocation hook",
    "[contract diary:",
    "[active workspace:",
    "[zero-slash mandate:",
)

KNOWN_PLUGIN_CLIS = {
    "gdocs": ("gdocs",),
    "gdrive": ("gdrive",),
    "gsheets": ("gsheets",),
    "gcalendar": ("gcalendar",),
    "gslides": ("gslides",),
    "coderabbit": ("coderabbit", "cr"),
    "firebase": ("firebase",),
    "9arm-skills": ("claude-9arm",),
}

KNOWN_PLUGIN_MCP_PREFIXES = {
    "firebase-mcp-server": "firebase",
    "firebase_firebase-mcp-server": "firebase",
}

MCP_ATTRIBUTION_TOOLS = frozenset({"call_mcp_tool", "list_resources", "read_resource"})
WORKSPACE_DOT_DIRS = (".agents", ".agent", "_agents", "_agent")
NATIVE_PLUGIN_MANIFEST_RELPATHS = (
    ".antigravity-plugin/plugin.json",
    "plugin.json",
    ".gemini-plugin/plugin.json",
    ".plugin/plugin.json",
)
AGENT_PLUGINS_MANIFEST_SCHEMA_RE = re.compile(
    r"^https?://agent-plugins\.org/schemas/(?:1\.0\.0|1\.1\.0)/plugin\.schema\.json$",
    re.IGNORECASE,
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
    """Parse JSON or JSONC (comments and trailing commas), preferring stdlib json.loads."""
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError:
        return json.loads(_strip_jsonc(raw_text))


def _is_agent_plugins_spec(manifest_dict, manifest_relpath=""):
    """Return True when a plugin manifest declares supported Agent Plugins 1.0/1.1 identifiers or legacy .plugin layout."""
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


def _resolve_personal_customization_dir(repo_root, return_status=False):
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
        return _ret(None, True)
    try:
        data = _loads_jsonc(cfg_file.read_text(encoding="utf-8"))
    except Exception:
        return _ret(None, True)
    if not isinstance(data, dict):
        return _ret(None, True)
    if "personal_customization_dir" not in data:
        return _ret(None, False)
    raw_dir = data.get("personal_customization_dir")
    if not isinstance(raw_dir, str) or not raw_dir.strip():
        return _ret(None, True)
    tpl = raw_dir.strip()
    if "{user}" in tpl:
        user_val = _active_platform_username()
        if not user_val or "/" in user_val or "\\" in user_val or ".." in user_val:
            return _ret(None, True)
        tpl = tpl.replace("{user}", user_val)
    if os.path.isabs(tpl) or tpl.startswith("~"):
        return _ret(None, True)
    try:
        cand = (root_path / tpl).resolve()
        cand.relative_to(root_path)
    except (OSError, ValueError, RuntimeError):
        return _ret(None, True)
    if cand == root_path:
        return _ret(None, True)
    if not cand.exists():
        return _ret(None, False)
    if not cand.is_dir():
        return _ret(None, True)
    return _ret(cand, False)


HOOK_OVERWRITE_NOTICE_RE = re.compile(
    r"^\s*(?:note:\s*)?(?:a\s+)?pre-tool\s+hook\s+(?:rewrote|changed\s+the\s+arguments)[^\n]*",
    re.IGNORECASE,
)

PLUGIN_BUNDLED_SKILL_READ_RE = re.compile(
    r"/plugins/([A-Za-z0-9][A-Za-z0-9._-]*)/skills/([A-Za-z0-9][A-Za-z0-9._-]*)/SKILL\.md$",
    re.IGNORECASE,
)
PLUGIN_SKILL_READ_RE = re.compile(
    r"/plugins/([A-Za-z0-9][A-Za-z0-9._-]*)/(?:.+/)?SKILL\.md$", re.IGNORECASE
)
STANDALONE_SKILL_READ_RE = re.compile(
    r"/skills/([A-Za-z0-9][A-Za-z0-9._-]*)/SKILL\.md$", re.IGNORECASE
)
PLUGIN_SKILL_SCRIPT_PATH_RE = re.compile(
    r"(?:^|[\s\"'/\\])plugins/([A-Za-z0-9][A-Za-z0-9._-]*)/skills/([A-Za-z0-9][A-Za-z0-9._-]*)/"
)
SKILL_SCRIPT_PATH_RE = re.compile(
    r"(?:^|[\s\"'/\\])skills/([A-Za-z0-9][A-Za-z0-9._-]*)/"
)
PLUGIN_SCRIPT_PATH_RE = re.compile(
    r"(?:^|[\s\"'/\\])plugins/([A-Za-z0-9][A-Za-z0-9._-]*)/"
)
CMD_SEGMENT_SPLIT_RE = re.compile(r"(?:&&|\|\||;|\||\n)")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=.*$")
CMD_WRAPPERS = frozenset({"env", "sudo", "npx", "pnpm", "yarn", "uv", "time", "nohup"})


def extract_hook_denial_guard(text_or_step, status=None):
    """Return the PreToolUse guard name if a tool-result step/envelope represents a hook denial, else None."""
    if isinstance(text_or_step, dict):
        status = text_or_step.get("status") if status is None else status
        text = text_or_step.get("content", "") or ""
    else:
        text = text_or_step
    if not text or not isinstance(text, str):
        return None
    if isinstance(status, str) and status.strip().upper() in (
        "DONE",
        "SUCCESS",
        "SUCCEEDED",
        "OK",
    ):
        return None
    if CMD_EXECUTION_HEADER_RE.search(text):
        return None
    m = HOOK_DENIAL_ENVELOPE_RE.match(text)
    if not m:
        return None
    remainder = text[m.end() :].lstrip(" :\t-")
    first_line = remainder.splitlines()[0].strip() if remainder else ""
    if not first_line:
        return "Unknown Guard"
    if ":" in first_line:
        prefix = first_line.split(":", 1)[0].strip()
        if prefix and len(prefix) <= 64:
            return prefix
    return first_line[:64].strip() or "Unknown Guard"


def _match_tool_result(tc, tc_idx, tc_list, tool_result_steps):
    """Match a tool_call to its corresponding tool_result step by tool_call_id first, else position when IDs do not conflict."""
    tc_call_id = tc.get("id") or tc.get("tool_call_id")
    if tc_call_id is not None:
        for r_idx, r_step in enumerate(tool_result_steps):
            r_call_id = r_step.get("tool_call_id") or r_step.get("id")
            if r_call_id == tc_call_id:
                return r_idx, r_step
    if tc_idx < len(tool_result_steps):
        other_call_ids = {
            other_id
            for other_idx, other_tc in enumerate(tc_list)
            if other_idx != tc_idx
            for other_id in (other_tc.get("id") or other_tc.get("tool_call_id"),)
            if other_id is not None
        }
        pos_step = tool_result_steps[tc_idx]
        pos_call_id = pos_step.get("tool_call_id") or pos_step.get("id")
        if not (
            pos_call_id is not None
            and (
                (tc_call_id is not None and pos_call_id != tc_call_id)
                or pos_call_id in other_call_ids
            )
        ):
            return tc_idx, pos_step
    return None, None


def _match_tool_call_for_result(r_step, r_idx, tc_list, tool_result_steps):
    """Match a tool_result step to its originating tool_call by tool_call_id first, else position when IDs do not conflict."""
    r_call_id = r_step.get("tool_call_id") or r_step.get("id")
    if r_call_id is not None:
        for tc in tc_list:
            tc_call_id = tc.get("id") or tc.get("tool_call_id")
            if tc_call_id == r_call_id:
                return tc
    if r_idx < len(tc_list):
        other_result_ids = {
            other_id
            for other_idx, other_res in enumerate(tool_result_steps)
            if other_idx != r_idx
            for other_id in (other_res.get("tool_call_id") or other_res.get("id"),)
            if other_id is not None
        }
        pos_tc = tc_list[r_idx]
        pos_tc_id = pos_tc.get("id") or pos_tc.get("tool_call_id")
        if not (
            pos_tc_id is not None
            and (
                (r_call_id is not None and pos_tc_id != r_call_id)
                or pos_tc_id in other_result_ids
            )
        ):
            return pos_tc
    return None


def extract_hook_overwrite_notice(text_or_step):
    """Return matched notice header string if a PreToolUse hook rewrote tool arguments, else None."""
    text = (
        (text_or_step.get("content", "") or "")
        if isinstance(text_or_step, dict)
        else (text_or_step or "")
    )
    if not text or not isinstance(text, str):
        return None
    head = text[:400]
    if CMD_EXECUTION_HEADER_RE.search(head):
        return None
    m = HOOK_OVERWRITE_NOTICE_RE.match(head)
    return m.group(0).strip() if m else None


def _split_shell_segments(cmd_str):
    """Split a shell command string on unquoted control operators (&&, ||, ;, |, newline)."""
    segments = []
    buf = []
    in_single = False
    in_double = False
    escaped = False
    at_word_start = True
    i = 0
    n = len(cmd_str)
    while i < n:
        ch = cmd_str[i]
        if escaped:
            buf.append(ch)
            escaped = False
            at_word_start = False
            i += 1
            continue
        if ch == "\\" and not in_single:
            # Line continuation (\<newline>) is removed by the shell, preserving word boundary
            if i + 1 < n and cmd_str[i + 1] == "\n":
                i += 2
                continue
            if i + 2 < n and cmd_str[i + 1] == "\r" and cmd_str[i + 2] == "\n":
                i += 3
                continue
            buf.append(ch)
            escaped = True
            at_word_start = False
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            buf.append(ch)
            at_word_start = False
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            buf.append(ch)
            at_word_start = False
            i += 1
            continue
        if not in_single and not in_double:
            if ch == "#" and at_word_start:
                while i < n and cmd_str[i] != "\n":
                    i += 1
                continue
            if ch in ("&", "|"):
                j = i + 1
                while j < n and cmd_str[j] == "\\":
                    if j + 1 < n and cmd_str[j + 1] == "\n":
                        j += 2
                    elif (
                        j + 2 < n and cmd_str[j + 1] == "\r" and cmd_str[j + 2] == "\n"
                    ):
                        j += 3
                    else:
                        break
                if j < n and cmd_str[j] == ch:
                    segments.append("".join(buf))
                    buf = []
                    at_word_start = True
                    i = j + 1
                    continue
            if ch in (";", "|", "\n"):
                segments.append("".join(buf))
                buf = []
                at_word_start = True
                i += 1
                continue
            buf.append(ch)
            at_word_start = ch.isspace()
            i += 1
            continue
        buf.append(ch)
        at_word_start = False
        i += 1
    if buf:
        segments.append("".join(buf))
    return segments


def extract_command_executables(cmd_str):
    """Extract executable basenames invoked across shell command segments."""
    if not cmd_str or not isinstance(cmd_str, str):
        return []
    cleaned = _strip_heredoc_bodies(cmd_str)
    executables = []
    for segment in _split_shell_segments(cleaned):
        tokens = segment.strip().split()
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx].strip("\"'()")
            if not tok:
                idx += 1
                continue
            if ENV_ASSIGN_RE.match(tok):
                idx += 1
                continue
            base = os.path.basename(tok.replace("\\", "/")).lower()
            if base in CMD_WRAPPERS:
                idx += 1
                if base in ("uv", "pnpm") and idx < len(tokens):
                    sub = tokens[idx].strip("\"'").lower()
                    if sub in ("run", "exec", "dlx"):
                        idx += 1
                continue
            executables.append(base)
            break
    return executables


SCRIPT_INTERPRETERS = frozenset(
    {
        "python",
        "python3",
        "py",
        "bash",
        "sh",
        "zsh",
        "node",
        "deno",
        "bun",
        "tsx",
        "ts-node",
        "ruby",
        "perl",
        "pwsh",
        "powershell",
        "rscript",
    }
)
INTERPRETER_INLINE_FLAGS = frozenset({"-c", "-e", "-m", "--eval", "-command"})
INTERPRETER_VALUE_FLAGS = frozenset(
    {
        "-W",
        "-X",
        "--check-hash-based-pycs",
        "-r",
        "--require",
        "--import",
        "--loader",
        "--conditions",
        "--env-file",
        "-o",
    }
)
WRAPPER_VALUE_FLAGS = frozenset(
    {"--with", "--with-requirements", "--from", "--python", "--directory", "-p", "-C"}
)


def _tokenize_shell_segment(segment):
    """Split a single shell segment into unquoted tokens while respecting quotes and escapes."""
    tokens = []
    buf = []
    in_single = False
    in_double = False
    escaped = False
    in_token = False
    i = 0
    n = len(segment)
    while i < n:
        ch = segment[i]
        if escaped:
            buf.append(ch)
            escaped = False
            in_token = True
            i += 1
            continue
        if ch == "\\" and not in_single:
            nxt = segment[i + 1] if i + 1 < n else ""
            if nxt in ("\\", '"', "'", " ", "\t", ";", "|", "&", "#", "$", "(", ")"):
                escaped = True
                in_token = True
                i += 1
                continue
            buf.append(ch)
            in_token = True
            i += 1
            continue
        if ch == "'" and not in_double:
            in_single = not in_single
            in_token = True
            i += 1
            continue
        if ch == '"' and not in_single:
            in_double = not in_double
            in_token = True
            i += 1
            continue
        if not in_single and not in_double and ch.isspace():
            if in_token:
                tokens.append("".join(buf))
                buf = []
                in_token = False
            i += 1
            continue
        buf.append(ch)
        in_token = True
        i += 1
    if in_token:
        tokens.append("".join(buf))
    return tokens


def _normalize_skill_path(path_str):
    if not path_str:
        return ""
    norm = os.path.normpath(str(path_str)).replace("\\", "/")
    if norm != "/":
        norm = norm.rstrip("/")
    return norm


def _match_discovered_skill_path(path_str, sorted_skill_paths):
    if not path_str or not sorted_skill_paths:
        return None
    cand_norm = _normalize_skill_path(path_str)
    if not cand_norm:
        return None
    for sdir_norm, qname in sorted_skill_paths:
        if cand_norm == sdir_norm or cand_norm.startswith(sdir_norm + "/"):
            return qname
    return None


def extract_command_script_targets(cmd_str, skill_paths=None):
    """Return ('skills'|'plugins', name) tuples for scripts invoked in executable or interpreter-operand position."""
    if not cmd_str or not isinstance(cmd_str, str):
        return []
    sorted_skill_paths = (
        sorted(skill_paths.items(), key=lambda kv: len(kv[0]), reverse=True)
        if skill_paths
        else ()
    )
    cleaned = _strip_heredoc_bodies(cmd_str)
    targets = []
    for segment in _split_shell_segments(cleaned):
        tokens = _tokenize_shell_segment(segment)
        idx = 0
        while idx < len(tokens):
            tok = tokens[idx].strip("()")
            if not tok:
                idx += 1
                continue
            if ENV_ASSIGN_RE.match(tok):
                idx += 1
                continue
            base = os.path.basename(tok.replace("\\", "/")).lower()
            if base in CMD_WRAPPERS:
                idx += 1
                if base in ("uv", "pnpm") and idx < len(tokens):
                    sub = tokens[idx].lower()
                    if sub in ("run", "exec", "dlx"):
                        idx += 1
                while idx < len(tokens) and tokens[idx].startswith("-"):
                    flag = tokens[idx]
                    idx += 1
                    if flag in WRAPPER_VALUE_FLAGS and idx < len(tokens):
                        idx += 1
                continue

            # Candidate 1: script path directly in executable position
            cand_path = None
            tok_posix = tok.replace("\\", "/")
            if (
                _match_discovered_skill_path(tok_posix, sorted_skill_paths)
                or SKILL_SCRIPT_PATH_RE.search(tok_posix)
                or PLUGIN_SCRIPT_PATH_RE.search(tok_posix)
            ):
                cand_path = tok_posix
            elif base in SCRIPT_INTERPRETERS:
                # Candidate 2: first positional script operand of a supported interpreter
                j = idx + 1
                inline_code = False
                while j < len(tokens):
                    arg = tokens[j]
                    if arg == "--":
                        j += 1
                        break
                    arg_low = arg.lower()
                    if base in ("python", "python3", "py"):
                        is_inline_opt = arg_low in ("-c", "-m") or arg_low.startswith(
                            ("-c", "-m")
                        )
                    elif base in ("bash", "sh", "zsh"):
                        is_inline_opt = arg == "-c" or (
                            arg.startswith("-")
                            and not arg.startswith("--")
                            and "c" in arg[1:]
                        )
                    elif base in ("pwsh", "powershell"):
                        is_inline_opt = arg_low in (
                            "-c",
                            "-command",
                            "-encodedcommand",
                            "-enc",
                        )
                    else:
                        is_inline_opt = (
                            arg_low in INTERPRETER_INLINE_FLAGS
                            or arg_low.startswith(("-e", "--eval=", "-c"))
                        )
                    if is_inline_opt:
                        inline_code = True
                        break
                    if arg.startswith("-"):
                        j += 1
                        if arg in INTERPRETER_VALUE_FLAGS and j < len(tokens):
                            j += 1
                        continue
                    break
                if not inline_code and j < len(tokens):
                    cand_path = tokens[j].replace("\\", "/")

            if cand_path:
                matched_skill = _match_discovered_skill_path(
                    cand_path, sorted_skill_paths
                )
                if matched_skill:
                    targets.append(("skills", matched_skill))
                else:
                    m_psp = PLUGIN_SKILL_SCRIPT_PATH_RE.search(cand_path)
                    if m_psp:
                        targets.append(("skills", f"{m_psp.group(1)}:{m_psp.group(2)}"))
                    else:
                        m_pp = PLUGIN_SCRIPT_PATH_RE.search(cand_path)
                        if m_pp:
                            targets.append(("plugins", m_pp.group(1)))
                        else:
                            m_sp = SKILL_SCRIPT_PATH_RE.search(cand_path)
                            if m_sp:
                                targets.append(("skills", m_sp.group(1)))
            break
    return targets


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
    raw_path, manifest_file, fallback_root=None, base_root=None, home_dir=None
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


MAX_MANIFEST_VISITS = 64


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
    _state=None,
    max_visits=MAX_MANIFEST_VISITS,
    exact_match=False,
    return_details=False,
    _return_records=False,
    base_root=None,
    home_dir=None,
):
    """Resolve child customization directories declared in skills.json or plugins.json."""
    if _state is None:
        _state = {
            "visits": 0,
            "max_visits": max_visits,
            "budget_exceeded": False,
            "cache": {},
            "incomplete": False,
        }

    def _ret(recs_val, top_exc_val=()):
        if _return_records:
            return recs_val
        dirs_val = [d for d, _lbls in recs_val]
        if return_details:
            return dirs_val, list(top_exc_val), bool(_state.get("incomplete"))
        return dirs_val

    if _depth > 8:
        _state["hit_depth_limit"] = True
        _state["incomplete"] = True
        return _ret([])
    if _state["budget_exceeded"]:
        return _ret([])
    if not manifest_file.exists() or not manifest_file.is_file():
        if _depth > 0:
            _state["incomplete"] = True
        return _ret([])
    if _state["visits"] >= _state["max_visits"]:
        _state["budget_exceeded"] = True
        _state["incomplete"] = True
        return _ret([])
    _state["visits"] += 1

    active_visited = set(_visited or ())
    try:
        resolved_mf = str(manifest_file.resolve())
    except OSError:
        resolved_mf = str(manifest_file)
    if resolved_mf in active_visited:
        _state["hit_cycle"] = True
        return _ret([])

    cache_key = (
        resolved_mf,
        _depth,
        str(fallback_root) if fallback_root is not None else "",
        tuple(marker_relpaths or ()),
        bool(exact_match),
    )
    if cache_key in _state["cache"]:
        cached_dirs, cached_exc = _state["cache"][cache_key]
        return _ret(list(cached_dirs), cached_exc)

    active_visited.add(resolved_mf)

    try:
        data = json.loads(manifest_file.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        _state["incomplete"] = True
        return _ret([])
    if not isinstance(data, dict):
        _state["incomplete"] = True
        return _ret([])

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

    def _validate_filter_list(obj, field_name):
        if field_name not in obj:
            return [], True
        raw_val = obj[field_name]
        if isinstance(raw_val, list) and all(isinstance(p, str) for p in raw_val):
            return raw_val, True
        _state["incomplete"] = True
        return [], False

    top_exclude, _ = _validate_filter_list(data, "exclude")
    raw_inherits = data.get("inherits")
    if "inherits" in data and not isinstance(raw_inherits, list):
        _state["incomplete"] = True
        inherits_list = []
    else:
        inherits_list = raw_inherits if isinstance(raw_inherits, list) else []
    for inh in inherits_list:
        if _state["budget_exceeded"]:
            break
        if not isinstance(inh, dict):
            _state["incomplete"] = True
            continue
        inc_only, inc_valid = _validate_filter_list(inh, "include_only")
        exc_list, exc_valid = _validate_filter_list(inh, "exclude")
        if not inc_valid or not exc_valid:
            continue
        inh_path = _resolve_manifest_path(
            inh.get("path"),
            manifest_file,
            fallback_root=fallback_root,
            base_root=base_root,
            home_dir=home_dir,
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
            _state=_state,
            max_visits=max_visits,
            exact_match=exact_match,
            _return_records=True,
            home_dir=home_dir,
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

    raw_entries = data.get("entries")
    if "entries" in data and not isinstance(raw_entries, list):
        _state["incomplete"] = True
        entries_list = []
    else:
        entries_list = raw_entries if isinstance(raw_entries, list) else []
    for ent in entries_list:
        if not isinstance(ent, dict):
            _state["incomplete"] = True
            continue
        inc_only, inc_valid = _validate_filter_list(ent, "include_only")
        exc_list, exc_valid = _validate_filter_list(ent, "exclude")
        if not inc_valid or not exc_valid:
            continue
        had_inc_only = bool(inc_only)
        valid_inc_only = [
            p for p in (inc_only or ()) if not _is_ignored_entry_include_pattern(p)
        ]
        ent_raw = _resolve_manifest_path(
            ent.get("path"),
            manifest_file,
            fallback_root=fallback_root,
            base_root=base_root,
            home_dir=home_dir,
        )
        if ent_raw is None:
            _state["incomplete"] = True
            continue
        ent_dir = _normalize_manifest_entry_dir(ent_raw, marker_relpaths)
        if ent_dir is None or not ent_dir.exists() or not ent_dir.is_dir():
            _state["incomplete"] = True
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
    return _ret(discovered, top_exclude)


_AGENT_FM_BLOCK_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|\Z)", re.DOTALL)


def _extract_agent_declared_name(agent_md_path):
    """Return declared YAML frontmatter 'name' for a custom agent file, falling back to folder/file stem."""
    fallback = (
        agent_md_path.parent.name
        if agent_md_path.name.lower() == "agent.md"
        else agent_md_path.stem
    )
    try:
        raw = agent_md_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return fallback
    m = _AGENT_FM_BLOCK_RE.match(raw)
    if not m:
        return fallback
    for line in m.group(1).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or line[:1].isspace():
            continue
        if ":" not in stripped:
            continue
        k, v = stripped.split(":", 1)
        if k.strip().lower() != "name":
            continue
        val = v.strip()
        if val and val[0] in ('"', "'"):
            q = val[0]
            end_q = val.find(q, 1)
            if end_q != -1:
                val = val[1:end_q].strip()
        else:
            if " #" in val:
                val = val.split(" #", 1)[0].strip()
            val = val.strip("\"'")
        return val or fallback
    return fallback


def _iter_agent_files_from_dir(adir):
    """Yield (agent_md_path, file_or_folder_label) from adir/*.md and adir/*/agent.md."""
    if not adir.exists() or not adir.is_dir():
        return
    try:
        children = sorted(adir.iterdir())
    except OSError:
        return
    for child in children:
        try:
            if child.is_file() and child.suffix.lower() == ".md":
                yield child, child.stem
            elif child.is_dir() and (child / "agent.md").is_file():
                yield child / "agent.md", child.name
        except OSError:
            continue


def _iter_agent_records_from_dir(adir):
    """Yield (declared_name, labels_tuple) from adir/*.md and adir/*/agent.md."""
    for af, file_label in _iter_agent_files_from_dir(adir):
        aname = _extract_agent_declared_name(af)
        if af.name.lower() == "agent.md":
            labels = tuple(
                dict.fromkeys(
                    (file_label, aname, f"{file_label}/agent.md", f"{aname}/agent.md")
                )
            )
        else:
            labels = tuple(
                dict.fromkeys((file_label, aname, af.name, f"{aname}/agent.md"))
            )
        yield aname, labels


def _iter_agent_names_from_dir(adir):
    """Yield custom agent invocation names from adir/*.md and adir/*/agent.md, skipping unreadable dirs."""
    for aname, _labels in _iter_agent_records_from_dir(adir):
        yield aname


def _matches_agent_manifest_item(rel_or_name, patterns):
    """Match an agent name or path against manifest filters (supporting /segment anchor and raw suffix, wildcards unsupported)."""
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


def _matches_agent_labels(labels, patterns, fpath=None):
    all_cands = list(labels or ())
    if fpath is not None:
        all_cands.append(fpath.as_posix())
    return any(_matches_agent_manifest_item(lbl, patterns) for lbl in all_cands if lbl)


def _collect_agent_entries_from_manifest(
    manifest_file,
    fallback_root=None,
    _visited=None,
    _depth=0,
    _state=None,
    max_visits=MAX_MANIFEST_VISITS,
    base_root=None,
    home_dir=None,
):
    """Resolve (agent_name, labels) tuples and top-level excludes from agents.json with bounded visits."""
    if _state is None:
        _state = {
            "visits": 0,
            "max_visits": max_visits,
            "budget_exceeded": False,
            "incomplete": False,
        }
    if _depth > 8:
        _state["incomplete"] = True
        return [], []
    if _state["budget_exceeded"]:
        return [], []
    if not manifest_file.exists() or not manifest_file.is_file():
        if _depth > 0:
            _state["incomplete"] = True
        return [], []
    if _state["visits"] >= _state["max_visits"]:
        _state["budget_exceeded"] = True
        _state["incomplete"] = True
        return [], []
    _state["visits"] += 1

    visited = set(_visited or ())
    try:
        rm = str(manifest_file.resolve())
    except OSError:
        rm = str(manifest_file)
    if rm in visited:
        return [], []
    visited.add(rm)

    try:
        data = json.loads(manifest_file.read_text(encoding="utf-8", errors="ignore"))
    except Exception:
        _state["incomplete"] = True
        return [], []
    if not isinstance(data, dict):
        _state["incomplete"] = True
        return [], []

    def _str_list(obj, key):
        val = obj.get(key)
        if isinstance(val, list) and all(isinstance(x, str) for x in val):
            return val
        return None if key in obj else []

    top_exc = _str_list(data, "exclude")
    if top_exc is None:
        _state["incomplete"] = True
        top_exc = []
    entries = []
    seen = {}

    def _add(file_id, aname, labels):
        if not aname:
            return
        clean_labels = tuple(dict.fromkeys(lbl for lbl in labels if lbl))
        key = file_id or aname
        if key not in seen:
            seen[key] = len(entries)
            entries.append((key, aname, clean_labels))
        else:
            idx = seen[key]
            prev_key, prev_name, prev_labels = entries[idx]
            entries[idx] = (
                prev_key,
                prev_name,
                tuple(dict.fromkeys(prev_labels + clean_labels)),
            )

    raw_inherits = data.get("inherits")
    if "inherits" in data and not isinstance(raw_inherits, list):
        _state["incomplete"] = True
        inherits_iter = []
    else:
        inherits_iter = raw_inherits if isinstance(raw_inherits, list) else []

    for inh in inherits_iter:
        if _state["budget_exceeded"]:
            break
        if not isinstance(inh, dict):
            _state["incomplete"] = True
            continue
        inc = _str_list(inh, "include_only")
        exc = _str_list(inh, "exclude")
        if inc is None or exc is None:
            _state["incomplete"] = True
            continue
        inh_path = _resolve_manifest_path(
            inh.get("path"),
            manifest_file,
            fallback_root=fallback_root,
            base_root=base_root,
            home_dir=home_dir,
        )
        if inh_path is None or not inh_path.exists():
            _state["incomplete"] = True
            continue
        child_entries, _ = _collect_agent_entries_from_manifest(
            inh_path,
            fallback_root=fallback_root,
            _visited=visited,
            _depth=_depth + 1,
            _state=_state,
            max_visits=max_visits,
            home_dir=home_dir,
        )
        for ckey, cname, child_labels in child_entries:
            all_labels = tuple(dict.fromkeys((cname,) + tuple(child_labels)))
            if inc and not _matches_agent_labels(all_labels, inc):
                continue
            if exc and _matches_agent_labels(all_labels, exc):
                continue
            if top_exc and _matches_agent_labels(all_labels, top_exc):
                continue
            _add(ckey, cname, all_labels)

    raw_entries = data.get("entries")
    if "entries" in data and not isinstance(raw_entries, list):
        _state["incomplete"] = True
        entries_iter = []
    else:
        entries_iter = raw_entries if isinstance(raw_entries, list) else []

    for ent in entries_iter:
        if not isinstance(ent, dict):
            _state["incomplete"] = True
            continue
        inc = _str_list(ent, "include_only")
        exc = _str_list(ent, "exclude")
        if inc is None or exc is None:
            _state["incomplete"] = True
            continue
        had_inc = bool(inc)
        valid_inc = [p for p in inc if not _is_ignored_entry_include_pattern(p)]
        ent_path = _resolve_manifest_path(
            ent.get("path"),
            manifest_file,
            fallback_root=fallback_root,
            base_root=base_root,
            home_dir=home_dir,
        )
        if ent_path is None or not ent_path.exists():
            _state["incomplete"] = True
            continue
        if ent_path.is_file() and ent_path.suffix.lower() == ".md":
            file_label = (
                ent_path.parent.name
                if ent_path.name.lower() == "agent.md"
                else ent_path.stem
            )
            aname = _extract_agent_declared_name(ent_path)
            labels = [file_label, aname, ent_path.as_posix()]
            if ent_path.name.lower() == "agent.md":
                labels.append(f"{file_label}/agent.md")
            else:
                labels.append(ent_path.name)
            raw_ent_str = str(ent.get("path") or "").replace("\\", "/").strip("/")
            if "/" in raw_ent_str:
                labels.append(raw_ent_str)
                idx = raw_ent_str.lower().find("agents/")
                if idx != -1:
                    sub_rel = raw_ent_str[idx + len("agents/") :]
                    if sub_rel:
                        labels.append(sub_rel)
            labels = tuple(dict.fromkeys(labels))
            try:
                fkey = str(ent_path.resolve())
            except OSError:
                fkey = str(ent_path)
            if (
                (
                    not had_inc
                    or (valid_inc and _matches_agent_labels(labels, valid_inc))
                )
                and not (exc and _matches_agent_labels(labels, exc, fpath=ent_path))
                and not (
                    top_exc and _matches_agent_labels(labels, top_exc, fpath=ent_path)
                )
            ):
                _add(fkey, aname, labels)
            continue
        if not ent_path.is_dir():
            continue
        if (ent_path / "agent.md").is_file():
            af = ent_path / "agent.md"
            file_label = ent_path.name
            aname = _extract_agent_declared_name(af)
            labels = tuple(
                dict.fromkeys(
                    (file_label, aname, f"{file_label}/agent.md", ent_path.as_posix())
                )
            )
            try:
                fkey = str(af.resolve())
            except OSError:
                fkey = str(af)
            if (
                (
                    not had_inc
                    or (valid_inc and _matches_agent_labels(labels, valid_inc))
                )
                and not (exc and _matches_agent_labels(labels, exc, fpath=ent_path))
                and not (
                    top_exc and _matches_agent_labels(labels, top_exc, fpath=ent_path)
                )
            ):
                _add(fkey, aname, labels)
            continue

        nested_inc = [p for p in valid_inc if "/" in p or "\\" in p]
        flat_inc = [p for p in valid_inc if "/" not in p and "\\" not in p]
        if not had_inc or flat_inc:
            for af, file_label in _iter_agent_files_from_dir(ent_path):
                aname = _extract_agent_declared_name(af)
                f_target = af.parent if af.name.lower() == "agent.md" else af
                if af.name.lower() == "agent.md":
                    labels = tuple(
                        dict.fromkeys(
                            (
                                file_label,
                                aname,
                                f"{file_label}/agent.md",
                                f_target.as_posix(),
                            )
                        )
                    )
                else:
                    labels = tuple(
                        dict.fromkeys((file_label, aname, af.name, f_target.as_posix()))
                    )
                if had_inc and not _matches_agent_labels(labels, flat_inc):
                    continue
                if exc and _matches_agent_labels(labels, exc, fpath=f_target):
                    continue
                if top_exc and _matches_agent_labels(labels, top_exc, fpath=f_target):
                    continue
                try:
                    fkey = str(af.resolve())
                except OSError:
                    fkey = str(af)
                _add(fkey, aname, labels)
        if nested_inc:
            try:
                ent_res = ent_path.resolve()
            except OSError:
                ent_res = ent_path
            for rel_pat in nested_inc:
                rel_norm = rel_pat.replace("\\", "/").strip("/")
                if not rel_norm:
                    continue
                cand = ent_path / rel_norm
                if not cand.exists() and not rel_norm.lower().endswith(".md"):
                    cand_md = ent_path / f"{rel_norm}.md"
                    if cand_md.exists():
                        cand = cand_md
                if cand.is_dir() and (cand / "agent.md").is_file():
                    cand = cand / "agent.md"
                try:
                    cand_res = cand.resolve()
                    cand_res.relative_to(ent_res)
                except (OSError, ValueError):
                    continue
                if not cand.is_file() or cand.suffix.lower() != ".md":
                    continue
                file_label = (
                    cand.parent.name if cand.name.lower() == "agent.md" else cand.stem
                )
                f_target = cand.parent if cand.name.lower() == "agent.md" else cand
                aname = _extract_agent_declared_name(cand)
                labels = (
                    tuple(
                        dict.fromkeys(
                            (
                                rel_norm,
                                file_label,
                                aname,
                                f"{file_label}/agent.md",
                                f_target.as_posix(),
                            )
                        )
                    )
                    if cand.name.lower() == "agent.md"
                    else tuple(
                        dict.fromkeys(
                            (rel_norm, file_label, aname, f_target.as_posix())
                        )
                    )
                )
                if exc and _matches_agent_labels(labels, exc, fpath=f_target):
                    continue
                if top_exc and _matches_agent_labels(labels, top_exc, fpath=f_target):
                    continue
                _add(str(cand_res), aname, labels)

    return entries, top_exc


def _collect_agent_names_from_manifest(
    manifest_file,
    fallback_root=None,
    _visited=None,
    _depth=0,
    max_visits=MAX_MANIFEST_VISITS,
    return_details=False,
    return_records=False,
    base_root=None,
    home_dir=None,
):
    """Resolve custom agent names declared in agents.json (entries/inherits/include_only/exclude)."""
    state = {
        "visits": 0,
        "max_visits": max_visits,
        "budget_exceeded": False,
        "incomplete": False,
    }
    entries, top_exc = _collect_agent_entries_from_manifest(
        manifest_file,
        fallback_root=fallback_root,
        _visited=_visited,
        _depth=_depth,
        _state=state,
        max_visits=max_visits,
        base_root=base_root,
        home_dir=home_dir,
    )
    if return_records:
        records = [(aname, lbls) for _fk, aname, lbls in entries]
        if return_details:
            return records, top_exc, bool(state.get("incomplete"))
        return records
    names = list(dict.fromkeys(aname for _fk, aname, _lbls in entries))
    if return_details:
        return names, top_exc, bool(state.get("incomplete"))
    return names


def discover_installed_customizations(
    config_dir=None, antigravity_dir=None, workspace_dirs=None
):
    """Discover installed plugins, standalone/manifest/builtin skills, MCP servers, and custom agents."""
    cfg_dir = (
        Path(config_dir)
        if config_dir is not None
        else (Path.home() / ".gemini" / "config")
    )
    if config_dir is None:
        gemini_root = Path.home() / ".gemini"
        home_root = Path.home()
    elif cfg_dir.name == "config" and cfg_dir.parent.name == ".gemini":
        gemini_root = cfg_dir.parent
        home_root = gemini_root.parent
    else:
        gemini_root = None
        home_root = None
    plugins = {}
    skills = {}
    mcp_servers = {}
    agents = {}
    mcp_to_plugin = dict(KNOWN_PLUGIN_MCP_PREFIXES)
    mcp_alias_to_server = {}
    agent_to_plugin = {}
    agent_labels = {}
    skill_to_plugin = {}
    skill_paths = {}
    cli_to_plugin = {}
    plugin_mcp_entries = []
    global_mcp_entries = {}

    def _register_skill_path(sdir, sname, overwrite=False):
        raw_sdir = _normalize_skill_path(sdir)
        if raw_sdir:
            if overwrite:
                skill_paths[raw_sdir] = sname
            else:
                skill_paths.setdefault(raw_sdir, sname)
        try:
            res_sdir = _normalize_skill_path(sdir.resolve())
            if res_sdir:
                if overwrite:
                    skill_paths[res_sdir] = sname
                else:
                    skill_paths.setdefault(res_sdir, sname)
        except OSError:
            pass

    for pname, clis in KNOWN_PLUGIN_CLIS.items():
        for cli in clis:
            cli_to_plugin[cli.lower()] = pname

    config_overrides = {}
    config_json = cfg_dir / "config.json"
    if config_json.exists():
        try:
            data = json.loads(config_json.read_text(encoding="utf-8", errors="ignore"))
            raw_plugins = data.get("plugins") or {}
            if isinstance(raw_plugins, dict):
                for pname, pcfg in raw_plugins.items():
                    if isinstance(pcfg, bool):
                        config_overrides[pname] = pcfg
                        plugins[pname] = {"enabled": pcfg}
                    elif isinstance(pcfg, dict) and "enabled" in pcfg:
                        enabled = bool(pcfg["enabled"])
                        config_overrides[pname] = enabled
                        plugins[pname] = {"enabled": enabled}
        except Exception:
            pass

    ws_roots = [Path(w) for w in (workspace_dirs or ()) if w]
    ws_personal_map = {}
    inventory_incomplete = False
    for ws_root in ws_roots:
        git_r = find_git_root(str(ws_root))
        repo_root = Path(git_r) if git_r else ws_root
        p_custom, p_err = _resolve_personal_customization_dir(
            repo_root, return_status=True
        )
        inventory_incomplete = inventory_incomplete or p_err
        if p_custom is not None:
            ws_personal_map[str(ws_root)] = (p_custom, repo_root)

    candidate_plugin_dirs = []
    plugins_dir = cfg_dir / "plugins"
    if plugins_dir.exists() and plugins_dir.is_dir():
        try:
            candidate_plugin_dirs.extend(
                p for p in sorted(plugins_dir.iterdir()) if p.is_dir()
            )
        except OSError:
            pass

    cfg_plug_dirs, _cfg_plug_exc, cfg_plug_inc = _collect_json_manifest_dirs(
        cfg_dir / "plugins.json",
        fallback_root=cfg_dir,
        marker_relpaths=NATIVE_PLUGIN_MANIFEST_RELPATHS,
        return_details=True,
        home_dir=home_root,
    )
    inventory_incomplete = inventory_incomplete or cfg_plug_inc
    candidate_plugin_dirs.extend(cfg_plug_dirs)
    for ws_root in ws_roots:
        p_pair = ws_personal_map.get(str(ws_root))
        if p_pair is not None:
            p_custom, p_repo_root = p_pair
            for dot in WORKSPACE_DOT_DIRS:
                p_pdir = p_custom / dot / "plugins"
                if p_pdir.exists() and p_pdir.is_dir():
                    try:
                        candidate_plugin_dirs.extend(
                            p for p in sorted(p_pdir.iterdir()) if p.is_dir()
                        )
                    except OSError:
                        pass
                p_plug_dirs, _p_plug_exc, p_plug_inc = _collect_json_manifest_dirs(
                    p_custom / dot / "plugins.json",
                    fallback_root=p_repo_root,
                    base_root=p_repo_root,
                    marker_relpaths=NATIVE_PLUGIN_MANIFEST_RELPATHS,
                    return_details=True,
                    home_dir=home_root,
                )
                inventory_incomplete = inventory_incomplete or p_plug_inc
                candidate_plugin_dirs.extend(p_plug_dirs)
        for dot in WORKSPACE_DOT_DIRS:
            ws_pdir = ws_root / dot / "plugins"
            if ws_pdir.exists() and ws_pdir.is_dir():
                try:
                    candidate_plugin_dirs.extend(
                        p for p in sorted(ws_pdir.iterdir()) if p.is_dir()
                    )
                except OSError:
                    pass
            ws_plug_dirs, _ws_plug_exc, ws_plug_inc = _collect_json_manifest_dirs(
                ws_root / dot / "plugins.json",
                fallback_root=ws_root,
                marker_relpaths=NATIVE_PLUGIN_MANIFEST_RELPATHS,
                return_details=True,
                home_dir=home_root,
            )
            inventory_incomplete = inventory_incomplete or ws_plug_inc
            candidate_plugin_dirs.extend(ws_plug_dirs)

    plugin_mcp_by_key = {}
    plugin_dir_aliases = {}
    seen_plugin_dirs = set()
    for pdir in candidate_plugin_dirs:
        if not pdir.is_dir():
            continue
        try:
            rp = str(pdir.resolve())
        except OSError:
            rp = str(pdir)
        if rp in seen_plugin_dirs:
            continue
        seen_plugin_dirs.add(rp)

        dir_name = pdir.name
        pj_data = {}
        matched_manifest_rel = ""
        invalid_manifest = False
        for rel_manifest in NATIVE_PLUGIN_MANIFEST_RELPATHS:
            pj = pdir / rel_manifest
            if pj.exists() and pj.is_file():
                try:
                    decoded = _loads_jsonc(
                        pj.read_text(encoding="utf-8", errors="ignore")
                    )
                except Exception:
                    inventory_incomplete = True
                    invalid_manifest = True
                    break
                if not isinstance(decoded, dict):
                    inventory_incomplete = True
                    invalid_manifest = True
                    break
                pj_data = decoded
                matched_manifest_rel = rel_manifest
                break
        if invalid_manifest:
            continue
        raw_decl_name = pj_data.get("name")
        pname = (
            raw_decl_name.strip()
            if isinstance(raw_decl_name, str) and raw_decl_name.strip()
            else dir_name
        )
        if dir_name != pname:
            plugin_dir_aliases[dir_name] = pname
            if (
                dir_name in plugins
                and dir_name in config_overrides
                and pname not in config_overrides
            ):
                plugins.pop(dir_name, None)
        is_agent_plugins = _is_agent_plugins_spec(pj_data, matched_manifest_rel)

        if pname in config_overrides:
            p_enabled = config_overrides[pname]
        elif dir_name in config_overrides:
            p_enabled = config_overrides[dir_name]
        else:
            p_enabled = not bool(pj_data.get("disabled", False))
        if pname not in plugins:
            plugins[pname] = {"enabled": p_enabled}
        else:
            plugins[pname]["enabled"] = bool(plugins[pname]["enabled"] or p_enabled)

        # Discover plugin-declared CLI names if present in plugin.json or auth.json
        for key in ("cli", "clis", "bin"):
            val = pj_data.get(key)
            if isinstance(val, str) and val.strip():
                cli_to_plugin.setdefault(val.strip().lower(), pname)
            elif isinstance(val, list):
                for item in val:
                    if isinstance(item, str) and item.strip():
                        cli_to_plugin.setdefault(item.strip().lower(), pname)
            elif isinstance(val, dict):
                for k in val:
                    if isinstance(k, str) and k.strip():
                        cli_to_plugin.setdefault(k.strip().lower(), pname)

        auth_json = pdir / "auth.json"
        if auth_json.exists():
            try:
                adata = _loads_jsonc(
                    auth_json.read_text(encoding="utf-8", errors="ignore")
                )
                if isinstance(adata, dict):
                    for cli_val in adata.get("clis", []) or []:
                        if isinstance(cli_val, str) and cli_val.strip():
                            cli_to_plugin.setdefault(cli_val.strip().lower(), pname)
            except Exception:
                pass

        binaries_json = pdir / "binaries.json"
        if binaries_json.exists():
            try:
                bdata = _loads_jsonc(
                    binaries_json.read_text(encoding="utf-8", errors="ignore")
                )
                if isinstance(bdata, dict) and isinstance(bdata.get("binaries"), dict):
                    for bname in bdata["binaries"]:
                        if isinstance(bname, str) and bname.strip():
                            cli_to_plugin.setdefault(bname.strip().lower(), pname)
            except Exception:
                pass

        # Discover plugin-bundled MCP servers (native mcp_config.json vs Agent Plugins 1.0/1.1 mcp.json/.mcp.json/inline)
        def _register_plugin_mcp_map(servers_obj):
            if not isinstance(servers_obj, dict):
                return
            for sname, scfg in servers_obj.items():
                if sname == "$schema":
                    continue
                enabled = p_enabled and not (
                    isinstance(scfg, dict) and bool(scfg.get("disabled"))
                )
                key = (pname, sname)
                if key not in plugin_mcp_by_key:
                    plugin_mcp_by_key[key] = enabled
                else:
                    plugin_mcp_by_key[key] = bool(plugin_mcp_by_key[key] or enabled)

        if is_agent_plugins and isinstance(pj_data.get("mcpServers"), dict):
            _register_plugin_mcp_map(pj_data["mcpServers"])

        if is_agent_plugins:
            mcp_candidates = [
                cand_mf
                for cand_mf in (
                    pdir / "mcp.json",
                    pdir / "mcp_config.json",
                    pdir / ".mcp.json",
                )
                if cand_mf.is_file()
            ]
        else:
            mcp_candidates = (
                [pdir / "mcp_config.json"]
                if (pdir / "mcp_config.json").is_file()
                else []
            )
        for mf in mcp_candidates:
            try:
                mdata = _loads_jsonc(mf.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                inventory_incomplete = True
                continue
            if not isinstance(mdata, dict):
                inventory_incomplete = True
                continue
            has_mcp_key = "mcpServers" in mdata
            servers_map = mdata.get("mcpServers")
            if has_mcp_key and not isinstance(servers_map, dict):
                inventory_incomplete = True
                continue
            if not has_mcp_key and is_agent_plugins:
                if any(
                    isinstance(v, dict)
                    and any(
                        k in v
                        for k in (
                            "type",
                            "command",
                            "url",
                            "serverUrl",
                            "sseUrl",
                            "httpUrl",
                        )
                    )
                    for k, v in mdata.items()
                    if k != "$schema"
                ):
                    servers_map = {k: v for k, v in mdata.items() if k != "$schema"}
            _register_plugin_mcp_map(servers_map)

        # Discover plugin-bundled skills using plugin-qualified names (p:foo) across skills/ and plugin.json extra "skills" dirs
        extra_pskill_dirs = []
        raw_pskills = pj_data.get("skills")
        if isinstance(raw_pskills, str) and raw_pskills.strip():
            extra_pskill_dirs.append(raw_pskills.strip())
        elif isinstance(raw_pskills, list):
            extra_pskill_dirs.extend(
                s.strip() for s in raw_pskills if isinstance(s, str) and s.strip()
            )
        for rel_sdir in ["skills"] + extra_pskill_dirs:
            p_skills_dir = pdir / rel_sdir
            try:
                p_skills_dir.resolve().relative_to(pdir.resolve())
            except (OSError, ValueError, RuntimeError):
                continue
            if p_skills_dir.exists() and p_skills_dir.is_dir():
                for sname, spkg_dir, smd in _iter_skills_in_root(p_skills_dir):
                    qname = f"{pname}:{sname}"
                    skill_to_plugin[qname] = pname
                    _register_skill_path(spkg_dir, qname, overwrite=True)
                    if smd.parent != spkg_dir:
                        _register_skill_path(smd.parent, qname, overwrite=True)
                    if qname not in skills:
                        skills[qname] = {"enabled": p_enabled}
                    else:
                        skills[qname]["enabled"] = bool(
                            skills[qname]["enabled"] or p_enabled
                        )

        # Discover plugin-bundled agents (agents/*.md and agents/*/agent.md)
        for aname, alabels in _iter_agent_records_from_dir(pdir / "agents"):
            agent_labels.setdefault(aname, set()).update(alabels)
            if aname not in agents or (p_enabled and not agents[aname].get("enabled")):
                agents[aname] = {"enabled": p_enabled}
                agent_to_plugin[aname] = pname

    for (pname, sname), enabled in plugin_mcp_by_key.items():
        plugin_mcp_entries.append((pname, sname, enabled))

    global_mcp_json = cfg_dir / "mcp_config.json"
    if global_mcp_json.exists() and global_mcp_json.is_file():
        try:
            mdata = _loads_jsonc(
                global_mcp_json.read_text(encoding="utf-8", errors="ignore")
            )
            if not isinstance(mdata, dict) or (
                "mcpServers" in mdata and not isinstance(mdata.get("mcpServers"), dict)
            ):
                inventory_incomplete = True
            else:
                for sname, scfg in (mdata.get("mcpServers") or {}).items():
                    enabled = (
                        not bool(scfg.get("disabled", False))
                        if isinstance(scfg, dict)
                        else True
                    )
                    global_mcp_entries[sname] = enabled
        except Exception:
            inventory_incomplete = True

    ws_mcp_entries = defaultdict(dict)
    for ws_root in ws_roots:
        ws_key = str(ws_root)
        mcp_search_roots = [ws_root]
        p_pair = ws_personal_map.get(ws_key)
        if p_pair is not None:
            mcp_search_roots.append(p_pair[0])
        for s_root in mcp_search_roots:
            for dot in WORKSPACE_DOT_DIRS:
                mcp_json = s_root / dot / "mcp_config.json"
                if mcp_json.exists() and mcp_json.is_file():
                    try:
                        mdata = _loads_jsonc(
                            mcp_json.read_text(encoding="utf-8", errors="ignore")
                        )
                        if not isinstance(mdata, dict) or (
                            "mcpServers" in mdata
                            and not isinstance(mdata.get("mcpServers"), dict)
                        ):
                            inventory_incomplete = True
                            continue
                        for sname, scfg in (mdata.get("mcpServers") or {}).items():
                            enabled = (
                                not bool(scfg.get("disabled", False))
                                if isinstance(scfg, dict)
                                else True
                            )
                            ws_mcp_entries[sname][ws_key] = enabled
                    except Exception:
                        inventory_incomplete = True

    mcp_name_counts = defaultdict(int)
    mcp_alias_counts = defaultdict(int)
    for pname, sname, _enabled in plugin_mcp_entries:
        mcp_name_counts[sname] += 1
        mcp_alias_counts[f"{pname}_{sname}"] += 1
    for sname in global_mcp_entries:
        mcp_name_counts[sname] += 1
    for sname, ws_map in ws_mcp_entries.items():
        mcp_name_counts[sname] += len(ws_map)

    ambiguous_mcp_names = set()
    for name in set(mcp_name_counts) | set(mcp_alias_counts):
        if mcp_name_counts[name] + mcp_alias_counts[name] > 1:
            ambiguous_mcp_names.add(name)

    for sname in sorted(set(global_mcp_entries) | set(ws_mcp_entries)):
        ws_map = ws_mcp_entries.get(sname, {})
        in_global = sname in global_mcp_entries
        states = []
        if in_global:
            states.append(bool(global_mcp_entries[sname]))
        states.extend(bool(v) for v in ws_map.values())
        entry = {"enabled": any(states)}
        if ws_map:
            entry["workspace_states"] = {
                ws_k: bool(ws_v) for ws_k, ws_v in sorted(ws_map.items())
            }
        if sname in ambiguous_mcp_names:
            entry["ambiguous"] = True
        mcp_servers[sname] = entry

    for pname, sname, enabled in plugin_mcp_entries:
        alias = f"{pname}_{sname}"
        plain_unambiguous = (
            mcp_name_counts[sname] == 1
            and mcp_alias_counts[sname] == 0
            and sname not in mcp_servers
        )
        alias_unambiguous = (
            mcp_alias_counts[alias] == 1
            and mcp_name_counts[alias] == 0
            and alias not in mcp_servers
        )
        if plain_unambiguous:
            canonical = sname
        elif alias_unambiguous:
            canonical = alias
        else:
            canonical = f"{pname}:{sname}"
            if canonical in mcp_servers:
                idx = 2
                while f"{canonical}#{idx}" in mcp_servers:
                    idx += 1
                canonical = f"{canonical}#{idx}"

        mcp_servers[canonical] = {"enabled": enabled}
        mcp_to_plugin[canonical] = pname
        if alias_unambiguous:
            mcp_to_plugin[alias] = pname
            mcp_alias_to_server[alias] = canonical

    # Precedence order (highest to lowest): CLI global/shared -> Workspace -> ~/.gemini/config -> ~/.agents/skills -> Builtin
    if gemini_root is not None:
        for cli_sroot in (
            gemini_root / "antigravity-cli" / "skills",
            gemini_root / "skills",
        ):
            for sname, spkg_dir, smd in _iter_skills_in_root(cli_sroot):
                skills.setdefault(sname, {"enabled": True})
                _register_skill_path(spkg_dir, sname)
                if smd.parent != spkg_dir:
                    _register_skill_path(smd.parent, sname)

    ws_agent_inventories = []
    for ws_root in ws_roots:
        ws_local_skills = []
        ws_skill_excludes = []
        ws_local_agents = set()
        ws_local_agent_labels = {}
        ws_local_excludes = []
        # Priority 1: Repository personal_customization_dir (.gemini/config.json), Priority 2: Workspace .agents/
        ws_scan_targets = []
        p_pair = ws_personal_map.get(str(ws_root))
        if p_pair is not None:
            ws_scan_targets.append((p_pair[0], p_pair[1], p_pair[1]))
        ws_scan_targets.append((ws_root, ws_root, None))
        for base_dir, manifest_fallback, personal_base_root in ws_scan_targets:
            for dot in WORKSPACE_DOT_DIRS:
                ws_sdir = base_dir / dot / "skills"
                for sname, spkg_dir, smd in _iter_skills_in_root(ws_sdir):
                    ws_local_skills.append((sname, spkg_dir, smd))
                ws_m_skills, ws_s_exc, ws_s_inc = _collect_json_manifest_dirs(
                    base_dir / dot / "skills.json",
                    fallback_root=manifest_fallback,
                    base_root=personal_base_root,
                    marker_relpaths=("SKILL.md",),
                    exact_match=True,
                    return_details=True,
                    home_dir=home_root,
                )
                inventory_incomplete = inventory_incomplete or ws_s_inc
                ws_skill_excludes.extend(
                    pat for pat in ws_s_exc if isinstance(pat, str) and pat.strip()
                )
                for manifest_skill_dir in ws_m_skills:
                    smd = _resolve_skill_md_in_dir(manifest_skill_dir)
                    if smd is not None:
                        ws_local_skills.append(
                            (manifest_skill_dir.name, manifest_skill_dir, smd)
                        )
                for aname, alabels in _iter_agent_records_from_dir(
                    base_dir / dot / "agents"
                ):
                    ws_local_agents.add(aname)
                    ws_local_agent_labels.setdefault(aname, set()).update(alabels)
                ws_arecs, ws_aexc, ws_ainc = _collect_agent_names_from_manifest(
                    base_dir / dot / "agents.json",
                    fallback_root=manifest_fallback,
                    base_root=personal_base_root,
                    return_details=True,
                    return_records=True,
                    home_dir=home_root,
                )
                ws_local_excludes.extend(ws_aexc)
                inventory_incomplete = inventory_incomplete or ws_ainc
                for aname, alabels in ws_arecs:
                    ws_local_agents.add(aname)
                    ws_local_agent_labels.setdefault(aname, set()).update(alabels)
                    ws_local_agent_labels[aname].update((aname, f"{aname}/agent.md"))
        for sname, spath, smd in ws_local_skills:
            if ws_skill_excludes and _match_manifest_dir_filter(
                spath, (sname,), ws_skill_excludes, exact_match=True
            ):
                continue
            skills.setdefault(sname, {"enabled": True})
            _register_skill_path(spath, sname)
            if smd.parent != spath:
                _register_skill_path(smd.parent, sname)
        if ws_local_excludes:
            ws_local_agents = {
                a
                for a in ws_local_agents
                if not _matches_agent_labels(
                    ws_local_agent_labels.get(a, (a, f"{a}/agent.md")),
                    ws_local_excludes,
                )
            }
        ws_agent_inventories.append(
            (ws_root, ws_local_agents, ws_local_excludes, ws_local_agent_labels)
        )

    cfg_m_skills, cfg_s_exc, cfg_s_inc = _collect_json_manifest_dirs(
        cfg_dir / "skills.json",
        fallback_root=cfg_dir,
        marker_relpaths=("SKILL.md",),
        exact_match=True,
        return_details=True,
        home_dir=home_root,
    )
    inventory_incomplete = inventory_incomplete or cfg_s_inc
    cfg_skill_excludes = [
        pat for pat in cfg_s_exc if isinstance(pat, str) and pat.strip()
    ]
    skills_dir = cfg_dir / "skills"
    for sname, spkg_dir, smd in _iter_skills_in_root(skills_dir):
        if cfg_skill_excludes and _match_manifest_dir_filter(
            spkg_dir, (sname,), cfg_skill_excludes, exact_match=True
        ):
            continue
        skills.setdefault(sname, {"enabled": True})
        _register_skill_path(spkg_dir, sname)
        if smd.parent != spkg_dir:
            _register_skill_path(smd.parent, sname)

    for manifest_skill_dir in cfg_m_skills:
        smd = _resolve_skill_md_in_dir(manifest_skill_dir)
        if smd is not None:
            sname = manifest_skill_dir.name
            if cfg_skill_excludes and _match_manifest_dir_filter(
                manifest_skill_dir, (sname,), cfg_skill_excludes, exact_match=True
            ):
                continue
            skills.setdefault(sname, {"enabled": True})
            _register_skill_path(manifest_skill_dir, sname)
            if smd.parent != manifest_skill_dir:
                _register_skill_path(smd.parent, sname)

    if home_root is not None:
        dot_agents_skills = home_root / ".agents" / "skills"
        for sname, spkg_dir, smd in _iter_skills_in_root(dot_agents_skills):
            skills.setdefault(sname, {"enabled": True})
            _register_skill_path(spkg_dir, sname)
            if smd.parent != spkg_dir:
                _register_skill_path(smd.parent, sname)

    # Builtin skills discovery (when antigravity_dir is provided or running non-mocked default config)
    ag_root = (
        Path(antigravity_dir)
        if antigravity_dir is not None
        else (locate_antigravity_dir() if config_dir is None else None)
    )
    if ag_root is not None:
        builtin_skills_dir = ag_root / "builtin" / "skills"
        for sname, _spkg_dir, _smd in _iter_skills_in_root(builtin_skills_dir):
            skills.setdefault(sname, {"enabled": True, "builtin": True})

    global_agents = set()
    for aname, alabels in _iter_agent_records_from_dir(cfg_dir / "agents"):
        global_agents.add(aname)
        agent_labels.setdefault(aname, set()).update(alabels)
    cfg_arecs, cfg_aexc, cfg_ainc = _collect_agent_names_from_manifest(
        cfg_dir / "agents.json",
        fallback_root=cfg_dir,
        return_details=True,
        return_records=True,
        home_dir=home_root,
    )
    inventory_incomplete = inventory_incomplete or cfg_ainc
    for aname, alabels in cfg_arecs:
        global_agents.add(aname)
        agent_labels.setdefault(aname, set()).update(alabels)
        agent_labels[aname].update((aname, f"{aname}/agent.md"))
    for aname in global_agents:
        if not agents.get(aname, {}).get("enabled") or len(ws_roots) <= 1:
            agent_to_plugin.pop(aname, None)
        agents[aname] = {"enabled": True}

    if cfg_aexc:
        for aname in list(agents.keys()):
            if _matches_agent_labels(
                agent_labels.get(aname, (aname, f"{aname}/agent.md")), cfg_aexc
            ):
                agents.pop(aname, None)
                agent_to_plugin.pop(aname, None)

    ws_agent_overrides = {}
    if ws_agent_inventories:
        # Apply each workspace's top-level exclude only to its own effective view of global/plugin agents,
        # preserving agents that remain active in another workspace.
        all_ws_excluded = [
            aname
            for aname in list(agents.keys())
            if all(
                _matches_agent_labels(
                    agent_labels.get(aname, (aname, f"{aname}/agent.md")), ws_exc
                )
                for _ws_root, _ws_ag, ws_exc, _ws_lbls in ws_agent_inventories
            )
        ]
        for aname in all_ws_excluded:
            agents.pop(aname, None)
            agent_to_plugin.pop(aname, None)
        for ws_root_item, ws_local_agents, _ws_exc, ws_lbls in ws_agent_inventories:
            effective_ws_agents = {
                a
                for a in ws_local_agents
                if not (
                    cfg_aexc
                    and _matches_agent_labels(
                        ws_lbls.get(a, (a, f"{a}/agent.md")), cfg_aexc
                    )
                )
            }
            if effective_ws_agents:
                try:
                    ws_key = str(ws_root_item.resolve())
                except OSError:
                    ws_key = str(ws_root_item)
                ws_agent_overrides[ws_key] = sorted(effective_ws_agents)
            for aname in effective_ws_agents:
                if not agents.get(aname, {}).get("enabled") or len(ws_roots) <= 1:
                    agent_to_plugin.pop(aname, None)
                agents[aname] = {"enabled": True}

    return {
        "plugins": plugins,
        "skills": skills,
        "mcp_servers": mcp_servers,
        "agents": agents,
        "mcp_to_plugin": mcp_to_plugin,
        "mcp_alias_to_server": mcp_alias_to_server,
        "ambiguous_mcp_names": sorted(ambiguous_mcp_names),
        "agent_to_plugin": agent_to_plugin,
        "ws_agent_overrides": ws_agent_overrides,
        "skill_to_plugin": skill_to_plugin,
        "plugin_dir_aliases": plugin_dir_aliases,
        "skill_paths": skill_paths,
        "cli_to_plugin": cli_to_plugin,
        "inventory_incomplete": inventory_incomplete,
    }


def aggregate_customization_usage(conv_list, installed=None):
    """Aggregate 4-channel customization usage across conversations with zero truncation."""
    inst = installed or {}
    mcp_to_plugin = dict(KNOWN_PLUGIN_MCP_PREFIXES)
    mcp_to_plugin.update(inst.get("mcp_to_plugin", {}))
    mcp_alias_to_server = dict(inst.get("mcp_alias_to_server", {}))
    ambiguous_mcp_names = set(inst.get("ambiguous_mcp_names", ()))
    agent_to_plugin = dict(inst.get("agent_to_plugin", {}))
    ws_agent_overrides = {
        str(k): set(v) for k, v in (inst.get("ws_agent_overrides") or {}).items()
    }
    skill_to_plugin = dict(inst.get("skill_to_plugin", {}))
    plugin_dir_aliases = dict(inst.get("plugin_dir_aliases", {}))

    categories = ("plugins", "skills", "mcp_servers", "agents")
    records = {}
    conv_sets = {}
    for cat in categories:
        records[cat] = {}
        conv_sets[cat] = defaultdict(set)
        for name, meta in (inst.get(cat) or {}).items():
            rec = {
                "enabled": bool(meta.get("enabled", True))
                if isinstance(meta, dict)
                else True,
                "total": 0,
                "skill_read": 0,
                "cli_or_script": 0,
                "mcp": 0,
                "agent": 0,
                "conversations": 0,
            }
            if isinstance(meta, dict) and meta.get("builtin"):
                rec["builtin"] = True
            records[cat][name] = rec

    def _bump(cat, name, channel, cid):
        if not name:
            return
        if name not in records[cat]:
            records[cat][name] = {
                "enabled": False,
                "total": 0,
                "skill_read": 0,
                "cli_or_script": 0,
                "mcp": 0,
                "agent": 0,
                "conversations": 0,
            }
        records[cat][name][channel] += 1
        records[cat][name]["total"] += 1
        conv_sets[cat][name].add(cid)

    def _resolve_mcp_server_name(sname):
        if sname in records["mcp_servers"]:
            return sname
        if sname in ambiguous_mcp_names:
            return sname
        alias_target = mcp_alias_to_server.get(sname)
        if alias_target and alias_target in records["mcp_servers"]:
            return alias_target
        if sname in mcp_to_plugin:
            plug = mcp_to_plugin[sname]
            prefix = f"{plug}_"
            if sname.startswith(prefix):
                rest = sname[len(prefix) :]
                if rest in records["mcp_servers"]:
                    return rest
        if "_" in sname:
            prefix, rest = sname.split("_", 1)
            if prefix in records["plugins"] and rest in records["mcp_servers"]:
                return rest
        return sname

    def _resolve_mcp_parent_plugin(sname):
        if sname in ambiguous_mcp_names:
            return None
        if sname in mcp_to_plugin:
            return mcp_to_plugin[sname]
        if "_" in sname:
            prefix, rest = sname.split("_", 1)
            if prefix in records["plugins"]:
                return prefix
            if rest in mcp_to_plugin:
                return mcp_to_plugin[rest]
        return None

    def _conv_ws_overrides(conv):
        if not ws_agent_overrides:
            return set()
        raw_paths = [conv.get("workspace_path") or "", conv.get("repo_path") or ""]
        matched = set()
        for raw_rp in raw_paths:
            if not raw_rp:
                continue
            if raw_rp in ws_agent_overrides:
                matched.update(ws_agent_overrides[raw_rp])
            try:
                p_obj = Path(raw_rp).resolve()
            except OSError:
                p_obj = Path(raw_rp)
            curr = p_obj
            while True:
                k = str(curr)
                if k in ws_agent_overrides:
                    matched.update(ws_agent_overrides[k])
                if _is_repo_root(curr) or curr.parent == curr:
                    break
                curr = curr.parent
        return matched

    for c in conv_list:
        cid = c.get("id", "")
        c_ws_overrides = _conv_ws_overrides(c)
        for ev_cat, ev_name, ev_chan in c.get("customization_events", []):
            if ev_cat == "mcp_servers":
                resolved_mcp = _resolve_mcp_server_name(ev_name)
                _bump(ev_cat, resolved_mcp, ev_chan, cid)
                parent_plug = _resolve_mcp_parent_plugin(
                    ev_name
                ) or _resolve_mcp_parent_plugin(resolved_mcp)
                if parent_plug:
                    _bump("plugins", parent_plug, "mcp", cid)
            else:
                norm_ev_name = ev_name
                if ev_cat == "plugins" and ev_name in plugin_dir_aliases:
                    norm_ev_name = plugin_dir_aliases[ev_name]
                elif ev_cat == "skills" and ":" in ev_name:
                    p_pfx, s_rest = ev_name.split(":", 1)
                    if p_pfx in plugin_dir_aliases:
                        norm_ev_name = f"{plugin_dir_aliases[p_pfx]}:{s_rest}"
                _bump(ev_cat, norm_ev_name, ev_chan, cid)
                if (
                    ev_cat == "agents"
                    and norm_ev_name in agent_to_plugin
                    and norm_ev_name not in c_ws_overrides
                ):
                    _bump("plugins", agent_to_plugin[norm_ev_name], "agent", cid)
                elif ev_cat == "skills":
                    if norm_ev_name in skill_to_plugin:
                        _bump("plugins", skill_to_plugin[norm_ev_name], ev_chan, cid)
                    elif ":" in norm_ev_name:
                        _bump("plugins", norm_ev_name.split(":", 1)[0], ev_chan, cid)

    out = {}
    for cat in categories:
        for name, entry in records[cat].items():
            entry["conversations"] = len(conv_sets[cat].get(name, set()))
        out[cat] = dict(
            sorted(
                records[cat].items(),
                key=lambda kv: (-kv[1]["total"], kv[0]),
            )
        )
    if inst.get("inventory_incomplete"):
        out["inventory_incomplete"] = True
    return out


def is_python_heredoc(cmd_str):
    return bool(HEREDOC_PYTHON_RE.search(cmd_str or ""))


def is_inline_script_command(cmd_str):
    if not cmd_str:
        return False
    stripped = HEREDOC_BODY_RE.sub("", cmd_str).lower()
    return any(p in stripped for p in INLINE_PREFIXES)


def determine_inline_failure_class(cmd_str, resp_content):
    resp_tail = (
        resp_content[-2000:] if len(resp_content) > 2000 else (resp_content or "")
    )
    resp_lines = [
        line.strip() for line in (resp_content or "").split("\n") if line.strip()
    ]
    last_line = resp_lines[-1] if resp_lines else ""

    if any(
        k in resp_tail
        for k in [
            "ModuleNotFoundError:",
            "No module named",
            "Cannot find module",
            "MODULE_NOT_FOUND",
            "ImportError:",
        ]
    ) or "which uv" in (cmd_str or ""):
        return "missing_dependency"
    elif any(
        k in resp_tail
        for k in [
            "SyntaxError:",
            "parse error",
            "unterminated string",
            "unmatched",
            "bad math expression",
            "bad pattern",
            "closing parenthesis",
            "unexpected character after line continuation",
            "EOF while scanning",
        ]
    ) or any(k in last_line for k in ["zsh:", "bash:"]):
        return "syntax_shell_parse"
    elif "AssertionError:" in resp_tail:
        return "assertion_or_logic"
    elif (
        any(
            k in resp_tail
            for k in [
                "KeyError:",
                "AttributeError:",
                "IndexError:",
                "FileNotFoundError:",
                "ValueError:",
                "TypeError:",
                "NameError:",
                "ZeroDivisionError:",
                "CalledProcessError",
                "PatsyError",
                "Exception:",
            ]
        )
        or "CalledProcessError" in last_line
    ):
        return "runtime_exception"
    else:
        return "other_failure"


def classify_failure(cmd, response_snippet, exit_code, inline_failure_class=None):
    snip = (response_snippet or "").lower()
    cmd_lower = (cmd or "").lower()

    if any(k in cmd_lower for k in ["pytest", "vitest", "playwright"]) and any(
        k in snip for k in ["failed:", "assertionerror", "test session starts", "fail"]
    ):
        return "Test Assertion / TDD Failure"
    if is_inline_script_command(cmd):
        if inline_failure_class is None:
            inline_failure_class = determine_inline_failure_class(
                cmd, response_snippet or ""
            )
        if inline_failure_class == "missing_dependency":
            return "Missing Python Dependency / Path"
        elif inline_failure_class == "syntax_shell_parse":
            return "Inline Script Quoting Collapse"
        elif inline_failure_class == "assertion_or_logic":
            return "Test Assertion / TDD Failure"
        elif inline_failure_class == "runtime_exception":
            return f"Runtime Execution Failure (Exit Code {exit_code})"
        else:
            return "Inline Script Quoting Collapse"
    if "charmap" in snip or "unicodeencodeerror" in snip:
        return "Console Encoding Trap (Non-UTF8 Stream)"
    if any(
        k in snip
        for k in [
            "parsererror",
            "syntaxerror near unexpected token",
            "unterminated quoted string",
            "syntaxerror: unterminated",
            "syntaxerror: '(' was never closed",
        ]
    ):
        return "Shell Parser / Quoting Error"
    if any(
        k in snip
        for k in [
            "command not found",
            "is not recognized as",
            "commandnotfoundexception",
            "the term",
        ]
    ):
        return "Missing Host Binary / Tool"
    if any(
        k in snip
        for k in [
            "err_module_not_found",
            "cannot find module",
            "eresolve unable to resolve dependency tree",
            "err_pnpm_outdated_lockfile",
            "npm err!",
        ]
    ):
        return "JavaScript / Node Module or Lockfile Error"
    if any(
        k in snip for k in ["error ts", "tsc : error", "ts2304", "ts2307", "ts2322"]
    ):
        return "TypeScript Compilation / Type Check Failure"
    if (
        ("cannot open" in snip and "for writing" in snip)
        or "being used by another process" in snip
        or "text file busy" in snip
        or "error cs2012" in snip
    ):
        return "Process File Lock Collision"
    if "eaddrinuse" in snip or "address already in use" in snip:
        return "Port / Network Socket Collision"
    if "permission denied" in snip or "eacces" in snip:
        return "Filesystem / Permission Denied"
    if "no module named" in snip or "importerror" in snip:
        return "Missing Python Dependency / Path"
    if any(k in snip for k in ["cargo build", "cargo check"]) and (
        "error[e" in snip or "failed to compile" in snip
    ):
        return "Rust Cargo Compilation Failure"
    if ("go build" in cmd_lower or "go test" in cmd_lower) and (
        "no required module provides package" in snip or "undefined:" in snip
    ):
        return "Go Module / Build Failure"
    if "fatal: " in snip or "pathspec" in snip or "forbidden_do_not_push" in snip:
        return "Git Remote / Branch Safety Error"
    return f"Runtime Execution Failure (Exit Code {exit_code})"


def parse_conversations(
    brain_dirs,
    candidate_repos,
    max_conversations=None,
    since_dt=None,
    until_dt=None,
    target_repo=None,
    exclude_repo=None,
    exclude_convs=None,
    auto_exclude_audit=True,
    compare_mode=False,
    include_convs=None,
    baseline_since_dt=None,
    include_subagents=False,
    cli_to_plugin=None,
    mcp_server_names=None,
    skill_paths=None,
):
    effective_cli_to_plugin = {}
    for pname, clis in KNOWN_PLUGIN_CLIS.items():
        for cli in clis:
            effective_cli_to_plugin[cli.lower()] = pname
    if cli_to_plugin:
        for cli, pname in cli_to_plugin.items():
            effective_cli_to_plugin[cli.lower()] = pname

    sorted_skill_paths = (
        sorted(
            (
                (_normalize_skill_path(k), v)
                for k, v in skill_paths.items()
                if isinstance(k, str) and k and isinstance(v, str) and v
            ),
            key=lambda kv: len(kv[0]),
            reverse=True,
        )
        if skill_paths
        else ()
    )

    effective_mcp_servers = set(KNOWN_PLUGIN_MCP_PREFIXES.keys())
    if mcp_server_names:
        for sname in mcp_server_names:
            if isinstance(sname, str) and sname:
                effective_mcp_servers.add(sname)
    sorted_mcp_servers = sorted(effective_mcp_servers, key=len, reverse=True)

    sorted_repo_norms = sorted(
        list(candidate_repos.keys()), key=lambda x: len(x), reverse=True
    )
    conversations = []
    seen_conv_ids = set()
    conv_candidates = []

    if isinstance(brain_dirs, Path):
        brain_dirs = [brain_dirs]

    exclude_conv_set = set(exclude_convs) if exclude_convs else set()
    include_conv_set = set(include_convs) if include_convs else set()
    prior_model_events = {}

    for brain_dir in brain_dirs:
        if not brain_dir or not brain_dir.exists():
            continue

        for item in brain_dir.iterdir():
            if (
                not item.is_dir()
                or item.name == "tempmediaStorage"
                or item.name in seen_conv_ids
                or item.name in exclude_conv_set
            ):
                continue

            tpath_full = item / ".system_generated" / "logs" / "transcript_full.jsonl"
            tpath_compact = item / ".system_generated" / "logs" / "transcript.jsonl"
            tpath = tpath_full if tpath_full.exists() else tpath_compact
            if not tpath.exists():
                continue

            seen_conv_ids.add(item.name)

            # Determine true conversation start time and prompt preview from user prompt
            start_dt = None
            first_step_text = ""
            is_audit_session = False
            head_models = []
            try:
                with open(tpath, "r", encoding="utf-8", errors="ignore") as f:
                    for line_idx, line in enumerate(f):
                        if not auto_exclude_audit and line_idx > 25:
                            break
                        line_str = line.strip()
                        if not line_str:
                            continue
                        d0 = json.loads(line_str)
                        if not start_dt:
                            c_str = d0.get("created_at")
                            if c_str:
                                start_dt = (
                                    datetime.fromisoformat(c_str.replace("Z", "+00:00"))
                                    .astimezone()
                                    .replace(tzinfo=None)
                                )
                        st = d0.get("type", "")
                        source = d0.get("source", "")
                        c_text = d0.get("content", "") or ""
                        if isinstance(c_text, str) and "Model Selection" in c_text:
                            for m_match in MODEL_CHANGE_RE.findall(c_text):
                                m_clean = m_match.strip()
                                if m_clean:
                                    s_dt = None
                                    c_str = d0.get("created_at")
                                    if c_str:
                                        try:
                                            s_dt = (
                                                datetime.fromisoformat(
                                                    c_str.replace("Z", "+00:00")
                                                )
                                                .astimezone()
                                                .replace(tzinfo=None)
                                            )
                                        except Exception:
                                            pass
                                    head_models.append((s_dt, m_clean))

                        if (
                            st == "USER_INPUT" or source == "USER_EXPLICIT"
                        ) and not first_step_text:
                            first_step_text = c_text if isinstance(c_text, str) else ""

                        if auto_exclude_audit and not is_audit_session:
                            # 1. Action evidence from user skill or audit request invocation
                            if (
                                st == "USER_INPUT" or source == "USER_EXPLICIT"
                            ) and isinstance(c_text, str):
                                c_low = c_text.lower()
                                if (
                                    "/improve-agent-efficiency" in c_low
                                    or '<skill>the user requested you read and use the "improve-agent-efficiency"'
                                    in c_low
                                    or "antigravity token usage analysis" in c_low
                                ):
                                    is_audit_session = True
                                    break

                            # 2. Action evidence from executed audit commands
                            for tc in d0.get("tool_calls", []) or []:
                                if tc.get("name") == "run_command":
                                    tc_args = (
                                        tc.get("args") or tc.get("arguments") or {}
                                    )
                                    if not isinstance(tc_args, dict):
                                        continue
                                    cmd = (tc_args.get("CommandLine") or "").lower()
                                    if any(
                                        s in cmd
                                        for s in [
                                            "audit_trajectories.py",
                                            "probe_environment.py",
                                            "analyze_token_landmarks.py",
                                            "bootstrap_landmarks.py",
                                            "detect_eras_and_landmarks.py",
                                        ]
                                    ):
                                        is_audit_session = True
                                        break
                            if is_audit_session:
                                break
            except Exception:
                pass

            if not start_dt:
                try:
                    start_dt = datetime.fromtimestamp(os.path.getmtime(tpath))
                except Exception:
                    continue

            if head_models:
                prior_model_events[item.name] = [
                    (s_dt or start_dt, m_name) for s_dt, m_name in head_models
                ]

            # Auto-exclude audit sessions identified strictly by action evidence
            if (
                auto_exclude_audit
                and is_audit_session
                and item.name not in include_conv_set
            ):
                continue

            if until_dt and start_dt > until_dt:
                continue

            # When comparing, we keep both cohorts (target >= since_dt and baseline < since_dt)
            if since_dt and not compare_mode and start_dt < since_dt:
                continue
            if (
                compare_mode
                and since_dt
                and baseline_since_dt
                and start_dt < since_dt
                and start_dt < baseline_since_dt
            ):
                continue

            if include_conv_set and item.name not in include_conv_set:
                continue

            conv_candidates.append((start_dt.timestamp(), item, tpath, start_dt))

    conv_candidates.sort(key=lambda x: x[0], reverse=True)
    total_candidates = len(conv_candidates)
    target_count = 0
    baseline_count = 0
    primary_count = 0
    headless_in_primary = bool(include_subagents or include_conv_set)
    stop_when_quota_full = bool(include_conv_set)

    for mtime, item, tpath, conv_dt in conv_candidates:
        primary_quota_full = False
        if max_conversations and max_conversations > 0:
            if compare_mode and since_dt:
                if (
                    target_count >= max_conversations
                    and baseline_count >= max_conversations
                ):
                    if stop_when_quota_full:
                        break
                    primary_quota_full = True
                elif conv_dt >= since_dt and target_count >= max_conversations:
                    if stop_when_quota_full:
                        continue
                    primary_quota_full = True
                elif conv_dt < since_dt and baseline_count >= max_conversations:
                    if stop_when_quota_full:
                        continue
                    primary_quota_full = True
            else:
                if primary_count >= max_conversations:
                    if stop_when_quota_full:
                        break
                    primary_quota_full = True
        first_prompt = ""
        user_prompts = []
        active_ws = ""
        touched_paths = set()
        action_trace = []
        user_turn_indices = []

        total_prompt_chars = 0
        total_resp_chars = 0
        total_thinking_chars = 0
        total_tool_output_chars = 0
        total_system_chars = 0
        planner_prose_chars = 0
        planner_tool_args_chars = 0
        tool_args_chars_by_tool = Counter()
        tool_call_counts = Counter()
        run_cmd_output_chars = 0
        file_views_count = 0
        file_views_unbounded = 0
        file_views_bounded = 0
        file_views_unbounded_chars = 0
        file_views_bounded_chars = 0
        file_lines_read_gross = defaultdict(list)
        file_lines_read_epoch = defaultdict(list)
        epoch_total_lines = 0
        epoch_unique_lines = 0
        write_to_file_modes = Counter()
        surgical_edits_count = 0
        skills_notice_count = 0
        skills_notice_chars = 0
        user_turns_count = 0
        api_input_tokens = 0
        api_cache_creation_tokens = 0
        api_cache_read_tokens = 0
        api_output_tokens = 0
        has_api_tokens = False
        ephemeral_by_cat = Counter()
        model_changes = []
        model_events = []
        seen_models_in_conv = []
        model_switches_count = 0
        compactions_count = 0
        persistent_hook_sys_msg_count = 0
        persistent_hook_sys_msg_chars = 0
        hook_denials_by_guard = Counter()
        hook_overwrites_by_tool = Counter()
        customization_events = []
        status_polls_count = 0
        consecutive_poll_loops = 0
        last_action_was_status_poll = False
        daemon_cmd_calls = 0
        notif_timeout_cmd_calls = 0
        bg_without_timeout_cmd_calls = 0
        subagent_invocations = 0
        subagents_by_model = Counter()
        subagents_by_workspace = Counter()
        subagents_by_type = Counter()
        workflow_runs = 0
        swarm_calls = 0

        try:
            with open(tpath, "r", encoding="utf-8", errors="ignore") as f:
                steps = [json.loads(line) for line in f if line.strip()]
        except Exception:
            continue

        if primary_quota_full and not stop_when_quota_full:
            if any(
                s.get("type", "") == "USER_INPUT"
                or s.get("source", "") == "USER_EXPLICIT"
                for s in steps
            ):
                continue

        for i, step in enumerate(steps):
            st = step.get("type", "")
            source = step.get("source", "")
            content = step.get("content", "") or ""
            thinking = step.get("thinking", "") or ""

            if any(
                step.get(k) is not None
                for k in (
                    "input_tokens",
                    "cache_read_tokens",
                    "cache_creation_input_tokens",
                    "output_tokens",
                )
            ):
                has_api_tokens = True
                api_input_tokens += step.get("input_tokens") or 0
                api_cache_creation_tokens += (
                    step.get("cache_creation_input_tokens") or 0
                )
                api_cache_read_tokens += step.get("cache_read_tokens") or 0
                api_output_tokens += step.get("output_tokens") or 0

            if (
                st in ("USER_INPUT", "SYSTEM_MESSAGE", "EPHEMERAL_MESSAGE")
                or source in ("USER_EXPLICIT", "SYSTEM", "SYSTEM_SDK")
            ) and "<USER_SETTINGS_CHANGE>" in content:
                non_request_content = USER_REQUEST_BLOCK_RE.sub("", content)
                for settings_block in USER_SETTINGS_CHANGE_RE.findall(
                    non_request_content
                ):
                    for from_m, to_m in MODEL_SWITCH_RE.findall(settings_block):
                        from_clean = from_m.strip()
                        to_clean = to_m.strip()
                        if not to_clean:
                            continue
                        if (
                            from_clean.lower() != "none" and from_clean != to_clean
                        ) or (
                            seen_models_in_conv and to_clean != seen_models_in_conv[-1]
                        ):
                            model_switches_count += 1
                        seen_models_in_conv.append(to_clean)

            if st == "USER_INPUT" or source == "USER_EXPLICIT":
                last_action_was_status_poll = False
                user_turns_count += 1
                user_turn_indices.append(i)
                total_prompt_chars += len(content)
                for m_match in MODEL_CHANGE_RE.findall(content):
                    m_name = m_match.strip()
                    if m_name:
                        s_dt = None
                        c_str = step.get("created_at")
                        if c_str:
                            try:
                                s_dt = (
                                    datetime.fromisoformat(c_str.replace("Z", "+00:00"))
                                    .astimezone()
                                    .replace(tzinfo=None)
                                )
                            except Exception:
                                pass
                        model_events.append((s_dt or conv_dt, m_name))
                        model_changes.append(m_name)
                p_clean = content.strip().replace("\r", " ").replace("\n", " ")
                if "<USER_REQUEST>" in p_clean:
                    start = p_clean.find("<USER_REQUEST>") + len("<USER_REQUEST>")
                    end = p_clean.find("</USER_REQUEST>")
                    p_clean = (
                        p_clean[start:end].strip()
                        if end != -1
                        else p_clean[start:].strip()
                    )
                if not first_prompt:
                    first_prompt = p_clean[:200]
                user_prompts.append(p_clean[:120])
            elif st == "PLANNER_RESPONSE":
                planner_prose_chars += len(content)
                total_resp_chars += len(content)
                total_thinking_chars += len(thinking)
                tcs_step = step.get("tool_calls", [])
                for tc_item in tcs_step:
                    tname_item = tc_item.get("name") or "other"
                    tool_call_counts[tname_item] += 1
                    targs = tc_item.get("args") or tc_item.get("arguments") or {}
                    targs_str = (
                        json.dumps(targs, ensure_ascii=False)
                        if isinstance(targs, dict)
                        else str(targs)
                    )
                    planner_tool_args_chars += len(targs_str)
                    tool_args_chars_by_tool[tname_item] += len(targs_str)
            elif st in [
                "EPHEMERAL_MESSAGE",
                "SYSTEM_MESSAGE",
                "CHECKPOINT",
                "CONVERSATION_HISTORY",
            ] or source in ["SYSTEM_SDK", "SYSTEM"]:
                total_system_chars += len(content)
                if "# Resuming from a compaction" in content:
                    compactions_count += 1
                if (
                    st == "SYSTEM_MESSAGE"
                    or (
                        source in ("SYSTEM_SDK", "SYSTEM")
                        and "<SYSTEM_MESSAGE>" in content
                    )
                ) and any(m in content.lower() for m in PERSISTENT_SYS_MSG_MARKERS):
                    persistent_hook_sys_msg_count += 1
                    persistent_hook_sys_msg_chars += len(content)
                if "ACTIVE SKILLS LOADED" in content or "ZERO-SLASH MANDATE" in content:
                    ephemeral_by_cat["skills_notice"] += len(content)
                    skills_notice_count += 1
                    skills_notice_chars += len(content)
                elif "MCP MEMORY RECALL" in content or "MEMORY:" in content:
                    ephemeral_by_cat["memory_recall"] += len(content)
                elif "SYSTEM_MESSAGE" in content:
                    ephemeral_by_cat["system_message"] += len(content)
                else:
                    ephemeral_by_cat["other_ephemeral"] += len(content)
            else:
                total_tool_output_chars += len(content)

            if "<user_information>" in content:
                in_active_ws_block = False
                fallback_cwd = ""
                for line in content.split("\n"):
                    s_line = line.strip()
                    low_line = s_line.lower()
                    ws_marker = "active workspace is"
                    ws_idx = low_line.find(ws_marker)
                    if ws_idx != -1:
                        cand = s_line[ws_idx + len(ws_marker) :].strip().rstrip(".")
                        if cand and not active_ws:
                            active_ws = norm_path(cand)
                    elif low_line.startswith("active workspaces:"):
                        in_active_ws_block = True
                    elif in_active_ws_block and s_line.startswith("- "):
                        cand = s_line[2:].strip()
                        if cand and not active_ws:
                            active_ws = norm_path(cand)
                    elif low_line.startswith("command working directory:"):
                        in_active_ws_block = False
                        cand = s_line.split(":", 1)[-1].strip()
                        if cand and not fallback_cwd:
                            fallback_cwd = norm_path(cand)
                    elif in_active_ws_block:
                        in_active_ws_block = False

                if not active_ws and fallback_cwd:
                    active_ws = fallback_cwd

                if active_ws:
                    git_root = find_git_root(active_ws)
                    if git_root:
                        gn = norm_path(git_root)
                        if gn not in candidate_repos:
                            candidate_repos[gn] = git_root
                            sorted_repo_norms = sorted(
                                list(candidate_repos.keys()),
                                key=lambda x: len(x),
                                reverse=True,
                            )

            tc_list = step.get("tool_calls", [])
            # Collect subsequent non-ephemeral tool result steps up to next planner/user boundary
            tool_result_steps = []
            if tc_list:
                for j in range(i + 1, len(steps)):
                    sj = steps[j]
                    st_j = sj.get("type", "")
                    src_j = sj.get("source", "")
                    if (
                        st_j in ["PLANNER_RESPONSE", "USER_INPUT"]
                        or src_j == "USER_EXPLICIT"
                    ):
                        break
                    if st_j in [
                        "EPHEMERAL_MESSAGE",
                        "SYSTEM_MESSAGE",
                        "CHECKPOINT",
                        "CONVERSATION_HISTORY",
                    ] or src_j in ["SYSTEM_SDK", "SYSTEM"]:
                        continue
                    tool_result_steps.append(sj)

            used_cmd_step_ids = set()
            counted_denial_step_ids = set()
            counted_overwrite_step_ids = set()
            for tc_idx, tc in enumerate(tc_list):
                tname = tc.get("name")
                args = tc.get("args") or tc.get("arguments") or {}
                if not isinstance(args, dict):
                    continue

                is_status_poll_call = (
                    tname == "manage_task"
                    and str(args.get("Action") or args.get("action") or "")
                    .strip()
                    .lower()
                    == "status"
                ) or tname == "command_status"
                if is_status_poll_call:
                    status_polls_count += 1
                    if last_action_was_status_poll:
                        consecutive_poll_loops += 1
                    last_action_was_status_poll = True
                else:
                    last_action_was_status_poll = False

                for k in ["Cwd", "TargetFile", "AbsolutePath", "Path"]:
                    v = args.get(k)
                    if v and isinstance(v, str):
                        np = norm_path(v)
                        if np:
                            touched_paths.add(np)
                            git_root = find_git_root(v)
                            if git_root:
                                gn = norm_path(git_root)
                                if gn not in candidate_repos:
                                    candidate_repos[gn] = git_root
                                    sorted_repo_norms = sorted(
                                        list(candidate_repos.keys()),
                                        key=lambda x: len(x),
                                        reverse=True,
                                    )

                if tname in FILE_MODIFY_TOOLS:
                    tc_call_id = tc.get("id") or tc.get("tool_call_id")
                    other_call_ids = {
                        other_id
                        for other_idx, other_tc in enumerate(tc_list)
                        if other_idx != tc_idx
                        for other_id in (
                            other_tc.get("id") or other_tc.get("tool_call_id"),
                        )
                        if other_id is not None
                    }
                    matched_edit_idx = None
                    if tc_call_id is not None:
                        for r_idx, r_step in enumerate(tool_result_steps):
                            r_call_id = r_step.get("tool_call_id") or r_step.get("id")
                            if r_call_id == tc_call_id:
                                matched_edit_idx = r_idx
                                break
                    if matched_edit_idx is None and tc_idx < len(tool_result_steps):
                        pos_step = tool_result_steps[tc_idx]
                        pos_call_id = pos_step.get("tool_call_id") or pos_step.get("id")
                        if not (
                            pos_call_id is not None
                            and (
                                (tc_call_id is not None and pos_call_id != tc_call_id)
                                or pos_call_id in other_call_ids
                            )
                        ):
                            matched_edit_idx = tc_idx
                    if matched_edit_idx is not None:
                        edit_denial_g = extract_hook_denial_guard(
                            tool_result_steps[matched_edit_idx]
                        )
                        if edit_denial_g is not None:
                            if matched_edit_idx not in counted_denial_step_ids:
                                counted_denial_step_ids.add(matched_edit_idx)
                                hook_denials_by_guard[edit_denial_g] += 1
                            continue
                    target_f = clean_str(
                        args.get("Path")
                        or args.get("TargetFile")
                        or args.get("AbsolutePath")
                    )
                    target_key = norm_path(target_f) or target_f
                    if tname in WRITE_TOOLS:
                        if args.get("Overwrite") is True:
                            write_to_file_modes["overwrite"] += 1
                        elif args.get("Append") is True:
                            write_to_file_modes["append"] += 1
                        else:
                            write_to_file_modes["create"] += 1
                    elif tname in EDIT_TOOLS:
                        surgical_edits_count += 1

                    # Flush and reset unmodified epoch for this file
                    if target_key and target_key in file_lines_read_epoch:
                        for s_int, e_int in file_lines_read_epoch[target_key]:
                            epoch_total_lines += max(0, e_int - s_int + 1)
                        ep_uniq = set()
                        for s_int, e_int in file_lines_read_epoch[target_key]:
                            for ln in range(s_int, e_int + 1):
                                ep_uniq.add(ln)
                        epoch_unique_lines += len(ep_uniq)
                        file_lines_read_epoch[target_key] = []

                    action_trace.append(
                        {
                            "step_index": i,
                            "tool": tname,
                            "target_file": target_f,
                            "is_command": False,
                        }
                    )

                elif tname in READ_TOOLS:
                    s_line = args.get("StartLine")
                    e_line = args.get("EndLine")
                    byte_offset = args.get("ByteOffset")
                    matched_read_idx, matched_read_step = _match_tool_result(
                        tc, tc_idx, tc_list, tool_result_steps
                    )

                    if matched_read_step is not None:
                        read_denial_g = extract_hook_denial_guard(matched_read_step)
                        if read_denial_g is not None:
                            if (
                                matched_read_idx is not None
                                and matched_read_idx not in counted_denial_step_ids
                            ):
                                counted_denial_step_ids.add(matched_read_idx)
                                hook_denials_by_guard[read_denial_g] += 1
                            continue

                    ow_notice = (
                        extract_hook_overwrite_notice(matched_read_step)
                        if matched_read_step is not None
                        else None
                    )
                    if (
                        ow_notice is not None
                        and matched_read_idx is not None
                        and matched_read_idx not in counted_overwrite_step_ids
                    ):
                        counted_overwrite_step_ids.add(matched_read_idx)
                        hook_overwrites_by_tool[tname] += 1

                    ow_bounds_read = bool(
                        ow_notice
                        and any(
                            k in ow_notice.lower()
                            for k in ("startline", "endline", "byteoffset")
                        )
                    )
                    is_bounded = (
                        (s_line is not None and e_line is not None)
                        or (byte_offset is not None)
                        or ow_bounds_read
                    )
                    file_views_count += 1
                    v_len = (
                        len(matched_read_step.get("content", "") or "")
                        if matched_read_step is not None
                        else 0
                    )
                    t_file = clean_str(
                        args.get("Path")
                        or args.get("AbsolutePath")
                        or args.get("TargetFile")
                    )
                    t_file_posix = t_file.replace("\\", "/")
                    matched_disc_skill = (
                        _match_discovered_skill_path(t_file_posix, sorted_skill_paths)
                        if t_file_posix.lower().endswith("/skill.md")
                        else None
                    )
                    if matched_disc_skill:
                        customization_events.append(
                            ("skills", matched_disc_skill, "skill_read")
                        )
                    else:
                        m_pbskill = PLUGIN_BUNDLED_SKILL_READ_RE.search(t_file_posix)
                        if m_pbskill:
                            customization_events.append(
                                (
                                    "skills",
                                    f"{m_pbskill.group(1)}:{m_pbskill.group(2)}",
                                    "skill_read",
                                )
                            )
                        else:
                            m_pskill = PLUGIN_SKILL_READ_RE.search(t_file_posix)
                            if m_pskill:
                                customization_events.append(
                                    ("plugins", m_pskill.group(1), "skill_read")
                                )
                            else:
                                m_sskill = STANDALONE_SKILL_READ_RE.search(t_file_posix)
                                if m_sskill:
                                    customization_events.append(
                                        ("skills", m_sskill.group(1), "skill_read")
                                    )

                    if is_bounded:
                        file_views_bounded += 1
                        file_views_bounded_chars += v_len
                        t_key = norm_path(t_file) or t_file
                        if s_line is not None and e_line is not None:
                            try:
                                s_int = int(s_line)
                                e_int = int(e_line)
                                file_lines_read_gross[t_key].append((s_int, e_int))
                                file_lines_read_epoch[t_key].append((s_int, e_int))
                            except Exception:
                                pass
                    else:
                        file_views_unbounded += 1
                        file_views_unbounded_chars += v_len

                elif tname in MCP_ATTRIBUTION_TOOLS:
                    m_res_idx, m_res_step = _match_tool_result(
                        tc, tc_idx, tc_list, tool_result_steps
                    )
                    if m_res_step is not None:
                        denial_g = extract_hook_denial_guard(m_res_step)
                        if denial_g is not None:
                            if (
                                m_res_idx is not None
                                and m_res_idx not in counted_denial_step_ids
                            ):
                                counted_denial_step_ids.add(m_res_idx)
                                hook_denials_by_guard[denial_g] += 1
                            continue
                    sname = clean_str(
                        args.get("ServerName")
                        or args.get("server_name")
                        or args.get("server")
                    )
                    if sname:
                        customization_events.append(("mcp_servers", sname, "mcp"))

                elif isinstance(tname, str) and tname.startswith("mcp_"):
                    m_res_idx, m_res_step = _match_tool_result(
                        tc, tc_idx, tc_list, tool_result_steps
                    )
                    if m_res_step is not None:
                        denial_g = extract_hook_denial_guard(m_res_step)
                        if denial_g is not None:
                            if (
                                m_res_idx is not None
                                and m_res_idx not in counted_denial_step_ids
                            ):
                                counted_denial_step_ids.add(m_res_idx)
                                hook_denials_by_guard[denial_g] += 1
                            continue
                    rem = tname[4:]
                    for sname in sorted_mcp_servers:
                        if rem.startswith(sname + "_") and len(rem) > len(sname) + 1:
                            customization_events.append(("mcp_servers", sname, "mcp"))
                            break

                elif tname == "invoke_subagent":
                    m_res_idx, m_res_step = _match_tool_result(
                        tc, tc_idx, tc_list, tool_result_steps
                    )
                    if m_res_step is not None:
                        denial_g = extract_hook_denial_guard(m_res_step)
                        if denial_g is not None:
                            if (
                                m_res_idx is not None
                                and m_res_idx not in counted_denial_step_ids
                            ):
                                counted_denial_step_ids.add(m_res_idx)
                                hook_denials_by_guard[denial_g] += 1
                            continue
                    subagent_invocations += 1
                    aname = clean_str(
                        args.get("TypeName")
                        or args.get("type_name")
                        or args.get("subagent_type")
                    )
                    m_tier = (
                        clean_str(args.get("Model") or args.get("model")) or "inherit"
                    )
                    ws_mode = (
                        clean_str(args.get("Workspace") or args.get("workspace"))
                        or "inherit"
                    )
                    subagents_by_model[m_tier] += 1
                    subagents_by_workspace[ws_mode] += 1
                    if aname:
                        subagents_by_type[aname] += 1
                        customization_events.append(("agents", aname, "agent"))

                elif tname == "run_workflow":
                    m_res_idx, m_res_step = _match_tool_result(
                        tc, tc_idx, tc_list, tool_result_steps
                    )
                    if m_res_step is not None:
                        denial_g = extract_hook_denial_guard(m_res_step)
                        if denial_g is not None:
                            if (
                                m_res_idx is not None
                                and m_res_idx not in counted_denial_step_ids
                            ):
                                counted_denial_step_ids.add(m_res_idx)
                                hook_denials_by_guard[denial_g] += 1
                            continue
                    workflow_runs += 1

                elif tname == "swarm":
                    m_res_idx, m_res_step = _match_tool_result(
                        tc, tc_idx, tc_list, tool_result_steps
                    )
                    if m_res_step is not None:
                        denial_g = extract_hook_denial_guard(m_res_step)
                        if denial_g is not None:
                            if (
                                m_res_idx is not None
                                and m_res_idx not in counted_denial_step_ids
                            ):
                                counted_denial_step_ids.add(m_res_idx)
                                hook_denials_by_guard[denial_g] += 1
                            continue
                    swarm_calls += 1

                elif tname == "run_command":
                    exit_code = None
                    resp_content = ""
                    matched_denial_guard = None
                    tc_call_id = tc.get("id") or tc.get("tool_call_id")
                    other_call_ids = {
                        other_id
                        for other_idx, other_tc in enumerate(tc_list)
                        if other_idx != tc_idx
                        for other_id in (
                            other_tc.get("id") or other_tc.get("tool_call_id"),
                        )
                        if other_id is not None
                    }

                    def _belongs_to_other_call(r_call_id):
                        if r_call_id is None:
                            return False
                        if tc_call_id is not None and r_call_id != tc_call_id:
                            return True
                        return r_call_id in other_call_ids

                    # Prefer matching tool_call_id first, then positional tool_result_steps[tc_idx]
                    # (only when IDs do not conflict or belong to another call in the batch),
                    # then fallback scan for command-output results only.
                    candidate_steps = []
                    if tc_call_id is not None:
                        for r_idx, r_step in enumerate(tool_result_steps):
                            r_call_id = r_step.get("tool_call_id") or r_step.get("id")
                            if r_call_id == tc_call_id:
                                candidate_steps.append((r_idx, r_step, True, True))
                    if tc_idx < len(tool_result_steps) and not any(
                        idx == tc_idx for idx, _, _, _ in candidate_steps
                    ):
                        pos_step = tool_result_steps[tc_idx]
                        pos_call_id = pos_step.get("tool_call_id") or pos_step.get("id")
                        if not _belongs_to_other_call(pos_call_id):
                            candidate_steps.append((tc_idx, pos_step, True, False))
                    for r_idx, r_step in enumerate(tool_result_steps):
                        if any(idx == r_idx for idx, _, _, _ in candidate_steps):
                            continue
                        r_call_id = r_step.get("tool_call_id") or r_step.get("id")
                        if _belongs_to_other_call(r_call_id):
                            continue
                        candidate_steps.append((r_idx, r_step, False, False))

                    for r_idx, r_step, is_direct_match, is_id_match in candidate_steps:
                        if r_idx in used_cmd_step_ids:
                            continue
                        m_content = r_step.get("content", "") or ""
                        denial_g = (
                            extract_hook_denial_guard(r_step)
                            if is_direct_match
                            else None
                        )
                        if (
                            is_id_match
                            or "exited with code" in m_content
                            or "finished with result:" in m_content
                            or denial_g is not None
                        ):
                            used_cmd_step_ids.add(r_idx)
                            resp_content = m_content
                            if denial_g is not None:
                                matched_denial_guard = denial_g
                                if r_idx not in counted_denial_step_ids:
                                    counted_denial_step_ids.add(r_idx)
                                    hook_denials_by_guard[denial_g] += 1
                            else:
                                m = re.search(r"exited with code (-?\d+)", m_content)
                                if m:
                                    exit_code = int(m.group(1))
                            break

                    raw_cmd = args.get("CommandLine")
                    raw_cmd_str = raw_cmd.strip() if isinstance(raw_cmd, str) else ""
                    cmd_str = clean_str(raw_cmd)

                    if matched_denial_guard is not None:
                        # Hook-denied commands never executed; exclude from CLI/script attribution and runtime failures
                        continue

                    # Antigravity 2.0 async & daemon command hygiene
                    is_daemon_flag = args.get("IsDaemon") is True
                    notif_timeout_val = args.get("NotificationTimeoutSeconds")
                    wait_ms_val = args.get("WaitMsBeforeAsync")
                    if is_daemon_flag:
                        daemon_cmd_calls += 1
                    if notif_timeout_val is not None:
                        notif_timeout_cmd_calls += 1
                    elif not is_daemon_flag and wait_ms_val is not None:
                        try:
                            if int(wait_ms_val) <= 1000:
                                bg_without_timeout_cmd_calls += 1
                        except (TypeError, ValueError, OverflowError):
                            pass

                    # Channel 2 customization attribution: CLI-backed plugins and skill scripts
                    for exe in extract_command_executables(raw_cmd_str):
                        if exe in effective_cli_to_plugin:
                            customization_events.append(
                                (
                                    "plugins",
                                    effective_cli_to_plugin[exe],
                                    "cli_or_script",
                                )
                            )
                    for target_cat, target_name in extract_command_script_targets(
                        raw_cmd_str, skill_paths=skill_paths
                    ):
                        customization_events.append(
                            (target_cat, target_name, "cli_or_script")
                        )

                    is_failed = False
                    if exit_code is not None:
                        if exit_code != 0:
                            if is_benign_command_outcome(
                                cmd_str, exit_code, resp_content
                            ):
                                is_failed = False
                            else:
                                is_failed = True
                    elif any(
                        err in resp_content
                        for err in [
                            "ParserError:",
                            "SyntaxError:",
                            "CommandNotFoundException",
                            "The term",
                            "Traceback (most recent call last):",
                        ]
                    ):
                        is_failed = True

                    is_heredoc_py = is_python_heredoc(cmd_str)
                    is_inline = is_inline_script_command(cmd_str)
                    # Genuinely multi-line scripts contain real line breaks
                    cmd_no_heredoc = HEREDOC_BODY_RE.sub("", cmd_str)
                    is_multiline_inline = is_inline and (
                        "\n" in cmd_no_heredoc or "\r" in cmd_no_heredoc
                    )
                    is_oneline_inline = is_inline and not is_multiline_inline
                    run_cmd_output_chars += len(resp_content)

                    inline_failure_class = None
                    if is_inline and is_failed:
                        inline_failure_class = determine_inline_failure_class(
                            cmd_str, resp_content
                        )

                    action_trace.append(
                        {
                            "step_index": i,
                            "turn_index": len(user_turn_indices),
                            "tool": "run_command",
                            "command": cmd_str,
                            "cwd": clean_str(args.get("Cwd")),
                            "summary": clean_str(args.get("toolSummary")),
                            "action": clean_str(args.get("toolAction")),
                            "exit_code": exit_code,
                            "is_failed": is_failed,
                            "is_heredoc_python": is_heredoc_py,
                            "is_multiline_inline": is_multiline_inline,
                            "is_oneline_inline": is_oneline_inline,
                            "inline_failure_class": inline_failure_class,
                            "response_snippet": resp_content[:500],
                            "is_command": True,
                        }
                    )

            # Capture any PreToolUse hook denials and argument overwrites on remaining tool results
            for r_idx, r_step in enumerate(tool_result_steps):
                if r_idx not in counted_denial_step_ids:
                    denial_g = extract_hook_denial_guard(r_step)
                    if denial_g is not None:
                        counted_denial_step_ids.add(r_idx)
                        hook_denials_by_guard[denial_g] += 1
                if r_idx not in counted_overwrite_step_ids:
                    ow_n = extract_hook_overwrite_notice(r_step)
                    if ow_n is not None:
                        counted_overwrite_step_ids.add(r_idx)
                        matched_tc = _match_tool_call_for_result(
                            r_step, r_idx, tc_list, tool_result_steps
                        )
                        ow_tool = (
                            matched_tc.get("name")
                            if isinstance(matched_tc, dict)
                            else None
                        ) or "other"
                        hook_overwrites_by_tool[ow_tool] += 1

        # Infer associated repository
        matched_repo_norm = None
        if active_ws:
            for rn in sorted_repo_norms:
                if (
                    active_ws == rn
                    or active_ws.startswith(rn + os.sep)
                    or active_ws.startswith(rn + "\\")
                ):
                    matched_repo_norm = rn
                    break

        if not matched_repo_norm:
            for tp in touched_paths:
                for rn in sorted_repo_norms:
                    if (
                        tp == rn
                        or tp.startswith(rn + os.sep)
                        or tp.startswith(rn + "\\")
                    ):
                        matched_repo_norm = rn
                        break
                if matched_repo_norm:
                    break

        if not matched_repo_norm:
            low_prompts = " ".join(user_prompts).lower()
            for rn in sorted_repo_norms:
                rname = Path(candidate_repos[rn]).name.lower()
                if len(rname) >= 4 and rname in low_prompts:
                    matched_repo_norm = rn
                    break

        repo_display = (
            candidate_repos[matched_repo_norm]
            if matched_repo_norm
            else "General Environment"
        )

        if target_repo and target_repo.lower() not in repo_display.lower():
            continue

        if exclude_repo:
            if any(ex.lower() in repo_display.lower() for ex in exclude_repo if ex):
                continue

        # Mine Incident Chains
        incident_chains = []
        commands_only = [a for a in action_trace if a["is_command"]]

        k = 0
        while k < len(action_trace):
            act = action_trace[k]
            if act["is_command"] and act["is_failed"]:
                cat = classify_failure(
                    act["command"],
                    act["response_snippet"],
                    act["exit_code"],
                    inline_failure_class=act.get("inline_failure_class"),
                )
                turn_id = act["turn_index"]
                incident = {
                    "incident_id": f"{item.name}_{act['step_index']}",
                    "conversation_id": item.name,
                    "date": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    "repo": repo_display,
                    "turn_index": turn_id,
                    "initial_step": act["step_index"],
                    "initial_command": act["command"],
                    "category": cat,
                    "initial_exit_code": act["exit_code"],
                    "error_snippet": act["response_snippet"][:350],
                    "retries": [],
                    "intervening_file_writes": [],
                    "eventual_working_command": None,
                    "resolved": False,
                }

                look_ahead_idx = k + 1
                max_look = min(len(action_trace), k + 12)
                while look_ahead_idx < max_look:
                    next_act = action_trace[look_ahead_idx]
                    if next_act.get("turn_index", turn_id) > turn_id + 1:
                        break

                    if not next_act["is_command"]:
                        tf = next_act.get("target_file")
                        if tf and tf not in incident["intervening_file_writes"]:
                            incident["intervening_file_writes"].append(tf)
                    else:
                        if next_act["is_failed"]:
                            incident["retries"].append(
                                {
                                    "step_index": next_act["step_index"],
                                    "command": next_act["command"],
                                    "exit_code": next_act["exit_code"],
                                    "error_snippet": next_act["response_snippet"][:200],
                                }
                            )
                        else:
                            incident["eventual_working_command"] = next_act["command"]
                            incident["resolved"] = True
                            k = look_ahead_idx
                            break
                    look_ahead_idx += 1

                incident["retry_count"] = len(incident["retries"])
                incident_chains.append(incident)
            k += 1

        prompt_tok = round(total_prompt_chars / 4)
        prose_tok = round(planner_prose_chars / 4)
        tool_args_tok = round(planner_tool_args_chars / 4)
        resp_tok = prose_tok + tool_args_tok
        think_tok = round(total_thinking_chars / 4)
        tool_tok = round(total_tool_output_chars / 4)
        system_tok = round(total_system_chars / 4)
        unbounded_view_tok = round(file_views_unbounded_chars / 4)
        bounded_view_tok = round(file_views_bounded_chars / 4)
        run_cmd_tok = round(run_cmd_output_chars / 4)
        other_tool_tok = max(
            0, tool_tok - (unbounded_view_tok + bounded_view_tok + run_cmd_tok)
        )

        # Flush any remaining unmodified epochs
        for target_f, intervals in file_lines_read_epoch.items():
            for s_int, e_int in intervals:
                epoch_total_lines += max(0, e_int - s_int + 1)
            ep_uniq = set()
            for s_int, e_int in intervals:
                for ln in range(s_int, e_int + 1):
                    ep_uniq.add(ln)
            epoch_unique_lines += len(ep_uniq)

        # Gross totals across the entire conversation
        gross_total_lines = 0
        gross_unique_lines = 0
        for fpath_viewed, ranges in file_lines_read_gross.items():
            f_unique = set()
            for s_int, e_int in ranges:
                gross_total_lines += max(0, e_int - s_int + 1)
                for ln in range(s_int, e_int + 1):
                    f_unique.add(ln)
            gross_unique_lines += len(f_unique)

        unmodified_overlap_lines = max(0, epoch_total_lines - epoch_unique_lines)
        unmodified_overlap_ratio = (
            (unmodified_overlap_lines / epoch_total_lines * 100)
            if epoch_total_lines > 0
            else 0.0
        )
        gross_overlap_lines = max(0, gross_total_lines - gross_unique_lines)
        gross_overlap_ratio = (
            (gross_overlap_lines / gross_total_lines * 100)
            if gross_total_lines > 0
            else 0.0
        )

        session_type = (
            "interactive" if user_turns_count >= 1 else "subagent_or_headless"
        )

        conversations.append(
            {
                "id": item.name,
                "mtime": mtime,
                "dt": conv_dt,
                "date": datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "session_type": session_type,
                "repo_norm": matched_repo_norm,
                "repo_path": repo_display,
                "workspace_path": active_ws or repo_display,
                "first_prompt": first_prompt,
                "commands": commands_only,
                "incident_chains": incident_chains,
                "user_turns": user_turns_count,
                "prompt_tokens": prompt_tok,
                "resp_tokens": resp_tok,
                "prose_tokens": prose_tok,
                "tool_args_tokens": tool_args_tok,
                "tool_args_by_tool": {
                    tname: round(chars / 4)
                    for tname, chars in tool_args_chars_by_tool.items()
                },
                "tool_call_counts": dict(tool_call_counts),
                "total_tool_calls": sum(tool_call_counts.values()),
                "write_to_file_modes": dict(write_to_file_modes),
                "file_write_modes": dict(write_to_file_modes),
                "surgical_edits": surgical_edits_count,
                "hook_denials_total": sum(hook_denials_by_guard.values()),
                "hook_denials_by_guard": dict(hook_denials_by_guard),
                "hook_overwrites_by_tool": dict(hook_overwrites_by_tool),
                "status_polls_count": status_polls_count,
                "consecutive_poll_loops": consecutive_poll_loops,
                "daemon_cmd_calls": daemon_cmd_calls,
                "notif_timeout_cmd_calls": notif_timeout_cmd_calls,
                "bg_without_timeout_cmd_calls": bg_without_timeout_cmd_calls,
                "subagent_invocations": subagent_invocations,
                "subagents_by_model": dict(subagents_by_model),
                "subagents_by_workspace": dict(subagents_by_workspace),
                "subagents_by_type": dict(subagents_by_type),
                "workflow_runs": workflow_runs,
                "swarm_calls": swarm_calls,
                "compactions_count": compactions_count,
                "model_switches_count": model_switches_count,
                "persistent_hook_sys_msg_count": persistent_hook_sys_msg_count,
                "persistent_hook_sys_msg_tokens": round(
                    persistent_hook_sys_msg_chars / 4
                ),
                "customization_events": customization_events,
                "thinking_tokens": think_tok,
                "tool_tokens": tool_tok,
                "run_cmd_tokens": run_cmd_tok,
                "unbounded_view_tokens": unbounded_view_tok,
                "bounded_view_tokens": bounded_view_tok,
                "other_tool_tokens": other_tool_tok,
                "total_view_lines": gross_total_lines,
                "unique_view_lines": gross_unique_lines,
                "unmodified_view_lines": epoch_total_lines,
                "unmodified_unique_lines": epoch_unique_lines,
                "unmodified_overlap_lines": unmodified_overlap_lines,
                "unmodified_overlap_ratio_pct": round(unmodified_overlap_ratio, 2),
                "gross_overlap_lines": gross_overlap_lines,
                "gross_overlap_ratio_pct": round(gross_overlap_ratio, 2),
                "overlap_lines": unmodified_overlap_lines,
                "overlap_ratio_pct": round(unmodified_overlap_ratio, 2),
                "skills_notice_count": skills_notice_count,
                "skills_notice_tokens": round(skills_notice_chars / 4),
                "system_tokens": system_tok,
                "ephemeral_breakdown": {
                    k: round(v / 4) for k, v in ephemeral_by_cat.items()
                },
                "api_input_tokens": api_input_tokens,
                "api_cache_creation_tokens": api_cache_creation_tokens,
                "api_cache_read_tokens": api_cache_read_tokens,
                "api_output_tokens": api_output_tokens,
                "has_api_tokens": has_api_tokens,
                "total_tokens": prompt_tok
                + resp_tok
                + think_tok
                + tool_tok
                + system_tok,
                "file_views": file_views_count,
                "unbounded_views": file_views_unbounded,
                "bounded_views": file_views_bounded,
                "model_changes": model_changes,
                "model_events": model_events,
                "model": model_changes[-1] if model_changes else "unknown",
            }
        )
        is_counted_conv = headless_in_primary or (session_type == "interactive")
        if is_counted_conv and not primary_quota_full:
            primary_count += 1
            if compare_mode and since_dt:
                if conv_dt >= since_dt:
                    target_count += 1
                else:
                    baseline_count += 1

    # Carry forward active model selection in chronological order across discovered + parsed sessions
    unselected_events = [
        (dt, 0, m_name, None)
        for cid, evs in prior_model_events.items()
        if all(c["id"] != cid for c in conversations)
        for dt, m_name in evs
    ]
    selected_model_events = [
        (dt, 0, m_name, c)
        for c in conversations
        for dt, m_name in c.get("model_events", [])
    ]
    conv_start_events = [(c["dt"], 1, None, c) for c in conversations]
    timeline = unselected_events + selected_model_events + conv_start_events
    carried_model = "unknown"
    for dt, event_type, m_name, conv_obj in sorted(
        timeline, key=lambda x: (x[0], x[1])
    ):
        if event_type == 0:
            carried_model = m_name
            if conv_obj is not None and conv_obj.get("model") == "unknown":
                conv_obj["model"] = m_name
        elif event_type == 1:
            conv_obj["model"] = carried_model

    return conversations, total_candidates


def quantile(data, q):
    if not data:
        return 0.0
    s = sorted(data)
    idx = (len(s) - 1) * q
    low = int(idx)
    high = min(low + 1, len(s) - 1)
    weight = idx - low
    return s[low] * (1 - weight) + s[high] * weight


def calculate_cohort_summary(conv_list, installed_customizations=None):
    total_convs = len(conv_list)
    total_user_turns = sum(c["user_turns"] for c in conv_list)
    total_commands = sum(len(c["commands"]) for c in conv_list)
    total_failures = sum(
        sum(1 for cmd in c["commands"] if cmd["is_failed"]) for c in conv_list
    )

    failures_by_category = Counter()
    failures_by_repo = Counter()
    all_incidents = []
    py_c_count = 0
    bash_syntax_count = 0

    py_c_multiline_total = sum(
        1 for c in conv_list for cmd in c["commands"] if cmd.get("is_multiline_inline")
    )
    py_c_multiline_failed = sum(
        1
        for c in conv_list
        for cmd in c["commands"]
        if cmd.get("is_multiline_inline") and cmd["is_failed"]
    )
    py_c_oneline_total = sum(
        1 for c in conv_list for cmd in c["commands"] if cmd.get("is_oneline_inline")
    )
    py_c_oneline_failed = sum(
        1
        for c in conv_list
        for cmd in c["commands"]
        if cmd.get("is_oneline_inline") and cmd["is_failed"]
    )
    heredoc_python_total = sum(
        1 for c in conv_list for cmd in c["commands"] if cmd.get("is_heredoc_python")
    )
    heredoc_python_failed = sum(
        1
        for c in conv_list
        for cmd in c["commands"]
        if cmd.get("is_heredoc_python") and cmd["is_failed"]
    )
    model_mix = Counter(c.get("model", "unknown") for c in conv_list)

    inline_failures_by_class = Counter()
    for c in conv_list:
        for cmd_entry in c["commands"]:
            cmd = cmd_entry["command"]
            if cmd_entry.get("is_multiline_inline") or cmd_entry.get(
                "is_oneline_inline"
            ):
                py_c_count += 1
            if re.search(r"\b(grep|cat|rm -rf|ls -la)\b", cmd):
                bash_syntax_count += 1
            if cmd_entry["is_failed"]:
                cat = classify_failure(
                    cmd,
                    cmd_entry["response_snippet"],
                    cmd_entry["exit_code"],
                    inline_failure_class=cmd_entry.get("inline_failure_class"),
                )
                failures_by_category[cat] += 1
                failures_by_repo[c["repo_path"]] += 1
                if cmd_entry.get("inline_failure_class"):
                    inline_failures_by_class[cmd_entry["inline_failure_class"]] += 1

        for inc in c["incident_chains"]:
            all_incidents.append(inc)

    failure_rate = (
        (total_failures / total_commands * 100) if total_commands > 0 else 0.0
    )
    high_friction = [
        inc for inc in all_incidents if inc["retry_count"] >= 1 or not inc["resolved"]
    ]

    total_prompt_tok = sum(c["prompt_tokens"] for c in conv_list)
    total_resp_tok = sum(c["resp_tokens"] for c in conv_list)
    total_prose_tok = sum(c.get("prose_tokens", 0) for c in conv_list)
    total_tool_args_tok = sum(c.get("tool_args_tokens", 0) for c in conv_list)
    total_think_tok = sum(c["thinking_tokens"] for c in conv_list)
    total_tool_tok = sum(c["tool_tokens"] for c in conv_list)
    total_run_cmd_tok = sum(c.get("run_cmd_tokens", 0) for c in conv_list)
    total_other_tool_tok = sum(c.get("other_tool_tokens", 0) for c in conv_list)
    total_system_tok = sum(c.get("system_tokens", 0) for c in conv_list)
    total_tokens = sum(c["total_tokens"] for c in conv_list)

    tool_args_by_tool_totals = Counter()
    for c in conv_list:
        for tname, tok in c.get("tool_args_by_tool", {}).items():
            tool_args_by_tool_totals[tname] += tok

    total_unmodified_lines = sum(c.get("unmodified_view_lines", 0) for c in conv_list)
    unique_unmodified_lines = sum(
        c.get("unmodified_unique_lines", 0) for c in conv_list
    )
    unmodified_overlap_lines = max(0, total_unmodified_lines - unique_unmodified_lines)
    unmodified_overlap_ratio = (
        round(unmodified_overlap_lines / total_unmodified_lines * 100, 2)
        if total_unmodified_lines > 0
        else 0.0
    )

    total_gross_lines = sum(
        c.get("gross_view_lines", c.get("total_view_lines", 0)) for c in conv_list
    )
    unique_gross_lines = sum(
        c.get("gross_unique_lines", c.get("unique_view_lines", 0)) for c in conv_list
    )
    gross_overlap_lines = max(0, total_gross_lines - unique_gross_lines)
    gross_overlap_ratio = (
        round(gross_overlap_lines / total_gross_lines * 100, 2)
        if total_gross_lines > 0
        else 0.0
    )

    write_to_file_totals = Counter()
    tool_call_counts_totals = Counter()
    hook_denials_by_guard_totals = Counter()
    hook_overwrites_by_tool_totals = Counter()
    subagents_by_model_totals = Counter()
    subagents_by_workspace_totals = Counter()
    subagents_by_type_totals = Counter()
    for c in conv_list:
        write_to_file_totals.update(c.get("write_to_file_modes", {}))
        tool_call_counts_totals.update(c.get("tool_call_counts", {}))
        hook_denials_by_guard_totals.update(c.get("hook_denials_by_guard", {}))
        hook_overwrites_by_tool_totals.update(c.get("hook_overwrites_by_tool", {}))
        subagents_by_model_totals.update(c.get("subagents_by_model", {}))
        subagents_by_workspace_totals.update(c.get("subagents_by_workspace", {}))
        subagents_by_type_totals.update(c.get("subagents_by_type", {}))

    total_hook_overwrites = sum(hook_overwrites_by_tool_totals.values())
    total_status_polls = sum(c.get("status_polls_count", 0) for c in conv_list)
    total_poll_loop_events = sum(c.get("consecutive_poll_loops", 0) for c in conv_list)
    convs_with_poll_loops = sum(
        1 for c in conv_list if c.get("consecutive_poll_loops", 0) > 0
    )
    total_daemon_cmds = sum(c.get("daemon_cmd_calls", 0) for c in conv_list)
    total_notif_timeout_cmds = sum(
        c.get("notif_timeout_cmd_calls", 0) for c in conv_list
    )
    total_bg_no_timeout_cmds = sum(
        c.get("bg_without_timeout_cmd_calls", 0) for c in conv_list
    )
    total_subagent_invocations = sum(
        c.get("subagent_invocations", 0) for c in conv_list
    )
    total_workflow_runs = sum(c.get("workflow_runs", 0) for c in conv_list)
    total_swarm_calls = sum(c.get("swarm_calls", 0) for c in conv_list)

    total_tool_calls = sum(tool_call_counts_totals.values())
    total_hook_denials = sum(hook_denials_by_guard_totals.values())
    hook_denials_per_100_tools = (
        round(total_hook_denials / total_tool_calls * 100, 2)
        if total_tool_calls > 0
        else 0.0
    )
    surgical_edits = sum(
        c["surgical_edits"]
        if "surgical_edits" in c
        else sum(c.get("tool_call_counts", {}).get(t, 0) for t in EDIT_TOOLS)
        for c in conv_list
    )
    full_overwrites = write_to_file_totals.get("overwrite", 0)
    surgical_edit_ratio_pct = (
        round(surgical_edits / (surgical_edits + full_overwrites) * 100, 2)
        if (surgical_edits + full_overwrites) > 0
        else 0.0
    )

    total_compactions = sum(c.get("compactions_count", 0) for c in conv_list)
    convs_with_compaction = sum(
        1 for c in conv_list if c.get("compactions_count", 0) > 0
    )
    long_convs_without_compaction = sum(
        1
        for c in conv_list
        if c.get("user_turns", 0) >= 15 and c.get("compactions_count", 0) == 0
    )
    total_model_switches = sum(c.get("model_switches_count", 0) for c in conv_list)
    convs_with_model_switch = sum(
        1 for c in conv_list if c.get("model_switches_count", 0) > 0
    )
    total_persistent_sys_msgs = sum(
        c.get("persistent_hook_sys_msg_count", 0) for c in conv_list
    )
    total_persistent_sys_msg_tokens = sum(
        c.get("persistent_hook_sys_msg_tokens", 0) for c in conv_list
    )
    customization_usage = aggregate_customization_usage(
        conv_list, installed=installed_customizations
    )

    missing_dep_repos = Counter()
    missing_dep_convs = Counter()
    for c in conv_list:
        for cmd_entry in c["commands"]:
            if cmd_entry.get("inline_failure_class") == "missing_dependency":
                repo_name = Path(c["repo_path"]).name if c["repo_path"] else "unknown"
                missing_dep_repos[repo_name] += 1
                missing_dep_convs[c["id"][:8]] += 1

    calib_ratios = []
    for c in conv_list:
        api_out = c.get("api_output_tokens", 0)
        est_out = c.get("resp_tokens", 0) + c.get("thinking_tokens", 0)
        if api_out > 0 and est_out > 0:
            calib_ratios.append(round(api_out / est_out, 2))
    calib_spread = (
        {
            "mean": round(sum(calib_ratios) / len(calib_ratios), 2),
            "median": round(quantile(calib_ratios, 0.5), 2),
            "p25": round(quantile(calib_ratios, 0.25), 2),
            "p75": round(quantile(calib_ratios, 0.75), 2),
            "min": min(calib_ratios),
            "max": max(calib_ratios),
        }
        if calib_ratios
        else None
    )

    total_skills_notice_count = sum(c.get("skills_notice_count", 0) for c in conv_list)
    skills_injections_per_conv = (
        round(total_skills_notice_count / total_convs, 1) if total_convs > 0 else 0.0
    )
    skills_injections_per_turn = (
        round(total_skills_notice_count / total_user_turns, 2)
        if total_user_turns > 0
        else 0.0
    )

    api_convs = [c for c in conv_list if c.get("has_api_tokens", False)]
    num_api_convs = len(api_convs)
    api_user_turns = sum(c["user_turns"] for c in api_convs)
    total_api_input_raw_tok = sum(c.get("api_input_tokens", 0) for c in conv_list)
    total_api_cache_creation_tok = sum(
        c.get("api_cache_creation_tokens", 0) for c in conv_list
    )
    total_api_input_tok = total_api_input_raw_tok + total_api_cache_creation_tok
    total_api_cache_read_tok = sum(c.get("api_cache_read_tokens", 0) for c in conv_list)
    total_api_output_tok = sum(c.get("api_output_tokens", 0) for c in conv_list)
    has_api_gt = num_api_convs > 0
    total_api_context_processed = total_api_input_tok + total_api_cache_read_tok
    total_api_tokens_all = total_api_context_processed + total_api_output_tok

    api_context_per_conv = (
        round(total_api_context_processed / num_api_convs)
        if num_api_convs > 0 and has_api_gt
        else None
    )
    api_total_tokens_per_conv = (
        round(total_api_tokens_all / num_api_convs)
        if num_api_convs > 0 and has_api_gt
        else None
    )
    api_fresh_per_conv = (
        round(total_api_input_tok / num_api_convs)
        if num_api_convs > 0 and has_api_gt
        else None
    )
    api_cache_read_per_conv = (
        round(total_api_cache_read_tok / num_api_convs)
        if num_api_convs > 0 and has_api_gt
        else None
    )
    api_output_per_conv = (
        round(total_api_output_tok / num_api_convs)
        if num_api_convs > 0 and has_api_gt
        else None
    )
    api_context_per_turn = (
        round(total_api_context_processed / api_user_turns)
        if api_user_turns > 0 and has_api_gt
        else None
    )
    api_fresh_per_turn = (
        round(total_api_input_tok / api_user_turns)
        if api_user_turns > 0 and has_api_gt
        else None
    )
    api_output_per_turn = (
        round(total_api_output_tok / api_user_turns)
        if api_user_turns > 0 and has_api_gt
        else None
    )
    cache_hit_rate = (
        round(
            total_api_cache_read_tok
            / (total_api_input_tok + total_api_cache_read_tok)
            * 100,
            2,
        )
        if has_api_gt and (total_api_input_tok + total_api_cache_read_tok) > 0
        else None
    )
    api_est_output_tokens = sum(
        (c.get("prose_tokens", 0) or 0)
        + (c.get("tool_args_tokens", 0) or 0)
        + (c.get("thinking_tokens", 0) or 0)
        for c in api_convs
    )
    calib_ratio = (
        round(total_api_output_tok / api_est_output_tokens, 2)
        if has_api_gt and api_est_output_tokens > 0
        else None
    )
    api_conv_tokens = sum(c["total_tokens"] for c in api_convs)
    cxt_mag_factor = (
        round(total_api_context_processed / api_conv_tokens, 1)
        if has_api_gt and api_conv_tokens > 0
        else None
    )

    total_views = sum(c["file_views"] for c in conv_list)
    total_unbounded = sum(c["unbounded_views"] for c in conv_list)
    unbounded_pct = (total_unbounded / total_views * 100) if total_views > 0 else 0.0
    unbounded_view_tok = sum(c.get("unbounded_view_tokens", 0) for c in conv_list)
    bounded_view_tok = sum(c.get("bounded_view_tokens", 0) for c in conv_list)

    ephemeral_skills_tok = sum(
        c.get("ephemeral_breakdown", {}).get("skills_notice", 0) for c in conv_list
    )
    ephemeral_memory_tok = sum(
        c.get("ephemeral_breakdown", {}).get("memory_recall", 0) for c in conv_list
    )
    ephemeral_sys_tok = sum(
        c.get("ephemeral_breakdown", {}).get("system_message", 0) for c in conv_list
    )
    ephemeral_other_tok = sum(
        c.get("ephemeral_breakdown", {}).get("other_ephemeral", 0) for c in conv_list
    )

    conv_tokens = [c["total_tokens"] for c in conv_list]
    median_tokens = round(quantile(conv_tokens, 0.5))
    p75_tokens = round(quantile(conv_tokens, 0.75))
    p90_tokens = round(quantile(conv_tokens, 0.90))
    min_tokens = min(conv_tokens) if conv_tokens else 0
    max_tokens = max(conv_tokens) if conv_tokens else 0

    conv_turns = [c["user_turns"] for c in conv_list]
    median_turns = round(quantile(conv_turns, 0.5), 1)
    turns_per_conv = (
        round(total_user_turns / total_convs, 2) if total_convs > 0 else 0.0
    )
    cmds_per_turn = (
        round(total_commands / total_user_turns, 2) if total_user_turns > 0 else 0.0
    )
    cmds_per_conv = round(total_commands / total_convs, 2) if total_convs > 0 else 0.0

    friction_per_100_cmds = (
        round((len(high_friction) / total_commands * 100), 2)
        if total_commands > 0
        else 0.0
    )
    inline_per_100_cmds = (
        round((py_c_count / total_commands * 100), 2) if total_commands > 0 else 0.0
    )

    tokens_per_conv = round(total_tokens / total_convs) if total_convs > 0 else 0
    tokens_per_turn = (
        round(total_tokens / total_user_turns) if total_user_turns > 0 else 0
    )

    return {
        "conversations": total_convs,
        "user_turns": total_user_turns,
        "turns_per_conv": turns_per_conv,
        "median_turns_per_conv": median_turns,
        "commands": total_commands,
        "cmds_per_conv": cmds_per_conv,
        "cmds_per_turn": cmds_per_turn,
        "failures": total_failures,
        "failure_rate_pct": round(failure_rate, 2),
        "total_incidents": len(all_incidents),
        "high_friction_count": len(high_friction),
        "friction_per_100_cmds": friction_per_100_cmds,
        "py_c_inline": py_c_count,
        "inline_per_100_cmds": inline_per_100_cmds,
        "py_c_multiline": {
            "total": py_c_multiline_total,
            "failed": py_c_multiline_failed,
            "fail_pct": round((py_c_multiline_failed / py_c_multiline_total * 100), 2)
            if py_c_multiline_total > 0
            else 0.0,
        },
        "py_c_oneline": {
            "total": py_c_oneline_total,
            "failed": py_c_oneline_failed,
            "fail_pct": round((py_c_oneline_failed / py_c_oneline_total * 100), 2)
            if py_c_oneline_total > 0
            else 0.0,
        },
        "heredoc_python": {
            "total": heredoc_python_total,
            "failed": heredoc_python_failed,
            "fail_pct": round((heredoc_python_failed / heredoc_python_total * 100), 2)
            if heredoc_python_total > 0
            else 0.0,
        },
        "model_mix": dict(model_mix),
        "inline_failures_by_class": dict(inline_failures_by_class),
        "bash_syntax": bash_syntax_count,
        "file_views": total_views,
        "unbounded_views": total_unbounded,
        "unbounded_view_pct": round(unbounded_pct, 2),
        "unbounded_view_tokens": unbounded_view_tok,
        "bounded_view_tokens": bounded_view_tok,
        "file_view_overlap": {
            "total_unmodified_lines": total_unmodified_lines,
            "unique_unmodified_lines": unique_unmodified_lines,
            "unmodified_overlap_pct": unmodified_overlap_ratio,
            "total_gross_lines": total_gross_lines,
            "unique_gross_lines": unique_gross_lines,
            "gross_overlap_pct": gross_overlap_ratio,
            "overlap_pct": unmodified_overlap_ratio,
        },
        "write_to_file_modes": dict(write_to_file_totals),
        "file_write_modes": dict(write_to_file_totals),
        "tool_call_counts": dict(tool_call_counts_totals),
        "total_tool_calls": total_tool_calls,
        "surgical_edits": surgical_edits,
        "surgical_edit_ratio_pct": surgical_edit_ratio_pct,
        "hook_denials": {
            "total": total_hook_denials,
            "per_100_tool_calls": hook_denials_per_100_tools,
            "by_guard": dict(hook_denials_by_guard_totals),
        },
        "hook_overwrites": {
            "total": total_hook_overwrites,
            "by_tool": dict(hook_overwrites_by_tool_totals),
        },
        "polling_loops": {
            "total_status_polls": total_status_polls,
            "consecutive_loop_events": total_poll_loop_events,
            "conversations_with_loops": convs_with_poll_loops,
        },
        "async_command_hygiene": {
            "daemon_calls": total_daemon_cmds,
            "with_notification_timeout_calls": total_notif_timeout_cmds,
            "background_without_timeout_calls": total_bg_no_timeout_cmds,
        },
        "orchestration_telemetry": {
            "subagent_invocations": total_subagent_invocations,
            "subagents_by_model": dict(subagents_by_model_totals),
            "subagents_by_workspace": dict(subagents_by_workspace_totals),
            "subagents_by_type": dict(subagents_by_type_totals),
            "workflow_runs": total_workflow_runs,
            "swarm_calls": total_swarm_calls,
        },
        "cache_drift_diagnostics": {
            "compactions_total": total_compactions,
            "convs_with_compaction": convs_with_compaction,
            "long_convs_without_compaction": long_convs_without_compaction,
            "model_switches_total": total_model_switches,
            "convs_with_model_switch": convs_with_model_switch,
            "persistent_hook_system_messages": {
                "count": total_persistent_sys_msgs,
                "tokens": total_persistent_sys_msg_tokens,
                "per_conv": round(total_persistent_sys_msgs / total_convs, 2)
                if total_convs > 0
                else 0.0,
                "tokens_per_conv": round(total_persistent_sys_msg_tokens / total_convs)
                if total_convs > 0
                else 0,
            },
        },
        "customization_usage": customization_usage,
        "missing_dependency_details": {
            "by_repo": dict(missing_dep_repos),
            "by_conv": dict(missing_dep_convs),
        },
        "total_tokens": total_tokens,
        "prompt_tokens": total_prompt_tok,
        "response_tokens": total_resp_tok,
        "response_breakdown": {
            "visible_prose_tokens": total_prose_tok,
            "tool_call_args_tokens": total_tool_args_tok,
            "tool_call_args_by_tool": dict(tool_args_by_tool_totals),
            "thinking_tokens": total_think_tok,
        },
        "tool_tokens": total_tool_tok,
        "tool_breakdown": {
            "unbounded_view_tokens": unbounded_view_tok,
            "bounded_view_tokens": bounded_view_tok,
            "run_command_tokens": total_run_cmd_tok,
            "other_tool_tokens": total_other_tool_tok,
        },
        "system_tokens": total_system_tok,
        "system_breakdown": {
            "skills_notice_tokens": ephemeral_skills_tok,
            "memory_recall_tokens": ephemeral_memory_tok,
            "system_message_tokens": ephemeral_sys_tok,
            "other_ephemeral_tokens": ephemeral_other_tok,
        },
        "skills_notice_stats": {
            "total_injections": total_skills_notice_count,
            "injections_per_conv": skills_injections_per_conv,
            "injections_per_turn": skills_injections_per_turn,
            "total_tokens": ephemeral_skills_tok,
            "persistence_model": "per_turn_ephemeral",
            "retained_in_history": False,
        },
        "api_tokens_ground_truth": {
            "has_ground_truth": has_api_gt,
            "input_tokens_fresh": total_api_input_tok if has_api_gt else None,
            "cache_creation_input_tokens": total_api_cache_creation_tok
            if has_api_gt
            else None,
            "cache_read_tokens": total_api_cache_read_tok if has_api_gt else None,
            "output_tokens_model": total_api_output_tok if has_api_gt else None,
            "total_api_context_processed": total_api_context_processed
            if has_api_gt
            else None,
            "total_api_tokens_all": total_api_tokens_all if has_api_gt else None,
            "fresh_input_per_conv": api_fresh_per_conv,
            "cache_read_per_conv": api_cache_read_per_conv,
            "output_per_conv": api_output_per_conv,
            "context_per_conv": api_context_per_conv,
            "total_api_per_conv": api_total_tokens_per_conv,
            "fresh_input_per_turn": api_fresh_per_turn,
            "output_per_turn": api_output_per_turn,
            "context_per_turn": api_context_per_turn,
            "cache_hit_rate_pct": cache_hit_rate,
            "calibration": {
                "output_token_ratio_api_vs_est": calib_ratio,
                "context_magnification_factor": cxt_mag_factor,
                "spread_by_conversation": calib_spread,
            },
        },
        "tokens_per_conv": tokens_per_conv,
        "median_tokens_per_conv": median_tokens,
        "p75_tokens_per_conv": p75_tokens,
        "p90_tokens_per_conv": p90_tokens,
        "min_tokens_per_conv": min_tokens,
        "max_tokens_per_conv": max_tokens,
        "tokens_per_turn": tokens_per_turn,
        "failures_by_category": dict(failures_by_category),
        "failures_by_repo": dict(failures_by_repo),
        "high_friction_incidents": high_friction,
    }


def bootstrap_conversation_diff(
    t_conv_values,
    b_conv_values,
    stat_fn=None,
    n_boot=1000,
    alpha=0.05,
    min_samples=15,
):
    """
    Computes conversation-level non-parametric bootstrap confidence interval
    for the difference in statistics between target and baseline cohorts.
    Returns (low_ci, high_ci, p_val, is_significant).
    """
    if not t_conv_values or not b_conv_values:
        return 0.0, 0.0, 1.0, False
    if len(t_conv_values) < min_samples or len(b_conv_values) < min_samples:
        return 0.0, 0.0, 1.0, False
    if stat_fn is None:

        def default_mean(arr):
            return sum(arr) / len(arr) if arr else 0.0

        stat_fn = default_mean

    rng = random.Random(42)
    diffs = []
    n_t = len(t_conv_values)
    n_b = len(b_conv_values)
    for _ in range(n_boot):
        t_sample = rng.choices(t_conv_values, k=n_t)
        b_sample = rng.choices(b_conv_values, k=n_b)
        diffs.append(stat_fn(t_sample) - stat_fn(b_sample))
    diffs.sort()
    low_idx = int(n_boot * (alpha / 2))
    high_idx = int(n_boot * (1 - alpha / 2))
    low = diffs[low_idx]
    high = diffs[high_idx]
    zero_cross = sum(1 for d in diffs if d <= 0) / n_boot
    p_val = 2 * min(zero_cross, 1 - zero_cross)
    # Statistically significant only if 0 is strictly outside [low, high]
    is_significant = not (low <= 0 <= high)
    return low, high, p_val, is_significant


def format_delta(
    current,
    baseline,
    lower_is_better=True,
    is_pct=False,
    custom_tag=None,
    is_significant=False,
):
    unit = "%" if is_pct else ""
    if baseline is None or current is None:
        val_str = f"{current}{unit}" if current is not None else "N/A"
        return f"{val_str} (N/A)"
    if baseline == 0:
        if current == 0:
            return f"0{unit} (FLAT)"
        val_str = f"{current}{unit}" if current is not None else "N/A"
        return f"{val_str} (N/A)"
    diff = current - baseline
    pct_change = (diff / baseline) * 100.0
    sign = "+" if diff > 0 else ""

    if custom_tag:
        tag = custom_tag
    elif lower_is_better is None:
        tag = "VOLUME" if diff > 0 else ("FLAT" if diff == 0 else "LOWER")
    elif not is_significant:
        tag = "NEUTRAL"
    else:
        improved = (diff < 0) if lower_is_better else (diff > 0)
        tag = "IMPROVED" if improved else ("DRIFT" if diff != 0 else "FLAT")
    return f"{sign}{diff:.2f}{unit} ({sign}{pct_change:.1f}% {tag})"


def run_inventory(output_dir=None):
    base_dir = locate_antigravity_dir()
    brain_dirs = locate_brain_directories(base_dir)
    ws_storage_dir = locate_ide_workspace_storage()

    ide_workspaces = discover_ide_workspaces(ws_storage_dir)
    candidate_repos = discover_git_repositories(ide_workspaces, base_dir)

    earliest_dt = None
    latest_dt = None
    total_convs = 0

    seen_ids = set()
    for brain_dir in brain_dirs:
        if not brain_dir or not brain_dir.exists():
            continue
        for item in brain_dir.iterdir():
            if (
                not item.is_dir()
                or item.name == "tempmediaStorage"
                or item.name in seen_ids
            ):
                continue
            tpath_full = item / ".system_generated" / "logs" / "transcript_full.jsonl"
            tpath_compact = item / ".system_generated" / "logs" / "transcript.jsonl"
            tpath = tpath_full if tpath_full.exists() else tpath_compact
            if not tpath.exists():
                continue
            seen_ids.add(item.name)
            total_convs += 1
            try:
                dt = None
                with open(tpath, "r", encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        line_str = line.strip()
                        if not line_str:
                            continue
                        d0 = json.loads(line_str)
                        c_str = d0.get("created_at")
                        if c_str:
                            dt = (
                                datetime.fromisoformat(c_str.replace("Z", "+00:00"))
                                .astimezone()
                                .replace(tzinfo=None)
                            )
                        break
                if dt is None:
                    mtime = os.path.getmtime(tpath)
                    dt = datetime.fromtimestamp(mtime)
                if earliest_dt is None or dt < earliest_dt:
                    earliest_dt = dt
                if latest_dt is None or dt > latest_dt:
                    latest_dt = dt
            except Exception:
                pass

    cwd_git = find_git_root(os.getcwd())
    active_ws_display = Path(cwd_git).name if cwd_git else "General Environment"

    repo_list = []
    for r_norm, r_path in candidate_repos.items():
        repo_list.append({"name": Path(r_path).name, "path": r_path})
    repo_list.sort(key=lambda x: x["name"].lower())

    inventory_data = {
        "timestamp": datetime.now().isoformat(),
        "total_conversations": total_convs,
        "earliest_session": earliest_dt.strftime("%Y-%m-%d %H:%M:%S")
        if earliest_dt
        else None,
        "latest_session": latest_dt.strftime("%Y-%m-%d %H:%M:%S")
        if latest_dt
        else None,
        "active_workspace": active_ws_display,
        "total_discovered_repositories": len(repo_list),
        "repositories": repo_list,
    }

    out_dir = Path(output_dir) if output_dir else Path.cwd()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "trajectory_inventory.json"
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(inventory_data, f, indent=2)

    print("=== Antigravity Rapid Inventory ===")
    print(f"Total Conversations Found: {total_convs}")
    print(
        f"Date Range: {inventory_data['earliest_session']} -> {inventory_data['latest_session']}"
    )
    print(f"Discovered Repositories: {len(repo_list)}")
    print(f"Inventory saved to: {out_file}")
    return out_file


def _total_api_tokens_for_convs(conv_list):
    total = 0
    has_gt = False
    for c in conv_list:
        if c.get("has_api_tokens"):
            has_gt = True
            total += (
                (c.get("api_input_tokens", 0) or 0)
                + (c.get("api_cache_creation_tokens", 0) or 0)
                + (c.get("api_cache_read_tokens", 0) or 0)
                + (c.get("api_output_tokens", 0) or 0)
            )
    return total if has_gt else None


def run_audit(
    output_dir=None,
    max_conversations=100,
    since_date=None,
    until_date=None,
    target_repo=None,
    exclude_repo=None,
    exclude_conv=None,
    auto_exclude_audit=True,
    compare_mode=False,
    print_summary=False,
    include_conv=None,
    baseline_since_date=None,
    include_subagents=False,
    config_dir=None,
):
    base_dir = locate_antigravity_dir()
    brain_dirs = locate_brain_directories(base_dir)
    ws_storage_dir = locate_ide_workspace_storage()

    since_dt = None
    if since_date:
        try:
            since_dt = datetime.fromisoformat(since_date.replace("Z", "+00:00"))
        except Exception:
            try:
                since_dt = datetime.strptime(since_date, "%Y-%m-%d")
            except Exception:
                print(
                    f"Warning: Could not parse --since '{since_date}'. Ignoring filter."
                )
        if since_dt and since_dt.tzinfo is not None:
            since_dt = since_dt.astimezone().replace(tzinfo=None)

    baseline_since_dt = None
    if baseline_since_date:
        try:
            baseline_since_dt = datetime.fromisoformat(
                baseline_since_date.replace("Z", "+00:00")
            )
        except Exception:
            try:
                baseline_since_dt = datetime.strptime(baseline_since_date, "%Y-%m-%d")
            except Exception:
                print(
                    f"Warning: Could not parse --baseline-since '{baseline_since_date}'. Ignoring filter."
                )
        if baseline_since_dt and baseline_since_dt.tzinfo is not None:
            baseline_since_dt = baseline_since_dt.astimezone().replace(tzinfo=None)

    until_dt = None
    if until_date:
        is_date_only = False
        try:
            clean_until = until_date.strip()
            if (
                len(clean_until) == 10
                and clean_until.count("-") == 2
                and "T" not in clean_until
                and " " not in clean_until
            ):
                is_date_only = True
            until_dt = datetime.fromisoformat(clean_until.replace("Z", "+00:00"))
        except Exception:
            try:
                until_dt = datetime.strptime(until_date, "%Y-%m-%d")
                is_date_only = True
            except Exception:
                print(
                    f"Warning: Could not parse --until '{until_date}'. Ignoring filter."
                )
        if until_dt:
            if until_dt.tzinfo is not None:
                until_dt = until_dt.astimezone().replace(tzinfo=None)
            if is_date_only:
                until_dt = until_dt.replace(
                    hour=23, minute=59, second=59, microsecond=999999
                )

    if compare_mode and not since_dt:
        # Default compare mode to last 24 hours if no since_date passed
        since_dt = datetime.now() - timedelta(hours=24)

    exclude_list = []
    if exclude_repo:
        if isinstance(exclude_repo, str):
            exclude_list = [e.strip() for e in exclude_repo.split(",") if e.strip()]
        else:
            exclude_list = list(exclude_repo)

    exclude_conv_list = []
    if exclude_conv:
        if isinstance(exclude_conv, str):
            exclude_conv_list = [
                c.strip() for c in exclude_conv.split(",") if c.strip()
            ]
        else:
            exclude_conv_list = list(exclude_conv)

    include_conv_list = []
    if include_conv is not None:
        if isinstance(include_conv, str):
            include_conv_list = [
                c.strip() for c in include_conv.split(",") if c.strip()
            ]
        else:
            include_conv_list = [str(c).strip() for c in include_conv if str(c).strip()]
        if not include_conv_list:
            raise ValueError("--conv requires at least one conversation ID")

    print("=== Antigravity Trajectory Auditor ===")
    print(f"Platform: {platform.system()} ({platform.machine()})")
    print(f"Antigravity Data Dir: {base_dir}")
    print(f"Brain Storage Locations: {len(brain_dirs)}")
    print(
        f"Since Filter: {since_dt.strftime('%Y-%m-%d %H:%M:%S') if since_dt else 'None'}"
    )
    print(
        f"Until Filter: {until_dt.strftime('%Y-%m-%d %H:%M:%S') if until_dt else 'None'}"
    )
    print(
        f"Mode: {'Comparative Efficiency Gains (--compare)' if compare_mode else 'Standard Trajectory Audit'}"
    )
    print(f"Target Repo: {target_repo or 'All'}")
    print(f"Exclude Repos: {', '.join(exclude_list) if exclude_list else 'None'}")
    print(
        f"Exclude Convs: {', '.join(exclude_conv_list) if exclude_conv_list else 'None'}"
    )
    if include_conv_list:
        print(f"Include Convs: {', '.join(include_conv_list)}")
    print(f"Auto-Exclude Audit Sessions: {auto_exclude_audit}")

    ide_workspaces = discover_ide_workspaces(ws_storage_dir)
    candidate_repos = discover_git_repositories(ide_workspaces, base_dir)
    discovered_workspace_dirs = None
    if config_dir is None:
        combined_ws = []
        seen_ws = set()
        for raw_ws in list(candidate_repos.values()) + [
            ws.get("display_path") for ws in ide_workspaces if isinstance(ws, dict)
        ]:
            if not raw_ws:
                continue
            ws_p = Path(raw_ws)
            try:
                if not ws_p.is_dir():
                    continue
                resolved_ws = str(ws_p.resolve())
            except OSError:
                continue
            ws_key = norm_path(resolved_ws)
            if ws_key not in seen_ws:
                seen_ws.add(ws_key)
                combined_ws.append(resolved_ws)
        discovered_workspace_dirs = combined_ws
    installed_customizations = discover_installed_customizations(
        config_dir=config_dir,
        antigravity_dir=base_dir,
        workspace_dirs=discovered_workspace_dirs,
    )

    all_convs, total_candidates = parse_conversations(
        brain_dirs=brain_dirs,
        candidate_repos=candidate_repos,
        max_conversations=max_conversations,
        since_dt=since_dt,
        until_dt=until_dt,
        target_repo=target_repo,
        exclude_repo=exclude_list,
        exclude_convs=exclude_conv_list,
        include_convs=include_conv_list,
        baseline_since_dt=baseline_since_dt,
        auto_exclude_audit=auto_exclude_audit,
        compare_mode=compare_mode,
        include_subagents=include_subagents,
        cli_to_plugin=installed_customizations.get("cli_to_plugin"),
        mcp_server_names=list(
            dict.fromkeys(
                list(installed_customizations.get("mcp_servers", {}).keys())
                + list(installed_customizations.get("mcp_alias_to_server", {}).keys())
                + list(installed_customizations.get("ambiguous_mcp_names", ()))
            )
        ),
        skill_paths=installed_customizations.get("skill_paths"),
    )

    interactive_convs_all = [
        c for c in all_convs if c.get("session_type") == "interactive"
    ]
    subagent_convs_all = [
        c for c in all_convs if c.get("session_type") != "interactive"
    ]
    total_api_tokens_incl_subagents = _total_api_tokens_for_convs(all_convs)

    out_dir = Path(output_dir) if output_dir else Path.cwd()
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "trajectory_audit_summary.json"

    if compare_mode and since_dt:
        # Partition conversations by start timestamp
        target_all = [c for c in all_convs if c["dt"] >= since_dt]
        baseline_all = [
            c
            for c in all_convs
            if c["dt"] < since_dt
            and (not baseline_since_dt or c["dt"] >= baseline_since_dt)
        ]
        if include_subagents or include_conv_list:
            target_convs = list(target_all)
            baseline_convs = list(baseline_all)
        else:
            target_convs = [
                c for c in target_all if c.get("session_type") == "interactive"
            ]
            baseline_convs = [
                c for c in baseline_all if c.get("session_type") == "interactive"
            ]
        target_subagent_convs = [
            c for c in target_all if c.get("session_type") != "interactive"
        ]
        baseline_subagent_convs = [
            c for c in baseline_all if c.get("session_type") != "interactive"
        ]
        if max_conversations and max_conversations > 0:
            target_convs = target_convs[:max_conversations]
            baseline_convs = baseline_convs[:max_conversations]

        target_summary = calculate_cohort_summary(
            target_convs, installed_customizations=installed_customizations
        )
        baseline_summary = calculate_cohort_summary(
            baseline_convs, installed_customizations=installed_customizations
        )
        target_subagent_summary = calculate_cohort_summary(
            target_subagent_convs, installed_customizations=installed_customizations
        )
        baseline_subagent_summary = calculate_cohort_summary(
            baseline_subagent_convs, installed_customizations=installed_customizations
        )
        subagent_summary_all = calculate_cohort_summary(
            subagent_convs_all, installed_customizations=installed_customizations
        )

        print(
            f"\nParsed Conversations: {len(target_convs)} target (post {since_dt.strftime('%Y-%m-%d %H:%M')}) vs {len(baseline_convs)} baseline"
        )

        print("\n" + "=" * 78)
        print("                 EFFICIENCY GAINS & TOKEN BURN COMPARISON")
        print("=" * 78)
        header_fmt = "{:<32} {:<15} {:<15} {:<16}"
        print(
            header_fmt.format("Metric", "Baseline", "Target Window", "Delta / Outcome")
        )
        print("-" * 78)

        def print_row(
            label,
            base_val,
            tgt_val,
            lower_is_better=True,
            is_pct=False,
            val_suffix="",
            custom_tag=None,
            is_significant=False,
        ):
            delta_str = format_delta(
                tgt_val,
                base_val,
                lower_is_better=lower_is_better,
                is_pct=is_pct,
                custom_tag=custom_tag,
                is_significant=is_significant,
            )
            b_str = f"{base_val}{val_suffix}" if base_val is not None else "N/A"
            t_str = f"{tgt_val}{val_suffix}" if tgt_val is not None else "N/A"
            print(header_fmt.format(label, b_str, t_str, delta_str))

        def pooled_ratio_stat(pairs):
            tot_num = sum(p[0] for p in pairs)
            tot_den = sum(p[1] for p in pairs)
            return (tot_num / tot_den * 100.0) if tot_den > 0 else 0.0

        # Conversation-level arrays for non-parametric bootstrap testing
        t_fail_pairs = [
            (
                sum(1 for cmd in c["commands"] if cmd["is_failed"]),
                len(c["commands"]),
            )
            for c in target_convs
        ]
        b_fail_pairs = [
            (
                sum(1 for cmd in c["commands"] if cmd["is_failed"]),
                len(c["commands"]),
            )
            for c in baseline_convs
        ]

        t_friction_pairs = [
            (
                len(
                    [
                        inc
                        for inc in c["incident_chains"]
                        if inc["retry_count"] >= 1 or not inc["resolved"]
                    ]
                ),
                len(c["commands"]),
            )
            for c in target_convs
        ]
        b_friction_pairs = [
            (
                len(
                    [
                        inc
                        for inc in c["incident_chains"]
                        if inc["retry_count"] >= 1 or not inc["resolved"]
                    ]
                ),
                len(c["commands"]),
            )
            for c in baseline_convs
        ]

        t_tokens = [c["total_tokens"] for c in target_convs]
        b_tokens = [c["total_tokens"] for c in baseline_convs]

        t_unmod_overlap_pairs = [
            (
                c.get("unmodified_overlap_lines", 0),
                c.get("unmodified_view_lines", 0),
            )
            for c in target_convs
        ]
        b_unmod_overlap_pairs = [
            (
                c.get("unmodified_overlap_lines", 0),
                c.get("unmodified_view_lines", 0),
            )
            for c in baseline_convs
        ]

        t_unbounded_pairs = [
            (
                c.get("unbounded_views", 0),
                c.get("file_views", 0),
            )
            for c in target_convs
        ]
        b_unbounded_pairs = [
            (
                c.get("unbounded_views", 0),
                c.get("file_views", 0),
            )
            for c in baseline_convs
        ]

        t_api_convs = [c for c in target_convs if c.get("has_api_tokens")]
        b_api_convs = [c for c in baseline_convs if c.get("has_api_tokens")]

        t_cache_pairs = [
            (
                c.get("api_cache_read_tokens", 0) or 0,
                (c.get("api_input_tokens", 0) or 0)
                + (c.get("api_cache_creation_tokens", 0) or 0)
                + (c.get("api_cache_read_tokens", 0) or 0),
            )
            for c in t_api_convs
        ]
        b_cache_pairs = [
            (
                c.get("api_cache_read_tokens", 0) or 0,
                (c.get("api_input_tokens", 0) or 0)
                + (c.get("api_cache_creation_tokens", 0) or 0)
                + (c.get("api_cache_read_tokens", 0) or 0),
            )
            for c in b_api_convs
        ]

        t_api_context = [
            (c.get("api_input_tokens", 0) or 0)
            + (c.get("api_cache_creation_tokens", 0) or 0)
            + (c.get("api_cache_read_tokens", 0) or 0)
            for c in t_api_convs
        ]
        b_api_context = [
            (c.get("api_input_tokens", 0) or 0)
            + (c.get("api_cache_creation_tokens", 0) or 0)
            + (c.get("api_cache_read_tokens", 0) or 0)
            for c in b_api_convs
        ]

        t_api_fresh = [
            (c.get("api_input_tokens", 0) or 0)
            + (c.get("api_cache_creation_tokens", 0) or 0)
            for c in t_api_convs
        ]
        b_api_fresh = [
            (c.get("api_input_tokens", 0) or 0)
            + (c.get("api_cache_creation_tokens", 0) or 0)
            for c in b_api_convs
        ]

        # Conversation-level non-parametric bootstrap tests (1,000 resamples)
        _, _, p_fail, sig_fail = bootstrap_conversation_diff(
            t_fail_pairs, b_fail_pairs, stat_fn=pooled_ratio_stat
        )
        _, _, p_friction, sig_friction = bootstrap_conversation_diff(
            t_friction_pairs, b_friction_pairs, stat_fn=pooled_ratio_stat
        )
        _, _, p_median_tok, sig_median_tok = bootstrap_conversation_diff(
            t_tokens, b_tokens, stat_fn=lambda arr: quantile(arr, 0.5)
        )
        _, _, p_unmod_overlap, sig_unmod_overlap = bootstrap_conversation_diff(
            t_unmod_overlap_pairs, b_unmod_overlap_pairs, stat_fn=pooled_ratio_stat
        )
        _, _, p_unbounded, sig_unbounded = bootstrap_conversation_diff(
            t_unbounded_pairs, b_unbounded_pairs, stat_fn=pooled_ratio_stat
        )
        _, _, p_cache, sig_cache = bootstrap_conversation_diff(
            t_cache_pairs, b_cache_pairs, stat_fn=pooled_ratio_stat
        )
        _, _, p_api_context, sig_api_context = bootstrap_conversation_diff(
            t_api_context, b_api_context
        )
        _, _, p_api_fresh, sig_api_fresh = bootstrap_conversation_diff(
            t_api_fresh, b_api_fresh
        )

        print_row(
            "Active Conversations",
            baseline_summary["conversations"],
            target_summary["conversations"],
            lower_is_better=None,
        )
        print_row(
            "Total User Turns",
            baseline_summary["user_turns"],
            target_summary["user_turns"],
            lower_is_better=None,
        )
        print_row(
            "Turns / Conversation (Mean)",
            baseline_summary["turns_per_conv"],
            target_summary["turns_per_conv"],
            lower_is_better=None,
            custom_tag="VOLUME",
        )
        print_row(
            "Total Commands Executed",
            baseline_summary["commands"],
            target_summary["commands"],
            lower_is_better=None,
        )
        print_row(
            "Commands / Turn (Normalized)",
            baseline_summary["cmds_per_turn"],
            target_summary["cmds_per_turn"],
            lower_is_better=None,
            custom_tag="RATIO",
        )
        print("-" * 78)
        print_row(
            "True Failure Rate",
            baseline_summary["failure_rate_pct"],
            target_summary["failure_rate_pct"],
            lower_is_better=True,
            is_pct=True,
            val_suffix="%",
            is_significant=sig_fail,
        )
        print_row(
            "High-Friction Loops / 100 Cmds",
            baseline_summary["friction_per_100_cmds"],
            target_summary["friction_per_100_cmds"],
            lower_is_better=True,
            is_pct=True,
            val_suffix="%",
            is_significant=sig_friction,
        )
        print_row(
            "Inline Scripts / 100 Cmds",
            baseline_summary["inline_per_100_cmds"],
            target_summary["inline_per_100_cmds"],
            lower_is_better=None,
            is_pct=True,
            val_suffix="%",
            custom_tag="RATIO",
        )
        print_row(
            "Multiline py -c Fail Rate (%)",
            baseline_summary.get("py_c_multiline", {}).get("fail_pct", 0.0),
            target_summary.get("py_c_multiline", {}).get("fail_pct", 0.0),
            lower_is_better=True,
            is_pct=True,
            val_suffix="%",
            custom_tag="NEUTRAL",
        )
        print_row(
            "Unbounded File Views (%)",
            baseline_summary["unbounded_view_pct"],
            target_summary["unbounded_view_pct"],
            lower_is_better=True,
            is_pct=True,
            val_suffix="%",
            is_significant=sig_unbounded,
        )
        print_row(
            "Unmodified Re-read Overlap (%)",
            baseline_summary.get("file_view_overlap", {}).get(
                "unmodified_overlap_pct", 0.0
            ),
            target_summary.get("file_view_overlap", {}).get(
                "unmodified_overlap_pct", 0.0
            ),
            lower_is_better=True,
            is_pct=True,
            val_suffix="%",
            is_significant=sig_unmod_overlap,
        )
        print_row(
            "Gross File Overlap Re-read (%)",
            baseline_summary.get("file_view_overlap", {}).get("gross_overlap_pct", 0.0),
            target_summary.get("file_view_overlap", {}).get("gross_overlap_pct", 0.0),
            lower_is_better=None,
            is_pct=True,
            val_suffix="%",
            custom_tag="RATIO",
        )
        print("-" * 78)
        # Ground-truth API metrics
        base_api = baseline_summary.get("api_tokens_ground_truth", {})
        tgt_api = target_summary.get("api_tokens_ground_truth", {})
        b_cache = base_api.get("cache_hit_rate_pct")
        t_cache = tgt_api.get("cache_hit_rate_pct")
        print_row(
            "Prompt Cache Hit Rate (%)",
            b_cache,
            t_cache,
            lower_is_better=False,
            is_pct=True,
            val_suffix="%",
            is_significant=sig_cache,
        )
        b_api_ctx = (
            base_api["context_per_conv"]
            if base_api.get("context_per_conv") is not None
            else base_api.get("total_api_per_conv")
        )
        t_api_ctx = (
            tgt_api["context_per_conv"]
            if tgt_api.get("context_per_conv") is not None
            else tgt_api.get("total_api_per_conv")
        )
        print_row(
            "API Context / Conv (Ground Truth)",
            b_api_ctx,
            t_api_ctx,
            lower_is_better=True,
            is_significant=sig_api_context,
        )
        print_row(
            "API Fresh Input / Conv",
            base_api.get("fresh_input_per_conv"),
            tgt_api.get("fresh_input_per_conv"),
            lower_is_better=True,
            is_significant=sig_api_fresh,
        )
        print("-" * 78)
        print_row(
            "Median Tokens / Conversation",
            baseline_summary["median_tokens_per_conv"],
            target_summary["median_tokens_per_conv"],
            lower_is_better=True,
            is_significant=sig_median_tok,
        )
        print_row(
            "Mean Tokens / Conversation",
            baseline_summary["tokens_per_conv"],
            target_summary["tokens_per_conv"],
            lower_is_better=None,
            custom_tag="VOLUME",
        )
        print_row(
            "P90 Tokens / Conversation",
            baseline_summary["p90_tokens_per_conv"],
            target_summary["p90_tokens_per_conv"],
            lower_is_better=None,
            custom_tag="NOISE",
        )
        print_row(
            "Est. Tokens / User Turn",
            baseline_summary["tokens_per_turn"],
            target_summary["tokens_per_turn"],
            lower_is_better=None,
            custom_tag="TURNS_RATIO",
        )
        print("-" * 78)

        summary_payload = {
            "audit_timestamp": datetime.now().isoformat(),
            "platform": platform.system(),
            "mode": "comparative",
            "include_subagents": include_subagents,
            "interactive_conversations": len(interactive_convs_all),
            "subagent_or_headless_conversations": len(subagent_convs_all),
            "total_api_tokens_including_subagents": total_api_tokens_incl_subagents,
            "subagent_summary": subagent_summary_all,
            "since_filter": since_dt.isoformat() if since_dt else None,
            "baseline_since_filter": baseline_since_dt.isoformat()
            if baseline_since_dt
            else None,
            "until_filter": until_dt.isoformat() if until_dt else None,
            "comparison": {
                "target_window": target_summary,
                "baseline_window": baseline_summary,
                "baseline": baseline_summary,
                "target_subagent_summary": target_subagent_summary,
                "baseline_subagent_summary": baseline_subagent_summary,
                "target_total_api_tokens_including_subagents": _total_api_tokens_for_convs(
                    target_all
                ),
                "baseline_total_api_tokens_including_subagents": _total_api_tokens_for_convs(
                    baseline_all
                ),
                "bootstrap_significance_tests": {
                    "unit_of_analysis": "conversation",
                    "iterations": 1000,
                    "failure_rate": {
                        "p_value": round(p_fail, 4),
                        "significant": sig_fail,
                    },
                    "friction_loops": {
                        "p_value": round(p_friction, 4),
                        "significant": sig_friction,
                    },
                    "median_tokens": {
                        "p_value": round(p_median_tok, 4),
                        "significant": sig_median_tok,
                    },
                    "unmodified_overlap": {
                        "p_value": round(p_unmod_overlap, 4),
                        "significant": sig_unmod_overlap,
                    },
                    "unbounded_views": {
                        "p_value": round(p_unbounded, 4),
                        "significant": sig_unbounded,
                    },
                    "prompt_cache_hit": {
                        "p_value": round(p_cache, 4),
                        "significant": sig_cache,
                    },
                    "api_context": {
                        "p_value": round(p_api_context, 4),
                        "significant": sig_api_context,
                    },
                    "api_input_tokens": {
                        "p_value": round(p_api_fresh, 4),
                        "significant": sig_api_fresh,
                    },
                },
            },
        }
    else:
        primary_convs = (
            all_convs
            if (include_subagents or include_conv_list)
            else interactive_convs_all
        )
        if max_conversations and max_conversations > 0:
            primary_convs = primary_convs[:max_conversations]
        summary = calculate_cohort_summary(
            primary_convs, installed_customizations=installed_customizations
        )
        subagent_summary = calculate_cohort_summary(
            subagent_convs_all, installed_customizations=installed_customizations
        )
        print(
            f"\nParsed Active Conversations: {len(interactive_convs_all)} interactive "
            f"(+ {len(subagent_convs_all)} subagent/headless, {summary['conversations']} in primary summary, "
            f"out of {total_candidates} matching candidates)"
        )
        print(f"Total Commands Executed: {summary['commands']}")
        print(
            f"True Command Failures: {summary['failures']} ({summary['failure_rate_pct']:.2f}% true failure rate)"
        )
        print(
            f"PreToolUse Hook Denials: {summary['hook_denials']['total']} "
            f"({summary['hook_denials']['per_100_tool_calls']:.2f} per 100 tool calls)"
        )
        print(f"Total Incident Chains: {summary['total_incidents']}")
        print(f"High-Friction Loops: {summary['high_friction_count']}")
        print(
            f"Unbounded View Ratio: {summary['unbounded_view_pct']}% ({summary['unbounded_views']}/{summary['file_views']})"
        )
        print(f"Estimated Tokens / Conversation: {summary['tokens_per_conv']}")
        print(f"Estimated Tokens / User Turn: {summary['tokens_per_turn']}")

        print("\nFailures by Category:")
        for cat, count in sorted(
            summary["failures_by_category"].items(), key=lambda x: x[1], reverse=True
        ):
            pct = (count / summary["failures"] * 100) if summary["failures"] else 0
            print(f"  - {cat}: {count} ({pct:.1f}%)")

        print("\nFailures by Repository:")
        for repo, count in sorted(
            summary["failures_by_repo"].items(), key=lambda x: x[1], reverse=True
        )[:10]:
            print(f"  - {Path(repo).name}: {count} failures")

        summary_payload = {
            "audit_timestamp": datetime.now().isoformat(),
            "platform": platform.system(),
            "mode": "standard",
            "include_subagents": include_subagents,
            "interactive_conversations": len(interactive_convs_all),
            "subagent_or_headless_conversations": len(subagent_convs_all),
            "total_api_tokens_including_subagents": total_api_tokens_incl_subagents,
            "subagent_summary": subagent_summary,
            "since_filter": since_dt.isoformat() if since_dt else None,
            "baseline_since_filter": baseline_since_dt.isoformat()
            if baseline_since_dt
            else None,
            "target_repo": target_repo,
            "exclude_filter": exclude_list,
            **summary,
        }

    if include_conv_list:
        summary_payload["per_conversation"] = {
            c["id"]: calculate_cohort_summary(
                [c], installed_customizations=installed_customizations
            )
            for c in all_convs
        }

    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(summary_payload, f, indent=2)

    print(f"\nAudit complete. Structured summary written to: {out_file}")
    if print_summary:
        print("\n=== STRUCTURED SUMMARY JSON ===")
        print(json.dumps(summary_payload, indent=2))
    return out_file


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Trajectory Efficiency Auditor for Antigravity"
    )
    parser.add_argument(
        "output_dir", nargs="?", default=None, help="Directory to save summary json"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=100,
        help="Max recent conversations to parse (default 100)",
    )
    parser.add_argument(
        "--all", action="store_true", help="Parse all conversations without limit"
    )
    parser.add_argument(
        "--since",
        type=str,
        default=None,
        help="Filter to conversations on or after date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--until",
        type=str,
        default=None,
        help="Filter to conversations on or before date/timestamp (YYYY-MM-DD or ISO)",
    )
    parser.add_argument(
        "--repo", type=str, default=None, help="Filter to specific repository substring"
    )
    parser.add_argument(
        "--exclude",
        type=str,
        default=None,
        help="Comma-separated repository names to exclude",
    )
    parser.add_argument(
        "--exclude-conv",
        type=str,
        default=None,
        help="Comma-separated conversation IDs to exclude from audit",
    )
    parser.add_argument(
        "--conv",
        type=str,
        default=None,
        help="Comma-separated conversation IDs to audit exclusively (implies --include-audit-sessions for named IDs)",
    )
    parser.add_argument(
        "--baseline-since",
        type=str,
        default=None,
        help="Lower date bound for baseline cohort in --compare mode (YYYY-MM-DD or ISO)",
    )
    parser.add_argument(
        "--include-audit-sessions",
        action="store_true",
        default=False,
        help="Include self and audit/meta-evaluation sessions (default: excluded)",
    )
    parser.add_argument(
        "--include-subagents",
        action="store_true",
        default=False,
        help="Include subagent/headless sessions (user_turns == 0) in primary metrics (default: separated into subagent_summary)",
    )
    parser.add_argument(
        "--inventory-only",
        action="store_true",
        help="Discover repositories and date boundaries rapidly without parsing transcripts",
    )
    parser.add_argument(
        "--compare",
        action="store_true",
        help="Compare target window against baseline history and compute efficiency gains",
    )
    parser.add_argument(
        "--print-summary",
        action="store_true",
        help="Print structured JSON summary to stdout after audit completion",
    )
    args = parser.parse_args()

    if args.inventory_only:
        run_inventory(args.output_dir)
    else:
        conv_limit = None if args.all else args.limit
        run_audit(
            output_dir=args.output_dir,
            max_conversations=conv_limit,
            since_date=args.since,
            until_date=args.until,
            target_repo=args.repo,
            exclude_repo=args.exclude,
            exclude_conv=args.exclude_conv,
            include_conv=args.conv,
            baseline_since_date=args.baseline_since,
            auto_exclude_audit=not args.include_audit_sessions,
            compare_mode=args.compare,
            print_summary=args.print_summary,
            include_subagents=args.include_subagents,
        )
