from unittest.mock import patch

import pytest

from uvtask.colors import ColorPreferenceManager, ColorPreferenceParser, ColorService, EnvironmentColorPreferenceSource


@pytest.fixture(autouse=True)
def clean_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("NO_COLOR", "FORCE_COLOR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("TERM", "xterm")


class TestOutputStream:
    def test_detection_follows_the_output_stream(self) -> None:
        manager = ColorPreferenceManager(ColorPreferenceParser([EnvironmentColorPreferenceSource()]))
        service = ColorService(manager)
        with patch("uvtask.colors.sys") as mock_sys:
            mock_sys.stderr.isatty.return_value = True
            mock_sys.stdout.isatty.return_value = False
            assert service.bold("x") != "x"
            manager.set_output_stream("stdout")
            assert service.bold("x") == "x"

    def test_dumb_terminal_has_no_color(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("TERM", "dumb")
        manager = ColorPreferenceManager(ColorPreferenceParser([EnvironmentColorPreferenceSource()]))
        with patch("uvtask.colors.sys") as mock_sys:
            mock_sys.stderr.isatty.return_value = True
            assert manager.supports_color() is False

    def test_preference_change_applies_to_later_output(self) -> None:
        manager = ColorPreferenceManager(ColorPreferenceParser([EnvironmentColorPreferenceSource()]))
        service = ColorService(manager)
        manager.set_preference_from_string("always")
        assert service.bold("x") != "x"
        manager.set_preference_from_string("never")
        assert service.bold("x") == "x"


class TestEnvironmentPreference:
    @pytest.mark.parametrize(
        ("name", "value", "expected"),
        [("NO_COLOR", "1", "never"), ("NO_COLOR", "", None), ("FORCE_COLOR", "1", "always"), ("FORCE_COLOR", "0", None), ("FORCE_COLOR", "", None)],
    )
    def test_values(self, monkeypatch: pytest.MonkeyPatch, name: str, value: str, expected: str | None) -> None:
        monkeypatch.setenv(name, value)
        assert EnvironmentColorPreferenceSource().get_preference() == expected
