"""The decorators and helpers in registry.py."""
import pytest

from mira import registry
from mira.registry import Registry, Reply, Secret, accepts, describe


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    """Each test gets an empty registry, with the decorators pointing at it."""
    r = Registry()
    monkeypatch.setattr(registry, "REGISTRY", r)
    monkeypatch.setattr(registry, "action", registry._decorator(r.actions, "action"))
    monkeypatch.setattr(registry, "template", registry._decorator(r.templates, "template"))
    return r


def test_action_uses_function_name(fresh):
    @registry.action
    def deliver(sku, qty): ...
    assert fresh.actions == {"deliver": deliver}


def test_action_with_name_and_function_unchanged(fresh):
    @registry.action(name="restock")
    def add_stock(sku): return sku
    assert fresh.actions["restock"] is add_stock
    assert add_stock("x") == "x"


def test_same_name_twice_is_an_error():
    @registry.action
    def deliver(): ...
    with pytest.raises(TypeError, match="Two actions called 'deliver'"):
        @registry.action(name="deliver")
        def other(): ...


def test_hook_twice_is_an_error(monkeypatch):
    monkeypatch.setattr(registry.REGISTRY, "hooks", {})
    @registry.reset
    def one(): ...
    with pytest.raises(TypeError, match="Two @reset functions: one and two"):
        @registry.reset
        def two(): ...


def test_secret_is_a_string():
    s = Secret("unit-secret-1")
    assert s == "unit-secret-1" and isinstance(s, str) and isinstance(s, Secret)


def test_secret_is_remembered_when_made():
    Secret("  unit-secret-2 ")
    assert {"  unit-secret-2 ", "unit-secret-2"} <= registry.SECRETS


def test_empty_secret_is_not_remembered():
    before = set(registry.SECRETS)
    Secret("")
    Secret("   ")
    assert registry.SECRETS == before


@pytest.mark.parametrize("field", ["sent", "thinking", "tool_calls"])
def test_reply_refuses_a_single_string(field):
    with pytest.raises(TypeError, match=f"Reply's {field} must be a list"):
        Reply("hi", **{field: "one string"})


def test_reply():
    r = Reply("hi", sent=[("Arjun", "x")])
    assert (r.text, r.sent) == ("hi", [("Arjun", "x")])
    assert Reply().text is None and Reply().sent == []


def test_accepts():
    def two(a, b): ...
    def some(a, b=1): ...
    def any_(*args): ...
    assert accepts(two, 2) and not accepts(two, 1) and not accepts(two, 3)
    assert accepts(some, 1) and accepts(some, 2) and not accepts(some, 0)
    assert accepts(any_, 0) and accepts(any_, 5)


def test_describe():
    def deliver(sku, qty=1): ...
    assert describe(deliver) == "deliver(sku, qty=1)"
