#!/usr/bin/env python3
"""Unit tests for improve-agent-efficiency and public-repo-safety skills."""

import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
EFFICIENCY_SCRIPTS = REPO_ROOT / "skills" / "improve-agent-efficiency" / "scripts"
SAFETY_SCRIPTS = REPO_ROOT / "skills" / "public-repo-safety" / "scripts"

sys.path.insert(0, str(EFFICIENCY_SCRIPTS))
sys.path.insert(0, str(SAFETY_SCRIPTS))

import audit_trajectories  # noqa: E402
import check_repo_safety  # noqa: E402
import probe_environment  # noqa: E402


class TestAuditTrajectories(unittest.TestCase):
    def test_parses_antigravity_2_0_active_workspaces_block(self):
        """Antigravity 2.0 multi-line Active Workspaces block should resolve repo_path."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_dir = tmp_path / "my-cool-repo"
            (repo_dir / ".git").mkdir(parents=True)

            brain_dir = tmp_path / "brain"
            conv_dir = brain_dir / "conv-agy2" / ".system_generated" / "logs"
            conv_dir.mkdir(parents=True)
            tpath = conv_dir / "transcript_full.jsonl"

            steps = [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "created_at": "2026-10-15T10:00:00Z",
                    "content": (
                        "<user_information>\n"
                        "The USER's OS version is mac.\n"
                        "Active Workspaces:\n"
                        f"- {repo_dir}\n"
                        f"Command Working Directory: {repo_dir}\n"
                        "</user_information>\n"
                        "<USER_REQUEST>Check status</USER_REQUEST>"
                    ),
                },
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-10-15T10:00:05Z",
                    "content": "Here is the status.",
                    "thinking": "Thinking...",
                    "tool_calls": [],
                },
            ]
            tpath.write_text(
                "\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8"
            )

            candidate_repos = {
                audit_trajectories.norm_path(str(repo_dir)): str(repo_dir.resolve())
            }
            convs, _ = audit_trajectories.parse_conversations(
                brain_dirs=[brain_dir],
                candidate_repos=candidate_repos,
                max_conversations=10,
            )
            self.assertEqual(len(convs), 1)
            self.assertEqual(convs[0]["repo_path"], str(repo_dir.resolve()))

    def test_limit_applied_after_repo_filter(self):
        """--limit should not starve --repo when newer conversations belong to another repo."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_a = tmp_path / "repo-alpha"
            repo_b = tmp_path / "repo-beta"
            (repo_a / ".git").mkdir(parents=True)
            (repo_b / ".git").mkdir(parents=True)

            brain_dir = tmp_path / "brain"
            base_time = datetime(2026, 10, 10, 12, 0, 0)

            # Create 1 older conversation for repo-alpha and 5 newer conversations for repo-beta
            for idx in range(6):
                is_alpha = idx == 0
                target_repo = repo_a if is_alpha else repo_b
                conv_id = f"conv-{idx}"
                log_dir = brain_dir / conv_id / ".system_generated" / "logs"
                log_dir.mkdir(parents=True)
                dt_str = (base_time + timedelta(hours=idx)).isoformat() + "Z"
                step = {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "created_at": dt_str,
                    "content": f"<user_information>\nActive Workspaces:\n- {target_repo}\n</user_information>\n<USER_REQUEST>Work on project</USER_REQUEST>",
                }
                (log_dir / "transcript_full.jsonl").write_text(
                    json.dumps(step) + "\n", encoding="utf-8"
                )

            candidate_repos = {
                audit_trajectories.norm_path(str(repo_a)): str(repo_a.resolve()),
                audit_trajectories.norm_path(str(repo_b)): str(repo_b.resolve()),
            }
            convs, _ = audit_trajectories.parse_conversations(
                brain_dirs=[brain_dir],
                candidate_repos=candidate_repos,
                max_conversations=2,
                target_repo="repo-alpha",
            )
            self.assertEqual(len(convs), 1)
            self.assertIn("repo-alpha", convs[0]["repo_path"])

    def test_parallel_run_command_steps_paired_beyond_window_of_three(self):
        """Parallel run_command calls with interleaved steps should still capture exit codes."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain_dir = tmp_path / "brain"
            log_dir = brain_dir / "conv-parallel" / ".system_generated" / "logs"
            log_dir.mkdir(parents=True)

            steps = [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "created_at": "2026-10-15T10:00:00Z",
                    "content": "<USER_REQUEST>Run parallel checks</USER_REQUEST>",
                },
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "",
                    "tool_calls": [
                        {
                            "name": "view_file",
                            "args": {
                                "AbsolutePath": "/tmp/a.txt",
                                "StartLine": 1,
                                "EndLine": 5,
                            },
                        },
                        {
                            "name": "view_file",
                            "args": {
                                "AbsolutePath": "/tmp/b.txt",
                                "StartLine": 1,
                                "EndLine": 5,
                            },
                        },
                        {
                            "name": "view_file",
                            "args": {
                                "AbsolutePath": "/tmp/c.txt",
                                "StartLine": 1,
                                "EndLine": 5,
                            },
                        },
                        {
                            "name": "view_file",
                            "args": {
                                "AbsolutePath": "/tmp/d.txt",
                                "StartLine": 1,
                                "EndLine": 5,
                            },
                        },
                        {
                            "name": "run_command",
                            "args": {"CommandLine": "false_cmd", "Cwd": "/tmp"},
                        },
                    ],
                },
                {
                    "step_index": 2,
                    "type": "EPHEMERAL_MESSAGE",
                    "content": "[ACTIVE SKILLS LOADED: x]",
                },
                {"step_index": 3, "type": "TOOL_RESPONSE", "content": "file a"},
                {"step_index": 4, "type": "TOOL_RESPONSE", "content": "file b"},
                {"step_index": 5, "type": "TOOL_RESPONSE", "content": "file c"},
                {"step_index": 6, "type": "TOOL_RESPONSE", "content": "file d"},
                {
                    "step_index": 7,
                    "type": "TOOL_RESPONSE",
                    "content": "The command exited with code 127.\nOutput:\ncommand not found: false_cmd",
                },
            ]
            (log_dir / "transcript_full.jsonl").write_text(
                "\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8"
            )

            convs, _ = audit_trajectories.parse_conversations(
                brain_dirs=[brain_dir],
                candidate_repos={},
                max_conversations=10,
            )
            self.assertEqual(len(convs), 1)
            cmds = convs[0]["commands"]
            self.assertEqual(len(cmds), 1)
            self.assertEqual(cmds[0]["exit_code"], 127)
            self.assertTrue(cmds[0]["is_failed"])

    def test_inventory_discovers_transcript_full_and_created_at(self):
        """run_inventory should find sessions with only transcript_full.jsonl and use created_at."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain_dir = tmp_path / "brain"
            log_dir = brain_dir / "conv-full-only" / ".system_generated" / "logs"
            log_dir.mkdir(parents=True)
            tpath = log_dir / "transcript_full.jsonl"
            tpath.write_text(
                json.dumps(
                    {
                        "step_index": 0,
                        "created_at": "2026-01-15T08:30:00Z",
                        "type": "USER_INPUT",
                    }
                )
                + "\n",
                encoding="utf-8",
            )

            out_dir = tmp_path / "out"
            with (
                mock.patch.object(
                    audit_trajectories, "locate_antigravity_dir", return_value=tmp_path
                ),
                mock.patch.object(
                    audit_trajectories,
                    "locate_brain_directories",
                    return_value=[brain_dir],
                ),
                mock.patch.object(
                    audit_trajectories,
                    "locate_ide_workspace_storage",
                    return_value=None,
                ),
                mock.patch.object(
                    audit_trajectories, "discover_git_repositories", return_value={}
                ),
            ):
                inv_file = audit_trajectories.run_inventory(str(out_dir))
                data = json.loads(inv_file.read_text(encoding="utf-8"))
                self.assertEqual(data["total_conversations"], 1)
                self.assertTrue(data["earliest_session"].startswith("2026-01-15"))

    def test_dead_pooled_z_test_and_hardcoded_uuid_removed(self):
        """is_statistically_significant (prohibited pooled z-test) and hardcoded UUID should not exist."""
        self.assertFalse(hasattr(audit_trajectories, "is_statistically_significant"))
        src = (EFFICIENCY_SCRIPTS / "audit_trajectories.py").read_text(encoding="utf-8")
        self.assertNotIn("9594bcbb-d8fb-4482-bb7d-3e80af28a13e", src)

    def test_discover_git_repositories_scans_home_direct_children(self):
        """discover_git_repositories should find git repositories directly under Path.home()."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_home = Path(tmp)
            direct_repo = tmp_home / "my-home-repo"
            (direct_repo / ".git").mkdir(parents=True)
            with (
                mock.patch.object(Path, "home", return_value=tmp_home),
                mock.patch("os.getcwd", return_value=str(tmp_home)),
            ):
                repos = audit_trajectories.discover_git_repositories([], tmp_home)
                repo_names = [Path(p).name for p in repos.values()]
                self.assertIn("my-home-repo", repo_names)

    def test_mixed_case_active_workspace_is_extracted(self):
        """parse_conversations should extract workspace paths from mixed-case 'Active Workspace is' lines."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_dir = tmp_path / "MixedCaseRepo"
            (repo_dir / ".git").mkdir(parents=True)

            brain_dir = tmp_path / "brain"
            c_dir = brain_dir / "conv-mixed" / ".system_generated" / "logs"
            c_dir.mkdir(parents=True)
            step = {
                "type": "USER_INPUT",
                "source": "USER_EXPLICIT",
                "created_at": "2026-04-01T10:00:00Z",
                "content": f"<user_information>\nThe USER's Active Workspace is {repo_dir}.\n</user_information>",
            }
            (c_dir / "transcript.jsonl").write_text(
                json.dumps(step) + "\n", encoding="utf-8"
            )

            norm_repo = audit_trajectories.norm_path(str(repo_dir))
            candidate_repos = {norm_repo: str(repo_dir)}

            convs, _ = audit_trajectories.parse_conversations(
                [brain_dir], candidate_repos, max_conversations=10
            )
            self.assertEqual(len(convs), 1)
            self.assertEqual(convs[0]["repo_path"], str(repo_dir))

    def test_compare_mode_caps_each_cohort_at_max_conversations(self):
        """In compare_mode, parse_conversations should cap target and baseline cohorts separately at max_conversations."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain_dir = tmp_path / "brain"

            # Create 3 target sessions (>= 2026-04-10) and 3 baseline sessions (< 2026-04-10)
            sessions = [
                ("target-1", "2026-04-12T10:00:00Z"),
                ("target-2", "2026-04-11T10:00:00Z"),
                ("target-3", "2026-04-10T12:00:00Z"),
                ("base-1", "2026-04-09T10:00:00Z"),
                ("base-2", "2026-04-08T10:00:00Z"),
                ("base-3", "2026-04-07T10:00:00Z"),
            ]
            for cid, ts in sessions:
                c_dir = brain_dir / cid / ".system_generated" / "logs"
                c_dir.mkdir(parents=True)
                step = {
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "created_at": ts,
                    "content": "hello",
                }
                (c_dir / "transcript.jsonl").write_text(
                    json.dumps(step) + "\n", encoding="utf-8"
                )

            since_dt = datetime(2026, 4, 10)
            convs, _ = audit_trajectories.parse_conversations(
                [brain_dir],
                {},
                max_conversations=2,
                since_dt=since_dt,
                compare_mode=True,
            )
            target_parsed = [c for c in convs if c["dt"] >= since_dt]
            base_parsed = [c for c in convs if c["dt"] < since_dt]
            self.assertEqual(len(target_parsed), 2)
            self.assertEqual(len(base_parsed), 2)

    def test_auto_exclude_audit_requires_action_evidence(self):
        """auto_exclude_audit should only exclude sessions with executed audit commands or explicit skill triggers, not mere text mentions."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain_dir = tmp_path / "brain"

            # Session A: Mentions audit_trajectories.py in prompt and tool response (e.g. code review/view_file), but does not execute audit command
            dir_a = brain_dir / "conv-mention-only" / ".system_generated" / "logs"
            dir_a.mkdir(parents=True)
            steps_a = [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "created_at": "2026-04-12T10:00:00Z",
                    "content": "Can you review scripts/audit_trajectories.py for me?",
                },
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-04-12T10:00:05Z",
                    "content": "Sure, viewing audit_trajectories.py",
                    "tool_calls": [
                        {
                            "name": "view_file",
                            "args": {"AbsolutePath": "/path/to/audit_trajectories.py"},
                        }
                    ],
                },
                {
                    "step_index": 2,
                    "type": "TOOL_RESPONSE",
                    "content": "def run_audit():\n    trajectory_audit_summary = {}",
                },
            ]
            (dir_a / "transcript.jsonl").write_text(
                "\n".join(json.dumps(s) for s in steps_a) + "\n", encoding="utf-8"
            )

            # Session B: Executes audit_trajectories.py via run_command
            dir_b = brain_dir / "conv-audit-action" / ".system_generated" / "logs"
            dir_b.mkdir(parents=True)
            steps_b = [
                {
                    "step_index": 0,
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "created_at": "2026-04-12T10:05:00Z",
                    "content": "Please run the audit",
                },
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-04-12T10:05:05Z",
                    "content": "Running trajectory audit...",
                    "tool_calls": [
                        {
                            "name": "run_command",
                            "args": {
                                "CommandLine": "python3 skills/improve-agent-efficiency/scripts/audit_trajectories.py"
                            },
                        }
                    ],
                },
            ]
            (dir_b / "transcript.jsonl").write_text(
                "\n".join(json.dumps(s) for s in steps_b) + "\n", encoding="utf-8"
            )

            convs, _ = audit_trajectories.parse_conversations(
                [brain_dir],
                {},
                max_conversations=10,
                auto_exclude_audit=True,
            )
            # Session A is preserved (not an audit session); Session B is excluded
            parsed_ids = [c["id"] for c in convs]
            self.assertIn("conv-mention-only", parsed_ids)
            self.assertNotIn("conv-audit-action", parsed_ids)

    def test_comparative_bootstrap_api_context_excludes_model_output(self):
        """In comparative mode, the api_context bootstrap test should resample fresh input + cache read, excluding output tokens."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain_dir = tmp_path / "brain"
            out_dir = tmp_path / "out"
            out_dir.mkdir()

            # Create 15 target sessions (>= 2026-04-10) and 15 baseline sessions (< 2026-04-10)
            # to satisfy min_samples=15 and exercise full bootstrap resampling
            for k in range(15):
                dir_t = brain_dir / f"conv-target-{k}" / ".system_generated" / "logs"
                dir_t.mkdir(parents=True)
                steps_t = [
                    {
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": f"2026-04-12T10:{k:02d}:00Z",
                        "content": "Hello",
                    },
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": f"2026-04-12T10:{k:02d}:05Z",
                        "content": "Done",
                        "input_tokens": 100,
                        "cache_read_tokens": 200,
                        "output_tokens": 50,
                    },
                ]
                (dir_t / "transcript.jsonl").write_text(
                    "\n".join(json.dumps(s) for s in steps_t) + "\n", encoding="utf-8"
                )

                dir_b = brain_dir / f"conv-baseline-{k}" / ".system_generated" / "logs"
                dir_b.mkdir(parents=True)
                steps_b = [
                    {
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": f"2026-04-08T10:{k:02d}:00Z",
                        "content": "Hello",
                    },
                    {
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "created_at": f"2026-04-08T10:{k:02d}:05Z",
                        "content": "Done",
                        "input_tokens": 300,
                        "cache_read_tokens": 400,
                        "output_tokens": 70,
                    },
                ]
                (dir_b / "transcript.jsonl").write_text(
                    "\n".join(json.dumps(s) for s in steps_b) + "\n", encoding="utf-8"
                )

            captured_calls = []
            orig_bootstrap = audit_trajectories.bootstrap_conversation_diff

            def tracking_bootstrap(t_arr, b_arr, **kwargs):
                captured_calls.append((t_arr, b_arr, kwargs.get("stat_fn")))
                return orig_bootstrap(t_arr, b_arr, **kwargs)

            with (
                mock.patch.object(
                    audit_trajectories,
                    "locate_brain_directories",
                    return_value=[brain_dir],
                ),
                mock.patch.object(
                    audit_trajectories, "discover_git_repositories", return_value={}
                ),
                mock.patch.object(
                    audit_trajectories,
                    "bootstrap_conversation_diff",
                    side_effect=tracking_bootstrap,
                ),
                mock.patch("sys.stdout", io.StringIO()),
            ):
                out_file = audit_trajectories.run_audit(
                    output_dir=str(out_dir),
                    since_date="2026-04-10",
                    compare_mode=True,
                )
                payload = json.loads(Path(out_file).read_text(encoding="utf-8"))
                boot_tests = payload["comparison"]["bootstrap_significance_tests"]
                self.assertIn("api_context", boot_tests)

                # Check captured bootstrap call for api_context:
                # Should resample t_api_context = [100 + 200 = 300] * 15 and b_api_context = [300 + 400 = 700] * 15
                # NOT [350] or [770] which include model output
                matching_calls = [
                    (t, b)
                    for t, b, fn in captured_calls
                    if t == [300] * 15 and b == [700] * 15
                ]
                self.assertEqual(len(matching_calls), 1)

                # Resampling was performed and yielded a significant result
                self.assertTrue(boot_tests["api_context"]["significant"])
                self.assertEqual(boot_tests["api_context"]["p_value"], 0.0)

    def test_auto_exclude_audit_detects_actions_after_line_25_and_arguments_key(self):
        """auto_exclude_audit should detect audit actions after line 25 and handle tool_calls using 'arguments'."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain_dir = tmp_path / "brain"

            # Session 1: 30 normal conversation steps, then step 31 executes audit_trajectories.py
            dir_1 = brain_dir / "conv-late-audit" / ".system_generated" / "logs"
            dir_1.mkdir(parents=True)
            steps_1 = [
                {
                    "step_index": idx,
                    "type": "USER_INPUT" if idx % 2 == 0 else "PLANNER_RESPONSE",
                    "source": "USER_EXPLICIT" if idx % 2 == 0 else "MODEL",
                    "created_at": f"2026-04-12T10:{idx:02d}:00Z",
                    "content": f"Step {idx}",
                }
                for idx in range(30)
            ]
            steps_1.append(
                {
                    "step_index": 30,
                    "type": "PLANNER_RESPONSE",
                    "created_at": "2026-04-12T10:30:05Z",
                    "content": "Running audit now...",
                    "tool_calls": [
                        {
                            "name": "run_command",
                            "arguments": {
                                "CommandLine": "python3 skills/improve-agent-efficiency/scripts/audit_trajectories.py"
                            },
                        }
                    ],
                }
            )
            (dir_1 / "transcript.jsonl").write_text(
                "\n".join(json.dumps(s) for s in steps_1) + "\n", encoding="utf-8"
            )

            convs, _ = audit_trajectories.parse_conversations(
                [brain_dir],
                {},
                max_conversations=10,
                auto_exclude_audit=True,
            )
            self.assertEqual(len(convs), 0)

    def test_active_workspaces_takes_precedence_over_command_working_directory(self):
        """Workspace entries under 'Active Workspaces:' should take precedence over 'Command Working Directory:'."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws_dir = tmp_path / "primary-workspace"
            cwd_dir = tmp_path / "scratch-cwd"
            (ws_dir / ".git").mkdir(parents=True)
            (cwd_dir / ".git").mkdir(parents=True)

            brain_dir = tmp_path / "brain"
            c_dir = brain_dir / "conv-order-test" / ".system_generated" / "logs"
            c_dir.mkdir(parents=True)
            content = (
                "<user_information>\n"
                "The USER's OS version is mac.\n"
                f"Command Working Directory: {cwd_dir}\n"
                "Active Workspaces:\n"
                f"- {ws_dir}\n"
                "</user_information>\n"
            )
            step = {
                "type": "USER_INPUT",
                "source": "USER_EXPLICIT",
                "created_at": "2026-04-01T10:00:00Z",
                "content": content,
            }
            (c_dir / "transcript.jsonl").write_text(
                json.dumps(step) + "\n", encoding="utf-8"
            )

            norm_ws = audit_trajectories.norm_path(str(ws_dir))
            norm_cwd = audit_trajectories.norm_path(str(cwd_dir))
            candidate_repos = {norm_ws: str(ws_dir), norm_cwd: str(cwd_dir)}

            convs, _ = audit_trajectories.parse_conversations(
                [brain_dir], candidate_repos, max_conversations=10
            )
            self.assertEqual(len(convs), 1)
            self.assertEqual(convs[0]["repo_path"], str(ws_dir))

    def test_command_working_directory_attributed_when_active_workspaces_empty(self):
        """When 'Active Workspaces:' is present but empty, 'Command Working Directory:' should be attributed."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cwd_dir = tmp_path / "scratch-cwd"
            (cwd_dir / ".git").mkdir(parents=True)

            brain_dir = tmp_path / "brain"
            c_dir = brain_dir / "conv-empty-ws-test" / ".system_generated" / "logs"
            c_dir.mkdir(parents=True)
            content = (
                "<user_information>\n"
                "The USER's OS version is mac.\n"
                "Active Workspaces:\n"
                f"Command Working Directory: {cwd_dir}\n"
                "</user_information>\n"
            )
            step = {
                "type": "USER_INPUT",
                "source": "USER_EXPLICIT",
                "created_at": "2026-04-01T10:00:00Z",
                "content": content,
            }
            (c_dir / "transcript.jsonl").write_text(
                json.dumps(step) + "\n", encoding="utf-8"
            )

            norm_cwd = audit_trajectories.norm_path(str(cwd_dir))
            candidate_repos = {norm_cwd: str(cwd_dir)}

            convs, _ = audit_trajectories.parse_conversations(
                [brain_dir], candidate_repos, max_conversations=10
            )
            self.assertEqual(len(convs), 1)
            self.assertEqual(convs[0]["repo_path"], str(cwd_dir))


class TestProbeEnvironment(unittest.TestCase):
    def test_probe_python_environment_does_not_pollute_stdout(self):
        """probe_python_environment should test encoding without writing garbage to stdout."""
        buf = io.StringIO()
        with mock.patch("sys.stdout", buf):
            info = probe_environment.probe_python_environment()
        self.assertEqual(buf.getvalue(), "")
        self.assertTrue(info["stdout_test_passed"])

    def test_probe_host_binaries_includes_modern_antigravity_tools(self):
        """probe_host_binaries should probe python3, uv, fd, jq, and agy."""
        bins = probe_environment.probe_host_binaries()
        for tool in ("python3", "uv", "fd", "jq", "agy"):
            self.assertIn(tool, bins, f"Expected {tool} in probed binaries")

    def test_probe_rule_budget_discrepancies(self):
        """probe_global_configuration_discrepancies should flag rule files exceeding 24,000 bytes."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_home = Path(tmp)
            cfg_dir = tmp_home / ".gemini" / "config"
            cfg_dir.mkdir(parents=True)
            oversized_gemini = cfg_dir / "GEMINI.md"
            oversized_gemini.write_text("x" * 25000, encoding="utf-8")

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies({})
                types = [d["type"] for d in res["discrepancies"]]
                self.assertIn("rule_file_over_24kb_cap", types)

    def test_probe_discovers_root_gemini_and_rules_without_config_gemini(self):
        """probe_global_configuration_discrepancies should audit ~/.gemini/GEMINI.md and rules/*.md even if ~/.gemini/config/GEMINI.md is absent."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_home = Path(tmp)
            with mock.patch.object(Path, "home", return_value=tmp_home):
                empty_res = probe_environment.probe_global_configuration_discrepancies(
                    {}
                )
                self.assertFalse(empty_res["config_found"])
                self.assertEqual(empty_res["total_rule_bytes"], 0)
                self.assertEqual(empty_res["estimated_rule_tokens"], 0)

            gemini_dir = tmp_home / ".gemini"
            rules_dir = gemini_dir / "config" / "rules"
            rules_dir.mkdir(parents=True)
            custom_rule = rules_dir / "custom.md"
            custom_rule.write_text("b" * 400, encoding="utf-8")

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res_rules_only = (
                    probe_environment.probe_global_configuration_discrepancies({})
                )
                self.assertTrue(res_rules_only["config_found"])
                self.assertEqual(res_rules_only["config_path"], str(custom_rule))

            (gemini_dir / "GEMINI.md").write_text("a" * 400, encoding="utf-8")
            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies({})
                self.assertTrue(res["config_found"])
                self.assertEqual(res["total_rule_bytes"], 800)

    def test_run_probe_creates_missing_output_dir(self):
        """run_probe should create missing parent directories for output_dir."""
        with tempfile.TemporaryDirectory() as tmp:
            nested_out = Path(tmp) / "nested" / "dir" / "out"
            with mock.patch("sys.stdout", io.StringIO()):
                probe_environment.run_probe(str(nested_out))
            self.assertTrue((nested_out / "host_environment_probe.json").exists())

    def test_probe_antigravity_2_0_rule_budgets_and_includes(self):
        """Rule audit expands @[label](path) includes, excludes model_decision from defaultRulesBudget, includes enabled plugin/workspace rules, and flags standalone frontmatter."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_home = Path(tmp) / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            rules_dir = cfg_dir / "rules"
            rules_dir.mkdir(parents=True)

            # 1. @[label](path) include expansion pushes small rule over 24,000-byte cap
            inc_target = rules_dir / "fragments" / "big_part.txt"
            inc_target.parent.mkdir(parents=True)
            inc_target.write_text("X" * 24500, encoding="utf-8")
            (cfg_dir / "GEMINI.md").write_text(
                "---\ntrigger: model_decision\n---\n# Header\n@[part](rules/fragments/big_part.txt)\n",
                encoding="utf-8",
            )

            # 2. Conditional rule (model_decision) vs always_on rule budget separation:
            # 80,000 bytes (~20,000 tokens) across four conditional rules (<24KB each)
            # must NOT push the always-on budget over 20,000 tokens, whereas standalone
            # GEMINI.md remains always-on despite its unsupported trigger: model_decision frontmatter.
            for idx in range(4):
                (rules_dir / f"cond_{idx}.md").write_text(
                    "---\ntrigger: model_decision\ndescription: domain rule\n---\n"
                    + ("c" * 20000),
                    encoding="utf-8",
                )
            always_text = "---\ntrigger: always_on\n---\n" + ("a" * 4000)
            (rules_dir / "always.md").write_text(always_text, encoding="utf-8")

            # 3. Enabled plugin rule counted, disabled plugin rule skipped, builtin plugin rule exempt
            (cfg_dir / "config.json").write_text(
                json.dumps({"plugins": {"off-plug": {"enabled": False}}}),
                encoding="utf-8",
            )
            on_plug = cfg_dir / "plugins" / "on-plug" / "rules"
            on_plug.mkdir(parents=True)
            (on_plug.parent / "plugin.json").write_text(
                '{"name": "on-plug"}', encoding="utf-8"
            )
            (on_plug / "AGENTS.md").write_text("p" * 1000, encoding="utf-8")

            off_plug = cfg_dir / "plugins" / "off-plug" / "rules"
            off_plug.mkdir(parents=True)
            (off_plug.parent / "plugin.json").write_text(
                '{"name": "off-plug"}', encoding="utf-8"
            )
            (off_plug / "AGENTS.md").write_text("z" * 23000, encoding="utf-8")

            builtin_plug = (
                tmp_home
                / ".gemini"
                / "antigravity"
                / "builtin"
                / "plugins"
                / "core"
                / "rules"
            )
            builtin_plug.mkdir(parents=True)
            (builtin_plug / "AGENTS.md").write_text("b" * 90000, encoding="utf-8")

            # 4. Workspace rules walking from subdirectory up to git root
            ws_root = Path(tmp) / "ws"
            (ws_root / ".git").mkdir(parents=True)
            (ws_root / "AGENTS.md").write_text("w" * 800, encoding="utf-8")
            (ws_root / ".agents" / "rules").mkdir(parents=True)
            team_text = "---\ntrigger: always_on\n---\n" + ("t" * 400)
            (ws_root / ".agents" / "rules" / "team.md").write_text(
                team_text, encoding="utf-8"
            )
            ws_sub = ws_root / "packages" / "web"
            ws_sub.mkdir(parents=True)

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies(
                    {}, workspace_dir=str(ws_sub)
                )

            disc_types = [d["type"] for d in res["discrepancies"]]
            self.assertIn("rule_file_over_24kb_cap", disc_types)
            self.assertIn("standalone_rule_frontmatter_unsupported", disc_types)
            # Conditional rules (~80KB) + builtin (~90KB) + disabled (~23KB) must NOT push always-on budget over 20,000 tokens!
            self.assertNotIn("aggregate_rules_over_token_budget", disc_types)
            self.assertGreater(res["conditional_rule_bytes"], 75000)
            # Exact always-on byte total: GEMINI.md (capped over 24,000 -> 24,001) + always.md + on-plug/AGENTS.md (1000) + ws/AGENTS.md (800) + team.md
            expected_always_on = (
                (probe_environment.RULE_FILE_BYTE_CAP + 1)
                + len(always_text.encode("utf-8"))
                + 1000
                + 800
                + len(team_text.encode("utf-8"))
            )
            self.assertEqual(res["always_on_rule_bytes"], expected_always_on)
            self.assertEqual(
                res["estimated_rule_tokens"], round(expected_always_on / 4)
            )

    def test_probe_antigravity_2_0_hooks_mcp_and_agents_validation(self):
        """Probe validates hooks.json event shapes/matchers/plugin placement, mcp_config.json SSE/stdio, and custom agent tool collisions."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_home = Path(tmp) / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "GEMINI.md").write_text("# Global rules\n", encoding="utf-8")

            # Global hooks.json with structural & Antigravity 2.0 matcher issues
            (cfg_dir / "hooks.json").write_text(
                json.dumps(
                    {
                        "legacy-fmt": {
                            "PostToolUse": [
                                {
                                    "matcher": "replace_file_content|write_to_file",
                                    "hooks": [{"command": "echo fmt"}],
                                }
                            ],
                            "PreToolUse": [{"command": "echo missing_matcher_wrapper"}],
                            "PreInvocation": [
                                {
                                    "matcher": "*",
                                    "hooks": [{"command": "echo wrong_grouped"}],
                                }
                            ],
                            "SessionStart": [
                                {
                                    "command": 'printf \'{"injectSteps":[{"ephemeralMessage":"hi"}]}\''
                                }
                            ],
                        }
                    }
                ),
                encoding="utf-8",
            )

            # Native plugin placing hooks.json in hooks/hooks.json instead of root
            nat_plug = cfg_dir / "plugins" / "native-plug"
            (nat_plug / ".antigravity-plugin").mkdir(parents=True)
            (nat_plug / ".antigravity-plugin" / "plugin.json").write_text(
                '{"name": "native-plug"}', encoding="utf-8"
            )
            (nat_plug / "hooks").mkdir(parents=True)
            (nat_plug / "hooks" / "hooks.json").write_text("{}", encoding="utf-8")

            # mcp_config.json with deprecated /sse transport & missing stdio binary
            (cfg_dir / "mcp_config.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "legacy-sse": {"url": "https://mcp.example.com/sse"},
                            "missing-bin": {
                                "command": "definitely-not-installed-mcp-xyz123"
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )

            # Custom agent with built-in read_file collision & legacy view_file reference
            agents_dir = cfg_dir / "agents"
            agents_dir.mkdir(parents=True)
            (agents_dir / "broken-auditor.md").write_text(
                "---\nname: broken-auditor\ntools:\n  - read_file\n  - view_file\n---\nAudit code.\n",
                encoding="utf-8",
            )

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies({})

            disc_types = {d["type"] for d in res["discrepancies"]}
            for expected in (
                "legacy_only_hook_matcher",
                "invalid_hook_event_structure",
                "deprecated_ephemeral_message_hook",
                "native_plugin_misplaced_hooks_json",
                "unsupported_mcp_sse_transport",
                "missing_mcp_command_binary",
                "agent_builtin_tool_conflict",
                "agent_legacy_tool_name",
            ):
                self.assertIn(expected, disc_types, f"Missing discrepancy {expected}")

    def test_dec_2026_probe_marketplace_symlinks_manifests_rules_skills_hooks(self):
        """Dec 2026 specs: Marketplace read-only notes, rules.json/agents.json/agent.md/ws mcp_config, modular rule triggers, 24KB skill cap, and plugin hook literal PLUGIN_ROOT."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            (cfg_dir / "rules").mkdir(parents=True)
            (cfg_dir / "skills").mkdir(parents=True)
            (cfg_dir / "plugins").mkdir(parents=True)
            (cfg_dir / "agents").mkdir(parents=True)

            # 1. Standalone GEMINI.md with ONLY description/summary frontmatter is allowed (Dec 4 rules.md)
            standalone_ok = "---\ndescription: Global invariants\nsummary: Core rules\n---\n# Core\n"
            (cfg_dir / "GEMINI.md").write_text(standalone_ok, encoding="utf-8")

            # 2. Marketplace-installed read-only plugin (installedFrom.marketplace) vs local plugin
            (cfg_dir / "config.json").write_text(
                json.dumps(
                    {
                        "plugins": {
                            "coderabbit": {
                                "installedFrom": {
                                    "id": "antigravity-plugins-partners/plugin/coderabbit",
                                    "marketplace": "antigravity-plugins-partners",
                                    "version": "1.3.4",
                                }
                            },
                            "local-kit": {"enabled": True},
                        }
                    }
                ),
                encoding="utf-8",
            )
            mp_plug = cfg_dir / "plugins" / "coderabbit"
            (mp_plug / "agents").mkdir(parents=True)
            (mp_plug / "plugin.json").write_text(
                '{"name": "coderabbit"}', encoding="utf-8"
            )
            (mp_plug / "agents" / "autofix.md").write_text(
                "---\nname: autofix\ntools:\n  - view_file\n  - run_command\n  - send_message\n---\nAutofix.\n",
                encoding="utf-8",
            )
            (mp_plug / "mcp_config.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "mp-legacy-sse": {"url": "https://mp.example.com/sse"}
                        }
                    }
                ),
                encoding="utf-8",
            )

            # Local plugin: ${PLUGIN_ROOT} in mcp_config.json command is flagged (expanded in args/cwd/env, not command),
            # while literal ${PLUGIN_ROOT} in hooks.json command flags plugin_hook_literal_plugin_root.
            loc_plug = cfg_dir / "plugins" / "local-kit"
            (loc_plug / "bin").mkdir(parents=True)
            mcp_bin = loc_plug / "bin" / "server.sh"
            mcp_bin.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
            mcp_bin.chmod(0o755)
            (loc_plug / "plugin.json").write_text(
                json.dumps({"name": "local-kit", "skills": ["./extra-skills"]}),
                encoding="utf-8",
            )
            (loc_plug / "mcp_config.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "local-srv": {"command": "${PLUGIN_ROOT}/bin/server.sh"}
                        }
                    }
                ),
                encoding="utf-8",
            )
            (loc_plug / "hooks.json").write_text(
                json.dumps(
                    {
                        "bad-plugin-hook": {
                            "SessionStart": [
                                {"command": "node ${PLUGIN_ROOT}/scripts/init.mjs"}
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            big_skill_dir = loc_plug / "extra-skills" / "oversized-skill"
            big_skill_dir.mkdir(parents=True)
            (big_skill_dir / "SKILL.md").write_text(
                "---\nname: oversized-skill\ndescription: Too large\n---\n"
                + ("S" * 24500),
                encoding="utf-8",
            )

            # 4. Modular rules: camelCase trigger, YAML-array globs, valid glob & manual triggers (exempt from always_on budget)
            (cfg_dir / "rules" / "bad_camel.md").write_text(
                "---\ntrigger: modelDecision\ndescription: camelCase trigger\n---\nIgnored.\n",
                encoding="utf-8",
            )
            (cfg_dir / "rules" / "bad_globs_list.md").write_text(
                "---\ntrigger: glob\nglobs:\n  - '*.ts'\n---\nBad globs.\n",
                encoding="utf-8",
            )
            glob_rule_text = '---\ntrigger: glob\nglobs: "*.py, *_test.py"\n---\n' + (
                "G" * 10000
            )
            (cfg_dir / "rules" / "valid_glob.md").write_text(
                glob_rule_text, encoding="utf-8"
            )
            manual_rule_text = "---\ntrigger: manual\n---\n" + ("M" * 10000)
            (cfg_dir / "rules" / "valid_manual.md").write_text(
                manual_rule_text, encoding="utf-8"
            )

            # 5. Workspace .agents/AGENTS.md, .agents/rules.json (nested rule), .agents/agents/<name>/agent.md, .agents/agents.json, and .agents/mcp_config.json (httpUrl/sseUrl)
            ws_root = tmp_path / "ws"
            (ws_root / ".git").mkdir(parents=True)
            (ws_root / ".agents" / "rules" / "frontend").mkdir(parents=True)
            dot_agents_md = "D" * 300
            (ws_root / ".agents" / "AGENTS.md").write_text(
                dot_agents_md, encoding="utf-8"
            )
            nested_rule_text = "---\ntrigger: always_on\n---\n" + ("N" * 500)
            (ws_root / ".agents" / "rules" / "frontend" / "react.md").write_text(
                nested_rule_text, encoding="utf-8"
            )
            (ws_root / ".agents" / "rules.json").write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "path": ".agents/rules",
                                "include_only": ["frontend/react.md"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (ws_root / ".agents" / "agents" / "nested-reviewer").mkdir(parents=True)
            (
                ws_root / ".agents" / "agents" / "nested-reviewer" / "agent.md"
            ).write_text(
                "---\nname: nested-reviewer\ntools:\n  - view_file\n---\nReview.\n",
                encoding="utf-8",
            )
            ext_agents_dir = tmp_path / "shared-agents"
            ext_agents_dir.mkdir(parents=True)
            (ext_agents_dir / "shared-bot.md").write_text(
                "---\nname: shared-bot\ntools:\n  - read_file\n---\nShared.\n",
                encoding="utf-8",
            )
            (ws_root / ".agents" / "agents.json").write_text(
                json.dumps({"entries": [{"path": str(ext_agents_dir)}]}),
                encoding="utf-8",
            )
            (ws_root / ".agents" / "mcp_config.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "legacy-ws-sse": {"sseUrl": "https://example.com/events"}
                        }
                    }
                ),
                encoding="utf-8",
            )

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies(
                    {}, workspace_dir=str(ws_root)
                )

            discs = res["discrepancies"]
            disc_types = {d["type"] for d in discs}
            self.assertNotIn("standalone_rule_frontmatter_unsupported", disc_types)
            self.assertNotIn("missing_mcp_command_binary", disc_types)
            self.assertIn("plugin_mcp_unsupported_command_placeholder", disc_types)
            self.assertIn("invalid_modular_rule_frontmatter", disc_types)
            self.assertIn("skill_body_over_24kb_cap", disc_types)
            self.assertIn("plugin_hook_literal_plugin_root", disc_types)
            self.assertIn("unsupported_mcp_sse_transport", disc_types)

            # Marketplace coderabbit agent AND MCP findings must be in marketplace_plugin_notes, NOT discrepancies
            disc_resolved = {
                str(Path(d["file"]).resolve())
                for d in discs
                if d.get("file") and Path(d["file"]).exists()
            }
            self.assertNotIn(
                str((mp_plug / "agents" / "autofix.md").resolve()), disc_resolved
            )
            self.assertNotIn(
                str((mp_plug / "mcp_config.json").resolve()), disc_resolved
            )
            mp_notes = res.get("marketplace_plugin_notes", [])
            self.assertTrue(
                any(
                    Path(n.get("file", "")).resolve()
                    == (mp_plug / "agents" / "autofix.md").resolve()
                    for n in mp_notes
                )
            )
            self.assertTrue(
                any(
                    Path(n.get("file", "")).resolve()
                    == (mp_plug / "mcp_config.json").resolve()
                    and n.get("type") == "unsupported_mcp_sse_transport"
                    for n in mp_notes
                )
            )

            # Workspace folder agent.md & agents.json agent ARE flagged in discrepancies
            self.assertIn(
                str(
                    (
                        ws_root / ".agents" / "agents" / "nested-reviewer" / "agent.md"
                    ).resolve()
                ),
                disc_resolved,
            )
            self.assertIn(
                str((ext_agents_dir / "shared-bot.md").resolve()), disc_resolved
            )

            # Always-on budget includes standalone GEMINI.md + .agents/AGENTS.md + nested always_on react.md,
            # while glob/manual (20KB+) are conditional and discarded invalid rules are excluded from always_on!
            expected_always_on = (
                len(standalone_ok.encode("utf-8"))
                + len(dot_agents_md.encode("utf-8"))
                + len(nested_rule_text.encode("utf-8"))
            )
            self.assertEqual(res["always_on_rule_bytes"], expected_always_on)
            self.assertGreaterEqual(res["conditional_rule_bytes"], 20000)

    def test_dec_2026_probe_marketplace_rule_cap_tilde_include_and_manifest_tilde(self):
        """Marketplace >24KB rules route to marketplace_plugin_notes; @[label](~/...) expands home & strips frontmatter; manifest ~/ paths are flagged."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            cfg_dir.mkdir(parents=True)

            # 1. Included file in ~/ with YAML frontmatter that must be stripped
            shared_body = "Shared body line.\n"
            shared_fm = (
                "---\ntrigger: model_decision\ndescription: " + ("x" * 180) + "\n---\n"
            )
            (tmp_home / "shared_rule.md").write_text(
                shared_fm + shared_body, encoding="utf-8"
            )
            gemini_md_text = "# Core\n@[Shared](~/shared_rule.md)\n"
            (cfg_dir / "GEMINI.md").write_text(gemini_md_text, encoding="utf-8")

            # 2. Read-only Marketplace plugin with >24KB rule
            mp_plug = cfg_dir / "plugins" / "mp-big-rule"
            (mp_plug / "rules").mkdir(parents=True)
            (mp_plug / "plugin.json").write_text(
                json.dumps({"name": "mp-big-rule"}), encoding="utf-8"
            )
            (mp_plug / "rules" / "huge.md").write_text(
                "---\ntrigger: model_decision\ndescription: Huge rule\n---\n"
                + ("a" * 25000),
                encoding="utf-8",
            )
            (cfg_dir / "config.json").write_text(
                json.dumps(
                    {
                        "plugins": {
                            "mp-big-rule": {
                                "enabled": True,
                                "installedFrom": {
                                    "marketplace": "antigravity-plugins-official"
                                },
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )

            # 3. Workspace manifests: ~/ expands to Path.home() (App v2.41.1+ / CLI v1.5.30+), while ~user/... remains unsupported
            ws_root = tmp_path / "ws"
            (ws_root / ".git").mkdir(parents=True)
            (ws_root / ".agents").mkdir(parents=True)
            (tmp_home / "tilde_rules").mkdir(parents=True)
            tilde_rule_body = "Loaded tilde rule.\n"
            (tmp_home / "tilde_rules" / "loaded.md").write_text(
                "---\ntrigger: always_on\n---\n" + tilde_rule_body, encoding="utf-8"
            )
            (ws_root / ".agents" / "rules.json").write_text(
                json.dumps({"entries": [{"path": "~/tilde_rules"}]}),
                encoding="utf-8",
            )
            (ws_root / ".agents" / "skills.json").write_text(
                json.dumps({"entries": [{"path": "~otheruser/tilde_skills"}]}),
                encoding="utf-8",
            )

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies(
                    {}, workspace_dir=str(ws_root)
                )

            discs = res["discrepancies"]
            mp_notes = res.get("marketplace_plugin_notes", [])

            # Marketplace >24KB rule must be in marketplace_plugin_notes, NOT discrepancies
            self.assertFalse(
                any(d.get("type") == "rule_file_over_24kb_cap" for d in discs)
            )
            self.assertTrue(
                any(
                    n.get("type") == "rule_file_over_24kb_cap"
                    and Path(n.get("file", "")).resolve()
                    == (mp_plug / "rules" / "huge.md").resolve()
                    for n in mp_notes
                )
            )

            # ~/tilde_rules expands cleanly; only ~otheruser/... emits manifest_tilde_path_unsupported
            tilde_discs = [
                d for d in discs if d.get("type") == "manifest_tilde_path_unsupported"
            ]
            self.assertEqual(len(tilde_discs), 1)
            self.assertEqual(
                {d.get("path") for d in tilde_discs},
                {"~otheruser/tilde_skills"},
            )

            # ~/ include and ~/tilde_rules manifest entry both expand via Path.home()
            expected_always_on = len(f"# Core\n{shared_body}\n".encode("utf-8")) + len(
                ("---\ntrigger: always_on\n---\n" + tilde_rule_body).encode("utf-8")
            )
            self.assertEqual(res["always_on_rule_bytes"], expected_always_on)

    def test_coderabbit_hardening_probe_and_audit_regressions(self):
        """Regression tests for CodeRabbit review findings across probe_environment.py and audit_trajectories.py."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            (cfg_dir / "rules").mkdir(parents=True)
            (cfg_dir / "agents").mkdir(parents=True)

            # 1. YAML mapping globs: {src: "*.py"} must be rejected as non-string
            (cfg_dir / "GEMINI.md").write_text("# Core\n", encoding="utf-8")
            (cfg_dir / "rules" / "map_glob.md").write_text(
                '---\ntrigger: glob\nglobs: {src: "*.py"}\n---\nBody.\n',
                encoding="utf-8",
            )

            # 2. Marketplace-only missing binary reference must go to marketplace_plugin_notes, NOT discrepancies
            mp_plug = cfg_dir / "plugins" / "mp-jq"
            (mp_plug / "rules").mkdir(parents=True)
            (mp_plug / "plugin.json").write_text('{"name": "mp-jq"}', encoding="utf-8")
            (mp_plug / "rules" / "jq_rule.md").write_text(
                "---\ntrigger: model_decision\ndescription: uses jq\n---\nUse `jq` for JSON.\n",
                encoding="utf-8",
            )
            (cfg_dir / "config.json").write_text(
                json.dumps(
                    {
                        "plugins": {
                            "mp-jq": {
                                "enabled": True,
                                "installedFrom": {
                                    "marketplace": "antigravity-plugins-official"
                                },
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )

            # 3. Malformed workspace mcp_config.json, malformed skills.json, missing path in rules.json
            ws_a = tmp_path / "ws_a"
            (ws_a / ".git").mkdir(parents=True)
            (ws_a / ".agents").mkdir(parents=True)
            (ws_a / ".agents" / "mcp_config.json").write_text(
                "{bad json", encoding="utf-8"
            )
            (ws_a / ".agents" / "skills.json").write_text("{bad json", encoding="utf-8")
            (ws_a / ".agents" / "rules.json").write_text(
                json.dumps({"entries": [{}]}), encoding="utf-8"
            )

            # 4. Partial YAML frontmatter truncated by max_input_bytes must NOT trigger rule_file_over_24kb_cap
            huge_fm = "---\ndescription: " + ("x" * 30000) + "\n---\nTiny body.\n"
            inc_file = tmp_home / "huge_fm.md"
            inc_file.write_text(huge_fm, encoding="utf-8")
            _, over_cap, visit_lim, _ = probe_environment._expand_rule_includes(
                "@[Inc](~/huge_fm.md)",
                cfg_dir / "GEMINI.md",
                [cfg_dir],
                max_bytes=24000,
                max_input_bytes=1000,
                return_status=True,
            )
            with mock.patch.object(Path, "home", return_value=tmp_home):
                _, over_cap, visit_lim, _ = probe_environment._expand_rule_includes(
                    "@[Inc](~/huge_fm.md)",
                    cfg_dir / "GEMINI.md",
                    [cfg_dir],
                    max_bytes=24000,
                    max_input_bytes=1000,
                    return_status=True,
                )
            self.assertFalse(over_cap)
            self.assertTrue(visit_lim)

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies(
                    {"jq": {"installed": False}}, workspace_dir=str(ws_a)
                )

            discs = res["discrepancies"]
            disc_types = {d["type"] for d in discs}
            mp_notes = res.get("marketplace_plugin_notes", [])
            self.assertIn("invalid_modular_rule_frontmatter", disc_types)
            self.assertIn("mcp_config_parse_error", disc_types)
            self.assertIn("manifest_parse_error", disc_types)
            self.assertIn("invalid_manifest_field", disc_types)
            self.assertTrue(res["rule_totals_incomplete"])
            self.assertFalse(
                any(
                    d.get("type") == "missing_required_binary" and d.get("tool") == "jq"
                    for d in discs
                )
            )
            self.assertTrue(
                any(
                    n.get("type") == "missing_required_binary" and n.get("tool") == "jq"
                    for n in mp_notes
                )
            )

            # 5. Multi-workspace agent override must NOT credit plugin in ws_a, while ws_b still credits plugin
            p_rev = cfg_dir / "plugins" / "rev-plug"
            (p_rev / "agents").mkdir(parents=True)
            (p_rev / "plugin.json").write_text('{"name": "rev-plug"}', encoding="utf-8")
            (p_rev / "agents" / "reviewer.md").write_text(
                "---\nname: reviewer\ndescription: p\n---\n", encoding="utf-8"
            )
            (ws_a / ".agents" / "agents" / "reviewer").mkdir(parents=True)
            (ws_a / ".agents" / "agents" / "reviewer" / "agent.md").write_text(
                "---\nname: reviewer\ndescription: ws_a override\n---\n",
                encoding="utf-8",
            )
            ws_b = tmp_path / "ws_b"
            (ws_b / ".git").mkdir(parents=True)
            (ws_b / ".agents").mkdir(parents=True)
            # Malformed agents.json in ws_b must propagate inventory_incomplete into customization_usage
            (ws_b / ".agents" / "agents.json").write_text(
                json.dumps({"entries": [{"path": "~/tilde_agents"}]}),
                encoding="utf-8",
            )

            inst = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir, workspace_dirs=[ws_a, ws_b]
            )
            self.assertTrue(inst["inventory_incomplete"])
            convs = [
                {
                    "id": "conv-a",
                    "repo_path": str(ws_a),
                    "customization_events": [("agents", "reviewer", "agent")],
                },
                {
                    "id": "conv-b",
                    "repo_path": str(ws_b),
                    "customization_events": [("agents", "reviewer", "agent")],
                },
            ]
            usage = audit_trajectories.aggregate_customization_usage(convs, inst)
            self.assertTrue(usage.get("inventory_incomplete"))
            self.assertEqual(usage["agents"]["reviewer"]["total"], 2)
            # Only conv-b (not overridden in ws_a) should credit rev-plug
            self.assertEqual(usage["plugins"]["rev-plug"]["agent"], 1)

    def test_coderabbit_round2_regressions(self):
        """Regression tests for round-2 CodeRabbit findings: empty block scalar, numeric globs, declared agent name, skill excludes, inherited rel paths, and child workspace overrides."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            (cfg_dir / "rules").mkdir(parents=True)
            (cfg_dir / "GEMINI.md").write_text("# Core\n", encoding="utf-8")

            # 1. Empty block-scalar description: |- AND numeric globs: 123 must be rejected; quoted globs: "123" must pass
            (cfg_dir / "rules" / "empty_block.md").write_text(
                "---\ntrigger: model_decision\ndescription: |-\n\n---\nBody.\n",
                encoding="utf-8",
            )
            (cfg_dir / "rules" / "num_glob.md").write_text(
                "---\ntrigger: glob\nglobs: 123\n---\nBody.\n", encoding="utf-8"
            )
            (cfg_dir / "rules" / "num_glob_comment.md").write_text(
                "---\ntrigger: glob\nglobs: 123 # inline comment\n---\nBody.\n",
                encoding="utf-8",
            )
            (cfg_dir / "rules" / "quoted_num_glob.md").write_text(
                '---\ntrigger: glob\nglobs: "123" # inline comment\n---\nBody.\n',
                encoding="utf-8",
            )

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies({})
            invalid_mod = {
                Path(d["file"]).name
                for d in res["discrepancies"]
                if d.get("type") == "invalid_modular_rule_frontmatter"
            }
            self.assertIn("empty_block.md", invalid_mod)
            self.assertIn("num_glob.md", invalid_mod)
            self.assertIn("num_glob_comment.md", invalid_mod)
            self.assertNotIn("quoted_num_glob.md", invalid_mod)

            # 2. Declared frontmatter name: patch-reviewer in agents/reviewer.md must index under patch-reviewer and credit plugin qa
            qa_plug = cfg_dir / "plugins" / "qa"
            (qa_plug / "agents").mkdir(parents=True)
            (qa_plug / "plugin.json").write_text('{"name": "qa"}', encoding="utf-8")
            (qa_plug / "agents" / "reviewer.md").write_text(
                "---\nname: patch-reviewer\ndescription: Reviews patches\n---\n",
                encoding="utf-8",
            )

            # 3. Child workspace /repo/tools override + top-level skills.json exclude on .agents/skills/draft
            repo_root = tmp_path / "repo"
            (repo_root / ".git").mkdir(parents=True)
            child_ws = repo_root / "tools"
            (child_ws / ".agents" / "agents").mkdir(parents=True)
            (child_ws / ".agents" / "agents" / "local_rev.md").write_text(
                "---\nname: patch-reviewer\ndescription: Child override\n---\n",
                encoding="utf-8",
            )
            (child_ws / ".agents" / "skills" / "draft").mkdir(parents=True)
            (child_ws / ".agents" / "skills" / "draft" / "SKILL.md").write_text(
                "---\nname: draft\ndescription: d\n---\n", encoding="utf-8"
            )
            (child_ws / ".agents" / "skills" / "keep").mkdir(parents=True)
            (child_ws / ".agents" / "skills" / "keep" / "SKILL.md").write_text(
                "---\nname: keep\ndescription: k\n---\n", encoding="utf-8"
            )
            # Inherited skill manifest with nested relative paths database/migrate-schema and database/skip-schema
            shared_sk = tmp_path / "shared_sk"
            (shared_sk / "database" / "migrate-schema").mkdir(parents=True)
            (shared_sk / "database" / "migrate-schema" / "SKILL.md").write_text(
                "---\nname: migrate-schema\ndescription: m\n---\n", encoding="utf-8"
            )
            (shared_sk / "database" / "skip-schema").mkdir(parents=True)
            (shared_sk / "database" / "skip-schema" / "SKILL.md").write_text(
                "---\nname: skip-schema\ndescription: s\n---\n", encoding="utf-8"
            )
            child_manifest = tmp_path / "child_skills.json"
            child_manifest.write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "path": str(shared_sk),
                                "include_only": [
                                    "database/migrate-schema",
                                    "database/skip-schema",
                                ],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (child_ws / ".agents" / "skills.json").write_text(
                json.dumps(
                    {
                        "exclude": ["draft", "database/skip-schema"],
                        "inherits": [
                            {
                                "path": str(child_manifest),
                                "include_only": [
                                    "database/migrate-schema",
                                    "database/skip-schema",
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )

            other_ws = tmp_path / "other_ws"
            (other_ws / ".git").mkdir(parents=True)
            (other_ws / ".agents").mkdir(parents=True)
            # Malformed plugins.json must set inventory_incomplete=True
            (other_ws / ".agents" / "plugins.json").write_text(
                "{broken", encoding="utf-8"
            )

            inst = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir, workspace_dirs=[child_ws, other_ws]
            )
            self.assertTrue(inst["inventory_incomplete"])
            self.assertIn("patch-reviewer", inst["agents"])
            self.assertEqual(inst["agent_to_plugin"].get("patch-reviewer"), "qa")
            self.assertNotIn("draft", inst["skills"])
            self.assertNotIn("skip-schema", inst["skills"])
            self.assertIn("keep", inst["skills"])
            self.assertIn("migrate-schema", inst["skills"])
            probe_dirs = probe_environment._collect_json_manifest_dirs(
                child_ws / ".agents" / "skills.json",
                fallback_root=child_ws,
                marker_relpaths=("SKILL.md",),
                exact_match=True,
            )
            self.assertEqual([d.name for d in probe_dirs], ["migrate-schema"])

            # Child session with repo_path=repo_root and workspace_path=child_ws must NOT credit qa plugin
            convs = [
                {
                    "id": "conv-child",
                    "repo_path": str(repo_root),
                    "workspace_path": str(child_ws),
                    "customization_events": [("agents", "patch-reviewer", "agent")],
                },
                {
                    "id": "conv-other",
                    "repo_path": str(other_ws),
                    "workspace_path": str(other_ws),
                    "customization_events": [("agents", "patch-reviewer", "agent")],
                },
            ]
            usage = audit_trajectories.aggregate_customization_usage(convs, inst)
            self.assertTrue(usage.get("inventory_incomplete"))
            self.assertEqual(usage["agents"]["patch-reviewer"]["total"], 2)
            self.assertEqual(usage["plugins"]["qa"]["agent"], 1)

    def test_coderabbit_round3_regressions(self):
        """Regression tests for round-3 CodeRabbit findings: sibling manifest label isolation and agent file-label preservation for top-level exclusions."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # 1. Sibling manifest label isolation: rejected sib_a nested label must not leak to direct sib_b
            shared_sk = tmp_path / "shared_sk"
            (shared_sk / "database" / "migrate-schema").mkdir(parents=True)
            (shared_sk / "database" / "migrate-schema" / "SKILL.md").write_text(
                "---\nname: migrate-schema\ndescription: m\n---\n", encoding="utf-8"
            )
            sib_a = tmp_path / "sib_a.json"
            sib_a.write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "path": str(shared_sk),
                                "include_only": ["database/migrate-schema"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            flat_alias = tmp_path / "flat_alias"
            flat_alias.mkdir(parents=True)
            alias_target = shared_sk / "database" / "migrate-schema"
            alias_link = flat_alias / "migrate-schema"
            try:
                alias_link.symlink_to(alias_target, target_is_directory=True)
            except OSError:
                if os.name == "nt":
                    import _winapi

                    _winapi.CreateJunction(str(alias_target), str(alias_link))
                else:
                    raise
            self.assertEqual(alias_link.resolve(), alias_target.resolve())
            sib_b = tmp_path / "sib_b.json"
            sib_b.write_text(
                json.dumps({"entries": [{"path": str(flat_alias)}]}),
                encoding="utf-8",
            )
            parent_manifest = tmp_path / "parent_skills.json"
            parent_manifest.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {
                                "path": str(sib_a),
                                "exclude": ["database/migrate-schema"],
                            },
                            {
                                "path": str(sib_b),
                                "include_only": ["database/migrate-schema"],
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            probe_dirs = probe_environment._collect_json_manifest_dirs(
                parent_manifest,
                fallback_root=tmp_path,
                marker_relpaths=("SKILL.md",),
                exact_match=True,
            )
            audit_dirs = audit_trajectories._collect_json_manifest_dirs(
                parent_manifest,
                fallback_root=tmp_path,
                marker_relpaths=("SKILL.md",),
                exact_match=True,
            )
            self.assertEqual(probe_dirs, [])
            self.assertEqual(audit_dirs, [])

            # 2. Agent file-label preservation for top-level exclusions in both config and workspace discovery
            cfg_dir = tmp_path / "home" / ".gemini" / "config"
            (cfg_dir / "agents" / "reviewer").mkdir(parents=True)
            (cfg_dir / "agents" / "reviewer" / "agent.md").write_text(
                "---\nname: global-patch-rev\ndescription: Global rev\n---\n",
                encoding="utf-8",
            )
            (cfg_dir / "agents.json").write_text(
                json.dumps({"exclude": ["reviewer/agent.md"]}), encoding="utf-8"
            )

            ws_root = tmp_path / "repo"
            (ws_root / ".git").mkdir(parents=True)
            (ws_root / ".agents" / "agents" / "local_rev").mkdir(parents=True)
            (ws_root / ".agents" / "agents" / "local_rev" / "agent.md").write_text(
                "---\nname: ws-patch-rev\ndescription: WS rev\n---\n",
                encoding="utf-8",
            )
            (ws_root / ".agents" / "agents.json").write_text(
                json.dumps({"exclude": ["local_rev/agent.md"]}), encoding="utf-8"
            )

            inst = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir, workspace_dirs=[ws_root]
            )
            self.assertNotIn("global-patch-rev", inst["agents"])
            self.assertNotIn("ws-patch-rev", inst["agents"])

            # 3. Manifest-imported workspace agent retains file label local_rev/agent.md for global exclude
            shared_agents = tmp_path / "shared_agents"
            (shared_agents / "shared_rev").mkdir(parents=True)
            (shared_agents / "shared_rev" / "agent.md").write_text(
                "---\nname: imported-patch-rev\ndescription: Shared rev\n---\n",
                encoding="utf-8",
            )
            ws2 = tmp_path / "repo2"
            (ws2 / ".git").mkdir(parents=True)
            (ws2 / ".agents").mkdir(parents=True)
            (ws2 / ".agents" / "agents.json").write_text(
                json.dumps({"entries": [{"path": str(shared_agents)}]}),
                encoding="utf-8",
            )
            cfg_dir2 = tmp_path / "home2" / ".gemini" / "config"
            cfg_dir2.mkdir(parents=True)
            (cfg_dir2 / "agents.json").write_text(
                json.dumps({"exclude": ["shared_rev/agent.md"]}), encoding="utf-8"
            )
            inst2 = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir2, workspace_dirs=[ws2]
            )
            self.assertNotIn("imported-patch-rev", inst2["agents"])

            # 4. Distinct symlinked directory names resolving to same target must not merge and lose alias name
            alias_root = tmp_path / "aliases"
            real_skill = tmp_path / "real_skill"
            real_skill.mkdir()
            (real_skill / "SKILL.md").write_text(
                "---\nname: real\ndescription: r\n---\n", encoding="utf-8"
            )
            alias_root.mkdir()
            try:
                (alias_root / "alpha").symlink_to(real_skill, target_is_directory=True)
                (alias_root / "beta").symlink_to(real_skill, target_is_directory=True)
            except OSError:
                return
            child_alias_m = tmp_path / "child_alias.json"
            child_alias_m.write_text(
                json.dumps({"entries": [{"path": str(alias_root)}]}), encoding="utf-8"
            )
            outer_alias_m = tmp_path / "outer_alias.json"
            outer_alias_m.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {"path": str(child_alias_m), "include_only": ["beta"]}
                        ]
                    }
                ),
                encoding="utf-8",
            )
            selected = audit_trajectories._collect_json_manifest_dirs(
                outer_alias_m,
                fallback_root=tmp_path,
                marker_relpaths=("SKILL.md",),
                exact_match=True,
            )
            self.assertEqual([d.name for d in selected], ["beta"])

    def test_dec_2026_probe_broken_symlinks_isolated(self):
        """Broken customization symlinks (including dangling skills/<name>/SKILL.md) are detected cleanly with permission-aware skip on Windows."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            (cfg_dir / "rules").mkdir(parents=True)
            (cfg_dir / "skills" / "example-skill").mkdir(parents=True)
            (cfg_dir / "GEMINI.md").write_text("# Core\n", encoding="utf-8")
            try:
                (cfg_dir / "rules" / "dangling.md").symlink_to(
                    tmp_path / "nonexistent_rule.md"
                )
                (cfg_dir / "skills" / "dangling-skill").symlink_to(
                    tmp_path / "nonexistent_skill_dir"
                )
                (cfg_dir / "skills" / "example-skill" / "SKILL.md").symlink_to(
                    tmp_path / "nonexistent_skill_md"
                )
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"Symlink creation unavailable on this platform: {exc}")

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies({})
            broken_files = {
                d["file"]
                for d in res["discrepancies"]
                if d.get("type") == "broken_customization_symlink"
            }
            self.assertIn(str(cfg_dir / "rules" / "dangling.md"), broken_files)
            self.assertIn(str(cfg_dir / "skills" / "dangling-skill"), broken_files)
            self.assertIn(
                str(cfg_dir / "skills" / "example-skill" / "SKILL.md"), broken_files
            )

    def test_dec_2026_probe_edge_cases_yaml_manifests_hooks_and_errors(self):
        """Edge cases: quoted YAML triggers with comments, globs array with comment, empty standalone keys, POSIX PLUGIN_DATA, invalid/deep manifests, direct agent.md, exact matching, and unreadable dirs."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            (cfg_dir / "rules").mkdir(parents=True)
            (cfg_dir / "agents").mkdir(parents=True)
            (cfg_dir / "plugins" / "posix-plug").mkdir(parents=True)

            # Standalone GEMINI.md with block-scalar description containing indented 'Purpose: ...' is valid
            (cfg_dir / "GEMINI.md").write_text(
                "---\ndescription: >-\n  Overview line\n  Purpose: explain workflow\n---\n# Core\n",
                encoding="utf-8",
            )
            # Empty tools: [] in standalone AGENTS.md must still be flagged as unsupported frontmatter
            (cfg_dir / "AGENTS.md").write_text(
                "---\ndescription: ok\ntools: []\n---\n# Body\n", encoding="utf-8"
            )
            # Quoted trigger with trailing comment is valid always_on (and # inside quotes is preserved)
            quoted_rule = '---\ntrigger: "always_on" # baseline\ndescription: "C# rules" # note\n---\nAlways active.\n'
            (cfg_dir / "rules" / "quoted_ok.md").write_text(
                quoted_rule, encoding="utf-8"
            )
            # Glob array with trailing comment AND YAML null globs must both be rejected
            (cfg_dir / "rules" / "bad_glob_comment.md").write_text(
                "---\ntrigger: glob\nglobs: [src/*.py] # note\n---\nBad.\n",
                encoding="utf-8",
            )
            (cfg_dir / "rules" / "bad_glob_null.md").write_text(
                "---\ntrigger: glob\nglobs: null\n---\nBad null.\n",
                encoding="utf-8",
            )
            # POSIX "${PLUGIN_DATA}/state" in plugin hook should NOT trigger literal warning on POSIX
            (cfg_dir / "plugins" / "posix-plug" / "plugin.json").write_text(
                '{"name": "posix-plug"}', encoding="utf-8"
            )
            (cfg_dir / "plugins" / "posix-plug" / "hooks.json").write_text(
                json.dumps(
                    {
                        "cache-hook": {
                            "SessionStart": [
                                {
                                    "command": './scripts/run.sh --cache "${PLUGIN_DATA}/state"'
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            # Invalid JSON rules.json must emit diagnostic and mark rule_totals_incomplete
            (cfg_dir / "rules.json").write_text("{broken json", encoding="utf-8")

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies({})
            discs = res["discrepancies"]
            disc_types = {d["type"] for d in discs}
            self.assertIn("standalone_rule_frontmatter_unsupported", disc_types)
            self.assertIn("manifest_json_parse_error", disc_types)
            self.assertTrue(res["rule_totals_incomplete"])
            if os.name != "nt":
                self.assertNotIn("plugin_hook_literal_plugin_root", disc_types)

            # quoted_ok.md must NOT be flagged as invalid_modular_rule_frontmatter, while bad_glob_comment.md and bad_glob_null.md MUST be
            invalid_mod_files = {
                Path(d["file"]).name
                for d in discs
                if d.get("type") == "invalid_modular_rule_frontmatter"
            }
            self.assertNotIn("quoted_ok.md", invalid_mod_files)
            self.assertIn("bad_glob_comment.md", invalid_mod_files)
            self.assertIn("bad_glob_null.md", invalid_mod_files)
            # GEMINI.md with block-scalar indented 'Purpose: ...' must NOT be flagged as unsupported standalone frontmatter
            standalone_bad_files = {
                Path(d["file"]).name
                for d in discs
                if d.get("type") == "standalone_rule_frontmatter_unsupported"
            }
            self.assertNotIn("GEMINI.md", standalone_bad_files)
            self.assertIn("AGENTS.md", standalone_bad_files)

            # Depth > 8 manifest inheritance emits manifest_inheritance_depth_exceeded & incomplete=True
            chain_dir = tmp_path / "deep_chain"
            chain_dir.mkdir(parents=True)
            for idx in range(10):
                mf = chain_dir / f"m{idx}.json"
                if idx < 9:
                    mf.write_text(
                        json.dumps(
                            {
                                "inherits": [
                                    {"path": str(chain_dir / f"m{idx + 1}.json")}
                                ]
                            }
                        ),
                        encoding="utf-8",
                    )
                else:
                    mf.write_text('{"entries": []}', encoding="utf-8")
            depth_discs = []
            _, _, depth_inc = probe_environment._collect_md_manifest_files(
                chain_dir / "m0.json",
                discrepancies=depth_discs,
                return_status=True,
            )
            self.assertTrue(depth_inc)
            self.assertIn(
                "manifest_inheritance_depth_exceeded",
                {d["type"] for d in depth_discs},
            )

            # Exact matching (no wildcard) + distinct direct solo-agent/agent.md + inherited relative path team/reviewer
            ag_root = tmp_path / "ag_root"
            (ag_root / "team" / "reviewer").mkdir(parents=True)
            (ag_root / "team" / "reviewer" / "agent.md").write_text(
                "---\nname: reviewer\n---\n", encoding="utf-8"
            )
            (ag_root / "solo-agent").mkdir(parents=True)
            (ag_root / "solo-agent" / "agent.md").write_text(
                "---\nname: solo-agent\n---\n", encoding="utf-8"
            )
            (ag_root / "draft-reviewer.md").write_text(
                "---\nname: draft-reviewer\n---\n", encoding="utf-8"
            )
            child_mf = tmp_path / "child_agents.json"
            child_mf.write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "path": str(ag_root),
                                "include_only": ["team/reviewer"],
                            },
                            {
                                "path": str(ag_root / "solo-agent" / "agent.md"),
                                "include_only": ["solo-agent"],
                            },
                            {
                                "path": str(ag_root),
                                "exclude": ["draft-*"],
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )
            parent_mf = tmp_path / "parent_agents.json"
            parent_mf.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {
                                "path": str(child_mf),
                                "include_only": [
                                    "team/reviewer",
                                    "solo-agent",
                                    "draft-reviewer",
                                ],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            found_agents, _ = probe_environment._collect_md_manifest_files(
                parent_mf, allow_agent_subdirs=True
            )
            found_names = {
                f.parent.name if f.name == "agent.md" else f.stem for f in found_agents
            }
            self.assertEqual(found_names, {"reviewer", "solo-agent", "draft-reviewer"})

            # Non-object entry in rules.json and missing inherits target report diagnostics and incomplete=True
            bad_arr_mf = tmp_path / "bad_arr_rules.json"
            bad_arr_mf.write_text(
                json.dumps(
                    {
                        "entries": [42],
                        "inherits": [
                            {"path": str(tmp_path / "missing_inherited.json")}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            bad_arr_discs = []
            _, _, bad_arr_inc = probe_environment._collect_md_manifest_files(
                bad_arr_mf, discrepancies=bad_arr_discs, return_status=True
            )
            self.assertTrue(bad_arr_inc)
            self.assertIn("invalid_manifest_field", {d["type"] for d in bad_arr_discs})
            self.assertIn(
                "missing_inherited_manifest", {d["type"] for d in bad_arr_discs}
            )

            # Unreadable agents directory reports agent_dir_read_error without crashing
            unreadable_discs = []
            with mock.patch.object(
                Path, "iterdir", side_effect=PermissionError("denied")
            ):
                list(
                    probe_environment._iter_agent_md_files(
                        cfg_dir / "agents", discrepancies=unreadable_discs
                    )
                )
            self.assertEqual(
                [d["type"] for d in unreadable_discs], ["agent_dir_read_error"]
            )


class TestRepoSafetyAndPackaging(unittest.TestCase):
    def test_plugin_and_skills_json_exist_and_valid(self):
        """Repository should include valid plugin.json and .agents/skills.json."""
        plugin_json = REPO_ROOT / "plugin.json"
        skills_json = REPO_ROOT / ".agents" / "skills.json"
        self.assertTrue(plugin_json.exists(), "plugin.json must exist at repo root")
        self.assertTrue(skills_json.exists(), ".agents/skills.json must exist")

        pdata = json.loads(plugin_json.read_text(encoding="utf-8"))
        self.assertIn("name", pdata)

        sdata = json.loads(skills_json.read_text(encoding="utf-8"))
        self.assertIn("entries", sdata)

    def test_check_manifest_integrity_validates_skills_frontmatter(self):
        """check_manifest_integrity should detect missing or invalid YAML frontmatter and plugin.json names."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_repo = Path(tmp)
            bad_skill = tmp_repo / "skills" / "bad-skill"
            bad_skill.mkdir(parents=True)
            (bad_skill / "SKILL.md").write_text("# No Frontmatter\n", encoding="utf-8")

            violations = check_repo_safety.check_manifest_integrity(tmp_repo)
            self.assertTrue(any("SKILL.md" in v for v in violations))

            # Invalid YAML syntax or non-string fields should be rejected
            (bad_skill / "SKILL.md").write_text(
                "---\nname: [1, 2]\ndescription: true\n---\n# Bad Types\n",
                encoding="utf-8",
            )
            violations2 = check_repo_safety.check_manifest_integrity(tmp_repo)
            self.assertTrue(any("Frontmatter 'name'" in v for v in violations2))
            self.assertTrue(any("Frontmatter 'description'" in v for v in violations2))

            # Invalid YAML escape sequences in quoted strings (e.g., "\q") should be rejected
            (bad_skill / "SKILL.md").write_text(
                '---\nname: bad-skill\ndescription: "\\q"\n---\n# Invalid Escape\n',
                encoding="utf-8",
            )
            violations_esc = check_repo_safety.check_manifest_integrity(tmp_repo)
            self.assertTrue(
                any("Invalid YAML frontmatter" in v for v in violations_esc)
            )

            # Duplicate YAML keys should be rejected
            (bad_skill / "SKILL.md").write_text(
                "---\nname: bad-skill\nname: bad-skill\ndescription: duplicate key\n---\n# Duplicate\n",
                encoding="utf-8",
            )
            violations_dup = check_repo_safety.check_manifest_integrity(tmp_repo)
            self.assertTrue(
                any("Invalid YAML frontmatter" in v for v in violations_dup)
            )

            # Unhashable YAML keys (e.g. list/mapping as key) should be rejected cleanly
            (bad_skill / "SKILL.md").write_text(
                "---\n? [unhashable, key]\n: value\nname: bad-skill\ndescription: unhashable key\n---\n# Unhashable\n",
                encoding="utf-8",
            )
            violations_unhashable = check_repo_safety.check_manifest_integrity(tmp_repo)
            self.assertTrue(
                any("Invalid YAML frontmatter" in v for v in violations_unhashable)
            )

            # Valid block scalar frontmatter should pass
            (bad_skill / "SKILL.md").write_text(
                "---\nname: bad-skill\ndescription: >-\n  Multi-line valid description.\n---\n# Valid\n",
                encoding="utf-8",
            )
            violations3 = check_repo_safety.check_manifest_integrity(tmp_repo)
            self.assertEqual(violations3, [])

            # Invalid plugin.json name characters should be rejected
            (tmp_repo / "plugin.json").write_text(
                json.dumps({"name": "invalid name with spaces!"}), encoding="utf-8"
            )
            violations4 = check_repo_safety.check_manifest_integrity(tmp_repo)
            self.assertTrue(any("plugin.json" in v for v in violations4))

    def test_check_repo_safety_copies_are_byte_identical(self):
        """Root scripts/check_repo_safety.py and packaged skills/public-repo-safety/scripts/check_repo_safety.py must be identical."""
        root_copy = (REPO_ROOT / "scripts" / "check_repo_safety.py").read_bytes()
        skill_copy = (
            REPO_ROOT
            / "skills"
            / "public-repo-safety"
            / "scripts"
            / "check_repo_safety.py"
        ).read_bytes()
        self.assertEqual(root_copy, skill_copy)

    def test_antigravity_2_0_docs_and_cli_flags_alignment(self):
        """Skill docs, remediation archetypes, and README CLI flags must match Antigravity 2.0 contracts."""
        skill_md = (
            REPO_ROOT / "skills" / "improve-agent-efficiency" / "SKILL.md"
        ).read_text(encoding="utf-8")
        remed_md = (
            REPO_ROOT
            / "skills"
            / "improve-agent-efficiency"
            / "references"
            / "remediation_patterns.md"
        ).read_text(encoding="utf-8")
        readme_md = (REPO_ROOT / "README.md").read_text(encoding="utf-8")

        # PostToolUse matchers in docs must include Antigravity 2.0 edit_file & write_file
        self.assertNotIn('"replace_file_content|write_to_file"', skill_md)
        self.assertNotIn('"replace_file_content|write_to_file"', remed_md)
        self.assertIn("edit_file|write_file", skill_md)
        self.assertIn("edit_file|write_file", remed_md)
        self.assertIn("read_file", skill_md)
        self.assertNotIn("py -3.10", skill_md)

        # Contiguous Archetype 1..8 numbering in remediation_patterns.md
        for arch_num in range(1, 9):
            self.assertIn(
                f"### Archetype {arch_num}:",
                remed_md,
                f"Missing Archetype {arch_num} in remediation_patterns.md",
            )

        # README CLI table must document --conv, --baseline-since, and --include-subagents
        for flag in ("`--conv`", "`--baseline-since`", "`--include-subagents`"):
            self.assertIn(flag, readme_md, f"Missing {flag} in README.md")

        # Dec 2026 skill/doc alignment: negative trigger, <=24KB SKILL.md body, <=1024-char description, and new hook/rule/manifest contracts
        m_fm = probe_environment.FRONTMATTER_BLOCK_RE.match(skill_md)
        self.assertIsNotNone(m_fm)
        _, fm_scalars, _ = probe_environment._extract_frontmatter_info(skill_md)
        self.assertIn("Don't use for", fm_scalars.get("description", ""))
        self.assertLessEqual(len(fm_scalars.get("description", "")), 1024)
        self.assertLessEqual(
            len(skill_md[m_fm.end() :].encode("utf-8")),
            probe_environment.SKILL_BODY_BYTE_CAP,
        )
        for token in (
            "overwriteResult",
            "continuationActive",
            "user_markdown",
            "learning_proposal.md",
            "rules.json",
            "agents.json",
            "marketplace_plugin_notes",
        ):
            self.assertIn(token, skill_md, f"Missing {token} in SKILL.md")
            self.assertIn(
                token, remed_md, f"Missing {token} in remediation_patterns.md"
            )


class TestAuditScopingAndAttribution(unittest.TestCase):
    """--conv / --baseline-since scoping, per-turn API normalization, heredoc and model attribution."""

    def _write_conv(self, brain, cid, ts, extra_steps=(), model_to=None, api=None):
        log_dir = brain / cid / ".system_generated" / "logs"
        log_dir.mkdir(parents=True)
        content = "<USER_REQUEST>do work</USER_REQUEST>"
        if model_to:
            content += (
                "<USER_SETTINGS_CHANGE>The user changed setting `Model Selection` "
                f"from None to {model_to}. No need to comment.</USER_SETTINGS_CHANGE>"
            )
        steps = [
            {
                "step_index": 0,
                "type": "USER_INPUT",
                "source": "USER_EXPLICIT",
                "created_at": ts,
                "content": content,
            }
        ]
        if api:
            steps.append(
                {
                    "step_index": 1,
                    "type": "PLANNER_RESPONSE",
                    "content": "ok",
                    "input_tokens": api[0],
                    "cache_read_tokens": api[1],
                    "output_tokens": api[2],
                }
            )
        steps += list(extra_steps)
        (log_dir / "transcript_full.jsonl").write_text(
            "\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8"
        )

    def _run(self, tmp_path, brain, **kwargs):
        out_dir = tmp_path / "out"
        with (
            mock.patch.object(
                audit_trajectories, "locate_antigravity_dir", return_value=tmp_path
            ),
            mock.patch.object(
                audit_trajectories, "locate_brain_directories", return_value=[brain]
            ),
            mock.patch.object(
                audit_trajectories, "locate_ide_workspace_storage", return_value=None
            ),
            mock.patch.object(
                audit_trajectories, "discover_git_repositories", return_value={}
            ),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            out = audit_trajectories.run_audit(
                output_dir=str(out_dir), max_conversations=None, **kwargs
            )
        return json.loads(Path(out).read_text(encoding="utf-8"))

    def test_heredoc_is_counted_separately_from_inline_py_c(self):
        """A python heredoc whose body mentions 'python3 -c' is a heredoc, not an inline script."""
        heredoc = (
            "python3 - <<'PY'\nlabel = 'Inline python3 -c / 100 cmds'\nprint(label)\nPY"
        )
        steps = [
            {
                "step_index": 2,
                "type": "PLANNER_RESPONSE",
                "content": "",
                "tool_calls": [
                    {
                        "name": "run_command",
                        "args": {"CommandLine": heredoc, "Cwd": "/tmp"},
                    }
                ],
            },
            {
                "step_index": 3,
                "type": "TOOL_RESPONSE",
                "content": "Command exited with code 0.\nOutput:\nInline",
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            self._write_conv(brain, "conv-h", "2026-10-15T10:00:00Z", steps)
            data = self._run(tmp_path, brain)
            self.assertEqual(data["py_c_multiline"]["total"], 0)
            self.assertEqual(data["py_c_oneline"]["total"], 0)
            self.assertEqual(data["heredoc_python"]["total"], 1)

    def test_conv_filter_reports_each_requested_conversation(self):
        """include_conv keeps only the named sessions (audit sessions included) and reports each one."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            self._write_conv(brain, "conv-a", "2026-10-15T10:00:00Z", api=(10, 90, 5))
            self._write_conv(brain, "conv-b", "2026-10-16T10:00:00Z", api=(20, 80, 5))
            self._write_conv(brain, "conv-c", "2026-10-17T10:00:00Z", api=(30, 70, 5))
            data = self._run(tmp_path, brain, include_conv="conv-a,conv-c")
            self.assertEqual(data["conversations"], 2)
            self.assertEqual(
                sorted(data["per_conversation"].keys()), ["conv-a", "conv-c"]
            )
            self.assertEqual(data["per_conversation"]["conv-c"]["conversations"], 1)

    def test_api_ground_truth_is_normalized_per_user_turn(self):
        """Context, fresh input and output are also reported per user turn (pooled)."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            self._write_conv(
                brain,
                "conv-a",
                "2026-10-15T10:00:00Z",
                api=(100, 900, 50),
                extra_steps=[
                    {
                        "step_index": 2,
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-10-15T10:05:00Z",
                        "content": "follow-up request",
                    },
                    {
                        "step_index": 3,
                        "type": "PLANNER_RESPONSE",
                        "content": "ok",
                        "input_tokens": 300,
                        "cache_read_tokens": 700,
                        "output_tokens": 150,
                    },
                ],
            )
            data = self._run(tmp_path, brain)
            api = data["api_tokens_ground_truth"]
            self.assertEqual(data["user_turns"], 2)
            self.assertEqual(api["context_per_turn"], 1000)
            self.assertEqual(api["fresh_input_per_turn"], 200)
            self.assertEqual(api["output_per_turn"], 100)
            self.assertNotEqual(
                api["context_per_turn"], api["total_api_context_processed"]
            )
            self.assertNotEqual(api["fresh_input_per_turn"], api["input_tokens_fresh"])
            self.assertNotEqual(api["output_per_turn"], api["output_tokens_model"])

    def test_baseline_since_bounds_the_baseline_cohort(self):
        """--baseline-since drops baseline sessions older than the given date."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            for cid, ts in [
                ("old", "2026-09-01T10:00:00Z"),
                ("recent", "2026-10-20T10:00:00Z"),
                ("target", "2026-10-26T10:00:00Z"),
            ]:
                self._write_conv(brain, cid, ts)
            data = self._run(
                tmp_path,
                brain,
                since_date="2026-10-25",
                baseline_since_date="2026-10-11",
                compare_mode=True,
            )
            self.assertEqual(data["comparison"]["baseline_window"]["conversations"], 1)
            self.assertEqual(data["comparison"]["target_window"]["conversations"], 1)
            self.assertTrue(data["baseline_since_filter"].startswith("2026-10-11"))

    def test_model_selection_is_parsed_and_carried_forward(self):
        """The model persists across sessions until the next explicit switch."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            self._write_conv(
                brain,
                "conv-1",
                "2026-10-15T10:00:00Z",
                model_to="Claude Opus 5.5 (Medium)",
            )
            self._write_conv(brain, "conv-2", "2026-10-16T10:00:00Z")
            self._write_conv(
                brain,
                "conv-3",
                "2026-10-17T10:00:00Z",
                model_to="Gemini 4 Argon (Medium)",
            )
            data = self._run(tmp_path, brain, include_conv="conv-1,conv-2,conv-3")
            per = data["per_conversation"]
            self.assertEqual(
                per["conv-2"]["model_mix"], {"Claude Opus 5.5 (Medium)": 1}
            )
            self.assertEqual(per["conv-3"]["model_mix"], {"Gemini 4 Argon (Medium)": 1})
            self.assertEqual(data["model_mix"]["Claude Opus 5.5 (Medium)"], 2)

    def test_cli_exposes_new_scoping_flags(self):
        import subprocess

        r = subprocess.run(
            [
                sys.executable,
                str(EFFICIENCY_SCRIPTS / "audit_trajectories.py"),
                "--help",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertIn("--conv", r.stdout)
        self.assertIn("--baseline-since", r.stdout)

    def test_heredoc_tab_indented_body_is_stripped(self):
        """A tab-indented <<- heredoc containing 'python3 -c' in body is counted as heredoc, not inline."""
        heredoc = "python3 - <<-PY\n\tline = 'python3 -c inline'\n\tprint(line)\n\tPY"
        extra = [
            {
                "step_index": 2,
                "type": "PLANNER_RESPONSE",
                "content": "",
                "tool_calls": [
                    {
                        "name": "run_command",
                        "args": {"CommandLine": heredoc, "Cwd": "/tmp"},
                    }
                ],
            },
            {
                "step_index": 3,
                "type": "TOOL_RESPONSE",
                "content": "Command exited with code 0.\nOutput:\nInline",
            },
        ]
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            self._write_conv(
                brain, "conv-tab-h", "2026-10-15T10:00:00Z", extra_steps=extra
            )
            data = self._run(tmp_path, brain)
            self.assertEqual(data["py_c_multiline"]["total"], 0)
            self.assertEqual(data["py_c_oneline"]["total"], 0)
            self.assertEqual(data["heredoc_python"]["total"], 1)

    def test_positional_arguments_compatibility(self):
        """Calling parse_conversations and run_audit positionally preserves existing argument mapping."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            self._write_conv(brain, "conv-pos", "2026-10-15T10:00:00Z")
            convs, total = audit_trajectories.parse_conversations(
                [brain],
                {},
                None,
                None,
                None,
                None,
                None,
                None,
                True,  # auto_exclude_audit
                False,  # compare_mode
            )
            self.assertEqual(len(convs), 1)
            self.assertEqual(total, 1)

            out_dir = tmp_path / "out"
            with (
                mock.patch.object(
                    audit_trajectories, "locate_antigravity_dir", return_value=tmp_path
                ),
                mock.patch.object(
                    audit_trajectories, "locate_brain_directories", return_value=[brain]
                ),
                mock.patch.object(
                    audit_trajectories,
                    "locate_ide_workspace_storage",
                    return_value=None,
                ),
                mock.patch.object(
                    audit_trajectories, "discover_git_repositories", return_value={}
                ),
                mock.patch("sys.stdout", new_callable=io.StringIO),
            ):
                out = audit_trajectories.run_audit(
                    str(out_dir),
                    100,
                    None,
                    None,
                    None,
                    None,
                    None,
                    True,  # auto_exclude_audit
                    False,  # compare_mode
                    False,  # print_summary
                )
                data = json.loads(Path(out).read_text(encoding="utf-8"))
                self.assertEqual(data["conversations"], 1)

    def test_conv_filter_preserves_unselected_model_history(self):
        """A conversation selected by --conv inherits model set by an unselected previous conversation."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            self._write_conv(
                brain,
                "conv-1",
                "2026-10-15T10:00:00Z",
                model_to="Claude Opus 5.5 (Medium)",
            )
            self._write_conv(brain, "conv-2", "2026-10-16T10:00:00Z")
            data = self._run(tmp_path, brain, include_conv="conv-2")
            self.assertEqual(data["conversations"], 1)
            self.assertEqual(
                data["per_conversation"]["conv-2"]["model_mix"],
                {"Claude Opus 5.5 (Medium)": 1},
            )
            self.assertEqual(data["model_mix"]["Claude Opus 5.5 (Medium)"], 1)

    def test_model_changes_applied_at_event_times(self):
        """Conversations starting before a mid-session model switch do not inherit that model."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            extra_conv1 = [
                {
                    "step_index": 1,
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "created_at": "2026-10-15T12:00:00Z",
                    "content": "<USER_SETTINGS_CHANGE>\nThe user changed setting `Model Selection` from None to Claude Opus 5.5 (Medium).\n</USER_SETTINGS_CHANGE>",
                },
            ]
            self._write_conv(
                brain, "conv-1", "2026-10-15T10:00:00Z", extra_steps=extra_conv1
            )
            self._write_conv(brain, "conv-2", "2026-10-15T11:00:00Z")
            self._write_conv(brain, "conv-3", "2026-10-15T13:00:00Z")

            data = self._run(tmp_path, brain, include_conv="conv-1,conv-2,conv-3")
            per = data["per_conversation"]
            self.assertEqual(
                per["conv-1"]["model_mix"], {"Claude Opus 5.5 (Medium)": 1}
            )
            self.assertEqual(per["conv-2"]["model_mix"], {"unknown": 1})
            self.assertEqual(
                per["conv-3"]["model_mix"], {"Claude Opus 5.5 (Medium)": 1}
            )

    def test_empty_conv_selection_raises_value_error(self):
        """Passing an empty string or whitespace/commas to include_conv raises ValueError."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            self._write_conv(brain, "conv-1", "2026-10-15T10:00:00Z")
            with self.assertRaises(ValueError):
                self._run(tmp_path, brain, include_conv="")
            with self.assertRaises(ValueError):
                self._run(tmp_path, brain, include_conv=" , ")


class TestAuditHardeningAndParity(unittest.TestCase):
    def _write_steps(self, brain_dir, conv_id, steps):
        log_dir = brain_dir / conv_id / ".system_generated" / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / "transcript_full.jsonl", "w", encoding="utf-8") as f:
            for step in steps:
                f.write(json.dumps(step) + "\n")

    def _run_with_brain(self, tmp_path, brain_dir, config_dir=None, **kwargs):
        out_dir = tmp_path / "out"
        with (
            mock.patch.object(
                audit_trajectories, "locate_antigravity_dir", return_value=tmp_path
            ),
            mock.patch.object(
                audit_trajectories,
                "locate_brain_directories",
                return_value=[brain_dir],
            ),
            mock.patch.object(
                audit_trajectories,
                "locate_ide_workspace_storage",
                return_value=None,
            ),
            mock.patch.object(
                audit_trajectories,
                "discover_git_repositories",
                return_value={},
            ),
        ):
            out_file = audit_trajectories.run_audit(
                output_dir=str(out_dir),
                config_dir=config_dir,
                **kwargs,
            )
        return json.loads(Path(out_file).read_text(encoding="utf-8"))

    def test_interactive_vs_subagent_separation_and_total_cost(self):
        """Interactive sessions stay cleanly separated from user_turns==0 subagents while preserving total API spend."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"

            # 1 interactive session (2 user turns, 1,000 total API tokens)
            self._write_steps(
                brain,
                "interactive-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-10T10:00:00Z",
                        "content": "<USER_REQUEST>Build feature</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-10T10:00:05Z",
                        "content": "Done step 1",
                        "input_tokens": 200,
                        "cache_read_tokens": 700,
                        "output_tokens": 100,
                    },
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-10T10:01:00Z",
                        "content": "<USER_REQUEST>Follow up</USER_REQUEST>",
                    },
                ],
            )
            # 3 subagent/headless sessions (0 user turns, 500 total API tokens each = 1,500)
            for idx in range(1, 4):
                self._write_steps(
                    brain,
                    f"subagent-{idx}",
                    [
                        {
                            "type": "SYSTEM_MESSAGE",
                            "source": "SYSTEM_SDK",
                            "created_at": f"2026-11-10T10:0{idx}:00Z",
                            "content": "Subagent task prompt",
                        },
                        {
                            "type": "PLANNER_RESPONSE",
                            "source": "MODEL",
                            "created_at": f"2026-11-10T10:0{idx}:05Z",
                            "content": "Subagent reply",
                            "input_tokens": 100,
                            "cache_read_tokens": 350,
                            "output_tokens": 50,
                        },
                    ],
                )

            data = self._run_with_brain(tmp_path, brain, config_dir=tmp_path / "nocfg")
            self.assertEqual(data["conversations"], 1)
            self.assertEqual(data["interactive_conversations"], 1)
            self.assertEqual(data["subagent_or_headless_conversations"], 3)
            self.assertGreaterEqual(data["median_turns_per_conv"], 1.0)
            self.assertEqual(data["median_turns_per_conv"], 2.0)
            self.assertEqual(
                data["api_tokens_ground_truth"]["total_api_tokens_all"], 1000
            )
            self.assertEqual(data["subagent_summary"]["conversations"], 3)
            self.assertEqual(
                data["subagent_summary"]["api_tokens_ground_truth"][
                    "total_api_tokens_all"
                ],
                1500,
            )
            self.assertEqual(data["total_api_tokens_including_subagents"], 2500)

            # With --include-subagents, all 4 conversations are merged into primary cohort
            merged = self._run_with_brain(
                tmp_path,
                brain,
                config_dir=tmp_path / "nocfg",
                include_subagents=True,
            )
            self.assertEqual(merged["conversations"], 4)
            self.assertEqual(merged["median_turns_per_conv"], 0.0)
            self.assertEqual(
                merged["api_tokens_ground_truth"]["total_api_tokens_all"], 2500
            )

    def test_antigravity_2_0_tool_parity(self):
        """Antigravity 2.0 tools (read_file/write_file/edit_file) produce identical metrics to legacy tools."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain_legacy = tmp_path / "brain_legacy"
            brain_v2 = tmp_path / "brain_v2"
            target_path = "/workspace/demo/app.py"

            def _make_steps(read_tool, write_tool, edit_tool, path_key):
                return [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-10T10:00:00Z",
                        "content": "<USER_REQUEST>Refactor app.py</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-10T10:00:01Z",
                        "content": "Reading",
                        "tool_calls": [
                            {
                                "name": read_tool,
                                "args": {
                                    path_key: target_path,
                                    "StartLine": 1,
                                    "EndLine": 10,
                                },
                            },
                            {
                                "name": read_tool,
                                "args": {
                                    path_key: target_path,
                                    "StartLine": 6,
                                    "EndLine": 15,
                                },
                            },
                            {
                                "name": read_tool,
                                "args": {path_key: "/workspace/demo/other.py"},
                            },
                        ],
                    },
                    {"type": "GENERIC", "source": "MODEL", "content": "x" * 100},
                    {"type": "GENERIC", "source": "MODEL", "content": "y" * 100},
                    {"type": "GENERIC", "source": "MODEL", "content": "z" * 200},
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-10T10:00:05Z",
                        "content": "Editing and writing",
                        "tool_calls": [
                            {
                                "name": edit_tool,
                                "args": {path_key: target_path, "Replacement": "ok"},
                            },
                            {
                                "name": write_tool,
                                "args": {
                                    path_key: "/workspace/demo/new.py",
                                    "Content": "a",
                                },
                            },
                            {
                                "name": write_tool,
                                "args": {
                                    path_key: "/workspace/demo/over.py",
                                    "Overwrite": True,
                                    "Content": "b",
                                },
                            },
                            {
                                "name": write_tool,
                                "args": {
                                    path_key: "/workspace/demo/log.txt",
                                    "Append": True,
                                    "Content": "c",
                                },
                            },
                            {
                                "name": "call_mcp_tool",
                                "args": {
                                    "ServerName": "stitch",
                                    "ToolName": "list_projects",
                                },
                            },
                            {
                                "name": "invoke_subagent",
                                "args": {"TypeName": "research", "Prompt": "check"},
                            },
                            {"name": "run_workflow", "args": {"Description": "fanout"}},
                            {"name": "swarm", "args": {"action": "status"}},
                        ],
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-10T10:00:09Z",
                        "content": "Post-edit read",
                        "tool_calls": [
                            {
                                "name": read_tool,
                                "args": {
                                    path_key: target_path,
                                    "StartLine": 1,
                                    "EndLine": 10,
                                },
                            }
                        ],
                    },
                    {"type": "GENERIC", "source": "MODEL", "content": "x" * 100},
                ]

            self._write_steps(
                brain_legacy,
                "legacy-1",
                _make_steps(
                    "view_file", "write_to_file", "replace_file_content", "TargetFile"
                ),
            )
            self._write_steps(
                brain_v2,
                "v2-1",
                _make_steps("read_file", "write_file", "edit_file", "Path"),
            )

            d_legacy = self._run_with_brain(
                tmp_path / "l", brain_legacy, config_dir=tmp_path / "nocfg"
            )
            d_v2 = self._run_with_brain(
                tmp_path / "v", brain_v2, config_dir=tmp_path / "nocfg"
            )

            for key in (
                "file_views",
                "unbounded_views",
                "unbounded_view_pct",
                "unbounded_view_tokens",
                "bounded_view_tokens",
                "file_view_overlap",
                "write_to_file_modes",
                "surgical_edits",
                "surgical_edit_ratio_pct",
                "total_tool_calls",
            ):
                self.assertEqual(d_legacy[key], d_v2[key], f"Parity mismatch on {key}")

            self.assertEqual(d_v2["file_view_overlap"]["unmodified_overlap_pct"], 16.67)
            self.assertEqual(d_v2["file_view_overlap"]["gross_overlap_pct"], 50.0)
            self.assertEqual(
                d_v2["write_to_file_modes"],
                {"create": 1, "overwrite": 1, "append": 1},
            )
            self.assertEqual(d_v2["surgical_edits"], 1)
            self.assertEqual(d_v2["surgical_edit_ratio_pct"], 50.0)
            for t in ("call_mcp_tool", "invoke_subagent", "run_workflow", "swarm"):
                self.assertEqual(d_v2["tool_call_counts"][t], 1)

    def test_pretooluse_hook_denials_isolated_from_runtime_failures(self):
        """PreToolUse denials are counted in hook_denials.by_guard and do not inflate runtime failures."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            self._write_steps(
                brain,
                "hook-conv",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-10T10:00:00Z",
                        "content": "<USER_REQUEST>Run checks</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-10T10:00:01Z",
                        "content": "Calling tools",
                        "tool_calls": [
                            {
                                "name": "run_command",
                                "args": {"CommandLine": "git status"},
                            },
                            {
                                "name": "read_file",
                                "args": {"Path": "/workspace/big.json"},
                            },
                            {
                                "name": "run_command",
                                "args": {"CommandLine": "python3 missing.py"},
                            },
                            {
                                "name": "run_command",
                                "args": {"CommandLine": "echo ok"},
                            },
                            {
                                "name": "edit_file",
                                "args": {"Path": "/workspace/a.py"},
                            },
                        ],
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "content": "Encountered error in step execution: tool call denied by pre-tool hook: Git Worktree Boundary: outside repo",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "content": "Encountered error in step execution: tool call denied by pre-tool hook: Bounded Read Guard: file too large",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "content": "Command exited with code 1.\nTraceback (most recent call last):\nFileNotFoundError",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "content": "Command exited with code 0.\nok",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "content": "Blocked by PreToolUse: Surgical Diff Guard: use edit_file",
                    },
                ],
            )
            data = self._run_with_brain(tmp_path, brain, config_dir=tmp_path / "nocfg")
            # Only 2 commands actually executed (missing.py failed, echo ok succeeded); 1 hook-denied run_command excluded
            self.assertEqual(data["commands"], 2)
            self.assertEqual(data["failures"], 1)
            self.assertEqual(data["failure_rate_pct"], 50.0)
            self.assertEqual(data["hook_denials"]["total"], 3)
            self.assertEqual(data["hook_denials"]["per_100_tool_calls"], 60.0)
            self.assertEqual(
                data["hook_denials"]["by_guard"],
                {
                    "Git Worktree Boundary": 1,
                    "Bounded Read Guard": 1,
                    "Surgical Diff Guard": 1,
                },
            )

    def test_cache_drift_diagnostics(self):
        """Compactions, mid-conversation model switches, long uncompacted sessions, and PreInvocation messages are counted."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"

            # Conv 1: initial model selection (not a switch) + 1 mid-conv switch + 2 compactions + 2 persistent PreInvocation messages
            self._write_steps(
                brain,
                "drift-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-10T10:00:00Z",
                        "content": "<USER_REQUEST>Start</USER_REQUEST><USER_SETTINGS_CHANGE>The user changed setting `Model Selection` from None to Gemini 4 Neon (Medium).</USER_SETTINGS_CHANGE>",
                    },
                    {
                        "type": "SYSTEM_MESSAGE",
                        "source": "SYSTEM_SDK",
                        "created_at": "2026-11-10T10:00:01Z",
                        "content": "<SYSTEM_MESSAGE>\nThe following system message was injected by a PreInvocation hook:\n[CONTRACT DIARY: read ARCHITECTURE.md]\n</SYSTEM_MESSAGE>",
                    },
                    {
                        "type": "CHECKPOINT",
                        "source": "SYSTEM",
                        "created_at": "2026-11-10T10:05:00Z",
                        "content": "# Resuming from a compaction\nSummary 1",
                    },
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-10T10:06:00Z",
                        "content": "<USER_REQUEST>Switch model</USER_REQUEST><USER_SETTINGS_CHANGE>The user changed setting `Model Selection` from Gemini 4 Neon (Medium) to Claude Opus 5.5 (High).</USER_SETTINGS_CHANGE>",
                    },
                    {
                        "type": "SYSTEM_MESSAGE",
                        "source": "SYSTEM_SDK",
                        "created_at": "2026-11-10T10:06:01Z",
                        "content": "<SYSTEM_MESSAGE>\n[ZERO-SLASH MANDATE: Active skill triggers detected]\n</SYSTEM_MESSAGE>",
                    },
                    {
                        "type": "CHECKPOINT",
                        "source": "SYSTEM",
                        "created_at": "2026-11-10T10:10:00Z",
                        "content": "# Resuming from a compaction\nSummary 2",
                    },
                ],
            )
            # Conv 2: 16 user turns with 0 compactions -> counted in long_convs_without_compaction
            long_steps = [
                {
                    "type": "USER_INPUT",
                    "source": "USER_EXPLICIT",
                    "created_at": f"2026-11-10T11:{i:02d}:00Z",
                    "content": f"<USER_REQUEST>Turn {i}</USER_REQUEST>",
                }
                for i in range(16)
            ]
            self._write_steps(brain, "drift-long", long_steps)

            data = self._run_with_brain(tmp_path, brain, config_dir=tmp_path / "nocfg")
            diag = data["cache_drift_diagnostics"]
            self.assertEqual(diag["compactions_total"], 2)
            self.assertEqual(diag["convs_with_compaction"], 1)
            self.assertEqual(diag["long_convs_without_compaction"], 1)
            self.assertEqual(diag["model_switches_total"], 1)
            self.assertEqual(diag["convs_with_model_switch"], 1)
            self.assertEqual(diag["persistent_hook_system_messages"]["count"], 2)
            self.assertGreater(diag["persistent_hook_system_messages"]["tokens"], 0)

    def test_four_channel_customization_attribution_zero_truncation_and_excludes_audit(
        self,
    ):
        """All 4 channels (skill_read, cli_or_script, mcp, agent) are attributed with zero truncation and audit sessions excluded."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            cfg = tmp_path / "config"
            cfg.mkdir()

            # Configure installed plugins, MCP servers, 30 standalone skills, and custom/plugin agents
            (cfg / "config.json").write_text(
                json.dumps(
                    {
                        "plugins": {
                            "gdocs": {"enabled": True},
                            "gsheets": {"enabled": True},
                            "gdrive": {"enabled": True},
                            "firebase": {"enabled": True},
                            "unused-plugin": {"enabled": False},
                        }
                    }
                ),
                encoding="utf-8",
            )
            (cfg / "mcp_config.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "firebase-mcp-server": {},
                            "medical-terminology": {},
                        }
                    }
                ),
                encoding="utf-8",
            )
            (cfg / "plugins" / "firebase" / "agents").mkdir(parents=True)
            (
                cfg / "plugins" / "firebase" / "agents" / "firestore-rules-author.md"
            ).write_text("# agent", encoding="utf-8")
            (cfg / "agents").mkdir(parents=True)
            (cfg / "agents" / "code-auditor.md").write_text("# agent", encoding="utf-8")
            for idx in range(1, 31):
                sdir = cfg / "skills" / f"skill-{idx:02d}"
                sdir.mkdir(parents=True)
                (sdir / "SKILL.md").write_text(f"# skill {idx}", encoding="utf-8")

            # Normal interactive session exercising all 4 channels + 30 distinct skills (beyond top-25)
            skill_read_calls = [
                {
                    "name": "read_file",
                    "args": {
                        "Path": f"/fake-home/.gemini/config/skills/skill-{idx:02d}/SKILL.md",
                        "StartLine": 1,
                        "EndLine": 10,
                    },
                }
                for idx in range(1, 31)
            ]
            self._write_steps(
                brain,
                "work-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-10T10:00:00Z",
                        "content": "<USER_REQUEST>Use docs, sheets, drive, firebase, skills</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-10T10:00:02Z",
                        "content": "Executing",
                        "tool_calls": [
                            *skill_read_calls,
                            {
                                "name": "run_command",
                                "args": {
                                    "CommandLine": "AGY_ACCOUNT=work gdocs read 123"
                                },
                            },
                            {
                                "name": "run_command",
                                "args": {
                                    "CommandLine": "gsheets get abc && gdrive list"
                                },
                            },
                            {
                                "name": "run_command",
                                "args": {
                                    "CommandLine": "python3 /fake-home/.gemini/config/skills/skill-30/scripts/run.py"
                                },
                            },
                            {
                                "name": "call_mcp_tool",
                                "args": {
                                    "ServerName": "firebase-mcp-server",
                                    "ToolName": "firebase_list_projects",
                                },
                            },
                            {
                                "name": "call_mcp_tool",
                                "args": {
                                    "ServerName": "medical-terminology",
                                    "ToolName": "icd10_search",
                                },
                            },
                            {
                                "name": "invoke_subagent",
                                "args": {
                                    "TypeName": "firestore-rules-author",
                                    "Prompt": "write rules",
                                },
                            },
                            {
                                "name": "invoke_subagent",
                                "args": {
                                    "TypeName": "code-auditor",
                                    "Prompt": "audit",
                                },
                            },
                        ],
                    },
                ],
            )
            # Audit session that MUST be excluded from customization_usage by default
            self._write_steps(
                brain,
                "audit-meta",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-10T12:00:00Z",
                        "content": "<USER_REQUEST>/improve-agent-efficiency check</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-10T12:00:02Z",
                        "content": "Running",
                        "tool_calls": [
                            {
                                "name": "run_command",
                                "args": {"CommandLine": "gdocs list"},
                            }
                        ],
                    },
                ],
            )

            data = self._run_with_brain(tmp_path, brain, config_dir=cfg)
            cu = data["customization_usage"]
            # CLI-backed plugins attributed accurately (audit session excluded -> gdocs == 1, not 2)
            self.assertEqual(cu["plugins"]["gdocs"]["cli_or_script"], 1)
            self.assertEqual(cu["plugins"]["gdocs"]["total"], 1)
            self.assertEqual(cu["plugins"]["gsheets"]["cli_or_script"], 1)
            self.assertEqual(cu["plugins"]["gdrive"]["cli_or_script"], 1)
            # Plugin-owned MCP server + plugin-bundled agent both attributed to firebase plugin
            self.assertEqual(cu["plugins"]["firebase"]["mcp"], 1)
            self.assertEqual(cu["plugins"]["firebase"]["agent"], 1)
            self.assertEqual(cu["plugins"]["firebase"]["total"], 2)
            self.assertEqual(cu["plugins"]["unused-plugin"]["total"], 0)
            self.assertFalse(cu["plugins"]["unused-plugin"]["enabled"])
            # Zero top-25 truncation: all 30 skills present, and skill-30 has both skill_read + cli_or_script
            self.assertEqual(len(cu["skills"]), 30)
            self.assertEqual(cu["skills"]["skill-30"]["skill_read"], 1)
            self.assertEqual(cu["skills"]["skill-30"]["cli_or_script"], 1)
            self.assertEqual(cu["skills"]["skill-30"]["total"], 2)
            # MCP & Agents
            self.assertEqual(cu["mcp_servers"]["firebase-mcp-server"]["mcp"], 1)
            self.assertEqual(cu["mcp_servers"]["medical-terminology"]["mcp"], 1)
            self.assertEqual(cu["agents"]["firestore-rules-author"]["agent"], 1)
            self.assertEqual(cu["agents"]["code-auditor"]["agent"], 1)

    def test_api_ground_truth_exact_aggregation_without_double_counting(self):
        """API ground-truth tokens (input, cache_creation, cache_read, output, cache_hit_rate_pct) match exact math."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"

            self._write_steps(
                brain,
                "gt-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-10T10:00:00Z",
                        "content": "<USER_REQUEST>Task 1</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-10T10:00:05Z",
                        "content": "Answer 1",
                        "input_tokens": 1000,
                        "cache_creation_input_tokens": 500,
                        "cache_read_tokens": 8500,
                        "output_tokens": 400,
                    },
                ],
            )
            self._write_steps(
                brain,
                "gt-2",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-10T11:00:00Z",
                        "content": "<USER_REQUEST>Task 2</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-10T11:00:05Z",
                        "content": "Answer 2",
                        "input_tokens": 500,
                        "cache_read_tokens": 9500,
                        "output_tokens": 600,
                    },
                ],
            )

            data = self._run_with_brain(tmp_path, brain, config_dir=tmp_path / "nocfg")
            gt = data["api_tokens_ground_truth"]
            self.assertTrue(gt["has_ground_truth"])
            # Fresh input = (1000 + 500) + 500 = 2000 (no double-counting!)
            self.assertEqual(gt["input_tokens_fresh"], 2000)
            self.assertEqual(gt["cache_creation_input_tokens"], 500)
            # Cache read = 8500 + 9500 = 18000
            self.assertEqual(gt["cache_read_tokens"], 18000)
            # Output = 400 + 600 = 1000
            self.assertEqual(gt["output_tokens_model"], 1000)
            # Context = 2000 + 18000 = 20000; Total all = 21000
            self.assertEqual(gt["total_api_context_processed"], 20000)
            self.assertEqual(gt["total_api_tokens_all"], 21000)
            self.assertEqual(gt["fresh_input_per_conv"], 1000)
            self.assertEqual(gt["cache_read_per_conv"], 9000)
            self.assertEqual(gt["output_per_conv"], 500)
            self.assertEqual(gt["context_per_conv"], 10000)
            self.assertEqual(gt["total_api_per_conv"], 10500)
            # Cache hit rate = 18000 / 20000 * 100 = 90.0%
            self.assertEqual(gt["cache_hit_rate_pct"], 90.0)

    def test_pr4_hardening_regressions(self):
        """Regression tests for PR #4 review findings (denial envelope, quoting, epoch, settings, manifests, quotas)."""
        # 1. Quote-aware command segmentation
        self.assertEqual(
            audit_trajectories.extract_command_executables(
                'rg "foo|firebase|gdocs" src/ && gdocs list | jq .'
            ),
            ["rg", "gdocs", "jq"],
        )
        self.assertEqual(
            audit_trajectories.extract_command_executables(
                "python3 -c 'import os; gdocs = 1; firebase = 2'"
            ),
            ["python3"],
        )

        # 2. Hook denial envelope ignores executed command output & DONE status
        self.assertIsNone(
            audit_trajectories.extract_hook_denial_guard(
                "Command exited with code 1.\n\nCommand output:\nBlocked by PreToolUse: Bounded Read Guard"
            )
        )
        self.assertIsNone(
            audit_trajectories.extract_hook_denial_guard(
                {
                    "status": "DONE",
                    "content": "Blocked by PreToolUse: Bounded Read Guard",
                }
            )
        )
        self.assertEqual(
            audit_trajectories.extract_hook_denial_guard(
                {
                    "status": "ERROR",
                    "content": "Encountered error in step execution: tool call denied by pre-tool hook: Bounded Read Guard: too large",
                }
            ),
            "Bounded Read Guard",
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            cfg = tmp_path / "cfg"

            # 3. Malformed non-dict plugin.json is skipped without crashing
            bad_pdir = cfg / "plugins" / "bad-plugin"
            bad_pdir.mkdir(parents=True)
            (bad_pdir / "plugin.json").write_text(
                '["not", "a", "dict"]', encoding="utf-8"
            )
            good_pdir = cfg / "plugins" / "good-plugin"
            good_pdir.mkdir(parents=True)
            (good_pdir / "plugin.json").write_text(
                '{"disabled": false}', encoding="utf-8"
            )

            # 4. Denied edit preserves file_lines_read_epoch; prose model-switch ignored;
            #    command output quoting hook denial still counted as failure.
            self._write_steps(
                brain,
                "interactive-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-12T10:00:00Z",
                        "content": (
                            "<USER_REQUEST>User prose: changed setting `Model Selection` from Alpha to Beta.</USER_REQUEST>"
                            "<USER_SETTINGS_CHANGE>The user changed setting `Model Selection` from None to ModelA.</USER_SETTINGS_CHANGE>"
                        ),
                    },
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-12T10:01:00Z",
                        "content": (
                            "<USER_REQUEST>Switch now</USER_REQUEST>"
                            "<USER_SETTINGS_CHANGE>The user changed setting `Model Selection` from ModelA to ModelB.</USER_SETTINGS_CHANGE>"
                        ),
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-12T10:02:00Z",
                        "content": "Read, denied edit, re-read, and failing command quoting denial",
                        "tool_calls": [
                            {
                                "name": "read_file",
                                "args": {
                                    "Path": "/ws/a.py",
                                    "StartLine": 1,
                                    "EndLine": 10,
                                },
                            },
                            {
                                "name": "edit_file",
                                "args": {"Path": "/ws/a.py", "Replacement": "x"},
                            },
                            {
                                "name": "read_file",
                                "args": {
                                    "Path": "/ws/a.py",
                                    "StartLine": 1,
                                    "EndLine": 10,
                                },
                            },
                            {
                                "name": "run_command",
                                "args": {"CommandLine": "python3 fail.py"},
                            },
                            {
                                "name": "run_command",
                                "args": {"CommandLine": '"echo" "notes; gdrive list"'},
                            },
                        ],
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "DONE",
                        "content": "ok",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "ERROR",
                        "content": "Blocked by PreToolUse: Surgical Diff Guard: denied",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "DONE",
                        "content": "ok",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "DONE",
                        "content": "Command exited with code 1.\nBlocked by PreToolUse: Bounded Read Guard",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "DONE",
                        "content": "Command exited with code 0.\nnotes; gdrive list",
                    },
                ],
            )
            # Older interactive conv (exceeds limit=1) and older headless conv (must still be collected!)
            self._write_steps(
                brain,
                "interactive-2-older",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-11T10:00:00Z",
                        "content": "<USER_REQUEST>Older interactive</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-11T10:00:05Z",
                        "content": "Done",
                        "input_tokens": 9999,
                    },
                ],
            )
            self._write_steps(
                brain,
                "headless-oldest",
                [
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-10T10:00:00Z",
                        "content": "Subagent run",
                        "input_tokens": 700,
                        "output_tokens": 50,
                    }
                ],
            )

            data = self._run_with_brain(
                tmp_path / "run1", brain, config_dir=cfg, max_conversations=1
            )
            # Malformed plugin skipped, valid plugin discovered
            self.assertNotIn("bad-plugin", data["customization_usage"]["plugins"])
            self.assertIn("good-plugin", data["customization_usage"]["plugins"])
            # Only 1 genuine mid-conv model switch (prose in USER_REQUEST ignored)
            self.assertEqual(data["cache_drift_diagnostics"]["model_switches_total"], 1)
            # Denied edit did NOT reset epoch: 10 lines read twice -> 50% unmodified overlap
            self.assertEqual(data["file_view_overlap"]["unmodified_overlap_pct"], 50.0)
            # Command quoting "Blocked by PreToolUse" still counted as failure, not denial;
            # '"echo" "notes; gdrive list"' succeeds without falsely crediting gdrive
            self.assertEqual(data["commands"], 2)
            self.assertEqual(data["failures"], 1)
            self.assertEqual(
                data["customization_usage"]["plugins"]
                .get("gdrive", {})
                .get("cli_or_script", 0),
                0,
            )
            self.assertEqual(data["hook_denials"]["total"], 1)
            self.assertEqual(
                data["hook_denials"]["by_guard"], {"Surgical Diff Guard": 1}
            )
            # Primary capped at 1 interactive, but older headless still collected
            self.assertEqual(data["conversations"], 1)
            self.assertEqual(data["interactive_conversations"], 1)
            self.assertEqual(data["subagent_or_headless_conversations"], 1)
            self.assertEqual(data["total_api_tokens_including_subagents"], 750)

            # 5. Explicit --conv headless IDs are subject to max_conversations
            self._write_steps(
                brain,
                "headless-second",
                [
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-10T11:00:00Z",
                        "content": "Subagent 2",
                        "input_tokens": 300,
                    }
                ],
            )
            conv_limited = self._run_with_brain(
                tmp_path / "run2",
                brain,
                config_dir=cfg,
                include_conv="headless-oldest,headless-second",
                max_conversations=1,
            )
            self.assertEqual(conv_limited["conversations"], 1)
            self.assertEqual(conv_limited["subagent_or_headless_conversations"], 1)

            # 6. --include-subagents + --limit still collects older headless sessions
            #    in both standard mode and --compare mode
            incl_std = self._run_with_brain(
                tmp_path / "run3",
                brain,
                config_dir=cfg,
                include_subagents=True,
                max_conversations=1,
            )
            # Primary sample capped at 1 (newest interactive-1), while both older headless sessions are collected
            self.assertEqual(incl_std["conversations"], 1)
            self.assertEqual(incl_std["subagent_or_headless_conversations"], 2)
            self.assertEqual(incl_std["subagent_summary"]["conversations"], 2)
            self.assertEqual(incl_std["total_api_tokens_including_subagents"], 1050)

            # Add an older target-window headless session (after 2026-11-12T00:00:00Z)
            self._write_steps(
                brain,
                "headless-target-older",
                [
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-12T08:00:00Z",
                        "content": "Target subagent",
                        "input_tokens": 200,
                    }
                ],
            )
            incl_cmp = self._run_with_brain(
                tmp_path / "run4",
                brain,
                config_dir=cfg,
                since_date="2026-11-12T00:00:00Z",
                compare_mode=True,
                include_subagents=True,
                max_conversations=1,
            )
            cmp_block = incl_cmp["comparison"]
            self.assertEqual(cmp_block["target_window"]["conversations"], 1)
            self.assertEqual(cmp_block["baseline_window"]["conversations"], 1)
            self.assertEqual(cmp_block["target_subagent_summary"]["conversations"], 1)
            self.assertEqual(cmp_block["baseline_subagent_summary"]["conversations"], 2)
            self.assertEqual(
                cmp_block["target_total_api_tokens_including_subagents"], 200
            )
            self.assertEqual(
                cmp_block["baseline_total_api_tokens_including_subagents"],
                9999 + 1050,
            )

    def test_pr4_followup_attribution_and_ratio_regressions(self):
        """Regression tests for shell comments, denied CLI/edit handling, script-position attribution, and mcp_ calls."""
        # 1. Shell comment handling in _split_shell_segments / extract_command_executables
        self.assertEqual(
            audit_trajectories.extract_command_executables(
                'echo "a # ; firebase" # ; gdrive list\ngdocs list'
            ),
            ["echo", "gdocs"],
        )
        # Escaped whitespace before '#' is NOT a word boundary (Bash runs gdrive)
        self.assertEqual(
            audit_trajectories.extract_command_executables(
                r"echo foo\ #suffix; gdrive list"
            ),
            ["echo", "gdrive"],
        )
        # Backslash-newline preserves preceding word boundary (comment vs continued word)
        self.assertEqual(
            audit_trajectories.extract_command_executables(
                "echo ok \\\n# note; gdrive list\ngdocs list"
            ),
            ["echo", "gdocs"],
        )
        self.assertEqual(
            audit_trajectories.extract_command_executables(
                "echo foo\\\n#suffix; gdrive list"
            ),
            ["echo", "gdrive"],
        )

        # 2. Script path attribution only in executable or interpreter-operand position
        self.assertEqual(
            audit_trajectories.extract_command_script_targets(
                "echo skills/shinystat/scripts/run.py"
            ),
            [],
        )
        self.assertEqual(
            audit_trajectories.extract_command_script_targets(
                "python3 -c \"print('skills/shinystat/scripts/run.py')\""
            ),
            [],
        )
        self.assertEqual(
            audit_trajectories.extract_command_script_targets(
                "python3 skills/shinystat/scripts/run.py --arg 1 && ./plugins/demo/bin/go.sh"
            ),
            [("skills", "shinystat"), ("plugins", "demo")],
        )

        # 3. End-to-end: denied gdrive not credited, blocked edit + accepted overwrite => 0% ratio,
        #    direct mcp_<serverName>_<toolName> with underscores credited to server + parent plugin
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain"
            cfg = tmp_path / "cfg"
            pdir = cfg / "plugins" / "custom-plug"
            pdir.mkdir(parents=True)
            (pdir / "plugin.json").write_text('{"disabled": false}', encoding="utf-8")
            (pdir / "mcp_config.json").write_text(
                json.dumps({"mcpServers": {"my_custom_srv": {"command": "node"}}}),
                encoding="utf-8",
            )

            self._write_steps(
                brain,
                "e2e-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-15T10:00:00Z",
                        "content": "<USER_REQUEST>Run tools</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-15T10:00:01Z",
                        "content": "Execute",
                        "tool_calls": [
                            {
                                "name": "run_command",
                                "args": {"CommandLine": "gdrive list"},
                            },
                            {
                                "name": "run_command",
                                "args": {
                                    "CommandLine": "echo skills/shinystat/scripts/run.py"
                                },
                            },
                            {
                                "name": "edit_file",
                                "args": {"Path": "/ws/f.py", "Replacement": "x"},
                            },
                            {
                                "name": "write_file",
                                "args": {
                                    "Path": "/ws/f.py",
                                    "Overwrite": True,
                                    "Content": "full",
                                },
                            },
                            {
                                "name": "mcp_my_custom_srv_list_items",
                                "args": {},
                            },
                        ],
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "ERROR",
                        "content": "Blocked by PreToolUse: GDrive Guard: denied",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "DONE",
                        "content": "Command exited with code 0.\nskills/shinystat/scripts/run.py",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "ERROR",
                        "content": "Blocked by PreToolUse: Surgical Diff Guard: denied",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "DONE",
                        "content": "ok",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "DONE",
                        "content": "ok",
                    },
                ],
            )
            data = self._run_with_brain(tmp_path / "out", brain, config_dir=cfg)
            # Raw attempts preserved in tool_call_counts, but surgical_edits & ratio use non-denied counts
            self.assertEqual(data["tool_call_counts"]["edit_file"], 1)
            self.assertEqual(data["tool_call_counts"]["run_command"], 2)
            self.assertEqual(data["write_to_file_modes"].get("overwrite"), 1)
            self.assertEqual(data["surgical_edits"], 0)
            self.assertEqual(data["surgical_edit_ratio_pct"], 0.0)
            self.assertEqual(data["hook_denials"]["total"], 2)
            # Denied gdrive list and echoed skill path NOT credited
            self.assertEqual(
                data["customization_usage"]["plugins"]
                .get("gdrive", {})
                .get("cli_or_script", 0),
                0,
            )
            self.assertEqual(
                data["customization_usage"]["skills"]
                .get("shinystat", {})
                .get("cli_or_script", 0),
                0,
            )
            # Direct mcp_my_custom_srv_list_items credited to both server and parent plugin
            self.assertEqual(
                data["customization_usage"]["mcp_servers"]["my_custom_srv"]["mcp"], 1
            )
            self.assertEqual(
                data["customization_usage"]["plugins"]["custom-plug"]["mcp"], 1
            )

        # 4. Continuation-split &&, heredoc trailing newline, attached -cpass, -W ignore
        self.assertEqual(
            audit_trajectories.extract_command_executables(
                "echo ok &\\\n& gdrive list"
            ),
            ["echo", "gdrive"],
        )
        heredoc_then_py = "cat <<'EOF'\nhello\nEOF\npython3 skills/demo/run.py"
        self.assertEqual(
            audit_trajectories.extract_command_executables(heredoc_then_py),
            ["cat", "python3"],
        )
        self.assertEqual(
            audit_trajectories.extract_command_script_targets(heredoc_then_py),
            [("skills", "demo")],
        )
        self.assertEqual(
            audit_trajectories.extract_command_script_targets(
                "python3 -cpass skills/demo/run.py"
            ),
            [],
        )
        self.assertEqual(
            audit_trajectories.extract_command_script_targets(
                "python3 -W ignore skills/demo/run.py"
            ),
            [("skills", "demo")],
        )

        # 5. Fallback scan must not steal another tool call's denial onto an unblocked run_command
        with tempfile.TemporaryDirectory() as tmp2:
            tmp2_path = Path(tmp2)
            brain2 = tmp2_path / "brain"
            self._write_steps(
                brain2,
                "no-steal-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-16T10:00:00Z",
                        "content": "<USER_REQUEST>Run gdrive and read</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-16T10:00:01Z",
                        "content": "Calling both",
                        "tool_calls": [
                            {
                                "name": "run_command",
                                "args": {"CommandLine": "gdrive list"},
                            },
                            {
                                "name": "read_file",
                                "args": {"Path": "/ws/huge.bin"},
                            },
                        ],
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "DONE",
                        "content": "Tool is running as a background task",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "ERROR",
                        "content": "Blocked by PreToolUse: Bounded Read Guard: too large",
                    },
                ],
            )
            d2 = self._run_with_brain(
                tmp2_path / "out", brain2, config_dir=tmp2_path / "nocfg"
            )
            self.assertEqual(d2["commands"], 1)
            self.assertEqual(
                d2["customization_usage"]["plugins"]["gdrive"]["cli_or_script"], 1
            )
            self.assertEqual(d2["hook_denials"]["total"], 1)
            self.assertEqual(d2["hook_denials"]["by_guard"], {"Bounded Read Guard": 1})

            # 6. Out-of-order results with tool_call_id: conflicting positional denial must not match command
            brain3 = tmp2_path / "brain_ooo"
            self._write_steps(
                brain3,
                "ooo-ids-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-16T11:00:00Z",
                        "content": "<USER_REQUEST>Run gdrive and read with IDs</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-16T11:00:01Z",
                        "content": "Calling both",
                        "tool_calls": [
                            {
                                "id": "call-cmd",
                                "name": "run_command",
                                "args": {"CommandLine": "gdrive list"},
                            },
                            {
                                "id": "call-read",
                                "name": "read_file",
                                "args": {"Path": "/ws/huge.bin"},
                            },
                        ],
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "call-read",
                        "status": "ERROR",
                        "content": "Blocked by PreToolUse: Bounded Read Guard: too large",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "call-cmd",
                        "status": "DONE",
                        "content": "Tool is running as a background task",
                    },
                ],
            )
            d3 = self._run_with_brain(
                tmp2_path / "out_ooo", brain3, config_dir=tmp2_path / "nocfg"
            )
            self.assertEqual(d3["commands"], 1)
            self.assertEqual(
                d3["tool_breakdown"]["run_command_tokens"],
                round(len("Tool is running as a background task") / 4),
            )
            self.assertEqual(
                d3["customization_usage"]["plugins"]["gdrive"]["cli_or_script"], 1
            )
            self.assertEqual(d3["hook_denials"]["total"], 1)
            self.assertEqual(d3["hook_denials"]["by_guard"], {"Bounded Read Guard": 1})

            # 7. Command without ID + read_file with ID whose denial arrives first at position 0
            brain4 = tmp2_path / "brain_partial_id"
            self._write_steps(
                brain4,
                "partial-id-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-16T12:00:00Z",
                        "content": "<USER_REQUEST>Run gdrive without ID and read with ID</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-16T12:00:01Z",
                        "content": "Calling both",
                        "tool_calls": [
                            {
                                "name": "run_command",
                                "args": {"CommandLine": "gdrive list"},
                            },
                            {
                                "id": "call-read-only",
                                "name": "read_file",
                                "args": {"Path": "/ws/huge.bin"},
                            },
                        ],
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "call-read-only",
                        "status": "ERROR",
                        "content": "Blocked by PreToolUse: Bounded Read Guard: too large",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "status": "DONE",
                        "content": "Tool is running as a background task",
                    },
                ],
            )
            d4 = self._run_with_brain(
                tmp2_path / "out_partial_id", brain4, config_dir=tmp2_path / "nocfg"
            )
            self.assertEqual(d4["commands"], 1)
            self.assertEqual(
                d4["customization_usage"]["plugins"]["gdrive"]["cli_or_script"], 1
            )
            self.assertEqual(d4["hook_denials"]["total"], 1)
            self.assertEqual(d4["hook_denials"]["by_guard"], {"Bounded Read Guard": 1})

        # 8. Bash -C (noclobber) vs -c/-ec, and heredoc opening-line pipeline preservation
        self.assertEqual(
            audit_trajectories.extract_command_script_targets(
                "bash -C skills/demo/run.sh"
            ),
            [("skills", "demo")],
        )
        self.assertEqual(
            audit_trajectories.extract_command_script_targets(
                'bash -ec "echo skills/demo/run.sh"'
            ),
            [],
        )
        heredoc_pipe = (
            "cat <<'EOF' | gdrive upload -\nhello\nEOF\npython3 skills/demo/run.py"
        )
        self.assertEqual(
            audit_trajectories.extract_command_executables(heredoc_pipe),
            ["cat", "gdrive", "python3"],
        )
        self.assertEqual(
            audit_trajectories.extract_command_script_targets(heredoc_pipe),
            [("skills", "demo")],
        )

        # 9. Zero-token API ground truth, out-of-order edit_file vs read_file denial, and unreadable plugins dir
        with tempfile.TemporaryDirectory() as tmp3:
            tmp3_path = Path(tmp3)
            brain5 = tmp3_path / "brain_zero_and_edit"
            cfg5 = tmp3_path / "cfg5"
            (cfg5 / "plugins").mkdir(parents=True)
            self._write_steps(
                brain5,
                "zero-gt-edit-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-17T10:00:00Z",
                        "content": "<USER_REQUEST>Edit and read</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-17T10:00:01Z",
                        "content": "Doing edit and read",
                        "input_tokens": 0,
                        "output_tokens": 0,
                        "tool_calls": [
                            {
                                "id": "call-edit",
                                "name": "edit_file",
                                "args": {"Path": "/ws/a.py", "Replacement": "ok"},
                            },
                            {
                                "id": "call-read",
                                "name": "read_file",
                                "args": {"Path": "/ws/big.bin"},
                            },
                        ],
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "call-read",
                        "status": "ERROR",
                        "content": "Blocked by PreToolUse: Bounded Read Guard: too large",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "call-edit",
                        "status": "DONE",
                        "content": "ok",
                    },
                ],
            )
            orig_iterdir = Path.iterdir

            def _guarded_iterdir(self_path):
                if self_path == cfg5 / "plugins":
                    raise PermissionError("unreadable plugins dir")
                return orig_iterdir(self_path)

            with mock.patch.object(Path, "iterdir", _guarded_iterdir):
                d5 = self._run_with_brain(tmp3_path / "out", brain5, config_dir=cfg5)

            self.assertTrue(d5["api_tokens_ground_truth"]["has_ground_truth"])
            self.assertEqual(d5["api_tokens_ground_truth"]["total_api_tokens_all"], 0)
            self.assertIsNone(d5["api_tokens_ground_truth"]["cache_hit_rate_pct"])
            self.assertEqual(d5["surgical_edits"], 1)
            self.assertEqual(d5["hook_denials"]["by_guard"], {"Bounded Read Guard": 1})

            # 10. Out-of-order read_file result matched by tool_call_id for bounded_view_tokens
            brain6 = tmp3_path / "brain_ooo_read"
            self._write_steps(
                brain6,
                "ooo-read-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-17T11:00:00Z",
                        "content": "<USER_REQUEST>Read bounded file and run command</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-17T11:00:01Z",
                        "content": "Calling both",
                        "tool_calls": [
                            {
                                "id": "call-read-1",
                                "name": "read_file",
                                "args": {
                                    "Path": "/ws/demo.py",
                                    "StartLine": 1,
                                    "EndLine": 10,
                                },
                            },
                            {
                                "id": "call-cmd-1",
                                "name": "run_command",
                                "args": {"CommandLine": "echo hi"},
                            },
                        ],
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "call-cmd-1",
                        "status": "DONE",
                        "content": "Command exited with code 0.\n" + ("C" * 400),
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "call-read-1",
                        "status": "DONE",
                        "content": "R" * 80,
                    },
                ],
            )
            d6 = self._run_with_brain(
                tmp3_path / "out_ooo_read", brain6, config_dir=tmp3_path / "nocfg"
            )
            self.assertEqual(d6["tool_breakdown"]["bounded_view_tokens"], 20)
            self.assertEqual(
                d6["tool_breakdown"]["run_command_tokens"],
                round(len("Command exited with code 0.\n" + ("C" * 400)) / 4),
            )

    def test_antigravity_2_0_read_denial_byteoffset_overwrite_and_telemetry(self):
        """Antigravity 2.0 read_file denials, ByteOffset, PreToolUse overwrites, task polling loops, async commands, MCP resources, and orchestration telemetry."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            brain = tmp_path / "brain_agy2"
            cfg = tmp_path / "cfg_agy2"
            (cfg / "plugins" / "firebase").mkdir(parents=True)
            (cfg / "plugins" / "firebase" / "plugin.json").write_text(
                '{"name": "firebase"}', encoding="utf-8"
            )

            self._write_steps(
                brain,
                "agy2-conv-1",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-20T10:00:00Z",
                        "content": "<USER_REQUEST>Run Antigravity 2.0 workflow</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-20T10:00:01Z",
                        "content": "Reads, writes, async commands, MCP resources, and subagents",
                        "tool_calls": [
                            {
                                "id": "r-denied",
                                "name": "read_file",
                                "args": {
                                    "Path": "/cfg/plugins/firebase/skills/fb/SKILL.md"
                                },
                            },
                            {
                                "id": "r-byteoffset",
                                "name": "read_file",
                                "args": {"Path": "/ws/large.log", "ByteOffset": 46080},
                            },
                            {
                                "id": "r-overwritten",
                                "name": "read_file",
                                "args": {"Path": "/ws/app.ts"},
                            },
                            {
                                "id": "w-create",
                                "name": "write_file",
                                "args": {"Path": "/ws/new.ts", "Content": "export {};"},
                            },
                            {
                                "id": "cmd-bg-notimeout",
                                "name": "run_command",
                                "args": {
                                    "CommandLine": "pnpm build",
                                    "WaitMsBeforeAsync": 500,
                                },
                            },
                            {
                                "id": "cmd-daemon",
                                "name": "run_command",
                                "args": {
                                    "CommandLine": "pnpm dev",
                                    "WaitMsBeforeAsync": 500,
                                    "IsDaemon": True,
                                },
                            },
                            {
                                "id": "cmd-timeout",
                                "name": "run_command",
                                "args": {
                                    "CommandLine": "pnpm test",
                                    "WaitMsBeforeAsync": 5000,
                                    "NotificationTimeoutSeconds": 60,
                                },
                            },
                            {
                                "id": "mcp-res-1",
                                "name": "list_resources",
                                "args": {"ServerName": "firebase_firebase-mcp-server"},
                            },
                            {
                                "id": "mcp-res-2",
                                "name": "read_resource",
                                "args": {
                                    "ServerName": "firebase_firebase-mcp-server",
                                    "Uri": "firebase://projects",
                                },
                            },
                            {
                                "id": "sub-1",
                                "name": "invoke_subagent",
                                "args": {
                                    "TypeName": "research",
                                    "Role": "Auditor",
                                    "Prompt": "Check repo",
                                    "Model": "flash",
                                    "Workspace": "share",
                                },
                            },
                            {
                                "id": "wf-1",
                                "name": "run_workflow",
                                "args": {"Description": "Fanout"},
                            },
                            {
                                "id": "sw-1",
                                "name": "swarm",
                                "args": {"action": "status"},
                            },
                        ],
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "r-denied",
                        "status": "ERROR",
                        "content": "Blocked by PreToolUse: Bounded Read Guard: denied",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "r-byteoffset",
                        "status": "DONE",
                        "content": "chunk2" * 20,
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "r-overwritten",
                        "status": "DONE",
                        "content": "Note: A pre-tool hook rewrote the arguments of this tool call (changed: StartLine, EndLine).\n1: const x = 1;",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "w-create",
                        "status": "DONE",
                        "content": "Created file.",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "cmd-bg-notimeout",
                        "status": "DONE",
                        "content": "Command running in background task t1",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "cmd-daemon",
                        "status": "DONE",
                        "content": "Daemon started",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "cmd-timeout",
                        "status": "DONE",
                        "content": "Command exited with code 0.\nPASS",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "mcp-res-1",
                        "status": "DONE",
                        "content": "[]",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "mcp-res-2",
                        "status": "DONE",
                        "content": "{}",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "sub-1",
                        "status": "DONE",
                        "content": '{"conversationId":"sub-uuid"}',
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "wf-1",
                        "status": "DONE",
                        "content": "ok",
                    },
                    {
                        "type": "GENERIC",
                        "source": "MODEL",
                        "tool_call_id": "sw-1",
                        "status": "DONE",
                        "content": "ok",
                    },
                    # Turn steps polling manage_task(Action="status") consecutively
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-20T10:00:05Z",
                        "content": "Polling status 1",
                        "tool_calls": [
                            {
                                "name": "manage_task",
                                "args": {"Action": "status", "TaskId": "t1"},
                            }
                        ],
                    },
                    {"type": "GENERIC", "source": "MODEL", "content": "running"},
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-20T10:00:07Z",
                        "content": "Polling status 2",
                        "tool_calls": [
                            {
                                "name": "manage_task",
                                "args": {"Action": "status", "TaskId": "t1"},
                            }
                        ],
                    },
                    {"type": "GENERIC", "source": "MODEL", "content": "done"},
                ],
            )

            data = self._run_with_brain(tmp_path / "out", brain, config_dir=cfg)

            # Denied read_file excluded from file_views & skill_read; ByteOffset & hook-overwritten read_file are bounded!
            self.assertEqual(data["file_views"], 2)
            self.assertEqual(data["unbounded_views"], 0)
            self.assertEqual(
                data["customization_usage"]["plugins"]["firebase"]["skill_read"], 0
            )
            # list_resources + read_resource on firebase_firebase-mcp-server credited to MCP & parent plugin!
            self.assertEqual(
                data["customization_usage"]["plugins"]["firebase"]["mcp"], 2
            )
            self.assertEqual(data["hook_overwrites"]["total"], 1)
            self.assertEqual(data["file_write_modes"], data["write_to_file_modes"])
            self.assertEqual(data["file_write_modes"]["create"], 1)

            # Polling loop & async command hygiene
            self.assertEqual(data["polling_loops"]["total_status_polls"], 2)
            self.assertEqual(data["polling_loops"]["consecutive_loop_events"], 1)
            self.assertEqual(data["polling_loops"]["conversations_with_loops"], 1)
            self.assertEqual(data["async_command_hygiene"]["daemon_calls"], 1)
            self.assertEqual(
                data["async_command_hygiene"]["background_without_timeout_calls"], 1
            )
            self.assertEqual(
                data["async_command_hygiene"]["with_notification_timeout_calls"], 1
            )

            # Orchestration telemetry
            orch = data["orchestration_telemetry"]
            self.assertEqual(orch["subagent_invocations"], 1)
            self.assertEqual(orch["subagents_by_model"].get("flash"), 1)
            self.assertEqual(orch["subagents_by_workspace"].get("share"), 1)
            self.assertEqual(orch["workflow_runs"], 1)
            self.assertEqual(orch["swarm_calls"], 1)

    def test_antigravity_2_0_customization_discovery_manifests_and_builtin(self):
        """Customization discovery supports skills.json/plugins.json (entries/inherits/include_only/exclude), .antigravity-plugin, config.json empty-dict fallback, plugin skills, and /builtin/skills/."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = tmp_path / "cfg"
            cfg.mkdir(parents=True)

            # 1. config.json empty dict {"default-off": {}} must fall back to plugin.json {"disabled": true}
            (cfg / "config.json").write_text(
                json.dumps({"plugins": {"default-off": {}}}), encoding="utf-8"
            )
            p_off = cfg / "plugins" / "default-off"
            p_off.mkdir(parents=True)
            (p_off / "plugin.json").write_text('{"disabled": true}', encoding="utf-8")

            # 2. Native plugin with .antigravity-plugin/plugin.json and bundled skill
            p_ag = cfg / "plugins" / "ag-native"
            (p_ag / ".antigravity-plugin").mkdir(parents=True)
            (p_ag / ".antigravity-plugin" / "plugin.json").write_text(
                '{"name": "ag-native"}', encoding="utf-8"
            )
            (p_ag / "skills" / "bundled-helper").mkdir(parents=True)
            (p_ag / "skills" / "bundled-helper" / "SKILL.md").write_text(
                "---\nname: bundled-helper\ndescription: helper\n---\n",
                encoding="utf-8",
            )

            # 3. skills.json with inherits + entries + include_only + exclude (exact literal match, wildcards unsupported)
            shared_skills = tmp_path / "shared_skills"
            for sname in ("keep-skill", "skip-skill", "exp-alpha", "drop-exact"):
                (shared_skills / sname).mkdir(parents=True)
                (shared_skills / sname / "SKILL.md").write_text(
                    f"---\nname: {sname}\ndescription: d\n---\n", encoding="utf-8"
                )
            inherited_manifest = tmp_path / "base_skills.json"
            inherited_manifest.write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "path": str(shared_skills),
                                "include_only": [
                                    "keep-skill",
                                    "exp-alpha",
                                    "drop-exact",
                                ],
                                "exclude": ["exp-*", "drop-exact"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (cfg / "skills.json").write_text(
                json.dumps({"inherits": [{"path": str(inherited_manifest)}]}),
                encoding="utf-8",
            )

            # 4. Builtin skill under antigravity_dir/builtin/skills/
            ag_data_dir = tmp_path / "ag_data"
            builtin_skill = ag_data_dir / "builtin" / "skills" / "agy-customizations"
            builtin_skill.mkdir(parents=True)
            (builtin_skill / "SKILL.md").write_text(
                "---\nname: agy-customizations\ndescription: builtin\n---\n",
                encoding="utf-8",
            )

            # 5. Workspace .agents/skills.json discovery
            ws_root = tmp_path / "ws_proj"
            (ws_root / ".git").mkdir(parents=True)
            (ws_root / "tools" / "skills" / "ws-only-skill").mkdir(parents=True)
            (ws_root / "tools" / "skills" / "ws-only-skill" / "SKILL.md").write_text(
                "---\nname: ws-only-skill\ndescription: ws\n---\n", encoding="utf-8"
            )
            (ws_root / ".agents").mkdir(parents=True)
            (ws_root / ".agents" / "skills.json").write_text(
                json.dumps({"entries": [{"path": "tools/skills"}]}), encoding="utf-8"
            )

            inst = audit_trajectories.discover_installed_customizations(
                config_dir=cfg,
                antigravity_dir=ag_data_dir,
                workspace_dirs=[ws_root],
            )
            self.assertFalse(inst["plugins"]["default-off"]["enabled"])
            self.assertTrue(inst["plugins"]["ag-native"]["enabled"])
            self.assertIn("ag-native:bundled-helper", inst["skills"])
            self.assertEqual(
                inst["skill_to_plugin"].get("ag-native:bundled-helper"), "ag-native"
            )
            self.assertNotIn("bundled-helper", inst["skill_to_plugin"])
            self.assertIn("keep-skill", inst["skills"])
            self.assertNotIn("skip-skill", inst["skills"])
            self.assertIn("exp-alpha", inst["skills"])
            self.assertNotIn("drop-exact", inst["skills"])
            self.assertIn("ws-only-skill", inst["skills"])
            self.assertTrue(inst["skills"]["agy-customizations"]["enabled"])
            self.assertTrue(inst["skills"]["agy-customizations"].get("builtin"))

    def test_review_fixes_hardening_audit_and_probe(self):
        """Regression tests for plugin-qualified skills, overwrite notice/ID attribution, denied orchestration/MCP, single/nested manifests, MCP URL sanitization/errors, disabled plugin hooks, and plugins.json."""
        # 1. Hook overwrite notice must anchor at start (with optional Note:) and reject command execution headers
        self.assertIsNotNone(
            audit_trajectories.extract_hook_overwrite_notice(
                "Note: A pre-tool hook rewrote the arguments of this tool call (StartLine).\n1: x"
            )
        )
        self.assertIsNone(
            audit_trajectories.extract_hook_overwrite_notice(
                "1: # file content\nA pre-tool hook rewrote the arguments"
            )
        )
        self.assertIsNone(
            audit_trajectories.extract_hook_overwrite_notice(
                "Command exited with code 0.\n\nCommand output:\nA pre-tool hook rewrote the arguments"
            )
        )

        # 2. Bounded glob matching (no catastrophic backtracking on pathological patterns)
        self.assertTrue(audit_trajectories._matches_any_pattern("exp-alpha", ["exp-*"]))
        self.assertFalse(
            audit_trajectories._matches_any_pattern("a" * 80 + "b", ["(a+)+$"])
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = tmp_path / "cfg"
            cfg.mkdir(parents=True)

            # 3. Single-customization entry & nested include_only in skills.json + plugins.json
            single_skill = tmp_path / "solo-skill"
            single_skill.mkdir()
            (single_skill / "SKILL.md").write_text(
                "---\nname: solo-skill\n---\n", encoding="utf-8"
            )

            nested_root = tmp_path / "nested_skills"
            (nested_root / "team" / "deep-skill").mkdir(parents=True)
            (nested_root / "team" / "deep-skill" / "SKILL.md").write_text(
                "---\nname: deep-skill\n---\n", encoding="utf-8"
            )
            (cfg / "skills.json").write_text(
                json.dumps(
                    {
                        "entries": [
                            {"path": str(single_skill)},
                            {
                                "path": str(nested_root),
                                "include_only": ["team/deep-skill"],
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )

            # Plugin p has bundled skill 'foo' AND standalone skill 'foo' also exists
            p_dir = cfg / "plugins" / "p"
            (p_dir / "skills" / "foo").mkdir(parents=True)
            (p_dir / "plugin.json").write_text('{"name": "p"}', encoding="utf-8")
            (p_dir / "skills" / "foo" / "SKILL.md").write_text(
                "---\nname: foo\n---\n", encoding="utf-8"
            )
            (cfg / "skills" / "foo").mkdir(parents=True)
            (cfg / "skills" / "foo" / "SKILL.md").write_text(
                "---\nname: foo\n---\n", encoding="utf-8"
            )

            inst = audit_trajectories.discover_installed_customizations(config_dir=cfg)
            self.assertIn("solo-skill", inst["skills"])
            self.assertIn("deep-skill", inst["skills"])
            self.assertIn("p:foo", inst["skills"])
            self.assertIn("foo", inst["skills"])
            self.assertEqual(inst["skill_to_plugin"].get("p:foo"), "p")
            self.assertNotIn("foo", inst["skill_to_plugin"])

            # 4. Trajectory: standalone 'foo' does NOT credit plugin 'p'; denied MCP/subagent/workflow/swarm excluded; out-of-order overwrite attributed by tool_call_id
            brain = tmp_path / "brain"
            self._write_steps(
                brain,
                "conv-hardening",
                [
                    {
                        "type": "USER_INPUT",
                        "source": "USER_EXPLICIT",
                        "created_at": "2026-11-12T10:00:00Z",
                        "content": "<USER_REQUEST>test</USER_REQUEST>",
                    },
                    {
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "created_at": "2026-11-12T10:00:01Z",
                        "content": "Running",
                        "tool_calls": [
                            {
                                "id": "tc-1",
                                "name": "read_file",
                                "args": {
                                    "Path": str(cfg / "skills" / "foo" / "SKILL.md"),
                                    "StartLine": 1,
                                    "EndLine": 5,
                                },
                            },
                            {
                                "id": "tc-2",
                                "name": "call_mcp_tool",
                                "args": {"ServerName": "srv", "ToolName": "t"},
                            },
                            {
                                "id": "tc-3",
                                "name": "invoke_subagent",
                                "args": {"TypeName": "code-auditor", "Prompt": "x"},
                            },
                            {
                                "id": "tc-4",
                                "name": "run_workflow",
                                "args": {"Script": "pass"},
                            },
                            {
                                "id": "tc-5",
                                "name": "swarm",
                                "args": {"action": "status"},
                            },
                            {
                                "id": "tc-6",
                                "name": "run_command",
                                "args": {"CommandLine": "echo ok"},
                            },
                        ],
                    },
                    # Out-of-order results: tc-6 overwrite appears before tc-1
                    {
                        "type": "TOOL_RESULT",
                        "tool_call_id": "tc-6",
                        "content": "Note: A pre-tool hook rewrote the arguments (CommandLine).\nExit code: 0",
                    },
                    {
                        "type": "TOOL_RESULT",
                        "tool_call_id": "tc-1",
                        "content": "1: ok",
                    },
                    {
                        "type": "TOOL_RESULT",
                        "tool_call_id": "tc-2",
                        "status": "ERROR",
                        "content": "Encountered error in step execution: tool call denied by pre-tool hook: MCP Guard: blocked",
                    },
                    {
                        "type": "TOOL_RESULT",
                        "tool_call_id": "tc-3",
                        "status": "ERROR",
                        "content": "Encountered error in step execution: tool call denied by pre-tool hook: Subagent Guard: blocked",
                    },
                    {
                        "type": "TOOL_RESULT",
                        "tool_call_id": "tc-4",
                        "status": "ERROR",
                        "content": "Encountered error in step execution: tool call denied by pre-tool hook: Workflow Guard: blocked",
                    },
                    {
                        "type": "TOOL_RESULT",
                        "tool_call_id": "tc-5",
                        "status": "ERROR",
                        "content": "Encountered error in step execution: tool call denied by pre-tool hook: Swarm Guard: blocked",
                    },
                ],
            )
            summary = self._run_with_brain(tmp_path, brain, config_dir=cfg)
            self.assertEqual(
                summary["customization_usage"]["skills"]["foo"]["skill_read"], 1
            )
            self.assertEqual(summary["customization_usage"]["plugins"]["p"]["total"], 0)
            self.assertNotIn("srv", summary["customization_usage"]["mcp_servers"])
            self.assertNotIn("code-auditor", summary["customization_usage"]["agents"])
            self.assertEqual(
                summary["orchestration_telemetry"]["subagent_invocations"], 0
            )
            self.assertEqual(summary["orchestration_telemetry"]["workflow_runs"], 0)
            self.assertEqual(summary["orchestration_telemetry"]["swarm_calls"], 0)
            self.assertEqual(
                summary["hook_overwrites"]["by_tool"].get("run_command"), 1
            )
            self.assertNotIn("read_file", summary["hook_overwrites"]["by_tool"])

            # 5. probe_environment: disabled plugin hooks/hooks.json ignored, plugins.json discovered, MCP URL sanitized & ValueError handled
            tmp_home = tmp_path / "probe_home"
            p_cfg = tmp_home / ".gemini" / "config"
            p_cfg.mkdir(parents=True)
            (p_cfg / "GEMINI.md").write_text("# ok\n", encoding="utf-8")
            (p_cfg / "config.json").write_text(
                json.dumps({"plugins": {"disabled-plug": {"enabled": False}}}),
                encoding="utf-8",
            )
            dis_p = p_cfg / "plugins" / "disabled-plug"
            (dis_p / "hooks").mkdir(parents=True)
            (dis_p / "plugin.json").write_text(
                '{"name": "disabled-plug"}', encoding="utf-8"
            )
            (dis_p / "hooks" / "hooks.json").write_text("{}", encoding="utf-8")

            ext_plug = tmp_path / "ext-plug"
            (ext_plug / "rules").mkdir(parents=True)
            (ext_plug / "plugin.json").write_text(
                '{"name": "ext-plug"}', encoding="utf-8"
            )
            (ext_plug / "rules" / "AGENTS.md").write_text("e" * 500, encoding="utf-8")
            (p_cfg / "plugins.json").write_text(
                json.dumps({"entries": [{"path": str(ext_plug)}]}), encoding="utf-8"
            )
            (p_cfg / "mcp_config.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "bad-url": {"url": "http://[::1/sse"},
                            "secret-sse": {
                                "url": "https://user:supersecret@example.com:8443/api/sse?token=abc123#frag"
                            },
                        }
                    }
                ),
                encoding="utf-8",
            )

            with mock.patch.object(Path, "home", return_value=tmp_home):
                probe_res = probe_environment.probe_global_configuration_discrepancies(
                    {}
                )
            discs = probe_res["discrepancies"]
            disc_types = [d["type"] for d in discs]
            self.assertNotIn("native_plugin_misplaced_hooks_json", disc_types)
            self.assertIn("invalid_mcp_server_url", disc_types)
            self.assertIn("unsupported_mcp_sse_transport", disc_types)
            sse_disc = next(
                d for d in discs if d["type"] == "unsupported_mcp_sse_transport"
            )
            self.assertIn("https://example.com:8443/api/sse", sse_disc["finding"])
            self.assertNotIn("supersecret", sse_disc["finding"])
            self.assertNotIn("token=abc123", sse_disc["finding"])
            self.assertNotIn("#frag", sse_disc["finding"])
            # ext-plug rule from plugins.json was counted
            self.assertGreaterEqual(probe_res["always_on_rule_bytes"], 500)

    def test_probe_empty_include_fanout_bounded_by_visit_limit(self):
        """Repeated empty @[label](path) include fan-out must terminate at MAX_RULE_INCLUDE_VISITS with a distinct discrepancy."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_home = Path(tmp) / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            inc_dir = cfg_dir / "inc"
            inc_dir.mkdir(parents=True)

            # 4-level DAG of 20 contiguous includes per level ending in an empty file (20^4 = 160,000 leaves, 0 output bytes)
            (inc_dir / "leaf.md").write_text("", encoding="utf-8")
            (inc_dir / "l3.md").write_text("@[x](inc/leaf.md)" * 20, encoding="utf-8")
            (inc_dir / "l2.md").write_text("@[x](inc/l3.md)" * 20, encoding="utf-8")
            (inc_dir / "l1.md").write_text("@[x](inc/l2.md)" * 20, encoding="utf-8")
            (cfg_dir / "GEMINI.md").write_text("@[x](inc/l1.md)" * 20, encoding="utf-8")

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies({})

            disc_types = [d["type"] for d in res["discrepancies"]]
            self.assertIn("rule_include_expansion_limit_exceeded", disc_types)
            self.assertNotIn("rule_file_over_24kb_cap", disc_types)
            self.assertEqual(res["always_on_rule_bytes"], 0)
            self.assertTrue(res["rule_totals_incomplete"])
            self.assertIn(str(cfg_dir / "GEMINI.md"), res["incomplete_rule_files"])

    def test_glob_match_literal_star_in_text(self):
        """_glob_match must treat '*' in pattern as a wildcard even when text contains literal '*'."""
        for mod in (audit_trajectories, probe_environment):
            self.assertTrue(mod._glob_match("exp-alpha", "exp-*"))
            self.assertTrue(mod._glob_match("a*xb", "a*b"))
            self.assertTrue(mod._glob_match("a*b", "a*b"))
            self.assertFalse(mod._glob_match("a*xc", "a*b"))

    def test_custom_plugin_skill_paths_and_qualified_mcp_alias(self):
        """Plugin skills outside /plugins/ attribute to plugin:skill via discovered paths, and qualified MCP aliases credit enabled server rows."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = tmp_path / "cfg"
            custom_plug = tmp_path / "opt" / "custom" / "demo"
            (custom_plug / ".antigravity-plugin").mkdir(parents=True)
            (custom_plug / ".antigravity-plugin" / "plugin.json").write_text(
                json.dumps({"name": "demo"}), encoding="utf-8"
            )
            (custom_plug / "mcp_config.json").write_text(
                json.dumps({"mcpServers": {"search": {"command": "npx"}}}),
                encoding="utf-8",
            )
            helper_dir = custom_plug / "skills" / "helper"
            (helper_dir / "scripts").mkdir(parents=True)
            (helper_dir / "SKILL.md").write_text("# Helper\n", encoding="utf-8")
            (helper_dir / "scripts" / "run.py").write_text(
                "print('ok')\n", encoding="utf-8"
            )

            # Register via native plugin marker file path in plugins.json
            cfg.mkdir(parents=True)
            (cfg / "plugins.json").write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "path": str(
                                    custom_plug / ".antigravity-plugin" / "plugin.json"
                                )
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            inst = audit_trajectories.discover_installed_customizations(config_dir=cfg)
            self.assertIn("demo", inst["plugins"])
            self.assertIn("demo:helper", inst["skills"])
            self.assertIn("search", inst["mcp_servers"])
            self.assertTrue(inst["mcp_servers"]["search"]["enabled"])

            # Script invocation under custom plugin skill path attributes to demo:helper,
            # while unrelated standalone helper stays 'helper'.
            self.assertEqual(
                audit_trajectories.extract_command_script_targets(
                    f"python3 {shlex.quote(str(helper_dir / 'scripts' / 'run.py'))}",
                    skill_paths=inst["skill_paths"],
                ),
                [("skills", "demo:helper")],
            )
            self.assertEqual(
                audit_trajectories.extract_command_script_targets(
                    "python3 /unrelated/skills/helper/scripts/run.py",
                    skill_paths=inst["skill_paths"],
                ),
                [("skills", "helper")],
            )

            # End-to-end conversation parse + aggregation: read_file, script, qualified MCP alias, and float('inf') wait_ms
            brain_dir = tmp_path / "brain"
            conv_dir = brain_dir / "conv-1" / ".system_generated" / "logs"
            conv_dir.mkdir(parents=True)
            steps = [
                {
                    "type": "user_input",
                    "timestamp": "2026-12-01T10:00:00Z",
                    "content": "run demo",
                },
                {
                    "type": "agent_response",
                    "timestamp": "2026-12-01T10:00:01Z",
                    "tool_calls": [
                        {
                            "name": "read_file",
                            "args": {"Path": str(helper_dir / "SKILL.md")},
                        },
                        {
                            "name": "read_file",
                            "args": {"Path": "/unrelated/skills/helper/SKILL.md"},
                        },
                        {
                            "name": "call_mcp_tool",
                            "args": {"ServerName": "demo_search", "ToolName": "q"},
                        },
                        {
                            "name": "call_mcp_tool",
                            "args": {"ServerName": "unknown_srv", "ToolName": "q"},
                        },
                        {
                            "name": "run_command",
                            "args": {
                                "CommandLine": "echo ok",
                                "WaitMsBeforeAsync": float("inf"),
                            },
                        },
                        {
                            "name": "run_command",
                            "args": {
                                "CommandLine": "echo ok2",
                                "WaitMsBeforeAsync": 500,
                            },
                        },
                    ],
                },
            ]
            (conv_dir / "transcript_full.jsonl").write_text(
                "\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8"
            )

            convs, _ = audit_trajectories.parse_conversations(
                brain_dirs=[brain_dir],
                candidate_repos={},
                cli_to_plugin=inst["cli_to_plugin"],
                mcp_server_names=list(inst["mcp_servers"].keys()),
                skill_paths=inst["skill_paths"],
            )
            self.assertEqual(len(convs), 1)
            self.assertEqual(convs[0]["bg_without_timeout_cmd_calls"], 1)

            usage = audit_trajectories.aggregate_customization_usage(convs, inst)
            self.assertEqual(usage["skills"]["demo:helper"]["skill_read"], 1)
            self.assertEqual(usage["skills"]["helper"]["skill_read"], 1)
            self.assertEqual(usage["mcp_servers"]["search"]["mcp"], 1)
            self.assertTrue(usage["mcp_servers"]["search"]["enabled"])
            self.assertNotIn("demo_search", usage["mcp_servers"])
            self.assertEqual(usage["mcp_servers"]["unknown_srv"]["mcp"], 1)
            self.assertFalse(usage["mcp_servers"]["unknown_srv"]["enabled"])
            self.assertEqual(usage["plugins"]["demo"]["mcp"], 1)
            self.assertEqual(usage["plugins"]["demo"]["skill_read"], 1)

    def test_manifest_inheritance_shared_budget_cache_and_malformed_fields(self):
        """Manifest inheritance shares a traversal budget, caches sibling DAG manifests with independent filters, and reports malformed fields."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            cfg_dir.mkdir(parents=True)

            # Shared leaf manifest with two plugins; two sibling branches apply different include_only filters
            plugs_root = tmp_path / "plugs"
            for name in ("alpha", "beta"):
                p = plugs_root / name
                p.mkdir(parents=True)
                (p / "plugin.json").write_text(
                    json.dumps({"name": name}), encoding="utf-8"
                )
            shared_m = tmp_path / "shared.json"
            shared_m.write_text(
                json.dumps({"entries": [{"path": str(plugs_root)}]}),
                encoding="utf-8",
            )
            root_m = tmp_path / "root.json"
            root_m.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {"path": str(shared_m), "include_only": ["alpha"]},
                            {"path": str(shared_m), "include_only": ["beta"]},
                        ]
                    }
                ),
                encoding="utf-8",
            )

            for mod in (audit_trajectories, probe_environment):
                dirs = mod._collect_json_manifest_dirs(
                    root_m, marker_relpaths=mod.NATIVE_PLUGIN_MANIFEST_RELPATHS
                )
                self.assertEqual([d.name for d in dirs], ["alpha", "beta"])

            # Budget exhaustion in probe_environment reports a distinct discrepancy
            discs = []
            probe_environment._collect_json_manifest_dirs(
                root_m,
                marker_relpaths=probe_environment.NATIVE_PLUGIN_MANIFEST_RELPATHS,
                discrepancies=discs,
                max_visits=2,
            )
            self.assertIn(
                "manifest_inheritance_limit_exceeded",
                [d["type"] for d in discs],
            )

            # Malformed inherits / entries (including explicit JSON null) record discrepancies and do not crash run_probe
            (cfg_dir / "plugins.json").write_text(
                json.dumps({"inherits": 123, "entries": "not-a-list"}),
                encoding="utf-8",
            )
            (cfg_dir / "GEMINI.md").write_text("# Ok\n", encoding="utf-8")
            with mock.patch.object(Path, "home", return_value=tmp_home):
                probe_res = probe_environment.probe_global_configuration_discrepancies(
                    {}
                )
            invalid_discs = [
                d
                for d in probe_res["discrepancies"]
                if d["type"] == "invalid_manifest_field"
            ]
            self.assertEqual(len(invalid_discs), 2)

            (cfg_dir / "plugins.json").write_text(
                json.dumps({"inherits": None, "entries": None}),
                encoding="utf-8",
            )
            with mock.patch.object(Path, "home", return_value=tmp_home):
                probe_null_res = (
                    probe_environment.probe_global_configuration_discrepancies({})
                )
            null_discs = [
                d
                for d in probe_null_res["discrepancies"]
                if d["type"] == "invalid_manifest_field"
            ]
            self.assertEqual(len(null_discs), 2)

            # Depth-safe cache: shared manifest visited first near depth limit (descendant skipped)
            # must NOT poison a later shallower visit to the same manifest.
            deep_plug = tmp_path / "deep_plug"
            deep_plug.mkdir()
            (deep_plug / "plugin.json").write_text(
                json.dumps({"name": "deep_plug"}), encoding="utf-8"
            )
            leaf_m = tmp_path / "depth_leaf.json"
            leaf_m.write_text(
                json.dumps({"entries": [{"path": str(deep_plug)}]}), encoding="utf-8"
            )
            mid_m = tmp_path / "depth_mid.json"
            mid_m.write_text(
                json.dumps({"inherits": [{"path": str(leaf_m)}]}), encoding="utf-8"
            )
            shared_top = tmp_path / "depth_shared.json"
            shared_top.write_text(
                json.dumps({"inherits": [{"path": str(mid_m)}]}), encoding="utf-8"
            )
            # Build a 7-hop chain leading to shared_top so shared_top is visited at depth 7
            # (mid_m at depth 8, leaf_m at depth 9 -> skipped), followed by a direct visit at depth 1.
            prev_m = shared_top
            for idx in range(6, 0, -1):
                hop = tmp_path / f"hop_{idx}.json"
                hop.write_text(
                    json.dumps({"inherits": [{"path": str(prev_m)}]}), encoding="utf-8"
                )
                prev_m = hop
            depth_root = tmp_path / "depth_root.json"
            depth_root.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {"path": str(prev_m)},
                            {"path": str(shared_top)},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            for mod in (audit_trajectories, probe_environment):
                depth_dirs = mod._collect_json_manifest_dirs(
                    depth_root, marker_relpaths=mod.NATIVE_PLUGIN_MANIFEST_RELPATHS
                )
                self.assertEqual([d.name for d in depth_dirs], ["deep_plug"])

            # Reverse order (shallow-then-deep): shallow visit caches shared_top (with exclude),
            # and a later deep visit at depth 7 must NOT bypass the depth limit via the shallow cache.
            shallow_first_root = tmp_path / "shallow_first_root.json"
            shallow_first_root.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {"path": str(shared_top), "exclude": ["deep_plug"]},
                            {"path": str(prev_m)},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            for mod in (audit_trajectories, probe_environment):
                sf_dirs = mod._collect_json_manifest_dirs(
                    shallow_first_root,
                    marker_relpaths=mod.NATIVE_PLUGIN_MANIFEST_RELPATHS,
                )
                self.assertEqual(sf_dirs, [])

            # Repeated inheritance amplification with non-empty leaf must stay deduplicated and bounded
            amp_leaf = tmp_path / "amp_7.json"
            amp_leaf.write_text(
                json.dumps({"entries": [{"path": str(deep_plug)}]}), encoding="utf-8"
            )
            prev_amp = amp_leaf
            for lvl in range(6, -1, -1):
                m_lvl = tmp_path / f"amp_{lvl}.json"
                m_lvl.write_text(
                    json.dumps(
                        {"inherits": [{"path": str(prev_amp)} for _ in range(10)]}
                    ),
                    encoding="utf-8",
                )
                prev_amp = m_lvl
            amp_discs = []
            amp_dirs = probe_environment._collect_json_manifest_dirs(
                prev_amp,
                marker_relpaths=probe_environment.NATIVE_PLUGIN_MANIFEST_RELPATHS,
                discrepancies=amp_discs,
            )
            self.assertEqual(amp_dirs, [deep_plug])
            self.assertIn(
                "manifest_inheritance_limit_exceeded",
                [d["type"] for d in amp_discs],
            )

    def test_probe_raw_include_larger_than_cap_expands_under_cap(self):
        """Raw include text > 24KB (and even > 256KiB input limit) must not be misreported as rule_file_over_24kb_cap."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_home = Path(tmp) / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            inc_dir = cfg_dir / "inc"
            inc_dir.mkdir(parents=True)

            (inc_dir / "tiny.md").write_text("hi", encoding="utf-8")
            # Raw file is > 25,000 bytes due to a long @[label](inc/tiny.md) directive, but expands to 2 bytes
            long_label = "x" * 25000
            (inc_dir / "wrapper.md").write_text(
                f"@[{long_label}](inc/tiny.md)", encoding="utf-8"
            )
            (cfg_dir / "GEMINI.md").write_text(
                "@[wrap](inc/wrapper.md)", encoding="utf-8"
            )

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies({})

            disc_types = [d["type"] for d in res["discrepancies"]]
            self.assertNotIn("rule_file_over_24kb_cap", disc_types)
            self.assertEqual(res["always_on_rule_bytes"], 2)
            self.assertFalse(res["rule_totals_incomplete"])

            # Exceeding MAX_RULE_INCLUDE_INPUT_BYTES mid-directive must be reported as incomplete, not > 24KB cap
            huge_label = "x" * (probe_environment.MAX_RULE_INCLUDE_INPUT_BYTES + 1024)
            (inc_dir / "huge_wrapper.md").write_text(
                f"@[{huge_label}](inc/tiny.md)", encoding="utf-8"
            )
            (cfg_dir / "GEMINI.md").write_text(
                "@[wrap](inc/huge_wrapper.md)", encoding="utf-8"
            )
            with mock.patch.object(Path, "home", return_value=tmp_home):
                huge_res = probe_environment.probe_global_configuration_discrepancies(
                    {}
                )
            huge_disc_types = [d["type"] for d in huge_res["discrepancies"]]
            self.assertNotIn("rule_file_over_24kb_cap", huge_disc_types)
            self.assertIn("rule_include_expansion_limit_exceeded", huge_disc_types)
            self.assertTrue(huge_res["rule_totals_incomplete"])

            # Boundary split between '@' and '[' right at MAX_RULE_INCLUDE_INPUT_BYTES:
            # 1st include consumes MAX_RULE_INCLUDE_INPUT_BYTES - 1 raw bytes (expanding to ""),
            # rule emits exactly 24,000 bytes, then 2nd include starts with "@[" (only '@' fits).
            (inc_dir / "empty.md").write_text("", encoding="utf-8")
            prefix_label_len = (
                probe_environment.MAX_RULE_INCLUDE_INPUT_BYTES
                - 1
                - len("@[](inc/empty.md)")
            )
            (inc_dir / "consume_input.md").write_text(
                f"@[{'a' * prefix_label_len}](inc/empty.md)", encoding="utf-8"
            )
            (inc_dir / "tail_empty.md").write_text(
                "@[t](inc/empty.md)", encoding="utf-8"
            )
            (cfg_dir / "GEMINI.md").write_text(
                "@[c](inc/consume_input.md)"
                + ("b" * probe_environment.RULE_FILE_BYTE_CAP)
                + "@[t](inc/tail_empty.md)",
                encoding="utf-8",
            )
            with mock.patch.object(Path, "home", return_value=tmp_home):
                split_res = probe_environment.probe_global_configuration_discrepancies(
                    {}
                )
            split_disc_types = [d["type"] for d in split_res["discrepancies"]]
            self.assertNotIn("rule_file_over_24kb_cap", split_disc_types)
            self.assertIn("rule_include_expansion_limit_exceeded", split_disc_types)
            self.assertEqual(
                split_res["always_on_rule_bytes"], probe_environment.RULE_FILE_BYTE_CAP
            )
            self.assertTrue(split_res["rule_totals_incomplete"])

    def test_colliding_mcp_servers_manifest_skill_paths_and_nongit_workspaces(self):
        """Colliding MCP names stay distinct, manifest skills populate skill_paths, and non-git workspaces are searched."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg = tmp_path / "config"
            (cfg / "plugins" / "alpha").mkdir(parents=True)
            (cfg / "plugins" / "alpha" / "plugin.json").write_text(
                json.dumps({"name": "alpha"}), encoding="utf-8"
            )
            (cfg / "plugins" / "alpha" / "mcp_config.json").write_text(
                json.dumps({"mcpServers": {"search": {"command": "a"}}}),
                encoding="utf-8",
            )
            (cfg / "plugins" / "beta").mkdir(parents=True)
            (cfg / "plugins" / "beta" / "plugin.json").write_text(
                json.dumps({"name": "beta"}), encoding="utf-8"
            )
            (cfg / "plugins" / "beta" / "mcp_config.json").write_text(
                json.dumps(
                    {"mcpServers": {"search": {"command": "b", "disabled": True}}}
                ),
                encoding="utf-8",
            )
            (cfg / "plugins" / "gamma").mkdir(parents=True)
            (cfg / "plugins" / "gamma" / "plugin.json").write_text(
                json.dumps({"name": "gamma"}), encoding="utf-8"
            )
            (cfg / "plugins" / "gamma" / "mcp_config.json").write_text(
                json.dumps({"mcpServers": {"unique_srv": {"command": "g"}}}),
                encoding="utf-8",
            )

            # Standalone manifest skill outside /skills/ plus plugin skill overlap check
            ext_skill = tmp_path / "ext_custom" / "my_tool"
            ext_skill.mkdir(parents=True)
            (ext_skill / "SKILL.md").write_text("# my_tool", encoding="utf-8")
            p_skill = cfg / "plugins" / "alpha" / "skills" / "shared_skill"
            p_skill.mkdir(parents=True)
            (p_skill / "SKILL.md").write_text("# shared", encoding="utf-8")
            (cfg / "skills.json").write_text(
                json.dumps(
                    {"entries": [{"path": str(ext_skill)}, {"path": str(p_skill)}]}
                ),
                encoding="utf-8",
            )

            inst = audit_trajectories.discover_installed_customizations(config_dir=cfg)
            self.assertIn("alpha_search", inst["mcp_servers"])
            self.assertIn("beta_search", inst["mcp_servers"])
            self.assertTrue(inst["mcp_servers"]["alpha_search"]["enabled"])
            self.assertFalse(inst["mcp_servers"]["beta_search"]["enabled"])
            self.assertIn("unique_srv", inst["mcp_servers"])
            self.assertEqual(
                inst["mcp_alias_to_server"]["gamma_unique_srv"], "unique_srv"
            )
            self.assertEqual(
                inst["mcp_alias_to_server"]["alpha_search"], "alpha_search"
            )
            self.assertEqual(inst["mcp_alias_to_server"]["beta_search"], "beta_search")

            # Standalone manifest skill directory registered; plugin-qualified skill preserved
            self.assertEqual(
                audit_trajectories.extract_command_script_targets(
                    f"python3 {shlex.quote(str(ext_skill / 'run.py'))}",
                    skill_paths=inst["skill_paths"],
                ),
                [("skills", "my_tool")],
            )
            self.assertEqual(
                audit_trajectories.extract_command_script_targets(
                    f"python3 {shlex.quote(str(p_skill / 'run.py'))}",
                    skill_paths=inst["skill_paths"],
                ),
                [("skills", "alpha:shared_skill")],
            )

            # Aggregation attributes colliding qualified aliases to distinct records and parent plugins
            usage = audit_trajectories.aggregate_customization_usage(
                [
                    {
                        "id": "c1",
                        "customization_events": [
                            ("mcp_servers", "alpha_search", "mcp"),
                            ("mcp_servers", "beta_search", "mcp"),
                            ("mcp_servers", "gamma_unique_srv", "mcp"),
                        ],
                    }
                ],
                installed=inst,
            )
            self.assertEqual(usage["mcp_servers"]["alpha_search"]["mcp"], 1)
            self.assertEqual(usage["mcp_servers"]["beta_search"]["mcp"], 1)
            self.assertEqual(usage["mcp_servers"]["unique_srv"]["mcp"], 1)
            self.assertEqual(usage["plugins"]["alpha"]["mcp"], 1)
            self.assertEqual(usage["plugins"]["beta"]["mcp"], 1)
            self.assertEqual(usage["plugins"]["gamma"]["mcp"], 1)

            # Direct MCP tool call matching discovered alias name (gamma_unique_srv)
            brain_dir = tmp_path / "brain"
            conv_dir = brain_dir / "conv-mcp" / ".system_generated" / "logs"
            conv_dir.mkdir(parents=True)
            steps = [
                {
                    "type": "user_input",
                    "timestamp": "2026-12-01T10:00:00Z",
                    "content": "query",
                },
                {
                    "type": "agent_response",
                    "timestamp": "2026-12-01T10:00:01Z",
                    "tool_calls": [
                        {"name": "mcp_gamma_unique_srv_query", "args": {}},
                    ],
                },
            ]
            (conv_dir / "transcript_full.jsonl").write_text(
                "\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8"
            )
            all_mcp_names = list(
                dict.fromkeys(
                    list(inst["mcp_servers"].keys())
                    + list(inst["mcp_alias_to_server"].keys())
                )
            )
            convs, _ = audit_trajectories.parse_conversations(
                brain_dirs=[brain_dir],
                candidate_repos={},
                mcp_server_names=all_mcp_names,
            )
            self.assertIn(
                ("mcp_servers", "gamma_unique_srv", "mcp"),
                convs[0]["customization_events"],
            )

            # Canonical-vs-plain collision: alpha & beta declare 'search', gamma declares 'alpha_search'
            cfg2 = tmp_path / "config_collision"
            for pname, sname, disabled in (
                ("alpha", "search", True),
                ("beta", "search", False),
                ("gamma", "alpha_search", False),
            ):
                pdir = cfg2 / "plugins" / pname
                pdir.mkdir(parents=True)
                (pdir / "plugin.json").write_text(
                    json.dumps({"name": pname}), encoding="utf-8"
                )
                (pdir / "mcp_config.json").write_text(
                    json.dumps(
                        {
                            "mcpServers": {
                                sname: {"command": pname, "disabled": disabled}
                            }
                        }
                    ),
                    encoding="utf-8",
                )
            inst2 = audit_trajectories.discover_installed_customizations(
                config_dir=cfg2
            )
            self.assertIn("alpha:search", inst2["mcp_servers"])
            self.assertFalse(inst2["mcp_servers"]["alpha:search"]["enabled"])
            self.assertIn("beta_search", inst2["mcp_servers"])
            self.assertTrue(inst2["mcp_servers"]["beta_search"]["enabled"])
            self.assertIn("gamma_alpha_search", inst2["mcp_servers"])
            self.assertTrue(inst2["mcp_servers"]["gamma_alpha_search"]["enabled"])
            self.assertNotIn("alpha_search", inst2["mcp_servers"])
            self.assertNotIn("alpha_search", inst2["mcp_alias_to_server"])
            self.assertNotIn("alpha_search", inst2["mcp_to_plugin"])
            self.assertIn("alpha_search", inst2["ambiguous_mcp_names"])
            usage2 = audit_trajectories.aggregate_customization_usage(
                [
                    {
                        "id": "c2",
                        "customization_events": [
                            ("mcp_servers", "gamma_alpha_search", "mcp"),
                            ("mcp_servers", "beta_search", "mcp"),
                            ("mcp_servers", "alpha_search", "mcp"),
                        ],
                    }
                ],
                installed=inst2,
            )
            self.assertEqual(usage2["mcp_servers"]["gamma_alpha_search"]["mcp"], 1)
            self.assertEqual(usage2["mcp_servers"]["beta_search"]["mcp"], 1)
            self.assertEqual(usage2["mcp_servers"]["alpha:search"]["mcp"], 0)
            self.assertEqual(usage2["mcp_servers"]["alpha_search"]["mcp"], 1)
            self.assertEqual(usage2["plugins"]["gamma"]["mcp"], 1)
            self.assertEqual(usage2["plugins"]["beta"]["mcp"], 1)
            self.assertEqual(usage2["plugins"]["alpha"]["mcp"], 0)

    def test_probe_manifest_filters_crlf_cache_key_alias_dedup_and_24kb_incomplete(
        self,
    ):
        """Malformed filters skip safely, CRLF normalizes, symlinked manifests cache per parent, aliases survive dedup, and >24KB marks incomplete."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            cfg_dir.mkdir(parents=True)

            # 1) Malformed filter on normalized entry skips entry and continues auditing valid entry
            valid_plug = tmp_path / "valid_plug"
            valid_plug.mkdir()
            (valid_plug / "plugin.json").write_text(
                json.dumps({"name": "valid_plug"}), encoding="utf-8"
            )
            bad_plug = tmp_path / "bad_plug"
            bad_plug.mkdir()
            (bad_plug / "plugin.json").write_text(
                json.dumps({"name": "bad_plug"}), encoding="utf-8"
            )
            m_filters = tmp_path / "filters.json"
            m_filters.write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "path": str(bad_plug / "plugin.json"),
                                "include_only": "not-an-array",
                            },
                            {"path": str(valid_plug), "include_only": ["valid_*"]},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            discs = []
            dirs = probe_environment._collect_json_manifest_dirs(
                m_filters,
                marker_relpaths=probe_environment.NATIVE_PLUGIN_MANIFEST_RELPATHS,
                discrepancies=discs,
            )
            self.assertEqual(dirs, [valid_plug])
            self.assertIn("invalid_manifest_field", [d["type"] for d in discs])

            # 2) CRLF in included file matches LF root accounting
            inc_dir = cfg_dir / "inc"
            inc_dir.mkdir()
            (inc_dir / "crlf.md").write_bytes(b"line1\r\nline2\r\n")
            (cfg_dir / "GEMINI.md").write_text("@[c](inc/crlf.md)", encoding="utf-8")
            with mock.patch.object(Path, "home", return_value=tmp_home):
                crlf_res = probe_environment.probe_global_configuration_discrepancies(
                    {}
                )
            self.assertEqual(crlf_res["always_on_rule_bytes"], len(b"line1\nline2\n"))
            self.assertFalse(crlf_res["rule_totals_incomplete"])

            # 3) Exact 24,000 bytes is complete; 24,001 bytes marks rule_totals_incomplete
            (cfg_dir / "GEMINI.md").write_text(
                "a" * probe_environment.RULE_FILE_BYTE_CAP, encoding="utf-8"
            )
            with mock.patch.object(Path, "home", return_value=tmp_home):
                exact_res = probe_environment.probe_global_configuration_discrepancies(
                    {}
                )
            self.assertFalse(exact_res["rule_totals_incomplete"])
            self.assertNotIn(
                "rule_file_over_24kb_cap",
                [d["type"] for d in exact_res["discrepancies"]],
            )

            (cfg_dir / "GEMINI.md").write_text(
                "a" * (probe_environment.RULE_FILE_BYTE_CAP + 1), encoding="utf-8"
            )
            with mock.patch.object(Path, "home", return_value=tmp_home):
                over_res = probe_environment.probe_global_configuration_discrepancies(
                    {}
                )
            self.assertTrue(over_res["rule_totals_incomplete"])
            self.assertIn(str(cfg_dir / "GEMINI.md"), over_res["incomplete_rule_files"])
            self.assertIn(
                "rule_file_over_24kb_cap",
                [d["type"] for d in over_res["discrepancies"]],
            )

            # 4) Symlinked manifest cache key includes lexical parent + alias dedup preserves distinct names
            shared_m = tmp_path / "shared_rel.json"
            shared_m.write_text(
                json.dumps({"entries": [{"path": "local_plug"}]}), encoding="utf-8"
            )
            dir_a = tmp_path / "dir_a"
            dir_b = tmp_path / "dir_b"
            (dir_a / "local_plug").mkdir(parents=True)
            (dir_a / "local_plug" / "plugin.json").write_text("{}", encoding="utf-8")
            (dir_b / "local_plug").mkdir(parents=True)
            (dir_b / "local_plug" / "plugin.json").write_text("{}", encoding="utf-8")
            with self.subTest("symlinks"):
                try:
                    (dir_a / "plugins.json").symlink_to(shared_m)
                    (dir_b / "plugins.json").symlink_to(shared_m)
                except OSError as exc:
                    self.skipTest(f"symlinks unavailable: {exc}")
                parent_m = tmp_path / "parent_symlinks.json"
                parent_m.write_text(
                    json.dumps(
                        {
                            "inherits": [
                                {"path": str(dir_a / "plugins.json")},
                                {"path": str(dir_b / "plugins.json")},
                            ]
                        }
                    ),
                    encoding="utf-8",
                )
                sym_dirs = probe_environment._collect_json_manifest_dirs(
                    parent_m,
                    marker_relpaths=probe_environment.NATIVE_PLUGIN_MANIFEST_RELPATHS,
                )
                self.assertEqual(
                    {d.resolve() for d in sym_dirs},
                    {
                        (dir_a / "local_plug").resolve(),
                        (dir_b / "local_plug").resolve(),
                    },
                )

                # Distinct symlink names pointing to same target survive intermediate dedup for parent filter
                real_p = tmp_path / "real_target_plug"
                real_p.mkdir()
                (real_p / "plugin.json").write_text("{}", encoding="utf-8")
                alias_a = tmp_path / "alias_a"
                alias_b = tmp_path / "alias_b"
                try:
                    alias_a.symlink_to(real_p)
                    alias_b.symlink_to(real_p)
                except OSError as exc:
                    self.skipTest(f"symlinks unavailable: {exc}")
                leaf_m = tmp_path / "leaf_aliases.json"
                leaf_m.write_text(
                    json.dumps(
                        {
                            "entries": [
                                {"path": str(alias_a)},
                                {"path": str(alias_b)},
                            ]
                        }
                    ),
                    encoding="utf-8",
                )
                mid_m = tmp_path / "mid_aliases.json"
                mid_m.write_text(
                    json.dumps({"inherits": [{"path": str(leaf_m)}]}),
                    encoding="utf-8",
                )
                top_m = tmp_path / "top_aliases.json"
                top_m.write_text(
                    json.dumps(
                        {
                            "inherits": [
                                {"path": str(mid_m), "include_only": ["alias_b"]}
                            ]
                        }
                    ),
                    encoding="utf-8",
                )
                filtered = probe_environment._collect_json_manifest_dirs(
                    top_m,
                    marker_relpaths=probe_environment.NATIVE_PLUGIN_MANIFEST_RELPATHS,
                )
                self.assertEqual([d.name for d in filtered], ["alias_b"])

                # Directory-scan entry containing two symlinks to the same plugin preserves both names for parent filter
                scan_dir = tmp_path / "scan_aliases"
                scan_dir.mkdir()
                try:
                    (scan_dir / "dir_alpha").symlink_to(real_p)
                    (scan_dir / "dir_beta").symlink_to(real_p)
                except OSError as exc:
                    self.skipTest(f"symlinks unavailable: {exc}")
                scan_child = tmp_path / "scan_child.json"
                scan_child.write_text(
                    json.dumps({"entries": [{"path": str(scan_dir)}]}),
                    encoding="utf-8",
                )
                scan_parent = tmp_path / "scan_parent.json"
                scan_parent.write_text(
                    json.dumps(
                        {
                            "inherits": [
                                {"path": str(scan_child), "include_only": ["dir_beta"]}
                            ]
                        }
                    ),
                    encoding="utf-8",
                )
                scan_filtered = probe_environment._collect_json_manifest_dirs(
                    scan_parent,
                    marker_relpaths=probe_environment.NATIVE_PLUGIN_MANIFEST_RELPATHS,
                )
                self.assertEqual([d.name for d in scan_filtered], ["dir_beta"])

    def test_manifest_filters_reject_malformed_and_non_string_elements(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            valid_plug = tmp_path / "valid_plug"
            valid_plug.mkdir()
            (valid_plug / "plugin.json").write_text("{}", encoding="utf-8")
            bad_plug = tmp_path / "bad_plug"
            bad_plug.mkdir()
            (bad_plug / "plugin.json").write_text("{}", encoding="utf-8")

            # 1) probe_environment rejects non-string elements in filter arrays
            mf_probe = tmp_path / "probe_non_str_filter.json"
            mf_probe.write_text(
                json.dumps(
                    {
                        "entries": [
                            {"path": str(bad_plug), "include_only": ["bad_*", 123]},
                            {"path": str(valid_plug), "include_only": ["valid_*"]},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            discs = []
            probe_dirs = probe_environment._collect_json_manifest_dirs(
                mf_probe,
                marker_relpaths=probe_environment.NATIVE_PLUGIN_MANIFEST_RELPATHS,
                discrepancies=discs,
            )
            self.assertEqual(probe_dirs, [valid_plug])
            self.assertIn("invalid_manifest_field", [d["type"] for d in discs])

            # 2) audit_trajectories skips malformed include_only/exclude without TypeError
            mf_audit = tmp_path / "audit_malformed_filter.json"
            mf_audit.write_text(
                json.dumps(
                    {
                        "exclude": 42,
                        "entries": [
                            {"path": str(bad_plug), "include_only": 123},
                            {"path": str(bad_plug), "exclude": ["x", None]},
                            {"path": str(valid_plug), "include_only": ["valid_*"]},
                        ],
                    }
                ),
                encoding="utf-8",
            )
            audit_dirs = audit_trajectories._collect_json_manifest_dirs(
                mf_audit,
                marker_relpaths=audit_trajectories.NATIVE_PLUGIN_MANIFEST_RELPATHS,
            )
            self.assertEqual(audit_dirs, [valid_plug])

    def test_rule_file_read_error_marks_rule_totals_incomplete(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home_read_err"
            cfg_dir = tmp_home / ".gemini" / "config"
            cfg_dir.mkdir(parents=True)
            bad_rule = cfg_dir / "GEMINI.md"
            bad_rule.write_text("placeholder", encoding="utf-8")
            with (
                mock.patch.object(Path, "home", return_value=tmp_home),
                mock.patch.object(
                    probe_environment,
                    "_expand_rule_includes",
                    side_effect=PermissionError("denied"),
                ),
            ):
                err_res = probe_environment.probe_global_configuration_discrepancies({})
            self.assertTrue(err_res["rule_totals_incomplete"])
            self.assertIn(str(bad_rule), err_res["incomplete_rule_files"])
            self.assertIn(
                "rule_file_read_error", [d["type"] for d in err_res["discrepancies"]]
            )

    def test_manifest_cache_key_includes_active_ancestors(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            p_b = tmp_path / "plug_b"
            p_b.mkdir()
            (p_b / "plugin.json").write_text("{}", encoding="utf-8")
            p_c = tmp_path / "plug_c"
            p_c.mkdir()
            (p_c / "plugin.json").write_text("{}", encoding="utf-8")
            m_a = tmp_path / "m_a.json"
            m_b = tmp_path / "m_b.json"
            m_c = tmp_path / "m_c.json"
            m_root = tmp_path / "m_root.json"
            # Path 1: root -> A -> C -> B (no cycle; C caches B's entry under ancestors {root, A})
            # Path 2: root -> B -> C -> B (cycle on B; must NOT reuse C's cache from {root, A})
            m_c.write_text(
                json.dumps(
                    {
                        "inherits": [{"path": str(m_b)}],
                        "entries": [{"path": str(p_c)}],
                    }
                ),
                encoding="utf-8",
            )
            m_a.write_text(
                json.dumps({"inherits": [{"path": str(m_c)}]}), encoding="utf-8"
            )
            m_b.write_text(
                json.dumps({"entries": [{"path": str(p_b)}]}),
                encoding="utf-8",
            )
            m_root.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {"path": str(m_a)},
                            {"path": str(m_b), "include_only": ["plug_b"]},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            state = {
                "visits": 0,
                "max_visits": 64,
                "budget_exceeded": False,
                "reported_budget_exceeded": False,
                "cache": {},
                "hit_cycle": False,
                "hit_depth_limit": False,
            }
            # First visit C via A (ancestors {root, A}) -> caches C with plug_b + plug_c
            # Then visit B -> C (ancestors {root, B}) -> C->B is a cycle, so C must return only plug_c
            c_via_a = probe_environment._collect_json_manifest_dirs(
                m_c,
                marker_relpaths=probe_environment.NATIVE_PLUGIN_MANIFEST_RELPATHS,
                _visited={str(m_root.resolve()), str(m_a.resolve())},
                _depth=2,
                _state=state,
            )
            self.assertEqual({d.name for d in c_via_a}, {"plug_b", "plug_c"})
            c_via_b = probe_environment._collect_json_manifest_dirs(
                m_c,
                marker_relpaths=probe_environment.NATIVE_PLUGIN_MANIFEST_RELPATHS,
                _visited={str(m_root.resolve()), str(m_b.resolve())},
                _depth=2,
                _state=state,
            )
            self.assertEqual([d.name for d in c_via_b], ["plug_c"])
            # Sibling reference with identical ancestor set {root, A} reuses cache (no extra visits)
            visits_before = state["visits"]
            c_via_a_again = probe_environment._collect_json_manifest_dirs(
                m_c,
                marker_relpaths=probe_environment.NATIVE_PLUGIN_MANIFEST_RELPATHS,
                _visited={str(m_root.resolve()), str(m_a.resolve())},
                _depth=2,
                _state=state,
            )
            self.assertEqual({d.name for d in c_via_a_again}, {"plug_b", "plug_c"})
            self.assertEqual(state["visits"], visits_before + 1)

    def test_ambiguous_mcp_names_passed_for_longest_prefix_matching(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_ag = tmp_path / "ag_ambig"
            cfg_ag = tmp_ag / "config"
            plugs_ag = cfg_ag / "plugins"
            for pname in ("plug_one", "plug_two"):
                pdir = plugs_ag / pname
                pdir.mkdir(parents=True)
                (pdir / "plugin.json").write_text(
                    json.dumps({"name": pname}), encoding="utf-8"
                )
                (pdir / "mcp_config.json").write_text(
                    json.dumps({"mcpServers": {"shared_srv": {"command": "echo"}}}),
                    encoding="utf-8",
                )
            brain_ag = tmp_ag / "antigravity" / "brain" / "conv-ambig"
            log_dir = brain_ag / ".system_generated" / "logs"
            log_dir.mkdir(parents=True)
            ts = "2026-04-01T10:00:00Z"
            events = [
                {"type": "USER_INPUT", "timestamp": ts, "content": "check mcp"},
                {
                    "type": "agent_response",
                    "timestamp": ts,
                    "tool_calls": [
                        {"name": "mcp_shared_srv_list_items", "args": {}},
                    ],
                },
            ]
            (log_dir / "transcript_full.jsonl").write_text(
                "\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8"
            )
            out_dir = tmp_path / "out_ambig"
            with (
                mock.patch.object(
                    audit_trajectories,
                    "locate_antigravity_dir",
                    return_value=tmp_ag / "antigravity",
                ),
                mock.patch.object(
                    audit_trajectories,
                    "locate_brain_directories",
                    return_value=[tmp_ag / "antigravity" / "brain"],
                ),
                mock.patch.object(
                    audit_trajectories,
                    "locate_ide_workspace_storage",
                    return_value=None,
                ),
            ):
                audit_trajectories.run_audit(
                    output_dir=str(out_dir),
                    auto_exclude_audit=False,
                    config_dir=cfg_ag,
                )
            summary = json.loads(
                (out_dir / "trajectory_audit_summary.json").read_text(encoding="utf-8")
            )
            cu = summary["customization_usage"]
            self.assertEqual(cu["mcp_servers"]["shared_srv"]["mcp"], 1)
            self.assertEqual(cu["plugins"]["plug_one"]["total"], 0)
            self.assertEqual(cu["plugins"]["plug_two"]["total"], 0)

    def test_stdio_mcp_command_path_requires_executable_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            a_dir = tmp_path / "some_dir"
            a_dir.mkdir()
            exec_file = tmp_path / "run_exec.sh"
            exec_file.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
            exec_file.chmod(0o755)

            servers = {
                "dir_srv": {"command": str(a_dir)},
                "exec_srv": {"command": str(exec_file)},
                "bare_missing": {"command": "definitely_missing_bin_xyz"},
                "bare_present": {"command": "custom_bin"},
            }
            expected_flagged = {"dir_srv", "bare_missing"}
            if os.name != "nt":
                non_exec = tmp_path / "not_exec.sh"
                non_exec.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
                non_exec.chmod(0o644)
                servers["non_exec_srv"] = {"command": str(non_exec)}
                expected_flagged.add("non_exec_srv")

            mcp_path = tmp_path / "mcp_config.json"
            mcp_path.write_text(
                json.dumps({"mcpServers": servers}),
                encoding="utf-8",
            )
            discs = []
            probe_environment._audit_mcp_config(
                mcp_path, {"custom_bin": {"installed": True}}, discs
            )
            flagged = {
                d["server"] for d in discs if d["type"] == "missing_mcp_command_binary"
            }
            self.assertEqual(flagged, expected_flagged)

    def test_rule_include_unreadable_fallback_empty_and_24kb_cap(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            cfg_dir.mkdir(parents=True)
            ws_dir = tmp_path / "ws"
            ws_dir.mkdir()

            # 1) Readable empty include contributes 0 bytes and does not trigger 24KB cap
            empty_inc = cfg_dir / "empty.md"
            empty_inc.write_text("", encoding="utf-8")
            pad = "a" * (probe_environment.RULE_FILE_BYTE_CAP - 5)
            long_label = "x" * 100
            gemini_md = cfg_dir / "GEMINI.md"
            gemini_md.write_text(f"{pad}@[{long_label}](empty.md)", encoding="utf-8")
            with mock.patch.object(Path, "home", return_value=tmp_home):
                res_empty = probe_environment.probe_global_configuration_discrepancies(
                    {}, workspace_dir=ws_dir
                )
            self.assertFalse(res_empty["rule_totals_incomplete"])
            self.assertEqual(res_empty["total_rule_bytes"], len(pad))
            self.assertEqual(res_empty["discrepancies"], [])

            # 2) Unreadable primary falls back to readable candidate in search_roots
            unreadable_primary = cfg_dir / "inc.md"
            unreadable_primary.write_text("primary", encoding="utf-8")
            fallback_inc = ws_dir / "inc.md"
            fallback_inc.write_text("fallback_ok", encoding="utf-8")
            gemini_md.write_text("head:@[inc](inc.md)", encoding="utf-8")
            real_open = Path.open

            def fake_open(self_p, *args, **kwargs):
                if self_p.resolve() == unreadable_primary.resolve():
                    raise PermissionError("unreadable primary")
                return real_open(self_p, *args, **kwargs)

            with (
                mock.patch.object(Path, "home", return_value=tmp_home),
                mock.patch.object(Path, "open", fake_open),
            ):
                res_fb = probe_environment.probe_global_configuration_discrepancies(
                    {}, workspace_dir=ws_dir
                )
            self.assertFalse(res_fb["rule_totals_incomplete"])
            self.assertEqual(res_fb["total_rule_bytes"], len("head:fallback_ok"))
            self.assertEqual(res_fb["discrepancies"], [])

            # 3) Unreadable candidate with no readable fallback marks incomplete,
            # counts only verified expanded output, and does not push over 24KB via raw include text
            fallback_inc.unlink()
            gemini_md.write_text(f"{pad}@[{long_label}](inc.md)", encoding="utf-8")
            with (
                mock.patch.object(Path, "home", return_value=tmp_home),
                mock.patch.object(Path, "open", fake_open),
            ):
                res_err = probe_environment.probe_global_configuration_discrepancies(
                    {}, workspace_dir=ws_dir
                )
            self.assertTrue(res_err["rule_totals_incomplete"])
            self.assertIn(str(gemini_md), res_err["incomplete_rule_files"])
            self.assertEqual(res_err["total_rule_bytes"], len(pad))
            disc_types = [d["type"] for d in res_err["discrepancies"]]
            self.assertIn("rule_file_read_error", disc_types)
            self.assertNotIn("rule_file_over_24kb_cap", disc_types)

    def test_plugin_discovery_uses_full_workspace_chain_while_includes_use_ws_roots(
        self,
    ):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            cfg_dir.mkdir(parents=True)

            repo_root = tmp_path / "repo"
            (repo_root / ".git").mkdir(parents=True)
            sub_ws = repo_root / "packages" / "app"
            sub_ws.mkdir(parents=True)

            # Plugin manifest in workspace (sub_ws) and parent directory (packages)
            for label, base_dir in (
                ("ws_plug", sub_ws),
                ("parent_plug", repo_root / "packages"),
            ):
                plug = base_dir / label
                (plug / "hooks").mkdir(parents=True)
                (plug / "plugin.json").write_text("{}", encoding="utf-8")
                (plug / "hooks" / "hooks.json").write_text("{}", encoding="utf-8")
                (base_dir / ".agents").mkdir(parents=True)
                (base_dir / ".agents" / "plugins.json").write_text(
                    json.dumps({"entries": [{"path": str(plug)}]}),
                    encoding="utf-8",
                )

            # Include resolution uses ws_roots ([repo_root]) only, not sub_ws
            (repo_root / "root_only.md").write_text("FROM_ROOT", encoding="utf-8")
            (sub_ws / "sub_only.md").write_text("FROM_SUB", encoding="utf-8")
            gemini_md = cfg_dir / "GEMINI.md"
            gemini_md.write_text(
                "@[r](root_only.md)|@[s](sub_only.md)", encoding="utf-8"
            )

            with mock.patch.object(Path, "home", return_value=tmp_home):
                res = probe_environment.probe_global_configuration_discrepancies(
                    {}, workspace_dir=sub_ws
                )
            misplaced_files = {
                d["file"]
                for d in res["discrepancies"]
                if d["type"] == "native_plugin_misplaced_hooks_json"
            }
            self.assertIn(
                str(sub_ws / "ws_plug" / "hooks" / "hooks.json"), misplaced_files
            )
            self.assertIn(
                str(repo_root / "packages" / "parent_plug" / "hooks" / "hooks.json"),
                misplaced_files,
            )
            # root_only.md expanded ("FROM_ROOT"), sub_only.md left literal ("@[s](sub_only.md)")
            self.assertEqual(
                res["total_rule_bytes"], len("FROM_ROOT|@[s](sub_only.md)")
            )

    def test_dec_2026_customization_discovery_dot_agents_cli_extra_skills_and_ws_mcp(
        self,
    ):
        """Dec 2026 discovery: ~/.agents/skills, ~/.gemini/{antigravity-cli/,}skills, plugin.json extra skills, agent.md/agents.json, ws mcp_config.json, and non-gemini isolation."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            tmp_home = tmp_path / "home"
            cfg_dir = tmp_home / ".gemini" / "config"
            cfg_dir.mkdir(parents=True)

            # 1. Cross-tool ~/.agents/skills + collision where ~/.gemini wins
            dot_agents_only = tmp_home / ".agents" / "skills" / "cross-tool-skill"
            (dot_agents_only / "scripts").mkdir(parents=True)
            (dot_agents_only / "SKILL.md").write_text(
                "---\nname: cross-tool-skill\ndescription: Cross-tool\n---\n",
                encoding="utf-8",
            )
            (dot_agents_only / "scripts" / "run.py").write_text(
                "print('ok')\n", encoding="utf-8"
            )

            dot_agents_collide = tmp_home / ".agents" / "skills" / "collide-skill"
            dot_agents_collide.mkdir(parents=True)
            (dot_agents_collide / "SKILL.md").write_text(
                "---\nname: collide-skill\ndescription: Lower prio\n---\n",
                encoding="utf-8",
            )
            gemini_collide = cfg_dir / "skills" / "collide-skill"
            gemini_collide.mkdir(parents=True)
            (gemini_collide / "SKILL.md").write_text(
                "---\nname: collide-skill\ndescription: Higher prio\n---\n",
                encoding="utf-8",
            )

            # 2. CLI Global & Shared skill roots
            cli_skill = (
                tmp_home / ".gemini" / "antigravity-cli" / "skills" / "cli-only-skill"
            )
            cli_skill.mkdir(parents=True)
            (cli_skill / "SKILL.md").write_text(
                "---\nname: cli-only-skill\ndescription: CLI\n---\n",
                encoding="utf-8",
            )
            shared_skill = tmp_home / ".gemini" / "skills" / "shared-gemini-skill"
            shared_skill.mkdir(parents=True)
            (shared_skill / "SKILL.md").write_text(
                "---\nname: shared-gemini-skill\ndescription: Shared\n---\n",
                encoding="utf-8",
            )

            # 3. Plugin with extra "skills" directory & folder-based agent (agents/<name>/agent.md)
            plug_dir = cfg_dir / "plugins" / "acme-cloud"
            (plug_dir / "extra-skills" / "acme-deploy").mkdir(parents=True)
            (plug_dir / "agents" / "acme-bot").mkdir(parents=True)
            (plug_dir / "plugin.json").write_text(
                json.dumps({"name": "acme-cloud", "skills": ["./extra-skills"]}),
                encoding="utf-8",
            )
            extra_smd = plug_dir / "extra-skills" / "acme-deploy" / "SKILL.md"
            extra_smd.write_text(
                "---\nname: acme-deploy\ndescription: Deploy\n---\n",
                encoding="utf-8",
            )
            (plug_dir / "agents" / "acme-bot" / "agent.md").write_text(
                "---\nname: acme-bot\ndescription: Bot\n---\n",
                encoding="utf-8",
            )

            # 4. Workspace .agents/agents/<name>/agent.md, .agents/agents.json, and .agents/mcp_config.json
            ws_root = tmp_path / "ws"
            (ws_root / ".git").mkdir(parents=True)
            (ws_root / ".agents" / "agents" / "ws-folder-agent").mkdir(parents=True)
            (
                ws_root / ".agents" / "agents" / "ws-folder-agent" / "agent.md"
            ).write_text(
                "---\nname: ws-folder-agent\ndescription: WS\n---\n",
                encoding="utf-8",
            )
            ext_ag_dir = tmp_path / "team-agents"
            ext_ag_dir.mkdir(parents=True)
            (ext_ag_dir / "team-reviewer.md").write_text(
                "---\nname: team-reviewer\ndescription: Team\n---\n",
                encoding="utf-8",
            )
            (ws_root / ".agents" / "agents.json").write_text(
                json.dumps({"entries": [{"path": str(ext_ag_dir)}]}),
                encoding="utf-8",
            )
            (ws_root / ".agents" / "mcp_config.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "ws-local-mcp": {
                                "url": "https://mcp.internal.example.com/mcp"
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )

            # 5. Transcript exercising extra plugin skill, ~/.agents/skills script, and folder agent
            brain_root = tmp_path / "brain_store"
            builtin_collide = brain_root / "builtin" / "skills" / "collide-skill"
            builtin_collide.mkdir(parents=True)
            (builtin_collide / "SKILL.md").write_text(
                "---\nname: collide-skill\ndescription: Builtin lowest prio\n---\n",
                encoding="utf-8",
            )
            conv_dir = brain_root / "brain" / "c-dec26" / ".system_generated" / "logs"
            conv_dir.mkdir(parents=True)
            steps = [
                {
                    "type": "USER_INPUT",
                    "source": "USER",
                    "content": f"<USER_REQUEST>deploy</USER_REQUEST>\nActive Workspaces:\n- {ws_root}",
                    "timestamp": "2026-12-05T10:00:00Z",
                },
                {
                    "type": "TOOL_CALLS",
                    "source": "MODEL",
                    "tool_calls": [
                        {
                            "id": "r1",
                            "name": "read_file",
                            "args": {"Path": str(extra_smd)},
                        },
                        {
                            "id": "c1",
                            "name": "run_command",
                            "args": {
                                "CommandLine": f'python3 "{dot_agents_only / "scripts" / "run.py"}"'
                            },
                        },
                        {
                            "id": "a1",
                            "name": "invoke_subagent",
                            "args": {
                                "TypeName": "acme-bot",
                                "Role": "Bot",
                                "Prompt": "Go",
                            },
                        },
                        {
                            "id": "m1",
                            "name": "call_mcp_tool",
                            "args": {
                                "ServerName": "ws-local-mcp",
                                "ToolName": "ping",
                                "Arguments": {},
                            },
                        },
                    ],
                },
                {
                    "type": "GENERIC",
                    "source": "MODEL",
                    "tool_call_id": "r1",
                    "status": "DONE",
                    "content": "skill content",
                },
                {
                    "type": "GENERIC",
                    "source": "MODEL",
                    "tool_call_id": "c1",
                    "status": "DONE",
                    "content": "Command exited with code 0.\nok",
                },
                {
                    "type": "GENERIC",
                    "source": "MODEL",
                    "tool_call_id": "a1",
                    "status": "DONE",
                    "content": "spawned",
                },
                {
                    "type": "GENERIC",
                    "source": "MODEL",
                    "tool_call_id": "m1",
                    "status": "DONE",
                    "content": "pong",
                },
            ]
            (conv_dir / "transcript_full.jsonl").write_text(
                "\n".join(json.dumps(s) for s in steps) + "\n", encoding="utf-8"
            )

            inst = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir,
                antigravity_dir=brain_root,
                workspace_dirs=[ws_root],
            )
            for expected_skill in (
                "cross-tool-skill",
                "collide-skill",
                "cli-only-skill",
                "shared-gemini-skill",
                "acme-cloud:acme-deploy",
            ):
                self.assertIn(expected_skill, inst["skills"])
            # Precedence assertion: personal ~/.gemini/config/skills/collide-skill wins over builtin and ~/.agents/skills
            self.assertFalse(inst["skills"]["collide-skill"].get("builtin", False))
            self.assertEqual(
                inst["skill_paths"].get(gemini_collide.resolve().as_posix()),
                "collide-skill",
            )
            for expected_agent in ("acme-bot", "ws-folder-agent", "team-reviewer"):
                self.assertIn(expected_agent, inst["agents"])
            self.assertIn("ws-local-mcp", inst["mcp_servers"])

            convs, _ = audit_trajectories.parse_conversations(
                [brain_root / "brain"],
                {},
                skill_paths=inst["skill_paths"],
                cli_to_plugin=inst["cli_to_plugin"],
                auto_exclude_audit=False,
            )
            usage = audit_trajectories.aggregate_customization_usage(convs, inst)
            self.assertEqual(usage["skills"]["acme-cloud:acme-deploy"]["skill_read"], 1)
            self.assertEqual(usage["skills"]["cross-tool-skill"]["cli_or_script"], 1)
            self.assertEqual(usage["plugins"]["acme-cloud"]["skill_read"], 1)
            self.assertEqual(usage["plugins"]["acme-cloud"]["agent"], 1)
            self.assertEqual(usage["mcp_servers"]["ws-local-mcp"]["mcp"], 1)

            # Isolation check: arbitrary custom config_dir outside .gemini/config must not leak real host ~/.agents/skills
            isolated_cfg = tmp_path / "isolated_custom_cfg"
            isolated_cfg.mkdir(parents=True)
            with mock.patch.object(Path, "home", return_value=tmp_home):
                iso_inst = audit_trajectories.discover_installed_customizations(
                    config_dir=isolated_cfg, antigravity_dir=brain_root
                )
            self.assertNotIn("cross-tool-skill", iso_inst["skills"])
            self.assertNotIn("cli-only-skill", iso_inst["skills"])

    def test_dec_2026_audit_agent_exclusions_collisions_and_ws_mcp_scoping(self):
        """Audit discovery applies top-level agents.json exclude globally, enforces exact matching, bounds visits, handles disabled-plugin collisions, unreadable dirs, and order-independent workspace MCP scoping."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            cfg_dir = tmp_path / ".gemini" / "config"
            (cfg_dir / "agents").mkdir(parents=True)
            (cfg_dir / "plugins" / "off-plug" / "agents" / "reviewer").mkdir(
                parents=True
            )
            (cfg_dir / "config.json").write_text(
                json.dumps({"plugins": {"off-plug": {"enabled": False}}}),
                encoding="utf-8",
            )
            (cfg_dir / "plugins" / "off-plug" / "plugin.json").write_text(
                '{"name": "off-plug"}', encoding="utf-8"
            )
            (
                cfg_dir / "plugins" / "off-plug" / "agents" / "reviewer" / "agent.md"
            ).write_text("---\nname: reviewer\n---\n", encoding="utf-8")
            (cfg_dir / "agents" / "global-drop.md").write_text(
                "---\nname: global-drop\n---\n", encoding="utf-8"
            )
            (cfg_dir / "agents" / "draft-keep.md").write_text(
                "---\nname: draft-keep\n---\n", encoding="utf-8"
            )

            ws_a = tmp_path / "ws_a"
            ws_b = tmp_path / "ws_b"
            (ws_a / ".agents" / "agents").mkdir(parents=True)
            (ws_b / ".agents" / "agents").mkdir(parents=True)
            (ws_a / ".agents" / "agents" / "reviewer.md").write_text(
                "---\nname: reviewer\n---\n", encoding="utf-8"
            )
            (ws_b / ".agents" / "agents" / "ws-b-only.md").write_text(
                "---\nname: ws-b-only\n---\n", encoding="utf-8"
            )
            # Top-level exclude drops global-drop and ws-b-only in ws_a, while wildcard draft-* must NOT drop draft-keep
            (ws_a / ".agents" / "agents.json").write_text(
                json.dumps({"exclude": ["global-drop", "ws-b-only", "draft-*"]}),
                encoding="utf-8",
            )
            # Workspace A enables 'search', Workspace B disables 'search'
            (ws_a / ".agents" / "mcp_config.json").write_text(
                json.dumps(
                    {"mcpServers": {"search": {"url": "https://a.example.com/mcp"}}}
                ),
                encoding="utf-8",
            )
            (ws_b / ".agents" / "mcp_config.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "search": {
                                "url": "https://b.example.com/mcp",
                                "disabled": True,
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )

            # Single-workspace scan of ws_a hides global-drop via ws_a top-level exclude
            inst_a = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir, workspace_dirs=[ws_a]
            )
            self.assertNotIn("global-drop", inst_a["agents"])
            self.assertIn("draft-keep", inst_a["agents"])

            inst_ab = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir, workspace_dirs=[ws_a, ws_b]
            )
            inst_ba = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir, workspace_dirs=[ws_b, ws_a]
            )
            # Disabled plugin agent is overridden by enabled workspace reviewer (and NOT credited to off-plug)
            self.assertTrue(inst_ab["agents"]["reviewer"]["enabled"])
            self.assertNotIn("reviewer", inst_ab["agent_to_plugin"])
            # Workspace A excluding ws-b-only does NOT remove Workspace B's own ws-b-only agent
            self.assertIn("ws-b-only", inst_ab["agents"])
            self.assertIn("draft-keep", inst_ab["agents"])
            # Order-independent workspace MCP scoping & ambiguity marking
            self.assertEqual(
                inst_ab["mcp_servers"]["search"]["enabled"],
                inst_ba["mcp_servers"]["search"]["enabled"],
            )
            self.assertTrue(inst_ab["mcp_servers"]["search"]["enabled"])
            self.assertTrue(inst_ab["mcp_servers"]["search"].get("ambiguous"))
            self.assertIn("search", inst_ab["ambiguous_mcp_names"])

            # Inherited relative path + flat .md filename include_only + visit budget + missing inherit incomplete
            ag_root = tmp_path / "team_root"
            (ag_root / "team" / "auditor").mkdir(parents=True)
            (ag_root / "team" / "auditor" / "agent.md").write_text(
                "---\nname: auditor\n---\n", encoding="utf-8"
            )
            (ag_root / "flat-bot.md").write_text(
                "---\nname: flat-bot\n---\n", encoding="utf-8"
            )
            child_mf = tmp_path / "child_a.json"
            child_mf.write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "path": str(ag_root),
                                "include_only": ["team/auditor", "flat-bot.md"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            parent_mf = tmp_path / "parent_a.json"
            parent_mf.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {
                                "path": str(child_mf),
                                "include_only": ["team/auditor", "flat-bot.md"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            names, _, inc = audit_trajectories._collect_agent_names_from_manifest(
                parent_mf, return_details=True
            )
            self.assertEqual(set(names), {"auditor", "flat-bot"})
            self.assertFalse(inc)
            _, _, budget_inc = audit_trajectories._collect_agent_names_from_manifest(
                parent_mf, max_visits=1, return_details=True
            )
            self.assertTrue(budget_inc)
            missing_inh_mf = tmp_path / "missing_inh_a.json"
            missing_inh_mf.write_text(
                json.dumps({"inherits": [{"path": str(tmp_path / "no_such_a.json")}]}),
                encoding="utf-8",
            )
            _, _, missing_inc = audit_trajectories._collect_agent_names_from_manifest(
                missing_inh_mf, return_details=True
            )
            self.assertTrue(missing_inc)

            # Unreadable agents dir does not raise
            with mock.patch.object(
                Path, "iterdir", side_effect=PermissionError("denied")
            ):
                self.assertEqual(
                    list(
                        audit_trajectories._iter_agent_names_from_dir(
                            cfg_dir / "agents"
                        )
                    ),
                    [],
                )

    def test_v239_jsonc_agent_plugins_1_1_and_manifest_precedence(self):
        """JSONC plugin.json, .antigravity-plugin/plugin.json precedence, schema-conformant Agent Plugins 1.1 hooks/MCP, binaries.json, and ignored native mcp.json work end-to-end."""
        # 1. JSONC stripping preserves comment-like tokens inside strings and token boundaries across block comments
        raw_jsonc = """
        {
          // Leading line comment
          "$schema": "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json",
          "name": "ap-demo", /* inline block comment */
          "description": "Keeps // urls like https://example.com/* and ', }' intact",
          "disabled": false,
          "skills": ["./extra-skills",],
        }
        """
        parsed = probe_environment._loads_jsonc(raw_jsonc)
        self.assertEqual(parsed["name"], "ap-demo")
        self.assertIn("https://example.com/*", parsed["description"])
        self.assertIn(", }", parsed["description"])
        self.assertEqual(parsed["skills"], ["./extra-skills"])
        with self.assertRaises(ValueError):
            probe_environment._loads_jsonc('{"a": 1 /* unterminated}')
        with self.assertRaises(json.JSONDecodeError):
            probe_environment._loads_jsonc('{"a": 1/*split*/2}')
        with self.assertRaises(json.JSONDecodeError):
            audit_trajectories._loads_jsonc('{"a": 1/*split*/2}')
        # Leading/empty commas must NOT be normalized into valid JSON
        with self.assertRaises(json.JSONDecodeError):
            probe_environment._loads_jsonc("{,}")
        with self.assertRaises(json.JSONDecodeError):
            audit_trajectories._loads_jsonc("[,]")
        # Exact schema identifier matching rejects unrelated hosts containing agent-plugins.org as a substring
        self.assertFalse(
            probe_environment._is_agent_plugins_spec(
                {"$schema": "https://evil.example.com/agent-plugins.org/plugin.json"}
            )
        )
        self.assertFalse(
            audit_trajectories._is_agent_plugins_spec(
                {"$schema": "https://evil.example.com/agent-plugins.org/plugin.json"}
            )
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "fake_home"
            cfg_dir = fake_home / ".gemini" / "config"
            (cfg_dir / "plugins").mkdir(parents=True)
            (cfg_dir / "GEMINI.md").write_text("# Global rule\n", encoding="utf-8")

            # 2. .antigravity-plugin/plugin.json takes precedence over root plugin.json
            multi_plug = cfg_dir / "plugins" / "multi-tool-plug"
            (multi_plug / ".antigravity-plugin").mkdir(parents=True)
            (multi_plug / ".claude-plugin").mkdir(parents=True)
            (multi_plug / "plugin.json").write_text(
                '{"name": "shadowed-root", "disabled": true}', encoding="utf-8"
            )
            (multi_plug / ".antigravity-plugin" / "plugin.json").write_text(
                '// JSONC manifest\n{"name": "multi-tool-plug", "disabled": false,}\n',
                encoding="utf-8",
            )
            # Multi-tool repo with .mcp.json and .claude-plugin must NOT trigger ignored_plugin_mcp_file or register in auditor
            (multi_plug / ".mcp.json").write_text(
                '{"mcpServers": {"other-tool-only": {"url": "https://example.com/mcp"}}}',
                encoding="utf-8",
            )

            # 3. Single-tool native plugin with mcp.json (and no mcp_config.json) triggers ignored_plugin_mcp_file and is NOT registered by auditor
            bad_native = cfg_dir / "plugins" / "bad-native-mcp"
            bad_native.mkdir(parents=True)
            (bad_native / "plugin.json").write_text(
                '{"name": "bad-native-mcp"}', encoding="utf-8"
            )
            (bad_native / "mcp.json").write_text(
                '{"mcpServers": {"ignored": {"url": "https://example.com/mcp"}}}',
                encoding="utf-8",
            )

            # 4. Schema-conformant Agent Plugins 1.1 positive-control fixture (pure portable fields only)
            ap_plug = cfg_dir / "plugins" / "ap-suite"
            (ap_plug / "skills" / "wrong_folder").mkdir(parents=True)
            (ap_plug / "plugin.json").write_text(
                json.dumps(
                    {
                        "$schema": "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json",
                        "name": "ap-suite",
                        "version": "1.0.0",
                        "description": "Schema-conformant Agent Plugins 1.1 fixture",
                    }
                ),
                encoding="utf-8",
            )
            (ap_plug / "hooks.json").write_text(
                json.dumps(
                    {
                        "$schema": "https://agent-plugins.org/schemas/1.1.0/hooks.schema.json",
                        "hooks": {
                            "PreToolUse": [
                                {
                                    "command": "./scripts/guard.sh",
                                    "args": ["${PLUGIN_DATA}"],
                                }
                            ],
                            "UserPromptSubmit": [
                                {
                                    "command": "./scripts/prompt-check.sh",
                                }
                            ],
                            "Stop": [
                                {
                                    "command": "./scripts/stop.sh",
                                }
                            ],
                        },
                    }
                ),
                encoding="utf-8",
            )
            (ap_plug / "mcp.json").write_text(
                json.dumps(
                    {
                        "$schema": "https://agent-plugins.org/schemas/1.1.0/mcp.schema.json",
                        "mcpServers": {
                            "typed-sse": {
                                "type": "sse",
                                "url": "https://api.example.com/events",
                            },
                            "typed-streamable-on-sse-path": {
                                "type": "streamable-http",
                                "url": "https://api.example.com/sse",
                            },
                        },
                    }
                ),
                encoding="utf-8",
            )
            (ap_plug / "binaries.json").write_text(
                json.dumps(
                    {
                        "binaries": {
                            "apctl": {
                                "darwin_arm64": {"url": "https://example.com/apctl"}
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            mismatch_skill_md = ap_plug / "skills" / "wrong_folder" / "SKILL.md"
            mismatch_skill_md.write_text(
                "---\nname: right-kebab\ndescription: Skill with mismatched folder\n---\nBody\n",
                encoding="utf-8",
            )

            # 5. Portable & native negative checks: ${PLUGIN_ROOT} in portable hook/MCP command, empty portable command, non-ASCII + lone surrogate MCP name, and explicit null mcpServers
            ap_bad_hook = cfg_dir / "plugins" / "ap-bad-cmd"
            ap_bad_hook.mkdir(parents=True)
            (ap_bad_hook / "plugin.json").write_text(
                json.dumps(
                    {
                        "$schema": "https://agent-plugins.org/schemas/1.1.0/plugin.schema.json",
                        "name": "ap-bad-cmd",
                    }
                ),
                encoding="utf-8",
            )
            (ap_bad_hook / "hooks.json").write_text(
                json.dumps(
                    {
                        "$schema": "https://agent-plugins.org/schemas/1.1.0/hooks.schema.json",
                        "hooks": {
                            "PreToolUse": [
                                {
                                    "command": "${PLUGIN_ROOT}/scripts/bad.sh",
                                },
                                {
                                    "command": "   ",
                                },
                            ]
                        },
                    }
                ),
                encoding="utf-8",
            )
            (ap_bad_hook / "mcp.json").write_text(
                json.dumps(
                    {
                        "$schema": "https://agent-plugins.org/schemas/1.1.0/mcp.schema.json",
                        "mcpServers": {
                            "portable-bad-cmd": {
                                "type": "stdio",
                                "command": "${PLUGIN_ROOT}/scripts/mcp-server",
                            }
                        },
                    }
                ),
                encoding="utf-8",
            )
            # Directory 'checkout' declaring '"name": "weather"' disabled via config.json under 'weather'
            checkout_plug = cfg_dir / "plugins" / "checkout"
            (checkout_plug / "skills" / "forecast-skill").mkdir(parents=True)
            (checkout_plug / "plugin.json").write_text(
                json.dumps({"name": "weather"}), encoding="utf-8"
            )
            (checkout_plug / "mcp_config.json").write_text(
                json.dumps(
                    {
                        "mcpServers": {
                            "forecast": {"sseUrl": "https://bad.example.com/sse"}
                        }
                    }
                ),
                encoding="utf-8",
            )
            (checkout_plug / "skills" / "forecast-skill" / "SKILL.md").write_text(
                "---\nname: forecast-skill\ndescription: Weather skill\n---\n",
                encoding="utf-8",
            )
            (cfg_dir / "config.json").write_text(
                json.dumps({"plugins": {"weather": {"enabled": False}}}),
                encoding="utf-8",
            )
            (cfg_dir / "mcp_config.json").write_text(
                '{"mcpServers": {"caf\\u00e9-\\ud800-name": {"url": "https://ok.example.com/mcp"}}}',
                encoding="utf-8",
            )
            ws_dir = tmp_path / "ws_check"
            (ws_dir / ".agents").mkdir(parents=True)
            (ws_dir / ".agents" / "mcp_config.json").write_text(
                '{"mcpServers": null}', encoding="utf-8"
            )
            # Workspace skills.json references the plugin skill directly so standalone scan sees it BEFORE plugin scan
            (ws_dir / ".agents" / "skills.json").write_text(
                json.dumps({"entries": [{"path": str(mismatch_skill_md.parent)}]}),
                encoding="utf-8",
            )

            with mock.patch.object(Path, "home", return_value=fake_home):
                res = probe_environment.probe_global_configuration_discrepancies(
                    binaries={}, workspace_dir=str(ws_dir)
                )

            disc_types = [d["type"] for d in res["discrepancies"]]
            # Empty portable command triggers invalid_hook_event_structure strictly on ap-bad-cmd, never on ap-suite
            hook_struct_discs = [
                d
                for d in res["discrepancies"]
                if d["type"] == "invalid_hook_event_structure"
            ]
            self.assertEqual(len(hook_struct_discs), 1)
            self.assertIn("ap-bad-cmd", hook_struct_discs[0]["file"])
            # ${PLUGIN_ROOT} in portable hook & portable MCP command IS flagged on ap-bad-cmd, NOT on ap-suite
            bad_cmd_discs = [
                d
                for d in res["discrepancies"]
                if d["type"] == "plugin_hook_literal_plugin_root"
            ]
            self.assertEqual(len(bad_cmd_discs), 1)
            self.assertIn("ap-bad-cmd", bad_cmd_discs[0]["file"])
            self.assertIn("args", bad_cmd_discs[0]["remediation"])
            bad_mcp_cmd = [
                d
                for d in res["discrepancies"]
                if d["type"] == "plugin_mcp_unsupported_command_placeholder"
            ]
            self.assertEqual(len(bad_mcp_cmd), 1)
            self.assertEqual(bad_mcp_cmd[0]["server"], "portable-bad-cmd")
            # Malformed mcpServers: null and non-ASCII+surrogate MCP name reported without crashing
            self.assertIn("invalid_mcp_servers_field", disc_types)
            self.assertIn("invalid_mcp_server_name", disc_types)
            # Single-tool native plugin mcp.json flagged, multi-tool .mcp.json NOT flagged
            ignored_mcp = [
                d
                for d in res["discrepancies"]
                if d["type"] == "ignored_plugin_mcp_file"
            ]
            self.assertEqual(len(ignored_mcp), 1)
            self.assertIn("bad-native-mcp", ignored_mcp[0]["finding"])
            # Disabled 'weather' plugin in 'checkout' folder does NOT leak its 'forecast' SSE server into active probe findings
            sse_servers = {
                d.get("server")
                for d in res["discrepancies"]
                if d["type"] == "unsupported_mcp_sse_transport"
            }
            self.assertEqual(sse_servers, {"typed-sse"})
            # Plugin skill folder mismatch still flagged even when workspace skills.json scanned the file as standalone first
            mismatch = [
                d
                for d in res["discrepancies"]
                if d["type"] == "skill_name_folder_mismatch"
            ]
            self.assertEqual(len(mismatch), 1)
            self.assertIn("right-kebab", mismatch[0]["finding"])

            # Verify audit_trajectories uses declared plugin name 'weather' for state & MCP alias attribution, and marks broken manifests incomplete
            inst = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir
            )
            self.assertTrue(inst["plugins"]["multi-tool-plug"]["enabled"])
            self.assertIn("weather", inst["plugins"])
            self.assertFalse(inst["plugins"]["weather"]["enabled"])
            self.assertEqual(inst["mcp_to_plugin"].get("weather_forecast"), "weather")
            usage = audit_trajectories.aggregate_customization_usage(
                [
                    {
                        "id": "c1",
                        "customization_events": [
                            ("mcp_servers", "weather_forecast", "mcp"),
                            ("plugins", "checkout", "skill_read"),
                            ("skills", "checkout:forecast-skill", "skill_read"),
                        ],
                    }
                ],
                installed=inst,
            )
            self.assertEqual(usage["plugins"]["weather"]["mcp"], 1)
            self.assertEqual(usage["plugins"]["weather"]["skill_read"], 2)
            self.assertEqual(usage["skills"]["weather:forecast-skill"]["skill_read"], 1)
            self.assertNotIn("checkout", usage["plugins"])
            self.assertNotIn("checkout:forecast-skill", usage["skills"])
            self.assertEqual(inst["cli_to_plugin"].get("apctl"), "ap-suite")
            self.assertEqual(inst["mcp_to_plugin"].get("typed-sse"), "ap-suite")
            self.assertEqual(
                inst["mcp_to_plugin"].get("typed-streamable-on-sse-path"), "ap-suite"
            )
            self.assertNotIn("ignored", inst["mcp_servers"])
            self.assertNotIn("ignored", inst["mcp_to_plugin"])
            self.assertNotIn("other-tool-only", inst["mcp_servers"])

            # Unterminated comment in .antigravity-plugin/plugin.json marks inventory_incomplete=True instead of silently enabling
            broken_plug = cfg_dir / "plugins" / "broken-jsonc-plug"
            (broken_plug / ".antigravity-plugin").mkdir(parents=True)
            (broken_plug / ".antigravity-plugin" / "plugin.json").write_text(
                '{"name": "broken-jsonc-plug" /* unterminated}', encoding="utf-8"
            )
            inst_broken = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir
            )
            self.assertTrue(inst_broken["inventory_incomplete"])
            self.assertNotIn("broken-jsonc-plug", inst_broken["plugins"])

    def test_v239_personal_customization_dir_sidecars_and_budget(self):
        """personal_customization_dir (repo-root base, platform username, malformed config reporting, multi-repo plugin isolation), sidecar builtins/agentapi, CLI-only skill isolation, and customization budget threshold work cleanly."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "fake_home"
            cfg_dir = fake_home / ".gemini" / "config"
            (cfg_dir / "sidecars" / "bad-both").mkdir(parents=True)
            (cfg_dir / "sidecars" / "bad-builtin").mkdir(parents=True)
            (cfg_dir / "sidecars" / "bad-sched-missing-cmd").mkdir(parents=True)
            (cfg_dir / "sidecars" / "missing-bin").mkdir(parents=True)
            (cfg_dir / "sidecars" / "ok-agentapi").mkdir(parents=True)
            (cfg_dir / "sidecars" / "ok-sched").mkdir(parents=True)
            (cfg_dir / "GEMINI.md").write_text("# Global\n", encoding="utf-8")

            # Huge CLI-only skill must NOT count toward App customization budget estimate
            cli_only_skill = (
                fake_home
                / ".gemini"
                / "antigravity-cli"
                / "skills"
                / "cli-huge"
                / "SKILL.md"
            )
            cli_only_skill.parent.mkdir(parents=True)
            cli_only_skill.write_text(
                "---\nname: cli-huge\ndescription: " + ("C" * 90000) + "\n---\n",
                encoding="utf-8",
            )

            (cfg_dir / "sidecars" / "bad-both" / "sidecar.json").write_text(
                json.dumps({"command": "python3", "builtin": "schedule"}),
                encoding="utf-8",
            )
            (cfg_dir / "sidecars" / "bad-builtin" / "sidecar.json").write_text(
                json.dumps({"builtin": "unknown"}),
                encoding="utf-8",
            )
            (
                cfg_dir / "sidecars" / "bad-sched-missing-cmd" / "sidecar.json"
            ).write_text(
                json.dumps({"builtin": "schedule", "args": ["0 * * * *"]}),
                encoding="utf-8",
            )
            (cfg_dir / "sidecars" / "missing-bin" / "sidecar.json").write_text(
                json.dumps({"command": "nonexistent_sidecar_bin_xyz"}),
                encoding="utf-8",
            )
            (cfg_dir / "sidecars" / "ok-agentapi" / "sidecar.json").write_text(
                json.dumps({"command": "agentapi", "args": ["status"]}),
                encoding="utf-8",
            )
            (cfg_dir / "sidecars" / "ok-sched" / "sidecar.json").write_text(
                json.dumps(
                    {
                        "builtin": "schedule",
                        "args": ["0 * * * *", "agentapi", "new-conversation"],
                    }
                ),
                encoding="utf-8",
            )

            # Repository with .gemini/config.json personal_customization_dir
            repo = tmp_path / "shared_repo"
            (repo / ".git").mkdir(parents=True)
            (repo / ".gemini").mkdir(parents=True)
            (repo / ".gemini" / "config.json").write_text(
                json.dumps({"personal_customization_dir": "people/{user}"}),
                encoding="utf-8",
            )
            p_dot = repo / "people" / "alex" / ".agents"
            (p_dot / "skills" / "my-personal-skill").mkdir(parents=True)
            (p_dot / "skills" / "excluded-big-skill").mkdir(parents=True)
            (p_dot / "skills" / "manual-big-skill").mkdir(parents=True)
            (p_dot / "rules").mkdir(parents=True)
            # Workspace copy of manual-big-skill WITHOUT disable-model-invocation is shadowed by higher-priority personal copy!
            ws_shadowed = repo / ".agents" / "skills" / "manual-big-skill"
            ws_shadowed.mkdir(parents=True)
            (ws_shadowed / "SKILL.md").write_text(
                "---\nname: manual-big-skill\ndescription: "
                + ("W" * 90000)
                + "\n---\n",
                encoding="utf-8",
            )
            # Both repo/team_skills and repo/people/alex/team_skills exist: personal manifest MUST resolve from repo root first!
            (repo / "team_skills" / "from-repo-root").mkdir(parents=True)
            (repo / "team_skills" / "from-repo-root" / "SKILL.md").write_text(
                "---\nname: from-repo-root\ndescription: Repo root copy\n---\n",
                encoding="utf-8",
            )
            (repo / "people" / "alex" / "team_skills" / "from-personal-shadow").mkdir(
                parents=True
            )
            (
                repo
                / "people"
                / "alex"
                / "team_skills"
                / "from-personal-shadow"
                / "SKILL.md"
            ).write_text(
                "---\nname: from-personal-shadow\ndescription: Shadow copy\n---\n",
                encoding="utf-8",
            )
            (p_dot / "skills.json").write_text(
                json.dumps(
                    {
                        "entries": [{"path": "team_skills"}],
                        "exclude": ["excluded-big-skill"],
                    }
                ),
                encoding="utf-8",
            )
            (p_dot / "skills" / "my-personal-skill" / "SKILL.md").write_text(
                "---\nname: my-personal-skill\ndescription: Personal skill\n---\n",
                encoding="utf-8",
            )
            # Excluded skill in skills.json must NOT contribute to active customization token budget
            (p_dot / "skills" / "excluded-big-skill" / "SKILL.md").write_text(
                "---\nname: excluded-big-skill\ndescription: "
                + ("E" * 90000)
                + "\n---\n",
                encoding="utf-8",
            )
            manual_skill_md = p_dot / "skills" / "manual-big-skill" / "SKILL.md"
            manual_skill_md.write_text(
                "---\nname: manual-big-skill\ndisable-model-invocation: true\ndescription: "
                + ("D" * 90000)
                + "\n---\n",
                encoding="utf-8",
            )
            (p_dot / "rules" / "bad-personal-rule.md").write_text(
                "No frontmatter trigger here\n",
                encoding="utf-8",
            )

            with (
                mock.patch.object(Path, "home", return_value=fake_home),
                mock.patch.dict(
                    os.environ, {"USER": "alex", "USERNAME": "sam"}, clear=False
                ),
                mock.patch.object(
                    probe_environment.platform, "system", return_value="Linux"
                ),
                mock.patch.object(
                    audit_trajectories.platform, "system", return_value="Linux"
                ),
            ):
                res_manual = probe_environment.probe_global_configuration_discrepancies(
                    binaries={}, workspace_dir=str(repo)
                )
                inst = audit_trajectories.discover_installed_customizations(
                    config_dir=cfg_dir, workspace_dirs=[repo]
                )
                # Rerun after removing disable-model-invocation: true -> crosses > 20,000-token threshold
                manual_skill_md.write_text(
                    "---\nname: manual-big-skill\ndescription: "
                    + ("D" * 90000)
                    + "\n---\n",
                    encoding="utf-8",
                )
                res_auto = probe_environment.probe_global_configuration_discrepancies(
                    binaries={}, workspace_dir=str(repo)
                )

            dtypes_manual = [d["type"] for d in res_manual["discrepancies"]]
            dtypes_auto = [d["type"] for d in res_auto["discrepancies"]]
            invalid_sc = [
                d
                for d in res_manual["discrepancies"]
                if d["type"] == "invalid_sidecar_config"
            ]
            self.assertEqual(len(invalid_sc), 2)  # bad-both + bad-sched-missing-cmd
            missing_sc = [
                d
                for d in res_manual["discrepancies"]
                if d["type"] == "missing_sidecar_command_binary"
            ]
            self.assertEqual(len(missing_sc), 1)  # only missing-bin, NOT ok-agentapi
            self.assertIn("unsupported_sidecar_builtin", dtypes_manual)
            self.assertIn("invalid_modular_rule_frontmatter", dtypes_manual)
            self.assertNotIn(
                "aggregate_customizations_over_token_budget", dtypes_manual
            )
            self.assertLess(res_manual["estimated_customization_tokens"], 20000)
            self.assertIn("aggregate_customizations_over_token_budget", dtypes_auto)
            self.assertGreater(res_auto["estimated_customization_tokens"], 20000)
            self.assertIn("my-personal-skill", inst["skills"])
            self.assertIn("from-repo-root", inst["skills"])
            self.assertNotIn("from-personal-shadow", inst["skills"])

            # Windows platform username selection chooses USERNAME over USER when both are set
            (repo / "people" / "sam").mkdir(parents=True)
            with (
                mock.patch.dict(
                    os.environ, {"USER": "alex", "USERNAME": "sam"}, clear=False
                ),
                mock.patch.object(
                    probe_environment.platform, "system", return_value="Windows"
                ),
                mock.patch.object(
                    audit_trajectories.platform, "system", return_value="Windows"
                ),
            ):
                self.assertEqual(
                    probe_environment._resolve_personal_customization_dir(repo),
                    (repo / "people" / "sam").resolve(),
                )
                self.assertEqual(
                    audit_trajectories._resolve_personal_customization_dir(repo),
                    (repo / "people" / "sam").resolve(),
                )

            # Multi-repository personal plugins sharing the same name preserve order-independent state & MCP attribution
            repo_b = tmp_path / "shared_repo_b"
            (repo_b / ".git").mkdir(parents=True)
            (repo_b / ".gemini").mkdir(parents=True)
            (repo_b / ".gemini" / "config.json").write_text(
                json.dumps({"personal_customization_dir": "people/{user}"}),
                encoding="utf-8",
            )
            plug_a = p_dot / "plugins" / "review-tools"
            plug_b = repo_b / "people" / "alex" / ".agents" / "plugins" / "review-tools"
            plug_a.mkdir(parents=True)
            plug_b.mkdir(parents=True)
            (plug_a / "plugin.json").write_text(
                json.dumps({"name": "review-tools", "disabled": True}),
                encoding="utf-8",
            )
            (plug_a / "mcp_config.json").write_text(
                json.dumps(
                    {"mcpServers": {"rev-mcp": {"url": "https://a.example/mcp"}}}
                ),
                encoding="utf-8",
            )
            (plug_b / "plugin.json").write_text(
                json.dumps({"name": "review-tools", "disabled": False}),
                encoding="utf-8",
            )
            (plug_b / "mcp_config.json").write_text(
                json.dumps(
                    {"mcpServers": {"rev-mcp": {"url": "https://b.example/mcp"}}}
                ),
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ, {"USER": "alex", "USERNAME": "alex"}, clear=False
            ):
                inst_a_only = audit_trajectories.discover_installed_customizations(
                    config_dir=cfg_dir, workspace_dirs=[repo]
                )
                inst_ab = audit_trajectories.discover_installed_customizations(
                    config_dir=cfg_dir, workspace_dirs=[repo, repo_b]
                )
                inst_ba = audit_trajectories.discover_installed_customizations(
                    config_dir=cfg_dir, workspace_dirs=[repo_b, repo]
                )
                # Malformed personal mcp_config.json marks inventory_incomplete=True
                (p_dot / "mcp_config.json").write_text("{bad mcp", encoding="utf-8")
                inst_bad_mcp = audit_trajectories.discover_installed_customizations(
                    config_dir=cfg_dir, workspace_dirs=[repo]
                )
            self.assertFalse(inst_a_only["plugins"]["review-tools"]["enabled"])
            self.assertFalse(inst_a_only["mcp_servers"]["rev-mcp"]["enabled"])
            self.assertTrue(inst_ab["plugins"]["review-tools"]["enabled"])
            self.assertTrue(inst_ab["mcp_servers"]["rev-mcp"]["enabled"])
            self.assertEqual(
                inst_ab["mcp_servers"]["rev-mcp"]["enabled"],
                inst_ba["mcp_servers"]["rev-mcp"]["enabled"],
            )
            self.assertTrue(inst_bad_mcp["inventory_incomplete"])

            # Malformed .gemini/config.json reports repo_gemini_config_error in probe and inventory_incomplete in auditor
            (repo / ".gemini" / "config.json").write_text("{bad json", encoding="utf-8")
            with mock.patch.object(Path, "home", return_value=fake_home):
                res_bad_cfg = (
                    probe_environment.probe_global_configuration_discrepancies(
                        binaries={}, workspace_dir=str(repo)
                    )
                )
            self.assertIn(
                "repo_gemini_config_error",
                [d["type"] for d in res_bad_cfg["discrepancies"]],
            )
            self.assertTrue(res_bad_cfg["rule_totals_incomplete"])
            inst_bad_cfg = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir, workspace_dirs=[repo]
            )
            self.assertTrue(inst_bad_cfg["inventory_incomplete"])

            # Path traversal in personal_customization_dir or USER/USERNAME is rejected
            (repo / ".gemini" / "config.json").write_text(
                json.dumps({"personal_customization_dir": "../../outside"}),
                encoding="utf-8",
            )
            self.assertIsNone(
                probe_environment._resolve_personal_customization_dir(repo)
            )
            (repo / ".gemini" / "config.json").write_text(
                json.dumps({"personal_customization_dir": "people/{user}"}),
                encoding="utf-8",
            )
            with mock.patch.dict(
                os.environ, {"USER": "../escape", "USERNAME": "../escape"}, clear=False
            ):
                self.assertIsNone(
                    probe_environment._resolve_personal_customization_dir(repo)
                )

    def test_v243_tilde_manifests_suffix_filters_versioned_skills_jj_and_ast_clean_safety(
        self,
    ):
        """Verify App v2.41-v2.43 / CLI v1.5.30 specs: ~/ manifests, segment-anchored /suffix filters, versioned SemVer skills, .jj roots, and AST-clean check_repo_safety."""
        import ast

        repo_root = Path(__file__).resolve().parent.parent
        # 1) check_repo_safety.py must have zero static AST imports of non-stdlib packages (tomli, yaml)
        for rel_script in (
            "scripts/check_repo_safety.py",
            "skills/public-repo-safety/scripts/check_repo_safety.py",
        ):
            tree = ast.parse((repo_root / rel_script).read_text(encoding="utf-8"))
            imported_roots = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        imported_roots.add(alias.name.split(".")[0])
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported_roots.add(node.module.split(".")[0])
            self.assertNotIn("tomli", imported_roots)
            self.assertNotIn("yaml", imported_roots)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_home = tmp_path / "home"
            cfg_dir = fake_home / ".gemini" / "config"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "GEMINI.md").write_text(
                "# Consolidated Global GEMINI\n", encoding="utf-8"
            )

            # 1b) check_repo_safety manifest checks: .antigravity-plugin/plugin.json, ~/ in skills.json, ~user flagged, versioned skills
            sample_repo = tmp_path / "sample_repo"
            (sample_repo / ".antigravity-plugin").mkdir(parents=True)
            (sample_repo / ".antigravity-plugin" / "plugin.json").write_text(
                json.dumps({"name": "sample-plugin"}), encoding="utf-8"
            )
            (sample_repo / ".agents").mkdir(parents=True)
            (sample_repo / ".agents" / "skills.json").write_text(
                json.dumps({"entries": [{"path": "~/personal-skills"}]}),
                encoding="utf-8",
            )
            (sample_repo / "skills" / "ver-pkg" / "1.0.0").mkdir(parents=True)
            (sample_repo / "skills" / "ver-pkg" / "1.0.0" / "SKILL.md").write_text(
                "---\nname: ver-pkg\ndescription: Versioned package skill\n---\n# v1\n",
                encoding="utf-8",
            )
            self.assertEqual(
                check_repo_safety.check_manifest_integrity(sample_repo), []
            )
            (sample_repo / ".agents" / "skills.json").write_text(
                json.dumps({"entries": [{"path": "~bob/skills"}]}),
                encoding="utf-8",
            )
            viols = check_repo_safety.check_manifest_integrity(sample_repo)
            self.assertTrue(any("~bob/skills" in v for v in viols))

            # 2) Home-relative ~/ expansion in skills.json, plugins.json, agents.json + versioned skills (stable & SemVer) + Jujutsu .jj root
            (fake_home / "shared_skills" / "home-skill").mkdir(parents=True)
            (fake_home / "shared_skills" / "home-skill" / "SKILL.md").write_text(
                "---\nname: home-skill\ndescription: From tilde manifest\n---\nBody\n",
                encoding="utf-8",
            )
            (fake_home / "shared_agents").mkdir(parents=True)
            (fake_home / "shared_agents" / "home-auditor.md").write_text(
                "---\nname: home-auditor\ndescription: Tilde agent\n---\nPrompt\n",
                encoding="utf-8",
            )
            home_plug = fake_home / "shared_plugins" / "ver-plug"
            (home_plug / "skills" / "semver-skill" / "1.0.0").mkdir(parents=True)
            (home_plug / "skills" / "semver-skill" / "v2.1.0").mkdir(parents=True)
            (home_plug / "skills" / "semver-skill" / "2.1.0-rc.1").mkdir(parents=True)
            (home_plug / "skills" / "chan-skill" / "v3.0.0").mkdir(parents=True)
            (home_plug / "skills" / "chan-skill" / "stable").mkdir(parents=True)
            (home_plug / "plugin.json").write_text(
                json.dumps({"name": "ver-plug"}), encoding="utf-8"
            )
            (home_plug / "skills" / "semver-skill" / "1.0.0" / "SKILL.md").write_text(
                "---\nname: semver-skill\ndescription: Old 1.0\n---\nOld\n",
                encoding="utf-8",
            )
            (
                home_plug / "skills" / "semver-skill" / "2.1.0-rc.1" / "SKILL.md"
            ).write_text(
                "---\nname: semver-skill\ndescription: RC 2.1\n---\nRC\n",
                encoding="utf-8",
            )
            (home_plug / "skills" / "semver-skill" / "v2.1.0" / "SKILL.md").write_text(
                "---\nname: semver-skill\ndescription: Latest 2.1\n---\n"
                + ("x" * 24500),
                encoding="utf-8",
            )
            (home_plug / "skills" / "chan-skill" / "v3.0.0" / "SKILL.md").write_text(
                "---\nname: chan-skill\ndescription: Unstable 3.0\n---\n"
                + ("y" * 24500),
                encoding="utf-8",
            )
            (home_plug / "skills" / "chan-skill" / "stable" / "SKILL.md").write_text(
                "---\nname: chan-skill\ndescription: Stable channel\n---\nShort stable\n",
                encoding="utf-8",
            )

            (cfg_dir / "plugins.json").write_text(
                json.dumps({"entries": [{"path": "~/shared_plugins"}]}),
                encoding="utf-8",
            )
            (cfg_dir / "agents.json").write_text(
                json.dumps({"entries": [{"path": "~/shared_agents"}]}),
                encoding="utf-8",
            )

            # Jujutsu (.jj) workspace without .git, opened from nested child directory
            jj_repo = tmp_path / "jj_repo"
            jj_child = jj_repo / "services" / "api"
            (jj_repo / ".jj").mkdir(parents=True)
            (jj_repo / ".agents").mkdir(parents=True)
            jj_child.mkdir(parents=True)
            (jj_repo / "AGENTS.md").write_text("# JJ Root Rule\n", encoding="utf-8")
            (jj_repo / ".agents" / "skills.json").write_text(
                json.dumps({"entries": [{"path": "~/shared_skills"}]}),
                encoding="utf-8",
            )

            with mock.patch.object(Path, "home", return_value=fake_home):
                probe_res = probe_environment.probe_global_configuration_discrepancies(
                    {}, workspace_dir=str(jj_child)
                )
                self.assertEqual(
                    audit_trajectories.find_git_root(str(jj_child)),
                    str(jj_repo.resolve()),
                )

            p_discs = probe_res["discrepancies"]
            # Versioned skill must NOT trigger skill_name_folder_mismatch, and v2.1.0 (>24KB) must be selected over 1.0.0/rc, while stable (<24KB) wins over v3.0.0 (>24KB)
            self.assertFalse(
                any(d.get("type") == "skill_name_folder_mismatch" for d in p_discs)
            )
            over_cap_files = {
                Path(d["file"]).resolve()
                for d in p_discs
                if d.get("type") == "skill_body_over_24kb_cap"
            }
            self.assertEqual(
                over_cap_files,
                {
                    (
                        home_plug / "skills" / "semver-skill" / "v2.1.0" / "SKILL.md"
                    ).resolve()
                },
            )
            # Both Global GEMINI.md and jj_repo/AGENTS.md must be counted in always_on_rule_bytes
            self.assertEqual(
                probe_res["always_on_rule_bytes"],
                len(b"# Consolidated Global GEMINI\n") + len(b"# JJ Root Rule\n"),
            )

            (cfg_dir / "skills" / "standalone-ver" / "1.2.0").mkdir(parents=True)
            (cfg_dir / "skills" / "standalone-ver" / "1.2.0" / "SKILL.md").write_text(
                "---\nname: standalone-ver\ndescription: Standalone versioned skill\n---\nBody\n",
                encoding="utf-8",
            )
            inst = audit_trajectories.discover_installed_customizations(
                config_dir=cfg_dir, workspace_dirs=[jj_repo]
            )
            self.assertFalse(inst["inventory_incomplete"])
            self.assertIn("home-skill", inst["skills"])
            self.assertIn("standalone-ver", inst["skills"])
            self.assertIn("ver-plug:semver-skill", inst["skills"])
            self.assertIn("ver-plug:chan-skill", inst["skills"])
            self.assertIn("home-auditor", inst["agents"])
            self.assertIn("ver-plug", inst["plugins"])

            # 3) Dec 12 json_configs.md filter semantics:
            # - entries[].include_only ignores leading '/' and '..'
            # - exclude / inherits[].include_only distinguish raw suffix 'team/exp-skill' vs segment-anchored '/team/exp-skill'
            pool = tmp_path / "filter_pool"
            (pool / "my-team" / "exp-skill").mkdir(parents=True)
            (pool / "my-team" / "exp-skill" / "SKILL.md").write_text(
                "---\nname: exp-skill\ndescription: my-team\n---\n", encoding="utf-8"
            )
            (pool / "team" / "exp-skill").mkdir(parents=True)
            (pool / "team" / "exp-skill" / "SKILL.md").write_text(
                "---\nname: exp-skill\ndescription: team\n---\n", encoding="utf-8"
            )

            bad_inc_manifest = tmp_path / "bad_inc_skills.json"
            bad_inc_manifest.write_text(
                json.dumps(
                    {
                        "entries": [
                            {
                                "path": str(pool),
                                "include_only": [
                                    "/team/exp-skill",
                                    "team/../team/exp-skill",
                                ],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            bad_inc_discs = []
            self.assertEqual(
                probe_environment._collect_json_manifest_dirs(
                    bad_inc_manifest,
                    marker_relpaths=("SKILL.md",),
                    discrepancies=bad_inc_discs,
                    exact_match=True,
                ),
                [],
            )
            self.assertTrue(
                any(
                    d.get("type") == "ignored_manifest_include_pattern"
                    for d in bad_inc_discs
                )
            )
            self.assertEqual(
                audit_trajectories._collect_json_manifest_dirs(
                    bad_inc_manifest,
                    marker_relpaths=("SKILL.md",),
                    exact_match=True,
                ),
                [],
            )

            base_inh = tmp_path / "base_inh.json"
            base_inh.write_text(
                json.dumps(
                    {
                        "entries": [
                            {"path": str(pool / "my-team")},
                            {"path": str(pool / "team")},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            raw_suffix_exc = tmp_path / "raw_suffix_exc.json"
            raw_suffix_exc.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {"path": str(base_inh), "exclude": ["team/exp-skill"]}
                        ]
                    }
                ),
                encoding="utf-8",
            )
            anchored_exc = tmp_path / "anchored_exc.json"
            anchored_exc.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {"path": str(base_inh), "exclude": ["/team/exp-skill"]}
                        ]
                    }
                ),
                encoding="utf-8",
            )
            anchored_inc = tmp_path / "anchored_inc.json"
            anchored_inc.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {
                                "path": str(base_inh),
                                "include_only": ["/team/exp-skill"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            for mod in (probe_environment, audit_trajectories):
                # Raw suffix 'team/exp-skill' matches BOTH .../my-team/exp-skill and .../team/exp-skill -> []
                self.assertEqual(
                    mod._collect_json_manifest_dirs(
                        raw_suffix_exc,
                        marker_relpaths=("SKILL.md",),
                        exact_match=True,
                    ),
                    [],
                )
                # Segment-anchored '/team/exp-skill' excludes ONLY .../team/exp-skill, keeping .../my-team/exp-skill
                kept = mod._collect_json_manifest_dirs(
                    anchored_exc,
                    marker_relpaths=("SKILL.md",),
                    exact_match=True,
                )
                self.assertEqual(
                    [d.resolve() for d in kept],
                    [(pool / "my-team" / "exp-skill").resolve()],
                )
                # Segment-anchored include_only '/team/exp-skill' includes ONLY .../team/exp-skill
                only_anchored = mod._collect_json_manifest_dirs(
                    anchored_inc,
                    marker_relpaths=("SKILL.md",),
                    exact_match=True,
                )
                self.assertEqual(
                    [d.resolve() for d in only_anchored],
                    [(pool / "team" / "exp-skill").resolve()],
                )

    def test_coderabbit_v243_review_regressions(self):
        """Regression tests for v2.43 CodeRabbit review findings across probe_environment, audit_trajectories, and check_repo_safety."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)

            # 1) Inherited folder filters (/agents/reviewer) on agents/reviewer/agent.md in probe_environment
            ag_pool = tmp_path / "custom_root" / "agents"
            (ag_pool / "reviewer").mkdir(parents=True)
            (ag_pool / "auditor").mkdir(parents=True)
            rev_md = ag_pool / "reviewer" / "agent.md"
            aud_md = ag_pool / "auditor" / "agent.md"
            rev_md.write_text(
                "---\nname: reviewer\ndescription: Reviewer\n---\n", encoding="utf-8"
            )
            aud_md.write_text(
                "---\nname: auditor\ndescription: Auditor\n---\n", encoding="utf-8"
            )
            child_ag_m = tmp_path / "child_agents.json"
            child_ag_m.write_text(
                json.dumps({"entries": [{"path": str(ag_pool)}]}), encoding="utf-8"
            )
            inc_ag_m = tmp_path / "inc_agents.json"
            inc_ag_m.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {
                                "path": str(child_ag_m),
                                "include_only": ["/agents/reviewer"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            exc_ag_m = tmp_path / "exc_agents.json"
            exc_ag_m.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {
                                "path": str(child_ag_m),
                                "exclude": ["/agents/reviewer"],
                            }
                        ],
                        "exclude": ["/agents/auditor"],
                    }
                ),
                encoding="utf-8",
            )
            inc_files, _ = probe_environment._collect_md_manifest_files(
                inc_ag_m, fallback_root=tmp_path, allow_agent_subdirs=True
            )
            self.assertEqual([f.resolve() for f in inc_files], [rev_md.resolve()])
            exc_files, _ = probe_environment._collect_md_manifest_files(
                exc_ag_m, fallback_root=tmp_path, allow_agent_subdirs=True
            )
            self.assertEqual(exc_files, [])

            # Direct agent directory import in child manifest still supports inherited /agents/reviewer/agent.md file-path filter
            direct_child_ag_m = tmp_path / "direct_child_agents.json"
            direct_child_ag_m.write_text(
                json.dumps({"entries": [{"path": str(ag_pool / "reviewer")}]}),
                encoding="utf-8",
            )
            file_inc_ag_m = tmp_path / "file_inc_agents.json"
            file_inc_ag_m.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {
                                "path": str(direct_child_ag_m),
                                "include_only": ["/agents/reviewer/agent.md"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            file_exc_ag_m = tmp_path / "file_exc_agents.json"
            file_exc_ag_m.write_text(
                json.dumps(
                    {
                        "inherits": [
                            {
                                "path": str(direct_child_ag_m),
                                "exclude": ["/agents/reviewer/agent.md"],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            file_inc_files, _ = probe_environment._collect_md_manifest_files(
                file_inc_ag_m, fallback_root=tmp_path, allow_agent_subdirs=True
            )
            self.assertEqual([f.resolve() for f in file_inc_files], [rev_md.resolve()])
            file_exc_files, _ = probe_environment._collect_md_manifest_files(
                file_exc_ag_m, fallback_root=tmp_path, allow_agent_subdirs=True
            )
            self.assertEqual(file_exc_files, [])

            # 2) Relative include_only before version-aware package shortcut + unfiltered package discovery + multi-skill folder with 'stable' skill
            ext_fmt = tmp_path / "external" / "formatter"
            (ext_fmt / "stable").mkdir(parents=True)
            (ext_fmt / "stable" / "SKILL.md").write_text(
                "---\nname: formatter\ndescription: Stable formatter\n---\n",
                encoding="utf-8",
            )
            rel_inc_m = tmp_path / "rel_inc_skills.json"
            rel_inc_m.write_text(
                json.dumps(
                    {
                        "entries": [
                            {"path": str(ext_fmt), "include_only": ["stable"]},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            unfiltered_pkg_m = tmp_path / "unfiltered_pkg_skills.json"
            unfiltered_pkg_m.write_text(
                json.dumps({"entries": [{"path": str(ext_fmt)}]}),
                encoding="utf-8",
            )
            multi_sk = tmp_path / "multi_skills"
            (multi_sk / "stable").mkdir(parents=True)
            (multi_sk / "linter").mkdir(parents=True)
            (multi_sk / "stable" / "SKILL.md").write_text(
                "---\nname: stable\ndescription: Literal stable skill\n---\n",
                encoding="utf-8",
            )
            (multi_sk / "linter" / "SKILL.md").write_text(
                "---\nname: linter\ndescription: Linter skill\n---\n",
                encoding="utf-8",
            )
            multi_m = tmp_path / "multi_skills.json"
            multi_m.write_text(
                json.dumps({"entries": [{"path": str(multi_sk)}]}),
                encoding="utf-8",
            )
            for mod in (probe_environment, audit_trajectories):
                rel_dirs = mod._collect_json_manifest_dirs(
                    rel_inc_m,
                    fallback_root=tmp_path,
                    marker_relpaths=("SKILL.md",),
                    exact_match=True,
                )
                self.assertEqual(
                    [d.resolve() for d in rel_dirs],
                    [(ext_fmt / "stable").resolve()],
                )
                pkg_dirs = mod._collect_json_manifest_dirs(
                    unfiltered_pkg_m,
                    fallback_root=tmp_path,
                    marker_relpaths=("SKILL.md",),
                    exact_match=True,
                )
                self.assertEqual(
                    [d.resolve() for d in pkg_dirs],
                    [ext_fmt.resolve()],
                )
                multi_dirs = mod._collect_json_manifest_dirs(
                    multi_m,
                    fallback_root=tmp_path,
                    marker_relpaths=("SKILL.md",),
                    exact_match=True,
                )
                self.assertEqual(
                    [d.resolve() for d in multi_dirs],
                    [(multi_sk / "linter").resolve(), (multi_sk / "stable").resolve()],
                )

            # 3) check_repo_safety: JSONC .antigravity-plugin/plugin.json (including multi-line block comment after trailing comma), strict JSON .agents/skills.json, SemVer leading-zero rejection, per-version missing SKILL.md, and PermissionError resilience
            repo_a = tmp_path / "repo_a"
            (repo_a / ".antigravity-plugin").mkdir(parents=True)
            (repo_a / ".antigravity-plugin" / "plugin.json").write_text(
                '// Native JSONC manifest\n{"name": "native-jsonc-plug",/* first\nsecond\nthird */}\n',
                encoding="utf-8",
            )
            self.assertEqual(
                probe_environment._loads_jsonc(
                    '{"name": "demo",/* first\nsecond\nthird */}'
                ),
                {"name": "demo"},
            )
            self.assertEqual(
                audit_trajectories._loads_jsonc(
                    '{"name": "demo",/* first\nsecond\nthird */}'
                ),
                {"name": "demo"},
            )
            (repo_a / "skills" / "good-pkg" / "stable").mkdir(parents=True)
            (repo_a / "skills" / "good-pkg" / "stable" / "SKILL.md").write_text(
                "---\nname: good-pkg\ndescription: Valid stable channel\n---\n",
                encoding="utf-8",
            )
            self.assertEqual(check_repo_safety.check_manifest_integrity(repo_a), [])

            # .agents/skills.json remains strict JSON (matching discovery collectors and docs/json_configs.md)
            (repo_a / ".agents").mkdir(parents=True)
            (repo_a / ".agents" / "skills.json").write_text(
                '// comment not allowed in skills.json\n{"entries": []}\n',
                encoding="utf-8",
            )
            skills_jsonc_viols = check_repo_safety.check_manifest_integrity(repo_a)
            self.assertTrue(
                any(
                    ".agents/skills.json: Parse failed" in v for v in skills_jsonc_viols
                )
            )
            (repo_a / ".agents" / "skills.json").unlink()

            # Malformed JSONC is still rejected
            (repo_a / ".antigravity-plugin" / "plugin.json").write_text(
                '{"name": "bad-jsonc",,}\n', encoding="utf-8"
            )
            bad_jsonc_viols = check_repo_safety.check_manifest_integrity(repo_a)
            self.assertTrue(
                any(
                    ".antigravity-plugin/plugin.json: Parse failed" in v
                    for v in bad_jsonc_viols
                )
            )
            (repo_a / ".antigravity-plugin" / "plugin.json").write_text(
                '// Restored JSONC\n{"name": "native-jsonc-plug",}\n',
                encoding="utf-8",
            )

            # Leading-zero version directory (01.2.3) is rejected, matching discovery
            (repo_a / "skills" / "lead-zero" / "01.2.3").mkdir(parents=True)
            (repo_a / "skills" / "lead-zero" / "01.2.3" / "SKILL.md").write_text(
                "---\nname: lead-zero\ndescription: Bad semver\n---\n",
                encoding="utf-8",
            )
            # Recognized version directory missing SKILL.md alongside valid stable/SKILL.md is flagged
            (repo_a / "skills" / "good-pkg" / "1.0.0").mkdir(parents=True)
            ver_viols = check_repo_safety.check_manifest_integrity(repo_a)
            self.assertIn(
                "skills/lead-zero/SKILL.md: Missing required SKILL.md file",
                ver_viols,
            )
            self.assertIn(
                "skills/good-pkg/1.0.0/SKILL.md: Missing required SKILL.md file",
                ver_viols,
            )

            # PermissionError on skill package iterdir appends a violation instead of escaping
            locked_pkg = repo_a / "skills" / "locked-pkg"
            locked_pkg.mkdir(parents=True)
            orig_iterdir = Path.iterdir

            def _guarded_iterdir(p_self):
                if p_self == locked_pkg:
                    raise PermissionError("Permission denied")
                return orig_iterdir(p_self)

            with mock.patch.object(Path, "iterdir", _guarded_iterdir):
                perm_viols = check_repo_safety.check_manifest_integrity(repo_a)
            self.assertTrue(
                any("skills/locked-pkg:" in v for v in perm_viols),
                perm_viols,
            )


if __name__ == "__main__":
    unittest.main()
