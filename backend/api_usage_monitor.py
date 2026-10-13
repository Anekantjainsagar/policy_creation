#!/usr/bin/env python
"""
API Usage Monitor
Retrieves usage information, rate limits, and token statistics for all configured APIs (Mistral, OpenAI, Tavily).
Helps diagnose API restriction issues.
"""

import os
import sys
import json
from datetime import datetime, timedelta
from pathlib import Path
from dotenv import load_dotenv
from typing import Dict, Any, Optional
import httpx

if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Load .env
load_dotenv(dotenv_path=Path(__file__).resolve().parent / ".env")

# ─── Color output for terminal ────────────────────────────────────────────────
class Colors:
    GREEN = '\033[92m'
    RED = '\033[91m'
    YELLOW = '\033[93m'
    BLUE = '\033[94m'
    CYAN = '\033[96m'
    RESET = '\033[0m'
    BOLD = '\033[1m'

def print_section(title: str):
    print(f"\n{Colors.BOLD}{Colors.CYAN}{'='*70}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.CYAN}{title.center(70)}{Colors.RESET}")
    print(f"{Colors.BOLD}{Colors.CYAN}{'='*70}{Colors.RESET}\n")

def print_success(msg: str):
    print(f"{Colors.GREEN}✓{Colors.RESET} {msg}")

def print_error(msg: str):
    print(f"{Colors.RED}✗{Colors.RESET} {msg}")

def print_warning(msg: str):
    print(f"{Colors.YELLOW}⚠{Colors.RESET} {msg}")

def print_info(msg: str):
    print(f"{Colors.BLUE}ℹ{Colors.RESET} {msg}")

# ─── MISTRAL API Usage ────────────────────────────────────────────────────────

def check_mistral_usage() -> Dict[str, Any]:
    """Check Mistral API usage and rate limits"""
    print_section("MISTRAL API USAGE")
    
    mistral_keys = []
    primary_key = os.getenv("MISTRAL_API_KEY", "").strip()
    if primary_key:
        mistral_keys.append(("MISTRAL_API_KEY (Primary)", primary_key))
    
    for i in range(1, 10):
        key = os.getenv(f"MISTRAL_API_KEY_{i}", "").strip()
        if key:
            mistral_keys.append((f"MISTRAL_API_KEY_{i}", key))
    
    if not mistral_keys:
        print_error("No Mistral API keys found in .env")
        return {"status": "error", "message": "No API keys configured"}
    
    print_info(f"Found {len(mistral_keys)} Mistral API key(s)")
    
    configured_model = os.getenv("MISTRAL_MODEL", "mistral-small-latest").strip()
    # Strip mistral/ prefix if present for direct HTTP calls to api.mistral.ai
    api_model = configured_model.replace("mistral/", "")
    print_info(f"Configured Mistral Model: {configured_model}")
    
    results = []
    
    for key_name, api_key in mistral_keys:
        print(f"\n{Colors.BOLD}Testing {key_name}...{Colors.RESET}")
        
        try:
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json"
            }
            
            with httpx.Client(timeout=10) as client:
                # 1. Test: Simple models list call
                print("  [1/3] Testing basic authentication...")
                response = client.get(
                    "https://api.mistral.ai/v1/models",
                    headers=headers,
                    timeout=10
                )
                
                print_info(f"Status Code: {response.status_code}")
                
                basic_auth_ok = False
                rate_limit_limit = None
                rate_limit_remaining = None
                rate_limit_reset = None
                models_available = 0
                
                if response.status_code == 200:
                    print_success("✓ Authentication successful")
                    basic_auth_ok = True
                    data = response.json()
                    models_available = len(data.get('data', []))
                    print_info(f"Available models: {models_available}")
                    
                    rate_limit_limit = response.headers.get("ratelimit-limit-req-minute") or response.headers.get("x-ratelimit-limit-requests")
                    rate_limit_remaining = response.headers.get("ratelimit-remaining-req-minute") or response.headers.get("x-ratelimit-remaining-requests")
                    
                    if rate_limit_limit:
                        print_info(f"Rate Limit (Requests): {rate_limit_remaining}/{rate_limit_limit}")
                
                elif response.status_code == 401:
                    print_error("Authentication failed (401)")
                    error_data = response.json() if response.text else {}
                    error_msg = error_data.get('message', 'Invalid API key')
                    print_error(f"Error: {error_msg}")
                    results.append({
                        "key": key_name,
                        "status": "invalid_key",
                        "error": error_msg
                    })
                    continue
                
                elif response.status_code == 429:
                    print_error("Rate limited on basic test (429)")
                    results.append({
                        "key": key_name,
                        "status": "rate_limited",
                        "error": "Rate limited on models endpoint"
                    })
                    continue
                
                else:
                    print_error(f"Unexpected status: {response.status_code}")
                    results.append({
                        "key": key_name,
                        "status": f"http_{response.status_code}",
                        "error": response.text[:200]
                    })
                    continue
                
                # 2. Test: Document generation simulation request
                if basic_auth_ok:
                    print(f"  [2/3] Testing inference with model '{api_model}'...")
                    test_payload = {
                        "model": api_model,
                        "messages": [
                            {"role": "system", "content": "You are a compliance policy assistant."},
                            {"role": "user", "content": "Write 2 policy requirements in JSON format."}
                        ],
                        "max_tokens": 500,
                        "temperature": 0.2
                    }
                    
                    heavy_request_ok = False
                    try:
                        heavy_response = client.post(
                            "https://api.mistral.ai/v1/chat/completions",
                            headers=headers,
                            json=test_payload,
                            timeout=25
                        )
                        
                        if heavy_response.status_code == 200:
                            print_success("✓ Inference test successful")
                            heavy_data = heavy_response.json()
                            content = heavy_data.get('choices', [{}])[0].get('message', {}).get('content', '')
                            print_info(f"Response snippet: {content[:100]}...")
                            heavy_request_ok = True
                        elif heavy_response.status_code == 429:
                            print_error("✗ Rate limited on inference test (429)")
                        else:
                            print_error(f"✗ Request failed with status {heavy_response.status_code}: {heavy_response.text[:150]}")
                    except Exception as e:
                        print_error(f"✗ Inference error: {str(e)}")
                    
                    # 3. Test: Sequential request
                    print("  [3/3] Testing rapid sequential request...")
                    multi_ok = True
                    try:
                        quick_response = client.post(
                            "https://api.mistral.ai/v1/chat/completions",
                            headers=headers,
                            json={"model": api_model, "messages": [{"role": "user", "content": "Hello"}], "max_tokens": 10},
                            timeout=15
                        )
                        if quick_response.status_code == 200:
                            print_success("  ✓ Sequential request successful")
                        else:
                            print_warning(f"  ⚠ Sequential request returned {quick_response.status_code}")
                            multi_ok = False
                    except Exception as e:
                        print_warning(f"  ⚠ Sequential request error: {str(e)[:50]}")
                        multi_ok = False
                    
                    results.append({
                        "key": key_name,
                        "status": "active",
                        "model": api_model,
                        "basic_auth": "ok",
                        "inference_test": "ok" if heavy_request_ok else "failed",
                        "sequential_test": "ok" if multi_ok else "failed",
                        "models_available": models_available
                    })
        
        except Exception as e:
            print_error(f"Connection error: {str(e)}")
            results.append({
                "key": key_name,
                "status": "connection_error",
                "error": str(e)
            })
    
    return {"keys_checked": len(mistral_keys), "results": results}

# ─── OpenAI API Usage ─────────────────────────────────────────────────────────

def check_openai_usage() -> Dict[str, Any]:
    """Check OpenAI API usage and rate limits"""
    print_section("OPENAI API USAGE")
    
    openai_key = os.getenv("OPENAI_API_KEY", "")
    
    if not openai_key:
        print_warning("No OpenAI API key found in .env")
        return {"status": "not_configured"}
    
    print_info(f"Found OpenAI API key: {openai_key[:10]}...")
    
    try:
        with httpx.Client(timeout=10) as client:
            headers = {
                "Authorization": f"Bearer {openai_key}",
                "Content-Type": "application/json"
            }
            
            response = client.get(
                "https://api.openai.com/v1/models",
                headers=headers
            )
            
            print_info(f"Status Code: {response.status_code}")
            
            if response.status_code == 200:
                print_success("✓ Authentication successful")
                data = response.json()
                print_info(f"Available models: {len(data.get('data', []))}")
                return {
                    "status": "active",
                    "models_available": len(data.get('data', []))
                }
            
            elif response.status_code == 401:
                print_error("Authentication failed (401)")
                error_data = response.json()
                return {"status": "invalid_key", "error": error_data}
            
            else:
                print_error(f"Unexpected status: {response.status_code}")
                return {"status": f"http_{response.status_code}", "response": response.text[:200]}
    
    except Exception as e:
        print_error(f"Connection error: {str(e)}")
        return {"status": "connection_error", "error": str(e)}

# ─── Tavily API Usage ─────────────────────────────────────────────────────────

def check_tavily_usage() -> Dict[str, Any]:
    """Check Tavily API usage and rate limits"""
    print_section("TAVILY API USAGE")
    
    tavily_key = os.getenv("TAVILY_API_KEY", "")
    
    if not tavily_key:
        print_warning("No Tavily API key found in .env")
        return {"status": "not_configured"}
    
    print_info(f"Found Tavily API key: {tavily_key[:10]}...")
    
    try:
        with httpx.Client(timeout=10) as client:
            payload = {
                "api_key": tavily_key,
                "query": "test",
                "max_results": 1,
            }
            
            response = client.post(
                "https://api.tavily.com/search",
                json=payload,
                timeout=10
            )
            
            print_info(f"Status Code: {response.status_code}")
            
            if response.status_code == 200:
                print_success("✓ Authentication successful")
                return {
                    "status": "active",
                    "search_api": "working"
                }
            
            elif response.status_code == 401:
                print_error("Authentication failed (401)")
                return {"status": "invalid_key"}
            
            elif response.status_code == 429:
                print_error("Rate limited (429)")
                return {"status": "rate_limited"}
            
            else:
                print_error(f"Unexpected status: {response.status_code}")
                return {"status": f"http_{response.status_code}", "response": response.text[:200]}
    
    except Exception as e:
        print_error(f"Connection error: {str(e)}")
        return {"status": "connection_error", "error": str(e)}

# ─── LiteLLM Metadata ─────────────────────────────────────────────────────────

def check_litellm_config() -> Dict[str, Any]:
    """Check LiteLLM configuration"""
    print_section("LITELLM / MISTRAL CONFIGURATION")
    
    try:
        from config.llm_config import (
            MISTRAL_API_KEYS,
            OPENAI_API_KEY,
            TAVILY_API_KEY,
            MISTRAL_MODELS,
            get_llm_config,
            get_rotation_info
        )
        
        print_info(f"Mistral API Keys: {len(MISTRAL_API_KEYS)} configured")
        print_info(f"OpenAI API Key: {'✓ Configured' if OPENAI_API_KEY else '✗ Not configured'}")
        print_info(f"Tavily API Key: {'✓ Configured' if TAVILY_API_KEY else '✗ Not configured'}")
        
        print_info(f"\nMistral Models Available:")
        unique_models = list(dict.fromkeys(MISTRAL_MODELS))
        for model in unique_models:
            print_info(f"  - {model}")
        
        config = get_llm_config()
        print_info(f"\nCurrent LLM Config: {json.dumps(config, indent=2)}")
        
        rotation_info = get_rotation_info()
        print_info(f"\nRotation Info: {json.dumps(rotation_info, indent=2)}")
        
        return {
            "mistral_keys": len(MISTRAL_API_KEYS),
            "openai_key": bool(OPENAI_API_KEY),
            "tavily_key": bool(TAVILY_API_KEY),
            "mistral_models": unique_models,
            "config": config,
            "rotation_info": rotation_info
        }
    
    except Exception as e:
        print_error(f"Failed to load LiteLLM config: {str(e)}")
        return {"status": "error", "error": str(e)}

# ─── Database Connection Check ───────────────────────────────────────────────

def check_database() -> Dict[str, Any]:
    """Check database connection and status"""
    print_section("DATABASE STATUS")
    
    try:
        from db.database import SessionLocal
        from sqlalchemy import text
        
        db = SessionLocal()
        result = db.execute(text("SELECT 1"))
        print_success("✓ Database connection successful")
        
        from db.models import Base
        print_info(f"ORM Models: {len(Base.registry.mappers)} mapped")
        
        from db.models import User, Organization, Session as DBSession
        user_count = db.query(User).count()
        org_count = db.query(Organization).count()
        session_count = db.query(DBSession).count()
        
        print_info(f"Users: {user_count}")
        print_info(f"Organizations: {org_count}")
        print_info(f"Sessions: {session_count}")
        
        db.close()
        
        return {
            "status": "connected",
            "users": user_count,
            "organizations": org_count,
            "sessions": session_count
        }
    
    except Exception as e:
        print_error(f"Database error: {str(e)}")
        return {"status": "error", "error": str(e)}

# ─── Main Execution ──────────────────────────────────────────────────────────

def main():
    print(f"\n{Colors.BOLD}{Colors.CYAN}")
    print("╔" + "═"*68 + "╗")
    print("║" + "MISTRAL & API USAGE DIAGNOSTICS MONITOR".center(68) + "║")
    print("║" + f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}".center(68) + "║")
    print("╚" + "═"*68 + "╝")
    print(f"{Colors.RESET}\n")
    
    all_results = {}
    
    all_results["mistral"] = check_mistral_usage()
    all_results["openai"] = check_openai_usage()
    all_results["tavily"] = check_tavily_usage()
    all_results["litellm_config"] = check_litellm_config()
    all_results["database"] = check_database()
    
    print_section("SUMMARY & RECOMMENDATIONS")
    
    mistral_status = all_results["mistral"].get("results", [])
    active_mistral = sum(1 for r in mistral_status if r.get("status") == "active")
    invalid_mistral = sum(1 for r in mistral_status if r.get("status") == "invalid_key")
    
    print_info(f"Mistral Keys Summary:")
    print_info(f"  • Active: {active_mistral}")
    print_info(f"  • Invalid: {invalid_mistral}")
    
    if active_mistral > 0:
        print_success(f"✓ {active_mistral} Mistral API key(s) are active and ready for policy generation.")
    else:
        print_error("✗ No active Mistral API keys available. Check MISTRAL_API_KEY in .env.")
    
    output_file = Path(__file__).resolve().parent / "api_usage_report.json"
    with open(output_file, "w") as f:
        json.dump({
            "timestamp": datetime.now().isoformat(),
            "results": all_results
        }, f, indent=2)
    
    print_info(f"\nDetailed report saved to: {output_file}")
    
    return all_results

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print(f"\n{Colors.YELLOW}Interrupted by user{Colors.RESET}")
        sys.exit(0)
    except Exception as e:
        print(f"{Colors.RED}Fatal error: {str(e)}{Colors.RESET}")
        sys.exit(1)
