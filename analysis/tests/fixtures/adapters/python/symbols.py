"""Symbols of every kind the Python adapter reports.

The second paragraph is left out of the excerpt.
"""

from typing import Final, TypeAlias

__all__ = ["Shape", "area", "VERSION"]

VERSION = "1.0"
_cache: dict[str, int] = {}
MAX_SIZE: Final = 10
Number: TypeAlias = int | float
type Pair[T] = tuple[T, T]
first, *rest = (1, 2, 3)
VERSION = "1.1"


class Shape:
    """A shape."""

    sides: int = 0
    NAME = "shape"

    def __init__(self, sides: int) -> None:
        self.sides = sides

    @property
    def label(self) -> str:
        return f"{self.NAME}:{self.sides}"

    class Meta:
        ordering = ["sides"]


def area(shape: Shape, *, scale: float = 1.0) -> float:
    """Return the area."""

    def helper(value: float) -> float:
        return value * scale

    return helper(shape.sides)


async def fetch[T](items: list[T]) -> T | None:
    return items[0] if items else None


if VERSION:

    def conditional() -> None:
        pass
