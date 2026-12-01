# template

A minimal repository template for long-term AI-assisted projects. The repository, not the conversation, is the durable state.

Start with [AGENTS.md](AGENTS.md) and [the generated index](docs/INDEX.md). The [state contract](docs/spec/state.md) defines the checks and the owner setup; [formats/](formats/) holds the authoritative record formats and [policy/](policy/) holds authority, budgets and lifecycle rules. Copy the templates in [templates/](templates/) only for real work; do not seed fictional claims or decisions.

## Commands

Requires Python 3.11+ and Git; no third-party dependencies. Run from the repository root.

```sh
python3 tools/state/state.py policy --write      # regenerate .github/CODEOWNERS from policy/authority.json
python3 tools/state/state.py templates --write   # regenerate templates/ from formats/
python3 tools/state/state.py index --write       # regenerate docs/INDEX.md
python3 tools/state/state.py check               # validate records and generated files
python3 tools/state/state.py check --base <rev>  # also check history since <rev>
python3 tools/state/state.py reconcile           # suspect claims, stale work, open challenges
python3 -m unittest discover -s tools/state/tests -v
```

Regenerate the first three after changing formats, policy, records or any file a claim pins, then run the checks. CI runs the same commands.

## Before relying on the gates

Merge gates do nothing until the owner has applied and verified them: see [owner setup](docs/spec/state.md#owner-setup). The [cold-start protocol](docs/spec/cold-start.md) is a manual evaluation, not a claim that the architecture has been validated.
