"""Alerts to the owner's Telegram: quota warnings, users paused, services down, IP changed, certificate trouble.

Setup in the panel: create a bot with @BotFather, paste its token, send the bot any message, then
press "Find my chat" - the panel reads the chat id from the bot's updates.
"""
import hashlib
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import db, netio

API = 'https://api.telegram.org/bot%s/%s'
_recent = {}          # key -> (monotonic time sent, every), so one problem does not flood the chat
_recent_lock = threading.Lock()
_pending = set()          # alerts reserved during a blocking Telegram sendMessage request
UNREACHABLE_PAUSE = 60
_unreachable_until = [0.0]    # monotonic time before which alerts are not tried (Telegram did not answer)
MAX_TEXT = 4000
# Telegram promises its large integers fit a double (53 bits). Anything beyond is a corrupt response and
# would push the getUpdates cursor past every real update, so it is never used as an offset.
MAX_UPDATE_ID = (1 << 53) - 1
# After a week without updates Telegram may start update_id again from a random, possibly lower, number; an old
# cursor above it would hide every new command. Every update we saw is confirmed by later polls and Telegram keeps
# updates only 24 hours, so after this long with none the cursor is dropped (well before the week).
CURSOR_IDLE_RESET = 2 * 86400


def _call(token, method, params=None, timeout=10):
    data = urllib.parse.urlencode(params or {}).encode() if params else None
    req = urllib.request.Request(API % (token, method), data=data)
    # `timeout` bounds the whole request (headers and body), not each read: a slow trickle cannot hold
    # enforce() and the scheduler (getUpdates passes a timeout longer than its long poll).
    with netio.urlopen(req, timeout) as r:
        return json.loads(netio.read(r, 8 << 20, 'Telegram response'))


def _target(s):
    """Settings with the Telegram target as it is NOW. Long jobs hold settings read minutes ago; if the owner
    has since switched Telegram off or to another chat, nothing may go to the old one (backups included)."""
    cur = db.settings()
    s = dict(s or cur)
    s['tg_token'], s['tg_chat'] = cur.get('tg_token'), cur.get('tg_chat')
    s['tg_verified'] = cur.get('tg_verified', False)
    return s


def say(en, zh):
    """One alert in the panel's language (Settings), not both languages joined in one message."""
    try:
        lang = db.settings().get('language')
    except Exception:
        lang = 'zh'
    return en if lang == 'en' else zh


def send(text, key=None, every=6 * 3600, s=None, buttons=None):
    """Send unless the same `key` was sent within `every` seconds. Never raises.
    `buttons`: rows of (label, callback data) under the message; they are only attached while the command bot
    runs (bot_loop is what answers a press), so a message never offers a button that does nothing."""
    s = _target(s)
    if not (s.get('tg_token') and s.get('tg_chat') and s.get('tg_verified') is True):
        return False
    from . import moving
    if moving.moved():
        return False                  # the new main server (moving.py) sends the alerts now, not both
    now = time.monotonic()            # wall-clock jumps (NTP, manual set) must not mute or unmute alerts
    if now < _unreachable_until[0]:
        # Telegram did not answer a moment ago: every alert would wait out its own timeout, one after the
        # other inside the 20-second quota pass. Not sent (so tried again later, like any failed send).
        return False
    # A fresh verified owner binding must receive its first warning even when
    # the previous owner was sent an alert with the same key minutes ago.
    # A digest distinguishes bot credentials without keeping retired raw tokens
    # in the in-process deduplication cache after an owner rebind.
    bot_id = hashlib.sha256(s['tg_token'].encode('utf-8')).digest() if key else None
    recent_key = (bot_id, str(s['tg_chat']), key) if key else None
    # Day-scale reminders (quota 80%, VPS renewal, account expiry) are sent once per window. An upgrade or
    # restart empties the in-process cache, so those are also recorded in the database by wall-clock time.
    stored_key = ('%s:%s:%s' % (bot_id.hex(), s['tg_chat'], key)) if key and every >= 86400 else None
    if stored_key is not None:
        try:
            at = db.alert_sent_at(stored_key)
        except Exception:
            at = None
        if at is not None and 0 <= time.time() - at < every:
            return False
    if recent_key is not None:
        with _recent_lock:
            prev = _recent.get(recent_key)
            if recent_key in _pending or (prev is not None and now - prev[0] < every):
                return False
            # Reserve before making the network call: two concurrent workers
            # must not both deliver the same alert. Failed sends free the key.
            _pending.add(recent_key)
    try:
        # Message construction belongs inside the reservation's cleanup
        # boundary. An incomplete settings snapshot must not pin _pending.
        msg = ('[%s] %s' % (s.get('node_name') or 'vps2vpn', text))[:MAX_TEXT]
        params = {'chat_id': s['tg_chat'], 'text': msg, 'disable_web_page_preview': 'true'}
        if buttons and s.get('tg_bot'):
            params['reply_markup'] = json.dumps({'inline_keyboard': [
                [{'text': str(label)[:64], 'callback_data': str(data)[:64]} for label, data in row] for row in buttons]})
        result = _call(s['tg_token'], 'sendMessage', params)
        if not isinstance(result, dict) or result.get('ok') is not True:
            # HTTP success alone is not proof the Telegram Bot API accepted
            # the message; unsuccessful responses must remain retryable.
            return False
        if stored_key is not None:
            try:
                db.mark_alert_sent(stored_key)
            except Exception:
                pass                  # the in-process cache still holds it until the next restart
        if recent_key is not None:
            with _recent_lock:
                _recent[recent_key] = (now, every)
                if len(_recent) > 1000:
                    for k in [k for k, v in _recent.items() if now - v[0] >= max(v[1], 86400)]:
                        _recent.pop(k, None)
                    # High-cardinality alert keys or repeated rebindings may
                    # all be fresh. Expiry alone cannot cap this dictionary.
                    overflow = len(_recent) - 1000
                    if overflow > 0:
                        oldest = sorted(_recent, key=lambda k: _recent[k][0])
                        for k in oldest[:overflow]:
                            _recent.pop(k, None)
        return True
    except urllib.error.HTTPError:    # Telegram answered (a refusal, a rate limit): reachable
        return False
    except OSError:                   # no answer (timeout, DNS, refused): hold the next ones back a minute
        _unreachable_until[0] = time.monotonic() + UNREACHABLE_PAUSE
        return False
    except ValueError:
        return False
    finally:
        if recent_key is not None:
            with _recent_lock:
                _pending.discard(recent_key)


def forget(prefix):
    """Drop the record of alerts whose key starts with `prefix` (any recipient), so they may be sent again."""
    with _recent_lock:
        for k in [k for k in _recent if k[2].startswith(prefix)]:
            _recent.pop(k, None)
    try:
        db.forget_alerts(prefix)
    except Exception:
        pass


def _owner_private_message(message, chat_id):
    """A command counts only from the owner's private chat, sent by the owner. A group's chat id names the
    group, not its admin: without the sender check any member could ask for /backup."""
    if not isinstance(message, dict):
        return False
    chat, sender = message.get('chat') or {}, message.get('from') or {}
    return (isinstance(chat, dict) and isinstance(sender, dict) and chat.get('type') == 'private'
            and chat.get('id') is not None and str(chat['id']) == str(chat_id)
            and str(sender.get('id')) == str(chat_id) and not sender.get('is_bot', False))


def _owner_button(cq, chat_id):
    """A button press counts only on a message in the owner's private chat, pressed by the owner."""
    if not isinstance(cq, dict) or not isinstance(cq.get('data'), str) or not cq.get('id'):
        return False
    sender, msg = cq.get('from') or {}, cq.get('message') or {}
    chat = msg.get('chat') if isinstance(msg, dict) else None
    return (isinstance(sender, dict) and isinstance(chat, dict) and chat.get('type') == 'private'
            and chat.get('id') is not None and str(chat['id']) == str(chat_id)
            and str(sender.get('id')) == str(chat_id) and not sender.get('is_bot', False))


class PendingReply(str):
    """A notice about a pending request. Keep its buttons available."""


def _answer_button(s, cq, result):
    """Tell the owner what the press did: a short notice, and the message keeps the outcome instead of its
    buttons (so the same request is not offered twice)."""
    token = s['tg_token']
    try:
        _call(token, 'answerCallbackQuery', {'callback_query_id': cq['id'], 'text': str(result)[:190]})
    except (OSError, ValueError):
        pass
    if isinstance(result, PendingReply):
        return
    msg = cq.get('message') or {}
    if not isinstance(msg.get('message_id'), int):
        return
    text = str(msg.get('text') or '')
    try:
        _call(token, 'editMessageText', {'chat_id': s['tg_chat'], 'message_id': msg['message_id'],
                                         'text': (text + '\n→ ' + str(result))[:MAX_TEXT],
                                         'disable_web_page_preview': 'true'})
    except (OSError, ValueError):
        pass


def bot_name(token):
    """The bot's @username (for the panel's one-tap t.me link), '' when Telegram does not say."""
    res = _call(token, 'getMe')
    name = (res.get('result') or {}).get('username') if isinstance(res, dict) else ''
    return name if isinstance(name, str) and re.fullmatch(r'[A-Za-z0-9_]{5,64}', name) else ''


def find_chat(token, challenge):
    """Bind only a private chat whose user sent this panel's random pairing challenge.

    Telegram returns the oldest unconfirmed updates by default. A negative offset
    looks at the newest 100, so a busy bot's old backlog cannot conceal the
    fresh pairing command. The user explicitly initiates this operation.
    """
    if not re.fullmatch(r'[0-9a-f]{32}', str(challenge or '')):
        return None, None
    seen = _bind_seen_take(token, challenge)
    if seen:
        return seen
    try:
        res = _call(token, 'getUpdates', {'limit': 100, 'offset': -100, 'allowed_updates': '["message"]'})
    except urllib.error.HTTPError as e:
        if e.code != 409:
            raise
        # 409: the command bot is long-polling this token right now. It takes every new message (the
        # pairing one too) and notes a /bind for us: give it a moment to hand that over.
        for _ in range(30):
            time.sleep(0.1)
            seen = _bind_seen_take(token, challenge)
            if seen:
                return seen
        return None, None
    if not isinstance(res, dict) or not res.get('ok', True):
        return None, None
    updates = res.get('result')
    if not isinstance(updates, list):
        return None, None
    for upd in reversed(updates):
        if not isinstance(upd, dict):
            continue
        found = _bind_message(upd.get('message'))
        if found and found[0] == challenge:
            return found[1], found[2]
    # The command bot may have taken (and confirmed) it between the two looks.
    return _bind_seen_take(token, challenge) or (None, None)


# '/bind CODE' typed by hand, or '/start CODE': what Telegram sends when the owner opens the panel's
# t.me/<bot>?start=CODE link and presses Start (one tap instead of copying a command)
_BIND_RE = re.compile(r'/(?:bind|start)(?:@[A-Za-z0-9_]{1,64})?\s+([0-9a-f]{32})')
_bind_seen = {}           # (token digest, challenge) -> (chat id, name, monotonic time): /bind the bot loop took
_bind_lock = threading.Lock()
BIND_KEEP = 900


def _bind_message(msg):
    """(challenge, chat id, name) for a '/bind <code>' a person sent the bot in a private chat, else None."""
    if not isinstance(msg, dict) or not isinstance(msg.get('text'), str):
        return None
    m = _BIND_RE.fullmatch(msg['text'].strip())
    if not m:
        return None
    chat, sender = msg.get('chat') or {}, msg.get('from') or {}
    if not isinstance(chat, dict) or not isinstance(sender, dict):
        return None
    if (chat.get('type') != 'private' or not chat.get('id')
            or str(sender.get('id')) != str(chat['id']) or sender.get('is_bot')):
        return None
    return m.group(1), str(chat['id']), chat.get('username') or chat.get('first_name') or ''


def _bind_key(token, challenge):
    return hashlib.sha256(str(token).encode('utf-8')).hexdigest(), challenge


def _bind_seen_note(token, msg):
    found = _bind_message(msg)
    if not found:
        return
    now = time.monotonic()
    with _bind_lock:
        for k in [k for k, v in _bind_seen.items() if now - v[2] > BIND_KEEP]:
            del _bind_seen[k]
        if len(_bind_seen) < 64:
            _bind_seen[_bind_key(token, found[0])] = (found[1], found[2], now)


def _bind_seen_take(token, challenge):
    with _bind_lock:
        v = _bind_seen.pop(_bind_key(token, challenge), None)
    if v and time.monotonic() - v[2] <= BIND_KEEP:
        return v[0], v[1]
    return None


def send_file(name, data, caption='', s=None):
    """Send a document (e.g. the daily backup) to the owner's chat. Never raises."""
    s = _target(s)
    if not (s.get('tg_token') and s.get('tg_chat') and s.get('tg_verified') is True):
        return False
    if isinstance(data, str):
        data = data.encode()
    safe_name = re.sub(r'[^A-Za-z0-9._-]', '_', str(name or 'file'))[:120] or 'file'   # no header injection
    boundary = 'v2v' + os.urandom(12).hex()
    nl = b'\r\n'
    parts = []
    for k, v in (('chat_id', s['tg_chat']), ('caption', ('[%s] %s' % (s['node_name'], caption))[:1000])):
        parts += [b'--' + boundary.encode(), ('Content-Disposition: form-data; name="%s"' % k).encode(), b'',
                  str(v).encode()]
    parts += [b'--' + boundary.encode(),
              ('Content-Disposition: form-data; name="document"; filename="%s"' % safe_name).encode(),
              b'Content-Type: application/octet-stream', b'', data, b'--' + boundary.encode() + b'--', b'']
    req = urllib.request.Request(API % (s['tg_token'], 'sendDocument'), data=nl.join(parts),
                                 headers={'Content-Type': 'multipart/form-data; boundary=' + boundary})
    try:
        with netio.urlopen(req, 300, timeout=60) as r:
            return bool(json.loads(netio.read(r, 1 << 20, 'Telegram response')).get('ok'))
    except (OSError, ValueError):
        return False


def _bot_binding_active(s):
    """A long-poll result or command response is valid only for the current owner binding."""
    cur = db.settings()
    return bool(cur.get('setup_done') and cur.get('tg_bot') and
                cur.get('tg_verified') is True and s.get('tg_verified') is True and
                cur.get('tg_token') and cur.get('tg_chat') and
                cur['tg_token'] == s.get('tg_token') and
                str(cur['tg_chat']) == str(s.get('tg_chat')))


def reply(s, chat, text):
    text = str(text or '')
    for i in range(0, len(text), MAX_TEXT):
        # A large response spans multiple Telegram messages: revalidate for
        # each chunk so disabling the bot also cancels the remaining text.
        if str(chat) != str(s.get('tg_chat')) or not _bot_binding_active(s):
            return
        try:
            _call(s['tg_token'], 'sendMessage', {'chat_id': chat, 'text': text[i:i + MAX_TEXT],
                                                 'disable_web_page_preview': 'true'})
        except (OSError, ValueError):
            break


def bot_loop(stop, handle, log, press=None):
    """Long-poll the bot for commands. Only the owner's chat (the one saved when alerts were connected) is
    answered; everything else is ignored. `handle(text) -> reply text or ('file', name, bytes, caption)`.
    `press(data) -> text`: a button under one of our messages was pressed (see send's `buttons`)."""
    offset, token, primed = None, None, False
    seen_at = time.monotonic()          # when the cursor last moved
    while not stop.is_set():
        s = db.settings()
        if not (s.get('tg_token') and s.get('tg_chat') and s.get('tg_verified') is True
                and s.get('tg_bot') and s.get('setup_done')):
            offset, primed = None, False
            stop.wait(30)
            continue
        if token != s['tg_token']:
            token, offset, primed = s['tg_token'], None, False
        if offset is not None and primed and time.monotonic() - seen_at > CURSOR_IDLE_RESET:
            offset = None               # a new update_id sequence may start below it (#338); stay primed
        try:
            params = {'timeout': 25 if primed else 0,
                      'allowed_updates': '["message","callback_query"]' if press else '["message"]'}
            if offset is not None:
                params['offset'] = offset
            res = _call(token, 'getUpdates', params, timeout=35)
        except urllib.error.HTTPError as e:
            if e.code == 400:
                # Bad Request (e.g. an offset Telegram rejects): retrying with the same cursor fails forever.
                # Re-prime instead; the first batch after priming is skipped, so nothing is replayed.
                offset, primed = None, False
            stop.wait(30)
            continue
        except (OSError, ValueError):
            stop.wait(30)
            continue
        if not isinstance(res, dict) or not res.get('ok', True):
            stop.wait(30)              # e.g. 401 revoked token / 409 another poller: back off, do not spin
            continue
        # The admin might have disabled the bot or switched owner chats during
        # the 25-second poll. Never process the response under stale settings.
        if not _bot_binding_active(s):
            offset, primed = None, False
            continue
        batch = res.get('result')
        if not isinstance(batch, list):
            # A malformed but HTTP-200 response must not terminate the bot
            # thread, and must not mark a stale backlog as drained.
            log('telegram: malformed getUpdates result (expected list)')
            stop.wait(30)
            continue
        first = not primed
        # Drain the backlog completely (getUpdates returns at most 100 per call).
        primed = primed or len(batch) < 100
        advanced = False
        for upd in batch:
            # A change mid-batch must also cancel every remaining command.
            if not _bot_binding_active(s):
                offset, primed = None, False
                break
            if not isinstance(upd, dict):
                continue
            update_id = upd.get('update_id')
            if type(update_id) is not int or not 0 <= update_id <= MAX_UPDATE_ID:
                continue                  # an absurd id must not poison the cursor
            if offset is not None and update_id < offset:
                continue                  # never replay or rewind on out-of-order data
            offset = update_id + 1
            advanced = True
            seen_at = time.monotonic()
            # Taking an update confirms it, so the panel's pairing check (find_chat) can no longer read it:
            # a pairing code is noted for that check, from anyone (knowing the code is what pairing proves).
            _bind_seen_note(token, upd.get('message'))
            cq = upd.get('callback_query')
            if press is not None and cq is not None and _owner_button(cq, s['tg_chat']):
                if first:
                    # pressed before this start (a restart, an upgrade): not acted on, but the button must not
                    # spin with no answer
                    try:
                        _call(token, 'answerCallbackQuery', {'callback_query_id': cq['id'],
                                                             'text': say('Please press again', '请再点一次')})
                    except (OSError, ValueError):
                        pass
                    continue
                try:
                    result = press(cq['data'])
                except Exception as e:  # a bad press must not stop the bot
                    result = 'error: %s' % str(e).replace(token, '***')
                    log('telegram button failed: %s' % result)
                if not _bot_binding_active(s):
                    continue
                if result:
                    _answer_button(s, cq, result)
                else:
                    try:                # not one of ours: still stop the spinner
                        _call(token, 'answerCallbackQuery', {'callback_query_id': cq['id']})
                    except (OSError, ValueError):
                        pass
                continue
            if first:
                continue                  # never act on pre-start commands
            msg = upd.get('message')
            if not isinstance(msg, dict):
                continue
            raw_text = msg.get('text')
            if not isinstance(raw_text, str):
                continue
            text = raw_text.strip()
            if not text.startswith('/') or not _owner_private_message(msg, s['tg_chat']):
                continue
            try:
                out = handle(text)
            except Exception as e:      # a bad command must not stop the bot
                safe_err = str(e).replace(token, '***')
                out = 'error: %s' % safe_err
                log('telegram command failed: %s' % safe_err)
            # Handlers (notably /doctor and /backup) may run long enough for
            # an administrator to revoke access before the response is sent.
            if not _bot_binding_active(s):
                offset, primed = None, False
                break
            if isinstance(out, tuple):
                send_file(out[1], out[2], out[3], s=s)
            elif out:
                reply(s, s['tg_chat'], out)
        if batch and not advanced:
            # No trustworthy update IDs means a cursor cannot progress. Avoid
            # hot-looping on a poisoned response and re-prime before commands.
            primed = False
            stop.wait(30)
