"""Catch typos, models endofmodel doesn't know, and silent redirects to another model.

pip install endofmodel

The first part needs no API key. The live call at the end runs only when OPENAI_API_KEY
is set (and needs pip install "endofmodel[guard]" openai).
"""

import logging
import os
import warnings

import endofmodel
from endofmodel import Event, Status

# show() below prints each event, so mute the default log line and warning.
logging.getLogger("endofmodel").setLevel(logging.ERROR)
warnings.simplefilter("ignore", endofmodel.EndOfModelWarning)


@endofmodel.on_event
def show(event: Event) -> None:
    print(f"  [event:{event.kind}] {event.message}")


# Unknown: endofmodel keeps Anthropic's list of active models, so a Claude ID on neither
# list is reported instead of looking healthy. Usually a typo.
s = endofmodel.check("claude-sonet-5-5")
print(s.status.value, s.is_ok)
# unknown False
print(s.describe())
# claude-sonet-5-5 (anthropic) is an unknown model ID: it is not on anthropic's list of active
#   or deprecated models. Check it for a typo; if it was retired, endofmodel's data is missing it.

# Other providers' models that aren't in the data come back ACTIVE: nothing announced.
print(endofmodel.check("my-fine-tuned-model").status.value)
# active

# Redirected: after retirement, some providers keep answering with another model.
s = endofmodel.check("gemini-2.5-pro")
if s.status is Status.REDIRECTED:
    print(f"{s.model} is now answered by {s.redirects_to}")
# gemini-2.5-pro is now answered by gemini-3.8-flash

# The runtime guard compares the model you asked for with the one that answered, on every
# response. Without the guard (a client not built on httpx), call the same checks yourself:
endofmodel.check_served_model("gpt-4o", "gpt-6.1-terra")  # a different model answered
#   [event:redirected] endofmodel: requested 'gpt-4o' but the provider answered with
#   'gpt-6.1-terra'. The model may have been retired and silently redirected; outputs can differ.
print(endofmodel.check_served_model("gpt-4o", "gpt-4o-2024-08-06"))  # a dated snapshot is fine
# False

# warn_if_deprecated() runs the request-side check: it emits the event and returns the status.
endofmodel.warn_if_deprecated("claude-opus-4-5-20251101")
#   [event:deprecated] endofmodel: claude-opus-4-5-20251101 (anthropic) is deprecated and retires
#   on 2027-01-22 (39 days left) -> use claude-opus-5-5 [...]
endofmodel.warn_if_deprecated("claude-sonet-5-5")
#   [event:unknown] endofmodel: claude-sonet-5-5 (anthropic) is an unknown model ID: [...]

# Not found: the provider says the model doesn't exist and endofmodel has no record of it.
# translate_errors() raises ModelNotFoundError with a link to report the model as retired.
if os.environ.get("OPENAI_API_KEY"):
    from openai import OpenAI

    client = OpenAI(http_client=endofmodel.http_client())
    try:
        with endofmodel.translate_errors():
            client.chat.completions.create(
                model="gpt-6-lunar",  # typo for gpt-6-luna
                messages=[{"role": "user", "content": "Hi"}],
            )
    except endofmodel.ModelNotFoundError as err:
        print(err)
    # the provider says model 'gpt-6-lunar' does not exist, and endofmodel has no retirement
    # record for it. Check it for a typo. If the model was retired, please report it so everyone
    # gets warned: https://github.com/Agentdrops/endofmodel/issues/new?template=deprecation.yml
