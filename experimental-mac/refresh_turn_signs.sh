#!/bin/sh
set -eu
mkdir -p build
curl -fsSL --max-time 100 -G 'https://data.cityofnewyork.us/resource/qt6m-xctn.csv' --data-urlencode "\$where=record_type='Current' AND borough='Manhattan' AND (sign_code like 'R%' OR sign_description like '%TURN%' OR sign_description like '%LANE%' OR sign_description like '%THRU%')" --data-urlencode '$limit=200000' -o build/dot-regulatory.csv.part
mv build/dot-regulatory.csv.part build/dot-regulatory.csv
