"""Validate the exact channel/discussion relationship and pinned root-post provenance."""
from .providers import Closed
def verify(api,cid,channel,bid,owner):
    group=api.call("getChat",chat_id=cid)
    source=api.call("getChat",chat_id=channel)
    if (cid==channel or group.get("type")!="supergroup" or group.get("id")!=cid or group.get("linked_chat_id")!=channel
        or group.get("username") or group.get("active_usernames") or source.get("type")!="channel" or source.get("id")!=channel or source.get("linked_chat_id")!=cid):raise Closed("not-linked")
    for chat,need_delete in ((channel,False),(cid,True)):
        bot=api.call("getChatMember",chat_id=chat,user_id=bid)
        adm=api.call("getChatMember",chat_id=chat,user_id=owner)
        if (bot.get("user",{}).get("id")!=bid or bot.get("user",{}).get("is_bot") is not True or bot.get("status")!="administrator" or
            (need_delete and bot.get("can_delete_messages") is not True) or
            adm.get("user",{}).get("id")!=owner or adm.get("user",{}).get("is_bot") is not False or
            not (adm.get("status")=="creator" or (adm.get("status")=="administrator" and (not need_delete or adm.get("can_delete_messages") is True)))):raise Closed("permission")
def comment(m,cid,channel):
    parent=m.get("reply_to_message")
    if type(parent) is not dict:return False
    origin=parent.get("forward_origin") or {}
    return (m.get("chat",{}).get("id")==cid and parent.get("chat",{}).get("id")==cid and parent.get("is_automatic_forward") is True and
        parent.get("sender_chat",{}).get("id")==channel and parent.get("sender_chat",{}).get("type")=="channel" and origin.get("type")=="channel" and
        origin.get("chat",{}).get("id")==channel and type(origin.get("message_id")) is int and origin["message_id"]>0)
