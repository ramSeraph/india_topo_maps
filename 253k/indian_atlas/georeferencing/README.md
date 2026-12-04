# Rebuilding the Indian Atlas COGs

Each file in `editions/` is a gzip-compressed UTF-8 JSON configuration for one accepted georeference. The 518 editions include the 408 published COGs and 110 editions retained in the backup. A repaired edition starts with its saved, full-resolution repaired image. An intact edition starts with its original scan. Each configuration records the SHA-256 and location of the exact input. Some backup assets are members of the leftover-sheets ZIP.

Run these commands from `253k/indian_atlas`. The first prints the required input locations. Download or extract the listed file, then pass its local path to the second command.

```sh
python replay_georeference.py atlas114-se-1888 --inputs
python replay_georeference.py atlas114-se-1888 --source scan.jpg --output sheet114.tif
```

The partial eastern columns of Sheet 26 use the published reference COG for their frame mask. The two full-sheet editions of Sheet 138 place the continuation separately and include it in the delivered raster. For these editions, supply the second file printed by `--inputs` using `--reference`.

The georeferenced release's `bounds.geojson` contains the same configurations. Pass `--bounds bounds.geojson` with either command to read the feature's inline configuration. To inspect a versioned configuration directly, run `gzip -dc georeferencing/editions/atlas114-se-1888.json.gz | less`. The output is created after its SHA-256 matches the archived COG.

## Coordinates and controls

* **Walker TPS.** The configuration stores the printed graticule table, observations, source dimensions, frame offset, native crop rings, affine initialization, TPS knots, weights, affine tail and normalization. Measured intersections, scalar margin observations, derived intersections, frame constraints and withheld checks retain their original roles. Walker's table converts printed graticule coordinates to the historical plane in fathoms. The renderer applies the edition's fitted transformation and the project's longitude shift of −216.18 arcseconds before writing the 25 m EPSG:3857 grid. The stored grid is the upper-left **pixel edge** and signed spacings in GDAL order. Inverse sampling uses output pixel centres.
* **Reference registration.** The model maps reference-grid pixel centres back to native pixel centres using a homography, fitted spline surface and frame-edge corrections. Some Vienna editions also use a fitted native mesh or a shared-edge correction. The original reference ring, reference COG digest and exact output grid are included. Each value in `arrays` is a base64-encoded NumPy NPZ archive. In `land`, `x` contains reference coordinates, `y` native coordinates and `test` marks the withheld pairs. Decode with `base64.b64decode` and load with `numpy.load(..., allow_pickle=False)`.
* **Input provenance.** The `input` object identifies the pixels the renderer consumes. The `original` object identifies the collection scan. Descriptive paths inside the historical observations or TIFF metadata refer to the original working layout. The replay command reads the supplied local inputs.

The original environment used Ubuntu 24.04 arm64, Python 3.12.3, GDAL 3.8.4, NumPy 1.26.4, SciPy 1.17.1 and OpenCV 4.11.0. The TIFF encoder used libtiff 4.5.1, libwebp 1.3.2 and zlib 1.3. GDAL needs the COG driver, lossless WebP support and its matching Python bindings. Changes in numerical or compression libraries can affect the final checksum.

The preservation backup also contains the original fit reports, measurement history and a lookup for historical file paths. [Georeferencing records](https://storage.googleapis.com/soi_data/indian_atlas/backups/indian-atlas-georeferencing-records-20261204.zip) · [Input index and verification receipts](https://storage.googleapis.com/soi_data/indian_atlas/backups/indian-atlas-georeferencing-input-index-20261204.zip)
