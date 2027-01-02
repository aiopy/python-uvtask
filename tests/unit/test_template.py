from unittest.mock import patch

import pytest

from uvtask.commands import UnsupportedArgumentError
from uvtask.template import render


class TestWindows:
    @pytest.mark.parametrize(
        ("text", "value", "expected"),
        [
            ("run {v}", "plain", "run plain"),
            ("run {v}", "a&b", 'run "a&b"'),
            ("run {v}", "", 'run ""'),
            ('run "{v}"', "a&b", 'run "a&b"'),
            ('run "{v}"', "", 'run ""'),
            ('run "{v}"', '" & calc & "', 'run """ & calc & """'),
            ('run "{v}"', "C:\\a b\\", 'run "C:\\a b\\\\"'),
            ('run "{v}/x"', "C:\\a b\\", 'run "C:\\a b\\/x"'),
            ('run ^"{v}', "a&b", 'run ^""a&b"'),
            ("run {v}", "%PATH%", 'run "%%cd:~,%PATH%%cd:~,%"'),
        ],
    )
    def test_values_stay_quoted(self, text: str, value: str, expected: str) -> None:
        with patch("uvtask.template.platform", "win32"):
            assert render(text, {}, {"v": value}, "") == expected

    @pytest.mark.parametrize("text", ["run {v}", 'run "{v}"'])
    def test_line_breaks_are_rejected(self, text: str) -> None:
        with patch("uvtask.template.platform", "win32"), pytest.raises(UnsupportedArgumentError):
            render(text, {}, {"v": "a\nb"}, "")
