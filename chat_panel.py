"""Guided, privacy-conscious activity panel for the Knight Kitten desktop pet."""

from __future__ import annotations

import json
import random
import textwrap
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
    QStackedWidget,
    QMessageBox,
)

from ai_client import AIClientError, REQUEST_TIMEOUT_SECONDS, ask_cat
from ai_settings import load_settings, save_settings
from i18n import tr
from prompts import build_system_prompt


SAFE_FAILURES = {
    "configuration": "AI 配置不完整，请打开首页的 AI 接口设置。",
    "authentication": "API Key 鉴权失败，请检查 Key 是否有效及对应的服务商。",
    "permission": "服务商拒绝了请求，请检查账号权限和模型访问权限。",
    "rate_limit": "服务商返回频率或额度限制，请稍后重试。",
    "timeout": "AI 请求超时，请检查网络连接后重试。",
    "connection": "无法连接 AI 服务，请检查网络、代理或防火墙设置。",
    "endpoint": "未找到模型或接口，请检查服务商地址和模型设置。",
    "service": "AI 服务返回错误，请稍后重试或检查服务状态。",
    "provider": "AI 客户端请求失败，请检查服务商配置。",
    "empty_response": "AI 没有返回有效内容，请再试一次。",
    "response": "AI 回复暂时无法读取，请稍后重试。",
    "unknown": "AI 请求未能完成；详细错误已隐藏。",
}
FOOD_PREFERENCES_PATH = Path.home() / ".knight_kitten_food_preferences.json"
TASK_PROGRESS_PATH = Path.home() / ".knight_kitten_task_progress.json"
FOOD_CATEGORIES = ("甜品", "炒菜", "火锅", "面食", "轻食", "随机推荐")
FOOD_BUDGETS = ("20元以内", "20～50元", "50～100元", "不限")
FOOD_TASTES = ("清淡", "酸甜", "香辣", "浓郁")
FOOD_NEEDS = ("想吃饱", "想吃好吃的", "想吃健康的")
SENSES = ("视觉", "听觉", "触觉", "嗅觉", "味觉")

FEATURES = {
    "food": ("今天吃什么", "🍲", "按口味和预算挑一道今天想吃的。"),
    "mood": ("现在的心情", "💭", "选一种感受，猫猫会先听你说。"),
    "tasks": ("打败拖延症", "⚔️", "把不想开始的事拆成轻轻的小步骤。"),
    "senses": ("找回五感", "🌿", "选一种感官，做个几分钟的小活动。"),
}


class ChatInput(QPlainTextEdit):
    sendRequested = Signal()

    def keyPressEvent(self, event) -> None:
        if (
            event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
            and event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.sendRequested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class ChatWorker(QThread):
    """Make one blocking network request away from the GUI thread."""

    succeeded = Signal(str)
    failed = Signal(str)

    def __init__(self, messages: list[dict[str, str]], parent=None):
        super().__init__(parent)
        self._messages = messages

    def run(self) -> None:
        try:
            reply = ask_cat(self._messages)
            if not isinstance(reply, str) or not reply.strip():
                self.failed.emit(SAFE_FAILURES["empty_response"])
                return
            self.succeeded.emit(reply.strip())
        except AIClientError as exc:
            code = getattr(exc, "safe_code", "unknown")
            self.failed.emit(SAFE_FAILURES.get(code, SAFE_FAILURES["unknown"]))
        except Exception:
            # Do not expose SDK exceptions, headers, environment values, or
            # message contents in the UI, logs, or traceback output.
            self.failed.emit(SAFE_FAILURES["unknown"])


class AIChatPanel(QWidget):
    """A separate guided activity window; closing it leaves the pet running."""

    def __init__(self, language="zh"):
        super().__init__(None, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.language = language
        self.setWindowTitle(tr(language, "骑士小猫陪伴面板"))
        self.setMinimumSize(440, 510)
        self.resize(500, 610)
        self.setFont(QFont("Microsoft YaHei UI", 10))
        self.setStyleSheet("""
            QWidget {
                color: #49343c;
                background: #fff8ed;
            }
            QTextBrowser, QPlainTextEdit {
                background: #fffdf8;
                border: 2px solid #80504a;
                border-radius: 7px;
                padding: 8px;
                selection-background-color: #f1cda8;
            }
            QPushButton {
                color: #49343c;
                background: #f8e8d0;
                border: 2px solid #60444b;
                border-radius: 7px;
                padding: 7px 11px;
                font-weight: bold;
            }
            QPushButton:hover { background: #ffe7b8; }
            QPushButton:pressed { background: #e8c5bd; }
            QPushButton:disabled { color: #8d7b78; background: #eee5dc; }
            QComboBox {
                background: #fffdf8;
                border: 2px solid #80504a;
                border-radius: 6px;
                padding: 5px;
            }
        """)

        self.active_feature: str | None = None
        self.history: list[dict[str, str]] = []
        self.worker: ChatWorker | None = None
        self._pending_turn: list[dict[str, str]] | None = None
        self._feature_pages: dict[str, QWidget] = {}
        self._feature_form_controls: dict[str, dict[str, object]] = {}
        self._choice_groups: dict[str, QButtonGroup] = {}
        self._food_seen_recommendations: list[str] = []
        self._food_disliked_recommendations: list[str] = []
        self._food_current_recommendation = ""
        self._food_category_picker_open = False
        self._task_state: dict[str, object] = {}
        self._sense_state: dict[str, object] = {}
        self._sense_seen: list[str] = []
        self._pending_operation = ""
        self._sense_remaining = 0
        self._quick_action_widgets: list[QWidget] = []
        self._sense_timer = QTimer(self)
        self._sense_timer.setInterval(1000)
        self._sense_timer.timeout.connect(self._tick_sense_timer)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(8)
        self.stack = QStackedWidget(self)
        root.addWidget(self.stack, 1)
        self._build_home()
        self._build_conversation()

    def _t(self, source: str) -> str:
        return tr(self.language, source)

    def _set_status(self, source: str) -> None:
        self.status.setText(self._t(source))

    def _build_home(self) -> None:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 10, 8, 8)
        layout.setSpacing(12)

        title = QLabel(self._t("今天想和猫猫做点什么？"))
        title.setStyleSheet("font-size: 19px; font-weight: bold; color: #70454c;")
        subtitle = QLabel(self._t("先选一个方向，猫猫会陪你一步一步来。"))
        subtitle.setStyleSheet("color: #80504a;")
        layout.addWidget(title)
        layout.addWidget(subtitle)

        grid = QGridLayout()
        grid.setSpacing(10)
        for index, (feature, (name, icon, description)) in enumerate(FEATURES.items()):
            translated_description = self._t(description)
            if self.language == "en":
                translated_description = textwrap.fill(translated_description, width=27)
            elif self.language == "ja":
                translated_description = "\n".join(
                    translated_description[i:i + 15]
                    for i in range(0, len(translated_description), 15)
                )
            button = QPushButton(f"{icon}  {self._t(name)}\n{translated_description}", page)
            button.setMinimumHeight(100)
            button.setStyleSheet("""
                QPushButton {
                    text-align: left;
                    white-space: normal;
                    padding: 12px;
                    font-size: 12px;
                }
            """)
            button.clicked.connect(lambda checked=False, key=feature: self._open_feature(key))
            grid.addWidget(button, index // 2, index % 2)
        layout.addLayout(grid)
        layout.addStretch(1)

        settings_button = QPushButton(self._t("AI 接口设置"), page)
        settings_button.clicked.connect(self._open_ai_settings)
        layout.addWidget(settings_button)

        tip = QLabel(self._t("不用想好怎么开口，点一个最接近你现在需要的就好。"))
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #80504a; padding: 4px;")
        layout.addWidget(tip)
        self.home_page = page
        self.stack.addWidget(page)

    def _open_ai_settings(self) -> None:
        saved = load_settings()
        dialog = QDialog(self)
        dialog.setWindowTitle(self._t("AI 接口设置"))
        dialog.setMinimumWidth(420)
        layout = QVBoxLayout(dialog)
        intro = QLabel(self._t("使用兼容 OpenAI Chat Completions 的接口。密钥会加密保存在当前 Windows 用户下。"))
        intro.setWordWrap(True)
        layout.addWidget(intro)

        form = QFormLayout()
        endpoint = QLineEdit(saved["base_url"], dialog)
        model = QLineEdit(saved["model"], dialog)
        api_key = QLineEdit(dialog)
        api_key.setEchoMode(QLineEdit.EchoMode.Password)
        def refresh_key_hint():
            reusable = saved["api_key"] and endpoint.text().strip() == saved["base_url"]
            api_key.setPlaceholderText(self._t("留空保留原密钥" if reusable else "请输入此接口的密钥"))

        endpoint.textChanged.connect(refresh_key_hint)
        refresh_key_hint()
        form.addRow(self._t("兼容接口地址"), endpoint)
        form.addRow(self._t("模型名称"), model)
        form.addRow("API Key", api_key)
        layout.addLayout(form)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        cancel = QPushButton(self._t("取消"), dialog)
        save = QPushButton(self._t("保存"), dialog)
        cancel.clicked.connect(dialog.reject)
        save.clicked.connect(dialog.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)

        while dialog.exec() == QDialog.DialogCode.Accepted:
            url = endpoint.text().strip()
            model_name = model.text().strip()
            if not url.startswith(("https://", "http://")) or not model_name:
                QMessageBox.warning(self, self._t("设置不完整"), self._t("请填写有效的 HTTP/HTTPS 接口地址和模型名称。"))
                continue
            if not api_key.text().strip() and (not saved["api_key"] or url != saved["base_url"]):
                QMessageBox.warning(self, self._t("设置不完整"), self._t("请输入此接口的密钥"))
                continue
            try:
                save_settings(url, model_name, api_key.text(), self.language)
            except Exception:
                QMessageBox.warning(self, self._t("保存失败"), self._t("无法安全保存设置，请检查 Windows 用户目录权限后重试。"))
                continue
            QMessageBox.information(self, self._t("已保存"), self._t("AI 设置已保存在这台电脑的当前 Windows 用户下。"))
            break
        api_key.clear()
        dialog.deleteLater()

    def _build_conversation(self) -> None:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(8)

        header = QHBoxLayout()
        self.back_button = QPushButton(self._t("‹ 返回选择"), page)
        self.back_button.clicked.connect(self._back_home)
        self.conversation_title = QLabel(self._t("和骑士小猫聊聊"))
        self.conversation_title.setStyleSheet("font-size: 16px; font-weight: bold; color: #70454c;")
        header.addWidget(self.back_button)
        header.addWidget(self.conversation_title, 1)
        layout.addLayout(header)

        self.transcript = QTextBrowser(page)
        self.transcript.setReadOnly(True)
        self.transcript.setOpenLinks(False)
        self.transcript.setOpenExternalLinks(False)
        layout.addWidget(self.transcript, 1)

        self.quick_actions = QWidget(page)
        self.quick_layout = QGridLayout(self.quick_actions)
        self.quick_layout.setContentsMargins(0, 0, 0, 0)
        self.quick_layout.setSpacing(6)
        layout.addWidget(self.quick_actions)

        self.status = QLabel(self._t("对话只保存在当前运行期间。"), page)
        self.status.setStyleSheet("color: #80504a; padding: 2px 3px;")
        layout.addWidget(self.status)

        self.input = ChatInput(page)
        self.input.setPlaceholderText(self._t("可以补充一点情况，也可以点上面的快捷选项。"))
        self.input.setFixedHeight(74)
        self.input.setTabChangesFocus(True)
        layout.addWidget(self.input)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.send_button = QPushButton(self._t("发送补充"), page)
        self.send_button.clicked.connect(self.send_message)
        self.input.sendRequested.connect(self.send_message)
        footer.addWidget(self.send_button)
        layout.addLayout(footer)

        self.conversation_page = page
        self.stack.addWidget(page)

    def _new_feature_page(self, feature: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget(self)
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea(page)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        content = QWidget(scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(10, 8, 10, 12)
        layout.setSpacing(9)

        header = QHBoxLayout()
        back = QPushButton(self._t("‹ 返回"), content)
        back.clicked.connect(self._back_home)
        name, icon, description = FEATURES[feature]
        title = QLabel(f"{icon}  {self._t(name)}")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #70454c;")
        header.addWidget(back)
        header.addWidget(title, 1)
        layout.addLayout(header)

        desc = QLabel(self._t(description))
        desc.setWordWrap(True)
        desc.setStyleSheet("color: #80504a; padding: 1px 2px;")
        layout.addWidget(desc)

        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        self.stack.addWidget(page)
        self._feature_pages[feature] = page
        return content, layout

    def _section_title(self, text: str, parent: QWidget) -> QLabel:
        label = QLabel(self._t(text), parent)
        label.setStyleSheet("font-weight: bold; color: #70454c; margin-top: 3px;")
        return label

    def _choice_grid(
        self, feature: str, choices: tuple[str, ...], parent: QWidget, columns: int = 3,
        default: str | None = None,
    ) -> QButtonGroup:
        container = QWidget(parent)
        grid = QGridLayout(container)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)
        group = QButtonGroup(container)
        group.setExclusive(True)
        for index, choice in enumerate(choices):
            button = QPushButton(self._t(choice), container)
            button.setProperty("source_value", choice)
            button.setCheckable(True)
            button.setMinimumHeight(35)
            button.setStyleSheet("""
                QPushButton:checked {
                    background: #efd0b0;
                    border-color: #8a594d;
                }
            """)
            group.addButton(button)
            grid.addWidget(button, index // columns, index % columns)
            if choice == default:
                button.setChecked(True)
        self._choice_groups[feature] = group
        self._feature_layout.addWidget(container)
        return group

    @staticmethod
    def _selected_choice(group: QButtonGroup, fallback: str = "") -> str:
        button = group.checkedButton()
        return str(button.property("source_value")) if button else fallback

    @staticmethod
    def _combo_value(combo: QComboBox) -> str:
        return str(combo.currentData() or combo.currentText())

    def _open_feature(self, feature: str) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        self.active_feature = feature
        self.history = [{
            "role": "system",
            "content": build_system_prompt(feature, self.language),
        }]
        self._pending_turn = None
        if feature == "food":
            self._food_seen_recommendations = []
            self._food_disliked_recommendations = list(
                self._load_food_preferences().get("disliked_foods", [])
            )
            self._food_current_recommendation = ""
            self._food_category_picker_open = False
        elif feature == "tasks":
            self._task_state = self._load_task_progress()
        elif feature == "senses":
            self._sense_state = {}
            self._sense_seen = []
            self._sense_timer.stop()
        if feature not in self._feature_pages:
            self._create_feature_form(feature)
        self._feature_controls = self._feature_form_controls[feature]
        self.stack.setCurrentWidget(self._feature_pages[feature])

    def _create_feature_form(self, feature: str) -> None:
        page, layout = self._new_feature_page(feature)
        self._feature_layout = layout
        self._feature_controls: dict[str, object] = {}

        if feature == "food":
            saved = self._load_food_preferences()
            layout.addWidget(self._section_title("先选一个想吃的类别", page))
            self._feature_controls["category"] = self._choice_grid(
                feature,
                FOOD_CATEGORIES,
                page,
                columns=3,
                default="随机推荐",
            )
            for key, title, options in (
                ("budget", "预算", FOOD_BUDGETS),
                ("taste", "口味", FOOD_TASTES),
                ("need", "今天更想", FOOD_NEEDS),
            ):
                layout.addWidget(self._section_title(title, page))
                combo = QComboBox(page)
                for value in ("不指定", *options):
                    combo.addItem(self._t(value), value)
                saved_value = saved.get(key)
                if saved_value in options:
                    combo.setCurrentIndex(combo.findData(saved_value))
                self._feature_controls[key] = combo
                layout.addWidget(combo)
            layout.addWidget(self._section_title("其他饮食需求（可不填）", page))
            extra = QPlainTextEdit(page)
            extra.setPlaceholderText(self._t("例如：不吃香菜、想吃热乎一点的"))
            extra.setFixedHeight(60)
            self._feature_controls["extra"] = extra
            layout.addWidget(extra)
            remember = QCheckBox(self._t("同意在这台电脑记住预算、口味、饮食偏好和不喜欢的食物"), page)
            remember.setChecked(bool(saved))
            self._feature_controls["remember"] = remember
            layout.addWidget(remember)
            remember.toggled.connect(self._on_food_consent_changed)
            if saved.get("disliked_foods"):
                note = QLabel(self._t("会尽量避开你之前标记不喜欢的推荐。取消勾选后会清除已保存的饮食偏好。"), page)
                note.setWordWrap(True)
                note.setStyleSheet("color: #80504a;")
                layout.addWidget(note)
            self._add_start_button(layout, page, "请猫猫推荐")

        elif feature == "mood":
            layout.addWidget(self._section_title("选一个最接近的感受，也可以只打字", page))
            self._feature_controls["emotion"] = self._choice_grid(
                feature,
                ("开心", "疲惫", "焦虑", "难过", "烦躁", "空虚", "不知道怎么形容"),
                page,
                columns=3,
            )
            layout.addWidget(self._section_title("你希望猫猫怎么陪你？", page))
            self._feature_controls["support"] = self._choice_grid(
                "mood_support",
                ("先听我说", "给我一点建议"),
                page,
                columns=2,
                default="先听我说",
            )
            layout.addWidget(self._section_title("想说的话（可选）", page))
            extra = QPlainTextEdit(page)
            extra.setPlaceholderText(self._t("不用组织得很完整，想到什么就说什么。"))
            extra.setFixedHeight(76)
            self._feature_controls["extra"] = extra
            layout.addWidget(extra)
            self._add_start_button(layout, page, "让猫猫陪我聊聊")

        elif feature == "tasks":
            saved_task = self._load_task_progress()
            layout.addWidget(self._section_title("想开始做什么？", page))
            task = QPlainTextEdit(page)
            task.setPlaceholderText(self._t("例如：整理房间、写报告、回复邮件……"))
            task.setFixedHeight(92)
            if saved_task and not saved_task.get("ended"):
                task.setPlainText(str(saved_task.get("description", "")))
            self._feature_controls["task"] = task
            layout.addWidget(task)
            consent = QCheckBox(self._t("同意在本机保存这个任务的描述和进度（取消后会清除）"), page)
            consent.setChecked(bool(saved_task.get("consent")))
            self._feature_controls["consent"] = consent
            layout.addWidget(consent)
            consent.toggled.connect(self._on_task_consent_changed)
            task_error = QLabel(self._t("先写下一件想开始的事吧。"), page)
            task_error.setStyleSheet("color: #9a5148;")
            task_error.hide()
            self._feature_controls["task_error"] = task_error
            layout.addWidget(task_error)
            layout.addWidget(QLabel(self._t("猫猫会先给你三个小步骤，第一步尽量轻松到两分钟内能开始。"), page))
            self._add_start_button(layout, page, "帮我拆成三个小步骤")
            resume = QPushButton(self._t("继续上次任务"), page)
            resume.clicked.connect(self._resume_task)
            resume.setVisible(bool(saved_task and not saved_task.get("ended")))
            self._feature_controls["resume_button"] = resume
            layout.addWidget(resume)

        elif feature == "senses":
            layout.addWidget(self._section_title("先选一种感官，或随机抽一个", page))
            self._feature_controls["sense"] = self._choice_grid(
                feature,
                ("随机抽取", "视觉", "听觉", "触觉", "嗅觉", "味觉"),
                page,
                columns=3,
                default="随机抽取",
            )
            layout.addWidget(self._section_title("活动时长", page))
            duration = QComboBox(page)
            for value in ("随机 1～5 分钟", "1 分钟", "2 分钟", "3 分钟", "4 分钟", "5 分钟"):
                duration.addItem(self._t(value), value)
            self._feature_controls["duration"] = duration
            layout.addWidget(duration)
            indoor = QComboBox(page)
            for value in ("室内优先", "室内外都可以"):
                indoor.addItem(self._t(value), value)
            self._feature_controls["place"] = indoor
            layout.addWidget(indoor)
            self._add_start_button(layout, page, "推荐一个小活动")

        layout.addStretch(1)
        self._feature_form_controls[feature] = self._feature_controls

    def _add_start_button(self, layout: QVBoxLayout, parent: QWidget, text: str) -> None:
        button = QPushButton(self._t(text), parent)
        button.setMinimumHeight(42)
        button.clicked.connect(self._start_selected_activity)
        layout.addWidget(button)

    def _start_selected_activity(self) -> None:
        feature = self.active_feature
        if feature is None:
            return
        controls = self._feature_controls

        if feature == "food":
            category = self._selected_choice(controls["category"], "随机推荐")
            details = self._food_details(category)
            extra = controls["extra"].toPlainText().strip()
            if extra:
                details.append(f"补充：{extra}")
            self._save_or_clear_food_preferences()
            request = self._food_request("initial", details)
            shown = f"我想找点吃的。\n" + "\n".join(details)
            operation = "food"

        elif feature == "mood":
            emotion = self._selected_choice(controls["emotion"], "")
            support = self._selected_choice(controls["support"], "先听我说")
            extra = controls["extra"].toPlainText().strip()
            details = []
            if emotion:
                details.append(f"我现在感觉：{emotion}。")
            if extra:
                details.append(extra)
            details.append(f"我希望你：{support}。")
            request = "请按我选的方式陪伴我。\n" + "\n".join(details)
            shown = "\n".join(details)
            operation = "mood"

        elif feature == "tasks":
            task = controls["task"].toPlainText().strip()
            if not task:
                controls["task_error"].show()
                return
            controls["task_error"].hide()
            self._task_state = {
                "description": task, "steps": [], "completed": [],
                "paused": False, "ended": False,
                "consent": controls["consent"].isChecked(),
            }
            self._persist_task_progress()
            request = (
                f"我需要开始做这件事：{task}。请给我三个具体、轻松、可执行的小步骤。"
                '严格只返回 JSON：{"steps":["第一步","第二步","第三步"]}。'
            )
            shown = f"我想开始做：{task}"
            operation = "task_plan"

        else:  # senses
            sense = self._selected_choice(controls["sense"], "随机抽取")
            if sense == "随机抽取":
                sense = random.choice(SENSES)
            duration = self._combo_value(controls["duration"])
            minutes = random.randint(1, 5) if duration.startswith("随机") else int(duration.split()[0])
            place = self._combo_value(controls["place"])
            request = self._sense_request(sense, minutes, place)
            shown = f"我想做个小活动：{sense}，{minutes}分钟，{place}。"
            self._sense_state = {"sense": sense, "duration_minutes": minutes}
            operation = "sense_plan"

        if self.language != "zh":
            if feature == "food":
                shown = self._t("请猫猫推荐") + (f"：{extra}" if extra else "")
            elif feature == "mood":
                shown = extra or self._t(emotion or "先听我说")
            elif feature == "tasks":
                shown = task
            else:
                shown = f"{self._t(sense)} · {minutes} min · {self._t(place)}"

        self.stack.setCurrentWidget(self.conversation_page)
        self.conversation_title.setText(self._t(FEATURES[feature][0]))
        self.transcript.clear()
        self._set_quick_actions(feature)
        self._submit_user(request, shown, operation=operation)

    def _set_quick_actions(self, feature: str) -> None:
        self._food_category_picker_open = False
        self._clear_quick_actions()
        actions = {
            "food": ("再推荐一个", "换一个品类", "不喜欢这个"),
            "mood": ("继续听我说", "给我一点建议", "我只想被听见"),
            "tasks": (),
            "senses": (),
        }.get(feature, ())
        for index, text in enumerate(actions):
            button = QPushButton(self._t(text), self.quick_actions)
            button.setMinimumHeight(32)
            button.clicked.connect(lambda checked=False, value=text: self._on_quick_action(value))
            self.quick_layout.addWidget(button, index // 3, index % 3)
        self.quick_actions.setVisible(bool(actions))

    def _clear_quick_actions(self) -> None:
        self._quick_action_widgets = []
        while self.quick_layout.count():
            item = self.quick_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()

    def _send_quick_action(self, text: str) -> None:
        if self.worker is None or not self.worker.isRunning():
            self._submit_user(text, text)

    def _on_quick_action(self, text: str) -> None:
        if self.active_feature == "food":
            if text == "换一个品类":
                self._show_food_category_picker()
                return
            if text == "再推荐一个":
                self._food_recommend_again()
                return
            if text == "不喜欢这个":
                self._food_dislike_current()
                return
        if self.active_feature == "mood":
            self._handle_mood_quick_action(text)
            return
        if self.active_feature == "tasks":
            self._handle_task_quick_action(text)
            return
        if self.active_feature == "senses":
            self._handle_senses_quick_action(text)
            return
        self._send_quick_action(text)

    def _handle_mood_quick_action(self, text: str) -> None:
        actions = {
            "继续听我说": ("我想继续说，请先听我说，不急着给建议。", "我想继续说。"),
            "给我一点建议": ("我现在愿意听一点建议，请给我一两个具体、低压力的选择。", "给我一点建议。"),
            "我只想被听见": ("我现在只想被听见，不需要建议。请简短地陪着我。", "我只想被听见。"),
        }
        request, shown = actions.get(text, (text, text))
        self._submit_user(request, shown)

    def _handle_task_quick_action(self, text: str) -> None:
        if text == "完成这一步":
            self._complete_next_task_step()
        elif text == "这一步还是太难了":
            self._request_task_adjust("把下一步降低难度")
        elif text == "再帮我拆小一点":
            self._request_task_adjust("把接下来的步骤拆得更小")
        elif text == "我想休息一下":
            self._pause_task()
        elif text == "重新制定计划":
            self._request_task_replan()
        elif text == "结束任务":
            self._end_task()

    def _handle_senses_quick_action(self, text: str) -> None:
        if text == "换一个活动" or text == "重新抽一个":
            self._request_sense_activity()
        elif text == "完成啦":
            self._complete_sense_activity()
        elif text == "试试室内替代":
            self._use_indoor_alternative()
        elif text == "开始":
            self._start_sense_timer()
        elif text == "退出活动":
            self._exit_sense_activity()

    def _load_food_preferences(self) -> dict[str, object]:
        try:
            data = json.loads(FOOD_PREFERENCES_PATH.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or data.get("consent") is not True:
                return {}
            result: dict[str, object] = {"consent": True}
            allowed = {
                "budget": FOOD_BUDGETS,
                "taste": FOOD_TASTES,
                "need": FOOD_NEEDS,
            }
            for key, options in allowed.items():
                value = data.get(key)
                if isinstance(value, str) and value in options:
                    result[key] = value
            disliked = data.get("disliked_foods")
            if isinstance(disliked, list):
                cleaned = [
                    item[:180]
                    for item in disliked
                    if isinstance(item, str) and item.strip()
                ]
                if cleaned:
                    result["disliked_foods"] = cleaned[-8:]
            return result
        except Exception:
            return {}

    def _on_food_consent_changed(self, checked: bool) -> None:
        if not checked:
            if not self._remove_file(FOOD_PREFERENCES_PATH):
                self._set_status("无法清除本机饮食偏好，请稍后重试。")

    @staticmethod
    def _remove_file(path: Path) -> bool:
        try:
            path.unlink(missing_ok=True)
            return True
        except Exception:
            return False

    def _save_or_clear_food_preferences(self) -> None:
        controls = self._feature_form_controls.get("food", {})
        remember = controls.get("remember")
        if not isinstance(remember, QCheckBox):
            return
        if not remember.isChecked():
            try:
                FOOD_PREFERENCES_PATH.unlink(missing_ok=True)
            except Exception:
                self._set_status("无法清除本机保存的饮食偏好，请稍后重试。")
            return

        values: dict[str, object] = {"consent": True}
        for key in ("budget", "taste", "need"):
            value = self._combo_value(controls[key])
            if value != "不指定":
                values[key] = value
        disliked = self._load_food_preferences().get("disliked_foods", [])
        if isinstance(disliked, list):
            values["disliked_foods"] = list(dict.fromkeys(
                [*disliked, *self._food_disliked_recommendations]
            ))[-8:]
        try:
            FOOD_PREFERENCES_PATH.write_text(
                json.dumps(values, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            self._set_status("本次推荐会继续，但偏好未能保存到本机。")

    def _food_details(self, category: str | None = None) -> list[str]:
        controls = self._feature_controls
        selected_category = category or self._selected_choice(
            controls["category"], "随机推荐"
        )
        return [
            f"品类：{selected_category}",
            f"预算：{self._combo_value(controls['budget'])}",
            f"口味：{self._combo_value(controls['taste'])}",
            f"需求：{self._combo_value(controls['need'])}",
        ]

    def _food_avoidance(self) -> str:
        entries = list(dict.fromkeys([
            *self._food_disliked_recommendations,
            *self._food_seen_recommendations,
        ]))
        if not entries:
            return ""
        lines = "\n".join(f"- {item[:180]}" for item in entries[-8:])
        return "\n避免重复或再次推荐以下内容（有些已明确表示不喜欢）：\n" + lines

    def _food_request(self, mode: str, details: list[str]) -> str:
        context = "\n".join(details)
        avoidance = self._food_avoidance()
        if mode == "initial":
            lead = "请根据这些条件推荐一道具体、容易找到的食物。"
        elif mode == "category":
            lead = "请按更新后的品类和原有偏好，重新推荐一道具体食物。"
        elif mode == "dislike":
            lead = "我不喜欢刚才的推荐，请换一道不同的食物，并记住下面的避让项。"
        else:
            lead = "请再推荐一道新的具体食物，不要重复前面推荐过的内容。"
        return f"{lead}\n{context}{avoidance}"

    def _food_recommend_again(self) -> None:
        details = self._food_details()
        extra = self._feature_controls["extra"].toPlainText().strip()
        if extra:
            details.append(f"补充：{extra}")
        self._submit_user(self._food_request("again", details), "再推荐一个")

    def _show_food_category_picker(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        self._food_category_picker_open = True
        self._clear_quick_actions()
        for index, category in enumerate(FOOD_CATEGORIES):
            button = QPushButton(self._t(category), self.quick_actions)
            button.setMinimumHeight(32)
            button.clicked.connect(
                lambda checked=False, value=category: self._select_food_category(value)
            )
            self.quick_layout.addWidget(button, index // 3, index % 3)
        cancel = QPushButton(self._t("取消"), self.quick_actions)
        cancel.setMinimumHeight(32)
        cancel.clicked.connect(lambda: self._set_quick_actions("food"))
        self.quick_layout.addWidget(cancel, 2, 1)

    def _select_food_category(self, category: str) -> None:
        controls = self._feature_controls
        for button in controls["category"].buttons():
            if button.property("source_value") == category:
                button.setChecked(True)
                break
        self._set_quick_actions("food")
        details = self._food_details(category)
        extra = controls["extra"].toPlainText().strip()
        if extra:
            details.append(f"补充：{extra}")
        self._submit_user(self._food_request("category", details), f"换到「{category}」")

    def _food_dislike_current(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        if self._food_current_recommendation:
            if self._food_current_recommendation not in self._food_disliked_recommendations:
                self._food_disliked_recommendations.append(self._food_current_recommendation)
                self._food_disliked_recommendations = self._food_disliked_recommendations[-8:]
            self._save_or_clear_food_preferences()
        details = self._food_details()
        self._submit_user(
            self._food_request("dislike", details),
            "不喜欢刚才的推荐，请换一道不同的。",
        )

    def send_message(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        content = self.input.toPlainText().strip()
        if not content:
            self._set_status("可以点一个快捷选项，或补充一句具体情况。")
            return
        self.input.clear()
        if self.active_feature == "food" and any(
            marker in content for marker in ("不喜欢", "不爱吃", "别再推荐", "不要推荐", "不吃")
        ) and self._food_current_recommendation:
            if self._food_current_recommendation not in self._food_disliked_recommendations:
                self._food_disliked_recommendations.append(self._food_current_recommendation)
                self._food_disliked_recommendations = self._food_disliked_recommendations[-8:]
            self._save_or_clear_food_preferences()
        self._submit_user(content, content)

    def _submit_user(self, request: str, shown: str, operation: str = "") -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        self._append_message("我", shown, "#68454a")
        self._set_status("小猫正在认真想……")
        self._set_busy(True)
        user_turn = {"role": "user", "content": request}
        self._pending_turn = [*self.history, user_turn]
        self._pending_operation = operation
        worker = ChatWorker(self._pending_turn, self)
        self.worker = worker
        worker.succeeded.connect(self._on_success)
        worker.failed.connect(self._on_failure)
        worker.finished.connect(lambda current=worker: self._on_worker_finished(current))
        worker.finished.connect(worker.deleteLater)
        try:
            worker.start()
        except Exception:
            self.worker = None
            self._pending_turn = None
            self._pending_operation = ""
            self._append_message("提示", SAFE_FAILURES["unknown"], "#9a5148")
            self._set_status("这次请求没有发出去，请稍后重试。")
            self._set_busy(False)

    def _append_message(self, speaker: str, content: str, color: str) -> None:
        safe_text = escape(self._t(content)).replace("\n", "<br>")
        safe_speaker = escape(self._t(speaker))
        self.transcript.append(
            f'<p style="margin: 5px 0 10px 0; line-height: 1.45;">'
            f'<b style="color:{color};">{safe_speaker}：</b>{safe_text}</p>'
        )
        scrollbar = self.transcript.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    def _load_task_progress(self) -> dict[str, object]:
        try:
            data = json.loads(TASK_PROGRESS_PATH.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return {}
            if data.get("consent") is not True:
                TASK_PROGRESS_PATH.unlink(missing_ok=True)
                return {}
            description, steps, completed = data.get("description"), data.get("steps"), data.get("completed")
            if not isinstance(description, str) or not isinstance(steps, list):
                return {}
            clean_steps = [step[:240] for step in steps if isinstance(step, str) and step.strip()][:3]
            if not clean_steps:
                return {}
            marks = completed if isinstance(completed, list) else []
            return {
                "description": description[:500], "steps": clean_steps,
                "completed": ([bool(value) for value in marks] + [False] * len(clean_steps))[:len(clean_steps)],
                "paused": bool(data.get("paused")), "ended": bool(data.get("ended")),
                "consent": True,
            }
        except Exception:
            return {}

    def _on_task_consent_changed(self, checked: bool) -> None:
        if not checked:
            self._task_state["consent"] = False
            resume = self._feature_form_controls.get("tasks", {}).get("resume_button")
            if isinstance(resume, QPushButton):
                resume.hide()
            try:
                TASK_PROGRESS_PATH.unlink(missing_ok=True)
            except Exception:
                self._set_status("无法清除本机任务进度，请稍后重试。")
        else:
            if self._task_state:
                self._task_state["consent"] = True
                self._persist_task_progress()
                resume = self._feature_form_controls.get("tasks", {}).get("resume_button")
                if isinstance(resume, QPushButton) and self._task_state.get("steps"):
                    resume.show()

    def _persist_task_progress(self) -> None:
        if not self._task_state or self._task_state.get("ended") or not self._task_state.get("consent"):
            try:
                TASK_PROGRESS_PATH.unlink(missing_ok=True)
            except Exception:
                pass
            return
        data = {
            "description": str(self._task_state.get("description", ""))[:500],
            "steps": list(self._task_state.get("steps", []))[:3],
            "completed": list(self._task_state.get("completed", []))[:3],
            "paused": bool(self._task_state.get("paused")),
            "consent": True,
        }
        try:
            TASK_PROGRESS_PATH.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            self._set_status("任务仍可继续，但进度未能保存到本机。")

    def _resume_task(self) -> None:
        state = self._load_task_progress()
        if not state:
            return
        self._task_state = state
        self.active_feature = "tasks"
        self.history = [{"role": "system", "content": build_system_prompt("tasks", self.language)}]
        self.transcript.clear()
        self.conversation_title.setText("打败拖延症")
        self.stack.setCurrentWidget(self.conversation_page)
        self._append_message("我", f"继续上次任务：{state['description']}", "#68454a")
        self._append_message("骑士小猫", "这是上次的小步骤，可以从现在最容易的一步开始。", "#8d593d")
        self._render_task_actions()

    def _accept_task_reply(self, reply: str, operation: str) -> None:
        data = self._parse_json_object(reply)
        raw_steps = data.get("steps") if data else None
        if not isinstance(raw_steps, list):
            if operation in ("task_plan", "task_adjust", "task_replan"):
                self._render_task_actions()
            return
        steps = [str(step).strip()[:240] for step in raw_steps if isinstance(step, str) and step.strip()]
        if not steps:
            return
        if operation == "task_adjust":
            old_steps = list(self._task_state.get("steps", []))
            old_marks = list(self._task_state.get("completed", []))
            done = [step for i, step in enumerate(old_steps) if i < len(old_marks) and old_marks[i]]
            steps = (done + steps[:max(1, 3 - len(done))])[:3]
            marks = [True] * len(done) + [False] * (len(steps) - len(done))
        else:
            steps = steps[:3]
            marks = [False] * len(steps)
        self._task_state["steps"] = steps
        self._task_state["completed"] = marks
        self._task_state["paused"] = False
        self._task_state["ended"] = False
        self._persist_task_progress()
        resume_button = self._feature_form_controls.get("tasks", {}).get("resume_button")
        if isinstance(resume_button, QPushButton) and self._task_state.get("consent") and TASK_PROGRESS_PATH.exists():
            resume_button.show()
        self._render_task_actions()

    def _render_task_actions(self) -> None:
        self._clear_quick_actions()
        steps = self._task_state.get("steps", [])
        marks = self._task_state.get("completed", [])
        if steps:
            box = QWidget(self.quick_actions)
            box_layout = QVBoxLayout(box)
            box_layout.setContentsMargins(0, 0, 0, 4)
            box_layout.setSpacing(3)
            for index, step in enumerate(steps):
                checkbox = QCheckBox(f"{index + 1}. {step}", box)
                checkbox.setToolTip(str(step))
                checkbox.setChecked(index < len(marks) and bool(marks[index]))
                checkbox.toggled.connect(lambda checked, i=index: self._toggle_task_step(i, checked))
                box_layout.addWidget(checkbox)
            self.quick_layout.addWidget(box, 0, 0, 1, 3)
            self._quick_action_widgets.append(box)
        row = 1 if steps else 0
        if self._task_state.get("ended"):
            self._add_task_action("返回选择", self._back_home, row, 0)
        elif self._task_state.get("paused"):
            self._add_task_action("我准备好了", self._resume_task_from_pause, row, 0)
            self._add_task_action("重新制定计划", self._request_task_replan, row, 1)
            self._add_task_action("结束任务", self._end_task, row, 2)
            self._add_task_action("清除本机进度", self._forget_task_progress, row + 1, 0)
        elif steps:
            self._add_task_action("完成这一步", self._complete_next_task_step, row, 0)
            self._add_task_action("这一步还是太难了", lambda: self._request_task_adjust("请降低下一步的难度"), row, 1)
            self._add_task_action("再帮我拆小一点", lambda: self._request_task_adjust("请把剩下的步骤拆得更小"), row, 2)
            self._add_task_action("我想休息一下", self._pause_task, row + 1, 0)
            self._add_task_action("重新制定计划", self._request_task_replan, row + 1, 1)
            self._add_task_action("结束任务", self._end_task, row + 1, 2)
            self._add_task_action("清除本机进度", self._forget_task_progress, row + 2, 0)
        else:
            self._add_task_action("重新拆解", self._request_task_replan, row, 0)
        self.quick_actions.setVisible(True)

    def _add_task_action(self, text: str, callback, row: int, column: int) -> None:
        button = QPushButton(self._t(text), self.quick_actions)
        button.setMinimumHeight(32)
        button.clicked.connect(callback)
        self.quick_layout.addWidget(button, row, column)
        self._quick_action_widgets.append(button)

    def _toggle_task_step(self, index: int, checked: bool) -> None:
        steps = self._task_state.get("steps", [])
        marks = self._task_state.get("completed", [])
        if index >= len(steps) or index >= len(marks) or bool(marks[index]) == checked:
            return
        marks[index] = checked
        self._task_state["completed"] = marks
        self._persist_task_progress()
        if checked:
            self._submit_task_feedback(index)
        else:
            self._render_task_actions()

    def _complete_next_task_step(self) -> None:
        marks = self._task_state.get("completed", [])
        index = next((i for i, done in enumerate(marks) if not done), None)
        if index is None:
            self._append_message("骑士小猫", "这些步骤都完成啦。你可以休息，也可以重新安排下一步。", "#8d593d")
            return
        marks[index] = True
        self._task_state["completed"] = marks
        self._persist_task_progress()
        self._render_task_actions()
        self._submit_task_feedback(index)

    def _submit_task_feedback(self, index: int) -> None:
        steps = self._task_state.get("steps", [])
        marks = self._task_state.get("completed", [])
        count = sum(bool(value) for value in marks)
        request = (
            f"我完成了第 {index + 1} 步：{steps[index]}。目前完成 {count}/{len(steps)} 步。"
            "请给一句自然、不过度夸张的鼓励，再陪我看下一步。"
        )
        self._submit_user(request, f"完成了第 {index + 1} 步。", operation="task_feedback")

    def _request_task_adjust(self, request: str) -> None:
        done = sum(bool(value) for value in self._task_state.get("completed", []))
        remaining = max(1, 3 - done)
        prompt = (
            f"{request}。任务：{self._task_state.get('description', '')}。"
            f"保留已完成步骤，只给剩下的 {remaining} 个小步骤。"
            '严格只返回 JSON：{"steps":["下一步"]}。'
        )
        self._submit_user(prompt, "请把接下来的动作调轻一点。", operation="task_adjust")

    def _request_task_replan(self) -> None:
        task = str(self._task_state.get("description", ""))
        prompt = (
            f"请为这件事重新制定三个具体、轻松的小步骤：{task}。第一步尽量在两分钟内开始。"
            '严格只返回 JSON：{"steps":["第一步","第二步","第三步"]}。'
        )
        self._submit_user(prompt, "请重新制定三个小步骤。", operation="task_replan")

    def _pause_task(self) -> None:
        self._task_state["paused"] = True
        self._persist_task_progress()
        self._append_message("我", "我想休息一下。", "#68454a")
        self._append_message("骑士小猫", "好呀，先歇一会儿也没关系。准备好了再回来就行。", "#8d593d")
        self._render_task_actions()

    def _resume_task_from_pause(self) -> None:
        self._task_state["paused"] = False
        self._persist_task_progress()
        self._append_message("骑士小猫", "欢迎回来。我们从现在最轻松的一步继续。", "#8d593d")
        self._render_task_actions()

    def _end_task(self) -> None:
        self._task_state["ended"] = True
        self._task_state["paused"] = False
        try:
            TASK_PROGRESS_PATH.unlink(missing_ok=True)
        except Exception:
            pass
        resume_button = self._feature_form_controls.get("tasks", {}).get("resume_button")
        if isinstance(resume_button, QPushButton):
            resume_button.hide()
        self._append_message("我", "结束这次任务。", "#68454a")
        self._append_message("骑士小猫", "收到，今天先到这里。谢谢你照顾自己的节奏。", "#8d593d")
        self._render_task_actions()

    def _forget_task_progress(self) -> None:
        consent = self._feature_form_controls.get("tasks", {}).get("consent")
        if isinstance(consent, QCheckBox):
            consent.setChecked(False)
        else:
            self._task_state["consent"] = False
            try:
                TASK_PROGRESS_PATH.unlink(missing_ok=True)
            except Exception:
                self._set_status("无法清除本机任务进度，请稍后重试。")
        self._append_message("骑士小猫", "已取消本机保存并清除本地进度；当前窗口里的步骤会保留到关闭为止。", "#8d593d")
        self._render_task_actions()

    def _sense_request(self, sense: str, minutes: int, place: str) -> str:
        previous = "；".join(self._sense_seen[-5:]) or "无"
        return (
            f"请推荐一个{sense}相关、约 {minutes} 分钟的五感活动，场景：{place}。"
            f"尽量避开这些已推荐活动：{previous}。必须安全、轻松，提供适合室内的替代方案。"
            "不要要求危险户外活动、接触陌生物品、吃未知食物、闻刺激物或忍受不舒服的体验。"
            '严格只返回 JSON：{"sense":"类别","activity":"活动名","duration_minutes":1,'
            '"instructions":["活动说明"],"indoor_alternative":"室内替代方案"}。'
        )

    def _accept_sense_reply(self, reply: str, operation: str) -> None:
        if operation == "sense_plan":
            data = self._parse_json_object(reply)
            if data is not None and isinstance(data.get("activity"), str):
                self._sense_state["activity"] = str(data["activity"])[:240]
                self._sense_state["sense"] = str(data.get("sense") or self._sense_state.get("sense", "五感"))
                steps = data.get("instructions", [])
                self._sense_state["instructions"] = [str(item)[:240] for item in steps if isinstance(item, str)][:8] if isinstance(steps, list) else []
                alternative = data.get("indoor_alternative", "")
                self._sense_state["indoor_alternative"] = str(alternative)[:240] if isinstance(alternative, str) else ""
                try:
                    duration = int(data.get("duration_minutes", self._sense_state.get("duration_minutes", 1)))
                except (TypeError, ValueError):
                    duration = int(self._sense_state.get("duration_minutes", 1))
                self._sense_state["duration_minutes"] = max(1, min(5, duration))
            else:
                self._sense_state["activity"] = ""
                self._sense_state["plan_failed"] = True
                self._render_sense_actions()
                return
            self._sense_state["plan_failed"] = False
            self._sense_state["started"] = False
            self._sense_state["awaiting_feedback"] = False
            activity = str(self._sense_state.get("activity", ""))
            if activity and activity not in self._sense_seen:
                self._sense_seen.append(activity)
                self._sense_seen = self._sense_seen[-8:]
            self._render_sense_actions()
        elif operation == "sense_complete":
            self._sense_state["awaiting_feedback"] = True
            self._sense_state["finished"] = False
            self._render_sense_actions()
        elif operation == "sense_feedback":
            self._sense_state["awaiting_feedback"] = False
            self._sense_state["finished"] = True
            self._render_sense_actions()

    def _render_sense_actions(self) -> None:
        self._clear_quick_actions()
        if self._sense_state.get("plan_failed"):
            self._add_sense_action("重新抽一个", self._request_sense_activity, 0, 0)
            self._add_sense_action("返回选择", self._back_home, 0, 1)
        elif self._sense_state.get("awaiting_feedback"):
            self._add_sense_action("舒服一点", lambda: self._send_sense_feedback("感觉舒服一点"), 0, 0)
            self._add_sense_action("没什么变化", lambda: self._send_sense_feedback("没什么变化"), 0, 1)
            self._add_sense_action("不太舒服", lambda: self._send_sense_feedback("不太舒服"), 0, 2)
            self._add_sense_action("换个活动", self._request_sense_activity, 1, 0)
        elif self._sense_state.get("finished"):
            self._add_sense_action("再抽一个活动", self._request_sense_activity, 0, 0)
            self._add_sense_action("返回选择", self._back_home, 0, 1)
        elif self._sense_state.get("started"):
            self._add_sense_action("完成啦", self._complete_sense_activity, 0, 0)
            self._add_sense_action("退出活动", self._exit_sense_activity, 0, 1)
        elif self._sense_state.get("activity"):
            self._add_sense_action("开始", self._start_sense_timer, 0, 0)
            if self._sense_state.get("indoor_alternative"):
                self._add_sense_action("试试室内替代", self._use_indoor_alternative, 0, 1)
            self._add_sense_action("重新抽一个", self._request_sense_activity, 0, 2)
            self._add_sense_action("退出活动", self._exit_sense_activity, 1, 0)
        self.quick_actions.setVisible(bool(self.quick_layout.count()))

    def _add_sense_action(self, text: str, callback, row: int, column: int) -> None:
        button = QPushButton(self._t(text), self.quick_actions)
        button.setMinimumHeight(32)
        button.clicked.connect(callback)
        self.quick_layout.addWidget(button, row, column)

    def _request_sense_activity(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        sense = str(self._sense_state.get("sense", "视觉"))
        duration = int(self._sense_state.get("duration_minutes", 3))
        self._sense_state.pop("activity", None)
        self._sense_state["started"] = False
        self._sense_state["finished"] = False
        self._sense_state["awaiting_feedback"] = False
        request = self._sense_request(sense, duration, "室内优先")
        self._submit_user(request, "重新抽一个安全、轻松的小活动。", operation="sense_plan")

    def _start_sense_timer(self) -> None:
        if not self._sense_state.get("activity"):
            return
        self._sense_state["started"] = True
        self._sense_state["finished"] = False
        self._sense_remaining = int(self._sense_state.get("duration_minutes", 1)) * 60
        self._set_status("活动进行中，可以在舒服的时候点“完成啦”。")
        self._sense_timer.start()
        self._render_sense_actions()

    def _tick_sense_timer(self) -> None:
        self._sense_remaining = max(0, self._sense_remaining - 1)
        if not self._sense_remaining:
            self._sense_timer.stop()
            self._set_status("预计时间到啦；如果还没准备好，可以继续一会儿。")
            return
        minutes, seconds = divmod(self._sense_remaining, 60)
        if self.language == "en":
            self._set_status(f"Activity: {minutes}:{seconds:02d} left. Finish anytime.")
        elif self.language == "ja":
            self._set_status(f"活動中：残り {minutes}:{seconds:02d}。いつでも終えられます。")
        else:
            self._set_status(f"活动进行中：还剩 {minutes}:{seconds:02d}；想停下时随时可以完成。")

    def _complete_sense_activity(self) -> None:
        self._sense_timer.stop()
        self._sense_state["started"] = False
        activity = str(self._sense_state.get("activity", "这个小活动"))
        request = f"我完成了这个五感活动：{activity}。请温和地问问我做完后的感受，不要预设活动一定有效。"
        self._submit_user(request, "完成啦。", operation="sense_complete")

    def _send_sense_feedback(self, feedback: str) -> None:
        self._sense_state["awaiting_feedback"] = False
        self._submit_user(
            f"做完活动后我的感受是：{feedback}。请接住我的反馈，不要强求它一定有效。",
            feedback, operation="sense_feedback",
        )

    def _use_indoor_alternative(self) -> None:
        alternative = str(self._sense_state.get("indoor_alternative", "")).strip()
        if not alternative:
            return
        self._sense_state["activity"] = alternative
        self._sense_state["instructions"] = ["在室内按自己舒服的节奏体验；任何时候都可以停下。"]
        self._sense_state["indoor_alternative"] = ""
        self._sense_state["started"] = False
        self._append_message("我", "我想试试室内替代。", "#68454a")
        duration = self._sense_state.get("duration_minutes", 1)
        if self.language == "en":
            description = f"Indoor option: {alternative}\nAbout {duration} min."
        elif self.language == "ja":
            description = f"室内の代案：{alternative}\n約 {duration} 分。"
        else:
            description = f"室内替代：{alternative}\n预计 {duration} 分钟。"
        self._append_message("骑士小猫", description, "#8d593d")
        self._render_sense_actions()

    def _exit_sense_activity(self) -> None:
        self._sense_timer.stop()
        self._sense_state["started"] = False
        self._sense_state["finished"] = True
        self._append_message("我", "退出这个活动。", "#68454a")
        self._append_message("骑士小猫", "好呀，我们就停在这里。谢谢你试试看，也可以回到选择。", "#8d593d")
        self._render_sense_actions()

    @staticmethod
    def _parse_json_object(reply: str) -> dict[str, object] | None:
        text = reply.strip()
        if text.startswith("```"):
            text = text.strip("`").strip()
            if text[:4].lower() == "json":
                text = text[4:].strip()
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            return None
        return data if isinstance(data, dict) else None

    def _format_reply(self, reply: str) -> str:
        feature = self.active_feature
        data = self._parse_json_object(reply)
        if data is None:
            return reply

        if feature == "tasks" and isinstance(data, dict):
            steps = data.get("steps")
            if isinstance(steps, list) and steps:
                return self._t("猫猫帮你拆成这样啦：") + "\n\n" + "\n".join(
                    f"{index}. {step}" for index, step in enumerate(steps, start=1)
                )
        if feature == "senses" and isinstance(data, dict):
            lines = []
            if data.get("activity"):
                lines.append(str(data["activity"]))
            if data.get("duration_minutes"):
                minutes = data["duration_minutes"]
                lines.append(
                    f"About {minutes} min" if self.language == "en" else
                    f"約 {minutes} 分" if self.language == "ja" else
                    f"预计 {minutes} 分钟"
                )
            instructions = data.get("instructions")
            if isinstance(instructions, list):
                lines.extend(f"{i}. {step}" for i, step in enumerate(instructions, start=1))
            if data.get("indoor_alternative"):
                label = self._t("室内替代：")
                lines.append(f"{label}{data['indoor_alternative']}")
            if lines:
                return "\n".join(lines)
        return reply

    def _on_success(self, reply: str) -> None:
        turn = self._pending_turn
        operation = self._pending_operation
        if turn is not None:
            self.history = [*turn, {"role": "assistant", "content": reply}]
        if self.active_feature == "food":
            self._food_current_recommendation = reply.strip()
            self._food_seen_recommendations.append(reply.strip())
            self._food_seen_recommendations = self._food_seen_recommendations[-8:]
        elif self.active_feature == "tasks":
            self._accept_task_reply(reply, operation)
        elif self.active_feature == "senses":
            self._accept_sense_reply(reply, operation)
        self._pending_turn = None
        self._pending_operation = ""
        display_reply = self._format_reply(reply)
        if self.active_feature == "senses" and self._sense_state.get("plan_failed"):
            display_reply = "猫猫这次没能整理好活动方案，可以重新抽一个试试。"
        self._append_message("骑士小猫", display_reply, "#8d593d")
        self._set_status("可以点一个快捷选项继续，或补充一句具体情况。")
        self._set_busy(False)

    def _on_failure(self, safe_message: str) -> None:
        self._pending_turn = None
        self._pending_operation = ""
        self._append_message("提示", safe_message, "#9a5148")
        self._set_status("这次未完成的消息不会保留，请检查后重试。")
        self._set_busy(False)
        if self.active_feature == "tasks":
            self._render_task_actions()
        elif self.active_feature == "senses":
            if not self._sense_state.get("activity"):
                self._sense_state["plan_failed"] = True
            self._render_sense_actions()

    def _set_busy(self, busy: bool) -> None:
        self.send_button.setEnabled(not busy)
        self.input.setEnabled(not busy)
        self.back_button.setEnabled(not busy)
        for index in range(self.quick_layout.count()):
            widget = self.quick_layout.itemAt(index).widget()
            if widget is not None:
                widget.setEnabled(not busy)

    def _back_home(self) -> None:
        if self.worker is not None and self.worker.isRunning():
            return
        self._sense_timer.stop()
        self.active_feature = None
        self._pending_turn = None
        self._pending_operation = ""
        self.history = []
        self.transcript.clear()
        self._set_quick_actions("")
        self.stack.setCurrentWidget(self.home_page)

    def show_home(self) -> None:
        """Start each newly opened panel at the guided activity choices."""
        if self.worker is not None and self.worker.isRunning():
            self.stack.setCurrentWidget(self.home_page)
            return
        self._back_home()

    def _on_worker_finished(self, worker: ChatWorker) -> None:
        if self.worker is worker:
            self.worker = None

    def closeEvent(self, event) -> None:
        event.ignore()
        self.hide()

    def shutdown(self) -> None:
        self._sense_timer.stop()
        worker = self.worker
        if worker is not None and worker.isRunning():
            worker.wait(int((REQUEST_TIMEOUT_SECONDS + 2) * 1000))
