# Local Todo & Notes

A single-user, offline todo and Markdown notes app built with Flask, SQLite, and one inline HTML/CSS/JavaScript file.

## File structure

```text
todo_notes/
├── app.py                 # Configuration, SQLite schema, and JSON API
├── requirements.txt       # Flask dependency
├── templates/
│   └── index.html         # Dark responsive UI, Markdown editor, and client logic
├── tests/
│   ├── test_db.py         # Schema and relationship tests
│   ├── test_api.py        # API, linking, search, undo, and import/export tests
│   └── test_ui.py         # Single-file UI smoke tests
└── README.md
```

## Setup and run

```bash
cd todo_notes
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Open `http://127.0.0.1:5000`. The server binds to localhost only. The SQLite database is created at `todo_notes.db` next to `app.py`.

To change the port or database location, edit `PORT` and `DB_PATH` at the top of `app.py`. There are no command-line flags.

## Use

- Press `T` for a new task, `N` for a new note, and `/` to focus search.
- Use the sidebar for All, Today, Upcoming, Overdue, Completed, Notes, Pinned notes, and tag views.
- Drag task cards to reorder them.
- Add subtasks and track their progress from the task editor.
- Write Markdown in a note and see the live preview. Notes autosave while typing.
- Use the note editor's linked-tasks selector to connect one note to multiple tasks.
- Export JSON from the sidebar and import it with the adjacent button.
- Deleted tasks, notes, and subtasks can be restored with the Undo toast.

## Test

```bash
python -m unittest discover -s tests -t . -v
```

The tests use temporary SQLite databases and do not modify the app's real database.
