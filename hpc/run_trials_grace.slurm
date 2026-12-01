#!/bin/bash
# AP2 Guard benchmark on TAMU HPRC Grace (one GPU): start vLLM, run the trials, compute metrics, pack the logs.
# Same steps as hpc/run_trials.slurm, with Grace settings. Submit from the project root ($SCRATCH/ap2):
#   sbatch hpc/run_trials_grace.slurm                    # full plan on an A100
#   PLAN=smoke sbatch --time=00:30:00 hpc/run_trials_grace.slurm   # check: vLLM + 8 smoke trials only
#   PLAN=small sbatch --time=01:00:00 hpc/run_trials_grace.slurm
#   DTYPE=half sbatch --gres=gpu:rtx:1 --time=08:00:00 hpc/run_trials_grace.slurm   # RTX 6000 (no bf16)
#SBATCH --job-name=ap2-guard
#SBATCH --partition=gpu
#SBATCH --gres=gpu:a100:1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=48G
#SBATCH --time=03:00:00
#SBATCH --account=132701812949
#SBATCH --output=hpc/slurm-%j.out

set -euo pipefail
cd "$SLURM_SUBMIT_DIR"

# ---------------------------------------------------------------- settings
MODEL_DIR="${MODEL_DIR:-$SCRATCH/models/Qwen2.5-7B-Instruct}"
SERVED_NAME="qwen2.5-7b-instruct"                            # must match model in hpc/run_config_hpc.toml
PORT=8000
CONFIG="hpc/run_config_hpc.toml"
PLAN="${PLAN:-full}"        # full = 1,500 + 90 adaptive; small = 120 (baseline,full x 1 run) + 18 adaptive; smoke = 8 only
DTYPE="${DTYPE:-auto}"      # DTYPE=half on RTX 6000 / T4 (no bf16)

# ---------------------------------------------------------------- environment (Grace)
module purge
module load GCCcore/13.3.0 Python/3.12.3
source .venv/bin/activate
export HF_HUB_OFFLINE=1                                  # weights are already local
# Keep every cache on scratch: $HOME has a 10k-file quota.
export HF_HOME="$SCRATCH/.hf" XDG_CACHE_HOME="$SCRATCH/.cache"
export VLLM_CACHE_ROOT="$SCRATCH/.cache/vllm" TRITON_CACHE_DIR="$SCRATCH/.cache/triton"
export TORCHINDUCTOR_CACHE_DIR="$SCRATCH/.cache/inductor"
# Grace compute nodes have no nvcc, so FlashInfer's JIT sampler cannot compile (job 20747907 failed on this).
# Use vLLM's built-in PyTorch sampler instead; same sampling parameters, no compilation.
export VLLM_USE_FLASHINFER_SAMPLER=0

echo "== $(date) job $SLURM_JOB_ID on $(hostname), plan=$PLAN, dtype=$DTYPE"
nvidia-smi --query-gpu=name,memory.total,driver_version --format=csv
python -c "import vllm, torch; print('vllm', vllm.__version__, 'torch', torch.__version__)"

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

if [ "$PLAN" = "smoke" ]; then
  python -m eval.metrics --run-name smoke-hpc > logs/smoke-hpc/metrics.txt 2>&1 || echo "metrics failed for smoke-hpc"
  cat logs/smoke-hpc/metrics.txt
  echo "== smoke-only plan done $(date). Full run: sbatch hpc/run_trials_grace.slurm"
  exit 0
fi

echo "== main run"
"${RUNNER[@]}" --run-name main ${EXTRA[@]+"${EXTRA[@]}"}

echo "== adaptive run"
"${RUNNER[@]}" --run-name adaptive --adaptive ${EXTRA[@]+"${EXTRA[@]}"}

# ---------------------------------------------------------------- metrics and packing
for run in smoke-hpc main adaptive; do
  python -m eval.metrics --run-name "$run" > "logs/$run/metrics.txt" 2>&1 || echo "metrics failed for $run"
done
tar -czf "hpc/ap2-logs-$SLURM_JOB_ID.tar.gz" logs/smoke-hpc logs/main logs/adaptive "hpc/vllm-$SLURM_JOB_ID.log"
echo "== done $(date). Results: hpc/ap2-logs-$SLURM_JOB_ID.tar.gz"
