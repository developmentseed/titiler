"""Test TiTiler viewer Extension."""

import numpy
import rasterio
from fastapi import FastAPI
from rasterio.transform import from_bounds
from rio_tiler.io import STACReader
from starlette.testclient import TestClient

from titiler.core.factory import MultiBaseTilerFactory, TilerFactory
from titiler.extensions import (
    cogValidateExtension,
    cogViewerExtension,
    stacViewerExtension,
)


def test_cogViewerExtension():
    """Test cogViewerExtension class."""
    tiler = TilerFactory()
    tiler_plus_viewer = TilerFactory(extensions=[cogViewerExtension()])
    assert len(tiler_plus_viewer.router.routes) == len(tiler.router.routes) + 1

    app = FastAPI()
    app.include_router(tiler_plus_viewer.router)
    with TestClient(app) as client:
        response = client.get("/viewer")
        assert response.status_code == 200
        assert response.headers["content-type"] == "text/html; charset=utf-8"
        assert "id='btn-metadata-toggle'" in response.text
        assert "id='metadata-panel'" in response.text
        assert "const validate_endpoint = ''" in response.text


def test_cogViewerExtension_with_validate(tmp_path):
    """Test cogViewerExtension wires validate_endpoint when cogValidateExtension is enabled."""
    tiler = TilerFactory(extensions=[cogValidateExtension(), cogViewerExtension()])
    app = FastAPI()
    app.include_router(tiler.router)

    tif_path = tmp_path / "tagged.tif"
    with rasterio.open(
        tif_path,
        "w",
        driver="GTiff",
        height=16,
        width=16,
        count=1,
        dtype="uint8",
        crs="EPSG:4326",
        transform=from_bounds(0, 0, 1, 1, 16, 16),
    ) as dst:
        dst.write(numpy.zeros((1, 16, 16), dtype="uint8"))
        dst.update_tags(ACTIVATION_EVENT="202506_Flood_CentralTX", SOURCE="Copernicus")
        dst.update_tags(1, BAND_TAG="value1")

    with TestClient(app) as client:
        response = client.get("/viewer")
        assert response.status_code == 200
        assert "const validate_endpoint = 'http://testserver/validate'" in response.text

        validate_resp = client.get("/validate", params={"url": str(tif_path)})
        assert validate_resp.status_code == 200
        body = validate_resp.json()
        assert body["Tags"]["Image Metadata"]["ACTIVATION_EVENT"] == "202506_Flood_CentralTX"
        assert body["Tags"]["Image Metadata"]["SOURCE"] == "Copernicus"
        assert body["Band Metadata"]["Band 1"]["Metadata"]["BAND_TAG"] == "value1"


def test_stacViewerExtension():
    """Test stacViewerExtension class."""
    tiler = MultiBaseTilerFactory(reader=STACReader)
    tiler_plus_viewer = MultiBaseTilerFactory(
        reader=STACReader, extensions=[stacViewerExtension()]
    )
    assert len(tiler_plus_viewer.router.routes) == len(tiler.router.routes) + 1

    app = FastAPI()
    app.include_router(tiler_plus_viewer.router)
    with TestClient(app) as client:
        response = client.get("/viewer")
        assert response.status_code == 200
        assert response.headers["content-type"] == "text/html; charset=utf-8"
