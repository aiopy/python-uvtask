import re
from pathlib import Path
from tomllib import loads

import pytest

from uvtask.commands import CommandBuilder
from uvtask.config import PyProjectReader, RunScriptSectionReader, ScriptLoader, ScriptValueParser

PROJECT_ROOT = Path(__file__).parent.parent.parent.absolute()
PAGES = [PROJECT_ROOT / "README.md", *sorted((PROJECT_ROOT / "docs").glob("*.md"))]
TOML_BLOCK = re.compile(r"^( *)```toml[^\n]*\n(.*?)^\1```$", re.DOTALL | re.MULTILINE)


def toml_blocks() -> list[tuple[str, str]]:
    blocks = [(page.name, match) for page in PAGES for match in TOML_BLOCK.finditer(page.read_text(encoding="utf-8"))]
    return [(name, re.sub(f"^{match[1]}", "", match[2], flags=re.MULTILINE)) for name, match in blocks]


@pytest.mark.parametrize(("page", "block"), toml_blocks())
def test_examples_are_valid(temp_dir: Path, page: str, block: str) -> None:
    assert loads(block), page
    manifest = temp_dir / "pyproject.toml"
    manifest.write_text(block, encoding="utf-8")
    loader = ScriptLoader(PyProjectReader(manifest), ScriptValueParser(), RunScriptSectionReader())
    scripts, _ = loader.load_scripts_with_descriptions()
    options = loader.load_options()

    assert not loader.load_unknown_keys()
    for name, script in scripts.items():
        if "\n" not in str(script):
            required = [f"--{arg}={(*spec.choices, 'x')[0]}" for arg, spec in options[name].args.items() if spec.default is None]
            CommandBuilder().build_commands(script, required, scripts, name, options=options)


def test_there_are_examples() -> None:
    assert len(toml_blocks()) > 10
