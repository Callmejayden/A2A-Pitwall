# Backend

The backend runs agents through a replaceable model adapter. Pitwall's simulation uses its own frontend runner.

| Module | Responsibility |
| --- | --- |
| `agent_runtime/contracts.py` | Provider interface, messages, tools, skills, and runtime error types |
| `agent_runtime/runner.py` | One prompt turn with bounded tool calls, cancellation checks, and metadata-only traces |
| `backend/integrations/ollama.py` | Translation between the runtime and Ollama's chat API |
| `backend/schemas.py` | Pydantic request/response models, identifier patterns, and graph size bounds |
| `backend/models.py` | Read-only `/api/ollama/models` inventory endpoint for local Ollama |
| `backend/harnesses.py` | HTTP validation, in-memory agent instances, and request traces |
| `backend/extensions.py` | Default tool and skill registrations |
| `backend/main.py` | Composition root with loopback `Host`/`Origin` and JSON `Content-Type` guards. `create_app(provider=…, tools=…, skills=…)` accepts replacements and only mounts `/api/ollama/models` by default when `provider is None`. |

The core runtime uses the Python standard library. Reuse it by passing a provider and an `AgentConfig` to `run_agent`. The CLI under `harness/` can still send a plain Ollama prompt directly. By default, the API only accepts loopback `Host` headers (`127.0.0.1`, `localhost`, `[::1]`), rejects non-loopback `Origin` headers with `403`, and requires `application/json` on `PUT`/`POST` requests (`415`).

## Enable an extension

Start the API using the [main README](../README.md). List registered extensions with:

```sh
curl http://127.0.0.1:8010/api/extensions
```

The following instance opts into the reusable `text_stats` tool and the `concise-response` skill. Replace `MODEL_TAG` with an installed Ollama model that supports tools.

```sh
curl -X PUT http://127.0.0.1:8010/api/harnesses/example \
  -H 'Content-Type: application/json' \
  -d '{"model":"MODEL_TAG","graph":{"nodes":[{"id":"example","name":"Text assistant","role":"","description":""}],"edges":[]},"tools":["text_stats"],"skills":["concise-response"]}'

curl http://127.0.0.1:8010/api/harnesses/example/prompt \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"Use text_stats to count the words in: Ready for review."}'

curl http://127.0.0.1:8010/api/harnesses/example/trace
```

New instances start with no enabled extensions. Omit `tools` or `skills` to retain existing selections on update, or pass an empty array to clear that selection. The setup canvas continues to show MCP and tool plans. Active extensions are managed through the API.

To add a tool, register a named callable and its JSON Schema in the app composition. The handler validates its own arguments, returns a JSON-serializable result, and sets timeouts for any external operation. To add a skill, register a name, description, and trusted instruction text. You can load the text from a local Markdown file at startup. Skills supply context while tool permissions come from the agent's explicit allowlist.

The runtime caps tool calls at four per prompt and passes the remaining run time to the model adapter. Traces record tool names and stages. They omit prompts, tool arguments, tool results, and replies. MCP transport and automatic skill or tool discovery are future integrations.

Run the runtime checks from the project root.

```sh
python3 -m unittest discover -s tests -v
```
