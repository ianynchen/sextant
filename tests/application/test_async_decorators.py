"""A decorator that takes and gives an awaitable callable keeps what awaiting the decorated
`async def` gives, whether its types are written out or through a `type` statement."""

from pathlib import Path

import pytest
from test_attribute_types import _ONE, _owners

_HEAD = """from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from functools import wraps
from typing import Any, Concatenate
from app.a import One
class Other:
    def go(self): ...
type Given[S, **P, R] = Callable[Concatenate[S, P], Awaitable[R]]
type Made[S, **P, R] = Callable[Concatenate[S, P], Coroutine[Any, Any, R]]
type Plain[S, **P, R] = Callable[Concatenate[S, P], R]
"""


def _used(given: str, made: str, *, inner: str = "R") -> str:
    return f"""{_HEAD}
def named[S, **P, R](text: str) -> Callable[[{given}], {made}]:
    def outer(func: {given}) -> {made}:
        @wraps(func)
        async def inner(self: S, *args: P.args, **kwargs: P.kwargs) -> {inner}:
            try:
                return await func(self, *args, **kwargs)
            except ValueError as err:
                raise KeyError(text) from err
        return inner
    return outer
class K:
    @named('a')
    async def h(self) -> One:
        return await self.box.open()
async def f(x: K):
    (await x.h()).go()
"""


@pytest.mark.parametrize(
    ("given", "made"),
    [
        ("Given[S, P, R]", "Made[S, P, R]"),
        ("Given[S, P, R]", "Given[S, P, R]"),
        ("Plain[S, P, R]", "Plain[S, P, R]"),
        (
            "Callable[Concatenate[S, P], Awaitable[R]]",
            "Callable[Concatenate[S, P], Coroutine[Any, Any, R]]",
        ),
        ("Callable[P, Awaitable[R]]", "Callable[P, Awaitable[R]]"),
    ],
)
def test_the_decorated_function_keeps_its_awaited_type(tmp_path: Path, given: str, made: str):
    assert _owners(tmp_path, "", _used(given, made), "go")[0] == [_ONE]


@pytest.mark.parametrize("made", ["Made[S, P, Other]", "Callable[P, Awaitable[Other]]"])
def test_a_decorator_that_writes_another_type_does_not_keep_it(tmp_path: Path, made: str):
    use = _used("Given[S, P, R]", made, inner="Other")
    assert _ONE not in _owners(tmp_path, "", use, "go")[0]


@pytest.mark.parametrize("written", ["AsyncIterator[One]", "One"])
def test_an_async_generator_s_call_is_no_coroutine(tmp_path: Path, written: str):
    """`async for` over the decorated function: only a call that gives the iterator itself."""
    use = f"""{_HEAD}
def same[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    return func
class K:
    @same
    async def h(self) -> {written}:
        yield self.box.open()
async def f(x: K):
    async for one in x.h():
        one.go()
"""
    found = [_ONE] if written != "One" else []
    assert _owners(tmp_path, "", use, "go")[0] == found
