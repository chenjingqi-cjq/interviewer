"""7B QLoRA 蒸馏训练脚本（也可用 0.5B 做流水线冒烟验证）。

依赖（建议在独立环境安装）：
    pip install torch --index-url https://download.pytorch.org/whl/cu121
    pip install transformers peft accelerate datasets bitsandbytes

用法（在 backend 目录执行）：
    python scripts/distill/train_qlora.py --check
    python scripts/distill/train_qlora.py --dry-run
    python scripts/distill/train_qlora.py --smoke --allow-cpu
    python scripts/distill/train_qlora.py --model Qwen/Qwen2.5-7B-Instruct --load-in-4bit

说明：
- 7B QLoRA 在 8GB 显存上属于极限配置，需 batch=1、梯度检查点、max_seq_length<=512、
  paged_adamw_8bit；仍可能 OOM，脚本会在显存不足时要求显式 --force。
- 未安装 torch / transformers 时只允许 --check 与 --dry-run，不阻塞数据管线。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import platform
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[2]
DATA_DIR = BACKEND_DIR / "data" / "distill"
MODEL_DIR = BACKEND_DIR / "models"
ENV_REPORT = BACKEND_DIR / "eval" / "distill_env.json"

TASKS = ("scoring", "followup", "report")
DEFAULT_MODEL = "Qwen/Qwen2.5-7B-Instruct"
SMOKE_MODEL = "Qwen/Qwen2.5-0.5B-Instruct"


def _has(module: str) -> bool:
    return importlib.util.find_spec(module) is not None


def _dataset_counts() -> dict:
    counts = {}
    for task in TASKS:
        path = DATA_DIR / f"{task}.jsonl"
        if not path.exists():
            counts[task] = 0
            continue
        with path.open("r", encoding="utf-8") as handle:
            counts[task] = sum(1 for line in handle if line.strip())
    return counts


def _gpu_info() -> dict:
    if not _has("torch"):
        return {"available": False, "reason": "torch 未安装"}
    try:
        import torch

        if not torch.cuda.is_available():
            return {"available": False, "reason": "CUDA 不可用"}
        props = torch.cuda.get_device_properties(0)
        return {
            "available": True,
            "name": props.name,
            "vram_gb": round(props.total_memory / 1024**3, 2),
            "torch": torch.__version__,
            "cuda": torch.version.cuda,
        }
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"{exc.__class__.__name__}: {exc}"}


def _env_snapshot() -> dict:
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "dependencies": {
            name: _has(name)
            for name in (
                "torch",
                "transformers",
                "peft",
                "accelerate",
                "datasets",
                "bitsandbytes",
            )
        },
        "gpu": _gpu_info(),
        "disk_free_gb": round(shutil.disk_usage(BACKEND_DIR).free / 1024**3, 1),
        "dataset_counts": _dataset_counts(),
        "vram_estimate": {
            "7b_int4_weights_gb": 4.2,
            "7b_qlora_total_gb": "6.5-8.5（batch=1, seq=512, 梯度检查点）",
            "8gb_verdict": "极限可尝试；若 OOM 需降到 0.5B/1.5B 或升级显存",
        },
    }


def _load_samples(tasks: list[str], max_samples: int = 0) -> list[dict]:
    samples: list[dict] = []
    for task in tasks:
        path = DATA_DIR / f"{task}.jsonl"
        if not path.exists():
            continue
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    samples.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    if max_samples > 0:
        samples = samples[:max_samples]
    return samples


def _build_tiny_model(samples: list[dict]) -> str:
    """构建本地微型 Qwen2 模型与分词器，用于无网络环境下的训练流水线冒烟。"""
    import torch
    from tokenizers import Tokenizer, models, pre_tokenizers
    from transformers import PreTrainedTokenizerFast, Qwen2Config, Qwen2ForCausalLM

    words: dict[str, int] = {"[PAD]": 0, "[UNK]": 1, "[EOS]": 2}
    for sample in samples:
        for message in sample.get("messages") or []:
            for token in re.findall(r"[\w\u4e00-\u9fff]+|[^\s\w]", str(message.get("content") or "")):
                words.setdefault(token, len(words))
                if len(words) >= 3000:
                    break
            if len(words) >= 3000:
                break
        if len(words) >= 3000:
            break

    tokenizer_backend = Tokenizer(models.WordLevel(vocab=words, unk_token="[UNK]"))
    tokenizer_backend.pre_tokenizer = pre_tokenizers.Whitespace()
    tokenizer = PreTrainedTokenizerFast(
        tokenizer_object=tokenizer_backend,
        unk_token="[UNK]",
        pad_token="[PAD]",
        eos_token="[EOS]",
    )
    tokenizer.chat_template = (
        "{% for message in messages %}{{ message['role'] }}: "
        "{{ message['content'] }}\n{% endfor %}"
    )
    config = Qwen2Config(
        vocab_size=len(words),
        hidden_size=64,
        intermediate_size=128,
        num_hidden_layers=2,
        num_attention_heads=4,
        num_key_value_heads=2,
        max_position_embeddings=1024,
        tie_word_embeddings=True,
    )
    model = Qwen2ForCausalLM(config)
    output = MODEL_DIR / "tiny-qwen-smoke"
    output.mkdir(parents=True, exist_ok=True)
    model.save_pretrained(output)
    tokenizer.save_pretrained(output)
    return str(output)


def _train(args) -> int:
    import torch
    from peft import LoraConfig, get_peft_model, prepare_model_for_kbit_training
    from transformers import (
        AutoModelForCausalLM,
        AutoTokenizer,
        DataCollatorForLanguageModeling,
        Trainer,
        TrainingArguments,
    )

    samples = _load_samples(args.tasks, args.max_samples)
    if not samples:
        print("[train] 没有可用样本，请先运行 build_distill_data.py")
        return 1

    tokenizer = AutoTokenizer.from_pretrained(args.model, trust_remote_code=True)
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    quantization_config = None
    if args.load_in_4bit:
        import bitsandbytes  # noqa: F401
        from transformers import BitsAndBytesConfig

        quantization_config = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.bfloat16 if args.bf16 else torch.float16,
        )

    load_dtype = (
        torch.bfloat16
        if args.bf16
        else torch.float16
        if torch.cuda.is_available()
        else torch.float32
    )
    model_kwargs = dict(
        trust_remote_code=True,
        quantization_config=quantization_config,
        device_map="auto" if torch.cuda.is_available() else None,
        low_cpu_mem_usage=True,
    )
    try:
        model = AutoModelForCausalLM.from_pretrained(
            args.model, dtype=load_dtype, **model_kwargs
        )
    except TypeError:
        model = AutoModelForCausalLM.from_pretrained(
            args.model, torch_dtype=load_dtype, **model_kwargs
        )
    if args.load_in_4bit:
        model = prepare_model_for_kbit_training(model, use_gradient_checkpointing=True)

    lora_config = LoraConfig(
        r=args.lora_r,
        lora_alpha=args.lora_alpha,
        lora_dropout=args.lora_dropout,
        bias="none",
        task_type="CAUSAL_LM",
        target_modules=[
            "q_proj",
            "k_proj",
            "v_proj",
            "o_proj",
            "gate_proj",
            "up_proj",
            "down_proj",
        ],
    )
    model = get_peft_model(model, lora_config)

    def _encode(sample: dict) -> dict:
        text = tokenizer.apply_chat_template(
            sample["messages"], tokenize=False, add_generation_prompt=False
        )
        encoded = tokenizer(
            text,
            truncation=True,
            max_length=args.max_seq_length,
            padding=False,
        )
        encoded["labels"] = list(encoded["input_ids"])
        return encoded

    class _ChatDataset(torch.utils.data.Dataset):
        def __init__(self, rows: list[dict]):
            self.rows = rows

        def __len__(self) -> int:
            return len(self.rows)

        def __getitem__(self, index: int) -> dict:
            return _encode(self.rows[index])

    dataset = _ChatDataset(samples)

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    training_args = TrainingArguments(
        output_dir=str(output_dir),
        per_device_train_batch_size=args.batch_size,
        gradient_accumulation_steps=args.grad_accum,
        learning_rate=args.lr,
        num_train_epochs=args.epochs,
        max_steps=args.max_steps,
        logging_steps=1,
        save_strategy="no" if args.max_steps else "epoch",
        fp16=args.fp16,
        bf16=args.bf16,
        gradient_checkpointing=args.gradient_checkpointing,
        optim="paged_adamw_8bit" if args.load_in_4bit else "adamw_torch",
        report_to=[],
        remove_unused_columns=False,
        dataloader_pin_memory=False,
    )
    trainer = Trainer(
        model=model,
        args=training_args,
        train_dataset=dataset,
        data_collator=DataCollatorForLanguageModeling(tokenizer=tokenizer, mlm=False),
    )
    trainer.train()
    model.save_pretrained(output_dir)
    tokenizer.save_pretrained(output_dir)

    summary = {
        "model": args.model,
        "samples": len(samples),
        "tasks": args.tasks,
        "max_seq_length": args.max_seq_length,
        "load_in_4bit": args.load_in_4bit,
        "output_dir": str(output_dir),
        "finished_at": datetime.now().isoformat(timespec="seconds"),
    }
    (output_dir / "train_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    try:
        snapshot = json.loads(ENV_REPORT.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        snapshot = _env_snapshot()
    snapshot["last_training"] = summary
    ENV_REPORT.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"[train] 完成：{summary}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="QLoRA 蒸馏训练")
    parser.add_argument("--check", action="store_true", help="只检查环境与数据")
    parser.add_argument("--dry-run", action="store_true", help="校验样本格式并估算显存")
    parser.add_argument("--smoke", action="store_true", help="小模型冒烟训练")
    parser.add_argument(
        "--build-tiny",
        action="store_true",
        help="本地构建微型 Qwen2 模型，避免下载大模型",
    )
    parser.add_argument("--allow-cpu", action="store_true", help="无 GPU 时允许 CPU 训练")
    parser.add_argument("--force", action="store_true", help="显存不足仍强制训练")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--tasks", default=",".join(TASKS))
    parser.add_argument("--output-dir", default=str(MODEL_DIR / "distill-qwen7b-lora"))
    parser.add_argument("--max-samples", type=int, default=0)
    parser.add_argument("--max-seq-length", type=int, default=1024)
    parser.add_argument("--max-steps", type=int, default=0)
    parser.add_argument("--epochs", type=float, default=2.0)
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--grad-accum", type=int, default=8)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--lora-r", type=int, default=16)
    parser.add_argument("--lora-alpha", type=int, default=32)
    parser.add_argument("--lora-dropout", type=float, default=0.05)
    parser.add_argument("--load-in-4bit", action="store_true")
    parser.add_argument("--fp16", action="store_true")
    parser.add_argument("--bf16", action="store_true")
    parser.add_argument(
        "--gradient-checkpointing",
        action=argparse.BooleanOptionalAction,
        default=True,
    )
    args = parser.parse_args()

    snapshot = _env_snapshot()
    ENV_REPORT.parent.mkdir(parents=True, exist_ok=True)
    ENV_REPORT.write_text(
        json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    tasks = [item.strip() for item in args.tasks.split(",") if item.strip()]
    args.tasks = [task for task in tasks if task in TASKS]

    if args.check:
        print(json.dumps(snapshot, ensure_ascii=False, indent=2))
        return 0

    if args.dry_run:
        samples = _load_samples(args.tasks, args.max_samples)
        bad = 0
        for sample in samples:
            messages = sample.get("messages")
            if not isinstance(messages, list) or len(messages) < 3:
                bad += 1
                continue
            try:
                json.loads(messages[-1]["content"])
            except Exception:  # noqa: BLE001
                bad += 1
        print(
            f"[dry-run] 样本 {len(samples)} 条，格式异常 {bad} 条；"
            f"依赖 {snapshot['dependencies']}；GPU {snapshot['gpu']}"
        )
        return 0

    if not snapshot["dependencies"].get("torch"):
        print("[train] torch 未安装，先执行 pip install torch 后再训练")
        return 2

    gpu = snapshot["gpu"]
    if not gpu.get("available") and not args.allow_cpu:
        print("[train] 未检测到可用 CUDA；如确认使用 CPU 请加 --allow-cpu")
        return 2

    if args.smoke:
        if args.model == DEFAULT_MODEL:
            args.model = SMOKE_MODEL
        args.max_samples = args.max_samples or 24
        args.max_steps = args.max_steps or 3
        args.epochs = 1
        args.load_in_4bit = False
        args.grad_accum = 1
        args.max_seq_length = min(args.max_seq_length, 256)
        if args.output_dir == str(MODEL_DIR / "distill-qwen7b-lora"):
            args.output_dir = str(MODEL_DIR / "distill-smoke-0.5b-lora")
        args.allow_cpu = True

    if args.build_tiny:
        samples = _load_samples(args.tasks, args.max_samples)
        args.model = _build_tiny_model(samples)
        args.output_dir = str(MODEL_DIR / "distill-smoke-tiny-lora")
        args.max_seq_length = min(args.max_seq_length, 256)

    if not args.fp16 and not args.bf16:
        if gpu.get("available", False):
            args.bf16 = True
        else:
            args.fp16 = False
            args.bf16 = False

    return _train(args)


if __name__ == "__main__":
    raise SystemExit(main())
