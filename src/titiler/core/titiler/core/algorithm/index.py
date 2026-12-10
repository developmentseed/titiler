"""titiler.core.algorithm Normalized Index."""

from collections.abc import Sequence
from typing import cast

import numpy
from rio_tiler.models import ImageData

from titiler.core.algorithm.base import BaseAlgorithm

__all__ = ["NormalizedIndex"]


class NormalizedIndex(BaseAlgorithm):
    """Normalized Difference Index."""

    title: str = "Normalized Difference Index"
    description: str = "Compute normalized difference index from two bands."

    # metadata
    input_nbands: int = 2
    output_nbands: int = 1
    output_dtype: str = "float32"
    output_min: Sequence[float] = [-1.0]
    output_max: Sequence[float] = [1.0]

    def __call__(self, img: ImageData) -> ImageData:
        """Normalized difference."""
        if img.is_nd:
            raise ValueError(
                f"Cannot apply `normalized index` algorithm on image with {img.array.shape} shape."
            )

        b1 = img.array[0].astype("float32")
        b2 = img.array[1].astype("float32")
        arr = numpy.ma.MaskedArray((b2 - b1) / (b2 + b1), dtype=self.output_dtype)
        bnames = cast(list[str], img.band_descriptions)
        return ImageData(
            arr,
            assets=img.assets,
            crs=img.crs,
            bounds=img.bounds,
            band_descriptions=[
                f"({bnames[1]} - {bnames[0]}) / ({bnames[1]} + {bnames[0]})"
            ],
        )
