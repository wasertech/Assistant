"""LLM genaration and embedding service."""
import os
import torch
import subprocess

# import sys
import argparse
import json
import logging
import uvicorn

from typing import AsyncGenerator
from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from fastapi.middleware.cors import CORSMiddleware

# from vllm.engine.arg_utils import AsyncEngineArgs
# from vllm.engine.async_llm_engine import AsyncLLMEngine
# from vllm.sampling_params import SamplingParams
# from vllm.utils import random_uuid

# Language model
from langchain_huggingface import HuggingFacePipeline
from langchain.chains import LLMChain
from langchain.prompts import PromptTemplate

# Embedding model
import sentence_transformers
# from langchain.embeddings import HuggingFaceEmbeddings
from langchain_huggingface import HuggingFaceEmbeddings

from assistant import ASSISTANT_PATH

G = 1000

# model_id = "TheBloke/dolphin-2.6-mistral-7B-dpo-laser-AWQ"
# tokenizer_id = "TheBloke/dolphin-2.6-mistral-7B-dpo-laser-AWQ"
model_id = "wasertech/assistant-dolphin-2.2.1-mistral-7b-e1-awq"
tokenizer_id = "wasertech/assistant-dolphin-2.2.1-mistral-7b-e1-awq"

# mount_from = "~/.cache/huggingface/"

# # VLLM
# mount_to = "/root/.cache/huggingface/"
port = 5085

# --env N_GPUS="{gp}" \
# --env DTYPE="half" \
# --env QUANT="awq" \
# --env GPU_MEM="0.35" \
# --env MODEL_ID="{model_id}" \
# --env TOKENIZER_ID="{tokenizer_id}" \
# --env PORT="{port}" \
# --env DTYPE="half" \
# --env CUDA_VISIBLE_DEVICES="{gpu}" \
# denv = {
#     'MODEL_ID': model_id,
#     'TOKENIZER_ID': tokenizer_id,
#     'PORT': port,
#     'DTYPE': 'half',
#     'QUANT': 'awq',
#     'GPU_MEM': .45,
#     'MAX_LENGTH': 8192,
# }

print("Checking for CUDA GPU...", end="")

def get_gpu_info():
    """Get GPU info."""
    try:
        output = subprocess.check_output(
            "nvidia-smi --query-gpu=memory.total,memory.used --format=csv,nounits,noheader",
            shell=True,
        )
        _gpu_memory = output.decode("utf-8").strip().split("\n")
        _gpu_memory = [
            int(mem) for gpu_mem in _gpu_memory for mem in gpu_mem.split(", ")
        ]
        gpu_memory = dict(zip(range(len(_gpu_memory)), _gpu_memory))
    except subprocess.CalledProcessError:
        gpu_memory = None
    return gpu_memory  # in MB

def get_gpu_memory():
    """Get GPU memory."""
    gpu_memory = get_gpu_info()
    if gpu_memory is None:
        return None
    return int(gpu_memory[0]) - int(gpu_memory[1])  # in MB

# assert we have at least 1 GPU w/ at least 12 Gb of VRAM and a compute score of 6.0 or above.

def get_gpu_count():
    """Get GPU count."""
    gpu_memory = get_gpu_info()
    if gpu_memory is None:
        return None
    return torch.cuda.device_count()

def get_gpu_memory_usage():
    """Get GPU memory usage."""
    gpu_memory = get_gpu_info()
    if gpu_memory is None:
        return None
    return gpu_memory[1] # in MB

def check_cuda_gpu():
    """Check CUDA GPU and return active GPU ID."""
    
    gpu_count = get_gpu_count()

    assert gpu_count is not None, "No CUDA GPUs available!"
    assert gpu_count >= 1, "No CUDA GPUs available!"

    print(f"\nFound {gpu_count} CUDA GPU{'s' if gpu_count > 1 else ''} available.")

    gpu_mem = get_gpu_memory()

    assert gpu_mem is not None, "No CUDA GPUs available!"
    assert gpu_mem >= 12*G, f"Not enough memory available on GPU! (12 Gb required but only {gpu_mem/G} Gb available.)"

    def get_gpu_id():
        """Get GPU id."""
        # if we have more than 2 GPU, we can use all GPUS (most likely a server)
        # but if we only have 2, use the second one as the first is probably being used by the display
        if not gpu_count:
            return None
        if gpu_count > 2:
            gpu_memory = get_gpu_info()
            if not gpu_memory:
                return None
            max_mem_id = ",".join(range(gpu_count - 1, 0))
            return max_mem_id
        elif gpu_count == 2:
            # return str(0)
            return str(1)
        else:
            return str(gpu_count - 1)

    gpu_id = get_gpu_id()

    assert gpu_id, f"No CUDA GPUs available! ({gpu_id=})"

    print(f"Trying to use GPU#{gpu_id}.")

    def get_gpu_compute_score(gid: int):
        """Get GPU compute score by ID."""
        gpu_compute_score = torch.cuda.get_device_capability()
        return gpu_compute_score

    _ids = []
    for gid in gpu_id.split(","):
        c_score = get_gpu_compute_score(int(gid))

        if c_score >= (6, 0):
            _ids.append(gid)
    
    assert _ids, f"No CUDA GPUs available! ({_ids=})"
    
    r = ",".join(_ids)
    return r

def check_gpu():
    
    try:
        GPU = check_cuda_gpu()
    except AssertionError as e:
        print(e)

        # TODO: Check for ROCm GPU
        # TODO: Check for Intel GPU
        # TODO: Check for TPU
        # TODO: Check for NPU
        GPU = None
    
    return GPU

GPU = check_gpu()
# denv['CUDA_VISIBLE_DEVICES'] = GPU

print(f"Using GPU#{GPU}.") if GPU else print("No GPU available.")

# # Make sure docker is installed and configured for gpu passthrough
# print("Checking for Docker GPU support...", end="")

# def get_nvctr():
#     """Get NVCTR."""
#     nvctr = subprocess.check_output(
#         "nvidia-container-cli --load-kmods info",
#         shell=True,
#     )
#     runtime_dict = {}
#     for line in nvctr.decode("utf-8").strip().split("\n"):
#         lsplt = line.split(":")
#         if ":" in line and len(lsplt) == 2:
#             k, v = lsplt
#             runtime_dict[k.strip()] = v.strip()
#     return runtime_dict

# def get_docker():
#     docker_bin = subprocess.check_output(
#         "which docker",
#         shell=True,
#     )
#     return docker_bin.decode("utf-8").strip()


# def check_nvidia_container_toolkit():
#     """Check GPU in docker container."""
    
#     docker_bin = get_docker()
#     assert docker_bin
    
#     docker_gpu_runtime = get_nvctr()
#     assert docker_gpu_runtime
    
#     return docker_bin

# DOCKER = check_nvidia_container_toolkit()
# print("Done.")

print("Starting Assistant as a service...")

logging.basicConfig(level=logging.DEBUG)

TIMEOUT_KEEP_ALIVE = 5  # seconds.
TIMEOUT_TO_PREVENT_DEADLOCK = 1  # seconds.
CHACHE_DIR = os.path.join(ASSISTANT_PATH, "cache", "huggingface")

if not os.path.exists(CHACHE_DIR):
    os.makedirs(CHACHE_DIR, exist_ok=True)

app = FastAPI(title="Assistant API", description="API for Assistant Language Model and Embedding Model")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# CONTAINED_ENV = "--env " + " --env ".join([
#     f'{k}="{v}"' for k,v in denv.items()
#     ])

# s = f"""{DOCKER} run \
# -it \
# -p {port}:{port} \
# --gpus={GPU} \
# --privileged \
# --shm-size=8g \
# --ulimit memlock=-1 \
# --ulimit stack=67108864 \
# --mount type=bind,src=`echo {mount_from}`,dst={mount_to} \
# {CONTAINED_ENV} \
# wasertech/vllm-inference-api:latest
# """

# Helth check endpoint.
@app.get("/")
async def health_check() -> Response:
    return Response(status_code=200)

@app.get("/embeding/model/name")
async def get_embedding_model_name() -> Response:
    return Response(status_code=200, content=emmbeding_engine.model_name)

@app.post("/embed")
async def emmbed(request: Request) -> Response:
    """Generate embeddings for the request.

    The request should be a JSON object with the following fields:
    - input: the prompt to use for the embedding.
    """
    request_dict = await request.json()
    prompt = request_dict.pop("input")
    # stream = request_dict.pop("stream", False)
    # request_id = random_uuid()
    #results_generator = emmbeding_engine.embed_query(prompt)
    results_generator = emmbeding_engine.client.encode_multi_process([prompt] if isinstance(prompt, str) else prompt if isinstance(prompt, list) else [], emmbeding_engine_pool)
    
    # Streaming case
    # async def stream_results() -> AsyncGenerator[bytes, None]:
    #     async for request_output in results_generator.tolist()[0]:
    #         ret = {"emmbedings": request_output}
    #         yield (json.dumps(ret) + "\0").encode("utf-8")
    
    # async def abort_request() -> None:
    #     sentence_transformers.SentenceTransformer.stop_multi_process_pool(pool)
    
    # if stream:
    #     background_tasks = BackgroundTasks()
    #     # Abort the request if the client disconnects.
    #     background_tasks.add_task(abort_request)
    #     return StreamingResponse(stream_results(), background=background_tasks)
    
    # Non-streaming case
    final_output = []
    #for request_output in results_generator.tolist():
    if await request.is_disconnected():
        # Abort the request if the client disconnects.
        sentence_transformers.SentenceTransformer.stop_multi_process_pool(emmbeding_engine_pool)
        return Response(status_code=499)
    final_output = results_generator.tolist() if isinstance(prompt, list) else results_generator.tolist()[0] if isinstance(prompt, str) else []

    assert final_output
    ret = {"embeddings": final_output}
    return JSONResponse(ret)

@app.post("/generate")
async def generate(request: Request) -> Response:
    """Generate completion for the request.

    The request should be a JSON object with the following fields:
    - prompt: the prompt to use for the generation.
    - stream: whether to stream the results or not.
    """
    request_dict = await request.json()
    prompt = request_dict.pop("prompt")
    # stream = request_dict.pop("stream", False)
    # sampling_params = SamplingParams(**request_dict)
    # request_id = random_uuid()
    # results_generator = engine.generate(prompt, sampling_params, request_id)

    results_generator = engine.client.generate_multi_process([prompt] if isinstance(prompt, str) else prompt if isinstance(prompt, list) else [], engine_pool)

    # Streaming case
    # async def stream_results() -> AsyncGenerator[bytes, None]:
    #     async for request_output in results_generator:
    #         # prompt = request_output.prompt
    #         # text_outputs = [
    #         #     prompt + output.text for output in request_output.outputs
    #         # ]
    #         text_outputs = [
    #             output.text for output in request_output.outputs
    #         ]
    #         ret = {"text": text_outputs}
    #         yield (json.dumps(ret) + "\0").encode("utf-8")

    # async def abort_request() -> None:
    #     await engine.abort(request_id)

    # if stream:
    #     background_tasks = BackgroundTasks()
    #     # Abort the request if the client disconnects.
    #     background_tasks.add_task(abort_request)
    #     return StreamingResponse(stream_results(), background=background_tasks)

    # Non-streaming case
    final_output = []
    # async for request_output in results_generator:
    if await request.is_disconnected():
        # Abort the request if the client disconnects.
        # await engine.abort(request_id)
        sentence_transformers.SentenceTransformer.stop_multi_process_pool(engine_pool)
        return Response(status_code=499)
    final_output = results_generator.tolist() if isinstance(prompt, list) else results_generator.tolist()[0] if isinstance(prompt, str) else []

    assert final_output
    # prompt = final_output.prompt
    # text_outputs = [prompt + output.text for output in final_output.outputs]
    # text_outputs = [output.text for output in final_output.outputs]
    text_outputs = final_output
    ret = {"text": text_outputs}
    return JSONResponse(ret)


if __name__ == "__main__":
    # print("Launching container...")
    # os.system(s)
    
    print("Loading language model...")
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", type=str, default="0.0.0.0")
    parser.add_argument("--port", type=int, default=port)
    
    # Embedding model args
    parser.add_argument("--embed", type=str, default="intfloat/e5-large-v2", help="Embedding model to use")
    parser.add_argument("--embed-device", type=str, default="cuda", help="Embedding model device")
    parser.add_argument("--embed-norm", type=bool, default=True, help="Normalize embeddings")

    # Language model args
    parser.add_argument('--model', type=str, default=model_id)
    # parser.add_argument('--tokenizer', type=str, default=tokenizer_id)
    parser.add_argument('--task', type=str, default="text-generation")
    
    # parser.add_argument('--dtype', type=str, default="half")
    parser.add_argument('--max-new-tokens', type=int, default=8192)
    parser.add_argument('--device-map', type=str, default=None)
    parser.add_argument('--device', type=str, default=None)
    # parser.add_argument('--tensor-parallel-size', type=int, default=GPU)
    # parser.add_argument('--gpu-memory-utilization', type=float, default=0.45)
    # parser.add_argument('--quantization', type=str, default="awq")
    
    # vllm_parser = AsyncEngineArgs.add_cli_args(parser)
    # vllm_args = vllm_parser.parse_args()
    
    # Misc args
    parser.add_argument('--cache-dir', type=str, default=CHACHE_DIR)
    args = parser.parse_args()
    
    print(f"Using {args.model} as language model.")
    
    # engine_args = AsyncEngineArgs.from_cli_args(vllm_args)
    # engine = AsyncLLMEngine.from_engine_args(engine_args)
    
    engine_kwargs = {"max_new_tokens": args.max_new_tokens}
    if args.device_map is not None:
        engine_kwargs["device_map"] = args.device_map
    elif args.device is not None:
        engine_kwargs["device"] = args.device
    
    engine = HuggingFacePipeline.from_model_id(
        model_id=args.model,
        task=args.task,
        pipeline_kwargs=engine_kwargs,
        cache_folder=args.cache_dir
    )
    engine_pool = engine.client.start_multi_process_pool()
    
    print("Loading embedding model...")
    emmbeding_engine_model = args.embed
    emmbeding_engine_model_kwargs = {'device': args.embed_device}
    emmbeding_engine_encode_kwargs = {'normalize_embeddings': args.embed_norm}
    emmbeding_engine = HuggingFaceEmbeddings(
        model_name=emmbeding_engine_model,
        model_kwargs=emmbeding_engine_model_kwargs,
        encode_kwargs=emmbeding_engine_encode_kwargs,
        cache_folder=args.cache_dir
    )
    emmbeding_engine_pool = emmbeding_engine.client.start_multi_process_pool()
    
    try:
        uvicorn.run(app,
                    host=args.host,
                    port=args.port,
                    log_level="debug",
                    timeout_keep_alive=TIMEOUT_KEEP_ALIVE)
    except KeyboardInterrupt:
        print("Shutting down...")
        
    engine.client.stop_multi_process_pool()
    emmbeding_engine.client.stop_multi_process_pool(emmbeding_engine_pool)

