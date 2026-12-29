# Humboldt compiler and Eureka one-way candidate

**County traffic HOLD.** The code builds planar structural inputs. No full traffic launch, live map update, parking generation or hardware run is included. The control and candidate keep 19,118 offers in the ledger. The candidate found 15,365 structural paths and held 3,753 offers. A path alone does not prove a safe trip.

## Public checks
From this folder on x86-64 Linux, use Python 3.12.16, Node 24.24.0 and a new virtual environment outside the checkout. Run with assertions enabled.

    python3.12 -m venv "$HOME/humboldt-check-env"
    source "$HOME/humboldt-check-env/bin/activate"
    python -m pip install -r requirements.txt
    python -B -m unittest -v test_candidate
    node --check compiler/fifth/resolve.js
    bash -n run.sh

## Reproduce the pinned compiler
The separately supplied private archive includes the immutable editor snapshot, engine support, map, demand, checks and fixtures. It also includes byte-identical copies of every file in SOURCES. Keep the archive and extracted files outside Git. Set KIT to the absolute archive path. Use Mesa EGL with llvmpipe supporting OpenGL 4.3 and at least 4 GiB free after extraction. As a regular user run these commands in order, stopping on any error.

    set -eu
    python -B check_kit.py "${KIT:?Set KIT first}"
    work=$(mktemp -d "$HOME/humboldt-offline.XXXXXXXX")
    unzip -q "$KIT" -d "$work"
    cd "$work"
    bash run.sh verify
    bash run.sh compile
    bash run.sh eureka
    bash run.sh tests
    bash run.sh smoke
    bash run.sh local

Verify checks the fresh extraction before any rebuild. Run the script only from that extracted kit. The source branch omits private dependencies by design. The control entry point is compiler/sorted.py and the integrated entry point is compiler/eureka.py. See compiler/fifth/production_stage.py, registry.py and resolve.js for the production interfaces.

The Eureka stage added 97 sites covering 730 turns and 142 reciprocal conflict pairs. The software checks cover a separate compound fixture and local unsignalized movement cases. Signal timing, heavy vehicles, crossings, access, short blocks, footprint reviews, 4th/Q and J952 remain subject to separate checks. Twelve elevation anchors remain input evidence only. Do not enable the county runtime from these results.

## SHA-256 provenance
* Combined private build 6894b3fc4b14639d9a0856deb2ee44a2efd3912cdbd9f6610e1248f96178e56b
* Editor revision 843e49397283e86892a212ef5c4bbfddc9652607d3a4838bec52fae60c3b8064
* One-way contribution 5339ae304e00291e76ecbfc1ab9d3bd44874234c8d7154c61259d3711c102160

Private inputs include © OpenStreetMap contributors (ODbL), Humboldt County 2019 roads, NOAA datum grids and archived project model inputs.
