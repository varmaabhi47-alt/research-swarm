# NVIDIA model provider

The runtime uses NVIDIA's official LangChain integration, not a home-grown HTTP client.

## Configuration

Set these values in the worker environment. In GitHub Actions, add secrets under the repository's Actions secrets settings; never put them in the dashboard or commit them.

| Variable | Required | Default |
|---|---|---|
| NVIDIA_API_KEY | For NVIDIA-hosted API Catalog | unset |
| NVIDIA_MODEL | No | nvidia/nemotron-3.5-lightning-30b-a3b |
| NVIDIA_BASE_URL | Only for a self-hosted/proxy endpoint | unset |
| NVIDIA_TEMPERATURE | No | 0.1 |

For hosted NVIDIA API Catalog access, use the official hosted base URL by leaving NVIDIA_BASE_URL unset. For self-hosted NIM, set NVIDIA_BASE_URL to the actual deployment root or /v1 URL and use the correct credential policy for that endpoint.

## Usage

The create_nvidia_chat_model() factory constructs a ChatNVIDIA client. Constructing the client does not send a prompt; inference occurs only when the caller invokes the model.

Example:

```python
from research_swarm.models import create_nvidia_chat_model

model = create_nvidia_chat_model()
response = model.invoke("Return a concise research plan for this question.")
print(response.content)
```

## Safety and operational notes

- Never print, log, serialize or return NVIDIA_API_KEY.
- Do not put credentials in URLs, browser JavaScript, artifacts or issue comments.
- The model's ability to call tools must not bypass the platform's allowlist or approval checks.
- Tool-calling and structured-output support must be tested for the exact selected model before those capabilities are enabled.
- Model availability and free-tier quotas can change; a successful import or CI test does not prove API access or inference availability.
- CI uses no API key and does not make a live inference call.
