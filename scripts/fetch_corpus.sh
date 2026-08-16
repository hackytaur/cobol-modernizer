#!/usr/bin/env bash
# Vendor the AWS CardDemo corpus (Apache-2.0) as a shallow clone.
set -euo pipefail
mkdir -p vendor
if [ -d vendor/carddemo ]; then
  echo "vendor/carddemo already present"
else
  git clone --depth 1 \
    https://github.com/aws-samples/aws-mainframe-modernization-carddemo.git \
    vendor/carddemo
fi
echo
echo "COBOL programs : $(ls vendor/carddemo/app/cbl | wc -l)"
echo "Copybooks      : $(ls vendor/carddemo/app/cpy | wc -l)"
echo "JCL members    : $(ls vendor/carddemo/app/jcl | wc -l)"
echo "ASCII extracts : $(ls vendor/carddemo/app/data/ASCII | wc -l)"
