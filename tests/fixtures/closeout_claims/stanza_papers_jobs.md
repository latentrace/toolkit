<!-- stanza-shard: 2026-01-01/JOB-SAMPLE.md -->

## Remote lane, JOB-SAMPLE (a synthetic close-out stanza for the claims reader; no canon touch)

This file is a test fixture. The job, the branch, the commits and the counts are invented. The
line numbers matter: the tests read the suite counts on lines 31 and 32, a gate word on line 33
and the captures on line 35.

**Lane:** a remote session on branch `claude/sample-branch`, `python3`.
**Instructions:** the maintainer, in session: "tidy the harbor demo's question bank".
Index: `docs/sample/JOB-SAMPLE.md`.

### Did

- **Read every premise** in the working tree as it stood ahead of writing a scope: the question
  bank, the vocabulary tables, the demo case and the two screens that read them.
- **Three briefs**, each with a guardrails block the parser reads, the rows it touches named ahead
  of any edit, and a stop-line. The index orders them and names the pair that shares a file.
- **Two corrections to the plan,** in the index's third section: the question bank holds ten rows,
  not eight, and one screen reads a column the plan had renamed.
- **The open-items list** gains the row for this job.
- **The demo case:** its walkthrough now points to the question bank by row id, and the invented
  names in it are unchanged.
- **Review:** a second reader went through the three briefs and the index, and asked for one
  change to the stop-line of the second brief. That change is in.
- **Housekeeping:** the working folder holds the two captures named below and nothing else. The
  scratch notes were folded into the index.
- **Links:** every relative link in the three briefs resolves in the working tree. One link in the
  index pointed at a renamed file and now points at the new name.
- **Prose:** the briefs are written in plain declarative sentences.
- **Gates.** Suite before, at `0000000`: `4358 passed, 16 skipped, 8 deselected`. Suite after, with this job's
  files: `4358 passed, 16 skipped, 8 deselected`, exit 0. `tools/prose_scan.py` on the three briefs: 0 hedges, 0
  dashes. Scope check against the index brief: GREEN, 15 paths. `git status --short data/` empty.

Captures: work/papers_jobs/suite_before.txt work/papers_jobs/suite_after.txt

### Decisions and limits

- Three proposals became three briefs, one for each write surface.
- No brief is launched. Each launches when the maintainer pastes its last section.

### Exact next actions

1. The maintainer decides which brief launches first.
2. The maintainer opens the pull request for this branch.

### Lesson

- **Expected:** three briefs written from the plan's own premises.
- **Actual:** reading the tree for each premise changed two of them.
- **Delta:** a job that briefs a plan reads each premise in the tree first, because a plan's
  citations can be partial on the day they are written.

<!-- /stanza-shard: 2026-01-01/JOB-SAMPLE.md -->
