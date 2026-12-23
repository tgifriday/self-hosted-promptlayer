# PromptLayer Self-Hosted Rescue

Free, open-source, self-hosted prompt registry, release labels, request logging, and dataset evals for teams leaving PromptLayer. Run it on your own Linux VPS, homelab, or on-prem hardware with Docker Compose.

Source: [https://github.com/tgifriday/self-hosted-promptlayer.git](https://github.com/tgifriday/self-hosted-promptlayer.git)

```bash
git clone https://github.com/tgifriday/self-hosted-promptlayer.git
cd self-hosted-promptlayer
```

This is a community project. You run it on your own equipment.

Community deployment guide: [docs/SELF_HOSTED_GUIDE.md](docs/SELF_HOSTED_GUIDE.md) · [PDF](docs/PromptLayer-Self-Hosted-Rescue-Guide.pdf)

## What you get

- PromptLayer-compatible REST endpoints (`X-API-KEY`)
- Immutable prompt versions, snippets (`@@@name@@@`), and release labels
- Request logs with tokens, cost, tags, metadata, and latency
- Idempotent importer for PromptLayer `.zip` exports, including Windows-unsafe `:` filenames
- Lightweight web UI for registry, diffs, label promotion, logs, and evals
- Mode A (default): zero AI provider keys on the server
- Mode B (optional): local spend-capped keys for Playground and eval runs

## Quickstart

```bash
cp .env.example .env
chmod 600 .env
# Fill RESCUE_API_KEY, AUTH_SECRET, and POSTGRES_PASSWORD with generated values:
#   openssl rand -hex 24
docker compose up -d
docker compose ps
curl -sS http://127.0.0.1:8080/healthz
# {"status":"ok","db":"connected",...}
```

Open `http://127.0.0.1:8080` and sign in with `RESCUE_API_KEY`.

HTTP binds to `127.0.0.1` by default. Reach it over Tailscale, WireGuard, or a private LAN. For public HTTPS:

```bash
# Set PUBLIC_DOMAIN in .env, open TCP 80/443, then:
docker compose --profile tls up -d
```

## Import a PromptLayer export

Do not unzip the archive on Windows. Some payload files contain `:` in the filename. The importer reads the `.zip` directly.

```bash
cp /path/to/promptlayer-export.zip ./imports/

docker compose run --rm importer \
  --dry-run /imports/promptlayer-export.zip

docker compose run --rm importer \
  /imports/promptlayer-export.zip
```

Useful flags:

| Flag | Effect |
|---|---|
| `--dry-run` | Parse and report; write nothing |
| `--only prompts,datasets` | Import a subset (`prompts`, `datasets`, `logs`) |
| `--since 2026-10-01` | Request logs on or after this date |
| `--workspace <id>` | One PromptLayer workspace |
| `--limit 5000` | Cap imported request logs |

The importer is idempotent on `version_id` and original request IDs. Release labels are restored from `release_labels_json` onto the exact version row. `production` is never inferred from `is_latest_active`. Snippet references are resolved after every version exists; unresolved `@@@snippet@@@` names and unbundled media URLs are listed in the summary.

## Application cutover

1. Fetch the rendered template from this server: `POST /prompt-templates/{identifier}`
2. Call OpenAI, Anthropic, or Gemini from your application with your rotated provider key
3. Log the completed call: `POST /log-request`

Helper clients:

- `clients/python/rescue_client.py` — requires `httpx` (`pip install httpx`)
- `clients/typescript/rescueClient.ts` — run with `tsx`, compile with `tsc`, or execute with Node `--experimental-strip-types`

### Python

```bash
pip install httpx
```

```python
from clients.python.rescue_client import RescueClient

client = RescueClient()  # RESCUE_BASE_URL + RESCUE_API_KEY
tpl = client.get_template(
    "support-reply",
    label="prod",
    input_variables={"customer_message": text},
)
messages = tpl["llm_kwargs"]["messages"]
model = tpl["llm_kwargs"].get("model", "gpt-4o-mini")
```

### TypeScript

```bash
# Node 22+ can strip types directly:
node --experimental-strip-types --input-type=module -e 'import { RescueClient } from "./clients/typescript/rescueClient.ts"; console.log(typeof RescueClient)'

# Or use tsx / tsc:
npx tsx your-cutover-script.ts
```

```typescript
import { RescueClient } from "./clients/typescript/rescueClient.ts";

const client = new RescueClient(); // RESCUE_BASE_URL + RESCUE_API_KEY
const published = await client.publish(
  "support-reply",
  {
    type: "chat",
    template_format: "f-string",
    messages: [{ role: "user", content: [{ type: "text", text: "{customer_message}" }] }],
    input_variables: ["customer_message"],
  },
  { commit_message: "cutover", release_labels: ["prod"] },
);
const tpl = await client.getTemplate("support-reply", {
  label: "prod",
  input_variables: { customer_message: text },
});
```

### REST

```bash
curl -sS http://127.0.0.1:8080/prompt-templates/support-reply \
  -H "X-API-KEY: $RESCUE_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"label":"prod","input_variables":{"customer_message":"hello"}}'
```

## Core endpoints

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/healthz` | DB connectivity. Unauthenticated. |
| `POST` | `/prompt-templates/{identifier}` | Fetch by name/id, optional `label` or `version`, render variables |
| `GET` | `/prompt-templates/{identifier}` | Raw template (`resolve_snippets`, `include_llm_kwargs`) |
| `POST` | `/rest/prompt-templates` | Publish a new version and optional release labels |
| `POST` | `/log-request` | Log an LLM call from your application |
| `GET` | `/prompt-templates/{identifier}/labels` | List release labels |
| `POST` | `/prompts/{prompt_id}/label` | Create or move a label |
| `PATCH` | `/prompt-labels/{prompt_label_id}` | Move a label to another version |

`POST /prompt-templates/{identifier}` always returns `llm_kwargs.messages` so the cutover examples can pass messages straight to a provider SDK.

## Backups

```bash
scripts/backup.sh
# cron example:
# 15 2 * * * cd /opt/self-hosted-promptlayer && scripts/backup.sh
```

Restore:

```bash
scripts/restore.sh backups/rescue-2026-12-23.sql.gz
```

## Tests

Tests need PostgreSQL 16. Pass `DATABASE_URL` for any reachable instance, or run against the Compose stack. Compose does not publish port `5432`, and a generated `.env` password will not match the fixture default `rescue:rescue@127.0.0.1:5432`. Use a dedicated test database so `pytest` does not truncate live registry data.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Option A: any PostgreSQL 16 you can reach
# export DATABASE_URL=postgresql+psycopg://USER:PASSWORD@HOST:5432/promptlayer_rescue_test

# Option B: the Compose stack
docker compose up -d
set -a; source .env; set +a
docker compose exec -T db createdb -U "$POSTGRES_USER" promptlayer_rescue_test || true

# Run pytest on the Compose network so the unpublished db hostname resolves:
NET=$(docker inspect -f '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{end}}' "$(docker compose ps -q db)")
docker run --rm --network "$NET" -v "$PWD:/src" -w /src \
  -e DATABASE_URL="postgresql+psycopg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@db:5432/promptlayer_rescue_test" \
  -e RESCUE_API_KEY=plr_test_key \
  -e AUTH_SECRET=test-auth-secret \
  python:3.12-slim bash -lc "pip install -q -r requirements.txt && pytest -q"
```

`tests/conftest.py` authenticates with `RESCUE_API_KEY=plr_test_key`. Override that value when your shell has already loaded the live `.env` key.

## Security notes

- Keep `.env` at mode `600` and out of git
- Mode A stores no provider keys on this server
- Rotate `RESCUE_API_KEY` when people or CI runners change
- Put TLS or a private overlay network in front of any non-localhost bind

## License

MIT. See [LICENSE](LICENSE). Copyright (c) 2026 Scott Howell / TGIFriday.com, Inc.
