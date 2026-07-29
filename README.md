# target-planningcenter

`target-planningcenter` is a Singer target for **PlanningCenter**, built with the [Hotglue Singer SDK](https://github.com/hotgluexyz/HotglueSingerSDK) (`TargetHotglue`, HTTP sinks, SDK authenticators).

This project was generated from the Hotglue target cookiecutter with:

| Option | Value |
|--------|--------|
| `auth_method` | `Basic Auth` |
| `sinks` | `Donors | record, Payments | record` |
| `base_url` | `https://api.planningcenteronline.com` |

## Project layout

| Path | Role |
|------|------|
| `target_planningcenter/target.py` | `TargetPlanningCenter` — config schema, `SINK_TYPES`, optional `default_sink_class` and `access_token_support` |
| `target_planningcenter/client.py` | `PlanningCenterSink` base class, `RecordSink` / `BatchSink` stubs, `authenticator` |
| `target_planningcenter/sinks.py` | Per-stream sink classes (`FallbackSink` or named `*Sink` classes) |
| `target_planningcenter/auth.py` | Present only when generated with **OAuth2** (removed by cookiecutter hook otherwise) |
| `.secrets/config.json` | Sample config matching your `auth_method` |

## Configuration

Settings are defined in `config_jsonschema` on `TargetPlanningCenter` in `target_planningcenter/target.py`.
Planning Center Personal Access Tokens use HTTP Basic authentication. Set the PAT
`client_id` and `client_secret` in the target config:

```json
{
  "client_id": "your-client-id",
  "client_secret": "your-client-secret",
  "batch_id": "optional-default-giving-batch-id",
  "user_agent": "Your App Name (you@example.com)"
}
```

`batch_id` is optional when each Payments record contains its own top-level `batch_id`.
`user_agent` is optional, but Planning Center requires API requests to identify the
calling application; the target supplies a default when it is omitted.

Inspect the live schema:

```bash
target-planningcenter --about
target-planningcenter --about --format=markdown
```

Local secrets: edit `.secrets/config.json` (shape matches `auth_method` above).

## Authentication

| `auth_method` | Implementation |
|---------------|----------------|
| **OAuth2** | `PlanningCenterAuthenticator` in `auth.py`; `TargetPlanningCenter.access_token_support()` returns the authenticator class and token URL (replace the TODO endpoint in `target.py`). |
| **Bearer Token** | `BearerTokenAuthenticator` in `client.py` |
| **Basic Auth** | `BasicAuthenticator` with Planning Center PAT `client_id` / `client_secret` |
| **API Key** | `ApiAuthenticator` with configurable header name/prefix |

HTTP calls use `https://api.planningcenteronline.com` as their base URL.

## Sinks

Sinks are declared at scaffold time as `StreamName | record` or `StreamName | batch`, comma-separated.

Generated with: `Donors | record, Payments | record`

- `Donors` writes JSON:API Person payloads to `/people/v2/people`. Include
  `data.id` to update an existing person; omit it to create one.
- `Payments` writes JSON:API Donation payloads. New records require a top-level
  `batch_id` (or the config default) and are posted to
  `/giving/v2/batches/{batch_id}/donations`. Include `data.id` to update an
  existing donation.

The target passes each record through without mapping it. The upstream ETL must build
Planning Center JSON:API payloads. In particular, a new Donation needs a PaymentSource
relationship and at least one included Designation with a Fund relationship.

Shared HTTP behavior lives in `client.py` (`PlanningCenterRecordSink` / `PlanningCenterBatchSink` as generated).

## Usage

```bash
target-planningcenter --version
target-planningcenter --help
tap-smoke-test | target-planningcenter --config /path/to/config.json
```

## Developer setup

Prerequisites: Python 3.10+, [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
uv run target-planningcenter --help
tox -e lint    # ruff check + format
```

For implementation notes and conventions, see `AGENTS.md` (or `CLAUDE.md` if that was selected at generation).

## References

- [Hotglue Singer SDK](https://github.com/hotgluexyz/HotglueSingerSDK)
- [Planning Center authentication](https://api.planningcenteronline.com/docs/overview/authentication)
- [Planning Center People Person API](https://api.planningcenteronline.com/docs/apps/people/versions/2025-07-17/vertices/person)
- [Planning Center Giving Donation API](https://api.planningcenteronline.com/docs/apps/giving/versions/2019-10-18/vertices/donation)
# target-planningcenter
