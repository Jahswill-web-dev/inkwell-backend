from dataclasses import dataclass


@dataclass(frozen=True)
class PromptSpec:
    name: str
    description: str
    version: str
    file: str
    catalogue: str
    shared: tuple[str, ...]


PROMPT_REGISTRY = {
    "seo.technical_essentials": PromptSpec(
        name="15 technical SEO essentials",
        description="Prioritized improvements from essential observations only",
        version="3.0.0",
        file="seo/technical_audit/v3.md",
        catalogue="seo/technical_audit/essentials.json",
        shared=(
            "shared/untrusted_input.md",
            "shared/evidence_rules.md",
            "shared/output_quality.md",
        ),
    ),
    "seo.technical_audit": PromptSpec(
        name="Technical SEO audit",
        description="Technical fixes and evidence-based improvements",
        version="2.1.0",
        file="seo/technical_audit/v2.1.md",
        catalogue="seo/technical_audit/checks.json",
        shared=(
            "shared/untrusted_input.md",
            "shared/evidence_rules.md",
            "shared/output_quality.md",
        ),
    ),
}
