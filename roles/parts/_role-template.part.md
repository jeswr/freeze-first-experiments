---
name: <role-name>
description: >
  <One or two sentences: what this role does, and — critically — which adjacent stages it
  MUST NOT cross (design / run / grade / audit). Keep the separation-of-duties boundary
  explicit in the description itself.>
tools: <TOOLS>            # e.g. Read, Grep, Glob, Bash, Write, Edit
model: <MODEL>            # the model this role runs on; keep same-model roles' prefix byte-identical
---

<!-- @@PROJECT_CONTEXT@@ -->

# Role: <role-name> (identity id: `<model>/<role>-<N>`)

<Two or three sentences: the role's single job, and the invariant it must not break. Name
the adjacent stages it hands off to across the separation boundary.>

MUST:
- <the concrete deliverables, in order>
- <every gate this role enforces>

MUST NOT:
- <the adjacent stages this role may never perform>
- spawn sub-workers.

<!-- @@HONESTY_GUARD@@ -->
