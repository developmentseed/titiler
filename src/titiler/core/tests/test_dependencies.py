"""test dependencies."""

import json
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Path
from morecantile import tms
from rasterio.crs import CRS
from rio_tiler.types import ColorMapType
from starlette.testclient import TestClient

from titiler.core import dependencies
from titiler.core.resources.responses import JSONResponse


def test_tms():
    """Create App."""
    app = FastAPI()

    @app.get("/web/{tileMatrixSetId}")
    def web(
        tileMatrixSetId: Annotated[
            Literal["WebMercatorQuad"],
            Path(),
        ],
    ):
        """return tms id."""
        return tileMatrixSetId

    @app.get("/all/{tileMatrixSetId}")
    def all(tileMatrixSetId: Annotated[Literal[tuple(tms.list())], Path()]):
        """return tms id."""
        return tileMatrixSetId

    client = TestClient(app)
    response = client.get("/web/WebMercatorQuad")
    assert response.json() == "WebMercatorQuad"

    response = client.get("/web/WorldCRS84Quad")
    assert response.status_code == 422
    assert "Input should be 'WebMercatorQuad'" in response.json()["detail"][0]["msg"]

    response = client.get("/all/WebMercatorQuad")
    assert response.json() == "WebMercatorQuad"

    response = client.get("/all/WorldCRS84Quad")
    assert response.json() == "WorldCRS84Quad"


def test_cmap():
    """Create App."""
    app = FastAPI()

    @app.get("/", response_model=ColorMapType)
    def main(cm=Depends(dependencies.ColorMapParams)):
        """return cmap."""
        return cm

    client = TestClient(app)
    response = client.get("/?colormap_name=another_cmap")
    assert response.status_code == 422

    response = client.get("/?colormap_name=viridis")
    assert response.json()["1"] == [68, 2, 85, 255]

    cmap = json.dumps({1: [68, 1, 84, 255]})
    response = client.get("/", params={"colormap": cmap})
    assert response.json()["1"] == [68, 1, 84, 255]

    cmap = json.dumps({0: "#000000", 255: "#ffffff"})
    response = client.get("/", params={"colormap": cmap})
    assert response.json()["0"] == [0, 0, 0, 255]
    assert response.json()["255"] == [255, 255, 255, 255]

    intervals = [
        # ([min, max], [r, g, b, a])
        ([1, 2], [0, 0, 0, 255]),
        ([2, 3], [255, 255, 255, 255]),
        ([3, 1000], [255, 0, 0, 255]),
    ]
    cmap = json.dumps(intervals)
    response = client.get("/", params={"colormap": cmap})
    assert response.json()[0] == [[1, 2], [0, 0, 0, 255]]
    assert response.json()[1] == [[2, 3], [255, 255, 255, 255]]
    assert response.json()[2] == [[3, 1000], [255, 0, 0, 255]]

    interval_float_cmap = [
        ((0.0, 0.05263157894736842), (247, 252, 240, 255)),
        ((0.05263157894736842, 0.10526315789473684), (238, 248, 231, 255)),
        ((0.10526315789473684, 0.15789473684210525), (228, 245, 223, 255)),
        ((0.15789473684210525, 0.21052631578947367), (219, 241, 213, 255)),
        ((0.21052631578947367, 0.2631578947368421), (211, 238, 204, 255)),
        ((0.2631578947368421, 0.3157894736842105), (200, 234, 195, 255)),
        ((0.3157894736842105, 0.3684210526315789), (186, 228, 189, 255)),
        ((0.3684210526315789, 0.42105263157894735), (170, 222, 182, 255)),
        ((0.42105263157894735, 0.47368421052631576), (152, 215, 186, 255)),
        ((0.47368421052631576, 0.5263157894736842), (132, 207, 193, 255)),
        ((0.5263157894736842, 0.5789473684210527), (114, 199, 199, 255)),
        ((0.5789473684210527, 0.631578947368421), (94, 188, 206, 255)),
        ((0.631578947368421, 0.6842105263157894), (76, 177, 210, 255)),
        ((0.6842105263157894, 0.7368421052631579), (61, 160, 201, 255)),
        ((0.7368421052631579, 0.7894736842105263), (47, 144, 192, 255)),
        ((0.7894736842105263, 0.8421052631578947), (31, 128, 184, 255)),
        ((0.8421052631578947, 0.894736842105263), (17, 113, 177, 255)),
        ((0.894736842105263, 0.9473684210526315), (8, 97, 164, 255)),
        ((0.9473684210526315, 1.0), (8, 80, 147, 255)),
        ((1.0, 1000), (8, 64, 129, 255)),
    ]
    response = client.get("/", params={"colormap": json.dumps(interval_float_cmap)})
    assert response.status_code == 200
    assert response.json()[0][0] == [0.0, 0.05263157894736842]
    assert response.json()[0][1] == [247, 252, 240, 255]

    # Make sure the color is parsed
    interval_float_cmap = [
        ((0.0, 0.05263157894736842), "#f7fcf0ff"),
        ((0.05263157894736842, 0.10526315789473684), "#eef8e7ff"),
        ((0.10526315789473684, 0.15789473684210525), "#e4f5dfff"),
        ((0.15789473684210525, 0.21052631578947367), "#dbf1d5ff"),
        ((0.21052631578947367, 0.2631578947368421), "#d3eeccff"),
        ((0.2631578947368421, 0.3157894736842105), "#c8eac3ff"),
        ((0.3157894736842105, 0.3684210526315789), "#bae4bdff"),
        ((0.3684210526315789, 0.42105263157894735), "#aadeb6ff"),
        ((0.42105263157894735, 0.47368421052631576), "#98d7baff"),
        ((0.47368421052631576, 0.5263157894736842), "#84cfc1ff"),
        ((0.5263157894736842, 0.5789473684210527), "#72c7c7ff"),
        ((0.5789473684210527, 0.631578947368421), "#5ebcceff"),
        ((0.631578947368421, 0.6842105263157894), "#4cb1d2ff"),
        ((0.6842105263157894, 0.7368421052631579), "#3da0c9ff"),
        ((0.7368421052631579, 0.7894736842105263), "#2f90c0ff"),
        ((0.7894736842105263, 0.8421052631578947), "#1f80b8ff"),
        ((0.8421052631578947, 0.894736842105263), "#1171b1ff"),
        ((0.894736842105263, 0.9473684210526315), "#0861a4ff"),
        ((0.9473684210526315, 1.0), "#085093ff"),
        ((1.0, 1000), "#084081ff"),
    ]
    response = client.get("/", params={"colormap": json.dumps(interval_float_cmap)})
    assert response.status_code == 200
    assert response.json()[0][0] == [0.0, 0.05263157894736842]
    assert response.json()[0][1] == [247, 252, 240, 255]

    response = client.get("/", params={"colormap": "invalid json"})
    assert response.status_code == 400  # this can only be validated via exception


def test_default():
    """test default dep behavior."""

    @dataclass
    class dep(dependencies.DefaultDependency):
        v: int | None = None

    assert dep(v=1).as_dict() == {"v": 1}
    assert dep().as_dict() == {}
    assert dep().as_dict(exclude_none=False) == {"v": None}
    assert dep(v=1).v == 1


def test_bdix():
    """test bidx deps."""

    app = FastAPI()

    @app.get("/first")
    def _bidx(params=Depends(dependencies.BidxParams)):
        """return indexes."""
        return params.indexes

    @app.get("/second")
    def _bidx_expr(params=Depends(dependencies.BidxExprParams)):
        """return params."""
        return params

    @app.get("/third")
    def _expre(params=Depends(dependencies.ExpressionParams)):
        """return express."""
        return params.expression

    client = TestClient(app)
    response = client.get("/first?bidx=1&bidx=2")
    assert response.json() == [1, 2]

    response = client.get("/first")
    assert not response.json()

    response = client.get("/second?bidx=1&bidx=2")
    assert response.json()["indexes"] == [1, 2]

    response = client.get("/second", params={"expression": "1;2"})
    assert response.json()["expression"] == "1;2"

    response = client.get("/second")
    assert not response.json()["expression"]
    assert not response.json()["indexes"]

    response = client.get("/third", params={"expression": "1;2"})
    assert response.json() == "1;2"

    response = client.get("/third")
    assert not response.json()


def test_assets():
    """test assets deps."""

    app = FastAPI()

    @app.get("/first")
    def _assets(params=Depends(dependencies.AssetsParams)):
        """return assets."""
        return params.assets

    @app.get("/second")
    def _assets_expr(params=Depends(dependencies.AssetsExprParams)):
        """return params."""
        return params

    client = TestClient(app)
    response = client.get("/first")
    assert response.status_code == 422

    response = client.get("/first?assets=data&assets=image")
    assert response.json() == ["data", "image"]

    response = client.get("/first?assets=data|bidx=1,2|expression=b1*b2")
    assert response.json()[0]["name"] == "data"
    assert response.json()[0]["indexes"] == [1, 2]
    assert response.json()[0]["expression"] == "b1*b2"

    response = client.get("/second?assets=data&assets=image")
    assert response.json()["assets"] == ["data", "image"]
    assert not response.json()["expression"]

    response = client.get("/second?assets=data&assets=image&expression=b1*b2")
    assert response.json()["expression"] == "b1*b2"
    assert response.json()["assets"] == ["data", "image"]

    response = client.get("/second?assets=data|bidx=1,2|expression=b1*b2")
    assert response.json()["assets"][0]["name"] == "data"
    assert response.json()["assets"][0]["indexes"] == [1, 2]
    assert response.json()["assets"][0]["expression"] == "b1*b2"

    response = client.get("/second")
    assert response.status_code == 422


def test_preview_part_params():
    """test preview/part deps."""

    app = FastAPI()

    @app.get("/preview")
    @app.get("/preview/{width}x{height}")
    def _endpoint(params=Depends(dependencies.PreviewParams)):
        """return params."""
        return params

    @app.get("/part")
    @app.get("/part/{width}x{height}")
    def _endpoint(params=Depends(dependencies.PartFeatureParams)):
        """return params."""
        return params

    client = TestClient(app)
    response = client.get("/preview")
    assert response.json()["max_size"] == 1024
    assert not response.json()["height"]
    assert not response.json()["width"]

    response = client.get("/preview?max_size=2048")
    assert response.json()["max_size"] == 2048
    assert not response.json()["height"]
    assert not response.json()["width"]

    response = client.get("/preview?width=128")
    assert not response.json()["max_size"]
    assert not response.json()["height"]
    assert response.json()["width"] == 128

    response = client.get("/preview/128x128")
    assert not response.json()["max_size"]
    assert response.json()["height"] == 128
    assert response.json()["width"] == 128

    response = client.get("/preview?width=128&height=128")
    assert not response.json()["max_size"]
    assert response.json()["height"] == 128
    assert response.json()["width"] == 128

    response = client.get("/part")
    assert not response.json()["max_size"]
    assert not response.json()["height"]
    assert not response.json()["width"]

    response = client.get("/part?max_size=2048")
    assert response.json()["max_size"] == 2048
    assert not response.json()["height"]
    assert not response.json()["width"]

    response = client.get("/part?width=128")
    assert not response.json()["max_size"]
    assert not response.json()["height"]
    assert response.json()["width"] == 128

    response = client.get("/part?width=128&height=128")
    assert not response.json()["max_size"]
    assert response.json()["height"] == 128
    assert response.json()["width"] == 128

    response = client.get("/part/128x128")
    assert not response.json()["max_size"]
    assert response.json()["height"] == 128
    assert response.json()["width"] == 128


def test_dataset():
    """test dataset deps."""

    app = FastAPI()

    @app.get("/", response_class=JSONResponse)
    def _endpoint(params=Depends(dependencies.DatasetParams)):
        """return params."""
        return params

    @app.get("/nan", response_class=JSONResponse)
    def is_nan(params=Depends(dependencies.DatasetParams)):
        """return params."""
        return str(params.nodata)

    client = TestClient(app)
    response = client.get("/")
    assert not response.json()["nodata"]
    assert not response.json()["unscale"]
    assert not response.json()["resampling_method"]

    response = client.get("/?resampling=cubic")
    assert not response.json()["nodata"]
    assert not response.json()["unscale"]
    assert response.json()["resampling_method"] == "cubic"

    response = client.get("/?nodata=10")
    assert response.json()["nodata"] == 10.0

    response = client.get("/nan?nodata=nan")
    assert response.json() == "nan"

    response = client.get("/?nodata=invalid-value")
    assert response.status_code == 422


def test_render():
    """test render deps."""

    app = FastAPI()

    @app.get("/")
    def _endpoint(params=Depends(dependencies.ImageRenderingParams)):
        """return params."""
        return params

    client = TestClient(app)
    response = client.get("/")
    assert not response.json()["add_mask"]

    response = client.get("/?return_mask=False")
    assert response.json()["add_mask"] is False

    response = client.get("/?return_mask=True")
    assert response.json()["add_mask"] is True


def test_algo():
    """test algorithm deps."""

    from titiler.core.algorithm import algorithms as default_algorithms

    PostProcessParams = default_algorithms.dependency

    app = FastAPI()

    @app.get("/")
    def _endpoint(algorithm=Depends(PostProcessParams)):
        """return params."""
        if algorithm:
            return algorithm.model_dump()
        return {}

    client = TestClient(app)
    response = client.get("/")
    assert not response.json()

    response = client.get("/?algorithm=hillshad")
    assert response.status_code == 422

    response = client.get("/?algorithm=hillshade")
    assert response.json()["azimuth"] == 45
    assert response.json()["buffer"] == 3
    assert response.json()["input_nbands"] == 1

    response = client.get(
        "/",
        params={
            "algorithm": "hillshade",
            "algorithm_params": json.dumps({"azimuth": 30, "buffer": 4}),
        },
    )
    assert response.json()["azimuth"] == 30
    assert response.json()["buffer"] == 4
    assert response.json()["input_nbands"] == 1

    response = client.get(
        "/",
        params={
            "algorithm_params": "invalid json",
        },
    )
    assert response.status_code == 422


def test_rescale_params():
    """test RescalingParams dependency."""
    app = FastAPI()

    @app.get("/")
    def main(params=Depends(dependencies.ImageRenderingParams)):
        """return rescale."""
        return params.rescale

    client = TestClient(app)

    response = client.get("/", params={"rescale": "0,1"})
    assert response.status_code == 200
    assert response.json() == [[0, 1]]

    response = client.get("/?rescale=0,1")
    assert response.status_code == 200
    assert response.json() == [[0, 1]]

    response = client.get("/?rescale=0,1&rescale=2,3")
    assert response.status_code == 200
    assert response.json() == [[0, 1], [2, 3]]

    response = client.get("/", params={"rescale": [0, 1]})
    assert response.status_code == 422

    response = client.get("/", params={"rescale": [[0, 1]]})
    assert response.status_code == 200
    assert response.json() == [[0, 1]]

    response = client.get(
        "/",
        params=(
            ("rescale", [0, 1]),
            ("rescale", [0, 1]),
        ),
    )
    assert response.status_code == 200
    assert response.json() == [[0, 1], [0, 1]]

    response = client.get(
        "/",
        params=(
            ("rescale", "0,1"),
            ("rescale", "0,1"),
        ),
    )
    assert response.status_code == 200
    assert response.json() == [[0, 1], [0, 1]]

    response = client.get("/", params={"rescale": [[0, 1], [2, 3]]})
    assert response.status_code == 200
    assert response.json() == [[0, 1], [2, 3]]

    response = client.get("/", params={"rescale": "not a number"})
    assert response.status_code == 422

    response = client.get(
        "/", params={"rescale": ["not a number", "also not a number"]}
    )
    assert response.status_code == 422


def test_histogram_params():
    """Test HistogramParams dependency."""
    app = FastAPI()

    @app.get("/")
    def main(params=Depends(dependencies.HistogramParams)):
        """return rescale."""
        return params

    client = TestClient(app)

    response = client.get(
        "/",
        params={"histogram_bins": "8"},
    )
    assert response.status_code == 200
    assert response.json()["bins"] == 8

    response = client.get(
        "/",
        params={"histogram_bins": "8,9"},
    )
    assert response.status_code == 200
    assert response.json()["bins"] == [8.0, 9.0]

    response = client.get(
        "/",
        params={"histogram_bins": "invalid value"},
    )
    assert response.status_code == 422

    response = client.get(
        "/",
    )
    assert response.status_code == 200
    assert response.json()["bins"] == 10

    response = client.get(
        "/",
        params={"histogram_range": "8,9"},
    )
    assert response.status_code == 200
    assert response.json()["range"] == [8.0, 9.0]

    response = client.get(
        "/",
        params={"histogram_range": "8"},
    )
    assert response.status_code == 422

    response = client.get(
        "/",
        params={"histogram_range": "invalid value"},
    )
    assert response.status_code == 422


def test_crs_params():
    """Test various crs dependencies."""
    for alias, dependency in {
        "crs": dependencies.CRSParams,
        "coord_crs": dependencies.CoordCRSParams,
        "dst_crs": dependencies.DstCRSParams,
    }.items():
        app = FastAPI()

        @app.get("/")
        def main(params=Depends(dependency)):
            """return crs params."""
            # special handling required for CRS object as it cannot be JSON-serialized by default
            return params.to_dict()

        client = TestClient(app)

        response = client.get(
            "/",
            params={
                alias: """
            GEOGCS["WGS 84",
                DATUM["WGS_1984",
                    SPHEROID["WGS 84",6378137,298.257223563,
                        AUTHORITY["EPSG","7030"]],
                    AUTHORITY["EPSG","6326"]],
                PRIMEM["Greenwich",0,
                    AUTHORITY["EPSG","8901"]],
                UNIT["degree",0.0174532925199433,
                    AUTHORITY["EPSG","9122"]],
                AUTHORITY["EPSG","4326"]]
        """
            },
        )
        assert response.status_code == 200

        response = client.get("/", params={alias: "epsg:4326"})
        assert response.status_code == 200

        response = client.get(
            "/", params={alias: "+proj=longlat +datum=WGS84 +no_defs +type=crs"}
        )
        assert response.status_code == 200

        response = client.get("/", params={alias: "invalid crs"})
        assert response.status_code == 422


def test_ogc_maps_params_crs():
    """Test OGCMapsParams crs."""
    app = FastAPI()

    @app.get("/")
    def main(params=Depends(dependencies.OGCMapsParams)):
        """return crs params."""
        # special handling required for CRS object as it cannot be JSON-serialized by default
        # exclude request due to recursion during serialization
        return {
            key: value.to_dict() if isinstance(value, CRS) else value
            for key, value in params.as_dict().items()
            if key not in ["request"]
        }

    client = TestClient(app)

    for field in ["crs", "bbox-crs"]:
        response = client.get(
            "/",
            params={
                field: """
            GEOGCS["WGS 84",
                DATUM["WGS_1984",
                    SPHEROID["WGS 84",6378137,298.257223563,
                        AUTHORITY["EPSG","7030"]],
                    AUTHORITY["EPSG","6326"]],
                PRIMEM["Greenwich",0,
                    AUTHORITY["EPSG","8901"]],
                UNIT["degree",0.0174532925199433,
                    AUTHORITY["EPSG","9122"]],
                AUTHORITY["EPSG","4326"]]
        """
            },
        )
        assert response.status_code == 200

        response = client.get("/", params={field: "epsg:4326"})
        assert response.status_code == 200

        response = client.get(
            "/", params={field: "+proj=longlat +datum=WGS84 +no_defs +type=crs"}
        )
        assert response.status_code == 200

        response = client.get("/", params={field: "invalid crs"})
        assert response.status_code == 422


def test_ogc_maps_params_bbox():
    """Test OGCMapsParams bbox."""
    app = FastAPI()

    @app.get("/")
    def main(params=Depends(dependencies.OGCMapsParams)):
        """return bbox params."""
        return params.bbox

    client = TestClient(app)

    response = client.get("/", params={"bbox": "-2,-1,2,1"})
    assert response.status_code == 200
    assert response.json() == [-2, -1, 2, 1]

    response = client.get("/", params={"bbox": "-2,-1,-5,2,1,5"})
    assert response.status_code == 200
    assert response.json() == [-2, -1, 2, 1]

    response = client.get("/", params={"bbox": "0"})
    assert response.status_code == 422

    response = client.get("/", params={"bbox": "invalid bbox"})
    assert response.status_code == 422


def test_cover_scale_params():
    """Test CoverScaleParams."""
    app = FastAPI()

    @app.get("/")
    def main(param=Depends(dependencies.CoverScaleParams)):
        """return cover scale params."""
        return param

    client = TestClient(app)

    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == 10

    response = client.get("/", params={"cover_scale": 5})
    assert response.status_code == 200
    assert response.json() == 5

    response = client.get("/", params={"cover_scale": -100})
    assert response.status_code == 422

    response = client.get("/", params={"cover_scale": 1000000})
    assert response.status_code == 422


def test_zooms_params():
    """Test ZoomsParams."""
    app = FastAPI()

    @app.get("/")
    def main(param=Depends(dependencies.ZoomsParams)):
        """return zooms params."""
        return param

    client = TestClient(app)

    response = client.get("/")
    assert response.status_code == 200
    assert response.json() == {}

    response = client.get(
        "/", params={"zooms": ["WebMercatorQuad::0,5", "WorldCRS84Quad::0,1"]}
    )
    assert response.status_code == 200
    assert response.json() == {"WebMercatorQuad": [0, 5], "WorldCRS84Quad": [0, 1]}

    response = client.get("/?zooms=WebMercatorQuad::0,5")
    assert response.status_code == 200
    assert response.json() == {"WebMercatorQuad": [0, 5]}

    response = client.get("/?zooms=WebMercatorQuad::0,5&zooms=WorldCRS84Quad::0,1")
    assert response.status_code == 200
    assert response.json() == {"WebMercatorQuad": [0, 5], "WorldCRS84Quad": [0, 1]}

    response = client.get("/", params={"zooms": ["*::0,1"]})
    assert response.status_code == 200
    assert response.json() == {"*": [0, 1]}

    response = client.get("/?zooms=*::0,1")
    assert response.status_code == 200
    assert response.json() == {"*": [0, 1]}

    response = client.get("/", params={"zooms": ["*::0,2", "WorldCRS84Quad::0,1"]})
    assert response.status_code == 200
    assert response.json() == {"*": [0, 2], "WorldCRS84Quad": [0, 1]}

    response = client.get("/", params={"zooms": ["*"]})
    assert response.status_code == 422

    response = client.get("/", params={"zooms": ["0,1"]})
    assert response.status_code == 422

    response = client.get("/", params={"zooms": [0, 1]})
    assert response.status_code == 422


def test_geozarr_params():
    """Test GeoZarr dependencies handling."""
    app = FastAPI()

    @app.get("/sel", response_class=JSONResponse)
    def selectors(params=Depends(dependencies.ZarrLayerParams)):
        """return selectors."""
        return params

    @app.get("/reduce", response_class=JSONResponse)
    def reduces(params=Depends(dependencies.ZarrLayerParams)):
        """return reduces."""
        return [(r[0], r[1].__name__) for r in params.reduce]

    @app.get("/dataset", response_class=JSONResponse)
    def dataset(params=Depends(dependencies.ZarrDatasetParams)):
        """return params."""
        return params

    @app.get("/nan", response_class=JSONResponse)
    def is_nan(params=Depends(dependencies.ZarrDatasetParams)):
        """return params."""
        return str(params.nodata)

    with TestClient(app) as client:
        response = client.get("/dataset", params={"nodata": 0})
        assert response.status_code == 200
        resp = response.json()
        assert resp["nodata"] == 0

        response = client.get("/nan", params={"nodata": "nan"})
        assert response.status_code == 200
        resp = response.json()
        assert resp == "nan"

        response = client.get("/nan", params={"nodata": "-inf"})
        assert response.status_code == 200
        resp = response.json()
        assert resp == "-inf"

        response = client.get("/sel", params={"variables": "var1"})
        assert response.status_code == 200
        resp = response.json()
        assert resp["variables"] == [
            {
                "name": "var1",
            }
        ]

        # Per Variable selectors
        response = client.get(
            "/sel", params={"variables": "var1|sel=time=2023-01-01|sel=z=10"}
        )
        assert response.status_code == 200
        resp = response.json()
        assert resp["variables"] == [
            {
                "name": "var1",
                "sel": [
                    {"dimension": "time", "values": "2023-01-01", "method": None},
                    {"dimension": "z", "values": "10", "method": None},
                ],
            }
        ]
        assert not resp["sel"]

        # Global selectors
        response = client.get(
            "/sel",
            params=(
                ("variables", "var1"),
                ("variables", "var2"),
                ("sel", "time=2023-01-01"),
            ),
        )
        assert response.status_code == 200
        resp = response.json()
        assert resp["variables"] == [{"name": "var1"}, {"name": "var2"}]
        assert resp["sel"] == [
            {"dimension": "time", "values": "2023-01-01", "method": None}
        ]

        response = client.get(
            "/sel", params={"variables": "var1", "sel": "time=nearest::2023-01-01"}
        )
        assert response.status_code == 200
        resp = response.json()
        assert resp["sel"] == [
            {"dimension": "time", "values": "2023-01-01", "method": "nearest"}
        ]

        response = client.get(
            "/sel",
            params=(
                ("variables", "var1"),
                ("sel", "time=2023-01-01"),
                ("sel", "time=2023-01-02"),
            ),
        )
        assert response.status_code == 200
        resp = response.json()
        assert resp["sel"] == [
            {
                "dimension": "time",
                "values": ["2023-01-01", "2023-01-02"],
                "method": None,
            }
        ]

        response = client.get(
            "/reduce", params={"variables": "var1", "reduce": "time::mean"}
        )
        assert response.status_code == 200
        resp = response.json()
        assert resp == [["time", "mean"]]
