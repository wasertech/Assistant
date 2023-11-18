import os
import torch

# model_id = "wasertech/assistant-llama2-7b-merge-bf16"
# model_id = "wasertech/assistant-llama2-7b-chat-fp16"
# model_id = "TheBloke/Llama-2-7b-chat-fp16"
# model_id = "Photolens/llama-2-7b-langchain-chat"
# model_id = "wasertech/assistant-llama2-chat-rlhf-awq"
# model_id = "mistralai/Mistral-7B-Instruct-v0.1"
# tokenizer_id = "mistralai/Mistral-7B-Instruct-v0.1"

model_id = "ehartford/dolphin-2.2.1-mistral-7b"
tokenizer_id = "ehartford/dolphin-2.2.1-mistral-7b"

mount_from = "~/.cache/huggingface/hub/"

# VLLM
mount_to = "/root/.cache/huggingface/hub/"
port = 5085
ngpus = torch.cuda.device_count()
# --env N_GPUS="{ngpus}" \
# --env DTYPE="half" \
# --env QUANT="awq" \
# --env GPU_MEM="0.35" \
s = f"""docker run \
-it \
-p {port}:{port} \
--gpus=all \
--privileged \
--shm-size=8g \
--ulimit memlock=-1 \
--ulimit stack=67108864 \
--mount type=bind,src=`echo {mount_from}`,dst={mount_to} \
--env MODEL_ID="{model_id}" \
--env TOKENIZER_ID="{tokenizer_id}" \
--env PORT="{port}" \
--env DTYPE="half" \
wasertech/vllm-inference-api:latest
"""

# #!/usr/bin/env python
# import os, sys
# import json
# import requests
# import websockets
# import asyncio
# import ftfy
# import yaml

# from time import perf_counter, mktime
# from datetime import datetime
# from concurrent.futures import ThreadPoolExecutor
# from sanic import Sanic, response
# from sanic.log import logger

# # from assistant.rasa.nlp import AgentRasaInterface
# # from assistant.rasa.conversations import Conversations
# from assistant.say import TTS
# from assistant.api.responses import Conversation, Response, Error
# #from assistant.predictor import PredictorCompleter
# from assistant.responder import Responder
# from assistant import (
#     USERNAME,
#     ASSISTANT_PATH,
#     LANG,
#     I18N,
# )
# #from domain.management import enable_service_now as dmt_now

# #dmt_now()

# USER = USERNAME.lower()

# HOST, PORT = "0.0.0.0", 5068

# def stamptime():
#     return str(mktime(datetime.now().timetuple()))

# # Initialze Sanic and ThreadPoolExecutor
# executor = ThreadPoolExecutor(max_workers=4)
# app = Sanic("assistant_service")

# app.ctx.is_q_locked = False

# #nlp = AgentRasaInterface(host="localhost", port="5005")

# #if not nlp.is_nlp_server_up():
# #    sys.exit(1)

# conversations = Conversations()

# answer = nlp.interpret_nlp_using_server("hello")
# conversations.add_conversation(USER, "agent", answer, stamptime())

# tts = TTS(host="localhost", port="5067", language=I18N, style_wav=f"{ASSISTANT_PATH}/data/en/TTS/styles/default.wav")

# responder = Responder(LANG)

# # try:
# #     asyncio.run(tts.say([answer,]))
# # except (ConnectionRefusedError, OSError, Exception):
# #     pass

# # def load_nointent():
# #     yf = f"{ASSISTANT_PATH}/nointent.yml"
# #     if os.path.exists(yf):
# #         with open(yf, 'r') as f:
# #             return yaml.load(f)
# #     else:
# #         return {}

# # def save_nointent(nointent):
# #     yf = f"{ASSISTANT_PATH}/nointent.yml"
# #     with open(yf, 'w') as f:
# #         yaml.dump(nointent, f)

# # def add_to_nointent(sentence):
# #     ni = load_nointent()
# #     if ni.get('nointent'):
# #         ni['nointent'] = []
# #         save_nointent(ni)
# #     if sentence not in ni.get('nointent', []):
# #         ni['nointent'].append(sentence)
# #         save_nointent(ni)

# async def worker(name, queue):
#     while True:
#         job = await queue.get()
#         size = queue.qsize()
#         try:
#             await tts.say([job,])
#         except ConnectionRefusedError:
#             pass
#         queue.task_done()
#         print(f"{name} just said {job}. {size} sentence(s) remaining")

# @app.route("/", methods=["GET"])
# async def healthcheck(_):
#     return response.text("Welcome to assistance: Assistant as a Service!")

# # @app.route('/api/v1/conversation/<user:[A-z]+>', methods=["GET"])
# # async def conversation(request, user):
# #     logger.debug(f"Received {request.method} request at {request.path}")

# #     try:
# #         conv = conversations.get_conversation(user)
# #         return response.json(json.dumps(Conversation(conv, user).__dict__))
# #     except Exception as e:  # pylint: disable=broad-except
# #         logger.debug(f"Failed to process {request.method} request at {request.path}. The exception is: {str(e)}.")
# #         raise e
# #         return response.text(f"Someting went wrong: {str(e)}")

# @app.route('/api/v1/say/<user:[A-z]+>', methods=["POST"])
# async def say(request, user):
#     while app.ctx.is_q_locked:
#         logger.debug("Waiting for queue...")
#         await asyncio.sleep(0.2)
#     logger.debug("Locking queue...")
#     app.ctx.is_q_locked = True
#     logger.debug(f"Received {request.method} request at {request.path}")
#     to_say = request.json.get('text')
#     inference_start = perf_counter()
#     if to_say:
#         _s = stamptime()
#         conversations.add_conversation(user, "agent", to_say, _s)
#         await app.ctx.queue.put(to_say)
#         app.add_task(worker(f"Worker-{app.ctx.queue.qsize()}-{_s}", app.ctx.queue))
#     app.ctx.is_q_locked = False
#     inference_end = perf_counter() - inference_start
#     logger.debug(f"Completed {request.method} request at {request.path} in {inference_end} seconds")
#     return response.text(to_say)

# @app.websocket("/api/v1/assistant")
# async def assistant(request, ws):
#     logger.debug(f"Received {request.method} request at {request.path}")

#     try:
#         query = await ws.recv()
#         query_json = json.loads(query.decode('utf-8'))

#         user = query_json.get('user')
#         q = query_json.get('query')

#         if q:
#             conversations.add_conversation(user, "user", q, stamptime())

#             inference_start = perf_counter()
#             answer = await app.loop.run_in_executor(executor, lambda: nlp.run(q))
#             inference_end = perf_counter() - inference_start
#             if answer:
#                 _a = ftfy.fix_text(answer)
#                 if "/clear" in _a: # user can ask assistant to clear the screen
#                     conversations.archive_conversation(user)
#                 elif "/exit" in _a:
#                     conversations.archive_conversation(user)
#                 else:
#                     _s = stamptime()
#                     conversations.add_conversation(user, "agent", _a, _s)
#                     while app.ctx.is_q_locked:
#                         await asyncio.sleep(0.2)
#                     app.ctx.is_q_locked = True
#                     await app.ctx.queue.put(_a)
#                     app.add_task(worker(f"Worker-{app.ctx.queue.qsize()}-{_s}", app.ctx.queue))
#                     app.ctx.is_q_locked = False

#                 await ws.send(json.dumps(Response(_a, inference_end).__dict__))
#             else:
#                 # add to nointent list
#                 # add_to_nointent(q)
#                 # fallback response
#                 a = responder.answer(q)
#                 _s = stamptime()
#                 conversations.add_conversation(user, "agent", a, _s)
#                 while app.ctx.is_q_locked:
#                     await asyncio.sleep(0.2)
#                 app.ctx.is_q_locked = True
#                 await app.ctx.queue.put(_a)
#                 app.add_task(worker(f"Worker-{app.ctx.queue.qsize()}-{_s}", app.ctx.queue))
#                 app.ctx.is_q_locked = False

#                 await ws.send(json.dumps(Response(_a, inference_end).__dict__))
#             logger.debug(f"Completed {request.method} request at {request.path} in {inference_end} seconds")
#         else:
#             logger.debug(f"Completed {request.method} request at {request.path} without query")
#     except Exception as e:  # pylint: disable=broad-except
#         app.ctx.is_q_locked = False
#         logger.debug(f"Failed to process {request.method} request at {request.path}. The exception is: {str(e)}.")
#         await ws.send(json.dumps(Error("Something went wrong").__dict__))
#         raise e

#     await ws.close()

# @app.listener('after_server_start')
# def create_task_queue(app):
#     app.ctx.queue = asyncio.Queue(3)
#     app.add_task(tts.pronounce())

# @app.websocket("/api/v2/interpret")
# async def interpret(request, ws):
#     try:
#         query = await ws.recv()
#         query_json = json.loads(query.decode('utf-8'))

#         user = query_json.get('user', 'UnkownUser')
#         q = query_json.get('query')

#         if q:
#             conversations.add_conversation(user, "user", q, stamptime())

#             inference_start = perf_counter()
#             answer = responder.answer(q)
#             inference_end = perf_counter() - inference_start

#             _s = stamptime()
#             conversations.add_conversation(user, "agent", answer, _s)
#             while app.ctx.is_q_locked:
#                 await asyncio.sleep(0.2)
#             app.ctx.is_q_locked = True
#             await app.ctx.queue.put(answer)
#             app.add_task(worker(f"Worker-{app.ctx.queue.qsize()}-{_s}", app.ctx.queue))
#             app.ctx.is_q_locked = False

#             await ws.send(json.dumps(Response(answer, inference_end).__dict__))
#             logger.debug(f"Completed {request.method} request at {request.path} in {inference_end} seconds")
#         else:
#             logger.debug(f"Completed {request.method} request at {request.path} without query")
#     except Exception as e:  # pylint: disable=broad-except
#         app.ctx.is_q_locked = False
#         logger.debug(f"Failed to process {request.method} request at {request.path}. The exception is: {str(e)}.")
#         await ws.send(json.dumps(Error("Something went wrong").__dict__))
#         raise e

#     await ws.close()

# @app.route('/api/v1/predict', methods=["POST"])
# async def preditct(request):
#     logger.debug(f"Received {request.method} request at {request.path}")
#     input_text = request.json.get('text')
#     inference_start = perf_counter()
#     if input_text:
#         next_tokens = responder.predict_next_word(input_text, n=5)
#     else:
#         next_tokens = []
#     inference_end = perf_counter() - inference_start
#     logger.debug(f"Completed {request.method} request at {request.path} in {inference_end} seconds")
#     return response.json({'prediction': next_tokens})

if __name__ == "__main__":
#     app.run(
#         host=HOST,
#         port=PORT,
#         access_log=True,
#         debug=True,
#     )
    os.system(s)

