"""Only fixed consent notice may be sent; never reply on behalf of a person."""
import re
from .providers import post,Closed
METHODS={"getMe","sendMessage","getWebhookInfo","getChat","getChatMember","getUpdates","deleteMessage"}
TOKEN_RE=r"[0-9]{5,16}:[A-Za-z0-9_-]{30,128}"
class Bot:
    def __init__(self,token,transport=post):
        if not re.fullmatch(TOKEN_RE,token):raise Closed("token")
        self._token=token;self._send=transport
    def call(self,method,**fields):
        if method not in METHODS:raise Closed("method")
        v=self._send("https://api.telegram.org/bot"+self._token+"/"+method,{},fields,9)
        if type(v) is not dict or v.get("ok") is not True or "result" not in v:raise Closed("telegram-response")
        return v["result"]
