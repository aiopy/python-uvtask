from __future__ import annotations

import re

# Script names and descriptions come from pyproject.toml, so dropping ESC and the other
# control characters (C0, DEL and C1) keeps a hostile manifest from rewriting what the terminal
# displays. Bidirectional marks go too, since they reorder the text around them.
# Left uncompiled, since running a script never needs it; re caches it after the first use.
_UNSAFE_TERMINAL_CHARS = r'[\x00-\x08\x0b-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]'


def sanitize_terminal_text(text: str) -> str:
    return re.sub(_UNSAFE_TERMINAL_CHARS, '', text)


class CommandMatcher:
    def find_similar(self, command: str, available_commands: list[str]) -> str | None:  # noqa: C901
        if not available_commands:
            return None

        def levenshtein_distance(s1: str, s2: str) -> int:
            if len(s1) < len(s2):
                return levenshtein_distance(s2, s1)
            if len(s2) == 0:
                return len(s1)
            previous_row = list(range(len(s2) + 1))
            for i, c1 in enumerate(s1):
                current_row = [i + 1]
                for j, c2 in enumerate(s2):
                    insertions = previous_row[j + 1] + 1
                    deletions = current_row[j] + 1
                    substitutions = previous_row[j] + (c1 != c2)
                    current_row.append(min(insertions, deletions, substitutions))
                previous_row = current_row
            return previous_row[-1]

        def similarity(cmd1: str, cmd2: str) -> float:
            cmd1_lower = cmd1.lower()
            cmd2_lower = cmd2.lower()
            if cmd1_lower == cmd2_lower:
                return 1.0
            if cmd1_lower.startswith(cmd2_lower) or cmd2_lower.startswith(cmd1_lower):
                return 0.7
            if cmd1_lower in cmd2_lower or cmd2_lower in cmd1_lower:
                return 0.6
            max_len = max(len(cmd1), len(cmd2))
            if max_len == 0:
                return 0.0
            distance = levenshtein_distance(cmd1_lower, cmd2_lower)
            return 1.0 - (distance / max_len)

        best_match = None
        best_score = 0.0
        for available_cmd in available_commands:
            score = similarity(command, available_cmd)
            if score > best_score and score > 0.4:
                best_score = score
                best_match = available_cmd
        return sanitize_terminal_text(best_match) if best_match is not None else None
