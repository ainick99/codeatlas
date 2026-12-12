"""Domain models."""

from dataclasses import dataclass, field


class Model:
    def validate(self) -> bool:
        return True


@dataclass
class Order(Model):
    """An order with lines."""

    lines: list[float] = field(default_factory=list)

    def total(self) -> float:
        if not self.validate():
            return 0.0
        return sum(self.lines)
