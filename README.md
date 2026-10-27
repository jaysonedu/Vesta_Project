# Vesta Loan Task Processor

A command-line tool that applies changes to in-memory Loan and Borrower records
and updates tasks from configurable condition-based definitions. It supports
multiple loans, borrowers, and task definitions in one run.

## What it does

- Creates Loans and Borrowers and maintains their parent-child relationship.
- Applies ordered actions to entity fields, including clearing fields with
  `null`.
- Creates, completes, cancels, and reopens entity-specific tasks as their
  trigger and completion conditions change.
- Prints every task after each action so the state progression is visible.
- Validates input structure, entity fields, field types, identifiers, and JSON
  syntax, reporting invalid input to standard error.

The program is a single-process, in-memory CLI. Data and task state exist only
for the duration of a run; they are not persisted between invocations.

## Requirements

- Python 3.10 or later.
- No third-party runtime dependencies.
- Optional development dependencies for static analysis, linting, and coverage.

## Quick start

From the repository root, pass the task definitions first and the actions
second:

```powershell
python .\main.py `
  .\backend-interview-new-grad\samples\full-example\tasks.json `
  .\backend-interview-new-grad\samples\full-example\actions.json
```

Each action produces output in this form. Reports are staged until the entire
action file has been validated and executed; if any action fails, the process
prints an error and does not emit a partial report:

```text
After action 1 (createLoan loan1):
  (no tasks)

After action 2 (set loan1.loanType):
  Require purchase price for purchase loans | loan1 | Open
```

Successful runs exit with status `0`. Invalid files or actions are reported to
standard error and exit with status `1`; command-line usage errors use
`argparse`'s nonzero exit status.

## Data model

| Entity | Fields | Non-null field types |
| --- | --- | --- |
| Loan | `loanAmount`, `purchasePrice` | Number (integer or decimal) |
| Loan | `loanType`, `propertyAddress` | String |
| Borrower | `birthYear` | Number (integer or decimal) |
| Borrower | `firstName`, `lastName`, `address` | String |

Each Loan can have any number of Borrowers. Every Borrower belongs to one
existing Loan. Loan IDs are unique among Loans, and Borrower IDs are unique
among Borrowers; the two ID namespaces are separate. IDs and task names must be
non-blank strings. Field values must match the declared type or be `null`.
Numeric values must be finite; booleans are not accepted as numbers.

The current validation contract is schema-only: amounts and birth years accept
any finite JSON number, including negative values and decimals. No nonnegative,
integer-only, or business range rules are enforced. This is intentional; adding
domain constraints requires product/domain approval and corresponding tests.

## Input files

The CLI accepts two UTF-8 JSON files:

1. **Task definitions** — a JSON array describing task rules.
2. **Actions** — a JSON array of operations to apply in order.

### Task definition format

Each definition has a unique, non-blank `name`, an `entity` (`"Loan"` or
`"Borrower"`), and `triggerConditions` and `completionConditions` arrays. A
condition names a valid entity `field` and uses either `"exists"` or
`"equals"`. An `"equals"` condition also has a non-null `value` compatible with
the field's type.

```json
[
  {
    "name": "Require purchase price",
    "entity": "Loan",
    "triggerConditions": [
      { "field": "loanType", "comparator": "equals", "value": "Purchase" }
    ],
    "completionConditions": [
      { "field": "purchasePrice", "comparator": "exists" }
    ]
  }
]
```

Conditions in a list are ANDed. An empty trigger list evaluates to false, so it
never creates a task. An empty completion list also evaluates to false, so the
task cannot complete.

### Action format

Supported actions are `createLoan`, `createBorrower`, `setLoanField`, and
`setBorrowerField`:

```json
[
  { "action": "createLoan", "loanIdentifier": "loan1" },
  {
    "action": "createBorrower",
    "loanIdentifier": "loan1",
    "borrowerIdentifier": "borrower1"
  },
  {
    "action": "setLoanField",
    "loanIdentifier": "loan1",
    "field": "loanType",
    "value": "Purchase"
  },
  {
    "action": "setBorrowerField",
    "borrowerIdentifier": "borrower1",
    "field": "firstName",
    "value": "Jane"
  }
]
```

Field-setting actions must include `value`; `null` clears that field. Empty
strings can be stored, but condition evaluation treats them as empty.

The loader rejects duplicate object keys and non-standard JSON numeric values
such as `NaN` and `Infinity`. It reports malformed files, unsupported actions,
unknown fields, invalid field values, missing entities, and duplicate IDs
instead of silently substituting defaults.

Each input file is limited to 10 MiB. An actions file is limited to 100,000
actions, and generated reports are limited to 64 MiB. These guardrails keep
memory and output growth bounded for this local CLI. The limits are constants
in `main.py`, not runtime configuration.

The action file is an all-or-nothing unit from the CLI user's perspective:
actions execute against an invocation-local engine and output is held in a
bounded-memory temporary spool until the entire batch succeeds. If validation
or execution fails, the spool is discarded. There is no persistent state to
roll back or retain across invocations.

## Condition evaluation

- **`exists`** matches any value other than `null` or `""`; numeric zero is
  present.
- **String `equals`** is case-insensitive using Unicode case-folding.
- **Numeric `equals`** uses numeric equality; integers and decimals compare as
  numbers.
- Booleans are not numeric values. `null` and empty strings do not match an
  `equals` condition and cannot be configured as its expected value.
- A condition's field must belong to the definition's entity type, and an
  `equals` value must match that field's declared type.

## Task lifecycle

There is at most one task for each task definition and entity instance. Tasks
are retained in the order they are first created.

1. When all trigger conditions become true, a task is created as **Open**.
2. If all completion conditions are also true, it becomes **Completed**
   immediately; otherwise, it stays Open.
3. If an unfinished task's triggers become false, it becomes **Cancelled**.
   When the triggers become true again, that same task reopens as Open, or
   completes immediately if its completion conditions are already true.
4. **Completed** is terminal and does not change state. Tasks are never
   deleted.

Only definitions for the entity changed by an action are reevaluated. Rules are
indexed by entity type; each relevant definition's conditions are checked
against the entity's current fields. After reevaluation, the CLI prints the
complete task list, as required for observable per-action state.

## Project layout

- [`main.py`](./main.py) — CLI arguments, strict JSON loading, action
  processing, output, and error reporting.
- [`task_engine.py`](./task_engine.py) — entity storage, schema validation,
  condition evaluation, task transitions, and rendering.
- [`tests/`](./tests) — unit, CLI, and sample transcript tests.
- [`pyproject.toml`](./pyproject.toml) — type-checker, linter, formatter, and
  coverage configuration.
- [`.github/workflows/ci.yml`](./.github/workflows/ci.yml) — automated checks on
  pull requests and pushes across supported Python versions on Linux and
  Windows.
- [`requirements-dev.txt`](./requirements-dev.txt) — optional development
  tools.
- [`backend-interview-new-grad/samples/`](./backend-interview-new-grad/samples)
  — example task definitions, action sequences, and expected output.

## Development and verification

Install the optional development tools:

```powershell
python -m pip install -r .\requirements-dev.txt
```

Development tools and their dependencies are pinned to exact versions in
`requirements-dev.txt` so local checks and CI install the same toolchain.
Update those pins deliberately and verify the full validation suite before
merging the update.

Run the unit tests, including the end-to-end CLI comparison for each sample:

```powershell
python -m unittest discover -s tests -v
```

Run the full validation suite:

```powershell
python -m mypy --strict main.py task_engine.py tests
python -m ruff check .
python -m ruff format --check .
python -m coverage run -m unittest discover -s tests -v
python -m coverage report
```

Coverage.py measures branch coverage and enforces 100% statement and branch
coverage for `main.py` and `task_engine.py`.

The same checks run in GitHub Actions for Python 3.10 through 3.13 on Ubuntu
and Windows.
