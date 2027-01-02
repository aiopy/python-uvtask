from unittest.mock import patch

import pytest

from uvtask.hooks import (
    ArgvHookFlagParser,
    HookDiscoverer,
    HookNameGenerator,
    HookStyleValidator,
)


class TestHookNameGenerator:
    def test_composer_names(self) -> None:
        pre, post = HookNameGenerator.composer_names("test")
        assert pre == "pre-test"
        assert post == "post-test"

    def test_npm_names(self) -> None:
        pre, post = HookNameGenerator.npm_names("test")
        assert pre == "pretest"
        assert post == "posttest"

    def test_taskipy_names(self) -> None:
        assert HookNameGenerator.taskipy_names("test") == ("pre_test", "post_test")


class TestHookStyleValidator:
    def test_validate_one_style(self) -> None:
        HookStyleValidator().validate_consistency("test", {"Composer": ("pre-test", "post-test")})

    def test_validate_no_hooks(self) -> None:
        HookStyleValidator().validate_consistency("test", {})

    def test_validate_mixed_styles_raises(self) -> None:
        with pytest.raises(SystemExit) as exc_info:
            HookStyleValidator().validate_consistency("test", {"Composer": ("pre-test", "post-test"), "taskipy": ("pre_test", "post_test")})
        assert exc_info.value.code == 1


class TestHookDiscoverer:
    def test_discover_composer_pre_post(self) -> None:
        scripts = {"pre-test": "echo pre", "post-test": "echo post", "test": "echo test"}
        discoverer = HookDiscoverer(HookNameGenerator(), HookStyleValidator())
        pre_hooks, post_hooks = discoverer.discover("test", scripts)
        assert pre_hooks == ["pre-test"]
        assert post_hooks == ["post-test"]

    def test_discover_npm_pre_post(self) -> None:
        scripts = {"pretest": "echo pre", "posttest": "echo post", "test": "echo test"}
        discoverer = HookDiscoverer(HookNameGenerator(), HookStyleValidator())
        pre_hooks, post_hooks = discoverer.discover("test", scripts)
        assert pre_hooks == ["pretest"]
        assert post_hooks == ["posttest"]

    def test_discover_taskipy_pre_post(self) -> None:
        scripts = {"pre_test": "echo pre", "post_test": "echo post", "test": "echo test"}
        assert HookDiscoverer(HookNameGenerator(), HookStyleValidator()).discover("test", scripts) == (["pre_test"], ["post_test"])

    @pytest.mark.parametrize("other", ["pre-test", "post-test", "pretest"])
    def test_discover_taskipy_mixed_with_another_style_raises(self, other: str) -> None:
        scripts = {"pre_test": "echo pre", other: "echo other", "test": "echo test"}
        with pytest.raises(SystemExit):
            HookDiscoverer(HookNameGenerator(), HookStyleValidator()).discover("test", scripts)

    def test_discover_only_pre(self) -> None:
        scripts = {"pre-test": "echo pre", "test": "echo test"}
        discoverer = HookDiscoverer(HookNameGenerator(), HookStyleValidator())
        pre_hooks, post_hooks = discoverer.discover("test", scripts)
        assert pre_hooks == ["pre-test"]
        assert post_hooks == []

    def test_discover_only_post(self) -> None:
        scripts = {"post-test": "echo post", "test": "echo test"}
        discoverer = HookDiscoverer(HookNameGenerator(), HookStyleValidator())
        pre_hooks, post_hooks = discoverer.discover("test", scripts)
        assert pre_hooks == []
        assert post_hooks == ["post-test"]

    def test_discover_list_hooks(self) -> None:
        scripts = {"pre-test": ["echo pre1", "echo pre2"], "test": "echo test"}
        discoverer = HookDiscoverer(HookNameGenerator(), HookStyleValidator())
        pre_hooks, post_hooks = discoverer.discover("test", scripts)
        assert pre_hooks == ["pre-test"]
        assert post_hooks == []

    def test_discover_mixed_styles_raises(self) -> None:
        scripts = {"pre-test": "echo pre", "posttest": "echo post", "test": "echo test"}
        discoverer = HookDiscoverer(HookNameGenerator(), HookStyleValidator())
        with pytest.raises(SystemExit):
            discoverer.discover("test", scripts)

    def test_discover_no_hooks(self) -> None:
        scripts = {"test": "echo test"}
        discoverer = HookDiscoverer(HookNameGenerator(), HookStyleValidator())
        pre_hooks, post_hooks = discoverer.discover("test", scripts)
        assert pre_hooks == []
        assert post_hooks == []


class TestArgvHookFlagParser:
    @patch("uvtask.hooks.argv", ["uvtask", "--no-hooks", "test"])
    def test_parse_no_hooks_flag(self) -> None:
        assert ArgvHookFlagParser.parse_no_hooks() is True

    @patch("uvtask.hooks.argv", ["uvtask", "--ignore-scripts", "test"])
    def test_parse_ignore_scripts_flag(self) -> None:
        assert ArgvHookFlagParser.parse_no_hooks() is True

    @patch("uvtask.hooks.argv", ["uvtask", "test"])
    def test_parse_no_flag(self) -> None:
        assert ArgvHookFlagParser.parse_no_hooks() is False

    def test_parse_explicit_args(self) -> None:
        assert ArgvHookFlagParser.parse_no_hooks(["--no-hooks"]) is True
        assert ArgvHookFlagParser.parse_no_hooks([]) is False
