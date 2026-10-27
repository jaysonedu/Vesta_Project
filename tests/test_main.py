import contextlib
import io
import json
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main as cli
from main import main


class MainTests(unittest.TestCase):
    def _write_input(self, directory: Path, name: str, value: object) -> Path:
        path = directory / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def _run_main(self, tasks_path: Path, actions_path: Path) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with (
            patch.object(sys, "argv", ["main.py", str(tasks_path), str(actions_path)]),
            contextlib.redirect_stdout(stdout),
            contextlib.redirect_stderr(stderr),
        ):
            result = main()
        return result, stdout.getvalue(), stderr.getvalue()

    def test_main_prints_tasks_after_each_action(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            tasks_path = self._write_input(
                directory,
                "tasks.json",
                [
                    {
                        "name": "Require loan type",
                        "entity": "Loan",
                        "triggerConditions": [
                            {"field": "loanType", "comparator": "exists"}
                        ],
                        "completionConditions": [
                            {"field": "purchasePrice", "comparator": "exists"}
                        ],
                    }
                ],
            )
            actions_path = self._write_input(
                directory,
                "actions.json",
                [
                    {"action": "createLoan", "loanIdentifier": "loan1"},
                    {
                        "action": "setLoanField",
                        "loanIdentifier": "loan1",
                        "field": "loanType",
                        "value": "Purchase",
                    },
                    {
                        "action": "setLoanField",
                        "loanIdentifier": "loan1",
                        "field": "purchasePrice",
                        "value": 500000,
                    },
                ],
            )

            result, stdout, stderr = self._run_main(tasks_path, actions_path)

        self.assertEqual(result, 0)
        self.assertEqual(stderr, "")
        self.assertIn("Require loan type | loan1 | Open", stdout)
        self.assertIn("Require loan type | loan1 | Completed", stdout)

    def test_main_accepts_empty_action_list(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            tasks_path = self._write_input(directory, "tasks.json", [])
            actions_path = self._write_input(directory, "actions.json", [])

            result, stdout, stderr = self._run_main(tasks_path, actions_path)

        self.assertEqual(result, 0)
        self.assertEqual(stdout, "")
        self.assertEqual(stderr, "")

    def test_main_accepts_finite_json_decimal_values(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            tasks_path = self._write_input(directory, "tasks.json", [])
            actions_path = self._write_input(
                directory,
                "actions.json",
                [
                    {"action": "createLoan", "loanIdentifier": "loan1"},
                    {
                        "action": "setLoanField",
                        "loanIdentifier": "loan1",
                        "field": "loanAmount",
                        "value": 1.5,
                    },
                ],
            )

            result, stdout, stderr = self._run_main(tasks_path, actions_path)

        self.assertEqual(result, 0)
        self.assertEqual(stderr, "")
        self.assertIn("After action 2 (set loan1.loanAmount):", stdout)

    def test_script_entry_point_exits_with_main_result(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            tasks_path = self._write_input(directory, "tasks.json", [])
            actions_path = self._write_input(directory, "actions.json", [])
            entry_point = Path(__file__).parents[1] / "main.py"

            with (
                patch.object(
                    sys,
                    "argv",
                    ["main.py", str(tasks_path), str(actions_path)],
                ),
                self.assertRaises(SystemExit) as raised,
            ):
                runpy.run_path(str(entry_point), run_name="__main__")

        self.assertEqual(raised.exception.code, 0)

    def test_main_reports_input_errors(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            valid_tasks = self._write_input(directory, "tasks.json", [])
            valid_actions = self._write_input(directory, "actions.json", [])
            missing_path = directory / "missing.json"
            malformed_path = directory / "malformed.json"
            malformed_path.write_text("{", encoding="utf-8")
            invalid_encoding_path = directory / "invalid-encoding.json"
            invalid_encoding_path.write_bytes(b"\xff")
            duplicate_key_path = directory / "duplicate-key.json"
            duplicate_key_path.write_text('{"action":"createLoan","action":"bad"}')
            non_finite_path = directory / "non-finite.json"
            non_finite_path.write_text(
                '[{"action":"setLoanField","loanIdentifier":"loan1",'
                '"field":"loanAmount","value":NaN}]',
                encoding="utf-8",
            )
            overflow_path = directory / "overflow.json"
            overflow_path.write_text("[1e999]", encoding="utf-8")
            non_array_actions = self._write_input(directory, "not-an-array.json", {})
            invalid_actions = self._write_input(
                directory, "invalid-action.json", [{"action": "unknown"}]
            )

            cases = [
                (missing_path, valid_actions, "Error:"),
                (malformed_path, valid_actions, "Error:"),
                (invalid_encoding_path, valid_actions, "invalid-encoding.json"),
                (duplicate_key_path, valid_actions, "Duplicate JSON object key"),
                (valid_tasks, non_finite_path, "Invalid JSON numeric constant"),
                (overflow_path, valid_actions, "outside the supported range"),
                (valid_tasks, non_array_actions, "expected a JSON array of actions"),
                (valid_tasks, invalid_actions, "Unsupported action"),
            ]
            for tasks_path, actions_path, expected_error in cases:
                with self.subTest(expected_error=expected_error):
                    result, stdout, stderr = self._run_main(tasks_path, actions_path)
                    self.assertEqual(result, 1)
                    self.assertEqual(stdout, "")
                    self.assertIn(expected_error, stderr)

    def test_action_batch_failure_does_not_emit_partial_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            tasks_path = self._write_input(directory, "tasks.json", [])
            actions_path = self._write_input(
                directory,
                "actions.json",
                [
                    {"action": "createLoan", "loanIdentifier": "loan1"},
                    {"action": "unknown"},
                ],
            )

            result, stdout, stderr = self._run_main(tasks_path, actions_path)

        self.assertEqual(result, 1)
        self.assertEqual(stdout, "")
        self.assertIn("Action 2 failed", stderr)

    def test_input_size_and_action_count_limits(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            tasks_path = self._write_input(directory, "tasks.json", [])
            actions_path = self._write_input(directory, "actions.json", [])
            oversized_path = directory / "oversized.json"
            oversized_path.write_bytes(b" " * 11)

            with patch.object(cli, "MAX_INPUT_BYTES", 10):
                result, stdout, stderr = self._run_main(oversized_path, actions_path)
            self.assertEqual(result, 1)
            self.assertEqual(stdout, "")
            self.assertIn("10-byte input limit", stderr)

            one_action_path = self._write_input(
                directory,
                "one-action.json",
                [{"action": "createLoan", "loanIdentifier": "loan1"}],
            )
            with patch.object(cli, "MAX_ACTIONS", 0):
                result, stdout, stderr = self._run_main(tasks_path, one_action_path)
            self.assertEqual(result, 1)
            self.assertEqual(stdout, "")
            self.assertIn("0-action limit", stderr)

    def test_output_limit_is_checked_before_stdout(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            tasks_path = self._write_input(directory, "tasks.json", [])
            actions_path = self._write_input(
                directory,
                "actions.json",
                [{"action": "createLoan", "loanIdentifier": "loan1"}],
            )
            with patch.object(cli, "MAX_STAGED_OUTPUT_BYTES", 1):
                result, stdout, stderr = self._run_main(tasks_path, actions_path)

        self.assertEqual(result, 1)
        self.assertEqual(stdout, "")
        self.assertIn("Generated output exceeds", stderr)


if __name__ == "__main__":
    unittest.main()
