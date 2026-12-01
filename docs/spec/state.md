---
{"id":"S-0001","status":"active","title":"Durable state and mechanical controls"}
---
# Durable state and mechanical controls

Purpose: Make project state recoverable and mechanically checkable.
Requirements and interfaces: The contracts and commands below apply to all project records and changes.
Acceptance: Run the state checks and regression suite; verify the owner setup separately.

This is the initial pilot contract, not a validated process. Adopt a mechanism only when a measured failure shows the need.

| Home | Rule |
| --- | --- |
| AGENTS.md | Bootstrap; owner approval |
| docs/INDEX.md | Generated navigation; verified by CI, not gated |
| docs/spec/ | Contracts; owner approval |
| docs/decisions/ | Binding decisions; immutable once accepted; supersede by a new accepted record |
| docs/claims/ | Findings and challenges with pinned, ranked support; owner approval |
| evidence/ | Append-only raw observations; record method, conditions, producing script and hash for external artifacts |
| work/ | Briefs and handoffs; stale and blocked items reported |
| formats/, policy/, tools/state/ | The state engine and its rules; owner approval |
| templates/ | Generated from formats/; verified by CI, not gated |

The project's own source and tests are outside this table and get ordinary review. The state tooling lives in tools/state/ so that gating it never gates a project's scripts or tests.

## Record format

The authoritative structural rules are the machine-readable documents in [formats/](../../formats/), described in [formats/README.md](../../formats/README.md). Record templates in templates/ are generated, never hand-edited. All Markdown records in a format directory must match exactly one format. Briefs and handoffs share work/ with distinct type selectors; a handoff may name its brief. IDs are globally unique. Accepted decisions never change bytes; a successor links its predecessor via supersedes, and the index derives effective superseded status from that link. Each fact has one home: a decision's premises are metadata only, and a handoff's model and bootstrap commit are metadata only.

## Pins, support and evidence rank

Pin a repository file by content with `sha256:<hex>` (compute with `sha256sum path`) or by Git commit ID (40 or 64 hex characters). Git pins compare the file bytes at that commit to the current working-tree bytes, not the whole commit identity. A missing current file is suspect; an unreadable historical pin is a validation error. Pins must name regular repository-relative files. Do not pin the generated index. Search for unknown dependencies; pins do not prove completeness. Suspect is a derived flag, not a truth judgement.

A claim pins both its dependencies (`depends_on`) and its support (`support`). Each support entry carries a rank. A claim may become supported only with at least one support entry of rank 1 to 3.

| Rank | Evidence |
| --- | --- |
| 1 | Observation of the real system |
| 2 | Mechanical check with an oracle independent of the code under test |
| 3 | Judgement of the accountable human owner |
| 4 | Independent model review given the facts but not the candidate's reasoning |
| 5 | Same-lineage model agreement; counts as no independent support |

## Checks and reports

[policy/](../../policy/) defines authority, budgets and lifecycle rules, including the bootstrap and index word budgets, the stale-work window and the per-commit change budget. Regenerate CODEOWNERS with `policy --write`. Check fails on invalid format definitions, nonconforming records, stale or orphan templates, invalid links, an outdated CODEOWNERS or index, or a bootstrap (AGENTS.md plus index) over budget.

The committed index marks suspect claims. A change to a pinned file therefore fails check until the index is regenerated, and the pull request that makes that change shows which claims became suspect. The index is not gated, so the author regenerates it without owner involvement; re-pinning a claim is a claim change and needs owner approval. A reconciliation report lists suspect claims, decisions with suspect or non-supported premises, blocked or stale work, open challenges and index divergence. CI publishes it with a Markdown work item per suspect claim as an artifact; a human or session can promote one to work/ without granting CI write credentials. Review the report at a cadence based on the change rate.

For pull requests, `check --base` compares against the merge base and inspects each new commit, including changes later reverted: accepted decision bytes cannot change, claim and decision records cannot be deleted, existing evidence cannot change or disappear, claim status follows the allowed transitions, a claim's dissent list can only grow, and no commit may exceed the change budget. Split changes rather than bypassing the budget. CODEOWNERS routes all of docs/claims/ to the owner because path ownership cannot tell semantic edits apart. CI runs the checker from the pull request's own checkout, so it is not a sandbox for untrusted agents: a change to tools/state/, formats/ or policy/ is reviewed by the owner, not trusted to the checker it modifies.

## Session protocol and evidence

Use the brief and handoff templates. Record the actual commands, output, known omissions, and the model and bootstrap commit in handoff metadata, not merely a test-pass assertion. Keep raw evidence with its producing script and conditions, or a hash-pinned external pointer. Evidence strength follows the rank table above. Distinguish conformance from fitness. Fresh contexts are not a guarantee of independent reasoning. A challenge is not retired solely because of age; record its resolution and obtain owner approval.

## Owner setup

Before relying on this repository's authority model, the accountable human must:

1. Set the owner in policy/authority.json to a real human or team with write access, add the project's public interface, schema, deployment and permission paths to gated_paths, and run `policy --write`. The seed uses @schilds; downstream templates must replace it.
2. Import [policy/github-ruleset.json](../../policy/github-ruleset.json) in Settings, Rules, Rulesets. It protects the default branch: a pull request with one approval, code-owner review, stale approvals dismissed on new commits, approval required for the last push, squash merge only, the `state` check required on an up-to-date branch, and no deletion or force push. The check name is the job name in .github/workflows/state.yml.
3. Resolve the single-owner approval problem. GitHub does not let an author approve their own pull request. Give agents a separate non-admin identity so the owner can approve their pull requests. The imported ruleset also lets repository admins bypass it for pull requests only, so the owner can merge their own; a bypass skips every requirement in the ruleset, so no agent credential may hold admin.
4. In Settings, Actions, General: require approval for workflows from all outside collaborators, set workflow permissions to read-only, and leave "Allow GitHub Actions to create and approve pull requests" off, since a workflow could otherwise supply the approval.
5. Grant workers least privilege and no unrelated credentials; arrange separate approval for external services, secrets and deployment.
6. Verify, then keep the output as evidence. Read the live ruleset with `gh api repos/OWNER/REPO/rulesets` and compare it with the imported file. Then confirm each gate with a deliberate, unmerged pull request: a failing test is blocked; a change to AGENTS.md without code-owner review is blocked; a direct push to the default branch is rejected; a push after approval dismisses the approval.
7. Run the cold-start suite before adopting the pilot and after changes to bootstrap, index conventions or model.

CODEOWNERS and the ruleset file do not enforce anything by themselves, and CI cannot check that the live settings match the file. Until step 6 passes, the pilot is **not an enforced authority boundary**. Rulesets on private repositories need a paid GitHub plan; do not make a repository public merely to enable them without an explicit owner decision.

Track cold-start pass rate, suspect claim counts and time to clear, merge blocks by gate, reverted or reopened work and human review time per merge. Store actual measurements in evidence/ and reconsider mechanisms based on outcomes. No orchestrator, separate store, inferred dependency graph, privileged pull_request_target workflow or pre-approved-brief gate is included; add one only against a measured failure.
