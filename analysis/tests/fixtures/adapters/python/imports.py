from __future__ import annotations

import os
import os.path as osp
import xml.etree.ElementTree
from . import sibling
from .. import parent_module
from .pkg.mod import Thing as Alias, other
from typing import TYPE_CHECKING
import typing

if TYPE_CHECKING:
    from collections.abc import Iterator
if typing.TYPE_CHECKING:
    import decimal
else:
    import fractions

try:
    import ujson as json
except ImportError:
    import json

from star_module import *


def lazy() -> None:
    import importlib
