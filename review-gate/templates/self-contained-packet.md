# <ARTIFACT NAME> — external review packet

<!--
  SELF-CONTAINED-PACKET skeleton for a review brief fed to run-review.sh on stdin.
  Replace every <ANGLE-BRACKET PLACEHOLDER>. The reviewer shares NONE of your
  memory, context, or config, so this packet must stand entirely on its own:
  everything needed to judge the work is quoted here.

  LINT — NEUTRAL FRAMING (this is load-bearing; see METHODOLOGY.md §Neutral framing):
  Frame every integrity / robustness / correctness check as a CORRECTNESS or
  statistical review. Do NOT use security-offense wording — "attack", "exploit",
  "tamper", "red-team", "adversary". Some reviewer vendors' content filters treat
  such briefs as cyber-offense requests and return a 0-byte output plus a flagged
  error. Instead describe the failure mode neutrally, e.g.:
    "malformed / incomplete / out-of-spec input resolves invalid
     (refused / disabled), NOT crash / undefined behaviour."
-->

<!-- 1. Paste the REVIEWER-FRAMING block (templates/reviewer-framing.md) here. -->

This packet is **self-contained**. It describes work you have never seen, at
enough depth that you can find gaps, propose checks we have not, and point at
prior art we should measure against. Where a number, threshold, or pass/fail
rule is quoted, it comes **verbatim** from the authoritative record and is not
softened.

## 1. What this artifact is
<One or two paragraphs: the object under review, described at enough depth that a
reviewer with no shared context can critique it cold. State the claim it makes.>

## 2. Authoritative records (quoted verbatim)
<Quote the frozen record / acceptance criteria / kill criteria / thresholds
VERBATIM. Do NOT paraphrase or soften kill or accept criteria. State the primary
metric and the exact pass/fail rule. If the reviewer has read-only repo access,
name the paths — but still quote the load-bearing lines here so the packet stands
alone.>

## 3. What a PASS licenses vs explicitly does NOT
<Scope the claim precisely. What is in scope? What is deliberately out of scope
(and therefore not evidence for/against)? This is where over-claiming hides.>

## 4. Where reviewer leverage is highest
<The seams you already suspect are weakest — invite the reviewer to critique
these and to look beyond them. Naming your own doubts gets sharper findings.>

## 5. How to structure your review (suggested, not binding)
1. A short verdict: is the claim **falsifiably operationalised** as written?
2. A prioritised list of design flaws / confounds, **most-severe first**, each
   tied to a named part of the artifact and a **concrete failure scenario**.
3. Concrete missing checks / experiments, with the **cheapest decisive** version
   of each.
4. Named prior art we should measure against or are mis-citing — each with a
   **confidence flag** (it will be verified).
5. An explicit **honesty-rail self-check**: flag any of your own suggestions that
   would themselves risk circularity, over-claiming, or licensing a conclusion
   beyond its data.

<!--
  The reviewer has READ-ONLY access and cannot modify the work. End with a crisp,
  single-line verdict request appropriate to the artifact, e.g.:
    "End with: READY-TO-COMMIT | BLOCK + the single top issue to fix first."
-->
