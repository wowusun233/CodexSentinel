"""Read-only, incremental Codex session metrics. No transcript data leaves this module."""
from datetime import datetime, timezone
import json
import ntpath
import os
from pathlib import Path
import re
import time
import tomllib


def _home():
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


def _label(value):
    # Only allow ordinary model identifiers / effort names through to the UI.
    if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9:._/+@-]{1,100}", value):
        return value
    return ""


def defaults():
    try:
        with (_home() / "config.toml").open("rb") as stream:
            cfg = tomllib.load(stream)
        profiles = cfg.get("profiles")
        if isinstance(profiles, dict) and isinstance(cfg.get("profile"), str):
            profile = profiles.get(cfg["profile"])
            if isinstance(profile, dict):
                cfg.update(profile)
    except (OSError, ValueError, RecursionError):
        cfg = {}
    return {"model": _label(cfg.get("model")), "effort": _label(cfg.get("model_reasoning_effort"))}


_USAGE = {"input_tokens": "input_tokens", "output_tokens": "output_tokens",
          "reasoning_tokens": "reasoning_output_tokens", "cache_tokens": "cached_input_tokens"}
_TOOL_ITEMS = {"commandexecution", "mcptoolcall", "dynamictoolcall", "filechange",
               "websearch", "collabagenttoolcall", "imagegeneration", "imageview"}
_TOOL_COUNTS = ("tools", "tools_checked", "tool_errors", "repeated_errors")
_TAIL = 2 * 1024 * 1024
_MAX_LINE = 1024 * 1024


def _blank():
    return dict(model="", effort="", duration=None, ttft=None, last_at=None,
                session_id="", project="", label="", context_used=None, context_limit=None,
                context_source="等待最近一次请求的用量记录",
                active=False, state="未发现主会话", scope="本机主会话",
                compactions=0, turns=0, failures=0, retries=0,
                **dict.fromkeys(_TOOL_COUNTS, 0), **dict.fromkeys(_USAGE))


def _num(v):
    return type(v) in (int, float) and 0 <= v < 10 ** 17


def _seconds(value):
    if _num(value):
        timestamp = value / 1000 if value > 10 ** 12 else value
        return timestamp if timestamp < 32503680000 else None
    if isinstance(value, str):
        try:
            dt = datetime.fromisoformat(value)
            timestamp = dt.replace(tzinfo=timezone.utc).timestamp() if dt.tzinfo is None else dt.timestamp()
            return timestamp if 0 <= timestamp < 32503680000 else None
        except (OSError, ValueError, OverflowError):
            pass
    return None


def _dict(x):
    return x if isinstance(x, dict) else {}


def _row(line):
    try:
        value = _dict(json.loads(line))
    except (ValueError, RecursionError):
        return None, {}, None
    if not isinstance(value.get("type"), str):
        return None, {}, None
    return value.get("type"), _dict(value.get("payload")), value.get("timestamp")


def _id(value):
    return value if isinstance(value, str) and re.fullmatch(r"[\w.-]{1,200}", value) else ""


def _project(value):
    if isinstance(value, str) and ntpath.isabs(value):
        return ntpath.basename(value.rstrip(r"\/"))[:100]
    return ""


def _title(value):
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:120]


def _owner(path):
    # A fork can contain multiple session_meta records. Only the first identifies the owner.
    with open(path, "rb") as stream:
        for _ in range(6):
            line = stream.readline(_MAX_LINE)
            if not line or not line.endswith(b"\n"):
                return None
            kind, p, _ = _row(line)
            if kind == "session_meta":
                if p.get("parent_thread_id"):
                    return False
                for source in (p.get("source"), p.get("thread_source")):
                    if source == "subagent" or "subagent" in _dict(source):
                        return False
                return (_id(p.get("id")) or _id(p.get("session_id")) or Path(path).stem,
                        _project(p.get("cwd")), _label(p.get("model")),
                        _title(p.get("thread_name") or p.get("title")))
            if kind in ("turn_context", "event_msg", "token_usage_record", "response_item"):
                return Path(path).stem, "", "", ""
    return None


def _tool_result(item):
    """True on explicit failure, False on explicit success, None on unknown."""
    raw = item.get("output")
    if isinstance(raw, str):
        match = re.match(r"^Exit code:\s*(-?\d{1,9})\b", raw)
        if match:
            return int(match[1]) != 0
        if raw.startswith("{") and len(raw) < 32768:
            try:
                raw = json.loads(raw)
            except (ValueError, RecursionError):
                pass
    out = _dict(raw)
    result = _dict(item.get("result"))
    code = item.get("exit_code", out.get("exit_code", _dict(out.get("metadata")).get("exit_code")))
    if type(code) is int:
        return code != 0
    status = str(item.get("status", "")).lower()
    if status in ("failed", "error", "errored") or result.get("Err") is not None:
        return True
    for obj in (item, out, result):
        if obj.get("isError") is True or obj.get("is_error") is True or obj.get("success") is False:
            return True
    if status in ("success", "completed", "succeeded") or out.get("success") is True:
        return False
    if out.get("isError") is False or result.get("isError") is False:
        return False
    return None


class Monitor:
    """One owner polls this object periodically. Each read is bounded and never waits for future data."""

    def __init__(self, sessions=None):
        self.root = Path(sessions) if sessions is not None else _home() / "sessions"
        self._owners = {}
        self._summaries = {}
        self._titles = {}
        self._index_stamp = None
        self._selected = ""
        self._scan = None
        self._reset(None)

    def select(self, session_id=""):
        """Lock to a main session ID. Never interpret input as a filesystem path."""
        chosen = (_id(session_id) or "?") if session_id else ""
        if chosen != self._selected:
            self._selected = chosen
            if self._scan is not None:
                self._scan.close()
                self._scan = None
            self._reset(None)

    def _reset(self, path):
        self.path = path
        self.data = _blank()
        self._offset = self._size = self._stamp = 0
        self._partial = self._skipping = self._running = False
        self._start = self._last_failure = None
        self._tool_mode = False
        self._fallback = dict.fromkeys(_TOOL_COUNTS, 0)
        self._pending = {}
        self._compaction_marker = None
        self._stale_usage = None
        self._turn_limit = False
        if path in self._owners and self._owners[path][2]:
            sid, project, model, label = self._owners[path][2]
            self.data.update(session_id=sid, project=project, model=model, label=label)

    def _records(self):
        # mtime, not creation day, determines which session resumed most recently.
        # Yield regularly so even very large archives cannot monopolise a UI timer.
        queue = [(self.root, 0)]
        records = []
        while queue:
            folder, level = queue.pop()
            try:
                with os.scandir(folder) as entries:
                    for i, entry in enumerate(entries):
                        if i % 128 == 127:
                            yield
                        try:
                            if level < 3 and entry.name.isdecimal() and entry.is_dir(follow_symlinks=False):
                                queue.append((entry.path, level + 1))
                            elif entry.name.endswith(".jsonl") and entry.is_file(follow_symlinks=False):
                                st = entry.stat(follow_symlinks=False)
                                if st.st_size:
                                    records.append((st.st_mtime_ns, entry.path, st.st_size))
                        except OSError:
                            continue
            except OSError:
                continue
        records.sort(reverse=True)
        if len(self._owners) > 4096:
            self._owners = {k: self._owners[k] for _, k, _ in records[:1024] if k in self._owners}
        yield from records

    def _owner(self, stamp, path, size):
        cached = self._owners.get(path)
        if not cached or size < cached[0] or (size == cached[0] and stamp != cached[1]):
            try:
                main = _owner(path)
            except OSError:
                main = None
        else:
            main = cached[2]
        if main is not None:
            self._owners[path] = size, stamp, main
        return main

    def _discover(self):
        for record in self._records():
            if record is None:
                yield
                continue
            stamp, path, size = record
            if self._selected and re.search(r"-[0-9a-fA-F-]{36}\.jsonl$", path) and not (
                    path.endswith(self._selected + ".jsonl")):
                continue
            main = self._owner(stamp, path, size)
            if main and (not self._selected or main[0] == self._selected):
                return path
            yield
        return None

    def _index(self):
        path = self.root.parent / "session_index.jsonl"
        try:
            st = path.stat()
            key = st.st_mtime_ns, st.st_size
            if self._index_stamp == key:
                return
            titles = {}
            with open(path, "rb") as f:
                f.seek(max(0, st.st_size - _MAX_LINE))
                for line in f:
                    try:
                        item = _dict(json.loads(line))
                    except (ValueError, RecursionError):
                        continue
                    sid = _id(item.get("id") or item.get("thread_id"))
                    if sid:
                        titles[sid] = _title(item.get("thread_name"))
            self._titles = titles
            self._index_stamp = key
        except OSError:
            self._titles.clear()
            self._index_stamp = None

    def sessions(self, limit=60):
        """List main-session metadata, newest first. Cache lightweight per-log summaries."""
        result = []
        if limit <= 0:
            return result
        self._index()
        if len(self._summaries) > 512:
            self._summaries.clear()
        seen = set()
        for record in self._records():
            if record is None:
                continue
            stamp, path, size = record
            main = self._owner(stamp, path, size)
            if not main or main[0] in seen:
                continue
            sid, project, model, label = main
            cached = self._summaries.get(path)
            if not cached or cached[:2] != (stamp, size):
                probe = Monitor(self.root)
                probe.data["model"] = model
                try:
                    with open(path, "rb") as f:
                        if size > 131072:
                            f.seek(size - 131072)
                            f.readline(131072)
                        for line in f.read(131072).splitlines(keepends=True):
                            if line.endswith(b"\n") and any(x in line[:220] for x in (
                                b'"turn_context"', b'"token_usage_record"', b'"token_count"',
                                b'"compacted"', b'"context_compacted"', b'"task_started"', b'"turn_started"')):
                                probe._ingest(line)
                except OSError:
                    continue
                info = probe.data
                self._summaries[path] = stamp, size, {
                    "id": sid, "project": project or info["project"], "model": info["model"],
                    "last_at": stamp / 1e9, "context_used": info["context_used"],
                    "context_limit": info["context_limit"]}
            item = dict(self._summaries[path][2], label=self._titles.get(sid) or label)
            result.append(item)
            seen.add(sid)
            if len(result) >= limit:
                break
        return result

    def _context(self, usage, limit=None, *, current=False):
        """Estimate the last request's footprint. Never substitute cumulative thread usage."""
        d = self.data
        if type(limit) is int and 0 < limit < 10**12:
            if d["context_limit"] and d["context_limit"] != limit:
                d["context_used"] = None
                d["context_source"] = "窗口已调整，等待新用量"
            d["context_limit"] = limit
        usage = _dict(usage)
        n = usage.get("total_tokens")
        if n is None:
            a, b = usage.get("input_tokens"), usage.get("output_tokens")
            if type(a) is int and type(b) is int and min(a,b) >= 0:
                n = a + b
        if type(n) is not int or not 0 < n < 10**12:
            return
        if not current and n == self._stale_usage:
            return
        self._stale_usage = None
        d["context_used"] = n
        d["context_source"] = ("按最近一次请求用量估算 · usage" if current
                               else "按最近一次上下文用量估算 · last_token_usage")


    def _usage(self, usage):
        for key, field in _USAGE.items():
            n = _dict(usage).get(field)
            if type(n) is int and _num(n):
                self.data[key] = n

    def _tool(self, outcome, signature, fallback=False):
        def inc(key):
            self.data[key] += 1
            if fallback:
                self._fallback[key] += 1
        inc("tools")
        if outcome is None:
            return
        inc("tools_checked")
        if outcome:
            inc("tool_errors")
            if signature is not None and signature == self._last_failure:
                inc("repeated_errors")
            self._last_failure = signature
        else:
            self._last_failure = None

    def _ingest(self, line):
        kind, p, timestamp = _row(line)
        if kind is None:
            self._partial = True
            return
        t = _seconds(timestamp)
        d = self.data
        if t is not None:
            d["last_at"] = t
        event = p.get("type")
        if kind == "turn_context":
            model = _label(p.get("model"))
            if model and d["model"] and model != d["model"]:
                if not self._turn_limit:
                    d["context_limit"] = None
                d["context_used"] = None
                d["context_source"] = "模型已变更，等待新用量"
            self._turn_limit = False
            d["model"] = model or d["model"]
            d["project"] = d["project"] or _project(p.get("cwd"))
            self._context({}, p.get("model_context_window"))
            d["effort"] = _label(p.get("effort")) or _label(p.get("reasoning_effort"))
        elif kind == "token_usage_record":
            d["model"] = _label(p.get("model")) or d["model"]
            self._usage(p.get("thread_token_usage"))
            self._context(p.get("usage"), p.get("model_context_window"), current=True)
        elif kind == "compacted" or (kind == "event_msg" and event == "context_compacted"):
            # Some versions emit both the persisted compaction and its UI event.
            mark = self._compaction_marker
            if mark and kind != mark[0] and t is not None and abs(t - mark[1]) < 2:
                self._compaction_marker = None
            else:
                d["compactions"] += 1
                self._compaction_marker = (kind, t) if t is not None else None
                self._stale_usage = d["context_used"]
                d["context_used"] = None
                d["context_source"] = "已压缩，等待新用量"
        elif kind == "event_msg":
            if event == "token_count":
                info = _dict(p.get("info"))
                self._usage(info.get("total_token_usage"))
                self._context(info.get("last_token_usage"), info.get("model_context_window"))
            elif event in ("task_started", "turn_started"):
                self._turn_limit = type(p.get("model_context_window")) is int
                self._context({}, p.get("model_context_window"))
                self._start = _seconds(p.get("started_at")) or t
                self._running = True
                self._pending.clear()
                self._last_failure = None
                self._tool_mode = False
                self._fallback = dict.fromkeys(_TOOL_COUNTS, 0)
            elif event in ("task_complete", "turn_completed"):
                d["turns"] += 1
                self._running = False
                start = _seconds(p.get("started_at")) or self._start
                end = _seconds(p.get("completed_at")) or t
                d["duration"] = p["duration_ms"] / 1000 if _num(p.get("duration_ms")) else (
                    end - start if start is not None and end is not None and end >= start else None)
                d["ttft"] = p["time_to_first_token_ms"] / 1000 if _num(p.get("time_to_first_token_ms")) else None
                self._start = None
            elif event in ("turn_aborted", "task_aborted"):
                self._running = False
            elif event in ("error", "task_failed", "turn_failed"):
                d["failures"] += 1
                self._running = False
            elif event in ("stream_error", "request_retry", "retry", "reconnecting"):
                d["retries"] += 1
            elif event == "item_completed":
                item = _dict(p.get("item"))
                category = str(item.get("type")).replace("_", "").lower()
                if category not in _TOOL_ITEMS:
                    return
                if not self._tool_mode:
                    # A wrapper call can contain multiple commands. Prefer actual executions
                    # if recorded, avoiding double counting the wrapper and its commands.
                    for key, value in self._fallback.items():
                        d[key] -= value
                    self._tool_mode = True
                    self._last_failure = None
                    self._pending.clear()
                args = item.get("command") or item.get("arguments")
                sig = hash((str(item.get("tool") or category), str(args))) if args else None
                self._tool(_tool_result(item), sig)
        elif kind == "response_item" and not self._tool_mode:
            cid = p.get("call_id")
            cid = cid if isinstance(cid, str) else ""
            if event in ("function_call", "custom_tool_call"):
                args = p.get("input") or p.get("arguments")
                if len(self._pending) >= 128:
                    self._pending.clear()
                if args and cid:
                    self._pending[cid] = hash((str(p.get("name")), str(args)))
            elif event in ("function_call_output", "custom_tool_call_output"):
                self._tool(_tool_result(p), self._pending.pop(cid, None), True)

    def _read(self, deadline):
        with open(self.path, "rb") as stream:
            st = os.fstat(stream.fileno())
            size = st.st_size
            if size < self._size or (size == self._size and self._stamp != st.st_mtime_ns):
                self._reset(self.path)
            self._size, self._stamp = size, st.st_mtime_ns
            if size - self._offset > _TAIL:
                self._reset(self.path)
                self._size, self._stamp = size, st.st_mtime_ns
                self._offset = size - _TAIL
                self._partial = self._skipping = True
            stream.seek(self._offset)
            while self._offset < size and time.monotonic() < deadline:
                line = stream.readline(min(size - self._offset, _MAX_LINE))
                if not line:
                    break
                if not line.endswith(b"\n"):
                    if len(line) == _MAX_LINE:
                        self._partial = self._skipping = True
                        self._offset += len(line)
                        continue
                    break  # Partial write; try again on the next tick.
                self._offset += len(line)
                if self._skipping:
                    self._skipping = False
                else:
                    self._ingest(line)

    def poll(self):
        deadline = time.monotonic() + 0.018
        if self._scan is None:
            self._scan = self._discover()
        try:
            while time.monotonic() < deadline:
                next(self._scan)
        except StopIteration as done:
            self._scan = None
            if done.value != self.path:
                self._reset(done.value)
        if not self.path:
            result = _blank()
            if self._selected:
                result.update(session_id=self._selected, state="所选会话不可用", scope="已锁定会话")
            if self._scan is not None:
                result["state"] = "正在定位主会话"
            return result
        try:
            self._read(time.monotonic() + 0.025)
        except OSError:
            return dict(_blank(), state="会话暂不可读", session_id=self._selected)
        result = self.data.copy()
        self._index()
        result["label"] = self._titles.get(result["session_id"]) or result["label"]
        result["last_at"] = result["last_at"] or self._stamp / 1e9
        result["active"] = self._running and -30 <= time.time() - result["last_at"] < 900
        result["state"] = "回合进行中" if result["active"] else ("所选主会话" if self._selected else "最近主会话")
        if self._offset < self._size:
            result["state"] = "会话同步中"
        result["scope"] = "主会话片段 · Token 为累计值" if self._partial else "最近主会话累计"
        if self._selected:
            result["scope"] = result["scope"].replace("最近主会话", "所选主会话")
        return result
