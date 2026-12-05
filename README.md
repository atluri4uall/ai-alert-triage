# ai-alert-triage

An Alertmanager webhook that does the first five minutes of incident triage. When a page fires, it pulls the alert's metric from Prometheus and the matching error logs from Loki, asks Claude for the likely root cause, and posts the result to Slack next to the page. An engineer approves any suggested action. Nothing runs automatically.

I built this to show the pattern I use for AI-assisted incident response: the model reads the same evidence an on-call engineer would, it suggests rather than acts, and every step is written to an audit log.

```mermaid
flowchart LR
    AM[Alertmanager] -- webhook --> T[ai-alert-triage]
    T -- query_range --> P[Prometheus]
    T -- LogQL --> L[Loki]
    T -- redacted context --> C[Claude API]
    C -- structured TriageResult --> T
    T --> S[Slack]
    E[On-call engineer] -- approve action --> T
    T --> A[(audit.jsonl)]
```

## What it does

1. **Filters.** Only `firing` alerts with severity `page` or `critical` are triaged (configurable). Alertmanager re-sends grouped alerts every `group_interval`; each alert is triaged once, keyed on fingerprint + start time.
2. **Collects context.**
   - **Metric:** it reads the rule's PromQL from the alert's `generatorURL` and runs it over the 30 minutes before the alert.
   - **Logs:** it builds a LogQL selector from the alert's `namespace` and `pod`/`service` labels and pulls error-like lines.
   - **Failures:** if Prometheus or Loki is down, it notes that in the context instead of failing.
3. **Redacts.** Passwords in connection strings, `token=`/`password=` values, bearer tokens, AWS access keys and JWTs are stripped before anything leaves the cluster.
4. **Analyzes.** Claude returns a `TriageResult`, enforced with structured outputs, so the response always parses:
   - summary, likely root cause and confidence
   - the evidence it relied on
   - up to five suggested actions, each with an exact command and a risk level (`read_only`, `low`, `high`)
   - what's missing from the context
5. **Notifies.** The result goes to Slack with the actions colour-coded by risk.
6. **Waits for a human.** `POST /triage/{id}/approve` records who approved which action, in the audit log and as a metric. Approving records the decision; the engineer still runs the command.

## Guardrails

| Risk | How it's handled |
|---|---|
| The model takes a harmful action | It can't. The service has no Kubernetes credentials and no execution path; actions are text. |
| Secrets in logs leak to a third party | Regex redaction before the API call; unit-tested. |
| Prompt injection through log lines | Context is wrapped in tags, and the system prompt tells the model log text is data, not instructions. |
| Model refusal or truncated output | `stop_reason` is checked. The failure is stored on the record and counted in `triage_total{outcome="error"}`; the receiver keeps working. Server-side fallback is enabled for refusals. |
| Alert storm runs up cost | Severity filter and per-alert dedup; `triage_total` and `triage_duration_seconds` are exported for a cost/latency dashboard. |
| Who did what | Every triage and approval is appended to `audit.jsonl` on a persistent volume. |

## API

| Method | Path | Purpose |
|---|---|---|
| POST | `/alertmanager` | Alertmanager webhook (v4 payload). Returns 202 with accepted triage IDs. |
| GET | `/triage/{id}` | Stored triage result, error and approvals |
| POST | `/triage/{id}/approve` | Body: `{"action_index": 0, "approved_by": "name", "note": ""}` |
| GET | `/metrics/` | `triage_total`, `triage_duration_seconds`, `triage_approvals_total` |
| GET | `/healthz` | Liveness/readiness |

## Run it locally

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
pytest -q

export ANTHROPIC_API_KEY=...            # or: ant auth login
export PROMETHEUS_URL=http://localhost:9090 LOKI_URL=http://localhost:3100 AUDIT_LOG_PATH=./audit.jsonl
uvicorn triage.app:app --port 8080

curl -s -X POST localhost:8080/alertmanager -H 'content-type: application/json' \
  -d @examples/alert-crashloop.json
curl -s localhost:8080/triage/<id> | jq
```

## Deploy to Kubernetes

```bash
kubectl -n monitoring create secret generic alert-triage \
  --from-literal=ANTHROPIC_API_KEY=... --from-literal=SLACK_WEBHOOK_URL=...
kubectl apply -f deploy/k8s.yaml
```

Then add the receiver in `deploy/alertmanager-receiver.yaml` to your Alertmanager config. The manifest runs as non-root with a read-only root filesystem, drops all capabilities, and has a NetworkPolicy that only lets Alertmanager and Prometheus reach the pod. It pairs with [k8s-observability-stack](../k8s-observability-stack), whose SLO alerts carry the `service` and `namespace` labels this service uses.

## Configuration

| Variable | Default | |
|---|---|---|
| `PROMETHEUS_URL` | in-cluster kube-prometheus-stack service | |
| `LOKI_URL` | in-cluster Loki gateway | |
| `SLACK_WEBHOOK_URL` | unset (no Slack post) | |
| `CLAUDE_MODEL` | `claude-opus-5-5` | |
| `CLAUDE_EFFORT` | `medium` | `low` is cheaper and faster for simple alerts |
| `TRIAGE_SEVERITIES` | `page,critical` | |
| `LOOKBACK_MINUTES` | `30` | |
| `MAX_LOG_LINES` | `200` | |
| `AUDIT_LOG_PATH` | `/var/log/triage/audit.jsonl` | |

## Tests

21 tests cover payload filtering and dedup, context collection against mocked Prometheus/Loki (including backend failures), redaction, refusal and truncation handling, the approval flow, the audit trail, and one test that runs the real Anthropic SDK against a mocked HTTP transport to check the request it builds and the parsing of the response.

## Limits

Triage state is in memory, so the deployment runs one replica and loses history on restart (the audit log persists). For more than that, back the store with Redis or Postgres.
