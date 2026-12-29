"""Serve the local BGE v2-M3 classifier through a Cohere-compatible private endpoint."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import BoundedSemaphore, Lock


MODEL = "BAAI/bge-reranker-v2-m3"


def serve(model_dir, port, device_name):
    import torch
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    device = torch.device(device_name)
    dtype = torch.float16 if device.type == "cuda" else torch.float32
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        model_dir, local_files_only=True, use_safetensors=True, dtype=dtype,
    ).to(device).eval()
    lock = Lock()
    capacity = BoundedSemaphore(4)

    @torch.inference_mode()
    def rank(query, documents, top_n):
        rows = []
        for start in range(0, len(documents), 8):
            batch = documents[start:start + 8]
            encoded = tokenizer([query] * len(batch), batch, padding=True,
                                truncation=True, max_length=1024, return_tensors="pt").to(device)
            scores = model(**encoded).logits.flatten().float().sigmoid().tolist()
            rows.extend({"index": start + i, "relevance_score": score} for i, score in enumerate(scores))
        return sorted(rows, key=lambda row: -row["relevance_score"])[:top_n]

    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, body):
            data = json.dumps(body, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != "/health":
                return self.reply(404, {"error": "Unknown route"})
            self.reply(200, {"status": "ok", "model": MODEL, "device": str(device),
                             "parameters": model.num_parameters()})

        def do_POST(self):
            if self.path != "/v2/rerank":
                return self.reply(404, {"error": "Unknown route"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 < length <= 2_000_000:
                    raise ValueError
                body = json.loads(self.rfile.read(length))
                query, documents = body["query"], body["documents"]
                top_n = body.get("top_n")
                if not isinstance(query, str) or not query.strip() or len(query) > 6000:
                    raise ValueError
                if not isinstance(documents, list) or not 0 < len(documents) <= 256:
                    raise ValueError
                if any(not isinstance(doc, str) or not doc.strip() for doc in documents):
                    raise ValueError
                if body.get("model") != MODEL or (top_n is not None and (type(top_n) is not int or top_n <= 0)):
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                return self.reply(400, {"error": "Invalid rerank request"})
            if not capacity.acquire(blocking=False):
                return self.reply(503, {"error": "Reranker is busy"})
            try:
                if not lock.acquire(timeout=3):
                    return self.reply(503, {"error": "Reranker is busy"})
                try:
                    results = rank(query, documents, top_n)
                except (RuntimeError, ValueError):
                    return self.reply(503, {"error": "Reranking failed"})
                finally:
                    lock.release()
            finally:
                capacity.release()
            self.reply(200, {"results": results})

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"{MODEL} ready on 127.0.0.1:{port} ({device})", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument("--device", choices=("cpu", "cuda"), default="cuda")
    args = parser.parse_args()
    serve(args.model_dir, args.port, args.device)
