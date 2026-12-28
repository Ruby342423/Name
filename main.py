"""DailyTodo — touch-friendly task planner built with Kivy.

Run on desktop:     python main.py
Build for Android:  use the included buildozer.spec on Linux.
"""

from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta
from functools import partial

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.checkbox import CheckBox
from kivy.uix.filechooser import FileChooserListView
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.progressbar import ProgressBar
from kivy.uix.scrollview import ScrollView
from kivy.uix.spinner import Spinner
from kivy.uix.textinput import TextInput
from kivy.uix.widget import Widget
from kivy.utils import platform

from storage import TodoStorage


# Palette is intentionally subdued to keep the task list readable.
BG = (0.055, 0.071, 0.105, 1)
PANEL = (0.095, 0.12, 0.17, 1)
PANEL_ALT = (0.12, 0.15, 0.21, 1)
TEXT = (0.93, 0.95, 0.98, 1)
MUTED = (0.58, 0.63, 0.71, 1)
ACCENT = (0.45, 0.53, 1.0, 1)
GREEN = (0.29, 0.78, 0.58, 1)
RED = (0.91, 0.38, 0.43, 1)
BORDER = (0.20, 0.24, 0.31, 1)

DATE_FORMAT = "%d.%m.%Y"
WEEKDAYS_RU = (
    "понедельник", "вторник", "среда", "четверг",
    "пятница", "суббота", "воскресенье",
)


def date_for_ui(iso_date: str) -> str:
    parsed = date.fromisoformat(iso_date)
    return f"{WEEKDAYS_RU[parsed.weekday()].capitalize()}, {parsed.strftime(DATE_FORMAT)}"


def parse_ui_date(value: str) -> str:
    return datetime.strptime(value.strip(), DATE_FORMAT).date().isoformat()


def rounded_panel(color=PANEL, radius=dp(16), **kwargs):
    return RoundedPanel(color=color, radius=radius, **kwargs)


def make_button(
    text: str,
    callback=None,
    *,
    background=ACCENT,
    foreground=TEXT,
    height=44,
    width=None,
    font_size=14,
    radius=dp(12),
):
    button = Button(
        text=text,
        size_hint_y=None,
        height=dp(height),
        size_hint_x=None if width is not None else 1,
        width=dp(width) if width is not None else 0,
        background_normal="",
        background_down="",
        background_color=background,
        color=foreground,
        font_size=sp(font_size),
        bold=True,
        halign="center",
        valign="middle",
    )
    # Kivy's flat button rectangle is retained for consistent touch feedback.
    if callback:
        button.bind(on_release=callback)
    return button


def make_label(text="", *, size=14, color=TEXT, bold=False, halign="left", valign="middle"):
    return Label(
        text=text,
        color=color,
        font_size=sp(size),
        bold=bold,
        halign=halign,
        valign=valign,
        shorten=True,
        shorten_from="right",
    )


class RoundedPanel(BoxLayout):
    def __init__(self, color=PANEL, radius=dp(16), **kwargs):
        super().__init__(**kwargs)
        self._panel_color = color
        self._radius = radius
        with self.canvas.before:
            Color(*self._panel_color)
            self._rounded = RoundedRectangle(pos=self.pos, size=self.size, radius=[self._radius])
        self.bind(pos=self._sync_canvas, size=self._sync_canvas)

    def _sync_canvas(self, *_):
        self._rounded.pos = self.pos
        self._rounded.size = self.size


class ProgressTrack(Widget):
    def __init__(self, value=0, **kwargs):
        super().__init__(**kwargs)
        self.value = max(0.0, min(100.0, float(value)))
        with self.canvas:
            Color(*PANEL_ALT)
            self._track = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(5)])
            Color(*GREEN)
            self._fill = RoundedRectangle(pos=self.pos, size=(0, self.height), radius=[dp(5)])
        self.bind(pos=self._redraw, size=self._redraw)

    def set_value(self, value):
        self.value = max(0.0, min(100.0, float(value)))
        self._redraw()

    def _redraw(self, *_):
        self._track.pos = self.pos
        self._track.size = self.size
        self._fill.pos = self.pos
        self._fill.size = (self.width * self.value / 100.0, self.height)


class TaskRow(RoundedPanel):
    def __init__(self, app, task, day_iso, **kwargs):
        has_description = bool(task.get("description", "").strip())
        super().__init__(
            color=PANEL,
            orientation="horizontal",
            spacing=dp(8),
            padding=(dp(8), dp(6)),
            size_hint_y=None,
            height=dp(78 if has_description else 64),
            **kwargs,
        )
        self.app = app
        self.task = task
        self.day_iso = day_iso

        checkbox = CheckBox(
            active=bool(task["completed"]),
            size_hint=(None, None),
            size=(dp(34), dp(42)),
            color=GREEN,
        )
        checkbox.bind(active=partial(self._on_checked, task["id"]))
        self.add_widget(checkbox)

        info = BoxLayout(orientation="vertical", spacing=dp(1), size_hint_x=1)
        title_color = MUTED if task["completed"] else TEXT
        title = make_label(task["title"], size=14, color=title_color, bold=True)
        title.bind(size=lambda widget, size: setattr(widget, "text_size", (size[0], None)))
        info.add_widget(title)
        if has_description:
            description = make_label(task["description"], size=11, color=MUTED)
            description.bind(size=lambda widget, size: setattr(widget, "text_size", (size[0], None)))
            info.add_widget(description)
        else:
            info.add_widget(Widget())
        self.add_widget(info)

        edit_button = make_button(
            "Изм.",
            lambda *_: app.open_task_popup(task),
            background=PANEL_ALT,
            foreground=TEXT,
            height=36,
            width=48,
            font_size=11,
        )
        delete_button = make_button(
            "×",
            lambda *_: app.confirm_delete(task),
            background=(0.30, 0.14, 0.18, 1),
            foreground=RED,
            height=36,
            width=38,
            font_size=20,
        )
        self.add_widget(edit_button)
        self.add_widget(delete_button)

    def _on_checked(self, task_id, checkbox, value):
        self.app.set_task_completed(task_id, self.day_iso, value)


class DailyTodoApp(App):
    title = "DailyTodo"

    def build(self):
        # 360×806 dp corresponds approximately to 720×1612 physical pixels
        # on a display with a 2× density scale. Android uses its full screen.
        if platform not in ("android", "ios"):
            Window.size = (360, 806)
            Window.minimum_width = 320
            Window.minimum_height = 600
        Window.clearcolor = BG

        self.storage = None
        self.selected_day = date.today().isoformat()
        self.backup_path = ""
        self.status_label = None
        self._settings_path_input = None
        self._settings_popup = None
        self._load_user_settings()

        os.makedirs(self.user_data_dir, exist_ok=True)
        self.storage = TodoStorage(os.path.join(self.user_data_dir, "dailytodo.sqlite3"))
        if not self.backup_path:
            self.backup_path = os.path.join(self.user_data_dir, "DailyTodo_backup.json")

        root = BoxLayout(orientation="vertical", padding=(dp(14), dp(12)), spacing=dp(10))
        with root.canvas.before:
            Color(*BG)
            self._background_rect = Rectangle(pos=root.pos, size=root.size)
        root.bind(pos=self._sync_background, size=self._sync_background)

        # Header
        header = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(54), spacing=dp(8))
        brand = BoxLayout(orientation="vertical", spacing=0)
        brand.add_widget(make_label("DailyTodo", size=23, bold=True))
        brand.add_widget(make_label("ТВОЙ ПЛАН НА ДЕНЬ", size=9, color=MUTED, bold=True))
        header.add_widget(brand)
        header.add_widget(Widget())
        header.add_widget(make_button("Сейв", self._quick_save, background=PANEL_ALT, width=58, height=38, font_size=12))
        header.add_widget(make_button("⚙", self.open_settings, background=PANEL_ALT, width=42, height=38, font_size=19))
        root.add_widget(header)

        # Date selector
        date_card = rounded_panel(orientation="vertical", size_hint_y=None, height=dp(82), padding=(dp(10), dp(8)), spacing=dp(6))
        date_row = BoxLayout(orientation="horizontal", spacing=dp(8))
        date_row.add_widget(make_button("‹", self.change_day(-1), background=PANEL_ALT, width=42, height=42, font_size=22))
        self.date_button = make_button(date_for_ui(self.selected_day), self.open_date_popup, background=PANEL_ALT, height=42, font_size=12)
        date_row.add_widget(self.date_button)
        date_row.add_widget(make_button("›", self.change_day(1), background=PANEL_ALT, width=42, height=42, font_size=22))
        date_row.add_widget(make_button("Сегодня", self.go_today, background=(0.16, 0.20, 0.29, 1), width=72, height=42, font_size=10))
        date_card.add_widget(date_row)
        root.add_widget(date_card)

        # Statistics
        stats_card = rounded_panel(orientation="vertical", size_hint_y=None, height=dp(116), padding=(dp(12), dp(9)), spacing=dp(7))
        stats_row = BoxLayout(orientation="horizontal", spacing=dp(4))
        self.total_value = self._stat_cell(stats_row, "ВСЕГО", "0")
        self.done_value = self._stat_cell(stats_row, "ГОТОВО", "0", GREEN)
        self.left_value = self._stat_cell(stats_row, "ОСТАЛОСЬ", "0")
        self.percent_value = self._stat_cell(stats_row, "ПРОГРЕСС", "0%", ACCENT)
        stats_card.add_widget(stats_row)
        self.progress_track = ProgressTrack(value=0, size_hint_y=None, height=dp(7))
        stats_card.add_widget(self.progress_track)
        root.add_widget(stats_card)

        # Scrollable task sections
        self.task_content = GridLayout(cols=1, spacing=dp(10), size_hint_y=None, padding=(0, dp(2), 0, dp(8)))
        self.task_content.bind(minimum_height=self.task_content.setter("height"))
        scroll = ScrollView(do_scroll_x=False, bar_width=dp(3), scroll_type=["bars", "content"])
        scroll.add_widget(self.task_content)
        root.add_widget(scroll)

        root.add_widget(make_button("＋  Новая задача", self.open_task_popup, background=ACCENT, height=54, font_size=16))
        self.status_label = make_label("SQLite: автосохранение включено  •  JSON: каждые 5 минут", size=9, color=MUTED, halign="center")
        self.status_label.size_hint_y = None
        self.status_label.height = dp(18)
        root.add_widget(self.status_label)

        self.refresh_view()
        Clock.schedule_interval(self._auto_save, 300)
        return root

    def _sync_background(self, widget, *_):
        self._background_rect.pos = widget.pos
        self._background_rect.size = widget.size

    def _stat_cell(self, parent, caption, value, value_color=TEXT):
        cell = BoxLayout(orientation="vertical", spacing=dp(1))
        cell.add_widget(make_label(caption, size=8, color=MUTED, bold=True))
        value_label = make_label(value, size=21, color=value_color, bold=True)
        cell.add_widget(value_label)
        parent.add_widget(cell)
        return value_label

    def _load_user_settings(self):
        settings_path = os.path.join(self.user_data_dir, "settings.json")
        try:
            with open(settings_path, "r", encoding="utf-8") as file:
                settings = json.load(file)
            self.backup_path = str(settings.get("backup_path", "")).strip()
        except (OSError, ValueError, TypeError):
            self.backup_path = ""

    def _persist_user_settings(self):
        os.makedirs(self.user_data_dir, exist_ok=True)
        settings_path = os.path.join(self.user_data_dir, "settings.json")
        temp_path = settings_path + ".tmp"
        with open(temp_path, "w", encoding="utf-8") as file:
            json.dump({"backup_path": self.backup_path}, file, ensure_ascii=False, indent=2)
        os.replace(temp_path, settings_path)

    def _set_status(self, message):
        if self.status_label:
            self.status_label.text = message

    def refresh_view(self):
        if not self.storage or not hasattr(self, "task_content"):
            return
        self.date_button.text = date_for_ui(self.selected_day)
        tasks = self.storage.get_tasks(self.selected_day)
        daily_tasks = [task for task in tasks if task["task_type"] == "daily"]
        one_time_tasks = [task for task in tasks if task["task_type"] == "one_time"]
        stats = self.storage.get_stats(self.selected_day)
        self.total_value.text = str(stats["total"])
        self.done_value.text = str(stats["completed"])
        self.left_value.text = str(stats["remaining"])
        self.percent_value.text = f"{stats['progress']:g}%"
        self.progress_track.set_value(stats["progress"])

        self.task_content.clear_widgets()
        self._add_section("ЕЖЕДНЕВНЫЕ ЗАДАЧИ", daily_tasks, "Каждый день")
        self._add_section("РАЗОВЫЕ ЗАДАЧИ", one_time_tasks, "Только на выбранную дату")

    def _add_section(self, title, tasks, subtitle):
        header = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(34), spacing=dp(5))
        labels = BoxLayout(orientation="vertical", spacing=0)
        labels.add_widget(make_label(title, size=11, color=TEXT, bold=True))
        labels.add_widget(make_label(subtitle, size=9, color=MUTED))
        header.add_widget(labels)
        header.add_widget(make_label(str(len(tasks)), size=11, color=ACCENT, bold=True, halign="right"))
        self.task_content.add_widget(header)

        if not tasks:
            empty = rounded_panel(
                color=(0.075, 0.095, 0.135, 1),
                orientation="horizontal",
                size_hint_y=None,
                height=dp(50),
                padding=(dp(12), dp(8)),
            )
            empty.add_widget(make_label("Здесь пока пусто", size=12, color=MUTED))
            self.task_content.add_widget(empty)
            return
        for task in tasks:
            self.task_content.add_widget(TaskRow(self, task, self.selected_day))

    def change_day(self, delta):
        def callback(*_):
            current = date.fromisoformat(self.selected_day)
            self.selected_day = (current + timedelta(days=delta)).isoformat()
            self.refresh_view()
        return callback

    def go_today(self, *_):
        self.selected_day = date.today().isoformat()
        self.refresh_view()

    def open_date_popup(self, *_):
        content = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(12))
        content.add_widget(make_label("Введите дату в формате ДД.ММ.ГГГГ", size=13))
        date_input = TextInput(
            text=date.fromisoformat(self.selected_day).strftime(DATE_FORMAT),
            multiline=False,
            size_hint_y=None,
            height=dp(48),
            font_size=sp(17),
            foreground_color=TEXT,
            background_color=PANEL_ALT,
            cursor_color=ACCENT,
            padding=(dp(12), dp(12)),
        )
        content.add_widget(date_input)
        buttons = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        popup = Popup(title="Выбор даты", content=content, size_hint=(0.88, 0.32), auto_dismiss=False)
        buttons.add_widget(make_button("Отмена", lambda *_: popup.dismiss(), background=PANEL_ALT))

        def apply_date(*_):
            try:
                self.selected_day = parse_ui_date(date_input.text)
            except ValueError:
                self._set_status("Проверьте дату. Формат: ДД.ММ.ГГГГ")
                return
            popup.dismiss()
            self.refresh_view()
        buttons.add_widget(make_button("Открыть", apply_date))
        content.add_widget(buttons)
        popup.open()

    def open_task_popup(self, task=None, *_):
        is_edit = task is not None
        content = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(8))
        content.add_widget(make_label("Название", size=12, color=MUTED, bold=True))
        title_input = TextInput(
            text=task["title"] if is_edit else "",
            hint_text="Например, изучить Python",
            multiline=False,
            size_hint_y=None,
            height=dp(46),
            font_size=sp(15),
            foreground_color=TEXT,
            hint_text_color=MUTED,
            background_color=PANEL_ALT,
            cursor_color=ACCENT,
            padding=(dp(12), dp(12)),
        )
        content.add_widget(title_input)

        content.add_widget(make_label("Тип задачи", size=12, color=MUTED, bold=True))
        type_spinner = Spinner(
            text="Ежедневная" if not is_edit or task["task_type"] == "daily" else "Разовая",
            values=("Ежедневная", "Разовая"),
            size_hint_y=None,
            height=dp(44),
            background_normal="",
            background_color=PANEL_ALT,
            color=TEXT,
            font_size=sp(14),
        )
        content.add_widget(type_spinner)

        date_wrap = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(3))
        date_wrap.add_widget(make_label("Дата разовой задачи", size=12, color=MUTED, bold=True))
        initial_target_date = task.get("target_date") if is_edit and task.get("target_date") else self.selected_day
        date_input = TextInput(
            text=date.fromisoformat(initial_target_date).strftime(DATE_FORMAT),
            hint_text="ДД.ММ.ГГГГ",
            multiline=False,
            size_hint_y=None,
            height=dp(42),
            font_size=sp(14),
            foreground_color=TEXT,
            hint_text_color=MUTED,
            background_color=PANEL_ALT,
            cursor_color=ACCENT,
            padding=(dp(12), dp(10)),
        )
        date_wrap.add_widget(date_input)
        content.add_widget(date_wrap)

        def update_date_visibility(*_):
            visible = type_spinner.text == "Разовая"
            date_wrap.height = dp(68) if visible else 0
            date_wrap.opacity = 1 if visible else 0
        type_spinner.bind(text=update_date_visibility)
        update_date_visibility()

        content.add_widget(make_label("Описание (необязательно)", size=12, color=MUTED, bold=True))
        description_input = TextInput(
            text=task.get("description", "") if is_edit else "",
            hint_text="Добавьте детали задачи...",
            multiline=True,
            size_hint_y=1,
            font_size=sp(13),
            foreground_color=TEXT,
            hint_text_color=MUTED,
            background_color=PANEL_ALT,
            cursor_color=ACCENT,
            padding=(dp(12), dp(10)),
        )
        content.add_widget(description_input)

        buttons = BoxLayout(size_hint_y=None, height=dp(48), spacing=dp(8))
        popup = Popup(
            title="Редактировать задачу" if is_edit else "Новая задача",
            content=content,
            size_hint=(0.92, 0.82),
            auto_dismiss=False,
        )
        buttons.add_widget(make_button("Отмена", lambda *_: popup.dismiss(), background=PANEL_ALT))

        def save_task(*_):
            task_type = "daily" if type_spinner.text == "Ежедневная" else "one_time"
            target_date = None
            if task_type == "one_time":
                try:
                    target_date = parse_ui_date(date_input.text)
                except ValueError:
                    self._set_status("Некорректная дата разовой задачи.")
                    return
            try:
                if is_edit:
                    self.storage.update_task(
                        task["id"], title_input.text, description_input.text, task_type, target_date
                    )
                else:
                    self.storage.add_task(title_input.text, description_input.text, task_type, target_date)
            except (ValueError, LookupError) as error:
                self._set_status(str(error))
                return
            popup.dismiss()
            self.refresh_view()
            self._set_status("Задача сохранена в SQLite")
        buttons.add_widget(make_button("Сохранить", save_task, background=GREEN, foreground=(0.04, 0.12, 0.09, 1)))
        content.add_widget(buttons)
        popup.open()
        title_input.focus = True

    def set_task_completed(self, task_id, day_iso, completed):
        try:
            self.storage.set_completed(task_id, day_iso, completed)
            self.refresh_view()
        except Exception as error:
            self._set_status(f"Не удалось обновить задачу: {error}")

    def confirm_delete(self, task, *_):
        content = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(12))
        content.add_widget(make_label(f"Удалить задачу «{task['title']}»?", size=14))
        buttons = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        popup = Popup(title="Удаление задачи", content=content, size_hint=(0.88, 0.28), auto_dismiss=False)
        buttons.add_widget(make_button("Отмена", lambda *_: popup.dismiss(), background=PANEL_ALT))

        def delete(*_):
            self.storage.delete_task(task["id"])
            popup.dismiss()
            self.refresh_view()
            self._set_status("Задача удалена")
        buttons.add_widget(make_button("Удалить", delete, background=RED))
        content.add_widget(buttons)
        popup.open()

    def _quick_save(self, *_):
        self._save_backup(show_error=True)

    def _auto_save(self, _dt):
        self._save_backup(show_error=False, automatic=True)

    def _save_backup(self, show_error=True, automatic=False):
        try:
            path = self._normalise_backup_path(self.backup_path)
            self.backup_path = path
            self._persist_user_settings()
            self.storage.export_json(path)
            timestamp = datetime.now().strftime("%H:%M")
            prefix = "Автосейв" if automatic else "JSON-сейв сохранён"
            self._set_status(f"{prefix}: {timestamp}")
            return True
        except Exception as error:
            if show_error:
                self._set_status(f"Ошибка сохранения JSON: {error}")
            elif automatic:
                self._set_status("Автосейв JSON не выполнен — проверьте путь в настройках")
            return False

    @staticmethod
    def _normalise_backup_path(raw_path):
        raw_path = str(raw_path).strip()
        if not raw_path:
            raise ValueError("Укажите путь к JSON-файлу.")
        path = os.path.abspath(os.path.expanduser(raw_path))
        if path == os.path.abspath(os.sep):
            raise ValueError("Укажите файл внутри папки, а не корень диска.")
        if os.path.isdir(path) or str(raw_path).strip().endswith((os.sep, "/")):
            path = os.path.join(path, "DailyTodo_backup.json")
        elif not path.lower().endswith(".json"):
            path += ".json"
        return path

    def open_settings(self, *_):
        content = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(10))
        content.add_widget(make_label("Путь к JSON-файлу резервной копии", size=12, color=MUTED, bold=True))
        path_input = TextInput(
            text=self.backup_path,
            hint_text="/путь/к/DailyTodo_backup.json",
            multiline=False,
            size_hint_y=None,
            height=dp(48),
            font_size=sp(12),
            foreground_color=TEXT,
            hint_text_color=MUTED,
            background_color=PANEL_ALT,
            cursor_color=ACCENT,
            padding=(dp(10), dp(12)),
        )
        content.add_widget(path_input)
        self._settings_path_input = path_input
        content.add_widget(make_label("SQLite сохраняет изменения сразу. JSON — резервная копия.", size=10, color=MUTED))

        browse_row = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(8))
        browse_row.add_widget(make_button("Выбрать папку…", lambda *_: self._choose_backup_folder(path_input), background=PANEL_ALT, font_size=12))
        browse_row.add_widget(make_button("Выбрать JSON…", lambda *_: self._choose_backup_file(path_input), background=PANEL_ALT, font_size=12))
        content.add_widget(browse_row)

        action_row = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        action_row.add_widget(make_button("Сохранить сейчас", lambda *_: self._save_from_settings(path_input), background=GREEN, foreground=(0.04, 0.12, 0.09, 1), font_size=11))
        action_row.add_widget(make_button("Загрузить сейв", lambda *_: self._confirm_load_from_settings(path_input), background=(0.30, 0.20, 0.39, 1), font_size=11))
        content.add_widget(action_row)

        footer = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(8))
        popup = Popup(title="Настройки и резервные копии", content=content, size_hint=(0.94, 0.53), auto_dismiss=False)
        self._settings_popup = popup
        footer.add_widget(make_button("Закрыть", lambda *_: popup.dismiss(), background=PANEL_ALT))

        def apply_path(*_):
            try:
                self.backup_path = self._normalise_backup_path(path_input.text)
                self._persist_user_settings()
                path_input.text = self.backup_path
                self._set_status("Путь JSON-сейва сохранён")
            except Exception as error:
                self._set_status(f"Некорректный путь: {error}")
        footer.add_widget(make_button("Применить путь", apply_path, font_size=12))
        content.add_widget(footer)
        popup.open()

    def _choose_backup_folder(self, path_input):
        start = os.path.dirname(self.backup_path) if self.backup_path else self.user_data_dir
        if not os.path.isdir(start):
            start = self.user_data_dir
        chooser = FileChooserListView(path=start, dirselect=True, multiselect=False)
        holder = BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(8))
        holder.add_widget(chooser)
        buttons = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        popup = Popup(title="Папка для резервной копии", content=holder, size_hint=(0.96, 0.82), auto_dismiss=False)
        buttons.add_widget(make_button("Отмена", lambda *_: popup.dismiss(), background=PANEL_ALT))

        def select_folder(*_):
            folder = chooser.path
            path_input.text = os.path.join(folder, "DailyTodo_backup.json")
            popup.dismiss()
        buttons.add_widget(make_button("Выбрать папку", select_folder))
        holder.add_widget(buttons)
        popup.open()

    def _choose_backup_file(self, path_input):
        start = os.path.dirname(self.backup_path) if self.backup_path else self.user_data_dir
        if not os.path.isdir(start):
            start = self.user_data_dir
        chooser = FileChooserListView(path=start, filters=["*.json"], dirselect=False, multiselect=False)
        holder = BoxLayout(orientation="vertical", padding=dp(8), spacing=dp(8))
        holder.add_widget(chooser)
        buttons = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        popup = Popup(title="Выберите JSON-файл", content=holder, size_hint=(0.96, 0.82), auto_dismiss=False)
        buttons.add_widget(make_button("Отмена", lambda *_: popup.dismiss(), background=PANEL_ALT))

        def select_file(*_):
            if not chooser.selection:
                self._set_status("Сначала выберите JSON-файл")
                return
            path_input.text = chooser.selection[0]
            popup.dismiss()
        buttons.add_widget(make_button("Выбрать файл", select_file))
        holder.add_widget(buttons)
        popup.open()

    def _save_from_settings(self, path_input):
        try:
            self.backup_path = self._normalise_backup_path(path_input.text)
            path_input.text = self.backup_path
            self._persist_user_settings()
            self._save_backup(show_error=True)
        except Exception as error:
            self._set_status(f"Ошибка сохранения: {error}")

    def _confirm_load_from_settings(self, path_input):
        try:
            path = self._normalise_backup_path(path_input.text)
        except Exception as error:
            self._set_status(f"Укажите файл сейва: {error}")
            return
        content = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(12))
        content.add_widget(make_label("Текущие задачи будут заменены данными из JSON-сейва. Продолжить?", size=13))
        buttons = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        confirm = Popup(title="Загрузить резервную копию?", content=content, size_hint=(0.9, 0.32), auto_dismiss=False)
        buttons.add_widget(make_button("Отмена", lambda *_: confirm.dismiss(), background=PANEL_ALT))

        def load(*_):
            try:
                count = self.storage.import_json(path)
                self.backup_path = path
                self._persist_user_settings()
                path_input.text = path
                self.refresh_view()
                self._set_status(f"Загружено задач: {count}")
            except Exception as error:
                self._set_status(f"Ошибка загрузки JSON: {error}")
            confirm.dismiss()
        buttons.add_widget(make_button("Загрузить", load, background=RED))
        content.add_widget(buttons)
        confirm.open()

    def on_pause(self):
        self._save_backup(show_error=False)
        return True

    def on_stop(self):
        # SQLite already contains every change; this also refreshes the JSON backup.
        if self.storage:
            self._save_backup(show_error=False)
            self.storage.close()
            self.storage = None


if __name__ == "__main__":
    DailyTodoApp().run()
