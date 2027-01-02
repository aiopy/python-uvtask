import os
from pathlib import Path

import pytest

from uvtask.config import (
    PyProjectReader,
    RunScriptSectionReader,
    ScriptLoader,
    ScriptValueParser,
    UntrustedProjectError,
    VersionLoader,
    find_project_root,
)


@pytest.mark.skipif(not hasattr(os, "geteuid"), reason="files have no numeric owner")
class TestFindProjectRootOwnership:
    """The manifest belongs to whoever runs the tests, so these change who the current user is."""

    @pytest.fixture
    def nested(self, temp_dir: Path) -> Path:
        (temp_dir / "pyproject.toml").write_text("")
        nested = temp_dir / "nested"
        nested.mkdir()
        return nested

    @pytest.fixture
    def owner(self, nested: Path, monkeypatch: pytest.MonkeyPatch) -> int:
        """Give the manifest an owner that is not root, also when the tests run as root."""
        owner = os.geteuid() or 1000
        real_stat, real_lstat = os.stat, os.lstat

        def with_owner(result: os.stat_result) -> os.stat_result:
            return os.stat_result((*result[:4], owner, *result[5:10]))

        monkeypatch.setattr(os, "stat", lambda path, **kwargs: with_owner(real_stat(path, **kwargs)))
        monkeypatch.setattr(os, "lstat", lambda path, **kwargs: with_owner(real_lstat(path, **kwargs)))
        monkeypatch.delenv("SUDO_UID", raising=False)
        return owner

    def test_parent_of_the_same_user_is_used(self, nested: Path, owner: int, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(os, "geteuid", lambda: owner)
        assert find_project_root(nested) == str(nested.parent)

    def test_parent_of_another_user_is_rejected(self, nested: Path, owner: int, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(os, "geteuid", lambda: owner + 1)
        with pytest.raises(UntrustedProjectError, match="belongs to another user"):
            find_project_root(nested)

    def test_start_directory_of_another_user_is_used(self, nested: Path, owner: int, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(os, "geteuid", lambda: owner + 1)
        assert find_project_root(nested.parent) == str(nested.parent)

    def test_sudo_keeps_the_projects_of_the_original_user(self, nested: Path, owner: int, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(os, "geteuid", lambda: 0)
        with pytest.raises(UntrustedProjectError):
            find_project_root(nested)
        monkeypatch.setenv("SUDO_UID", str(owner))
        assert find_project_root(nested) == str(nested.parent)

    def test_link_of_another_user_is_rejected(self, nested: Path, owner: int, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(os, "geteuid", lambda: owner)
        real_lstat = os.lstat
        monkeypatch.setattr(os, "lstat", lambda path, **kwargs: os.stat_result((*real_lstat(path, **kwargs)[:4], owner + 1, *real_lstat(path, **kwargs)[5:10])))
        with pytest.raises(UntrustedProjectError):
            find_project_root(nested)


class TestPyProjectReader:
    def test_exists_true(self, temp_dir: Path) -> None:
        pyproject_path = temp_dir / "pyproject.toml"
        pyproject_path.write_text("[project]\nname = 'test'")
        reader = PyProjectReader(pyproject_path)
        assert reader.exists() is True

    def test_exists_false(self, temp_dir: Path) -> None:
        pyproject_path = temp_dir / "nonexistent.toml"
        reader = PyProjectReader(pyproject_path)
        assert reader.exists() is False

    def test_read_existing_file(self, temp_dir: Path) -> None:
        pyproject_path = temp_dir / "pyproject.toml"
        pyproject_path.write_text("[project]\nname = 'test'\nversion = '1.0.0'")
        reader = PyProjectReader(pyproject_path)
        data = reader.read()
        assert data["project"]["name"] == "test"
        assert data["project"]["version"] == "1.0.0"

    def test_read_nonexistent_file(self, temp_dir: Path) -> None:
        pyproject_path = temp_dir / "nonexistent.toml"
        reader = PyProjectReader(pyproject_path)
        data = reader.read()
        assert data == {}

    def test_exists_false_for_directory(self, temp_dir: Path) -> None:
        pyproject_path = temp_dir / "pyproject.toml"
        pyproject_path.mkdir()
        reader = PyProjectReader(pyproject_path)
        assert reader.exists() is False

    def test_read_rejects_oversized_file(self, temp_dir: Path) -> None:
        pyproject_path = temp_dir / "pyproject.toml"
        pyproject_path.write_text("[project]\nname = 'test'")
        reader = PyProjectReader(pyproject_path, max_bytes=8)
        with pytest.raises(ValueError, match="larger than 8 bytes"):
            reader.read()

    def test_read_is_cached(self, temp_dir: Path) -> None:
        pyproject_path = temp_dir / "pyproject.toml"
        pyproject_path.write_text("[project]\nname = 'first'")
        reader = PyProjectReader(pyproject_path)
        assert reader.read()["project"]["name"] == "first"
        pyproject_path.write_text("[project]\nname = 'second'")
        assert reader.read()["project"]["name"] == "first"


class TestScriptValueParser:
    def test_parse_string(self) -> None:
        command, description = ScriptValueParser.parse("test", "echo hello")
        assert command == "echo hello"
        assert description == ""

    def test_parse_list(self) -> None:
        command, description = ScriptValueParser.parse("test", ["echo hello", "echo world"])
        assert command == ["echo hello", "echo world"]
        assert description == ""

    def test_parse_dict_with_command_string(self) -> None:
        command, description = ScriptValueParser.parse("test", {"command": "echo hello", "description": "Test command"})
        assert command == "echo hello"
        assert description == "Test command"

    def test_parse_dict_with_multiline_command(self) -> None:
        multiline_cmd = """python3 -c "
from glob import iglob
from shutil import rmtree

for pathname in ['./build', './*.egg-info']:
  for path in iglob(pathname, recursive=True):
    rmtree(path, ignore_errors=True)
"
"""
        command, description = ScriptValueParser.parse("clean", {"command": multiline_cmd, "description": "Clean build artifacts"})
        assert "\n" in command
        assert "python3 -c" in command
        assert "from glob import iglob" in command
        assert description == "Clean build artifacts"

    def test_parse_dict_with_command_list(self) -> None:
        command, description = ScriptValueParser.parse("test", {"command": ["echo hello", "echo world"], "description": "Test commands"})
        assert command == ["echo hello", "echo world"]
        assert description == "Test commands"

    def test_parse_dict_without_description(self) -> None:
        command, description = ScriptValueParser.parse("test", {"command": "echo hello"})
        assert command == "echo hello"
        assert description == ""

    def test_parse_dict_without_command(self) -> None:
        with pytest.raises(ValueError, match="missing a 'command' key"):
            ScriptValueParser.parse("test", {"description": "Test"})

    def test_parse_invalid_type(self) -> None:
        with pytest.raises(ValueError, match="Invalid script value"):
            ScriptValueParser.parse("test", 123)  # ty: ignore[invalid-argument-type]

    def test_parse_dict_with_non_string_command(self) -> None:
        with pytest.raises(ValueError, match="expected a string or a list of strings"):
            ScriptValueParser.parse("test", {"command": 123})

    def test_parse_list_with_non_string_entry(self) -> None:
        with pytest.raises(ValueError, match="list entries must be strings"):
            ScriptValueParser.parse("test", ["echo hello", 123])

    def test_parse_dict_with_non_string_description(self) -> None:
        with pytest.raises(ValueError, match="'description' must be a string"):
            ScriptValueParser.parse("test", {"command": "echo hello", "description": 1})


class TestRunScriptSectionReader:
    def test_get_uvtask_namespace(self) -> None:
        tool_section = {"uvtask": {"run-script": {"test": "echo test"}}}
        result = RunScriptSectionReader.get_run_script_section(tool_section)
        assert result == {"test": "echo test"}

    def test_get_tool_namespace(self) -> None:
        tool_section = {"run-script": {"test": "echo test"}}
        result = RunScriptSectionReader.get_run_script_section(tool_section)
        assert result == {"test": "echo test"}

    def test_uvtask_takes_precedence(self) -> None:
        tool_section = {
            "uvtask": {"run-script": {"test": "uvtask version"}},
            "run-script": {"test": "tool version"},
        }
        result = RunScriptSectionReader.get_run_script_section(tool_section)
        assert result == {"test": "uvtask version"}

    def test_empty_section(self) -> None:
        tool_section = {}
        result = RunScriptSectionReader.get_run_script_section(tool_section)
        assert result == {}


class TestScriptLoader:
    def test_load_scripts_with_descriptions(self, temp_dir: Path) -> None:
        pyproject_path = temp_dir / "pyproject.toml"
        pyproject_path = temp_dir / "pyproject.toml"
        pyproject_path = temp_dir / "nonexistent.toml"
        reader = PyProjectReader(pyproject_path)
        loader = ScriptLoader(reader, ScriptValueParser(), RunScriptSectionReader())
        scripts, descriptions = loader.load_scripts_with_descriptions()
        assert scripts == {}
        assert descriptions == {}


class TestVersionLoader:
    def test_get_version(self, temp_dir: Path) -> None:
        pyproject_path = temp_dir / "pyproject.toml"
        pyproject_path = temp_dir / "pyproject.toml"
        pyproject_path = temp_dir / "nonexistent.toml"
        reader = PyProjectReader(pyproject_path)
        loader = VersionLoader(reader)
        assert loader.get_version() == "unknown"


class TestCmdLines:
    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            ("echo  a # b", "echo  a # b"),
            ("echo a\n  b", "echo a   b"),
            ("echo a \\\n b", "echo a   b"),
            ("echo 'a\n# b' \"c\n# \\\" d\"\n e", "echo 'a\n# b' \"c\n# \\\" d\"  e"),
            ("echo a#b \\# c\n d # e", "echo a#b \\# c  d"),
            ("echo it\\'s\n  # don't\n  fine", "echo it\\'s      fine"),
        ],
    )
    def test_are_joined_without_comments(self, text: str, expected: str) -> None:
        command, _ = ScriptValueParser.parse("a", {"cmd": text})
        assert command == expected
        assert ScriptValueParser.parse("a", {"shell": text})[0] == text
