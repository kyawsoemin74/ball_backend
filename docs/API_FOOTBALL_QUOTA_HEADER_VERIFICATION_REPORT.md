# API-Football Quota Header Verification Report

**Verification date:** 2026-12-15
**Mode:** Read-only controlled `/status` audit
**Final verdict:** **BLOCKED — PROVIDER RESPONSE VERIFICATION FAILED**

## A. Executive Summary

This report verifies the API-Football provider connection, authentication
method, official documentation availability, and one controlled `/status`
request.

Verified connection identity:

- Provider host: `https://v3.football.api-sports.io`
- Connection type: direct API-Football API-Sports v3 endpoint
- Authentication method: `x-apisports-key`
- API and Worker configured key identities match
- No RapidAPI host or alternate provider route was found

The controlled `/status` request was attempted exactly once with no automatic
retry:

- Timestamp: `2026-12-14T17:51:27.397517+00:00`
- Provider host: `v3.football.api-sports.io`
- Path: `/status`
- Result: `ConnectTimeout`
- HTTP status: unavailable
- Response body: unavailable
- Response headers: unavailable

The official documentation and support references returned HTTP 403.
Therefore no exact header semantics could be confirmed.

The four requested headers remain `NOT DOCUMENTED`:

1. `x-ratelimit-requests-limit`
2. `x-ratelimit-requests-remaining`
3. `X-RateLimit-Limit`
4. `X-RateLimit-Remaining`

No live response was available to distinguish daily quota from per-minute
rate limits. No request count was interpreted as credits.

## B. Provider Connection Type

### B.1 Provider host

The live worker configuration reports:

```text
FOOTBALL_API_BASE_URL=https://v3.football.api-sports.io
```

This is a direct API-Football API-Sports v3 host.

No RapidAPI host was found in the current configuration.

### B.2 Authentication

The backend sets:

```text
x-apisports-key
```

The configured key was present in the worker.

The API and Worker configured key identities were compared without printing
the secret:

```text
API_AND_WORKER_KEY_EQUAL=YES
```

This confirms that API and Worker use the same configured key identity.

The actual account identity was not independently confirmed because the
controlled `/status` request failed before receiving a response.

## C. Official Documentation Evidence

### C.1 Official references attempted

| Reference | Result |
|---|---|
| `https://www.api-football.com/documentation-v3` | HTTP 403 Cloudflare challenge |
| `https://www.api-football.com/news/post/how-to-optimize-api-sports-calls-and-quota-usage` | HTTP 403 Cloudflare challenge |

The official documentation content was not returned.

### C.2 Four-header verification

| Header | Official Meaning | Unit | Scope | Documentation Evidence |
|---|---|---|---|---|
| `x-ratelimit-requests-limit` | `NOT DOCUMENTED` | `UNKNOWN` | `UNKNOWN` | Official page blocked |
| `x-ratelimit-requests-remaining` | `NOT DOCUMENTED` | `UNKNOWN` | `UNKNOWN` | Official page blocked |
| `X-RateLimit-Limit` | `NOT DOCUMENTED` | `UNKNOWN` | `UNKNOWN` | Official page blocked |
| `X-RateLimit-Remaining` | `NOT DOCUMENTED` | `UNKNOWN` | `UNKNOWN` | Official page blocked |

No official source was available to prove:

- daily quota semantics;
- per-minute rate-limit semantics;
- reset behavior;
- successful/error response availability;
- request-versus-credit distinction.

### C.3 Repository documentation context

The repository's
`docs/API_FOOTBALL_NEWS_ENDPOINT_AUDIT.md` describes `/status` as a general
account/quota verification mechanism.

That statement is repository evidence, not official documentation evidence.
It does not establish exact header names or semantics.

## D. Controlled `/status` Request Evidence

### D.1 Request configuration

The request used:

- Host: `v3.football.api-sports.io`
- Path: `/status`
- Authentication: `x-apisports-key`
- Timeout: 30 seconds
- Redirects: disabled
- Automatic retries: none
- Provider endpoints called: exactly one

No API key or authorization value was printed.

### D.2 Actual response evidence

| Field | Result |
|---|---|
| Request timestamp UTC | `2026-12-14T17:51:27.397517+00:00` |
| Provider host | `v3.football.api-sports.io` |
| Request path | `/status` |
| HTTP status | `UNAVAILABLE` |
| `account` | `UNAVAILABLE` |
| `subscription` | `UNAVAILABLE` |
| `requests.current` | `UNAVAILABLE` |
| `requests.limit_day` | `UNAVAILABLE` |
| `x-ratelimit-requests-limit` | `UNAVAILABLE` |
| `x-ratelimit-requests-remaining` | `UNAVAILABLE` |
| `X-RateLimit-Limit` | `UNAVAILABLE` |
| `X-RateLimit-Remaining` | `UNAVAILABLE` |

The request failed with:

```text
ConnectTimeout
_ssl.c:993: The handshake operation timed out
```

No HTTP response was received.

No retry was made. No other Provider endpoint was called.

### D.3 Evidence classification

**OFFICIAL DOCUMENTATION EVIDENCE:** unavailable because official pages
returned HTTP 403.

**ACTUAL `/status` RESPONSE EVIDENCE:** unavailable because the one controlled
request timed out during TLS handshake.

**DASHBOARD EVIDENCE:** unavailable. No independent API Usage dashboard or
quota dashboard was found.

No mismatch can be established because no live response was received.

## E. Header Verification Results

### E.1 Four requested headers

No response was received, so none of the four headers can be reported as:

- present;
- missing;
- numeric;
- string;
- daily;
- per-minute;
- remaining;
- reset-related.

The values must remain `UNKNOWN`, not `MISSING`.

`MISSING` is not an appropriate conclusion without a received HTTP response.

### E.2 Header interpretation

The following interpretations are not supported by the current evidence:

- `x-ratelimit-requests-limit` is a daily request limit;
- `x-ratelimit-requests-remaining` is remaining daily requests;
- `X-RateLimit-Limit` is a per-minute limit;
- `X-RateLimit-Remaining` is remaining per-minute requests;
- either pair represents API credits.

Those interpretations remain unverified.

## F. Failure Scenario Assessment

| Scenario | Result |
|---|---|
| Successful `/status` response | Not observed |
| HTTP 4xx/5xx response | Not observed |
| HTTP 429 response | Not observed |
| TLS handshake timeout | Observed |
| Connection failure | Not observed |
| Retry attempt | None performed |
| Missing header | Cannot be concluded |
| Malformed header | Cannot be concluded |
| Cache hit | Not applicable; direct controlled request |

The failure occurred before an HTTP response. Provider quota information
cannot be recorded for this request.

## G. Approved Design Compatibility

The approved API Usage Tracking design remains compatible with the current
evidence because it requires:

- verified provider-reported quota fields;
- `UNKNOWN` when no verified value exists;
- separate local request-attempt metrics;
- no inferred credit consumption;
- no missing-header-as-zero interpretation.

No header-semantic design amendment is required by this evidence.

The design must continue to leave quota extraction disabled until a verified
allowlist is available.

The following separate design considerations remain outside this header
verification:

- snapshot overwrite protection;
- account identity for multiple Provider keys.

## H. Remaining Risks and Uncertainties

1. Official documentation was inaccessible from the approved sources.
2. Exact header names and meanings remain unverified.
3. Daily versus per-minute scope remains unverified.
4. Reset behavior remains unverified.
5. Request-versus-credit semantics remain unverified.
6. The controlled `/status` request timed out before a response.
7. The account identity was not confirmed by a `/status` response.
8. No dashboard quota evidence was available.
9. A live request may consume Provider usage and requires separate approval.

## I. Final Verdict

**BLOCKED — PROVIDER RESPONSE VERIFICATION FAILED**

The provider host and authentication method were verified:

- direct `https://v3.football.api-sports.io`;
- `x-apisports-key`;
- API and Worker key identities match.

Exactly one controlled `/status` request was made with no retry. It failed
during TLS handshake with `ConnectTimeout`, so no HTTP status, response body,
or quota header was received.

Official documentation pages also returned HTTP 403.

No exact quota header semantics can be confirmed. The approved design must
continue to use `UNKNOWN` quota state until official documentation or an
authorized successful response verifies the four headers.
