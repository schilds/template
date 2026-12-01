# Record format documents

Each *.json file is an authoritative record-format definition, interpreted at runtime by tools/state/record_formats.py. This is a deliberately small repository-specific declarative dialect, not JSON Schema. No external library is needed. Change these files rather than editing generated templates or adding record-specific field checks to Python. Changes require owner review.

## Definition language

- directory: repository-relative directory, recursively discovers Markdown files. Directories cannot overlap and cannot be formats/, templates/ or tools/. Non-Markdown files are not records.
- kind: semantic role (spec, decision, claim, work, evidence, or a new role). Existing semantic checks and index and report behaviour depend on their known roles; new structural-only roles do not automatically acquire those behaviours.
- selector: optional metadata equality predicates for choosing a format when several share a directory. Selectors must be mutually exclusive.
- fields: map of metadata names to field definitions. All are required unless required is false. Unknown fields and duplicate JSON keys fail validation. Every record has a required string id; IDs are globally unique.
- Field type: string (nonblank, and not a bare placeholder such as `<hint>`), array (items field definition), object (nested fields), integer, boolean. Optional constraints: enum, pattern (full regex match), format (date), single_line, min_items, nullable. Each required top-level field needs an example used for generation, which may deliberately be an invalid placeholder.
- sections: array of label/hint objects. Each section must have exactly one non-placeholder value on a line beginning with Label: outside fenced code blocks. Additional prose is allowed. Put long content below a meaningful summary or pointer on the labeled line.
- title_field or title_section: exactly one title source; title must be a single line. heading: optional requirement for a level-one Markdown heading.
- rules: conditional constraints with when (metadata equality), require (field names) and/or min_items (field-to-minimum map). Conditions apply only when all named values match.

A new structural record type can be introduced by adding a definition with a new directory or a non-overlapping selector. Unknown definition keys are errors. This dialect does not execute arbitrary code. Existing semantic roles still require their operational fields (claim pins and ranked support, decision premises and supersession, work dates and handoff links); changes to those semantics may require changes to the state engine.

## Regeneration and validation

Commands are listed once, in the repository README. Templates are deterministic output; check rejects missing, edited or orphan Markdown templates. Markdown evidence records are wrappers for observations; use non-Markdown files for raw payloads and point to them from the wrapper. Structural validation does not prove that the contents are true, that approvals are authentic or that a dependency list is complete.
