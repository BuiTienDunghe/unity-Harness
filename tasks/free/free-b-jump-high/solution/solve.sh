#!/bin/bash
# Sample solution: copy the files it changes.
set -e
if [ -d /solution/files ]; then cp -r /solution/files/. /app/; fi
