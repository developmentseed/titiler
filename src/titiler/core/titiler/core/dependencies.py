"""Common dependency."""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, cast

import numpy
from fastapi import Body, HTTPException, Query
from geojson_pydantic.features import Feature, FeatureCollection
from pydantic import AfterValidator, BeforeValidator, Field
from pydantic.types import StringConstraints
from rasterio.crs import CRS
from rio_tiler.colormap import ColorMaps, parse_color
from rio_tiler.colormap import cmap as default_cmap
from rio_tiler.types import (
    AssetType,
    AssetWithOptions,
    RIOResampling,
    VariableType,
    VariableWithOptions,
    WarpResampling,
)
from starlette.requests import Request

from titiler.core.resources.enums import ImageType, MediaType
from titiler.core.utils import _parse_reduce, _parse_sel, accept_media_type
from titiler.core.validation import (
    require_geojson_geometries,
    separated_parseable_floats_regex,
    validate_bbox,
    validate_color_formula,
    validate_crs,
    validate_rescale,
)

GeoJSONBody = Annotated[
    FeatureCollection | Feature,
    Body(description="GeoJSON Feature or FeatureCollection."),
    AfterValidator(require_geojson_geometries),
]

FeatureBody = Annotated[
    Feature,
    Body(description="GeoJSON Feature."),
    AfterValidator(require_geojson_geometries),
]


def create_colormap_dependency(cmap: ColorMaps) -> Callable:
    """Create Colormap Dependency."""

    def deps(
        colormap_name: Annotated[
            Literal[tuple(cmap.list())],  # type: ignore[valid-type]
            Query(description="Colormap name"),
        ] = None,
        colormap: Annotated[
            str | None, Query(description="JSON encoded custom Colormap")
        ] = None,
    ):
        if colormap_name:
            return cmap.get(colormap_name)

        if colormap:
            try:
                c = json.loads(
                    colormap,
                    object_hook=lambda x: {
                        int(k): parse_color(v) for k, v in x.items()
                    },
                )

                # Make sure to match colormap type
                if isinstance(c, Sequence):
                    c = [(tuple(inter), parse_color(v)) for (inter, v) in c]

                return c
            except json.JSONDecodeError as e:
                raise HTTPException(
                    status_code=400, detail="Could not parse the colormap value."
                ) from e

        return None

    return deps


ColorMapParams = create_colormap_dependency(default_cmap)


def DatasetPathParams(url: Annotated[str, Query(description="Dataset URL")]) -> str:
    """Create dataset path from args"""
    return url


@dataclass
class DefaultDependency:
    """Dataclass with dict unpacking"""

    def as_dict(self, exclude_none: bool = True) -> dict:
        """Transform dataclass to dict."""
        if exclude_none:
            return {k: v for k, v in self.__dict__.items() if v is not None}

        return dict(self.__dict__.items())


# Dependencies for simple BaseReader (e.g COGReader)
@dataclass
class BidxParams(DefaultDependency):
    """Band Indexes parameters."""

    indexes: Annotated[
        list[int] | None,
        Query(
            title="Band indexes",
            alias="bidx",
            description="Dataset band indexes",
            openapi_examples={
                "user-provided": {"value": None},
                "one-band": {"value": [1]},
                "multi-bands": {"value": [1, 2, 3]},
            },
        ),
    ] = None


@dataclass
class ExpressionParams(DefaultDependency):
    """Expression parameters."""

    expression: Annotated[
        str | None,
        Query(
            title="Band Math expression",
            description="rio-tiler's band math expression",
            openapi_examples={
                "user-provided": {"value": None},
                "simple": {"description": "Simple band math.", "value": "b1/b2"},
                "multi-bands": {
                    "description": "Semicolon (;) delimited expressions (band1: b1/b2, band2: b2+b3).",
                    "value": "b1/b2;b2+b3",
                },
            },
        ),
    ] = None


@dataclass
class BidxExprParams(ExpressionParams, BidxParams):
    """Band Indexes and Expression parameters."""

    pass


# Dependencies for  MultiBaseReader (e.g STACReader)
def _parse_assets(values: list[str]) -> list[AssetType]:
    """Parse assets with optional parameter."""
    assets: list[AssetType] = []
    for v in values:
        if "|" in v:
            asset_name, params = v.split("|", 1)
            opts: dict[str, Any] = {"name": asset_name}
            for option in params.split("|"):
                key, value = option.split("=", 1)
                if key == "bidx":
                    opts["indexes"] = list(map(int, value.split(",")))
                elif key == "expression":
                    opts["expression"] = value
                elif key == "bands":
                    opts["bands"] = value.split(",")

            asset = cast(AssetWithOptions, opts)
            assets.append(asset)
        else:
            assets.append(v)

    return assets


@dataclass
class AssetsParams(DefaultDependency):
    """Assets parameters."""

    assets: Annotated[
        list[str],
        AfterValidator(_parse_assets),
        Query(
            title="Asset names",
            description="Asset's names.",
            openapi_examples={
                "user-provided": {"value": None},
                "one-asset": {
                    "description": "Return results for asset `data`.",
                    "value": ["data"],
                },
                "multi-assets": {
                    "description": "Return results for assets `data` and `cog`.",
                    "value": ["data", "cog"],
                },
                "multi-assets-with-options": {
                    "description": "Return results for assets `data` and `cog`.",
                    "value": ["data|bidx=1", "cog|bidx=1,2"],
                },
            },
        ),
    ]


@dataclass
class AssetsExprParams(ExpressionParams, AssetsParams):
    """Assets and Expression parameters."""

    asset_as_band: Annotated[
        bool | None,
        Query(
            title="Consider asset as a 1 band dataset",
            description="Asset as Band",
        ),
    ] = None


@dataclass
class PreviewParams(DefaultDependency):
    """Common Preview parameters."""

    # NOTE: sizes dependency can either be a Query or a Path Parameter
    max_size: Annotated[int, Field(description="Maximum image size to read onto.")] = (
        1024
    )
    height: Annotated[int | None, Field(description="Force output image height.")] = (
        None
    )
    width: Annotated[int | None, Field(description="Force output image width.")] = None

    def __post_init__(self):
        """Post Init."""
        if self.width or self.height:
            self.max_size = None


@dataclass
class PartFeatureParams(DefaultDependency):
    """Common parameters for bbox and feature."""

    # NOTE: the part sizes dependency can either be a Query or a Path Parameter
    max_size: Annotated[
        int | None, Field(description="Maximum image size to read onto.")
    ] = None
    height: Annotated[int | None, Field(description="Force output image height.")] = (
        None
    )
    width: Annotated[int | None, Field(description="Force output image width.")] = None

    def __post_init__(self):
        """Post Init."""
        if self.width or self.height:
            self.max_size = None


@dataclass
class DatasetParams(DefaultDependency):
    """Low level WarpedVRT Optional parameters."""

    nodata: Annotated[
        Literal["nan", "inf", "-inf"] | int | float | None,
        Query(
            title="Nodata value",
            description="Overwrite internal Nodata value; nan or valid float values only.",
        ),
    ] = None
    unscale: Annotated[
        bool | None,
        Query(
            title="Apply internal Scale/Offset",
            description="Apply internal Scale/Offset. Defaults to `False`.",
        ),
    ] = None
    resampling_method: Annotated[
        RIOResampling | None,
        Query(
            alias="resampling",
            description="RasterIO resampling algorithm. Defaults to `nearest`.",
        ),
    ] = None
    reproject_method: Annotated[
        WarpResampling | None,
        Query(
            alias="reproject",
            description="WarpKernel resampling algorithm (only used when doing re-projection). Defaults to `nearest`.",
        ),
    ] = None

    def __post_init__(self):
        """Post Init."""
        if self.nodata is not None:
            self.nodata = numpy.nan if self.nodata == "nan" else float(self.nodata)

        if self.unscale is not None:
            self.unscale = bool(self.unscale)


RescaleType = list[tuple[float, float]]


@dataclass
class RenderingParams(DefaultDependency):
    """Image Rendering options."""

    rescale: Annotated[
        list[str] | None,
        BeforeValidator(validate_rescale),
        Query(
            title="Min/Max data Rescaling",
            description="comma (',') delimited Min,Max range. Can set multiple time for multiple bands.",
            examples=["0,2000", "0,1000", "0,10000"],  # band 1  # band 2  # band 3
        ),
    ] = None

    color_formula: Annotated[
        str | None,
        BeforeValidator(validate_color_formula),
        Query(
            title="Color Formula",
            description="rio-color formula (info: https://github.com/mapbox/rio-color)",
        ),
    ] = None

    def __post_init__(self) -> None:
        """Post Init."""
        if self.rescale:
            rescale_array = []
            for r in self.rescale:
                parsed = tuple(
                    map(
                        float,
                        r.split(","),
                    )
                )
                assert len(parsed) == 2, (
                    f"Invalid rescale values: {self.rescale}, should be of form ['min,max', 'min,max'] or [[min,max], [min, max]]"
                )
                rescale_array.append(parsed)

            self.rescale: RescaleType = rescale_array  # type: ignore


@dataclass
class ImageRenderingParams(RenderingParams):
    """Image Rendering options."""

    add_mask: Annotated[
        bool | None,
        Query(
            alias="return_mask",
            description="Add mask to the output data. Defaults to `True`",
        ),
    ] = None


@dataclass
class StatisticsParams(DefaultDependency):
    """Statistics options."""

    categorical: Annotated[
        bool | None,
        Query(
            description="Return statistics for categorical dataset. Defaults to `False`"
        ),
    ] = None
    categories: Annotated[
        list[float | int] | None,
        Query(
            alias="c",
            title="Pixels values for categories.",
            description="List of values for which to report counts.",
            examples=[1, 2, 3],
        ),
    ] = None
    percentiles: Annotated[
        list[int] | None,
        Query(
            alias="p",
            title="Percentile values",
            description="List of percentile values (default to [2, 98]).",
            examples=[2, 5, 95, 98],
        ),
    ] = None

    def __post_init__(self):
        """Set percentiles default."""
        if not self.percentiles:
            self.percentiles = [2, 98]


@dataclass
class HistogramParams(DefaultDependency):
    """Numpy Histogram options."""

    bins: Annotated[
        str | None,
        Query(
            alias="histogram_bins",
            title="Histogram bins.",
            description="""
Defines the number of equal-width bins in the given range (10, by default).

If bins is a sequence (comma `,` delimited values), it defines a monotonically increasing array of bin edges, including the rightmost edge, allowing for non-uniform bin widths.

link: https://numpy.org/doc/stable/reference/generated/numpy.histogram.html
            """,
            openapi_examples={
                "user-provided": {"value": None},
                "simple": {
                    "description": "Defines the number of equal-width bins",
                    "value": 8,
                },
                "array": {
                    "description": "Defines custom bin edges (comma `,` delimited values)",
                    "value": "0,100,200,300",
                },
            },
            pattern=r"^\d+(,\d+)*$",
        ),
    ] = None

    range: Annotated[
        str | None,
        Query(
            alias="histogram_range",
            title="Histogram range",
            description="""
Comma `,` delimited range of the bins.

The lower and upper range of the bins. If not provided, range is simply (a.min(), a.max()).

Values outside the range are ignored. The first element of the range must be less than or equal to the second.
range affects the automatic bin computation as well.

link: https://numpy.org/doc/stable/reference/generated/numpy.histogram.html
            """,
            openapi_examples={
                "user-provided": {"value": None},
                "array": {
                    "description": "Defines custom histogram range (comma `,` delimited values)",
                    "value": "0,1000",
                },
            },
            pattern=separated_parseable_floats_regex(count=2),
        ),
    ] = None

    def __post_init__(self):
        """Post Init."""
        if self.bins:
            bins = self.bins.split(",")
            if len(bins) == 1:
                self.bins = int(bins[0])  # type: ignore
            else:
                self.bins = list(map(float, bins))  # type: ignore
        else:
            self.bins = 10

        if self.range:
            parsed = list(map(float, self.range.split(",")))
            assert len(parsed) == 2, (
                f"Invalid histogram_range values: {self.range}, should be of form 'min,max'"
            )

            self.range = parsed  # type: ignore


def CoordCRSParams(
    crs: Annotated[
        str | None,
        BeforeValidator(validate_crs),
        Query(
            alias="coord_crs",
            description="Coordinate Reference System of the input coords. Default to `epsg:4326`.",
        ),
    ] = None,
) -> CRS | None:
    """Coordinate Reference System Coordinates Param."""
    if crs:
        return CRS.from_user_input(crs)

    return None


def DstCRSParams(
    crs: Annotated[
        str | None,
        BeforeValidator(validate_crs),
        Query(
            alias="dst_crs",
            description="Output Coordinate Reference System.",
        ),
    ] = None,
) -> CRS | None:
    """Coordinate Reference System Coordinates Param."""
    if crs:
        return CRS.from_user_input(crs)

    return None


def CRSParams(
    crs: Annotated[
        str | None,
        BeforeValidator(validate_crs),
        Query(
            description="Coordinate Reference System.",
        ),
    ] = None,
) -> CRS | None:
    """Coordinate Reference System Coordinates Param."""
    if crs:
        return CRS.from_user_input(crs)

    return None


def BufferParams(
    buffer: Annotated[
        float | None,
        Query(
            gt=0,
            title="Tile buffer.",
            description="Buffer on each side of the given tile. It must be a multiple of `0.5`. Output **tilesize** will be expanded to `tilesize + 2 * buffer` (e.g 0.5 = 257x257, 1.0 = 258x258).",
        ),
    ] = None,
) -> float | None:
    """Tile buffer Parameter."""
    return buffer


@dataclass
class TileParams(DefaultDependency):
    """Tile options."""

    buffer: Annotated[
        float | None,
        Query(
            gt=0,
            title="Tile buffer.",
            description="Buffer on each side of the given tile. It must be a multiple of `0.5`. Output **tilesize** will be expanded to `tilesize + 2 * buffer` (e.g 0.5 = 257x257, 1.0 = 258x258).",
        ),
    ] = None

    padding: Annotated[
        int | None,
        Query(
            gt=0,
            title="Tile padding.",
            description="Padding to apply to each tile edge. Helps reduce resampling artefacts along edges. Defaults to `0`.",
        ),
    ] = None


@dataclass
class OGCMapsParams(DefaultDependency):
    """OGC Maps options."""

    request: Request

    bbox: Annotated[
        str | None,
        BeforeValidator(validate_bbox),
        Query(
            description="Bounding box of the rendered map. The bounding box is provided as four or six coordinates.",
        ),
    ] = None

    crs: Annotated[
        str | None,
        BeforeValidator(validate_crs),
        Query(
            description="Reproject the output to the given crs.",
        ),
    ] = None

    bbox_crs: Annotated[
        str | None,
        BeforeValidator(validate_crs),
        Query(
            description="crs for the specified bbox.",
            alias="bbox-crs",
        ),
    ] = None

    height: Annotated[
        int | None,
        Query(
            description="Height of the map in pixels. If omitted and `width` is specified, defaults to the `height` maintaining a 1:1 aspect ratio. If both `width` and `height` are omitted, the server will select default dimensions.",
            gt=0,
        ),
    ] = None

    width: Annotated[
        int | None,
        Query(
            description="Width of the map in pixels. If omitted and `height` is specified, defaults to the `width` maintaining a 1:1 aspect ratio. If both `width` and `height` are omitted, the server will select default dimensions.",
            gt=0,
        ),
    ] = None

    f: Annotated[
        ImageType | None,
        Query(description="The format of the map response (e.g. png)."),
    ] = None

    max_size: int | None = field(init=False, default=None)

    format: ImageType | None = field(init=False, default=ImageType.png)

    def __post_init__(self):  # noqa: C901
        """Parse and validate."""
        if self.crs:
            self.crs = CRS.from_user_input(self.crs)  # type: ignore

        if self.bbox_crs:
            self.bbox_crs = CRS.from_user_input(self.bbox_crs)  # type: ignore

        if not self.height and not self.width:
            self.max_size = 1024

        if self.bbox:
            bounds = list(map(float, self.bbox.split(",")))
            if len(bounds) == 6:
                bounds = [bounds[0], bounds[1], bounds[3], bounds[4]]

            self.bbox = bounds  # type: ignore

        if self.f:
            self.format = ImageType[self.f]

        else:
            if media := accept_media_type(
                self.request.headers.get("accept", ""),
                [MediaType[e] for e in ImageType],
            ):
                self.format = ImageType[media.name]


def CoverScaleParams(
    cover_scale: Annotated[
        int | None,
        Query(
            description="""Scale used when generating coverage estimates of each
                raster cell by vector feature. Coverage is generated by
                rasterizing the feature at a finer resolution than the raster then using a summation to aggregate
                to the raster resolution and dividing by the square of cover_scale
                to get coverage value for each cell. Increasing cover_scale
                will increase the accuracy of coverage values; three orders
                magnitude finer resolution (cover_scale=1000) is usually enough to
                get coverage estimates with <1% error in individual edge cells coverage
                estimates, though much smaller values (e.g., cover_scale=10) are often
                sufficient (<10% error) and require less memory. Defaults to `10`.""",
            gt=0,
            le=1000,
        ),
    ] = None,
) -> int:
    """Cover Scale Parameter."""
    return cover_scale or 10


ZoomsStr = Annotated[
    str,
    StringConstraints(pattern=r"^(\*|\w+)::\d+,\d+$"),
]


def ZoomsParams(
    zooms: Annotated[
        list[ZoomsStr] | None,
        Query(
            description="Overwrite TMS min/max zoom in form of`tileMatrixSetId::minzoom,maxzoom`",
            openapi_examples={
                "user-provided": {"value": None},
                "Single": {"value": ["WebMercatorQuad::0,5"]},
                "Multiples": {"value": ["WebMercatorQuad::0,5", "WorldCRS84Quad::0,1"]},
                "All": {"value": ["*::0,5"]},
            },
        ),
    ] = None,
) -> dict[str, tuple[int, int]]:
    """tileMatrixSets Zooms Parameter."""
    if zooms:
        return {
            tms_id: tuple(map(int, zoom_range.split(",")[0:2]))  # type: ignore
            for tms_id, zoom_range in (zoom.split("::") for zoom in zooms)
        }

    return {}


def _parse_variables(values: list[str]) -> list[VariableType]:
    """Parse variables with optional parameter."""
    variables: list[VariableType] = []
    for v in values:
        if "|" in v:
            variable_name, params = v.split("|", 1)
            variable: VariableWithOptions = {"name": variable_name}
            for option in params.split("|"):
                key, value = option.split("=", 1)
                if key == "sel":
                    variable["sel"] = _parse_sel(value.split("&&"))

            variables.append(variable)
        else:
            variables.append(v)

    return variables


@dataclass
class VariablesParams(DefaultDependency):
    """Zarr Dataset Options."""

    variables: Annotated[
        list[str],
        AfterValidator(_parse_variables),
        Query(
            title="Zarr Variables",
            description="Zarr Variable (Array) name.",
            openapi_examples={
                "user-provided": {"value": None},
                "one-variable": {
                    "description": "Return results one Zarr Variable (var1).",
                    "value": ["var1"],
                },
                "multi-variables": {
                    "description": "Return results for multiple Zarr Variables (var1 and var2).",
                    "value": ["var1", "var2"],
                },
                "multi-variables-with-options": {
                    "description": "Return results for multiple Zarr Variables (var1 and var2) with options.",
                    "value": [
                        "var1|sel=time=near::2023-01-01",
                        "var2|sel=time=near::2023-01-01",
                    ],
                },
                "one-variable-with-multiple-options": {
                    "description": "Return results one Zarr Variable (var1) with multiple options.",
                    # NOTE: should this be `var1|sel=time=near::2023-01-01|sel=elevation=near::100`
                    "value": ["var1|sel=time=near::2023-01-01&&elevation=near::100"],
                },
            },
        ),
    ]


SelDimStr = Annotated[
    str,
    StringConstraints(
        pattern=r"^[^=]+=((nearest|pad|ffill|backfill|bfill)::)?([^=:]|:[^:])+$"
    ),
]

ReduceDimStr = Annotated[
    str,
    StringConstraints(
        pattern=r"^([^:]|:[^:])+::(mean|median|sum|prod|min|max|std|var|count)$"
    ),
]


@dataclass
class ZarrLayerParams(ExpressionParams, VariablesParams):
    """variable + expression + sel."""

    sel: Annotated[
        list[SelDimStr] | None,
        AfterValidator(_parse_sel),
        Query(
            description="Zarr Indexing using dimension names `{dimension}={value}` or `{dimension}={method}::{value}`.",
        ),
    ] = None

    reduce: Annotated[
        list[ReduceDimStr] | None,
        AfterValidator(_parse_reduce),
        Query(
            description="Zarr Reduction using dimension names `{dimension}={method}::{value}`.",
        ),
    ] = None


@dataclass
class ZarrDatasetParams(DefaultDependency):
    """Zarr dataset parameters."""

    nodata: Annotated[
        Literal["nan", "inf", "-inf"] | int | float | None,
        AfterValidator(lambda v: numpy.nan if v == "nan" else float(v)),
        Query(
            title="Nodata value",
            description="Overwrite internal Nodata value; nan or valid float values only.",
        ),
    ] = None
    resampling_method: Annotated[
        RIOResampling | None,
        Query(
            alias="resampling",
            description="RasterIO resampling algorithm. Defaults to `nearest`.",
        ),
    ] = None
    reproject_method: Annotated[
        WarpResampling | None,
        Query(
            alias="reproject",
            description="WarpKernel resampling algorithm (only used when doing re-projection). Defaults to `nearest`.",
        ),
    ] = None
