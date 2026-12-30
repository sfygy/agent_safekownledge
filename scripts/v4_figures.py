"""Validate figure metadata without opening any images."""

import json
import logging
from pathlib import PureWindowsPath

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator


class Image(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    file: str = Field(min_length=1)
    page_no: int = Field(gt=0)
    caption: str
    sha256: str = Field(pattern=r"^[a-fA-F0-9]{64}$")

    @field_validator("file")
    @classmethod
    def relative_file(cls, value):
        path = PureWindowsPath(value)
        if not value.strip() or path.anchor or ".." in path.parts or ":" in value or not path.name:
            raise ValueError("expected a relative image path")
        return value


class Figure(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    chunk_id: str
    figure_number: str = Field(pattern=r"\S")
    title: str
    part: int = Field(gt=0)
    parts: int = Field(gt=0)
    images: list[Image] = Field(min_length=1)


def read_figures(path, root=None):
    figures = TypeAdapter(dict[str, Figure]).validate_json(path.read_text(encoding="utf-8-sig"))
    base = (root or path.parent).resolve(strict=True)
    if not base.is_dir():
        raise NotADirectoryError(base)
    for figure in figures.values():
        for image in figure.images:
            target = base.joinpath(*PureWindowsPath(image.file).parts).resolve()
            if not target.is_relative_to(base) or not target.is_file():
                raise ValueError(f"missing or unsafe image: {figure.chunk_id} {image.file}")
    return figures


def figure_rows(chunks, figures):
    by_id = {chunk.chunk_id: chunk for chunk in chunks}
    groups = {}
    rows = []
    for key, figure in sorted(figures.items()):
        chunk = by_id.get(key)
        if not chunk or key != figure.chunk_id or chunk.block_type.strip() != "image_index":
            raise ValueError(f"invalid image_index reference: {key}")
        group = (chunk.doc_id, figure.figure_number)
        total, seen = groups.setdefault(group, (figure.parts, set()))
        if total != figure.parts or figure.part > total or figure.part in seen:
            raise ValueError(f"invalid figure part: {key}")
        seen.add(figure.part)
        row = figure.model_dump()
        row["doc_id"] = chunk.doc_id
        row["images"] = json.dumps(row["images"], ensure_ascii=False)
        rows.append(row)
    return rows


def warn_dangling(chunks, assets):
    tables = {(c.doc_id, c.chunk_id) for c in chunks if c.block_type.strip() == "table_block"}
    images = {(row["doc_id"], row["chunk_id"]) for row in assets}
    for chunk in chunks:
        for field, targets in (("related_table_ids", tables), ("related_figure_ids", images)):
            for key in getattr(chunk, field):
                if (chunk.doc_id, key) not in targets:
                    logging.getLogger(__name__).warning(
                        "dangling %s chunk_id=%s target=%s", field, chunk.chunk_id, key
                    )
