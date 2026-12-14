# LiteLLM Free-Chain Proxy for AI Coding Agents

A robust, enterprise-grade 6-tier automatic fallback chain and proxy powered by **LiteLLM**, designed specifically for AI coding agents like **OpenCode**. It seamlessly routes requests across free-tier models (Google AI Studio, OpenRouter, Groq) and falls back to local Ollama instances when rate limits or errors occur, ensuring zero downtime and 100% free operation.

---

## What It Solves

When working intensively with AI coding agents (such as OpenCode), free API tiers frequently hit rate limits (RPD/TPD/RPM/TPM). Without automatic failover, your coding session is interrupted. 

This project solves that by:
1. **Automatic Multi-Tier Fallback Chain**: Instantly routes to the next available provider upon encountering rate limits or errors (with 60-second cooldowns for failed nodes).
2. **Real-Time Usage Logging & Analytics**: Tracks token consumption, latency, and response status per request into JSON lines.
3. **Interactive Web Dashboard**: Provides a gorgeous, auto-refreshing (5s) real-time web UI showing request counts, daily quotas (aligned with Pacific Time / PT), and active nodes.
4. **Local Fallback Safety Net**: Automatically falls back to local Ollama (`qwen3.5:9b`) if all cloud providers are exhausted.

---

## 6-Tier Fallback Architecture & Quotas

| Order | Model Name | Provider / Source | Rate Limits / Quotas |
| :---: | :--- | :--- | :--- |
| **1** | `gemini/gemini-2.5-flash` | Google AI Studio | 250 RPD / 250k TPD / 10 RPM |
| **2** | `gemini/gemini-3.5-flash-lite` | Google AI Studio | 500 RPD / 1M TPD / 15 RPM |
| **3** | `openrouter/openrouter/free` | OpenRouter (Free Tier) | 50 RPD / 20 RPM |
| **4** | `groq/openai/gpt-oss-120b` | Groq Console | 1,000 RPD / 200k TPD / 30 RPM / 8k TPM |
| **5** | `groq/llama-3.1-8b-instant` | Groq Console | 14,400 RPD / 500k TPD / 30 RPM / 6k TPM |
| **6** | `ollama_chat/qwen3.5:9b` | Local Ollama | Unlimited (Local Hardware) |

---

## Step-by-Step Installation & Setup

### 1. Clone & Install Dependencies
```bash
git clone https://github.com/your-username/litellm-free-chain-repo.git
cd litellm-free-chain-repo

# Create and activate virtual environment
python3 -m venv venv
source venv/bin/activate

# Install LiteLLM proxy and dependencies
pip install litellm python-dotenv
```

### 2. Configure Environment Variables
Copy the example environment file and fill in your API keys:
```bash
cp .env.example .env
```
Edit `.env` and add your keys:
```env
GEMINI_API_KEY="your-gemini-api-key"
OPENROUTER_API_KEY="your-openrouter-api-key"
GROQ_API_KEY="your-groq-api-key"
LITELLM_MASTER_KEY="sk-your-master-key"
```

### 3. Start LiteLLM Proxy
Run the proxy using the provided configuration file:
```bash
litellm --config config.yaml --port 4000
```
*(The proxy will listen on `http://127.0.0.1:4000`)*

### 4. Configure OpenCode
Configure your AI coding agent (OpenCode) to connect to the proxy. You can use `opencode.example.json` as a reference:
```json
{
  "provider": {
    "litellm": {
      "options": {
        "baseURL": "http://127.0.0.1:4000/v1",
        "apiKey": "sk-your-master-key"
      }
    }
  },
  "model": "litellm/free-chain"
}
```

### 5. Launch the Real-Time Web Dashboard
In a separate terminal session, run the monitoring dashboard:
```bash
source venv/bin/activate
python dashboard.py
```
This automatically opens `http://127.0.0.1:8080` in your browser, displaying live request rates, token usage percentages, active levels, and cooldown status with 5-second auto-refresh.

You can also view usage statistics in your CLI:
```bash
python stats.py
```

---

##  Security & Privacy
- `.env` and `logs/` are strictly ignored by `.gitignore` to prevent accidental credential or usage data leaks.
- Error handlers sanitize API keys (`sk-***`, `AIza***`, `bearer ***`) before logging.

## License
MIT License.
