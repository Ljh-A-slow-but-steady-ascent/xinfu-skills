"""Serve the local BGE-M3 dense encoder on a loopback OpenAI-compatible endpoint."""
import argparse
import base64
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock

MODEL = "BAAI/bge-m3"
DIMENSIONS = 1024
MAX_LENGTH = 2048
BATCH_SIZE = 12


def serve(model_dir, port):
    import torch
    from torch.nn import functional as F
    from transformers import AutoModel, AutoTokenizer

    device = torch.device("cuda:0")
    tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True, trust_remote_code=False)
    model = AutoModel.from_pretrained(
        model_dir, local_files_only=True, trust_remote_code=False,
        dtype=torch.float16, add_pooling_layer=False, attn_implementation="sdpa",
    ).to(device).eval()
    parameters = model.num_parameters()
    weight_bytes = (model_dir / "pytorch_model.bin").stat().st_size
    torch.cuda.synchronize(device)
    torch.cuda.reset_peak_memory_stats(device)
    lock = Lock()

    @torch.inference_mode()
    def embed(texts):
        result, tokens = [], 0
        for start in range(0, len(texts), BATCH_SIZE):
            batch = tokenizer(texts[start:start + BATCH_SIZE], padding=True, truncation=True,
                              max_length=MAX_LENGTH, return_tensors="pt")
            tokens += int(batch["attention_mask"].sum())
            hidden = model(**batch.to(device)).last_hidden_state[:, 0].float()
            result.extend(F.normalize(hidden, p=2, dim=1).cpu().numpy())
        return result, tokens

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
            self.reply(200, {
                "status": "ok", "model": MODEL, "device": str(device), "dtype": "float16",
                "parameters": parameters, "weight_bytes": weight_bytes, "dimensions": DIMENSIONS,
                "max_length": MAX_LENGTH, "batch_size": BATCH_SIZE,
                "allocated_bytes": torch.cuda.memory_allocated(device),
                "reserved_bytes": torch.cuda.memory_reserved(device),
                "peak_allocated_bytes": torch.cuda.max_memory_allocated(device),
                "peak_reserved_bytes": torch.cuda.max_memory_reserved(device),
            })

        def do_POST(self):
            if self.path != "/v1/embeddings":
                return self.reply(404, {"error": "Unknown route"})
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 2_000_000:
                    raise ValueError
                body = json.loads(self.rfile.read(size))
                texts = body["input"]
                if isinstance(texts, str):
                    texts = [texts]
                encoding = body.get("encoding_format", "float")
                dimensions = body.get("dimensions", DIMENSIONS)
                if (body["model"] != MODEL or encoding not in {"float", "base64"} or dimensions != DIMENSIONS
                        or not isinstance(texts, list) or not 0 < len(texts) <= BATCH_SIZE
                        or any(not isinstance(text, str) or not text.strip() for text in texts)):
                    raise ValueError
            except (ValueError, TypeError, KeyError):
                return self.reply(400, {"error": "Invalid embedding request"})
            if not lock.acquire(timeout=10):
                return self.reply(503, {"error": "Embedding service is busy"})
            try:
                vectors, tokens = embed(texts)
            except RuntimeError:
                return self.reply(503, {"error": "Embedding inference failed"})
            finally:
                lock.release()
            self.reply(200, {
                "object": "list", "model": MODEL,
                "data": [{"object": "embedding", "index": i,
                          "embedding": base64.b64encode(vector.astype("<f4", copy=False).tobytes()).decode("ascii")
                          if encoding == "base64" else vector.tolist()} for i, vector in enumerate(vectors)],
                "usage": {"prompt_tokens": tokens, "total_tokens": tokens},
            })

    with ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        print(f"{MODEL} ready on 127.0.0.1:{port} ({device}, FP16)", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model_dir", type=Path)
    parser.add_argument("--port", type=int, default=8101)
    args = parser.parse_args()
    serve(args.model_dir, args.port)
