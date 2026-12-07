# MINDGO — AI-Powered Personal Operating System

> A desktop-first AI workspace for turning personal documents, projects and tasks into searchable, actionable knowledge.

**Stack:** HTML5 · CSS3 · Vanilla JavaScript · Python · FastAPI · SQLite · RAG · Ollama

MINDGO combines a multi-panel workspace with a Python API, a local knowledge vault, document retrieval, an optional local language model, project/task management and workflow recipes. It is designed to run locally and can be demonstrated without paid APIs.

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
- **Generation:** If Ollama is running locally with `llama3.2`, retrieved passages are sent as context to the local LLM. Without Ollama, the assistant returns matching source passages rather than pretending to generate an LLM answer.

This is a local educational MVP. It is not a production-secure multi-user service. Workflow recipes are stored as configurations; they do not yet execute external automations.

## Quick start (macOS / Linux)

```bash
cd MINDGO
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m uvicorn backend.main:app --reload
```

Open **http://127.0.0.1:8000**. Keep the terminal running while using the app.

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

TXT, Markdown, CSV, JSON, Python, JavaScript, HTML and CSS are supported directly. PDF extraction uses PyMuPDF; DOCX extraction uses python-docx. Files are stored under `data/uploads/` and extracted text is stored in the local SQLite database.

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
│   └── main.py              # FastAPI routes, SQLite, document retrieval and Ollama bridge
├── frontend/
│   ├── index.html           # Desktop workspace structure
│   ├── css/style.css        # Theme, layout and responsive styling
│   └── js/app.js            # Navigation, interactions and API calls
├── data/uploads/.keep      # Uploaded files live here locally
├── requirements.txt        # Lightweight install
├── requirements-advanced.txt # Optional embedding search dependencies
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

## Current limitations and next engineering milestones

- No user authentication or multi-user access control yet.
- Local SQLite storage; no cloud sync or hosted deployment configuration.
- Workflow entries are recipes only; external actions are not executed.
- Semantic retrieval is optional and depends on downloading a local embedding model.
- Add production-grade upload limits, file-type validation, authentication, rate limiting, tests, and stricter CORS before exposing the service publicly.

## Learning map

- `frontend/index.html`: page structure and accessible controls.
- `frontend/css/style.css`: visual system, panels, responsive layout and motion.
- `frontend/js/app.js`: DOM events, navigation, fetch requests and rendering.
- `backend/main.py`: FastAPI endpoints, SQLite queries, document chunking, retrieval and Ollama integration.

Read the comments in each source file while presenting the project. The app is intentionally built with plain HTML/CSS/JavaScript and Python; no React or paid AI API is required.
# MINDGO
