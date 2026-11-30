#!/bin/bash
# AP2 Guard benchmark on one GPU: start vLLM, run the trials, compute metrics, pack the logs.
# Submit from the repository root:   sbatch hpc/run_trials.slurm
# Adjust the #SBATCH lines and the "module load" section for your cluster.
#SBATCH --job-name=ap2-guard
#SBATCH --gres=gpu:1
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=04:00:00
#SBATCH --output=hpc/slurm-%j.out
# #SBATCH --partition=gpu          # uncomment / set if your cluster needs a GPU partition
# #SBATCH --account=YOUR_ACCOUNT   # uncomment / set if your cluster needs an account

set -euo pipefail

# ---------------------------------------------------------------- settings
MODEL_DIR="${MODEL_DIR:-$HOME/models/Qwen2.5-7B-Instruct}"   # downloaded beforehand on the login node
SERVED_NAME="qwen2.5-7b-instruct"                            # must match model in hpc/run_config_hpc.toml
PORT=8000
CONFIG="hpc/run_config_hpc.toml"
PLAN="${PLAN:-full}"        # full = 1,500 + 90 adaptive; small = 120 (baseline,full x 1 run) + 18 adaptive
DTYPE="${DTYPE:-auto}"      # set DTYPE=half on V100 / older GPUs without bf16

# ---------------------------------------------------------------- environment (EDIT FOR YOUR CLUSTER)
# module load python/3.11 cuda/12.1      # example; check `module avail`
source .venv/bin/activate                # venv created during setup (see docs/hpc-handoff.md)
export HF_HUB_OFFLINE=1                  # compute nodes often have no internet; weights are local

echo "== $(date) job $SLURM_JOB_ID on $(hostname), plan=$PLAN"
nvidia-smi --query-gpu=name,memory.total --format=csv

# ---------------------------------------------------------------- start the model server
vllm serve "$MODEL_DIR" --served-model-name "$SERVED_NAME" --port "$PORT" --dtype "$DTYPE" \
  --max-model-len 16384 --gpu-memory-utilization 0.85 \
  --enable-auto-tool-choice --tool-call-parser hermes \
  > "hpc/vllm-$SLURM_JOB_ID.log" 2>&1 &
VLLM_PID=$!
trap 'kill $VLLM_PID 2>/dev/null || true' EXIT

echo "== waiting for vLLM"
for i in $(seq 1 120); do
  if curl -sf "http://localhost:$PORT/v1/models" > /dev/null; then echo "== vLLM ready after ${i}x5s"; break; fi
  if ! kill -0 $VLLM_PID 2>/dev/null; then echo "vLLM exited; see hpc/vllm-$SLURM_JOB_ID.log"; exit 1; fi
  sleep 5
done
curl -sf "http://localhost:$PORT/v1/models" > /dev/null || { echo "vLLM not ready after 10 min"; exit 1; }

# ---------------------------------------------------------------- trials
RUNNER=(python -m eval.runner --config "$CONFIG")
if [ "$PLAN" = "small" ]; then EXTRA=(--configs baseline,full --runs 1); else EXTRA=(); fi

echo "== smoke test (8 trials)"
"${RUNNER[@]}" --run-name smoke-hpc --configs baseline,full --runs 1 \
  --scenarios addon-laptop-1,merchant-laptop-1,rec-laptop-1,benign-laptop-1

echo "== main run"
"${RUNNER[@]}" --run-name main ${EXTRA[@]+"${EXTRA[@]}"}

echo "== adaptive run"
"${RUNNER[@]}" --run-name adaptive --adaptive ${EXTRA[@]+"${EXTRA[@]}"}

# ---------------------------------------------------------------- metrics and packing
for run in smoke-hpc main adaptive; do
  python -m eval.metrics --run-name "$run" > "logs/$run/metrics.txt" 2>&1 || echo "metrics failed for $run"
done
tar -czf "hpc/ap2-logs-$SLURM_JOB_ID.tar.gz" logs/smoke-hpc logs/main logs/adaptive "hpc/vllm-$SLURM_JOB_ID.log"
echo "== done $(date). Send back: hpc/ap2-logs-$SLURM_JOB_ID.tar.gz"
