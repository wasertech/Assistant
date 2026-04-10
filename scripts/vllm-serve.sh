#!/usr/bin/env bash

export OMP_NUM_THREADS=4

vllm serve \
    QuantTrio/Qwen3.5-9B-AWQ \
    --served-model-name qwen3.5-9b-awq \
    --max-num-seqs 8 \
    --max-model-len 262144  \
    --gpu-memory-utilization 0.65 \
    --tensor-parallel-size 1 \
    --enable-auto-tool-choice \
    --tool-call-parser qwen3_coder \
    --reasoning-parser qwen3 \
    --speculative-config '{"method":"qwen3_next_mtp","num_speculative_tokens":2}' \
    --trust-remote-code \
    --host 0.0.0.0 \
    --port 8000 \
	--enforce-eager
