"""Tests for i18n catalog architecture (A189)."""
from __future__ import annotations

from whaxon.core.i18n import Translator


def test_translator_locale_fallback_and_interpolation() -> None:
    tr = Translator(locale="de")
    assert tr.supported_locales() == ("de", "en")
    assert tr.t("nav.dashboard") == "Übersicht"
    assert tr.t("approval.required", action="nmap") == "Freigabe erforderlich für nmap"
    assert tr.missing_keys("de") == []

    tr.set_locale("fr")
    assert tr.t("nav.dashboard") == "Dashboard"  # fallback to en
    assert tr.t("unmapped.key") == "unmapped.key"
