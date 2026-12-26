"""Small Gemini REST boundary shared by the intent and speech providers."""
import httpx


def generate_json_text(api_key: str, model: str, *, parts: list[dict], instruction: str,
                       schema: dict, timeout: float) -> str:
    response = httpx.post(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        headers={"x-goog-api-key": api_key},
        json={
            "systemInstruction": {"parts": [{"text": instruction}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
            },
        },
        timeout=timeout,
    )
    response.raise_for_status()
    candidate = response.json()["candidates"][0]
    if candidate.get("finishReason") != "STOP":
        raise ValueError("Gemini did not complete the response")
    # Reasoning parts are not part of the user-visible structured output.
    result = "".join(part["text"] for part in candidate["content"]["parts"]
                     if not part.get("thought") and isinstance(part.get("text"), str))
    if not result.strip():
        raise ValueError("Gemini returned no text")
    return result
