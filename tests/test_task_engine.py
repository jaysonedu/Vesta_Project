import operator
import unittest
from collections.abc import MutableMapping
from typing import cast

from task_engine import (
    Condition,
    Task,
    TaskDefinition,
    TaskEngine,
    load_task_definitions,
)


def make_engine(
    trigger: object, completion: object, entity: str = "Loan"
) -> TaskEngine:
    definitions = load_task_definitions(
        [
            {
                "name": "Example task",
                "entity": entity,
                "triggerConditions": trigger,
                "completionConditions": completion,
            }
        ]
    )
    return TaskEngine(definitions)


def condition_matches(
    field_name: str,
    comparator: str,
    actual: object,
    expected: object = None,
) -> bool:
    condition: dict[str, object] = {
        "field": field_name,
        "comparator": comparator,
    }
    if comparator == "equals":
        condition["value"] = expected
    engine = make_engine(
        [condition],
        [{"field": "purchasePrice", "comparator": "exists"}],
    )
    engine.create_loan("loan1")
    engine.set_loan_field("loan1", field_name, actual)
    return bool(engine.tasks)


class TaskEngineTests(unittest.TestCase):
    def test_task_opens_then_completes(self) -> None:
        engine = make_engine(
            [{"field": "loanType", "comparator": "exists"}],
            [{"field": "purchasePrice", "comparator": "exists"}],
        )
        engine.create_loan("loan1")
        engine.set_loan_field("loan1", "loanType", "Purchase")
        task_key = next(iter(engine.tasks))
        self.assertEqual(engine.tasks[task_key].status, "Open")

        engine.set_loan_field("loan1", "purchasePrice", 500000)
        self.assertEqual(engine.tasks[task_key].status, "Completed")

    def test_cancellation_and_reopening(self) -> None:
        engine = make_engine(
            [{"field": "loanType", "comparator": "exists"}],
            [{"field": "purchasePrice", "comparator": "exists"}],
        )
        engine.create_loan("loan1")
        engine.set_loan_field("loan1", "loanType", "Purchase")
        task_key = next(iter(engine.tasks))

        engine.set_loan_field("loan1", "loanType", None)
        self.assertEqual(engine.tasks[task_key].status, "Cancelled")
        engine.set_loan_field("loan1", "loanType", "Purchase")
        self.assertEqual(engine.tasks[task_key].status, "Open")

    def test_completed_task_is_terminal(self) -> None:
        engine = make_engine(
            [{"field": "loanType", "comparator": "exists"}],
            [{"field": "purchasePrice", "comparator": "exists"}],
        )
        engine.create_loan("loan1")
        engine.set_loan_field("loan1", "loanType", "Purchase")
        engine.set_loan_field("loan1", "purchasePrice", 500000)
        engine.set_loan_field("loan1", "loanType", None)
        self.assertEqual(next(iter(engine.tasks.values())).status, "Completed")

    def test_string_equals_is_case_insensitive(self) -> None:
        engine = make_engine(
            [{"field": "loanType", "comparator": "equals", "value": "Purchase"}],
            [{"field": "purchasePrice", "comparator": "exists"}],
        )
        engine.create_loan("loan1")
        engine.set_loan_field("loan1", "loanType", "pUrChAsE")
        self.assertEqual(next(iter(engine.tasks.values())).status, "Open")

    def test_empty_condition_sets_are_false(self) -> None:
        engine = make_engine([], [])
        engine.create_loan("loan1")
        engine.set_loan_field("loan1", "loanType", "Purchase")
        self.assertEqual(engine.tasks, {})

        completion_empty = make_engine(
            [{"field": "loanType", "comparator": "exists"}], []
        )
        completion_empty.create_loan("loan1")
        completion_empty.set_loan_field("loan1", "loanType", "Purchase")
        self.assertEqual(next(iter(completion_empty.tasks.values())).status, "Open")

    def test_tasks_are_independent_per_entity(self) -> None:
        engine = make_engine(
            [{"field": "firstName", "comparator": "exists"}],
            [{"field": "address", "comparator": "exists"}],
            entity="Borrower",
        )
        engine.create_loan("loan1")
        engine.create_borrower("loan1", "borrower1")
        engine.create_borrower("loan1", "borrower2")
        engine.set_borrower_field("borrower1", "firstName", "A")
        engine.set_borrower_field("borrower2", "firstName", "B")
        engine.set_borrower_field("borrower1", "address", "Street")
        self.assertEqual(
            [task.status for task in engine.tasks.values()],
            ["Completed", "Open"],
        )

    def test_empty_string_is_not_present(self) -> None:
        engine = make_engine(
            [{"field": "loanType", "comparator": "exists"}],
            [{"field": "purchasePrice", "comparator": "exists"}],
        )
        engine.create_loan("loan1")
        engine.set_loan_field("loan1", "loanType", "")
        self.assertEqual(engine.tasks, {})

    def test_definition_validation_rejects_malformed_input(self) -> None:
        invalid_definitions: list[object] = [
            {},
            [None],
            [{"name": "", "entity": "Loan"}],
            [{"name": 1, "entity": "Loan"}],
            [
                {
                    "name": "Duplicate",
                    "entity": "Loan",
                    "triggerConditions": [],
                    "completionConditions": [],
                },
                {
                    "name": "Duplicate",
                    "entity": "Loan",
                    "triggerConditions": [],
                    "completionConditions": [],
                },
            ],
            [{"name": "Bad entity", "entity": "Other"}],
            [
                {
                    "name": "Exists has value",
                    "entity": "Loan",
                    "triggerConditions": [
                        {"field": "loanType", "comparator": "exists", "value": "x"}
                    ],
                    "completionConditions": [],
                }
            ],
            [
                {
                    "name": "Unknown field",
                    "entity": "Loan",
                    "triggerConditions": [{"field": "typo", "comparator": "exists"}],
                    "completionConditions": [],
                }
            ],
            [{"name": "Missing triggers", "entity": "Loan"}],
            [
                {
                    "name": "Bad trigger",
                    "entity": "Loan",
                    "triggerConditions": [None],
                    "completionConditions": [],
                }
            ],
            [
                {
                    "name": "Bad field",
                    "entity": "Loan",
                    "triggerConditions": [{"field": "", "comparator": "exists"}],
                    "completionConditions": [],
                }
            ],
            [
                {
                    "name": "Bad comparator",
                    "entity": "Loan",
                    "triggerConditions": [
                        {"field": "loanType", "comparator": "startsWith"}
                    ],
                    "completionConditions": [],
                }
            ],
            [
                {
                    "name": "Equals missing value",
                    "entity": "Loan",
                    "triggerConditions": [
                        {"field": "loanType", "comparator": "equals"}
                    ],
                    "completionConditions": [],
                }
            ],
            [
                {
                    "name": "Equals null value",
                    "entity": "Loan",
                    "triggerConditions": [
                        {"field": "loanType", "comparator": "equals", "value": None}
                    ],
                    "completionConditions": [],
                }
            ],
            [
                {
                    "name": "Equals empty value",
                    "entity": "Loan",
                    "triggerConditions": [
                        {"field": "loanType", "comparator": "equals", "value": ""}
                    ],
                    "completionConditions": [],
                }
            ],
            [
                {
                    "name": "Equals wrong type",
                    "entity": "Loan",
                    "triggerConditions": [
                        {"field": "loanType", "comparator": "equals", "value": 1}
                    ],
                    "completionConditions": [],
                }
            ],
            [
                {
                    "name": "   ",
                    "entity": "Loan",
                    "triggerConditions": [],
                    "completionConditions": [],
                }
            ],
        ]
        for definitions in invalid_definitions:
            with self.subTest(definitions=definitions), self.assertRaises(ValueError):
                load_task_definitions(definitions)

    def test_condition_matching_types_and_values(self) -> None:
        self.assertTrue(condition_matches("loanAmount", "exists", 0))
        self.assertFalse(condition_matches("loanType", "exists", None))
        self.assertFalse(condition_matches("loanType", "exists", ""))
        self.assertTrue(condition_matches("loanType", "equals", "PURCHASE", "Purchase"))
        self.assertFalse(
            condition_matches("loanType", "equals", "PURCHASE", "Refinance")
        )
        self.assertTrue(condition_matches("loanAmount", "equals", 100000, 100000))
        self.assertFalse(condition_matches("loanAmount", "equals", 100000, 100001))
        self.assertFalse(condition_matches("loanType", "equals", None, "Purchase"))
        self.assertFalse(condition_matches("loanType", "equals", "", "Purchase"))
        self.assertTrue(condition_matches("loanAmount", "equals", 1.5, 1.5))

        all_conditions = make_engine(
            [
                {"field": "loanType", "comparator": "exists"},
                {"field": "loanAmount", "comparator": "exists"},
            ],
            [{"field": "purchasePrice", "comparator": "exists"}],
        )
        all_conditions.create_loan("loan1")
        all_conditions.set_loan_field("loan1", "loanType", "Purchase")
        self.assertEqual(all_conditions.tasks, {})
        all_conditions.set_loan_field("loan1", "loanAmount", 0)
        self.assertEqual(len(all_conditions.tasks), 1)

    def test_incompatible_condition_runtime_types_do_not_match(self) -> None:
        definition = TaskDefinition(
            name="Defensive type comparison",
            entity="Loan",
            trigger_conditions=(Condition("loanType", "equals", 123),),
            completion_conditions=(Condition("purchasePrice", "exists"),),
        )
        engine = TaskEngine([definition])
        engine.create_loan("loan1")
        engine.set_loan_field("loan1", "loanType", "Purchase")
        self.assertEqual(engine.tasks, {})

    def test_entity_action_errors(self) -> None:
        engine = make_engine([], [])
        with self.assertRaisesRegex(ValueError, "does not exist"):
            engine.create_borrower("missing", "borrower1")
        with self.assertRaisesRegex(ValueError, "does not exist"):
            engine.set_loan_field("missing", "loanType", "Purchase")
        with self.assertRaisesRegex(ValueError, "does not exist"):
            engine.set_borrower_field("missing", "firstName", "A")

        engine.create_loan("loan1")
        with self.assertRaisesRegex(ValueError, "already exists"):
            engine.create_loan("loan1")
        engine.create_borrower("loan1", "borrower1")
        with self.assertRaisesRegex(ValueError, "already exists"):
            engine.create_borrower("loan1", "borrower1")
        with self.assertRaisesRegex(ValueError, "Unknown Loan field"):
            engine.set_loan_field("loan1", "unknown", "value")
        with self.assertRaisesRegex(ValueError, "Unknown Loan field"):
            engine.set_loan_field("loan1", "unknown", None)
        with self.assertRaisesRegex(ValueError, "Unknown Loan field"):
            engine.set_loan_field("loan1", "firstName", "Jane")
        with self.assertRaisesRegex(ValueError, "Unknown Borrower field"):
            engine.set_borrower_field("borrower1", "unknown", "value")
        with self.assertRaisesRegex(ValueError, "must be a number or null"):
            engine.set_loan_field("loan1", "loanAmount", True)
        with self.assertRaisesRegex(ValueError, "must be a number or null"):
            engine.set_loan_field("loan1", "loanAmount", float("inf"))
        with self.assertRaisesRegex(ValueError, "must be a string or null"):
            engine.set_borrower_field("borrower1", "firstName", 123)
        with self.assertRaisesRegex(ValueError, "non-empty string"):
            engine.create_loan(" ")

    def test_numeric_fields_have_no_business_specific_ranges(self) -> None:
        engine = make_engine([], [])
        engine.create_loan("loan1")
        engine.set_loan_field("loan1", "loanAmount", -1.5)

        borrower_engine = make_engine([], [], entity="Borrower")
        borrower_engine.create_loan("loan1")
        borrower_engine.create_borrower("loan1", "borrower1")
        borrower_engine.set_borrower_field("borrower1", "birthYear", 2000.5)

        borrower_engine = make_engine(
            [{"field": "firstName", "comparator": "exists"}],
            [{"field": "address", "comparator": "exists"}],
            entity="Borrower",
        )
        borrower_engine.create_loan("loan1")
        borrower_engine.create_borrower("loan1", "borrower1")
        with self.assertRaisesRegex(ValueError, "must be a string or null"):
            borrower_engine.set_borrower_field("borrower1", "firstName", 123)
        self.assertEqual(borrower_engine.tasks, {})
        borrower_engine.set_borrower_field("borrower1", "firstName", "Jane")
        self.assertEqual(len(borrower_engine.tasks), 1)

    def test_task_view_cannot_be_mutated_by_callers(self) -> None:
        engine = make_engine(
            [{"field": "loanType", "comparator": "exists"}],
            [{"field": "purchasePrice", "comparator": "exists"}],
        )
        engine.create_loan("loan1")
        engine.set_loan_field("loan1", "loanType", "Purchase")
        task_key = next(iter(engine.tasks))
        task = engine.tasks[task_key]

        with self.assertRaises(TypeError):
            operator.setitem(
                cast(MutableMapping[tuple[str, str, str], Task], engine.tasks),
                task_key,
                task,
            )
        status_attribute = "status"
        with self.assertRaises(AttributeError):
            setattr(task, status_attribute, "Cancelled")

    def test_action_dispatch_and_validation(self) -> None:
        engine = make_engine([], [])
        with self.assertRaisesRegex(ValueError, "must be a JSON object"):
            engine.apply_action(None)
        with self.assertRaisesRegex(ValueError, "Unsupported action"):
            engine.apply_action({"action": "unknown"})
        with self.assertRaisesRegex(ValueError, "non-empty loanIdentifier"):
            engine.apply_action({"action": "createLoan", "loanIdentifier": ""})
        with self.assertRaisesRegex(ValueError, "needs a value"):
            engine.apply_action(
                {
                    "action": "setLoanField",
                    "loanIdentifier": "loan1",
                    "field": "loanType",
                }
            )

        self.assertEqual(
            engine.apply_action({"action": "createLoan", "loanIdentifier": "loan1"}),
            "createLoan loan1",
        )
        self.assertEqual(
            engine.apply_action(
                {
                    "action": "createBorrower",
                    "loanIdentifier": "loan1",
                    "borrowerIdentifier": "borrower1",
                }
            ),
            "createBorrower borrower1",
        )
        self.assertEqual(
            engine.apply_action(
                {
                    "action": "setLoanField",
                    "loanIdentifier": "loan1",
                    "field": "loanType",
                    "value": "Purchase",
                }
            ),
            "set loan1.loanType",
        )
        self.assertEqual(
            engine.apply_action(
                {
                    "action": "setBorrowerField",
                    "borrowerIdentifier": "borrower1",
                    "field": "firstName",
                    "value": None,
                }
            ),
            "clear borrower1.firstName",
        )
        self.assertEqual(
            engine.apply_action(
                {
                    "action": "setLoanField",
                    "loanIdentifier": "loan1",
                    "field": "loanType",
                    "value": None,
                }
            ),
            "clear loan1.loanType",
        )
        self.assertEqual(
            engine.apply_action(
                {
                    "action": "setBorrowerField",
                    "borrowerIdentifier": "borrower1",
                    "field": "firstName",
                    "value": "A",
                }
            ),
            "set borrower1.firstName",
        )
        with self.assertRaisesRegex(ValueError, "Unsupported action"):
            engine.action_label({"action": "unknown"})

    def test_completed_and_cancelled_tasks_are_rendered(self) -> None:
        engine = make_engine(
            [{"field": "loanType", "comparator": "exists"}],
            [{"field": "purchasePrice", "comparator": "exists"}],
        )
        engine.create_loan("loan1")
        self.assertEqual(engine.tasks, {})
        engine.set_loan_field("loan1", "loanType", "Purchase")
        self.assertEqual(engine.tasks[next(iter(engine.tasks))].status, "Open")
        engine.set_loan_field("loan1", "loanType", None)
        self.assertEqual(engine.tasks[next(iter(engine.tasks))].status, "Cancelled")
        self.assertTrue(condition_matches("loanType", "exists", "Purchase"))


if __name__ == "__main__":
    unittest.main()
