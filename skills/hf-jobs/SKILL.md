---
name: hf-jobs
description: Use this skill to run, monitor, cancel, or schedule Hugging Face Jobs from inside a Sprite through the huggingface-jobs connector. Trigger when asked to run training, fine-tuning, inference, or data processing on Hugging Face compute, or to list, inspect, log, cancel, or schedule HF Jobs.
---

You are inside a Sprite. Hugging Face Jobs are reachable through the Fly.io
`huggingface-jobs` connector. The Hugging Face token stays in the Fly.io
organization and this Sprite never sees it. Use the `hf-jobs` helper on PATH,
or call the connector gateway directly if the helper is missing.

## First check

```sh
hf-jobs doctor
```

This discovers the connector from the Sprite gateway list, resolves the Hugging
Face namespace, and checks hardware access. If discovery fails, run:

```sh
sprite-env connectors find "hf jobs"
sprite-env connectors list
```

If the connector is `restricted`, give the user `manage_url`. If it is missing,
tell the user the connector must be added to this Sprite's org/label. Never ask
the user to paste a Hugging Face token into the Sprite.

## Common commands

```sh
# List hardware flavors and prices per minute
hf-jobs hardware

# Launch a job (returns immediately with job ID and URL)
hf-jobs run --flavor cpu-basic --timeout 5m --name smoke \
  python:3.12 python -c 'print("hello from HF Jobs")'

# Watch it
hf-jobs ps --all
hf-jobs inspect JOB_ID
hf-jobs logs -f JOB_ID          # stream logs until the stream ends
hf-jobs wait --timeout 30m JOB_ID
hf-jobs stats JOB_ID
hf-jobs cancel JOB_ID
```

Options for `run` and `scheduled create` go **before** the image; everything
after the image is the container command:

- `--flavor FLAVOR` (default `cpu-basic`)
- `--timeout 300|5m|1h`
- `--name NAME` or `-l key=value` labels
- `-e KEY=VALUE` environment variables
- `-s NAME=VALUE` secrets (values are sent to the Hub API)
- `-v TYPE:SOURCE:/mount[:ro]` volumes (`dataset`, `model`, `bucket`, `space`)
- `--expose PORT`, `--ssh`
- `--follow` streams logs and waits for completion

`hf-jobs run --follow` exits nonzero if the job does not finish `COMPLETED`.
`hf-jobs wait` likewise exits 0 only when every job is `COMPLETED`.

Global flags work before or after the subcommand:
`--json` for machine-readable output, `--namespace NAME`, and
`--gateway URL` to override discovery.

## Scheduled jobs

```sh
hf-jobs scheduled create --schedule "@daily" --flavor cpu-basic \
  --name nightly python:3.12 python -c 'print("run")'
hf-jobs scheduled ls
hf-jobs scheduled inspect SCHEDULED_ID
hf-jobs scheduled run SCHEDULED_ID
hf-jobs scheduled suspend SCHEDULED_ID
hf-jobs scheduled resume SCHEDULED_ID
hf-jobs scheduled delete SCHEDULED_ID
```

## Cost and token limits

- `hf-jobs hardware` prints each flavor's USD price per minute. Use `cpu-basic`
  unless the user asked for GPU hardware or the workload requires it. Confirm
  expensive GPU flavors with the user before launching.
- The connector authenticates Jobs API calls only. A running job container does
  not automatically receive an `HF_TOKEN`. Public models/datasets work without
  one; downloading gated repos or pushing to the Hub requires the user to supply
  a token as a secret (`-s HF_TOKEN=...`). Print final results to job logs when
  artifacts cannot be pushed.
- The connector policy allows `/api/jobs/*`, `/api/scheduled-jobs/*`, and
  `/api/whoami-v2`. Other Hugging Face API paths are intentionally blocked.

## Direct gateway fallback

If `hf-jobs` is not installed, use `sprite-env connectors list --json` (or
`GET http://sprite.internal/v1/gateway/list`) and find the `custom_api`
connection whose name is `huggingface-jobs`. Its `gateway_base_url` is the base
for the Jobs API; append `/api/jobs/<namespace>` with no Authorization header:

```sh
curl -s "$GATEWAY_BASE/api/whoami-v2"
curl -s "$GATEWAY_BASE/api/jobs/hardware"
curl -s "$GATEWAY_BASE/api/jobs/<namespace>?limit=10"
curl -s "$GATEWAY_BASE/api/jobs/<namespace>/<job_id>"
```
