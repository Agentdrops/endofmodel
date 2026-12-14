"""Check Amazon Bedrock and Google Vertex AI model IDs against each platform's own dates.

pip install endofmodel

Bedrock and Vertex retire models on their own schedule, which can differ from the model
author's. A plain ID like "claude-sonnet-4-5-20250929" always means Anthropic's own API.
No API key needed.
"""

import endofmodel

# The same model on three platforms, three different answers.
print(endofmodel.check("claude-sonnet-4-5-20250929").describe())
# claude-sonnet-4-5-20250929 (anthropic) was retired on 2026-11-30 and no longer works
#   -> use claude-sonnet-5-5 [...]
print(endofmodel.check("anthropic.claude-sonnet-4-5-20250929-v1:0").describe())
# anthropic.claude-sonnet-4-5-20250929-v1:0 (bedrock) is deprecated and retires on 2027-04-08
#   (115 days left) -> use claude-sonnet-5-5 [...]

print(endofmodel.check("claude-sonnet-4-5@20250929").describe())
# claude-sonnet-4-5@20250929 (vertex) was retired on 2026-12-08 and no longer works
#   -> use claude-sonnet-4-6 [...]

# Platforms can also keep a model longer than its author: Vertex ran Claude 3 Haiku for
# four months after Anthropic's API retired it.
print(endofmodel.check("claude-3-haiku-20240307").describe())
# claude-3-haiku-20240307 (anthropic) was retired on 2026-04-20 and no longer works
#   -> use claude-haiku-4-5-20251001 [...]
print(endofmodel.check("claude-3-haiku@20240307").describe())
# claude-3-haiku@20240307 (vertex) was retired on 2026-08-23 and no longer works
#   -> use claude-haiku-4-5-20251001 [...]

# Every Bedrock ID form works: cross-region inference profiles, ARNs, LiteLLM prefixes.
for model in [
    "us.anthropic.claude-sonnet-4-5-20250929-v1:0",
    "global.anthropic.claude-sonnet-4-5-20250929-v1:0",
    "arn:aws:bedrock:us-east-1::foundation-model/anthropic.claude-3-haiku-20240307-v1:0",
    "bedrock/converse/anthropic.claude-sonnet-4-5-20250929-v1:0",
]:
    s = endofmodel.check(model)
    print(s.provider, s.status.value, s.retires_on)
# bedrock deprecated 2027-04-08
# bedrock deprecated 2027-04-08
# bedrock retired 2026-09-10
# bedrock deprecated 2027-04-08

# Vertex ID forms: "@" versions, publisher paths, LiteLLM's vertex_ai/ prefix.
for model in [
    "claude-3-haiku@20240307",
    "publishers/anthropic/models/claude-3-haiku@20240307",
    "vertex_ai/claude-3-haiku@20240307",
]:
    s = endofmodel.check(model)
    print(s.provider, s.status.value, s.retires_on)
# vertex retired 2026-08-23
# vertex retired 2026-08-23
# vertex retired 2026-08-23

# A platform ID the author has retired, but with no platform record, is reported as
# unknown: never as healthy. Check the platform's own page before relying on it.
print(endofmodel.check("anthropic.claude-v2:1").describe())
# anthropic.claude-v2:1 (bedrock) is an unknown model ID: anthropic retired claude-2.1
#   (retirement 2025-07-21), but Amazon Bedrock sets its own dates and endofmodel has no
#   Amazon Bedrock record for this ID. [...]

# boto3 and the Google Cloud SDKs don't use httpx, so the runtime guard can't watch them.
# Check the configured IDs when the app starts instead.
try:
    endofmodel.assert_models_ok(
        ["us.anthropic.claude-sonnet-4-5-20250929-v1:0", "claude-3-haiku@20240307"],
        fail_under_days=30,
    )
except endofmodel.ModelExpiringError as err:
    print(err)
# 1 model(s) retired or retiring soon:
#   - claude-3-haiku@20240307 (vertex) was retired on 2026-08-23 and no longer works
#     -> use claude-haiku-4-5-20251001 [...]

# Anthropic's own Bedrock and Vertex clients are built on httpx, so the guard works there,
# reading the model from the request URL:
#   from anthropic import AnthropicBedrock, AnthropicVertex
#   client = AnthropicBedrock(http_client=endofmodel.http_client())
#   client = AnthropicVertex(region="us-east5", http_client=endofmodel.http_client())
