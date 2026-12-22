import json
import os
import sqlite3
from datetime import date, datetime, timezone

from flask import Flask, current_app, g, jsonify, render_template, request

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "todo_notes.db")
PORT = 5000
HOST = "127.0.0.1"
DEBUG = False

app = Flask(__name__)
app.config["DATABASE"] = DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    due_date TEXT,
    priority TEXT NOT NULL DEFAULT 'medium' CHECK (priority IN ('low', 'medium', 'high')),
    tags TEXT NOT NULL DEFAULT '[]',
    completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
    position REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS subtasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    todo_id INTEGER NOT NULL REFERENCES todos(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
    position REAL NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    pinned INTEGER NOT NULL DEFAULT 0 CHECK (pinned IN (0, 1)),
    tags TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS note_todos (
    note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
    todo_id INTEGER NOT NULL REFERENCES todos(id) ON DELETE CASCADE,
    PRIMARY KEY (note_id, todo_id)
);

CREATE INDEX IF NOT EXISTS idx_todos_active ON todos(deleted_at, position);
CREATE INDEX IF NOT EXISTS idx_subtasks_todo ON subtasks(todo_id, position);
CREATE INDEX IF NOT EXISTS idx_notes_active ON notes(deleted_at, pinned, updated_at);
CREATE INDEX IF NOT EXISTS idx_note_todos_todo ON note_todos(todo_id);
"""


class ApiError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


@app.errorhandler(ApiError)
def handle_api_error(error):
    return jsonify({"error": error.message}), error.status


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = get_db()
    db.executescript(SCHEMA)
    db.commit()


def json_object():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Expected a JSON object")
    return data


def clean_text(value, field, required=False):
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ApiError(f"{field} must be a string")
    value = value.strip() if required else value
    if required and not value:
        raise ApiError(f"{field} is required")
    return value


def normalize_tags(value):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ApiError("tags must be a list")
    tags = []
    seen = set()
    for value_item in value:
        if not isinstance(value_item, str):
            raise ApiError("Each tag must be a string")
        tag = value_item.strip()
        key = tag.casefold()
        if tag and key not in seen:
            tags.append(tag)
            seen.add(key)
    return tags


def normalize_due_date(value):
    if value in (None, ""):
        return None
    if not isinstance(value, str):
        raise ApiError("due_date must use YYYY-MM-DD")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as error:
        raise ApiError("due_date must use YYYY-MM-DD") from error


def normalize_priority(value):
    if value not in ("low", "medium", "high"):
        raise ApiError("priority must be low, medium, or high")
    return value


def normalize_bool(value, field):
    if isinstance(value, bool):
        return value
    if isinstance(value, int) and value in (0, 1):
        return bool(value)
    raise ApiError(f"{field} must be a boolean")


def normalize_position(value, field="position"):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiError(f"{field} must be a number")
    return float(value)


def normalize_id_list(value, field):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ApiError(f"{field} must be a list")
    result = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int):
            raise ApiError(f"{field} must contain integer IDs")
        if item not in result:
            result.append(item)
    return result


def stored_list(value):
    return json.loads(value or "[]")


def subtask_dict(row):
    return {
        "id": row["id"],
        "todo_id": row["todo_id"],
        "title": row["title"],
        "completed": bool(row["completed"]),
        "position": row["position"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def todo_dict(row, db=None):
    db = db or get_db()
    subtasks = [
        subtask_dict(item)
        for item in db.execute(
            "SELECT * FROM subtasks WHERE todo_id = ? ORDER BY position, id",
            (row["id"],),
        )
    ]
    note_ids = [
        item["note_id"]
        for item in db.execute(
            """
            SELECT nt.note_id
            FROM note_todos nt
            JOIN notes n ON n.id = nt.note_id
            WHERE nt.todo_id = ? AND n.deleted_at IS NULL
            ORDER BY nt.note_id
            """,
            (row["id"],),
        )
    ]
    completed_count = sum(1 for item in subtasks if item["completed"])
    total_count = len(subtasks)
    return {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "due_date": row["due_date"],
        "priority": row["priority"],
        "tags": stored_list(row["tags"]),
        "completed": bool(row["completed"]),
        "position": row["position"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "subtasks": subtasks,
        "note_ids": note_ids,
        "subtask_progress": {
            "completed": completed_count,
            "total": total_count,
            "percent": round(completed_count * 100 / total_count, 1) if total_count else 0,
        },
    }


def note_dict(row, db=None):
    db = db or get_db()
    todo_ids = [
        item["todo_id"]
        for item in db.execute(
            """
            SELECT nt.todo_id
            FROM note_todos nt
            JOIN todos t ON t.id = nt.todo_id
            WHERE nt.note_id = ? AND t.deleted_at IS NULL
            ORDER BY nt.todo_id
            """,
            (row["id"],),
        )
    ]
    return {
        "id": row["id"],
        "title": row["title"],
        "content": row["content"],
        "pinned": bool(row["pinned"]),
        "tags": stored_list(row["tags"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "todo_ids": todo_ids,
    }


def get_todo(todo_id, include_deleted=False):
    query = "SELECT * FROM todos WHERE id = ?"
    if not include_deleted:
        query += " AND deleted_at IS NULL"
    row = get_db().execute(query, (todo_id,)).fetchone()
    if row is None:
        raise ApiError("Todo not found", 404)
    return row


def get_note(note_id, include_deleted=False):
    query = "SELECT * FROM notes WHERE id = ?"
    if not include_deleted:
        query += " AND deleted_at IS NULL"
    row = get_db().execute(query, (note_id,)).fetchone()
    if row is None:
        raise ApiError("Note not found", 404)
    return row


def get_subtask(subtask_id):
    row = get_db().execute(
        "SELECT * FROM subtasks WHERE id = ?", (subtask_id,)
    ).fetchone()
    if row is None:
        raise ApiError("Subtask not found", 404)
    return row


def ensure_todos_exist(todo_ids):
    if not todo_ids:
        return
    placeholders = ",".join("?" for _ in todo_ids)
    rows = get_db().execute(
        f"SELECT id FROM todos WHERE id IN ({placeholders}) AND deleted_at IS NULL",
        todo_ids,
    ).fetchall()
    if len(rows) != len(todo_ids):
        raise ApiError("One or more todos do not exist")


def ensure_notes_exist(note_ids):
    if not note_ids:
        return
    placeholders = ",".join("?" for _ in note_ids)
    rows = get_db().execute(
        f"SELECT id FROM notes WHERE id IN ({placeholders}) AND deleted_at IS NULL",
        note_ids,
    ).fetchall()
    if len(rows) != len(note_ids):
        raise ApiError("One or more notes do not exist")


def set_note_links(note_id, todo_ids):
    db = get_db()
    ensure_todos_exist(todo_ids)
    db.execute("DELETE FROM note_todos WHERE note_id = ?", (note_id,))
    db.executemany(
        "INSERT INTO note_todos (note_id, todo_id) VALUES (?, ?)",
        [(note_id, todo_id) for todo_id in todo_ids],
    )


def set_todo_links(todo_id, note_ids):
    db = get_db()
    ensure_notes_exist(note_ids)
    db.execute("DELETE FROM note_todos WHERE todo_id = ?", (todo_id,))
    db.executemany(
        "INSERT INTO note_todos (note_id, todo_id) VALUES (?, ?)",
        [(note_id, todo_id) for note_id in note_ids],
    )


def next_position(table, todo_id=None):
    db = get_db()
    if table == "subtasks":
        row = db.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 AS next FROM subtasks WHERE todo_id = ?",
            (todo_id,),
        ).fetchone()
    else:
        row = db.execute(
            f"SELECT COALESCE(MAX(position), -1) + 1 AS next FROM {table}"
        ).fetchone()
    return row["next"]


def normalize_subtask_items(value):
    if value is None:
        return []
    if not isinstance(value, list):
        raise ApiError("subtasks must be a list")
    result = []
    for index, item in enumerate(value):
        if isinstance(item, str):
            item = {"title": item}
        if not isinstance(item, dict):
            raise ApiError("Each subtask must be an object or string")
        result.append(
            {
                "title": clean_text(item.get("title"), "subtask title", required=True),
                "completed": normalize_bool(item.get("completed", False), "subtask completed"),
                "position": normalize_position(item.get("position", index), "subtask position"),
            }
        )
    return result


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/state")
def api_state():
    db = get_db()
    todos = [
        todo_dict(row, db)
        for row in db.execute(
            "SELECT * FROM todos WHERE deleted_at IS NULL ORDER BY position, id"
        )
    ]
    notes = [
        note_dict(row, db)
        for row in db.execute(
            """
            SELECT * FROM notes
            WHERE deleted_at IS NULL
            ORDER BY pinned DESC, updated_at DESC, id DESC
            """
        )
    ]
    tags = sorted(
        {tag for item in [*todos, *notes] for tag in item["tags"]},
        key=str.casefold,
    )
    return jsonify(
        {
            "todos": todos,
            "notes": notes,
            "tags": tags,
            "today": date.today().isoformat(),
        }
    )


@app.get("/api/todos")
def list_todos():
    db = get_db()
    return jsonify(
        [
            todo_dict(row, db)
            for row in db.execute(
                "SELECT * FROM todos WHERE deleted_at IS NULL ORDER BY position, id"
            )
        ]
    )


@app.post("/api/todos")
def create_todo():
    db = get_db()
    data = json_object()
    title = clean_text(data.get("title"), "title", required=True)
    description = clean_text(data.get("description"), "description")
    due_date = normalize_due_date(data.get("due_date"))
    priority = normalize_priority(data.get("priority", "medium"))
    tags = normalize_tags(data.get("tags"))
    completed = normalize_bool(data.get("completed", False), "completed")
    position = (
        next_position("todos")
        if data.get("position") is None
        else normalize_position(data.get("position"))
    )
    subtasks = normalize_subtask_items(data.get("subtasks"))
    note_ids = normalize_id_list(data.get("note_ids"), "note_ids")
    now = utc_now()
    cursor = db.execute(
        """
        INSERT INTO todos
            (title, description, due_date, priority, tags, completed, position, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            title,
            description,
            due_date,
            priority,
            json.dumps(tags),
            int(completed),
            position,
            now,
            now,
        ),
    )
    todo_id = cursor.lastrowid
    for subtask in subtasks:
        db.execute(
            """
            INSERT INTO subtasks (todo_id, title, completed, position, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                todo_id,
                subtask["title"],
                int(subtask["completed"]),
                subtask["position"],
                now,
                now,
            ),
        )
    set_todo_links(todo_id, note_ids)
    db.commit()
    return jsonify(todo_dict(get_todo(todo_id), db)), 201


@app.put("/api/todos/reorder")
def reorder_todos():
    db = get_db()
    data = json_object()
    todo_ids = normalize_id_list(data.get("ids"), "ids")
    if not todo_ids:
        raise ApiError("ids must not be empty")
    placeholders = ",".join("?" for _ in todo_ids)
    rows = db.execute(
        f"SELECT id, position FROM todos WHERE id IN ({placeholders}) AND deleted_at IS NULL",
        todo_ids,
    ).fetchall()
    if len(rows) != len(todo_ids):
        raise ApiError("One or more todos do not exist")
    positions = sorted(row["position"] for row in rows)
    now = utc_now()
    for todo_id, position in zip(todo_ids, positions):
        db.execute(
            "UPDATE todos SET position = ?, updated_at = ? WHERE id = ?",
            (position, now, todo_id),
        )
    db.commit()
    return jsonify({"ok": True, "ids": todo_ids})


@app.put("/api/todos/<int:todo_id>")
def update_todo(todo_id):
    db = get_db()
    row = get_todo(todo_id)
    data = json_object()
    title = (
        clean_text(data.get("title"), "title", required=True)
        if "title" in data
        else row["title"]
    )
    description = (
        clean_text(data.get("description"), "description")
        if "description" in data
        else row["description"]
    )
    due_date = (
        normalize_due_date(data.get("due_date"))
        if "due_date" in data
        else row["due_date"]
    )
    priority = (
        normalize_priority(data.get("priority")) if "priority" in data else row["priority"]
    )
    tags = normalize_tags(data.get("tags")) if "tags" in data else stored_list(row["tags"])
    completed = (
        normalize_bool(data.get("completed"), "completed")
        if "completed" in data
        else bool(row["completed"])
    )
    position = (
        normalize_position(data.get("position"))
        if "position" in data
        else row["position"]
    )
    db.execute(
        """
        UPDATE todos
        SET title = ?, description = ?, due_date = ?, priority = ?, tags = ?,
            completed = ?, position = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            title,
            description,
            due_date,
            priority,
            json.dumps(tags),
            int(completed),
            position,
            utc_now(),
            todo_id,
        ),
    )
    if "note_ids" in data:
        set_todo_links(todo_id, normalize_id_list(data.get("note_ids"), "note_ids"))
    db.commit()
    return jsonify(todo_dict(get_todo(todo_id), db))


@app.delete("/api/todos/<int:todo_id>")
def delete_todo(todo_id):
    db = get_db()
    get_todo(todo_id)
    now = utc_now()
    db.execute(
        "UPDATE todos SET deleted_at = ?, updated_at = ? WHERE id = ?",
        (now, now, todo_id),
    )
    db.commit()
    return jsonify({"ok": True, "type": "todo", "id": todo_id})


@app.post("/api/todos/<int:todo_id>/restore")
def restore_todo(todo_id):
    db = get_db()
    get_todo(todo_id, include_deleted=True)
    db.execute(
        "UPDATE todos SET deleted_at = NULL, updated_at = ? WHERE id = ?",
        (utc_now(), todo_id),
    )
    db.commit()
    return jsonify(todo_dict(get_todo(todo_id), db))


@app.post("/api/todos/<int:todo_id>/subtasks")
def create_subtask(todo_id):
    db = get_db()
    get_todo(todo_id)
    data = json_object()
    title = clean_text(data.get("title"), "title", required=True)
    completed = normalize_bool(data.get("completed", False), "completed")
    position = (
        next_position("subtasks", todo_id)
        if data.get("position") is None
        else normalize_position(data.get("position"))
    )
    now = utc_now()
    cursor = db.execute(
        """
        INSERT INTO subtasks (todo_id, title, completed, position, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (todo_id, title, int(completed), position, now, now),
    )
    db.commit()
    row = db.execute("SELECT * FROM subtasks WHERE id = ?", (cursor.lastrowid,)).fetchone()
    return jsonify(subtask_dict(row)), 201


@app.put("/api/subtasks/<int:subtask_id>")
def update_subtask(subtask_id):
    db = get_db()
    row = get_subtask(subtask_id)
    data = json_object()
    title = (
        clean_text(data.get("title"), "title", required=True)
        if "title" in data
        else row["title"]
    )
    completed = (
        normalize_bool(data.get("completed"), "completed")
        if "completed" in data
        else bool(row["completed"])
    )
    position = (
        normalize_position(data.get("position"))
        if "position" in data
        else row["position"]
    )
    db.execute(
        "UPDATE subtasks SET title = ?, completed = ?, position = ?, updated_at = ? WHERE id = ?",
        (title, int(completed), position, utc_now(), subtask_id),
    )
    db.commit()
    return jsonify(subtask_dict(get_subtask(subtask_id)))


@app.delete("/api/subtasks/<int:subtask_id>")
def delete_subtask(subtask_id):
    db = get_db()
    row = get_subtask(subtask_id)
    snapshot = subtask_dict(row)
    db.execute("DELETE FROM subtasks WHERE id = ?", (subtask_id,))
    db.commit()
    return jsonify({"ok": True, "subtask": snapshot})


@app.get("/api/notes")
def list_notes():
    db = get_db()
    return jsonify(
        [
            note_dict(row, db)
            for row in db.execute(
                """
                SELECT * FROM notes
                WHERE deleted_at IS NULL
                ORDER BY pinned DESC, updated_at DESC, id DESC
                """
            )
        ]
    )


@app.post("/api/notes")
def create_note():
    db = get_db()
    data = json_object()
    title = clean_text(data.get("title"), "title")
    content = clean_text(data.get("content"), "content")
    pinned = normalize_bool(data.get("pinned", False), "pinned")
    tags = normalize_tags(data.get("tags"))
    todo_ids = normalize_id_list(data.get("todo_ids"), "todo_ids")
    now = utc_now()
    cursor = db.execute(
        """
        INSERT INTO notes (title, content, pinned, tags, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (title, content, int(pinned), json.dumps(tags), now, now),
    )
    note_id = cursor.lastrowid
    set_note_links(note_id, todo_ids)
    db.commit()
    return jsonify(note_dict(get_note(note_id), db)), 201


@app.put("/api/notes/<int:note_id>")
def update_note(note_id):
    db = get_db()
    row = get_note(note_id)
    data = json_object()
    title = clean_text(data.get("title"), "title") if "title" in data else row["title"]
    content = (
        clean_text(data.get("content"), "content") if "content" in data else row["content"]
    )
    pinned = (
        normalize_bool(data.get("pinned"), "pinned")
        if "pinned" in data
        else bool(row["pinned"])
    )
    tags = normalize_tags(data.get("tags")) if "tags" in data else stored_list(row["tags"])
    db.execute(
        """
        UPDATE notes
        SET title = ?, content = ?, pinned = ?, tags = ?, updated_at = ?
        WHERE id = ?
        """,
        (title, content, int(pinned), json.dumps(tags), utc_now(), note_id),
    )
    if "todo_ids" in data:
        set_note_links(note_id, normalize_id_list(data.get("todo_ids"), "todo_ids"))
    db.commit()
    return jsonify(note_dict(get_note(note_id), db))


@app.delete("/api/notes/<int:note_id>")
def delete_note(note_id):
    db = get_db()
    get_note(note_id)
    now = utc_now()
    db.execute(
        "UPDATE notes SET deleted_at = ?, updated_at = ? WHERE id = ?",
        (now, now, note_id),
    )
    db.commit()
    return jsonify({"ok": True, "type": "note", "id": note_id})


@app.post("/api/notes/<int:note_id>/restore")
def restore_note(note_id):
    db = get_db()
    get_note(note_id, include_deleted=True)
    db.execute(
        "UPDATE notes SET deleted_at = NULL, updated_at = ? WHERE id = ?",
        (utc_now(), note_id),
    )
    db.commit()
    return jsonify(note_dict(get_note(note_id), db))


@app.put("/api/notes/<int:note_id>/links")
def update_note_links(note_id):
    db = get_db()
    get_note(note_id)
    data = json_object()
    todo_ids = normalize_id_list(data.get("todo_ids"), "todo_ids")
    set_note_links(note_id, todo_ids)
    db.execute("UPDATE notes SET updated_at = ? WHERE id = ?", (utc_now(), note_id))
    db.commit()
    return jsonify(note_dict(get_note(note_id), db))


@app.get("/api/search")
def search():
    query = request.args.get("q", "").strip().casefold()
    if not query:
        return jsonify({"todos": [], "notes": []})
    db = get_db()
    todos = []
    for row in db.execute("SELECT * FROM todos WHERE deleted_at IS NULL ORDER BY position, id"):
        item = todo_dict(row, db)
        haystack = " ".join(
            [item["title"], item["description"], *item["tags"]]
            + [subtask["title"] for subtask in item["subtasks"]]
        ).casefold()
        if query in haystack:
            todos.append(item)
    notes = []
    for row in db.execute("SELECT * FROM notes WHERE deleted_at IS NULL"):
        item = note_dict(row, db)
        haystack = " ".join([item["title"], item["content"], *item["tags"]]).casefold()
        if query in haystack:
            notes.append(item)
    return jsonify({"todos": todos, "notes": notes})


def export_payload():
    db = get_db()
    todos = []
    for row in db.execute(
        "SELECT * FROM todos WHERE deleted_at IS NULL ORDER BY position, id"
    ):
        item = todo_dict(row, db)
        item.pop("note_ids")
        item.pop("subtask_progress")
        todos.append(item)
    notes = [
        note_dict(row, db)
        for row in db.execute(
            "SELECT * FROM notes WHERE deleted_at IS NULL ORDER BY id"
        )
    ]
    return {
        "version": 1,
        "exported_at": utc_now(),
        "todos": todos,
        "notes": notes,
    }


@app.get("/api/export")
def export_data():
    response = jsonify(export_payload())
    response.headers["Content-Disposition"] = "attachment; filename=todo_notes_export.json"
    return response


@app.post("/api/import")
def import_data():
    db = get_db()
    data = json_object()
    if data.get("version", 1) != 1:
        raise ApiError("Unsupported import version")
    todo_items = data.get("todos")
    note_items = data.get("notes")
    if not isinstance(todo_items, list) or not isinstance(note_items, list):
        raise ApiError("Import must contain todos and notes lists")
    try:
        db.execute("DELETE FROM note_todos")
        db.execute("DELETE FROM subtasks")
        db.execute("DELETE FROM notes")
        db.execute("DELETE FROM todos")
        db.execute("DELETE FROM sqlite_sequence WHERE name IN ('todos', 'notes', 'subtasks')")
        todo_ids = set()
        for item in todo_items:
            if not isinstance(item, dict):
                raise ApiError("Each todo must be an object")
            todo_id = item.get("id")
            if isinstance(todo_id, bool) or not isinstance(todo_id, int) or todo_id in todo_ids:
                raise ApiError("Each imported todo needs a unique integer id")
            todo_ids.add(todo_id)
            title = clean_text(item.get("title"), "title", required=True)
            description = clean_text(item.get("description"), "description")
            due_date = normalize_due_date(item.get("due_date"))
            priority = normalize_priority(item.get("priority", "medium"))
            tags = normalize_tags(item.get("tags"))
            completed = normalize_bool(item.get("completed", False), "completed")
            position = normalize_position(item.get("position", 0))
            created_at = clean_text(item.get("created_at"), "created_at") or utc_now()
            updated_at = clean_text(item.get("updated_at"), "updated_at") or created_at
            db.execute(
                """
                INSERT INTO todos
                    (id, title, description, due_date, priority, tags, completed, position, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    todo_id,
                    title,
                    description,
                    due_date,
                    priority,
                    json.dumps(tags),
                    int(completed),
                    position,
                    created_at,
                    updated_at,
                ),
            )
            for index, subtask in enumerate(normalize_subtask_items(item.get("subtasks"))):
                now = utc_now()
                db.execute(
                    """
                    INSERT INTO subtasks (todo_id, title, completed, position, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        todo_id,
                        subtask["title"],
                        int(subtask["completed"]),
                        normalize_position(subtask.get("position", index)),
                        now,
                        now,
                    ),
                )
        note_ids = set()
        links = []
        for item in note_items:
            if not isinstance(item, dict):
                raise ApiError("Each note must be an object")
            note_id = item.get("id")
            if isinstance(note_id, bool) or not isinstance(note_id, int) or note_id in note_ids:
                raise ApiError("Each imported note needs a unique integer id")
            note_ids.add(note_id)
            title = clean_text(item.get("title"), "title")
            content = clean_text(item.get("content"), "content")
            pinned = normalize_bool(item.get("pinned", False), "pinned")
            tags = normalize_tags(item.get("tags"))
            created_at = clean_text(item.get("created_at"), "created_at") or utc_now()
            updated_at = clean_text(item.get("updated_at"), "updated_at") or created_at
            db.execute(
                """
                INSERT INTO notes (id, title, content, pinned, tags, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (note_id, title, content, int(pinned), json.dumps(tags), created_at, updated_at),
            )
            links.append((note_id, normalize_id_list(item.get("todo_ids"), "todo_ids")))
        for note_id, linked_todo_ids in links:
            for todo_id in linked_todo_ids:
                if todo_id not in todo_ids:
                    raise ApiError("Import contains a link to a missing todo")
                db.execute(
                    "INSERT INTO note_todos (note_id, todo_id) VALUES (?, ?)",
                    (note_id, todo_id),
                )
        db.commit()
    except Exception:
        db.rollback()
        raise
    return jsonify({"ok": True})


if __name__ == "__main__":
    with app.app_context():
        init_db()
    app.run(host=HOST, port=PORT, debug=DEBUG)
