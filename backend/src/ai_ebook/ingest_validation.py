"""Strict validation for content pushed through the ingestion gateway.

Everything an agent submits is treated as untrusted:
- metadata must match a closed schema (unknown fields rejected)
- text fields reject control and bidi-override characters
- articles must be strict UTF-8 without control bytes
- images are identified by magic bytes, fully decoded with Pillow, and
  re-encoded, which strips EXIF/GPS metadata and any appended payload
"""

from __future__ import annotations

import io
import re
import unicodedata
import warnings
from dataclasses import dataclass
from datetime import date, datetime
from typing import Annotated, Literal

from PIL import Image, ImageOps
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SLUG_MAX = 60

MAX_ARTICLE_BYTES = 2 * 1024 * 1024
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_IMAGE_PIXELS = 60_000_000
MAX_IMAGE_SIDE = 12_000
MIN_DATE = date(2000, 1, 1)

_BIDI_CONTROLS = {chr(c) for c in (*range(0x202A, 0x202F), *range(0x2066, 0x206A), 0x200E, 0x200F)}


class SubmissionError(ValueError):
    """Rejected submission. ``status`` is the HTTP status to return."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _check_text(value: str, *, multiline: bool) -> str:
    for ch in value:
        if ch in _BIDI_CONTROLS:
            raise ValueError("bidirectional control characters are not allowed")
        if unicodedata.category(ch) == "Cc" and not (multiline and ch in "\n\r\t"):
            raise ValueError("control characters are not allowed")
    if not value.strip():
        raise ValueError("must not be blank")
    return value


def _line(value: str) -> str:
    return _check_text(value, multiline=False)


def _text(value: str) -> str:
    return _check_text(value, multiline=True)


Line = Annotated[str, AfterValidator(_line)]
Text = Annotated[str, AfterValidator(_text)]
Tag = Annotated[str, Field(min_length=1, max_length=40), AfterValidator(_line)]


class Generation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model: Annotated[Line, Field(max_length=100)] | None = None
    prompt: Annotated[Text, Field(max_length=8000)] | None = None


def _normalize_tags(tags: list[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in tags:
        t = raw.strip()
        key = t.casefold()
        if t and key not in seen:
            seen.add(key)
            cleaned.append(t)
    if not cleaned:
        raise ValueError("at least one non-blank tag is required")
    return cleaned


class _MetaBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schemaVersion: Literal[1] = 1
    title: Annotated[Line, Field(min_length=1, max_length=200)]
    tags: Annotated[list[Tag], Field(min_length=1, max_length=20), AfterValidator(_normalize_tags)]
    source: str | None = None
    createdAt: datetime | None = None
    generation: Generation | None = None


class ArticleMeta(_MetaBase):
    summary: Annotated[Line, Field(max_length=160)] | None = None


class GroupInfo(BaseModel):
    """Links multiple images into a single multi-image post (carousel/album)."""

    model_config = ConfigDict(extra="forbid")

    slug: Annotated[str, Field(min_length=1, max_length=SLUG_MAX, pattern=SLUG_RE.pattern)]
    order: int = Field(ge=1, le=50)
    total: int = Field(ge=2, le=50)

    @model_validator(mode="after")
    def _check_order(self) -> GroupInfo:
        if self.order > self.total:
            raise ValueError("group.order must be <= group.total")
        return self


class ImageMeta(_MetaBase):
    caption: Annotated[Line, Field(min_length=1, max_length=80)]
    alt: Annotated[Line, Field(min_length=1, max_length=125)]
    description: Annotated[Text, Field(min_length=1, max_length=20000)] | None = None
    group: GroupInfo | None = None

    @model_validator(mode="after")
    def _check_description(self) -> ImageMeta:
        if (self.group is None or self.group.order == 1) and self.description is None:
            raise ValueError("description is required for standalone images and the first image of a group")
        return self


def validate_slug(slug: str) -> str:
    if len(slug) > SLUG_MAX or not SLUG_RE.match(slug):
        raise SubmissionError("slug must be lowercase kebab-case (a-z, 0-9, '-') and at most 60 characters")
    return slug


def validate_date(value: date, today: date) -> date:
    if value < MIN_DATE or value > today.fromordinal(today.toordinal() + 1):
        raise SubmissionError("date must be between 2000-01-01 and tomorrow")
    return value


def validate_article_body(data: bytes) -> bytes:
    if len(data) > MAX_ARTICLE_BYTES:
        raise SubmissionError("article exceeds 2 MB", status=413)
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    try:
        text = data.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise SubmissionError("article must be valid UTF-8") from exc
    if not text.strip():
        raise SubmissionError("article is empty")
    try:
        _check_text(text, multiline=True)
    except ValueError as exc:
        raise SubmissionError(f"article contains forbidden characters: {exc}") from exc
    return text.encode("utf-8")


_MAGIC = (
    (b"\x89PNG\r\n\x1a\n", "PNG"),
    (b"\xff\xd8\xff", "JPEG"),
)
_EXT_FOR_FORMAT = {"PNG": "png", "JPEG": "jpg", "WEBP": "webp"}


def _sniff(data: bytes) -> str | None:
    for magic, fmt in _MAGIC:
        if data.startswith(magic):
            return fmt
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


@dataclass(frozen=True)
class SanitizedImage:
    data: bytes
    extension: str
    width: int
    height: int


def sanitize_image(data: bytes) -> SanitizedImage:
    """Verify an image is a real PNG/JPEG/WebP and re-encode it without metadata."""
    if len(data) > MAX_IMAGE_BYTES:
        raise SubmissionError("image exceeds 20 MB", status=413)
    sniffed = _sniff(data)
    if sniffed is None:
        raise SubmissionError("only PNG, JPEG and WebP images are accepted", status=415)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as probe:
                if probe.format != sniffed:
                    raise SubmissionError("image content does not match its format", status=415)
                width, height = probe.size
                if width > MAX_IMAGE_SIDE or height > MAX_IMAGE_SIDE or width * height > MAX_IMAGE_PIXELS:
                    raise SubmissionError("image dimensions are too large", status=413)
                probe.verify()
            with Image.open(io.BytesIO(data)) as img:
                img.load()
                if getattr(img, "n_frames", 1) > 1:
                    raise SubmissionError("animated images are not accepted", status=415)
                img = ImageOps.exif_transpose(img)
                icc = img.info.get("icc_profile")
                out = io.BytesIO()
                if sniffed == "JPEG":
                    if img.mode not in ("RGB", "L"):
                        img = img.convert("RGB")
                    img.save(out, format="JPEG", quality=95, optimize=True, icc_profile=icc)
                elif sniffed == "PNG":
                    img.save(out, format="PNG", optimize=True, icc_profile=icc)
                else:
                    img.save(out, format="WEBP", quality=95, method=6, icc_profile=icc)
                width, height = img.size
    except SubmissionError:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise SubmissionError("image dimensions are too large", status=413) from exc
    except Exception as exc:  # Pillow raises many types for corrupt input
        raise SubmissionError("image could not be decoded", status=415) from exc
    return SanitizedImage(out.getvalue(), _EXT_FOR_FORMAT[sniffed], width, height)
