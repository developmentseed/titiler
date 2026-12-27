"""Dependency validations."""

import re
from json import JSONDecodeError, loads

from color_operations import parse_operations as parse_color_formula
from geojson_pydantic.features import Feature, FeatureCollection
from rasterio.crs import CRS

MAX_HISTOGRAM_BINS = 10_000


def validate_rescale(rescale_strs: list[str]) -> list[str]:
    """
    Verify that rescale input matches an accepted pattern.
    :param rescale_strs: Caller-provided rescale values.
    :type rescale_strs: list[str]
    :return: Caller-provided rescale values if validated, otherwise an exception is raised.
    :rtype: list[str]
    """
    validated_rescales: list[str] = []
    for rescale_str in rescale_strs:
        error_text = "invalid rescale format"
        rescale_parts = [
            re.sub(r"[\[|\]]", "", part) for part in rescale_str.split(",")
        ]
        if len(rescale_parts) == 2:
            try:
                # Regex validation adds risk, given the different string
                # formats that can be parsed to float, so simply attempt
                # to parse.
                min = float(rescale_parts[0])
                max = float(rescale_parts[1])
            except ValueError as e:
                error_text = f"{error_text}: {e}"
            else:
                validated_rescales.append(f"{min},{max}")
                continue
        raise ValueError(error_text)
    return validated_rescales


def validate_crs(crs_str: str | None) -> str | None:
    """
    Verify that crs input matches an accepted format.
    :param crs_str: Caller-provided crs value.
    :type crs_str: str | None
    :return: Caller-provided crs value if accepted, otherwise an exception is raised.
    :rtype: str | None
    """
    if crs_str is None:
        return None
    if crs_str.startswith("[") and crs_str.endswith(
        "]"
    ):  # this block lifted from OGCMapsParams
        crs_str = crs_str[1:-1]
    try:
        # CRS does not provide a static `is_valid` check, and "many different kinds" of formats
        # are supported, making regex impractical.
        # (https://rasterio.readthedocs.io/en/latest/api/rasterio.crs.html#rasterio.crs.CRS.from_user_input)
        CRS.from_user_input(crs_str)
    except ValueError as e:
        raise ValueError("invalid CRS format") from e
    else:
        return crs_str


def validate_json(json_str: str | None) -> str | None:
    """
    Verify that json input can be parsed.
    :param json_str: Caller-provided crs value.
    :type json_str: str | None
    :return: Caller-provided json_str value if valid, otherwise an exception is raised.
    :rtype: str | None
    """
    if json_str is None:
        return None
    try:
        loads(json_str)
    except JSONDecodeError as e:
        raise ValueError("invalid JSON content") from e
    else:
        return json_str


def validate_color_formula(color_formula_str: str | None) -> str | None:
    """
    Verify that color formula can be parsed.
    :param color_formula_str: Caller-provided color formula value.
    :type color_formula_str: str | None
    :return: Caller-provided color formula value if valid, otherwise an exception is raised.
    :rtype: str | None
    """
    if color_formula_str is None:
        return None
    try:
        parse_color_formula(color_formula_str)
    except Exception as e:
        raise ValueError("invalid color formula") from e
    else:
        return color_formula_str


def validate_bbox(bbox_str: str | None) -> str | None:
    """
    Verify that bbox can be parsed.
    :param bbox_str: Caller-provided bbox value.
    :type bbox_str: str | None
    :return: Caller-provided bbox_str value if valid, otherwise an exception is raised.
    :rtype: str | None
    """
    if bbox_str is None:
        return None
    if re.match(separated_parseable_floats_regex(count=4), bbox_str) or re.match(
        separated_parseable_floats_regex(count=6), bbox_str
    ):
        return bbox_str
    raise ValueError("invalid bbox content")


def validate_histogram_bins(bins_str: str | None) -> str | None:
    """
    Verify that a number of histogram bins is within the accepted limits.
    :param bins_str: Caller-provided number of bins or comma-separated bin edges.
    :type bins_str: str | None
    :return: Caller-provided bins_str value if valid, otherwise an exception is raised.
    :rtype: str | None
    """
    # Bin edges are not checked here, the client has to send each one of them.
    if bins_str is None or not bins_str.isdecimal():
        return bins_str
    if not 1 <= int(bins_str) <= MAX_HISTOGRAM_BINS:
        raise ValueError(f"histogram_bins must be between 1 and {MAX_HISTOGRAM_BINS}")
    return bins_str


def require_geojson_geometries(
    geojson: Feature | FeatureCollection,
) -> Feature | FeatureCollection:
    """Reject a GeoJSON body in which a Feature has a null geometry."""
    if isinstance(geojson, Feature):
        if geojson.geometry is None:
            raise ValueError(
                "Feature has a null 'geometry'; this endpoint needs a geometry."
            )
        return geojson

    for i, feature in enumerate(geojson.features):
        if feature.geometry is None:
            raise ValueError(
                f"features[{i}] has a null 'geometry'; "
                "this endpoint needs a geometry for every feature.",
            )

    return geojson


def separated_parseable_floats_regex(count: int, separator: str = ",") -> str:
    """
    Generate a regular expression for n separated strings representing floats.
    :param count: Number of separated float strings to match
    :type count: int
    :param separator: Character used to separate float strings.
    :type separator: str
    :return: Generated regular expression.
    :rtype: str
    """
    parseable_float_regex = r"\s*(-)?\d+((\.\d+)(e\d+)?)?\s*"
    return "^{}$".format(
        re.escape(separator).join([parseable_float_regex for _ in range(count)])
    )
