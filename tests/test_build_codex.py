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

from heading_citations import RUN_DOCS, citations, unresolved_citations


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
        """Catches a queue command, role, or script left out of the bundle."""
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
        """Protect the bug-sweep bundle: it names the critic role, holds no Claude token, and stays explicit.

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
            sweep = (moved / "skills" / "bug-sweep" / "SKILL.md").read_text()
            self.assertIn("references/agents/design-critic.md", sweep)
            policy = moved / "skills" / "bug-sweep" / "agents" / "openai.yaml"
            self.assertIn("allow_implicit_invocation: false", policy.read_text())

    def test_proposal_review_dependencies_survive_relocation_without_claude_tools(self):
        """Protect the portable review bundle's wording. This does not execute a model-driven review."""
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
        """Protect the portable land-branch bundle: its worktrees and scripts, and no Claude-only step survives.

        This cannot prove a live landing works under Codex. That needs a GitHub remote and a Codex
        session.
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
        """The run doc ships untranslated. Catches it going unscanned."""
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
        """Catch a missing skill, or one that turns explicit-only.

        Live workflows still need a Codex session.
        """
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
        self.assertNotIn("status payload", converted)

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

        for name in ("work_queue_status", "bug_sweep_status", "land_branch_status", "task_status"):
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
                for name in re.findall(r"scripts/([a-z0-9_]+\.py)\b", doc.read_text()):
                    if name not in shipped:
                        missing.setdefault(name, set()).add(doc.relative_to(output).as_posix())
            self.assertEqual({}, missing)

    def test_untranslated_dependency_is_rejected_in_workflows_and_roles(self):
        for role in self.builder["ROLES"]:
            source = self.namespace["SOURCE"] / "agents" / f"{role}.md"
            with self.subTest(role=role), self.assertRaisesRegex(ValueError, "untranslated"):
                self.builder["convert_role"](source.read_text() + "\nUse SendMessage.\n", role)
        source = self.namespace["SOURCE"] / "commands" / "work-queue.md"
        for added in ("Use the Skill tool.", "Stay in plan mode."):
            with self.subTest(added=added), self.assertRaisesRegex(ValueError, "untranslated"):
                self.builder["convert_skill"](source.read_text() + f"\n{added}\n", "work-queue", command=True)

    def test_a_claude_token_in_a_companion_doc_preserves_previous_build(self):
        """A companion doc ships beside SKILL.md.

        Catches it going unscanned, or scanned after the old build is gone.
        """
        source = self.namespace["SOURCE"]
        with tempfile.TemporaryDirectory() as temporary:
            copied = Path(temporary) / "claude"
            shutil.copytree(source, copied)
            companion = copied / "skills" / "session-report" / "html-reports.md"
            companion.write_text(companion.read_text() + "\nUse SendMessage.\n")
            output = Path(temporary) / "bundle"
            output.mkdir()
            marker = output / "previous"
            marker.write_text("keep this build")
            with patch.dict(self.namespace, SOURCE=copied, OUTPUT=output):
                with patch("sys.argv", [str(BUILD)]), self.assertRaisesRegex(
                        ValueError, "session-report/html-reports.md: untranslated"):
                    self.builder["main"]()
            self.assertEqual(marker.read_text(), "keep this build")

    def test_generic_replacements_still_match_the_run_commands(self):
        """The generic replacements do not fail on a miss.

        Catches a source edit that leaves one with nothing to match, so the Codex command silently
        keeps or loses that wording. It cannot judge the replacement text.
        """
        adapter = runpy.run_path(str(BUILD.parents[1] / "codex" / "scripts" / "translate.py"))
        source = self.namespace["SOURCE"] / "commands"
        for name, expected in (
            ("work-queue", ("Use Explore agents", "the built-in `Plan` agent", "`Plan` agent")),
            ("work-on", ("Use Explore agents", "AskUserQuestion")),
        ):
            keyed = adapter["apply_keyed"]((source / f"{name}.md").read_text(), name)
            for old in expected:
                with self.subTest(command=name, old=old):
                    # The shorter `Plan` form is also inside the longer one, which is replaced first.
                    text = keyed if old.startswith("the built-in") else keyed.replace("the built-in `Plan` agent", "")
                    self.assertIn(old, text)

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


class BuiltBundleTests(unittest.TestCase):
    """Checks that read one finished bundle, moved away from where it was built."""

    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory(prefix="codex built ")
        cls.addClassCleanup(temporary.cleanup)
        cls.temporary = Path(temporary.name)
        cls.builder = runpy.run_path(str(BUILD))
        output = cls.temporary / "bundle"
        with patch.dict(cls.builder["main"].__globals__, OUTPUT=output), patch("sys.argv", [str(BUILD)]):
            cls.builder["main"]()
        cls.bundle = output.rename(cls.temporary / "relocated bundle").resolve()

    def test_every_path_a_built_item_names_is_in_the_bundle(self):
        """The primary proof that a built item cites nothing the bundle lacks.

        It reads every skill, the docs beside it, every role, and the translated convergence doc. It does
        not check the other copied docs, which are not items.
        """
        documents = sorted((self.bundle / "skills").rglob("*.md")) + sorted((self.bundle / "references").rglob("*.md"))
        documents.append(self.bundle / "project-management" / "design-convergence.md")

        # A bare path starts at a directory of the source tree, so one the bundle does not ship is still seen.
        roots = "|".join(sorted(path.name for path in self.namespace_source().iterdir()
                                if path.is_dir() and not path.name.startswith(".")))
        bare = re.compile(rf"`((?:{roots})/[A-Za-z0-9_./-]*)")
        # A companion beside a skill is cited as `./name`. It needs an extension here, so the project's own
        # paths such as `./spec/reports` stay out. The lookbehind skips elided state paths such as
        # `.../land-branch/v2/`.
        relative = re.compile(r"(?<![.\w])(?:(?:\./)?(?:\.\./)+[\w./-]+|\./[\w./-]+\.(?:md|sh|py))")

        missing = []
        for document in documents:
            name = document.relative_to(self.bundle).as_posix()
            text = document.read_text()
            if "${CLAUDE_" in text:
                missing.append(f"{name}: an unbound Claude path variable")
            for found in relative.findall(text):
                target = (document.parent / found.rstrip(".")).resolve()
                if not (target.is_relative_to(self.bundle) and target.exists()):
                    missing.append(f"{name}: {found}")
            for found in bare.findall(text):
                # A skill names its own files from its directory, and everything else from the bundle's root.
                if not any((base / found.rstrip(".")).exists() for base in (self.bundle, document.parent)):
                    missing.append(f"{name}: {found}")
        self.assertGreater(len(documents), len(self.builder["SKILLS"]) + len(self.builder["COMMANDS"]))
        self.assertEqual(missing, [])

    def test_every_heading_the_run_commands_cite_is_in_the_bundle(self):
        """Catches a translation or a copy that leaves a built command citing a heading its file does not hold.

        The source checker reads the source layout, so this lays the two commands, the run doc, and
        the roles out that way first.
        """
        view = self.temporary / "view"
        shutil.copytree(self.bundle, view)
        shutil.copytree(view / "references" / "agents", view / "agents", dirs_exist_ok=True)
        (view / "commands").mkdir()
        for name in ("work-on", "work-queue"):
            text = (view / "skills" / name / "SKILL.md").read_text().replace("../../", "")
            (view / "commands" / f"{name}.md").write_text(text)

        for name in RUN_DOCS:
            with self.subTest(document=name):
                self.assertIn("project-management/plans.md", {target for _, target in citations(view, name)})
                self.assertEqual(list(unresolved_citations(view, name, RUN_DOCS)), [])

    def test_every_doc_the_built_run_doc_names_is_in_the_bundle(self):
        """The run doc is copied raw and names docs by their path from the bundle's root."""
        text = (self.bundle / "project-management" / "runs.md").read_text()
        named = set(re.findall(r"`((?:[a-z-]+/)+[A-Za-z0-9_.-]+\.md)`", text))
        self.assertIn("practices/check-scope.md", named)
        self.assertEqual(sorted(name for name in named if not (self.bundle / name).is_file()), [])

    def namespace_source(self):
        return self.builder["main"].__globals__["SOURCE"]


if __name__ == "__main__":
    unittest.main()
