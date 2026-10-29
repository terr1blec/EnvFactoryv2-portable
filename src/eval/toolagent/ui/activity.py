"""Bounded activity history and keyboard navigation; never pauses model execution."""
import json
import os
import select
import sys
import time
from collections import deque
from contextlib import contextmanager


def line(value, limit=160):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, separators=(',', ':'))
    text = ' '.join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


def tool_name(name):
    return name.split('_', 1)[-1] if name else '格式反馈'


def result_summary(raw):
    try:
        value = json.loads(raw)
    except (ValueError, TypeError):
        return line(raw, 110)
    if isinstance(value, dict):
        if value.get('error'):
            return '错误：' + line(value.get('message') or value['error'], 100)
        facts = [f'{k}={line(value[k], 48)}' for k in
                 ('id', 'report_id', 'task_id', 'message_id', 'cve_id', 'status', 'state', 'decision', 'success')
                 if value.get(k) is not None]
        if not facts:
            facts = [f'{k}: {len(v)} 项' for k, v in value.items() if isinstance(v, (dict, list))]
        return line(' · '.join(facts[:3]) or value, 120)
    return line(value, 120)


class Activity:
    def __init__(self):
        self.events = deque(maxlen=200)
        self.groups = {}
        self.group_index = 0
        self.paused = False
        self.frozen = []
        self.index = 0
        self.fd = None
        self.buffer = ''

    def add(self, label, summary, detail='', style='white'):
        event = {'time': time.strftime('%H:%M:%S'), 'label': label,
                 'summary': summary, 'detail': detail[:5000], 'style': style}
        self.events.append(event)
        self.groups.setdefault(label, deque(maxlen=200)).append(event)

    @property
    def selected_label(self):
        return list(self.groups)[self.group_index] if self.groups else '等待采样'

    def selected_events(self):
        return list(self.groups.get(self.selected_label, []))

    def key(self, key):
        if key in ('\t', 'l', '\x1b[C', 'h', '\x1b[D') and self.groups:
            delta = -1 if key in ('h', '\x1b[D') else 1
            self.group_index = (self.group_index + delta) % len(self.groups)
            if self.paused:
                self.frozen = self.selected_events()
                self.index = 0
        elif key in ('p', ' '):
            self.paused = not self.paused
            if self.paused:
                self.frozen = self.selected_events()
                self.index = max(0, len(self.frozen) - 1)
        elif key in ('k', '\x1b[A', 'j', '\x1b[B'):
            if not self.paused:
                self.key('p')
            self.index = max(0, min(len(self.frozen) - 1,
                                   self.index + (-1 if key in ('k', '\x1b[A') else 1)))
        elif key == 'g' and self.paused:
            self.index = 0
        elif key == 'G' and self.paused:
            self.index = max(0, len(self.frozen) - 1)

    def poll(self):
        if self.fd is None or not select.select([self.fd], [], [], 0)[0]:
            return
        self.buffer += os.read(self.fd, 64).decode('utf-8', errors='ignore')
        while self.buffer:
            if self.buffer.startswith('\x1b'):
                if len(self.buffer) < 3:
                    break
                key, self.buffer = self.buffer[:3], self.buffer[3:]
            else:
                key, self.buffer = self.buffer[0], self.buffer[1:]
            self.key(key)

    @contextmanager
    def keyboard(self, enabled):
        if not enabled or not sys.stdin.isatty():
            yield
            return
        import termios
        import tty
        fd = sys.stdin.fileno()
        original = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            self.fd = fd
            yield
        finally:
            self.fd = None
            termios.tcsetattr(fd, termios.TCSADRAIN, original)
            self.paused = False
