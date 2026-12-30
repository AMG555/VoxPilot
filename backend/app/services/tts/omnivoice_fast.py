"""Faster OmniVoice iterative decode for short single-request synthesis.

OmniVoice's stock ``generate()`` runs classifier-free guidance by stacking the
conditioned sequence (reference prompt + target text + target audio tokens) and
the unconditioned sequence (target audio tokens only) in one padded batch. On
small GPUs the unconditioned row is padded to the conditioned length and the
whole batch is dispatched eagerly every denoising step.

This module keeps the exact same diffusion schedule, scoring, seeds and output
post-processing, but:

* runs the conditioned row only on its real length with full bidirectional
  attention (no padded mask),
* projects audio logits only for the target positions instead of the entire
  prompt context,
* runs the much shorter unconditioned row as its own forward pass, optionally
  captured in a CUDA graph to remove per-kernel dispatch gaps, and
* caches captured graphs by target token length (the uncond row depends only on
  the target audio tokens, not on the reference prompt or reply text).

Any missing internal API, non-CUDA/unsupported attention configuration, long
request that OmniVoice would chunk, or runtime error falls back to the stock
``model.generate()`` path in the engine.
"""

from __future__ import annotations

import logging
import math
import threading
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

import numpy as np

logger = logging.getLogger(__name__)

_MAX_CACHED_GRAPHS = 3
_GRAPH_WARMUP_RUNS = 3


class OmniFastCancelled(Exception):
    """Raised when a superseded synthesis turn asks the decoder to stop early."""


class _UncondGraph:
    """CUDA graph around one unconditioned (target-only) LLM forward."""

    def __init__(self, model: Any, t_len: int, sample_embeds: Any) -> None:
        import torch

        self._torch = torch
        self._model = model
        self._t_len = t_len
        self._mask_none = {"full_attention": None}
        self._static_embeds = sample_embeds.detach().clone().contiguous()

        stream = torch.cuda.Stream()  # type: ignore[no-untyped-call]
        stream.wait_stream(torch.cuda.current_stream())
        with torch.cuda.stream(stream):
            for _ in range(_GRAPH_WARMUP_RUNS):
                model.llm(
                    inputs_embeds=self._static_embeds,
                    attention_mask=self._mask_none,
                    return_dict=True,
                    is_causal=False,
                )
        torch.cuda.current_stream().wait_stream(stream)
        torch.cuda.synchronize()

        self._graph = torch.cuda.CUDAGraph()  # type: ignore[no-untyped-call]
        # Only this thread's work belongs to the capture; unrelated CUDA work on
        # other streams/threads must not abort an otherwise valid capture.
        with torch.cuda.graph(self._graph, capture_error_mode="thread_local"):
            out = model.llm(
                inputs_embeds=self._static_embeds,
                attention_mask=self._mask_none,
                return_dict=True,
                is_causal=False,
            )
            hidden = out.last_hidden_state
            logits = model.audio_heads(hidden)
            self._logits = (
                logits.view(
                    1,
                    t_len,
                    model.config.num_audio_codebook,
                    model.config.audio_vocab_size,
                )
                .permute(0, 2, 1, 3)
                .to(torch.float32)
            )
        torch.cuda.synchronize()

    def logits(self, embeds: Any) -> Any:
        self._static_embeds.copy_(embeds)
        self._graph.replay()  # type: ignore[no-untyped-call]
        return self._logits


class OmniFastDecoder:
    """Single-sequence OmniVoice decode with graphed guidance warmup."""

    def __init__(self, model: Any, device: str) -> None:
        self._model = model
        self._device = device
        self._graphs: OrderedDict[int, _UncondGraph] = OrderedDict()
        self._graph_disabled = False
        self._lock = threading.Lock()

    def _can_use(self) -> bool:
        if self._device != "cuda":
            return False
        try:
            import torch

            if not torch.cuda.is_available():
                return False
        except Exception:
            return False
        model = self._model
        required = (
            "llm",
            "audio_heads",
            "_preprocess_all",
            "_prepare_inference_inputs",
            "_prepare_embed_inputs",
            "_predict_tokens_with_scoring",
            "_decode_and_post_process",
        )
        if any(not hasattr(model, attr) for attr in required):
            return False
        llm = getattr(model, "llm", None)
        config = getattr(llm, "config", None)
        if config is None:
            return False
        layer_types = getattr(config, "layer_types", None)
        if not layer_types or any(layer != "full_attention" for layer in layer_types):
            return False
        return bool(getattr(config, "_attn_implementation", None) == "sdpa")

    def _uncond_graph(self, t_len: int, embeds: Any) -> _UncondGraph | None:
        with self._lock:
            if self._graph_disabled:
                return None
            cached = self._graphs.get(t_len)
            if cached is not None:
                self._graphs.move_to_end(t_len)
                return cached
            try:
                graph = _UncondGraph(self._model, t_len, embeds)
            except Exception as exc:
                logger.warning(
                    "OmniVoice uncond CUDA graph unavailable; using eager uncond decode: %s",
                    exc,
                )
                self._graph_disabled = True
                try:
                    import torch

                    torch.cuda.synchronize()
                    torch.cuda.empty_cache()
                except Exception as cache_exc:
                    logger.debug(
                        "CUDA cleanup after graph capture failure failed: %s", cache_exc
                    )
                return None
            self._graphs[t_len] = graph
            while len(self._graphs) > _MAX_CACHED_GRAPHS:
                self._graphs.popitem(last=False)
            logger.info("OmniVoice uncond CUDA graph cached (%d target tokens)", t_len)
            return graph

    def clear_graphs(self) -> None:
        with self._lock:
            self._graphs.clear()

    def generate(
        self,
        *,
        text: str,
        language: str | None,
        voice_clone_prompt: Any,
        ref_audio: Any,
        ref_text: str | None,
        num_step: int,
        speed: float,
        instruct: str | None = None,
        guidance_scale: float = 2.0,
        cancel: Callable[[], bool] | None = None,
    ) -> np.ndarray | None:
        if not self._can_use():
            return None
        if cancel is not None and cancel():
            raise OmniFastCancelled()
        import torch
        from omnivoice.models.omnivoice import (
            OmniVoiceGenerationConfig,
            _get_time_steps,
            _gumbel_sample,
        )

        model = self._model
        gen_config = OmniVoiceGenerationConfig(
            num_step=num_step,
            guidance_scale=guidance_scale,
        )
        task = model._preprocess_all(
            text=text,
            language=language,
            ref_text=ref_text if voice_clone_prompt is None else None,
            ref_audio=ref_audio if voice_clone_prompt is None else None,
            voice_clone_prompt=voice_clone_prompt,
            instruct=instruct,
            preprocess_prompt=gen_config.preprocess_prompt,
            speed=speed,
            duration=None,
            normalize_text=False,
        )
        frame_rate = int(model.audio_tokenizer.config.frame_rate)
        short_idx, long_idx = task.get_indices(gen_config, frame_rate)
        if long_idx or short_idx != [0] or task.batch_size != 1:
            return None

        target_len = int(task.target_lens[0])
        if target_len <= 0:
            return None
        inp = model._prepare_inference_inputs(
            task.texts[0],
            target_len,
            task.ref_texts[0],
            task.ref_audio_tokens[0],
            task.langs[0],
            task.instructs[0],
            gen_config.denoise,
        )
        input_ids = inp["input_ids"]
        audio_mask = inp["audio_mask"]
        cond_len = int(input_ids.size(2))
        tokens = torch.full(
            (1, model.config.num_audio_codebook, target_len),
            model.config.audio_mask_id,
            dtype=torch.long,
            device=model.device,
        )
        timesteps = _get_time_steps(
            t_start=0.0,
            t_end=1.0,
            num_step=num_step,
            t_shift=gen_config.t_shift,
            device=model.device,
        ).tolist()
        total_mask = target_len * int(model.config.num_audio_codebook)
        remaining = total_mask
        schedule: list[int] = []
        for step in range(num_step):
            amount = (
                remaining
                if step == num_step - 1
                else min(
                    math.ceil(total_mask * (timesteps[step + 1] - timesteps[step])),
                    remaining,
                )
            )
            schedule.append(int(amount))
            remaining -= int(amount)
        layer_ids = torch.arange(
            int(model.config.num_audio_codebook), device=model.device
        ).view(1, -1, 1)
        mask_none = {"full_attention": None}

        def cond_logits() -> Any:
            embeds = model._prepare_embed_inputs(input_ids, audio_mask)
            llm_out = model.llm(
                inputs_embeds=embeds,
                attention_mask=mask_none,
                return_dict=True,
                is_causal=False,
            )
            hidden = llm_out.last_hidden_state[:, -target_len:]
            logits = model.audio_heads(hidden)
            return (
                logits.view(
                    1,
                    target_len,
                    model.config.num_audio_codebook,
                    model.config.audio_vocab_size,
                )
                .permute(0, 2, 1, 3)
                .to(torch.float32)
            )

        def uncond_embeds() -> Any:
            mask = torch.ones(
                (1, target_len), dtype=torch.bool, device=model.device
            )
            return model._prepare_embed_inputs(tokens, mask)

        uncond_graph: _UncondGraph | None = None
        if guidance_scale != 0:
            if cancel is not None and cancel():
                raise OmniFastCancelled()
            uncond_graph = self._uncond_graph(target_len, uncond_embeds())

        for step in range(num_step):
            if cancel is not None and cancel():
                raise OmniFastCancelled()
            amount = schedule[step]
            if amount <= 0:
                continue
            c_logits = cond_logits()
            if guidance_scale != 0:
                if uncond_graph is not None:
                    u_logits = uncond_graph.logits(uncond_embeds())
                else:
                    u_embeds = uncond_embeds()
                    u_out = model.llm(
                        inputs_embeds=u_embeds,
                        attention_mask=mask_none,
                        return_dict=True,
                        is_causal=False,
                    )
                    u_hidden = u_out.last_hidden_state
                    u_logits = (
                        model.audio_heads(u_hidden)
                        .view(
                            1,
                            target_len,
                            model.config.num_audio_codebook,
                            model.config.audio_vocab_size,
                        )
                        .permute(0, 2, 1, 3)
                        .to(torch.float32)
                    )
            else:
                u_logits = None
            pred_tokens, scores = model._predict_tokens_with_scoring(
                c_logits, u_logits, gen_config
            )
            scores = scores - (layer_ids * gen_config.layer_penalty_factor)
            if gen_config.position_temperature > 0.0:
                scores = _gumbel_sample(scores, gen_config.position_temperature)
            sample_tokens = tokens[0:1, :, :target_len]
            scores.masked_fill_(
                sample_tokens != model.config.audio_mask_id, -float("inf")
            )
            _, topk_idx = torch.topk(scores.flatten(), amount)
            flat_tokens = sample_tokens.flatten()
            flat_tokens[topk_idx] = pred_tokens.flatten()[topk_idx]
            sample_tokens.copy_(flat_tokens.view_as(sample_tokens))
            tokens[0:1, :, :target_len] = sample_tokens
            input_ids[0:1, :, cond_len - target_len : cond_len] = sample_tokens

        audio = model._decode_and_post_process(
            tokens[0], task.ref_rms[0], gen_config
        )
        return np.asarray(audio, dtype=np.float32).reshape(-1)
