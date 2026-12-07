"""
MINDGO - Python backend
Run: python -m uvicorn backend.main:app --reload
This file creates the API, stores workspace data in SQLite, and provides a
small Retrieval-Augmented Generation (RAG) pipeline for uploaded documents.
"""

from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pathlib import Path
import sqlite3, shutil, re, json, urllib.request, urllib.error
from datetime import datetime
from typing import Optional

BASE = Path(__file__).resolve().parent.parent
DB_PATH = BASE / "data" / "workspace.db"
UPLOAD_DIR = BASE / "data" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

app = FastAPI(title="MINDGO API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # For a local college demo; restrict this in production.
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def db():
    """Open a SQLite connection. Row objects let us access columns by name."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """Create tables the first time the app starts."""
    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            filename TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            project TEXT DEFAULT 'Personal',
            priority TEXT DEFAULT 'Medium',
            status TEXT DEFAULT 'Open',
            due_date TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            status TEXT DEFAULT 'Active',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS chats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS workflows (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            trigger_name TEXT NOT NULL,
            action_name TEXT NOT NULL,
            enabled INTEGER DEFAULT 1,
            created_at TEXT NOT NULL
        );
        """)
        # Add demo content only when the workspace is empty.
        if conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 0:
            conn.execute("INSERT INTO projects(name,description,status,created_at) VALUES(?,?,?,?)",
                         ("MINDGO Launch", "Build and present the AI workspace MVP.", "Active", now()))
        if conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0:
            demo = [
                ("Design dashboard interface", "MINDGO Launch", "High", "In progress", ""),
                ("Connect Python API", "MINDGO Launch", "High", "Open", ""),
                ("Upload first knowledge document", "Personal", "Medium", "Open", ""),
            ]
            conn.executemany(
                "INSERT INTO tasks(title,project,priority,status,due_date,created_at) VALUES(?,?,?,?,?,?)",
                [(a,b,c,d,e,now()) for a,b,c,d,e in demo]
            )

def now():
    return datetime.now().isoformat(timespec="seconds")

init_db()

class TaskIn(BaseModel):
    title: str
    project: str = "Personal"
    priority: str = "Medium"
    due_date: str = ""

class ProjectIn(BaseModel):
    name: str
    description: str = ""

class ChatIn(BaseModel):
    message: str

class WorkflowIn(BaseModel):
    name: str
    trigger_name: str
    action_name: str

def extract_text(filename: str, path: Path) -> str:
    """Extract text from common formats. TXT/MD work without extra packages."""
    suffix = Path(filename).suffix.lower()
    if suffix in [".txt", ".md", ".csv", ".json", ".py", ".js", ".html", ".css"]:
        return path.read_text(encoding="utf-8", errors="ignore")
    if suffix == ".pdf":
        try:
            import fitz  # Optional package: PyMuPDF
            doc = fitz.open(path)
            return "\n".join(page.get_text() for page in doc)
        except Exception:
            return "[PDF stored. Install PyMuPDF with: pip install pymupdf to extract its text.]"
    if suffix == ".docx":
        try:
            from docx import Document  # Optional package: python-docx
            return "\n".join(p.text for p in Document(path).paragraphs)
        except Exception:
            return "[DOCX stored. Install python-docx to extract its text.]"
    return "[File stored, but this format is not yet text-extractable.]"

def chunks(text: str, size: int = 850):
    """Split long documents into overlapping chunks for retrieval."""
    text = re.sub(r"\s+", " ", text).strip()
    return [text[i:i+size] for i in range(0, len(text), size)] or []

_embedding_model = None

def retrieve(query: str, limit: int = 4):
    """Hybrid-ready retrieval: use sentence embeddings when installed, otherwise TF-IDF."""
    global _embedding_model
    with db() as conn:
        docs = conn.execute("SELECT id,filename,content FROM documents").fetchall()
    candidates = [
        {"document_id": doc["id"], "filename": doc["filename"], "text": chunk}
        for doc in docs for chunk in chunks(doc["content"])
    ]
    if not candidates:
        return []

    # Optional true semantic retrieval. The model is downloaded once on first use.
    try:
        from sentence_transformers import SentenceTransformer
        import numpy as np
        if _embedding_model is None:
            _embedding_model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
        vectors = _embedding_model.encode(
            [query] + [item["text"] for item in candidates],
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        scores = np.dot(vectors[1:], vectors[0])
        ranked = sorted(zip(scores, candidates), key=lambda pair: pair[0], reverse=True)
        return [{"score": round(float(score), 3), "retrieval": "semantic", **item}
                for score, item in ranked[:limit] if score > 0.12]
    except Exception:
        # Lightweight fallback keeps the project usable without model downloads.
        try:
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.metrics.pairwise import cosine_similarity
            matrix = TfidfVectorizer(stop_words="english").fit_transform(
                [query] + [item["text"] for item in candidates]
            )
            scores = cosine_similarity(matrix[0:1], matrix[1:]).flatten()
            ranked = sorted(zip(scores, candidates), key=lambda pair: pair[0], reverse=True)
            return [{"score": round(float(score), 3), "retrieval": "tfidf", **item}
                    for score, item in ranked[:limit] if score > 0]
        except Exception:
            terms = set(re.findall(r"\w+", query.lower()))
            ranked = []
            for item in candidates:
                words = set(re.findall(r"\w+", item["text"].lower()))
                score = len(terms & words) / max(len(terms), 1)
                ranked.append((score, item))
            ranked.sort(key=lambda pair: pair[0], reverse=True)
            return [{"score": round(score, 3), "retrieval": "keyword", **item}
                    for score, item in ranked[:limit] if score > 0]

def ask_ollama(prompt: str) -> Optional[str]:
    """Try a free local Ollama model. No cloud API key is needed."""
    payload = json.dumps({
        "model": "llama3.2",
        "prompt": prompt,
        "stream": False
    }).encode()
    request = urllib.request.Request(
        "http://localhost:11434/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            return json.loads(response.read().decode()).get("response", "").strip()
    except Exception:
        return None

@app.get("/api/health")
def health():
    return {"status": "online", "app": "MINDGO", "time": now()}

@app.get("/api/overview")
def overview():
    with db() as conn:
        docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        tasks = conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        done = conn.execute("SELECT COUNT(*) FROM tasks WHERE status='Completed'").fetchone()[0]
        projects = conn.execute("SELECT COUNT(*) FROM projects").fetchone()[0]
        recent = conn.execute("SELECT id,title,priority,status,project FROM tasks ORDER BY id DESC LIMIT 5").fetchall()
    return {"documents": docs, "tasks": tasks, "completed": done, "projects": projects,
            "completion_rate": round(done/tasks*100) if tasks else 0, "recent_tasks": [dict(x) for x in recent]}

@app.get("/api/documents")
def list_documents():
    with db() as conn:
        rows = conn.execute("SELECT id,filename,created_at,LENGTH(content) AS chars FROM documents ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]

@app.post("/api/documents")
async def upload_document(file: UploadFile = File(...)):
    """Save an uploaded file and extract its text for the knowledge vault."""
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", file.filename or "upload.txt")
    destination = UPLOAD_DIR / f"{datetime.now().strftime('%Y%m%d%H%M%S')}_{safe_name}"
    with destination.open("wb") as buffer:
        shutil.copyfileobj(file.file, buffer)
    content = extract_text(safe_name, destination)
    with db() as conn:
        cur = conn.execute("INSERT INTO documents(filename,content,created_at) VALUES(?,?,?)",
                           (safe_name, content, now()))
        doc_id = cur.lastrowid
    return {"id": doc_id, "filename": safe_name, "characters": len(content), "message": "Document added to Knowledge Vault."}

@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: int):
    with db() as conn:
        cur = conn.execute("DELETE FROM documents WHERE id=?", (doc_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "Document not found")
    return {"message": "Document deleted"}

@app.get("/api/tasks")
def list_tasks():
    with db() as conn:
        rows = conn.execute("SELECT * FROM tasks ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]

@app.post("/api/tasks")
def create_task(task: TaskIn):
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO tasks(title,project,priority,status,due_date,created_at) VALUES(?,?,?,?,?,?)",
            (task.title, task.project, task.priority, "Open", task.due_date, now()))
        task_id = cur.lastrowid
    return {"id": task_id, **task.model_dump(), "status": "Open"}

@app.patch("/api/tasks/{task_id}/complete")
def complete_task(task_id: int):
    with db() as conn:
        cur = conn.execute("UPDATE tasks SET status='Completed' WHERE id=?", (task_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "Task not found")
    return {"message": "Task marked completed"}

@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int):
    with db() as conn:
        cur = conn.execute("DELETE FROM tasks WHERE id=?", (task_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "Task not found")
    return {"message": "Task deleted"}

@app.get("/api/projects")
def list_projects():
    with db() as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]

@app.post("/api/projects")
def create_project(project: ProjectIn):
    with db() as conn:
        cur = conn.execute("INSERT INTO projects(name,description,status,created_at) VALUES(?,?,?,?)",
                           (project.name, project.description, "Active", now()))
        project_id = cur.lastrowid
    return {"id": project_id, **project.model_dump(), "status": "Active"}

@app.get("/api/workflows")
def list_workflows():
    with db() as conn:
        rows = conn.execute("SELECT * FROM workflows ORDER BY id DESC").fetchall()
    return [dict(r) for r in rows]

@app.post("/api/workflows")
def create_workflow(item: WorkflowIn):
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO workflows(name,trigger_name,action_name,enabled,created_at) VALUES(?,?,?,?,?)",
            (item.name, item.trigger_name, item.action_name, 1, now()))
        workflow_id = cur.lastrowid
    return {"id": workflow_id, **item.model_dump(), "enabled": 1}

@app.post("/api/assistant")
def assistant(chat: ChatIn):
    """RAG: retrieve relevant uploaded knowledge, then optionally ask local Ollama."""
    matches = retrieve(chat.message)
    context = "\n\n".join(
        f"[Source: {m['filename']} | relevance: {m['score']}]\n{m['text']}"
        for m in matches
    )
    prompt = (
        "You are MindGo, a careful personal knowledge assistant. "
        "Answer using the supplied context when relevant. If context is insufficient, "
        "say so clearly. Do not invent document facts.\n\n"
        f"CONTEXT:\n{context or 'No relevant uploaded documents were found.'}\n\n"
        f"USER QUESTION: {chat.message}\n\nAnswer clearly and mention source filenames."
    )
    answer = ask_ollama(prompt)
    mode = "Local Ollama LLM + RAG" if answer else "Local retrieval mode"
    if not answer:
        if matches:
            answer = ("I found these relevant passages in your Knowledge Vault:\n\n" +
                      "\n\n".join(f"**{m['filename']}** (match {m['score']}): {m['text'][:550]}" for m in matches) +
                      "\n\nFor a conversational AI answer, install Ollama and run `ollama run llama3.2`.")
        else:
            answer = ("I couldn't find relevant information in your uploaded documents yet. "
                      "Upload a TXT, PDF or DOCX file, then ask me again. "
                      "For local LLM answers, install Ollama and run `ollama run llama3.2`.")
    with db() as conn:
        conn.execute("INSERT INTO chats(role,message,created_at) VALUES(?,?,?)", ("user", chat.message, now()))
        conn.execute("INSERT INTO chats(role,message,created_at) VALUES(?,?,?)", ("assistant", answer, now()))
    return {"answer": answer, "mode": mode, "retrieval_engine": matches[0]["retrieval"] if matches else "none", "sources": [
        {"filename": m["filename"], "score": m["score"]} for m in matches
    ]}

@app.get("/api/chats")
def chat_history():
    with db() as conn:
        rows = conn.execute("SELECT * FROM chats ORDER BY id DESC LIMIT 30").fetchall()
    return [dict(r) for r in reversed(rows)]

# Serve the website from the same FastAPI server.
app.mount("/", StaticFiles(directory=BASE / "frontend", html=True), name="frontend")
