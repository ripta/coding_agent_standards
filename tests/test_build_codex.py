import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


BUILD = Path(__file__).resolve().parents[1] / "bin" / "build-codex"


class BaselineBuildTests(unittest.TestCase):
    def setUp(self):
        self.builder = runpy.run_path(str(BUILD))
        self.namespace = self.builder["main"].__globals__

    def test_bundle_survives_relocation_and_contains_every_baseline_import(self):
        with tempfile.TemporaryDirectory(prefix="codex baseline ") as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            moved = output.rename(Path(temporary) / "relocated bundle")
            baseline = (moved / "baseline.md").read_text()
            paths, on_demand = self.builder["baseline_paths"]()
            self.assertIn("project-management/proposals.md", [path for path, _ in on_demand])
            self.assertIn("practices/makefile.md", [path for path, _ in on_demand])
            positions = []
            for relative in paths + [path for path, _ in on_demand]:
                positions.append(baseline.index(f"]({relative})"))
                contents = (moved / relative).read_text()
                self.assertNotIn("AskUserQuestion", contents)
                self.assertNotIn("ListAgents", contents)
            self.assertEqual(positions, sorted(positions))
            self.assertNotIn(str(output), baseline)
            self.assertTrue((moved / "scripts" / "proposals.py").is_file())

    def test_unknown_import_preserves_previous_build(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "claude" / "profiles").mkdir(parents=True)
            (root / "claude" / "profiles" / "baseline.md").write_text("@unexpected/source.md\n")
            output = root / "bundle"
            output.mkdir()
            marker = output / "existing"
            marker.write_text("previous build")
            with patch.dict(self.namespace, REPO=root, OUTPUT=output):
                with patch("sys.argv", [str(BUILD)]), self.assertRaisesRegex(ValueError, "unsupported"):
                    self.builder["main"]()
            self.assertEqual(marker.read_text(), "previous build")

    def test_baseline_imports_resolve_against_the_profiles_directory(self):
        paths, _ = self.builder["baseline_paths"]()
        self.assertEqual(paths[0], "rules/precedence.md")
        self.assertIn("practices/testing.md", paths)

    def test_baseline_import_outside_the_source_tree_is_rejected(self):
        # A link-form import or an escape from claude/ must fail the build, not ship a stray file.
        for spelled in ("../../README.md", "../rules/missing.md", "~/.claude/coding-standards-current/rules/precedence.md"):
            with self.subTest(spelled=spelled), self.assertRaisesRegex(ValueError, "unsupported|invalid"):
                self.builder["_import_path"](f"@{spelled}", spelled)

    def test_queue_dependencies_resolve_after_relocation(self):
        with tempfile.TemporaryDirectory(prefix="codex queue ") as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            moved = output.rename(Path(temporary) / "relocated bundle")
            documents = [moved / "skills" / name / "SKILL.md" for name in
                         ("work-queue", "work-on", "schedule-proposal", "session-report")]
            documents += sorted((moved / "references" / "agents").glob("*.md"))
            self.assertEqual(len(documents), 4 + len(self.builder["ROLES"]))
            for document in documents:
                with self.subTest(document=document.relative_to(moved)):
                    contents = document.read_text()
                    self.assertIsNone(self.builder["UNSUPPORTED"].search(contents))
                    for relative in re.findall(r"(?:\./)?\.\./\.\./[\w./-]+", contents):
                        target = (document.parent / relative).resolve()
                        self.assertTrue(target.is_relative_to(moved.resolve()))
                        self.assertTrue(target.exists(), f"{document}: {relative}")
            self.assertTrue((moved / "scripts" / "detect_era.py").is_file())
            self.assertTrue((moved / "knowledge" / "wiki.md").is_file())
            self.assertFalse((moved / "agents").exists())
            self.assertFalse((moved / "scripts" / "agent_liveness.py").exists())
            for name in ("work-queue", "work-on"):
                policy = moved / "skills" / name / "agents" / "openai.yaml"
                self.assertIn("allow_implicit_invocation: false", policy.read_text())

    def test_explicit_only_skill_stays_explicit_only(self):
        with tempfile.TemporaryDirectory(prefix="codex explicit ") as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            skill = output / "skills" / "test-audit"
            contents = (skill / "SKILL.md").read_text()
            self.assertNotIn("disable-model-invocation", contents)
            self.assertNotIn("AskUserQuestion", contents)
            self.assertIsNone(self.builder["UNSUPPORTED"].search(contents))
            policy = skill / "agents" / "openai.yaml"
            self.assertIn("allow_implicit_invocation: false", policy.read_text())

    def test_bug_sweep_reaches_bug_triage_and_its_critic_after_relocation(self):
        """Protect the bug-sweep bundle: the triage skill, critic role, and rules it reads ship, and it stays explicit.

        This does not run a sweep, so it cannot prove the subagent briefs work in Codex.
        """
        with tempfile.TemporaryDirectory(prefix="codex bug sweep ") as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            moved = output.rename(Path(temporary) / "relocated bundle")
            for name in ("bug-sweep", "bug-triage"):
                document = moved / "skills" / name / "SKILL.md"
                with self.subTest(skill=name):
                    contents = document.read_text()
                    self.assertIsNone(self.builder["UNSUPPORTED"].search(contents))
                    for relative in re.findall(r"(?:\./)?(?:\.\./)+[\w./-]+", contents):
                        target = (document.parent / relative).resolve()
                        self.assertTrue(target.is_relative_to(moved.resolve()))
                        self.assertTrue(target.exists(), f"{document}: {relative}")
            sweep = (moved / "skills" / "bug-sweep" / "SKILL.md").read_text()
            self.assertIn("references/agents/design-critic.md", sweep)
            policy = moved / "skills" / "bug-sweep" / "agents" / "openai.yaml"
            self.assertIn("allow_implicit_invocation: false", policy.read_text())

    def test_proposal_review_dependencies_survive_relocation_without_claude_tools(self):
        """Protect the portable review bundle; this does not execute a model-driven review."""
        with tempfile.TemporaryDirectory(prefix="codex proposal ") as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            moved = output.rename(Path(temporary) / "relocated bundle")
            skill = moved / "skills" / "proposal-reviewer" / "SKILL.md"
            self.assertTrue(skill.is_file(), "proposal-reviewer must be exported")
            convergence = moved / "project-management" / "design-convergence.md"
            documents = [skill, convergence]
            documents += [moved / "references" / "agents" / f"{name}.md" for name in
                          ("design-critic", "design-judge", "citation-verifier", "adr-impact", "reviewer")]
            for document in documents:
                with self.subTest(document=document.relative_to(moved)):
                    contents = document.read_text()
                    self.assertIsNone(self.builder["UNSUPPORTED"].search(contents))
                    for relative in re.findall(r"(?:\./)?(?:\.\./)+[\w./-]+", contents):
                        target = (document.parent / relative).resolve()
                        self.assertTrue(target.is_relative_to(moved.resolve()))
                        self.assertTrue(target.exists(), f"{document}: {relative}")
            contents = skill.read_text()
            for mode in ("Autonomous", "Converge, then ask", "Manual"):
                self.assertIn(mode, contents)
            self.assertIn("wait for explicit answers", contents)
            self.assertNotIn("call returns", contents)
            self.assertIn("Never read an empty answer as consent", contents)
            self.assertIn("Never offer `accepted` in the same call as a decision question", contents)
            self.assertIn("fresh", convergence.read_text())
            self.assertIn("At most three passes per question", convergence.read_text())

    def test_landing_dependencies_survive_relocation_without_claude_tools(self):
        """Protect the portable land-branch bundle: every file it reads ships, and no Claude-only step survives.

        This cannot prove a live landing works under Codex. That needs a GitHub remote and a Codex session.
        """
        with tempfile.TemporaryDirectory(prefix="codex landing ") as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            moved = output.rename(Path(temporary) / "relocated bundle")
            for name in ("land-branch", "merge-fix-loop", "debug-ci", "pr-description"):
                document = moved / "skills" / name / "SKILL.md"
                with self.subTest(document=document.relative_to(moved)):
                    contents = document.read_text()
                    self.assertIsNone(self.builder["UNSUPPORTED"].search(contents))
                    self.assertNotIn("`the arguments in the user's request`", contents)
                    # The lookbehind skips elided state paths such as `.../land-branch/v2/`.
                    for relative in re.findall(r"(?<![.\w])(?:\./)?(?:\.\./)+[\w./-]+", contents):
                        target = (document.parent / relative).resolve()
                        self.assertTrue(target.is_relative_to(moved.resolve()))
                        self.assertTrue(target.exists(), f"{document}: {relative}")
            for name in ("land-branch", "merge-fix-loop"):
                with self.subTest(worktrees=name):
                    contents = (moved / "skills" / name / "SKILL.md").read_text()
                    self.assertIn("## Worktrees", contents)
                    self.assertIn("<worktrees>/", contents)
                    self.assertIn("~/.local/state/coding_agent_standards/worktrees/", contents)
            for script in ("pr_watch.py", "batch_plan.py", "land_batch.py", "snips.py"):
                self.assertTrue((moved / "scripts" / script).is_file())
            self.assertIn("allow_implicit_invocation: false",
                          (moved / "skills" / "pr-description" / "agents" / "openai.yaml").read_text())
            self.assertFalse((moved / "skills" / "land-branch" / "agents").exists())

    def test_bundle_ships_the_test_cost_helper_the_makefile_practice_names(self):
        with tempfile.TemporaryDirectory(prefix="codex cost ") as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            practice = (output / "practices" / "makefile.md").read_text()
            self.assertIn("coding-standards-current/scripts/test_cost.py", practice)
            self.assertIn("CODEX_HOME", practice)
            self.assertTrue((output / "scripts" / "test_cost.py").is_file())

    def test_bundled_scripts_import_only_files_that_ship_with_them(self):
        """Protect the portable bundle from a script that imports a sibling the build forgot to copy.

        Running `--help` fails at import time. This cannot prove that any subcommand works.
        """
        with tempfile.TemporaryDirectory(prefix="codex imports ") as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            moved = output.rename(Path(temporary) / "relocated bundle")
            for name in self.builder["SCRIPTS"]:
                with self.subTest(script=name):
                    run = subprocess.run([sys.executable, str(moved / "scripts" / name), "--help"],
                                         cwd=temporary, capture_output=True, text=True)
                    self.assertEqual(run.returncode, 0, run.stderr)

    def test_skill_tests_and_bytecode_stay_out_of_the_bundle(self):
        """Protect the bundle's version from a skill's own test files and a stray `__pycache__`.

        A skill directory is copied whole. Without a filter, a test run in claude/ changes what ships.
        """
        source = self.namespace["SOURCE"]
        with tempfile.TemporaryDirectory(prefix="codex skill tests ") as temporary:
            copied = Path(temporary) / "claude"
            shutil.copytree(source, copied)
            skill = copied / "skills" / "release"
            (skill / "test_release_info.py").write_text("raise SystemExit('a test file shipped')\n")
            (skill / "__pycache__").mkdir(exist_ok=True)
            (skill / "__pycache__" / "release.cpython-39.pyc").write_bytes(b"bytecode")
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, SOURCE=copied, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            shipped = {path.name for path in (output / "skills" / "release").iterdir()}
            self.assertIn("release-info.sh", shipped)
            self.assertNotIn("test_release_info.py", shipped)
            self.assertNotIn("__pycache__", shipped)

    def test_changed_or_duplicated_adaptation_preserves_previous_build(self):
        source = self.namespace["SOURCE"]
        original = (source / "commands" / "work-queue.md").read_text()
        for changed in (
            original.replace("Call ExitPlanMode. That approval is the only gate in the run.",
                             "Request approval through a different mechanism."),
            original + "\nCall ExitPlanMode. That approval is the only gate in the run.\n",
        ):
            with self.subTest(changed=changed[-80:]), tempfile.TemporaryDirectory() as temporary:
                copied = Path(temporary) / "claude"
                shutil.copytree(source, copied)
                (copied / "commands" / "work-queue.md").write_text(changed)
                output = Path(temporary) / "bundle"
                output.mkdir()
                marker = output / "previous"
                marker.write_text("keep this build")
                with patch.dict(self.namespace, SOURCE=copied, OUTPUT=output):
                    with patch("sys.argv", [str(BUILD)]), self.assertRaisesRegex(ValueError, "stale"):
                        self.builder["main"]()
                self.assertEqual(marker.read_text(), "keep this build")

    def test_a_claude_token_in_the_run_doc_preserves_previous_build(self):
        """The run doc ships untranslated. Catches it going unscanned, with a token only the shared list holds."""
        source = self.namespace["SOURCE"]
        with tempfile.TemporaryDirectory() as temporary:
            copied = Path(temporary) / "claude"
            shutil.copytree(source, copied)
            run_doc = copied / "project-management" / "runs.md"
            run_doc.write_text(run_doc.read_text() + "\nStay in plan mode.\n")
            output = Path(temporary) / "bundle"
            output.mkdir()
            marker = output / "previous"
            marker.write_text("keep this build")
            with patch.dict(self.namespace, SOURCE=copied, OUTPUT=output):
                with patch("sys.argv", [str(BUILD)]), self.assertRaisesRegex(ValueError, "runs.md: untranslated"):
                    self.builder["main"]()
            self.assertEqual(marker.read_text(), "keep this build")

    def test_intake_and_drafting_skills_ship_with_their_dependencies(self):
        """Catch a missing skill or bundled file. Live workflows still need a Codex session."""
        with tempfile.TemporaryDirectory(prefix="codex drafting ") as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            moved = output.rename(Path(temporary) / "relocated bundle")
            manifest = json.loads((moved / ".codex-plugin" / "plugin.json").read_text())
            for name in ("idea-intake", "new-proposal"):
                with self.subTest(skill=name):
                    skill = moved / manifest["skills"] / name / "SKILL.md"
                    self.assertTrue(skill.is_file(), f"{name} must be exported")
                    contents = skill.read_text()
                    self.assertIn(f"name: {name}\n", contents)
                    self.assertIsNone(self.builder["UNSUPPORTED"].search(contents))
                    self.assertFalse((skill.parent / "agents" / "openai.yaml").exists())
                    for relative in re.findall(r"(?:\./)?(?:\.\./)+[\w./-]+", contents):
                        target = (skill.parent / relative).resolve()
                        self.assertTrue(target.is_relative_to(moved.resolve()))
                        self.assertTrue(target.is_file(), relative)

    def test_shared_workflow_updates_survive_conversion(self):
        source = self.namespace["SOURCE"] / "commands" / "work-queue.md"
        text = source.read_text().replace("## 6. Finish", "Preserve this new shared rule.\n\n## 6. Finish")
        converted, _ = self.builder["convert_skill"](text, "work-queue", command=True)
        self.assertIn("Preserve this new shared rule.", converted)

    def test_work_queue_integration_names_no_claude_status_tool(self):
        """Catches a Claude-only status call surviving into the Codex work-queue, which has no row status."""
        source = self.namespace["SOURCE"] / "commands" / "work-queue.md"
        converted, _ = self.builder["convert_skill"](source.read_text(), "work-queue", command=True)
        self.assertNotIn("status tool for that row", converted)
        self.assertIsNone(re.search(r"\bstatus tool\b", converted))
        self.assertNotIn("work_queue_status", converted)

    def test_work_queue_creates_row_worktrees_outside_the_checkout(self):
        """Catches the worktree section landing after the command that uses `<worktrees>`, and a `<toplevel>`
        definition left behind with nothing to use it. Neither holds a token the build rejects."""
        source = self.namespace["SOURCE"] / "commands" / "work-queue.md"
        converted, _ = self.builder["convert_skill"](source.read_text(), "work-queue", command=True)
        self.assertLess(converted.index("## Worktrees"), converted.index("## 7. Parallel rows"))
        self.assertIn("<worktrees>/work-queue-<row slug>", converted)
        self.assertNotIn("<toplevel>", converted)

    def test_status_tool_wording_is_rejected_but_status_tools_is_not(self):
        """Catches a build that lets the Claude status tool through, or rejects Codex's own role text."""
        unsupported = self.builder["UNSUPPORTED"]
        self.assertIsNotNone(unsupported.search("call the status tool for that row"))
        self.assertIsNone(unsupported.search("exposed spawn, message, wait, and status tools"))

        for name in ("work_queue_status", "bug_sweep_status", "land_branch_status"):
            self.assertIsNotNone(unsupported.search(f"at the next `{name}` call"), name)

    def test_every_script_a_shipped_doc_names_is_in_the_bundle(self):
        """Catches a bundled doc telling a run to call a script the bundle leaves out."""
        with tempfile.TemporaryDirectory(prefix="codex scripts ") as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            shipped = {path.name for path in (output / "scripts").iterdir()}
            missing = {}
            for doc in output.rglob("*.md"):
                for name in re.findall(r"scripts/([a-z_]+\.py)\b", doc.read_text()):
                    if name not in shipped:
                        missing.setdefault(name, set()).add(doc.relative_to(output).as_posix())
            self.assertEqual({}, missing)

    def test_untranslated_dependency_is_rejected_in_workflows_and_roles(self):
        for role in self.builder["ROLES"]:
            source = self.namespace["SOURCE"] / "agents" / f"{role}.md"
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "untranslated"):
                self.builder["convert_role"](source.read_text() + "\nUse SendMessage.\n", role)
        source = self.namespace["SOURCE"] / "commands" / "work-queue.md"
        with self.assertRaisesRegex(ValueError, "untranslated"):
            self.builder["convert_skill"](source.read_text() + "\nUse the Skill tool.\n",
                                          "work-queue", command=True)

    def test_bundled_scripts_read_external_specs_and_dependencies(self):
        with tempfile.TemporaryDirectory(prefix="codex layouts ") as temporary:
            root = Path(temporary)
            output = root / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            moved = output.rename(root / "moved bundle")
            for layout, other_path in (
                ("monorepo", "apps/other/spec/proposals"),
                ("submodules", "modules/other/spec/proposals"),
                ("polyrepo", "other-checkout/docs/proposals"),
                ("hybrid", "apps/other/modules/library/docs/proposals"),
            ):
                with self.subTest(layout=layout):
                    workspace = root / layout
                    checkout = workspace / "code"
                    checkout.mkdir(parents=True)
                    specs = workspace / "external specs"
                    proposals = specs / "proposals"
                    proposals.mkdir(parents=True)
                    (checkout / "spec").symlink_to(specs, target_is_directory=True)
                    other = workspace / other_path
                    other.mkdir(parents=True)
                    for directory, prefix in ((proposals, "PROJ"), (other, "OTHER")):
                        (directory / f"{prefix}-001-feature.md").write_text(
                            f"# {prefix}-001: Feature\n\n**Status:** accepted\n\n"
                            "## Milestones\n\n### M1: Build\n\n**Status:** NOT STARTED\n\n"
                            "- The feature works.\n")
                        dependency = "OTHER-001 M1" if prefix == "PROJ" else "None"
                        (directory / "queue.md").write_text(
                            "# Queue\n\n| Milestones | Depends on | Note |\n|---|---|---|\n"
                            f"| {prefix}-001 M1 | {dependency} | |\n")
                    queue = proposals / "queue.md"
                    queue.write_text(queue.read_text() + "\n## Other proposals\n\n"
                                     + f"- OTHER: {os.path.relpath(other, proposals)}\n")
                    era = subprocess.run([
                        sys.executable, str(moved / "scripts" / "detect_era.py"),
                        "--specs-dir", str(checkout / "spec"),
                    ], cwd=checkout, capture_output=True, text=True, check=True)
                    self.assertEqual(json.loads(era.stdout)["era"], 3)
                    row = subprocess.run([
                        sys.executable, str(moved / "scripts" / "proposals.py"), "row", "PROJ-001",
                        "--proposals-dir", str(checkout / "spec" / "proposals"),
                    ], cwd=checkout, capture_output=True, text=True, check=True)
                    data = json.loads(row.stdout)
                    self.assertFalse(data["ready"])
                    self.assertEqual(data["dependencies"][0]["state"], "unmet")
                    self.assertEqual(data["dependencies"][0]["dependency"], "OTHER-001 M1")

    def test_version_covers_documentation_and_metadata_and_is_repeatable(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
                manifest = output / ".codex-plugin" / "plugin.json"
                self.assertFalse((output / "plugin.json").exists())
                original = json.loads(manifest.read_text())["version"]
                self.builder["version_plugin"]()
                self.assertEqual(json.loads(manifest.read_text())["version"], original)
                readme = output / "README.md"
                readme.write_text(readme.read_text() + "\nUpdated installation instructions.\n")
                self.builder["version_plugin"]()
                updated = json.loads(manifest.read_text())["version"]
                self.assertNotEqual(updated, original)
                metadata = json.loads(manifest.read_text())
                metadata["description"] = "Updated package description"
                manifest.write_text(json.dumps(metadata, indent=2) + "\n")
                self.builder["version_plugin"]()
                self.assertNotEqual(json.loads(manifest.read_text())["version"], updated)

    @unittest.skipUnless(shutil.which("codex"), "Codex CLI is required for runtime discovery")
    def test_installed_startup_hook_is_discovered_by_codex(self):
        with tempfile.TemporaryDirectory(prefix="codex runtime ") as temporary:
            output = Path(temporary) / "bundle"
            with patch.dict(self.namespace, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
                self.builder["main"]()
            home = Path(temporary) / "home"
            home.mkdir()
            env = dict(os.environ, CODEX_HOME=str(home))
            subprocess.run(["codex", "plugin", "marketplace", "add", str(output)],
                           env=env, capture_output=True, text=True, check=True, timeout=30)
            installation = subprocess.run([
                "codex", "plugin", "add", "coding-standards-portable@coding-standards-portable", "--json",
            ], env=env, capture_output=True, text=True, check=True, timeout=30)
            installed = Path(json.loads(installation.stdout)["installedPath"])
            verification = subprocess.run([
                sys.executable, str(installed / "scripts" / "verify_hooks.py"), "--json",
            ], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(verification.returncode, 1, verification.stdout + verification.stderr)
            hooks = json.loads(verification.stdout)
            self.assertEqual(len(hooks), 1, verification.stderr)
            self.assertTrue(hooks[0]["enabled"])
            self.assertEqual(hooks[0]["trustStatus"], "untrusted")
            self.assertIn("review and trust", verification.stderr)


if __name__ == "__main__":
    unittest.main()
