#!/bin/bash
# Reference fix: restore the files the fault changed.
set -e
cp -r /solution/files/. /app/
