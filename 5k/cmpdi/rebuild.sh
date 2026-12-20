#!/usr/bin/env bash
# Run from the CMPDI checkout with the build environment activated.
set -euo pipefail
cd "$(dirname "$0")"
jobs="${JOBS:-4}"
python fetch_inputs.py
for field in AURANGA BHANDER CHIRMIRI HASDO JHARIA KAMPTEE KORBA RAJMAHAL RAMGARH TATAPANI UMRER WARDHA; do
    directory="export/${field,,}"
    python georeference.py detect --field "$field" --output "$directory" -j "$jobs"
    python georeference.py catalog --field "$field" --output "$directory"
    for clip in sheet coalfield; do
        python georeference.py export --field "$field" --output "$directory" --clip "$clip" -j "$jobs"
        python georeference.py verify --field "$field" --output "$directory" --clip "$clip" -j "$jobs"
    done
done
python release_catalog.py --check-published
python coalfields.py
python tile_cmpdi.py -j "$jobs"
mosaic=export/masked-map/mosaic
mkdir -p "$mosaic"
partition-basic --from-source export/CMPDI-5k-masked.pmtiles \
    --to-pmtiles "$mosaic/CMPDI-5k-masked.pmtiles" --size-limit github_release
python verify_mosaic.py export/CMPDI-5k-masked.pmtiles "$mosaic/CMPDI-5k-masked.mosaic.json" > "$mosaic/verification.json.tmp"
mv "$mosaic/verification.json.tmp" "$mosaic/verification.json"
