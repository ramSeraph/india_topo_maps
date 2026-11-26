# Topographic Maps of India

Collection of topographic maps of India from various sources, organized by scale and project.

**Website**: [https://ramseraph.github.io/india_topo_maps/](https://ramseraph.github.io/india_topo_maps/)

## 1:253k Scale - Indian Atlas

Survey of India’s historical Indian Atlas. The mosaic combines 308 editions across 121 sheet IDs. Quarter sheets overlay full sheets, and later editions take precedence within each extent.

- [Demo/Compare](https://ramseraph.github.io/india_topo_maps/253k/indian_atlas/compare/) · [Browse individual sheets](https://indianopenmaps.com/stac-viewer?collection=indian-atlas-253k)
- [Original scans](https://github.com/ramSeraph/india_topo_maps/releases/tag/253k-indian-atlas-orig) · [1902 graticule tables (PDF)](https://github.com/ramSeraph/india_topo_maps/releases/download/soi-ancillary/graticules_indian_atlas.pdf)
- [Georeferenced sheets (COGs)](https://github.com/ramSeraph/india_topo_maps/releases/tag/253k-indian-atlas-georef) · [PMTiles mosaic](https://github.com/ramSeraph/india_topo_maps/releases/tag/253k-indian-atlas-pmtiles) · [Mosaic sheet footprints (GeoJSON)](https://github.com/ramSeraph/india_topo_maps/releases/download/253k-indian-atlas-pmtiles/bounds.geojson)
- [Automatic georeferencing and projection notes](253k/indian_atlas/)

## 1:50,000 Scale - Open Series Maps (OSM)
  - **Source**: Survey of India
  - **Coverage**: Most of India
  - **Updates**: Automatically updated weekly (Saturdays)
  - [Demo/Compare](https://ramseraph.github.io/india_topo_maps/50k/osm/compare)
  - [Sheet Listing](https://ramseraph.github.io/india_topo_maps/50k/osm/sheets)
  - [Extraction Status](https://ramseraph.github.io/india_topo_maps/50k/osm/status)
  - [Original Sheets (PDFs)](https://github.com/ramSeraph/india_topo_maps/releases/tag/50k-osm-orig)
  - [Georeferenced Sheets (GeoTIFFs)](https://github.com/ramSeraph/india_topo_maps/releases/tag/50k-osm-georef)
  - [JPG Images](https://github.com/ramSeraph/india_topo_maps/releases/tag/50k-osm-jpg)
  - [PMTiles](https://github.com/ramSeraph/india_topo_maps/releases/tag/50k-osm-pmtiles)
  - [Sheet Index (GeoJSON)](https://github.com/ramSeraph/india_topo_maps/releases/download/soi-ancillary/index_50k.geojson)

## 1:25,000 Scale - National Hydrology Project (NHP)
  - **Source**: Survey of India and National Hydrology Project
  - **Series**: "Flood Risk Area Map" series
  - **Coverage**: Selected areas of India
  - [Demo/Compare](https://ramseraph.github.io/india_topo_maps/25k/nhp/compare)
  - [Sheet Listing](https://ramseraph.github.io/india_topo_maps/25k/nhp/sheets)
  - [Extraction Status](https://ramseraph.github.io/india_topo_maps/25k/nhp/status)
  - [Original Sheets (PDFs)](https://github.com/ramSeraph/india_topo_maps/releases/tag/25k-nhp-orig)
  - [Georeferenced Sheets (GeoTIFFs)](https://github.com/ramSeraph/india_topo_maps/releases/tag/25k-nhp-georef)
  - [PMTiles](https://github.com/ramSeraph/india_topo_maps/releases/tag/25k-nhp-pmtiles)
  - [Sheet Index (GeoJSON)](https://github.com/ramSeraph/india_topo_maps/releases/download/soi-ancillary/index_25k.geojson)

## 1:25,000 Scale - Coastal Zone Management Plan (CZMP)
  - **Source**: Coastal Zone Management Plan
  - **Coverage**: Coastal areas of India
  - [Sheet Listing](https://ramseraph.github.io/india_topo_maps/25k/czmp/sheets)
  - [Original Sheets (PDFs)](https://github.com/ramSeraph/india_topo_maps/releases/tag/25k-czmp-orig)
  - **Note**: Raw PDF files only, no georeferenced data or PMTiles available

## 1:5,000 Scale - CMPDI
  - **Source**: Survey of India and Central Mine Planning and Design Institute
  - **Coverage**: Mining areas of India
  - [Sheet Listing](https://ramseraph.github.io/india_topo_maps/5k/cmpdi/sheets)
  - [Original Sheets (PDFs)](https://github.com/ramSeraph/india_topo_maps/releases/tag/5k-cmpdi-orig)
  - [Replacement symbol fonts and reconstruction notes](5k/cmpdi/fonts/)
  - [Masked GeoTIFF release](https://github.com/ramSeraph/india_topo_maps/releases/tag/5k-cmpdi-georef) · [Browse the 1,430 sheets in STAC](https://indianopenmaps.com/stac-viewer?collection=india-topo-5k-cmpdi)
  - [Raster map](https://indianopenmaps.com/soi/5k/cmpdi/rasterview) · [Two-part PMTiles release](https://github.com/ramSeraph/india_topo_maps/releases/tag/5k-cmpdi-pmtiles)
  - [Coalfield boundaries](https://github.com/ramSeraph/india_topo_maps/releases/download/soi-ancillary/CMPDI-coalfields.geojson) · [Clipped sheet footprints](https://github.com/ramSeraph/india_topo_maps/releases/download/5k-cmpdi-georef/bounds.geojson) · [Rebuild instructions](5k/cmpdi/)

## Using the Data

### Downloading PMTiles as MBTiles
For projects with PMTiles support (Indian Atlas 253k, OSM 50k, NHP 25k and CMPDI 5k), you can download the data as MBTiles:

```bash
# Install uv
curl -LsSf https://astral.sh/uv/install.sh | sh

# Download the 253k Indian Atlas
uvx --from pmtiles-mosaic download-mosaic -u https://github.com/ramSeraph/india_topo_maps/releases/download/253k-indian-atlas-pmtiles/Indian_Atlas_253k.mosaic.json -o indian_atlas_253k.mbtiles

# Download 50k OSM
uvx --from pmtiles-mosaic download-mosaic -u https://github.com/ramSeraph/india_topo_maps/releases/download/50k-osm-pmtiles/SOI-OSM-50k.mosaic.json -o soi_osm_50k.mbtiles

# Download 25k NHP
uvx --from pmtiles-mosaic download-mosaic -u https://github.com/ramSeraph/india_topo_maps/releases/download/25k-nhp-pmtiles/SOI-NHP-25k.mosaic.json -o soi_nhp_25k.mbtiles
```

### Tile URLs

- **253k Indian Atlas** `https://indianopenmaps.com/soi/253k/indian-atlas/{z}/{x}/{y}.webp`
- **50k OSM**: `https://indianopenmaps.com/soi/osm/{z}/{x}/{y}.webp`
- **25k NHP**: `https://indianopenmaps.com/soi/25k/nhp/{z}/{x}/{y}.webp`
- **5k CMPDI** `https://indianopenmaps.com/soi/5k/cmpdi/{z}/{x}/{y}.webp`

### Using with JOSM
The tile URLs can be used with JOSM after installing:
1. **ImageIO plugin** - Enable webp in Imagery Preferences → ImageIO tab
2. For local MBTiles files, also install [iandees/josm-mbtiles](https://github.com/iandees/josm-mbtiles)

## Automated Workflows

The repository uses GitHub Actions to automatically maintain and update the map data:

### Weekly Updates
- **50k OSM Scraping**: Automated weekly scraping of new Survey of India Open Series Maps (runs every Saturday)
  - Checks for new sheets
  - Downloads and processes PDFs
  - Generates georeferenced GeoTIFFs
  - Creates JPG images
  - Updates PMTiles
  - All updates are automatically released

### Monthly Keep-Alive

- [Keep scheduled workflows active](https://github.com/ramSeraph/india_topo_maps/actions/workflows/keepalive.yml) runs on the first of each month at 03:17 UTC / 08:47 IST, or manually.
- It commits a UTC timestamp to `.github/keepalive` on `main` to keep repository activity within GitHub's 60-day inactivity window.
- It uses the built-in `GITHUB_TOKEN` with `contents: write`; no extra secret is needed. Re-enable any already-disabled schedules in Actions first.

### Documentation Deployment
- **GitHub Pages**: Automatically deploys the documentation site when changes are pushed to main branch
  - Downloads current data listings from releases
  - Builds and deploys the interactive map viewers
  - Updates sheet indexes and status pages

### Workflows
All automated workflows are defined in `.github/workflows/` and run on GitHub Actions infrastructure.

## Repository Structure
- `/docs` - GitHub Pages site with interactive viewers
- `/25k`, `/50k`, `/5k` - Map data processing scripts (organized by scale)
- `.github/workflows/docs.yml` - Automated deployment workflow
