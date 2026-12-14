#!/usr/bin/env bash
# After the grader fix (BTD-v2 5e11273): run again only the episodes the two grader faults
# failed ("reference solution" in their error): rr-test-a1-groundcheck-ref in Qwen A2/A1/A0
# and FrogNano A2/A1, rr-ho-a3-gravity-ovr in FrogNano HA1. Each arm keeps the GPU hold its
# plan recorded (82 C, or 80 C from FrogNano A1 on).
set -u
cd "$(dirname "$0")"
export RERUN="reference solution"
L=exam-rerun.log
echo "rerun start $(date -Iseconds)" >> $L
PAUSE_C=82 bash run-exam.sh q "a2 a1 a0"; echo "q a2 a1 a0 done $(date -Iseconds)" >> $L
PAUSE_C=82 bash run-exam.sh f "a2";        echo "f a2 done $(date -Iseconds)" >> $L
PAUSE_C=80 bash run-exam.sh f "a1 ha1";    echo "f a1 ha1 done $(date -Iseconds)" >> $L
echo "rerun end $(date -Iseconds)" >> $L
