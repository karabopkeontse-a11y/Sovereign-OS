# SovereignOS open-weight model catalogue and routing policy

This catalogue is a routing and capability reference, not a promise that every model is installed, online, free of rate limits, or appropriate for every task.

## Hosted open-weight options

| Model | Use | Availability and cost | SovereignOS policy |
|---|---|---|---|
| Recursive Flint 1.1 | Coding-agent work: repository investigation, bug fixing, implementation and tests. Open-weight MoE with about 2.5B active parameters out of 39.8B total; advertised 262K context. | OpenRouter lists `recursive/flint-v1.1:free` at zero token price. Free endpoints are rate-limited and may be unavailable. | Included as a fallback candidate when an OpenRouter key is configured. It is not treated as guaranteed capacity; normal cooldown and response-quality fallback rules apply. |
| Qwen4 35B A3B | Multimodal coding, tool-driven agents and longer knowledge work. Open-weight MoE with 3B active / 35B total parameters and a listed 1M context window. | OpenRouter lists `qwen/qwen4-35b-a3b` as paid; published pricing is $0.024/M input and $0.144/M output tokens. | Not activated by default. Requires `SOVEREIGN_ENABLE_PAID_OPENROUTER=true` plus an OpenRouter key. Keep existing Qwen/Groq/SambaNova candidates; this is an additional option, not a replacement. |

"Open-weight" is used deliberately. It does not automatically mean an OSI-approved open-source license. Check each model's licence and provider terms before redistribution or commercial deployment.

## Local inference options

SovereignOS supports explicitly configured loopback OpenAI-compatible servers:

- Ollama: `OLLAMA_MODEL`, optional comma-separated `OLLAMA_FALLBACK_MODELS`, and `OLLAMA_BASE_URL` (default `http://localhost:11434/v1`).
- llama.cpp server: `LLAMACPP_MODEL` and `LLAMACPP_BASE_URL`.
- LocalAI: `LOCALAI_MODEL` and `LOCALAI_BASE_URL`.
- vLLM: `VLLM_MODEL` and `VLLM_BASE_URL`.

Only loopback endpoints are registered as local/offline. Remote endpoints must be routed through an explicitly consented cloud provider. SovereignOS does not download models, start runtimes or silently install dependencies.

Example Ollama configuration after the runtime and models have been deliberately installed:

```dotenv
OLLAMA_MODEL=qwen3:0.6b
OLLAMA_FALLBACK_MODELS=llama3.2:1b,gemma2:2b
OLLAMA_BASE_URL=http://localhost:11434/v1
SOVEREIGN_MODEL_ORDER=ollama,llamacpp,localai,vllm,groq,openrouter,cloudflare,zai,sambanova,nvidia
```

The model names above are examples. A candidate is only usable if that exact model is already available in the configured local server and can complete a real request.

## Hardware policy

The current reference desktop for this project is a Windows 11 machine with 4 GB system RAM, a low-power dual-core Celeron and integrated graphics. Do not automatically install or start a local LLM on this device. Even a 1B-class model can consume a material share of system memory; the operating system, browser, API, desktop shell and worker also need memory.

Use the hardware scan before recommending a local model. If available memory is insufficient, leave local models unconfigured and use a permitted hosted model or a smaller non-LLM local capability. A model being small on disk does not mean it fits safely in RAM once runtime and context cache are included.

## Routing and fallback rules

1. Preserve the user's selected model and conversation context.
2. Prefer explicitly configured local loopback models when available and healthy.
3. Use the configured cloud order only when the user's existing cloud-consent policy allows it.
4. Keep free/open-weight candidates distinct from paid opt-in candidates.
5. A configured model is not READY until it has completed a successful request. Stale success is not current connectivity.
6. On provider cooldown, unavailable model, empty output or fragmentary collaboration response, try the next eligible candidate within the configured deadline.
7. Never silently switch to a paid model. Paid Qwen4 requires explicit opt-in.
8. Do not remove Qwen from the configured candidate set or fallback tests.

## Sources

- [OpenRouter — Flint 1.1 (free)](https://openrouter.ai/recursive/flint-v1.1:free)
- [OpenRouter — Qwen4 35B A3B](https://openrouter.ai/qwen/qwen4-35b-a3b)
- [Ollama — Quickstart and model size examples](https://github.com/ollama/ollama/blob/main/docs/quickstart.md)
