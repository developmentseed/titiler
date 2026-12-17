## Overview

TiTiler is built on top of [rio-tiler][rio-tiler] and makes use of several great underlying libraries, including [GDAL][gdal]
and [Python bindings to GDAL][rasterio]. An effective deployment of titiler
generally requires tweaking GDAL configuration settings. This document provides
an overview of relevant settings. Full documentation from GDAL is available
[here][gdal_config_docs].

[gdal]: https://gdal.org/
[rasterio]: https://rasterio.readthedocs.io/
[rio-tiler]: https://cogeotiff.github.io/rio-tiler/latest/
[gdal_config_docs]: https://gdal.org/user/configoptions.html

## rio-tiler Configuration

rio-tiler reads its settings from environment variables **once, at import time**.
Set them before the application starts; changing them at runtime has no effect.

```bash
export RIO_TILER_MAX_THREADS=10
export RIO_TILER_MAX_ARRAY_SIZE=500000000
```

#### `RIO_TILER_MAX_THREADS`

The maximum number of threads rio-tiler uses to read several datasets
concurrently, for example the assets of a STAC item or the datasets of a mosaic.

Default: **`cpu_count * 5`**

Set it to `0` or `1` to disable the thread pool and read datasets one after the other.

Reading remote data is mostly waiting on I/O, so a value above the CPU count is
usually beneficial. Keep in mind that each thread opens its own dataset (and its
own GDAL caches, see `VSI_CACHE_SIZE`), so a high value also increases memory
usage and the number of concurrent requests sent to the storage.

!!! note

    In `titiler.mosaic`, the number of threads is set by the `MOSAIC_CONCURRENCY`
    environment variable, which defaults to `RIO_TILER_MAX_THREADS`.

#### `RIO_TILER_MAX_ARRAY_SIZE`

The maximum size, in bytes, of an array rio-tiler is allowed to put in memory.
rio-tiler checks the expected size (`bands * height * width * dtype size`)
**before** reading the data and raises a `MaxArraySizeError` when it is
exceeded, instead of letting the process run out of memory.

Default: **`1000000000`** (1 GB)

This mostly protects endpoints where the output size depends on user input
(e.g `/bbox`, `/feature`, `/preview` with large `width`/`height`, or reading
non-COG files without overviews). Lower it on memory-constrained deployments
(e.g AWS Lambda); keep in mind the limit applies to **each** array, so several
concurrent requests (or threads) can each allocate up to this size.

#### `RIO_TILER_OVERVIEW_OVERSAMPLING_THRESHOLD`

Controls which overview rio-tiler selects when reading a lower-resolution
version of a dataset. An overview is used if its downsampling factor is lower
than `desired_factor * threshold`. A higher value lets rio-tiler pick coarser
overviews (fewer bytes to fetch, faster, lower quality); `1.0` never picks an
overview coarser than the output resolution.

Default: not set. rio-tiler then uses GDAL's `GDAL_OVERVIEW_OVERSAMPLING_THRESHOLD`
if defined, else GDAL's defaults: **`1.2`** for `nearest` resampling and
**`1.0`** for the other resampling methods.

Use this variable when you want to set the threshold for rio-tiler without
changing GDAL's behaviour elsewhere.

#### `RIO_TILER_STAC_ALTERNATE_KEY`

When set, the STAC reader uses the asset's
[alternate](https://github.com/stac-extensions/alternate-assets) link with this
key (e.g `s3`) instead of the main `href`, if the asset defines one. This is
useful to read data directly from object storage (`s3://`) instead of going
through an HTTPS endpoint.

Default: not set.

## GDAL Configuration

### Setting a config variable

Use environment variables to set GDAL defaults for the deployment.

```bash
export GDAL_HTTP_MULTIPLEX=YES
```

Use the factory's `environment_dependency` to set GDAL options for each request.
This example lets STAC readers find external `.ovr` files.

```python
from rio_tiler.io import STACReader
from titiler.core.factory import MultiBaseTilerFactory

stac = MultiBaseTilerFactory(
    reader=STACReader,
    environment_dependency=lambda: {"GDAL_DISABLE_READDIR_ON_OPEN": "FALSE"},
)
```

rio-tiler forwards the request's Rasterio environment to its STAC and mosaic
workers. If a custom reader uses its own thread pool, call
`rio_tiler.utils.inherit_rasterio_env` in the request thread while the environment
is active. The wrapper captures the current settings for the worker.

```python
from rio_tiler.utils import inherit_rasterio_env

future = executor.submit(inherit_rasterio_env(read_asset), asset)
```

### Available configuration settings

#### `GDAL_HTTP_MERGE_CONSECUTIVE_RANGES`

When set to `YES`, this tells GDAL to merge adjacent range requests. Instead of
making two requests for byte ranges `1-5` and `6-10`, it would make a single
request for `1-10`. This should always be set to **`YES`**.

#### `GDAL_DISABLE_READDIR_ON_OPEN`

This is a very important setting to control the number of requests GDAL makes.

This setting has two options: `FALSE` and `EMPTY_DIR`. `FALSE` (the default)
causes GDAL to try to establish a list of all the available files in the
directory. `EMPTY_DIR` tells GDAL to imagine that the directory is empty except
for the requested file.

When reading datasets with necessary external sidecar files, it's imperative to
set `FALSE`. For example, the `landsat-pds` bucket on AWS S3 contains GeoTIFF
images where overviews are in external `.ovr` files. If set to `EMPTY_DIR`, GDAL
won't find the `.ovr` files.

However, in all other cases, it's much better to set `EMPTY_DIR` because this
prevents GDAL from making a `LIST` request.

This setting also has cost implications for reading data from requester-pays
buckets. When set to `FALSE`, GDAL makes a `LIST` request every time it opens a
file. Since `LIST` requests are much more expensive than `GET` requests, this
can bring unexpected costs.

#### `CPL_VSIL_CURL_ALLOWED_EXTENSIONS`

A list of file extensions that GDAL is allowed to open. For example if set to
`.tif`, then GDAL would only open files with a `.tif` extension. For example, it
would fail on JPEG2000 files with a `.jp2` extension, but also wouldn't open
GeoTIFFs exposed through an API endpoint that don't have a `.tif` suffix.

Note that you also need to include extensions of external overview files. For
example, the `landsat-pds` bucket on AWS S3 has external overviews in `.ovr`
files, so if you wished to read this data, you'd want

#### `GDAL_INGESTED_BYTES_AT_OPEN`

Defines the number of initial bytes GDAL should read when opening a file and
inspecting its metadata.

TiTiler works best with Cloud-Optimized GeoTIFFs (COGs) because they have a
tiled internal structure that supports efficient random reads. These files have
an initial metadata section that describes the location (byte range) within the
file of each internal tile. The more internal tiles the COG has, the more data
the header needs to contain.

GDAL needs to read the entire header before it can read any other portion of the
file. By default GDAL reads the first 16KB of the file, then if that doesn't
contain the entire metadata, it makes one more request for the rest of the
metadata.

In environments where latency is relatively high (at least compared to
bandwidth), such as AWS S3, it may be beneficial to increase this value
depending on the data you expect to read.

There isn't currently a way to get the number of header bytes using GDAL, but
alternative GeoTIFF readers such as [`aiocogeo`][aiocogeo] can. Using its cli
you can find the image's header size:

[aiocogeo]: https://github.com/geospatial-jeff/aiocogeo

```bash
export AWS_REQUEST_PAYER="requester"
aiocogeo info s3://usgs-landsat/collection02/level-2/standard/oli-tirs/2020/072/076/LC08_L2SR_072076_20201203_20210313_02_T2/LC08_L2SR_072076_20201203_20210313_02_T2_SR_B1.TIF

          PROFILE
            ...
            Header size:      32770
```

It's wise to inspect the header sizes of your data sources, and set
`GDAL_INGESTED_BYTES_AT_OPEN` appropriately. Beware, however, that the given
number of bytes will be read for every image, so you don't want to make the
value too large.

#### `GDAL_CACHEMAX`

Default GDAL block cache. The value can be either in Mb, bytes or percent of the physical RAM

Recommended: **200** (200Mb)

#### `CPL_VSIL_CURL_CACHE_SIZE`

A global least-recently-used cache shared among all downloaded content and may be reused after a file handle has been closed and reopen

Recommended: **200000000** (200Mb)

#### `VSI_CACHE`

Setting this to `TRUE` enables GDAL to use an internal caching mechanism. It's

Recommended (Strongly): **TRUE**.

#### `VSI_CACHE_SIZE`

The size of the above VSI cache in bytes **per-file handle**. If you open a VRT with 10 files and your VSI_CACHE_SIZE is 10 bytes, the total cache memory usage would be 100 bytes.
The cache is RAM based and the content of the cache is discarded when the file handle is closed.

Recommended: **5000000** (5Mb per file handle)


#### `GDAL_BAND_BLOCK_CACHE`

GDAL Block Cache type: `ARRAY` or `HASHSET`. See https://gdal.org/development/rfc/rfc26_blockcache.html


#### `PROJ_NETWORK`

Introduced with GDAL 3 and PROJ>7, the PROJ library can fetch more precise transformation grids hosted on the cloud.

Values: ON/OFF

Ref: https://proj.org/usage/network.html

#### `GDAL_HTTP_MULTIPLEX`

When set to `YES`, this attempts to download multiple range requests in
parallel, reusing the same TCP connection. Note this is only possible when the
server supports HTTP2, which many servers don't yet support. There's no
downside to setting `YES` here.

#### `GDAL_DATA`

The `GDAL_DATA` variable tells rasterio/GDAL where the GDAL C libraries have been installed. When using rasterio wheels, GDAL_DATA must be unset.

#### `PROJ_LIB`

The `PROJ_LIB` variable tells rasterio/GDAL where the PROJ C libraries have been installed. When using rasterio wheels, PROJ_LIB must be unset.

## Recommended Configuration for dynamic tiling

- `CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif,.TIF,.tiff"`

  In addition to `GDAL_DISABLE_READDIR_ON_OPEN`, we set the allowed extensions to `.tif` to only enable tif files. (OPTIONAL)

- `GDAL_CACHEMAX="200"`

  200 Mb Cache.

- `CPL_VSIL_CURL_CACHE_SIZE="200000000`

  200 Mb VSI Cache.

- `GDAL_BAND_BLOCK_CACHE="HASHSET"`


- `GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR"`

  Maybe the most important variable. Setting it to `EMPTY_DIR` reduce the number of GET/LIST requests.

- `GDAL_HTTP_MERGE_CONSECUTIVE_RANGES="YES"`

  Tells GDAL to merge consecutive range GET requests.

- `GDAL_HTTP_MULTIPLEX="YES"`
- `GDAL_HTTP_VERSION="2"`

  Both Multiplex and HTTP_VERSION will only have impact if the files are stored in an environment which support HTTP 2 (e.g cloudfront).

- `VSI_CACHE="TRUE"`
- `VSI_CACHE_SIZE="5000000"`

  5Mb cache per file handle.
