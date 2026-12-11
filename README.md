# Nodal

Nodal is a visual workspace for designing multi-agent networks and inspecting what happens during a run. The **Pitwall** demo uses a simulated racing pit crew, and the **Graph editor** lets you build and save a network from scratch. The local harness runs in its own browser page or within Pitwall and the Graph editor. Live prompts use the optional Ollama bridge.

## Start here

Use Node.js 22.12+ or Node.js 24 with npm.

```sh
cd frontend
npm ci
npm run dev
```

Open the URL printed by Vite, usually `http://localhost:5173`.

| Route | What to try |
| --- | --- |
| `/` | Click **Run demo** with the Race Engineer selected. Watch the two specialists review the driver's request, then read the fuel recommendation and the replies behind it. |
| `/workflows.html` | Run three live A2A workflows and inspect each exchange. Start the workflow host below. |
| `/editor.html` | Click **Add agent** twice, connect the right handle of one agent to the left handle of the other, and edit either in the inspector. Reload to verify local persistence. |
| `/harness.html` | Create an instance for a standalone local assistant, send a prompt, and inspect its trace. Start the API bridge first, and start Ollama for inference. |

Pitwall and the editor save their graphs separately in browser storage. Both work with only the frontend running. Open an agent’s setup canvas and select **Ollama model** when you want to use the bridge.

## Three live A2A workflows

With Python 3.11+ and uv, start the workflow host from the repository root in a separate terminal. Keep the frontend Vite development server running and open **Workflows**.

```sh
uv run --with-requirements examples/workflows/requirements.txt uvicorn examples.workflows.server:app --host 127.0.0.1 --port 8011
```

| Demo | What to inspect in the exchange timeline |
| --- | --- |
| Sequential handoff | Intake forwards a brief. The editor normalizes it and sends the edited text to the publisher. Match each reply to its request ID. |
| Coordinator and specialist | Switch between fuel and pace. The engineer contacts the selected specialist and returns its finding. |
| Parallel analysis | The race desk sends both requests before either reply arrives and combines both results into the stint report. |

For a walkthrough, start with the result above the timeline. Click **Inspect exchange** on a message to isolate its send, receipt, and reply, including the measured round-trip time. **Show all events** returns to the full run.

The agents have separate HTTP endpoints and Agent Cards on one localhost process. The official A2A Python SDK serves JSON-RPC `message/send` requests. The examples use deterministic handlers, fixed destinations, and one in-memory run context per execution. They work independently of Ollama, the harness bridge, and the Pitwall simulation. The static frontend needs a reverse proxy for `/api/workflows` if served outside Vite. Run `python3 -m examples.workflows.verify` against the local host to check all three workflows.

## One-minute demo

Open Pitwall and leave the Race Engineer selected. The driver asks whether the car can stay out for five more laps. Click **Run demo** and point to the two active links as the engineer delegates the request. When the run completes, read the recommendation with its evidence. With 11.4 L remaining at 2.5 L per lap, the sample supports four complete laps. The telemetry reply adds lap-time context.

Read the **Run evidence** timeline to show who sent, reviewed, and replied, with elapsed time from the start of the run. Select a node or edge to show that the network is editable. The Pitwall run uses deterministic sample data. The separate Ollama harness can send real single-agent prompts when a local model is available. Pitwall itself uses simulated dispatch. The Workflows page demonstrates live A2A messaging between fixed endpoints.

## Set up an agent

1. Select an agent and click **Open agent setup** in the inspector, or double-click its card. **Back to network** returns to the main graph. The setup URL reopens the same agent in a browser that has that workspace.
2. Select a node on the canvas or use **Setup resources**. Open **agent.md** to draft instructions. The draft is browser-local.
3. Select **Ollama model**, choose from **Installed models** or enter a tag manually, then click **Create harness** or **Update harness**. This applies the model and current instructions to the live instance. Send a test prompt to inspect the reply and request trace. If you edit the model or instructions later, the panel shows the applied model and asks you to update the harness before testing again.
4. Add and name MCP servers and tools under **Setup resources**. Set a tool's source in the inspector or connect a server's output handle to the tool's input handle. Connecting the agent directly makes it a direct tool plan.

Each agent has a separate draft for its model, instructions, and resources. Graph positions are saved separately from those settings. MCP and tools are configuration only. The app does not contact MCP endpoints, discover tools, or execute tool plans.

## Module boundaries

| Folder | Responsibility and inputs | Dependencies |
| --- | --- | --- |
| [`frontend/src/workspace/`](frontend/src/workspace/) | Graph editor, inspector, and persistence. `createWorkspace` accepts a storage key and optional initial graph. `Editor` accepts that store and optional UI extensions. | React, React Flow, Zustand, Lucide |
| [`frontend/src/pitwall/`](frontend/src/pitwall/) | Sample graph, deterministic runner, and activity panel. `simulation.getState().run(graph, startId)` consumes plain node and edge data. The fixtures and runner can load in Node without React Flow. | React, `@xyflow/react`, Zustand, Lucide, `frontend/src/workspace/`, `frontend/src/agent-setup/` (for the UI shell) |
| [`frontend/src/agent-setup/`](frontend/src/agent-setup/) | Per-agent setup canvas, browser-local configuration, and an adapter to the Ollama harness. Both network editors load this module when an agent setup opens. | React, React Flow, Zustand, Lucide, `frontend/src/harness/` |
| [`frontend/src/harness/`](frontend/src/harness/) | Model form and request trace. `HarnessPanel` takes an agent ID and a function that supplies the graph snapshot. It talks to the HTTP API. | React, Lucide, browser Fetch API |
| [`agent_runtime/`](agent_runtime/) | Provider-agnostic prompt execution, explicit tool calls, and skills. | Python standard library |
| [`backend/`](backend/) | Local API, validated graph snapshots, harness instances, and request traces. It connects the runtime to Ollama through the provider adapter and can run with the frontend stopped. | FastAPI, Pydantic, Uvicorn, `agent_runtime/`, Python harness |
| [`harness/`](harness/) | Ollama HTTP client and CLI, plus A2A reference templates. | Python standard library and a local Ollama service for inference |

[`frontend/src/pitwall/PitwallApp.tsx`](frontend/src/pitwall/PitwallApp.tsx) connects the Pitwall modules. The [editor entry point](frontend/src/workspace/standalone.tsx) loads the graph editor. The [harness entry point](frontend/src/harness/standalone.tsx) supplies its own one-agent snapshot and uses the API directly. React DOM mounts each page, Vite serves and builds them, and TypeScript checks them. Styling uses plain CSS. The manifests are [`frontend/package.json`](frontend/package.json) and [`backend/requirements.txt`](backend/requirements.txt).

## Run the simulator directly

With Node.js 24 and the frontend dependencies installed, run from the project root.

```sh
node --input-type=module - <<'JS'
import { pitwall } from './frontend/src/pitwall/fixtures.ts'
import { simulation } from './frontend/src/pitwall/simulation.ts'

await simulation.getState().run(pitwall, 'engineer')
console.log(simulation.getState().summary)
JS
```

## Run Ollama directly

With Ollama running on the same machine, use `ollama list` to get an installed model tag. From the project root, replace `MODEL_TAG` in this command.

```sh
python3 harness/ollama_harness.py --model MODEL_TAG "Summarize the role of a race engineer."
```

The CLI makes a single non-streaming request to `127.0.0.1:11434`. See the [harness README](harness/README.md) for the A2A template details.

## Run the API bridge

From the project root, with Python 3.10+ and [uv](https://docs.astral.sh/uv/) available:

```sh
uv venv
uv pip install -r backend/requirements.txt
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8010
```

Check the bridge independently with `curl http://127.0.0.1:8010/api/health`. The read-only `/api/ollama/models` endpoint lists installed tags from local Ollama. The model panel can refresh this list and keeps manual entry available when the list is unavailable. Instance routes live under `/api/harnesses/{node_id}`. The bridge can configure instances independently of Ollama, and sending a live prompt requires Ollama and the selected model.

Use **Local harness** for a standalone assistant, or open an agent's setup graph and select **Ollama model**. Enter a model tag and click **Create harness**. Vite forwards `/api` to the local bridge. Use **Update harness** after editing the agent or its connections. Each prompt starts a fresh chat turn, and restarting the bridge clears instances and traces.

The harness panel shows the latest request ID, status, HTTP result, timing, and the functions that handled the request. The trace omits prompt and reply contents. Agent details provide Ollama context, and outgoing graph links are shown for reference. The harness bridge does not dispatch to external A2A agents.

The backend also supports opt-in tools and skills through the agent runtime. List registrations at `GET /api/extensions`, then select them when creating or updating a harness. See the [backend guide](backend/README.md) for a working API example and how to substitute a model adapter or register your own extensions.

## Verify changes

- Run `npm run check` and `npm run build` in `frontend/`. The production build emits `index.html`, `editor.html`, `harness.html`, and `workflows.html`.
- Rehearse Pitwall and edit a graph on `/editor.html` with the bridge stopped. Confirm both pages work and their saved graphs are separate.
- Open `/harness.html` directly with the bridge running and create or remove an instance.
- Run `python3 -m unittest discover -s tests -v` from the project root to verify runtime behavior.
- Check `/api/health` with the frontend stopped. Use the standalone CLI to check Ollama independently of the bridge.

## References

- [React Flow source](https://github.com/xyflow/xyflow) and [custom nodes example](https://reactflow.dev/examples/nodes/custom-node)
- [Find Skills](https://github.com/vercel-labs/skills) (`find-skills`), [Code Review](https://github.com/mattpocock/skills) (`code-review`), and [Design Taste Frontend](https://github.com/Leonxlnx/taste-skill) (`design-taste-frontend`)

## Team workspace pilot

Employees open **Team workspace**, enter a task, and choose one to three agents per step. Agents in the same step work in parallel. The next step receives their combined replies. Enter a phrase under **Only run when the input contains** to skip that step unless the preceding result contains the phrase. Save named workflows in this browser. Run history is visible for the current task.

Start the frontend and workflow host as described above. An administrator can register an existing instruction file with the host environment’s Python before restarting the host:

```sh
python -m team_workspace.agents cli-writer --adapter ollama --model llama3.2 --instructions /path/to/AGENTS.md
```

Use an installed model tag. For Claude Code, Codex or Antigravity, select adapter `claude`, `codex` or `antigravity` and add `--executable` with the installed CLI name. Codex uses its Ollama local provider. Claude Code and Antigravity use their configured providers and credentials. Their native installations must support headless operation.

For a custom executable, select `--adapter json`. It receives one JSON object on stdin with prompt, instructions, model, selected skill texts, tool names and MCP configurations, and returns plain text on stdout. Register only trusted programs. Registrations live under `~/.nodal-team` (override with `NODAL_TEAM_HOME`).

Optionally pass `--resources resources.json` when registering. For a direct Ollama agent the following example exposes a skill file and a tool served by an existing streamable HTTP MCP server. Replace these example paths and names with actual resources.

```json
{"skills":{"briefing":"skills/briefing/SKILL.md"},"mcp":{"reports":{"url":"http://127.0.0.1:8100/mcp"}},"tools":["reports__lookup_report"]}
```

Choose the agent under **Manage connected agents**. **Save instruction file** writes directly to the registered file. **Apply model and resources** sets the next invocation’s configuration. Codex and Antigravity use native CLI-managed MCP and tool settings; use the Ollama or JSON adapter for Nodal-managed selections. The pilot is single-user and local. Anyone with access to that workspace can change its connected agents.

### Build a pipeline together

Open **Team workspace** and select **Sequential handoff**, **Coordinator and specialist**, or **Parallel team review**. Replace the sample agents with your connected harnesses. For routing, enter a phrase and choose a fallback agent. For parallel work, select up to three agents in one step. Each gets the same input; their individual replies appear side by side and the next step receives all of them.

**Save to team library** stores the pipeline on the workflow host for other browsers using that host. **Save workflow** keeps a personal browser copy. Concurrent team edits are checked when saving. All users of the same local workspace have equal editing access. Applying an agent model takes effect on its next invocation.

For Muse or another desktop harness, register a trusted headless wrapper using the JSON adapter if the product exposes a supported CLI or API. Nodal does not operate desktop app windows.

Use **Check saved setup** in **Manage connected agents** to verify the instruction file and selected skills. The check also looks for the saved model in local Ollama or checks that the registered CLI executable and working directory are available. A workflow run verifies provider access and actual replies.

Use **Download workflow file** to share the task text, agent IDs, and steps with another Nodal installation. **Import workflow file** opens those settings as a draft. Replace any unavailable agents before running it. The file contains the workflow definition and task text, so review both before sharing.

Use **Test this agent** to send one prompt with the saved model, instructions, and resources. This leaves your workflow draft open so you can continue building it after checking the reply.

### Start the local workspace

Build the browser interface once from the repository root. Rebuild after updating the frontend.

```sh
npm --prefix frontend ci
npm --prefix frontend run build
```

Start Nodal in one terminal. The launcher serves the built pages, the A2A workflow API and the Ollama bridge on the same localhost port. Use it in place of the separate development servers.

```sh
uv run --with-requirements examples/workflows/requirements.txt --with-requirements backend/requirements.txt python -m team_workspace.launch
```

Open **Team workspace** at `http://127.0.0.1:8011/team.html`. Try **Parallel team review** and **Run workflow** to see two sample agents respond. For a live model, start Ollama separately and connect an agent. The workspace is reachable from browsers on the machine running the launcher.

To create a direct Ollama agent in the browser, open **Manage connected agents** and expand **Add a local Ollama agent**. Choose a lowercase name with hyphens, enter an installed model tag, and add instructions. Nodal saves the new agent’s own `agent.md` under its local workspace directory and makes the agent available to workflows immediately.

Set `NODAL_OLLAMA_RESOURCES` to the path of the host’s resources JSON before starting Nodal to make those options available to new browser-created Ollama agents. New agents start with every resource turned off. Choose what they need in the agent settings, then click **Apply model and resources**. Existing registrations keep their saved resource lists.
