"""titiler.core.algorithm."""

import json
from copy import copy
from typing import Annotated, Literal

import attr
from fastapi import HTTPException, Query
from pydantic import BeforeValidator, Field, ValidationError
from rio_tiler.models import ImageData

from titiler.core.algorithm.base import (  # noqa
    AlgorithmMetadata,
    AlgorithmtList,
    BaseAlgorithm,
)
from titiler.core.algorithm.dem import Contours, HillShade, Slope, TerrainRGB, Terrarium
from titiler.core.algorithm.image import ToBitonal, ToGrayScale
from titiler.core.algorithm.index import NormalizedIndex
from titiler.core.algorithm.math import _Max, _Mean, _Median, _Min, _Std, _Sum, _Var
from titiler.core.algorithm.ops import CastToInt, Ceil, Floor
from titiler.core.validation import validate_json

default_algorithms: dict[str, type[BaseAlgorithm]] = {
    "hillshade": HillShade,
    "slope": Slope,
    "contours": Contours,
    "normalizedIndex": NormalizedIndex,
    "terrarium": Terrarium,
    "terrainrgb": TerrainRGB,
    "cast": CastToInt,
    "ceil": Ceil,
    "floor": Floor,
    "min": _Min,
    "max": _Max,
    "median": _Median,
    "mean": _Mean,
    "std": _Std,
    "var": _Var,
    "sum": _Sum,
    "grayscale": ToGrayScale,
    "bitonal": ToBitonal,
}


class _AlgorithmChain(BaseAlgorithm):
    """Apply each algorithm to the result of the previous step."""

    steps: list[BaseAlgorithm]

    def __call__(self, img: ImageData) -> ImageData:
        """Process an image in request order."""
        for index, step in enumerate(self.steps, start=1):
            # Custom subclasses can accept different inputs than the built-ins.
            requirement = None
            if type(step) is ToGrayScale and img.count < 3:
                requirement = "grayscale requires at least 3 bands"
            elif type(step) is NormalizedIndex and img.count < 2:
                requirement = "normalizedIndex requires at least 2 bands"
            elif type(step) is ToBitonal and img.count not in (1, 3):
                requirement = "bitonal requires 1 or 3 bands"
            elif type(step) is Contours and img.count != 1:
                requirement = "contours requires 1 band"

            if requirement:
                raise HTTPException(
                    status_code=400,
                    detail=f"At step {index}, {requirement} but received {img.count}.",
                )

            if type(step) is Slope or type(step) is HillShade:
                # Gradients need two samples per axis and cropping must leave a pixel.
                minimum = max(2, 2 * step.buffer + 1)
                if min(img.width, img.height) < minimum:
                    name = type(step).__name__.lower()
                    raise HTTPException(
                        status_code=400,
                        detail=(
                            f"At step {index}, {name} requires at least "
                            f"{minimum}x{minimum} pixels but received {img.width}x{img.height}."
                        ),
                    )

            img = step(img)
        return img


@attr.s(frozen=True)
class Algorithms:
    """Algorithms."""

    data: dict[str, type[BaseAlgorithm]] = attr.ib(factory=dict)

    def get(self, name: str) -> type[BaseAlgorithm]:
        """Fetch a TMS."""
        if name not in self.data:
            raise KeyError(f"Invalid name: {name}")

        return self.data[name]

    def list(self) -> list[str]:
        """List registered Algorithm."""
        return list(self.data.keys())

    def register(
        self,
        algorithms: dict[str, BaseAlgorithm],
        overwrite: bool = False,
    ) -> "Algorithms":
        """Register Algorithm(s)."""
        for name, _algo in algorithms.items():
            if name in self.data and not overwrite:
                raise Exception(f"{name} is already a registered. Use overwrite=True.")

        return Algorithms({**self.data, **algorithms})  # type: ignore [dict-item]

    def _create_step(self, value: str, params: str | None) -> BaseAlgorithm:
        """Resolve a registered name before interpreting inline parameters."""
        name = value
        if value not in self.data:
            name, _, params = value.partition("|")
            if name not in self.data:
                raise HTTPException(
                    status_code=422, detail=f"Unknown algorithm: {name}"
                )

        try:
            kwargs = json.loads(params) if params is not None else {}
            if not isinstance(kwargs, dict):
                raise ValueError
        except (ValueError, RecursionError) as e:
            raise HTTPException(
                status_code=422, detail="Algorithm parameters must be a JSON object."
            ) from e

        try:
            return self.get(name)(**kwargs)
        except ValidationError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @property
    def dependency(self):
        """FastAPI PostProcess dependency."""

        def post_process(
            algorithm: Annotated[
                list[
                    Literal[tuple(self.data.keys())]
                    | Annotated[str, Field(pattern=r"^[^|]+\|")]
                ]
                | None,
                Query(
                    description="Repeat in execution order. Append | and a JSON object to a name to set parameters for that step."
                ),
            ] = None,
            algorithm_params: Annotated[
                str | None,
                BeforeValidator(validate_json),
                Query(
                    description="JSON parameters for a single algorithm without inline parameters."
                ),
            ] = None,
        ) -> BaseAlgorithm | None:
            """Data Post-Processing options."""
            if not algorithm:
                return None

            if isinstance(algorithm, str):
                algorithm = [algorithm]

            if algorithm_params is not None and (
                len(algorithm) != 1 or algorithm[0] not in self.data
            ):
                raise HTTPException(
                    status_code=422,
                    detail="algorithm_params requires a single algorithm without inline parameters.",
                )

            steps = [self._create_step(value, algorithm_params) for value in algorithm]
            return steps[0] if len(steps) == 1 else _AlgorithmChain(steps=steps)

        return post_process


algorithms = Algorithms(copy(default_algorithms))  # noqa
