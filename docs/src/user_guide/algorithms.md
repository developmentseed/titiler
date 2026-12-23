

Starting with `titiler>=0.8`, we added the possibility to apply custom algorithms on Image outputs from `tile`, `crop` or `preview` endpoints.

The algorithms are meant to overcome the limitation of `expression` (using [numexpr](https://numexpr.readthedocs.io/projects/NumExpr3/en/latest/)) by allowing more complex operations.

We added a set of custom algorithms:

- `hillshade`: Create hillshade from elevation dataset (parameters: azimuth (45), angle_altitude(45))
- `contours`: Create contours lines (raster) from elevation dataset (parameters: increment (35), thickness (1))
- `slope`: Create degrees of slope from elevation dataset
- `terrarium`: [Mapzen's format](https://github.com/tilezen/joerd/blob/master/docs/formats.md#terrarium) to encode elevation value in RGB values  `elevation = (red * 256 + green + blue / 256) - 32768`
- `terrainrgb`: [Mapbox](https://docs.mapbox.com/data/tilesets/guides/access-elevation-data/)/[Maptiler](https://docs.maptiler.com/guides/map-tilling-hosting/data-hosting/rgb-terrain-by-maptiler/)'s format to encode elevation value in RGB values `elevation = -10000 + ((red * 256 * 256 + green * 256 + blue) * 0.1)`
- `normalizedIndex`: Normalized Difference Index (e.g NDVI)
- `cast`: Cast data to integer
- `floor`: Round data to the smallest integer
- `ceil`: Round data to the largest integer

- `min`: Return **Min** values along the `bands` axis.
- `max`: Return **Max** values along the `bands` axis.
- `median`: Return **Median** values along the `bands` axis.
- `mean`: Return **Mean** values along the `bands` axis.
- `std`: Return the **Standard Deviation** along the `bands` axis.
- `var`: Return **Variance** along the `bands` axis.
- `sum`: Return **Sum** along the `bands` axis.
- `grayscale`: Return a **grayscale** version of an image using ITU-R 601-2 luma transformation.
- `bitonal`: All values larger than 127 are set to 255 (white), all other values to 0 (black).

### Usage

```python
import httpx2 as httpx

# return a
httpx.get(
    "http://127.0.0.1:8081/cog/tiles/16/34059/23335",
    params={
        "url": "https://data.geo.admin.ch/ch.swisstopo.swissalti3d/swissalti3d_2019_2573-1085/swissalti3d_2019_2573-1085_0.5_2056_5728.tif",
        "buffer": 3,  # By default hillshade will crop the output with a 3pixel buffer, so we need to apply a buffer on the tile
        "algorithm": "hillshade",
    },
)
```
<img width="300" src="https://user-images.githubusercontent.com/10407788/203507832-f92a87d3-d8d4-4f44-b3d8-e8989f3cc43b.jpeg"/>

```python
import json

import httpx2 as httpx

# Pass algorithm parameter as a json string
httpx.get(
    "http://127.0.0.1:8081/cog/preview",
    params={
        "url": "https://data.geo.admin.ch/ch.swisstopo.swissalti3d/swissalti3d_2019_2573-1085/swissalti3d_2019_2573-1085_0.5_2056_5728.tif",
        "algorithm": "contours",
        "algorithm_params": json.dumps(
            {"minz": 1600, "maxz": 2100}
        ),  # algorithm params HAVE TO be provided as a JSON string
    },
)
```
<img width="300" src="https://user-images.githubusercontent.com/10407788/203510073-d9ff329a-d272-4c34-bf94-4841c68529fe.jpeg"/>

#### Chaining algorithms

Repeat the `algorithm` query parameter to run algorithms in order. Each step receives the image returned by the previous step. Append `|` and a JSON object to configure just that step, even when using the same algorithm more than once.

Each `slope` or `hillshade` step needs at least two pixels per axis for its gradient and crops `buffer` pixels from each edge. If the input is too small or has an incompatible band count, the chain returns HTTP 400 with the step number.

For example, this request computes a hillshade from an elevation raster and converts the result to black and white. The HTTP client encodes the list as two `algorithm` parameters.

```python
import httpx2 as httpx

httpx.get(
    "http://127.0.0.1:8081/cog/preview.png",
    params={
        "url": "/data/dem.tif",
        "algorithm": ['hillshade|{"azimuth":315,"buffer":0}', "bitonal"],
    },
)
```

Use `algorithm_params` only with a single algorithm name. Combining it with repeated `algorithm` parameters or inline options returns HTTP 422. Custom names containing `|` cannot take inline options. Use `algorithm_params` to configure such a name in a single step.

### Create your own Algorithm

A titiler'w `Algorithm` must be defined using `titiler.core.algorithm.BaseAlgorithm` base class.

```python
class BaseAlgorithm(BaseModel, metaclass=abc.ABCMeta):
    """Algorithm baseclass.

    Note: attribute starting with `input_` or `output_` are considered as metadata

    """

    # metadata
    input_nbands: int
    output_nbands: int
    output_dtype: str
    output_min: Optional[Sequence]
    output_max: Optional[Sequence]

    @abc.abstractmethod
    def __call__(self, img: ImageData) -> ImageData:
        """Apply algorithm"""
        ...

    class Config:
        """Config for model."""

        extra = "allow"
```

This base class defines that algorithm:

- **HAVE TO** implement an `__call__` method which takes an [ImageData](https://cogeotiff.github.io/rio-tiler/latest/models/#imagedata) as input and return an [ImageData](https://cogeotiff.github.io/rio-tiler/latest/models/#imagedata). Using `__call__` let us use the object as a callable (e.g `Algorithm(**kwargs)(image)`).

- can have input/output metadata (informative)

- can have`parameters` (enabled by `extra = "allow"` pydantic config)

Here is a simple example of a custom algorithm:

```python
from titiler.core.algorithm import BaseAlgorithm
from rio_tiler.models import ImageData


class Multiply(BaseAlgorithm):
    # Parameters
    factor: int  # There is no default, which means calls to this algorithm without any parameter will fail

    # We don't set any metadata for this Algorithm

    def __call__(self, img: ImageData) -> ImageData:
        # Multiply image data bcy factor
        data = img.data * self.factor

        # Create output ImageData
        return ImageData(
            data,
            img.mask,
            assets=img.assets,
            crs=img.crs,
            bounds=img.bounds,
        )
```

#### Class Vs script

Using a Pydantic's `BaseModel` class to construct the custom algorithm enables two things **parametrization** and **type casting/validation**.

The `Multiply` algorithm requires a `factor` parameter. For a single step, `algorithm=multiply&algorithm_params={"factor":3}` and `algorithm=multiply|{"factor":3}` are equivalent. This simplified example shows how Pydantic validates `algorithm_params` when the dependency creates a single algorithm.

```python
# Available algorithm
algo = {"multiply": Multiply}


def post_process_dependency(
    algorithm: Literal[tuple(algo.keys())] = Query(None, description="Algorithm name"),
    algorithm_params: str = Query(None, description="Algorithm parameter"),
) -> Optional[BaseAlgorithm]:
    """Data Post-Processing dependency."""
    # Parse `algorithm_params` JSON parameters
    kwargs = json.loads(algorithm_params) if algorithm_params else {}
    if algorithm:
        # Here we construct the Algorithm Object with the kwargs from the `algo_params` query-parameter
        return algo[algorithm](**kwargs)

    return None
```

## Dependency

To be able to use your own algorithm in TiTiler's endpoint, you need to create a `Dependency` to tell the application which algorithms are available.

To ease the dependency creation, we added a `dependency` property in the `titiler.core.algorithm.Algorithms` class, which will return a FastAPI dependency to be added to the endpoints.

Note: The `Algorithms` class is a store for the algorithm that can be extented using the `.register()` method.

```python
from typing import Callable
from titiler.core.algorithm import algorithms as default_algorithms
from titiler.core.algorithm import Algorithms
from titiler.core.factory import TilerFactory

# Add the `Multiply` algorithm to the default ones
algorithms: Algorithms = default_algorithms.register({"multiply": Multiply})

# Create a PostProcessParams dependency
PostProcessParams: Callable = algorithms.dependency

endpoints = TilerFactory(process_dependency=PostProcessParams)
```

### Order of operation

When creating a map tile or other image, TiTiler runs all requested algorithms before `rescaling` and `color_formula`.

```python
with reader(url as src_dst:
    image = src_dst.tile(
        x,
        y,
        z,
    )
    dst_colormap = getattr(src_dst, "colormap", None)

# Apply algorithm
if post_process:
    image = post_process(image)

# Apply data rescaling
if rescale:
    image.rescale(rescale)

# Apply color-formula
if color_formula:
    image.apply_color_formula(color_formula)

# Determine the format
if not format:
    format = ImageType.jpeg if image.mask.all() else ImageType.png

# Image Rendering
return image.render(
    img_format=format.driver,
    colormap=colormap or dst_colormap,
    **format.profile,
)
```
