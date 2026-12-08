import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from fastapi import HTTPException
from starlette.requests import Request

from backend import main


class SupabaseAuthTests(unittest.TestCase):
    def test_api_token_is_verified_and_resolves_user_id(self):
        request = Request({
            "type": "http",
            "headers": [(b"authorization", b"Bearer signed-token")],
        })
        response = Mock()
        response.json.return_value = {"id": "verified-user"}

        with patch.object(main, "AUTH_ENABLED", True), \
             patch.object(main, "SUPABASE_URL", "https://mindgo.supabase.co"), \
             patch.object(main, "SUPABASE_ANON_KEY", "public-key"), \
             patch("backend.main.httpx.get", return_value=response) as get:
            self.assertEqual(main.current_user(request), "verified-user")

        get.assert_called_once_with(
            "https://mindgo.supabase.co/auth/v1/user",
            headers={"apikey": "public-key", "Authorization": "Bearer signed-token"},
            timeout=8,
        )

    def test_authenticated_api_rejects_missing_bearer_token(self):
        request = Request({"type": "http", "headers": []})
        with patch.object(main, "AUTH_ENABLED", True):
            with self.assertRaises(HTTPException) as raised:
                main.current_user(request)
        self.assertEqual(raised.exception.status_code, 401)


class PostgresCompatibilityTests(unittest.TestCase):
    def test_db_uses_explicit_postgres_connection_settings(self):
        psycopg_module = ModuleType("psycopg")
        psycopg_module.connect = Mock(return_value=object())
        rows_module = ModuleType("psycopg.rows")
        rows_module.dict_row = object()

        with patch.dict(sys.modules, {
            "psycopg": psycopg_module,
            "psycopg.rows": rows_module,
        }), patch.multiple(
            main,
            DB_FIELDS_COMPLETE=True,
            DB_HOST="db.example.com",
            DB_PORT="5432",
            DB_NAME="mindgo",
            DB_USER="mindgo_user",
            DB_PASSWORD="private-password",
            DB_SSLMODE="require",
        ):
            connection = main.db()

        psycopg_module.connect.assert_called_once_with(
            host="db.example.com",
            port="5432",
            dbname="mindgo",
            user="mindgo_user",
            password="private-password",
            sslmode="require",
            row_factory=rows_module.dict_row,
        )
        self.assertIs(connection.connection, psycopg_module.connect.return_value)

    def test_insert_ids_and_dictionary_rows_match_sqlite_api(self):
        class FakeCursor:
            rowcount = 1

            def fetchone(self):
                return {"id": 17, "count": 3}

            def fetchall(self):
                return [{"id": 17, "count": 3}]

        class FakeConnection:
            def __init__(self):
                self.statement = None
                self.parameters = None

            def execute(self, statement, parameters=()):
                self.statement = statement
                self.parameters = parameters
                return FakeCursor()

        raw_connection = FakeConnection()
        connection = main.PostgresConnection(raw_connection)
        cursor = connection.execute("INSERT INTO tasks(title) VALUES(?)", ("item",))

        self.assertEqual(raw_connection.statement, "INSERT INTO tasks(title) VALUES(%s) RETURNING id")
        self.assertEqual(raw_connection.parameters, ("item",))
        self.assertEqual(cursor.lastrowid, 17)

        row = main.PostgresCursor(FakeCursor()).fetchone()
        self.assertEqual(row[0], 17)
        self.assertEqual(dict(row), {"id": 17, "count": 3})


class MultiUserIsolationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.original_db_path = main.DB_PATH
        main.DB_PATH = Path(self.temp_dir.name) / "workspace.db"
        main.init_db()
        self.user_id = "account-one"
        main.app.dependency_overrides[main.current_user] = lambda: self.user_id
        self.client = TestClient(main.app)

    def tearDown(self):
        self.client.close()
        main.app.dependency_overrides.clear()
        main.DB_PATH = self.original_db_path
        self.temp_dir.cleanup()

    def test_public_configuration_keeps_database_credentials_private(self):
        with patch.object(main, "AUTH_ENABLED", False), \
             patch.object(main, "SUPABASE_URL", ""), \
             patch.object(main, "SUPABASE_ANON_KEY", ""), \
             patch.object(main, "DATABASE_URL", ""):
            response = self.client.get("/api/config")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["auth_enabled"])
        self.assertEqual(response.json()["storage_mode"], "sqlite")
        self.assertFalse(response.json()["database_configured"])
        self.assertNotIn("database_url", response.json())
        self.assertEqual(response.headers["x-content-type-options"], "nosniff")

    def test_workspace_config_reports_postgres_without_exposing_connection_string(self):
        with patch.object(main, "DATABASE_URL", "postgresql://private-connection"):
            response = self.client.get("/api/config")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["storage_mode"], "postgres")
        self.assertTrue(response.json()["database_configured"])
        self.assertNotIn("database_url", response.json())

    def test_accounts_only_list_their_own_projects(self):
        created = self.client.post("/api/projects", json={"name": "Private project"})
        self.assertEqual(created.status_code, 200)

        self.user_id = "account-two"
        self.assertEqual(self.client.get("/api/projects").json(), [])

    def test_accounts_cannot_modify_another_users_task(self):
        created = self.client.post("/api/tasks", json={"title": "Private task"})
        task_id = created.json()["id"]

        self.user_id = "account-two"
        self.assertEqual(self.client.patch(f"/api/tasks/{task_id}/complete").status_code, 404)
        self.assertEqual(self.client.delete(f"/api/tasks/{task_id}").status_code, 404)

    def test_uploaded_documents_are_private_to_the_owner(self):
        uploaded = self.client.post(
            "/api/documents",
            files={"file": ("notes.txt", b"private account notes", "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200)
        document_id = uploaded.json()["id"]
        opened = self.client.get(f"/api/documents/{document_id}/file")
        self.assertEqual(opened.status_code, 200)
        self.assertEqual(opened.content, b"private account notes")
        self.assertEqual(opened.headers["x-original-file"], "true")

        self.user_id = "account-two"
        self.assertEqual(self.client.get("/api/documents").json(), [])
        self.assertEqual(self.client.get(f"/api/documents/{document_id}/file").status_code, 404)

    def test_pdf_open_returns_original_bytes_and_marks_legacy_text(self):
        pdf_bytes = b"%PDF-1.4\n% test PDF bytes\n%%EOF"
        with patch.object(main, "extract_text", return_value="Extracted page text"):
            uploaded = self.client.post(
                "/api/documents",
                files={"file": ("sample.pdf", pdf_bytes, "application/pdf")},
            )
        self.assertEqual(uploaded.status_code, 200)
        opened = self.client.get(f"/api/documents/{uploaded.json()['id']}/file")
        self.assertEqual(opened.status_code, 200)
        self.assertEqual(opened.content, pdf_bytes)
        self.assertEqual(opened.headers["content-type"], "application/pdf")
        self.assertEqual(opened.headers["x-original-file"], "true")
        self.assertIn("inline", opened.headers["content-disposition"])
        listed = self.client.get("/api/documents").json()
        document = next(item for item in listed if item["id"] == uploaded.json()["id"])
        self.assertEqual(document["file_size"], len(pdf_bytes))
        downloaded = self.client.get(
            f"/api/documents/{uploaded.json()['id']}/file",
            params={"download": "true"},
        )
        self.assertEqual(downloaded.content, pdf_bytes)
        self.assertIn("attachment", downloaded.headers["content-disposition"])

        with main.db() as conn:
            cur = conn.execute(
                "INSERT INTO documents(owner_id,filename,content,created_at) VALUES(?,?,?,?)",
                (self.user_id, "legacy.pdf", "Previously extracted text", "today"),
            )
            legacy_id = cur.lastrowid
        legacy = self.client.get(f"/api/documents/{legacy_id}/file")
        self.assertEqual(legacy.status_code, 200)
        self.assertEqual(legacy.text, "Previously extracted text")
        self.assertEqual(legacy.headers["x-original-file"], "false")
        legacy_listing = self.client.get("/api/documents").json()
        legacy_document = next(item for item in legacy_listing if item["id"] == legacy_id)
        self.assertIsNone(legacy_document["file_size"])
        legacy_download = self.client.get(
            f"/api/documents/{legacy_id}/file",
            params={"download": "true"},
        )
        self.assertEqual(legacy_download.text, "Previously extracted text")
        self.assertIn('filename="legacy.pdf.txt"', legacy_download.headers["content-disposition"])
        self.assertIn("attachment", legacy_download.headers["content-disposition"])

    def test_document_search_matches_filename_and_extracted_text(self):
        uploaded = self.client.post(
            "/api/documents",
            files={"file": ("lecture-notes.txt", b"Boolean algebra and logic gates", "text/plain")},
        )
        self.assertEqual(uploaded.status_code, 200)

        by_name = self.client.get("/api/documents", params={"q": "lecture"})
        by_content = self.client.get("/api/documents", params={"q": "BOOLEAN"})
        self.assertEqual([doc["filename"] for doc in by_name.json()], ["lecture-notes.txt"])
        self.assertEqual([doc["filename"] for doc in by_content.json()], ["lecture-notes.txt"])

        self.user_id = "account-two"
        self.assertEqual(self.client.get("/api/documents", params={"q": "Boolean"}).json(), [])

    def test_upload_size_limit_is_25_mib(self):
        payload = b"x" * main.MAX_UPLOAD_BYTES
        with patch.object(main, "extract_text", return_value="Large upload"):
            accepted = self.client.post(
                "/api/documents",
                files={"file": ("large.txt", payload, "text/plain")},
            )
            rejected = self.client.post(
                "/api/documents",
                files={"file": ("too-large.txt", payload + b"x", "text/plain")},
            )

        self.assertEqual(main.MAX_UPLOAD_BYTES, 25 * 1024 * 1024)
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(rejected.status_code, 413)
        self.assertEqual(rejected.json()["detail"], "Files must be 25 MB or smaller.")

    def test_assistant_can_find_a_document_by_filename(self):
        with main.db() as conn:
            conn.execute(
                "INSERT INTO documents(owner_id,filename,content,created_at) VALUES(?,?,?,?)",
                (self.user_id, "DE.pdf", "The contents are about an unrelated lecture.", "today"),
            )

        with patch.dict("sys.modules", {"sentence_transformers": None}):
            matches = main.retrieve("I want the DE file PDF", self.user_id)

        self.assertTrue(matches)
        self.assertEqual(matches[0]["filename"], "DE.pdf")

    def test_retrieval_matches_common_subject_and_exam_wording(self):
        with main.db() as conn:
            conn.execute(
                "INSERT INTO documents(owner_id,filename,content,created_at) VALUES(?,?,?,?)",
                (self.user_id, "schedule.pdf", "Mathematics examination date: December 20.", "today"),
            )

        with patch.dict("sys.modules", {"sentence_transformers": None}):
            matches = main.retrieve("When is my maths exam?", self.user_id)

        self.assertTrue(matches)
        self.assertEqual(matches[0]["filename"], "schedule.pdf")

    def test_assistant_can_answer_general_questions_without_document_matches(self):
        answer = "An electric motor converts electrical energy into mechanical motion."
        with patch.object(main, "retrieve", return_value=[]), \
             patch.object(main, "ask_ollama", return_value=(answer, None)) as model:
            response = self.client.post("/api/assistant", json={"message": "What does an electric motor do?"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answer"], answer)
        prompt = model.call_args.args[0]
        self.assertIn("Answer general knowledge questions", prompt)

    def test_assistant_reports_when_generation_is_unavailable(self):
        with patch.object(main, "retrieve", return_value=[]), \
             patch.object(main, "ask_ollama", return_value=(None, "Ollama is unavailable.")):
            response = self.client.post("/api/assistant", json={"message": "What is an electric motor?"})

        self.assertEqual(response.status_code, 200)
        self.assertIn("Ollama is unavailable.", response.json()["answer"])
        self.assertIn("AI unavailable", response.json()["mode"])

    def test_current_date_uses_client_timezone_without_llm_or_document_context(self):
        timezone = "Asia/Kolkata"
        expected = main.current_date_answer(timezone)
        with patch.object(main, "retrieve") as retrieval, \
             patch.object(main, "ask_ollama") as model:
            response = self.client.post(
                "/api/assistant",
                json={"message": "Tell me todays date", "timezone": timezone},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answer"], expected)
        self.assertEqual(response.json()["mode"], "System date")
        self.assertEqual(response.json()["sources"], [])
        retrieval.assert_not_called()
        model.assert_not_called()
        self.assertFalse(main.asks_for_today("When is my maths exam?"))


if __name__ == "__main__":
    unittest.main()
