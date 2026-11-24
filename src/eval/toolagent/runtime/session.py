"""One attempt owns its initial state and clients; schemas can be shared."""
import copy
from uuid import uuid4

from .common import call_tools


class Session:
    def __init__(self, manager, task):
        self.manager = manager
        self.initial = copy.deepcopy(task['initial_state'])
        self.envs = list(task['envs'])
        self.tools = {s['function']['name'] for s in task['tools']}
        self.clients = {}
        self.id = uuid4().hex

    def execute(self, calls):
        events = []
        results = call_tools(self.manager, calls, self.tools, self.clients,
                             self.initial, self.id, execution_events=events)
        return results, events

    def state(self):
        state = copy.deepcopy(self.initial)
        for env, cid in self.clients.items():
            state[env] = copy.deepcopy(self.manager.get_config(cid))
        return state

    def close(self):
        state = copy.deepcopy(self.initial)
        errors = []
        for env, cid in self.clients.items():
            try:
                state[env] = copy.deepcopy(self.manager.close_client(cid))
            except Exception as exc:
                errors.append(f'{env}: {type(exc).__name__}: {exc}')
                self.manager._clients.pop(cid, None)
        self.clients.clear()
        return state, errors
