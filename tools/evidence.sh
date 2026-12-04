#!/bin/bash
# Prideda komandos isvesti prie results/evidence.txt (irodymai ataskaitai ir Word formai).
# Naudojimas:  <komandos> | evidence.sh ZYME        (is neroot: ... | sudo evidence.sh ZYME)
R=/opt/iot-gateway/results
mkdir -p "$R"
{ echo; echo "===== ${1:-be-zymes} | $(date -Is) ====="; } >> "$R/evidence.txt"
tee -a "$R/evidence.txt"
