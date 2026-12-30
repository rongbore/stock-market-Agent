# Trusted review diagnostic (informational only)

The diagnostic uses the ordinary `pull_request` and `pull_request_review`
events with read-only permissions. It needs no repository secrets or
write access. Its checkout explicitly selects the repository's default
branch for the Python diagnostic and disables credential persistence.
Keep that ref explicit. The default PR checkout would load proposed code.

The workflow definition itself can come from the PR merge commit.
Treat its output as informational only. Fork approvals or merge conflicts
can delay or prevent a run. A missing result never authorizes a merge.

It retrieves all changed-file and review pages and asks GitHub for reviewer
collaborator permissions. Permission lookup errors are not trusted. Missing
or malformed metadata is fail-closed in the policy decision.

**This workflow is deliberately not an enforcement gate.** Its job exits zero
even when the diagnostic says `eligible: false`, and it must NOT be added
to required checks. A production gate needs review-event correctness,
reviewer permission verification, head SHA race protection, and a required
check protected against untrusted workflow spoofing. The repository Ruleset
currently lacks the pull-request requirement. Configure and verify that
protection before enabling any auto-merger.
