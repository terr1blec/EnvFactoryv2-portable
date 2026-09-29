"""OpenAI-compatible API and native SGLang /generate, with explicit usage."""
import asyncio
import copy
import json
import os
import time

import httpx
from openai import AsyncOpenAI, APIConnectionError, APIStatusError, APITimeoutError

from .common import (_render_messages, _render_new_messages,
                     _strip_reasoning_in_history, _map_tokens_to_ids, parse_turn)
from src.tools.tool_parser import ToolCall, get_tool_parser


class BudgetExhausted(Exception):
    pass


def api_messages(messages):
    """Add native tool-call IDs to frozen RL history without exposing private fields."""
    result, pending = [], []
    for source in copy.deepcopy(messages):
        message = {k: v for k, v in source.items() if k in ('role', 'content', 'tool_calls', 'reasoning_content', 'tool_call_id', 'name')}
        if source['role'] == 'assistant' and source.get('tool_calls'):
            calls = []
            for i, call in enumerate(source['tool_calls']):
                function = copy.deepcopy(call['function'])
                if not isinstance(function['arguments'], str):
                    function['arguments'] = json.dumps(function['arguments'], ensure_ascii=False)
                cid = call.get('id') or f'history_{len(result)}_{i}'
                calls.append({'id': cid, 'type': 'function', 'function': function})
                pending.append(cid)
            message['tool_calls'] = calls
        if source['role'] == 'assistant':
            message.setdefault('reasoning_content', '')
        if source['role'] == 'tool':
            if not pending:
                raise ValueError('Frozen public history has an unmatched tool result')
            message['tool_call_id'] = pending.pop(0)
        result.append(message)
    if pending:
        raise ValueError('Frozen history has tool calls without results')
    return result


class APIBackend:
    def __init__(self, config):
        self.config = config
        key = os.environ.get(config.get('api_key_env', ''), '')
        if not key:
            raise ValueError(f'Missing API credential variable: {config.get("api_key_env")}')
        self.client = AsyncOpenAI(base_url=config['endpoint'], api_key=key,
                                  timeout=config.get('timeout_seconds', 180), max_retries=0)
        self.retry_events = []
        self.last_response = None
        self.on_retry = None
        self.parser = get_tool_parser(config.get('tool_format', 'deepseek_v4'))
        self.messages = []
        self.usage = {'prompt_tokens': 0, 'completion_tokens': 0}
        self.accounting = 'API completion_tokens (includes provider-counted reasoning); context checked using reported prompt usage after each response'

    async def close(self):
        await self.client.close()

    def start(self, messages, tools, runtime):
        self.messages = api_messages(messages)
        self.tools, self.runtime = tools, runtime

    async def request(self, messages, tools, max_tokens, generation=None):
        settings = copy.deepcopy(generation if generation is not None else self.config.get('generation', {}))
        extra = settings.pop('extra_body', {})
        extra.update(settings.pop('provider_options', {}))
        settings.pop('max_tokens', None)
        settings.pop('max_new_tokens', None)
        kwargs = dict(model=self.config['model'], messages=messages, max_tokens=max_tokens, **settings)
        if tools:
            kwargs['tools'] = tools
        if extra:
            kwargs['extra_body'] = extra
        for retry in range(self.config.get('max_request_retries', 2) + 1):
            try:
                response = await self.client.chat.completions.create(**kwargs)
                return response.model_dump(exclude_none=True)
            except (APIConnectionError, APITimeoutError, APIStatusError) as exc:
                status = getattr(exc, 'status_code', None)
                retryable = status is None or status in (408, 409, 429) or status >= 500
                self.retry_events.append({'retry': retry, 'error_type': type(exc).__name__, 'status': status})
                if not retryable or retry == self.config.get('max_request_retries', 2):
                    raise
                if self.on_retry:
                    self.on_retry(retry=retry + 1, error=type(exc).__name__, status=status, delay=min(2 ** retry, 8))
                await asyncio.sleep(min(2 ** retry, 8))

    async def generate(self, remaining):
        maximum = min(remaining, self.config.get('generation', {}).get('max_tokens', remaining))
        raw = await self.request(self.messages, self.tools, maximum)
        self.last_response = raw
        choice = raw['choices'][0]
        message = choice['message']
        usage = raw.get('usage') or {}
        if 'completion_tokens' not in usage or 'prompt_tokens' not in usage:
            raise ValueError('API did not report token usage; cannot enforce the fixed budget')
        for k in self.usage:
            self.usage[k] += usage[k]
        content = message.get('content') or ''
        calls = [ToolCall(name=c['function']['name'], arguments=c['function']['arguments']) for c in message.get('tool_calls', [])]
        malformed = not calls and (choice['finish_reason'] == 'tool_calls' or self.parser.is_tool_call_attempt(content))
        # Native function calling is the API contract; text-only pseudo-calls are format errors.
        self.messages.append({k: v for k, v in message.items() if k in ('role', 'content', 'reasoning_content', 'tool_calls')})
        reason = None
        if choice['finish_reason'] == 'length':
            reason = ('generation_budget' if self.usage['completion_tokens'] >= self.runtime['rollout_max_response_len']
                      else 'response_truncated')
        elif self.usage['completion_tokens'] > self.runtime['rollout_max_response_len']:
            reason = 'generation_budget'
        elif choice['finish_reason'] not in ('stop', 'tool_calls'):
            reason = 'api_error'
        elif usage['prompt_tokens'] + usage['completion_tokens'] > self.runtime['rollout_max_context_len']:
            reason = 'context_budget'
        return {'raw': raw, 'content': content, 'calls': calls, 'malformed': malformed,
                'reason': reason, 'usage': usage, 'actual_model': raw.get('model'), 'message': self.messages[-1]}

    def observe(self, observations):
        calls = self.messages[-1].get('tool_calls', [])
        if calls:
            self.messages.extend({'role': 'tool', 'tool_call_id': c['id'], 'content': result}
                                 for c, result in zip(calls, observations))
        else:
            self.messages.append({'role': 'user', 'content': '\n'.join(observations)})
        return False


class SGLangBackend:
    def __init__(self, config, tokenizer=None):
        self.config = config
        if tokenizer is None:
            from transformers import AutoTokenizer
            tokenizer = AutoTokenizer.from_pretrained(config['tokenizer_path'], local_files_only=True)
        self.tokenizer = tokenizer
        self.parser = None
        self.model_info = None
        self.usage = {'prompt_tokens': 0, 'completion_tokens': 0}
        self.retry_events = []
        self.last_response = None
        self.accounting = 'Native SGLang token IDs; EnvEval chat template, observation append, parser and budgets'
        self.client = httpx.AsyncClient(timeout=config.get('timeout_seconds', 180))

    async def close(self):
        await self.client.aclose()

    def start(self, messages, tools, runtime):
        self.messages = copy.deepcopy(messages)
        self.tools, self.runtime = tools, runtime
        self.parser = get_tool_parser(runtime['tool_format'])
        self.eos = self.tokenizer.eos_token
        if not self.eos:
            raise ValueError('Tokenizer must define EOS')
        text = _render_messages(self.tokenizer, self.messages, tools, True)
        self.tokens = self.tokenizer(text, add_special_tokens=False)['input_ids']

    async def generate(self, remaining):
        if self.model_info is None:
            response = await self.client.get(self.config['endpoint'].rstrip('/') + '/get_model_info')
            response.raise_for_status()
            self.model_info = response.json()
            if self.model_info.get('model_path') != self.config['model']:
                raise ValueError(f'SGLang serves {self.model_info.get("model_path")!r}, expected {self.config["model"]!r}')
        context = self.runtime['rollout_max_context_len'] - len(self.tokens)
        if context <= 0:
            raise BudgetExhausted('context_budget')
        settings = copy.deepcopy(self.config.get('generation', {}))
        settings['max_new_tokens'] = min(settings.get('max_new_tokens', remaining), remaining, context)
        settings['no_stop_trim'] = True
        settings.setdefault('skip_special_tokens', False)
        settings.setdefault('spaces_between_special_tokens', False)
        stops = list(settings.get('stop_token_ids', []))
        stops += _map_tokens_to_ids(self.tokenizer, self.runtime.get('stop_tokens', []))
        if stops:
            settings['stop_token_ids'] = sorted(set(stops))
        payload = {'input_ids': self.tokens, 'sampling_params': settings, 'return_logprob': True}
        for retry in range(self.config.get('max_request_retries', 2) + 1):
            try:
                response = await self.client.post(self.config['endpoint'].rstrip('/') + '/generate', json=payload)
                response.raise_for_status()
                raw = response.json()
                break
            except (httpx.TransportError, httpx.HTTPStatusError) as exc:
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
                self.retry_events.append({'retry': retry, 'error_type': type(exc).__name__, 'status': status})
                if retry == self.config.get('max_request_retries', 2) or (status and status < 500 and status != 429):
                    raise
                if self.on_retry:
                    self.on_retry(retry=retry + 1, error=type(exc).__name__, status=status, delay=min(2 ** retry, 8))
                await asyncio.sleep(min(2 ** retry, 8))
        self.last_response = raw
        meta = raw['meta_info']
        if meta['finish_reason']['type'] == 'abort':
            raise RuntimeError('SGLang aborted generation')
        generated = [p[1] for p in meta['output_token_logprobs']]
        usage = {'prompt_tokens': len(self.tokens), 'completion_tokens': len(generated)}
        for k in self.usage:
            self.usage[k] += usage[k]
        self.tokens.extend(generated)
        content = raw['text'].removesuffix(self.eos)
        calls, malformed = parse_turn(self.parser, content, self.tools)
        self.messages.append({'role': 'assistant', 'content': _strip_reasoning_in_history(self.tokenizer, content)})
        return {'raw': raw, 'content': content, 'calls': calls, 'malformed': malformed,
                'reason': 'generation_budget' if meta['finish_reason']['type'] == 'length' else None,
                'usage': usage, 'actual_model': self.model_info['model_path'], 'message': self.messages[-1],
                'server_model_info': self.model_info}

    def observe(self, observations):
        new = [{'role': 'tool', 'content': item} for item in observations]
        text = _render_new_messages(self.tokenizer, self.messages, new, self.tools, self.eos)
        self.messages.extend(new)
        ids = self.tokenizer(text, add_special_tokens=False)['input_ids']
        available = self.runtime['rollout_max_context_len'] - len(self.tokens)
        self.tokens.extend(ids[:available])
        return len(ids) > available


def backend(config):
    return APIBackend(config) if config['backend'] == 'api' else SGLangBackend(config)
