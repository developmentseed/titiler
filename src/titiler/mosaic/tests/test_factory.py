"""Test TiTiler mosaic Factory."""

import json
import os
import tempfile
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from threading import current_thread
from typing import Annotated, Any
from unittest.mock import patch

import attr
import morecantile
import numpy
import pytest
from cogeo_mosaic.backends import FileBackend
from cogeo_mosaic.backends import MosaicBackend as MosaicJSONBackend
from cogeo_mosaic.mosaic import MosaicJSON
from fastapi import FastAPI, Query
from owslib.wmts import WebMapTileService
from rasterio.crs import CRS
from rasterio.env import get_gdal_config
from rio_tiler.io import Reader
from rio_tiler.mosaic.methods import PixelSelectionMethod
from rio_tiler.utils import CRS_to_urn
from starlette.testclient import TestClient

from titiler.core.dependencies import DefaultDependency
from titiler.core.errors import add_exception_handlers
from titiler.core.resources.enums import OptionalHeader
from titiler.mosaic.errors import MOSAIC_STATUS_CODES
from titiler.mosaic.extensions.mosaicjson import MosaicJSONExtension
from titiler.mosaic.extensions.wmts import wmtsExtension
from titiler.mosaic.factory import MosaicTilerFactory

from .conftest import DATA_DIR, parse_img

assets = [os.path.join(DATA_DIR, asset) for asset in ["cog1.tif", "cog2.tif"]]
DEFAULT_TMS = morecantile.tms
NB_DEFAULT_TMS = len(DEFAULT_TMS.list())


@contextmanager
def tmpmosaic():
    """Create a Temporary MosaicJSON file."""
    fileobj = tempfile.NamedTemporaryFile(suffix=".json.gz", delete=False)
    fileobj.close()
    mosaic_def = MosaicJSON.from_urls(assets)
    with FileBackend(fileobj.name, mosaic_def=mosaic_def) as mosaic:
        mosaic.write(overwrite=True)

    try:
        yield fileobj.name
    finally:
        os.remove(fileobj.name)


def test_MosaicTilerFactory():
    """Test MosaicTilerFactory class."""
    mosaic = MosaicTilerFactory(
        backend=MosaicJSONBackend,
        optional_headers=[OptionalHeader.x_assets],
        router_prefix="mosaic",
    )
    assert len(mosaic.router.routes) == 12

    @dataclass
    class MosaicJSONAccessor(DefaultDependency):
        """MosaicJSON Accessor Options."""

        reverse: Annotated[
            bool,
            Query(),
        ] = False

    mosaic = MosaicTilerFactory(
        backend=MosaicJSONBackend,
        assets_accessor_dependency=MosaicJSONAccessor,
        optional_headers=[
            OptionalHeader.x_assets,
            OptionalHeader.server_timing,
        ],
        extensions=[MosaicJSONExtension(), wmtsExtension()],
        add_statistics=True,
        add_part=True,
        router_prefix="mosaic",
    )
    assert len(mosaic.router.routes) == 21

    app = FastAPI()
    app.include_router(mosaic.router, prefix="/mosaic")
    client = TestClient(app)

    response = client.get("/openapi.json")
    assert response.status_code == 200

    response = client.get("/docs")
    assert response.status_code == 200

    with tmpmosaic() as mosaic_file:
        response = client.get(
            "/mosaic/",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert response.json()["mosaicjson"]

        response = client.get(
            "/mosaic",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert response.json()["mosaicjson"]

        response = client.get(
            "/mosaic/info",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert response.json()["bounds"]

        response = client.get(
            "/mosaic/info.geojson",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/geo+json"
        assert response.json()["type"] == "Feature"

        response = client.get(
            "/mosaic/point/-74.53125,45.9956935",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert response.json()["coordinates"]
        v = response.json()["assets"]
        # one asset found
        assert len(v) == 1
        assert v[0]["name"]
        # 3 bands
        assert len(v[0]["values"]) == 3
        assert v[0]["band_names"] == ["b1", "b2", "b3"]
        assert v[0]["band_descriptions"]

        response = client.get(
            "/mosaic/point/-73,45",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert response.json()["coordinates"]
        v = response.json()["assets"]
        # two asset found
        assert len(v) == 2
        names = [asset["name"] for asset in v]
        assert names == assets

        response = client.get(
            "/mosaic/point/-73,45",
            params={"url": mosaic_file, "reverse": True},
        )
        assert response.status_code == 200
        assert response.json()["coordinates"]
        v = response.json()["assets"]
        # two asset found
        assert len(v) == 2
        names = [asset["name"] for asset in v]
        assert names == list(reversed(assets))

        # Masked values
        response = client.get(
            "/mosaic/point/-75.759,46.3847",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert response.json()["coordinates"]
        v = response.json()["assets"]
        # one asset found
        assert len(v) == 1
        assert v[0]["name"]
        # 3 bands
        assert len(v[0]["values"]) == 3
        assert v[0]["values"][0] is None
        assert v[0]["band_names"] == ["b1", "b2", "b3"]
        assert v[0]["band_descriptions"]

        response = client.get(
            "/mosaic/point/-7903683.846322423,5780349.220256353",
            params={"url": mosaic_file, "coord_crs": "epsg:3857"},
        )
        assert response.status_code == 200

        response = client.get(
            "/mosaic/tiles/WebMercatorQuad/7/37/45", params={"url": mosaic_file}
        )
        assert response.status_code == 200
        assert response.headers["X-Assets"]
        assert response.headers["Server-Timing"]
        assert response.headers["Content-Crs"]
        assert response.headers["Content-Bbox"]

        response = client.get(
            "/mosaic/tiles/WGS1984Quad/8/148/61", params={"url": mosaic_file}
        )
        assert response.status_code == 200
        assert response.headers["X-Assets"]

        # Buffer
        response = client.get(
            "/mosaic/tiles/WebMercatorQuad/7/37/45.npy",
            params={"url": mosaic_file, "buffer": 10},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/x-binary"
        npy_tile = numpy.load(BytesIO(response.content))
        assert npy_tile.shape == (4, 276, 276)  # mask + data

        response = client.get(
            "/mosaic/WebMercatorQuad/tilejson.json",
            params={
                "url": mosaic_file,
                "tile_format": "png",
                "minzoom": 6,
                "maxzoom": 9,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert (
            "http://testserver/mosaic/tiles/WebMercatorQuad/{z}/{x}/{y}.png?url="
            in body["tiles"][0]
        )
        assert body["minzoom"] == 6
        assert body["maxzoom"] == 9

        response = client.get(
            "/mosaic/WebMercatorQuad/tilejson.json",
            params={
                "url": mosaic_file,
                "tile_format": "png",
                "minzoom": 6,
                "maxzoom": 9,
                "tileMatrixSetId": "WebMercatorQuad",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert (
            "http://testserver/mosaic/tiles/WebMercatorQuad/{z}/{x}/{y}.png?url="
            in body["tiles"][0]
        )
        assert body["minzoom"] == 6
        assert body["maxzoom"] == 9
        assert "tileMatrixSetId" not in body["tiles"][0]

        response = client.get(
            "/mosaic/WMTSCapabilities.xml",
            params={
                "url": mosaic_file,
                "tile_format": "png",
            },
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/xml"

        response = client.post(
            "/mosaic/validate",
            json=MosaicJSON.from_urls(assets).model_dump(),
        )
        assert response.status_code == 200

        response = client.get(
            "/mosaic/tiles/WebMercatorQuad/7/36/45/assets",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert all(
            filepath.split("/")[-1] in ["cog1.tif"] for filepath in response.json()
        )

        response = client.get(
            "/mosaic/tiles/WGS1984Quad/8/148/61/assets",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert all(
            filepath.split("/")[-1] in ["cog1.tif", "cog2.tif"]
            for filepath in response.json()
        )

        response = client.get(
            "/mosaic/point/-71,46/assets", params={"url": mosaic_file}
        )
        assert response.status_code == 200
        assert response.json() == assets

        response = client.get(
            "/mosaic/point/-71,46/assets", params={"url": mosaic_file, "reverse": True}
        )
        assert response.status_code == 200
        assert response.json() == list(reversed(assets))

        response = client.get(
            "/mosaic/point/-7903683.846322423,5780349.220256353/assets",
            params={"url": mosaic_file, "coord_crs": "epsg:3857"},
        )
        assert response.status_code == 200
        assert all(
            filepath.split("/")[-1] in ["cog1.tif", "cog2.tif"]
            for filepath in response.json()
        )

        response = client.get(
            "/mosaic/bbox/-75.9375,43.06888777416962,-73.125,45.089035564831015/assets",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert all(
            filepath.split("/")[-1] in ["cog1.tif", "cog2.tif"]
            for filepath in response.json()
        )

        response = client.get(
            "/mosaic/bbox/-8453323.83211421,5322463.153553393,-8140237.76425813,5635549.221409473/assets",
            params={"url": mosaic_file, "coord_crs": "epsg:3857"},
        )
        assert response.status_code == 200
        assert all(
            filepath.split("/")[-1] in ["cog1.tif", "cog2.tif"]
            for filepath in response.json()
        )

        response = client.get(
            "/mosaic/bbox/10,10,11,11/assets",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert response.json() == []

        # OGC Tileset
        response = client.get(f"/mosaic/tiles?url={mosaic_file}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/json"
        resp = response.json()
        assert len(resp["tilesets"]) == NB_DEFAULT_TMS

        first_tms = resp["tilesets"][0]
        first_id = DEFAULT_TMS.list()[0]
        assert first_id in first_tms["title"]
        assert len(first_tms["links"]) == 2  # no link to the tms definition

        response = client.get(
            f"/mosaic/tiles?url={mosaic_file}", headers={"Accept": "text/html"}
        )
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]

        response = client.get("/mosaic/tiles", params={"url": mosaic_file, "f": "html"})
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]

        response = client.get(f"/mosaic/tiles/WebMercatorQuad?url={mosaic_file}")
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/json"
        resp = response.json()
        # covers only 3 zoom levels
        assert len(resp["tileMatrixSetLimits"]) == 3

        response = client.get(
            "/mosaic/tiles/WebMercatorQuad",
            params={"url": mosaic_file, "minzoom": 0, "maxzoom": 1},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/json"
        resp = response.json()
        # covers only 2 zoom levels
        assert len(resp["tileMatrixSetLimits"]) == 2

        response = client.get(
            f"/mosaic/tiles/WebMercatorQuad?url={mosaic_file}",
            headers={"Accept": "text/html"},
        )
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]

        response = client.get(
            "/mosaic/tiles/WebMercatorQuad", params={"url": mosaic_file, "f": "html"}
        )
        assert response.status_code == 200
        assert "text/html" in response.headers["content-type"]

        response = client.get(
            "/mosaic/bbox/-74,45,-73,46.png",
            params={"url": mosaic_file, "dst_crs": "EPSG:3857"},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.headers["X-Assets"]
        assert response.headers["Server-Timing"]
        assert response.headers["Content-Crs"]
        assert response.headers["Content-Bbox"]

        meta = parse_img(response.content)
        assert meta["width"] == 258
        assert meta["height"] == 367

        response = client.get(
            "/mosaic/bbox/-74,45,-73,46/100x50.png",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.headers["X-Assets"]
        assert response.headers["Server-Timing"]
        assert response.headers["Content-Crs"]
        assert response.headers["Content-Bbox"]

        meta = parse_img(response.content)
        assert meta["width"] == 100
        assert meta["height"] == 50

        # test /feature

        feat = {
            "type": "Polygon",
            "coordinates": [
                [
                    [-74, 45],
                    [-74, 46],
                    [-73, 46],
                    [-73, 45],
                    [-74, 45],
                ]
            ],
        }
        response = client.post(
            "/mosaic/feature",
            params={"url": mosaic_file, "dst_crs": "EPSG:3857"},
            json={"type": "Feature", "properties": {}, "geometry": feat},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        assert response.headers["X-Assets"]
        assert response.headers["Server-Timing"]
        assert response.headers["Content-Crs"]
        assert response.headers["Content-Bbox"]
        meta = parse_img(response.content)
        assert meta["width"] == 258
        assert meta["height"] == 367

        response = client.post(
            "/mosaic/feature",
            params={"url": mosaic_file, "max_size": 200, "dst_crs": "EPSG:3857"},
            json={"type": "Feature", "properties": {}, "geometry": feat},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        meta = parse_img(response.content)
        assert meta["width"] == 141
        assert meta["height"] == 200

        response = client.post(
            "/mosaic/feature",
            params={"url": mosaic_file},
            json={"type": "Feature", "properties": {}, "geometry": None},
        )

        assert response.status_code == 422

        response = client.post(
            "/mosaic/feature.png",
            params={"url": mosaic_file},
            json={"type": "Feature", "properties": {}, "geometry": feat},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"

        response = client.post(
            "/mosaic/feature/150x50.png",
            params={"url": mosaic_file},
            json={"type": "Feature", "properties": {}, "geometry": feat},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        meta = parse_img(response.content)
        assert meta["width"] == 150
        assert meta["height"] == 50


@patch("titiler.mosaic.factory.MOSAIC_THREADS", new=2)
def test_MosaicTilerFactory_WithGdalEnv():
    """Mosaic workers inherit the request's GDAL options before opening datasets."""
    observed = {}

    def backend(path, **kwargs):
        kwargs["reader_options"]["request_thread"] = current_thread()
        return FileBackend(path, **kwargs)

    def read_asset(path, request_thread, **kwargs):
        assert current_thread() is not request_thread
        observed[path] = get_gdal_config("GDAL_INGESTED_BYTES_AT_OPEN")
        return Reader(path, **kwargs)

    def gdal_env(header_size: int):
        return {"GDAL_INGESTED_BYTES_AT_OPEN": header_size}

    mosaic = MosaicTilerFactory(
        backend=backend,
        dataset_reader=read_asset,
        environment_dependency=gdal_env,
    )
    app = FastAPI()
    app.include_router(mosaic.router)

    with tmpmosaic() as mosaic_file, TestClient(app) as client:
        for size in (32768, 65536):
            response = client.get(
                "/point/-73,45", params={"url": mosaic_file, "header_size": size}
            )
            assert response.status_code == 200
            assert observed == dict.fromkeys(assets, size)


@dataclass
class BackendParams(DefaultDependency):
    """Backend options to overwrite min/max zoom."""

    minzoom: int = 4
    maxzoom: int = 8


def test_MosaicTilerFactory_BackendParams():
    """Test MosaicTilerFactory factory with Backend dependency."""
    mosaic = MosaicTilerFactory(
        backend=FileBackend,
        backend_dependency=BackendParams,
        router_prefix="/mosaic",
    )
    app = FastAPI()
    app.include_router(mosaic.router, prefix="/mosaic")
    client = TestClient(app)

    with tmpmosaic() as mosaic_file:
        response = client.get(
            "/mosaic/WebMercatorQuad/tilejson.json",
            params={"url": mosaic_file},
        )
        assert response.json()["minzoom"] == 4
        assert response.json()["maxzoom"] == 8


def _multiply_by_two(data, mask):
    mask.fill(255)
    data = data * 2
    return data, mask


def test_MosaicTilerFactory_PixelSelectionParams():
    """Test MosaicTilerFactory factory with a customized default PixelSelectionMethod."""
    mosaic = MosaicTilerFactory(backend=MosaicJSONBackend, router_prefix="/mosaic")
    mosaic_highest = MosaicTilerFactory(
        backend=MosaicJSONBackend,
        pixel_selection_dependency=lambda: PixelSelectionMethod.highest.value,
        router_prefix="/mosaic_highest",
    )

    app = FastAPI()
    app.include_router(mosaic.router, prefix="/mosaic")
    app.include_router(mosaic_highest.router, prefix="/mosaic_highest")
    client = TestClient(app)

    with tmpmosaic() as mosaic_file:
        response = client.get(
            "/mosaic/tiles/WebMercatorQuad/7/37/45.npy", params={"url": mosaic_file}
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/x-binary"
        npy_tile = numpy.load(BytesIO(response.content))
        assert npy_tile.shape == (4, 256, 256)  # mask + data

        response = client.get(
            "/mosaic_highest/tiles/WebMercatorQuad/7/37/45.npy",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/x-binary"
        npy_tile_highest = numpy.load(BytesIO(response.content))
        assert npy_tile_highest.shape == (4, 256, 256)  # mask + data

        assert (npy_tile != npy_tile_highest).any()


@patch("titiler.mosaic.factory.MOSAIC_STRICT_ZOOM", new=True)
def test_MosaicTilerFactory_strict_zoom():
    """Test MosaicTilerFactory factory with STRICT Zoom Mode"""
    mosaic = MosaicTilerFactory(backend=MosaicJSONBackend)
    app = FastAPI()
    app.include_router(mosaic.router)

    with TestClient(app) as client:
        with tmpmosaic() as mosaic_file:
            response = client.get(
                "/tiles/WebMercatorQuad/7/37/45.png", params={"url": mosaic_file}
            )
            assert response.status_code == 200

            response = client.get(
                "/tiles/WebMercatorQuad/6/18/22.png", params={"url": mosaic_file}
            )
            assert response.status_code == 400
            assert "Invalid ZOOM level 6" in response.text

            response = client.get(
                "/tiles/WebMercatorQuad/11/594/734.png", params={"url": mosaic_file}
            )
            assert response.status_code == 400
            assert "Invalid ZOOM level 11" in response.text


@dataclass
class AssetsAccessParams(DefaultDependency):
    """Backend options to overwrite min/max zoom."""

    limit: Annotated[int, Query()] = 10


@attr.s
class CustomBackend(FileBackend):
    """Custom FileBackend."""

    def get_assets(
        self,
        x: int,
        y: int,
        z: int,
        limit: int | None = None,
        **kwargs: Any,
    ) -> list[str]:
        """Find assets."""
        assets = super().get_assets(x, y, z)

        if limit and len(assets) > limit:
            return assets[:limit]

        return assets


def test_MosaicTilerFactory_asset_accessor():
    """Test MosaicTilerFactory factory with Backend dependency."""
    mosaic = MosaicTilerFactory(
        backend=CustomBackend,
        router_prefix="/mosaic",
        assets_accessor_dependency=AssetsAccessParams,
    )
    app = FastAPI()
    app.include_router(mosaic.router, prefix="/mosaic")
    client = TestClient(app)

    with tmpmosaic() as mosaic_file:
        response = client.get(
            "/mosaic/tiles/WGS1984Quad/8/148/61/assets",
            params={"url": mosaic_file},
        )
        assert response.status_code == 200
        assert len(response.json()) == 2

        response = client.get(
            "/mosaic/tiles/WGS1984Quad/8/148/61/assets",
            params={"url": mosaic_file, "limit": 1},
        )
        assert response.status_code == 200
        assert len(response.json()) == 1


def test_ogc_maps_mosaic():
    """Test TilerFactory class."""
    mosaic = MosaicTilerFactory(
        backend=MosaicJSONBackend,
        add_ogc_maps=True,
    )
    app = FastAPI()
    app.include_router(mosaic.router)
    add_exception_handlers(app, MOSAIC_STATUS_CODES)

    assert (
        "https://www.opengis.net/spec/ogcapi-maps-1/1.0/conf/core" in mosaic.conforms_to
    )

    with TestClient(app) as client:
        with tmpmosaic() as mosaic_file:
            # Conformance Class “Core”
            response = client.get("/map", params={"url": mosaic_file})
            assert response.status_code == 501

            # Conformance Class “Spatial Subsetting”
            # /conf/spatial-subsetting/bbox-crs
            response = client.get(
                "/map",
                params={
                    "url": mosaic_file,
                    "bbox": "-74,45,-73,46",
                },
            )
            headers = response.headers
            # Default CRS for Mosaic is EPSG:4326
            assert (
                headers["Content-Crs"] == "<http://www.opengis.net/def/crs/EPSG/0/4326>"
            )
            assert headers["Content-Bbox"] == "-74.0,45.0,-73.0,46.0"
            assert headers["content-type"] == "image/png"

        response = client.get(
            "/map",
            params={
                "url": mosaic_file,
                # tile 9-151-184
                "bbox": "-8218509.281222152,5557277.704445455,-8140237.7642581295,5635549.221409475",
                "bbox-crs": "http://www.opengis.net/def/crs/EPSG/0/3857",
            },
        )
        headers = response.headers
        assert headers["Content-Crs"] == "<http://www.opengis.net/def/crs/EPSG/0/4326>"
        assert (
            headers["Content-Bbox"]
            == "-73.828125,44.590467181308846,-73.125,45.08903556483102"
        )
        assert headers["content-type"] == "image/png"

        response = client.get(
            "/map",
            params={
                "url": mosaic_file,
                # tile 9-151-184
                "bbox": "-8218509.281222152,5557277.704445455,-8140237.7642581295,5635549.221409475",
                "bbox-crs": "[EPSG:3857]",
            },
        )
        headers = response.headers
        assert headers["Content-Crs"] == "<http://www.opengis.net/def/crs/EPSG/0/4326>"
        assert (
            headers["Content-Bbox"]
            == "-73.828125,44.590467181308846,-73.125,45.08903556483102"
        )
        assert headers["content-type"] == "image/png"

        response = client.get(
            "/map",
            params={
                "url": mosaic_file,
                # tile 9-151-184
                "bbox": "-8218509.281222152,5557277.704445455,-8140237.7642581295,5635549.221409475",
                "bbox-crs": "[EPSG:3857]",
                "crs": "[EPSG:3857]",
            },
        )
        assert response.status_code == 200
        headers = response.headers
        assert headers["Content-Crs"] == "<http://www.opengis.net/def/crs/EPSG/0/3857>"
        assert (
            headers["Content-Bbox"]
            == "-8218509.281222152,5557277.704445455,-8140237.7642581295,5635549.221409475"
        )
        assert headers["content-type"] == "image/png"

        response = client.get(
            "/map",
            params={
                "url": mosaic_file,
                # tile 4-4-5
                "bbox": "-10018754.171394622,5009377.085697312,-7514065.628545966,7514065.628545966",
                "bbox-crs": "[EPSG:3857]",
                "crs": "[EPSG:3857]",
            },
        )
        assert response.status_code == 200
        headers = response.headers
        assert headers["Content-Crs"] == "<http://www.opengis.net/def/crs/EPSG/0/3857>"
        assert (
            headers["Content-Bbox"]
            == "-10018754.171394622,5009377.085697312,-7514065.628545966,7514065.628545966"
        )
        assert headers["content-type"] == "image/png"
        meta = parse_img(response.content)
        assert meta["width"] == 1024  # default max size
        assert meta["height"] == 1024

        response = client.get(
            "/map",
            params={
                "url": mosaic_file,
                "bbox": "-74,45,-73,46",
            },
            headers={"Accept": "image/jpeg"},
        )
        headers = response.headers
        assert headers["content-type"] == "image/jpeg"

        response = client.get(
            "/map",
            params={
                "url": mosaic_file,
                "bbox": "-74,45,-73,46",
                "f": "tiff",
            },
        )
        headers = response.headers
        assert headers["content-type"] == "image/tiff; application=geotiff"

        # Conformance Class “Scaling”
        response = client.get(
            "/map",
            params={
                "url": mosaic_file,
                "bbox": "-74,45,-73,46",
                "width": 256,
            },
        )
        assert response.status_code == 200
        headers = response.headers
        assert headers["content-type"] == "image/png"
        meta = parse_img(response.content)
        assert meta["width"] == 256
        assert meta["height"] == 256

        response = client.get(
            "/map",
            params={
                "url": mosaic_file,
                "bbox": "-74,45,-73,46",
                "width": -256,
            },
        )
        assert response.status_code == 422

        # /req/scaling/height-definition
        response = client.get(
            "/map",
            params={
                "url": mosaic_file,
                "bbox": "-74,45,-73,46",
                "height": 256,
            },
        )
        assert response.status_code == 200
        headers = response.headers
        assert headers["content-type"] == "image/png"
        meta = parse_img(response.content)
        assert meta["width"] == 256
        assert meta["height"] == 256

        response = client.get(
            "/map",
            params={
                "url": mosaic_file,
                "height": -256,
            },
        )
        assert response.status_code == 422


def test_wmts_extension_mosaic():
    """Test wmtsExtension extension."""
    mosaic = MosaicTilerFactory(
        backend=MosaicJSONBackend,
        get_renders=lambda obj: {
            "one_band_limit": {
                "tilematrixsets": {
                    "WebMercatorQuad": [0, 1],
                },
                "spatial_extent": (-180, -90, 180, 90),
                "bidx": [1, 2, 3],
                "rescale": [[0, 10000], [0, 5000], [0, 1000]],
            },
            "one_band": {
                "bidx": [1],
                "rescale": ["0,10000"],
            },
        },
        extensions=[wmtsExtension()],
    )
    app = FastAPI()
    app.include_router(mosaic.router)
    add_exception_handlers(app, MOSAIC_STATUS_CODES)

    with TestClient(app) as client:
        with tmpmosaic() as mosaic_file:
            response = client.get(f"/WMTSCapabilities.xml?url={mosaic_file}")
            assert response.status_code == 200
            assert response.headers["content-type"] == "application/xml"
            meta = parse_img(response.content)
            assert meta["driver"] == "WMTS"

            wmts = WebMapTileService(
                f"/WMTSCapabilities.xml?url={mosaic_file}", xml=response.content
            )
            assert wmts.version == "1.0.0"
            assert len(wmts.contents) == 39  # (2 renders + default) x 13 TMS

            layer = wmts.contents[f"{mosaic_file}_WebMercatorQuad_default"]
            assert ["7", "8", "9"] == list(
                layer.tilematrixsetlinks["WebMercatorQuad"].tilematrixlimits
            )

            layer = wmts.contents[f"{mosaic_file}_WebMercatorQuad_one_band_limit"]
            assert ["0", "1"] == list(
                layer.tilematrixsetlinks["WebMercatorQuad"].tilematrixlimits
            )

            # Overwrite zoom levels via query params
            response = client.get(
                f"/WMTSCapabilities.xml?url={mosaic_file}&zooms=WebMercatorQuad::0,2"
            )
            assert response.status_code == 200

            wmts = WebMapTileService(
                f"/WMTSCapabilities.xml?url={mosaic_file}&zooms=WebMercatorQuad:::0,2",
                xml=response.content,
            )
            assert wmts.version == "1.0.0"
            assert len(wmts.contents) == 39  # (2 renders + default) x 13 TMS

            layer = wmts.contents[f"{mosaic_file}_WebMercatorQuad_default"]
            assert ["0", "1", "2"] == list(
                layer.tilematrixsetlinks["WebMercatorQuad"].tilematrixlimits
            )

            layer = wmts.contents[f"{mosaic_file}_WebMercatorQuad_one_band_limit"]
            assert ["0", "1"] == list(
                layer.tilematrixsetlinks["WebMercatorQuad"].tilematrixlimits
            )


def test_wmts_extension_mosaic_crs_without_urn():
    """Test BoundingBox CRS fallback to WKT when the CRS cannot be resolved to a URN.

    ref: https://github.com/developmentseed/titiler/issues/1043
    """
    # Custom CRS (tweaked polar stereographic) which cannot be resolved to an authority
    custom_crs = CRS.from_proj4(
        "+proj=stere +lat_0=90 +lat_ts=71.3 +lon_0=-42.5 +x_0=0 +y_0=0 +a=6378137.1 +b=6356752.3 +units=m +no_defs"
    )
    assert CRS_to_urn(custom_crs) is None

    mosaic = MosaicTilerFactory(
        backend=MosaicJSONBackend,
        extensions=[wmtsExtension(crs=custom_crs)],
    )
    app = FastAPI()
    app.include_router(mosaic.router)
    add_exception_handlers(app, MOSAIC_STATUS_CODES)

    with TestClient(app) as client:
        with tmpmosaic() as mosaic_file:
            with pytest.warns(UserWarning, match="Could not resolve a URN for CRS"):
                response = client.get(f"/WMTSCapabilities.xml?url={mosaic_file}")
            assert response.status_code == 200

            root = ET.fromstring(response.content)
            bboxes = root.findall(".//{http://www.opengis.net/ows/1.1}BoundingBox")
            assert bboxes
            for bbox in bboxes:
                assert bbox.attrib["crs"] == custom_crs.to_wkt()


def test_optional_headers():
    """Test TilerFactory class."""
    mosaic = MosaicTilerFactory(
        backend=MosaicJSONBackend,
        optional_headers=[OptionalHeader.projjson_crs],
        add_part=True,
    )
    app = FastAPI()
    app.include_router(mosaic.router)
    add_exception_handlers(app, MOSAIC_STATUS_CODES)

    with TestClient(app) as client:
        with tmpmosaic() as mosaic_file:
            response = client.get(
                "/bbox/-74,45,-73,46.png",
                params={"url": mosaic_file, "dst_crs": "EPSG:3857"},
            )
            headers = response.headers
            assert "content-crs-json" in headers
            projjson_crs = json.loads(headers["content-crs-json"])
            assert CRS.from_user_input(projjson_crs).to_epsg() == 3857


def test_mosaic_statistics_featurecollection():
    """Test statistics endpoint with FeatureCollection containing multiple distinct features.

    Regression test for bug where pixel_selection state from feature N
    carried over to feature N+1, causing ValueError when features have
    different pixel dimensions.
    """
    mosaic = MosaicTilerFactory(
        backend=MosaicJSONBackend,
        add_statistics=True,
        router_prefix="mosaic",
    )
    app = FastAPI()
    app.include_router(mosaic.router, prefix="/mosaic")
    client = TestClient(app)

    # Two distinct polygons within the mosaic bounds but different sizes
    # mosaic bounds: [-75.98, 44.93, -71.33, 47.09]
    feature_a = {
        "type": "Feature",
        "properties": {},
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [-74.5, 45.5],
                    [-74.5, 46.0],
                    [-74.0, 46.0],
                    [-74.0, 45.5],
                    [-74.5, 45.5],
                ]
            ],
        },
    }

    feature_b = {
        "type": "Feature",
        "properties": {},
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [-73.5, 45.0],
                    [-73.5, 45.3],
                    [-73.0, 45.3],
                    [-73.0, 45.0],
                    [-73.5, 45.0],
                ]
            ],
        },
    }

    with tmpmosaic() as mosaic_file:
        # Test 1: Single Feature works
        response = client.post(
            "/mosaic/statistics",
            params={"url": mosaic_file},
            json=feature_a,
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/geo+json"
        resp = response.json()
        assert resp["type"] == "Feature"
        assert "statistics" in resp["properties"]

        # Null geometry
        response = client.post(
            "/mosaic/statistics",
            params={"url": mosaic_file},
            json={"type": "Feature", "properties": {}, "geometry": None},
        )

        assert response.status_code == 422

        # Test 2: FeatureCollection with 1 feature works
        fc_single = {"type": "FeatureCollection", "features": [feature_a]}
        response = client.post(
            "/mosaic/statistics",
            params={"url": mosaic_file},
            json=fc_single,
        )
        assert response.status_code == 200
        resp = response.json()
        assert resp["type"] == "FeatureCollection"
        assert len(resp["features"]) == 1
        assert "statistics" in resp["features"][0]["properties"]

        # Test 3: FeatureCollection with 2 DISTINCT features
        # This was the bug - pixel_selection state from feature_a
        # caused ValueError when processing feature_b
        fc_multi = {"type": "FeatureCollection", "features": [feature_a, feature_b]}
        response = client.post(
            "/mosaic/statistics",
            params={"url": mosaic_file},
            json=fc_multi,
        )
        assert response.status_code == 200
        resp = response.json()
        assert resp["type"] == "FeatureCollection"
        assert len(resp["features"]) == 2
        assert "statistics" in resp["features"][0]["properties"]
        assert "statistics" in resp["features"][1]["properties"]
        # Each feature should have its own statistics
        stats_a = resp["features"][0]["properties"]["statistics"]
        stats_b = resp["features"][1]["properties"]["statistics"]
        assert len(stats_a) > 0
        assert len(stats_b) > 0


def test_mosaic_statistics_featurecollection_missing_assets():
    """A feature without assets should not discard the statistics of the others."""
    mosaic = MosaicTilerFactory(
        backend=MosaicJSONBackend,
        add_statistics=True,
        router_prefix="mosaic",
    )
    app = FastAPI()
    app.include_router(mosaic.router, prefix="/mosaic")
    add_exception_handlers(app, MOSAIC_STATUS_CODES)
    client = TestClient(app)

    feature = {
        "type": "Feature",
        "properties": {},
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [-74.5, 45.5],
                    [-74.5, 46.0],
                    [-74.0, 46.0],
                    [-74.0, 45.5],
                    [-74.5, 45.5],
                ]
            ],
        },
    }
    missing_assets = {
        "type": "Feature",
        "properties": {},
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [
                    [-80.0, 40.0],
                    [-80.0, 40.5],
                    [-79.5, 40.5],
                    [-79.5, 40.0],
                    [-80.0, 40.0],
                ]
            ],
        },
    }

    with tmpmosaic() as mosaic_file:
        response = client.post(
            "/mosaic/statistics",
            params={"url": mosaic_file},
            json={
                "type": "FeatureCollection",
                "features": [feature, missing_assets],
            },
        )
        assert response.status_code == 200
        resp = response.json()
        assert len(resp["features"]) == 2
        assert resp["features"][0]["properties"]["statistics"]
        assert resp["features"][1]["properties"]["statistics"] == {}
        assert resp["features"][1]["properties"]["used_assets"] == []

        response = client.post(
            "/mosaic/statistics",
            params={"url": mosaic_file},
            json={
                "type": "FeatureCollection",
                "features": [missing_assets],
            },
        )
        assert response.status_code == 200
        resp = response.json()
        assert resp["features"][0]["properties"]["statistics"] == {}
        assert resp["features"][0]["properties"]["used_assets"] == []

        response = client.post(
            "/mosaic/statistics",
            params={"url": mosaic_file},
            json=missing_assets,
        )
        assert response.status_code == 200
        resp = response.json()
        assert resp["properties"]["statistics"] == {}
        assert resp["properties"]["used_assets"] == []
