# Nodal development guidelines

- Put Codex changes on the Git branch `AI_ToBeREviewed`. Keep the default branch untouched.

- Keep the browser-only Pitwall demo independent of the optional API bridge and Ollama runtime. Ask before making major scope or stack changes.
- Keep configured topology separate from runtime activity. The frontend edits and visualizes the graph. Future production execution state belongs to the backend.
- Keep Pitwall sample data out of reusable agent UI. Keep agents portable across model providers and frameworks. Prefer the public React Flow package and dependencies compatible with commercial distribution.
- Label simulated runs clearly. Drive status and animations from execution events. Keep simulations bounded.
- Treat future agent cards, messages, and endpoints as untrusted. Never commit secrets, execute arbitrary shell commands from agent data, or publish a local service without explicit approval. Plan endpoint protections, execution limits, and sensitive-data redaction before integrating real agents.
- Explain significant dependencies and architectural decisions. Keep changes small and readable, and capture unresolved questions when they affect the implementation.
- Run `npm run check` and `npm run build` from `frontend` for editor changes. Verify affected interactions in a browser.

- Use Find Skills when starting a milestone or tackling unfamiliar work. Search by the specific task and review relevant guidance before use.
