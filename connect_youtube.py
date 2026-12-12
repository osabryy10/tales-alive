"""YouTube sign-in. Double-click it (or press Reconnect in the phone app): Google's sign-in page opens in the
laptop's browser — choose the Tales Alive account, click Continue, then Allow. Done."""
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

from studio.config import CLIENT_SECRET, YT_TOKEN
from studio.publish import SCOPES

flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_SECRET), SCOPES)
creds = flow.run_local_server(
    port=8765, open_browser="--print" not in sys.argv, timeout_seconds=900,
    authorization_prompt_message="SIGN-IN LINK: {url}",
    success_message="YouTube connected! You can close this tab.",
    login_hint="talesalive.stories@gmail.com", access_type="offline", prompt="consent")
YT_TOKEN.write_text(creds.to_json())
print("CONNECTED", flush=True)
