"""Shared file handling for the local SEAP exports."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def dataset_directory(value: str | Path) -> Path:
    # Keep logical paths under the project even if data/processed is a symlink.
    directory = Path(os.path.abspath(Path(value).expanduser()))
    if not (directory / "procurement.duckdb").is_file():
        raise FileNotFoundError(directory / "procurement.duckdb")
    return directory


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def export_tables(connection, dataset: Path, folder: str, names: tuple[str, ...], key: str) -> list:
    """Keep the original project-relative layout. External builds use dataset-relative paths."""
    directory = dataset / folder
    in_project = dataset.is_relative_to(ROOT)
    base = ROOT if in_project else dataset
    paths = {name: directory / f"{name}.parquet" for name in names}
    relative = {name: path.relative_to(base).as_posix() for name, path in paths.items()}
    directory.mkdir(exist_ok=True)
    records = []
    # Publish only complete files after every COPY succeeds. The destination can be a linked volume.
    with TemporaryDirectory(dir=directory) as work:
        for name in names:
            temp = Path(work) / paths[name].name
            rows = connection.execute(
                f"COPY {name} TO ? (FORMAT PARQUET, COMPRESSION ZSTD)", [str(temp)]
            ).fetchone()[0]
            records.append(
                {
                    key: name,
                    "rows": rows,
                    "path": relative[name],
                    "path_base": "project" if in_project else "dataset",
                    "bytes": temp.stat().st_size,
                    "sha256": digest(temp),
                }
            )
            print(name, f"{rows:,}", flush=True)
        for path in paths.values():
            (Path(work) / path.name).replace(path)
    return records


def write_schema(connection, dataset: Path) -> None:
    rows = connection.execute(
        "SELECT sql FROM duckdb_tables() WHERE NOT internal ORDER BY table_name"
    ).fetchall()
    (dataset / "physical-schema.sql").write_text(
        "\n\n".join(sql for (sql,) in rows) + "\n", encoding="utf-8"
    )
