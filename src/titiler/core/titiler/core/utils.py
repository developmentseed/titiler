"""titiler.core utilities."""

from __future__ import annotations

import re
import warnings
from collections.abc import Callable, Sequence
from typing import Any, TypedDict, TypeVar, cast
from urllib.parse import urlencode

import numpy
import pyproj
import rasterio
from fastapi import FastAPI
from fastapi._compat import (
    get_definitions,
    get_flat_models_from_fields,
    get_model_name_map,
)
from fastapi.datastructures import QueryParams
from fastapi.dependencies.models import Dependant
from fastapi.dependencies.utils import (
    get_dependant,
    get_flat_params,
    request_params_to_args,
)
from fastapi.openapi.utils import (
    _get_openapi_dependency_data,
    _get_openapi_operation_parameters,
)
from geojson_pydantic.geometries import MultiPolygon, Polygon
from morecantile import TileMatrixSet
from rasterio.dtypes import dtype_ranges
from rio_tiler.colormap import apply_cmap
from rio_tiler.errors import InvalidDatatypeWarning
from rio_tiler.models import ImageData
from rio_tiler.types import BBox, ColorMapType, IntervalTuple, ReduceOps, Selector
from rio_tiler.utils import linear_rescale, render
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route, request_response
from starlette.templating import Jinja2Templates, _TemplateResponse

from titiler.core.resources.enums import ImageType, MediaType


def rescale_array(
    array: numpy.ndarray,
    mask: numpy.ndarray,
    in_range: Sequence[IntervalTuple],
    out_range: Sequence[IntervalTuple] = ((0, 255),),
    out_dtype: str | numpy.number = "uint8",
) -> numpy.ndarray:
    """Rescale data array"""
    if len(array.shape) < 3:
        array = numpy.expand_dims(array, axis=0)

    nbands = array.shape[0]
    if len(in_range) != nbands:
        in_range = ((in_range[0]),) * nbands

    if len(out_range) != nbands:
        out_range = ((out_range[0]),) * nbands

    for bdx in range(nbands):
        array[bdx] = numpy.where(
            mask[bdx],
            linear_rescale(
                array[bdx], in_range=in_range[bdx], out_range=out_range[bdx]
            ),
            0,
        )

    return array.astype(out_dtype)


def render_image(  # noqa: C901
    image: ImageData,
    colormap: ColorMapType | None = None,
    output_format: ImageType | None = None,
    add_mask: bool = True,
    rescale: Sequence[IntervalTuple] | None = None,
    color_formula: str | None = None,
    **kwargs: Any,
) -> tuple[bytes, str]:
    """convert image data to file.

    This is adapted from https://github.com/cogeotiff/rio-tiler/blob/066878704f841a332a53027b74f7e0a97f10f4b2/rio_tiler/models.py#L698-L764
    """
    if rescale:
        image.rescale(rescale)

    if color_formula:
        image.apply_color_formula(color_formula)

    data, mask = image.data.copy(), image.mask.copy()
    input_range = dtype_ranges[str(data.dtype)]
    output_range = image.dataset_statistics or (input_range,)

    if colormap:
        data, alpha_from_cmap = apply_cmap(data, colormap)
        output_range = (dtype_ranges[str(data.dtype)],)
        # Combine both Mask from dataset and Alpha band from Colormap
        mask = numpy.where(
            mask != input_range[0], alpha_from_cmap, output_range[0][0]
        ).astype(data.dtype)

    # format-specific valid dtypes
    format_dtypes = {
        ImageType.png: ["uint8", "uint16"],
        ImageType.jpeg: ["uint8"],
        ImageType.jpg: ["uint8"],
        ImageType.webp: ["uint8"],
        ImageType.jp2: ["uint8", "int16", "uint16"],
    }

    # If output_format is not set, we choose between JPEG and PNG
    if not output_format:
        # Check if any alpha value == min datatype value (== Masked)
        is_masked = (mask == dtype_ranges[str(mask.dtype)][0]).any()
        output_format = ImageType.png if is_masked else ImageType.jpeg
        # For automatic format we make sure the output datatype
        # will be the same for both JPEG and PNG
        format_dtypes[ImageType.png] = ["uint8"]

    valid_dtypes = format_dtypes.get(output_format, [])
    if valid_dtypes and data.dtype not in valid_dtypes:
        warnings.warn(
            f"Invalid type: `{data.dtype}` for the `{output_format}` driver. "
            "Data will be rescaled using min/max type bounds or dataset_statistics.",
            InvalidDatatypeWarning,
            stacklevel=1,
        )
        data = rescale_array(data, mask, in_range=output_range)

    creation_options = {**kwargs, **output_format.profile}
    if output_format.driver == "GTiff":
        if "transform" not in creation_options:
            creation_options.update({"transform": image.transform})
        if "crs" not in creation_options and image.crs:
            creation_options.update({"crs": image.crs})

    if add_mask:
        content = render(
            data,
            mask,
            img_format=output_format.driver,
            **creation_options,
        )
    else:
        content = render(
            data,
            img_format=output_format.driver,
            **creation_options,
        )

    return content, output_format.mediatype


def bounds_to_geometry(bounds: BBox) -> Polygon | MultiPolygon:
    """Convert bounds to geometry.

    Note: if bounds are crossing the dateline separation line, a MultiPolygon geometry will be returned.

    """
    if bounds[0] > bounds[2]:
        pl = Polygon.from_bounds(-180, bounds[1], bounds[2], bounds[3])
        pr = Polygon.from_bounds(bounds[0], bounds[1], 180, bounds[3])
        return MultiPolygon(
            type="MultiPolygon",
            coordinates=[pl.coordinates, pr.coordinates],
        )
    return Polygon.from_bounds(*bounds)


T = TypeVar("T")

ValidParams = dict[str, Any]
Errors = list[Any]


def get_dependency_query_params(
    dependency: Callable,
    params: QueryParams | dict,
) -> tuple[ValidParams, Errors]:
    """Check QueryParams for Query dependency.

    1. `get_dependant` is used to get the query-parameters required by the `callable`
    2. we use `request_params_to_args` to construct arguments needed to call the `callable`
    3. we call the `callable` and catch any errors

    Important: We assume the `callable` in not a co-routine.
    """
    dep = get_dependant(path="", call=dependency)

    qp = (
        QueryParams(urlencode(params, doseq=True))
        if isinstance(params, dict)
        else params
    )
    return request_params_to_args(dep.query_params, qp)


def deserialize_query_params(
    dependency: Callable[..., T], params: QueryParams | dict
) -> tuple[T, Errors]:
    """Deserialize QueryParams for given dependency.

    Parse params as query params and deserialize with dependency.

    Important: We assume the `callable` in not a co-routine.
    """
    values, errors = get_dependency_query_params(dependency, params)
    return dependency(**values), errors


def extract_query_params(
    dependencies: list[Callable],
    params: QueryParams | dict,
) -> tuple[ValidParams, Errors]:
    """Extract query params given list of dependencies."""
    values = {}
    errors = []
    for dep in dependencies:
        query_params, dep_errors = get_dependency_query_params(dep, params)
        if query_params:
            values.update(query_params)
        errors += dep_errors
    return values, errors


def check_query_params(
    dependencies: list[Callable], params: QueryParams | dict
) -> bool:
    """Check QueryParams for Query dependency.

    1. `get_dependant` is used to get the query-parameters required by the `callable`
    2. we use `request_params_to_args` to construct arguments needed to call the `callable`
    3. we call the `callable` and catch any errors

    Important: We assume the `callable` in not a co-routine

    """
    qp = (
        QueryParams(urlencode(params, doseq=True))
        if isinstance(params, dict)
        else params
    )

    for dependency in dependencies:
        try:
            dep = get_dependant(path="", call=dependency)
            if dep.query_params:
                # call the dependency with the query-parameters values
                query_values, errors = request_params_to_args(dep.query_params, qp)
                if errors:
                    return False

                _ = dependency(**query_values)

        except Exception:
            return False

    return True


def dependencies_to_openapi_params(
    dependencies: list[Callable],
) -> list[dict[str, Any]]:
    """Extract OpenAPI query parameter schemas from a list of FastAPI dependencies.

    This Code was generated with help of Claude 2.0. See plans/openapi-params-from-dependencies.prompt.md.
    """
    all_fields = []
    seen: set[str] = set()
    for dep in dependencies:
        dependant = get_dependant(path="", call=dep)
        for field in get_flat_params(dependant):
            if field.name not in seen:
                seen.add(field.name)
                all_fields.append(field)

    if not all_fields:
        return []

    flat_models = get_flat_models_from_fields(all_fields, known_models=set())
    model_name_map = get_model_name_map(flat_models)
    field_mapping, _ = get_definitions(fields=all_fields, model_name_map=model_name_map)

    combined = Dependant(path="")
    combined.query_params = all_fields
    dependency_data = _get_openapi_dependency_data(combined)
    return _get_openapi_operation_parameters(
        dependency_data=dependency_data,
        model_name_map=model_name_map,
        field_mapping=field_mapping,
    )


def accept_media_type(accept: str, mediatypes: list[MediaType]) -> MediaType | None:
    """Return MediaType based on accept header and available mediatype.

    Links:
    - https://www.w3.org/Protocols/rfc2616/rfc2616-sec14.html
    - https://developer.mozilla.org/en-US/docs/Web/HTTP/Headers/Accept

    """
    accept_values = {}
    for m in accept.replace(" ", "").split(","):
        values = m.split(";")
        if len(values) == 1:
            name = values[0]
            quality = 1.0
        else:
            name = values[0]
            groups = dict([param.split("=") for param in values[1:]])  # type: ignore
            try:
                q = groups.get("q")
                quality = float(q) if q else 1.0
            except ValueError:
                quality = 0

        # if quality is 0 we ignore encoding
        if quality:
            accept_values[name] = quality

    # Create Preference matrix
    media_preference = {
        v: [n for (n, q) in accept_values.items() if q == v]
        for v in sorted(set(accept_values.values()), reverse=True)
    }

    # Loop through available compression and encoding preference
    for _, pref in media_preference.items():
        for media in mediatypes:
            if media.value in pref:
                return media

    # If no specified encoding is supported but "*" is accepted,
    # take one of the available compressions.
    if "*" in accept_values and mediatypes:
        return mediatypes[0]

    return None


def update_openapi(app: FastAPI) -> FastAPI:
    """Update OpenAPI response content-type.

    This function modifies the openapi route to comply with the STAC API spec's required
    content-type response header.

    Copied from https://github.com/stac-utils/stac-fastapi/blob/main/stac_fastapi/api/stac_fastapi/api/openapi.py

    MIT License

    Copyright (c) 2020 Arturo AI

    Permission is hereby granted, free of charge, to any person obtaining a copy
    of this software and associated documentation files (the "Software"), to deal
    in the Software without restriction, including without limitation the rights
    to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
    copies of the Software, and to permit persons to whom the Software is
    furnished to do so, subject to the following conditions:

    The above copyright notice and this permission notice shall be included in all
    copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
    IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
    FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
    AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
    LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
    OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
    SOFTWARE.
    """
    # Find the route for the openapi_url in the app
    openapi_route: Route = next(
        cast(Route, route)
        for route in app.router.routes
        if route.path == app.openapi_url  # type: ignore
    )
    # Store the old endpoint function so we can call it from the patched function
    old_endpoint = openapi_route.endpoint

    # Create a patched endpoint function that modifies the content type of the response
    async def patched_openapi_endpoint(req: Request) -> Response:
        # Get the response from the old endpoint function
        response = await old_endpoint(req)
        # Update the content type header in place
        response.headers["content-type"] = (
            "application/vnd.oai.openapi+json;version=3.0"
        )
        # Return the updated response
        return response

    # When a Route is accessed the `handle` function calls `self.app`. Which is
    # the endpoint function wrapped with `request_response`. So we need to wrap
    # our patched function and replace the existing app with it.
    openapi_route.app = request_response(patched_openapi_endpoint)

    # return the patched app
    return app


def create_html_response(
    request: Request,
    data: Any,
    template_name: str,
    templates: Jinja2Templates,
    title: str | None = None,
    router_prefix: str | None = None,
    **kwargs: Any,
) -> _TemplateResponse:
    """Create Template response."""
    urlpath = request.scope["path"]
    if root_path := request.scope.get("root_path"):
        urlpath = re.sub(r"^" + root_path, "", urlpath)

    if router_prefix:
        urlpath = re.sub(r"^" + router_prefix, "", urlpath)

    crumbs = []
    baseurl = str(request.base_url).rstrip("/")

    if router_prefix:
        baseurl += router_prefix

    crumbpath = str(baseurl)
    if urlpath == "/":
        urlpath = ""

    for crumb in urlpath.split("/"):
        crumbpath = crumbpath.rstrip("/")
        part = crumb
        if part is None or part == "":
            part = "Home"
        crumbpath += f"/{crumb}"
        crumbs.append({"url": crumbpath.rstrip("/"), "part": part.capitalize()})

    return templates.TemplateResponse(
        request,
        name=f"{template_name}.html",
        context={
            "response": data,
            "template": {
                "api_root": baseurl,
                "params": request.query_params,
                "title": title or template_name,
            },
            "crumbs": crumbs,
            "url": baseurl + urlpath,
            "params": str(request.url.query),
            **kwargs,
        },
    )


class TMSLimits(TypedDict):
    """TileMatrixSet Limits model."""

    tileMatrix: str
    minTileRow: int
    maxTileRow: int
    minTileCol: int
    maxTileCol: int


def tms_limits(
    tms: TileMatrixSet,
    bounds: tuple[float, float, float, float],
    zooms: tuple[int, int] | None = None,
    geographic_crs: pyproj.CRS | rasterio.crs.CRS | None = None,
) -> list[TMSLimits]:
    """Generate TileMatrixSet limits for given bounds and zoom levels."""
    if geographic_crs:
        geographic_crs = rio_crs_to_pyproj(geographic_crs)

    if zooms:
        minzoom, maxzoom = zooms
    else:
        minzoom, maxzoom = tms.minzoom, tms.maxzoom

    # Make sure to not overflow the TMS minzoom
    # if minzoom < tms.minzoom, morecantile won't be able to compute the Matrix
    minzoom = max(minzoom, tms.minzoom)

    tilematrix_limits: list[TMSLimits] = []
    for zoom in range(minzoom, maxzoom + 1):
        matrix = tms.matrix(zoom)
        ulTile = tms.tile(bounds[0], bounds[3], zoom, geographic_crs=geographic_crs)
        lrTile = tms.tile(bounds[2], bounds[1], zoom, geographic_crs=geographic_crs)
        minx, maxx = (min(ulTile.x, lrTile.x), max(ulTile.x, lrTile.x))
        miny, maxy = (min(ulTile.y, lrTile.y), max(ulTile.y, lrTile.y))
        tilematrix_limits.append(
            {
                "tileMatrix": matrix.id,
                "minTileRow": max(miny, 0),
                "maxTileRow": min(maxy, matrix.matrixHeight),
                "minTileCol": max(minx, 0),
                "maxTileCol": min(maxx, matrix.matrixWidth),
            }
        )

    return tilematrix_limits


def tms_limits_to_xml(limits: list[TMSLimits]) -> list[str]:
    """Convert TMS limits to XML."""
    xml_limits: list[str] = []
    for limit in limits:
        xml_limits.append(
            f"""<TileMatrixLimits>
                    <TileMatrix>{limit["tileMatrix"]}</TileMatrix>
                    <MinTileRow>{limit["minTileRow"]}</MinTileRow>
                    <MaxTileRow>{limit["maxTileRow"]}</MaxTileRow>
                    <MinTileCol>{limit["minTileCol"]}</MinTileCol>
                    <MaxTileCol>{limit["maxTileCol"]}</MaxTileCol>
                </TileMatrixLimits>""",
        )

    return xml_limits


def tms_to_xml(tms: TileMatrixSet, minzoom, maxzoom) -> list[str]:
    """Convert TMS Matrices to XML."""
    xml_matrices: list[str] = []
    for zoom in range(minzoom, maxzoom + 1):
        matrix = tms.matrix(zoom)
        xml_matrices.append(
            f"""<TileMatrix>
                    <ows:Identifier>{matrix.id}</ows:Identifier>
                    <ScaleDenominator>{matrix.scaleDenominator}</ScaleDenominator>
                    <TopLeftCorner>{matrix.pointOfOrigin[0]} {matrix.pointOfOrigin[1]}</TopLeftCorner>
                    <TileWidth>{matrix.tileWidth}</TileWidth>
                    <TileHeight>{matrix.tileHeight}</TileHeight>
                    <MatrixWidth>{matrix.matrixWidth}</MatrixWidth>
                    <MatrixHeight>{matrix.matrixHeight}</MatrixHeight>
                </TileMatrix>""",
        )

    return xml_matrices


def rio_crs_to_pyproj(crs: pyproj.CRS | rasterio.crs.CRS) -> pyproj.CRS:
    """Convert rasterio CRS to pyproj CRS."""
    if isinstance(crs, pyproj.CRS):
        return crs

    with rasterio.Env(OSR_WKT_FORMAT="WKT2_2018"):
        return pyproj.CRS.from_user_input(crs)


def _parse_sel(sel: list[str] | None) -> Sequence[Selector]:
    """Parse sel DSL into dictionary.

    Args:
        sel (list of str, optional): List of Selector DSL strings.

    Returns:
        list: list of dimension/values/method.

    """
    sel = sel or []

    _idx: dict[str, Any] = {}
    for s in sel:
        val: str | slice
        dim, val = s.split("=")

        if dim in _idx:
            _idx[dim].append(val)
        else:
            _idx[dim] = [val]

    # Loop through all dimension=values selectors
    # - parse method::value if provided
    # - check if multiple methods are provided for the same dimension
    # - cast values to the dimension dtype
    # - apply the selection
    selectors: list[Selector] = []
    for dimension, values in _idx.items():
        methods, values = zip(  # type: ignore
            *[v.split("::", 1) if "::" in v else (None, v) for v in values]
        )
        method_sets = {m for m in methods if m is not None}
        if len(method_sets) > 1:
            raise ValueError(
                f"Multiple selection methods provided for dimension {dimension}: {methods}"
            )
        method = method_sets.pop() if method_sets else None

        selectors.append(
            {
                "dimension": dimension,
                "values": list(values) if len(values) > 1 else list(values)[0],
                "method": method,
            }
        )

    return selectors


def _parse_reduce(reducers: list[str] | None) -> ReduceOps:
    """Parse reduce DSL into list of reducers.

    Args:
        reducers (list of str, optional): List of Reducer DSL strings.

    Returns:
        list: list of (dimension, reducer function) tuples.

    """
    if not reducers:
        return []

    REDUCERS: dict[str, Callable[..., numpy.ma.MaskedArray]] = {
        "mean": numpy.ma.mean,
        "median": numpy.ma.median,
        "sum": numpy.ma.sum,
        "prod": numpy.ma.prod,
        "min": numpy.ma.min,
        "max": numpy.ma.max,
        "std": numpy.ma.std,
        "var": numpy.ma.var,
    }

    return [
        (reducer.split("::")[0], REDUCERS[reducer.split("::")[1]])
        for reducer in reducers
    ]
