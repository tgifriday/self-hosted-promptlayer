# Guide sync notes

These are the small contract details the customer guide should mention so the published guide and this repository match.

1. `GET /healthz` is unauthenticated and returns `status` and `db`. It also includes `mode` (`A` or `B`) and `provider_keys_configured`.
2. `POST /prompt-templates/{identifier}` always includes `llm_kwargs` with `model` and OpenAI-style `messages`, even when `provider` is omitted. The guide's cutover example depends on this.
3. `/log-request` accepts unix timestamps (as in the guide's Python example) and ISO-8601 timestamps. `cost` is accepted as an alias for `price`.
4. The importer service is on Compose profile `importer` so `docker compose up -d` does not start it. `docker compose run --rm importer ...` still works and matches the guide.
5. `--only` accepts `prompts`, `datasets`, and `logs`. The guide's `prompts,datasets` example is valid.
6. `--workspace` filters by PromptLayer `workspace_id`.
7. The importer reads both the CSV column contract in the guide (`prompt_template_json`, `release_labels_json`, `version_id`, multiline quoted cells) and JSON account-export tables, including colon payload names such as `request-logs/payloads/id:000000000101.json`.
8. The web UI signs in with `RESCUE_API_KEY`. REST calls continue to use the `X-API-KEY` header.
9. Mode A eval and playground runs return a clear gate until a provider key is set in `.env`.
