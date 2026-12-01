# Gated policy

The three JSON files are interpreted by tools/state/policy.py. All require accountable owner review.

- authority.json: the owner and the gated paths, as exact paths or directory/** patterns; all other glob syntax is rejected and a directory pattern matches descendants, not similar prefixes. CODEOWNERS is generated from this file (`policy --write`). Generated files (docs/INDEX.md, templates/) are verified by CI and deliberately not gated, and the state tooling is gated under tools/state/ so that a project's own scripts and tests are not.
- budgets.json: bootstrap and index word budgets, the stale-work window in days, and per-commit file and line budgets.
- lifecycle.json: append-only paths, no-delete paths, conditional immutable records, allowed field transitions, and grow-only list fields (a claim's dissent may gain entries but never lose them).

github-ruleset.json is not interpreted by any tool. It is the file to import in GitHub's ruleset settings, kept here so the intended enforcement is reviewable. CI cannot confirm that the live settings match it; see the owner setup in the state contract. Its pull-request parameters, apart from the review count, merge method and last-push approval, were copied from the owner's earlier live ruleset rather than chosen.

Deliberately not included: a privileged pull_request_target workflow and pre-approved briefs. A brief is an ordinary record, and scope is enforced by path ownership alone. Add either only against a measured failure, and treat a privileged workflow as the riskiest addition possible to a repository whose purpose is authority.
