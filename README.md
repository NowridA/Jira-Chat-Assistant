# Jira Chat Assistant

A Google Chat bot that answers questions using your Jira history **before** you create a new ticket. It searches past issues (problem/solution descriptions, comments, resolution) and returns possible solutions with **source links** to the original Jira tickets.

## Features

- **Real-time Jira sync**: Initial bulk sync via API; optional [Jira webhooks](https://developer.atlassian.com/cloud/jira/platform/webhooks/) for live updates when issues are created/updated/deleted.
- **Semantic search**: Uses embeddings (ChromaDB + sentence-transformers) so questions like “Has we fixed login timeout?” match relevant past tickets even without exact keywords.
- **Answers with sources**: LLM (OpenAI) summarizes whether the problem was worked on before and suggests solutions, **citing Jira issue keys and links**.
- **Google Chat**: Interactive HTTP Chat app—users @mention the bot or add it to a space and ask in natural language.

## Architecture

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────┐
│  Google Chat    │────▶│  This app        │────▶│  Jira REST API  │
│  (user message) │     │  (FastAPI)       │     │  (fetch issues) │
└─────────────────┘     └────────┬─────────┘     └─────────────────┘
                                 │
                                 ▼
                        ┌──────────────────┐     ┌─────────────────┐
                        │  ChromaDB        │     │  OpenAI         │
                        │  (vector search) │────▶│  (answer +      │
                        └──────────────────┘     │   sources)      │
                                 ▲                 └─────────────────┘
                                 │
                        ┌────────┴─────────┐
                        │  Jira webhooks   │  (optional, real-time)
                        └──────────────────┘
```

## Setup

### 1. Prerequisites

- Python 3.10+
- [Jira Cloud](https://www.atlassian.com/software/jira) (or Server/DC with REST API)
- [Google Workspace](https://workspace.google.com/) with Chat
- [OpenAI API key](https://platform.openai.com/api-keys)

### 2. Jira

1. Create an [Atlassian API token](https://id.atlassian.com/manage-profile/security/api-tokens).
2. Set in `.env`:
   - `JIRA_URL` – e.g. `https://your-domain.atlassian.net`
   - `JIRA_EMAIL` – your Atlassian account email
   - `JIRA_API_TOKEN` – the token
3. Optional: `JIRA_JQL` to limit indexed issues (e.g. `project = MYPROJ AND updated >= -180d ORDER BY updated DESC`). Default: `ORDER BY updated DESC` (all accessible issues, up to 2000).

### 3. OpenAI

- Set `OPENAI_API_KEY` in `.env`. Optional: `OPENAI_MODEL` (default: `gpt-4o-mini`).

### 4. Install and run

```bash
cd jira-chat-assistant
python -m venv .venv
source .venv/bin/activate   # or .venv\Scripts\activate on Windows
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your Jira and OpenAI values
```

**Sync Jira into the knowledge base** (run once, then periodically or after webhook setup):

```bash
curl -X POST http://localhost:8080/sync
```

**Start the server** (for local testing or behind a tunnel):

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8080
```

### 5. Google Chat app (HTTP endpoint)

1. [Create a Google Cloud project](https://console.cloud.google.com/) and enable **Google Chat API**.
2. Open [Chat API configuration](https://console.cloud.google.com/apis/api/chat.googleapis.com/hangouts-chat):
   - **App name**: e.g. "Jira Assistant"
   - **Avatar URL**: optional image URL
   - **Description**: e.g. "Ask before creating a Jira ticket – search past issues and get solutions with sources."
   - **Functionality**: enable "Join spaces and group conversations"
   - **Connection settings**: **HTTP endpoint URL** = your app URL (see below)
   - **Visibility**: e.g. "Specific people and groups" and add your email for testing
3. **URL** options:
   - **Local**: use [ngrok](https://ngrok.com/) or similar: `ngrok http 8080` and set the HTTPS URL in Chat config.
   - **Production**: deploy the app (e.g. [Cloud Run](https://cloud.google.com/run)) and use that URL.
4. If using **Cloud Run**: grant the Chat API service account the **Cloud Run Invoker** role on the service (see [Google Chat HTTP quickstart](https://developers.google.com/workspace/chat/quickstart/gcf-app)).

After saving, open Google Chat, start a DM with the app or add it to a space, and send a message (e.g. “Has we ever fixed login timeout errors?”).

### 6. Optional: Jira webhooks (real-time updates)

To keep the knowledge base updated as issues change:

1. In Jira: **Settings (gear)** → **System** → **WebHooks** → Create webhook.
2. **URL**: `https://your-app-url/webhook/jira`
3. **Events**: e.g. Issue created, updated, deleted.
4. The app will index new/updated issues and remove deleted ones.

## Deployment

### Docker

Build and run locally:

```bash
docker build -t jira-chat-assistant .
docker run -p 8080:8080 \
  -e JIRA_URL=https://your.atlassian.net \
  -e JIRA_EMAIL=you@example.com \
  -e JIRA_API_TOKEN=your-token \
  -e OPENAI_API_KEY=sk-... \
  -v jira-chat-data:/data \
  jira-chat-assistant
```

Use the `jira-chat-data` volume so ChromaDB persists between restarts. After the container is up, call `POST /sync` (e.g. from your host: `curl -X POST http://localhost:8080/sync`) to index Jira.

### Google Cloud Run

1. **Build and push** (replace `PROJECT_ID` and `REGION`):

   ```bash
   gcloud builds submit --tag gcr.io/PROJECT_ID/jira-chat-assistant
   ```

2. **Deploy** with secrets via env or Secret Manager:

   ```bash
   gcloud run deploy jira-chat-assistant \
     --image gcr.io/PROJECT_ID/jira-chat-assistant \
     --region REGION \
     --platform managed \
     --allow-unauthenticated \
     --set-env-vars "JIRA_URL=https://your.atlassian.net,JIRA_EMAIL=you@example.com" \
     --set-secrets "JIRA_API_TOKEN=jira-api-token:latest,OPENAI_API_KEY=openai-api-key:latest"
   ```

   For a private service (only Google Chat can call it), use `--no-allow-unauthenticated` and grant the Chat API service account **Cloud Run Invoker** on the service.

3. **Chat API config**: Set the HTTP endpoint URL to your Cloud Run service URL (e.g. `https://jira-chat-assistant-xxxxx.run.app`).

4. **Persistent ChromaDB**: Cloud Run is stateless. For a persistent index, either run a separate sync job (e.g. Cloud Scheduler → `POST /sync`) and accept that the in-memory/disk index resets on new instances, or store ChromaDB in a mounted volume (e.g. Cloud Storage FUSE or a separate service). For many use cases, a daily or on-demand sync is enough.

## API

| Endpoint            | Method | Description |
|---------------------|--------|-------------|
| `/`                 | POST   | Google Chat events (messages, ADDED_TO_SPACE, etc.). |
| `/`                 | GET    | Health/info. |
| `/health`           | GET    | Health check. |
| `/sync`             | POST   | Sync Jira issues into the knowledge store (uses `JIRA_*` env). |
| `/webhook/jira`     | POST   | Jira webhook receiver for real-time index updates. |

## Environment variables

| Variable              | Required | Description |
|-----------------------|----------|-------------|
| `JIRA_URL`            | Yes*     | Jira base URL (e.g. `https://your.atlassian.net`). |
| `JIRA_EMAIL`          | Yes*     | Atlassian account email. |
| `JIRA_API_TOKEN`      | Yes*     | Atlassian API token. |
| `JIRA_JQL`            | No       | JQL for sync (default: `ORDER BY updated DESC`). |
| `OPENAI_API_KEY`      | Yes**    | OpenAI API key for answers. |
| `OPENAI_MODEL`        | No       | Model name (default: `gpt-4o-mini`). |
| `CHROMA_PERSIST_DIR`  | No       | ChromaDB data directory (default: `./data/chroma`). |
| `JIRA_WEBHOOK_SECRET` | No       | Optional secret to verify Jira webhooks. |

\* Required for `/sync` and for the bot to have Jira data.  
\** Without it, the bot still returns search hits but without LLM-generated answers.

## License

MIT.
