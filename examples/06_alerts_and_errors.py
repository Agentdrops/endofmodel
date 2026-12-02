"""Send deprecation alerts to your own code, and get a clear error for retired models.

pip install "endofmodel[guard]" openai
export OPENAI_API_KEY=sk-...
"""

import logging
import warnings

from openai import OpenAI

import endofmodel
from endofmodel import Event, ModelRetiredError

# alert() below does the reporting, so mute the default log line and warning.
logging.getLogger("endofmodel").setLevel(logging.ERROR)
warnings.simplefilter("ignore", endofmodel.EndOfModelWarning)


@endofmodel.on_event
def alert(event: Event) -> None:
    # Send this to Slack, Sentry, PagerDuty...
    print(f"[ALERT:{event.kind}] {event.model} -> {event.status.replacement}")


client = OpenAI(http_client=endofmodel.http_client())

client.chat.completions.create(
    model="gpt-5-mini",
    messages=[{"role": "user", "content": "Say hi in three words."}],
)
# [ALERT:deprecated] gpt-5-mini -> gpt-6.1-terra

try:
    with endofmodel.translate_errors():
        client.chat.completions.create(
            model="gpt-4o-2024-05-13",
            messages=[{"role": "user", "content": "Say hi in three words."}],
        )
except ModelRetiredError as err:
    print(err)
    print(err.status.replacement)
# [ALERT:retired] gpt-4o-2024-05-13 -> gpt-5.6-sol
# gpt-4o-2024-05-13 (openai) was retired on 2026-10-23 and no longer works -> use gpt-5.6-sol [...]
# gpt-5.6-sol
