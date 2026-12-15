"""Send the result to your phone via ntfy.sh, or just print it.

The message holds only the room, date and outcome: never cookies, names or credentials.
"""
import urllib.request


def notify(msg: str, topic: str = "") -> None:
    print(msg)
    if not topic:
        return
    try:
        req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=msg.encode(),
                                     headers={"Title": "Robin agent"})
        urllib.request.urlopen(req, timeout=10)
    except Exception as e:  # a failed notification must not crash the run
        print(f"(notification failed: {type(e).__name__})")
