#!/bin/bash
# Reference fix: restore the files the task's mutation changed.
set -e
cp -r /solution/files/. /app/
