# Ollama harness

The Python CLI sends a single, non-streaming text prompt to Ollama on `127.0.0.1:11434` and prints the assistant's reply. It uses the standard library and runs independently of the Pitwall demo.

With Ollama running locally, check your installed models with `ollama list`. From the Nodal project root, replace `MODEL_TAG` with a tag from that list.

```sh
python3 harness/ollama_harness.py --model MODEL_TAG "Summarize the purpose of a race engineer in one sentence."
```

## A2A placeholders

The `a2a/` folder contains an Agent Card and a JSON-RPC `message/send` request template for A2A 0.3. The card's loopback URL is an example future endpoint. A future adapter can parse a text part, call `chat(model, prompt)`, and wrap the reply in an A2A agent message. The harness currently runs as a CLI, and the templates are reference files. [A2A 0.3 specification](https://a2a-protocol.org/v0.3.0/specification/)
