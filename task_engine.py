"""Validated in-memory Loan/Borrower storage and condition-driven task lifecycle.

The engine intentionally owns all state for a single CLI run. It is not a
persistent store or a concurrency-safe service; see the repository README for
the production-boundary discussion.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Literal, TypeGuard, cast

EntityType = Literal["Loan", "Borrower"]
Comparator = Literal["exists", "equals"]
TaskStatus = Literal["Open", "Cancelled", "Completed"]
FieldType = Literal["string", "number"]

FIELD_TYPES: dict[EntityType, dict[str, FieldType]] = {
    "Loan": {
        "loanAmount": "number",
        "loanType": "string",
        "purchasePrice": "number",
        "propertyAddress": "string",
    },
    "Borrower": {
        "firstName": "string",
        "lastName": "string",
        "address": "string",
        "birthYear": "number",
    },
}
ENTITY_FIELDS: dict[EntityType, set[str]] = {
    "Loan": set(FIELD_TYPES["Loan"]),
    "Borrower": set(FIELD_TYPES["Borrower"]),
}


@dataclass(frozen=True)
class Condition:
    """One field predicate evaluated against an entity's current field values."""

    field: str
    comparator: Comparator
    value: object = None


@dataclass(frozen=True)
class TaskDefinition:
    """Immutable rule describing when one entity-specific task exists and completes."""

    name: str
    entity: EntityType
    trigger_conditions: tuple[Condition, ...]
    completion_conditions: tuple[Condition, ...]


@dataclass
class Entity:
    """One Loan or Borrower; a Loan owns the identifiers of its Borrowers."""

    identifier: str
    fields: dict[str, object] = field(default_factory=lambda: dict[str, object]())
    borrower_ids: list[str] = field(default_factory=lambda: list[str]())


@dataclass(frozen=True)
class Task:
    """A task instance for one task definition and one entity."""

    definition: TaskDefinition
    entity_identifier: str
    status: TaskStatus = "Open"


def _is_object_mapping(value: object) -> TypeGuard[dict[str, object]]:
    """Narrow a decoded JSON object to string-keyed properties."""
    if not isinstance(value, dict):
        return False
    mapping = cast(dict[object, object], value)
    return all(isinstance(key, str) for key in mapping)


def is_json_array(value: object) -> TypeGuard[Sequence[object]]:
    """Return whether a decoded JSON value is an array."""
    return isinstance(value, list)


def _validate_field_value(
    entity_type: EntityType, field_name: str, value: object, context: str
) -> None:
    """Validate a non-null field value against the declared entity schema."""
    if field_name not in ENTITY_FIELDS[entity_type]:
        raise ValueError(f"Unknown {entity_type} field {field_name!r} in {context}")
    if value is None:
        return
    if FIELD_TYPES[entity_type][field_name] == "string":
        valid = isinstance(value, str)
        expected = "string"
    else:
        valid = (
            isinstance(value, (int, float))
            and not isinstance(value, bool)
            and (not isinstance(value, float) or math.isfinite(value))
        )
        expected = "number"
    if not valid:
        raise ValueError(f"{context} field {field_name!r} must be a {expected} or null")


def _read_conditions(
    raw_conditions: object,
    definition_name: str,
    entity_type: EntityType,
    kind: str,
) -> tuple[Condition, ...]:
    """Parse and validate one task definition's condition list."""
    if not is_json_array(raw_conditions):
        raise ValueError(
            f"{kind} conditions for task {definition_name!r} must be a list"
        )

    conditions: list[Condition] = []
    for index, raw_value in enumerate(raw_conditions):
        if not _is_object_mapping(raw_value):
            raise ValueError(
                f"Condition {index + 1} for task {definition_name!r} must be an object"
            )
        field_name = raw_value.get("field")
        comparator_value = raw_value.get("comparator")
        if not isinstance(field_name, str) or not field_name:
            raise ValueError(
                f"Condition {index + 1} for task {definition_name!r} needs a field name"
            )
        if field_name not in ENTITY_FIELDS[entity_type]:
            raise ValueError(
                f"Condition {index + 1} for task {definition_name!r} uses "
                f"unknown {entity_type} field {field_name!r}"
            )
        if comparator_value == "exists":
            comparator: Comparator = "exists"
            if "value" in raw_value:
                raise ValueError(
                    f"An exists condition for task {definition_name!r} "
                    "must not include a value"
                )
        elif comparator_value == "equals":
            comparator = "equals"
        else:
            raise ValueError(
                f"Unsupported comparator {comparator_value!r} "
                f"for task {definition_name!r}"
            )
        if comparator == "equals" and (
            "value" not in raw_value or raw_value["value"] is None
        ):
            raise ValueError(
                f"An equals condition for task {definition_name!r} "
                "needs a non-null value"
            )
        condition_value = raw_value.get("value")
        if comparator == "equals":
            if condition_value == "":
                raise ValueError(
                    f"An equals condition for task {definition_name!r} "
                    "cannot compare to an empty value"
                )
            _validate_field_value(
                entity_type,
                field_name,
                condition_value,
                f"Condition for task {definition_name!r}",
            )
        conditions.append(Condition(field_name, comparator, condition_value))
    return tuple(conditions)


def load_task_definitions(raw_definitions: object) -> list[TaskDefinition]:
    """Validate decoded task-definition JSON and return typed rule objects."""
    if not is_json_array(raw_definitions):
        raise ValueError("Task definitions must be a JSON array")

    definitions: list[TaskDefinition] = []
    names: set[str] = set()
    for index, raw_value in enumerate(raw_definitions):
        if not _is_object_mapping(raw_value):
            raise ValueError(f"Task definition {index + 1} must be an object")

        name = raw_value.get("name")
        entity_value = raw_value.get("entity")
        if not isinstance(name, str) or not name:
            raise ValueError(f"Task definition {index + 1} needs a name")
        if not name.strip():
            raise ValueError(f"Task definition {index + 1} name cannot be blank")
        if name in names:
            raise ValueError(f"Task definition names must be unique: {name!r}")
        if entity_value == "Loan":
            entity_type: EntityType = "Loan"
        elif entity_value == "Borrower":
            entity_type = "Borrower"
        else:
            raise ValueError(
                f"Task {name!r} has unsupported entity type {entity_value!r}"
            )
        names.add(name)
        definitions.append(
            TaskDefinition(
                name=name,
                entity=entity_type,
                trigger_conditions=_read_conditions(
                    raw_value.get("triggerConditions"),
                    name,
                    entity_type,
                    "Trigger",
                ),
                completion_conditions=_read_conditions(
                    raw_value.get("completionConditions"),
                    name,
                    entity_type,
                    "Completion",
                ),
            )
        )
    return definitions


def _is_present(value: object) -> bool:
    """Apply the processor's definition of a populated field."""
    return value is not None and value != ""


def _condition_matches(condition: Condition, entity: Entity) -> bool:
    """Evaluate one validated condition against the entity's current data."""
    actual = entity.fields.get(condition.field)
    if condition.comparator == "exists":
        return _is_present(actual)

    expected = condition.value
    if not _is_present(actual) or not _is_present(expected):
        return False
    if isinstance(actual, str) and isinstance(expected, str):
        return actual.casefold() == expected.casefold()
    if (
        isinstance(actual, (int, float))
        and not isinstance(actual, bool)
        and isinstance(expected, (int, float))
        and not isinstance(expected, bool)
    ):
        return actual == expected
    return False


def _conditions_match(conditions: Sequence[Condition], entity: Entity) -> bool:
    """AND a non-empty condition set; an empty set is explicitly false."""
    return bool(conditions) and all(
        _condition_matches(condition, entity) for condition in conditions
    )


class TaskEngine:
    """Store entities and update task instances after each successful mutation.

    Definitions are indexed by entity type, so updating a Borrower does not
    repeatedly scan Loan rules (and vice versa).
    """

    def __init__(self, definitions: list[TaskDefinition]):
        """Create an empty store and index validated definitions by entity."""
        self._definitions_by_entity: dict[EntityType, tuple[TaskDefinition, ...]] = {
            "Loan": tuple(item for item in definitions if item.entity == "Loan"),
            "Borrower": tuple(
                item for item in definitions if item.entity == "Borrower"
            ),
        }
        self._loans: dict[str, Entity] = {}
        self._borrowers: dict[str, Entity] = {}
        self._tasks: dict[tuple[str, str, str], Task] = {}

    @property
    def tasks(self) -> Mapping[tuple[str, str, str], Task]:
        """Expose a read-only view of immutable task snapshots."""
        return MappingProxyType(self._tasks)

    def create_loan(self, identifier: str) -> None:
        """Create a Loan with no populated fields."""
        identifier = _validate_identifier(identifier, "loanIdentifier")
        if identifier in self._loans:
            raise ValueError(f"Loan {identifier!r} already exists")
        self._loans[identifier] = Entity(identifier)
        self._refresh("Loan", self._loans[identifier])

    def create_borrower(self, loan_identifier: str, borrower_identifier: str) -> None:
        """Create a Borrower belonging to an existing Loan."""
        loan_identifier = _validate_identifier(loan_identifier, "loanIdentifier")
        borrower_identifier = _validate_identifier(
            borrower_identifier, "borrowerIdentifier"
        )
        loan = self._loans.get(loan_identifier)
        if loan is None:
            raise ValueError(f"Loan {loan_identifier!r} does not exist")
        if borrower_identifier in self._borrowers:
            raise ValueError(f"Borrower {borrower_identifier!r} already exists")
        borrower = Entity(borrower_identifier)
        self._borrowers[borrower_identifier] = borrower
        loan.borrower_ids.append(borrower_identifier)
        self._refresh("Borrower", borrower)

    def set_loan_field(self, identifier: str, field_name: str, value: object) -> None:
        """Set a Loan field, or clear it by passing ``None``."""
        identifier = _validate_identifier(identifier, "loanIdentifier")
        loan = self._loans.get(identifier)
        if loan is None:
            raise ValueError(f"Loan {identifier!r} does not exist")
        self._set_field("Loan", loan, field_name, value)

    def set_borrower_field(
        self, identifier: str, field_name: str, value: object
    ) -> None:
        """Set a Borrower field, or clear it by passing ``None``."""
        identifier = _validate_identifier(identifier, "borrowerIdentifier")
        borrower = self._borrowers.get(identifier)
        if borrower is None:
            raise ValueError(f"Borrower {identifier!r} does not exist")
        self._set_field("Borrower", borrower, field_name, value)

    def _set_field(
        self, entity_type: EntityType, entity: Entity, field_name: str, value: object
    ) -> None:
        _validate_field_value(entity_type, field_name, value, f"Setting {entity_type}")
        entity.fields[field_name] = value
        self._refresh(entity_type, entity)

    def _refresh(self, entity_type: EntityType, entity: Entity) -> None:
        """Reconcile every applicable task with one entity's current fields."""
        for definition in self._definitions_by_entity[entity_type]:
            key = (definition.entity, definition.name, entity.identifier)
            task = self._tasks.get(key)
            if task is not None and task.status == "Completed":
                continue

            triggers_met = _conditions_match(definition.trigger_conditions, entity)
            if not triggers_met:
                if task is not None:
                    self._tasks[key] = Task(definition, entity.identifier, "Cancelled")
                continue

            status: TaskStatus = "Open"
            if _conditions_match(definition.completion_conditions, entity):
                status = "Completed"
            self._tasks[key] = Task(definition, entity.identifier, status)

    def action_label(self, action: dict[str, object]) -> str:
        """Return the sample-compatible display label for a validated action."""
        action_type = action.get("action")
        if action_type == "createLoan":
            return f"createLoan {action['loanIdentifier']}"
        if action_type == "createBorrower":
            return f"createBorrower {action['borrowerIdentifier']}"
        if action_type == "setLoanField":
            if action.get("value") is None:
                return f"clear {action['loanIdentifier']}.{action['field']}"
            return f"set {action['loanIdentifier']}.{action['field']}"
        if action_type == "setBorrowerField":
            if action.get("value") is None:
                return f"clear {action['borrowerIdentifier']}.{action['field']}"
            return f"set {action['borrowerIdentifier']}.{action['field']}"
        raise ValueError(f"Unsupported action type {action_type!r}")

    def apply_action(self, action: object) -> str:
        """Validate, execute, and label one decoded JSON action."""
        if not _is_object_mapping(action):
            raise ValueError("Each action must be a JSON object")
        action_type = action.get("action")
        if action_type == "createLoan":
            self.create_loan(_required_string(action, "loanIdentifier"))
        elif action_type == "createBorrower":
            self.create_borrower(
                _required_string(action, "loanIdentifier"),
                _required_string(action, "borrowerIdentifier"),
            )
        elif action_type == "setLoanField":
            value = _required_value(action)
            self.set_loan_field(
                _required_string(action, "loanIdentifier"),
                _required_string(action, "field"),
                value,
            )
        elif action_type == "setBorrowerField":
            value = _required_value(action)
            self.set_borrower_field(
                _required_string(action, "borrowerIdentifier"),
                _required_string(action, "field"),
                value,
            )
        else:
            raise ValueError(f"Unsupported action type {action_type!r}")
        return self.action_label(action)


def _required_string(action: dict[str, object], key: str) -> str:
    """Read a required, non-blank string property from an action."""
    value = action.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Action {action.get('action')!r} needs a non-empty {key}")
    return value


def _required_value(action: dict[str, object]) -> object:
    """Read an action value while allowing explicit null as a clear operation."""
    if "value" not in action:
        raise ValueError(f"Action {action.get('action')!r} needs a value")
    return action["value"]


def _validate_identifier(identifier: str, key: str) -> str:
    """Validate an entity identifier and return it unchanged."""
    if not identifier.strip():
        raise ValueError(f"{key} must be a non-empty string")
    return identifier


def render_tasks(engine: TaskEngine) -> list[str]:
    """Format all retained task instances in their creation order."""
    if not engine.tasks:
        return ["  (no tasks)"]
    return [
        f"  {task.definition.name} | {task.entity_identifier} | {task.status}"
        for task in engine.tasks.values()
    ]
