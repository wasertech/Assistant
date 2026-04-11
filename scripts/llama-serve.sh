#!/usr/bin/env bash

# 1. Créer un dossier sain
# mkdir -p ~/.local/lib/llama
cd ~/.local/lib/llama

# 2. Copier physiquement le binaire et les libs (pas de liens, des copies !)
# cp /usr/bin/llama-server .
# cp /usr/lib/libggml* .
# cp /usr/lib/libllama* .

# 3. On vide la variable PATH pour le lancement et on force le chemin des libs
export LD_LIBRARY_PATH=$(pwd)
export GGML_BACKEND_DL_PATH=$(pwd)

# 4. On lance le binaire LOCAL
./llama-server \
	-hf "bartowski/Qwen_Qwen3.5-9B-GGUF:Q6_K_L" \
	-hfd "bartowski/Qwen_Qwen3.5-2B-GGUF:Q8_0" \
	--ctx-size 64000 \
	--temp 0.6 \
	--top-p 0.95 \
	--top-k 20 \
	--min-p 0.00 \
	--alias "qwen3.5-9b" \
	--port 8001 \
	--cont-batching -np 2 -ngl 99 -ngld 99 \
	--reasoning on
