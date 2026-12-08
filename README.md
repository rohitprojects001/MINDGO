# MINDGO — AI-Powered Personal Operating System

> A cross-device AI workspace for turning personal documents, projects and tasks into searchable, actionable knowledge.

**Stack:** HTML5 · CSS3 · Vanilla JavaScript · Python · FastAPI · Supabase Auth · PostgreSQL · SQLite (local) · RAG · Ollama

MINDGO combines a responsive workspace with a Python API, private user accounts, a cloud-backed knowledge vault, document retrieval, project/task management and workflow recipes. It can run locally with SQLite or be deployed with Supabase and Render.

## Product modules

| Module | What it does |
|---|---|
| Overview | Workspace metrics, recent tasks and backend status |
| Omni Assistant | Ask questions against uploaded knowledge; optionally generate answers with a local Ollama model |
| Knowledge Vault | Upload, index, inspect and remove supported documents |
| Projects | Create and track project workspaces |
| Tasks | Create, complete and delete tasks with priorities and project labels |
| Workflows | Save workflow trigger/action recipes |
| Analytics | Review workspace activity and completion metrics |
| Settings | View local workspace and AI configuration information |

## AI and retrieval modes

- **Semantic mode (optional):** Sentence Transformers `all-MiniLM-L6-v2` creates text embeddings and ranks document chunks by vector similarity. Install `requirements-advanced.txt` to enable it. The model is downloaded the first time semantic retrieval runs.
- **TF-IDF fallback:** If Sentence Transformers is not installed or cannot load, scikit-learn TF-IDF ranks relevant passages.
- **Keyword fallback:** A dependency-light fallback is used if the retrieval libraries are unavailable.
- **Generation:** With Ollama running locally and `qwen2.5:3b` installed, MindGo answers general questions and grounds personal-file answers in retrieved passages. Current-date questions use the browser's timezone and system clock instead of relying on the language model. Without Ollama, it returns matching passages and clearly reports that generation is unavailable.

On Apple Silicon, install and start Ollama with `brew install ollama` and `brew services start ollama`, then download the model with `ollama pull qwen2.5:3b`. The local backend uses `http://localhost:11434` by default. Hosted deployments need a separately hosted, reachable Ollama-compatible endpoint configured with `OLLAMA_URL`; a developer's localhost is not reachable by Render.

Workflow recipes are stored as configurations; they do not yet execute external automations. For public use, configure email confirmation and a production SMTP provider in Supabase before sharing the app URL.

## Quick start (macOS / Linux)

```bash
cd MINDGO
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn backend.main:app --reload
```

Open **http://127.0.0.1:8000**. Keep the terminal running while using the app. Without Supabase environment variables, local development uses the existing local SQLite workspace.

To test account sign-up locally, create an ignored `.env.local` or `.env` file in the project root with `SUPABASE_URL` and `SUPABASE_PUBLISHABLE_KEY` (or legacy `SUPABASE_ANON_KEY`) set to your Supabase project URL and public key. The backend loads either file at startup; restart the server after changing it. Add your local app URL (for example, `http://127.0.0.1:8000/**`) to Supabase Auth's allowed redirect URLs. Local user data remains in SQLite; a hosted Postgres database is only required for deployment.

For hosted Postgres, copy the session-pooler example from `.env.example` into the ignored local env file and replace the password locally. You can use `DATABASE_URL` or configure `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, and `DB_PASSWORD` separately; the separate fields take precedence when all required values are set. `DB_SSLMODE` defaults to `require`. This backend uses `psycopg`, not Prisma: use the session pooler (port 5432), omit Prisma's `pgbouncer=true` parameter, and do not set `DIRECT_URL`. In Render, set the same `DATABASE_URL` in the service's environment dashboard.

### Windows

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn backend.main:app --reload
```

## Enable stronger semantic search (optional)

```bash
pip install -r requirements-advanced.txt
```

On the first assistant question, Sentence Transformers downloads `all-MiniLM-L6-v2`. This may take a few minutes and requires an internet connection once. Later runs use the local cached model. If you need the smallest setup for a quick demonstration, use the standard `requirements.txt` and TF-IDF retrieval.

## Enable local AI generation (optional, free)

1. Install [Ollama](https://ollama.com).
2. In Terminal, run:

```bash
ollama pull llama3.2
ollama run llama3.2
```

3. Keep Ollama running, then ask a question in Omni Assistant. The app calls Ollama at `http://localhost:11434` and includes retrieved document context in its prompt.

## Supported document formats

TXT, Markdown, CSV, JSON, Python, JavaScript, HTML and CSS are supported directly. PDF extraction uses PyMuPDF; DOCX extraction uses python-docx. Uploads are limited to 25 MB; the original file and extracted text are stored in the configured database so files can be searched, opened and downloaded later. Older uploads created before original-file storage was added can show or download only their saved text; re-upload the source file to open or download the original.

## Deploy a public multi-user instance

The [Vercel frontend + Render API setup](#deploy-the-frontend-to-vercel) keeps the 25 MB upload limit while using Vercel for the public website. The included [Render Blueprint](./render.yaml) can also host the frontend and FastAPI together. Supabase provides PostgreSQL and email/password authentication. Each account's records are tagged with its authenticated Supabase user ID; the API scopes reads and writes to that identity. The browser only receives the Supabase public/anon key—never the database password or a service-role key.

## Deploy the frontend to Vercel

This project uses a Python/FastAPI API. Keep that API on Render and deploy only the static frontend to Vercel; this avoids Vercel's serverless request-size limit and preserves 25 MB document uploads.

1. Deploy the repository to Render using the included Blueprint. Set `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and `FRONTEND_ORIGINS` in the Render service environment. Use the Supabase session-pooler URL for `DATABASE_URL`.
2. Create a Vercel project from the same GitHub repository, with the repository root as the project root. Vercel uses `vercel.json` and `scripts/build-vercel.js` to build the static frontend.
3. In Vercel project settings, add `MINDGO_API_ORIGIN` with the Render service origin only (for example, `https://mindgo.onrender.com`, no trailing path). Redeploy after setting it.
4. Copy the deployed Vercel origin (for example, `https://your-project.vercel.app`) into Render's `FRONTEND_ORIGINS`. For multiple Vercel domains, separate origins with commas, then redeploy the Render service.
5. In Supabase Authentication URL Configuration, set the Site URL to the Vercel origin and add it as an allowed redirect URL.

Vercel only serves the website; do not put database passwords or Supabase secret keys in Vercel frontend variables. Set `OLLAMA_URL` on Render only if using a separately hosted, reachable Ollama-compatible service; `localhost` on your computer is not reachable by the deployed backend.

1. Create a Supabase project. In **Authentication → URL Configuration**, set the Site URL to the Render URL after deployment and add `https://YOUR-APP.onrender.com/**` as an allowed redirect URL.
2. From Supabase project settings, copy the **Project URL** and **publishable/anon key**. Do not use the service-role key.
3. Copy a PostgreSQL connection string from **Database → Connect**. Use the session-pooler connection string for a hosted service and ensure SSL is enabled.
4. In Render, choose **New → Blueprint**, select this GitHub repository, and deploy `render.yaml`. Set its `DATABASE_URL`, `SUPABASE_URL`, and `SUPABASE_ANON_KEY` environment variables in Render's dashboard. Keep credentials out of Git.
5. In Supabase Authentication settings, enable the email provider, set email confirmation behavior, and configure SMTP for public signup. Then open the Render URL and create an account.

The app refuses to start in production unless the database and Supabase Auth settings exist. Startup creates the private data tables and enables row-level security. Local SQLite data is not copied to the hosted database automatically.

### Free-tier behavior

- Render's free web service sleeps after 15 minutes without traffic and can take about a minute to wake. Its filesystem is temporary, so the app stores user content in Supabase Postgres rather than local files.
- Supabase Free currently includes 500 MB of database storage and 50,000 monthly active users; free projects may pause after a week of inactivity.
- These limits are suitable for a small demo, not an always-on commercial service. Check the provider pricing pages before launch: [Render](https://render.com/docs/free) · [Supabase](https://supabase.com/pricing).

## API overview

The FastAPI backend exposes endpoints including:

- `GET /api/health` — service health
- `GET /api/overview` — workspace statistics
- `GET/POST/DELETE /api/documents` — knowledge vault operations
- `GET/POST /api/tasks` — task management
- `PATCH /api/tasks/{id}/complete` — complete a task
- `GET/POST /api/projects` — project management
- `GET/POST /api/workflows` — workflow recipe management
- `POST /api/assistant` — retrieval-augmented assistant
- `GET /api/chats` — recent chat history
- `GET /docs` — interactive API documentation (Swagger UI)

## Project structure

```text
MINDGO/
├── backend/
│   └── main.py              # FastAPI routes, account scoping, SQLite/Postgres and retrieval
├── frontend/
│   ├── index.html           # Desktop workspace structure
│   ├── css/style.css        # Theme, layout and responsive styling
│   └── js/app.js            # Navigation, interactions and API calls
├── data/uploads/.keep      # Uploaded files live here locally
├── requirements.txt        # Lightweight install
├── requirements-advanced.txt # Optional embedding search dependencies
├── render.yaml             # Render deployment Blueprint
├── .gitignore
└── README.md
```

## GitHub repository setup

- Repository name: `MINDGO`
- Suggested description: `An advanced AI-powered personal operating system featuring intelligent document analysis, RAG-based knowledge retrieval, semantic search, project management, workflow automation, and a premium desktop workspace.`
- Visibility: Public for a portfolio/demo, or Private if you do not want to publish the source.
- Initialize README: On only if creating an empty GitHub repository. If uploading this project with its existing README, create the GitHub repository without initializing extra files to avoid a first-push merge conflict.
- `.gitignore`: Python (this project also includes a tailored `.gitignore`).
- License: No license unless you intentionally want to grant reuse rights.

## Suggested college demo flow

1. Open Overview and explain the workspace architecture.
2. Upload a small sample TXT/PDF document in Knowledge Vault.
3. Ask a question whose answer is present in that document.
4. Show retrieved source passages and the retrieval mode.
5. If Ollama is configured, show a locally generated answer grounded in the document.
6. Create a project and a task, mark the task complete, and show the updated analytics.
7. Open `/docs` to demonstrate the Python API.

## Current limitations

- Workflow entries are recipes only; external actions are not executed.
- Semantic retrieval is optional and depends on downloading a local embedding model.
- Local mode is a single-user workspace; Supabase Auth and Postgres are required for hosted multi-user use.
- Render's free service is not always-on. Choose a paid always-on host before relying on MINDGO for time-sensitive work.
- Add operational monitoring, backup/restore drills, and provider-level rate-limit/email configuration before commercial use.

## Learning map

- `frontend/index.html`: page structure and accessible controls.
- `frontend/css/style.css`: visual system, panels, responsive layout and motion.
- `frontend/js/app.js`: DOM events, navigation, fetch requests and rendering.
- `backend/main.py`: FastAPI endpoints, SQLite queries, document chunking, retrieval and Ollama integration.

Read the comments in each source file while presenting the project. The app is intentionally built with plain HTML/CSS/JavaScript and Python; no React or paid AI API is required.
# MINDGO
