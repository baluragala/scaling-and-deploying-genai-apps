"""
Thin wrappers over Bedrock's runtime API. Two functions:

  embed(text)            → list[float] of length 1024
  generate(system, user) → (answer_text, usage_dict)
"""
import json
from typing import Tuple, Dict, Any, List

import boto3
from botocore.config import Config

from backend import config

_bedrock = boto3.client(
    "bedrock-runtime",
    region_name=config.AWS_REGION,
    config=Config(retries={"max_attempts": 6, "mode": "adaptive"}),
)


def embed(text: str) -> List[float]:
    """Embed text with Titan v2 → 1024-dim vector."""
    resp = _bedrock.invoke_model(
        modelId=config.EMBED_MODEL,
        body=json.dumps({"inputText": text}),
    )
    return json.loads(resp["body"].read())["embedding"]


def generate(system: str, user: str,
             max_tokens: int = 350,
             temperature: float = 0.2) -> Tuple[str, Dict[str, Any]]:
    """Single-turn Converse call. Returns (answer_text, usage)."""
    resp = _bedrock.converse(
        modelId=config.CHAT_MODEL,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": user}]}],
        inferenceConfig={
            "maxTokens": max_tokens,
            "temperature": temperature,
            "topP": 0.9,
        },
    )
    text = resp["output"]["message"]["content"][0]["text"]
    return text, resp.get("usage", {})
