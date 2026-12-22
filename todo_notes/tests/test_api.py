import os
import tempfile
import unittest

from app import app, init_db


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        app.config.update(
            TESTING=True,
            DATABASE=os.path.join(self.temp_dir.name, "test.db"),
        )
        with app.app_context():
            init_db()
        self.client = app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def create_todo(self, **overrides):
        payload = {
            "title": "Write tests",
            "description": "Cover the API",
            "due_date": "2030-01-02",
            "priority": "high",
            "tags": ["work", "api"],
            "subtasks": [
                {"title": "Create endpoint", "completed": True},
                {"title": "Run tests"},
            ],
        }
        payload.update(overrides)
        response = self.client.post("/api/todos", json=payload)
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        return response.get_json()

    def create_note(self, **overrides):
        payload = {
            "title": "API notes",
            "content": "# Header\nSome **bold** text",
            "tags": ["work"],
            "todo_ids": [],
        }
        payload.update(overrides)
        response = self.client.post("/api/notes", json=payload)
        self.assertEqual(response.status_code, 201, response.get_data(as_text=True))
        return response.get_json()

    def test_todo_crud_subtasks_and_reorder(self):
        first = self.create_todo()
        second = self.create_todo(title="Second", position=10)
        self.assertEqual(first["subtask_progress"]["percent"], 50.0)
        self.assertEqual(first["tags"], ["work", "api"])

        response = self.client.put(
            f"/api/todos/{first['id']}",
            json={"title": "Updated", "completed": True, "priority": "low"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["title"], "Updated")
        self.assertTrue(response.get_json()["completed"])

        subtask = first["subtasks"][1]
        response = self.client.put(
            f"/api/subtasks/{subtask['id']}", json={"completed": True}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["completed"])

        response = self.client.post(
            f"/api/todos/{first['id']}/subtasks", json={"title": "Third"}
        )
        self.assertEqual(response.status_code, 201)
        new_subtask = response.get_json()
        response = self.client.delete(f"/api/subtasks/{new_subtask['id']}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["subtask"]["title"], "Third")

        response = self.client.put(
            "/api/todos/reorder", json={"ids": [second["id"], first["id"]]}
        )
        self.assertEqual(response.status_code, 200)
        state = self.client.get("/api/state").get_json()
        self.assertEqual([todo["id"] for todo in state["todos"]], [second["id"], first["id"]])

    def test_notes_links_search_and_undo(self):
        todo = self.create_todo()
        note = self.create_note(todo_ids=[todo["id"]])
        self.assertEqual(note["todo_ids"], [todo["id"]])
        todo_state = self.client.get("/api/todos").get_json()[0]
        self.assertEqual(todo_state["note_ids"], [note["id"]])

        response = self.client.put(
            f"/api/notes/{note['id']}", json={"content": "needle in a note", "pinned": True}
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["pinned"])
        results = self.client.get("/api/search?q=needle").get_json()
        self.assertEqual([item["id"] for item in results["notes"]], [note["id"]])
        results = self.client.get("/api/search?q=write").get_json()
        self.assertEqual([item["id"] for item in results["todos"]], [todo["id"]])

        response = self.client.delete(f"/api/todos/{todo['id']}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/todos").get_json(), [])
        response = self.client.post(f"/api/todos/{todo['id']}/restore")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.client.get("/api/todos").get_json()), 1)

        response = self.client.delete(f"/api/notes/{note['id']}")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.client.get("/api/notes").get_json(), [])
        response = self.client.post(f"/api/notes/{note['id']}/restore")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.client.get("/api/notes").get_json()), 1)

    def test_export_import_round_trip(self):
        todo = self.create_todo()
        note = self.create_note(todo_ids=[todo["id"]], tags=["work", "ideas"])
        exported = self.client.get("/api/export")
        self.assertEqual(exported.status_code, 200)
        payload = exported.get_json()
        self.assertEqual(payload["version"], 1)
        self.assertEqual(len(payload["todos"]), 1)
        self.assertEqual(len(payload["notes"]), 1)
        self.assertEqual(payload["notes"][0]["todo_ids"], [todo["id"]])

        response = self.client.post("/api/import", json=payload)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        state = self.client.get("/api/state").get_json()
        self.assertEqual(len(state["todos"]), 1)
        self.assertEqual(len(state["notes"]), 1)
        self.assertEqual(state["notes"][0]["todo_ids"], [todo["id"]])
        self.assertEqual(state["todos"][0]["subtask_progress"]["total"], 2)
        self.assertEqual(state["tags"], ["api", "ideas", "work"])

    def test_validation(self):
        response = self.client.post("/api/todos", json={"title": ""})
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            "/api/todos", json={"title": "Bad", "priority": "urgent"}
        )
        self.assertEqual(response.status_code, 400)
        response = self.client.post(
            "/api/todos", json={"title": "Bad", "due_date": "tomorrow"}
        )
        self.assertEqual(response.status_code, 400)
        response = self.client.post("/api/notes", json={"todo_ids": [999]})
        self.assertEqual(response.status_code, 400)


if __name__ == "__main__":
    unittest.main()
