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

from vllm.engine.arg_utils import AsyncEngineArgs
from vllm.engine.async_llm_engine import AsyncLLMEngine
from vllm.sampling_params import SamplingParams
from vllm.utils import random_uuid

# Language model
from langchain_huggingface import HuggingFacePipeline
from langchain.chains import LLMChain
from langchain.prompts import PromptTemplate

# Embedding model
from langchain_huggingface import HuggingFaceEmbeddings
import sentence_transformers

from assistant import default_service, ASSISTANT_PATH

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

def get_gpu_required_memory():
    """Get GPU required memory to load the main model."""
    return default_service["llm_required_memory"] + default_service["emmbed_required_memory"]

def check_cuda_gpu():
    """Check CUDA GPU and return active GPU ID."""
    
    gpu_count = get_gpu_count()

    assert gpu_count is not None, "No CUDA GPUs available!"
    assert gpu_count >= 1, "No CUDA GPUs available!"

    print(f"\nFound {gpu_count} CUDA GPU{'s' if gpu_count > 1 else ''} available.")

    gpu_mem = get_gpu_memory()
    
    req_mem = get_gpu_required_memory()

    assert gpu_mem is not None, "No CUDA GPUs available!"
    assert gpu_mem >= req_mem, f"Not enough memory available on GPU! ({req_mem/1_000} Gb required but only {gpu_mem/1_000} Gb available.)"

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
    proc_unit = None
    
    try:
        proc_unit = check_cuda_gpu()
    except AssertionError as e:
        print(e)

        # TODO: Check for ROCm GPU
        # TODO: Check for Intel GPU
        # TODO: Check for TPU
        # TODO: Check for NPU
    
    return proc_unit

app = FastAPI(title="Assistant API", description="API for Assistant Language Model and Embedding Model")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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
    - other fields: the sampling parameters (See `SamplingParams` for details).
    """
    request_dict = await request.json()
    prompt = request_dict.pop("prompt")
    stream = request_dict.pop("stream", False)
    sampling_params = SamplingParams(**request_dict)
    request_id = random_uuid()
    results_generator = engine.generate(prompt, sampling_params, request_id)

    # Streaming case
    async def stream_results() -> AsyncGenerator[bytes, None]:
        async for request_output in results_generator:
            # prompt = request_output.prompt
            # text_outputs = [
            #     prompt + output.text for output in request_output.outputs
            # ]
            text_outputs = [
                output.text for output in request_output.outputs
            ]
            ret = {"text": text_outputs}
            yield (json.dumps(ret) + "\0").encode("utf-8")

    async def abort_request() -> None:
        await engine.abort(request_id)

    if stream:
        background_tasks = BackgroundTasks()
        # Abort the request if the client disconnects.
        background_tasks.add_task(abort_request)
        return StreamingResponse(stream_results(), background=background_tasks)

    # Non-streaming case
    final_output = None
    async for request_output in results_generator:
        if await request.is_disconnected():
            # Abort the request if the client disconnects.
            await engine.abort(request_id)
            return Response(status_code=499)
        final_output = request_output

    assert final_output is not None
    # prompt = final_output.prompt
    # text_outputs = [prompt + output.text for output in final_output.outputs]
    text_outputs = [output.text for output in final_output.outputs]
    ret = {"text": text_outputs}
    return JSONResponse(ret)

if __name__ == "__main__":
    print("Starting Assistant as a service...")
    print("Checking for GPU...", end="")
    GPU = check_gpu()
    
    if GPU is not None:
        print(f"Using GPU#{GPU}.")
    else:
        print("No GPU available.")

    logging.basicConfig(level=logging.DEBUG)

    TIMEOUT_KEEP_ALIVE = 5  # seconds.
    TIMEOUT_TO_PREVENT_DEADLOCK = 1  # seconds.
    CHACHE_DIR = os.path.join(ASSISTANT_PATH, "cache", "huggingface")

    if not os.path.exists(CHACHE_DIR):
        os.makedirs(CHACHE_DIR, exist_ok=True)
    
    default_host = default_service.get("host", "0.0.0.0")
    default_port = default_service.get("port", 8000)
    default_model = default_service.get("model")
    default_tokenizer = default_service.get("tokenizer", default_model)
    default_dtype = default_service.get("dtype")
    default_quantization = default_service.get("quantization")
    default_max_length = default_service.get("max_length")
    
    required_memory = default_service.get("llm_required_memory")
    gpu_memory = get_gpu_memory()
    if required_memory is not None and gpu_memory is not None:
        default_memory_utilization = required_memory / gpu_memory
    else:
        default_memory_utilization = 0.9
    
    print(f"Required memory: {required_memory/1_000} Gb")
    print(f"GPU memory: {gpu_memory/1_000} Gb")
    print(f"Memory utilization: {default_memory_utilization*100:.2f}%")
    
    parser = argparse.ArgumentParser()
    
    parser.add_argument("--host", type=str, default=default_host)
    parser.add_argument("--port", type=int, default=default_port)
    
    # Embedding model args
    parser.add_argument("--embed", type=str, default="intfloat/e5-large-v2", help="Embedding model to use")
    parser.add_argument("--embed-device", type=str, default="cuda" if GPU is not None else "cpu", help="Embedding model device")
    parser.add_argument("--embed-norm", type=bool, default=True, help="Normalize embeddings")

    # Language model args
    vllm_parser = AsyncEngineArgs.add_cli_args(parser)
    vllm_args = vllm_parser.parse_args()
        
    if default_model is not None:
        vllm_args.model = default_model
    if default_tokenizer is not None:
        vllm_args.tokenizer = default_tokenizer
    if default_dtype is not None:
        vllm_args.dtype = default_dtype
    if default_quantization is not None:
        vllm_args.quantization = default_quantization
    if default_max_length is not None:
        vllm_args.max_model_len = default_max_length
    if GPU is not None:
        vllm_args.tensor_parallel_size = int(str(GPU).split(",", maxsplit=1)[0])
    vllm_args.gpu_memory_utilization = default_memory_utilization
    
    args = parser.parse_args()
    
    print(f"Using {vllm_args.model} as language model.")
    
    print("Loading language model...")
    engine_args = AsyncEngineArgs.from_cli_args(vllm_args)
    engine = AsyncLLMEngine.from_engine_args(engine_args)
    
    print("Loading embedding model...")
    emmbeding_engine_model = args.embed
    emmbeding_engine_model_kwargs = {'device': args.embed_device}
    emmbeding_engine_encode_kwargs = {'normalize_embeddings': args.embed_norm}
    emmbeding_engine = HuggingFaceEmbeddings(
        model_name=emmbeding_engine_model,
        model_kwargs=emmbeding_engine_model_kwargs,
        encode_kwargs=emmbeding_engine_encode_kwargs,
        cache_folder=CHACHE_DIR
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
    
    emmbeding_engine.client.stop_multi_process_pool(emmbeding_engine_pool)

