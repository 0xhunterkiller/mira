# Copyright 2026 Saai Sudarsanan (0xhunterkiller)
# SPDX-License-Identifier: Apache-2.0
"""The decorators and helpers in registry.py."""
import pytest

from mira import registry
from mira.registry import Registry, Reply, accepts, describe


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


@pytest.mark.parametrize("name", ["add-item", "2fast", "!now", "has space"])
def test_name_a_scenario_cant_use_is_an_error(name):
    with pytest.raises(TypeError, match="can't be used in a scenario"):
        @registry.action(name=name)
        def f(): ...


def test_name_without_name_equals_is_an_error():
    with pytest.raises(TypeError, match=r"Write @mira.action\(name='deliver'\), with name="):
        @registry.action("deliver")
        def f(): ...


def test_loaded_twice_is_explained(fresh):
    # The same function, from interface.py run as __main__ and then imported again as 'interface'.
    def talk(): ...
    talk.__qualname__, talk.__module__ = "talk", "__main__"
    registry.action(talk)
    def again(): ...
    again.__name__, again.__qualname__, again.__module__ = "talk", "talk", "interface"
    with pytest.raises(TypeError, match="loaded twice: another file probably does 'import interface'"):
        registry.action(again)


def test_hook_with_brackets(monkeypatch):
    monkeypatch.setattr(registry.REGISTRY, "hooks", {})
    @registry.reset()
    def wipe(): ...
    assert registry.REGISTRY.hooks["reset"] is wipe


def test_hook_twice_is_an_error(monkeypatch):
    monkeypatch.setattr(registry.REGISTRY, "hooks", {})
    @registry.reset
    def one(): ...
    with pytest.raises(TypeError, match="Two @reset functions: one and two"):
        @registry.reset
        def two(): ...


@pytest.mark.parametrize("sent", [[("Ravi", None)], [("Ravi",)], ["Ravi: hi"], [(1, "hi")]])
def test_reply_sent_must_be_pairs_of_strings(sent):
    with pytest.raises(TypeError, match="Reply's sent must be \\(to, text\\) pairs of strings"):
        Reply("hi", sent=sent)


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


def test_hook_with_an_argument_is_an_error(fresh):
    with pytest.raises(TypeError, match="@mira.call_agent takes no arguments"):
        @registry.call_agent("x")
        def talk(user, text, now): ...
