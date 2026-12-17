"""Versioned CourseRAG labels and portable source coordinates."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
import re
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from enterprise_rag.core.citations import Answer, Evidence
from enterprise_rag.core.documents import PARSER_PROFILE_ID, ParsedDocument, parse_document

Group = Literal["A", "B", "C", "D"]
Refusal = Literal["no_answer", "conflict", "expired", "partial"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Span(StrictModel):
    document: str
    unit: str
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str | None = None

    @model_validator(mode="after")
    def ordered(self):
        if self.start >= self.end:
            raise ValueError("Invalid half-open span")
        return self


class Fact(StrictModel):
    id: str
    patterns: list[str] = Field(min_length=1)
    forbidden: list[str] = Field(default_factory=list)
    bundles: list[list[Span]] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_rules(self):
        if any(not bundle for bundle in self.bundles):
            raise ValueError("Gold evidence bundles cannot be empty")
        for pattern in self.patterns + self.forbidden:
            re.compile(pattern)
        return self


class Question(StrictModel):
    id: str
    split: Literal["development", "holdout"] = "development"
    question: str = Field(min_length=1, max_length=2000)
    gold_answer: str
    tags: list[str] = Field(min_length=1)
    answerable: bool
    expected_refusal: Refusal | None = None
    facts: list[Fact] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_labels(self):
        if self.answerable and (not self.facts or not self.gold_answer or self.expected_refusal):
            raise ValueError(f"{self.id}: answerable question requires facts and gold answer")
        if not self.answerable and (not self.expected_refusal or self.facts):
            raise ValueError(f"{self.id}: unanswerable question requires a refusal reason")
        if len({fact.id for fact in self.facts}) != len(self.facts):
            raise ValueError(f"{self.id}: duplicate fact ID")
        return self


class ManifestEntry(StrictModel):
    id: str
    path: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Manifest(StrictModel):
    version: str
    parser_profile: str
    label_provenance: str
    documents: list[ManifestEntry] = Field(min_length=1)


@dataclass(frozen=True)
class Document:
    entry: ManifestEntry
    raw: bytes
    parsed: ParsedDocument


@dataclass(frozen=True)
class Dataset:
    manifest: Manifest
    fingerprint: str
    documents: list[Document]
    questions: list[Question]


class Passage(StrictModel):
    id: str
    span: Span
    content: str
    document_id: UUID | None = None
    version_id: UUID | None = None
    unit_id: UUID | None = None
    parser_profile: str | None = None

    def matches_locator(self, evidence: Evidence) -> bool:
        expected = (self.document_id, self.version_id, self.unit_id, self.parser_profile)
        actual = (evidence.source_id, evidence.locator.version_id, evidence.locator.unit_id,
                  evidence.locator.parser_profile_id)
        return all(want is None or want == got for want, got in zip(expected, actual, strict=True))


class Counts(StrictModel):
    calls: int = Field(default=1, ge=1)
    input: int | None = Field(default=None, ge=0)
    output: int | None = Field(default=None, ge=0)


class Record(StrictModel):
    group: Group
    question: Question
    status: Literal["answered", "insufficient_evidence", "error"]
    latency_ms: float = Field(ge=0)
    phases_ms: dict[str, float] = Field(default_factory=dict)
    strategy: str | None = None
    ranked: list[Passage] | None = None
    answer: Answer | None = None
    usage: dict[str, Counts] = Field(default_factory=dict)
    query_embedding_calls: int = Field(default=0, ge=0)
    rerank_pairs: int = Field(default=0, ge=0)
    error_code: str | None = None


def load_dataset(root: str | Path) -> Dataset:
    root = Path(root).resolve()
    manifest_raw = (root / "manifest.json").read_bytes()
    questions_raw = (root / "questions.jsonl").read_bytes()
    manifest = Manifest.model_validate_json(manifest_raw)
    if manifest.parser_profile != PARSER_PROFILE_ID:
        raise ValueError(f"Dataset parser profile requires {manifest.parser_profile}")

    documents = []
    unit_text = {}
    names = set()
    for entry in manifest.documents:
        path = (root / entry.path).resolve()
        if not path.is_relative_to(root) or path.name in names or entry.id in unit_text:
            raise ValueError(f"Invalid or duplicate dataset document: {entry.id}")
        names.add(path.name)
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != entry.sha256:
            raise ValueError(f"Source hash mismatch: {entry.id}")
        parsed = parse_document(path.name, raw)
        documents.append(Document(entry, raw, parsed))
        unit_text[entry.id] = {unit.key: unit.text for unit in parsed.units}

    questions = [Question.model_validate_json(line) for line in questions_raw.splitlines() if line.strip()]
    if not questions or len({item.id for item in questions}) != len(questions):
        raise ValueError("Dataset requires unique, nonempty question IDs")
    for question in questions:
        for fact in question.facts:
            for bundle in fact.bundles:
                for span in bundle:
                    text = unit_text.get(span.document, {}).get(span.unit, "")
                    if span.end > len(text) or not span.quote or text[span.start:span.end] != span.quote:
                        raise ValueError(f"{question.id}: unresolved gold span {span.document}/{span.unit}")
    fingerprint = sha256(manifest_raw + b"\0" + questions_raw).hexdigest()
    return Dataset(manifest, fingerprint, documents, questions)


def load_development_export(root: str | Path) -> Dataset:
    """Load v0.4.1 from its development export without opening holdout artifacts.

    The only v0.4.1 question file opened here is development.jsonl. The frozen
    v0.4.0 corpus is development-only; its manifest supplies the legacy source
    paths. New v0.4.1 development sources use fixed filenames from the builder.
    """
    root = Path(root).resolve()
    expected_root = Path(__file__).resolve().parents[3] / "data/course_rag/evaluation/v0.4.1"
    if root != expected_root.resolve():
        raise ValueError("Development export loader requires the repository v0.4.1 dataset directory")
    export_path = root / "development.jsonl"
    if export_path.is_symlink() or not export_path.is_file():
        raise ValueError("Expected a regular development.jsonl export")
    questions_raw = export_path.read_bytes()
    questions = [Question.model_validate_json(line) for line in questions_raw.splitlines() if line.strip()]
    if (len(questions) != 120 or len({item.id for item in questions}) != 120
            or any(item.split != "development" for item in questions)):
        raise ValueError("Expected 120 unique development questions")

    legacy_root = (root.parent / "v0.4.0").resolve()
    legacy_manifest_path = legacy_root / "manifest.json"
    if legacy_manifest_path.is_symlink() or not legacy_manifest_path.is_file():
        raise ValueError("Expected the development-only v0.4.0 manifest")
    legacy_manifest_raw = legacy_manifest_path.read_bytes()
    legacy_manifest = Manifest.model_validate_json(legacy_manifest_raw)
    if legacy_manifest.parser_profile != PARSER_PROFILE_ID:
        raise ValueError("Legacy corpus parser profile does not match the runtime")
    synthetic_paths = {
        "syn_development_answers": (
            "corpus/synthetic/development_answers.md",
            "cf6b7b5ffe9fab73e57d356f5658c0363dd76b238ade8b864859027f61119016",
        ),
        "syn_development_conflict_a": (
            "corpus/synthetic/development_conflict_a.md",
            "83e1c44a5cf883ebe93f3620a6962da2290bb93d4b04f8e774c57cf745041ac0",
        ),
        "syn_development_conflict_b": (
            "corpus/synthetic/development_conflict_b.md",
            "94ddf6819d2ca036256efef8ee010d0cfeffe199ee774f32fe2fe79073277211",
        ),
        "syn_development_synthesis_a": (
            "corpus/synthetic/development_synthesis_a.md",
            "7a377a0c4519fc0daaef7101fdb1286bde7581f442cff699a3ce66ba990750e4",
        ),
        "syn_development_synthesis_b": (
            "corpus/synthetic/development_synthesis_b.md",
            "352cde7bbdec98b5dcbc88a606a1dbdcc1055395cc32305806ae8d8c49e7d0c0",
        ),
    }
    documents = []
    unit_text = {}
    selected_entries = []
    for entry in legacy_manifest.documents:
        source_path = legacy_root / entry.path
        if source_path.is_symlink():
            raise ValueError(f"Legacy source must not be a symlink: {entry.id}")
        path = source_path.resolve()
        if not path.is_relative_to(legacy_root):
            raise ValueError("Legacy source escaped the development-only corpus")
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing legacy development source: {entry.id}")
        raw = path.read_bytes()
        if sha256(raw).hexdigest() != entry.sha256:
            raise ValueError(f"Source hash mismatch: {entry.id}")
        parsed = parse_document(path.name, raw)
        documents.append(Document(entry, raw, parsed))
        unit_text[entry.id] = {unit.key: unit.text for unit in parsed.units}
        selected_entries.append(ManifestEntry(
            id=entry.id, path=f"../v0.4.0/{entry.path}", sha256=entry.sha256,
        ))

    for doc_id, (relative_path, expected_digest) in synthetic_paths.items():
        source_path = root / relative_path
        if source_path.is_symlink():
            raise ValueError(f"Development source must not be a symlink: {doc_id}")
        path = source_path.resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError(f"Missing development source: {doc_id}")
        raw = path.read_bytes()
        digest = sha256(raw).hexdigest()
        if digest != expected_digest:
            raise ValueError(f"Source hash mismatch: {doc_id}")
        parsed = parse_document(path.name, raw)
        documents.append(Document(ManifestEntry(id=doc_id, path=relative_path, sha256=digest), raw, parsed))
        unit_text[doc_id] = {unit.key: unit.text for unit in parsed.units}
        selected_entries.append(ManifestEntry(id=doc_id, path=relative_path, sha256=digest))

    for question in questions:
        for fact in question.facts:
            for bundle in fact.bundles:
                for span in bundle:
                    text = unit_text.get(span.document, {}).get(span.unit, "")
                    if span.end > len(text) or not span.quote or text[span.start:span.end] != span.quote:
                        raise ValueError(f"{question.id}: unresolved gold span {span.document}/{span.unit}")

    manifest = legacy_manifest.model_copy(update={
        "version": "course-rag-v0.4.1",
        "documents": selected_entries,
    })
    fingerprint_input = bytearray(questions_raw + b"\0" + legacy_manifest_raw)
    for document in documents:
        fingerprint_input.extend(b"\0" + document.entry.id.encode("utf-8") + b"\0" + document.raw)
    fingerprint = sha256(fingerprint_input).hexdigest()
    return Dataset(manifest, fingerprint, documents, questions)
