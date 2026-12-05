import random
import typing
from inspect import signature

import pytest

from tests.container import DIContainer
from that_depends import BaseContainer, providers
from that_depends.utils import is_set


def _sync_resource() -> typing.Iterator[float]:
    yield random.random()


async def test_container_context_decorator_preserves_callable_metadata() -> None:
    def sync_func(value: int) -> int:
        """Sync documentation."""
        return value

    async def async_func(value: int) -> int:
        """Async documentation."""
        return value

    wrapped_sync = DIContainer.context(sync_func)
    wrapped_async = DIContainer.context(async_func)

    assert wrapped_sync.__name__ == sync_func.__name__
    assert wrapped_sync.__doc__ == sync_func.__doc__
    assert signature(wrapped_sync) == signature(sync_func)
    assert wrapped_sync(1) == 1
    assert wrapped_async.__name__ == async_func.__name__
    assert wrapped_async.__doc__ == async_func.__doc__
    assert signature(wrapped_async) == signature(async_func)
    assert await wrapped_async(1) == 1


async def test_container_sync_teardown() -> None:
    await DIContainer.init_resources()
    DIContainer.tear_down_sync()
    for provider in DIContainer.providers.values():
        if isinstance(provider, providers.Resource):
            if provider._is_async:
                assert is_set(provider._context.instance)
            else:
                assert not is_set(provider._context.instance)
        if isinstance(provider, providers.Singleton):
            assert not is_set(provider._instance)


async def test_container_tear_down() -> None:
    await DIContainer.init_resources()
    await DIContainer.tear_down()
    for provider in DIContainer.providers.values():
        if isinstance(provider, providers.Resource):
            assert not is_set(provider._context.instance)
        if isinstance(provider, providers.Singleton):
            assert not is_set(provider._instance)


async def test_container_sync_tear_down_propagation() -> None:
    class _DependentContainer(BaseContainer):
        singleton = providers.Singleton(random.random)
        resource = providers.Resource(_sync_resource)

    DIContainer.connect_containers(_DependentContainer)

    await DIContainer.init_resources()

    assert isinstance(_DependentContainer.singleton._instance, float)
    assert isinstance(_DependentContainer.resource._context.instance, float)

    DIContainer.tear_down_sync()

    assert not is_set(_DependentContainer.singleton._instance)
    assert not is_set(_DependentContainer.resource._context.instance)


async def test_container_tear_down_propagation() -> None:
    async def _async_singleton() -> float:
        return random.random()

    async def _async_resource() -> typing.AsyncIterator[float]:
        yield random.random()

    class _DependentContainer(BaseContainer):
        async_singleton = providers.AsyncSingleton(_async_singleton)
        async_resource = providers.Resource(_async_resource)
        sync_singleton = providers.Singleton(random.random)
        sync_resource = providers.Resource(_sync_resource)

    DIContainer.connect_containers(_DependentContainer)

    await DIContainer.init_resources()

    assert isinstance(_DependentContainer.async_singleton._instance, float)
    assert isinstance(_DependentContainer.async_resource._context.instance, float)
    assert isinstance(_DependentContainer.sync_singleton._instance, float)
    assert isinstance(_DependentContainer.sync_resource._context.instance, float)

    await DIContainer.tear_down()

    assert not is_set(_DependentContainer.async_singleton._instance)
    assert not is_set(_DependentContainer.async_resource._context.instance)
    assert not is_set(_DependentContainer.sync_singleton._instance)
    assert not is_set(_DependentContainer.sync_resource._context.instance)


@pytest.mark.parametrize("use_async", [False, True])
async def test_container_collects_teardown_errors(*, use_async: bool) -> None:
    finalized: list[str] = []
    first_error = ValueError("first resource failed")
    last_error = RuntimeError("last resource failed")

    def create(name: str, error: Exception | None = None) -> typing.Iterator[object]:
        yield object()
        finalized.append(name)
        if error is not None:
            raise error

    class CollectTeardownContainer(BaseContainer):
        first = providers.Resource(create, "first", first_error)
        middle = providers.Resource(create, "middle")
        last = providers.Resource(create, "last", last_error)

    await CollectTeardownContainer.init_resources()
    first = await CollectTeardownContainer.first()

    if use_async:
        with pytest.raises(ExceptionGroup) as raised:
            await CollectTeardownContainer.tear_down(raise_on_error="collect")
    else:
        with pytest.raises(ExceptionGroup) as raised:
            CollectTeardownContainer.tear_down_sync(raise_on_error="collect")

    assert raised.value.exceptions == (last_error, first_error)
    assert finalized == ["last", "middle", "first"]
    assert await CollectTeardownContainer.first() is not first
    with pytest.raises(ValueError, match="first resource failed"):
        await CollectTeardownContainer.tear_down()


async def test_container_collects_errors_from_connected_async_resources() -> None:
    finalized: list[str] = []
    error = ValueError("connected resource failed")

    async def failing() -> typing.AsyncIterator[object]:
        yield object()
        finalized.append("failing")
        raise error

    async def healthy() -> typing.AsyncIterator[object]:
        yield object()
        finalized.append("healthy")

    class FailingTeardownContainer(BaseContainer):
        resource = providers.Resource(failing)

    class HealthyTeardownContainer(BaseContainer):
        resource = providers.Resource(healthy)

    class ParentTeardownContainer(BaseContainer):
        pass

    ParentTeardownContainer.connect_containers(FailingTeardownContainer, HealthyTeardownContainer)
    await ParentTeardownContainer.init_resources()

    with pytest.raises(ExceptionGroup) as raised:
        await ParentTeardownContainer.tear_down(raise_on_error="collect")

    assert raised.value.exceptions == (error,)
    assert finalized == ["failing", "healthy"]
    await ParentTeardownContainer.tear_down(raise_on_error="collect")


async def test_container_teardown_stops_at_first_error_by_default() -> None:
    finalized: list[str] = []
    error = ValueError("last resource failed")

    def healthy() -> typing.Iterator[None]:
        yield
        finalized.append("healthy")

    def failing() -> typing.Iterator[None]:
        yield
        raise error

    class FailFastTeardownContainer(BaseContainer):
        first = providers.Resource(healthy)
        last = providers.Resource(failing)

    await FailFastTeardownContainer.init_resources()

    with pytest.raises(ValueError, match="last resource failed") as raised:
        await FailFastTeardownContainer.tear_down()

    assert raised.value is error
    assert finalized == []
    await FailFastTeardownContainer.tear_down()
    assert finalized == ["healthy"]
