"""Model configuration embedded in the project pane."""

from __future__ import annotations

import os

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFormLayout,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config import CoderError, save_settings, settings
from ..profiles import existing_profile, save_custom
from .style import button, label, row


class ModelForm(QWidget):
    finished = Signal(bool)

    def __init__(self, profile):
        super().__init__()
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 10, 8, 10)
        root.setSpacing(10)
        row(root, label("模型连接", "title"), None, button("", self.dismiss, "close", hint="关闭设置"))
        self.kind = QComboBox()
        try:
            self.existing = existing_profile()
        except CoderError:
            self.existing = None
        if self.existing:
            self.kind.addItem(self.existing.name, "existing")
        self.kind.addItem("自定义 · Chat Completions", "custom")
        root.addWidget(self.kind)
        self.base, self.model, self.key = QLineEdit(), QLineEdit(), QLineEdit()
        self.base.setPlaceholderText("http://127.0.0.1:8000/v1")
        self.model.setPlaceholderText("模型 ID")
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.context = QSpinBox()
        self.context.setRange(2048, 4194304)
        self.context.setSingleStep(1024)
        self.clear_key = QCheckBox("清除保存的密钥")
        self.outline = QCheckBox("提问时附项目名和过滤后的目录")
        self.base.textEdited.connect(lambda *_: self.outline.setChecked(False))
        self.model.textEdited.connect(lambda *_: self.outline.setChecked(False))
        fields = QFormLayout()
        fields.setSpacing(8)
        fields.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        for title, editor in [
            ("地址", self.base),
            ("模型", self.model),
            ("密钥", self.key),
            ("上下文", self.context),
        ]:
            fields.addRow(title, editor)
        root.addLayout(fields)
        root.addWidget(self.clear_key)
        root.addWidget(self.outline)
        self.help = label("", "muted", True)
        self.problem = label("", "warning", True)
        root.addWidget(self.help)
        root.addWidget(self.problem)
        row(root, None, button("取消", self.dismiss), button("保存连接", self.save, style="primary"))
        self.kind.setCurrentIndex(0 if profile and profile.existing else self.kind.count() - 1)
        self.kind.currentIndexChanged.connect(self.update_fields)
        self.update_fields()

    def dismiss(self):
        self.key.clear()
        self.finished.emit(False)

    def update_fields(self):
        existing = self.kind.currentData() == "existing"
        for widget in (self.model, self.base, self.context, self.key, self.clear_key, self.outline):
            widget.setEnabled(not existing)
        self.key.clear()
        self.clear_key.setChecked(False)
        self.problem.hide()
        if existing:
            p = self.existing
            self.outline.setChecked(p.trusted_local)
            self.base.setText(p.base)
            self.model.setText(p.model)
            self.context.setValue(p.context)
            self.key.setPlaceholderText("沿用已有授权")
            self.help.setText("推理档位由已有模型提供。")
        else:
            spec = settings(True).get("custom") or settings().get("custom") or {}
            self.outline.setChecked(bool(spec.get("outlineFor")))
            self.base.setText(spec.get("baseURL", ""))
            self.base.home(False)
            self.model.setText(spec.get("model", ""))
            self.context.setValue(int(spec.get("context", 8192)))
            self.key.setPlaceholderText("留空沿用原密钥" if spec.get("sealed") else "无密钥时留空")
            if os.name == "nt":
                self.help.setText("Windows 使用当前账户加密密钥。更换地址或模型时需重新输入。")
            else:
                self.key.setPlaceholderText("本次运行有效，留空沿用")
                self.clear_key.setText("清除本次密钥")
                self.help.setText("密钥仅在内存中保留。重启后需重新输入，或使用环境变量。")
        if os.environ.get("CODER_API_URL") and os.environ.get("CODER_MODEL"):
            self.problem.setText("环境变量优先于已保存的连接。")
            self.problem.show()

    def save(self):
        try:
            if self.kind.currentData() == "existing":
                save_settings(kind="existing")
            else:
                save_custom(
                    self.base.text(),
                    self.model.text(),
                    self.context.value(),
                    self.key.text().strip(),
                    self.clear_key.isChecked(),
                    outline=self.outline.isChecked(),
                )
        except (CoderError, OSError) as exc:
            self.problem.setText(str(exc))
            self.problem.show()
            return
        self.key.clear()
        self.finished.emit(True)
