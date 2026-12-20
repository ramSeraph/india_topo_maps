# CMPDI 1:5,000 georeferencing

Each released PDF has two Web Mercator GeoTIFF products. Open an individual TIFF in QGIS, or open the relative-path `mosaic.vrt` alongside the TIFFs for a whole coalfield. The `sheet/` version covers the printed graticule frame. The `coalfield/` version clips that frame to the named coalfield polygon in `CMPDI_INDEX.kmz`, preserving holes and separate parts.

| Release prefix | PDFs | Release prefix | PDFs |
| --- | ---: | --- | ---: |
| AURANGA | 65 | KAMPTEE | 99 |
| BHANDER | 72 | KORBA | 194 |
| CHIRMIRI | 9 | RAJMAHAL | 9 |
| HASDO | 185 | RAMGARH | 30 |
| JHARIA | 99 | TATAPANI | 9 |
| UMRER | 27 | WARDHA | 632 |

The listing contains 1,430 PDFs. Some project indexes also show sheets outside the release. The polygons for HASDO and TATAPANI are named HASDO_ARAND and TATAPANI_RAMKOLA in the KMZ.

## Published data

[Download the masked GeoTIFFs (consolidated CSV)](https://github.com/ramSeraph/india_topo_maps/releases/download/5k-cmpdi-georef/listing_files.csv) · [Browse sheets in STAC](https://indianopenmaps.com/stac-viewer?collection=india-topo-5k-cmpdi) · [Open the tiled map](https://indianopenmaps.com/soi/5k/cmpdi/rasterview) · [Two-part PMTiles release](https://github.com/ramSeraph/india_topo_maps/releases/tag/5k-cmpdi-pmtiles)

The ancillary GeoJSON contains all 23 named coalfields from the source KMZ. The two map releases each include the same `bounds.geojson` with one clipped footprint per published sheet. Each footprint links to its individual TIFF and original PDF. [Complete coalfield boundaries](https://github.com/ramSeraph/india_topo_maps/releases/download/soi-ancillary/CMPDI-coalfields.geojson) · [1,430 sheet footprints](https://github.com/ramSeraph/india_topo_maps/releases/download/5k-cmpdi-georef/bounds.geojson)

## Rebuild from a checkout

Run from `5k/cmpdi` on the build host. The published build used Linux arm64, Python 3.12.3, GDAL 3.8.4 with matching development headers, command-line programs and COG support, and Tesseract 5.3.4 with English language data. Install curl and Bash 4 or later. Activate the environment before running any build commands.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
JOBS=6 ./rebuild.sh
```

The driver downloads and verifies the original PDFs, SOI fonts and CMPDI index, builds and checks both TIFF variants for each field, tiles the masked release, splits the archive and compares every tile in both parts against the original. The source manifest pins PDF URLs and SHA-256 values and records the published masked TIFF hash for each sheet. Its `masked_from` column preserves whether a full-coverage cell used the sheet COG (728 files) or was rendered independently, including its original clip metadata. The catalogue checks these hashes with `--check-published`. Binary encoders and GDAL builds can affect exact file bytes. PMTiles directory compression also embeds timestamps, so the mosaic verifier checks tile addresses and payloads. [Source and output hashes](source_sheets.csv) · [Python package versions](requirements.txt)

For a small rebuild from the same inputs:

```sh
python fetch_inputs.py AURANGA_23
python georeference.py detect AURANGA_23 --output export/auranga
python georeference.py export AURANGA_23 --clip coalfield --output export/auranga
python georeference.py verify AURANGA_23 --clip coalfield --output export/auranga
sha256sum export/auranga/coalfield/AURANGA_23.tif
```

Auranga 23 has published SHA-256 `e5a9591f8cf7b8e8f5b580bdaa183e500a2ef08b31cdb6070efe45b68afabc28`. To process an entire field, use `--field JHARIA` with the field's PDFs in `data/raw/`. Use `--raw`, `--listing`, `--kmz` and `--soi-fonts` to select other inputs.

The default field is Auranga. A positional, case-sensitive stem such as `JHARIA_23` selects one PDF. Detection writes the control coordinates in PDF points and the source SHA-256. Export writes each COG atomically and skips existing files. Use `--redo` on detection and both exports after changing the source, controls, cutlines or fonts. Whole-field verification creates the VRT and a sheet-by-sheet mask report for each version.

After verifying every field, run `python release_catalog.py --output export` (or pass `--listing` for a different release listing path). It checks every filename and indexed cell against the release, records both output paths and SHA-256 digests in `release.csv`, merges the WGS84 footprints and coalfields into GeoJSON layers, renders a clipped overview for each field, and creates a 1,024-pixel JPEG preview of each full sheet under `previews/<field>/`.

## Tile the masked release

From the build directory, use the same environment as for georeferencing.

```sh
python tile_cmpdi.py --export export --work work/masked-tiles -j 14
```

The job checks the 1,430 files listed in the manifest’s `coalfield` column against their SHA-256 digests. It uses `topo_map_processor` to build one sparse, 256-pixel WebP pyramid. Zoom 18 matches the native COG grid at 0.597164 projected metres per pixel (about 0.54–0.56 ground metres per pixel here). Aligned reads preserve the exact alpha at this zoom, including where neighbouring sheet masks share a tile. The processor generates zooms 17 down to 0 from the child tiles.

The distributed archive, `export/CMPDI-5k-masked.pmtiles`, includes the full pyramid from zoom 0 through native zoom 18. The adjacent `CMPDI-5k-masked.json` records its checksum and tile counts by zoom. The packager decodes each tile, compares every zoom-18 alpha plane to the union of the input masks, and reads the final archive back to verify every tile address and payload. The XYZ files remain in `work/masked-tiles/<build-id>/xyz/{z}/{x}/{y}.webp`. A rerun with the same inputs resumes completed render batches. Use `--pack-only` to recheck and package an existing pyramid.

To split the verified archive with `pmtiles-mosaic`, run the following in the same environment. The 2 GiB limit produces two parts for this release. Keep both PMTiles files alongside the generated mosaic JSON so readers can resolve their relative URLs.

```sh
mkdir -p export/masked-map/mosaic
partition-basic --from-source export/CMPDI-5k-masked.pmtiles \
  --to-pmtiles export/masked-map/mosaic/CMPDI-5k-masked.pmtiles \
  --size-limit github_release
```

## Recreate the release indexes

On the published release, the consolidated TIFF listing is authoritative for the distribution of files between the base and supplementary tags. Use it to reproduce the per-sheet GeoJSON. For the full ancillary layer, run `python coalfields.py` after fetching the inputs. This runs the same KMZ reader used to clip the TIFFs and writes `export/CMPDI-coalfields.geojson`.

```sh
repo=ramSeraph/india_topo_maps
mkdir -p work/release
gh release download 5k-cmpdi-georef -R "$repo" -p listing_files.csv -O work/release/listing_files.csv
python release_bounds.py --listing work/release/listing_files.csv --output export/bounds.geojson
```

For a new release, stage the masked TIFFs by basename with hard links on the build filesystem. Run these steps after creating the destination releases. The existing tags already contain the published assets.

```sh
mkdir -p work/release/tiffs
ln -f export/*/coalfield/*.tif work/release/tiffs/
upload-to-release -g "$repo" -r 5k-cmpdi-georef -d work/release/tiffs -e .tif -b 16 -x
generate-lists -g "$repo" -r 5k-cmpdi-georef -e .tif
gh release download 5k-cmpdi-georef -R "$repo" -p listing_files.csv -O work/release/listing_files.csv --clobber
python release_bounds.py --listing work/release/listing_files.csv
gh release upload 5k-cmpdi-georef -R "$repo" export/bounds.geojson
upload-to-release -g "$repo" -r 5k-cmpdi-pmtiles -d export/masked-map/mosaic -e .pmtiles -e .mosaic.json
gh release upload 5k-cmpdi-pmtiles -R "$repo" export/bounds.geojson
gh release upload soi-ancillary -R "$repo" export/CMPDI-coalfields.geojson
```

Use the Indian Open Maps CLI with its `admin` extra and GDAL to rebuild the STAC index from the public URLs. The item time records the publication of this georeferenced release. The original PDFs and clipped footprints are matched by sheet ID.

```sh
iomaps admin stac --repo ramSeraph/india_topo_maps --release 5k-cmpdi-georef \
  --original-release 5k-cmpdi-orig --collection-id india-topo-5k-cmpdi \
  --title 'Survey of India / CMPDI 1:5,000 coalfield sheets' \
  --description 'Georeferenced topographic sheets for 12 Indian coalfields. Each cloud-optimized GeoTIFF is clipped to its CMPDI coalfield boundary and linked to the original sheet PDF.' \
  --license other --datetime 2026-11-26T07:53:24Z \
  --datetime-description 'Publication time of the georeferenced collection. Survey dates vary by sheet.' \
  --source-url https://github.com/ramSeraph/india_topo_maps/releases/tag/5k-cmpdi-orig \
  --output export/stac/CMPDI-5k-masked.stac.parquet
```

The publication command is `iomaps admin make-release` with the prepared Parquet as `--base-file`, the generated collection JSON as `--stac-collection` and the georeferenced release as destination. The deployed route definitions are recorded in the Indian Open Maps repository. [STAC publication instructions](https://github.com/ramSeraph/indianopenmaps/blob/main/python/README.md#raster-stac-indexes) · [STAC registration](https://github.com/ramSeraph/indianopenmaps/commit/d7f58789b856bd78b200a76aad73ba4392d946f6) · [Raster route registration](https://github.com/ramSeraph/indianopenmaps/commit/e9b6130)

## Registration

Each project sheet spans 90 arcseconds of latitude and longitude. The numbered project cells are transcribed from the supplied index diagrams. In Auranga the column headers give the west longitudes. In the other fields each row gives its north latitude, the west longitude of its first cell, and the project numbers going east. A dash skips one cell. For Jharia, the circled numbers in the layout resolve discrepancies in the PDF's accompanying table. [Auranga index](auranga_index.csv) · [Other project indexes](project_index_rows.csv)

Detection decodes the Open Series title in the PDF or reads the outlined title using OCR. It cross-checks the resulting bounds against the project index. For Umrer the printed index supplies the code directly because several outlined titles have ambiguous glyphs. The detector measures the seven printed meridians and parallels in eleven strips, fits their slopes and intersects the outer lines. Embedded GeoPDF controls, where available, guide the search and provide a second coordinate check. All PDF measurements account for the MediaBox and CropBox origins. The detector also uses long vector border lines when a raster fit fails or an extrapolated outer edge disagrees with the visible frame.

## Rendering and validation

MuPDF renders the original map content at 300 dpi. Matching font programs from SOI_FONTS and both reconstructed DGN fonts are attached to missing TrueType resources in memory. The exporter reopens the in-memory PDF, verifies each substituted font program by SHA-256 and records those digests in the GeoTIFF. [Reconstructed fonts](fonts/README.md)

`topo_map_processor` pairs the measured corners with their WGS84 locations and exports tiled JPEG-quality-85 COGs with an internal mask. Both versions use the EPSG:3857 zoom-18 grid (0.597164 projected metres per pixel). Full-coverage cells can share a full-sheet TIFF by hard link, in which case both copies have the `CLIP=sheet` metadata value. Partial intersections always receive their own cutline. For an intersection smaller than one projected pixel in area, the mask retains touched source pixels. Wardha 237 has a 65-metre-long sliver covering 0.42 output pixels in area. A one-tile image needs no overviews. Small COGs are padded to a minimum of 192 KiB for macOS Preview.

Verification independently rasterizes the requested footprint and compares the full-resolution internal mask to its vector boundary. A difference of up to one pixel at the perimeter accommodates source-grid and output-grid rasterization. Verification also decodes every RGB image tile at full resolution and at every overview level, and compares the recorded font substitutions to the source PDF resources. The report records the decoded tile count, the number of valid pixels and the substituted fonts. This checks agreement with the supplied maps and cutlines. Absolute ground accuracy would require independent survey points.
