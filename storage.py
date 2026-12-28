"""SQLite storage and JSON backup support for DailyTodo.

This module uses only Python's standard library and can be tested without Kivy.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from datetime import date, datetime
from typing import Any


SCHEMA_VERSION = 1


def _valid_iso_date(value: str) -> bool:
    try:
        date.fromisoformat(value)
        return True
    except (TypeError, ValueError):
        return False


class TodoStorage:
    """Persistent task storage backed by SQLite."""

    def __init__(self, database_path: str) -> None:
        self.database_path = os.path.abspath(os.path.expanduser(database_path))
        os.makedirs(os.path.dirname(self.database_path), exist_ok=True)
        self.connection = sqlite3.connect(self.database_path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self._create_schema()

    def _create_schema(self) -> None:
        with self.connection:
            self.connection.execute(
                """
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    task_type TEXT NOT NULL CHECK (task_type IN ('daily', 'one_time')),
                    created_at TEXT NOT NULL,
                    target_date TEXT
                )
                """
            )
            self.connection.execute(
                """
                CREATE TABLE IF NOT EXISTS completions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    task_id INTEGER NOT NULL,
                    date TEXT NOT NULL,
                    completed INTEGER NOT NULL DEFAULT 0 CHECK (completed IN (0, 1)),
                    UNIQUE(task_id, date),
                    FOREIGN KEY(task_id) REFERENCES tasks(id) ON DELETE CASCADE
                )
                """
            )
            self.connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_tasks_type_date ON tasks(task_type, target_date)"
            )
            self.connection.execute(
                "CREATE INDEX IF NOT EXISTS idx_completions_date ON completions(date)"
            )

    def add_task(
        self,
        title: str,
        description: str = "",
        task_type: str = "daily",
        target_date: str | None = None,
    ) -> int:
        title = title.strip()
        description = description.strip()
        if not title:
            raise ValueError("Название задачи не может быть пустым.")
        if task_type not in ("daily", "one_time"):
            raise ValueError("Неизвестный тип задачи.")
        if task_type == "one_time":
            if not target_date or not _valid_iso_date(target_date):
                raise ValueError("Для разовой задачи укажите корректную дату.")
        else:
            target_date = None

        created_at = datetime.now().isoformat(timespec="seconds")
        with self.connection:
            cursor = self.connection.execute(
                """INSERT INTO tasks (title, description, task_type, created_at, target_date)
                   VALUES (?, ?, ?, ?, ?)""",
                (title, description, task_type, created_at, target_date),
            )
        return int(cursor.lastrowid)

    def update_task(
        self,
        task_id: int,
        title: str,
        description: str,
        task_type: str,
        target_date: str | None,
    ) -> None:
        title = title.strip()
        description = description.strip()
        if not title:
            raise ValueError("Название задачи не может быть пустым.")
        if task_type not in ("daily", "one_time"):
            raise ValueError("Неизвестный тип задачи.")
        if task_type == "one_time":
            if not target_date or not _valid_iso_date(target_date):
                raise ValueError("Для разовой задачи укажите корректную дату.")
        else:
            target_date = None

        with self.connection:
            cursor = self.connection.execute(
                """UPDATE tasks
                   SET title = ?, description = ?, task_type = ?, target_date = ?
                   WHERE id = ?""",
                (title, description, task_type, target_date, int(task_id)),
            )
            if cursor.rowcount == 0:
                raise LookupError("Задача не найдена.")

    def delete_task(self, task_id: int) -> None:
        with self.connection:
            self.connection.execute("DELETE FROM tasks WHERE id = ?", (int(task_id),))

    def set_completed(self, task_id: int, day: str, completed: bool) -> None:
        if not _valid_iso_date(day):
            raise ValueError("Некорректная дата.")
        with self.connection:
            self.connection.execute(
                """INSERT INTO completions (task_id, date, completed)
                   VALUES (?, ?, ?)
                   ON CONFLICT(task_id, date)
                   DO UPDATE SET completed = excluded.completed""",
                (int(task_id), day, 1 if completed else 0),
            )

    def get_tasks(self, day: str, task_type: str | None = None) -> list[dict[str, Any]]:
        if not _valid_iso_date(day):
            raise ValueError("Некорректная дата.")
        if task_type not in (None, "daily", "one_time"):
            raise ValueError("Неизвестный тип задачи.")

        params: list[Any] = [day]
        where = ""
        if task_type == "daily":
            where = "WHERE t.task_type = 'daily'"
        elif task_type == "one_time":
            where = "WHERE t.task_type = 'one_time' AND t.target_date = ?"
            params.append(day)
        else:
            where = "WHERE t.task_type = 'daily' OR (t.task_type = 'one_time' AND t.target_date = ?)"
            params.append(day)

        rows = self.connection.execute(
            f"""SELECT t.id, t.title, t.description, t.task_type, t.created_at,
                       t.target_date, COALESCE(c.completed, 0) AS completed
                FROM tasks AS t
                LEFT JOIN completions AS c ON c.task_id = t.id AND c.date = ?
                {where}
                ORDER BY t.id""",
            params,
        ).fetchall()
        return [dict(row) for row in rows]

    def get_stats(self, day: str) -> dict[str, int | float]:
        tasks = self.get_tasks(day)
        total = len(tasks)
        completed = sum(1 for task in tasks if task["completed"] == 1)
        remaining = total - completed
        progress = round((completed / total) * 100, 1) if total else 0.0
        return {
            "total": total,
            "completed": completed,
            "remaining": remaining,
            "progress": progress,
        }

    def export_json(self, json_path: str) -> str:
        """Write a complete, portable JSON snapshot atomically."""
        target = os.path.abspath(os.path.expanduser(json_path))
        parent = os.path.dirname(target)
        os.makedirs(parent, exist_ok=True)

        tasks = [dict(row) for row in self.connection.execute(
            "SELECT id, title, description, task_type, created_at, target_date FROM tasks ORDER BY id"
        ).fetchall()]
        completions = [dict(row) for row in self.connection.execute(
            "SELECT id, task_id, date, completed FROM completions ORDER BY id"
        ).fetchall()]
        payload = {
            "app": "DailyTodo",
            "schema_version": SCHEMA_VERSION,
            "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "tasks": tasks,
            "completions": completions,
        }

        temp_path = ""
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                dir=parent,
                prefix=".dailytodo_",
                suffix=".tmp",
                delete=False,
            ) as file:
                temp_path = file.name
                json.dump(payload, file, ensure_ascii=False, indent=2)
                file.write("\n")
            os.replace(temp_path, target)
        except Exception:
            if temp_path and os.path.exists(temp_path):
                os.remove(temp_path)
            raise
        return target

    def import_json(self, json_path: str) -> int:
        """Replace the current database contents with a validated JSON snapshot.

        The import runs in one transaction. If validation or insertion fails,
        the existing database remains unchanged.
        """
        source = os.path.abspath(os.path.expanduser(json_path))
        with open(source, "r", encoding="utf-8") as file:
            payload = json.load(file)

        if not isinstance(payload, dict) or payload.get("app") != "DailyTodo":
            raise ValueError("Это не файл резервной копии DailyTodo.")
        version = payload.get("schema_version")
        if version != SCHEMA_VERSION:
            raise ValueError(f"Неподдерживаемая версия JSON-сейва: {version!r}.")

        tasks = payload.get("tasks")
        completions = payload.get("completions")
        if not isinstance(tasks, list) or not isinstance(completions, list):
            raise ValueError("В JSON отсутствуют списки tasks или completions.")

        clean_tasks: list[tuple[Any, ...]] = []
        task_ids: set[int] = set()
        for item in tasks:
            if not isinstance(item, dict):
                raise ValueError("Некорректная запись задачи в JSON.")
            try:
                task_id = int(item["id"])
                title = str(item["title"]).strip()
                description = str(item.get("description", ""))
                task_type = item["task_type"]
                created_at = str(item.get("created_at") or datetime.now().isoformat(timespec="seconds"))
                target_date = item.get("target_date")
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError("Некорректные поля задачи в JSON.") from error
            if task_id <= 0 or task_id in task_ids or not title:
                raise ValueError("В JSON обнаружен повторяющийся ID или пустое название задачи.")
            if task_type not in ("daily", "one_time"):
                raise ValueError("В JSON обнаружен неизвестный тип задачи.")
            if task_type == "one_time":
                if not isinstance(target_date, str) or not _valid_iso_date(target_date):
                    raise ValueError("У разовой задачи в JSON некорректная дата.")
            else:
                target_date = None
            task_ids.add(task_id)
            clean_tasks.append((task_id, title, description, task_type, created_at, target_date))

        clean_completions: list[tuple[Any, ...]] = []
        seen_completions: set[tuple[int, str]] = set()
        for item in completions:
            if not isinstance(item, dict):
                raise ValueError("Некорректная запись выполнения в JSON.")
            try:
                completion_id = int(item["id"])
                task_id = int(item["task_id"])
                completion_date = str(item["date"])
                completed_value = int(item["completed"])
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError("Некорректные поля выполнения в JSON.") from error
            key = (task_id, completion_date)
            if completion_id <= 0 or task_id not in task_ids or not _valid_iso_date(completion_date):
                raise ValueError("В JSON найдена ссылка на несуществующую задачу или некорректная дата.")
            if completed_value not in (0, 1) or key in seen_completions:
                raise ValueError("В JSON найдена некорректная или повторяющаяся запись выполнения.")
            seen_completions.add(key)
            clean_completions.append((completion_id, task_id, completion_date, completed_value))

        with self.connection:
            self.connection.execute("DELETE FROM completions")
            self.connection.execute("DELETE FROM tasks")
            self.connection.executemany(
                """INSERT INTO tasks (id, title, description, task_type, created_at, target_date)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                clean_tasks,
            )
            self.connection.executemany(
                """INSERT INTO completions (id, task_id, date, completed)
                   VALUES (?, ?, ?, ?)""",
                clean_completions,
            )
            # Keep future auto-generated IDs above imported IDs.
            max_task_id = max(task_ids, default=0)
            self.connection.execute(
                "DELETE FROM sqlite_sequence WHERE name IN ('tasks', 'completions')"
            )
            if max_task_id:
                self.connection.execute(
                    "INSERT INTO sqlite_sequence (name, seq) VALUES ('tasks', ?)",
                    (max_task_id,),
                )
            max_completion_id = max((row[0] for row in clean_completions), default=0)
            if max_completion_id:
                self.connection.execute(
                    "INSERT INTO sqlite_sequence (name, seq) VALUES ('completions', ?)",
                    (max_completion_id,),
                )
        return len(clean_tasks)

    def close(self) -> None:
        self.connection.close()
