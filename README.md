# Fly.io Sprites connector for Hugging Face Jobs

A Hugging Face Jobs **Custom API connector** for Fly.io Sprites, plus an
agent-friendly CLI and skill so coding agents inside a Sprite can submit,
watch, inspect, cancel, and schedule HF Jobs without ever holding a Hugging
Face token.

## How it works

```
Sprite (agent, no HF token)
  -> http://sprite.internal/v1/gateway/custom_api/<connection_id>/api/jobs/...
  -> Fly.io Sprites gateway (checks sprite label + endpoint allowlist)
  -> https://huggingface.co/api/jobs/... with Authorization: Bearer <stored HF token>
```

The connector is a Fly.io **Custom API** connector named `huggingface-jobs`
with these settings:

- Base URL: `https://huggingface.co`
- Auth: `Authorization: Bearer <token>` (token stored encrypted in the Fly org)
- Credential test: `https://huggingface.co/api/jobs/hardware`
- Access policy: Sprites must carry the `hf-jobs` label
- Allowed endpoints: `/api/jobs/*`, `/api/scheduled-jobs/*`, `/api/whoami-v2`

`scripts/setup_connector.py` creates it idempotently: posting the same connector
name again updates the existing connector in place.

## Repository layout

- `bin/hf-jobs` - standalone Python CLI (stdlib only; no Hub token or SDK required)
- `skills/hf-jobs/SKILL.md` - agent skill describing how to use the connector
- `scripts/setup_connector.py` - create/update the connector in a Fly.io org
- `scripts/install_in_sprite.sh` - install the CLI and skill inside a Sprite
- `tests/test_hf_jobs.py` - mock-gateway unit/integration tests

## Set up the connector (once per Fly.io organization)

Requires `flyctl` authenticated for the org and a Hugging Face token (read from
`HF_TOKEN`, `--token-file`, or `~/.cache/huggingface/token`). The token is never
printed.

```sh
python3 scripts/setup_connector.py --test
```

Useful flags:

- `--sprite-label LABEL` (repeatable; default `hf-jobs`)
- `--allow-all` (every Sprite in the org can use it; not the default)
- `--allow-endpoint PATTERN` (repeatable; defaults above)
- `--dry-run` (prints the request body with the token redacted)
- `--org ORG` / `--api-url URL` / `--token-file FILE` / `--sprites-token-file FILE`

To rotate the Hugging Face token, re-run the script with the new token.

Grant a Sprite access by giving it the label:

```sh
fly sprites labels add hf-jobs my-sprite
```

Or change the connector's access policy in the Sprites dashboard/API.

## Install in a Sprite

Copy this directory into the Sprite, then run the installer:

```sh
fly sprites file push -s my-sprite -r -p . /home/sprite/flyio-hf-jobs-connector
fly sprites exec -s my-sprite -- bash /home/sprite/flyio-hf-jobs-connector/scripts/install_in_sprite.sh
```

The installer puts `hf-jobs` in `~/.local/bin` and the skill in the common
agent skill directories (`.claude/skills`, `.codex/skills`, `.gemini/skills`,
`.cursor/skills`, `.agents/skills`, `.pi/agent/skills`).

## Use from an agent inside a Sprite

```sh
hf-jobs doctor                 # discovers connector + namespace, checks hardware API
hf-jobs hardware               # flavors and USD price per minute
hf-jobs run --flavor cpu-basic --timeout 5m --name smoke \
  python:3.12 python -c 'print("hello from HF Jobs")'
hf-jobs ps --all
hf-jobs inspect JOB_ID
hf-jobs logs -f JOB_ID
hf-jobs wait --timeout 30m JOB_ID
hf-jobs stats JOB_ID
hf-jobs cancel JOB_ID
hf-jobs scheduled create --schedule "@daily" --name nightly \
  python:3.12 python -c 'print("run")'
hf-jobs scheduled ls
```

`run` submits and returns immediately with the job ID and URL; add `--follow`
to stream logs and wait. `--json` works on any subcommand. Options for `run`
and `scheduled create` go before the image; everything after the image is the
container command.

The CLI discovers the connector from the Sprite gateway list
(`http://sprite.internal/v1/gateway/list`, falling back to
`https://api.sprites.dev/v1/gateway/list` for Sprites 1). Override with
`--gateway` or `HF_JOBS_GATEWAY`. If a Sprite's access policy denies the
connector, run `sprite-env connectors find "hf jobs"` to get the `manage_url`.

## Important limitations

- **Job containers do not receive `HF_TOKEN`.** The connector authenticates
  only the Jobs API request. Public models/datasets work inside a job; gated or
  private repos, Hub uploads, and `push_to_hub` need a token in the job. Pass
  `-s HF_TOKEN=...` only when the user supplies a token; otherwise print results
  to job logs.
- **Local `hf jobs uv run` script uploads are not available.** The official CLI
  uploads local scripts to an HF bucket (`/api/buckets/*`), which is outside the
  connector allowlist. Run Docker-image jobs, a command via the `uv` image, or a
  remote URL script instead.
- **Costs are real.** `hf-jobs hardware` shows per-minute prices. `cpu-basic` is
  cheap; GPU flavors are much more expensive. Confirm with the user before
  launching expensive hardware.
- **Gateway limits.** The gateway caps request bodies at 32 MB and does not
  follow upstream redirects; the Jobs API endpoints used here do not redirect.
- **Credential requirement.** The Hugging Face account behind the token must
  have enough prepaid credit for Jobs.

## Verification status (2026-12-16)

Provisioned connector `huggingface-jobs` in the configured Fly.io org and
created a small test Sprite `hf-jobs-test` (1 vCPU, 1 GB RAM, label `hf-jobs`).
Installed the CLI and skill in it and verified through the Sprite gateway:
gateway discovery, `/api/whoami-v2`, `/api/jobs/hardware`, and `/api/jobs/<ns>`
list all work with no token in the Sprite. The existing `agent-sprite` was also
given the `hf-jobs` label.

Also verified: an unlisted path (`/api/models`) returns gateway `403 endpoint
is not in allowed list`, and a cancel POST for a missing job reaches the Hub and
returns its `404 Job not found`.

A job submission request (and a scheduled-job create) reached Hugging Face and
returned:

```
HTTP 402: Pre-paid credit balance is insufficient - add more credits to your account to use Jobs.
```

That is an HF billing gate on the account, not a connector failure. Once
credits are available, the same command submits a real job:

```sh
fly sprites exec -s hf-jobs-test -- hf-jobs run --follow --timeout 5m \
  python:3.12 python -c 'print("hello from HF Jobs through Fly connector")'
```

Unit tests (all passing):

```sh
python3 tests/test_hf_jobs.py
```

`hf-jobs-test` was created for this work and left in place (it sleeps when idle
and costs only storage). Destroy it when no longer needed:

```sh
fly sprites destroy --yes -s hf-jobs-test
```

## Remove the connector

```sh
curl -X DELETE -H "Authorization: Bearer $SPRITES_TOKEN" \
  https://api.sprites.dev/v1/oauth/connections/<connection_id>
```

or delete `huggingface-jobs` from the Connectors page in the Fly.io dashboard.
