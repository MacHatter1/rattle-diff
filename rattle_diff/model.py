"""Small, serializable records shared by the scanner and renderers."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

SEVERITIES = ("high", "review", "note")


class InputError(ValueError):
    """Analysis could not finish. This must never produce a clean report."""


@dataclass(frozen=True, slots=True)
class Fact:
    scope: str
    kind: str
    label: str
    line: int
    text: str
    tokens: tuple[str, ...]

    @property
    def key(self) -> tuple[str, str, str]:
        return self.scope, self.kind, self.label


@dataclass(slots=True)
class Scan:
    facts: list[Fact] = field(default_factory=list)
    # None indicates that the signature is outside the byte example subset.
    byte_args: dict[str, tuple[str, ...] | None] = field(default_factory=dict)

    def add(self, scope: str, kind: str, label: str, line: int,
            text: str, tokens: tuple[str, ...]) -> None:
        self.facts.append(Fact(scope, kind, label, line, text, tokens))


@dataclass(frozen=True, slots=True)
class Example:
    kind: str
    inputs: dict[str, int]
    result: int | None = None
    # Byte acceptance bitmaps, indexed from 0 to 255. Absent for caller changes.
    before: str | None = None
    after: str | None = None


@dataclass(frozen=True, slots=True)
class Location:
    path: str
    line: int
    text: str


@dataclass(slots=True)
class Finding:
    severity: str
    kind: str
    change: str
    scope: str
    label: str
    title: str
    detail: str
    before: Location | None
    after: Location | None
    example: Example | None = None

    @property
    def location(self) -> Location:
        loc = self.after or self.before
        assert loc
        return loc


@dataclass(slots=True)
class Report:
    base: str
    head: str
    scanned: int
    findings: list[Finding]

    @property
    def summary(self) -> dict[str, int]:
        levels = {level: sum(f.severity == level for f in self.findings) for level in SEVERITIES}
        return {**levels, "changes": len(self.findings),
                "examples": sum(f.example is not None for f in self.findings)}

    def fails(self, threshold: str) -> bool:
        return threshold != "never" and any(
            SEVERITIES.index(f.severity) <= {"high": 0, "review": 1, "any": 2}[threshold]
            for f in self.findings
        )

    def json_dict(self) -> dict:
        return {
            "schema_version": 1,
            "analysis": {"mode": "source_comparison", "example_model": "bounded_u8",
                         "program_executed": False, "proof_checked": False},
            "summary": self.summary, **asdict(self),
        }
