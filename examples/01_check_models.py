"""Look up a model's deprecation status. No API key needed.

pip install endofmodel
"""

import endofmodel
from endofmodel import Status

print(endofmodel.check("gpt-4o-2024-05-13").describe())
# gpt-4o-2024-05-13 (openai) was retired on 2026-10-23 and no longer works -> use gpt-5.6-sol [...]

print(endofmodel.check("claude-opus-4-5-20251101").describe())
# claude-opus-4-5-20251101 (anthropic) is deprecated and retires on 2027-01-22 (51 days left)
#   -> use claude-opus-5-5 [...]

print(endofmodel.check("models/gemini-2.0-flash").describe())
# models/gemini-2.0-flash (gemini) was retired on 2026-06-01 and no longer works
#   -> use gemini-3.6-flash [...]

print(endofmodel.check("my-fine-tuned-model").describe())
# my-fine-tuned-model: no deprecation announced

s = endofmodel.check("gpt-5-mini")
print(s.status.value, s.retires_on, s.days_left, s.replacement, s.is_ok)
# deprecated 2026-12-11 9 gpt-6.1-terra False

if s.status is Status.DEPRECATED:
    print(f"Migrate to {s.replacement} within {s.days_left} days")
# Migrate to gpt-6.1-terra within 9 days

# Everything retiring in the next 30 days (CLI: endofmodel list --upcoming 30)
for entry in endofmodel.get_registry().entries:
    s = endofmodel.check(entry.ids[0], entry.provider)
    if s.provider == "openai" and s.days_left is not None and 0 < s.days_left <= 30:
        print(s.days_left, s.model, "->", s.replacement)
# 9 gpt-5 -> gpt-6.2-sol
# 9 gpt-5-mini -> gpt-6.1-terra
# 9 gpt-5-nano -> gpt-6-luna
# 9 gpt-5-pro -> gpt-6.2-sol
# 9 o3 -> gpt-6.2-sol
# 9 o3-pro -> gpt-6.2-sol
