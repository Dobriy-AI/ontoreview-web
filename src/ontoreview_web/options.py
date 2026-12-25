"""Allowlist for the subset of upstream settings available in an isolated job."""

from functools import cache
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .contracts import MAX_REFERENCES

Language = Annotated[str, StringConstraints(pattern=r"^[a-z]{2,3}(-[a-zA-Z0-9]{2,8})?$")]
FieldValue = Annotated[str, StringConstraints(max_length=4000, pattern=r"^[^\x00]*$")]
Section = Literal[
    "introduction",
    "metadata",
    "overview",
    "graph",
    "namespaces",
    "terms",
    "provenance",
    "citation",
    "serializations",
]


@cache
def rule_catalog():
    from ontoreview.quality_checks import REGISTRY, rules  # noqa: F401

    return {
        r.id: {"title": r.title, "severity": r.severity, "description": r.description}
        for r in REGISTRY
    }


class Options(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Appearance(Options):
    term_index: Literal["sidebar", "section", "both", "none"] = "sidebar"
    font: Literal["serif", "sans"] = "serif"
    width: Literal["normal", "wide"] = "wide"
    graph_notation: Literal["vowl", "uml"] = "vowl"
    graph_layout: Literal["auto", "hierarchy", "force", "concentric"] = "auto"
    section_numbers: bool = True
    sidebar_expanded: bool = False
    graph_individuals: bool = True
    graph_property_edges: bool = True
    accent: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")


class BuildOptions(Options):
    output: Literal["check", "single", "site", "markdown", "myst"] = "check"
    reasoner: Literal["hermit", "elk", "off"] = "hermit"
    robot: bool = True
    iri_checks: bool = True
    ontocheck: bool = True
    rules: dict[str, Literal["off", "error", "warning", "info"]] = Field(
        default_factory=dict, max_length=100
    )
    layout: Literal["single", "multi"] = "single"
    language: Language = "en"
    additional_languages: list[Language] = Field(default_factory=list, max_length=4)
    require_metadata: bool = True
    include_annotation_properties: bool = True
    include_individuals: bool = True
    include_used_annotation_properties: bool = True
    include_external: bool = True
    llm: bool = True
    standalone: bool = True
    sections: dict[Section, bool] = Field(default_factory=dict)
    ui: Appearance = Field(default_factory=Appearance)

    @model_validator(mode="after")
    def known_rules(self):
        languages = {code.lower() for code in (self.language, *self.additional_languages)}
        if len(languages) != len(self.additional_languages) + 1:
            raise ValueError("Duplicate language")
        if self.rules and self.rules.keys() - rule_catalog().keys():
            raise ValueError("Unknown rule")
        return self


class Attribution(Options):
    model: str = Field(pattern=r"^[a-zA-Z0-9._-]{1,100}$")
    edited: bool


class Decision(Options):
    attribution: Attribution | None = None
    id: str = Field(pattern=r"^[0-9a-f]{12}$")
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    option: int = Field(default=0, ge=0, le=999)
    values: dict[
        Annotated[str, StringConstraints(max_length=250, pattern=r"^[^\x00]+$")], FieldValue
    ] = Field(default_factory=dict, max_length=64)


class Alignment(Options):
    scoring: Literal["alignment", "cdi", "si"] = "alignment"
    beta: float = Field(default=1, gt=0, le=10)
    theta: float = Field(default=0.5, ge=0, le=1)
    theta_s: float = Field(default=0.3, gt=0, le=1)
    p_min: float = Field(default=0.15, ge=0, le=1)
    home_domain: str = Field(default="", max_length=5)
    reference_domains: list[list[str]] = Field(default_factory=list, max_length=MAX_REFERENCES)
    classes_only: bool = False
    tau: float = Field(default=0.5, ge=0, le=1)
    c_lex: float = Field(default=0.9, ge=0, le=1)
    rho_sub: float = Field(default=0.8, gt=0, le=1)
    gamma: float = Field(default=0.8, gt=0, le=1)
    k_max: int = Field(default=3, ge=0, le=6)

    @model_validator(mode="after")
    def check_fields(self):
        if self.home_domain or self.reference_domains:
            from ontoreview.quality_checks.cdi.si import OECD_FOS

            if self.scoring != "si" or (self.home_domain and self.home_domain not in OECD_FOS):
                raise ValueError("Choose a valid scientific field for SI")
            for fields in self.reference_domains:
                if len(fields) > len(OECD_FOS) or any(code not in OECD_FOS for code in fields):
                    raise ValueError("Invalid reference field")
        return self


class JobOptions(Options):
    alignment: Alignment = Field(default_factory=Alignment)
    build: BuildOptions = Field(default_factory=BuildOptions)
    fixes: list[Decision] = Field(default_factory=list, max_length=250)

    @model_validator(mode="after")
    def bounded(self):
        if (
            len({d.id for d in self.fixes}) != len(self.fixes)
            or len(self.model_dump_json().encode()) > 65536
        ):
            raise ValueError("Duplicate decisions or options too large")
        return self
