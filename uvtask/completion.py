"""Tab completion. Only loaded when a shell asks for it."""

from __future__ import annotations

import argparse
import sys
from io import TextIOWrapper
from typing import Any, NoReturn

from uvtask.parser import COLOR_CHOICES, MIGRATION_TOOLS, ArgumentParserBuilder
from uvtask.text import sanitize_terminal_text
from uvtask.types import OptionsMapping, ScriptOptions, ScriptsMapping

# The scripts below ask uvtask for the candidates, one per line, as "value<TAB>description".
# --complete gets the word at the cursor, and the words before it follow. No candidates means
# that the word belongs to the script that runs, where the shell completes file names.
_BASH = r"""
_uvtask() {
    local line="${COMP_LINE:0:COMP_POINT}" value quoted
    local current="${line##*[[:space:]]}"
    local -a words
    # COMP_WORDS splits script names at their colons.
    read -ra words <<< "${line%"$current"}"
    COMPREPLY=()
    while IFS=$'\t' read -r value _; do
        [[ "$value" == "$current"* ]] || continue
        if [[ "$COMP_WORDBREAKS" == *:* && "$current" == *:* ]]; then
            value="${value#"${current%"${current##*:}"}"}"
        fi
        printf -v quoted %q "$value"
        COMPREPLY+=("$quoted")
    done < <(uvtask "--complete=$current" "${words[@]:1}" 2>/dev/null)
}
complete -o default -F _uvtask uvtask
"""

_ZSH = r"""
#compdef uvtask
_uvtask() {
    local line name
    local -a candidates
    while IFS= read -r line; do
        name="${line%%$'\t'*}"
        name="${name//\\/\\\\}"
        candidates+=("${name//:/\\:}:${line#*$'\t'}")
    done < <(uvtask "--complete=${(Q)PREFIX}" "${(@Q)words[2,CURRENT-1]}" 2>/dev/null)
    if (( ${#candidates} )); then
        _describe -V 'uvtask' candidates
    else
        _files
    fi
}
if [[ "${funcstack[1]}" == _uvtask ]]; then
    _uvtask "$@"
else
    (( ${+functions[compdef]} )) || { autoload -Uz compinit && compinit }
    compdef _uvtask uvtask
fi
"""

_FISH = r"""
function __uvtask_complete
    set -l words (commandline -opc)
    set -l current (commandline -ct)
    set -l candidates (uvtask "--complete=$current" $words[2..-1] 2>/dev/null)
    if set -q candidates[1]
        printf '%s\n' $candidates
    else
        __fish_complete_path "$current"
    end
end
complete -c uvtask -f -k -a '(__uvtask_complete)'
"""

_POWERSHELL = r"""
Register-ArgumentCompleter -Native -CommandName uvtask -ScriptBlock {
    param($wordToComplete, $commandAst, $cursorPosition)
    $words = @($commandAst.CommandElements | Select-Object -Skip 1 |
        Where-Object { $_.Extent.EndOffset -lt $cursorPosition } | ForEach-Object { $_.ToString() })
    uvtask "--complete=$wordToComplete" @words 2>$null | ForEach-Object {
        $value, $description = $_ -split "`t", 2
        if ($value.StartsWith($wordToComplete, [StringComparison]::OrdinalIgnoreCase)) {
            $text = if ($value -match '^[\w:./-]+$') { $value } else { "'" + $value.Replace("'", "''") + "'" }
            if (-not $description) { $description = $value }
            [System.Management.Automation.CompletionResult]::new($text, $value, 'ParameterValue', $description)
        }
    }
}
"""

SHELL_SCRIPTS = {"bash": _BASH, "zsh": _ZSH, "fish": _FISH, "powershell": _POWERSHELL}


class CompletionAction(argparse.Action):
    """Prints the script that sets completion up in a shell."""

    def __call__(self, parser: argparse.ArgumentParser, namespace: argparse.Namespace, values: Any, option_string: str | None = None) -> NoReturn:
        print(SHELL_SCRIPTS[values].strip())
        parser.exit()


def _can_be_typed(name: str) -> bool:
    return name == sanitize_terminal_text(name) and "\n" not in name and "\t" not in name


class Completer:
    def __init__(self, parser_builder: ArgumentParserBuilder):
        self._parser_builder = parser_builder

    def complete(self, current: str, words: list[str], scripts: ScriptsMapping, descriptions: dict[str, str], options: OptionsMapping) -> list[tuple[str, str]]:
        """Return the values that can take the place of the current word, with their descriptions."""
        commands = [
            (name, " ".join(sanitize_terminal_text(descriptions.get(name, "")).split()))
            for name in scripts
            if _can_be_typed(name) and not self._parser_builder.is_hook(name, scripts)
        ]
        previous = ""
        for index, word in enumerate(words):
            if previous in ("--color", "--completion", "--migrate"):
                previous = ""
                continue
            if not word.startswith("-"):
                if words[index:] == ["help"]:
                    return commands
                return self._arguments(current, words[index + 1 :], options.get(word, ScriptOptions()))
            previous = word
        choices = {"--color": COLOR_CHOICES, "--completion": SHELL_SCRIPTS, "--migrate": MIGRATION_TOOLS}
        if previous in choices:
            return [(choice, "") for choice in choices[previous]]
        if current.startswith("-"):
            return self._options()
        return [*commands, ("help", "Display documentation for a command")]

    @staticmethod
    def _arguments(current: str, words: list[str], script: ScriptOptions) -> list[tuple[str, str]]:
        if "--" in words:
            return []
        previous = words[-1] if words else ""
        if previous.startswith("--") and previous[2:] in script.args:
            return [(choice, "") for choice in script.args[previous[2:]].choices if _can_be_typed(choice)]
        if not current.startswith("-"):
            return []
        return [(f"--{name}", " ".join(sanitize_terminal_text(argument.description).split())) for name, argument in script.args.items()]

    def _options(self) -> list[tuple[str, str]]:
        parser = self._parser_builder.build_main_parser()
        return [(option, action.help or "") for action in parser._actions for option in action.option_strings]


def print_candidates(candidates: list[tuple[str, str]]) -> None:
    if isinstance(sys.stdout, TextIOWrapper):
        # One character that the terminal cannot show must not hide the other candidates.
        sys.stdout.reconfigure(errors="replace")
    for value, description in candidates:
        print(f"{value}\t{description}")
