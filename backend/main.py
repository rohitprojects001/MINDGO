"""
MINDGO - Python backend
Run: python -m uvicorn backend.main:app --reload
This file creates the API, stores workspace data in SQLite, and provides a
small Retrieval-Augmented Generation (RAG) pipeline for uploaded documents.
"""

from fastapi import FastAPI, UploadFile, File, HTTPException, Request, Depends, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pathlib import Path
from dotenv import load_dotenv
import httpx
import io, os, sqlite3, re, json, urllib.request, urllib.error
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Optional

BASE = Path(__file__).resolve().parent.parent
load_dotenv(BASE / ".env.local")
load_dotenv(BASE / ".env")
DB_PATH = BASE / "data" / "workspace.db"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB_HOST = os.getenv("DB_HOST", "").strip()
DB_PORT = os.getenv("DB_PORT", "5432").strip() or "5432"
DB_NAME = os.getenv("DB_NAME", "").strip()
DB_USER = os.getenv("DB_USER", "").strip()
DB_PASSWORD = os.getenv("DB_PASSWORD", "").strip()
DB_SSLMODE = os.getenv("DB_SSLMODE", "require").strip() or "require"
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_ANON_KEY = (
    os.getenv("SUPABASE_PUBLISHABLE_KEY", "").strip()
    or os.getenv("SUPABASE_ANON_KEY", "").strip()
)
FRONTEND_ORIGINS = [
    origin.strip().rstrip("/")
    for origin in os.getenv("FRONTEND_ORIGINS", "").split(",")
    if origin.strip()
]
AUTH_ENABLED = bool(SUPABASE_URL and SUPABASE_ANON_KEY)
IS_PRODUCTION = os.getenv("ENVIRONMENT", "").lower() == "production"
DB_FIELDS_SET = any((DB_HOST, DB_NAME, DB_USER, DB_PASSWORD))
DB_FIELDS_COMPLETE = all((DB_HOST, DB_NAME, DB_USER, DB_PASSWORD))
OLLAMA_URL = os.getenv(
    "OLLAMA_URL",
    "" if IS_PRODUCTION else "http://localhost:11434/api/generate",
).strip()
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:3b").strip()
MAX_UPLOAD_BYTES = 25 * 1024 * 1024

if bool(SUPABASE_URL) != bool(SUPABASE_ANON_KEY):
    raise RuntimeError("Set both SUPABASE_URL and SUPABASE_ANON_KEY, or leave both unset for local development.")
if DB_FIELDS_SET and not DB_FIELDS_COMPLETE:
    raise RuntimeError("Set DB_HOST, DB_NAME, DB_USER, and DB_PASSWORD together.")
if (DATABASE_URL or DB_FIELDS_COMPLETE) and not AUTH_ENABLED:
    raise RuntimeError("Postgres requires Supabase Auth configuration for private user data.")
if IS_PRODUCTION and (not (DATABASE_URL or DB_FIELDS_COMPLETE) or not AUTH_ENABLED):
    raise RuntimeError("Production requires PostgreSQL settings, SUPABASE_URL, and SUPABASE_ANON_KEY.")

app = FastAPI(title="MINDGO API", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=FRONTEND_ORIGINS,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type"],
)

@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if IS_PRODUCTION:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response

class PostgresRow:
    def __init__(self, values):
        self.values = values

    def __getitem__(self, key):
        if isinstance(key, int):
            return tuple(self.values.values())[key]
        return self.values[key]

    def __iter__(self):
        return iter(self.values)

    def keys(self):
        return self.values.keys()

    def __len__(self):
        return len(self.values)

class PostgresCursor:
    def __init__(self, cursor):
        self.cursor = cursor
        self._lastrowid = None
        self._lastrowid_loaded = False

    @staticmethod
    def _row(row):
        return PostgresRow(row) if row is not None else None

    def fetchone(self):
        return self._row(self.cursor.fetchone())

    def fetchall(self):
        return [self._row(row) for row in self.cursor.fetchall()]

    @property
    def rowcount(self):
        return self.cursor.rowcount

    @property
    def lastrowid(self):
        if not self._lastrowid_loaded:
            row = self.fetchone()
            self._lastrowid = row["id"] if row else None
            self._lastrowid_loaded = True
        return self._lastrowid

class PostgresConnection:
    def __init__(self, connection):
        self.connection = connection

    def __enter__(self):
        self.connection.__enter__()
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return self.connection.__exit__(exc_type, exc_value, traceback)

    def execute(self, query, parameters=()):
        statement = query.replace("?", "%s")
        if statement.lstrip().upper().startswith("INSERT") and "RETURNING" not in statement.upper():
            statement += " RETURNING id"
        return PostgresCursor(self.connection.execute(statement, parameters))

    def executemany(self, query, parameters):
        return PostgresCursor(self.connection.cursor().executemany(query.replace("?", "%s"), parameters))

    def executescript(self, script):
        for statement in script.split(";"):
            if statement.strip():
                self.connection.execute(statement)

def db():
    """Use managed Postgres when configured; preserve SQLite for local development."""
    if DB_FIELDS_COMPLETE:
        import psycopg
        from psycopg.rows import dict_row

        connection = psycopg.connect(
            host=DB_HOST,
            port=DB_PORT,
            dbname=DB_NAME,
            user=DB_USER,
            password=DB_PASSWORD,
            sslmode=DB_SSLMODE,
            row_factory=dict_row,
        )
        return PostgresConnection(connection)
    if DATABASE_URL:
        import psycopg
        from psycopg.rows import dict_row

        url = DATABASE_URL
        if url.startswith("postgres://"):
            url = "postgresql://" + url[len("postgres://"):]
        if url.startswith("postgresql://") and "sslmode=" not in url:
            url += ("&" if "?" in url else "?") + "sslmode=require"
        return PostgresConnection(psycopg.connect(url, row_factory=dict_row))
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    """Create tables the first time the app starts."""
    if DATABASE_URL or DB_FIELDS_COMPLETE:
        with db() as conn:
            conn.executescript("""
            CREATE TABLE IF NOT EXISTS documents (
                id BIGSERIAL PRIMARY KEY,
                owner_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                filename TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL,
                file_data BYTEA, mime_type TEXT NOT NULL DEFAULT 'application/octet-stream'
            );
            ALTER TABLE documents ADD COLUMN IF NOT EXISTS file_data BYTEA;
            ALTER TABLE documents ADD COLUMN IF NOT EXISTS mime_type TEXT NOT NULL DEFAULT 'application/octet-stream';
            CREATE TABLE IF NOT EXISTS tasks (
                id BIGSERIAL PRIMARY KEY,
                owner_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                title TEXT NOT NULL, project TEXT DEFAULT 'Personal',
                priority TEXT DEFAULT 'Medium', status TEXT DEFAULT 'Open',
                due_date TEXT DEFAULT '', created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS projects (
                id BIGSERIAL PRIMARY KEY,
                owner_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                name TEXT NOT NULL, description TEXT DEFAULT '',
                status TEXT DEFAULT 'Active', created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chats (
                id BIGSERIAL PRIMARY KEY,
                owner_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                role TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS workflows (
                id BIGSERIAL PRIMARY KEY,
                owner_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
                name TEXT NOT NULL, trigger_name TEXT NOT NULL, action_name TEXT NOT NULL,
                enabled INTEGER DEFAULT 1, created_at TEXT NOT NULL
            );
            ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
            ALTER TABLE tasks ENABLE ROW LEVEL SECURITY;
            ALTER TABLE projects ENABLE ROW LEVEL SECURITY;
            ALTER TABLE chats ENABLE ROW LEVEL SECURITY;
            ALTER TABLE workflows ENABLE ROW LEVEL SECURITY;
            """)
        return

    with db() as conn:
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id TEXT NOT NULL DEFAULT 'local',
            filename TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            file_data BLOB,
            mime_type TEXT NOT NULL DEFAULT 'application/octet-stream'
        );
        CREATE TABLE IF NOT EXISTS tasks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id TEXT NOT NULL DEFAULT 'local',
            title TEXT NOT NULL,
            project TEXT DEFAULT 'Personal',
            priority TEXT DEFAULT 'Medium',
            status TEXT DEFAULT 'Open',
            due_date TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS projects (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id TEXT NOT NULL DEFAULT 'local',
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            status TEXT DEFAULT 'Active',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS chats (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id TEXT NOT NULL DEFAULT 'local',
            role TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS workflows (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_id TEXT NOT NULL DEFAULT 'local',
            name TEXT NOT NULL,
            trigger_name TEXT NOT NULL,
            action_name TEXT NOT NULL,
            enabled INTEGER DEFAULT 1,
            created_at TEXT NOT NULL
        );
        """)
        for table in ("documents", "tasks", "projects", "chats", "workflows"):
            columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
            if "owner_id" not in columns:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN owner_id TEXT NOT NULL DEFAULT 'local'")
        document_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(documents)").fetchall()
        }
        if "file_data" not in document_columns:
            conn.execute("ALTER TABLE documents ADD COLUMN file_data BLOB")
        if "mime_type" not in document_columns:
            conn.execute(
                "ALTER TABLE documents ADD COLUMN mime_type TEXT NOT NULL DEFAULT 'application/octet-stream'"
            )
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

def asks_for_today(message: str) -> bool:
    normalized = message.lower().replace("’", "'")
    asks_today = re.search(r"\btoday(?:'s|s)?\b", normalized)
    asks_date = re.search(r"\b(date|day)\b", normalized)
    asks_current_date = re.search(r"\bcurrent date\b|\bwhat(?:'s| is) the date\b", normalized)
    return bool((asks_today and asks_date) or asks_current_date)

def current_date_answer(timezone_name: Optional[str]) -> str:
    if timezone_name:
        try:
            local_now = datetime.now(ZoneInfo(timezone_name))
            timezone_label = timezone_name
        except ZoneInfoNotFoundError:
            local_now = datetime.now().astimezone()
            timezone_label = local_now.tzname() or "local time"
    else:
        local_now = datetime.now().astimezone()
        timezone_label = local_now.tzname() or "local time"
    return (
        f"Today is {local_now.strftime('%A, %B')} {local_now.day}, "
        f"{local_now.year} ({timezone_label})."
    )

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
    timezone: Optional[str] = None

class WorkflowIn(BaseModel):
    name: str
    trigger_name: str
    action_name: str

def extract_text(filename: str, file_bytes: bytes) -> str:
    """Extract text from common formats. TXT/MD work without extra packages."""
    suffix = Path(filename).suffix.lower()
    if suffix in [".txt", ".md", ".csv", ".json", ".py", ".js", ".html", ".css"]:
        return file_bytes.decode("utf-8", errors="ignore")
    if suffix == ".pdf":
        try:
            import fitz  # Optional package: PyMuPDF
            doc = fitz.open(stream=file_bytes, filetype="pdf")
            return "\n".join(page.get_text() for page in doc)
        except Exception:
            return "[PDF text extraction unavailable. Install PyMuPDF with: pip install pymupdf.]"
    if suffix == ".docx":
        try:
            from docx import Document  # Optional package: python-docx
            return "\n".join(p.text for p in Document(io.BytesIO(file_bytes)).paragraphs)
        except Exception:
            return "[DOCX text extraction unavailable. Install python-docx with: pip install python-docx.]"
    return "[This file format is not text-extractable.]"

def chunks(text: str, size: int = 850):
    """Split long documents into overlapping chunks for retrieval."""
    text = re.sub(r"\s+", " ", text).strip()
    return [text[i:i+size] for i in range(0, len(text), size)] or []

def normalized_retrieval_text(text: str) -> str:
    synonyms = {
        "maths": "math",
        "mathematics": "math",
        "mathematical": "math",
        "examination": "exam",
        "examinations": "exam",
        "exams": "exam",
    }
    words = re.findall(r"[a-z0-9]+", text.lower())
    return " ".join(synonyms.get(word, word) for word in words)

_embedding_model = None

def retrieve(query: str, user_id: str, limit: int = 4):
    """Hybrid-ready retrieval: use sentence embeddings when installed, otherwise TF-IDF."""
    global _embedding_model
    with db() as conn:
        docs = conn.execute(
            "SELECT id,filename,content FROM documents WHERE owner_id=?", (user_id,)
        ).fetchall()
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
            [query] + [f"{item['filename']} {item['text']}" for item in candidates],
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
                [normalized_retrieval_text(query)] + [
                    normalized_retrieval_text(f"{item['filename']} {item['text']}")
                    for item in candidates
                ]
            )
            scores = cosine_similarity(matrix[0:1], matrix[1:]).flatten()
            ranked = sorted(zip(scores, candidates), key=lambda pair: pair[0], reverse=True)
            return [{"score": round(float(score), 3), "retrieval": "tfidf", **item}
                    for score, item in ranked[:limit] if score > 0]
        except Exception:
            terms = set(normalized_retrieval_text(query).split())
            ranked = []
            for item in candidates:
                words = set(normalized_retrieval_text(f"{item['filename']} {item['text']}").split())
                score = len(terms & words) / max(len(terms), 1)
                ranked.append((score, item))
            ranked.sort(key=lambda pair: pair[0], reverse=True)
            return [{"score": round(score, 3), "retrieval": "keyword", **item}
                    for score, item in ranked[:limit] if score > 0]

def ask_ollama(prompt: str) -> tuple[Optional[str], Optional[str]]:
    """Try a free local Ollama model. No cloud API key is needed."""
    if not OLLAMA_URL:
        return None, "AI generation is not configured on this server."
    payload = json.dumps({
        "model": OLLAMA_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": 0.2, "num_ctx": 4096, "num_predict": 384},
    }).encode()
    request = urllib.request.Request(
        OLLAMA_URL,
        data=payload,
        headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            result = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        return None, f"Ollama returned HTTP {error.code}."
    except urllib.error.URLError:
        return None, "Could not reach Ollama. Check that the local Ollama service is running."
    except TimeoutError:
        return None, "Ollama took too long to respond."
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None, "Ollama returned an invalid response."

    answer = result.get("response", "").strip() if isinstance(result, dict) else ""
    if not answer:
        return None, "Ollama returned an empty answer."
    return answer, None

def current_user(request: Request) -> str:
    if not AUTH_ENABLED:
        return "local"

    authorization = request.headers.get("authorization", "")
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Sign in to access your workspace.")

    try:
        response = httpx.get(
            f"{SUPABASE_URL}/auth/v1/user",
            headers={"apikey": SUPABASE_ANON_KEY, "Authorization": authorization},
            timeout=8,
        )
        response.raise_for_status()
        user = response.json()
    except httpx.HTTPStatusError as error:
        if error.response.status_code in (401, 403):
            raise HTTPException(status_code=401, detail="Your session expired. Please sign in again.")
        raise HTTPException(status_code=503, detail="Authentication service is temporarily unavailable.")
    except httpx.RequestError:
        raise HTTPException(status_code=503, detail="Could not reach the authentication service.")
    except ValueError:
        raise HTTPException(status_code=502, detail="Authentication service returned an invalid response.")

    user_id = user.get("id")
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication returned no user identity.")
    return user_id

@app.get("/api/health")
def health():
    return {"status": "online", "app": "MINDGO", "time": now()}

@app.get("/api/config")
def public_config():
    return {
        "auth_enabled": AUTH_ENABLED,
        "supabase_url": SUPABASE_URL if AUTH_ENABLED else "",
        "supabase_anon_key": SUPABASE_ANON_KEY if AUTH_ENABLED else "",
        "database_configured": bool(DATABASE_URL or DB_FIELDS_COMPLETE),
        "storage_mode": "postgres" if DATABASE_URL or DB_FIELDS_COMPLETE else "sqlite",
        "ollama_enabled": bool(OLLAMA_URL),
        "ollama_model": OLLAMA_MODEL if OLLAMA_URL else "",
    }

@app.get("/api/overview")
def overview(user_id: str = Depends(current_user)):
    with db() as conn:
        docs = conn.execute("SELECT COUNT(*) FROM documents WHERE owner_id=?", (user_id,)).fetchone()[0]
        tasks = conn.execute("SELECT COUNT(*) FROM tasks WHERE owner_id=?", (user_id,)).fetchone()[0]
        done = conn.execute(
            "SELECT COUNT(*) FROM tasks WHERE owner_id=? AND status='Completed'", (user_id,)
        ).fetchone()[0]
        projects = conn.execute("SELECT COUNT(*) FROM projects WHERE owner_id=?", (user_id,)).fetchone()[0]
        recent = conn.execute(
            "SELECT id,title,priority,status,project FROM tasks WHERE owner_id=? ORDER BY id DESC LIMIT 5",
            (user_id,),
        ).fetchall()
    return {"documents": docs, "tasks": tasks, "completed": done, "projects": projects,
            "completion_rate": round(done/tasks*100) if tasks else 0, "recent_tasks": [dict(x) for x in recent]}

@app.get("/api/documents")
def list_documents(q: str = "", user_id: str = Depends(current_user)):
    query = q.strip()[:200]
    with db() as conn:
        if query:
            pattern = f"%{query.lower()}%"
            rows = conn.execute(
                """SELECT id,filename,created_at,LENGTH(content) AS chars,
                          LENGTH(file_data) AS file_size
                   FROM documents
                   WHERE owner_id=? AND (LOWER(filename) LIKE ? OR LOWER(content) LIKE ?)
                   ORDER BY id DESC""",
                (user_id, pattern, pattern),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT id,filename,created_at,LENGTH(content) AS chars,
                          LENGTH(file_data) AS file_size
                   FROM documents WHERE owner_id=? ORDER BY id DESC""",
                (user_id,),
            ).fetchall()
    return [dict(r) for r in rows]

@app.get("/api/documents/{doc_id}/file")
def open_document(doc_id: int, download: bool = False, user_id: str = Depends(current_user)):
    with db() as conn:
        row = conn.execute(
            "SELECT filename,content,file_data,mime_type FROM documents WHERE id=? AND owner_id=?",
            (doc_id, user_id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Document not found.")

    filename = row["filename"]
    if row["file_data"] is None:
        saved_filename = f"{filename}.txt"
        return Response(
            content=row["content"],
            media_type="text/plain; charset=utf-8",
            headers={
                "Content-Disposition": f'{"attachment" if download else "inline"}; filename="{saved_filename}"',
                "X-Original-File": "false",
            },
        )

    is_pdf = Path(filename).suffix.lower() == ".pdf"
    return Response(
        content=bytes(row["file_data"]),
        media_type="application/pdf" if is_pdf else "application/octet-stream",
        headers={
            "Content-Disposition": f'{"attachment" if download or not is_pdf else "inline"}; filename="{filename}"',
            "X-Original-File": "true",
            "X-Content-Type-Options": "nosniff",
        },
    )

@app.post("/api/documents")
async def upload_document(file: UploadFile = File(...), user_id: str = Depends(current_user)):
    """Extract uploaded content in memory and save it to the user's knowledge vault."""
    safe_name = re.sub(r"[^A-Za-z0-9._-]", "_", file.filename or "upload.txt")
    if Path(safe_name).suffix.lower() not in {
        ".txt", ".md", ".csv", ".json", ".py", ".js", ".html", ".css", ".pdf", ".docx"
    }:
        raise HTTPException(status_code=415, detail="This file type is not supported.")
    file_bytes = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(file_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Files must be 25 MB or smaller.")
    content = extract_text(safe_name, file_bytes)
    mime_type = "application/pdf" if Path(safe_name).suffix.lower() == ".pdf" else "application/octet-stream"
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO documents(owner_id,filename,content,created_at,file_data,mime_type) VALUES(?,?,?,?,?,?)",
            (user_id, safe_name, content, now(), file_bytes, mime_type),
        )
        doc_id = cur.lastrowid
    return {"id": doc_id, "filename": safe_name, "characters": len(content), "message": "Document added to Knowledge Vault."}

@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: int, user_id: str = Depends(current_user)):
    with db() as conn:
        cur = conn.execute("DELETE FROM documents WHERE id=? AND owner_id=?", (doc_id, user_id))
        if cur.rowcount == 0:
            raise HTTPException(404, "Document not found")
    return {"message": "Document deleted"}

@app.get("/api/tasks")
def list_tasks(user_id: str = Depends(current_user)):
    with db() as conn:
        rows = conn.execute(
            "SELECT id,title,project,priority,status,due_date,created_at FROM tasks WHERE owner_id=? ORDER BY id DESC",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]

@app.post("/api/tasks")
def create_task(task: TaskIn, user_id: str = Depends(current_user)):
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO tasks(owner_id,title,project,priority,status,due_date,created_at) VALUES(?,?,?,?,?,?,?)",
            (user_id, task.title, task.project, task.priority, "Open", task.due_date, now()))
        task_id = cur.lastrowid
    return {"id": task_id, **task.model_dump(), "status": "Open"}

@app.patch("/api/tasks/{task_id}/complete")
def complete_task(task_id: int, user_id: str = Depends(current_user)):
    with db() as conn:
        cur = conn.execute("UPDATE tasks SET status='Completed' WHERE id=? AND owner_id=?", (task_id, user_id))
        if cur.rowcount == 0:
            raise HTTPException(404, "Task not found")
    return {"message": "Task marked completed"}

@app.delete("/api/tasks/{task_id}")
def delete_task(task_id: int, user_id: str = Depends(current_user)):
    with db() as conn:
        cur = conn.execute("DELETE FROM tasks WHERE id=? AND owner_id=?", (task_id, user_id))
        if cur.rowcount == 0:
            raise HTTPException(404, "Task not found")
    return {"message": "Task deleted"}

@app.get("/api/projects")
def list_projects(user_id: str = Depends(current_user)):
    with db() as conn:
        rows = conn.execute(
            "SELECT id,name,description,status,created_at FROM projects WHERE owner_id=? ORDER BY id DESC",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]

@app.post("/api/projects")
def create_project(project: ProjectIn, user_id: str = Depends(current_user)):
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO projects(owner_id,name,description,status,created_at) VALUES(?,?,?,?,?)",
            (user_id, project.name, project.description, "Active", now()),
        )
        project_id = cur.lastrowid
    return {"id": project_id, **project.model_dump(), "status": "Active"}

@app.get("/api/workflows")
def list_workflows(user_id: str = Depends(current_user)):
    with db() as conn:
        rows = conn.execute(
            "SELECT id,name,trigger_name,action_name,enabled,created_at FROM workflows WHERE owner_id=? ORDER BY id DESC",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]

@app.post("/api/workflows")
def create_workflow(item: WorkflowIn, user_id: str = Depends(current_user)):
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO workflows(owner_id,name,trigger_name,action_name,enabled,created_at) VALUES(?,?,?,?,?,?)",
            (user_id, item.name, item.trigger_name, item.action_name, 1, now()))
        workflow_id = cur.lastrowid
    return {"id": workflow_id, **item.model_dump(), "enabled": 1}

@app.post("/api/assistant")
def assistant(chat: ChatIn, user_id: str = Depends(current_user)):
    """Answer general questions and ground personal-document answers in retrieved context."""
    if asks_for_today(chat.message):
        matches = []
        answer = current_date_answer(chat.timezone)
        mode = "System date"
    else:
        matches = retrieve(chat.message, user_id)
        context = "\n\n".join(
            f"[Source: {m['filename']} | relevance: {m['score']}]\n{m['text']}"
            for m in matches
        )
        current_time = datetime.now().astimezone().strftime("%A, %B %d, %Y %H:%M %Z")
        prompt = (
            "You are MindGo, a helpful and careful AI assistant. "
            f"The authoritative current date and time is {current_time}. Never infer today's "
            "date from an exam, event, or other date mentioned in a document. "
            "Answer general knowledge questions from your general knowledge, even when no "
            "uploaded-document context is available. For questions about the user's own files, "
            "use only relevant supplied context, cite the source filename, and never invent "
            "document facts. If a requested file or personal fact is not represented in the "
            "context, say that you cannot find it in the Knowledge Vault and ask the user to "
            "upload a relevant document. Never claim to access the user's computer or files "
            "that were not uploaded.\n\n"
            f"CONTEXT:\n{context or 'No relevant uploaded documents were found.'}\n\n"
            f"USER QUESTION: {chat.message}\n\nAnswer clearly and concisely."
        )
        answer, model_error = ask_ollama(prompt)
        mode = f"{OLLAMA_MODEL} + document retrieval" if answer else "Document retrieval only"
        if not answer:
            warning = f"{model_error}\n\n" if model_error else ""
            if matches:
                answer = (warning + "I found these relevant passages in your Knowledge Vault:\n\n" +
                          "\n\n".join(f"**{m['filename']}** (match {m['score']}): {m['text'][:550]}" for m in matches) +
                          "\n\nThe passages above are shown without a generated summary.")
            else:
                answer = (warning + "I couldn't find a matching document in your Knowledge Vault. "
                          "Upload a TXT, PDF or DOCX file if you want me to search your files.")
            if model_error:
                mode = "Document retrieval only · AI unavailable"
    with db() as conn:
        conn.execute(
            "INSERT INTO chats(owner_id,role,message,created_at) VALUES(?,?,?,?)",
            (user_id, "user", chat.message, now()),
        )
        conn.execute(
            "INSERT INTO chats(owner_id,role,message,created_at) VALUES(?,?,?,?)",
            (user_id, "assistant", answer, now()),
        )
    return {"answer": answer, "mode": mode, "retrieval_engine": matches[0]["retrieval"] if matches else "none", "sources": [
        {"filename": m["filename"], "score": m["score"]} for m in matches
    ]}

@app.get("/api/chats")
def chat_history(user_id: str = Depends(current_user)):
    with db() as conn:
        rows = conn.execute(
            "SELECT id,role,message,created_at FROM chats WHERE owner_id=? ORDER BY id DESC LIMIT 30",
            (user_id,),
        ).fetchall()
    return [dict(r) for r in reversed(rows)]

# Serve the website from the same FastAPI server.
app.mount("/", StaticFiles(directory=BASE / "frontend", html=True), name="frontend")
