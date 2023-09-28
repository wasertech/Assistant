from .vllm import vLLM
from .hf import get_hf_llm

def get_llm(max_tokens=500, temperature=0.0, streaming=False, callbacks=[]):
    vllm = vLLM(max_tokens=max_tokens, temperature=temperature, streaming=streaming, callbacks=callbacks)
    if vllm.is_nlp_server_up():
        return vllm
    else:
        print("Warning: Could not reach internal service!")
        print("Falling back to a small language model... loading now...")
        print("This is slow and will happen every time the service is unreachable (downloading will only happen once).")
        print("Consider running the assistant as a service to improve loading times.")
        print("python -m assistant.as_service")
        return get_hf_llm(max_tokens=max_tokens)
