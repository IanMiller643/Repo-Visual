from typing import TYPE_CHECKING

from app.core.alpha import alpha_value

if TYPE_CHECKING:
    from app.models import User


def beta_value():
    return 1


def uses_alpha():
    return alpha_value()
