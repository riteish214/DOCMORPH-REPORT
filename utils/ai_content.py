"""
AI content generation and summarisation for DocMorph.
Uses the same OpenAI/Gemini integration as the paraphrasing feature.
"""

from utils.paraphrase import call_ai

# Max lengths to avoid token limits
MAX_PROMPT_LENGTH = 8000
MAX_SUMMARY_INPUT_LENGTH = 50000

SUMMARY_SYSTEM_PROMPTS = {
    'short': (
        'You are a concise summariser. Provide a brief, clear summary of the following text '
        'in 2–4 sentences. Output only the summary, no preamble.'
    ),
    'detailed': (
        'You are a thorough summariser. Provide a detailed summary of the following text, '
        'preserving key points and structure. Output only the summary, no preamble.'
    ),
    'bullets': (
        'You are a summariser. Summarise the following text into clear, concise bullet points. '
        'Use a single bullet list. Output only the bullet points, no preamble.'
    ),
}


def generate_document_content(prompt: str) -> tuple[bool, str]:
    """
    Generate structured document content from a user prompt using AI.
    Returns (success: bool, content_or_error: str).
    """
    prompt = (prompt or '').strip()
    if not prompt:
        return False, 'Please enter a topic or prompt.'
    if len(prompt) > MAX_PROMPT_LENGTH:
        return False, f'Prompt is too long. Maximum {MAX_PROMPT_LENGTH:,} characters allowed.'
    system_prompt = (
        'You are a professional document writer. Generate clear, well-structured content '
        'suitable for a PDF document based on the user\'s request. Use proper paragraphs and '
        'headings where appropriate. Output only the document content, no meta-commentary or '
        'explanations.'
    )
    return call_ai(system_prompt, prompt)


def summarise_text(text: str, summary_type: str) -> tuple[bool, str]:
    """
    Summarise the given text using the specified type (short, detailed, bullets).
    Returns (success: bool, summary_or_error: str).
    """
    text = (text or '').strip()
    if not text:
        return False, 'No text to summarise.'
    if len(text) > MAX_SUMMARY_INPUT_LENGTH:
        return False, f'Text is too long. Maximum {MAX_SUMMARY_INPUT_LENGTH:,} characters allowed.'
    summary_type = (summary_type or 'short').lower().strip()
    if summary_type not in SUMMARY_SYSTEM_PROMPTS:
        summary_type = 'short'
    system_prompt = SUMMARY_SYSTEM_PROMPTS[summary_type]
    user_prompt = f'Summarise the following:\n\n{text}'
    return call_ai(system_prompt, user_prompt)
