import contextlib
import contextvars
from collections.abc import Generator


class _TeardownErrors:
    def __init__(self) -> None:
        self.errors: list[Exception] = []
        self.active = True


_errors: contextvars.ContextVar[_TeardownErrors | None] = contextvars.ContextVar("teardown_errors", default=None)


@contextlib.contextmanager
def collect_teardown_errors() -> Generator[None, None, None]:
    """Collect errors for the duration of one container teardown."""
    current = _errors.get()
    if current is not None and current.active:
        yield
        return

    collected = _TeardownErrors()
    token = _errors.set(collected)
    try:
        yield
    finally:
        collected.active = False
        _errors.reset(token)
    if len(collected.errors) == 1:
        raise collected.errors[0]
    if collected.errors:
        msg = "Container teardown failed"
        raise ExceptionGroup(msg, collected.errors)


@contextlib.contextmanager
def capture_teardown_error() -> Generator[None, None, None]:
    """Record an ordinary teardown error while collection is active."""
    collected = _errors.get()
    if collected is None or not collected.active:
        yield
        return

    try:
        yield
    except Exception as error:
        if not collected.active:
            raise
        collected.errors.append(error)
