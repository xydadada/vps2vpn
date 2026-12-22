'use strict';
/* vps2vpn member centre and personal subscription page. Same kit as the admin console.
   Two ways in: the person's own subscription link (/s/<token>/, the link is the key), or the member
   centre (/<member path>/) with a name and password, where invite codes also create new accounts. */
const T = {
  zh: {
    theme: '外观', theme_auto: '跟随系统', theme_light: '浅色', theme_dark: '深色',
    kicker: '会员中心', title: '我的 VPN', retry: '重试', fail_title: '页面没有加载出来', fail_server: '服务器出错了，请稍后再试；一直这样请联系管理员。', login: '登录', register: '用邀请码注册', name: '用户名', password: '密码',
    password_new: '设置密码（至少 8 位）', password2: '再次输入密码', code: '邀请码', have_code: '有邀请码？注册新账号', have_account: '已有账号？登录',
    login_intro: '使用管理员提供的用户名和密码登录。没有密码时，打开管理员发给你的订阅链接也能进入此页。',
    reg_intro: '输入朋友或管理员提供的邀请码，设置用户名和密码后即可使用。',
    art_h: '你的专属网络，\n用量随时可查。', art_p: '流量、到期时间、导入订阅、申请加量、邀请朋友，都在这里。',
    art_1: '三种协议随时切换', art_2: '一键导入 Clash / 小火箭', art_3: '用量透明，按天可查',
    logout: '退出登录', wrong: '用户名或密码错误', mismatch: '两次输入的密码不一致',
    used: '已用', quota: '总额度', left: '剩余', unlimited: '不限量', expires: '到期', never: '永久', reset: '下次重置', none: '不重置',
    down: '下行', up_: '上行', status: '状态', ok: '正常', paused: '已停用', r_quota: '流量已用完', r_expired: '已到期', r_manual: '已被管理员停用', r_remote: '已被主服务器停用', r_devices: '同时在线设备过多',
    shared: '分给受邀人', invited_by: '邀请人', online: '在线', online_now: '正在使用', devices: '个设备', offline: '暂无设备在线',
    import: '导入到 App', import_tip: '选择已安装的 App 导入。也可以复制链接，在 App 中选择「从 URL 导入」。订阅会自动更新。', copy: '复制订阅链接',
    sr_full: '小火箭', sr_full_tip: '「小火箭」导入完整配置：节点 + 分流 + DNS。', sr_nodes: '小火箭（只导入节点）', scan: '手机扫码导入', other_device: '在另一台设备上扫码', other_apps: '其他客户端', show_link: '查看订阅链接',
    apps: '装哪个 App', open_app: '在 vps2vpn 客户端中打开', get_app: '还没有安装 vps2vpn 客户端？点击此处免费下载',
    apk_universal: '下载 Android 通用版', apk_arm64: '下载 64 位 ARM 版（多数手机）',
    apk_armv7: '下载 32 位 ARM 版（旧款手机）', apk_amd64: '下载 x86-64 版',
    opening: 'vps2vpn 客户端打开中…浏览器询问时请点击「打开」，勾选「始终允许」后，以后会直接跳转。如果没有反应，请先下载并安装客户端，再点击上面的按钮。',
    apps_list: [['Windows', 'vps2vpn 客户端（免费，推荐），或 Clash Verge Rev、FlClash'], ['macOS', 'Clash Verge Rev 或 FlClash（免费）'], ['Android', 'FlClash 或 Hiddify（免费）'], ['iPhone / iPad', 'Shadowrocket 小火箭或 Stash（都要付费），免费的用 Karing']],
    apps_tip: '导入后，在 App 中打开「系统代理」或「VPN / TUN 模式」开关即可。',
    history: '每日用量', history_sub: '近 30 天', more: '申请增加流量', more_tip: '流量不够用时，向管理员说明需要多少以及原因。批准后立即生效，仅在本期有效，下次重置时自动取消。', more_tip_nr: '流量不够用时，向管理员说明需要多少以及原因。批准后立即生效；这个账号不按月重置，增加的流量会一直保留，直到管理员清零。',
    add_gb: '需要增加多少 GB', reason: '说明（可选）', send: '提交申请', sent: '已提交，等待管理员批准',
    pending: '等待批准', approved: '已批准', rejected: '未批准', req_none: '还没有申请记录。',
    invites: '邀请朋友', invites_tip: '从你的额度中分出一部分给朋友。朋友注册后，你每月的额度会立即减去分给对方的部分，直到对方的账号到期或被删除；对方的用量只从这部分中扣除。未使用的邀请码可以随时撤销；要收回已注册用户的额度，请联系管理员。你自己至少保留 1 GB。',
    share_limit: '已达到有效邀请码上限。请先撤销一个不再需要的邀请码，或等朋友使用后再试。',
    share_total: '共预留 {total} GB，生成后还可分出 {left} GB。', share_over: '共需 {total} GB，超过可分出的 {limit} GB。请减少每人额度或可用次数。',
    share_invalid: '每人可分 0.1–100000 GB，次数为 1–20 的整数，有效天数为 1–30 的整数。',
    code_usage: '已使用 {used}/{max} 次', code_expires: '有效期至',
    can_share: '可分出', quota_each: '每人多少 GB', uses: '可用次数', valid: '邀请码有效天数', note: '备注（可选）', make: '生成邀请码',
    no_share: '不限量账号不能分出额度；如需邀请码，请联系管理员。', share_paused: '账号停用或到期期间不能生成邀请码。', share_none: '可分出的额度不足 0.1 GB（你自己至少保留 1 GB），暂时不能生成邀请码。', inv_none: '还没有生成过邀请码。', revoke: '撤销', revoked: '已撤销', q_revoke: '撤销这个邀请码？', revoke_tip: '撤销后，{c} 不能再用来注册；已经注册的账号不受影响。', q_rotate: '更换订阅链接？',
    st_unused: '可用', st_used: '已用完', st_revoked: '已撤销', st_expired: '已过期', st_void: '暂不可用', reserved: '已预留给邀请码', reserved_tip: '邀请码剩余次数共预留了 {gb}。你仍能使用这些流量，剩余额度不足时，对应的邀请码会暂时无法使用。', used_by: '已注册', send_link: '复制注册链接',
    invitees: '你邀请的人', pw: '登录密码', pw_tip: '设置密码后，可以用用户名和密码登录会员中心，忘记订阅链接时也能登录。', pw_tip_link: '通过专属链接打开此页时，无需输入旧密码即可设置新密码（链接本身就是凭证）。', pw_set: '设置密码', pw_change: '修改密码', pw_old: '当前密码',
    saved: '已保存', member_link: '会员中心网址', link_mode: '这是你的专属页面，链接即凭证，请勿发给他人。', days: '天',
    dv: '我的设备', dv_tip: '这里列出用 vps2vpn 客户端（1.0.29 及以上）连接过的设备；其他软件的设备不在列表中，但计入「同时在线」。「移除」只对 vps2vpn 客户端有效；要让所有设备都无法连接，请使用下方的「更换订阅链接」。',
    dv_none: '暂无设备。用 vps2vpn 客户端连接一次后，设备会显示在这里。', dv_revoke: '移除', dv_unrevoke: '恢复', dv_revoked: '已移除', dv_this: '本机', dv_seen: '最后在线',
    dv_online: '当前有 {n} 个网络地址在使用这个账号', dv_online_1: '当前有 1 个网络地址在使用这个账号', dv_limit: '（最多 {m} 个）', dv_revoke_t: '移除这台设备？', dv_revoke_q: '移除「{d}」？该设备下次联网时会断开，并提示已被你移除。之后可以随时点击「恢复」让它重新连接。',
    fb: '反馈问题', fb_tip: '无法连接、速度慢、某个网站打不开，都可以在这里告诉管理员。使用 vps2vpn 客户端时，在客户端的「反馈问题」中发送，可以自动附上诊断结果，便于排查。',
    fb_ph: '例如：下午 3 点起 YouTube 无法打开', fb_send: '发送', fb_sent: '已发送，管理员回复后会显示在这里', fb_none: '暂无反馈。',
    list_loading: '正在加载…', list_failed: '列表加载失败', fb_read: '标为已读', fb_refresh: '刷新反馈',
    fb_kept: '已发送。新输入的内容已保留，尚未发送。', fb_seen_failed: '未能更新已读状态',
    fb_open: '待处理', fb_done: '已处理', fb_reply: '管理员回复：', fb_new: '有新回复',
    node_maint: '{g} 维护中', node_cong: '{g} 较拥堵，建议先使用其他节点', node_until: '（预计 {t} 恢复）',
    notice: '管理员公告', paused_quota: '本期流量已用完，账号已暂停。', q_ask: '可以在下方「申请增加流量」。', q_wait: '{date}重置后会自动恢复。', q_admin: '这个账号不会自动重置，请联系管理员。',
    extra: '本期临时加量', first_use: '首次使用后 {n} 天', asked: '（申请了 {n} GB）', inv_copied: '注册链接已复制，朋友打开即可注册', dev_limit: '（最多同时 {n} 台）',
    paused_expired: '账号已到期，请联系管理员续期。', paused_devices: '同时在线设备超过上限{lim}，已自动暂停 10 分钟。请断开多余的设备，稍后会自动恢复。', paused_other: '账号已暂停，如有疑问请联系管理员。',
    expiring: '账号将在 {d} 天后到期（{date}），需要续期请联系管理员。', low: '流量即将用完：仅剩 {left}。', slowed: '本期流量已用完，已降速到 {mbps} Mbps，下次重置或增加流量后恢复。', slowed_nr: '流量已用完，已降速到 {mbps} Mbps。这个账号不按月重置，增加流量后恢复：可以在下方申请，或联系管理员。', capped: '这个账号限速 {mbps} Mbps。',
    security: '账号安全', rotate: '更换订阅链接', rotate_tip: '链接不慎发给了他人？更换后旧链接立即失效，每台设备都需要重新导入。',
    rotate_q: '更换后旧链接立即失效，所有设备都需要重新导入。', rotated: '已更换，请重新导入到 App',
    rotate_q_link: '更换后，当前页面的网址也会失效，请务必保存好新链接。通过链接设置的登录密码也会一起作废，需要在新页面重新设置。',
    new_link: '新的订阅链接', new_link_tip: '旧链接已失效。请复制并保存新链接，然后在每台设备上重新导入。', copy_short: '复制', close: '关闭',
    rt: '我的分流', rt_tip: '开关自动保存，只影响你的订阅。vps2vpn 会自动刷新订阅，其他 App 可手动刷新。选「跟随管理员」可恢复默认设置。',
    rt_follow: '跟随管理员', rt_on: '开', rt_off: '关', rt_saved: '已保存，App 更新订阅后生效',
    rt_pending: '上次提交已保存。你又修改了规则，请再次点击「保存规则」。',
    rt_unsaved: '有未保存的规则',
    rt_tcp_first: '优先使用 TCP', rt_tcp_first_hint: '先试 REALITY，再试 Hysteria 2 或 TUIC，适合 UDP 受限的网络。', rt_block_ads: '屏蔽广告',
    rt_ai_group: '单独显示 AI 服务分组', rt_ai_group_hint: '包括 ChatGPT、Claude 和 Gemini 等服务。',
    rt_sub_compact: '精简节点列表', rt_sub_compact_hint: '「节点选择」只列出服务器，方便快速切换。',
    rt_sub_flags: '在服务器名前显示国旗', rt_auto_all_rates: '允许切换到高倍率服务器',
    rt_auto_all_rates_hint: '低倍率服务器都无法连接时才自动切换，会消耗更多额度。',
    rt_lists: '我自己的规则', rt_lists_tip: '一行一个：域名（含它的子域名，如 example.com）、keyword:关键词，或 IP 段（如 203.0.113.0/24）。每类最多 {n} 条。优先级：屏蔽 > 直连 > 走代理 > 管理员的规则。管理员禁止的 BT 下载和管理员的屏蔽列表，这里改不了。',
    rt_block: '屏蔽（不能访问）', rt_direct: '直连（不走代理）', rt_proxy: '走代理', rt_save: '保存规则',
    wx: '在微信 / QQ 中无法打开 App。请点击右上角 ···，选择「在浏览器打开」；或点击「复制订阅链接」，再到 App 中导入。'
  },
  en: {
    theme: 'Appearance', theme_auto: 'System', theme_light: 'Light', theme_dark: 'Dark',
    kicker: 'MEMBER', title: 'My VPN', retry: 'Try again', fail_title: 'The page did not load', fail_server: 'The server ran into an error. Try again later; if it keeps happening, tell the admin.', login: 'Sign in', register: 'Register with an invite code', name: 'Name', password: 'Password',
    password_new: 'Choose a password (8+ characters)', password2: 'Repeat the password', code: 'Invite code', have_code: 'Have an invite code? Create an account', have_account: 'Already have an account? Sign in',
    login_intro: 'Use the name and password the admin gave you. No password? Opening your subscription link shows this page too.',
    reg_intro: 'Enter the invite code you were given, pick a name and a password, and you are ready.',
    art_h: 'Your own network,\nyour usage at a glance.', art_p: 'Usage, expiry, importing, asking for more and inviting friends, all here.',
    art_1: 'Three protocols to switch between', art_2: 'Import into Clash / Shadowrocket in one step', art_3: 'Clear usage, day by day',
    logout: 'Sign out', wrong: 'Wrong name or password', mismatch: 'Passwords do not match',
    used: 'Used', quota: 'Quota', left: 'Left', unlimited: 'unlimited', expires: 'Expires', never: 'never', reset: 'Next reset', none: 'never',
    down: 'down', up_: 'up', status: 'Status', ok: 'Active', paused: 'Paused', r_quota: 'Quota used up', r_expired: 'Expired', r_manual: 'Paused by admin', r_remote: 'Paused by the main server', r_devices: 'Too many devices',
    shared: 'Shared with invitees', invited_by: 'Invited by', online: 'Online', online_now: 'In use now', devices: 'devices', devices_1: 'device', offline: 'No device online',
    import: 'Import into an app', import_tip: 'Choose an installed app, or copy the link and choose "Import from URL" in the app. The subscription updates itself.', copy: 'Copy subscription link',
    sr_full: 'Shadowrocket', sr_full_tip: '"Shadowrocket" imports the full config: nodes + routing + DNS.', sr_nodes: 'Shadowrocket (nodes only)', scan: 'Scan with your phone', other_device: 'Scan on another device', other_apps: 'Other apps', show_link: 'Show subscription link',
    apk_universal: 'Download the universal Android app', apk_arm64: 'Download for 64-bit ARM (most phones)',
    apk_armv7: 'Download for 32-bit ARM (older phones)', apk_amd64: 'Download for x86-64',
    apps: 'Which app', open_app: 'Open in the vps2vpn app', get_app: 'No vps2vpn app yet? Download it here (free)',
    opening: 'Opening the vps2vpn app… When the browser asks, click "Open" (tick "Always allow" and later links open the app directly). Nothing happened? Install the app first, then click the button above.',
    apps_list: [['Windows', 'the vps2vpn app (free, recommended), or Clash Verge Rev / FlClash'], ['macOS', 'Clash Verge Rev or FlClash (free)'], ['Android', 'FlClash or Hiddify (free)'], ['iPhone / iPad', 'Shadowrocket or Stash (both paid), or Karing (free)']],
    apps_tip: 'After importing, switch on "System proxy" or "VPN / TUN mode" in the app.',
    history: 'Daily usage', history_sub: 'last 30 days', more: 'Ask for more data', more_tip: 'Running low? Tell the admin how much you need and why; it applies as soon as it is approved, for this period only (until the next reset).', more_tip_nr: 'Running low? Tell the admin how much you need and why; it applies as soon as it is approved. This account has no monthly reset: the extra stays until the admin resets the usage.',
    add_gb: 'Extra GB', reason: 'Why (optional)', send: 'Send request', sent: 'Sent; waiting for the admin',
    pending: 'Pending', approved: 'Approved', rejected: 'Declined', req_none: 'No requests yet.',
    invites: 'Invite friends', invites_tip: 'Share part of your quota. As soon as a friend registers, your monthly quota drops by their share until their account expires or is deleted; what they use only comes out of that share. You can revoke a code nobody has used yet; taking a share back from someone who already registered needs the admin. You always keep at least 1 GB.',
    share_limit: 'You have reached the active code limit. Revoke a code you no longer need or wait for a friend to use one.',
    share_total: 'Reserves {total} GB. You can still share {left} GB afterwards.', share_over: 'Needs {total} GB, but only {limit} GB is available. Reduce the amount or the number of uses.',
    share_invalid: 'Enter 0.1–100000 GB per person, 1–20 whole uses and 1–30 whole days.',
    code_usage: '{used}/{max} uses', code_expires: 'Valid until',
    can_share: 'You can share', quota_each: 'GB per person', uses: 'Uses', valid: 'Code valid (days)', note: 'Note (optional)', make: 'Create code',
    no_share: 'Unlimited accounts cannot share quota; ask the admin for invite codes.', share_paused: 'A paused or expired account cannot create invite codes.', share_none: 'Less than 0.1 GB left to share (you always keep at least 1 GB), so no invite code for now.', inv_none: 'No invite codes yet.', revoke: 'Revoke', revoked: 'Revoked', q_revoke: 'Revoke this invite code?', revoke_tip: '{c} can no longer be used to sign up. Accounts already created stay.', q_rotate: 'Change your subscription link?',
    st_unused: 'Usable', st_used: 'Used up', st_revoked: 'Revoked', st_expired: 'Expired', st_void: 'Unavailable', reserved: 'Kept for invite codes', reserved_tip: 'Remaining uses of your codes reserve {gb}. You can still use that data. Each code works while you have enough left for its share.', used_by: 'Registered', send_link: 'Copy sign-up link',
    invitees: 'People you invited', pw: 'Password', pw_tip: 'With a password you can sign in to the member center by name (handy if you lose the link).', pw_tip_link: 'Opened from your personal link, you can set a new password without the old one (the link itself is the key).', pw_set: 'Set password', pw_change: 'Change password', pw_old: 'Current password',
    saved: 'Saved', member_link: 'Member center', link_mode: 'This is your personal page. The link is the key: do not share it.', days: 'days',
    dv: 'My devices', dv_tip: 'Devices that connected with the vps2vpn app (1.0.29 or later) are listed here; devices using other apps are not, but they count as online. "Remove" works on the vps2vpn app only; to cut off every device, use "New subscription link" below.',
    dv_none: 'No devices yet. Connect once with the vps2vpn app and it shows up here.', dv_revoke: 'Remove', dv_unrevoke: 'Restore', dv_revoked: 'removed', dv_this: 'this device', dv_seen: 'last seen',
    dv_online: '{n} IP addresses are using this account now', dv_online_1: '1 IP address is using this account now', dv_limit: ' (limit {m})', dv_revoke_t: 'Remove this device?', dv_revoke_q: 'Remove “{d}”? It disconnects the next time it\'s online and shows that you removed it. You can restore it at any time.',
    fb: 'Feedback', fb_tip: 'Cannot connect, slow, a site will not open: tell the admin here. In the vps2vpn app, "Feedback" also attaches its diagnosis, which makes the problem easier to find.',
    fb_ph: 'For example: YouTube stopped working at 3 pm', fb_send: 'Send', fb_sent: 'Sent. The admin\'s reply will show here', fb_none: 'Nothing sent yet.',
    list_loading: 'Loading…', list_failed: 'Could not load the list', fb_read: 'Mark as read', fb_refresh: 'Refresh feedback',
    fb_kept: 'Sent. Your newer edits are still in the box and have not been sent.', fb_seen_failed: 'Could not mark replies as read',
    fb_open: 'Open', fb_done: 'Done', fb_reply: 'Reply: ', fb_new: 'new reply',
    node_maint: '{g}: down for maintenance', node_cong: '{g} is congested; another node may be faster', node_until: ' (expected back at {t})',
    notice: 'Notice from the admin', paused_quota: 'This period\u2019s quota is used up, so the account is paused. ', q_ask: 'You can ask for more below. ', q_wait: 'It resumes by itself after the reset on {date}.', q_admin: 'This account does not reset by itself; ask the admin.',
    extra: 'Top-up this period', first_use: '{n} days after first use', asked: ' (asked for {n} GB)', inv_copied: 'Sign-up link copied; your friend just opens it', dev_limit: ' (at most {n} at once)',
    paused_expired: 'The account has expired; ask the admin to extend it.', paused_devices: 'Too many devices were online at once{lim}; the account is paused for 10 minutes. Close the extra ones and it resumes by itself.', paused_other: 'The account is paused; ask the admin if this is unexpected.',
    expiring: 'The account expires in {d} days ({date}); ask the admin to extend it.', low: 'Almost out of data: {left} left.', slowed: 'This period\'s data is used up: slowed down to {mbps} Mbps until the next reset or more data.', slowed_nr: 'The data is used up: slowed down to {mbps} Mbps. This account has no monthly reset; more data brings full speed back (ask below or ask the admin).', capped: 'This account is limited to {mbps} Mbps.',
    security: 'Account security', rotate: 'New subscription link', rotate_tip: 'Shared your link by mistake? Get a new one; the old link stops working at once. Re-import it on every device.',
    rotate_q: 'The old link stops working immediately and every device must re-import.', rotated: 'Done. Import the new link into your apps.',
    rotate_q_link: 'The address of this very page stops working too, so save the new link. A password set through a link is cleared as well; set it again on the new page.',
    new_link: 'Your new subscription link', new_link_tip: 'The old link no longer works. Copy and keep this one, and re-import it on every device.', copy_short: 'Copy', close: 'Close',
    rt: 'My routing', rt_tip: 'Switches save automatically for this subscription. vps2vpn refreshes your subscription automatically. In other apps, refresh it manually. Choose “Admin’s choice” to restore the default.',
    rt_follow: 'Admin\u2019s choice', rt_on: 'On', rt_off: 'Off', rt_saved: 'Saved; it applies once the app updates the subscription',
    rt_pending: 'Your earlier changes were saved. Save again to include your latest edits.',
    rt_unsaved: 'Unsaved rule changes',
    rt_tcp_first: 'Prefer TCP', rt_tcp_first_hint: 'Try REALITY before Hysteria 2 or TUIC on networks that restrict UDP.', rt_block_ads: 'Block ads',
    rt_ai_group: 'Separate AI group', rt_ai_group_hint: 'Group services like ChatGPT, Claude and Gemini together.',
    rt_sub_compact: 'Shorter proxy list', rt_sub_compact_hint: 'With multiple servers, show only server names in “Proxy”.',
    rt_sub_flags: 'Show country flags', rt_auto_all_rates: 'Allow higher-rate servers',
    rt_auto_all_rates_hint: 'Auto can use these when all lower-rate servers are down. This uses more quota.',
    rt_lists: 'My own rules', rt_lists_tip: 'One per line: a domain (and the names under it, e.g. example.com), keyword:word, or an address block (e.g. 203.0.113.0/24). Up to {n} per list. Order: block > direct > proxy > the admin\u2019s rules. The admin\u2019s BitTorrent block and block list still apply.',
    rt_block: 'Block', rt_direct: 'Direct (no proxy)', rt_proxy: 'Through the proxy', rt_save: 'Save rules',
    wx: 'Apps cannot be opened from inside WeChat / QQ. Tap ··· at the top right and choose "Open in browser", or copy the subscription link into your app.'
  }
};
let L = (navigator.language || '').startsWith('zh') ? 'zh' : 'en';
const t = k => (T[L] && T[L][k]) || T.en[k] || k;
// a count's noun: English has a singular (key + '_1'), Chinese does not
const tn = (k, n) => (n === 1 && T[L] && T[L][k + '_1']) || t(k);
const GB = 1073741824;
// an empty number box is sent as null, not Number('') === 0: the server then asks for a number
const numOrNull = v => (v === '' ? null : Number(v));
const M = {hello: null, me: null, viewSeq: 0, sessionSeq: 0, routingDraft: {}, routingSave: null, routingSwitches: new Map()};
// A session generation also changes when the same account signs in again (A -> B -> A).
// Link rotation may finish after an ordinary home refresh, but never after leaving its session.
const memberOwner = (page = true) => {
  const session = M.sessionSeq, view = M.viewSeq;
  return () => session === M.sessionSeq && (!page || view === M.viewSeq);
};
let stopWatchingReplies = () => {};
function requireMember(owner) {
  if (!owner()) throw Object.assign(Error('member view superseded'), {superseded: true});
}
function setLang(l) { L = l === 'en' ? 'en' : 'zh'; KT = L === 'en' ? KT_EN : KT_ZH; document.documentElement.lang = L === 'zh' ? 'zh-CN' : 'en'; }
const localDay = ms => { const d = new Date(ms); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };

async function api(path, body, owner = memberOwner()) {
  requireMember(owner);
  const view = M.viewSeq;
  let r;
  try {
    r = await fetch('api/' + path, body === undefined ? {credentials: 'same-origin', cache: 'no-store'} : {
      method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', 'X-V2V': '1'}, body: JSON.stringify(body)});
  } catch (e) { requireMember(owner); throw Error(KT.net); }
  let j = {};
  try { j = await r.json(); } catch (e) { /* empty */ }
  requireMember(owner);
  if (r.status === 401 && path !== 'login') { if (view === M.viewSeq) renderLogin(); throw Error('login'); }
  if (!r.ok) throw Error(j.error || (KT.failed + ' (' + r.status + ')'));
  return j;
}
const err = e => { if (!e.superseded && e.message !== 'login') toast(e.message, 'err'); };
async function copyMemberText(text, label, owner = memberOwner()) {
  if (!owner()) return;
  const s = String(text ?? '');
  try {
    await navigator.clipboard.writeText(s);
    if (owner()) toast(KT.copied.replace(/ · $/, '') + (label ? ' · ' + label : ''));
  } catch (e) {
    // A denied clipboard promise can complete after logout; do not reopen the old secret in a modal.
    if (owner()) await modal({title: KT.manual, text: KT.manual_tip, input: true, value: s, multiline: s.includes('\n'), confirm: KT.ok});
  }
}
const field = (label, input, hint) => h('label', {class: 'field'}, h('span', null, label), input, hint ? h('em', null, hint) : null);
const panel = (title, sub, right, ...body) => h('div', {class: 'panel'},
  h('div', {class: 'panel-h'}, h('h3', null, title), sub ? h('span', {class: 'sub'}, sub) : null, right ? h('div', {class: 'right'}, right) : null),
  h('div', {class: 'panel-b'}, ...body));
const chip = (kind, text) => h('span', {class: 'chip ' + kind}, text);
const brand = () => {
  const logo = M.hello && M.hello.brand_logo, name = (M.hello && M.hello.node_name) || 'vps2vpn';
  document.title = name;
  return h('div', {class: 'brand'}, logo ? h('span', {class: 'seal logo'}, h('img', {src: logo, alt: ''})) : h('span', {class: 'seal'}, sealText(M.hello && M.hello.brand_seal)),
    h('div', null, h('b', null, name), h('small', null, L === 'zh' ? '会员中心' : 'MEMBER')));
};
// a day as the member reads it: 11月26日 / Nov 26, and 2026年11月26日 / Nov 26, 2026 when it is not this year.
// Takes the server's own 'YYYY-MM-DD' (expire_day, next_reset_day) or a timestamp.
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const dateStr = v => {
  if (!v) return t('never');
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(typeof v === 'string' ? v : localDay(v * 1000));
  if (!m) return String(v);
  const y = +m[1], mo = +m[2], d = +m[3], same = y === new Date().getFullYear();
  return L === 'zh' ? (same ? '' : y + '年') + mo + '月' + d + '日' : MONTHS[mo - 1] + ' ' + d + (same ? '' : ', ' + y);
};
// WeChat and QQ open links in their own browser, which cannot hand clash:// etc. to an app
const inChatApp = () => /MicroMessenger|QQ\//i.test(navigator.userAgent || '');
const onWindows = () => /Windows/i.test(navigator.userAgent || '') && !inChatApp();
function appDownloads(client, android) {
  const files = client?.files || {};
  const link = (href, label = t('get_app')) => h('a', {class: 'muted m-download', href, target: '_blank', rel: 'noopener noreferrer'}, label);
  if (!android) return link(files.windows || (!Object.keys(files).length && client?.url) || 'https://github.com/xydadada/vps2vpn-client/releases/latest');
  const apks = client?.android_apks || {};
  if (apks.universal) return link(apks.universal, t('apk_universal'));
  const builds = ['arm64', 'armv7', 'amd64'].filter(arch => apks[arch]);
  if (builds.length) return builds.map(arch => link(apks[arch], t('apk_' + arch)));
  return /\.apk$/i.test(files.android || '') ? link(files.android) : null;
}
// Opened on Windows, the page hands the subscription to the vps2vpn app by itself, once per browser and
// subscription (the browser asks first). It is remembered only when something took the focus, the browser's
// question or the app: with no app installed nothing happens, and the next visit tries again.
const OPENED_KEY = 'v2v-app-opened';
let autoOpenTried = false;
const linkTag = v => { let x = 2166136261; for (let i = 0; i < v.length; i++) { x ^= v.charCodeAt(i); x = Math.imul(x, 16777619); } return (x >>> 0).toString(36); };
function autoOpenApp(link, sub) {
  if (autoOpenTried || !link || !sub) return false;
  autoOpenTried = true;
  const tag = linkTag(sub);
  let seen;
  try { seen = JSON.parse(localStorage.getItem(OPENED_KEY) || '[]'); } catch { seen = []; }
  if (!Array.isArray(seen)) seen = [];
  if (seen.includes(tag)) return false;
  let timer = 0;
  const vis = () => { if (document.hidden) took(); };
  const stop = () => { clearTimeout(timer); removeEventListener('blur', took); document.removeEventListener('visibilitychange', vis); };
  function took() { stop(); try { localStorage.setItem(OPENED_KEY, JSON.stringify([...seen, tag].slice(-20))); } catch {} }
  // after the page is drawn, so it shows behind the browser's question; a custom scheme leaves the page as it is
  setTimeout(() => {
    addEventListener('blur', took); document.addEventListener('visibilitychange', vis);
    timer = setTimeout(stop, 5000);
    location.href = link;
  }, 300);
  return true;
}
const chatBanner = () => inChatApp() ? h('div', {class: 'alert warn', id: 'chat-app'}, icon('alert'), t('wx')) : null;

// the page could not load: the brand, one plain sentence (never the server's raw words) and a retry button
function failPage(msg, again) {
  Theme.apply(Theme.get());     // hello may have failed before the theme was set
  const b = h('button', {class: 'btn', onclick: async () => { b.disabled = true; await again(); }}, icon('refresh'), t('retry'));
  const why = msg === KT.net ? KT.net : /^internal error/.test(msg) || !msg ? t('fail_server') : errText(msg);
  document.body.replaceChildren(h('main', {class: 'm-wrap m-fail'}, h('header', {class: 'm-top'}, brand()),
    h('div', {class: 'panel'}, h('div', {class: 'empty-state'}, h('span', {class: 'es-ic'}, icon('alert')), h('b', null, t('fail_title')), h('p', null, why), b))));
}

/* ---------- sign in / register (the split layout of the console) ---------- */
function frame(card) {
  const cv = h('canvas', {'aria-hidden': 'true'});
  const art = h('section', {class: 'login-art'}, brand(),
    h('div', null, h('h2', {style: 'white-space:pre-line'}, t('art_h')), h('p', null, t('art_p')),
      h('div', {class: 'points'}, h('span', null, icon('shield'), t('art_1')), h('span', null, icon('bolt'), t('art_2')), h('span', null, icon('gauge'), t('art_3')))), cv);
  document.body.replaceChildren(h('div', {class: 'login'}, art, h('section', {class: 'login-form'}, h('div', {class: 'login-card'}, card))));
  Ticker.add({el: cv, tick(tm) {
    return drawAmbientWaves(cv, tm, [['#3fe0c5', .62], ['#7b93ff', .74], ['#ff6b4a', .86]], 1);
  }});
}
function renderLogin(code) {
  stopWatchingReplies();
  const view = ++M.viewSeq;
  ++M.sessionSeq;
  M.me = null;
  M.routingDraft = {};
  M.routingSave = null;
  M.routingSwitches.clear();
  const reg = code !== undefined;
  const f = {name: h('input', {type: 'text', autocomplete: 'username', required: true, maxlength: '32'}),
    pw: h('input', {type: 'password', autocomplete: reg ? 'new-password' : 'current-password', required: true}),
    pw2: h('input', {type: 'password', autocomplete: 'new-password'}), code: h('input', {type: 'text', value: code || '', placeholder: 'XXXXX-XXXXX', autocomplete: 'off', required: reg})};
  const b = h('button', {class: 'btn primary', type: 'submit'}, reg ? t('register') : t('login'));
  const msg = h('div', {class: 'err', role: 'status'});
  const sw = h('button', {class: 'btn ghost', type: 'button', onclick: () => reg ? renderLogin() : renderLogin('')}, reg ? t('have_account') : t('have_code'));
  const form = h('form', {class: 'stack'}, chatBanner(), h('div', {class: 'kicker'}, t('kicker')), h('h1', null, reg ? t('register') : t('login')),
    h('p', {class: 'intro'}, reg ? t('reg_intro') : t('login_intro')),
    reg ? field(t('code'), f.code) : null, field(t('name'), f.name), field(reg ? t('password_new') : t('password'), f.pw),
    reg ? field(t('password2'), f.pw2) : null, b, msg, sw);
  form.onsubmit = async e => {
    e.preventDefault(); msg.textContent = '';
    if (reg && f.pw.value !== f.pw2.value) { msg.textContent = t('mismatch'); return; }
    b.disabled = true;
    try {
      await api(reg ? 'register' : 'login', reg ? {code: f.code.value, name: f.name.value.trim(), password: f.pw.value} : {name: f.name.value.trim(), password: f.pw.value});
      if (view !== M.viewSeq) return;
      // hello was fetched before signing in, when the server leaves the admin's notice out: ask again
      const hello = await api('hello').catch(() => M.hello);
      if (view !== M.viewSeq) return;
      M.hello = hello;
      history.replaceState(null, '', location.pathname); await renderHome(); window.scrollTo(0, 0);
    } catch (er) { if (view !== M.viewSeq || er.superseded) return; if (!reg) f.pw.value = ''; msg.textContent = er.message === 'wrong name or password' ? t('wrong') : errText(er.message); b.disabled = false; }
  };
  frame(form); (reg && !code ? f.code : f.name).focus();
}

/* ---------- the dashboard ---------- */
async function renderHome() {
  stopWatchingReplies();
  const view = ++M.viewSeq;
  try {
    const data = await api('me');
    if (view !== M.viewSeq) return;
    if (!data.routing || !data.sub_url || data.sub_url !== M.me?.sub_url || data.name !== M.me?.name) {
      M.routingDraft = {};
      M.routingSave = null;
      M.routingSwitches.clear();
    }
    M.me = data;
  } catch (e) { if (view === M.viewSeq && e.message !== 'login') failPage(e.message, renderHome); return; }
  const me = M.me, used = me.used_up + me.used_down, q = me.quota_gb ? Math.max(0, (me.quota_eff || 0) * GB) : null;   // null = unlimited; 0 = a capped plan that shared everything
  const frac = q == null ? 0 : q > 0 ? used / q : 1;
  const reason = {quota: 'r_quota', expired: 'r_expired', manual: 'r_manual', remote: 'r_remote', devices: 'r_devices'}[me.disabled_reason] || 'r_manual';
  const owner = memberOwner();
  const logoutBtn = M.hello.mode === 'login' ? (() => {
    const b = h('button', {class: 'btn ghost', title: t('logout'), 'aria-label': t('logout')}, icon('out'), h('span', {class: 'm-logout-t'}, t('logout')));
    b.onclick = async () => {
      if (!owner()) return;
      b.disabled = true;
      ++M.sessionSeq;                 // sign-out intent invalidates old receipts before the network answers
      M.routingSave = null;
      M.routingSwitches.clear();
      const signingOut = memberOwner(false);
      try { await api('logout', {}, signingOut); if (signingOut()) renderLogin(); }
      catch (e) { if (signingOut()) { err(e); await renderHome(); } }
    };
    return b;
  })() : null;
  const top = h('header', {class: 'm-top'}, brand(), h('div', {class: 'm-acts'},
    h('div', {class: 'seg', role: 'group', 'aria-label': t('theme')}, ['auto', 'light', 'dark'].map(v => h('button', {'data-theme-btn': v, 'aria-label': t('theme_' + v), title: t('theme_' + v)}, icon(v === 'auto' ? 'auto' : v === 'light' ? 'sun' : 'moon')))),
    logoutBtn));
  const percent = q == null ? '∞' : frac >= 10 ? '999%+' : fmt.pct(frac);
  const ringBox = h('div', {class: 'ring-box'}, h('div', {class: 'chart'}), h('div', {class: 'lbl'}, h('b', null, percent), h('small', null, q == null ? t('quota') : t('used'))));
  const stat = (k, v) => h('div', null, h('small', null, k), h('b', null, v));
  const on = me.online;
  const dev = on ? (on.devices != null ? on.devices : on.ips.length) : 0;
  const hero = h('div', {class: 'panel m-hero'}, h('div', {class: 'panel-b'},
    h('div', {class: 'm-hello'}, h('h1', null, me.name),
      me.enabled ? chip('ok', t('ok')) : chip(me.disabled_reason === 'devices' ? 'warn' : 'bad', t(reason)),
      on ? chip('info', t('online_now') + (dev ? ' · ' + dev + ' ' + tn('devices', dev) : '')) : chip('off', t('offline'))),
    h('div', {class: 'm-usage'},
      h('div', {class: 'm-balance'}, ringBox, h('div', {class: 'm-totals'},
        // Unused invitations do not reduce the amount the account can use (#373).
        q != null ? stat(t('left'), fmt.bytes(Math.max(0, q - used))) : null,
        stat(t('used'), fmt.bytes(used)), stat(t('quota'), q != null ? fmt.bytes(q) : t('unlimited')))),
      h('div', {class: 'm-stats'},
        stat(t('reset'), me.next_reset ? dateStr(me.next_reset_day || me.next_reset) : t('none')),
        stat(t('expires'), !me.expire_at && me.expire_after_days ? t('first_use').replace('{n}', me.expire_after_days) : dateStr(me.expire_day || me.expire_at)),
        stat('↓ ' + t('down'), fmt.bytes(me.used_down)), stat('↑ ' + t('up_'), fmt.bytes(me.used_up)),
        me.extra_gb ? stat(t('extra'), '+' + me.extra_gb + ' GB') : null,
        me.shared_gb ? stat(t('shared'), me.shared_gb + ' GB') : me.invited_by ? stat(t('invited_by'), me.invited_by) : null))));
  const days = h('div', {class: 'chart h160'});
  const im = me.import;
  const ua = navigator.userAgent || '';
  const android = /Android/i.test(ua);
  const mobile = android || /iPhone|iPad|iPod/i.test(ua) || (/Macintosh/i.test(ua) && navigator.maxTouchPoints > 1);
  const showApp = im.vps2vpn && (onWindows() || (android && !inChatApp()));
  const qr = h('img', {class: 'qr', alt: t('scan'), src: 'api/qr'});
  // the first visit from this browser opens the app and offers to import (see autoOpenApp)
  const autoOpen = onWindows() && im.vps2vpn ? autoOpenApp(im.vps2vpn, me.sub_url) : false;
  const copy = h('button', {class: showApp ? 'btn' : 'btn primary', onclick: () => copyMemberText(me.sub_url, t('copy'), owner)}, icon('copy'), t('copy'));
  const clash = h('a', {class: 'btn', href: im.clash}, 'Clash / FlClash');
  const others = h('div', null,
    h('div', {class: 'import-grid'},
      mobile ? clash : null,
      h('a', {class: 'btn', href: im.shadowrocket_conf, title: t('sr_full_tip')}, t('sr_full')), h('a', {class: 'btn', href: im.shadowrocket}, t('sr_nodes')),
      h('a', {class: 'btn', href: im.hiddify}, 'Hiddify'), h('a', {class: 'btn', href: im.singbox}, 'sing-box'),
      h('a', {class: 'btn', href: im.stash}, 'Stash'), h('a', {class: 'btn', href: im.karing}, 'Karing'),
      h('a', {class: 'btn', href: im.v2rayng}, 'v2rayNG')),
    h('p', {class: 'muted sr-tip'}, t('sr_full_tip')));
  const link = h('div', {class: 'creds'}, me.sub_url);
  const importP = panel(t('import'), null, null, h('div', {class: mobile ? 'm-import m-phone' : 'm-import'},
    h('div', null, mobile ? null : h('p', {class: 'muted m-tip'}, t('import_tip')),
      mobile ? null : link,
      showApp ? h('div', {class: 'stack', style: 'margin:10px 0 0;gap:6px'},
        h('a', {class: 'btn primary', href: im.vps2vpn}, icon('bolt'), t('open_app')),
        autoOpen ? h('p', {class: 'muted', role: 'status', style: 'font-size:12px;margin:0'}, t('opening')) : null,
        appDownloads(me.client, android)) : null,
      mobile ? h('div', {class: 'm-actions'}, copy,
        !inChatApp() ? h('details', null, h('summary', null, t('other_apps')), others) : null,
        h('details', null, h('summary', null, t('show_link')), link),
        h('details', {class: 'm-qr'}, h('summary', null, t('other_device')), qr)) :
        [h('div', {class: 'act-grid', style: 'margin:10px 0'}, copy, clash), others]),
    mobile ? null : h('div', {class: 'm-qr'}, qr, h('small', {class: 'muted'}, t('scan')))));
  const choices = [h('ul', {class: 'm-apps'}, t('apps_list').map(([a, b]) => h('li', null, h('b', null, a), h('span', null, b)))),
    h('p', {class: 'muted m-tip'}, t('apps_tip'))];
  const apps = mobile ? h('details', {class: 'panel m-help'}, h('summary', null, t('apps')), ...choices) :
    panel(t('apps'), null, null, ...choices);
  const blocks = [];
  if (M.hello.requests && me.quota_gb) blocks.push([requestsPanel(), 2]);   // unlimited: nothing to ask for
  if (M.hello.invites) blocks.push([invitesPanel(), 4]);
  if (me.features && me.features.feedback) blocks.push([feedbackPanel(), 3]);
  if (me.features && me.features.devices) blocks.push([devicesPanel(), 3]);
  if (me.routing) blocks.push([routingPanel(), 8]);       // null: the admin keeps routing to themselves
  if (M.hello.member_url || M.hello.mode !== 'link') blocks.push([passwordPanel(), 3]);   // no member centre: no login to use it on
  const colon = L === 'zh' ? '：' : ': ';
  document.body.replaceChildren(h('div', {class: 'm-wrap'}, top,
    h('section', {class: 'page'},
      chatBanner(),
      M.hello.notice ? h('div', {class: 'alert info', style: 'white-space:pre-line'}, icon('bell'), h('div', null, h('b', null, t('notice') + colon), M.hello.notice)) : null,
      ...statusAlerts(me, used, q),
      M.hello.mode === 'link' ? h('div', {class: 'alert'}, icon('lock'), t('link_mode')) : null,
      hero,
      h('div', {class: mobile ? 'grid' : 'grid g-2-1'}, importP, apps),
      panel(t('history'), t('history_sub'), h('div', {class: 'legend'}, h('span', {style: '--c:var(--down)'}, t('down')), h('span', {style: '--c:var(--up)'}, t('up_'))), days),
      h('div', {class: 'grid g-2 m-sections'}, ...twoColumns(blocks)))));
  Theme.mount();
  new Ring(ringBox.firstChild).set(frac, frac > .9 ? 'danger' : 'down');
  new DayBars(days).set(me.history.map(x => ({day: x.day, upload: x.up, download: x.down})), dayWindow(me.today, 30));
}

// Two columns that end at about the same height. `order` puts the sections back in reading order on a phone (one column).
function twoColumns(blocks) {
  const cols = [h('div', {class: 'col'}), h('div', {class: 'col'})], height = [0, 0];
  blocks.forEach(([panel, size], i) => {
    const c = height[1] < height[0] ? 1 : 0;
    panel.style.order = i;
    height[c] += size;
    cols[c].append(panel);
  });
  return cols;
}

function statusAlerts(me, used, q) {
  const out = [], fill = (s, o) => s.replace(/\{(\w+)\}/g, (_, k) => o[k]);
  const r = me.disabled_reason;
  const msg = r === 'quota' ? t('paused_quota') + (M.hello.requests && me.quota_gb ? t('q_ask') : '') +
      (me.next_reset ? fill(t('q_wait'), {date: dateStr(me.next_reset_day || me.next_reset)}) : t('q_admin'))
    : r === 'devices' ? fill(t('paused_devices'), {lim: me.max_ips ? fill(t('dev_limit'), {n: me.max_ips}) : ''})
    : t(r === 'expired' ? 'paused_expired' : 'paused_other');
  if (!me.enabled) out.push(h('div', {class: 'alert ' + (r === 'devices' ? 'warn' : 'bad')}, icon('alert'), msg));
  else {
    const d = me.expire_at ? Math.ceil((me.expire_at * 1000 - Date.now()) / 864e5) : 0;
    if (me.expire_at && d <= 7) out.push(h('div', {class: 'alert warn'}, icon('clock'), fill(t('expiring'), {d: Math.max(0, d), date: dateStr(me.expire_day || me.expire_at)})));
    if (me.throttled) out.push(h('div', {class: 'alert warn'}, icon('alert'), fill(t(me.reset_day ? 'slowed' : 'slowed_nr'), {mbps: me.limit_mbps})));
    else if (q != null && (q > 0 ? used / q : 1) >= .9) out.push(h('div', {class: 'alert warn'}, icon('alert'), fill(t('low'), {left: fmt.bytes(Math.max(0, q - used))})));
    if (me.speed_mbps && !me.throttled) out.push(h('div', {class: 'alert'}, icon('alert'), fill(t('capped'), {mbps: me.speed_mbps})));
    // servers the admin marked (only sent when that is turned on; an older panel sends no "nodes")
    for (const n of me.nodes || []) {
      if (n.state !== 'maintenance' && n.state !== 'congested') continue;
      const text = fill(t(n.state === 'maintenance' ? 'node_maint' : 'node_cong'), {g: n.group}) + (n.note ? ' · ' + n.note : '') +
        (n.until ? fill(t('node_until'), {t: fmt.time(n.until)}) : '');
      out.push(h('div', {class: 'alert warn'}, icon('server'), text));
    }
  }
  return out;
}

function requestsPanel() {
  const owner = memberOwner();
  const me = M.me, f = {gb: h('input', {type: 'number', min: '1', max: '10000', step: 'any', required: true, value: '50'}), why: h('input', {type: 'text', maxlength: '300'})};
  const pend = me.requests.some(r => r.status === 'pending');
  const b = h('button', {class: 'btn primary', disabled: pend}, icon('plus'), t('send'));
  b.onclick = async e => {
    e?.preventDefault();
    if (pend || b.disabled || !owner() || !f.gb.reportValidity()) return;
    b.disabled = true;
    try {
      await api('request', {add_gb: numOrNull(f.gb.value), reason: f.why.value}, owner);
      if (!owner()) return;
      toast(t('sent'));
      await renderHome();
    }
    catch (e) { err(e); b.disabled = false; }
  };
  const list = me.requests.length ? h('div', {class: 'tl'}, me.requests.map(r => h('div', {class: 'tl-row'},
    h('b', {class: 'num'}, '+' + r.add_gb + ' GB' + (r.asked_gb ? t('asked').replace('{n}', r.asked_gb) : '')), h('span', {class: 'muted'}, fmt.time(r.created_at) + (r.reason ? ' · ' + r.reason : '') + (r.answer ? ' — ' + r.answer : '')),
    chip(r.status === 'approved' ? 'ok' : r.status === 'rejected' ? 'bad' : 'warn', t(r.status))))) : h('div', {class: 'muted m-tip'}, t('req_none'));
  return panel(t('more'), null, pend ? chip('warn', t('pending')) : null, h('form', {class: 'stack', onsubmit: e => e.preventDefault()},
    h('p', {class: 'muted m-tip'}, t(me.reset_day ? 'more_tip' : 'more_tip_nr')), h('div', {class: 'form-grid'}, field(t('add_gb'), f.gb), field(t('reason'), f.why)), h('div', null, b), list));
}

function memberList(list, owner, path, render) {
  let generation = 0;
  const fill = async () => {
    if (!owner()) return;
    const request = ++generation;
    const current = () => owner() && request === generation;
    list.replaceChildren(h('div', {class: 'muted m-tip', role: 'status'}, t('list_loading')));
    try {
      const data = await api(path, undefined, current);
      if (current()) render(data, current);
    } catch (e) {
      if (!current()) return;
      list.replaceChildren(h('div', {class: 'alert', role: 'alert'}, t('list_failed'),
        h('button', {class: 'btn', onclick: fill}, icon('refresh'), t('retry'))));
    }
  };
  return fill;
}

function devicesPanel() {
  const owner = memberOwner();
  const list = h('div', {class: 'tl'}), info = h('p', {class: 'muted m-tip'});
  const fill = memberList(list, owner, 'devices', (r, current) => {
    // nothing to say while no address is connected (the list below still shows the app's own devices)
    info.hidden = !r.online_ips;
    info.textContent = r.online_ips ? t(r.online_ips === 1 ? 'dv_online_1' : 'dv_online').replace('{n}', r.online_ips) + (r.max_ips ? t('dv_limit').replace('{m}', r.max_ips) : '') : '';
    list.replaceChildren(...(r.devices.length ? r.devices.map(x => {
      const b = h('button', {class: 'btn sm' + (x.revoked ? '' : ' danger')}, t(x.revoked ? 'dv_unrevoke' : 'dv_revoke'));
      b.onclick = async () => {
        if (!current() || b.disabled) return;
        if (!x.revoked && !await confirmBox(t('dv_revoke_t'), t('dv_revoke_q').replace('{d}', x.name || PLATFORM_NAMES[x.platform] || x.platform), {danger: true, confirm: t('dv_revoke')})) return;
        if (!current()) return;
        b.disabled = true;
        try { await api(`devices/${x.device_id}/${x.revoked ? 'unrevoke' : 'revoke'}`, {}, owner); if (!owner()) return; toast(t('saved')); fill(); } catch (e) { err(e); b.disabled = false; }
      };
      return deviceRow(x, t('dv_seen'), [x.this_device ? chip('info', t('dv_this')) : null, x.revoked ? chip('bad', t('dv_revoked')) : null, b]);
    }) : [h('div', {class: 'muted m-tip'}, t('dv_none'))]));
  });
  fill();
  return panel(t('dv'), null, null, h('div', {class: 'stack'}, h('p', {class: 'muted m-tip'}, t('dv_tip')), info, list));
}
function watchReplies(replies, current, badge, receipt) {
  if (!replies.size) return;
  let observer;
  const visible = new Set();
  const failed = [];
  const send = async ids => {
    if (!current() || !ids.length) return;
    try {
      const r = await api('feedback/seen', {ids}, current);
      if (!current()) return;
      if (!r.ok) throw Error(KT.net);
      M.me.feedback_unread = Math.max(0, M.me.feedback_unread - r.marked);
      badge.hidden = !M.me.feedback_unread;
    } catch (e) {
      if (!current()) return;
      failed.push(...ids);
      receipt.replaceChildren(h('span', {role: 'status'}, t('fb_seen_failed')),
        h('button', {class: 'btn', onclick: () => {
          if (!current()) return;
          receipt.replaceChildren();
          send(failed.splice(0));
        }}, t('retry')));
    }
  };
  const mark = targets => {
    if (!current() || document.hidden) return;
    const ids = [];
    for (const target of targets) {
      if (!replies.has(target)) continue;
      ids.push(replies.get(target));
      observer?.unobserve(target);
      replies.delete(target);
      visible.delete(target);
    }
    send(ids);
  };
  if (typeof IntersectionObserver === 'undefined') {
    for (const target of replies.keys()) {
      const b = h('button', {class: 'btn sm', onclick: () => { b.hidden = true; mark([target]); }}, t('fb_read'));
      target.append(b);
    }
    return;
  }
  const changed = () => mark([...visible]);
  observer = new IntersectionObserver(entries => {
    for (const e of entries) {
      if (e.isIntersecting && e.intersectionRatio >= 0.25) visible.add(e.target);
      else visible.delete(e.target);
    }
    changed();
  }, {threshold: 0.25});
  for (const target of replies.keys()) observer.observe(target);
  document.addEventListener('visibilitychange', changed);
  stopWatchingReplies = () => {
    observer.disconnect();
    document.removeEventListener('visibilitychange', changed);
    stopWatchingReplies = () => {};
  };
}

function feedbackPanel() {
  const owner = memberOwner();
  const ta = h('textarea', {rows: '3', style: 'width:100%;resize:vertical', placeholder: t('fb_ph'), 'aria-label': t('fb')});
  const list = h('div', {class: 'tl'}), b = h('button', {class: 'btn primary'}, icon('check'), t('fb_send'));
  const limit = feedbackLimit(ta, b, 1000);
  const receipt = h('div', {class: 'act-grid fb-receipt'}), badge = chip('info', t('fb_new'));
  badge.hidden = !M.me.feedback_unread;
  const load = memberList(list, owner, 'feedback?peek=1', (r, current) => {
    const replies = new Map();
    list.replaceChildren(...(r.items.length ? r.items.map(x => {
      const answer = x.answer ? h('b', {style: 'overflow-wrap:anywhere;white-space:pre-wrap'}, t('fb_reply') + x.answer) : null;
      if (answer && x.unread && x.answered_at) replies.set(answer, {id: x.id, answered_at: x.answered_at});
      return h('div', {class: 'tl-row'},
        h('span', {class: 'muted', style: 'overflow-wrap:anywhere'}, fmt.time(x.created_at) + (x.text ? ' · ' + x.text : '')),
        answer, chip(x.status === 'done' ? 'ok' : 'warn', t(x.status === 'done' ? 'fb_done' : 'fb_open')));
    }) : [h('div', {class: 'muted m-tip'}, t('fb_none'))]));
    M.me.feedback_unread = replies.size < 10 ? replies.size : Math.max(replies.size, M.me.feedback_unread || 0);
    badge.hidden = !M.me.feedback_unread;
    watchReplies(replies, current, badge, receipt);
  });
  const fill = () => {
    if (!owner()) return;
    stopWatchingReplies();
    receipt.replaceChildren();
    return load();
  };
  let attempt;
  b.onclick = async () => {
    if (!owner() || !limit.update()) return;
    const text = ta.value;
    if (attempt?.text !== text) attempt = {text, request_id: globalThis.crypto?.randomUUID?.()};
    limit.setBusy(true);
    try {
      const sent = await api('feedback', {...attempt, client: {platform: 'web', version: 'web'}}, owner);
      if (!owner()) return;
      if (!sent.ok || !sent.id) throw Error(KT.net);
      attempt = null;
      const edited = ta.value !== text;
      if (!edited) ta.value = '';
      toast(t(edited ? 'fb_kept' : 'fb_sent'));
      fill();
    } catch (e) { err(e); }
    finally { limit.setBusy(false); }
  };
  fill();
  return panel(t('fb'), null, badge, h('div', {class: 'stack'},
    h('p', {class: 'muted m-tip'}, t('fb_tip')), h('div', null, ta, limit.count), h('div', {class: 'act-grid'}, b,
      h('button', {class: 'btn', onclick: fill}, icon('refresh'), t('fb_refresh'))), receipt, list));
}
function invitesPanel() {
  const owner = memberOwner();
  const me = M.me;
  if (me.capacity == null) return panel(t('invites'), null, null, h('p', {class: 'muted m-tip'}, t('no_share')), invList());
  // the server refuses these anyway: say why instead of a form that can only fail
  const why = !me.enabled || (me.expire_at && me.expire_at * 1000 <= Date.now()) ? 'share_paused'
    : me.invite_limit_reached ? 'share_limit' : me.capacity + 1e-12 < 0.1 ? 'share_none' : '';
  if (why) return panel(t('invites'), null, null, h('p', {class: 'muted m-tip'}, t(why)), invList());
  const initial = me.capacity >= 1 ? Math.min(10, Math.floor(me.capacity)) : Math.max(0.1, Math.floor(me.capacity * 1000) / 1000);
  const f = {gb: h('input', {type: 'number', min: '0.1', max: '100000', step: 'any', required: true, value: String(initial)}),
    uses: h('input', {type: 'number', min: '1', max: '20', required: true, value: '1'}), days: h('input', {type: 'number', min: '1', max: '30', required: true, value: '7'}),
    note: h('input', {type: 'text', maxlength: '100'})};
  const b = h('button', {class: 'btn primary'}, icon('key'), t('make'));
  const summary = h('p', {role: 'status', 'aria-live': 'polite'});
  // Keep normal balances short. Near a boundary, show enough digits to explain a refusal.
  const amount = (n, exact = false) => exact ? String(+n.toPrecision(12)) : String(+n.toFixed(4));
  // What is still left to give: two digits are plenty, rounded down so that the number shown can really be given.
  const spare = n => n < 1 ? amount(n) : String(Math.floor(n * 100 + 1e-6) / 100);
  let saving = false;
  const preview = () => {
    const gb = numOrNull(f.gb.value), uses = numOrNull(f.uses.value), days = numOrNull(f.days.value);
    const valid = gb >= 0.1 && gb <= 100000 && Number.isInteger(uses) && uses >= 1 && uses <= 20 &&
      Number.isInteger(days) && days >= 1 && days <= 30;
    const total = gb * uses, left = me.capacity - total;
    const over = left < -Math.max(1e-12, total * 1e-15);
    summary.textContent = !valid ? t('share_invalid') : t(over ? 'share_over' : 'share_total')
      .replace('{total}', amount(total, over)).replace('{limit}', amount(me.capacity, over)).replace('{left}', spare(Math.max(0, left)));
    summary.className = !valid || over ? 'alert warn' : 'muted m-tip';
    b.disabled = saving || !valid || over;
    return !b.disabled;
  };
  for (const input of [f.gb, f.uses, f.days]) input.oninput = preview;
  preview();
  b.onclick = async e => {
    e?.preventDefault();
    if (!owner() || !preview()) return;
    saving = true;
    b.disabled = true;
    try {
      const r = await api('invite', {quota_gb: numOrNull(f.gb.value), max_uses: numOrNull(f.uses.value), valid_days: numOrNull(f.days.value), note: f.note.value}, owner);
      if (!owner()) return;
      if (r.register_url) await copyMemberText(r.register_url, t('inv_copied'), owner); else await copyMemberText(r.code, t('code'), owner);
      if (!owner()) return;
      await renderHome();
    } catch (e) { err(e); saving = false; preview(); }
  };
  return panel(t('invites'), null, chip('info plain', t('can_share') + ' ' + spare(me.capacity) + ' GB'), h('div', {class: 'stack'},
    h('p', {class: 'muted m-tip'}, t('invites_tip')),
    me.reserved_gb ? h('p', {class: 'muted m-tip'}, t('reserved_tip').replace('{gb}', fmt.bytes(me.reserved_gb * GB))) : null,
    h('form', {class: 'stack', onsubmit: e => e.preventDefault()},
      h('div', {class: 'form-grid'}, field(t('quota_each'), f.gb), field(t('uses'), f.uses), field(t('valid'), f.days), field(t('note'), f.note)),
      summary, h('div', null, b)), invList()));
}
function invList() {
  const owner = memberOwner();
  const me = M.me;
  const rows = me.invites.map(i => {
    const revBtn = i.status === 'unused' ? (() => {
      const b = h('button', {class: 'btn sm'}, t('revoke'));
      b.onclick = async () => {
        if (!owner()) return;
        if (!await confirmBox(t('q_revoke'), t('revoke_tip').replace('{c}', i.code), {danger: true, confirm: t('revoke')})) return;
        b.disabled = true;
        try { await api('invite-revoke', {id: i.id}, owner); if (!owner()) return; toast(t('revoked')); await renderHome(); } catch (e) { err(e); b.disabled = false; }
      };
      return b;
    })() : null;
    return h('div', {class: 'tl-row'},
      h('code', {class: 'code-chip'}, i.code),
      h('span', {class: 'muted'}, i.quota_gb + ' GB · ' + t('code_usage').replace('{used}', i.uses).replace('{max}', i.max_uses) +
        (i.used_by.length ? ' · ' + t('used_by') + ' ' + i.used_by.join(', ') : '') + ' · ' + t('code_expires') + ' ' + fmt.time(i.valid_until)),
      h('span', {class: 'tl-acts'}, i.void ? chip('bad', t('st_void')) : chip(i.status === 'unused' ? 'ok' : 'off', t('st_' + i.status)),
        i.status === 'unused' && !i.void && i.register_url ? h('button', {class: 'btn sm', title: t('send_link'), 'aria-label': t('send_link'), onclick: () => copyMemberText(i.register_url, t('send_link'), owner)}, icon('link')) : null,
        revBtn));
  });
  const sep = L === 'zh' ? '：' : ': ', joiner = L === 'zh' ? '，' : ', ';
  const who = me.invitees.length ? h('div', {class: 'muted m-tip'}, t('invitees') + sep + me.invitees.map(x => x.name + ' (' + x.quota_gb + ' GB' + (x.active ? '' : ', ' + t('paused').toLowerCase()) + ')').join(joiner)) : null;
  return h('div', {class: 'stack'}, rows.length ? h('div', {class: 'tl'}, rows) : h('div', {class: 'muted m-tip'}, t('inv_none')), who);
}

// The member's own routing (#468): each switch follows the admin or is on / off for this account only (saved at
// once), and three short lists of their own (saved with the button).
function routingPanel() {
  const owner = memberOwner();
  const r = M.me.routing;
  const rows = Object.entries(r.switches).map(([k, v]) => {
    const followLabel = () => {
      const state = t(v.admin ? 'rt_on' : 'rt_off');
      return t('rt_follow') + (L === 'zh' ? `（${state}）` : ` (${state})`);
    };
    const opts = [[null, followLabel()], [true, t('rt_on')], [false, t('rt_off')]];
    const btns = opts.map(([val, label]) => h('button', {type: 'button', 'aria-pressed': String(v.mine === val)}, label));
    const seg = h('div', {class: 'seg', role: 'group', 'aria-label': t('rt_' + k)}, ...btns);
    // A home refresh may have read the old switch before this write committed. Let the
    // replacement row follow the same request, independently of the other switches.
    const followSwitch = async request => {
      btns.forEach(x => { x.disabled = true; });
      try {
        const j = await request;
        if (!owner()) return;
        v.mine = j.routing.switches[k].mine; v.admin = j.routing.switches[k].admin;
        btns[0].replaceChildren(followLabel());
        toast(t('rt_saved'));
      } catch (e) { if (owner()) err(e); }
      if (!owner()) return;
      M.routingSwitches.delete(k);
      btns.forEach((x, n) => { x.disabled = false; x.setAttribute('aria-pressed', String(v.mine === opts[n][0])); });
    };
    if (M.routingSwitches.has(k)) followSwitch(M.routingSwitches.get(k));
    btns.forEach((b, i) => { b.onclick = () => {
      const val = opts[i][0];
      if (v.mine === val || !owner() || M.routingSwitches.has(k)) return;
      const request = api('routing', {switches: {[k]: val}}, memberOwner(false));
      M.routingSwitches.set(k, request);
      return followSwitch(request);
    }; });
    const hint = T[L]['rt_' + k + '_hint'];
    return h('div', {class: 'm-rt-row'}, h('div', {class: 'm-rt-label'}, h('b', null, t('rt_' + k)),
      hint ? h('small', null, hint) : null), seg);
  });
  const ta = {}, draft = M.routingDraft;
  const unsaved = h('span', {class: 'muted m-tip', role: 'status'}, t('rt_unsaved'));
  const savedText = k => (r.lists[k] || []).join('\n');
  const track = () => {
    if (r !== M.me?.routing) return;
    const submitted = M.routingSave?.changes;
    for (const k of Object.keys(ta)) {
      // Reverting to the old value is still an edit while a different value is being saved.
      // A refreshed panel compares that draft against the new server response.
      if (ta[k].value === savedText(k) && (submitted?.[k] === undefined || ta[k].value === submitted[k])) delete draft[k];
      else draft[k] = ta[k].value;
    }
    const pending = Object.keys(draft).length > 0;
    unsaved.hidden = !pending;
    return pending;
  };
  for (const k of ['block', 'direct', 'proxy']) {
    ta[k] = h('textarea', {rows: '3', class: 'mono', spellcheck: 'false', autocapitalize: 'off', oninput: track,
      placeholder: k === 'direct' ? 'example.com' : k === 'block' ? 'ads.example.com' : 'keyword:example'}, draft[k] ?? savedText(k));
  }
  track();
  const save = h('button', {class: 'btn primary'}, icon('check'), t('rt_save'));
  // An invite refresh can read the old lists before the write reaches the server.
  // Each replacement panel watches the same request. Only the current one applies its reply.
  const followSave = async ({lists, changes, request}) => {
    save.disabled = true;
    try {
      const j = await request;
      if (!owner()) return;
      M.routingSave = null;
      for (const k of Object.keys(ta)) {
        // A refresh may already have picked up another tab's newer value for a
        // list this save never wrote. Keep that baseline and any local draft.
        if (!(k in changes) && savedText(k) !== lists[k]) continue;
        r.lists[k] = j.routing.lists[k] || [];
        if (ta[k].value === lists[k]) ta[k].value = savedText(k);
      }
      const pending = track();
      toast(t(pending ? 'rt_pending' : 'rt_saved'));
    } catch (e) {
      if (!owner()) return;
      M.routingSave = null;
      track();
      err(e);
    }
    save.disabled = false;
  };
  if (M.routingSave) followSave(M.routingSave);
  save.onclick = () => {
    if (!owner() || M.routingSave) return;
    const lists = {block: ta.block.value, direct: ta.direct.value, proxy: ta.proxy.value};
    // Keep the full snapshot for edits made during the request, but only write changed
    // lists: a second tab may have replaced one we never touched. An empty string clears it.
    const changes = Object.fromEntries(Object.entries(lists).filter(([k, text]) => text !== savedText(k)));
    if (!Object.keys(changes).length) return;
    M.routingSave = {lists, changes, request: api('routing', {lists: changes}, memberOwner(false))};
    return followSave(M.routingSave);
  };
  return panel(t('rt'), null, null, h('div', {class: 'stack'},
    h('p', {class: 'muted m-tip'}, t('rt_tip')), h('div', {class: 'm-rt'}, ...rows),
    h('h4', {class: 'm-rt-h'}, t('rt_lists')), h('p', {class: 'muted m-tip'}, t('rt_lists_tip').replace('{n}', r.max)),
    field(t('rt_block'), ta.block), field(t('rt_direct'), ta.direct), field(t('rt_proxy'), ta.proxy), h('div', null, save, ' ', unsaved)));
}

function passwordPanel() {
  const owner = memberOwner(), session = memberOwner(false);
  const me = M.me, f = {old: h('input', {type: 'password', autocomplete: 'current-password'}), nw: h('input', {type: 'password', autocomplete: 'new-password'})};
  const b = h('button', {class: 'btn'}, icon('lock'), me.has_login ? t('pw_change') : t('pw_set'));
  b.onclick = async () => { b.disabled = true; try { await api('password', {old: f.old.value, new: f.nw.value}, owner); if (!owner()) return; toast(t('saved')); await renderHome(); } catch (e) { err(e); b.disabled = false; } };
  const rot = h('button', {class: 'btn'}, icon('refresh'), t('rotate'));
  const byLink = M.hello.mode === 'link';
  rot.onclick = async () => {
    if (!owner()) return;
    if (!await confirmBox(t('q_rotate'), t(byLink ? 'rotate_q_link' : 'rotate_q'), {confirm: t('rotate')})) return;
    if (!owner()) return;
    rot.disabled = true;
    let r;
    try { r = await api('rotate', {}, session); } catch (e) { err(e); rot.disabled = false; return; }
    if (!session()) return;
    // Show the new link before anything else: in link mode this page's own address has just stopped working.
    const ok = await modal({title: t('new_link'), text: t('new_link_tip') + '\n\n' + r.sub_url.replace(/(.{24})/g, '$1​'), confirm: t('copy_short'), cancel: t('close')});
    if (!session()) return;
    if (ok) await copyMemberText(r.sub_url, t('copy'), session);
    if (!session()) return;
    toast(t('rotated'));
    if (r.base) { location.replace(r.base); return; }
    await renderHome();
  };
  const sep = L === 'zh' ? '：' : ': ';
  return panel(t('security'), null, null, h('div', {class: 'stack'}, h('p', {class: 'muted m-tip'}, t('pw_tip') + (byLink && me.has_login ? (L === 'zh' ? '' : ' ') + t('pw_tip_link') : '')),
    h('div', {class: 'form-grid'}, me.has_login && !byLink ? field(t('pw_old'), f.old) : null, field(t('password_new'), f.nw)), h('div', null, b),
    h('p', {class: 'muted m-tip', style: 'margin-top:8px'}, t('rotate_tip')), h('div', null, rot),
    M.hello.member_url ? h('div', {class: 'muted m-tip'}, t('member_link') + sep, h('a', {href: M.hello.member_url}, M.hello.member_url)) : null));
}

async function boot() {
  const owner = memberOwner();
  let hello;
  try { hello = await api('hello', undefined, owner); } catch (e) { if (owner() && !e.superseded) failPage(e.message, boot); return; }
  if (!owner()) return;
  M.hello = hello;
  setLang(M.hello.language); Theme.apply(Theme.get());
  document.title = (M.hello.node_name || 'vps2vpn') + ' · ' + t('title');
  const reg = (location.hash.match(/register=([A-Z0-9-]+)/i) || [])[1];
  if (M.hello.mode === 'login' && reg !== undefined) return renderLogin(reg);
  if (!M.hello.logged_in) return renderLogin();
  renderHome();
}
boot();
