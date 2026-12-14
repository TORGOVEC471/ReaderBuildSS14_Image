"""Редактор слоёв элемента сцены (те же возможности, что в просмотрщике)."""
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QSpinBox, QVBoxLayout, QWidget
)

from img_tools.sprite_processor import SpriteLayerProcessor

DIRECTIONS = {
    4: ["South (лицо)", "North (зад)", "East (правый профиль)", "West (левый профиль)"],
    8: ["South (лицо)", "South-East", "East (правый профиль)", "North-East",
        "North (зад)", "North-West", "West (левый профиль)", "South-West"],
}


def direction_names(count: int) -> list:
    return DIRECTIONS.get(count) or [str(d) for d in range(count)]


def layer_info(item: dict, layer: dict, state: str) -> tuple[int, int]:
    """(кадров, направлений) у слоя."""
    base = SpriteLayerProcessor.get_base_textures_path(item)
    lfile, resolved = SpriteLayerProcessor.resolve_layer_file(item, layer, base, state)
    if not lfile:
        return 1, 1
    size = item.get("size") or {}
    frames, directions, _, _ = SpriteLayerProcessor.parse_meta_and_frames(
        lfile, lfile.parent, resolved, size.get("x", 32) or 32, size.get("y", 32) or 32)
    return max(1, frames), max(1, directions)


class SubLayersDialog(QDialog):
    """Изменяет layer_data["item"]["layers"] (это личная копия элемента сцены)."""
    def __init__(self, layer_data: dict, on_change, parent=None):
        super().__init__(parent)
        self.data = layer_data
        self.item = layer_data["item"]
        self.on_change = on_change
        self.setWindowTitle(f"Слои: {self.item.get('id', 'Элемент')}")
        self.resize(640, 500)

        # У элемента без слоёв есть один неявный слой: делаем его явным
        if not self.item.get("layers"):
            self.item["layers"] = [{}]
        self.layers = self.item["layers"]

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("<b>Все слои (Сторона):</b>"))
        self.all_dirs = QComboBox()
        top.addWidget(self.all_dirs)
        btn_all = QPushButton("Применить")
        btn_all.clicked.connect(self.apply_direction_to_all)
        top.addWidget(btn_all)
        layout.addLayout(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        layout.addWidget(self.scroll)

        bottom = QHBoxLayout()
        self.new_state = QComboBox()
        self.new_state.addItems(self.item.get("states") or [self.item.get("state") or "default"])
        bottom.addWidget(self.new_state)
        btn_add = QPushButton("➕ Добавить слой")
        btn_add.clicked.connect(self.add_layer)
        bottom.addWidget(btn_add)
        layout.addLayout(bottom)

        self.rebuild()

    def rebuild(self):
        body = QWidget()
        rows = QVBoxLayout(body)
        max_directions = 1

        for i, layer in enumerate(self.layers):
            frames, directions = layer_info(self.item, layer, self.data["state"])
            max_directions = max(max_directions, directions)

            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(4, 2, 4, 2)

            maps = layer.get("map") or [f"Слой {i + 1}"]
            name = str(maps[0]).split(".")[-1]
            state = layer.get("state") or self.data["state"]
            check = QCheckBox(f"{name} ({state})")
            check.setChecked(bool(layer.get("visible", True) and layer.get("enabled", True)))
            check.toggled.connect(lambda on, idx=i: self.update_layer(idx, visible=on, enabled=on))
            h.addWidget(check, 1)

            if directions > 1:
                h.addWidget(QLabel("Сторона:"))
                combo = QComboBox()
                combo.addItems(direction_names(directions))
                combo.setCurrentIndex(layer.get("direction", self.data.get("direction", 0)) % directions)
                combo.currentIndexChanged.connect(lambda d, idx=i: self.update_layer(idx, direction=d))
                h.addWidget(combo)

            if frames > 1:
                h.addWidget(QLabel("Кадр:"))
                spin = QSpinBox()
                spin.setRange(0, frames - 1)
                spin.setValue(layer.get("frame", self.data.get("frame", 0)) % frames)
                spin.valueChanged.connect(lambda f, idx=i: self.update_layer(idx, frame=f))
                h.addWidget(spin)

            for text, tip, step in (("⬆", "Выше в списке (рисуется раньше)", -1),
                                    ("⬇", "Ниже в списке (рисуется поверх)", 1)):
                button = QPushButton(text)
                button.setFixedWidth(28)
                button.setToolTip(tip)
                button.setEnabled(0 <= i + step < len(self.layers))
                button.clicked.connect(lambda _, idx=i, s=step: self.move_layer(idx, s))
                h.addWidget(button)

            delete = QPushButton("❌")
            delete.setFixedWidth(28)
            delete.setToolTip("Удалить слой")
            delete.setEnabled(len(self.layers) > 1)
            delete.clicked.connect(lambda _, idx=i: self.delete_layer(idx))
            h.addWidget(delete)
            rows.addWidget(row)

        rows.addStretch()
        self.scroll.setWidget(body)  # прежний виджет Qt удалит сам

        self.all_dirs.clear()
        self.all_dirs.addItems(direction_names(max_directions))

    def update_layer(self, index: int, **values):
        self.layers[index].update(values)
        self.on_change()

    def apply_direction_to_all(self):
        direction = self.all_dirs.currentIndex()
        for layer in self.layers:
            if direction < layer_info(self.item, layer, self.data["state"])[1]:
                layer["direction"] = direction
        self.rebuild()
        self.on_change()

    def add_layer(self):
        self.layers.append({"state": self.new_state.currentText()})
        self.rebuild()
        self.on_change()

    def move_layer(self, index: int, step: int):
        other = index + step
        self.layers[index], self.layers[other] = self.layers[other], self.layers[index]
        self.rebuild()
        self.on_change()

    def delete_layer(self, index: int):
        del self.layers[index]
        self.rebuild()
        self.on_change()
