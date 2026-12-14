import os
import json
from collections import defaultdict

def main():
    log_file = os.path.join(os.path.dirname(__file__), "logs/usage.jsonl")
    if not os.path.exists(log_file):
        print(f"No usage records found at {log_file}")
        return

    total_requests = 0
    stats = defaultdict(lambda: {
        "requests": 0,
        "success": 0,
        "errors": 0,
        "status_codes": defaultdict(int),
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "total_latency": 0.0,
        "latency_count": 0,
        "last_called": "",
        "last_error_ts": "",
        "last_error_msg": ""
    })

    try:
        with open(log_file, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue

                total_requests += 1
                model = data.get("model_requested", "unknown")
                status = str(data.get("status", "ok"))
                
                s = stats[model]
                s["requests"] += 1
                
                latency = data.get("latency_seconds", 0.0)
                if isinstance(latency, (int, float)) and latency > 0:
                    s["total_latency"] += latency
                    s["latency_count"] += 1

                if status == "ok":
                    s["success"] += 1
                else:
                    s["errors"] += 1
                    s["status_codes"][status] += 1
                    err_msg = data.get("error_msg", "")
                    ts = data.get("timestamp", "")
                    if err_msg and ts >= s["last_error_ts"]:
                        s["last_error_ts"] = ts
                        s["last_error_msg"] = err_msg

                s["prompt_tokens"] += data.get("prompt_tokens", 0)
                s["completion_tokens"] += data.get("completion_tokens", 0)
                s["total_tokens"] += data.get("total_tokens", 0)
                
                ts = data.get("timestamp", "")
                if ts > s["last_called"]:
                    s["last_called"] = ts

    except Exception as e:
        print(f"Error reading log file: {e}")
        return

    if total_requests == 0:
        print("Log file is empty.")
        return

    print("=" * 135)
    print(f"{'LITELLM PROXY USAGE SUMMARY':^135}")
    print("=" * 135)
    print(f"{'Requested Model':<25} | {'Requests':<10} | {'Success / Err':<14} | {'Avg Lat':<10} | {'Tokens (In/Out/Tot)':<22} | {'Last Error / Reason':<35}")
    print("-" * 135)

    for model, s in stats.items():
        success_rate = f"{s['success']}/{s['requests']}"
        if s['errors'] > 0:
            err_details = ",".join([f"{k}:{v}" for k, v in s['status_codes'].items()])
            success_rate += f" (Err: {err_details})"
        
        avg_lat = (s["total_latency"] / s["latency_count"]) if s["latency_count"] > 0 else 0.0
        lat_str = f"{avg_lat:.3f}s" if avg_lat > 0 else "-"

        tokens_str = f"{s['prompt_tokens']}/{s['completion_tokens']}/{s['total_tokens']}"
        
        last_err = s["last_error_msg"] if s["last_error_msg"] else "-"
        if len(last_err) > 33:
            last_err = last_err[:30] + "..."

        print(f"{model:<25} | {s['requests']:<10} | {success_rate:<14} | {lat_str:<10} | {tokens_str:<22} | {last_err:<35}")

    print("=" * 135)
    print(f"Total global requests: {total_requests}")
    print("=" * 135)

if __name__ == "__main__":
    main()
