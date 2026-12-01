import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import policy  # noqa: E402
import record_formats  # noqa: E402
import state  # noqa: E402

BRIEF_BODY = "Goal: outcome\nScope: read\nAuthority: limited\nAcceptance: check\nWithheld: none\nReturn: report\n"
HANDOFF_BODY = "State: s\nNext: n\nOpen: none\nNot checked: x\nWritten to: y\nCommands and output: o\n"
REV = "a" * 40


def sha(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        shutil.copytree(state.ROOT / "formats", self.root / "formats")
        shutil.copytree(state.ROOT / "policy", self.root / "policy")
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.write("evidence/raw.txt", "raw")

    def git(self, *args):
        return subprocess.check_output(["git", "-C", str(self.root), *args]).decode().strip()

    def write(self, path, content):
        file = self.root / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")
        return self.git("rev-parse", "HEAD")

    def record(self, path, data, body=""):
        self.write(path, "---\n" + json.dumps(data) + "\n---\n" + body)

    def claim(self, name="c", **overrides):
        d = dict(id="C-0001", status="supported", claim="Fixture claim", scope="fixture",
                 depends_on=[dict(path="source.txt", rev=sha(b"old"))],
                 support=[dict(path="evidence/raw.txt", rev=sha(b"raw"), rank=1)],
                 verified="comparison", not_verified="other inputs", dissent=[])
        d.update(overrides)
        self.record(f"docs/claims/{name}.md", d)

    def decision(self, id="D-0001", supersedes=None):
        self.record(f"docs/decisions/{id}.md", dict(id=id, status="accepted", decided_by="Human",
                    date="2026-01-01", supersedes=supersedes, premises=[]),
                    "Decision: choice\nContext: situation\nRationale: reason\nRejected: alternative\nRevisit when: change\n")

    def brief(self, id="W-0001", **overrides):
        d = dict(id=id, type="brief", status="open", updated="2026-01-01", title="Example")
        d.update(overrides)
        self.record(f"work/{id}.md", d, BRIEF_BODY)

    def handoff(self, id="W-0002", **overrides):
        d = dict(id=id, type="handoff", status="open", updated="2026-01-01", title="Example",
                 model="fixture-model", bootstrap_revision=REV)
        d.update(overrides)
        self.record(f"work/{id}.md", d, HANDOFF_BODY)

    def errors(self):
        return state.load(self.root)[3]

    # Pins and drift

    def test_hash_pin_change_and_missing(self):
        self.write("source.txt", "old")
        self.claim()
        records, suspect, retired, errors = state.load(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(suspect, {})
        self.write("source.txt", "new")
        records, suspect, retired, errors = state.load(self.root)
        self.assertEqual(suspect, {"C-0001": ["source.txt"]})
        self.assertIn("supported · suspect", state.render_index(records, suspect, retired))
        (self.root / "source.txt").unlink()
        self.assertEqual(state.load(self.root)[1], suspect)

    def test_support_pins_also_mark_claims_suspect(self):
        self.write("source.txt", "old")
        self.claim()
        self.assertEqual(state.load(self.root)[1], {})
        self.write("evidence/raw.txt", "changed")
        self.assertEqual(state.load(self.root)[1], {"C-0001": ["evidence/raw.txt"]})

    def test_git_pin_ignores_unrelated_commit(self):
        self.write("source.txt", "old")
        rev = self.commit()
        self.write("other.txt", "new")
        self.commit()
        self.claim(depends_on=[dict(path="source.txt", rev=rev)])
        self.assertEqual(state.load(self.root)[1], {})
        self.write("source.txt", "different")
        self.assertIn("C-0001", state.load(self.root)[1])

    def test_invalid_pin_and_missing_fields(self):
        self.claim(depends_on=[dict(path="../outside", rev=sha(b"x"))])
        self.assertTrue(self.errors())
        self.claim(depends_on=[])
        self.assertTrue(self.errors())
        self.claim(support=[])
        self.assertTrue(self.errors())
        self.claim(verified="")
        self.assertTrue(self.errors())

    # Claims: evidence rank, dissent

    def test_supported_claim_needs_rank_one_to_three_support(self):
        self.write("source.txt", "old")
        for rank in (4, 5):
            self.claim(support=[dict(path="evidence/raw.txt", rev=sha(b"raw"), rank=rank)])
            self.assertTrue(any("rank 1-3" in e for e in self.errors()), rank)
        for rank in (1, 2, 3):
            self.claim(support=[dict(path="evidence/raw.txt", rev=sha(b"raw"), rank=rank)])
            self.assertEqual(self.errors(), [], rank)
        self.claim(support=[dict(path="evidence/raw.txt", rev=sha(b"raw"), rank=6)])
        self.assertTrue(self.errors())
        # Proposals may carry weak or no support; they cannot become supported without it.
        self.claim(status="proposed", support=[dict(path="evidence/raw.txt", rev=sha(b"raw"), rank=5)])
        self.assertEqual(self.errors(), [])
        self.claim(status="proposed", support=[])
        self.assertEqual(self.errors(), [])

    def challenged_base(self):
        self.write("source.txt", "old")
        self.claim("a", id="C-0001", status="challenged", dissent=["C-0002"])
        self.claim("b", id="C-0002", status="proposed", support=[], depends_on=[])
        return self.commit()

    def test_dissent_cannot_be_dropped_even_when_status_transition_is_allowed(self):
        base = self.challenged_base()
        # challenged -> supported is an allowed status transition; losing the dissent link is not.
        self.claim("a", id="C-0001", status="supported", dissent=[])
        self.commit()
        errors = state.check_changes(self.root, base)
        self.assertTrue(any("dissent entries may only be added" in e for e in errors), errors)
        self.assertFalse(any("lifecycle transition" in e for e in errors), errors)

    def test_dissent_may_grow(self):
        base = self.challenged_base()
        self.claim("a", id="C-0001", status="challenged", dissent=["C-0002", "C-0003"])
        self.claim("c", id="C-0003", status="proposed", support=[], depends_on=[])
        self.commit()
        self.assertEqual(state.check_changes(self.root, base), [])

    def test_lifecycle_policy_rejects_retired_claim_revival(self):
        self.claim(status="superseded", successor="C-0002")
        base = self.commit()
        self.claim()
        self.commit()
        self.assertTrue(any("forbidden lifecycle transition" in e for e in state.check_changes(self.root, base)))

    def test_missing_links_rejected(self):
        self.claim(dissent=["C-9999"])
        self.assertTrue(self.errors())

    # Decisions

    def test_decision_supersession_without_edit(self):
        self.decision()
        self.decision("D-0002", "D-0001")
        records, suspect, retired, errors = state.load(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(retired, {"D-0001"})
        index = state.render_index(records, suspect, retired)
        self.assertNotIn("D-0001", index)
        self.assertIn("D-0002", index)

    def test_history_rejects_edits_even_if_reverted(self):
        self.decision()
        self.write("evidence/raw.txt", "original")
        self.write("source.txt", "old")
        self.claim()
        base = self.commit()
        decision = self.root / "docs/decisions/D-0001.md"
        original = decision.read_text()
        decision.write_text(original + "edited")
        self.write("evidence/raw.txt", "modified")
        (self.root / "docs/claims/c.md").unlink()
        self.commit()
        decision.write_text(original)
        self.write("evidence/raw.txt", "original")
        self.claim()
        self.commit()
        errors = state.check_changes(self.root, base)
        self.assertTrue(any("immutable" in x for x in errors))
        self.assertTrue(any("append-only" in x for x in errors))
        self.assertTrue(any("deletion" in x for x in errors))

    def test_change_budget_per_commit(self):
        base = self.commit()
        path = self.root / "policy/budgets.json"
        budgets = json.loads(path.read_text())
        budgets["max_commit_files"] = 2
        path.write_text(json.dumps(budgets))
        for name in "abc":
            self.write(f"{name}.txt", name)
        self.commit()
        self.assertTrue(any("change budget exceeded" in e for e in state.check_changes(self.root, base)))

    # Reports

    def test_reconciliation_generates_work_item(self):
        self.write("source.txt", "changed")
        self.claim()
        records, suspect, retired, errors = state.load(self.root)
        out = self.root / "report"
        state.reconcile(self.root, records, suspect, retired, errors,
                        state.render_index(records, suspect, retired), out)
        self.assertIn("Re-establish C-0001", (out / "drift-C-0001.md").read_text())

    def test_malformed_suspect_claim_does_not_break_report(self):
        self.claim(status="superseded")
        records, suspect, retired, errors = state.load(self.root)
        self.assertTrue(errors)
        self.assertEqual(suspect, {})
        state.reconcile(self.root, records, suspect, retired, errors,
                        state.render_index(records, suspect, retired))

    # Format engine

    def test_placeholder_is_a_whole_value_not_a_leading_character(self):
        for placeholder in ("<hint>", "  <one sentence>  ", "<>"):
            self.assertFalse(record_formats.text(placeholder), placeholder)
        for real in ("<5 ms p99 latency under load X", "x < y > z", "<a> and <b>", "plain"):
            self.assertTrue(record_formats.text(real), real)
        self.assertFalse(record_formats.text(""))
        self.write("source.txt", "old")
        self.claim(claim="<5 ms p99 latency under load X.")
        self.assertEqual(self.errors(), [])
        self.claim(claim="<one sentence>")
        self.assertTrue(self.errors())

    def test_schema_edit_changes_validation_without_python_edit(self):
        self.write("source.txt", "old")
        self.claim()
        self.assertEqual(self.errors(), [])
        path = self.root / "formats/claim.json"
        definition = json.loads(path.read_text())
        definition["fields"]["confidence"] = {"type": "string", "enum": ["high", "low"], "example": "high"}
        path.write_text(json.dumps(definition))
        self.assertTrue(any("confidence" in e for e in self.errors()))
        self.claim(confidence="high")
        self.assertEqual(self.errors(), [])
        definitions = record_formats.load_definitions(self.root)
        self.assertEqual(record_formats.templates(self.root, definitions, write=True), [])
        self.assertIn('"confidence":"high"', (self.root / "templates/claim.md").read_text())
        self.assertEqual(record_formats.templates(self.root, definitions), [])
        self.write("templates/claim.md", "manual edit")
        self.assertTrue(record_formats.templates(self.root, definitions))

    def test_unknown_metadata_and_duplicate_json_rejected(self):
        self.claim(unexpected=True)
        self.assertTrue(any("unknown keys" in e for e in self.errors()))
        self.write("docs/claims/c.md", '---\n{"id":"C-0001","id":"C-0002"}\n---\n')
        self.assertTrue(any("duplicate JSON key" in e for e in self.errors()))

    def test_brief_sections(self):
        self.brief()
        self.assertEqual(self.errors(), [])
        self.record("work/W-0001.md", dict(id="W-0001", type="brief", status="open", updated="2026-01-01", title="Example"),
                    BRIEF_BODY.replace("Scope: read\n", ""))
        self.assertTrue(any("Scope" in e for e in self.errors()))
        self.record("work/W-0001.md", dict(id="W-0001", type="brief", status="open", updated="2026-01-01", title="Example"),
                    BRIEF_BODY.replace("Scope: read\n", "~~~\nScope: read\n~~~\n"))
        self.assertTrue(any("Scope" in e for e in self.errors()))
        self.brief(type="unknown")
        self.assertTrue(any("matching format" in e for e in self.errors()))

    def test_handoff_revision_model_and_brief_link(self):
        self.brief("W-0001")
        self.handoff("W-0002", brief="W-0001")
        self.assertEqual(self.errors(), [])
        self.handoff("W-0002", bootstrap_revision="Initial pilot branch")
        self.assertTrue(any("bootstrap_revision" in e for e in self.errors()))
        self.handoff("W-0002", model="<model identifier>")
        self.assertTrue(any("model" in e for e in self.errors()))
        self.handoff("W-0002", brief="W-0009")
        self.assertTrue(any("invalid brief link" in e for e in self.errors()))
        self.handoff("W-0003")
        self.handoff("W-0002", brief="W-0003")
        self.assertTrue(any("invalid brief link" in e for e in self.errors()))

    def test_evidence_format_and_raw_assets(self):
        d = dict(id="E-0001", title="Measurement")
        body = "# Measurement\nDate and conditions: today\nMethod: sample\nRaw output: 1\nLimits: one sample\n"
        self.record("evidence/observation.md", d, body)
        self.assertEqual(self.errors(), [])
        self.record("evidence/observation.md", d, body.replace("Limits: one sample", "Limits: <fill>"))
        self.assertTrue(any("Limits" in e for e in self.errors()))

    def test_new_format_is_discovered(self):
        definition = dict(directory="notes", kind="note",
                          fields={"id": {"type": "string", "example": "N-0000", "pattern": r"N-\d{4,}"},
                                  "title": {"type": "string", "example": "<title>"}},
                          title_field="title", sections=[{"label": "Summary", "hint": "observation"}])
        self.write("formats/note.json", json.dumps(definition))
        self.record("notes/a.md", dict(id="N-0001", title="Note"), "Summary: observation")
        records, _, _, errors = state.load(self.root)
        self.assertEqual(errors, [])
        self.assertEqual(records["N-0001"]["record_format"], "note")
        self.record("notes/a.md", dict(id="N-0001", title="Note"), "")
        self.assertTrue(self.errors())

    def test_invalid_format_fails_closed(self):
        path = self.root / "formats/claim.json"
        definition = json.loads(path.read_text())
        definition["fields"]["status"]["typo"] = True
        path.write_text(json.dumps(definition))
        self.assertTrue(any("unknown keys" in e for e in self.errors()))

    def test_tooling_directory_cannot_hold_records(self):
        definition = dict(directory="tools/notes", kind="note",
                          fields={"id": {"type": "string", "example": "N-0000"}},
                          title_field="id", sections=[])
        self.write("formats/note.json", json.dumps(definition))
        self.assertTrue(any("invalid record directory" in e for e in self.errors()))

    # Generated files and policy

    def test_committed_templates_match(self):
        self.assertEqual(record_formats.templates(state.ROOT, record_formats.load_definitions(state.ROOT)), [])

    def test_policy_path_matching(self):
        self.assertTrue(policy.matches("src/cache/nested/file.py", ["src/cache/**"]))
        self.assertFalse(policy.matches("src/cache-extra/file.py", ["src/cache/**"]))
        self.assertFalse(policy.matches("src/other.py", ["src/cache/**"]))
        for bad in ("../x", "/x", "a/*", "a/**/b", "a/../b"):
            with self.assertRaises(ValueError):
                policy.pattern(bad)

    def test_generated_codeowners(self):
        configuration = policy.load(self.root)
        self.assertEqual(policy.owners_check(self.root, configuration["authority"], write=True), [])
        self.assertEqual(policy.owners_check(self.root, configuration["authority"]), [])
        self.write(".github/CODEOWNERS", "manual edit")
        self.assertTrue(policy.owners_check(self.root, configuration["authority"]))
        self.assertEqual(policy.owners_check(state.ROOT, policy.load(state.ROOT)["authority"]), [])

    def test_generated_files_are_not_gated_but_tooling_is(self):
        gated = policy.load(state.ROOT)["authority"]["gated_paths"]
        for path in ("docs/INDEX.md", "templates/claim.md", "src/app.py", "tests/test_app.py", "scripts/build.sh"):
            self.assertFalse(policy.matches(path, gated), path)
        for path in ("AGENTS.md", "tools/state/state.py", "formats/claim.json", "policy/authority.json",
                     "docs/claims/c.md", ".github/workflows/state.yml"):
            self.assertTrue(policy.matches(path, gated), path)


if __name__ == "__main__":
    unittest.main()
