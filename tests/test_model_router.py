"""Offline tests for multi-provider routing and circuit-breaker behavior."""
import unittest
from types import ModuleType
from unittest.mock import patch

from sovereign_core.model_router import (
    ModelCandidate, ModelInfo, ModelRouter, ModelRoutingError, is_capacity_error,
)


class FakeBound:
    def __init__(self, outcome):
        self.outcome = outcome

    def invoke(self, messages):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class FakeClient:
    def __init__(self, outcome):
        self.outcome = outcome

    def bind_tools(self, tools):
        return FakeBound(self.outcome)



class FakeStreamBound:
    def __init__(self, outcome):
        self.outcome = outcome

    def stream(self, messages):
        if isinstance(self.outcome, Exception):
            raise self.outcome
        for item in self.outcome:
            if isinstance(item, Exception):
                raise item
            yield item


class FakeStreamClient:
    def __init__(self, outcome):
        self.outcome = outcome

    def bind(self, **kwargs):
        return FakeStreamBound(self.outcome)

    def stream(self, messages):
        return FakeStreamBound(self.outcome).stream(messages)


class FakeError(Exception):
    status_code = 429


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def candidate(provider, model, outcome):
    return ModelCandidate(ModelInfo(provider, model, "cloud"), FakeClient(outcome))



class SequenceInvokeBound:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0
        self.received_messages = []

    def invoke(self, messages):
        self.calls += 1
        self.received_messages.append(messages)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class SequenceInvokeClient:
    def __init__(self, outcomes):
        self.bound = SequenceInvokeBound(outcomes)

    def bind_tools(self, tools):
        return self.bound


class SequenceStreamClient:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0
        self.received_messages = []

    def bind(self, **kwargs):
        return self

    def stream(self, messages):
        self.calls += 1
        self.received_messages.append(messages)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        for item in outcome:
            if isinstance(item, Exception):
                raise item
            yield item


class StreamAndInvokeClient:
    def __init__(self, stream_chunks, continuation):
        self.stream_chunks = list(stream_chunks)
        self.continuation = continuation
        self.received_messages = []

    def stream(self, messages):
        for chunk in self.stream_chunks:
            yield chunk

    def invoke(self, messages):
        self.received_messages.append(messages)
        return self.continuation


class ModelRouterTests(unittest.TestCase):

    def test_default_output_budget_allows_substantially_longer_answers(self):
        router = ModelRouter(environ={})
        self.assertEqual(router.max_tokens, 4096)

    def test_invoke_continues_response_when_provider_reports_output_length_limit(self):
        from types import SimpleNamespace

        first = SimpleNamespace(
            content="The first section is complete.",
            response_metadata={"finish_reason": "length"},
        )
        second = SimpleNamespace(
            content=" The remaining section is complete.",
            response_metadata={"finish_reason": "stop"},
        )
        client = SequenceInvokeClient([first, second])
        router = ModelRouter(environ={})
        router.candidates = [
            ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"), client)
        ]

        result, info, index = router.invoke([], tools=[])

        self.assertEqual(info.provider, "Provider A")
        self.assertEqual(index, 0)
        self.assertEqual(
            result.content,
            "The first section is complete. The remaining section is complete.",
        )
        self.assertEqual(client.bound.calls, 2)
        continuation = client.bound.received_messages[1]
        self.assertIn("The first section is complete.", continuation[-2].content)
        self.assertIn("Do not repeat", continuation[-1].content)

    def test_stream_continues_when_provider_reports_output_length_limit(self):
        from types import SimpleNamespace

        client = StreamAndInvokeClient(
            [SimpleNamespace(
                content="First streamed section.",
                response_metadata={"finish_reason": "length"},
            )],
            SimpleNamespace(
                content=" Second streamed section.",
                response_metadata={"finish_reason": "stop"},
            ),
        )
        router = ModelRouter(environ={})
        router.candidates = [
            ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"), client)
        ]

        chunks = list(router.stream([]))
        text = "".join(
            item if isinstance(item, str) else getattr(item, "content", "")
            for item, _, _ in chunks
        )

        self.assertEqual(text, "First streamed section. Second streamed section.")
        self.assertEqual(len(client.received_messages), 1)
        self.assertIn("First streamed section.", client.received_messages[0][-2].content)

    def test_invoke_marks_answer_incomplete_when_continuation_budget_is_exhausted(self):
        from types import SimpleNamespace

        limited = lambda text: SimpleNamespace(
            content=text, response_metadata={"finish_reason": "length"}
        )
        client = SequenceInvokeClient([limited("First segment."), limited("Second segment.")])
        router = ModelRouter(
            environ={"SOVEREIGN_MAX_RESPONSE_CONTINUATIONS": "1"}
        )
        router.candidates = [
            ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"), client)
        ]

        result, _, _ = router.invoke([], tools=[])

        self.assertIn("First segment.Second segment.", result.content)
        self.assertIn("[Response incomplete:", result.content)
        self.assertTrue(result.response_metadata["sovereign_incomplete"])

    def test_stream_marks_answer_incomplete_when_provider_keeps_hitting_limit(self):
        from types import SimpleNamespace

        client = StreamAndInvokeClient(
            [SimpleNamespace(
                content="Initial stream.",
                response_metadata={"finish_reason": "length"},
            )],
            SimpleNamespace(
                content=" Continuation still limited.",
                response_metadata={"finish_reason": "length"},
            ),
        )
        router = ModelRouter(environ={})
        router.candidates = [
            ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"), client)
        ]

        chunks = list(router.stream([]))
        text = "".join(
            item if isinstance(item, str) else getattr(item, "content", "")
            for item, _, _ in chunks
        )

        self.assertIn("Initial stream.", text)
        self.assertIn("Continuation still limited.", text)
        self.assertIn("[Response incomplete:", text)
        self.assertEqual(len(client.received_messages), 3)

    def test_invoke_retries_transient_failure_with_injected_backoff(self):
        clock = FakeClock()
        waits = []
        client = SequenceInvokeClient([FakeError("rate limit"), "recovered"])
        router = ModelRouter(
            environ={"SOVEREIGN_MODEL_MAX_ATTEMPTS": "3",
                     "SOVEREIGN_MODEL_RETRY_BASE_SECONDS": "2"},
            clock=clock,
            sleeper=lambda delay: (waits.append(delay), clock.advance(delay)),
            random_source=lambda: 0.5,
        )
        router.candidates = [ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"), client)]
        result, info, index = router.invoke([], tools=[])
        self.assertEqual(result, "recovered")
        self.assertEqual(info.provider, "Provider A")
        self.assertEqual(index, 0)
        self.assertEqual(client.bound.calls, 2)
        self.assertEqual(waits, [1.0])






    def test_cloudflare_requires_billing_mode_confirmation_and_paid_opt_in(self):
        base = {"CLOUDFLARE_ACCOUNT_ID": "account", "CLOUDFLARE_API_TOKEN": "token"}
        with patch.object(ModelRouter, "_openai_compatible", return_value=object()):
            unconfirmed = ModelRouter(environ=base)
            free = ModelRouter(environ={**base, "CLOUDFLARE_BILLING_MODE": "free"})
            paid_disabled = ModelRouter(environ={**base, "CLOUDFLARE_BILLING_MODE": "paid"})
            paid_enabled = ModelRouter(environ={
                **base, "CLOUDFLARE_BILLING_MODE": "paid",
                "SOVEREIGN_ENABLE_PAID_CLOUDFLARE": "true",
            })
        self.assertFalse(any(candidate.info.provider == "Cloudflare Workers AI"
                             for candidate in unconfirmed.candidates))
        self.assertTrue(any("billing mode is confirmed" in warning
                            for warning in unconfirmed.configuration_warnings))
        self.assertTrue(any(candidate.info.provider == "Cloudflare Workers AI"
                            for candidate in free.candidates))
        self.assertFalse(any(candidate.info.provider == "Cloudflare Workers AI"
                             for candidate in paid_disabled.candidates))
        self.assertTrue(any(candidate.info.provider == "Cloudflare Workers AI"
                            for candidate in paid_enabled.candidates))

    def test_paid_openrouter_models_are_skipped_without_opt_in(self):
        env = {"OPENROUTER_API_KEY": "test-key", "OPENROUTER_MODEL": "vendor/paid-model"}
        with patch.object(ModelRouter, "_openai_compatible", return_value=object()):
            disabled = ModelRouter(environ=env)
            enabled = ModelRouter(environ={**env, "SOVEREIGN_ENABLE_PAID_OPENROUTER": "true"})
        self.assertFalse(any(candidate.info.model == "vendor/paid-model"
                             for candidate in disabled.candidates))
        self.assertTrue(any(candidate.info.model.endswith(":free")
                            for candidate in disabled.candidates))
        self.assertTrue(any("SOVEREIGN_ENABLE_PAID_OPENROUTER" in warning
                            for warning in disabled.configuration_warnings))
        self.assertTrue(any(candidate.info.model == "vendor/paid-model"
                            for candidate in enabled.candidates))

    def test_zai_free_default_is_available_but_paid_model_requires_opt_in(self):
        with patch.object(ModelRouter, "_openai_compatible", return_value=object()):
            free = ModelRouter(environ={"ZAI_API_KEY": "test-key"})
            paid_disabled = ModelRouter(environ={
                "ZAI_API_KEY": "test-key", "ZAI_MODEL": "glm-5.3"
            })
            paid_enabled = ModelRouter(environ={
                "ZAI_API_KEY": "test-key", "ZAI_MODEL": "glm-5.3",
                "SOVEREIGN_ENABLE_PAID_ZAI": "true",
            })
        self.assertTrue(any(candidate.info.provider == "Z.AI"
                            and candidate.info.model == "glm-4.7-flash"
                            for candidate in free.candidates))
        self.assertFalse(any(candidate.info.provider == "Z.AI"
                             for candidate in paid_disabled.candidates))
        self.assertTrue(any("SOVEREIGN_ENABLE_PAID_ZAI" in warning
                            for warning in paid_disabled.configuration_warnings))
        self.assertTrue(any(candidate.info.provider == "Z.AI"
                            and candidate.info.model == "glm-5.3"
                            for candidate in paid_enabled.candidates))

    def test_sambanova_requires_explicit_paid_opt_in(self):
        env = {"SAMBANOVA_API_KEY": "test-key", "SAMBANOVA_MODEL": "GLM-5.3"}
        with patch.object(ModelRouter, "_openai_compatible", return_value=object()):
            disabled = ModelRouter(environ=env)
            self.assertFalse(any(candidate.info.provider == "SambaNova (paid opt-in)"
                                 for candidate in disabled.candidates))
            self.assertTrue(any("SOVEREIGN_ENABLE_PAID_SAMBANOVA" in warning
                                for warning in disabled.configuration_warnings))
            enabled = ModelRouter(environ={**env, "SOVEREIGN_ENABLE_PAID_SAMBANOVA": "true"})
        self.assertTrue(any(candidate.info.provider == "SambaNova (paid opt-in)"
                            and candidate.info.model == "GLM-5.3"
                            for candidate in enabled.candidates))

    def test_cerebras_requires_explicit_paid_opt_in_and_registers_open_models(self):
        env = {
            "CEREBRAS_API_KEY": "test-key",
            "CEREBRAS_MODEL": "qwen-3.8-27b",
            "CEREBRAS_FALLBACK_MODEL": "gpt-oss-120b",
            "CEREBRAS_SECONDARY_MODEL": "inkling-2-small",
        }
        with patch.object(ModelRouter, "_openai_compatible", return_value=object()):
            disabled = ModelRouter(environ=env)
            self.assertFalse(any(
                candidate.info.provider == "Cerebras Inference (paid opt-in)"
                for candidate in disabled.candidates
            ))
            self.assertTrue(any("SOVEREIGN_ENABLE_PAID_CEREBRAS" in warning
                                for warning in disabled.configuration_warnings))
            enabled = ModelRouter(environ={**env, "SOVEREIGN_ENABLE_PAID_CEREBRAS": "true"})
            models = [
                candidate.info.model for candidate in enabled.candidates
                if candidate.info.provider == "Cerebras Inference (paid opt-in)"
            ]
        self.assertEqual(models, ["qwen-3.8-27b", "gpt-oss-120b", "inkling-2-small"])

    def test_invoke_skips_provider_with_rejected_credentials_and_fails_over(self):
        class HttpError(Exception):
            status_code = 401

        rejected = SequenceInvokeClient([HttpError("invalid API key"), "must not retry"])
        healthy = SequenceInvokeClient(["fallback response"])
        router = ModelRouter(
            environ={"SOVEREIGN_MODEL_MAX_ATTEMPTS": "4"},
            sleeper=lambda delay: self.fail("authentication faults must not retry"),
        )
        router.candidates = [
            ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"), rejected),
            ModelCandidate(ModelInfo("Provider B", "model-b", "cloud"), healthy),
        ]
        result, info, index = router.invoke([], tools=[])
        self.assertEqual(result, "fallback response")
        self.assertEqual(info.provider, "Provider B")
        self.assertEqual(index, 1)
        self.assertEqual(rejected.bound.calls, 1)
        self.assertEqual(healthy.bound.calls, 1)
        health = router.health_snapshot()
        self.assertEqual(health[0]["status"], "cooldown")
        self.assertEqual(health[1]["status"], "ready")

    def test_invoke_still_fails_fast_on_malformed_requests(self):
        class BadRequestError(Exception):
            status_code = 400

        client = SequenceInvokeClient([BadRequestError("invalid request body"), "must not run"])
        router = ModelRouter(
            environ={"SOVEREIGN_MODEL_MAX_ATTEMPTS": "4"},
            sleeper=lambda delay: self.fail("malformed requests must not sleep"),
        )
        router.candidates = [ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"), client)]
        with self.assertRaises(BadRequestError):
            router.invoke([], tools=[])
        self.assertEqual(client.bound.calls, 1)

    def test_stream_skips_provider_with_rejected_credentials_and_fails_over(self):
        class HttpError(Exception):
            status_code = 403

        rejected = SequenceStreamClient([HttpError("account forbidden")])
        healthy = SequenceStreamClient([["fallback stream"]])
        router = ModelRouter(environ={})
        router.candidates = [
            ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"), rejected),
            ModelCandidate(ModelInfo("Provider B", "model-b", "cloud"), healthy),
        ]
        chunks = list(router.stream([]))
        self.assertEqual([chunk for chunk, _, _ in chunks], ["fallback stream"])
        self.assertEqual(rejected.calls, 1)
        self.assertEqual(healthy.calls, 1)


    def test_retry_after_header_overrides_exponential_backoff(self):
        class RetryAfterError(Exception):
            status_code = 429

            def __init__(self):
                super().__init__("rate limit")
                self.response = type("Response", (), {
                    "headers": {"retry-after": "3"}
                })()

        clock = FakeClock()
        waits = []
        client = SequenceInvokeClient([RetryAfterError(), "recovered"])
        router = ModelRouter(
            environ={"SOVEREIGN_MODEL_MAX_ATTEMPTS": "2",
                     "SOVEREIGN_MODEL_RETRY_BASE_SECONDS": "0.1"},
            clock=clock,
            sleeper=lambda delay: (waits.append(delay), clock.advance(delay)),
            random_source=lambda: 0.0,
        )
        router.candidates = [ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"), client)]
        result, _, _ = router.invoke([], tools=[])
        self.assertEqual(result, "recovered")
        self.assertEqual(waits, [3.0])

    def test_retry_respects_deadline_and_does_not_sleep_past_it(self):
        clock = FakeClock()
        waits = []
        client = SequenceInvokeClient([FakeError("rate limit"), "must not run"])
        router = ModelRouter(
            environ={"SOVEREIGN_MODEL_MAX_ATTEMPTS": "3",
                     "SOVEREIGN_MODEL_TOTAL_DEADLINE_SECONDS": "1",
                     "SOVEREIGN_MODEL_RETRY_BASE_SECONDS": "4"},
            clock=clock,
            sleeper=lambda delay: (waits.append(delay), clock.advance(delay)),
            random_source=lambda: 1.0,
        )
        router.candidates = [ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"), client)]
        with self.assertRaises(ModelRoutingError):
            router.invoke([], tools=[])
        self.assertEqual(client.bound.calls, 1)
        self.assertEqual(waits, [])

    def test_stream_retries_only_before_first_chunk(self):
        clock = FakeClock()
        waits = []
        client = SequenceStreamClient([FakeError("rate limit"), ["recovered"]])
        router = ModelRouter(
            environ={"SOVEREIGN_MODEL_MAX_ATTEMPTS": "3"},
            clock=clock,
            sleeper=lambda delay: (waits.append(delay), clock.advance(delay)),
            random_source=lambda: 1.0,
        )
        router.candidates = [ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"), client)]
        chunks = list(router.stream([]))
        self.assertEqual([item[0] for item in chunks], ["recovered"])
        self.assertEqual(client.calls, 2)
        self.assertEqual(waits, [0.5])

    def test_quota_errors_are_classified(self):
        self.assertTrue(is_capacity_error(FakeError("quota")))
        self.assertTrue(is_capacity_error(RuntimeError("rate limit exceeded")))
        self.assertTrue(is_capacity_error(RuntimeError("maximum context length exceeded")))
        self.assertFalse(is_capacity_error(ValueError("invalid prompt structure")))

    def test_authentication_and_malformed_request_errors_are_not_capacity(self):
        class HttpError(Exception):
            def __init__(self, status_code, message):
                super().__init__(message)
                self.status_code = status_code

        self.assertFalse(is_capacity_error(HttpError(401, "invalid API key")))
        self.assertFalse(is_capacity_error(HttpError(403, "permission denied")))
        self.assertFalse(is_capacity_error(HttpError(400, "invalid request schema")))
        self.assertFalse(is_capacity_error(HttpError(404, "route not found")))
        self.assertTrue(is_capacity_error(HttpError(404, "model not found")))
        self.assertTrue(is_capacity_error(HttpError(429, "rate limited")))
        self.assertTrue(is_capacity_error(HttpError(503, "service unavailable")))

    def test_interrupted_stream_only_cools_the_failed_model_not_its_provider(self):
        clock = FakeClock()
        router = ModelRouter(environ={}, clock=clock)
        router.candidates = [
            ModelCandidate(
                ModelInfo("Provider A", "interrupted-model", "cloud"),
                FakeStreamClient(["partial answer", RuntimeError(
                    "stream ended before completion event"
                )]),
            ),
            ModelCandidate(
                ModelInfo("Provider A", "healthy-sibling", "cloud"),
                FakeStreamClient([" continued answer"]),
            ),
        ]
        chunks = list(router.stream([]))
        self.assertEqual(
            "".join(item if isinstance(item, str) else getattr(item, "content", "")
                    for item, _, _ in chunks),
            "partial answer continued answer",
        )
        health = router.health_snapshot()
        self.assertEqual(health[0]["status"], "cooldown")
        self.assertEqual(health[1]["status"], "ready")
        self.assertTrue(health[0]["cooldown_reason"].startswith("model cooldown"))
        self.assertEqual(router._provider_cooldowns, {})
        clock.advance(8.1)
        self.assertTrue(router._eligible(router.candidates[0])[0])

    def test_model_specific_failure_does_not_cool_down_entire_provider(self):
        class HttpError(Exception):
            status_code = 404

        clock = FakeClock()
        router = ModelRouter(environ={}, clock=clock)
        router.candidates = [
            candidate("Provider A", "missing-model", HttpError("model not found")),
            candidate("Provider A", "working-model", "fallback on same provider"),
        ]
        result, info, index = router.invoke([], tools=[])
        self.assertEqual(result, "fallback on same provider")
        self.assertEqual(info.model, "working-model")
        self.assertEqual(index, 1)
        self.assertEqual(router.health_snapshot()[0]["status"], "cooldown")
        self.assertNotEqual(router.health_snapshot()[1]["status"], "cooldown")

    def test_active_model_tracks_successful_candidate(self):
        router = ModelRouter(environ={})
        router.candidates = [
            candidate("Provider A", "model-a", FakeError("429 rate limit")),
            candidate("Provider B", "model-b", "fallback reply"),
        ]
        self.assertEqual(router.active_index, 0)
        result, info, index = router.invoke([], tools=[])
        self.assertEqual(info.provider, "Provider B")
        self.assertEqual(index, 1)
        self.assertEqual(router.active_index, 1)
        self.assertTrue(router.health_snapshot()[1]["active"])

    def test_fallback_ranking_learns_from_observed_candidate_reliability(self):
        router = ModelRouter(environ={})
        router.candidates = [
            candidate("Primary", "primary", FakeError("429 rate limit")),
            candidate("Provider B", "less-reliable", "wrong fallback"),
            candidate("Provider C", "reliable", "best fallback"),
        ]
        key_b = router._cooldown_key(router.candidates[1])
        key_c = router._cooldown_key(router.candidates[2])
        router._candidate_successes[key_b] = 1
        router._candidate_failures[key_b] = 4
        router._candidate_successes[key_c] = 5
        result, info, index = router.invoke([], tools=[])
        self.assertEqual(result, "best fallback")
        self.assertEqual(info.provider, "Provider C")
        self.assertEqual(index, 2)
        self.assertEqual(router.active_index, 2)
        self.assertEqual(router.preferred_index, 0)

    def test_falls_back_after_rate_limit(self):
        router = ModelRouter(environ={})
        router.candidates = [candidate("Provider A", "model-a", FakeError("rate limit")),
                             candidate("Provider B", "model-b", "reply from fallback")]
        result, info, index = router.invoke([], tools=[])
        self.assertEqual(result, "reply from fallback")
        self.assertEqual(info.provider, "Provider B")
        self.assertEqual(index, 1)

    def test_provider_cooldown_is_remembered_across_requests(self):
        clock = FakeClock()
        router = ModelRouter(environ={}, clock=clock)
        router.candidates = [candidate("Provider A", "model-a", FakeError("429")),
                             candidate("Provider B", "model-b", "fallback")]
        router.invoke([], tools=[])
        router.candidates[1] = candidate("Provider B", "model-b", "fallback again")
        result, info, index = router.invoke([], tools=[])
        self.assertEqual(info.provider, "Provider B")
        self.assertEqual(index, 1)
        self.assertEqual(result, "fallback again")
        self.assertEqual(router.health_snapshot()[0]["status"], "cooldown")

    def test_provider_returns_after_cooldown(self):
        clock = FakeClock()
        router = ModelRouter(environ={}, clock=clock)
        router.candidates = [candidate("Provider A", "model-a", FakeError("429")),
                             candidate("Provider B", "model-b", "fallback")]
        router.invoke([], tools=[])
        clock.advance(61)
        router.candidates[0] = candidate("Provider A", "model-a", "primary recovered")
        result, info, index = router.invoke([], tools=[])
        self.assertEqual(result, "primary recovered")
        self.assertEqual(info.provider, "Provider A")
        self.assertEqual(index, 0)
        self.assertEqual(router.active_index, 0)
        self.assertEqual(router.preferred_index, 0)

    def test_start_index_does_not_retry_exhausted_primary(self):
        router = ModelRouter(environ={})
        router.candidates = [candidate("A", "a", "wrong"),
                             ModelCandidate(ModelInfo("B", "b", "local"), FakeClient("local reply"))]
        result, info, index = router.invoke([], tools=[], start_index=1)
        self.assertEqual(result, "local reply")
        self.assertEqual(info.runtime, "local")
        self.assertEqual(index, 1)

    def test_all_quota_failures_report_no_paid_fallback(self):
        router = ModelRouter(environ={})
        router.candidates = [candidate("A", "a", FakeError("429")),
                             candidate("B", "b", FakeError("429"))]
        with self.assertRaises(ModelRoutingError) as caught:
            router.invoke([], tools=[])
        self.assertTrue(caught.exception.premium_required)
        self.assertIn("did not make a paid request", str(caught.exception))

    def test_groq_keeps_qwen_and_adds_free_open_weight_fallbacks(self):
        module = ModuleType("langchain_groq")

        class StubChatGroq(FakeClient):
            def __init__(self, **kwargs):
                super().__init__("stub response")
                self.kwargs = kwargs

        module.ChatGroq = StubChatGroq
        with patch.dict("sys.modules", {"langchain_groq": module}):
            router = ModelRouter(environ={
                "GROQ_API_KEY": "test-key",
                "GROQ_MODEL": "qwen/qwen3.8-27b",
                "GROQ_FALLBACK_MODELS": "llama-3.3-70b-versatile",
                "SOVEREIGN_MODEL_ORDER": "groq",
            })
        models = [item.info.model for item in router.candidates]
        self.assertEqual(models[:3], [
            "qwen/qwen3.8-27b",
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
        ])
        self.assertIn("openai/gpt-oss-120b", models)
        self.assertIn("openai/gpt-oss-20b", models)
        self.assertNotIn("llama-3.3-70b-versatile", models)

    def test_openrouter_adds_current_free_models_and_preserves_custom_fallbacks(self):
        router = ModelRouter(environ={})
        router.env = {
            "OPENROUTER_API_KEY": "test-key",
            "OPENROUTER_FALLBACK_MODELS": "custom/model:free",
            "SOVEREIGN_MODEL_ORDER": "openrouter",
        }
        with patch.object(router, "_openai_compatible", return_value=FakeClient("stub")):
            router.candidates = router._build_candidates()
        models = [item.info.model for item in router.candidates]
        for model in (
            "openrouter/free",
            "nvidia/nemotron-3.5-super-vl:free",
            "nvidia/nemotron-3-ultra-550b-a55b:free",
            "nvidia/nemotron-3.5-lightning:free",
            "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
            "z-ai/glm-5.3:free",
            "google/gemma-4-26b-a4b-it:free",
            "google/gemma-4-31b-it:free",
            "recursive/flint-v1.1:free",
            "custom/model:free",
        ):
            self.assertIn(model, models)

    def test_groq_model_specific_rate_limit_does_not_disable_same_provider_fallback(self):
        router = ModelRouter(environ={})
        router.candidates = [
            candidate("Groq", "qwen/qwen3.8-27b", FakeError("429 rate limit")),
            candidate("Groq", "openai/gpt-oss-120b", "Groq fallback response"),
        ]
        result, info, index = router.invoke([], tools=[])
        self.assertEqual(result, "Groq fallback response")
        self.assertEqual(info.model, "openai/gpt-oss-120b")
        health = router.health_snapshot()
        self.assertEqual(health[0]["status"], "cooldown")
        self.assertNotEqual(health[1]["status"], "cooldown")

    def test_compatible_provider_configuration_is_opt_in(self):
        router = ModelRouter(environ={
            "MISTRAL_API_KEY": "test-key",
            "SOVEREIGN_MODEL_ORDER": "mistral",
        })
        self.assertEqual(router.candidates, [])
        self.assertTrue(any("disabled" in warning for warning in router.configuration_warnings))



    def test_open_source_local_runtime_endpoints_register_as_local(self):
        router = ModelRouter(environ={
            "LLAMACPP_MODEL": "qwen-small-q4",
            "LOCALAI_MODEL": "llama-small-q4",
            "VLLM_MODEL": "mistral-small",
            "SOVEREIGN_MODEL_ORDER": "llamacpp,localai,vllm",
        })
        with patch.object(router, "_openai_compatible", return_value=FakeClient("local")) as factory:
            router.candidates = router._build_candidates()
        self.assertEqual(
            [item.info.provider for item in router.candidates],
            ["llama.cpp", "LocalAI", "vLLM"],
        )
        self.assertTrue(all(item.info.runtime == "local" for item in router.candidates))
        self.assertEqual(factory.call_count, 3)

    def test_remote_endpoint_is_never_mislabeled_as_local(self):
        router = ModelRouter(environ={
            "LLAMACPP_MODEL": "remote-model",
            "LLAMACPP_BASE_URL": "https://models.example/v1",
            "SOVEREIGN_MODEL_ORDER": "llamacpp",
        })
        with patch.object(router, "_openai_compatible", return_value=FakeClient("must not register")) as factory:
            router.candidates = router._build_candidates()
        self.assertEqual(router.candidates, [])
        self.assertEqual(factory.call_count, 0)
        self.assertTrue(any("not loopback" in warning for warning in router.configuration_warnings))

    def test_candidate_allowlist_prevents_qwen_fallback(self):
        router = ModelRouter(environ={})
        router.candidates = [
            candidate("Groq", "qwen/qwen3.8-27b", "must not run"),
            candidate("Provider B", "safe-model", "approved candidate"),
            candidate("Provider C", "other-model", "must not run either"),
        ]
        result, info, index = router.invoke([], tools=[], candidate_indices=[1])
        self.assertEqual(result, "approved candidate")
        self.assertEqual(info.model, "safe-model")
        self.assertEqual(index, 1)

    def test_capacity_failover_uses_only_permitted_candidates(self):
        router = ModelRouter(environ={})
        router.max_attempts = 1
        router.candidates = [
            candidate("Provider A", "primary", FakeError("quota exhausted")),
            candidate("Provider B", "approved-backup", "backup response"),
            candidate("Provider C", "unselected", "must not run"),
        ]
        result, info, index = router.invoke(
            [], tools=[], candidate_indices=[0, 1]
        )
        self.assertEqual(result, "backup response")
        self.assertEqual(info.model, "approved-backup")
        self.assertEqual(index, 1)

    def test_empty_candidate_allowlist_fails_closed(self):
        router = ModelRouter(environ={})
        router.candidates = [candidate("Groq", "qwen/qwen3.8-27b", "must not run")]
        with self.assertRaises(ModelRoutingError):
            router.invoke([], candidate_indices=[])


    def test_health_requires_recent_success_before_reporting_ready(self):
        clock = FakeClock()
        router = ModelRouter(environ={}, clock=clock)
        router.candidates = [candidate("Provider A", "model-a", "ready reply")]
        self.assertEqual(router.health_snapshot()[0]["status"], "configured")
        router.invoke([], tools=[])
        self.assertEqual(router.health_snapshot()[0]["status"], "ready")
        self.assertEqual(router.health_snapshot()[0]["last_success_seconds_ago"], 0)
        clock.advance(301)
        self.assertEqual(router.health_snapshot()[0]["status"], "stale")

    def test_health_readiness_is_specific_to_each_model_not_provider(self):
        router = ModelRouter(environ={}, clock=FakeClock())
        router.candidates = [
            candidate("Provider A", "model-a", "successful response"),
            candidate("Provider A", "model-b", "not yet tested"),
        ]
        router.invoke([], tools=[], start_index=0)
        health = router.health_snapshot()
        self.assertEqual(health[0]["status"], "ready")
        self.assertEqual(health[0]["successes"], 1)
        self.assertEqual(health[1]["status"], "configured")
        self.assertEqual(health[1]["successes"], 0)

    def test_health_reports_confirmed_connection_failure_as_offline(self):
        router = ModelRouter(
            environ={"SOVEREIGN_MODEL_MAX_ATTEMPTS": "1"},
            clock=FakeClock(),
        )
        router.candidates = [
            candidate("Local Ollama", "llama3", ConnectionError("connection refused"))
        ]
        with self.assertRaises(ModelRoutingError):
            router.invoke([], tools=[])
        self.assertEqual(router.health_snapshot()[0]["status"], "offline")
        self.assertGreater(router.health_snapshot()[0]["offline_seconds_remaining"], 0)

    def test_stream_yields_incremental_chunks_from_configured_candidate(self):
        router = ModelRouter(environ={})
        router.candidates = [
            ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"),
                           FakeStreamClient(["Hel", "lo"])),
        ]
        chunks = list(router.stream([], max_tokens=64))
        self.assertEqual([item[0] for item in chunks], ["Hel", "lo"])
        self.assertTrue(all(item[1].provider == "Provider A" and item[2] == 0
                            for item in chunks))
        self.assertEqual(router.health_snapshot()[0]["successes"], 1)

    def test_stream_fails_over_only_before_first_chunk(self):
        router = ModelRouter(environ={})
        router.candidates = [
            ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"),
                           FakeStreamClient(FakeError("rate limit"))),
            ModelCandidate(ModelInfo("Provider B", "model-b", "local"),
                           FakeStreamClient(["fallback"])),
        ]
        chunks = list(router.stream([]))
        self.assertEqual([item[0] for item in chunks], ["fallback"])
        self.assertEqual(chunks[0][1].provider, "Provider B")

    def test_stream_fails_over_when_candidate_returns_no_text(self):
        router = ModelRouter(environ={})
        router.candidates = [
            ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"),
                           FakeStreamClient([])),
            ModelCandidate(ModelInfo("Provider B", "model-b", "local"),
                           FakeStreamClient(["fallback text"])),
        ]
        chunks = list(router.stream([]))
        self.assertEqual([item[0] for item in chunks], ["fallback text"])
        self.assertEqual(chunks[0][1].provider, "Provider B")
        self.assertEqual(router.health_snapshot()[0]["status"], "cooldown")

    def test_stream_fails_over_on_completion_event_truncation_and_preserves_partial_context(self):
        router = ModelRouter(environ={})
        fallback = SequenceStreamClient([[" continued safely"]])
        router.candidates = [
            ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"),
                           FakeStreamClient(["partial answer", FakeError("stream ended before completion event")])),
            ModelCandidate(ModelInfo("Provider B", "model-b", "local"), fallback),
        ]
        chunks = list(router.stream([]))
        self.assertEqual([item[0] for item in chunks], ["partial answer", " continued safely"])
        self.assertEqual(chunks[-1][1].provider, "Provider B")
        self.assertIn("partial answer", fallback.received_messages[0][-2].content)
        self.assertIn("Continue it from its final words", fallback.received_messages[0][-1].content)

    def test_stream_continues_partial_answer_on_next_model_with_context(self):
        router = ModelRouter(environ={})
        fallback = SequenceStreamClient([[" continued"]])
        router.candidates = [
            ModelCandidate(ModelInfo("Provider A", "model-a", "cloud"),
                           FakeStreamClient(["partial", FakeError("rate limit")])),
            ModelCandidate(ModelInfo("Provider B", "model-b", "local"), fallback),
        ]
        chunks = list(router.stream([]))
        self.assertEqual([item[0] for item in chunks], ["partial", " continued"])
        self.assertEqual(chunks[-1][1].provider, "Provider B")
        self.assertEqual(router.health_snapshot()[1]["successes"], 1)
        self.assertEqual(fallback.calls, 1)
        messages = fallback.received_messages[0]
        self.assertEqual(messages[-2].content, "partial")
        self.assertIn("Continue it from its final words", messages[-1].content)

if __name__ == "__main__":
    unittest.main()
