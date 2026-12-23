# PromptLayer Self-Hosted Rescue Guide
**Run a Private, Zero-Custody Prompt Registry & Logging Stack on Your Own Equipment**

> **Document status:** Community deployment & migration guide (v1.0 — Verified Build).  
> **Repository:** `https://github.com/tgifriday/self-hosted-promptlayer` (Free and open source, MIT-licensed for the community).

---

## 1. What Happened & Immediate First Steps

On **December 22, 2026**, PromptLayer announced that it is shutting down permanently following a **December 18–19 security incident** in which an attacker stole customer API keys for third-party AI providers and accessed account and workspace information. The PromptLayer dashboard and API are permanently offline.

Complete these two steps **before** setting up replacement infrastructure:

### Step A — Revoke and Rotate Every AI Provider Key
1. Sign in directly to every AI provider whose key you ever stored in PromptLayer (OpenAI, Anthropic, Google/Gemini, Bedrock, etc.).
2. **Revoke** the old keys immediately and issue fresh replacements for your applications.
3. Review usage and billing logs from December 18 onward. If you see unauthorized charges, open a fraud/compromise support ticket with the affected provider immediately and save the ticket reference (PromptLayer noted it can only assist with refund claims after a provider ticket is opened).

### Step B — Request Your PromptLayer Data Export
1. Open `https://www.promptlayer.com/` and submit the **PromptLayer data export and deletion requests** form.
2. Select **Export only** (or **Export first, then delete all my PromptLayer data** if you want deletion after your export is delivered). If you already submitted a request, do not submit it again.
3. For export issues, contact `incident-response@promptlayer.com`. **Never** include API keys, passwords, or payment details in forms or emails.
4. **Windows users:** When your `.zip` export arrives, **do not manually unzip it**. Some files inside the archive contain colons (`:`) in their filenames—such as `request-logs/payloads/id:000000000101.json`—which Windows cannot extract. Our importer reads the `.zip` archive directly.

### Why Self-Host on Your Own Equipment?
Multi-tenant SaaS prompt tools centralize thousands of customers' API keys and prompt IP inside one shared database—making them a high-value target. Running a single-tenant stack on your own server or private network eliminates third-party key custody permanently:
- Your prompt templates, datasets, and request logs never leave your hardware.
- You can run the registry and logger with **zero AI provider keys stored on the server**.
- No vendor shutdown can take your production prompt lookups offline.

---

## 2. Architecture at a Glance

The **PromptLayer Rescue Stack** (`self-hosted-promptlayer`) is a single-tenant Docker Compose deployment designed to run on any Linux VPS, on-prem server, or local workstation.

```text
  Your Application(s)                     Your Server / Private Network (Docker Compose)
  +-----------------------+               +----------------------------------------------------+
  | Calls OpenAI /        |               |  [Optional] Caddy Reverse Proxy (Auto HTTPS)       |
  | Anthropic directly    |               |            |                                       |
  | (keys stay in app!)   |               |            v                                       |
  |                       |  HTTPS/LAN    |  +----------------------------------------------+  |
  | 1. Fetch template  ---+-------------->|  | Rescue API & Web UI                          |  |
  | 2. Log request     ---+-------------->|  |  - Prompt Registry & Release Labels          |  |
  +-----------------------+               |  |  - Request & Trace Logger                    |  |
                                          |  |  - Tables & Eval Runner                      |  |
                                          |  |  - PromptLayer-compatible REST endpoints     |  |
                                          |  +----------------------+-----------------------+  |
                                          |                         |                          |
                                          |                         v                          |
                                          |  +----------------------------------------------+  |
                                          |  | PostgreSQL 16 (Local persistent volume)      |  |
                                          |  +----------------------------------------------+  |
                                          +----------------------------------------------------+
```

### Core Capabilities
| Component | What It Covers |
|---|---|
| **Prompt Registry & Release Labels** | Named prompts and reusable snippets (`@@@snippet@@@`), immutable version history, commit messages, side-by-side diffs, and static release labels (`production`, `staging`, `candidate`) with instant rollback. Preserves both f-string (`{var}`) and Jinja2 (`{{var}}`) syntax. |
| **Request & Trace Logging** | Searchable request history with inputs, outputs, model, latency, token counts, cost, tags, metadata, scores, and trace/span linkage. |
| **Tables & Evaluation Runner** | Dataset sheets, CSV import, computed prompt columns, side-by-side version comparison, and scorecards. |
| **Compatibility REST API** | Implements core PromptLayer routes (`POST`/`GET /prompt-templates/{identifier}`, `GET /prompt-templates/{identifier}/labels`, `POST /prompts/{prompt_id}/label`, `PATCH /prompt-labels/{prompt_label_id}`, `/rest/prompt-templates`, `POST /log-request`) plus unauthenticated `GET /healthz`. |
| **Local PostgreSQL Database** | All state lives in a local Docker volume you control and back up. No external database, ClickHouse cluster, or Kubernetes required. |

### Security Boundary & Zero-Custody Key Model
- **Zero external telemetry:** The stack makes zero outbound calls unless you explicitly enable Playground/Eval model runs.
- **Local-only binding by default:** Ports bind to `127.0.0.1` so nothing is exposed to the public internet by accident.
- **Simple local authentication:** The Web UI signs in with `RESCUE_API_KEY`; REST API calls authenticate with the `X-API-KEY` header (`GET /healthz` is unauthenticated).
- **Two operating modes for provider keys:**
  - **Mode A — Zero-Custody (Recommended):** Store **no** OpenAI/Anthropic/Gemini keys on the rescue server. Your application calls AI providers directly using its own secrets and only uses the rescue server for prompt templates and request logging. Mode A Playground and eval runs stay disabled in the Web UI until a provider key (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `GEMINI_API_KEY`) is set in `.env`.
  - **Mode B — Local Playground/Evals:** Optionally place dedicated, spend-capped provider keys (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, or `GEMINI_API_KEY`) in your local `.env` (or Docker secrets) if your team wants to run prompts and Table evaluations directly from the Web UI. Keys remain strictly on your own disk.

---

## 3. Hardware & Software Requirements

| Tier | CPU | RAM | Disk | OS / Runtime |
|---|---|---|---|---|
| **Minimum** (Registry + Logging, small team) | 2 vCPU | 2 GB | 20 GB SSD | Ubuntu 22.04/24.04 or Debian 12+, Docker Engine 24+, Docker Compose v2 |
| **Recommended** (Active logs + Evals) | 4 vCPU | 4–8 GB | 50–100 GB SSD | Ubuntu 24.04 LTS or Debian 12+, Docker Engine 24+, Docker Compose v2 |
| **Local Testing** (Laptop / Workstation) | 2+ cores | 4 GB allocated | 10 GB free | macOS or Windows with Docker Desktop |

Verify Docker Compose v2 on your host before starting:

```bash
docker --version
docker compose version
```

---

## 4. Step-by-Step Installation on Your Own Equipment

### Step 1 — Prepare the Host & Clone the Repository
Clone the free, MIT-licensed public repository (`https://github.com/tgifriday/self-hosted-promptlayer`) onto your server:

```bash
cd /opt
git clone https://github.com/tgifriday/self-hosted-promptlayer.git
cd self-hosted-promptlayer
```

Verify the expected layout (`docker-compose.yml`, `.env.example`, `Caddyfile`, `clients/`, `scripts/`, `imports/`, `backups/`).

### Step 2 — Configure `.env`
Copy the template and lock down file permissions so only the service user can read secrets:

```bash
cp .env.example .env
chmod 600 .env
```

Generate strong local secrets for API authentication and database credentials:

```bash
echo "RESCUE_API_KEY=plr_$(openssl rand -hex 24)"
echo "AUTH_SECRET=$(openssl rand -hex 32)"
echo "POSTGRES_PASSWORD=$(openssl rand -hex 24)"
```

Edit `.env` with your generated values:

```dotenv
# Network binding: keep 127.0.0.1 for local/reverse-proxy/Tailscale use,
# or set to your private LAN/VPN interface IP. Never bind 0.0.0.0 without TLS + firewall.
BIND_HOST=127.0.0.1
APP_PORT=8080

# Local authentication (Web UI sign-in + REST X-API-KEY header)
RESCUE_API_KEY=plr_<your-generated-api-key>
AUTH_SECRET=<your-generated-auth-secret>

# Local PostgreSQL database
POSTGRES_USER=rescue
POSTGRES_PASSWORD=<your-generated-db-password>
POSTGRES_DB=promptlayer_rescue

# Provider keys — LEAVE BLANK for Mode A (Zero-Custody, recommended).
# Playground and eval runs remain disabled in the UI until at least one key is set.
OPENAI_API_KEY=
ANTHROPIC_API_KEY=
GEMINI_API_KEY=
```

### Step 3 — Start the Stack & Verify Health
Build/pull the containers and start the core stack in the background. Note that the `importer` service uses Compose profile `importer`, so `docker compose up -d` does not start it automatically (you run it on demand in Section 5).

```bash
docker compose up -d
docker compose ps
```

Verify the API and database are healthy (`GET /healthz` is unauthenticated):

```bash
curl -sS http://127.0.0.1:8080/healthz
# Expected: {"status":"ok","db":"connected","mode":"A","provider_keys_configured":false}
```

### Step 4 — Expose Safely (Choose One Option)

#### Option A — Private Network / VPN Only (Recommended)
Keep `BIND_HOST=127.0.0.1` (or your VPN interface) and access the UI and API over **Tailscale**, **WireGuard**, or your internal VPC/LAN. No public ports are opened on your firewall.
- Example with Tailscale Serve (exposes private HTTPS only to your tailnet):
  ```bash
  tailscale serve --bg http://127.0.0.1:8080
  ```

#### Option B — Public HTTPS via Built-in Caddy Proxy
If external cloud applications must reach your server over the internet:
1. Point a DNS `A` record (e.g., `prompts.yourdomain.com`) to your server's IP.
2. Open only TCP ports `80` and `443` in your host firewall (`ufw allow 80,443/tcp`).
3. Set `PUBLIC_DOMAIN=prompts.yourdomain.com` in `.env` and start the TLS profile:
   ```bash
   docker compose --profile tls up -d
   ```
4. The Web UI requires signing in with `RESCUE_API_KEY` (optionally add Basic Auth, Cloudflare Access, or your SSO proxy in front); REST API routes authenticate with `X-API-KEY`.

---

## 5. Importing Your PromptLayer Export

Place your PromptLayer export `.zip` (or CSV/JSON bundle) into the `./imports/` directory without unzipping it:

```bash
cp /path/to/promptlayer-export.zip /opt/self-hosted-promptlayer/imports/
```

Because the `importer` service uses Compose profile `importer`, it does not run during `docker compose up -d`, while `docker compose run --rm importer ...` works directly on demand.

### Step 1 — Run a Dry Run First
Always inspect the export before writing to your database:

```bash
docker compose run --rm importer \
  --dry-run /imports/promptlayer-export.zip
```

The dry run reads both PromptLayer's CSV columns (`prompt_template_json`, `release_labels_json`, `version_id`, including multiline quoted cells) and JSON account-export tables—including colon payload filenames such as `request-logs/payloads/id:000000000101.json`—groups records by `workspace_id` and `prompt_id`, and prints:
- Counts of prompts, versions, release labels, datasets/tables, and request logs per workspace.
- Any malformed rows, conflicts, or unresolved `@@@snippet@@@` references.

### Step 2 — Run the Import (Safe to Re-Run)
If the dry-run counts look right, run the actual import:

```bash
docker compose run --rm importer \
  /imports/promptlayer-export.zip
```

Useful optional flags for large exports:
| Flag | Effect |
|---|---|
| `--only prompts,datasets` | Restrict import to any comma-separated subset of `prompts`, `datasets`, and `logs` (e.g., load prompts/datasets first and historical logs later). |
| `--since 2026-10-01` | Import only request logs on or after the given date. |
| `--workspace <id>` | Filter the import by PromptLayer `workspace_id` when an export contains several workspaces. |
| `--limit 5000` | Cap the number of imported request logs for an initial test pass. |

The importer is **idempotent**: it tracks `version_id` and original request IDs, so re-running after an interruption skips already-imported records rather than creating duplicates.

### What Transfers Cleanly vs. What to Check Manually
- **Prompt templates & versions:** Imported in order from CSV (`prompt_template_json`, `release_labels_json`, `version_id`, multiline quoted cells) and JSON account-export tables, keeping `model_json`, `metadata_json`, chat roles, tools, and commit messages intact. Both `{var}` and `{{var}}` variable syntax are preserved as-is.
- **Release labels:** Restored from `release_labels_json` onto the exact version row. The importer **never** guesses `production` from `is_latest_active`.
- **Snippets:** All prompt and snippet versions are created first, then `is_snippet` and `snippet_references_json` links are wired. Any unresolved `@@@snippet@@@` reference is listed in the import report.
- **Request logs:** Imported with their original timestamps, payloads (including colon-named JSON payload files such as `request-logs/payloads/id:000000000101.json`), token counts, cost, tags, metadata, and scores.
- **Items not bundled by PromptLayer exports:**
  - **Images/audio files:** PromptLayer exports reference media by URL rather than embedding binary files. Download and re-host any media assets you still need.
  - **Workspace users & roles:** Recreate local team accounts/API keys after import.

### Step 3 — Verify in the Web UI
1. Open the local Web UI (`http://127.0.0.1:8080` or your VPN/HTTPS URL) and sign in with `RESCUE_API_KEY`.
2. Check your critical production prompts and confirm the **`production` (or `prod`) release label** points to the exact version your application was serving.
3. Render one prompt with sample variables and verify snippet expansion and output structure.

---

## 6. Updating Your Application Code

To keep provider API keys strictly out of the prompt server, your application should:
1. Fetch the rendered prompt template from your self-hosted rescue server (`POST /prompt-templates/{identifier}` with `X-API-KEY`).
2. Call OpenAI, Anthropic, or Gemini **directly** using your application's own rotated provider key.
3. Post the completed call to your self-hosted logger (`POST /log-request`).

### Verified REST API Compatibility Notes
- **Authentication:** All REST routes require `X-API-KEY: <RESCUE_API_KEY>`, except `GET /healthz` which is unauthenticated.
- **Template rendering (`POST /prompt-templates/{identifier}`):** Always returns `llm_kwargs.messages` and `llm_kwargs.model`, even if `provider` is omitted in the request body.
- **Template & label management routes:** `GET /prompt-templates/{identifier}` (inspect template), `GET /prompt-templates/{identifier}/labels` (list release labels), `POST /prompts/{prompt_id}/label` (assign a label), and `PATCH /prompt-labels/{prompt_label_id}` (move/update a label).
- **Request logging (`POST /log-request`):** Accepts both unix timestamps and ISO-8601 timestamps for `request_start_time` / `request_end_time`, and accepts `cost` as an alias for `price`.

### Python — Fetching a Template & Calling Your Provider Directly

**Before (PromptLayer SDK — `pl.run` or `pl.templates.get`):**
```python
from promptlayer import PromptLayer

pl = PromptLayer()  # used PROMPTLAYER_API_KEY
response = pl.run(
    prompt_name="support-reply",
    prompt_release_label="prod",
    input_variables={"customer_message": text},
    tags=["support"],
    metadata={"channel": "email"},
)
```

**After (Self-Hosted Rescue API + Direct Provider Call):**
```python
import os, time, httpx
from openai import OpenAI

RESCUE_URL = os.environ["RESCUE_BASE_URL"]   # e.g. https://prompts.internal
RESCUE_KEY = os.environ["RESCUE_API_KEY"]
openai_client = OpenAI()                     # uses rotated OPENAI_API_KEY locally

def support_reply(text: str) -> str:
    # 1. Fetch rendered template by release label from your own server
    tpl = httpx.post(
        f"{RESCUE_URL}/prompt-templates/support-reply",
        headers={"X-API-KEY": RESCUE_KEY},
        json={"label": "prod", "input_variables": {"customer_message": text}},
        timeout=5.0,
    ).raise_for_status().json()

    messages = tpl["llm_kwargs"]["messages"]
    model = tpl["llm_kwargs"].get("model", "gpt-4o-mini")

    # 2. Call the AI provider directly (provider key never touches the prompt server)
    t0 = time.time()
    resp = openai_client.chat.completions.create(model=model, messages=messages)
    t1 = time.time()

    # 3. Log the request back to your self-hosted server (unix or ISO-8601 timestamps; price or cost)
    httpx.post(
        f"{RESCUE_URL}/log-request",
        headers={"X-API-KEY": RESCUE_KEY},
        json={
            "provider": "openai",
            "model": model,
            "input": {"type": "chat", "messages": messages},
            "output": {"type": "chat", "messages": [resp.choices[0].message.model_dump()]},
            "request_start_time": t0,
            "request_end_time": t1,
            "prompt_name": "support-reply",
            "prompt_version_number": tpl["version"],
            "prompt_input_variables": {"customer_message": text},
            "input_tokens": resp.usage.prompt_tokens,
            "output_tokens": resp.usage.completion_tokens,
            "tags": ["support"],
            "metadata": {"channel": "email"},
        },
        timeout=3.0,
    )
    return resp.choices[0].message.content
```

*(A thin drop-in Python helper client is included in the repository at `clients/python/rescue_client.py` to reduce this to two lines per call site.)*

### TypeScript / REST — Fetching & Logging

```typescript
const RESCUE_URL = process.env.RESCUE_BASE_URL!;
const RESCUE_KEY = process.env.RESCUE_API_KEY!;

const tplRes = await fetch(`${RESCUE_URL}/prompt-templates/support-reply`, {
  method: "POST",
  headers: { "Content-Type": "application/json", "X-API-KEY": RESCUE_KEY },
  body: JSON.stringify({
    label: "prod",
    input_variables: { customer_message: text },
  }),
});
if (!tplRes.ok) throw new Error(`Template fetch failed: ${tplRes.status}`);
const tpl = await tplRes.json();
// tpl.llm_kwargs.messages and tpl.llm_kwargs.model are always returned (even if provider is omitted).
// Pass them to your OpenAI / Anthropic SDK client, then POST the result to `${RESCUE_URL}/log-request`.
```

*(A TypeScript helper client is also included in the repository at `clients/typescript/rescueClient.ts`.)*

### Production Cutover Smoke-Test Checklist
- [ ] Old `PROMPTLAYER_API_KEY` and `promptlayer` SDK imports removed from the codebase.
- [ ] Rotated AI provider keys verified in application environment.
- [ ] Staging request fetches the exact `prod` prompt version and renders all variables cleanly.
- [ ] Completed call appears in local **Request Logs** with expected model, latency, tokens, and tags.
- [ ] Application fails gracefully (e.g., cached fallback or explicit error) if the logging call times out.

---

## 7. Day-2 Operations: Backups, Upgrades & Key Hygiene

### Automated Nightly Backups & Restore
The repository includes `scripts/backup.sh` and `scripts/restore.sh` for repeatable PostgreSQL dumps and restores. Add a daily cron job (`crontab -e`) to dump PostgreSQL to compressed local files in `./backups/` and retain 14 days of history (sync `./backups/` off-host to S3, B2, or your NAS):

```bash
# Run daily at 02:15 local server time
15 2 * * * cd /opt/self-hosted-promptlayer && ./scripts/backup.sh && \
  find ./backups -name '*.sql.gz' -mtime +14 -delete
```

**Test your restore once before relying on it:**
```bash
cd /opt/self-hosted-promptlayer
./scripts/restore.sh ./backups/rescue-2026-12-23.sql.gz
```

### Clean Upgrades
```bash
cd /opt/self-hosted-promptlayer
# 1. Take an on-demand backup first
./scripts/backup.sh
# 2. Pull updated config/images and restart
git pull && docker compose pull && docker compose up -d
# 3. Verify health
curl -sS http://127.0.0.1:8080/healthz
```

### Ongoing API-Key Hygiene
- **Never commit `.env`** to version control; keep permissions at `600`.
- **Separate keys by environment** (dev, staging, prod) and set hard monthly spend caps and anomaly alerts at every AI provider.
- **Rotate `RESCUE_API_KEY`** whenever a team member leaves or a CI runner is replaced.
- **Keep the server patched:** Enable unattended security updates on your Linux host and keep Docker Engine current.

