"""Local RDF project handling. Only called in an isolated assessment worker."""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from shutil import rmtree
from urllib.parse import unquote, urlsplit

from .contracts import FORMATS
from .projects import Manifest, ProjectError, unpack


def check_questions(path):
    from ontoreview.cq import load_cqs
    from pyparsing import ParseResults
    from rdflib.plugins.sparql.parser import parseQuery

    def local(node):
        if isinstance(node, dict):
            if getattr(node, "name", "") in {"DatasetClause", "ServiceGraphPattern"}:
                return False
            return all(local(value) for value in node.values())
        if isinstance(node, (ParseResults, list, tuple)):
            return all(local(value) for value in node)
        return True

    try:
        questions = load_cqs(path)
        if not 1 <= len(questions.questions) <= 25:
            raise ProjectError("Choose a file containing 1 to 25 competency questions.")
        if questions.example_data or any(q.example_data for q in questions.questions):
            raise ProjectError(
                "Remove example data references. Questions run on the local project graph."
            )
        for question in questions.questions:
            if question.sparql:
                query = parseQuery(question.sparql)
                if query[1].name not in {"AskQuery", "SelectQuery"} or not local(query):
                    raise ProjectError(
                        "Use only local ASK or SELECT questions without FROM or SERVICE."
                    )
    except ProjectError:
        raise
    except Exception:
        raise ProjectError("Check the competency question file and SPARQL syntax.") from None


@dataclass
class Project:
    folder: Path
    manifest: Manifest
    mapping: dict[str, str]

    @property
    def root(self):
        return self.folder / self.manifest.root

    @property
    def questions(self):
        return (
            self.folder / ".questions" / self.manifest.questions
            if self.manifest.questions
            else None
        )

    def configure(self, config):
        config.imports = self.mapping
        config.load_imports = config.include_imported = True
        if self.questions:
            config.competency_questions = [str(self.questions)]

    def describe(self, loaded):
        imports = []
        for iri in loaded.imports_loaded:
            path = Path(self.mapping[iri]).relative_to(self.folder).as_posix()
            imports.append({"iri": path if iri.startswith("file:") else iri, "path": path})
        return {
            **self.manifest.model_dump(),
            "imports": imports,
            "root_sha256": sha256(self.root.read_bytes()).hexdigest(),
        }

    def validate(self):
        from ontoreview.loader import load_source
        from rdflib import URIRef
        from rdflib.namespace import OWL, RDF

        from .engine import validate_local

        if self.questions:
            check_questions(self.questions)
        dependencies = []
        for member in self.manifest.files:
            path = self.folder / member.path
            if member.path == self.manifest.questions:
                continue
            try:
                validate_local(path)
                graph, _ = load_source(path, FORMATS[path.suffix.lower()])
            except Exception:
                raise ProjectError(
                    f"Could not parse {member.path}. Check its format and local references."
                ) from None
            identifiers = {path.as_uri()}
            if member.iri:
                identifiers.add(member.iri)
            for ontology in graph.subjects(RDF.type, OWL.Ontology):
                if isinstance(ontology, URIRef):
                    identifiers.add(str(ontology))
                identifiers.update(
                    str(v) for v in graph.objects(ontology, OWL.versionIRI) if isinstance(v, URIRef)
                )
            for iri in identifiers:
                if self.mapping.setdefault(iri, str(path)) != str(path):
                    raise ProjectError(
                        f"Ambiguous import in {member.path}. More than one file declares {iri[:160]}."
                    )
            for imported in graph.objects(None, OWL.imports):
                if not isinstance(imported, URIRef):
                    raise ProjectError(f"Invalid import in {member.path}. Use an ontology IRI.")
                dependencies.append((member.path, str(imported)))
        # Cover the full graph before enabling upstream loading, including cycles.
        # The upstream loader otherwise tries an unmapped IRI as a URL or file.
        for origin, iri in dependencies:
            if iri not in self.mapping:
                name = Path(unquote(urlsplit(iri).path)).name if iri.startswith("file:") else iri
                raise ProjectError(
                    f"Missing import in {origin}: {name[:160]}. Select its file or enter the matching import IRI."
                )


@contextmanager
def local_project(source):
    folder = source.with_suffix(".project")
    manifest = unpack(source, folder)
    try:
        project = Project(folder, manifest, {})
        if project.questions:
            project.questions.parent.mkdir(parents=True)
            (folder / manifest.questions).rename(project.questions)
        project.validate()
        yield project
    finally:
        rmtree(folder)
