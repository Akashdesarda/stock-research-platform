from agno.models.base import Model
from headroom import HeadroomConfig, HeadroomMode
from headroom.integrations.agno import HeadroomAgnoModel
from stocksense.config import get_settings


class FixedHeadroomAgnoModel(HeadroomAgnoModel):
    def parse_tool_calls(self, *args, **kwargs):
        # getting the tool call parsing method which Headroom agno was missing
        parse = getattr(self.wrapped_model, "parse_tool_calls", None)
        if callable(parse):
            # running the tool call method as fix which headroom was not able to run
            return parse(*args, **kwargs)
        return super().parse_tool_calls(*args, **kwargs)


def _apply_prompt_cache(provider: str, kwargs: dict, *, cache_key: str | None) -> dict:
    """Turn on provider prompt caching without changing the system prompt.

    Anthropic caches only when a cache breakpoint is set. OpenAI caches a
    repeated prefix automatically; a stable cache key keeps a session on the
    same cache. Other providers here have no equivalent request flag.
    """
    if provider == "anthropic":
        kwargs.setdefault("cache_system_prompt", True)
        kwargs.setdefault("cache_tools", True)
        # One-hour TTL. The system prompt and tool list are identical across turns.
        kwargs.setdefault("extended_cache_time", True)
    elif provider == "openai":
        extra_body = dict(kwargs.get("extra_body") or {})
        extra_body.setdefault("prompt_cache_key", cache_key or "stocksense")
        kwargs["extra_body"] = extra_body
    return kwargs


def get_model(
    model_name: str, api_key: str, base_url: str | None = None, **kwargs
) -> Model:
    """
    Creates an Agno model object based on the provider and model name.
    Expects model_name in the format 'provider:model_id'
    (e.g., 'groq:gpt-oss-120b').
    """
    if ":" not in model_name:
        raise ValueError(
            "No provider name given in model_name. E.G. --> groq:gpt-oss-120b"
        )

    provider, actual_model_id = model_name.split(":", 1)
    provider = provider.lower()
    # Provider prompt caches only the stable prefix. Callers opt in; the flags
    # differ by provider and must not be forwarded as generic model kwargs.
    if kwargs.pop("prompt_cache", False):
        kwargs = _apply_prompt_cache(
            provider, kwargs, cache_key=kwargs.pop("prompt_cache_key", None)
        )
    else:
        kwargs.pop("prompt_cache_key", None)

    from agno.models.anthropic import Claude
    from agno.models.google import Gemini
    from agno.models.groq import Groq
    from agno.models.nvidia import Nvidia
    from agno.models.openai import OpenAIChat, OpenAILike
    from agno.models.openrouter import OpenRouter
    from agno.models.sarvam import Sarvam

    provider_to_constructor = {
        "openai": OpenAIChat,
        "groq": Groq,
        "anthropic": Claude,
        "google": Gemini,
        "openrouter": OpenRouter,
        "sarvam": Sarvam,
        "nvidia": Nvidia,
    }

    constructor = provider_to_constructor.get(provider)
    if constructor is not None:
        return FixedHeadroomAgnoModel(
            name=model_name,
            wrapped_model=constructor(id=actual_model_id, api_key=api_key, **kwargs),
            headroom_config=HeadroomConfig(default_mode=HeadroomMode.OPTIMIZE),
        )

    # Fallback to OpenAI-compatible for unknown providers if base_url is present
    if base_url:
        return FixedHeadroomAgnoModel(
            name=model_name,
            wrapped_model=OpenAILike(
                id=actual_model_id, api_key=api_key, base_url=base_url, **kwargs
            ),
            headroom_config=HeadroomConfig(default_mode=HeadroomMode.OPTIMIZE),
        )

    raise ValueError(
        f"Unsupported provider '{provider}'. "
        f"If it is OpenAI-compatible, please provide a base_url."
    )


def resolve_model(
    default_setting: str,
    override: str | None = None,
) -> Model:
    settings = get_settings()
    model_name = override or getattr(settings.ai, default_setting)

    return get_model(
        model_name=model_name,
        api_key=settings.get_model_api_keys(model_name),
        base_url=settings.get_model_base_url(model_name),
        prompt_cache=True,
        prompt_cache_key=default_setting,
    )
