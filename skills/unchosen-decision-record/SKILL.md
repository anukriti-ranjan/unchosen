---
name: unchosen-decision-record
description: Record, review or revise an engineering decision in a repository or existing tracker with Unchosen. Use for trade-offs, ADRs and choices a successor needs to preserve. Works with Markdown alone. Use the unchosen skill for live issue coordination.
---

# Unchosen decision records

Use this skill on its own to capture the choice, the alternatives and the reason in a form the next developer can read. For live review, task ownership and handoffs, use the `unchosen` skill in the [Unchosen plugin](https://github.com/anukriti-ranjan/unchosen).

**Would a successor risk changing behavior, breaking a constraint or repeating an investigation without this information?** If yes, capture the choice when it arises. Routine edits usually need no record.

## Find the right place

Use the project's existing decision directory, template and naming convention. Check earlier records for the same concern. If there is no convention, use one Markdown file per decision in `docs/decisions/` with a descriptive filename such as `preview-repeated-rows.md`. Check whether the path is ignored by Git and tell the developer if the record would be excluded.

If the developer names an existing ticket, include its key or link. When asked to write to a tracker, use its configured integration and the requested ticket. If unavailable, provide the Markdown for the developer to paste. A local file needs no server, account or credentials. For a request to inspect or summarize, read the existing records and code without writing.

## Make the choice useful

- Lead with what the next developer must preserve. State the constraint that drove the choice and the consequence of changing it.
- Include only options actually reported. For a rejected option give the concrete reason. Keep an open option distinct from a rejection. If only one option was reported, say so.
- Name the reporting actor and date. Distinguish a human instruction, delegated choice or agent assumption from a separate human approval. Leave unknowns explicit.
- Link evidence to the claim it supports. Cite the actual test, commit or artifact and report only observed results. Avoid private reasoning and secrets.
- For later observations, append a dated note with its author. Label alternatives added after the fact **Retrospective**. Preserve the original account. For a changed decision, link the new record to its predecessor and explain what changed.

## Example for a project without a template

Use this as a starting point. Replace example facts with verified details and omit irrelevant fields.

```markdown
# Preserve row order in inventory previews

2026-12-29 · Hermes · Agent choice within the task brief

**Decision** Track pending changes in memory so each row sees the effect of
earlier rows in the same file. Preview must match import without writing.

**Alternatives** No other options reported at decision time.

**Evidence** test_inventory.py checks repeated items and unchanged database bytes.

**Follow-up** Preserve file order when optimizing the importer.
```

If a later review raises another option, append it separately. For example, “2026-12-30 · Reviewer · Retrospective alternative. Running the importer on a snapshot would reuse its rules but require a database copy.” Keep the original choice and timing intact.

## Review or hand off

Check the recorded constraint against the code and tests. Tell the developer where the record lives, what to preserve and what remains uncertain. When the code conflicts with a record, point to both and ask whether the policy changed before rewriting the history.
