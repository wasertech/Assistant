#!/usr/bin/env bash

# 1. Créer un dossier sain
mkdir -p ~/.local/lib/llama
cd ~/.local/lib/llama

# 2. Copier physiquement le binaire et les libs (pas de liens, des copies !)
cp /usr/bin/llama-server .
cp /usr/lib/libggml* .
cp /usr/lib/libllama* .

# 3. On vide la variable PATH pour le lancement et on force le chemin des libs
export LD_LIBRARY_PATH=$(pwd)
export GGML_BACKEND_DL_PATH=$(pwd)

# 4. On lance le binaire LOCAL
./llama-server \
	-hf unsloth/Qwen3.5-9B-GGUF:UD-Q4_K_XL \
	--ctx-size 16384 \
	--temp 0.6 \
	--top-p 0.95 \
	--top-k 20 \
	--min-p 0.00 \
	--alias "unsloth/Qwen3.5-9B-GGUF" \
	--port 8001 \
	--chat-template-kwargs '{"enable_thinking":true}' \
	--cont-batching -np 2 -ngl 99