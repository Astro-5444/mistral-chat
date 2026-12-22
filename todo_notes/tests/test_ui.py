import os
import tempfile
import unittest

from app import app, init_db


class UiTests(unittest.TestCase):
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

    def test_index_serves_single_file_dark_ui(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content_type, "text/html; charset=utf-8")
        html = response.get_data(as_text=True)
        self.assertIn("<style>", html)
        self.assertIn("<script>", html)
        self.assertNotIn("<script src=", html)
        self.assertNotIn("<link rel=", html)
        for marker in [
            'id="sidebar"',
            'id="list"',
            'id="editor"',
            'id="search"',
            'id="note-content"',
            'id="note-preview"',
            "dragstart",
            "renderMarkdown",
            "export-data",
            "import-data",
        ]:
            self.assertIn(marker, html)

    def test_state_endpoint_supplies_today(self):
        response = self.client.get("/api/state")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(data["todos"], [])
        self.assertEqual(data["notes"], [])
        self.assertRegex(data["today"], r"^\d{4}-\d{2}-\d{2}$")


if __name__ == "__main__":
    unittest.main()
