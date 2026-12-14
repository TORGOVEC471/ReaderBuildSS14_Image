from functools import lru_cache
from pathlib import Path
import json
import sqlite3
import yaml
from logger import logger
from config import BASE_DIR

# --- 1. Быстрый кастомный SafeLoader с откатом на стандартный ---
try:
    from yaml import CSafeLoader as YamlSafeLoader
except ImportError:
    from yaml import SafeLoader as YamlSafeLoader


class SS14YamlLoader(YamlSafeLoader):
    pass


def ignore_unknown_tags(loader, tag_suffix, node):
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node)
    elif isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node)
    return loader.construct_scalar(node)


SS14YamlLoader.add_multi_constructor('!', ignore_unknown_tags)


# --- 2. Вспомогательные функции ---

def process_layers(raw_layers, default_sprite, breed_color=None):
    """Обрабатывает массив слоев, подставляя общий sprite и цвет мутации слайма."""
    if not raw_layers:
        return []

    processed = []
    for layer in raw_layers:
        if isinstance(layer, dict):
            layer_copy = layer.copy()

            # Обычная картинка вместо RSI (texture: Interface/Actions/x.png):
            # для рендерера это "папка + state", где state = имя файла без .png
            texture = layer_copy.get('texture')
            if (isinstance(texture, str) and texture.lower().endswith('.png')
                    and not layer_copy.get('sprite') and not layer_copy.get('state')):
                folder, _, name = texture.rpartition('/')
                if folder:
                    layer_copy['sprite'] = folder
                    layer_copy['state'] = name[:-4]

            if not layer_copy.get('sprite') and default_sprite:
                layer_copy['sprite'] = default_sprite

            if isinstance(layer_copy.get('state'), bool):
                layer_copy['state'] = "on" if layer_copy['state'] else "off"

            if breed_color:
                layer_copy['color'] = breed_color

            processed.append(layer_copy)
        elif isinstance(layer, str):
            layer_entry = {
                'sprite': default_sprite,
                'state': layer
            }
            if breed_color:
                layer_entry['color'] = breed_color
            processed.append(layer_entry)
    return processed


# Увеличивается, когда в кэш начинают попадать новые данные: старый кэш пересобирается
CACHE_VERSION = 2


def deep_merge(base, override):
    """Объединяет словари так же, как наследование прототипов: значения override важнее."""
    result = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def apply_organs(layers, organs):
    """Заполняет пустые слои тела частями тела: так игра собирает гуманоидов при спавне.

    organs: список (слой, данные спрайта, цвет). Возвращает True, если что-то подставлено.
    """
    assembled = False
    for layer_key, data, color in organs:
        for layer in layers:
            if layer_key in (layer.get('map') or []):
                layer.update({k: data[k] for k in ('sprite', 'state', 'color') if data.get(k)})
                if color and not data.get('color'):
                    layer['color'] = color
                assembled = True
                break
    return assembled


def extract_sprite_and_layers(entity_dict):
    """Извлекает отдельно данные для Sprite, Icon и мутации слайма (Slime.breed)."""
    components = entity_dict.get('components', [])

    if isinstance(components, dict):
        comp_list = [
            {**comp_data, 'type': comp_name}
            for comp_name, comp_data in components.items()
            if isinstance(comp_data, dict)
        ]
    elif isinstance(components, list):
        comp_list = components
    else:
        comp_list = []

    local_sprite = None
    local_state = None
    local_layers = []
    local_color = None
    local_breed = None

    local_icon_sprite = None
    local_icon_state = None

    for comp in comp_list:
        if not isinstance(comp, dict):
            continue

        comp_type = comp.get('type')

        if comp_type == 'Sprite':
            if comp.get('sprite'):
                local_sprite = comp.get('sprite')
            if comp.get('state'):
                local_state = comp.get('state')
            elif comp.get('icon'):
                local_state = comp.get('icon')
            if comp.get('color'):
                local_color = comp.get('color')

            layers = comp.get('layers')
            if isinstance(layers, list) and layers:
                local_layers = layers
                if not local_state:
                    first_layer = local_layers[0]
                    if isinstance(first_layer, dict):
                        local_state = first_layer.get('state')
                    elif isinstance(first_layer, str):
                        local_state = first_layer

        elif comp_type == 'Icon':
            if comp.get('sprite'):
                local_icon_sprite = comp.get('sprite')
            if comp.get('state'):
                local_icon_state = comp.get('state')

        elif comp_type == 'LightBulb':
            if comp.get('color'):
                local_color = comp.get('color')

        elif comp_type == 'Slime':
            if comp.get('breed'):
                local_breed = comp.get('breed')

    return (
        local_sprite,
        local_state,
        local_layers,
        local_icon_sprite,
        local_icon_state,
        local_color,
        local_breed,
    )


def parse_suffixes(raw_suffix):
    """Безопасно парсит суффиксы сущности."""
    if isinstance(raw_suffix, str):
        return [s.strip().strip('"\'') for s in raw_suffix.split(',') if s.strip()]
    elif isinstance(raw_suffix, list):
        return [str(s).strip() for s in raw_suffix if s]
    return []


# --- 3. Главная функция обработки прототипов с SQLite и инкрементальностью по mtime ---

def process_prototypes(directory_path, db_path=None, build_id="default"):
    root_dir = Path(directory_path)

    if db_path is None:
        db_path = BASE_DIR / "prototypes_cache.db"
    else:
        db_path = Path(db_path)

    db_path.parent.mkdir(parents=True, exist_ok=True)

    build_id = f"{build_id}:{CACHE_VERSION}"
    db_conn = sqlite3.connect(db_path)
    cursor = db_conn.cursor()

    cursor.execute("PRAGMA foreign_keys = ON;")

    # 1. Создаем таблицы для сущностей и для мутаций (breed -> slimeColor)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS metadata (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS files (
            file_path TEXT PRIMARY KEY,
            mtime REAL
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS entities (
            entity_id TEXT PRIMARY KEY,
            file_path TEXT,
            raw_data TEXT,
            FOREIGN KEY(file_path) REFERENCES files(file_path) ON DELETE CASCADE
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS breeds (
            breed_id TEXT PRIMARY KEY,
            file_path TEXT,
            slime_color TEXT,
            FOREIGN KEY(file_path) REFERENCES files(file_path) ON DELETE CASCADE
        )
    """)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS species (
            species_id TEXT PRIMARY KEY,
            file_path TEXT,
            skin_color TEXT,
            FOREIGN KEY(file_path) REFERENCES files(file_path) ON DELETE CASCADE
        )
    """)
    db_conn.commit()

    # 2. Проверяем текущий билд
    cursor.execute("SELECT value FROM metadata WHERE key = 'current_build'")
    row = cursor.fetchone()
    stored_build = row[0] if row else None

    if stored_build != build_id:
        cursor.execute("DELETE FROM species")
        cursor.execute("DELETE FROM breeds")
        cursor.execute("DELETE FROM entities")
        cursor.execute("DELETE FROM files")
        cursor.execute("INSERT OR REPLACE INTO metadata (key, value) VALUES ('current_build', ?)", (build_id,))
        db_conn.commit()
    elif not stored_build:
        cursor.execute("INSERT OR REPLACE INTO metadata (key, value) VALUES ('current_build', ?)", (build_id,))
        db_conn.commit()

    current_files = {}
    for file_path in root_dir.rglob('*.yml'):
        try:
            current_files[str(file_path)] = file_path.stat().st_mtime
        except OSError as e:
            logger.error(f"Не удалось получить mtime файла {file_path}: {e}")

    cursor.execute("SELECT file_path, mtime FROM files")
    cached_files = {row[0]: row[1] for row in cursor.fetchall()}

    active_file_paths = set(current_files.keys())
    cached_file_paths = set(cached_files.keys())

    deleted_files = cached_file_paths - active_file_paths
    if deleted_files:
        cursor.executemany("DELETE FROM files WHERE file_path = ?", [(f,) for f in deleted_files])
        db_conn.commit()

    files_to_parse = [
        f_path for f_path, mtime in current_files.items()
        if f_path not in cached_files or cached_files[f_path] != mtime
    ]

    # ЭТАП 1: Инкрементальный парсинг (только измененные/новые файлы)
    for file_path_str in files_to_parse:
        file_path = Path(file_path_str)
        try:
            cursor.execute(
                "INSERT OR REPLACE INTO files (file_path, mtime) VALUES (?, ?)",
                (file_path_str, current_files[file_path_str])
            )

            cursor.execute("DELETE FROM entities WHERE file_path = ?", (file_path_str,))
            cursor.execute("DELETE FROM breeds WHERE file_path = ?", (file_path_str,))
            cursor.execute("DELETE FROM species WHERE file_path = ?", (file_path_str,))

            with open(file_path, 'r', encoding='utf-8-sig') as f:
                content = yaml.load(f, Loader=SS14YamlLoader)
                if not isinstance(content, list):
                    logger.debug(f"Файл {file_path_str} пропущен: содержимое не является списком.")
                    db_conn.commit()
                    continue

                entities_to_insert = []
                breeds_to_insert = []

                for item in content:
                    if not isinstance(item, dict):
                        continue

                    item_type = item.get('type')
                    item_id = item.get('id')

                    if item_type == 'entity' and item_id:
                        entities_to_insert.append((
                            item_id,
                            file_path_str,
                            json.dumps(item, ensure_ascii=False)
                        ))
                    elif item_type == 'species' and item_id and item.get('defaultSkinTone'):
                        cursor.execute(
                            "INSERT OR REPLACE INTO species (species_id, file_path, skin_color) VALUES (?, ?, ?)",
                            (item_id, file_path_str, str(item['defaultSkinTone']))
                        )
                    elif item_type == 'breed' and item_id:
                        slime_color = item.get('slimeColor')
                        if slime_color:
                            breeds_to_insert.append((
                                item_id,
                                file_path_str,
                                str(slime_color)
                            ))

                if entities_to_insert:
                    cursor.executemany(
                        "INSERT OR REPLACE INTO entities (entity_id, file_path, raw_data) VALUES (?, ?, ?)",
                        entities_to_insert
                    )

                if breeds_to_insert:
                    cursor.executemany(
                        "INSERT OR REPLACE INTO breeds (breed_id, file_path, slime_color) VALUES (?, ?, ?)",
                        breeds_to_insert
                    )

            db_conn.commit()
        except Exception as e:
            logger.error(f"Ошибка при чтении файла {file_path_str}: {e}")
            db_conn.rollback()

    # Загружаем актуальную базу сущностей и мутаций в память
    cursor.execute("SELECT entity_id, file_path, raw_data FROM entities")
    entities_db = {
        row[0]: {
            'file': row[1],
            'raw': json.loads(row[2])
        }
        for row in cursor.fetchall()
    }

    cursor.execute("SELECT breed_id, slime_color FROM breeds")
    breed_colors = {row[0]: row[1] for row in cursor.fetchall()}

    cursor.execute("SELECT species_id, skin_color FROM species")
    skin_colors = {row[0]: row[1] for row in cursor.fetchall()}

    db_conn.close()

    @lru_cache(maxsize=None)
    def get_ancestor_chain(entity_id, visited=frozenset()):
        if entity_id not in entities_db or entity_id in visited:
            return []

        entity_data = entities_db[entity_id]['raw']
        parents = entity_data.get('parent')
        chain = []

        new_visited = visited | {entity_id}

        if parents:
            if isinstance(parents, str):
                parents = [parents]
            elif isinstance(parents, list):
                parents = [str(p) for p in parents if p]

            for parent_id in parents:
                chain.extend(get_ancestor_chain(parent_id, new_visited))

        chain.append(entity_id)
        return chain

    @lru_cache(maxsize=None)
    def merged_component(entity_id, comp_type, visited=frozenset()):
        """Компонент со всеми унаследованными полями (первый родитель важнее следующих)."""
        if entity_id not in entities_db or entity_id in visited:
            return {}
        raw = entities_db[entity_id]['raw']
        parents = raw.get('parent') or []
        if isinstance(parents, str):
            parents = [parents]

        result = {}
        for parent_id in reversed(parents):
            result = deep_merge(result, merged_component(str(parent_id), comp_type, visited | {entity_id}))
        for comp in raw.get('components') or []:
            if isinstance(comp, dict) and comp.get('type') == comp_type:
                result = deep_merge(result, comp)
        return result

    def body_organs(entity_id):
        organ_ids = merged_component(entity_id, 'InitialBody').get('organs') or {}
        species = merged_component(entity_id, 'HumanoidProfile').get('species')
        organs = []
        for organ_id in organ_ids.values():
            visual = merged_component(organ_id, 'VisualOrgan')
            layer_key, data = visual.get('layer'), visual.get('data') or {}
            if not (layer_key and data.get('sprite') and data.get('state')):
                continue
            if str(layer_key).endswith('.Eyes'):
                color = '#000000'  # цвет глаз по умолчанию
            elif merged_component(organ_id, 'VisualOrganMarkings'):
                color = skin_colors.get(species)  # кожа: только внешние части тела
            else:
                color = None
            organs.append((layer_key, data, color))
        return organs

    @lru_cache(maxsize=None)
    def resolve_entity_sprite_and_layers(entity_id):
        raw_chain = get_ancestor_chain(entity_id)
        if not raw_chain:
            return None, None, [], None, None, None

        dedup_chain = list(dict.fromkeys(raw_chain))

        final_sprite = None
        final_state = None
        final_layers = []
        final_color = None
        final_breed = None

        final_icon_sprite = None
        final_icon_state = None

        for eid in dedup_chain:
            entity_data = entities_db[eid]['raw']
            (
                local_sprite,
                local_state,
                local_layers,
                local_icon_sprite_local,
                local_icon_state_local,
                local_color,
                local_breed,
            ) = extract_sprite_and_layers(entity_data)

            if local_sprite:
                final_sprite = local_sprite
            if local_state:
                final_state = local_state
            if local_layers:
                final_layers = local_layers
            if local_color:
                final_color = local_color
            if local_breed:
                final_breed = local_breed

            if local_icon_sprite_local:
                final_icon_sprite = local_icon_sprite_local
            if local_icon_state_local:
                final_icon_state = local_icon_state_local

        resolved_breed_color = None
        if final_breed and final_breed in breed_colors:
            resolved_breed_color = breed_colors[final_breed]
            final_color = resolved_breed_color

        processed_layers = process_layers(final_layers, final_sprite, breed_color=resolved_breed_color)

        if not processed_layers and final_state:
            layer_entry = {
                'sprite': final_sprite,
                'state': final_state
            }
            if resolved_breed_color:
                layer_entry['color'] = resolved_breed_color
            processed_layers = [layer_entry]

        assembled = apply_organs(processed_layers, body_organs(entity_id))
        own_sprite = final_sprite

        # Путь к RSI может быть указан не в самом Sprite, а внутри слоя
        # (так описаны, например, пауки). Тогда берём его из первого видимого
        # слоя, иначе writer_data отбросит сущность как "без спрайта".
        # Скрытые слои (наручники у гуманоидов) не годятся.
        if not final_sprite or assembled:
            visible = [l for l in processed_layers if l.get('visible', True) and l.get('sprite')]
            primary = next((l for l in visible if l.get('state')), None) or next(iter(visible), None)
            if primary:
                final_sprite = primary['sprite']
                final_state = primary.get('state') or final_state

        # Слои без state здесь пустые (одежда и т.п.); рендер иначе нарисовал бы
        # на их месте копию основного стейта
        if assembled or not own_sprite:
            processed_layers = [l for l in processed_layers if l.get('state')]

        return final_sprite, final_state, processed_layers, final_icon_sprite, final_icon_state, final_color

    # --- ЭТАП 2: Сборка результатов ---
    results = {}
    for entity_id, info in entities_db.items():
        file_name = info['file']
        raw_entity = info['raw']
        is_abstract = bool(raw_entity.get('abstract', False))

        chain = get_ancestor_chain(entity_id)
        sprite_path, sprite_state, layers, icon_sprite, icon_state, color = resolve_entity_sprite_and_layers(entity_id)

        if is_abstract and not sprite_path and not layers:
            continue

        if file_name not in results:
            results[file_name] = []

        results[file_name].append({
            'id': entity_id,
            'abstract': is_abstract,
            'suffix': parse_suffixes(raw_entity.get('suffix')),
            'sprite': sprite_path,
            'state': sprite_state,
            'layers': layers,
            'color': color,
            'parent': raw_entity.get('parent'),
            'parents_chain': chain[:-1] if chain else []
        })

    return results