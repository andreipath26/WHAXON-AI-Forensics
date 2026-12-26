"""Internationalization (i18n) catalog architecture (A189)."""
from __future__ import annotations

from dataclasses import dataclass, field

_DEFAULT_CATALOGS: dict[str, dict[str, str]] = {
    "en": {
        "nav.dashboard": "Dashboard",
        "nav.scope": "Scope & Targets",
        "nav.findings": "Verified Findings",
        "status.ready": "Ready",
        "status.blocked": "Blocked",
        "approval.required": "Approval required for {action}",
    },
    "de": {
        "nav.dashboard": "Übersicht",
        "nav.scope": "Umfang & Ziele",
        "nav.findings": "Verifizierte Befunde",
        "status.ready": "Bereit",
        "status.blocked": "Blockiert",
        "approval.required": "Freigabe erforderlich für {action}",
    },
}


@dataclass
class Translator:
    """Deterministic locale translator with fallback to default locale."""

    locale: str = "en"
    fallback_locale: str = "en"
    catalogs: dict[str, dict[str, str]] = field(
        default_factory=lambda: {k: dict(v) for k, v in _DEFAULT_CATALOGS.items()}
    )

    def set_locale(self, locale: str) -> None:
        norm = locale.strip().lower()
        if not norm:
            raise ValueError("locale must be non-empty")
        self.locale = norm

    def supported_locales(self) -> tuple[str, ...]:
        return tuple(sorted(self.catalogs.keys()))

    def t(self, key: str, **params: object) -> str:
        loc_map = self.catalogs.get(self.locale, {})
        fb_map = self.catalogs.get(self.fallback_locale, {})
        template = loc_map.get(key) or fb_map.get(key) or key
        if params:
            try:
                return template.format(**params)
            except KeyError:
                return template
        return template

    def missing_keys(self, locale: str) -> list[str]:
        base = set(self.catalogs.get(self.fallback_locale, {}).keys())
        target = set(self.catalogs.get(locale.strip().lower(), {}).keys())
        return sorted(base - target)
