#!/usr/bin/env bash
# NEWPLAN exam (section 5), lean version (owner, 2026-12-13): one seed per task, the two
# models one after the other on the frozen harness.
#   Qwen3.5-4B : A2, A1 on the 30 test tasks, A2, A1 on the 5 held-out tasks (ha2, ha1), A0
#   FrogNano-4B: A2, A1, ha2, ha1 (no A0)
#
#   bash run-exam.sh            # both models, Qwen first
#   bash run-exam.sh f          # FrogNano only (e.g. after a stop)
#
# Outputs go to short folders C:\Users\dungbt06\unity-harness\ex\<tag>-<arm> (the Windows
# path limit for kept Assets in the Leaf-original arm). An arm that already finished is
# resumed (run_matrix skips episodes with results). The harness must be a clean commit:
# the script refuses a working tree with changes under frognano/, scripts/ or configs/.
set -u
WHICH=${1:-qf}
cd /c/Users/dungbt06/unity-harness/unity-Harness-v2
if [ -n "$(git status --porcelain -- frognano scripts configs)" ]; then
  echo "harness has uncommitted changes: freeze (commit) first" >&2; exit 2
fi
export PYTHONPATH="$(pwd -W)" OPENAI_API_KEY=ollama PYTHONIOENCODING=utf-8
# Short root: eval workspaces of the longest task id passed the Windows 260-character path
# limit under ...\unity-harness\ue2 (Library\PackageCache of com.unity.ide.visualstudio).
export FROGNANO_UNITY_WORKSPACES='C:\Users\dungbt06\uw' FROGNANO_UNITY_PORTS=6500-6599
# Owner, 2026-12-13: hold model requests at 82 C (72 was too early); resume stays at 62 C
# (configs). Hard limit: the GPU stays below 85 C. At 82 C single requests still reached 85 C
# (22:05) and 86 C (01:39, FrogNano A1), so from FrogNano A1 on the hold is 80 C.
export FROGNANO_GPU_TEMP_PAUSE_C=${PAUSE_C:-80}
PY=../unity-Harness/.venv/Scripts/python.exe
CFG=configs  # frozen with the harness commit
HASH=$(git rev-parse --short HEAD)
run() {  # tag model arm config condition loop-arm tasks-dir
  local out="C:\\Users\\dungbt06\\unity-harness\\ex\\$1-$3" log=../phase0/runs/exam-configs/exam-$1.log
  local args=(scripts/run_matrix.py --config "$CFG/$4" --out "$out" --models "$2" --conditions "$5" --tasks-dir "$7")
  [ -n "$6" ] && args+=(--loop-arm "$6")
  # RERUN=TEXT: run again only the failed episodes whose error contains TEXT (2026-12-14:
  # "reference solution", the grader faults fixed in 5e11273); PAUSE_C must match the arm's plan.
  [ -n "${RERUN:-}" ] && args+=(--rerun-failed-with "$RERUN")
  echo "arm $3 start $(date -Iseconds) model $2 harness $HASH" >> $log
  $PY "${args[@]}" >> $log 2>&1
  echo "arm $3 exit $? $(date -Iseconds)" >> $log
}
ARMS=${2:-"a2 a1 ha2 ha1 a0"}  # e.g. bash run-exam.sh f "a1 ha2 ha1" after a stop
want() { case " $ARMS " in *" $1 "*) return 0 ;; esac; return 1; }
model() {  # tag model with-a0
  want a2  && run $1 $2 a2  exam-a2-full.yaml             F4 rescue   tasks/redrunner
  want a1  && run $1 $2 a1  exam-a1-unity-f4.yaml         F4 baseline tasks/redrunner
  want ha2 && run $1 $2 ha2 exam-heldout-a2-full.yaml     F4 rescue   tasks/redrunner-heldout
  want ha1 && run $1 $2 ha1 exam-heldout-a1-unity-f4.yaml F4 baseline tasks/redrunner-heldout
  [ "$3" = yes ] && want a0 && run $1 $2 a0 exam-a0-leaf-original.yaml F2 "" tasks/redrunner
  echo "model $2 end $(date -Iseconds)" >> ../phase0/runs/exam-configs/exam-$1.log
}
case $WHICH in *q*) model q qwen3.5-4b yes ;; esac
case $WHICH in *f*) model f frognano-4b no ;; esac
