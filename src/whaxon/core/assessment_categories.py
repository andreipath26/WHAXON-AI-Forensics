"""Assessment categorization taxonomy and default policy envelopes (A124)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AssessmentCategorySpec:
    category: str
    label: str
    requires_programme_gate: bool
    default_max_concurrency: int


ASSESSMENT_CATEGORIES: dict[str, AssessmentCategorySpec] = {
    "web_app": AssessmentCategorySpec("web_app", "Web Application", False, 4),
    "api": AssessmentCategorySpec("api", "API / GraphQL", False, 4),
    "internal_network": AssessmentCategorySpec("internal_network", "Internal Network", False, 2),
    "cloud_iam": AssessmentCategorySpec("cloud_iam", "Cloud & IAM", False, 2),
    "bounty_program": AssessmentCategorySpec("bounty_program", "Bug Bounty Programme", True, 2),
    "ptaas": AssessmentCategorySpec("ptaas", "PTaaS Engagement", False, 4),
}


def get_assessment_category(category: str) -> AssessmentCategorySpec:
    key = category.strip().lower()
    if key not in ASSESSMENT_CATEGORIES:
        raise ValueError(f"unsupported assessment category: {category!r}")
    return ASSESSMENT_CATEGORIES[key]
