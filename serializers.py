"""Сериализация конфигурации в JSON, TOML, YAML и Nix, а также импорт и сохранение."""
from __future__ import annotations

import json
import os
import re
import shutil
from typing import Any

from nix_generator import generate_nix, parse_nix
from schema import OPTIONS_BY_KEY, Option

FORMATS: dict[str, str] = {"nix": ".nix", "toml": ".toml", "yaml": ".yaml", "json": ".json"}


def flatten(data: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """{'a': {'b': 1}} -> {'a.b': 1}. Списки считаются листьями."""
    out: dict[str, Any] = {}
    for key, value in data.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            out.update(flatten(value, full))
        else:
            out[full] = value
    return out


def unflatten(flat: dict[str, Any]) -> dict[str, Any]:
    """{'a.b': 1} -> {'a': {'b': 1}}."""
    root: dict[str, Any] = {}
    for key, value in flat.items():
        parts = key.split(".")
        cur = root
        for part in parts[:-1]:
            cur = cur.setdefault(part, {})
        cur[parts[-1]] = value
    return root


def to_json(nested: dict[str, Any]) -> str:
    return json.dumps(nested, ensure_ascii=False, indent=2) + "\n"


_TOML_BARE_KEY = re.compile(r"^[A-Za-z0-9_-]+$")


def _toml_key(key: str) -> str:
    return key if _TOML_BARE_KEY.match(key) else json.dumps(key, ensure_ascii=False)


def _toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        if not value:
            return "[]"
        return "[ " + ", ".join(_toml_value(v) for v in value) + " ]"
    raise TypeError(f"Type {type(value).__name__} is not supported in TOML")


def _toml_emit(table: dict[str, Any], path: list[str], out: list[str]) -> None:
    scalars = [(k, v) for k, v in table.items() if not isinstance(v, dict) and v is not None]
    subtables = [(k, v) for k, v in table.items() if isinstance(v, dict)]

    if path and scalars:
        out.append("[" + ".".join(_toml_key(p) for p in path) + "]")
    for key, value in scalars:
        out.append(f"{_toml_key(key)} = {_toml_value(value)}")
    if scalars:
        out.append("")
    for key, value in subtables:
        _toml_emit(value, path + [key], out)


def to_toml(nested: dict[str, Any]) -> str:
    out: list[str] = []
    _toml_emit(nested, [], out)
    return "\n".join(out).strip() + "\n"


_YAML_PLAIN_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_-]*$")


def _yaml_scalar(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    return json.dumps(str(value), ensure_ascii=False)


def _yaml_emit(table: dict[str, Any], indent: int, out: list[str]) -> None:
    pad = " " * indent
    for key, value in table.items():
        ykey = key if _YAML_PLAIN_KEY.match(key) else json.dumps(key, ensure_ascii=False)
        if isinstance(value, dict):
            out.append(f"{pad}{ykey}:")
            _yaml_emit(value, indent + 2, out)
        elif isinstance(value, list):
            if not value:
                out.append(f"{pad}{ykey}: []")
            else:
                out.append(f"{pad}{ykey}:")
                for item in value:
                    out.append(f"{pad}  - {_yaml_scalar(item)}")
        else:
            out.append(f"{pad}{ykey}: {_yaml_scalar(value)}")


def to_yaml(nested: dict[str, Any]) -> str:
    out: list[str] = []
    _yaml_emit(nested, 0, out)
    return "\n".join(out) + "\n"


def dump_text(values: dict[str, Any], fmt: str, extras: dict[str, Any] | None = None) -> str:
    """Formats the configuration in the chosen format. extras are kept settings."""
    if fmt == "nix":
        return generate_nix(values, extras)
    combined = dict(values)
    combined.update(extras or {})
    nested = unflatten(combined)
    if fmt == "json":
        return to_json(nested)
    if fmt == "toml":
        return to_toml(nested)
    if fmt == "yaml":
        return to_yaml(nested)
    raise ValueError(f"Unknown format: {fmt}")


def load_file(path: str) -> dict[str, Any]:
    """Читает файл конфигурации и возвращает плоский словарь {ключ: значение}."""
    ext = os.path.splitext(path)[1].lower()
    with open(path, encoding="utf-8") as handle:
        text = handle.read()

    if ext == ".nix":
        nested = parse_nix(text)
    elif ext == ".json":
        nested = json.loads(text)
    elif ext == ".toml":
        import tomllib
        nested = tomllib.loads(text)
    elif ext in (".yaml", ".yml"):
        try:
            import yaml
        except ImportError as exc:
            raise ValueError("YAML import requires PyYAML (included in shell.nix).") from exc
        nested = yaml.safe_load(text) or {}
    else:
        raise ValueError(f"Unsupported file format: {ext or '(no extension)'}")

    if not isinstance(nested, dict):
        raise ValueError("Expected a top-level object (attribute set).")
    return flatten(nested)


def coerce_value(opt: Option, raw: Any) -> Any:
    """Приводит прочитанное значение к типу опции из схемы."""
    if opt.type == "bool":
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str) and raw.lower() in ("true", "false"):
            return raw.lower() == "true"
        raise ValueError(f"expected true/false, got {raw!r}")

    if opt.type == "int":
        if isinstance(raw, bool):
            raise ValueError("expected an integer, got a boolean")
        if isinstance(raw, int):
            return raw
        if isinstance(raw, str) and re.fullmatch(r"-?\d+", raw.strip()):
            return int(raw.strip())
        raise ValueError(f"expected an integer, got {raw!r}")

    if opt.type == "list":
        if not isinstance(raw, list):
            raise ValueError(f"expected a list, got {raw!r}")
        result: list[Any] = []
        for item in raw:
            if opt.item == "pkg" and isinstance(item, str) and item.startswith("pkgs."):
                item = item[len("pkgs."):]
            if opt.item == "pkg" and not re.fullmatch(r"[A-Za-z0-9_+\-.]+", str(item)):
                raise ValueError(f"item {item!r} is an expression, not a package name")
            if opt.item == "int":
                try:
                    item = int(item)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"item {item!r} is not a number") from exc
            else:
                item = str(item)
            result.append(item)
        return result

    if raw is None:
        return ""
    return str(raw)


def coerce_flat(raw_flat: dict[str, Any]) -> tuple[dict[str, Any], list[str], list[str]]:
    """Возвращает (значения, неизвестные ключи, ошибки преобразования)."""
    values: dict[str, Any] = {}
    unknown: list[str] = []
    errors: list[str] = []
    for key, raw in raw_flat.items():
        opt = OPTIONS_BY_KEY.get(key)
        if opt is None:
            unknown.append(key)
            continue
        try:
            values[key] = coerce_value(opt, raw)
        except ValueError as exc:
            errors.append(f"{key}: {exc}")
    return values, unknown, errors


def save_with_backup(path: str, text: str) -> str | None:
    """Сохраняет текст. Если файл существует, сначала создаёт копию с расширением .bak.

    Возвращает путь к резервной копии или None, если файл был новым.
    """
    backup: str | None = None
    if os.path.exists(path):
        backup = path + ".bak"
        shutil.copy2(path, backup)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return backup
