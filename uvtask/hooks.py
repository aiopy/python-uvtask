from __future__ import annotations

from collections.abc import Mapping
from sys import argv, exit, stderr
from typing import ClassVar

from uvtask.colors import color_service
from uvtask.types import ScriptsMapping


class HookNameGenerator:
    @staticmethod
    def composer_names(command_name: str) -> tuple[str, str]:
        return f"pre-{command_name}", f"post-{command_name}"

    @staticmethod
    def npm_names(command_name: str) -> tuple[str, str]:
        return f"pre{command_name}", f"post{command_name}"

    @staticmethod
    def taskipy_names(command_name: str) -> tuple[str, str]:
        return f"pre_{command_name}", f"post_{command_name}"

    def styles(self, command_name: str) -> dict[str, tuple[str, str]]:
        return {
            "Composer": self.composer_names(command_name),
            "NPM": self.npm_names(command_name),
            "taskipy": self.taskipy_names(command_name),
        }


class HookStyleValidator:
    def validate_consistency(self, command_name: str, used_styles: Mapping[str, tuple[str, str]]) -> None:
        """Exit if the hooks of a command follow more than one style, given the names in each of them."""
        if len(used_styles) < 2:
            return
        print(
            f"{color_service.bold_red('error')}: inconsistent hook naming style for command '{color_service.yellow(command_name)}'",
            file=stderr,
        )
        styles = [f"{style}-style ({color_service.yellow(pre)}, {color_service.yellow(post)})" for style, (pre, post) in used_styles.items()]
        print(f"  Use only one of: {', '.join(styles)}.", file=stderr)
        exit(1)


class HookDiscoverer:
    def __init__(
        self,
        name_generator: HookNameGenerator,
        validator: HookStyleValidator,
    ):
        self._name_generator = name_generator
        self._validator = validator

    def discover(self, command_name: str, all_scripts: ScriptsMapping) -> tuple[list[str], list[str]]:
        """Return the names of the scripts that run before and after the command."""
        styles = self._name_generator.styles(command_name)
        used = {style: names for style, names in styles.items() if any(name in all_scripts for name in names)}
        self._validator.validate_consistency(command_name, used)
        pre_hooks = [pre for pre, _ in used.values() if pre in all_scripts]
        post_hooks = [post for _, post in used.values() if post in all_scripts]
        return pre_hooks, post_hooks


class ArgvHookFlagParser:
    FLAGS: ClassVar[tuple[str, ...]] = ("--no-hooks", "--ignore-scripts")

    @staticmethod
    def parse_no_hooks(args: list[str] | None = None) -> bool:
        # Only arguments before the command name are ours; anything after it belongs to the
        # script, so scanning the whole argv would let a forwarded flag skip guard hooks.
        candidates = argv[1:] if args is None else args
        return any(arg in ArgvHookFlagParser.FLAGS for arg in candidates)


name_generator = HookNameGenerator()
hook_discoverer = HookDiscoverer(
    name_generator,
    HookStyleValidator(),
)
argv_hook_flag_parser = ArgvHookFlagParser()
