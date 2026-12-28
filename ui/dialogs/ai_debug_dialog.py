"""AI 周报调试对话框：查看/编辑提示词、查看请求/响应。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
    QPushButton, QSplitter, QVBoxLayout, QWidget,
)

from config.i18n import I18n
from config.settings import AppSettings
from core.ai_weekly import load_default_prompt, save_custom_prompt


def show_prompt_dialog(parent: QWidget, current_prompt: str):
    """弹出可编辑窗口展示并保存当前 system prompt。

    - 编辑后点「保存」写入 config.json 的 ai.custom_prompt
    - 点「恢复默认」清空 custom_prompt，自动回填内置模板
    """
    dialog = QDialog(parent)
    dialog.setWindowTitle(I18n.tr("ai.debug.prompt_title"))
    dialog.setMinimumSize(680, 560)

    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(16, 16, 16, 16)
    layout.setSpacing(8)

    hint = QLabel(I18n.tr("ai.debug.prompt_hint"))
    hint.setObjectName("Muted")
    hint.setWordWrap(True)
    layout.addWidget(hint)

    edit = QPlainTextEdit()
    edit.setPlainText(current_prompt)
    layout.addWidget(edit, 1)

    footer = QHBoxLayout()
    footer.setSpacing(8)
    status = QLabel()
    status.setObjectName("Muted")
    footer.addWidget(status, 1)

    reset_btn = QPushButton(I18n.tr("ai.debug.prompt_reset"))
    reset_btn.setProperty("role", "ghost")
    reset_btn.clicked.connect(lambda: _on_reset(edit, status))
    footer.addWidget(reset_btn)

    save_btn = QPushButton(I18n.tr("ai.debug.prompt_save"))
    save_btn.setProperty("role", "primary")
    save_btn.clicked.connect(lambda: _on_save(edit, status))
    footer.addWidget(save_btn)

    close_btn = QPushButton(I18n.tr("config.button.close"))
    close_btn.clicked.connect(dialog.accept)
    footer.addWidget(close_btn)
    layout.addLayout(footer)

    _refresh_status(status, edit)
    dialog.exec()


def _refresh_status(status: QLabel, edit: QPlainTextEdit):
    """根据当前文本与内置默认是否一致，显示来源状态。"""
    try:
        default = load_default_prompt()
    except Exception:
        default = ""
    current = edit.toPlainText().strip()
    if not current:
        status.setText(I18n.tr("ai.debug.prompt_status_empty"))
    elif default and current == default:
        status.setText(I18n.tr("ai.debug.prompt_status_default"))
    else:
        status.setText(I18n.tr("ai.debug.prompt_status_custom"))


def _on_save(edit: QPlainTextEdit, status: QLabel):
    text = edit.toPlainText()
    if not text.strip():
        reply = QMessageBox.question(
            edit,
            I18n.tr("ai.debug.prompt_title"),
            I18n.tr("ai.debug.prompt_save_empty_confirm"),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return
    save_custom_prompt(text)
    _refresh_status(status, edit)
    status.setText(I18n.tr("ai.debug.prompt_saved"))


def _on_reset(edit: QPlainTextEdit, status: QLabel):
    reply = QMessageBox.question(
        edit,
        I18n.tr("ai.debug.prompt_title"),
        I18n.tr("ai.debug.prompt_reset_confirm"),
        QMessageBox.Yes | QMessageBox.No,
        QMessageBox.No,
    )
    if reply != QMessageBox.Yes:
        return
    try:
        default = load_default_prompt()
    except Exception as exc:
        QMessageBox.warning(edit, I18n.tr("error.title"), str(exc))
        return
    save_custom_prompt("")
    edit.setPlainText(default)
    _refresh_status(status, edit)
    status.setText(I18n.tr("ai.debug.prompt_reset_done"))


class AIDebugDialog(QDialog):
    """左右分栏展示「发给 AI 的请求」与「AI 的原始响应」。

    - 左侧：拼装好的 system + user 消息（不含 API key）
    - 右侧：AI 原始返回的 content（未做 _clean_output 处理）
    """

    def __init__(self, system_prompt: str, user_prompt: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(I18n.tr("ai.debug.title"))
        self.setMinimumSize(900, 560)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        info = QLabel(I18n.tr("ai.debug.info"))
        info.setObjectName("Muted")
        info.setWordWrap(True)
        root.addWidget(info)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setChildrenCollapsible(False)

        req_card = QWidget()
        req_layout = QVBoxLayout(req_card)
        req_layout.setContentsMargins(0, 0, 0, 0)
        req_layout.setSpacing(4)
        req_layout.addWidget(QLabel(I18n.tr("ai.debug.request_label")))
        req_edit = QPlainTextEdit()
        req_edit.setReadOnly(True)
        req_edit.setPlainText(
            f"[system]\n{system_prompt}\n\n[user]\n{user_prompt}"
        )
        req_layout.addWidget(req_edit)
        splitter.addWidget(req_card)

        resp_card = QWidget()
        resp_layout = QVBoxLayout(resp_card)
        resp_layout.setContentsMargins(0, 0, 0, 0)
        resp_layout.setSpacing(4)
        resp_layout.addWidget(QLabel(I18n.tr("ai.debug.response_label")))
        self._resp_edit = QPlainTextEdit()
        self._resp_edit.setReadOnly(True)
        resp_layout.addWidget(self._resp_edit)
        splitter.addWidget(resp_card)

        splitter.setSizes([480, 480])
        root.addWidget(splitter, 1)

        footer = QHBoxLayout()
        footer.addStretch()
        self._status_label = QLabel()
        self._status_label.setObjectName("Muted")
        footer.addWidget(self._status_label, 1)
        close_btn = QPushButton(I18n.tr("config.button.close"))
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def set_response(self, text: str):
        self._resp_edit.setPlainText(text)

    def set_error(self, message: str):
        self._resp_edit.setPlainText(f"[error]\n{message}")

    def set_status(self, text: str):
        self._status_label.setText(text)
