"""
LLM Configuration with Mistral API Key & Model Rotation
"""

import os
import logging
from typing import Optional, List, Dict, Any
from pathlib import Path
from dotenv import load_dotenv
import random

# Load .env from backend folder
load_dotenv(dotenv_path=Path(__file__).resolve().parent.parent / ".env")

logger = logging.getLogger(__name__)

# Disable CrewAI telemetry/tracing before any crewai import to avoid outbound API calls
os.environ.setdefault("OTEL_SDK_DISABLED", "true")
os.environ.setdefault("CREWAI_TRACING_ENABLED", "false")
os.environ.setdefault("CREWAI_TELEMETRY_OPT_OUT", "true")

os.environ["LITELLM_LOG"] = os.getenv("LITELLM_LOG", "ERROR")
logging.getLogger("LiteLLM").setLevel(logging.ERROR)

# ─── LLM Configuration ────────────────────────────────────────────────────────

# Collect all available Mistral API keys
_mistral_keys: List[str] = []
_primary_mistral_key = os.getenv("MISTRAL_API_KEY", "").strip()
if _primary_mistral_key:
    _mistral_keys.append(_primary_mistral_key)
    os.environ["MISTRAL_API_KEY"] = _primary_mistral_key

for i in range(1, 10):  # Check for MISTRAL_API_KEY_1 through MISTRAL_API_KEY_9
    key = os.getenv(f"MISTRAL_API_KEY_{i}", "").strip()
    if key and key not in _mistral_keys:
        _mistral_keys.append(key)

MISTRAL_API_KEYS = _mistral_keys if _mistral_keys else []
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()

# Format model name with mistral/ prefix for LiteLLM/CrewAI
_raw_model = os.getenv("MISTRAL_MODEL", "mistral-small-latest").strip()
_formatted_primary_model = f"mistral/{_raw_model}" if not _raw_model.startswith("mistral/") else _raw_model

MISTRAL_MODELS = [
    _formatted_primary_model,
]

# Track rotation state
_api_key_index = 0
_model_index = 0

def get_next_api_key() -> Optional[str]:
    """Get next API key in rotation"""
    global _api_key_index
    if not MISTRAL_API_KEYS:
        return OPENAI_API_KEY if OPENAI_API_KEY else None
    _api_key_index = (_api_key_index + 1) % len(MISTRAL_API_KEYS)
    return MISTRAL_API_KEYS[_api_key_index]

def get_current_api_key() -> Optional[str]:
    """Get current API key without rotating"""
    if not MISTRAL_API_KEYS:
        return OPENAI_API_KEY if OPENAI_API_KEY else None
    return MISTRAL_API_KEYS[_api_key_index]

def get_next_model() -> str:
    """Get next model in rotation"""
    global _model_index
    _model_index = (_model_index + 1) % len(MISTRAL_MODELS)
    return MISTRAL_MODELS[_model_index]

def get_current_model() -> str:
    """Get current model without rotating"""
    return MISTRAL_MODELS[_model_index]

def get_random_api_key() -> Optional[str]:
    """Get random API key"""
    if not MISTRAL_API_KEYS:
        return OPENAI_API_KEY if OPENAI_API_KEY else None
    return random.choice(MISTRAL_API_KEYS)

def get_random_model() -> str:
    """Get random model"""
    return random.choice(MISTRAL_MODELS)

def get_llm_config() -> Dict[str, Any]:
    """Get current LLM configuration"""
    return {
        "provider": "mistral" if MISTRAL_API_KEYS else ("openai" if OPENAI_API_KEY else "none"),
        "api_keys_count": len(MISTRAL_API_KEYS),
        "models": MISTRAL_MODELS,
        "current_model": get_current_model(),
        "current_api_key_index": _api_key_index,
        "raw_model": _raw_model,
    }

def get_rotation_info() -> Dict[str, Any]:
    """Get LLM rotation info for status endpoint"""
    unique_models = list(dict.fromkeys(MISTRAL_MODELS))   # deduplicated
    return {
        "mistral_keys_available": len(MISTRAL_API_KEYS),
        "mistral_models": unique_models,
        "mistral_total_slots": len(MISTRAL_API_KEYS) * len(unique_models),
        "current_model": get_current_model(),
        "current_api_key_index": _api_key_index,
        "tavily_available": bool(TAVILY_API_KEY),
        # Backwards-compatible aliases
        "groq_keys_available": len(MISTRAL_API_KEYS),
        "groq_models": unique_models,
        "groq_total_slots": len(MISTRAL_API_KEYS) * len(unique_models),
    }

def get_llm_with_fallback(temperature: float = 0.7):
    """Get LLM instance with fallback - uses current (non-rotating) API key"""
    from crewai import LLM
    
    if not MISTRAL_API_KEYS and not OPENAI_API_KEY:
        logger.warning("No LLM API keys configured, using default LLM")
    
    api_key = get_current_api_key()
    model = get_current_model()
    
    if MISTRAL_API_KEYS:
        logger.debug(f"Initializing Mistral LLM with model: {model} (key index: {_api_key_index})")
        return LLM(model=model, api_key=api_key, temperature=temperature, max_tokens=16384)
    elif OPENAI_API_KEY:
        logger.debug("Initializing OpenAI LLM fallback")
        return LLM(model="gpt-4", api_key=api_key, temperature=temperature, max_tokens=16384)
    else:
        logger.warning("No LLM API keys configured, using default LLM")
        return LLM(model=model, temperature=temperature, max_tokens=16384)

def get_fresh_llm(temperature: float = 0.7, rotate: bool = True):
    """Get fresh LLM instance with API key and model rotation
    
    Args:
        temperature: Temperature for LLM
        rotate: If True, rotates both API key and model. If False, uses random selection.
    """
    from crewai import LLM
    
    if not MISTRAL_API_KEYS and not OPENAI_API_KEY:
        logger.warning("No LLM API keys configured, using default LLM")
    
    if rotate:
        api_key = get_next_api_key()
        model = get_next_model()
        logger.info(f"Using Mistral model: {model} (key index: {_api_key_index})")
    else:
        api_key = get_random_api_key()
        model = get_random_model()
        logger.info(f"Random Mistral model: {model}")
    
    if MISTRAL_API_KEYS:
        logger.debug(f"Initializing fresh Mistral LLM with model: {model} (key index: {_api_key_index})")
        return LLM(model=model, api_key=api_key, temperature=temperature, max_tokens=16384)
    elif OPENAI_API_KEY:
        logger.debug("Initializing fresh OpenAI LLM fallback")
        return LLM(model="gpt-4", api_key=api_key, temperature=temperature, max_tokens=16384)
    else:
        logger.warning("No LLM API keys configured, using default LLM")
        return LLM(model=model, temperature=temperature, max_tokens=16384)

def get_tavily_key() -> Optional[str]:
    """Get Tavily API key"""
    return TAVILY_API_KEY if TAVILY_API_KEY else None

