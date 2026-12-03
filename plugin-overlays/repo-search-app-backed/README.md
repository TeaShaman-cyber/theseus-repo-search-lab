# Repo Search App-backed overlay (#309)

Canonical consumer skill for the existing private App, not a replacement
MCP. Follow the Session Search overlay and Project Contract #134/#137
precedents. Private App binding, name, presentation, OAuth configuration
and audience stay unchanged. Do not commit .app.json, credentials or
remote account configuration. Overlay adds skills and a skill path to
the existing manifest. No tool schema or server deployment is needed.

Source, private release, host discovery and autonomous activation are
separate states. Use guarded expected_release_id updates to the existing
App identity; read back the release and exact skill bytes, then independently
read the installed skill. REPO_SEARCH_SKILL_PROBE verifies explicit load,
not spontaneous activation. A new chat may be required for host discovery.
Use routing-cases.json as a frozen bilingual evaluation panel; inspect
actual skill read and tool trace, not just model self-report. Do not count
the deterministic fixture checks as semantic or host activation tests.
