# Controlled contract change
Explain the incompatibility with evidence from current files. Propose the smallest change, affected producers/consumers, schema/migration implications, tests and docs. Wait for developer approval before changing shared contracts. After approval update all affected definitions, fixtures, OpenAPI, frontend types, tests, docs and manifest together in an integration task. Do not allow parallel branches to diverge silently.

For chat-only work deliver separate PROPOSED CHANGE operations with exact paths, affected functions, current and proposed code and application order. After approval reconcile against latest actual files; supply complete authorized replacements, tests, docs and manifest delta. Update next-phase handover with changed contracts.
