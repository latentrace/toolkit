# Over-prompting: what to cut, what to keep, and how to measure it

Lessons from building and evaluating AI-assisted research systems across successive model generations. The emphasis is on measurable improvements in reliability, instruction design and human oversight.

## The one-sentence version

Cut unnecessary instructions about how to work, keep facts and checks, and never remove a rule on the strength of an argument when you can remove it on the strength of a measurement.

## 1. Three kinds of text age differently

Instructions in prompts, project files and skills generally fall into three categories:

1. **Method.** Instructions about how to think, how hard to try and what to double-check. As models improve, scaffolding written for earlier generations can become redundant or counterproductive.
2. **Facts.** Relevant files, records, identifiers, definitions and dates. These change with the underlying information, not with the model's capabilities.
3. **Checks.** Tests, expected outcomes, known answers and acceptance criteria. These provide measurable evidence of performance rather than relying on instructions alone.

Most arguments about prompt length confuse these categories. Less prompting does not necessarily mean fewer words. It means removing unnecessary behavioral instructions while preserving the information and verification mechanisms needed to complete the task.

## 2. Recognizing over-prompting

Over-prompting often manifests through register rather than length:

- Rules burdened with historical explanations.
- Excessive capitalization and pressure language.
- Repeated prohibitions expressing the same underlying requirement.
- Instructions that compensate for behaviors newer models already handle.
- Writing instructions that inadvertently demonstrate the very style they prohibit.

A model can absorb the register of its instruction files as well as their explicit requirements.

Instruction sets also accumulate complexity over time. Each new failure can generate another rule, exception or explanatory paragraph. Without periodic review, the resulting instructions become an account of past problems rather than a clear specification of present expectations.

Preserve the lesson, not the incident history.

## 3. Writing instructions that hold up

1. State each rule clearly, in the present tense, with its consequence where useful.
2. Remove historical explanations unless they establish a relevant fact or constraint.
3. Preserve mandatory language where a requirement is genuinely mandatory. Simplifying a sentence must not weaken its meaning.
4. Convert repetitive prohibitions into procedural checklists.
5. Remove instructions that merely restate reliable model defaults.
6. Write skill descriptions around their intended scope rather than relying on capitalization or urgency.

Distinguish model self-checks from independent verification. Asking a model to increase its confidence is different from requiring a test, an expected result or another observable acceptance criterion.

## 4. Measure before removing or adding instructions

Changes to agent instructions should be evaluated against observable behavior, not stylistic preference alone.

A practical evaluation process:

1. Establish a baseline using representative scenarios, fixed inputs and explicit assertions.
2. Evaluate the proposed revision against the same scenarios under comparable conditions.
3. Repeat evaluations to account for model variability.
4. Require improvement on the targeted problem without unacceptable regressions elsewhere.
5. Record both accepted and rejected changes in a versioned evaluation ledger.

Rejected changes are valuable engineering knowledge. Recording them prevents future iterations from repeatedly rediscovering the same failure.

### Absence of failure is not proof of redundancy

A rule whose associated failure has stopped recurring may still be necessary. The triggering situation may simply have become less common.

Test the rule's removal against a scenario specifically designed to exercise its purpose.

Recurrence measures how often a situation arises, not whether the model still needs the rule.

### Evaluate behavior, not phrasing

A scorer that searches for particular words can miss semantically equivalent failures.

Assertions should test whether the required behavior occurred, rather than whether the response used an expected phrase.

### Validate the evaluation itself

- Demonstrate that each check can detect a known failure before relying on it.
- Include known-answer examples in large-scale automated reviews.
- Account for variability across repeated model runs.
- Investigate ambiguous regressions rather than treating every isolated failure as conclusive.

An evaluation mechanism is itself software that requires testing.

## 5. Structure beats instruction

When information belongs in a model's output, giving it a defined place in the output structure can be more effective than adding another instruction requesting it.

For example, an evidence review might include a dedicated field:

**Reproducibility:** Could an independent reader verify this finding using the supplied evidence?

A structured field makes the requirement explicit and easier to evaluate.

However, introducing a new field can affect other parts of the response. Evaluate changes against the entire output, including completeness, consistency and formatting.

The placement of a requirement within an output structure is part of its design.

## 6. Move enforceable rules into code

Where a requirement can be independently enforced or verified, prefer that mechanism over repeated natural-language instructions.

Useful mechanisms include:

- Automated tests.
- Schema validation.
- Permission controls.
- Execution safeguards.
- Explicit acceptance criteria.
- Deterministic verification of expected changes.

Instructions can explain the purpose of these controls without duplicating their implementation.

Requirements that cannot be independently enforced still need clear instructions and appropriate human oversight.

Verify that controls operate in each supported environment. A natural-language instruction is not a substitute for an independently enforced security boundary.

## 7. Reevaluate instructions when models change

A model upgrade is an opportunity to review accumulated instructions, not an automatic justification for removing them.

Begin with behavior, permissions and required outcomes rather than stylistic changes.

- Reestablish evaluation baselines.
- Test previously necessary compensating instructions.
- Collect representative evidence before declaring a rule obsolete.
- Remove unnecessary scaffolding without weakening substantive boundaries.
- Record prompt size alongside outcome quality, correction frequency and other relevant measures.

The objective is better performance with fewer unnecessary constraints, not prompt compression for its own sake.

## 8. Where this advice does not apply

Not every task has an objective completion condition.

Investigative research, editorial judgment and consequential decisions often require human interpretation. Automated verification can support those decisions but cannot replace accountability for them.

Likewise:

- Style matters when wording conveys the strength or uncertainty of a claim.
- Necessary context should not be removed simply to shorten a prompt.
- Autonomous execution should remain bounded by defined scope, permissions and acceptance criteria.
- Untrusted external content must remain separate from instructions.
- Irreversible or consequential actions require appropriate authorization.

Reducing over-prompting must never become an excuse for weakening security, evidentiary standards or human control.

## 9. The short checklist

- Cut unnecessary method instructions; retain facts and checks.
- State rules clearly and preserve mandatory requirements.
- Replace repetitive prohibitions with procedures.
- Evaluate instruction changes against representative scenarios.
- Test verification mechanisms against known failures.
- Account for variability across model runs.
- Prefer structured outputs over repeated requests.
- Move enforceable requirements into deterministic controls.
- Reevaluate instructions after model upgrades.
- Preserve human accountability for consequential decisions.

**The goal is not shorter prompts. It is more reliable systems, with every instruction earning its place.**
