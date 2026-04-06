"""
AI Paraphrasing module for DocMorph.
Isolated logic - can be disabled without affecting other features.
Supports Gemini (GEMINI_API_KEY) or OpenAI (OPENAI_API_KEY).
"""

import os
import time
import logging

logger = logging.getLogger(__name__)
FRIENDLY_ERROR = "Temporary processing issue. Please try again."
MAX_RETRIES = 3
RETRY_DELAY_SEC = 1

# Maximum input text length (characters) - prevent abuse
MAX_TEXT_LENGTH = 15000

# Valid tone options
VALID_TONES = frozenset({
    'standard', 'fluency', 'humanize', 'formal', 'academic',
    'simple', 'creative', 'expand', 'shorten'
})

# Tone -> system prompt mapping (internal behavior)
TONE_PROMPTS = {
    'standard': (
        'Paraphrase the following text while preserving the exact same meaning. '
        'Use different words and sentence structures where possible, but keep the '
        'content and tone balanced and equivalent.'
    ),
    'fluency': (
        'Rewrite the following text to improve fluency and clarity. Make the language '
        'smoother and easier to read while preserving the original meaning. Fix any '
        'awkward phrasing or redundancy.'
    ),
    'humanize': (
        'Rewrite the following text in a natural, conversational, human-like way. '
        'Avoid robotic or overly formal language. Make it sound like a real person '
        'wrote it, while keeping the same meaning.'
    ),
    'formal': (
        'Rewrite the following text in a professional, business-appropriate tone. '
        'Use formal language, proper grammar, and polished phrasing suitable for '
        'official documents, reports, or professional communication.'
    ),
    'academic': (
        'Rewrite the following text in an academic, research-style tone. Use objective, '
        'precise language typical of scholarly writing. Maintain clarity and '
        'avoid informal expressions.'
    ),
    'simple': (
        'Rewrite the following text using simple, easy-to-understand language. Use '
        'short sentences and common words. Make it accessible to a general audience '
        'while preserving the core message.'
    ),
    'creative': (
        'Rewrite the following text in a creative, expressive, and engaging way. '
        'Use vivid language and varied sentence structures to make it more '
        'interesting and compelling while keeping the same meaning.'
    ),
    'expand': (
        'Expand the following text into a longer, more detailed version. Add relevant '
        'elaboration, examples, or clarification where appropriate. Preserve the '
        'original meaning and structure while making it more comprehensive.'
    ),
    'shorten': (
        'Condense the following text into a shorter, more concise version. Remove '
        'redundancy and unnecessary words while preserving the core meaning and '
        'key information.'
    ),
}


def call_ai(system_prompt: str, user_prompt: str) -> tuple[bool, str]:
    """
    Generic AI call using Gemini or OpenAI with retry. Used by paraphrase, AI generator, and summariser.
    Returns (success: bool, result_or_error: str). Never exposes internal errors to caller.
    """
    gemini_key = os.environ.get('GEMINI_API_KEY', '').strip()
    openai_key = os.environ.get('OPENAI_API_KEY', '').strip()
    if not gemini_key and not openai_key:
        return False, (
            'AI is not configured. Please set GEMINI_API_KEY or OPENAI_API_KEY in your .env file.'
        )

    last_error = None
    for attempt in range(MAX_RETRIES):
        try:
            if gemini_key:
                success, result = _paraphrase_with_gemini(gemini_key, system_prompt, user_prompt)
            else:
                success, result = _paraphrase_with_openai(openai_key, system_prompt, user_prompt)
            if success:
                return True, result
            last_error = result
        except Exception as e:
            logger.warning("AI call attempt %s failed: %s", attempt + 1, e, exc_info=True)
            last_error = str(e)
        if attempt < MAX_RETRIES - 1:
            time.sleep(RETRY_DELAY_SEC)
    return False, FRIENDLY_ERROR


def paraphrase_text(text: str, tone: str) -> tuple[bool, str]:
    """
    Paraphrase the given text using the specified tone.
    Returns (success: bool, result_or_error: str).
    Text is processed in memory only - nothing is stored.
    """
    text = (text or '').strip()
    if not text:
        return False, 'Please enter some text to paraphrase.'

    if len(text) > MAX_TEXT_LENGTH:
        return False, f'Text is too long. Maximum {MAX_TEXT_LENGTH:,} characters allowed.'

    tone = (tone or 'standard').lower().strip()
    if tone not in VALID_TONES:
        tone = 'standard'

    system_prompt = TONE_PROMPTS.get(tone, TONE_PROMPTS['standard'])
    user_prompt = f'Paraphrase the following text:\n\n{text}'
    return call_ai(system_prompt, user_prompt)


def _paraphrase_with_gemini(api_key: str, system_prompt: str, user_prompt: str) -> tuple[bool, str]:
    """Use Google Gemini API for paraphrasing."""
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=api_key)
        full_prompt = f"{system_prompt}\n\n{user_prompt}"
        response = client.models.generate_content(
            model='gemini-1.5-flash',
            contents=full_prompt,
            config=types.GenerateContentConfig(temperature=0.7, max_output_tokens=4096)
        )
        result = response.text if hasattr(response, 'text') else None
        if not result or not str(result).strip():
            return False, 'The AI did not return a valid paraphrase. Please try again.'
        return True, str(result).strip()
    except ImportError:
        return False, 'Gemini package not installed. Run: pip install google-genai'
    except Exception as e:
        return _handle_ai_error(e, 'Gemini', 'aistudio.google.com/apikey')


def _paraphrase_with_openai(api_key: str, system_prompt: str, user_prompt: str) -> tuple[bool, str]:
    """Use OpenAI API or OpenRouter (sk-or-v1-*) for paraphrasing."""
    try:
        from openai import OpenAI
        # OpenRouter keys (sk-or-v1-*) use a different endpoint
        is_openrouter = api_key.startswith('sk-or-v1-')
        if is_openrouter:
            client = OpenAI(api_key=api_key, base_url='https://openrouter.ai/api/v1')
            model = 'openai/gpt-4o-mini'
        else:
            client = OpenAI(api_key=api_key)
            model = 'gpt-4o-mini'
        response = client.chat.completions.create(
            model=model,
            messages=[
                {'role': 'system', 'content': system_prompt},
                {'role': 'user', 'content': user_prompt}
            ],
            max_tokens=4096,
            temperature=0.7
        )
        if not response.choices or len(response.choices) == 0:
            return False, 'The AI did not return a valid paraphrase. Please try again.'
        result = response.choices[0].message.content
        if not result or not result.strip():
            return False, 'The AI did not return a valid paraphrase. Please try again.'
        return True, result.strip()
    except ImportError:
        return False, 'OpenAI package not installed. Run: pip install openai'
    except Exception as e:
        provider = 'OpenRouter' if api_key.startswith('sk-or-v1-') else 'OpenAI'
        url = 'openrouter.ai' if provider == 'OpenRouter' else 'platform.openai.com'
        return _handle_ai_error(e, provider, url)


def _handle_ai_error(e: Exception, provider: str, help_url: str) -> tuple[bool, str]:
    """Map API errors to user-friendly messages."""
    err_msg = str(e).lower()
    if 'api_key' in err_msg or 'authentication' in err_msg or 'invalid' in err_msg or '401' in str(e):
        return False, f'Invalid or missing API key. Please check your {provider} API key.'
    if '429' in str(e) or 'rate' in err_msg or 'limit' in err_msg or 'quota' in err_msg:
        return False, f'{provider} quota exceeded or rate limit. Check {help_url} or try again later.'
    if 'context' in err_msg or 'length' in err_msg:
        return False, 'The text is too long for the AI to process.'
    return False, f'An error occurred while paraphrasing. Please try again. ({str(e)[:80]})'
