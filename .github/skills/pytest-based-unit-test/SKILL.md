---
name: pytest-based-unit-test
description: Write clear, maintainable pytest unit tests following repository conventions
---

# pytest Unit Test Skill

## Goal

Create focused pytest unit tests that verify observable behavior with the least possible setup and indirection.

## Test Style

- Prefer simple, function-based tests.
- Use descriptive names that begin with `test_` and explain the behavior under test.
- Keep tests straightforward; avoid magic logic, helper abstractions, or elaborate setup.
- Hard-code expected values when hard-coding makes a small test easier to understand.
- A test may contain multiple assertions for closely related observations of the same scenario.
- Separate genuinely different behaviors into separate test functions.
- Put tests in `tests/` and mirror the source package and module structure.
- Use pytest-compatible filenames (`test_*.py`) and keep test names discoverable.

## Arrange, Act, Assert

Structure tests in three clear phases:

1. Arrange the smallest realistic input and test setup.
2. Call the function or public behavior being tested.
3. Assert the output and relevant state directly.

Example:

```python
def test_calculate_profit_for_positive_trade():
    purchase_price = 100.0
    sale_price = 125.0

    profit = calculate_profit(purchase_price, sale_price)

    assert profit == 25.0
```

## Assertions and Parametrization

- Assert complete expected values where practical.
- Use clear assertions for the relevant behavior, keeping closely related observations in one test and avoiding implementation details.
- Use `@pytest.mark.parametrize` only when the cases share the same setup and assertion logic.
- Keep parameter names and values readable; hard-coded tables are acceptable for small case lists.

Example:

```python
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (0, "zero"),
        (1, "one"),
    ],
)
def test_format_value(value, expected):
    assert format_value(value) == expected
```

## Fixtures and Mocks

- Avoid mocks, monkeypatching, and fixture-heavy setup unless they are necessary to isolate external systems or nondeterministic dependencies.
- If a mock or monkeypatch is necessary, keep it local to the test and assert the externally relevant behavior rather than every internal call.
- Use existing pytest fixtures when they provide reusable, established setup.

## Isolation and Reliability

- Do not depend on test execution order.
- Clean up resources with existing context managers or fixtures.
- Keep tests deterministic and fast.
- If a test needs a temporary file or directory, use pytest's `tmp_path` fixture.
