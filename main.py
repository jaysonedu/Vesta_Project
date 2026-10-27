"""Command-line entry point for the Vesta Loan Task Processor."""

import argparse
import itertools
import json
import sys
import tempfile
from pathlib import Path
from typing import NoReturn

from task_engine import (
    TaskDefinition,
    TaskEngine,
    is_json_array,
    load_task_definitions,
    render_tasks,
)

MAX_INPUT_BYTES = 10 * 1024 * 1024
MAX_ACTIONS = 100_000
MAX_STAGED_OUTPUT_BYTES = 64 * 1024 * 1024
OUTPUT_SPOOL_MEMORY_BYTES = 1024 * 1024


def _load_json(path: Path) -> object:
    """Load bounded strict UTF-8 JSON, rejecting ambiguous/non-finite values."""
    try:
        with path.open("rb") as file:
            data = file.read(MAX_INPUT_BYTES + 1)
        if len(data) > MAX_INPUT_BYTES:
            raise ValueError(f"exceeds the {MAX_INPUT_BYTES}-byte input limit")
        return json.loads(
            data.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_non_finite_number,
            parse_float=_parse_finite_float,
        )
    except (UnicodeDecodeError, ValueError) as error:
        raise ValueError(f"{path}: {error}") from error


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    """Build a JSON object while rejecting ambiguous duplicate property names."""
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON object key {key!r}")
        result[key] = value
    return result


def _reject_non_finite_number(value: str) -> NoReturn:
    """Reject NaN and Infinity, which are not valid JSON numeric constants."""
    raise ValueError(f"Invalid JSON numeric constant {value!r}")


def _parse_finite_float(value: str) -> float:
    """Parse a JSON decimal and reject overflow to infinity."""
    number = float(value)
    if number in (float("inf"), float("-inf")):
        raise ValueError(f"JSON number {value!r} is outside the supported range")
    return number


def _write_action_report(
    output: tempfile.SpooledTemporaryFile[str],
    action_index: int,
    label: str,
    engine: TaskEngine,
    output_bytes: int,
) -> int:
    """Write one report to the staging file and enforce the batch output limit."""
    lines = itertools.chain(
        (f"After action {action_index} ({label}):",),
        render_tasks(engine),
        ("",),
    )
    for line in lines:
        rendered_line = f"{line}\n"
        output_bytes += len(rendered_line.encode("utf-8"))
        if output_bytes > MAX_STAGED_OUTPUT_BYTES:
            raise ValueError(
                f"Generated output exceeds the {MAX_STAGED_OUTPUT_BYTES}-byte limit"
            )
        output.write(rendered_line)
    return output_bytes


def _stage_reports(
    definitions: list[TaskDefinition],
    actions_file: Path,
    actions: object,
) -> tempfile.SpooledTemporaryFile[str]:
    """Execute the full batch before making any report visible on stdout."""
    if not is_json_array(actions):
        raise ValueError(f"{actions_file}: expected a JSON array of actions")
    if len(actions) > MAX_ACTIONS:
        raise ValueError(f"{actions_file}: exceeds the {MAX_ACTIONS}-action limit")

    engine = TaskEngine(definitions)
    output = tempfile.SpooledTemporaryFile(
        max_size=OUTPUT_SPOOL_MEMORY_BYTES,
        mode="w+t",
        encoding="utf-8",
        newline="",
    )
    output_bytes = 0
    succeeded = False
    try:
        for index, action in enumerate(actions, start=1):
            try:
                label = engine.apply_action(action)
            except ValueError as error:
                raise ValueError(f"Action {index} failed: {error}") from error

            output_bytes = _write_action_report(
                output, index, label, engine, output_bytes
            )
        output.seek(0)
        succeeded = True
        return output
    finally:
        if not succeeded:
            output.close()


def _parse_arguments() -> tuple[Path, Path]:
    parser = argparse.ArgumentParser(
        description="Apply actions to loan data and print task state after each action."
    )
    parser.add_argument(
        "tasks_file", type=Path, help="JSON file containing task definitions"
    )
    parser.add_argument("actions_file", type=Path, help="JSON file containing actions")
    args = parser.parse_args()
    return Path(args.tasks_file), Path(args.actions_file)


def main() -> int:
    """Execute the command line, returning zero on success or one on input errors."""
    tasks_file, actions_file = _parse_arguments()
    try:
        definitions = load_task_definitions(_load_json(tasks_file))
        actions = _load_json(actions_file)
        staged_output = _stage_reports(definitions, actions_file, actions)
        with staged_output:
            while chunk := staged_output.read(64 * 1024):
                sys.stdout.write(chunk)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
