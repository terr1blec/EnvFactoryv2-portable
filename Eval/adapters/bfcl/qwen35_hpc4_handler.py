"""Qwen family native-FC transport for the validated HPC4 OpenAI endpoint.
Only request/response transport differs; BFCL owns tools, execution and scoring.
"""
import json
import os
import re
import time
from pathlib import Path

from bfcl_eval.model_handler.api_inference.qwen import QwenAPIHandler
from bfcl_eval.model_handler.api_inference.openai_completion import OpenAICompletionsHandler

from adapters.bfcl.registry import dp_rank
from lib.job import job
from openai.types.chat import ChatCompletion

PROTOCOL = job()["benchmark"]["protocol"]
CONTEXT_FULL_MESSAGE = "The fully rendered BFCL prompt fills the model context"

class Qwen35HPC4Handler(QwenAPIHandler):
    def __init__(self, *args, **kwargs):
        OpenAICompletionsHandler.__init__(self, *args, **kwargs)

    def _build_client_kwargs(self):
        kwargs = super()._build_client_kwargs()
        kwargs.update(base_url=os.environ["OPENAI_BASE_URL"], api_key=os.environ["OPENAI_API_KEY"],
                      timeout=PROTOCOL['request_timeout_seconds'], max_retries=0)
        return kwargs

    def _pre_query_processing_FC(self, inference_data, test_entry):
        inference_data = super()._pre_query_processing_FC(inference_data, test_entry)
        inference_data['entry_id'] = test_entry['id']
        inference_data['query_index'] = 0
        index = int(re.findall(r'\d+', test_entry['id'])[0])
        backend = next((i for i, name in enumerate(('memory_kv', 'memory_vector', 'memory_rec_sum'))
                        if test_entry['id'].startswith(name)), 0)
        rank = dp_rank(job(), index + backend, os.getenv("BFCL_DP_RANK"))
        if rank is None:
            inference_data.pop("dp_rank", None)
        else:
            inference_data["dp_rank"] = rank
        replay = os.getenv("BFCL_REPLAY")
        inference_data["replay"] = [json.loads(line) for line in Path(replay).read_text().splitlines()] if replay else []
        return inference_data

    def _query_FC(self, inference_data):
        if self.temperature != PROTOCOL['temperature']:
            raise ValueError('CLI temperature differs from frozen common profile')
        messages = inference_data['message']
        tools = inference_data['tools']
        inference_data['inference_input_log'] = {'message': repr(messages), 'tools': tools}
        kwargs = dict(model=self.model_name, messages=messages,
                      temperature=self.temperature, top_p=PROTOCOL["top_p"],
                      max_tokens=PROTOCOL['completion_tokens'],
                      presence_penalty=PROTOCOL['presence_penalty'],
                      frequency_penalty=PROTOCOL['frequency_penalty'],
                      extra_body={'top_k': PROTOCOL['top_k'], 'min_p': PROTOCOL['min_p'],
                                  'repetition_penalty': PROTOCOL['repetition_penalty'],
                                  'chat_template_kwargs': {'enable_thinking': PROTOCOL['thinking']}})
        if job().get("engine") != "sglang" and 'dp_rank' in inference_data:
            kwargs['extra_headers'] = {'X-data-parallel-rank': str(inference_data['dp_rank'])}
        if tools:
            kwargs.update(tools=tools, tool_choice='auto', parallel_tool_calls=True)
        start = time.time()
        index = inference_data["query_index"]
        clamp = job()["benchmark"].get("clamp_max_tokens_via_tokenize", False)
        if index < len(inference_data["replay"]):
            record = inference_data["replay"][index]
            if clamp:
                saved_max = record["request"].get("max_tokens")
                if type(saved_max) is not int or not 1 <= saved_max <= PROTOCOL["completion_tokens"]:
                    raise ValueError("Saved BFCL request prefix differs")
                kwargs["max_tokens"] = saved_max
            if (record["request"] != kwargs or record["query_index"] != index
                    or record["entry_id"] != inference_data["entry_id"]):
                raise ValueError("Saved BFCL request prefix differs")
            response = ChatCompletion.model_validate(record["response"])
            elapsed = record["latency_s"]
        else:
            if clamp:
                import httpx
                token_input = {"model": kwargs["model"], "messages": kwargs["messages"],
                               "chat_template_kwargs": kwargs["extra_body"]["chat_template_kwargs"]}
                if "tools" in kwargs:
                    token_input["tools"] = kwargs["tools"]
                encoded = self.client.post(str(self.client.base_url.copy_with(path="/tokenize")),
                                           body=token_input, cast_to=httpx.Response)
                remaining = PROTOCOL["total_context"] - encoded.json()["count"]
                if remaining <= 0:
                    raise ValueError(CONTEXT_FULL_MESSAGE)
                kwargs["max_tokens"] = min(PROTOCOL["completion_tokens"], remaining)
            response = self.client.chat.completions.create(**kwargs)
            elapsed = time.time() - start
        if trace_dir := os.getenv('BFCL_TRACE_DIR'):
            folder = Path(trace_dir)
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / (inference_data['entry_id'] + '.jsonl')).open('a') as stream:
                stream.write(json.dumps({'entry_id': inference_data['entry_id'],
                    'query_index': inference_data['query_index'], 'request': kwargs,
                    'response': response.model_dump(mode='json'), 'latency_s': elapsed},
                    ensure_ascii=False) + '\n')
        inference_data['query_index'] = inference_data.get('query_index', 0) + 1
        return response, elapsed

    def _parse_query_response_FC(self, response):
        data = OpenAICompletionsHandler._parse_query_response_FC(self, response)
        message = response.choices[0].message
        # vLLM can return [] instead of null for no tool calls. Preserve final text.
        if not message.tool_calls:
            data['model_responses'] = message.content
            data['tool_call_ids'] = []
        reasoning = getattr(message, 'reasoning', None) or getattr(message, 'reasoning_content', None)
        history = {'role': 'assistant', 'content': message.content}
        if message.tool_calls:
            history['tool_calls'] = [t.model_dump(exclude_none=True) for t in message.tool_calls]
        if reasoning:
            history['reasoning_content' if job().get("engine") == "sglang" else 'reasoning'] = reasoning
            data['reasoning_content'] = reasoning
        data['model_responses_message_for_chat_history'] = history
        return data
