"""
Test Mimo API to check supported parameters.

Tests:
1. Basic completion
2. reasoning_effort parameter
3. extra_body for thinking
"""

import os
from dotenv import load_dotenv
import litellm

load_dotenv()

MODEL = os.getenv("MIMO_MODEL", "xiaomi_mimo/mimo-v2.5")
API_KEY = os.getenv("MIMO_API_KEY")
BASE_URL = os.getenv("MIMO_BASE_URL")

print(f"Model: {MODEL}")
print(f"Base URL: {BASE_URL}")
print("-" * 50)


def test_basic():
    """Test basic completion."""
    print("\n1. Testing basic completion...")
    try:
        response = litellm.completion(
            model=MODEL,
            api_key=API_KEY,
            base_url=BASE_URL,
            messages=[{"role": "user", "content": "Say hello in one word."}],
            max_tokens=10,
        )
        print(f"   [OK] Success: {response.choices[0].message.content}")
        return True
    except Exception as e:
        print(f"   [FAIL] Failed: {e}")
        return False


def test_reasoning_effort():
    """Test reasoning_effort parameter."""
    print("\n2. Testing reasoning_effort...")
    try:
        response = litellm.completion(
            model=MODEL,
            api_key=API_KEY,
            base_url=BASE_URL,
            messages=[{"role": "user", "content": "Say hello in one word."}],
            max_tokens=10,
            reasoning_effort="low",
        )
        print(f"   [OK] Success: {response.choices[0].message.content}")
        return True
    except Exception as e:
        print(f"   [FAIL] Failed: {type(e).__name__}: {e}")
        return False


def test_reasoning_effort_drop():
    """Test reasoning_effort with drop_params=True."""
    print("\n3. Testing reasoning_effort with drop_params=True...")
    try:
        litellm.drop_params = True
        response = litellm.completion(
            model=MODEL,
            api_key=API_KEY,
            base_url=BASE_URL,
            messages=[{"role": "user", "content": "Say hello in one word."}],
            max_tokens=10,
            reasoning_effort="low",
        )
        print(f"   [OK] Success: {response.choices[0].message.content}")
        litellm.drop_params = False
        return True
    except Exception as e:
        print(f"   [FAIL] Failed: {type(e).__name__}: {e}")
        litellm.drop_params = False
        return False


def test_extra_body():
    """Test extra_body for thinking."""
    print("\n4. Testing extra_body for thinking...")
    try:
        response = litellm.completion(
            model=MODEL,
            api_key=API_KEY,
            base_url=BASE_URL,
            messages=[{"role": "user", "content": "Say hello in one word."}],
            max_tokens=10,
            extra_body={"enable_thinking": True},
        )
        print(f"   [OK] Success: {response.choices[0].message.content}")
        return True
    except Exception as e:
        print(f"   [FAIL] Failed: {type(e).__name__}: {e}")
        return False


def test_extra_body_drop():
    """Test extra_body with drop_params=True."""
    print("\n5. Testing extra_body with drop_params=True...")
    try:
        litellm.drop_params = True
        response = litellm.completion(
            model=MODEL,
            api_key=API_KEY,
            base_url=BASE_URL,
            messages=[{"role": "user", "content": "Say hello in one word."}],
            max_tokens=10,
            extra_body={"enable_thinking": True},
        )
        print(f"   [OK] Success: {response.choices[0].message.content}")
        litellm.drop_params = False
        return True
    except Exception as e:
        print(f"   [FAIL] Failed: {type(e).__name__}: {e}")
        litellm.drop_params = False
        return False


if __name__ == "__main__":
    results = {
        "basic": test_basic(),
        "reasoning_effort": test_reasoning_effort(),
        "reasoning_effort_drop": test_reasoning_effort_drop(),
        "extra_body": test_extra_body(),
        "extra_body_drop": test_extra_body_drop(),
    }

    print("\n" + "=" * 50)
    print("SUMMARY:")
    for test, passed in results.items():
        status = "[OK] PASS" if passed else "[FAIL] FAIL"
        print(f"  {test}: {status}")
