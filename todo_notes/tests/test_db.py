import os
import tempfile
import unittest

from app import app, get_db, init_db


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        app.config.update(
            TESTING=True,
            DATABASE=os.path.join(self.temp_dir.name, "test.db"),
        )
        with app.app_context():
            init_db()

    def test_schema_and_note_todo_cascade(self):
        with app.app_context():
            db = get_db()
            tables = {
                row["name"]
                for row in db.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            self.assertTrue(
                {"todos", "subtasks", "notes", "note_todos"}.issubset(tables)
            )
            todo_columns = {
                row["name"] for row in db.execute("PRAGMA table_info(todos)")
            }
            note_columns = {
                row["name"] for row in db.execute("PRAGMA table_info(notes)")
            }
            self.assertIn("deleted_at", todo_columns)
            self.assertIn("deleted_at", note_columns)
            db.execute(
                "INSERT INTO todos (title, created_at, updated_at) VALUES (?, ?, ?)",
                ("Database test", "now", "now"),
            )
            todo_id = db.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
            db.execute(
                "INSERT INTO notes (title, created_at, updated_at) VALUES (?, ?, ?)",
                ("Database test", "now", "now"),
            )
            note_id = db.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
            db.execute(
                "INSERT INTO note_todos (note_id, todo_id) VALUES (?, ?)",
                (note_id, todo_id),
            )
            db.commit()
            link = db.execute(
                "SELECT note_id, todo_id FROM note_todos"
            ).fetchone()
            self.assertEqual((link["note_id"], link["todo_id"]), (note_id, todo_id))
            db.execute("DELETE FROM todos WHERE id = ?", (todo_id,))
            db.commit()
            self.assertEqual(
                db.execute("SELECT COUNT(*) AS count FROM note_todos").fetchone()["count"],
                0,
            )

    def tearDown(self):
        self.temp_dir.cleanup()


if __name__ == "__main__":
    unittest.main()
