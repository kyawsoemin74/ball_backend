# Player Identity Name-Fallback Root-Cause Audit

## 1. Executive Summary

**Final verdict: ROOT CAUSE CONFIRMED**

`PlayerIdentityResolutionService.resolve_provider_player_identity` has a legacy-candidate fallback that can resolve a provider identity to a local Player with a NULL or empty `provider_id` by comparing names. The incoming provider ID must be nonblank and must not already have an exact `(provider, provider_id)` match; a missing or blank incoming ID returns `INVALID` before candidate lookup.

The fallback requires equal, nonempty names after `strip().casefold()`. Nationality only excludes a candidate when both values are present and differ. Therefore name alone is sufficient when either nationality is absent. The candidate query does not restrict provider namespace, and the fallback does not write the incoming provider ID onto the candidate.

Two callers can consume this non-exact result as a resolved local identity:

- `resolve_lineup` can emit `READY` with the legacy local ID when the exact provider lookup returns no row.
- `EventSyncService._resolve_provider_player` returns the resolver's local ID without requiring exact-match evidence.

Other callers either reject the non-exact result or disable legacy reuse. Thus the confirmed root cause is a shared resolver behavior with caller-dependent exposure, not a general fallback for a missing incoming ID.

The source and unit-test assertions establish that this behavior is encoded. Runtime behavior and the presence of affected records are **not verified**: the database client reported `Connection not found`, and tests were not run for this audit.

## 2. Current Identity Resolution Architecture

### Provider input and normalization

- `PlayerIdentityResolutionService._provider_player_id` ([`app/services/player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py):81–88) tries `id`, then `provider_id`, returning the first nonblank string after trimming. It does not validate provider-specific syntax.
- `PlayerSyncService.normalize_squad_player` and `normalize_event_player` ([`app/services/player_sync_service.py`](../app/services/player_sync_service.py):82–108, 165–190) turn provider IDs into strings and carry the player name as profile data.
- `PlayerSyncService.upsert_player` ([`app/services/player_sync_service.py`](../app/services/player_sync_service.py):408–425) strips the incoming provider ID and raises `ValueError` if it is blank.

### Resolver and persistence

1. The resolver normalizes the provider namespace and trims the supplied provider ID. Invalid/blank provider or ID returns `INVALID` ([`player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py):107–130).
2. It queries the exact `(provider, provider_id)` tuple first ([`player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py):132–147; repository query at [`app/repositories/player_repository.py`](../app/repositories/player_repository.py):20–27).
3. If exact lookup misses and `allow_legacy_reuse=True` (the default), it queries Players with `provider_id IS NULL OR provider_id = ''` and applies name/nationality matching ([`player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py):149–202; [`player_repository.py`](../app/repositories/player_repository.py):54–59).
4. A single candidate is returned as `RESOLVED_EXISTING`, with the incoming external ID in the result and the candidate's local ID. The candidate row is not updated with that external ID. Multiple candidates produce `AMBIGUOUS`; no candidates produce `CREATE_NEW`.
5. `PlayerSyncService.upsert_player` re-queries the exact tuple after a `RESOLVED_EXISTING` result and raises if no exact row exists ([`player_sync_service.py`](../app/services/player_sync_service.py):477–502). That guard prevents this path from persisting the legacy reuse through that upsert method.

`PlayerIdentityResolutionService.resolve` ([`player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py):233–282) is a separate exact-lookup-only path; it does not call the legacy candidate lookup.

## 3. Exact Name Fallback Location

**Confirmed — source evidence:** [`app/services/player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py):90–213.

The exact fallback is inside `resolve_provider_player_identity`:

- The incoming ID is rejected if its trimmed string is empty at lines 122–130. No candidate query happens in that case.
- Exact `(provider, provider_id)` lookup is performed at lines 132–147. A hit returns before name matching.
- Candidate retrieval is enabled by the default `allow_legacy_reuse=True` at lines 97 and 149–163.
- Candidate rows are limited to local `provider_id is None` or `provider_id == ""` at lines 165–168, but are **not filtered by provider namespace**.
- Names are compared for exact equality after trimming and case-folding at lines 173–175.
- Nationality is compared only if both values are nonempty; a mismatch rejects the candidate at lines 177–180. If either is missing, `nationality_ok` remains true.
- Exactly one passing candidate returns `RESOLVED_EXISTING` at lines 184–194. The result explicitly labels the match as “authoritative local name/nationality evidence” at line 191.

Despite the adjacent comment at lines 169–171 (“Name alone is not enough”), the code permits name alone to pass when either nationality is absent. DOB, team, position, provider namespace of the candidate, and other attributes are not compared. This is exact normalized-name matching, not fuzzy matching.

## 4. Root Cause

**Confirmed — source behavior:** the resolver treats a unique blank-ID row with a compatible normalized name as an existing owner of a *different, nonblank incoming provider ID*. It does not persist an association between that external ID and the candidate row. The resolver therefore returns a local identity without the exact mapping that the Player Master schema defines as canonical.

The fallback is enabled by default in both `resolve_provider_player_identity` and `PlayerSyncService.upsert_player`. Several consumers trust the result, while others enforce exact identity after receiving it. This inconsistent handling is why the behavior is visible in some flows but rejected in others.

**Supported intent only:** comments, result evidence, and repository docstrings call these rows “legacy” candidates and describe “authoritative local name/nationality evidence” as a reason to reuse a single candidate ([`player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py):149–171, 191; [`player_repository.py`](../app/repositories/player_repository.py):54–59). This supports an intent to preserve/reuse legacy local rows. No repository evidence located establishes an approved business rule authorizing names to associate a new provider identity with those rows.

### Identity safety requirements

| Requirement | Finding | Classification |
|---|---|---|
| Provider Player ID is the external identity key; local Player ID is the internal key | Exact tuple lookup and local primary key exist, but the fallback bypasses exact mapping for two callers. | CONFIRMED |
| Name never independently establishes identity | Violated for a unique blank-ID candidate when nationality is missing on either side. | CONFIRMED |
| Missing incoming Provider ID does not cause name-based reuse | Resolver returns `INVALID` before candidate lookup; lineup resolution reports missing ID. | CONFIRMED |
| Identity conflicts fail safely | Exact tuple is unique by declared schema constraint. The resolver does not emit `CONFLICT` in this code path; duplicate-query exceptions may propagate, and some callers catch them. Explicit local-ID mismatch checks exist in upsert/lineup paths. | PARTIALLY CONFIRMED |
| Duplicate Provider ID mappings are prevented | Model and migration declare unique `(provider, provider_id)`; deployed constraint and live duplicates were not checked. | PARTIALLY CONFIRMED |
| Existing data is not merged silently by name | The candidate row is not mutated by this resolver, but Lineup/Event consumers can associate it with the incoming provider record. | CONFIRMED |
| Unresolved identity is distinguishable from resolved identity | Resolver returns explicit statuses, but a name fallback is labeled `RESOLVED_EXISTING`, not unresolved or provisional. | CONFIRMED |

## 5. Complete Caller / Execution Path

### Callers that can consume the fallback local ID

| Caller | Path and behavior | Classification |
|---|---|---|
| `PlayerIdentityResolutionService.resolve_lineup` | Calls the resolver with default legacy reuse at [`player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py):284–304. For `RESOLVED_EXISTING`, it checks exact provider lookup at lines 344–369. If exact lookup returns no row, it clears the ID only when the evidence says the resolution was an exact tuple match (lines 408–409). A name-fallback result has different evidence, so the legacy local ID remains and can be returned as `READY` at lines 410–425. The behavior is explicitly asserted in `tests/test_player_identity_resolution_service.py`:270–316. | CONFIRMED in source and test assertion; not runtime-executed |
| `EventSyncService._resolve_provider_player` | Calls the resolver with defaults at [`app/services/event_sync_service.py`](../app/services/event_sync_service.py):43–80. Its `normalize_event_player` input sets nationality to `None` ([`app/services/player_sync_service.py`](../app/services/player_sync_service.py):165–190), so a matching name alone passes the fallback. It returns any non-NULL `local_player_id` for `RESOLVED_EXISTING` at lines 70–72, without checking exact-match evidence. | CONFIRMED in source; not runtime-executed |

### Callers that reject the fallback or disable it

| Caller | Path and behavior | Classification |
|---|---|---|
| `PlayerSyncService.upsert_player` | Defaults to legacy reuse, but after a resolver fallback it performs exact repository lookup and raises `PlayerIdentityResolutionError` if no exact record exists ([`player_sync_service.py`](../app/services/player_sync_service.py):408–512). | CONFIRMED |
| `ensure_players_exist`, `sync_team_squad`, `PlayerMasterRebuildService`, `PlayerEventReconciliationService` | These paths ultimately call `upsert_player` ([`player_sync_service.py`](../app/services/player_sync_service.py):239–281, 693–704; [`player_master_rebuild_service.py`](../app/services/player_master_rebuild_service.py):286–297; [`player_event_reconciliation_service.py`](../app/services/player_event_reconciliation_service.py):61). A name fallback can therefore lead to an exact-lookup error rather than reuse. Error handling differs by caller; no runtime behavior was tested. | CONFIRMED in source |
| `PlayerSyncService.sync_squad_player_photo` | Calls the resolver with default reuse but requires exact evidence and a matching exact row before photo persistence ([`player_sync_service.py`](../app/services/player_sync_service.py):311–380). Test assertions reject legacy-name resolution at [`tests/test_squad_photo_sync.py`](../tests/test_squad_photo_sync.py):196–209. | CONFIRMED in source and test assertion; not runtime-executed |
| Injury identity resolution | Calls with `allow_legacy_reuse=False` at [`app/services/injury_service.py`](../app/services/injury_service.py):144–173; its creation path also disables reuse at lines 246–249. It is not exposed to this fallback. | CONFIRMED in source |
| `PlayerIdentityResolutionService.resolve` | Uses exact provider lookup and returns missing when no exact row exists ([`player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py):233–282). | CONFIRMED in source |

The repository also exposes `PlayerRepository.create`, which directly constructs a Player, and `upsert_many`; no application callsite for these methods was found in the scoped source search. `create` has no nonblank-ID validation, while the model only enforces non-NULL. These are potential means of introducing blank-ID rows if called by uninspected/external code; their runtime use is **not verified**. `upsert_one` rejects falsy IDs but does not trim whitespace itself; the normal `PlayerSyncService.upsert_player` caller trims before persistence.

## 6. Scenario Analysis

“Provider ID exists” below means a nonblank incoming ID. A provider ID is considered valid by this resolver if it is nonblank; it does not perform provider-specific format validation.

| Scenario | Current behavior | Expected safe behavior | Risk | Verification |
|---|---|---|---|---|
| **A. Incoming Provider ID matches an existing Player** | Exact `(provider, provider_id)` lookup returns that local Player before fallback. | Resolve the exact canonical mapping. | Low from the name-fallback path. A differing incoming name does not override the provider identity. | CONFIRMED in source; existing exact-lookup test source at `tests/test_player_identity_resolution_service.py`:46–64; test not run. |
| **B. Incoming Provider ID exists but has no matching Player** | Resolver searches blank-ID candidates first. One compatible candidate returns `RESOLVED_EXISTING`; multiple return `AMBIGUOUS`; none return `CREATE_NEW`. Upsert callers that receive the fallback reject it on exact recheck; Lineup/Event callers may accept it. | Do not infer identity by name. Keep unresolved unless an authoritative provider-ID mapping exists; create a new Player only through the approved provider-backed creation path when no conflicting identity exists. | Wrong local association for the two trusting callers; inconsistent outcomes across callers. | CONFIRMED in source; no runtime verification. |
| **C. Incoming Provider ID is NULL/blank; same name already exists** | Resolver returns `INVALID` before candidate lookup. `upsert_player` rejects blank ID. `resolve_lineup` cannot obtain a provider ID and emits missing readiness. | Remain unresolved; do not identify by name. | The stated “missing incoming ID triggers fallback” explanation is not supported by source. | CONFIRMED in source; no dedicated direct-resolver test found. |
| **D. Incoming Provider ID is NULL/blank; no matching name exists** | Same as C: invalid/missing identity; no candidate query and no create. | Remain unresolved until an authoritative ID is available. | No name-based reuse. | CONFIRMED in source; no dedicated direct-resolver test found. |
| **E. Two different Players have identical names** | Player name is non-unique. Exact provider IDs resolve exactly. Multiple compatible blank-ID candidates become `AMBIGUOUS`; one blank candidate can still be selected even if another same-name Player has a valid ID, because mapped-name rows are not examined. | Never select by name; require exact provider identity or explicit authoritative mapping. | Candidate reuse may select a record despite same-name mapped Players elsewhere. | Schema/source confirmed; actual rows not verified. |
| **F. Two different Provider IDs have identical names** | Existing IDs resolve to their exact records. If both IDs are unmapped and one compatible blank-ID candidate exists, each resolution can return that same local candidate because the fallback does not attach or reserve the incoming ID. If there is no candidate, each can return `CREATE_NEW`. | Keep provider IDs distinct; do not collapse them by shared name. | Incorrect many-to-one identity association or later duplicate local records across paths with reuse disabled. | Logical consequence of source confirmed; no test or live data verification found. |
| **G. Existing Player has blank Provider ID; new provider record has a valid ID and same name** | If there is exactly one compatible candidate, resolver returns its local ID. Lineup/Event can consume it without assigning the new ID to the Player. Upsert/photo callers reject the fallback through exact checks. A same-name Player with some other valid provider ID does not prevent candidate selection. | Do not reuse solely by name; preserve the legacy row as unresolved absent authoritative identity evidence. | Incorrect association in trusting callers; inconsistent behavior and possible duplicate representation when another caller creates by exact ID with legacy reuse disabled. | CONFIRMED in source; whether such records exist is NOT VERIFIED. |
| **H. Existing Provider ID conflicts with a local Player mapping** | If one exact tuple exists, it wins; the resolver does not treat a name disagreement as an identity conflict. `PlayerSyncService` and Lineup compare the returned local ID with the exact row where applicable. A duplicate exact tuple should violate the declared unique constraint; if present due schema/data drift, lookup can raise `MultipleResultsFound`. | Treat the provider tuple as authoritative; fail on a contradictory explicit local-ID mapping or duplicate ownership, not on name alone. | Deployed uniqueness and existing duplicates are unknown. A differing name is not surfaced as `CONFLICT` by this resolver. | Source/schema declarations confirmed; live DB state NOT VERIFIED. |

## 7. Database Evidence and Limitations

**Live data: NOT VERIFIED.** The read-only database client returned `Connection not found`; no table inspection or SQL query was possible. No database writes were attempted.

Source/schema evidence:

- `Player.provider_id` is declared `nullable=False`; `(provider, provider_id)` is unique; `name` has a non-unique index ([`app/models/player.py`](../app/models/player.py):20–56).
- The Player table migration likewise declares `provider_id NOT NULL`, the provider tuple unique constraint, and a non-unique name index ([`alembic/versions/5d5d1902d0d5_add_player_master_table.py`](../alembic/versions/5d5d1902d0d5_add_player_master_table.py):20–45).
- Neither declaration adds a nonblank/check constraint. Empty strings can therefore satisfy `NOT NULL`; a NULL candidate would require schema drift or a different historical schema.
- The candidate repository query explicitly searches both NULL and empty strings ([`player_repository.py`](../app/repositories/player_repository.py):54–59), across all provider namespaces.

Consequently, duplicate provider tuples, actual blank/NULL rows, duplicate normalized names, and potentially incorrect live mappings remain unknown. The unique constraint is evidence about the declared schema, not proof of the deployed database's actual state.

## 8. Test Coverage Gaps

Source inspection only; **no tests were executed**. Assertions below describe test code, not verified test results.

### Existing relevant assertions

- `tests/test_player_identity_resolution_service.py`:46–64 checks exact provider-tuple precedence.
- `tests/test_player_identity_resolution_service.py`:270–316 supplies a legacy candidate with `provider_id=None`, equal name and nationality, and expects `READY` with local ID `77`, with no upsert. This explicitly protects the fallback behavior in the Lineup path.
- `tests/test_player_identity_resolution_service.py`:366–405 checks that multiple matching blank-ID candidates are ambiguous and not upserted.
- `tests/test_player_identity_integration.py`:70–120 checks `allow_legacy_reuse=False` avoids querying candidates and creates under the incoming exact ID. It does not establish safety for the default `True` path.
- `tests/test_squad_photo_sync.py`:196–209 checks that squad-photo sync rejects ambiguous and legacy name identity.
- `tests/test_player_identity_resolution_service.py`:88–95 covers a missing ID through the separate `resolve()` readiness method, not the direct `resolve_provider_player_identity` candidate short-circuit.

### Gaps not covered by the located identity tests

- Direct resolver inputs with `provider_id=None`, empty string, or whitespace, asserting candidate lookup is not reached.
- Same-name blank candidate with missing nationality on one or both sides (the current source accepts name alone).
- Different provider namespaces among blank-ID candidates.
- A blank-ID candidate plus another same-name Player with a valid ID.
- Two different incoming provider IDs resolving against one blank candidate.
- Exact-match and fallback behavior when nationality differs, when DOB/team differ, or when names differ only by normalization.
- `EventSyncService` refusing a name-fallback result; its current test uses a stub resolver returning `CREATE_NEW`, not a legacy candidate.
- Runtime database constraints and live duplicate/blank-ID records.

## 9. Security and Data Integrity Risks

1. **Incorrect linking:** Lineup and Event consumers can attach participation/event rows to a local Player whose provider identity is blank and unassociated with the incoming external ID.
2. **Identity collapse:** Separate incoming provider IDs with the same normalized name can resolve to the same single blank candidate.
3. **Cross-provider candidate reuse:** The repository returns blank-ID candidates across providers, and the resolver does not check the candidate's provider namespace.
4. **Inconsistent caller behavior:** Some paths accept the fallback while other paths raise or create under strict mode. The same provider record can therefore be linked, rejected, or separately created depending on entry point.
5. **Weak “authoritative” evidence:** Nationality is not mandatory and is the only additional field considered. Names are mutable and non-unique by schema; DOB and team are not consulted.
6. **No live-data assessment:** It is unknown whether any affected legacy candidates or contradictory event/Lineup references currently exist.

These are data integrity risks evidenced by source paths; no live exploit or incorrect record was observed.

## 10. Root Cause Verdict

**ROOT CAUSE CONFIRMED**

The direct root cause is the default-enabled candidate-matching block in `resolve_provider_player_identity` ([`app/services/player_identity_resolution_service.py`](../app/services/player_identity_resolution_service.py):149–202), combined with caller code that accepts `RESOLVED_EXISTING` without requiring exact-match evidence (`resolve_lineup` and `EventSyncService._resolve_provider_player`).

The fallback does **not** run when the incoming Provider ID is missing or blank. It runs when a nonblank incoming ID has no exact mapping and a single blank-ID local Player passes name matching (with nationality acting only as a conditional mismatch filter). Whether affected rows exist in the deployed database is not established.

## 11. Recommended Correction Principles

These are audit findings, not an implementation plan:

1. Treat `(provider, provider_id)` as the only automatic external identity match. A Player name must not establish or imply a provider mapping.
2. Keep a blank-ID legacy Player unresolved unless an independently authoritative identity mapping is available; do not silently merge or attach it based on name/nationality.
3. Require callers that persist a provider-backed Player relationship to verify exact provider tuple and local Player ID, regardless of resolver status.
4. Preserve distinct statuses for invalid/missing external IDs, unresolved candidates, ambiguous ownership, and exact resolution. Do not label a name-only association `RESOLVED_EXISTING`.
5. Maintain the declared tuple uniqueness constraint and validate the deployed schema/data through approved read-only access before making data-integrity claims.
6. Add focused tests for the unprotected cases listed above before any future behavior change. This audit did not modify or run tests.

## 12. Unresolved Questions

- Does the deployed database contain any empty-string `provider_id` rows, or schema-drift NULL rows?
- Does it contain same-name Players across providers or a blank-ID Player alongside a mapped Player with the same normalized name?
- Are any persisted Lineup/Event local Player references associated with a provider ID that is not mapped to that same Player?
- Is default legacy reuse an explicitly approved business rule, or was it retained only as migration compatibility? The source comments show intent to reuse legacy records, but no approval/design record establishing that policy was located.
- Is there application code outside the searched repository scope that calls `PlayerRepository.create` or otherwise introduces blank/whitespace IDs?
