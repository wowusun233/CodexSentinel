"""Opt-in OpenAI-compatible API calls and local tokenizer identification.

Reference data and likelihood model adapted from Ikaleio/dubias
8256f190c9cccb72e16ad0d2827e057644f657df (see LICENSE-Dubias.txt),
data/tokenizer_bank.json and shared/tokenizer-posterior.ts.
We choose probes one at a time using weighted count separation, and
abstain when the control measurements or reported model IDs disagree.
"""
import hashlib
import http.client
import ipaddress
import json
import math
import re
import socket
import ssl
import threading
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit


MAX_CALLS = 22  # Two controls plus at most twenty probes. No retries.
_LIMIT = 2 * 1024 * 1024
_ROUTES = {"responses": "/responses", "chat_completions": "/chat/completions"}
_BANK_SHA256 = "6dbf15a693deabfc36c4dfab9da64e9cdeee518f54eecf9cc69567ff5af26723"


class ProbeError(RuntimeError):
    """Safe for display. Never include URL, headers or response body."""


def _check(cancel):
    if cancel.is_set():
        raise ProbeError("已取消")


def _endpoint(url, protocol):
    if protocol not in _ROUTES:
        raise ProbeError("请选择 Responses 或 Chat Completions 协议。")
    try:
        value = url.strip()
        parts = urlsplit(value)
        host, port = parts.hostname, parts.port
        if (not host or port == 0 or parts.username is not None or "%" in host
                or re.search(r"[\x00-\x20\x7f\\?#]", value)
                or not parts.path.isascii() or parts.path.startswith("//")):
            raise ValueError
        if parts.scheme == "http":
            if host == "localhost":
                host = "127.0.0.1"
            if not ipaddress.ip_address(host).is_loopback:
                raise ValueError
        elif parts.scheme != "https":
            raise ValueError
    except (ValueError, UnicodeError):
        raise ProbeError("请使用 HTTPS 地址或本机回环地址，勿在网址中填写账号、密钥或查询参数。") from None
    path = parts.path.rstrip("/") or "/v1"
    if path.endswith(tuple(_ROUTES.values())):
        if not path.endswith(_ROUTES[protocol]):
            raise ProbeError("接口路径与所选协议不符。")
    else:
        path += _ROUTES[protocol]
    return parts.scheme, host, port, path


def _body(model, effort, protocol, prompt):
    if not model.strip():
        raise ProbeError("请填写要检测的模型名称。")
    body = {"model": model.strip(), "stream": False}
    if protocol == "responses":
        body.update(input=prompt, store=False)
        if effort:
            body["reasoning"] = {"effort": effort}
    else:
        body["messages"] = [{"role": "user", "content": prompt}]
        if effort:
            body["reasoning_effort"] = effort
    return body


def _read(response):
    status = response.status
    if 300 <= status < 400:
        raise ProbeError("已阻止接口重定向，请直接填写目标地址。")
    if not 200 <= status < 300:
        hint = {400: "请检查请求参数和推理强度", 401: "请检查密钥", 403: "权限不足",
                404: "请核对路径和模型名称", 429: "接口限流或额度不足"}
        raise ProbeError(f"HTTP {status}，{hint.get(status, '接口请求失败')}。")
    raw = response.read(_LIMIT + 1)
    if len(raw) > _LIMIT:
        raise ProbeError("接口返回的数据过大。")
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError
    except (ValueError, RecursionError):
        raise ProbeError("响应格式无效，请确认接口支持非流式 JSON。") from None
    if data.get("error") or data.get("status") in ("failed", "cancelled"):
        raise ProbeError("接口报告生成失败，请核对模型和参数。")
    return data


def _post(endpoint, key, body, cancel, timeout):
    """One direct request. http.client does not follow redirects or use ambient proxies."""
    _check(cancel)
    scheme, host, port, path = endpoint
    key = key.strip()
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        if not re.fullmatch(r"[!-~]+", key):
            raise ProbeError("密钥格式有误。")
        headers["Authorization"] = "Bearer " + key
    payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
    cls = http.client.HTTPSConnection if scheme == "https" else http.client.HTTPConnection
    finished, abandoned = threading.Event(), threading.Event()
    deadline = time.monotonic() + timeout
    active = None
    result = None
    message = "连接接口失败，请检查地址和网络。"

    def send():
        nonlocal result, message, active
        conn = None
        try:
            conn = cls(host, port, timeout=timeout)
            conn.connect()
            active = conn.sock
            if cancel.is_set() or abandoned.is_set() or time.monotonic() >= deadline:
                return
            conn.request("POST", path, body=payload, headers=headers)
            with conn.getresponse() as response:
                result = _read(response)
        except ProbeError as error:
            message = str(error)
        except TimeoutError:
            message = "接口响应超时。"
        except ssl.SSLError:
            message = "TLS 连接失败，请检查接口证书。"
        except (OSError, http.client.HTTPException, ValueError, OverflowError):
            pass  # Exception text can contain sensitive request and response data.
        finally:
            if conn is not None:
                conn.close()
            finished.set()

    # Keep cancellation responsive even during DNS resolution or an SSL handshake.
    threading.Thread(target=send, daemon=True).start()
    while not finished.wait(0.1):
        if cancel.is_set() or time.monotonic() >= deadline:
            abandoned.set()
            if active is not None:
                try:
                    active.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            _check(cancel)
            raise ProbeError("接口响应超时。")
    _check(cancel)
    if result is None:
        raise ProbeError(message)
    return result


def _text(data, protocol):
    if protocol == "responses":
        if data.get("status", "completed") != "completed":
            raise ProbeError("回答未完整生成，请核对推理强度和输出限制。")
        text = data.get("output_text")
        if not isinstance(text, str):
            text = "".join(part["text"] for msg in data.get("output", [])
                           if msg.get("type") == "message" and msg.get("role", "assistant") == "assistant"
                           for part in msg.get("content", []) if part.get("type") == "output_text")
    else:
        choice = data["choices"][0]
        if choice.get("finish_reason") in ("length", "content_filter", "tool_calls", "function_call"):
            raise ProbeError("接口没有返回完整的文本回答。")
        text = choice["message"]["content"]
        if isinstance(text, list):
            text = "".join(part["text"] for part in text if part.get("type") == "text")
    if not isinstance(text, str) or not text.strip():
        raise ProbeError("接口未返回可用的文本。")
    return text


def ask(url, key, model, effort, protocol, prompt, cancel, on_model=None):
    """Ask one challenge without tools. Only return assistant text."""
    _check(cancel)
    endpoint = _endpoint(url, protocol)
    data = _post(endpoint, key, _body(model, effort, protocol, prompt), cancel, 180)
    claimed = data.get("model")
    if (on_model and isinstance(claimed, str)
            and re.fullmatch(r"[\w@+./:-]{1,160}", claimed)
            and (not key.strip() or key.strip() not in claimed)):
        on_model(claimed)
    try:
        text = _text(data, protocol)
    except (TypeError, KeyError, IndexError, AttributeError):
        raise ProbeError("接口返回的文本格式与所选协议不符。") from None
    if len(key.strip()) >= 6 and key.strip() in text:
        raise ProbeError("接口返回了敏感信息，已丢弃该回答。")
    return text


def _bank():
    try:
        raw = Path(__file__).with_name("tokenizer_bank.json").read_bytes()
        raw = raw.replace(b"\r\n", b"\n")
        if hashlib.sha256(raw).hexdigest() != _BANK_SHA256:
            raise ValueError
        return json.loads(raw)
    except (OSError, ValueError):
        raise ProbeError("分词器参考库缺失或版本不符，请检查安装文件。") from None


def _expected(bank, model):
    name = model.strip().rsplit("/", 1)[-1].split(":", 1)[0]
    for rule in bank["api_models"]:
        if re.search(rule["pattern"], name, re.I):
            return ({rule["class"]} if rule["class"] else set()), True
    return {t["id"] for t in bank["classes"]
            if any(re.search(alias, name, re.I) for alias in t["aliases"])}, False


def _geometric(distance, p):
    return (1 - p) / (1 + p) * p ** distance


@lru_cache(maxsize=4096)
def _residual(distance, rate):
    return (1 - rate) * _geometric(distance, .02) + rate * _geometric(distance, .85) + 1e-6


class _Scores:
    """Incremental form of Dubias's known, unlisted relative and unknown hypotheses."""
    _RATES = ((.02, .4), (.06, .4), (.15, .2), (.2, .3), (.4, .4), (.7, .3))
    _OFFSETS = range(-3, 4)

    def __init__(self, bank):
        self.classes = bank["classes"]
        self.n = len(self.classes)
        self.remaining = set(range(len(bank["probes"])))
        self.weights = [[[weight for _, weight in self._RATES] for _ in self._OFFSETS]
                        for _ in self.classes]
        self.alien = [1.] * len(self._OFFSETS)
        self.known = [1 / self.n] * self.n
        self.related = [0.] * self.n
        self.unknown = 0.

    def update(self, j, delta):
        # Subtract the first baseline, integrate over ±3 tokens of overhead drift.
        # Every term includes a 1e-6 floor, so 22 factors fit in double precision.
        if j is not None:
            self.remaining.remove(j)
            median = sorted(c["counts"][j] for c in self.classes)[self.n // 2]
            spread = math.exp(-1 / max(1.5, .15 * median))
        for k, off in enumerate(self._OFFSETS):
            density = 0.
            for i, c in enumerate(self.classes):
                if j is None:
                    residuals = [_residual(abs(delta - off), .02)] * 6
                    density += residuals[0]
                else:
                    allowed = c.get("alternatives", {}).get(str(j), [c["counts"][j]])
                    dist = min(abs(delta - off - v) for v in allowed)
                    residuals = [_residual(dist, rate) for rate, _ in self._RATES]
                    density += _geometric(dist, spread) + 1e-6
                weights = self.weights[i][k]
                for h, factor in enumerate(residuals):
                    weights[h] *= factor
            self.alien[k] *= density / self.n
        known = [.8 / self.n * sum(sum(row[:3]) for row in group) for group in self.weights]
        related = [.1 / self.n * sum(sum(row[3:]) for row in group) for group in self.weights]
        total = sum(known) + sum(related) + .1 * sum(self.alien)
        self.known = [p / total for p in known]
        self.related = [p / total for p in related]
        self.unknown = 1 - sum(self.known)

    def next_index(self):
        # Among unasked strings, prefer those separating plausible classes.
        # Keep a small uniform prior for testing the leader against unseen classes.
        def separation(j):
            bins = Counter()
            for c, p, q in zip(self.classes, self.known, self.related):
                bins[c["counts"][j]] += math.sqrt(p + q) + .01
            return -sum(mass ** 2 for mass in bins.values()), -j

        return max(self.remaining, key=separation)

    def verdict(self, bank, model):
        best = max(range(self.n), key=self.known.__getitem__)
        if self.known[best] < .9:
            return "未确定", None, "参考库中没有足够明确的分词器匹配。"
        name = self.classes[best]["id"]
        expected, exact_only = _expected(bank, model)
        if not expected:
            return name, None, "所选型号缺少已知的分词器映射，无法核对。"
        compatible = sum(p + (0 if exact_only else q)
                         for c, p, q in zip(self.classes, self.known, self.related)
                         if c["id"] in expected)
        if compatible >= .9:
            return name, True, "与预期分词器一致，多个模型可共用同一分词器。"
        if compatible <= .1:
            return name, False, f"与预期的 {' / '.join(sorted(expected))} 不符，建议复测。"
        return name, None, "分词器兼容性暂不确定。"


def probe(url, key, model, effort, protocol, cancel, progress):
    """Probe only explicitly configured APIs. Return no model text or credentials."""
    _check(cancel)
    endpoint = _endpoint(url, protocol)
    bank = _bank()
    scores = _Scores(bank)
    wrapper = bank["wrapper"]
    models = set()
    count = 0

    def sample(j):
        nonlocal count
        _check(cancel)
        text = "" if j is None else bank["probes"][j]["text"]
        prompt = wrapper["prefix"] + text + wrapper["suffix"]
        body = _body(model, effort, protocol, prompt)
        count += 1
        progress(f"分词器检测 · 第 {count} 次请求（至多 {MAX_CALLS} 次）")
        data = _post(endpoint, key, body, cancel, 90)
        _check(cancel)
        if isinstance(data.get("model"), str) and data["model"]:
            models.add(data["model"])
        usage = data.get("usage")
        field = "input_tokens" if protocol == "responses" else "prompt_tokens"
        tokens = usage.get(field) if isinstance(usage, dict) else None
        if type(tokens) is not int or not (0 < tokens <= 2**53 - 1):
            raise ProbeError("接口未提供有效的输入 token 数，无法检测分词器。")
        return tokens

    def result(name, match, note):
        return {"tokenizer": name, "match": match, "note": note, "count": count}

    try:
        baseline = sample(None)
        scores.update(None, 0)
        for n in range(1, MAX_CALLS - 1):
            j = scores.next_index()
            scores.update(j, sample(j) - baseline)
            if len(models) > 1:
                return result("未确定", None, "检测中接口报告的型号发生变化，已停止。")
            if n >= 4 and max(max(scores.known), scores.unknown) >= .99:
                break
        if sample(None) != baseline or len(models) > 1:
            return result("未确定", None, "两次基准测试的用量或型号不一致，请稍后复测。")
        return result(*scores.verdict(bank, model))
    except ProbeError as error:
        _check(cancel)
        return result("未确定", None, str(error))
