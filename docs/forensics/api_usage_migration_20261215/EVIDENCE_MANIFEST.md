# Evidence Manifest — API Usage Migration 20261215

**Evidence ID:** `api_usage_migration_20261215`  
**Preservation collection timestamp:** `2026-12-15T07:13:26Z` / UTC  
**Collection scope:** Docker, PostgreSQL, GitHub Actions, PowerShell, VS Code Agent, migration reports, migration source, and shell scripts.

No evidence source was modified or deleted. Secrets and connection strings were not copied into this directory. Live Docker logs were exported through `docker logs`; PostgreSQL evidence was obtained with read-only SQL.

## Preserved artifacts

| Evidence ID | Original source path | Preserved file | Type | Original timestamp | Original size | SHA-256 | Collection / completeness |
|---|---|---|---|---|---|---|---|
| EV-001 | `docs/API_USAGE_MIGRATION_HISTORY_FORENSIC_REPORT.md` | `API_USAGE_MIGRATION_HISTORY_FORENSIC_REPORT.md` | Previous forensic report | `2026-12-15T06:53:53Z` | 18699 | `67fd605c68eabdbc9be19e3a040fe6b24cc85ba1581e267cca8f9089777184fe` | Exact copy; complete |
| EV-002 | `docs/API_USAGE_PHASE_3_DATABASE_INTEGRATION_VERIFICATION_REPORT.md` | `API_USAGE_PHASE_3_DATABASE_INTEGRATION_VERIFICATION_REPORT.md` | Implementation verification report | `2026-12-14T19:01:11Z` | 13968 | `77fdc232eb078be4400beafacea43d5796275ada12493c08929788ddcb9099bf` | Exact copy; complete |
| EV-003 | `docs/API_USAGE_MIGRATION_REVISION_VERIFICATION_REPORT.md` | `API_USAGE_MIGRATION_REVISION_VERIFICATION_REPORT.md` | Migration revision report | `2026-12-14T17:34:16Z` | 8769 | `5c816256b7cff29adb61bdc1265c1c0eebcf32fba265d61662def32c55aefbc5` | Exact copy; complete |
| EV-004 | `alembic/versions/20261215_api_usage_tracking.py` | `20261215_api_usage_tracking.py` | Migration source | `2026-12-14T18:37:48Z` | 6293 | `0a55061b59be4cc2d35538fd6bbd87078281798c06bd5687b9f8a6a4b1ed9076` | Exact copy; complete |
| EV-005 | `migrate.sh` | `migrate.sh` | Migration helper | `2026-05-31T08:49:13Z` | 8530 | `5a7a592970bfe43c43fe472554c0a31bbd2ebaa5c138f4d433604756d88d9ce8` | Exact copy; complete |
| EV-006 | `migrate.bat` | `migrate.bat` | Migration helper | `2026-05-31T08:49:13Z` | 8414 | `80cd8223b0e79296289bcf4dece35cdcf6eebd1787d88a2608d38b98bb170b97` | Exact copy; complete |
| EV-007 | Docker `fover_postgres` live logs | `fover_postgres_docker.log` | Live container log export | Exported `2026-12-15T07:13:05Z` | 4594 | `6ddce39171247771787d59f7d2d39a69cea829d02d0f4c448ad453ef007016dd` | Partial; current container only |
| EV-008 | Docker `fover_api` live logs | `fover_api_docker.log` | Live container log export | Exported `2026-12-15T07:13:05Z` | 35949 | `a559765a3573abf8a0533fb69b0661a3c58ad459d3eb1ed384d1e60faa73aabf` | Partial; current container only |
| EV-009 | Docker `fover_worker` live logs | `fover_worker_docker.log` | Live container log export | Exported `2026-12-15T07:13:05Z` | 263060 | `613e4c7fd3413655f006ae209e0d634a82a14d6ab45d1af78376c68cb103158d` | Partial; current container only |
| EV-010 | Docker inspect for target containers | `docker_container_metadata.json` | Container metadata | Exported `2026-12-15T07:14:29Z` | 1666 | `2826bb02edbc2c6ac19078c76dbe876bbb609318cfb59fef8f5b770f5241d3c3` | Complete for inspected fields; environment values omitted |
| EV-011 | Docker image inspect | `docker_image_metadata.json` | Image metadata | Exported `2026-12-15T07:14:05Z` | 6153 | `5a0e87d38c434ec3c19734fe3489b7cb6a3f6d1709c22e8240edc6701adee023` | Complete for inspected images; no secret-bearing environment copied |
| EV-012 | Read-only `psql` metadata queries | `postgres_readonly_metadata.txt` | PostgreSQL metadata | Exported `2026-12-15T07:13:22Z` | 2295 | `d8035cd98f979384de89c01ba89799ad1ed6e54b434f8da977450aa1012242d8` | Complete for queried fields; historical logs unavailable |
| EV-013 | PSReadLine history | `powershell_history_targeted.txt` | Redacted targeted command excerpt | Source `2026-12-15T06:12:39Z`; 261130 bytes; SHA `06aa7c6bc184d8c5d8a37a8eb871bdf474ebc7b5a4620744ba90286baebed612` | 27413 | `ce66fe8afa1ef302367b1cea9e98f680bd123c07cd0774d171cffcb09c9f1120` | Partial targeted excerpt; database URLs/API keys/passwords redacted; no timestamps or exit codes |
| EV-014 | VS Code Agent session DB | `agent_terminal_targeted.txt` | Redacted terminal-output excerpt | Source session DB: `2026-12-15T06:12:19Z`; 20697088 bytes; SHA `63db2e6ac99b4ae5e2cbdbb2aa75066a7ee13433e6e85ffa3f838030a1885482` | 212234 | `fe09ce26037d6ef41e9d780acde79c5042707db74310be5e08a7b9921d5ce9b2` | Partial targeted excerpt; database passwords/API keys redacted; unrelated sessions omitted |
| EV-015 | GitHub workflow run query | `github_actions_workflow_runs.json` | CI/CD run history copy | Exported `2026-12-15T07:13:06Z` | 62629 | `0363ead45cef157f7e37672e468a2cfd3fe921b2509de322e4860f662d698430` | Complete available 51-run page preserved; no migration run on target date found |
| EV-016 | `.github/workflows/docker-compose-up.yml` | `docker-compose-up.workflow.yml` | Workflow definition | Source file mtime `2026-05-21T08:48:36Z` | 1558 | `d3c3a6ab1afca71736570fed76bd76445c9081d8829d751b0bcdec82fc1aa54c` | Exact copy; complete |
| EV-017 | Current recovery request attachment | `CURRENT_REQUEST.txt` | Investigation instruction | `2026-12-15T07:12:07Z` | 11162 | `c0f433caced47b84bcd099365db6155d828298725c27ae43017987765becab47` | Exact copy; complete |

## Copy verification

The following source/copy pairs were preserved from the same original:

- `EV-001`
- `EV-002`
- `EV-003`
- `EV-004`
- `EV-005`
- `EV-006`
- `EV-016`

Docker exports are generated copies of live streams and have no original filesystem hash. PostgreSQL exports are generated read-only outputs. Agent and PowerShell extracts are redacted targeted copies, not full originals.

Redaction record:

- Database connection strings and password fields were replaced with `[REDACTED]`.
- Provider API key values were replaced with `[REDACTED]`.
- Original source files were not modified or truncated.
