"""Shared array type aliases."""

from __future__ import annotations

from typing import TypeAlias

import numpy as np
from numpy.typing import NDArray

FloatArray: TypeAlias = NDArray[np.float64]
"""A float64 array, such as points, matrices or vectors."""

Image: TypeAlias = NDArray[np.uint8]
"""An 8-bit image, BGR (height x width x 3) or grey (height x width)."""
