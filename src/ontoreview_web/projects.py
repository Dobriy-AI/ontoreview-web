"""A project is an explicit list of local files. The API never expands user ZIPs."""

import re
from hashlib import sha256
from pathlib import PurePosixPath
from unicodedata import normalize
from zipfile import ZIP_STORED, ZipFile, ZipInfo

from pydantic import Field, ValidationError

from .contracts import FORMATS, MAX_INPUT
from .options import Options

MAX_FILES = 20
MAX_MANIFEST = 32768
MAX_QUESTIONS = 128 * 1024
MANIFEST = "ontoreview-project.json"
RDF = {ext for ext, fmt in FORMATS.items() if fmt != "linkml"}
QUESTIONS = {".yaml", ".yml", ".json", ".csv", ".tsv", ".rq", ".sparql"}


class ProjectError(ValueError):
    """Only these bounded messages may cross the worker boundary."""


class Member(Options):
    path: str = Field(min_length=1, max_length=240)
    size: int = Field(gt=0, le=MAX_INPUT)
    iri: str = Field(default="", max_length=1024)


class Manifest(Options):
    root: str
    files: list[Member] = Field(min_length=1, max_length=MAX_FILES)
    questions: str = ""
    collection: bool = False

    @classmethod
    def parse(cls, raw):
        if len(raw) > MAX_MANIFEST:
            raise ProjectError(
                "The project manifest is too large. Shorten file paths or import IRIs."
            )
        try:
            manifest = cls.model_validate_json(raw)
        except ValidationError:
            raise ProjectError(
                "Choose up to 20 nonempty project files and a root ontology."
            ) from None
        paths = set()
        aliases = set()
        for item in manifest.files:
            path = item.path
            parts = path.split("/")
            if (
                len(parts) > 10
                or len(path.encode()) > 240
                or any(
                    not part
                    or part.startswith(".")
                    or part != part.strip()
                    or part.endswith(".")
                    or re.search(r'[\\:\x00-\x1f\x7f?#%<>"|*]', part)
                    for part in parts
                )
                or parts[-1].lower() in {"catalog-v001.xml", MANIFEST}
            ):
                raise ProjectError(
                    "Use simple relative paths without hidden files, catalogs or traversal."
                )
            key = normalize("NFC", path).casefold()
            if any(key == p or key.startswith(p + "/") or p.startswith(key + "/") for p in paths):
                raise ProjectError(
                    "Duplicate or overlapping project paths. Give each file a unique name."
                )
            paths.add(key)
            ext = PurePosixPath(path).suffix.lower()
            if path == manifest.questions:
                if ext not in QUESTIONS or item.iri or item.size > MAX_QUESTIONS:
                    raise ProjectError("Choose one competency question file of at most 128 KiB.")
            elif ext not in RDF:
                raise ProjectError("Choose RDF files for the root and local ontologies.")
            if item.iri:
                if not re.fullmatch(r'(?:https?://|urn:)[^\s<>"\\]+', item.iri):
                    raise ProjectError("Use an absolute HTTP, HTTPS or URN import identifier.")
                if item.iri in aliases:
                    raise ProjectError("An import IRI can only identify one file.")
                aliases.add(item.iri)
        names = {m.path for m in manifest.files}
        if manifest.root not in names or manifest.root == manifest.questions:
            raise ProjectError("Select a root ontology from the project.")
        if manifest.questions and manifest.questions not in names:
            raise ProjectError("The selected question file is missing.")
        if sum(m.size for m in manifest.files) > MAX_INPUT:
            raise ProjectError("Project files exceed the combined upload limit.")
        return manifest

    def write(self, target, read):
        raw = self.model_dump_json().encode()
        if len(raw) > MAX_MANIFEST:
            raise ProjectError("The project manifest is too large.")
        with ZipFile(target, "w", compression=ZIP_STORED) as archive:
            archive.writestr(ZipInfo(MANIFEST), raw)
            for item in self.files:
                data = read(item)
                if len(data) != item.size:
                    raise ProjectError("The project file sizes changed. Select the ZIP again.")
                archive.writestr(ZipInfo(item.path), data)


def store_project(file, limit):
    """Receive one UTF-8 manifest line followed by exactly the selected raw bytes."""
    from io import BytesIO

    header = file.readline(MAX_MANIFEST + 1)
    if not header.endswith(b"\n"):
        raise ProjectError("Missing or incomplete project manifest.")
    manifest = Manifest.parse(header)
    output = BytesIO()
    manifest.write(output, lambda item: file.read(item.size))
    if file.read(1):
        raise ProjectError("The upload contains data outside the manifest.")
    size = output.tell()
    if size > limit:
        raise ProjectError("The project including its manifest exceeds the upload limit.")
    digest = sha256(output.getbuffer()).hexdigest()
    file.seek(0)
    file.write(output.getbuffer())
    file.truncate()
    file.seek(0)
    return size, digest


def unpack(source, folder):
    """Revalidate the server snapshot inside the isolated worker."""
    with ZipFile(source) as archive:
        entries = archive.infolist()
        if (
            not entries
            or len(entries) > MAX_FILES + 1
            or any(x.compress_type != ZIP_STORED or x.compress_size != x.file_size for x in entries)
            or entries[0].filename != MANIFEST
            or entries[0].file_size > MAX_MANIFEST
        ):
            raise ProjectError("Invalid local project snapshot.")
        manifest = Manifest.parse(archive.read(entries[0]))
        if len(entries) != len(manifest.files) + 1:
            raise ProjectError("The files do not match the project manifest.")
        folder.mkdir()
        for item, info in zip(manifest.files, entries[1:], strict=True):
            if item.path != info.filename or info.file_size != item.size:
                raise ProjectError("The files do not match the project manifest.")
            path = folder / item.path
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("xb") as file:
                file.write(archive.read(info))
    return manifest
