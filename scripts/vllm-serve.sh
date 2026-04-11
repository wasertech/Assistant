#!/usr/bin/env bash

export OMP_NUM_THREADS=4

PORT=8000


docker run --runtime nvidia --gpus=all -v ~/.cache/huggingface:/root/.cache/huggingface -p ${PORT}:${PORT} vllm/vllm-openai:latest \
    QuantTrio/Qwen3.5-9B-AWQ \
    --served-model-name qwen3.5-9b-awq \
    --max-num-seqs 8 \
    --max-model-len 128000  \
    --gpu-memory-utilization 0.90 \
    --tensor-parallel-size 1 \
    --enable-auto-tool-choice \
    --tool-call-parser qwen3_coder \
    --reasoning-parser qwen3 \
	--reasoning-config '{"reasoning_start_str":"<think>","reasoning_end_str":"</think>"}' \
    --speculative-config '{"method":"qwen3_next_mtp","num_speculative_tokens":2}' \
    --trust-remote-code \
    --host 0.0.0.0 \
    --port ${PORT} \
	--enforce-eager
