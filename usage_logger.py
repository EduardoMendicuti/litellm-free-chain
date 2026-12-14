import os
import json
from datetime import datetime
from litellm.integrations.custom_logger import CustomLogger

# Load .env automatically if it exists
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
except ImportError:
    pass

class UsageLogger(CustomLogger):
    def __init__(self):
        super().__init__()
        self.log_dir = os.path.join(os.path.dirname(__file__), "logs")
        os.makedirs(self.log_dir, exist_ok=True)
        self.log_file = os.path.join(self.log_dir, "usage.jsonl")

    def _write_log(self, data):
        try:
            with open(self.log_file, "a", encoding="utf-8") as f:
                f.write(json.dumps(data, ensure_ascii=False) + "\n")
        except Exception as e:
            pass

    def _extract_error(self, kwargs, response_obj):
        error_msg = ""
        try:
            exc = None
            if isinstance(kwargs, dict):
                exc = kwargs.get("exception") or kwargs.get("error")
            if not exc and response_obj is not None:
                if isinstance(response_obj, Exception):
                    exc = response_obj
                elif isinstance(response_obj, dict):
                    exc = response_obj.get("error") or response_obj.get("message")
                elif hasattr(response_obj, "error"):
                    exc = getattr(response_obj, "error", None)
                elif hasattr(response_obj, "message"):
                    exc = getattr(response_obj, "message", None)
            
            if not exc and isinstance(kwargs, dict):
                std_obj = kwargs.get("standard_logging_object")
                if isinstance(std_obj, dict):
                    exc = std_obj.get("error") or std_obj.get("exception")
                elif hasattr(std_obj, "error"):
                    exc = getattr(std_obj, "error", None)

            if exc:
                if isinstance(exc, Exception):
                    error_msg = str(exc)
                elif isinstance(exc, dict):
                    error_msg = str(exc.get("message") or exc.get("error") or json.dumps(exc))
                else:
                    error_msg = str(exc)
            
            import re
            if error_msg:
                error_msg = re.sub(r'(sk-[a-zA-Z0-9_\-]+)', 'sk-***', error_msg)
                error_msg = re.sub(r'(AIza[0-9A-Za-z\-_]{35})', 'AIza***', error_msg)
                error_msg = re.sub(r'(bearer\s+[a-zA-Z0-9_\-\.]+)', 'bearer ***', error_msg, flags=re.IGNORECASE)
                error_msg = re.sub(r'api[_-]?key["\']?\s*[:=]\s*["\']?[a-zA-Z0-9_\-\.]+["\']?', 'api_key=***', error_msg, flags=re.IGNORECASE)
                
                if len(error_msg) > 250:
                    error_msg = error_msg[:247] + "..."
        except Exception:
            error_msg = ""
        return error_msg

    def _extract_rate_limits(self, kwargs, response_obj):
        rate_limits = {}
        try:
            candidate_dicts = []
            if isinstance(kwargs, dict):
                rh = kwargs.get("response_headers")
                if rh:
                    candidate_dicts.append(rh)
                
                lp = kwargs.get("litellm_params")
                if isinstance(lp, dict):
                    meta = lp.get("metadata")
                    if isinstance(meta, dict):
                        h = meta.get("headers")
                        if h:
                            candidate_dicts.append(h)
                
                meta2 = kwargs.get("metadata")
                if isinstance(meta2, dict):
                    h2 = meta2.get("headers")
                    if h2:
                        candidate_dicts.append(h2)

            if response_obj is not None:
                hp = getattr(response_obj, "_hidden_params", None)
                if isinstance(hp, dict):
                    ah = hp.get("additional_headers")
                    if ah:
                        candidate_dicts.append(ah)
                if hasattr(response_obj, "headers") and response_obj.headers:
                    candidate_dicts.append(response_obj.headers)

            for d in candidate_dicts:
                if not d:
                    continue
                items = []
                if hasattr(d, "items"):
                    try:
                        items = list(d.items())
                    except Exception:
                        pass
                elif isinstance(d, (list, tuple)):
                    items = d
                
                for k, v in items:
                    if not k or not isinstance(k, str):
                        continue
                    k_lower = k.lower()
                    if k_lower.startswith("x-ratelimit-") or k_lower.startswith("anthropic-ratelimit-") or "ratelimit" in k_lower:
                        try:
                            json.dumps(v)
                            val = v
                        except (TypeError, ValueError):
                            val = str(v)
                        rate_limits[k_lower] = val
        except Exception:
            pass
        return rate_limits

    def _extract_common(self, kwargs, response_obj, start_time, end_time):
        timestamp = datetime.utcnow().isoformat()
        
        latency = 0.0
        try:
            if start_time is not None and end_time is not None:
                if hasattr(end_time, "total_seconds") and hasattr(start_time, "total_seconds"):
                    latency = round((end_time - start_time).total_seconds(), 3)
                elif hasattr(end_time, "timestamp") and hasattr(start_time, "timestamp"):
                    latency = round((end_time - start_time).total_seconds(), 3)
                elif isinstance(end_time, (int, float)) and isinstance(start_time, (int, float)):
                    latency = round(float(end_time) - float(start_time), 3)
                else:
                    try:
                        diff = end_time - start_time
                        if hasattr(diff, "total_seconds"):
                            latency = round(diff.total_seconds(), 3)
                        else:
                            latency = round(float(end_time) - float(start_time), 3)
                    except Exception:
                        pass
            
            if latency <= 0.0 and isinstance(kwargs, dict):
                std_obj = kwargs.get("standard_logging_object")
                if isinstance(std_obj, dict):
                    rt = std_obj.get("response_time")
                    if rt is not None:
                        latency = round(float(rt), 3)
                elif hasattr(std_obj, "response_time"):
                    rt = getattr(std_obj, "response_time", None)
                    if rt is not None:
                        latency = round(float(rt), 3)
                elif "response_time" in kwargs:
                    latency = round(float(kwargs.get("response_time")), 3)
        except Exception:
            latency = 0.0

        # Requested model
        model_requested = kwargs.get("model", "unknown") if isinstance(kwargs, dict) else "unknown"
        
        # Model group
        metadata = kwargs.get("metadata", {}) if isinstance(kwargs, dict) else {}
        if not isinstance(metadata, dict):
            metadata = {}
        model_group = metadata.get("model_group", "free-chain")

        # Actual provider / model answered in an ultra defensive way
        real_model = "unknown"
        if isinstance(kwargs, dict) and "standard_logging_object" in kwargs:
            std_obj = kwargs.get("standard_logging_object")
            if isinstance(std_obj, dict):
                real_model = std_obj.get("model", real_model)
            elif hasattr(std_obj, "model"):
                real_model = getattr(std_obj, "model", real_model)

        if real_model == "unknown" or not real_model:
            if hasattr(response_obj, "model") and response_obj.model:
                real_model = response_obj.model
            elif isinstance(response_obj, dict):
                real_model = response_obj.get("model", "unknown")

        # Tokens
        usage = {}
        if hasattr(response_obj, "usage") and response_obj.usage:
            usage = response_obj.usage
        elif isinstance(response_obj, dict):
            usage = response_obj.get("usage", {})

        prompt_tokens = 0
        completion_tokens = 0
        total_tokens = 0

        if hasattr(usage, "prompt_tokens"):
            prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
        elif isinstance(usage, dict):
            prompt_tokens = usage.get("prompt_tokens", 0) or 0

        if hasattr(usage, "completion_tokens"):
            completion_tokens = getattr(usage, "completion_tokens", 0) or 0
        elif isinstance(usage, dict):
            completion_tokens = usage.get("completion_tokens", 0) or 0

        if hasattr(usage, "total_tokens"):
            total_tokens = getattr(usage, "total_tokens", 0) or 0
        elif isinstance(usage, dict):
            total_tokens = usage.get("total_tokens", 0) or 0

        return {
            "timestamp": timestamp,
            "model_requested": model_requested,
            "model_group": model_group,
            "real_model": real_model,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": total_tokens,
            "latency_seconds": latency,
            "rate_limits": self._extract_rate_limits(kwargs, response_obj),
            "error_msg": ""
        }

    def log_success_event(self, kwargs, response_obj, start_time, end_time):
        try:
            entry = self._extract_common(kwargs, response_obj, start_time, end_time)
            entry["status"] = "ok"
            self._write_log(entry)
        except Exception:
            pass

    async def async_log_success_event(self, kwargs, response_obj, start_time, end_time):
        try:
            entry = self._extract_common(kwargs, response_obj, start_time, end_time)
            entry["status"] = "ok"
            self._write_log(entry)
        except Exception:
            pass

    def log_failure_event(self, kwargs, response_obj, start_time, end_time):
        try:
            entry = self._extract_common(kwargs, response_obj, start_time, end_time)
            status_code = "error"
            if isinstance(kwargs, dict) and "status_code" in kwargs:
                status_code = str(kwargs.get("status_code"))
            elif isinstance(response_obj, dict) and "status_code" in response_obj:
                status_code = str(response_obj.get("status_code"))
            elif hasattr(response_obj, "status_code"):
                status_code = str(getattr(response_obj, "status_code"))
            elif isinstance(response_obj, Exception):
                status_code = str(getattr(response_obj, "status_code", "error"))
            
            entry["status"] = status_code
            entry["error_msg"] = self._extract_error(kwargs, response_obj)
            self._write_log(entry)
        except Exception:
            pass

    async def async_log_failure_event(self, kwargs, response_obj, start_time, end_time):
        try:
            entry = self._extract_common(kwargs, response_obj, start_time, end_time)
            status_code = "error"
            if isinstance(kwargs, dict) and "status_code" in kwargs:
                status_code = str(kwargs.get("status_code"))
            elif isinstance(response_obj, dict) and "status_code" in response_obj:
                status_code = str(response_obj.get("status_code"))
            elif hasattr(response_obj, "status_code"):
                status_code = str(getattr(response_obj, "status_code"))
            elif isinstance(response_obj, Exception):
                status_code = str(getattr(response_obj, "status_code", "error"))
            
            entry["status"] = status_code
            entry["error_msg"] = self._extract_error(kwargs, response_obj)
            self._write_log(entry)
        except Exception:
            pass

proxy_handler_instance = UsageLogger()
