"""
One screen's live controls on the Live tab: drop zone, playlist, transport, marquee.

Part of Stage Display Controller; main.py builds the dashboard from these.
"""

from __future__ import annotations

from i18n import tr  # noqa: E402 - the interface's language

# noqa: F401 - one import block for every module of the app
import argparse
import ctypes
from contextlib import contextmanager
import json
import os
import sys
import threading
import time

from dataclasses import dataclass
from enum import Enum
from typing import Callable, Dict, List, Optional

try:  # Windows only; the rest of the app runs without it.
    import winreg
except ImportError:  # pragma: no cover - non-Windows
    winreg = None

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QMimeData,
    QObject,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QVariantAnimation,
    QRect,
    QRectF,
    QSettings,
    QSize,
    QSizeF,
    Qt,
    QTime,
    QTimer,
    QUrl,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QGuiApplication,
    QIcon,
    QInputDevice,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QScreen,
    QShortcut,
    QTransform,
)
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QVideoSink
from PySide6.QtMultimediaWidgets import QGraphicsVideoItem
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFileDialog,
    QFontComboBox,
    QFrame,
    QGraphicsPixmapItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QScroller,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QStyle,
    QStyledItemDelegate,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from config import *  # noqa: F401,F403
from theme import *  # noqa: F401,F403
from widgets import ElidedLabel  # noqa: E402
from media import *  # noqa: F401,F403
from outputs import *  # noqa: F401,F403
from sound import *  # noqa: F401,F403

# --------------------------------------------------------------------------- #
# Drop zone
# --------------------------------------------------------------------------- #

class DropZone(QFrame):
    """
    Drag & drop target with a thumbnail of whatever is currently on that screen.

    Clicking it opens the file dialog, so the operator never has to hunt for a
    "Browse" button mid-show. Dropping several files at once fills the playlist.
    """

    filesDropped = Signal(list)
    browseRequested = Signal()

    HEIGHT = 224                  # every card's preview the same height: the columns line up
    CAPTION = 24                  # the file's name, under the picture

    def __init__(self, parent: Optional[QWidget] = None, aspect: float = 16 / 9) -> None:
        super().__init__(parent)
        self.setObjectName("dropZone")
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(self.HEIGHT)
        self.setMinimumWidth(160)
        self.setProperty("dragActive", "false")
        self.setProperty("loaded", "false")
        self._path = ""
        self._poster: Optional[QPixmap] = None
        self._remaining: Optional[int] = None      # ms left to play, shown in the corner
        self.aspect = aspect                       # the screen's own shape: 16:9, 9:16, a strip

        # A real frame arrives a moment after a video is queued.
        thumbnailer().ready.connect(self._on_poster_ready)

        self._show_empty()

    # -- appearance --------------------------------------------------------- #

    def _restyle(self) -> None:
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def _show_empty(self) -> None:
        self._path = ""
        self._poster = None
        self._remaining = None
        self.setToolTip(tr('drop media here  ·  or click to browse'))
        self.setProperty("loaded", "false")
        self._restyle()

    def set_aspect(self, aspect: float) -> None:
        self.aspect = max(0.05, aspect)
        self.update()

    def set_file(self, path: str) -> None:
        self._path = path
        self._poster = None
        if is_image(path):
            pixmap = QPixmap(path)
            if not pixmap.isNull():
                self._poster = pixmap
        else:
            self._poster = thumbnailer().cached(path)
            if self._poster is None:
                thumbnailer().request(path)          # a real frame, a moment later
        self.setToolTip(path)
        self.setProperty("loaded", "true")
        self._restyle()

    def set_remaining(self, milliseconds: Optional[int]) -> None:
        """Time left in what is playing, for the corner badge (None hides it)."""
        if milliseconds is not None:
            milliseconds = max(0, milliseconds) // 1000 * 1000
        if milliseconds != self._remaining:
            self._remaining = milliseconds
            self.update()

    def _on_poster_ready(self, path: str, pixmap: QPixmap) -> None:
        if path == self._path and not pixmap.isNull():
            self._poster = pixmap
            self.update()

    def _screen_rect(self) -> QRectF:
        """The largest rectangle of the screen's shape that fits above the caption."""
        area = QRectF(10, 10, self.width() - 20, self.height() - 20 - self.CAPTION)
        width = min(area.width(), area.height() * self.aspect)
        height = width / self.aspect
        return QRectF(area.center().x() - width / 2, area.center().y() - height / 2, width, height)

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)                  # the well and its border, from the stylesheet
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        screen = self._screen_rect()
        shape = QPainterPath()
        shape.addRoundedRect(screen, 4, 4)
        p.fillPath(shape, QColor("#000000"))
        if self._poster is not None and not self._poster.isNull():
            # cover the screen's shape, as the audience sees it filled
            pw, ph = self._poster.width(), self._poster.height()
            scale = max(screen.width() / pw, screen.height() / ph)
            sw, sh = screen.width() / scale, screen.height() / scale
            p.save()
            p.setClipPath(shape)
            p.drawPixmap(screen, self._poster, QRectF((pw - sw) / 2, (ph - sh) / 2, sw, sh))
            p.restore()
        elif self._path:
            icon = Icons.get("image" if is_image(self._path) else "video", CLR_MUTED, 30).pixmap(30, 30)
            p.drawPixmap(int(screen.center().x() - 15), int(screen.center().y() - 15), icon)
        else:
            p.setPen(QPen(QColor(CLR_EDGE_HI), 1, Qt.DashLine))
            p.setBrush(Qt.NoBrush)
            p.drawPath(shape)
            plus = Icons.get("plus", CLR_MUTED, 24).pixmap(24, 24)
            p.drawPixmap(int(screen.center().x() - 12), int(screen.center().y() - 12), plus)
        p.setPen(QPen(QColor(CLR_EDGE_HI), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(shape)

        # the name under the picture
        caption = QRectF(10, self.height() - 10 - self.CAPTION, self.width() - 20, self.CAPTION)
        font = QFont(self.font())
        font.setPixelSize(12)
        p.setFont(font)
        p.setPen(QColor(CLR_TEXT if self._path else CLR_DIM))
        text = os.path.basename(self._path) if self._path else tr('drop media here  ·  or click to browse')
        p.drawText(caption, Qt.AlignCenter, p.fontMetrics().elidedText(text, Qt.ElideMiddle, int(caption.width())))

        # the time left, big and plain in the picture's corner (beside the name on a thin strip)
        if self._remaining is not None:
            seconds = self._remaining // 1000
            label = f"-{seconds // 60:02d}:{seconds % 60:02d}" if seconds < 3600 else \
                f"-{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"
            badge_font = tabular(QFont(self.font()))
            badge_font.setPixelSize(17)
            badge_font.setBold(True)
            p.setFont(badge_font)
            width = p.fontMetrics().horizontalAdvance(label) + 16
            if screen.height() >= 44:
                box = QRectF(screen.right() - width - 6, screen.top() + 6, width, 28)
            else:
                box = QRectF(caption.right() - width, caption.top() - 2, width, 28)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, 185))
            p.drawRoundedRect(box, 6, 6)
            p.setPen(QColor("#ffffff"))
            p.drawText(box, Qt.AlignCenter, label)
        p.end()

    def clear(self) -> None:
        self._show_empty()

    # -- interaction -------------------------------------------------------- #

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.browseRequested.emit()
        event.accept()

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if urls_to_paths(event.mimeData()):
            self.setProperty("dragActive", "true")
            self._restyle()
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if urls_to_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.setProperty("dragActive", "false")
        self._restyle()
        event.accept()

    def dropEvent(self, event) -> None:  # noqa: N802
        self.setProperty("dragActive", "false")
        self._restyle()
        paths = urls_to_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        self.filesDropped.emit(paths)
        event.acceptProposedAction()


# --------------------------------------------------------------------------- #
# Playlist
# --------------------------------------------------------------------------- #

ROLE_STATE = Qt.UserRole + 1          # "playing" | "next" | ""


class PlaylistRow(QStyledItemDelegate):
    """
    One entry: its number, a grip to drag it by, the picture, the name (cut short to fit),
    how long it runs on the right - and PLAYING or NEXT, so nobody has to guess.
    """

    HEIGHT = 36

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        return QSize(option.rect.width(), self.HEIGHT)

    def paint(self, p, option, index) -> None:
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(option.rect).adjusted(1, 1, -1, -1)
        state = index.data(ROLE_STATE) or ""
        path = index.data(Qt.UserRole) or ""
        suspect = thumbnailer().is_suspect(path)
        hovered = bool(option.state & QStyle.State_MouseOver)
        if state == "playing":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(90, 169, 240, 36))
            p.drawRoundedRect(rect, 5, 5)
            p.setBrush(QColor(CLR_INFO))
            p.drawRoundedRect(QRectF(rect.left(), rect.top() + 6, 3, rect.height() - 12), 1.5, 1.5)
        elif hovered:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(CLR_HOVER))
            p.drawRoundedRect(rect, 5, 5)

        x = rect.left() + 8
        figures = tabular(QFont(option.font))
        figures.setPixelSize(12)
        p.setFont(figures)
        p.setPen(QColor(CLR_INFO if state == "playing" else CLR_DIM))
        p.drawText(QRectF(x, rect.top(), 20, rect.height()), Qt.AlignRight | Qt.AlignVCenter, str(index.row() + 1))
        x += 26
        p.setPen(Qt.NoPen)                                 # the grip: two columns of three dots
        p.setBrush(QColor(CLR_MUTED))
        for column in range(2):
            for dot in range(3):
                p.drawEllipse(QPointF(x + column * 4, rect.center().y() - 4 + dot * 4), 1.1, 1.1)
        x += 12
        icon = index.data(Qt.DecorationRole)
        if isinstance(icon, QIcon) and not icon.isNull():
            icon.paint(p, QRect(int(x), int(rect.center().y() - 12), 40, 24))
            x += 46

        # right side: the badge, then the duration
        right = rect.right() - 8
        duration = thumbnailer().duration(path) if path and not is_image(path) else 0
        if duration > 0 or is_image(path):
            text = format_time(duration) if duration > 0 else tr("image")
            p.setFont(figures)
            p.setPen(QColor(CLR_DIM))
            width = p.fontMetrics().horizontalAdvance(text)
            p.drawText(QRectF(right - width, rect.top(), width, rect.height()), Qt.AlignVCenter, text)
            right -= width + 10
        if state:
            badge = tr("PLAYING") if state == "playing" else tr("NEXT")
            small = QFont(option.font)
            small.setPixelSize(10)
            small.setBold(True)
            p.setFont(small)
            width = p.fontMetrics().horizontalAdvance(badge) + 12
            box = QRectF(right - width, rect.center().y() - 9, width, 18)
            if state == "playing":
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(CLR_INFO))
                p.drawRoundedRect(box, 9, 9)
                p.setPen(QColor("#06121f"))
            else:
                p.setPen(QPen(QColor(CLR_DIM), 1))
                p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(box, 9, 9)
            p.drawText(box, Qt.AlignCenter, badge)
            right -= width + 8

        name = QFont(option.font)
        name.setPixelSize(13)
        name.setBold(state == "playing")
        p.setFont(name)
        p.setPen(QColor(CLR_DANGER if suspect else CLR_TEXT if state == "playing" else CLR_DIM if not hovered else CLR_TEXT))
        text_rect = QRectF(x, rect.top(), max(10, right - x), rect.height())
        p.drawText(text_rect, Qt.AlignLeft | Qt.AlignVCenter,
                   p.fontMetrics().elidedText(os.path.basename(path), Qt.ElideMiddle, int(text_rect.width())))
        p.restore()


class Playlist(QListWidget):
    """
    The media prepared in advance for one output.

    Click an entry to put it on that screen immediately - that is the whole
    point during an event, when someone asks for "the next background".
    """

    itemChosen = Signal(str)
    filesAdded = Signal(list)

    ICON = QSize(44, 26)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setObjectName("playlist")
        self.setAcceptDrops(True)
        # InternalMove so the running order can be arranged before an event;
        # dropEvent still handles files dragged in from Explorer.
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setDefaultDropAction(Qt.MoveAction)
        self.setDragEnabled(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setIconSize(self.ICON)
        self.setUniformItemSizes(True)
        self.setItemDelegate(PlaylistRow(self))
        self.setMouseTracking(True)
        self.setMinimumHeight(80)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setToolTip(tr('Click an entry to put it on the screen · drag to reorder'))
        self.itemClicked.connect(self._on_item_clicked)
        self.model().rowsMoved.connect(lambda *_a: self._renumber())
        thumbnailer().ready.connect(self._on_poster_ready)
        thumbnailer().failed.connect(self._on_poster_failed)
        self._active = ""

    def paintEvent(self, event) -> None:  # noqa: N802
        super().paintEvent(event)
        if self.count():
            return
        # An empty list is where an event gets prepared, so say so.
        painter = QPainter(self.viewport())
        painter.setPen(QColor(CLR_LINE))
        painter.drawText(
            self.viewport().rect(),
            Qt.AlignCenter,
            "drop several files here\nto build the running order",
        )

    # -- content ------------------------------------------------------------ #

    def paths(self) -> List[str]:
        return [self.item(row).data(Qt.UserRole) for row in range(self.count())]

    def add_paths(self, paths: List[str], announce: bool = True) -> List[str]:
        """Append files, skipping ones already queued. Returns what was added."""
        existing = set(self.paths())
        added = []
        for path in paths:
            if not is_supported(path) or path in existing:
                continue
            item = QListWidgetItem(os.path.basename(path))
            item.setData(Qt.UserRole, path)
            item.setToolTip(path)
            item.setIcon(self._thumb_for(path))
            self.addItem(item)
            existing.add(path)
            added.append(path)
        if added:
            self._renumber()
            if announce:
                self.filesAdded.emit(added)
        return added

    def _thumb_for(self, path: str) -> QIcon:
        if is_image(path):
            pixmap = QPixmap(path)
            if not pixmap.isNull():
                return QIcon(pixmap.scaled(self.ICON, Qt.KeepAspectRatioByExpanding,
                                           Qt.SmoothTransformation))
            return Icons.get("image", CLR_MUTED, 16)

        poster = thumbnailer().cached(path)
        if poster is not None:
            return QIcon(poster.scaled(self.ICON, Qt.KeepAspectRatioByExpanding,
                                       Qt.SmoothTransformation))
        thumbnailer().request(path)
        return Icons.get("video", CLR_MUTED, 16)

    def _on_poster_ready(self, path: str, pixmap: QPixmap) -> None:
        for row in range(self.count()):
            item = self.item(row)
            if item.data(Qt.UserRole) == path:
                item.setIcon(QIcon(pixmap.scaled(self.ICON, Qt.KeepAspectRatioByExpanding,
                                                 Qt.SmoothTransformation)))
        self.viewport().update()                   # its duration is known now too

    def _on_poster_failed(self, path: str) -> None:
        """Flag a clip no frame could be read from - it will not play either."""
        for row in range(self.count()):
            item = self.item(row)
            if item.data(Qt.UserRole) == path:
                item.setIcon(Icons.get("warning", CLR_DANGER, 16))
                item.setForeground(QColor(CLR_DANGER))
                item.setToolTip(
                    tr('{0}\n\nNo frame could be read from this clip, so it will most likely not play on stage.\nConvert it to H.264 MP4 before the show.').format(path)
                )

    def _renumber(self) -> None:
        """Keep the numbers, PLAYING and NEXT in step after adds and reorders (the row draws its number)."""
        active_row = next((row for row in range(self.count())
                           if self.item(row).data(Qt.UserRole) == self._active), -1)
        upcoming = (active_row + 1) % self.count() if active_row >= 0 and self.count() > 1 else -1
        for row in range(self.count()):
            item = self.item(row)
            item.setText(os.path.basename(item.data(Qt.UserRole)))
            item.setData(ROLE_STATE, "playing" if row == active_row else "next" if row == upcoming else "")
        self.viewport().update()

    def remove_current(self) -> None:
        row = self.currentRow()
        if row >= 0:
            self.takeItem(row)
            self._renumber()

    def clear_all(self) -> None:
        self.clear()

    # -- navigation --------------------------------------------------------- #

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        self.itemChosen.emit(item.data(Qt.UserRole))

    def step(self, delta: int) -> None:
        """Move to the next/previous entry and send it, wrapping around."""
        if self.count() == 0:
            return
        row = self.currentRow()
        row = (row + delta) % self.count() if row >= 0 else (0 if delta > 0 else self.count() - 1)
        self.setCurrentRow(row)
        self.itemChosen.emit(self.item(row).data(Qt.UserRole))

    def mark_active(self, path: str) -> None:
        """Mark whichever entry is on the screen (PLAYING) and the one after it (NEXT)."""
        self._active = path
        for row in range(self.count()):
            if self.item(row).data(Qt.UserRole) == path:
                self.setCurrentRow(row)
        self._renumber()

    # -- drag & drop -------------------------------------------------------- #

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if event.source() is self:
            super().dragEnterEvent(event)
        elif urls_to_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802
        if event.source() is self:
            super().dragMoveEvent(event)
        elif urls_to_paths(event.mimeData()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802
        if event.source() is self:
            super().dropEvent(event)  # reordering within the list
            self._renumber()
            return
        paths = urls_to_paths(event.mimeData())
        if not paths:
            event.ignore()
            return
        self.add_paths(paths)
        event.acceptProposedAction()


class OutputCard(QFrame):
    """Live controls for a single output: preview, playlist, transport, volume."""

    loadRequested = Signal(str)
    queueRequested = Signal(list)
    scaleModeChanged = Signal(object)  # ScaleMode
    playRequested = Signal()
    pauseRequested = Signal()
    stopRequested = Signal()
    clearRequested = Signal()
    volumeChanged = Signal(int)
    muteChanged = Signal(bool)
    repeatChanged = Signal(bool)
    seekRequested = Signal(int)
    activated = Signal()

    def __init__(self, title: str, subtitle: str, default_mode: ScaleMode,
                 parent: Optional[QWidget] = None, aspect: float = 16 / 9) -> None:
        super().__init__(parent)
        self.setObjectName("card")
        self.setProperty("active", "false")
        self._last_dir = ""
        self._path = ""
        self._duration = 0
        self._scrubbing = False
        self._open = False

        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(13, 10, 13, 11)
        self.root.setSpacing(8)

        # --- header -------------------------------------------------------- #
        header = QHBoxLayout()
        header.setSpacing(8)
        glyph = QLabel()
        glyph.setPixmap(Icons.get("monitor", CLR_DIM, 17).pixmap(17, 17))
        header.addWidget(glyph)

        title_box = QVBoxLayout()
        title_box.setSpacing(0)
        name = QLabel(tr(title))
        name.setObjectName("cardTitle")
        hint = QLabel(tr(subtitle))
        hint.setObjectName("cardSub")
        title_box.addWidget(name)
        title_box.addWidget(hint)
        header.addLayout(title_box)
        header.addStretch(1)

        self.state_badge = QLabel(tr('CLOSED'))
        self.state_badge.setObjectName("badgeOff")
        header.addWidget(self.state_badge)
        self.root.addLayout(header)

        # --- preview: the screen's own shape, the time left in its corner ---- #
        self.zone = DropZone(aspect=aspect)
        self.zone.filesDropped.connect(self._on_files_chosen)
        self.zone.browseRequested.connect(self._on_browse)
        self.root.addWidget(self.zone)

        # --- playback position --------------------------------------------- #
        scrub_row = QHBoxLayout()
        scrub_row.setSpacing(8)
        self.scrub = QSlider(Qt.Horizontal)
        self.scrub.setObjectName("scrub")
        self.scrub.setRange(0, 0)
        self.scrub.setEnabled(False)
        self.scrub.setToolTip(tr('Playback position — drag to seek'))
        self.scrub.sliderPressed.connect(lambda: setattr(self, "_scrubbing", True))
        self.scrub.sliderReleased.connect(self._on_scrub_released)
        scrub_row.addWidget(self.scrub, 1)

        self.timecode = tabular_label(QLabel("–:––"))
        self.timecode.setObjectName("timecode")
        self.timecode.setMinimumWidth(92)
        self.timecode.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.timecode.setToolTip(tr('Elapsed / total'))
        scrub_row.addWidget(self.timecode)
        self.root.addLayout(scrub_row)

        # --- transport: big buttons; Stop and the screen's blackout set apart -- #
        transport = QHBoxLayout()
        transport.setSpacing(6)

        def big(icon_name: str, tip: str, colour: str = CLR_TEXT, name: str = "transportButton") -> QPushButton:
            button = icon_button(icon_name, tr(tip), colour, 18)
            button.setObjectName(name)
            button.setFixedSize(42, 40)
            return button

        self.prev_btn = big("prev", "Previous item in the playlist")
        play = big("play", "Play")
        play.clicked.connect(self.playRequested.emit)
        pause = big("pause", "Pause")
        pause.clicked.connect(self.pauseRequested.emit)
        self.next_btn = big("next", "Next item in the playlist")
        for button in (self.prev_btn, play, pause, self.next_btn):
            transport.addWidget(button)
        transport.addSpacing(10)
        self.repeat_btn = big("repeat", "Repeat / loop video")
        self.repeat_btn.setCheckable(True)
        self.repeat_btn.setChecked(True)  # repeat is ON by default
        self.repeat_btn.toggled.connect(self._on_repeat_toggled)
        self.repeat_btn.setIcon(Icons.get("repeat", CLR_INFO, 18))
        transport.addWidget(self.repeat_btn)
        self.mute_btn = big("volume", "Mute audio")
        self.mute_btn.setCheckable(True)
        self.mute_btn.toggled.connect(self._on_mute_toggled)
        transport.addWidget(self.mute_btn)
        transport.addStretch(1)                    # Stop well away from Play / Pause
        stop = big("stop", "Stop (rewind to first frame)", CLR_DANGER, "stopButton")
        stop.clicked.connect(self.stopRequested.emit)
        transport.addWidget(stop)
        black = big("power", "Blackout this screen", CLR_DANGER, "stopButton")
        black.clicked.connect(self._on_clear)
        transport.addWidget(black)
        self.root.addLayout(transport)

        # --- fitting and volume --------------------------------------------- #
        options = QHBoxLayout()
        options.setSpacing(8)
        self.scale_combo = QComboBox()
        for mode in ScaleMode:
            self.scale_combo.addItem(tr(mode.value), mode)
        self.scale_combo.setCurrentIndex(list(ScaleMode).index(default_mode))
        self.scale_combo.setToolTip(tr('How media is fitted to this screen'))
        self.scale_combo.currentIndexChanged.connect(
            lambda _i: self.scaleModeChanged.emit(self.scale_combo.currentData())
        )
        options.addWidget(self.scale_combo, 2)
        volume_icon = QLabel()
        volume_icon.setPixmap(Icons.get("volume", CLR_DIM, 15).pixmap(15, 15))
        options.addWidget(volume_icon)
        self.volume_slider = QSlider(Qt.Horizontal)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(80)
        self.volume_slider.setToolTip(tr('Playback volume'))
        self.volume_slider.valueChanged.connect(self.volumeChanged.emit)
        options.addWidget(self.volume_slider, 3)
        self.volume_value = tabular_label(QLabel("80%"))
        self.volume_value.setObjectName("timecode")
        self.volume_value.setMinimumWidth(38)
        self.volume_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.volume_slider.valueChanged.connect(lambda value: self.volume_value.setText(f"{value}%"))
        options.addWidget(self.volume_value)
        self.root.addLayout(options)

        # --- playlist ------------------------------------------------------ #
        queue_header = QHBoxLayout()
        queue_header.setSpacing(4)
        queue_title = QLabel(tr('Playlist'))
        queue_title.setObjectName("sectionTitle")
        queue_header.addWidget(queue_title)
        queue_header.addStretch(1)

        add_btn = icon_button("plus", tr('Add files to the playlist'), CLR_MUTED, 15)
        add_btn.setObjectName("ghost")
        add_btn.clicked.connect(self._on_add_to_queue)
        queue_header.addWidget(add_btn)

        remove_btn = icon_button("minus", tr('Remove the selected entry'), CLR_MUTED, 15)
        remove_btn.setObjectName("ghost")
        remove_btn.clicked.connect(lambda: self.playlist.remove_current())
        queue_header.addWidget(remove_btn)

        clear_btn = icon_button("trash", tr('Empty the playlist'), CLR_MUTED, 15)
        clear_btn.setObjectName("ghost")
        clear_btn.clicked.connect(self._on_clear_queue)
        queue_header.addWidget(clear_btn)
        self.root.addLayout(queue_header)

        self.playlist = Playlist()
        self.playlist.itemChosen.connect(self.loadRequested.emit)
        self.playlist.filesAdded.connect(lambda paths: self.queueRequested.emit(paths))
        self.root.addWidget(self.playlist, 1)       # every card the same: the list takes what is left

        self.prev_btn.clicked.connect(lambda: self.playlist.step(-1))
        self.next_btn.clicked.connect(lambda: self.playlist.step(1))

        self.set_output_open(False)

    # -- state -------------------------------------------------------------- #

    def set_output_open(self, is_open: bool) -> None:
        self._open = is_open
        self._refresh_badge()
        if not is_open:
            self.set_duration(0)

    def _refresh_badge(self) -> None:
        """LIVE (green, the only green on the desk) when the screen shows something; OPEN when it
        is open but black; CLOSED when there is no window."""
        if not self._open:
            text, name, tip = tr('CLOSED'), "badgeOff", tr('No output window — press OPEN OUTPUTS')
        elif self._path:
            text, name, tip = tr('LIVE'), "badgeLive", tr('On the screen now')
        else:
            text, name, tip = tr('OPEN'), "badgeReady", tr("This screen's output window is open")
        self.state_badge.setText(text)
        self.state_badge.setObjectName(name)
        self.state_badge.setToolTip(tip)
        self.state_badge.style().unpolish(self.state_badge)
        self.state_badge.style().polish(self.state_badge)

    def set_active(self, active: bool) -> None:
        """Mark the card the keyboard shortcuts act on."""
        self.setProperty("active", "true" if active else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        self.activated.emit()
        super().mousePressEvent(event)

    # -- playback position -------------------------------------------------- #

    def set_duration(self, milliseconds: int) -> None:
        self._duration = max(0, milliseconds)
        self.scrub.setEnabled(self._duration > 0)
        if self._duration == 0:
            # A zero-width range paints as a *full* bar, which reads as "playing";
            # give it a range it can actually sit empty in.
            self.scrub.setRange(0, 1)
            self.scrub.setValue(0)
            self.timecode.setText("–:––")
            self.zone.set_remaining(None)
        else:
            self.scrub.setRange(0, self._duration)
            self._update_timecode(self.scrub.value())

    def set_position(self, milliseconds: int) -> None:
        if self._scrubbing or self._duration <= 0:
            return
        self.scrub.setValue(milliseconds)
        self._update_timecode(milliseconds)

    def _update_timecode(self, position: int) -> None:
        self.timecode.setText(f"{format_time(position)} / {format_time(self._duration)}")
        self.zone.set_remaining(self._duration - position if self._duration > 0 else None)

    @Slot()
    def _on_scrub_released(self) -> None:
        self._scrubbing = False
        self.seekRequested.emit(self.scrub.value())
        self._update_timecode(self.scrub.value())

    def current_scale_mode(self) -> ScaleMode:
        return self.scale_combo.currentData()

    def set_scale_mode(self, mode: ScaleMode) -> None:
        self.scale_combo.setCurrentIndex(list(ScaleMode).index(mode))

    def current_path(self) -> str:
        return self._path

    def show_loaded(self, path: str) -> None:
        self._path = path
        self.zone.set_file(path)
        self.playlist.add_paths([path], announce=False)
        self.playlist.mark_active(path)
        self._refresh_badge()

    def reset_file(self) -> None:
        self._path = ""
        self.zone.clear()
        self.playlist.mark_active("")
        self._refresh_badge()

    def is_repeating(self) -> bool:
        return self.repeat_btn.isChecked()

    # -- slots -------------------------------------------------------------- #

    @Slot()
    def _on_browse(self) -> None:
        start = self._last_dir or os.path.dirname(self._path)
        paths, _ = QFileDialog.getOpenFileNames(self, tr('Select images or videos'), start, MEDIA_FILTER)
        if paths:
            self._on_files_chosen([os.path.normpath(p) for p in paths])

    def _on_files_chosen(self, paths: List[str]) -> None:
        """
        Queue everything that was dropped, then put the first item on screen.

        The playlist is filled before the load so the entries keep the order they
        were dropped in - loading first would append the played file last.
        """
        if not paths:
            return
        self._last_dir = os.path.dirname(paths[0])
        self.playlist.add_paths(paths, announce=False)
        self.loadRequested.emit(paths[0])

    @Slot()
    def _on_add_to_queue(self) -> None:
        start = self._last_dir or os.path.dirname(self._path)
        paths, _ = QFileDialog.getOpenFileNames(self, tr('Add to playlist'), start, MEDIA_FILTER)
        if paths:
            self._last_dir = os.path.dirname(paths[0])
            self.playlist.add_paths([os.path.normpath(p) for p in paths])

    @Slot()
    def _on_clear_queue(self) -> None:
        if self.playlist.count() == 0:
            return
        answer = QMessageBox.question(self, tr('Empty playlist'), tr('Remove every entry from this playlist?'))
        if answer == QMessageBox.Yes:
            self.playlist.clear_all()

    @Slot()
    def _on_clear(self) -> None:
        self.clearRequested.emit()      # first: an undo can still see what was there
        self.reset_file()

    @Slot(bool)
    def _on_repeat_toggled(self, enabled: bool) -> None:
        self.repeat_btn.setIcon(Icons.get("repeat", CLR_INFO if enabled else CLR_MUTED, 18))
        self.repeat_btn.setToolTip(tr('Repeat is ON') if enabled else tr('Repeat is OFF - plays once'))
        self.repeatChanged.emit(enabled)

    @Slot(bool)
    def _on_mute_toggled(self, muted: bool) -> None:
        self.mute_btn.setIcon(Icons.get("mute" if muted else "volume",
                                        CLR_INFO if muted else CLR_TEXT, 18))
        self.mute_btn.setToolTip(tr('Audio muted') if muted else tr('Mute audio'))
        self.muteChanged.emit(muted)


class TopCard(OutputCard):
    """OutputCard plus solid-colour background and the marquee controls."""

    colorRequested = Signal(QColor)
    marqueeTextChanged = Signal(str)
    marqueeFontSizeChanged = Signal(int)
    marqueeFamilyChanged = Signal(str)
    marqueeColorChanged = Signal(QColor)
    marqueeSpeedChanged = Signal(int)
    marqueeStart = Signal()
    marqueeStop = Signal()

    def __init__(self, title: str = "Top Screen", subtitle: str = "ceiling LED strip",
                 parent: Optional[QWidget] = None, aspect: float = 16 / 9) -> None:
        super().__init__(title, subtitle, ScaleMode.CROP, parent, aspect)
        self._bg_color = QColor("#101828")
        self._text_color = QColor("#ffd23f")

        # The running text lives in a bar of its own under the cards (main.py places it), so
        # the strip's card has the same shape as the others and the columns line up.
        self.marquee_bar = QFrame()
        self.marquee_bar.setObjectName("marqueeBar")
        row = QHBoxLayout(self.marquee_bar)
        row.setContentsMargins(14, 7, 14, 7)
        row.setSpacing(8)
        glyph = QLabel()
        glyph.setPixmap(Icons.get("text", CLR_DIM, 15).pixmap(15, 15))
        glyph.setToolTip(tr('Marquee'))
        row.addWidget(glyph)
        label = QLabel(tr('Marquee'))
        label.setObjectName("sectionTitle")
        row.addWidget(label)

        self.text_edit = QLineEdit()
        self.text_edit.setPlaceholderText(tr('Text to scroll across the strip…'))
        self.text_edit.textChanged.connect(self.marqueeTextChanged.emit)
        row.addWidget(self.text_edit, 4)

        start = QPushButton(tr('  Start'))
        start.setIcon(Icons.get("play", CLR_TEXT))
        start.setToolTip(tr('Start scrolling the text across the strip'))
        start.clicked.connect(self.marqueeStart.emit)
        stop = QPushButton(tr('  Stop'))
        stop.setIcon(Icons.get("stop", CLR_TEXT))
        stop.clicked.connect(self.marqueeStop.emit)
        row.addWidget(start)
        row.addWidget(stop)
        row.addSpacing(10)

        self.font_combo = QFontComboBox()
        self.font_combo.setCurrentFont(QFont("Segoe UI"))
        self.font_combo.setToolTip(tr('Marquee typeface'))
        self.font_combo.setMaximumWidth(190)
        self.font_combo.currentFontChanged.connect(
            lambda font: self.marqueeFamilyChanged.emit(font.family())
        )
        row.addWidget(self.font_combo, 1)

        self.size_spin = QSpinBox()
        self.size_spin.setRange(8, 400)
        self.size_spin.setValue(96)
        self.size_spin.setSuffix(tr(' px'))
        self.size_spin.setToolTip(tr('Text height in pixels - match it to the strip height'))
        self.size_spin.valueChanged.connect(self.marqueeFontSizeChanged.emit)
        row.addWidget(self.size_spin)

        colour_btn = icon_button("palette", tr('Marquee text colour'), CLR_DIM, 15)
        colour_btn.setObjectName("ghost")
        colour_btn.clicked.connect(self._pick_text_colour)
        row.addWidget(colour_btn)
        self.text_preview = QLabel()
        self.text_preview.setFixedSize(16, 16)
        self.text_preview.setToolTip(tr('Text colour'))
        row.addWidget(self.text_preview)
        bg_btn = icon_button("palette", tr('Solid colour background for this screen'), CLR_DIM, 15)
        bg_btn.setObjectName("ghost")
        bg_btn.clicked.connect(self._pick_background)
        row.addWidget(bg_btn)
        self.bg_preview = QLabel()
        self.bg_preview.setFixedSize(16, 16)
        self.bg_preview.setToolTip(tr('Background colour'))
        row.addWidget(self.bg_preview)
        self._update_swatch(self.text_preview, self._text_color)
        self._update_swatch(self.bg_preview, self._bg_color)

        speed_caption = QLabel(tr('Speed'))
        speed_caption.setObjectName("cardHint")
        row.addWidget(speed_caption)
        self.speed_slider = QSlider(Qt.Horizontal)
        self.speed_slider.setRange(20, 800)
        self.speed_slider.setValue(180)
        self.speed_slider.valueChanged.connect(self._on_speed)
        self.speed_slider.setMinimumWidth(90)
        row.addWidget(self.speed_slider, 1)
        self.speed_label = tabular_label(QLabel(tr('180 px/s')))
        self.speed_label.setObjectName("cardHint")
        self.speed_label.setMinimumWidth(62)
        row.addWidget(self.speed_label)

    # -- helpers ------------------------------------------------------------ #

    @staticmethod
    def _update_swatch(label: QLabel, colour: QColor) -> None:
        label.setStyleSheet(
            f"background-color: {colour.name()}; border: 1px solid {CLR_LINE}; border-radius: 4px;"
        )

    @Slot()
    def _pick_background(self) -> None:
        colour = QColorDialog.getColor(self._bg_color, self, tr("Top screen background colour"))
        if colour.isValid():
            self._bg_color = colour
            self._update_swatch(self.bg_preview, colour)
            self.reset_file()
            self.colorRequested.emit(colour)

    @Slot()
    def _pick_text_colour(self) -> None:
        colour = QColorDialog.getColor(self._text_color, self, "Marquee text colour")
        if colour.isValid():
            self._text_color = colour
            self._update_swatch(self.text_preview, colour)
            self.marqueeColorChanged.emit(colour)

    @Slot(int)
    def _on_speed(self, value: int) -> None:
        self.speed_label.setText(tr('{0} px/s').format(value))
        self.marqueeSpeedChanged.emit(value)

    # -- preset access ------------------------------------------------------ #

    def marquee_state(self) -> dict:
        return {
            "text": self.text_edit.text(),
            "family": self.font_combo.currentFont().family(),
            "size": self.size_spin.value(),
            "colour": self._text_color.name(),
            "speed": self.speed_slider.value(),
        }

    def apply_marquee_state(self, data: dict) -> None:
        self.text_edit.setText(data.get("text", ""))
        family = data.get("family")
        if family:
            self.font_combo.setCurrentFont(QFont(family))
        self.size_spin.setValue(int(data.get("size", 96)))
        self._text_color = QColor(data.get("colour", "#ffd23f"))
        self._update_swatch(self.text_preview, self._text_color)
        self.marqueeColorChanged.emit(self._text_color)
        self.speed_slider.setValue(int(data.get("speed", 180)))

    def background_colour(self) -> QColor:
        return self._bg_color

    def set_background_colour_value(self, colour: QColor) -> None:
        self._bg_color = colour
        self._update_swatch(self.bg_preview, colour)
