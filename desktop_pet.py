"""
Knight Kitten Pixel v2
Windows 11 desktop pet
Install: py -m pip install PySide6
Run:     py desktop_pet.py
"""

import json
import random
import sys
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QEvent, QSize, QPoint
from PySide6.QtGui import (
    QColor, QFont, QFontMetrics, QImageReader, QMovie, QPainter, QPainterPath, QPen
)
from PySide6.QtWidgets import (
    QApplication, QWidget, QLabel, QPushButton, QMenu, QDialog,
    QVBoxLayout, QButtonGroup, QRadioButton
)
from chat_panel import AIChatPanel
from ai_settings import LANGUAGES, load_settings, save_language
from i18n import tr

ROOT = Path(__file__).resolve().parent
ROLE_DIR = ROOT / "roles"
STATE_GIFS = tuple(ROLE_DIR / f"{name}.gif" for name in
                   ("one", "two", "three", "four", "five"))
TRANSITION_GIF = ROLE_DIR / "level_up.gif"
SETTINGS_PATH = Path.home() / ".knight_kitten_pixel_settings.json"

# Compact layout: roughly half width and half height of the previous
# 650 x 570 window (about one quarter of its screen area).
WINDOW_W, WINDOW_H = 350, 290
CAT_RECT = (8, 38, 244, 222)
STORY_RECT = (8, 40, 334, 216)
IMAGE_SCALE = 0.8
SLEEPY_BUTTON_CHANCE = 0.4
# Keep the sleepy shortcut on the bottom-left row.  The hide button occupies
# the bottom-right row, so the two controls have a small gap instead of
# overlapping when the shortcut appears in states 2 through 5.
RETURN_BUTTON_RECT = (8, 258, 224, 30)
PANEL_X = 278
BUTTON_Y = (60, 124, 188)
MIN_STATE_MS = 60_000
MAX_STATE_MS = 180_000
TRANSITION_MS = 5_000


def choose_next_state(state):
    """Advance one chapter or revisit an earlier one by chapter number."""
    if state == 1:
        return 2
    if state == len(STATE_GIFS):
        return random.choices(range(1, state), weights=range(1, state))[0]
    if random.random() < 0.5:
        return state + 1
    return random.choices(range(1, state), weights=range(1, state))[0]


def pixel_font(size=10, bold=True):
    """Use a retro monospaced font available on standard Windows installs."""
    font = QFont("Consolas", size)
    font.setStyleHint(QFont.StyleHint.Monospace)
    font.setBold(bold)
    return font


class PixelButton(QPushButton):
    """Chunky square pixel-art button with a stepped shadow."""

    def __init__(self, icon, label, parent=None):
        super().__init__(parent)
        self.icon_text = icon
        self.label_text = label
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(64, 50)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFont(QFont("Microsoft YaHei UI", 9, QFont.Weight.Bold))
        self.setStyleSheet("""
            QPushButton {
                color: #49343c;
                background: #f8e8d0;
                border: 3px solid #60444b;
                border-radius: 6px;
                padding: 2px;
            }
            QPushButton:hover {
                color: #30232a;
                background: #ffe7b8;
                border: 3px solid #3f3038;
            }
            QPushButton:pressed {
                background: #e8c5bd;
                padding-top: 5px;
                padding-left: 5px;
            }
        """)
        self.setText(f"{icon}\n{label}")

    def paintEvent(self, event):
        # Draw a pixel-step shadow behind the standard button face.
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.fillRect(5, 5, self.width() - 5, self.height() - 5,
                   QColor("#a77d70"))
        p.end()
        super().paintEvent(event)


class PixelOverlay(QWidget):
    """保留原版柔和可爱的睡帽、夜色和爱心效果，并适配缩小后的猫咪。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.sleep_cap = False
        self.night = False
        self.hearts = False
        self.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents, True
        )
        self.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground, True
        )

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.translate(self.width() * (1 - IMAGE_SCALE) / 2,
                    self.height() * (1 - IMAGE_SCALE) / 2)
        p.scale(IMAGE_SCALE, IMAGE_SCALE)

        # The overlay uses the same 244x222 coordinate space as the displayed GIF.
        if self.night:
            p.fillRect(self.rect(), QColor(35, 38, 91, 68))

            # Soft crescent above the kitten's right ear.
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor("#fff0b8"))
            p.drawEllipse(171, 23, 17, 17)
            p.setBrush(QColor(35, 38, 91, 68))
            p.drawEllipse(177, 19, 17, 17)

            # Small sleepy stars around the kitten, away from its face.
            p.setPen(QPen(QColor("#fff0c8"), 2))
            p.drawLine(35, 54, 35, 62)
            p.drawLine(31, 58, 39, 58)
            p.drawLine(204, 91, 204, 99)
            p.drawLine(200, 95, 208, 95)
            p.drawLine(183, 139, 183, 145)
            p.drawLine(180, 142, 186, 142)

        if self.sleep_cap:
            # Small blue-and-white striped Christmas cap.
            # The kitten image is displayed at 244x222. Its crown sits
            # between the ears around x=95..115, y=55..75, so the brim
            # is anchored there rather than over the right ear.
            hat = QPainterPath()
            hat.moveTo(82, 72)
            hat.cubicTo(87, 60, 96, 41, 103, 28)
            hat.cubicTo(105, 25, 108, 25, 110, 29)
            hat.cubicTo(119, 43, 126, 60, 130, 72)
            hat.cubicTo(116, 69, 96, 69, 82, 72)
            hat.closeSubpath()

            p.save()
            p.setPen(QPen(QColor("#527cae"), 1.8))
            p.setBrush(QColor("#70aceb"))
            p.drawPath(hat)

            # Clip the stripe pattern to the curved cap silhouette.
            p.setClipPath(hat)
            p.setPen(QPen(QColor("#f4fbff"), 5, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.FlatCap))
            p.drawLine(88, 68, 118, 38)
            p.drawLine(95, 76, 126, 45)
            p.drawLine(103, 80, 132, 53)
            p.restore()

            # Soft highlight on the left edge.
            highlight = QPainterPath()
            highlight.moveTo(103, 34)
            highlight.cubicTo(98, 45, 91, 58, 87, 66)
            p.setPen(QPen(
                QColor("#d7edff"), 1.5,
                Qt.PenStyle.SolidLine,
                Qt.PenCapStyle.RoundCap,
                Qt.PenJoinStyle.RoundJoin
            ))
            p.drawPath(highlight)

            # Rounded striped brim and tiny white pom-pom.
            p.setPen(QPen(QColor("#527cae"), 1.6))
            p.setBrush(QColor("#f4fbff"))
            p.drawRoundedRect(80, 69, 53, 7, 3, 3)

            p.setPen(QPen(QColor("#d9e7f5"), 1.2))
            p.setBrush(QColor("#fff8f2"))
            p.drawEllipse(99, 22, 10, 10)

        if self.hearts:
            p.setPen(QColor("#ef8e9a"))
            p.setFont(QFont("Segoe UI Symbol", 15, QFont.Weight.Bold))
            p.drawText(145, 91, "♥")
            p.drawText(183, 111, "♥")
            p.drawText(125, 129, "♥")

            p.setPen(QColor("#f5c6a8"))
            p.setFont(QFont("Segoe UI Symbol", 10))
            p.drawText(164, 75, "✦")
            p.drawText(202, 124, "✧")
            p.drawText(112, 105, "✧")

        p.end()


class KnightKitten(QWidget):
    def __init__(self, language="zh"):
        super().__init__()
        self.language = language

        missing_gifs = [path.name for path in (*STATE_GIFS, TRANSITION_GIF)
                        if not path.is_file()]
        if missing_gifs:
            raise FileNotFoundError(
                f"Missing GIFs in roles: {', '.join(missing_gifs)}"
            )

        self.setWindowTitle(tr(language, "骑士小猫桌宠"))
        self.setFixedSize(WINDOW_W, WINDOW_H)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground, True
        )

        self.drag_offset = None
        # Effects always start OFF; only the window position is restored.
        self.night = False
        self.cap = False
        self.current_state = 1
        self.pending_state = None
        self.state_duration_ms = None
        self.state_deadline = None
        self.movie = None

        # Main pixel-art frame.
        self.setStyleSheet("background: transparent;")

        # The artwork changes with the current story state.
        self.cat = QLabel(self)
        self.cat.setGeometry(*CAT_RECT)
        self.cat.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.cat.setStyleSheet("background:transparent;")

        self.overlay = PixelOverlay(self)
        self.overlay.setGeometry(*CAT_RECT)
        self.overlay.sleep_cap = self.cap
        self.overlay.night = self.night

        # Right-side vertical control column.
        self.hat_btn = PixelButton("🧢", tr(language, "睡帽"), self)
        self.hat_btn.move(PANEL_X, BUTTON_Y[0])
        self.hat_btn.clicked.connect(self.toggle_hat)

        self.light_btn = PixelButton("💡", tr(language, "关灯"), self)
        self.light_btn.move(PANEL_X, BUTTON_Y[1])
        self.light_btn.clicked.connect(self.toggle_light)
        if self.night:
            self.light_btn.setText("☀\n开灯")

        self.pet_btn = PixelButton("♡", tr(language, "摸摸"), self)
        self.pet_btn.move(PANEL_X, BUTTON_Y[2])
        self.pet_btn.clicked.connect(self.pet_head)

        self.status = QLabel(tr(language, "呼噜噜……"), self)
        self.status.setGeometry(12, 263, 222, 20)
        self.status.setFont(QFont("Microsoft YaHei UI", 10, QFont.Weight.Bold))
        self.status.setStyleSheet(
            "color:#80504a; background:rgba(255,247,237,235); "
            "border:2px solid #80504a; border-radius:6px; padding:1px 7px;"
        )

        self.return_button = QPushButton(tr(language, "有点困了。。。"), self)
        self.return_button.setGeometry(*RETURN_BUTTON_RECT)
        self.return_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.return_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.return_button.setFont(QFont("Microsoft YaHei UI", 10, QFont.Weight.Bold))
        self._fit_button_text(self.return_button)
        self.return_button.setStyleSheet("""
            QPushButton {
                color: #49343c;
                background: #f8e8d0;
                border: 2px solid #60444b;
                border-radius: 6px;
            }
            QPushButton:hover { background: #ffe7b8; }
            QPushButton:pressed { background: #e8c5bd; }
        """)
        self.return_button.clicked.connect(self.return_to_first_state)
        self.return_button.hide()

        self.hide_button = QPushButton(tr(language, "隐藏猫猫"), self)
        self.hide_button.setGeometry(244, 258, 98, 30)
        self.hide_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hide_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.hide_button.setFont(QFont("Microsoft YaHei UI", 9, QFont.Weight.Bold))
        self._fit_button_text(self.hide_button)
        self.hide_button.setStyleSheet("""
            QPushButton {
                color: #49343c;
                background: #f8e8d0;
                border: 2px solid #60444b;
                border-radius: 6px;
            }
            QPushButton:hover { background: #ffe7b8; }
            QPushButton:pressed { background: #e8c5bd; }
        """)
        self.hide_button.clicked.connect(self.hide_to_summon)

        # Keep a reserved header strip for the chat entry in every story state.
        # State 1's three effect buttons retain their original positions.
        self.chat_button = QPushButton(tr(language, "和猫猫聊天"), self)
        self.chat_button.setGeometry(236, 6, 106, 28)
        self.chat_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.chat_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.chat_button.setFont(QFont("Microsoft YaHei UI", 8, QFont.Weight.Bold))
        self._fit_button_text(self.chat_button)
        self.chat_button.setStyleSheet("""
            QPushButton {
                color: #49343c;
                background: #f8e8d0;
                border: 2px solid #60444b;
                border-radius: 6px;
                padding: 1px 3px;
            }
            QPushButton:hover { background: #ffe7b8; }
            QPushButton:pressed { background: #e8c5bd; }
        """)
        self.chat_panel = AIChatPanel(language=language)
        self.chat_button.clicked.connect(self.open_chat_panel)

        self.heart_timer = QTimer(self)
        self.heart_timer.setSingleShot(True)
        self.heart_timer.timeout.connect(self.hide_hearts)

        self.tip_timer = QTimer(self)
        self.tip_timer.setSingleShot(True)
        self.tip_timer.timeout.connect(
            self.reset_status
        )

        self.state_timer = QTimer(self)
        self.state_timer.setSingleShot(True)
        self.state_timer.timeout.connect(self.advance_state)

        self.transition_timer = QTimer(self)
        self.transition_timer.setSingleShot(True)
        self.transition_timer.timeout.connect(self.finish_transition)

        # This separate desktop button remains available while the pet is hidden.
        self.summon_button = QPushButton(tr(language, "召唤猫猫！！"))
        self.summon_button.setWindowFlags(
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
        )
        self.summon_button.setFixedSize(176, 52)
        self.summon_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.summon_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.summon_button.setFont(
            QFont("Microsoft YaHei UI", 11, QFont.Weight.Bold)
        )
        self._fit_button_text(self.summon_button)
        self.summon_button.setStyleSheet("""
            QPushButton {
                color: #49343c;
                background: #f8e8d0;
                border: 3px solid #60444b;
                border-radius: 8px;
                padding: 4px;
            }
            QPushButton:hover {
                background: #ffe7b8;
                border-color: #3f3038;
            }
            QPushButton:pressed { background: #e8c5bd; }
        """)
        self.summon_button.clicked.connect(self.summon)
        self.summon_button.installEventFilter(self)
        self._button_press = None

        # Drag the pet by dragging the kitten/title/status area.
        for widget in (self.cat, self.overlay, self.status):
            widget.installEventFilter(self)

        self.restore_position()
        self.move(self._safe_position(self.pos(), self.size()))
        self.summon_button.move(self.pos())
        self.enter_state(1)
        self.hide()
        self.summon_button.show()
        self.summon_button.raise_()

    @staticmethod
    def _safe_position(point, size):
        center = point + QPoint(size.width() // 2, size.height() // 2)
        screen = QApplication.screenAt(center) or QApplication.primaryScreen()
        area = screen.availableGeometry().adjusted(16, 16, -16, -16)
        return QPoint(
            max(area.left(), min(point.x(), area.right() + 1 - size.width())),
            max(area.top(), min(point.y(), area.bottom() + 1 - size.height())),
        )

    @staticmethod
    def _fit_button_text(button):
        """Reduce text size only when a translated label exceeds its fixed button."""
        font = button.font()
        while font.pointSize() > 7 and QFontMetrics(font).horizontalAdvance(button.text()) > button.width() - 14:
            font.setPointSize(font.pointSize() - 1)
        button.setFont(font)

    def open_chat_panel(self):
        if self.chat_panel.isHidden():
            self.chat_panel.show_home()
        self.chat_panel.show()
        self.chat_panel.raise_()
        self.chat_panel.activateWindow()

    def summon(self):
        self.move(self._safe_position(self.summon_button.pos(), self.size()))
        self.summon_button.hide()
        self.show()
        self.raise_()
        self.activateWindow()

    def hide_to_summon(self):
        self.move(self._safe_position(self.pos(), self.size()))
        self.save_settings()
        self.summon_button.move(self.pos())
        self.hide()
        self.summon_button.show()
        self.summon_button.raise_()

    def play_gif(self, path, rect):
        """Show one GIF while preserving its original aspect ratio."""
        if self.movie is not None:
            self.movie.stop()
            self.cat.setMovie(None)
            self.movie.deleteLater()

        self.cat.setGeometry(*rect)
        image_size = QImageReader(str(path)).size()
        if not image_size.isValid():
            raise ValueError(f"Cannot read GIF: {path}")
        scaled_size = image_size.scaled(
            QSize(rect[2], rect[3]), Qt.AspectRatioMode.KeepAspectRatio
        )
        self.movie = QMovie(str(path))
        self.movie.setScaledSize(scaled_size)
        self.cat.setMovie(self.movie)
        self.movie.start()

    def enter_state(self, state):
        self.current_state = state
        self.pending_state = None
        is_first = state == 1
        self.play_gif(STATE_GIFS[state - 1], CAT_RECT if is_first else STORY_RECT)
        scaled_size = self.movie.scaledSize()
        self.movie.setScaledSize(QSize(
            max(1, round(scaled_size.width() * IMAGE_SCALE)),
            max(1, round(scaled_size.height() * IMAGE_SCALE)),
        ))
        self.overlay.setVisible(is_first)
        for button in (self.hat_btn, self.light_btn, self.pet_btn):
            button.setVisible(is_first)
        show_sleepy_button = (
            not is_first and random.random() < SLEEPY_BUTTON_CHANCE
        )
        self.return_button.setVisible(show_sleepy_button)
        self.reset_status()

        # Draw a fresh interval only after this state's animation begins.
        self.state_duration_ms = random.randint(MIN_STATE_MS, MAX_STATE_MS)
        self.state_deadline = time.monotonic() + self.state_duration_ms / 1000
        self.state_timer.start(self.state_duration_ms)

    def advance_state(self):
        next_state = choose_next_state(self.current_state)
        if next_state > self.current_state:
            self.pending_state = next_state
            self.overlay.hide()
            self.return_button.hide()
            for button in (self.hat_btn, self.light_btn, self.pet_btn):
                button.hide()
            self.play_gif(TRANSITION_GIF, STORY_RECT)
            self.status.setText(tr(self.language, "升级中……"))
            self.transition_timer.start(TRANSITION_MS)
        else:
            self.enter_state(next_state)

    def finish_transition(self):
        self.enter_state(self.pending_state)

    def reset_status(self):
        if self.pending_state is not None:
            return
        self.status.setVisible(self.current_state == 1)
        if self.current_state == 1:
            self.status.setText(tr(self.language, "呼噜噜……"))

    def return_to_first_state(self):
        self.state_timer.stop()
        self.transition_timer.stop()
        self.heart_timer.stop()
        self.pending_state = None
        self.overlay.hearts = False
        self.overlay.update()
        self.enter_state(1)

    def save_settings(self):
        try:
            data = {
                "x": self.x(),
                "y": self.y(),
            }
            SETTINGS_PATH.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8"
            )
        except Exception:
            pass

    def restore_position(self):
        try:
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if "x" in data and "y" in data:
                self.move(int(data["x"]), int(data["y"]))
        except Exception:
            self.move(80, 100)

    def show_status(self, text):
        self.status.setText(tr(self.language, text))
        self.tip_timer.start(2300)

    def toggle_hat(self):
        self.cap = not self.cap
        self.overlay.sleep_cap = self.cap
        self.overlay.update()
        self.show_status("睡帽戴好啦！" if self.cap else "睡帽收起来啦")
        self.save_settings()

    def toggle_light(self):
        self.night = not self.night
        self.overlay.night = self.night
        self.light_btn.setText(
            f"☀\n{tr(self.language, '开灯')}" if self.night
            else f"💡\n{tr(self.language, '关灯')}"
        )
        self.overlay.update()
        self.show_status("晚安，小骑士……" if self.night else "灯光打开啦！")
        self.save_settings()

    def pet_head(self):
        self.overlay.hearts = True
        self.overlay.update()
        self.heart_timer.start(1500)
        self.show_status("喵呜！好喜欢摸摸！")

    def hide_hearts(self):
        self.overlay.hearts = False
        self.overlay.update()

    def eventFilter(self, watched, event):
        if watched is self.summon_button:
            if event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
                self._button_press = event.globalPosition().toPoint()
                self._button_origin = watched.pos()
                self._button_drag = False
            elif event.type() == QEvent.Type.MouseMove and self._button_press is not None:
                delta = event.globalPosition().toPoint() - self._button_press
                if self._button_drag or delta.manhattanLength() >= QApplication.startDragDistance():
                    self._button_drag = True
                    watched.setDown(False)
                    watched.move(self._safe_position(self._button_origin + delta, watched.size()))
                    return True
            elif event.type() == QEvent.Type.MouseButtonRelease and self._button_press is not None:
                self._button_press = None
                if self._button_drag:
                    return True
            return False

        if event.type() == QEvent.Type.MouseButtonPress:
            if event.button() == Qt.MouseButton.RightButton:
                menu = QMenu(self)
                menu.setFont(pixel_font(10))
                quit_action = menu.addAction("EXIT PET")
                chosen = menu.exec(event.globalPosition().toPoint())
                if chosen == quit_action:
                    QApplication.instance().quit()
                return True

            if event.button() == Qt.MouseButton.LeftButton:
                self.drag_offset = (
                    event.globalPosition().toPoint()
                    - self.frameGeometry().topLeft()
                )
                return True

        elif event.type() == QEvent.Type.MouseMove:
            if (
                self.drag_offset is not None
                and event.buttons() & Qt.MouseButton.LeftButton
            ):
                self.move(
                    event.globalPosition().toPoint() - self.drag_offset
                )
                return True

        elif event.type() == QEvent.Type.MouseButtonRelease:
            if self.drag_offset is not None:
                self.move(self._safe_position(self.pos(), self.size()))
            self.drag_offset = None
            return True

        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide_to_summon()
        else:
            super().keyPressEvent(event)

    def closeEvent(self, event):
        self.save_settings()
        super().closeEvent(event)


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setFont(pixel_font(10))
    picker = QDialog()
    picker.setWindowTitle("选择语言 / Choose language / 言語を選択")
    picker.setFixedSize(280, 230)
    picker.setFont(QFont("Microsoft YaHei UI", 10))
    picker.setWindowFlags(picker.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
    picker_layout = QVBoxLayout(picker)
    picker_title = QLabel("选择语言 / Choose language / 言語を選択", picker)
    picker_title.setWordWrap(True)
    picker_layout.addWidget(picker_title)
    language_group = QButtonGroup(picker)
    remembered = load_settings()["language"]
    for code, label in LANGUAGES.items():
        option = QRadioButton(label, picker)
        option.setProperty("language_code", code)
        option.setChecked(code == remembered)
        language_group.addButton(option)
        picker_layout.addWidget(option)
    continue_button = QPushButton("继续 / Continue / 続ける", picker)
    continue_button.clicked.connect(picker.accept)
    picker_layout.addWidget(continue_button)
    if picker.exec() != QDialog.DialogCode.Accepted:
        sys.exit(0)
    selected = language_group.checkedButton()
    language = selected.property("language_code") if selected else "zh"
    try:
        save_language(language)
    except Exception:
        pass
    pet = KnightKitten(language)
    app.aboutToQuit.connect(pet.chat_panel.shutdown)
    sys.exit(app.exec())
