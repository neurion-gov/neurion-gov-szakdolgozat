"""Audited qwen3.5 Go-rendered think:false probe. No generation is permitted."""

import argparse
import hashlib
import json
import shlex
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("A local runtime operation may not redirect")


def file_hash(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def run(request_path: Path, observations_path: Path, output: Path, *, prompt_version: str):
    from app.ai.evidence_ollama_request import OllamaEvidencePreflight, prepare_ollama_evidence_request
    from app.ai.ollama_context import RuntimeIdentity, checked_text_request, render_only_payload, sha256, token_check

    if output.exists():
        raise ValueError("Use a fresh output directory")
    output.mkdir(parents=True)
    code_files = [
        "backend/app/ai/ollama_context.py",
        "backend/app/ai/evidence_ollama_request.py",
        "backend/app/ai/ollama_provider.py",
        "backend/app/services/evidence_analysis.py",
        "backend/app/prompts/evidence_analysis.py",
        "backend/app/ai/schemas.py",
        "backend/app/ai/qwen35_runtime.py",
        "backend/app/prompts/case_evidence_analysis.py",
        "backend/app/services/case_evidence_package.py",
        "backend/app/services/case_evidence_analysis.py",
        "backend/app/services/evidence_local.py",
        "backend/app/schemas/case_evidence.py",
        "backend/app/prompts/case_evidence_ai_review.py",
        "backend/app/services/case_evidence_ai_review.py",
        "backend/app/schemas/case_evidence_ai_review.py",
        "backend/app/ai/ollama_once.py",
    ]
    manifest_rows = []
    for name in code_files:
        content = (ROOT / name).read_bytes()
        target = output / "code-snapshot" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        manifest_rows.append({"path": name, "sha256": sha256(content)})
    (output / "code-manifest.json").write_text(
        json.dumps(
            {
                "git_head": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
                "files": manifest_rows,
                "uncommitted_content_snapshotted": True,
            },
            indent=2,
        )
        + "\n"
    )
    payload = request_path.read_bytes()
    request = checked_text_request(payload)
    if request.get("think") is not False or request["model"] != "qwen3.5:35b":
        raise ValueError("Only the one planned 35b nonthinking mode is authorized")
    observed = json.loads(observations_path.read_bytes())
    (output / "original-request.NOT-SENT.json").write_bytes(payload)
    (output / "expected-observations.json").write_bytes(observations_path.read_bytes())
    opener = build_opener(ProxyHandler({}), NoRedirect())
    operations = []

    def call(name, path, body=None, port=11434):
        if port == 11434:
            assert (path, body is None) in {
                ("/api/version", True),
                ("/api/tags", True),
                ("/api/show", False),
                ("/api/ps", True),
                ("/api/chat", False),
            }
            if path == "/api/chat":
                data = json.loads(body)
                assert data.pop("_debug_render_only") is True
                checked_text_request(json.dumps(data).encode())
        else:
            assert (path, body is None) in {("/props", True), ("/tokenize", False), ("/detokenize", False)}
        wire = body if isinstance(body, bytes) else json.dumps(body).encode() if body is not None else None
        if wire is not None:
            (output / f"{name}.request.json").write_bytes(wire)
        operation = {
            "name": name,
            "method": "POST" if wire else "GET",
            "path": path,
            "port": port,
            "operation": "RENDER_ONLY"
            if path == "/api/chat"
            else "TOKENIZE_ONLY"
            if path in {"/tokenize", "/detokenize"}
            else "METADATA_ONLY",
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "request_sha256": sha256(wire) if wire else None,
        }
        operations.append(operation)
        (output / "operations.json").write_text(json.dumps(operations, indent=2) + "\n")
        start = time.monotonic()
        req = Request(f"http://127.0.0.1:{port}" + path, data=wire, headers={"Content-Type": "application/json"})
        try:
            with opener.open(req, timeout=180) as response:
                raw = response.read()
            (output / f"{name}.response.json").write_bytes(raw)
            operation.update(response_sha256=sha256(raw), elapsed_seconds=time.monotonic() - start)
            return json.loads(raw)
        except Exception as exc:
            operation.update(error_type=type(exc).__name__, error=str(exc), elapsed_seconds=time.monotonic() - start)
            raise
        finally:
            (output / "operations.json").write_text(json.dumps(operations, indent=2) + "\n")

    def identity_metadata(prefix):
        version = call(prefix + "-version", "/api/version")
        if version["version"] != "0.33.3" or observed["ollama_version"] != "0.33.3":
            raise ValueError("Unaudited server version: no render call allowed")
        tags = call(prefix + "-tags", "/api/tags")
        matches = [m for m in tags["models"] if m["name"] == request["model"]]
        if len(matches) != 1 or matches[0]["digest"] != observed["model_digest"]:
            raise ValueError("Model digest mismatch")
        shown = call(prefix + "-show", "/api/show", {"model": request["model"], "verbose": False})
        if sha256(shown["template"].encode()) != observed["template_sha256"]:
            raise ValueError("Template mismatch")
        if shown != json.loads(Path(observed["expected_model_show_path"]).read_bytes()):
            raise ValueError("Model renderer/parser, parameters or tokenizer metadata changed")
        return shown

    shown = identity_metadata("before")
    home = Path.home() / ".ollama/models"
    manifest = home / "manifests/registry.ollama.ai/library" / request["model"].replace(":", "/")
    if file_hash(manifest) != observed["model_digest"]:
        raise ValueError("Local manifest mismatch")
    layers = json.loads(manifest.read_bytes())["layers"]
    model_layer = next(layer for layer in layers if layer["mediaType"] == "application/vnd.ollama.image.model")
    blob = home / "blobs" / model_layer["digest"].replace(":", "-")
    model_stat = blob.stat()
    model_hash = file_hash(blob)
    if "sha256:" + model_hash != model_layer["digest"]:
        raise ValueError("Actual model file hash mismatch")
    render_payload = render_only_payload(payload)
    rendered = call("render", "/api/chat", render_payload)
    if (
        rendered.get("message", {}).get("content")
        or rendered.get("message", {}).get("thinking")
        or rendered.get("eval_count", 0)
        or rendered.get("prompt_eval_count", 0)
    ):
        raise ValueError("Unexpected generation fields in a render-only response")
    prompt = rendered["_debug_info"]["rendered_template"]
    if rendered["_debug_info"].get("image_count", 0):
        raise ValueError("Media is outside the audited text-only path")
    (output / "rendered-prompt.txt").write_text(prompt, encoding="utf-8")
    # Source-audited qwen3.5 renderer assertion, not a replacement renderer.
    expected = (
        "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in request["messages"])
        + "<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )
    if prompt != expected:
        raise ValueError("Unexpected rendering: review the actual template before counting")

    lines = subprocess.check_output(["pgrep", "-fl", "llama-server"], text=True).splitlines()
    candidates = []
    for line in lines:
        pid, command = line.split(" ", 1)
        argv = shlex.split(command)
        if "--model" in argv and Path(argv[argv.index("--model") + 1]).resolve() == blob.resolve():
            candidates.append((int(pid), argv))
    if len(candidates) != 1:
        raise ValueError("No unique running tokenizer bound to the original model file")
    pid, argv = candidates[0]
    binary = Path(argv[0]).resolve()
    if binary.name != "llama-server" or "--port" not in argv:
        raise ValueError("Unexpected runner command")
    if "--no-jinja" not in argv or "--chat-template" not in argv or argv[argv.index("--chat-template") + 1] != "chatml":
        raise ValueError("Only the audited Ollama-rendered Qwen text path is supported")
    port = int(argv[argv.index("--port") + 1])
    build = subprocess.check_output([str(binary), "--version"], stderr=subprocess.STDOUT, text=True)
    if "commit 0f3a71be1" not in build:
        raise ValueError("Runner build differs from the audited b10760 commit")
    (output / "runner-build.txt").write_text(build)
    (output / "runner-process.json").write_text(json.dumps({"pid": pid, "argv": argv}, indent=2) + "\n")
    props = call("runner-props", "/props", port=port)
    runner_hash = file_hash(binary)
    (output / "runner-binary.sha256").write_text(runner_hash + "\n")
    if props["model_path"] != str(blob) or props["build_info"] != "b1-0f3a71be1":
        raise ValueError("Runner metadata does not prove the expected model identity")
    runtime_models = call("loaded-models", "/api/ps")
    current = [m for m in runtime_models["models"] if m.get("digest") == observed["model_digest"]]
    if len(current) != 1:
        raise ValueError("Loaded model identity is not unique")
    info = shown["model_info"]
    if (
        info.get("general.architecture") != "qwen35moe"
        or info.get("tokenizer.ggml.model") != "gpt2"
        or info.get("tokenizer.ggml.pre") != "qwen35"
        or info.get("tokenizer.ggml.add_bos_token") is not False
    ):
        raise ValueError("BOS/pre-tokenizer assumptions are unverified")
    effective = props["default_generation_settings"]["n_ctx"]
    identity = RuntimeIdentity(
        ollama_version="0.33.3",
        model_name=request["model"],
        model_digest=observed["model_digest"],
        template_sha256=observed["template_sha256"],
        model_blob_sha256=model_hash,
        runner_sha256=runner_hash,
        runner_pid=pid,
        runner_port=port,
        context_tokens=effective,
        model_context_tokens=info["qwen35moe.context_length"],
    )
    tokens = call("tokens", "/tokenize", {"content": prompt, "add_special": True, "parse_special": True}, port)[
        "tokens"
    ]
    no_added = call(
        "tokens-no-added-special", "/tokenize", {"content": prompt, "add_special": False, "parse_special": True}, port
    )["tokens"]
    if tokens != no_added:
        raise ValueError("Unexpected added BOS/EOS behavior")
    special = call(
        "special-tokens",
        "/tokenize",
        {
            "content": "<|im_start|><|im_end|><|endoftext|><think></think>",
            "add_special": True,
            "parse_special": True,
            "with_pieces": True,
        },
        port,
    )
    restored = call("roundtrip", "/detokenize", {"tokens": tokens}, port)["content"]
    if restored != prompt:
        raise ValueError("Runtime token IDs do not roundtrip to the exact rendered input")
    if [t["id"] for t in special["tokens"]] != [248045, 248046, 248044, 248068, 248069]:
        raise ValueError("Special token IDs differ from the audited own-model vocabulary")
    after_props = call("runner-props-after", "/props", port=port)
    if (
        after_props["chat_template"] != props["chat_template"]
        or after_props["default_generation_settings"]["n_ctx"] != effective
    ):
        raise ValueError("Runner template or context changed")
    after = identity_metadata("after")
    if after != shown:
        raise ValueError("Metadata changed during the observation")
    if subprocess.check_output(["ps", "-p", str(pid), "-o", "command="], text=True).strip() != " ".join(argv):
        raise ValueError("Runner process changed during observation")
    after_stat = blob.stat()
    if (model_stat.st_dev, model_stat.st_ino, model_stat.st_size, model_stat.st_mtime_ns, model_stat.st_ctime_ns) != (
        after_stat.st_dev,
        after_stat.st_ino,
        after_stat.st_size,
        after_stat.st_mtime_ns,
        after_stat.st_ctime_ns,
    ) or file_hash(binary) != runner_hash:
        raise ValueError("Model file or runner binary changed during observation")
    check = token_check(payload=payload, rendered_prompt=prompt, tokens=tokens, identity=identity)
    (output / "token-check.json").write_text(check.model_dump_json(indent=2) + "\n")
    profile = OllamaEvidencePreflight(
        model_name=request["model"],
        observed_model_digest=observed["model_digest"],
        observed_template_sha256=observed["template_sha256"],
        observed_ollama_version="0.33.3",
        temperature=request["options"]["temperature"],
        seed=request["options"]["seed"],
        context_tokens=request["options"]["num_ctx"],
        reserved_output_tokens=request["options"]["num_predict"],
        think=request["think"],
    )
    prepared = prepare_ollama_evidence_request(
        user_input=request["messages"][1]["content"],
        profile=profile,
        runtime_check=check,
        current_identity=identity,
        prompt_version=prompt_version,
    )
    if prepared.payload != payload:
        raise ValueError("The current product request builder differs from the observed request")
    (output / "verified-preflight.json").write_text(json.dumps(prepared.metadata(profile), indent=2) + "\n")
    summary = {
        "decision": check.decision(payload, identity),
        "input_tokens": check.input_tokens,
        "reserved_output_tokens": check.reserved_output_tokens,
        "extra_context_slots": check.extra_context_slots,
        "required_tokens": check.required_tokens,
        "effective_context_tokens": effective,
        "request_sha256": sha256(payload),
        "rendered_prompt_sha256": sha256(prompt.encode()),
        "generation_calls": 0,
        "render_calls": 1,
        "tokenize_calls": 3,
        "detokenize_calls": 1,
        "special_tokens": special,
        "generation_allowed": False,
        "think": request["think"],
        "render_path": "OLLAMA_QWEN35_GO_RENDERER",
    }
    (output / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    files = [
        {"path": str(p.relative_to(output)), "sha256": file_hash(p)} for p in sorted(output.rglob("*")) if p.is_file()
    ]
    (output / "manifest.json").write_text(json.dumps(files, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--observations", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prompt-version", required=True)
    args = parser.parse_args()
    run(args.request, args.observations, args.output, prompt_version=args.prompt_version)
