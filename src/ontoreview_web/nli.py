"""Pinned offline zero-shot backend for upstream definition and field classifiers."""

import hashlib
import os
import time
from pathlib import Path

MODEL = "cross-encoder/nli-MiniLM2-L6-H768"
REVISION = "b95119ce93d3e065de6214e38cd4a97b0f2f2c6d"
FILES = {
    "onnx/model.onnx": "807d33fffefd95ad60e2a91f54eed50a92aa53c077945a6842bb587a49a3fdf3",
    "tokenizer.json": "82139106e603ee4e1d5bc99d056ccbed5a92bc24848b1b5a7137c26e00d0dbf6",
    "config.json": "8b0e41caff7567c0f53e6983f35591c3dec59507c9173ab125c5823394fb57f3",
}


class Limit(Exception):
    pass


def checked(folder):
    for name, digest in FILES.items():
        with (folder / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError("Invalid model asset")
    return folder


class Pipeline:
    """Transformers single-label NLI semantics with one CPU and bounded batches."""

    def __init__(self, folder):
        import onnxruntime as rt
        from tokenizers import Tokenizer

        self.tokenizer = Tokenizer.from_file(str(folder / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512, strategy="only_first")
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        options = rt.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        options.enable_cpu_mem_arena = False
        options.graph_optimization_level = rt.GraphOptimizationLevel.ORT_ENABLE_BASIC
        options.add_session_config_entry("session.disable_prepacking", "1")
        self.session = rt.InferenceSession(
            str(folder / "onnx/model.onnx"), options, providers=["CPUExecutionProvider"]
        )
        self.deadline = time.monotonic() + 145

    def __call__(self, texts, *, candidate_labels, hypothesis_template, multi_label, batch_size):
        import numpy as np

        if multi_label:
            raise ValueError("Only single-label predictions are supported")
        results = []
        for text in texts:
            scores = []
            for start in range(0, len(candidate_labels), batch_size):
                if time.monotonic() > self.deadline:
                    raise Limit
                pairs = [
                    (text, hypothesis_template.format(label))
                    for label in candidate_labels[start : start + batch_size]
                ]
                encoded = self.tokenizer.encode_batch(pairs)
                inputs = {
                    "input_ids": np.array([x.ids for x in encoded], dtype=np.int64),
                    "attention_mask": np.array([x.attention_mask for x in encoded], dtype=np.int64),
                }
                # Entailment is label 1 in the pinned model configuration.
                scores.extend(self.session.run(None, inputs)[0][:, 1])
            logits = np.asarray(scores)
            weights = np.exp(logits - logits.max())
            results.append(
                {"labels": candidate_labels, "scores": (weights / weights.sum()).tolist()}
            )
        return results


def backend():
    from ontoreview.quality_checks.cdi import core

    folder = checked(Path(os.environ.get("ONTOREVIEW_NLI_DIR", "/opt/quality/nli")))
    os.environ["TOKENIZERS_PARALLELISM"] = "false"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    # Both upstream classifiers use the same zero-shot pipeline protocol.
    model = core.ZeroShotNLIBackend.__new__(core.ZeroShotNLIBackend)
    model.pipe = Pipeline(folder)
    model.levels = list(core.SPECIFICITY_LEVELS)
    model.template = core.HYPOTHESIS_TEMPLATE
    model.batch_size = 4
    return model
