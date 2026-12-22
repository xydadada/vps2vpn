'use strict';
/* vps2vpn panel. Built on kit.js, the component kit of the original admin console. No framework, no external scripts. */
const T = {
  zh: {
    welcome: '欢迎使用 vps2vpn', welcome_sub: '三步把这台服务器变成你自己的 VPN，其他都已经自动设好。',
    art_h: '一台服务器，\n一个属于你的 VPN。', art_p: '三种协议随时切换，订阅一键导入 Clash 和小火箭，流量、到期、证书、告警全自动。',
    art_1: 'VLESS + REALITY · Hysteria 2 · TUIC v5', art_2: '自动证书、自动调优、自动备份', art_3: '一键体检，发现问题时给出修复方法',
    admin: '管理员账号', username: '用户名', password: '密码（至少 8 位）', password2: '再输一次密码',
    first_user: '第一个用户的名字', server_addr: '服务器地址（IP 或域名，已自动识别；修改后订阅链接也会改变，需要把新链接重新发给大家）',
    next: '下一步', back: '上一步', build: '开始搭建', building: '搭建中，大约 10 秒…',
    advanced: '高级选项（不了解时请保持默认）', lang: '语言 / Language',
    time_zone: '每月重置按哪个时区', tz_server: '服务器自己的时间',
    login: '登录', login_intro: '输入安装时设置的管理员账号。连续输错 8 次会锁定 10 分钟。', logout: '退出登录', wrong: '用户名或密码错误',
    nav_main: '运营', nav_infra: '服务器', nav_home: '总览', nav_users: '用户', nav_settings: '协议与设置', nav_system: '体检与维护',
    k_home: '管理面板', k_users: '管理面板', k_settings: '管理面板', k_system: '管理面板',
    al_go: '查看', al_quota: n => n + ' 个用户的流量已用完', al_req: n => n + ' 条流量申请待处理', al_fb: n => n + ' 条用户反馈待处理', cap_since: d => d + '起', jump: '跳到',
    srv_add: '添加服务器', srv_code_alt: '已经装好了？用加入码添加',
    live: '实时吞吐', down: '下行', up_: '上行', online: '在线连接', users_n: '个用户', active_n: '正常', paused_n: '停用',
    month: '近 30 天额度用量', today: '今日', avg7: '近 7 日均', server: '服务器', mem: '内存', load: '负载', uptime: '已运行',
    live_chart: '实时流量', live_sub: '服务器网卡 · 3 分钟', days_chart: '每日流量', days_sub: '近 30 天，全部用户',
    services: '服务状态', running: '运行中', stopped: '未运行', off: '已关闭', unknown: '未知',
    users: '用户', add_user: '添加用户', name: '名字', quota: '流量上限 (GB，0 = 不限)', expire: '到期日（留空 = 永久）',
    reset_day: '每月几号重置流量（0 = 不重置）', passed_on: '服务器、限速和设备上限也同步给了它邀请的 {n} 个账号。', period_ends: '已保存。改了重置日：这一期用到 {d} 才重置（不会马上清零），之后每月按新的日子重置。', note: '备注', save: '保存', cancel: '取消', del: '删除',
    used: '已用', unlimited: '不限', never: '永久', status: '状态', expires: '到期', last_seen: '最近使用', sub_fetched: '最近拉取订阅', sub_never: '还没有 App 拉取过', sub_app: '拉取订阅的 App',
    enabled: '正常', r_quota: '流量用完', r_expired: '已到期', r_manual: '手动停用', r_remote: '主服务器停用', search: '搜索名字或备注', sort_users: '用户排序', usage_quota: '已用 / 额度',
    share: '订阅', share_tip: '把链接或二维码发给用户：手机扫码，或在 App 里「从 URL 导入」。',
    copy: '复制订阅链接', open_page: '打开导入页面', open_app: '在 vps2vpn 客户端中打开', rotate: '更换订阅链接', reset: '清零流量',
    confirm_del: '删除后该用户的链接立即失效，不能恢复。', confirm_rotate: '旧链接会立刻失效，需要把新链接重新发给该用户。',
    confirm_reset: '这个用户本期已用的流量会归零。', enable: '启用', disable: '停用', edit: '编辑', usage: '用量', actions: '操作',
    seal_char: '面板 Logo 上的字', seal_char_hint: '一个字，比如店名的第一个字；留空显示 V。也可以在下面上传图片。',
    logo: 'Logo', logo_pick: '上传图片', logo_reset: '恢复默认', logo_big: '图片太大，最多 64 KB', logo_hint: 'PNG、JPEG、WebP 或 GIF，最多 64 KB，方形最好看，上传后代替上面的字；名字用「节点名字」。显示在管理面板和会员中心。',
    s_basic: '基本', s_proto: '协议（可同时开，App 里随时切换）', s_route: '分流', s_cert: '证书',
    node_name: '节点名字（显示在 App 里）', support_url: '客服 / 帮助链接（App 里显示，http(s):// 或 tg://，留空不显示）', sub_update_hours: '订阅自动更新间隔（小时，1–168；更换服务器或修改设置后，App 多久能获取到）', tune: '自动网络调优（BBR + 按内存调整缓冲区）',
    reality: 'VLESS + REALITY', reality_d: 'TCP + TLS。UDP 不通时可尝试；稳定性和可达性取决于实际网络。',
    reality_target: '伪装网站', reality_port: 'TCP 端口', test_targets: '自动挑最快的伪装网站',
    hy2: 'Hysteria 2', hy2_d: 'UDP + QUIC。网络有丢包时可尝试；速度取决于实际网络，建议与 TCP 对比。', hy2_port: 'UDP 端口', hy2_hop: 'UDP 端口跳跃（单端口限速时可尝试，仍需 UDP）',
    hy2_hop_range: '跳跃端口范围', hy2_obfs: '混淆密码（可留空；QUIC 被过滤时可尝试，仍需 UDP）',
    tuic: 'TUIC v5', tuic_d: 'UDP + QUIC。另一种可选传输，需与 Hysteria 2 实测比较。', tuic_port: 'UDP 端口',
    block_ads: '屏蔽广告', block_bt: '禁止 BT 下载走服务器（防止机房投诉）', ai_group: '单独的「AI 服务」分组（ChatGPT、Claude、Gemini 等）', block_quic: '走代理的网站不用 QUIC（HTTP/3），浏览器和 App 自动改用 TCP：经代理时更快，有丢包时快几倍；直连的国内网站不受影响',
    ipv6_nodes: '同时提供 IPv6 节点（IPv4 网络较慢时可以改用）',
    tcp_first: 'TCP 优先：在 vps2vpn 客户端和 Clash 格式的软件里先用 Reality，再用 Hysteria 2 / TUIC（适合 UDP 常被限速的网络；sing-box 格式的软件只把 Reality 排在前面，自动测速不按顺序）',
    sub_flags: '服务器名前加国旗（按服务器测到的所在国家；名字里已经有国旗的不再加）',
    sub_compact: '多台服务器时，「节点选择」只列出各台服务器，不再列出每台服务器的每个节点（普通 Clash / FlClash 里列表更短；vps2vpn 客户端里单个节点的推荐和状态标记会少一些）',
    auto_all_rates: '「自动选择」在低倍率服务器都无法连接时，也可以换到高倍率服务器（默认不换，避免成员不知不觉多扣流量）',
    cert_mode: '证书方式', cert_auto: '自动申请免费证书（Let\'s Encrypt，支持纯 IP）', cert_self: '只用自签名证书',
    domain: '域名（可选）', email: '邮箱（可选，证书快过期时提醒）', cert_now: '立即申请证书',
    cert_ok: '受信任证书', cert_self_s: '自签名证书', cert_self_tip: '代理连接仍然加密，但浏览器会提示不安全，订阅链接也会改用 HTTP：链接和其中的账号信息可能在传输途中被读取或篡改。建议放行 TCP 80，申请受信任证书。',
    cert_st_ok: '上次申请证书成功。', cert_st_failed: '上次申请证书失败。最常见的原因是云服务商的防火墙没有放行 TCP 80。点击查看原因。',
    unsaved: '有修改未保存', quick_saved: '已保存', saved: '已保存，生效中…', change_pw: '修改管理员密码', old_pw: '当前密码', new_pw: '新密码',
    backup: '备份与恢复', backup_tip: '每天自动备份一次（保留 14 天）。更换服务器时下载备份，在新服务器上恢复即可。',
    download_backup: '下载备份', restore: '从备份恢复', restore_ok: '已恢复', confirm_restore: '恢复会覆盖当前所有用户、邀请码和设置。', retry: '重试',
    ports: '防火墙端口', ports_tip: '需要在云服务商的防火墙 / 安全组里放行这些端口（服务器自己的防火墙已自动放行）。',
    logs: '最近日志', restart: '重启代理服务', rules_refresh: '立即更新分流规则', rules_age: '分流规则更新于', ago: '前', version: '版本',
    days: '天', hours: '小时', minutes: '分钟', bbr: 'BBR 加速', yes: '已开启', no: '未开启',
    setup_bad: '这个设置链接无效。请用安装完成时屏幕上显示的完整链接打开。',
    pw_mismatch: '两次密码不一样', pw_short: '密码至少 8 位', done_title: '完成！', done_sub: '下面是你的订阅，扫码或点击按钮导入到 App 即可使用。',
    import_to: '一键导入', apps_hint: 'Windows 推荐 vps2vpn 客户端（免费），也可以用 Clash Verge Rev / FlClash；Mac 用 Clash Verge Rev / FlClash，安卓用 FlClash / Hiddify，苹果手机用 Shadowrocket / Stash / Karing。',
    ai: 'AI 可用性', ai_tip: '从这台服务器测试能不能用 Claude、ChatGPT、Gemini。结果只作参考，封号还和支付方式、使用习惯有关。', ai_run: '重新检测', ai_never: '还没有检测过，请点击「重新检测」（约 10 秒）。', ai_where: '位置', ai_net: '网络', ai_kind: 'IP 类型', ai_at: '检测时间', ai_others: '其他服务器', ai_ok: '能用', ai_blocked: '地区不支持', ai_unreachable: '无法连接', ai_unknown: '不确定',
    doctor: '一键体检', doctor_tip: '无法连接或速度变慢时，先点击这里，它会逐项检查并告诉你如何修复。', doctor_run: '开始体检', doctor_ok: '全部正常', doctor_bad: '个问题', doctor_unknown: '项无法判断', doctor_none: '没有检查结果',
    fix_one: '自动修复', fix_all: '一键修复', fix_running: '修复中，稍后自动重新体检…', fix_done: '修好了', fix_partly: '有几项没修好，看下面的说明',
    q_fix: '自动修复这些问题？', fix_heavy_camouflage: '会改用另一个伪装网站：之后大家的 App 要更新一次订阅，REALITY 节点才能用。',
    fix_heavy_reinstall: '会重新安装一次 vps2vpn（大约 1–2 分钟，用户和设置都保留，代理会断开几秒）。', fix_plain: '使用中的连接可能断开几秒，之后自动重连。',
    upg: '版本与升级', upg_current: '当前版本', upg_latest: '最新版本', upg_checked: '检查于', upg_check: '检查更新', upg_new: v => '有新版本 ' + v,
    upg_uptodate: '已经是最新版', upg_unknown: '还没检查过', upg_check_failed: '暂时无法连接 GitHub，查不到最新版本，稍后会自动再查',
    upg_go: v => '一键升级到 ' + v, upg_notes: '更新说明',
    q_upgrade: (v, all) => (all ? '把全部服务器升级到 ' : '升级到 ') + v + '？', upg_tip: '大约 1–2 分钟。升级前自动备份；新版本起不来会自动退回旧版本。期间代理会断开几秒，之后自动重连，用户和设置都保留。',
    upg_running: v => '升级到 ' + v + ' 中，大约 1–2 分钟，页面会自动刷新…', upg_ok: v => '已升级到 ' + v,
    upg_failed: v => '上次升级到 ' + v + ' 没成功，已自动退回原来的版本，服务正常。', upg_log: '安装日志',
    upg_auto: '自动升级：有新版本时，在每天最空闲的时段（按最近一天的流量算）自动升级全部服务器（主服务器先升，子服务器一台一台来）',
    upg_busy: '已经在升级了', upg_err: '没能开始升级：',
    srv_upg: v => '升级到 ' + v, srv_upg_run: '升级中', srv_upg_failed: '上次升级没成功，已退回原来的版本：',
    srv_upg_old: v => '版本 ' + v + ' 较旧：在那台服务器上运行一次安装命令升级（升级后就能在这里一键升级）',
    srv_invite: '用一行命令添加新服务器', srv_invite_tip: '在新服务器上粘贴运行下面这行命令（root 或能用 sudo 的账号）。它会安装 vps2vpn 并自动加入这里，不用打开新服务器的面板，也不用复制加入码。24 小时内有效，只能用一次。装完屏幕上会列出要在云防火墙放行的端口，放行后它会自己加入。', srv_invite_name: '显示名字（可不填，默认用它所在的城市）', srv_invite_make: '生成命令',
    mv: '搬到新服务器', mv_tip: '主服务器要换机器时用：点击后输入管理员密码，得到一行命令，在新服务器上粘贴运行（root 或能用 sudo 的账号）。新服务器会用同一个面板端口安装，直接从这台拷走全部账号、设置和子服务器，管理员账号密码不变。命令 2 小时内有效，只能用一次。有域名的话之后只要把域名解析改到新服务器；没有域名时，这台会把大家的 App 转到新服务器，等没人再从这里来时再关掉这台。',
    mv_make: '生成搬家命令', mv_done: (h, n) => '这台已搬到 ' + h + '：不再同步子服务器、不再发 Telegram 消息。' + (n ? '最近 3 天还有 ' + n + ' 个账号从这里拉订阅（已自动转到新服务器），等变成 0 再关掉这台。' : '最近没有人再从这里拉订阅，可以关掉这台了。'),
    mv_undo: '撤销搬家', q_mv_undo: '撤销搬家？', mv_undo_tip: '这台会重新同步子服务器、发 Telegram 消息。新服务器也在运行时，两台会一起同步子服务器：请先关掉新服务器。',
    cfw: '让面板自己放行云防火墙（可选）', cfw_tip: '目前支持 AWS Lightsail。在 AWS 控制台为面板建一个只能改防火墙的访问密钥（权限只要 lightsail:GetInstances 和 lightsail:OpenInstancePublicPorts），填在下面。之后面板需要的端口会自己放行，更换端口时也一样。只会添加规则，不会删掉你自己加的。密钥只存在这台服务器上，不进备份。',
    cfw_key: 'Access key ID', cfw_secret: 'Secret access key', cfw_region: '区域（可不填，会自动识别，如 ap-southeast-1）', cfw_save: '保存并放行', cfw_sync: '再放行一次', cfw_off: '删除密钥',
    cfw_on: '已连接', cfw_opened: '已放行：', cfw_failed: '放行失败：',
    upg_all_go: v => '一键升级全部服务器到 ' + v,
    upg_all_tip: n => (n ? '先升级这台主服务器，再一台一台升级 ' + n + ' 台子服务器。' : '') + '每台升级前自动备份，升级后检查代理是否都正常；不正常就自动退回原来的版本并停下，不会再去升级别的服务器。每台大约 1–2 分钟，期间那台的节点断开几秒。不用守着，结束后发 Telegram 告诉你结果。',
    upg_all_run: '全部服务器升级中', upg_all_main: '主服务器', upg_all_wait: '升级中…', upg_all_left: n => '还有 ' + n + ' 台排队',
    upg_all_ok: v => '全部服务器已升级到 ' + v, upg_all_stop: v => '升级到 ' + v + ' 停下了', upg_all_rb: '，已自动退回原来的版本',
    upg_all_skip: {paused: '已暂停，没动', unreachable: '无法连接，没动', old: '版本太旧，要在那台运行一次安装命令', removed: '已删除'},
    upg_nodes_behind: n => n + ' 台子服务器不是最新版',
    q_srv_upgrade: n => '升级「' + n + '」？', srv_upg_tip: '那台服务器会自己从 GitHub 下载最新正式版、核对校验值后安装，大约 1–2 分钟，期间那台的节点断开几秒；新版本起不来会自动退回旧版本。',
    fix: '怎么修', tg: 'Telegram 告警', tg_tip: '流量快用完、有用户被停用、服务停止或 IP 变化时给你发消息。① 在 Telegram 找 @BotFather 发送 /newbot 创建一个机器人，把它给的 token 粘贴到下面；② 点击「在 Telegram 中打开并配对」，在 Telegram 里点击「开始」，这里会自动连接。',
    tg_token: '机器人 token', tg_connect: '连接', tg_off: '关闭告警', tg_on: '告警已开启', tg_no_chat: '找不到匹配的私聊配对消息：发送下面的完整命令后，再点击「连接」。', tg_bad: 'token 不对，请从 @BotFather 重新复制。',
    tg_pair: '或者手动把下面这行命令发送到与机器人的私聊（不要发送到群组），再点击「连接」：',
    tg_open: '在 Telegram 中打开并配对', tg_open_tip: '粘贴 token 后点击下面的按钮，Telegram 打开机器人后点击「开始」（Start），这里会自动连接。', tg_waiting: '等待在 Telegram 中点击「开始」…',
    tg_repair: '旧版或从备份恢复的 Telegram 收件人尚未验证，告警和备份已暂停。请向原机器人私聊发送下面的配对命令，再点击「连接」；如果沿用原 token，可以留空。',
    refresh: '刷新', syncing: '同步中…', synced: '已同步', theme_auto: '跟随系统', theme_light: '浅色', theme_dark: '深色',
    no_users: '还没有用户，点击右上角添加。', proto_one: '至少要开一种协议',
    copy_btn: '复制', nav_feedback: '用户反馈', tab_feedback: '反馈', k_feedback: '管理面板', nav_members: '会员与邀请', nav_servers: '多服务器', nav_monitor: '监控与风控', k_members: '管理面板', k_servers: '管理面板', k_monitor: '管理面板',
    tab_home: '总览', tab_users: '用户', tab_members: '会员', tab_servers: '服务器', tab_monitor: '监控', tab_settings: '设置', tab_system: '体检',
    online_now: '在线', devices: '个设备', shared_out: '分给邀请的人', extra_now: '本期临时加量（下次重置或手动清零时取消）', extra_gone: '本期临时加量也会一起取消。', invited_by: '邀请人', eff_quota: '实际可用额度', plan: '套餐', history: '每日用量', history_sub: '近 30 天',
    member_login: '会员中心登录', member_login_tip: '设置密码后，该用户可以用用户名和密码登录会员中心（查看用量、申请流量、邀请朋友）。不设密码也能通过订阅链接看到同样的页面。',
    login_on: '已设置密码', login_off: '未设置密码', set_pw: '设置 / 重置密码', clear_pw: '取消密码登录', pw_cleared: '已取消', pw_ph: '新密码（至少 8 位）', pw_first: '先在左边输入新密码（至少 8 位），再点击「设置 / 重置密码」',
    requests: '流量申请', req_none: '没有待处理的申请。', request_reason: '申请理由', approve: '批准', reject: '拒绝', approve_gb: '本期增加的流量（GB）', approve_tip: '留空 = 按申请的数量批准。增加的流量在下次重置或手动清零时失效。没有重置日的账号会保留到手动清零。', answer: '回复（可选）', asked: '（申请了 {n} GB）',
    pending: '待处理', approved: '已批准', rejected: '已拒绝',
    invites: '邀请码', inv_tip: '管理员邀请码：自定义额度和有效期，不占用任何人的流量。会员也可以在会员中心用自己的额度生成邀请码。',
    inv_make: '生成邀请码', inv_quota: '每个账号的流量 (GB，0 = 不限)', inv_life: '账号有效期（天，0 = 永久）', inv_uses: '可使用次数', inv_valid: '邀请码几天内有效', inv_reset: '每月几号重置（0 = 不重置）',
    inv_none: '还没有邀请码。', inv_by: '生成者', inv_admin: '管理员', revoke: '撤销', copy_code: '复制邀请码', copy_link: '复制注册链接',
    st_unused: '可用', st_used: '已用完', st_revoked: '已撤销', st_expired: '已过期', st_void: '暂不可用', used_by: '注册了',
    member_centre: '会员中心', member_url: '会员中心地址（发给会员，或附在邀请码后面）', member_enabled: '开启会员中心', member_invites: '允许会员用自己的额度邀请朋友', member_requests: '允许会员申请增加流量', member_routing: '允许会员自己设置分流：「分流」里除 BT 以外的开关，和自己的直连 / 走代理 / 屏蔽列表（每类最多 100 条，只影响他自己的订阅；禁止 BT 和你的屏蔽列表他改不了）', own_routing: '分流', own_routing_on: '会员自己改过', member_notice: '给会员的公告（显示在会员中心顶部，留空则不显示）', save_notice: '保存公告',
    servers: '已加入的服务器', servers_tip: '只有一台服务器时，不需要设置这一页。有第二台（例如新加坡 + 美国）时在下面添加：之后每个人的订阅里会同时包含两台服务器的节点，流量计入同一个额度，用户只在这台服务器上管理。', code_tip: '在那台服务器的面板打开「多服务器」页，复制它的「加入码」，粘贴到这里。',
    join_code: '本机加入码', join_tip: '只在反过来、要让这台服务器被另一台管理时使用：把这串字符复制到另一台面板的「多服务器」页面。它相当于这台服务器的钥匙，请勿发给他人。', reset_key: '更换加入码',
    reset_key_tip: '旧加入码立即失效。主服务器需要先移除本机，再用新的加入码重新添加。', add_server: '添加服务器', paste_code: '粘贴子服务器的加入码', server_name: '显示名字（如「东京」）',
    no_servers: '还没有加入其他服务器。', sync_failed: '同步失败', sync_failed_why: '同步失败，点击查看原因', last_sync: '同步于', sync_now: '立即同步', remove: '移除', remove_tip: '移除后，订阅里不再有这台服务器的节点。面板会立即通知那台服务器删除从这里同步过去的账号，并记上它们最后用的流量。', remove_unreached: '已移除。那台服务器目前无法连接，面板会每隔几分钟再通知它，它一上线就会删除从这里同步过去的账号（最多等待 30 天）。', leaving: '等它上线', leaving_wait: '已移除，无法连接：等它上线后通知它删除从这里同步过去的账号（最多再等 {d} 天）', leaving_forget: '直接删除', leaving_forget_tip: '面板不再通知那台服务器。从这里同步过去的账号在那边会一直可用，流量也不再计入这里，除非在那台服务器面板的「多服务器」页点击「更换加入码」。',
    client_upd: 'vps2vpn 客户端更新', client_ver: '最新版本号（留空 = 按服务器上的安装包自动判断）', client_url: '下载链接（留空 = 用服务器上的安装包）', client_notes: '更新说明（可选，显示给用户）',
    client_tip: '面板会自动从 GitHub 获取最新的 vps2vpn 客户端（带签名的 Windows 安装包和安卓 APK），放进下面这个文件夹；使用 vps2vpn 客户端（1.0.9 及以上）的用户会在后台下载、校验签名，点击一次即可安装并重启。使用 Clash Verge、FlClash、小火箭等其他软件的用户不受影响，也收不到这个更新。也可以自己把安装包和同名 .sig 文件放进去，其他都不用填写。',
    client_auto_update: '自动从 GitHub 获取最新客户端（只要带发布签名的）',
    client_traffic_rank: '在客户端里显示「流量排行」（每个应用实时用了多少流量；仅 vps2vpn 客户端支持）',
    client_node_status: '向客户端公布服务器状态（维护中、拥堵；仅 vps2vpn 客户端支持）',
    node_status: '服务器状态', node_status_tip: '服务器需要维护或拥堵时，在这里标记。vps2vpn 客户端会把维护中的服务器标灰，自动选择节点时跳过，拥堵的排到后面；用户手动选择的节点仍然可以连接。其他软件看不到这些状态，只在「维护中」时在订阅公告里显示一句（Hiddify、Happ 等会显示），会员中心顶部也会显示。订阅里的节点名称不变；维护中的服务器不会被「自动选择」选中（所有软件都一样，但其他软件要等下次更新订阅才生效，所以请提前标记）。',
    st_state: '状态', st_ok: '正常', st_maint: '维护中', st_cong: '拥堵', st_note: '说明（可不填，最多 100 字）', st_until: '到这个时间自动恢复正常（可不填）',
    st_this: '（本机）',
    client_devices: '让客户端登记设备（会员能看到自己的设备、移除其中某一台；仅 vps2vpn 客户端支持）',
    dv: '设备', dv_tip: '这里列出用 vps2vpn 客户端（1.0.29 及以上）连接过的设备；其他软件的设备不在列表中，但计入「同时在线」。「移除」只对 vps2vpn 客户端有效；要让所有设备都无法连接，请使用下方的「更换订阅链接」。',
    dv_none: '还没有设备登记。', dv_revoke: '移除', dv_unrevoke: '恢复', dv_revoked: '已移除', dv_seen: '最后在线',
    client_feedback: '允许会员发反馈（vps2vpn 客户端带诊断和日志；会员中心网页只能写文字）',
    fb: '用户反馈', fb_tip: '会员在 vps2vpn 客户端里点击「反馈」，或在会员中心写几句话，就会出现在这里。日志和 IP 地址在发送前和保存前都已打码。保留 30 天，不进入备份。',
    fb_none: '还没有反馈。', fb_open: '待处理', fb_done: '已处理', fb_view: '详情', fb_hide: '收起', fb_answer: '回复并标为已处理', fb_answer_ph: '回复会员（会显示在该用户的客户端和会员中心里，最多 500 字）',
    fb_resume: '继续回复', fb_kept: '已回复。新输入的内容还没发送，选择「继续回复」可查看。',
    fb_mark: '标为已处理', fb_reopen: '改回待处理', fb_del: '删除', fb_del_q: '删除这条反馈？', fb_diag: '诊断结果', fb_log: '日志', fb_copy: '复制日志', fb_replied: '已回复：',
    client_found: (v, p) => `服务器上找到安装包：版本 ${v}（${p}），只有订阅链接有效的人能下载。`, client_none: d => `服务器上还没有安装包。放进 ${d} 即可。`, client_unsigned: n => `缺少签名文件：${n}。App 只装带签名的安装包，请把 GitHub 发布页上同名的 .sig 文件一起放进来。`,
    renew: '服务器到期提醒', renew_at: '这台 VPS 哪天到期（续费日）', renew_note: '在哪里续费（例如 AWS Lightsail）',
    renew_tip: '填写后，到期前 7 天、3 天、1 天和当天会用 Telegram 提醒你，总览页也会提示。不填写则不提醒。如果按月付费，每次续费后改成下个月的日期。',
    renew_left: n => n > 0 ? `服务器还有 ${n} 天到期，请及时续费` : n === 0 ? '服务器今天到期，请马上续费' : `服务器已过期 ${-n} 天，请检查是否已续费`,
    renew_clear: '不提醒',
    line_down: (n, name) => `最近 24 小时有 ${n} 个用户的 vps2vpn 客户端报告「${name}」无法连接（使用其他软件的用户不会报告）`,
    line_far: '（属于其他服务器的节点，请到那台服务器的面板处理）',
    change_port: '更换端口', change_port_q: name => `把「${name}」更换到一个新的随机端口？`,
    change_port_tip: '端口被运营商封锁或限速时使用。更换后，大家的软件更新一次订阅即可使用（vps2vpn 客户端和多数软件会按「订阅自动更新间隔」自动更新，默认 12 小时；小火箭等未开启自动更新的软件需要手动更新）。云服务器自带防火墙的（如 AWS Lightsail、阿里云、腾讯云），还需要在云控制台放行新端口。',
    port_changed: p => `已更换到端口 ${p}。请让大家更新订阅；云防火墙也需要放行这个端口。`,
    port_changed_fw: (p, f) => `已更换到端口 ${p}，但系统防火墙放行失败（${f}）：请手动放行。`,
    managed_by: '本机正被主服务器管理：', remote_user: '这个账号来自主服务器「{m}」，由它统一管理：流量、到期、暂停和删除都请在主服务器的面板里改，这里改了也会被下次同步覆盖。', server_month: '本机本月流量', cap: '每月流量上限 (GB，0 = 不限)', cap_day: '每月几号开始计算', cap_tip: '很多 VPS 按月限流量。到 80% 和 100% 时 Telegram 提醒你（不会自动断网）。',
    monitor: '网站连通监控', monitor_tip: '服务器每 5 分钟自己访问一次这些网站，记录能不能打开、多快。用户说「某某网站打不开」时先看这里。', run_now: '立即检测',
    region: '网站看到的地区', chatgpt_ok: 'ChatGPT 可用', chatgpt_bad: 'ChatGPT 不支持这个地区', speed: '服务器下载速度', uptime24: '24 小时可用率', median: '中位延迟',
    no_data: '还没有数据，请点击「立即检测」。', monitor_enabled: '自动监控（每 5 分钟）',
    abuse: '风控观察', abuse_tip: '只观察、不自动封：发现有人短时间连几百个目标（像扫描/跳板）、很多 IP 同时用一个账号（链接被转发）、大量发邮件端口连接时，记下来并发 Telegram 提醒，由你决定要不要停用。',
    abuse_guard: '开启风控观察', scan_now: '立即扫描', streams: '连接', targets: '目标', ports_n: '端口', addrs: 'IP', flags: '信号', f_fanout: '大范围扫描', f_shared: '多人共用', f_mail: '发邮件',
    e_timeout: '超时', e_reset: '连接被重置', e_dns: '域名解析失败', e_tls: 'TLS 握手失败', e_other: '打不开', events: '最近记录', no_events: '还没有记录。', coverage: '覆盖', abuse_none: '当前没有在线连接。', abuse_unavail: '无法读取在线连接（请检查服务是否运行）', abuse_never: '还没有扫描过。', ok_quiet: '正常',
    f_all: '全部', f_online: '在线', f_active: '正常', f_paused: '已停用', f_soon: '7 天内到期', f_low: '快用完',
    s_id: '按添加顺序', s_name: '按名字', s_used: '按用量', s_exp: '按到期日', s_seen: '按最近使用',
    selected: '已选', sel_all: '全选', clear_sel: '取消选择', b_reset: '清零流量', b_extend: '延期', b_addgb: '永久提高上限', b_rotate: '更换订阅链接',
    extend_days: '延长多少天（没有设置到期日的用户不受影响）', add_gb_q: '每个用户的流量上限永久提高多少 GB（每月都有效；不限量的用户不受影响）', bulk_done: '已处理', still_n: '其中 {n} 个已到期或流量用完，启用后马上又暂停了：请先延期或加流量。', still_expired: '已到期，启用后马上又暂停了：请先把到期日往后改。', still_quota: '流量已用完，启用后马上又暂停了：请先清零流量或调高上限。',
    confirm_bulk_del: '删除后，这些用户的链接立即失效，不能恢复。', confirm_bulk_rotate: '这些用户的旧链接立即失效，需要把新链接重新发给他们。',
    batch_add: '批量添加', export_csv: '导出表格', batch_prefix: '名字前缀（生成 前缀-01、前缀-02…）', batch_count: '数量（1–200）', batch_made: '已创建',
    max_ips: '同时在线上限（按同时连接的 IP 数计算：同一个 Wi‑Fi 下的多台设备算一台；0 = 不限）', speed_mbps: '限速 Mbps（0 = 不限）', throttle_mbps: '流量用完后降速到 Mbps（0 = 直接停用）',
    srv_pick: '可用服务器', srv_all: '全部服务器（以后加入的也算）', srv_none: '至少选一台服务器', limited_now: '限速中', slowed: '已降速',
    shaper_off: '这台服务器的内核不支持按账号限速（容器 VPS 常见），限速设置在这台上不生效。设了「用完后降速」的账号，流量用完后在这台上会停用，不会降速；如果它能用的其他服务器支持限速，会在那些服务器上降速继续用。',
    rate: '倍率', rate_tip: '这台服务器的流量按几倍计入额度（机场常见做法，如 ×2 表示 1 GB 记 2 GB；0 = 不计）', rate_this: '本机倍率', rate_set: '设置倍率',
    inv_limits: '限速与服务器', exp_mode: '到期方式', exp_never: '永久有效', exp_date: '指定日期', exp_first: '首次使用后开始计时', exp_days: '从今天起多少天',
    exp_first_days: '首次使用后多少天到期', exp_waiting: '首用后', r_devices: '设备超限', dev_limit: '设备上限', reset_on: '每月 {d} 号重置', srv_pause: '暂停这台（上面的账号全部停用）', srv_resume: '恢复这台', no_match: '没有符合条件的用户。',
    sec: '登录安全', totp: '两步验证（2FA）', totp_tip: '开启后，登录时除了密码，还要输入手机验证器 App（Google Authenticator、Microsoft Authenticator、1Password 等）里的 6 位数字。即使密码泄露，他人也无法登录。',
    totp_on: '已开启', totp_off: '未开启', totp_enable: '开启两步验证', totp_disable: '关闭两步验证', totp_scan: '① 用验证器 App 扫码（或手动输入下面的密钥）　② 填入 App 显示的 6 位数字',
    totp_code: '6 位验证码', totp_need: '请输入验证器 App 里的 6 位数字', totp_pw: '输入管理员密码确认关闭', pw_again: '为了安全，请再输入一次管理员密码', totp_confirm: '确认开启',
    logins: '最近登录', login_ok: '登录成功', login_fail: '密码错误', login_fail2fa: '验证码错误', sessions: '已登录的设备', logout_others: '退出其他所有设备', no_logins: '还没有记录。',
    routing_custom: '自定义分流', routing_tip: '每行一个域名，自动包含子域名（写 example.com 就包括 www.example.com）。也可以写 IP 或 IP 段（如 203.0.113.0/24，只管直接连这个 IP 的连接），或 keyword:关键词（域名里带这个词就算）。优先级：屏蔽 > 直连 > 走代理，都排在内置规则之前。保存后，App 下次更新订阅时生效。',
    c_direct: '直连（不走代理）', c_proxy: '走代理', c_block: '屏蔽（拒绝连接）', ip_limit_pause: '设备超过上限时暂停 10 分钟（关掉则只提醒）',
    tg_bot: '接受机器人命令', tg_backup: '每天把备份发到 Telegram', tg_cmds: '在 Telegram 里给机器人发：/status 服务器状态 · /users 每人用量 · /user 名字 · /doctor 体检 · /fix 自动修复 · /upgrade 升级 · /ai AI 可用性 · /expiring 快到期或流量快用完的人 · /backup 立即要一份备份。只回复你自己的聊天。',
    sys24: '服务器负载', sys24_sub: 'CPU、内存 · 24 小时', net24: '服务器网络', net24_sub: '24 小时 · 每分钟一个点', cpu: 'CPU', no_hist: '每分钟记录一次，稍后再来看。', dev_events: '设备超限记录',
    q_bulk_reset: n => `清零这 ${n} 个用户的本期流量？`, confirm_bulk_reset: '本期用量会归零，临时加量也会取消。因流量用完而暂停的用户可能恢复使用。',
    selection_changed: '用户列表已变化，请核对勾选的用户后重试。',
    users_refresh_failed: '用户列表刷新失败。请刷新页面查看结果，不要重复提交。',
    q_reset: '清零本期流量？', q_rotate: '更换订阅链接？', q_del: n => `删除「${n}」？`, q_bulk_del: n => `删除这 ${n} 个用户？`, q_bulk_rotate: n => `更换这 ${n} 个用户的订阅链接？`,
    q_bulk_extend: n => `给 ${n} 个用户延期`, q_bulk_addgb: n => `提高 ${n} 个用户的流量上限`, q_bulk_addextra: n => `给 ${n} 个用户本期加流量`,
    b_addextra: '本期加流量', add_extra_q: '这一期多给多少 GB（到下次重置日自动取消，不改套餐；不限量的用户不受影响）', add_extra_one: '这一期多给多少 GB（到下次重置日自动取消，不改套餐）', add_extra_nr: '多给多少 GB（这个用户不按月重置，会一直保留到手动清零流量；不改套餐）',
    q_add_extra: n => `给 ${n} 本期加流量`, q_extend: n => `给 ${n} 延期`, extend_one: '往后延多少天（已经过期的从今天算起）', extended: '已延期', added: '已加上',
    bulk_result: (changed, skipped) => `已更新 ${changed} 个用户，跳过 ${skipped} 个`,
    skip_unlimited: '当前套餐不限量，未增加流量。', skip_no_expiry: '当前没有到期日，未延期。',
    skip_unavailable: '此用户已删除或由主服务器管理，未修改。', skip_unchanged: '未生效，请检查输入的数值。',
    req_from: '有一条流量申请：', req_open: '待处理',
    local_accts: '这台服务器由主服务器「{m}」管理，但还有 {n} 个本机自己的账号（{names}）。它们照样能连，可主服务器看不到它们，流量也不计入主服务器。用户请在主服务器上添加。',
    local_del: '删除本机账号', q_local_del: n => `删除 ${n} 个本机账号？`, local_del_tip: '只删除这台服务器自己的账号，从主服务器同步来的不受影响。用这些账号订阅链接的设备会马上断开。',
    q_revoke: '撤销这个邀请码？', revoke_tip: c => `撤销后，${c} 不能再用来注册；已经注册的账号不受影响。`, fb_del_tip: '删除后不能恢复。',
    q_remove: n => `移除「${n}」？`, q_forget: n => `不再等待「${n}」？`, q_reset_key: '更换加入码？', q_restore: '从备份恢复？',
    q_restart: '重启代理服务？', restart_tip: '使用中的连接会断开几秒，之后自动重新连接。', restart_ok: '重启',
    clear_filter: '清除筛选', reveal: '显示', hide_secret: '隐藏',
    quick_tip: '以下开关更改后立即保存。', manual_tip: '修改下方内容后，请点击「保存」。',
    kept_edits: '已保存之前的设置。新修改的内容还没有保存。', target_kept: '检测已完成，保留了你刚输入的地址。',
    refresh_kept: '已刷新数据，保留了编辑中的设置。',
    gh_repo: 'GitHub 项目主页', gh_server: '服务端', gh_client: '客户端',
    top_now: '在线排行 · Top 5', top_now_sub: '按当前实时速率排行', no_active_now: '当前暂无在线用户', dev_n: n => `${n} 台设备`,
    brand_sub: '自建 VPN', console: '管理面板', live_pill: '实时'
  },
  en: {
    welcome: 'Welcome to vps2vpn', welcome_sub: 'Three steps turn this server into your own VPN. Everything else is set up for you.',
    art_h: 'One server,\nyour own VPN.', art_p: 'Three protocols you can switch between, one-click import into Clash and Shadowrocket, and quotas, expiry, certificates and alerts handled for you.',
    art_1: 'VLESS + REALITY · Hysteria 2 · TUIC v5', art_2: 'Automatic certificates, tuning and backups', art_3: 'One-click health check that tells you how to fix things',
    admin: 'Admin account', username: 'Username', password: 'Password (8+ characters)', password2: 'Repeat password',
    first_user: 'Name of the first user', server_addr: 'Server address (IP or domain, detected automatically; changing it changes every subscription link, so send everyone the new one)',
    next: 'Next', back: 'Back', build: 'Build my VPN', building: 'Building, about 10 seconds…',
    advanced: 'Advanced (safe to skip)', lang: 'Language / 语言',
    time_zone: 'Time zone for monthly resets', tz_server: "The server's own clock",
    login: 'Sign in', login_intro: 'Use the admin account you created during setup. 8 wrong tries lock sign-in for 10 minutes.', logout: 'Sign out', wrong: 'Wrong username or password',
    nav_main: 'Operate', nav_infra: 'Server', nav_home: 'Overview', nav_users: 'Users', nav_settings: 'Protocols & settings', nav_system: 'Health & upkeep',
    k_home: 'OVERVIEW', k_users: 'USERS', k_settings: 'SETTINGS', k_system: 'SYSTEM',
    al_go: 'View', al_quota: n => n + (n === 1 ? ' user is' : ' users are') + ' out of data', al_req: n => n + (n === 1 ? ' quota request' : ' quota requests') + ' waiting', al_fb: n => n + (n === 1 ? ' feedback message' : ' feedback messages') + ' waiting', cap_since: d => 'since ' + d, jump: 'Jump to',
    srv_add: 'Add a server', srv_code_alt: 'Already installed? Add it with its join code',
    live: 'Live throughput', down: 'down', up_: 'up', online: 'Online', users_n: 'users', users_n_1: 'user', active_n: 'active', paused_n: 'paused',
    month: '30-day quota use', today: 'Today', avg7: '7-day avg', server: 'Server', mem: 'Memory', load: 'Load', uptime: 'Uptime',
    live_chart: 'Live traffic', live_sub: 'Server network · 3 minutes', days_chart: 'Daily traffic', days_sub: 'Last 30 days, all users',
    services: 'Services', running: 'running', stopped: 'stopped', off: 'off', unknown: 'unknown',
    users: 'Users', add_user: 'Add user', name: 'Name', quota: 'Quota (GB, 0 = unlimited)', expire: 'Expires (empty = never)',
    reset_day: 'Monthly reset day (0 = never)', passed_on: 'Servers, speed and device limits were also passed on to the accounts it invited ({n}).', period_ends: 'Saved. The reset day changed: this period runs until the reset on {d} (nothing is wiped now), then monthly on the new day.', note: 'Note', save: 'Save', cancel: 'Cancel', del: 'Delete',
    used: 'Used', unlimited: 'unlimited', never: 'never', status: 'Status', expires: 'Expires', last_seen: 'Last seen', sub_fetched: 'Subscription last fetched', sub_never: 'Not fetched by an app yet', sub_app: 'App that fetched it',
    enabled: 'active', r_quota: 'quota used', r_expired: 'expired', r_manual: 'paused', r_remote: 'paused by main server', search: 'Name or note', sort_users: 'Sort users', usage_quota: 'Used / quota',
    share: 'Subscription', share_tip: 'Send this link or QR code to the user. Scan it, or use "Import from URL" in the app.',
    copy: 'Copy link', open_page: 'Open import page', open_app: 'Open in the vps2vpn app', rotate: 'New subscription link', reset: 'Reset usage',
    confirm_del: 'Their link stops working immediately. This cannot be undone.', confirm_rotate: 'The old link stops working immediately; send them the new one.',
    confirm_reset: 'This account\'s usage for the current period goes back to zero.', enable: 'Enable', disable: 'Pause', edit: 'Edit', usage: 'Usage', actions: 'Actions',
    seal_char: 'Letter on the logo', seal_char_hint: 'One character, e.g. the first of your name; empty shows V. Or upload an image below.',
    logo: 'Logo', logo_pick: 'Upload image', logo_reset: 'Use default', logo_big: 'Image too large (64 KB at most)', logo_hint: 'PNG, JPEG, WebP or GIF up to 64 KB, square looks best; replaces the letter above. The name is the node name. Shown in the admin panel and the member center.',
    s_basic: 'Basics', s_proto: 'Protocols (turn on several and switch in the app)', s_route: 'Routing', s_cert: 'Certificate',
    node_name: 'Node name (shown in apps)', support_url: 'Support link shown in apps (http(s):// or tg://, empty = none)', sub_update_hours: 'Subscription refresh interval (hours, 1-168: how soon apps pick up a change)', tune: 'Automatic network tuning (BBR + buffers sized to RAM)',
    reality: 'VLESS + REALITY', reality_d: 'TCP + TLS. An option when UDP is unavailable; reliability and reachability depend on the route.',
    reality_target: 'Camouflage site', reality_port: 'TCP port', test_targets: 'Pick the fastest camouflage site',
    hy2: 'Hysteria 2', hy2_d: 'UDP + QUIC. An option for lossy routes; compare with TCP on your network.', hy2_port: 'UDP port', hy2_hop: 'UDP port hopping (may help with per-port limits; needs UDP)',
    hy2_hop_range: 'Hopping range', hy2_obfs: 'Obfuscation password (optional; may help if QUIC is filtered, needs UDP)',
    tuic: 'TUIC v5', tuic_d: 'UDP + QUIC. Another transport to compare with Hysteria 2 on your network.', tuic_port: 'UDP port',
    block_ads: 'Block ads', block_bt: 'Block BitTorrent through the server (avoids abuse complaints)', ai_group: 'Separate "AI" group (ChatGPT, Claude, Gemini…)', block_quic: 'No QUIC (HTTP/3) to proxied sites, so browsers and apps use TCP: faster through the proxy, several times faster with packet loss; sites reached directly keep it',
    ipv6_nodes: 'Also offer IPv6 entries (handy when the IPv4 route is slow)',
    tcp_first: 'TCP first: tries Reality before Hysteria 2 / TUIC in the vps2vpn app and Clash-format apps (for networks that slow UDP down; sing-box apps only list Reality first)',
    sub_flags: 'Put a country flag in front of each server\'s name (the country the server measured itself in; names that already have a flag keep it)',
    sub_compact: 'With several servers, "Proxy" lists the servers only, not every line of each (a shorter list in plain Clash / FlClash; the vps2vpn app then marks fewer single lines)',
    auto_all_rates: '"Auto" may also move to a server with a higher rate when every cheaper one is down (off: members never use more quota without choosing it)',
    cert_mode: 'Certificate', cert_auto: 'Free certificate from Let\'s Encrypt (works with a bare IP)', cert_self: 'Self-signed only',
    domain: 'Domain (optional)', email: 'E-mail (optional, expiry notices)', cert_now: 'Get certificate now',
    cert_ok: 'Trusted certificate', cert_self_s: 'Self-signed', cert_self_tip: 'Proxy connections stay encrypted, but browsers show a warning and subscription links use plain HTTP, so a link and the account details in it can be read or changed on the way. Open TCP 80 and get a trusted certificate.',
    cert_st_ok: 'The last certificate request worked.', cert_st_failed: 'The last certificate request failed, most often because TCP 80 is closed in the provider firewall. Click for the reason.',
    unsaved: 'Unsaved changes', quick_saved: 'Saved', saved: 'Saved, applying…', change_pw: 'Change admin password', old_pw: 'Current password', new_pw: 'New password',
    backup: 'Backup & restore', backup_tip: 'A backup is made every day (14 kept). To move servers, download one here and restore it on the new server.',
    download_backup: 'Download backup', restore: 'Restore from backup', restore_ok: 'Restored', confirm_restore: 'Restoring replaces all current users, invite codes and settings.', retry: 'Retry',
    ports: 'Firewall ports', ports_tip: 'Open these in your cloud provider\'s firewall / security group (the server\'s own firewall is already open).',
    logs: 'Recent log', restart: 'Restart proxy services', rules_refresh: 'Update routing rules now', rules_age: 'Routing rules updated', ago: 'ago', version: 'Version',
    days: 'd', hours: 'h', minutes: 'min', bbr: 'BBR', yes: 'on', no: 'off',
    setup_bad: 'This setup link is not valid. Open the full link shown when installation finished.',
    pw_mismatch: 'Passwords do not match', pw_short: 'Password needs 8+ characters', done_title: 'Done!', done_sub: 'Here is your subscription. Scan it or click a button to import it into an app.',
    import_to: 'Import', apps_hint: 'Windows: the vps2vpn app (free, recommended), or Clash Verge Rev / FlClash. Mac: Clash Verge Rev / FlClash. Android: FlClash / Hiddify. iPhone: Shadowrocket / Stash / Karing.',
    ai: 'AI availability', ai_tip: 'Tests from this server whether Claude, ChatGPT and Gemini work. For reference only: bans also depend on payment and usage.', ai_run: 'Check again', ai_never: 'Not checked yet. Click "Check again" (about 10 s).', ai_where: 'Location', ai_net: 'Network', ai_kind: 'IP type', ai_at: 'Checked', ai_others: 'Other servers', ai_ok: 'works', ai_blocked: 'region blocked', ai_unreachable: 'unreachable', ai_unknown: 'unsure',
    doctor: 'Health check', doctor_tip: 'Not connecting or slow? Run this first: it checks everything and tells you how to fix it.', doctor_run: 'Run check', doctor_ok: 'All good', doctor_bad: 'problems', doctor_bad_1: 'problem', doctor_unknown: 'checks unknown', doctor_unknown_1: 'check unknown', doctor_none: 'No checks ran',
    fix_one: 'Fix', fix_all: 'Fix all', fix_running: 'Fixing; the check runs again in a moment…', fix_done: 'Fixed', fix_partly: 'Some could not be fixed; see below',
    q_fix: 'Fix these problems?', fix_heavy_camouflage: 'A new camouflage site is picked: everyone\'s app must refresh its subscription once to use the REALITY line.',
    fix_heavy_reinstall: 'vps2vpn is installed again (about 1–2 minutes; users and settings are kept, the proxy drops for a few seconds).', fix_plain: 'Connections in use may drop for a few seconds, then reconnect by themselves.',
    upg: 'Version & upgrades', upg_current: 'This version', upg_latest: 'Newest version', upg_checked: 'checked', upg_check: 'Check for updates', upg_new: v => 'New version ' + v,
    upg_uptodate: 'Up to date', upg_unknown: 'Not checked yet', upg_check_failed: 'GitHub cannot be reached right now; checked again later by itself',
    upg_go: v => 'Upgrade to ' + v, upg_notes: 'Release notes',
    q_upgrade: (v, all) => (all ? 'Upgrade every server to ' : 'Upgrade to ') + v + '?', upg_tip: 'About 1–2 minutes. A backup is made first; if the new version does not start, the previous one comes back by itself. The proxy drops for a few seconds; users and settings are kept.',
    upg_running: v => 'Upgrading to ' + v + ', about 1–2 minutes; this page reloads by itself…', upg_ok: v => 'Upgraded to ' + v,
    upg_failed: v => 'The last upgrade to ' + v + ' did not work; the previous version was put back and is running.', upg_log: 'Installer log',
    upg_auto: 'Automatic upgrades: upgrade every server by itself in the day\'s quietest hour (measured from the last day\'s traffic): this one first, then the joined servers one at a time',
    upg_busy: 'An upgrade is already running', upg_err: 'The upgrade did not start: ',
    srv_upg: v => 'Upgrade to ' + v, srv_upg_run: 'Upgrading', srv_upg_failed: 'The last upgrade did not work; the previous version was put back: ',
    srv_upg_old: v => 'Version ' + v + ' is old: run the install command on that server once (after that it can be upgraded from here)',
    srv_invite: 'Add a new server with one command', srv_invite_tip: 'Paste this command on the new server (as root or an account that can use sudo). It installs vps2vpn and joins this server by itself: no need to open its panel or copy a join code. Valid for 24 hours, once. At the end it lists the ports to open in the cloud firewall; once they are open it joins by itself.', srv_invite_name: 'Name (optional; its city by default)', srv_invite_make: 'Make the command',
    mv: 'Move to a new server', mv_tip: 'When the main server changes machines: enter the admin password to get one command, and run it on the new server (as root or an account that can use sudo). The new server installs with the same panel port and copies every account, setting and joined server straight from this one; the admin login stays the same. Valid for 2 hours, once. With a domain, only the DNS changes afterwards; without one, this server sends everyone\'s apps on to the new one: switch it off once nobody comes here any more.',
    mv_make: 'Make the move command', mv_done: (h, n) => 'This server moved to ' + h + ': it no longer syncs the joined servers or sends Telegram messages. ' + (n ? n + (n === 1 ? ' account' : ' accounts') + ' fetched from here in the last 3 days (sent on to the new server): switch this one off once that is 0.' : 'Nobody fetched from here lately: you can switch this server off.'),
    mv_undo: 'Undo the move', q_mv_undo: 'Undo the move?', mv_undo_tip: 'This server syncs the joined servers and sends Telegram messages again. If the new server runs too, both would sync them: switch the new one off first.',
    cfw: 'Let the panel open the cloud firewall (optional)', cfw_tip: 'AWS Lightsail for now. In the AWS console make an access key that may only change the firewall (lightsail:GetInstances and lightsail:OpenInstancePublicPorts) and enter it below. The panel then opens the ports it needs by itself, also after a port change. It only adds rules and never removes yours. The key stays on this server and is not in backups.',
    cfw_key: 'Access key ID', cfw_secret: 'Secret access key', cfw_region: 'Region (optional, found by itself; like ap-southeast-1)', cfw_save: 'Save and open', cfw_sync: 'Open again', cfw_off: 'Remove the key',
    cfw_on: 'Connected', cfw_opened: 'Opened: ', cfw_failed: 'Could not open: ',
    upg_all_go: v => 'Upgrade all servers to ' + v,
    upg_all_tip: n => (n ? 'This server first, then the ' + n + (n === 1 ? ' joined server. ' : ' joined servers one at a time. ') : '') + 'Each one is backed up first and checked afterwards: if a proxy does not come back, that server puts its previous version back by itself and the run stops there, so the others are not touched. About 1–2 minutes each; that server\'s entries drop for a few seconds. Nothing to watch: Telegram tells you the result.',
    upg_all_run: 'Upgrading all servers', upg_all_main: 'This server', upg_all_wait: 'upgrading…', upg_all_left: n => n + ' waiting',
    upg_all_ok: v => 'Every server is on ' + v, upg_all_stop: v => 'Upgrading to ' + v + ' stopped', upg_all_rb: '; it put its previous version back',
    upg_all_skip: {paused: 'paused, left as it is', unreachable: 'unreachable, left as it is', old: 'too old: run the install command on it once', removed: 'removed'},
    upg_nodes_behind: n => n + (n === 1 ? ' joined server is' : ' joined servers are') + ' not on the newest version',
    q_srv_upgrade: n => 'Upgrade "' + n + '"?', srv_upg_tip: 'That server downloads the newest release from GitHub, checks it and installs it, about 1–2 minutes; its entries drop for a few seconds. If the new version does not start, the previous one comes back by itself.',
    fix: 'Fix', tg: 'Telegram alerts', tg_tip: 'Get a message when quota runs low, a user is paused, a service is down or the IP changes. 1) In Telegram, message @BotFather with /newbot and paste the token below. 2) Click "Open in Telegram and pair" and press Start in Telegram: this page connects by itself.',
    tg_token: 'Bot token', tg_connect: 'Connect', tg_off: 'Turn off', tg_on: 'Alerts are on', tg_no_chat: 'No matching private-chat pairing message: send the full command below, then click "Connect".', tg_bad: 'That token is not valid; copy it again from @BotFather.',
    tg_pair: 'Or send this command to your bot in a private chat yourself (not a group), then click Connect:',
    tg_open: 'Open in Telegram and pair', tg_open_tip: 'Paste the token, click the button below and press Start in the bot\'s chat: this page connects by itself.', tg_waiting: 'Waiting for Start in Telegram…',
    tg_repair: 'This legacy or restored Telegram recipient is unverified. Alerts and backups are paused. Send the pairing command below to your bot in a private chat, then reconnect. Leave the token blank to reuse the existing bot.',
    refresh: 'Refresh', syncing: 'Syncing…', synced: 'Synced', theme_auto: 'System', theme_light: 'Light', theme_dark: 'Dark',
    no_users: 'No users yet. Add one with the button above.', proto_one: 'Turn on at least one protocol',
    copy_btn: 'Copy', nav_feedback: 'Feedback', tab_feedback: 'Feedback', k_feedback: 'FEEDBACK', nav_members: 'Members & invites', nav_servers: 'Servers', nav_monitor: 'Monitor & abuse', k_members: 'MEMBERS', k_servers: 'SERVERS', k_monitor: 'MONITOR',
    tab_home: 'Home', tab_users: 'Users', tab_members: 'Members', tab_servers: 'Servers', tab_monitor: 'Monitor', tab_settings: 'Settings', tab_system: 'Health',
    online_now: 'online', devices: 'devices', devices_1: 'device', shared_out: 'Shared with invitees', extra_now: 'Top-up this period (ends at the next reset or manual reset)', extra_gone: 'The top-up for this period ends too.', invited_by: 'Invited by', eff_quota: 'Effective quota', plan: 'plan', history: 'Daily usage', history_sub: 'last 30 days',
    member_login: 'Member center sign-in', member_login_tip: 'With a password this user can sign in to the member center by name (usage, asking for more, inviting friends). Without one, their subscription link shows the same page.',
    login_on: 'password set', login_off: 'no password', set_pw: 'Set / reset password', clear_pw: 'Remove password sign-in', pw_cleared: 'Removed', pw_ph: 'New password (8+ characters)', pw_first: 'Type the new password first (8+ characters), then click "Set / reset password"',
    requests: 'Quota requests', req_none: 'No pending requests.', request_reason: 'Reason', approve: 'Approve', reject: 'Decline', approve_gb: 'GB to add this period', approve_tip: 'Clear the field to approve the requested amount. Extra data expires at the next automatic or manual reset. Without a reset day it lasts until a manual reset.', answer: 'Reply (optional)', asked: ' (asked for {n} GB)',
    pending: 'pending', approved: 'approved', rejected: 'declined',
    invites: 'Invite codes', inv_tip: 'Admin codes: any quota and lifetime, nobody is charged. Members can also make codes from their own quota in the member center.',
    inv_make: 'Create code', inv_quota: 'Quota per account (GB, 0 = unlimited)', inv_life: 'Account lifetime (days, 0 = forever)', inv_uses: 'Uses', inv_valid: 'Code valid for (days)', inv_reset: 'Monthly reset day (0 = never)',
    inv_none: 'No invite codes yet.', inv_by: 'By', inv_admin: 'admin', revoke: 'Revoke', copy_code: 'Copy code', copy_link: 'Copy sign-up link',
    st_unused: 'usable', st_used: 'used up', st_revoked: 'revoked', st_expired: 'expired', st_void: 'Unavailable', used_by: 'registered',
    member_centre: 'Member center', member_url: 'Member center address (send it to members or with an invite code)', member_enabled: 'Member center on', member_invites: 'Members may invite friends from their own quota', member_requests: 'Members may ask for more quota', member_routing: 'Members may set their own routing: the Routing switches except BitTorrent, and their own direct / proxy / block lists (up to 100 each, only their own subscription; your BitTorrent block and block list still apply)', own_routing: 'Routing', own_routing_on: 'changed by the member', member_notice: 'Notice for members (shown at the top of the member center; empty = none)', save_notice: 'Save notice',
    servers: 'Joined servers', servers_tip: 'Only one server? You can ignore this page. With a second one (say Singapore + US), add it below: every subscription then lists both servers, traffic counts against the same quota, and users are managed here only.', code_tip: 'Open the Servers page in that server\'s panel, copy its join code and paste it here.',
    join_code: 'Join code of this server', join_tip: 'Only for the other way round, when another server should manage this one: paste this code into that server\'s Servers page. It is a key to this server: keep it private.', reset_key: 'New join code',
    reset_key_tip: 'The old code stops working at once; remove and re-add this server on the main server.', add_server: 'Add server', paste_code: 'Paste the other server\'s join code', server_name: 'Display name (e.g. "Tokyo")',
    no_servers: 'No other servers yet.', sync_failed: 'sync failed', sync_failed_why: 'Sync failed; click for the reason', last_sync: 'synced', sync_now: 'Sync now', remove: 'Remove', remove_tip: 'Its entries disappear from subscriptions. The panel tells that server at once to delete the accounts it got from here, and bills their last traffic.', remove_unreached: 'Removed. That server cannot be reached right now: the panel tells it again every few minutes and it deletes the accounts it got from here as soon as it answers (waiting up to 30 days).', leaving: 'Waiting for it', leaving_wait: 'Removed, unreachable: it is told to delete the accounts it got from here once it answers (up to {d} more days)', leaving_forget: 'Stop waiting', leaving_forget_tip: 'The panel stops telling that server. The accounts it got from here keep working there, unbilled, until "New join code" is clicked on its own panel (Servers page).',
    client_upd: 'vps2vpn app updates', client_ver: 'Latest version (empty = from the installers on the server)', client_url: 'Download link (empty = the installers on the server)', client_notes: 'What is new (shown to everyone, optional)',
    client_tip: 'The panel fetches the newest vps2vpn app from GitHub (the signed Windows setup and Android APK) into the folder below. From 1.0.9 the vps2vpn app downloads it in the background, checks its signature and installs it with one click; other apps (Clash Verge, FlClash, Shadowrocket...) are not affected and get nothing from here. You can also put installers and their .sig files there yourself and leave these empty.',
    client_auto_update: 'Fetch the newest app from GitHub (signed releases only)',
    client_traffic_rank: 'Show the traffic ranking in the app (live traffic per app; the vps2vpn app only)',
    client_node_status: 'Tell the app which servers are in maintenance or congested (the vps2vpn app only)',
    node_status: 'Server status', node_status_tip: 'Mark a server that is down for maintenance or congested. The vps2vpn app greys out one in maintenance and skips it when choosing automatically, and puts a congested one last; a node picked by hand still connects. Other apps see none of this, except a line in the subscription\'s announcement during maintenance (Hiddify, Happ and others show it); the member center shows it at the top. Node names in subscriptions never change for it; a server in maintenance is left out of "Auto" in every app (other apps only after their next subscription update, so mark it ahead of time).',
    st_state: 'Status', st_ok: 'Normal', st_maint: 'Maintenance', st_cong: 'Congested', st_note: 'Note (optional, up to 100 characters)', st_until: 'Back to normal at (optional)',
    st_this: ' (this server)',
    client_devices: 'Let the app register devices (members see theirs and can remove one; the vps2vpn app only)',
    dv: 'Devices', dv_tip: 'Devices that connected with the vps2vpn app (1.0.29 or later) are listed here; devices using other apps are not, but they count as online. "Remove" works on the vps2vpn app only; to cut off every device, use "New subscription link" below.',
    dv_none: 'No devices registered yet.', dv_revoke: 'Remove', dv_unrevoke: 'Restore', dv_revoked: 'removed', dv_seen: 'last seen',
    client_feedback: 'Members may send feedback (the vps2vpn app adds its diagnosis and log; the member center sends text only)',
    fb: 'Feedback', fb_tip: 'What members send with "Feedback" in the vps2vpn app, or write in the member center. Logs and IP addresses are redacted before sending and again before they are stored. Kept 30 days, not in backups.',
    fb_none: 'No feedback yet.', fb_open: 'open', fb_done: 'done', fb_view: 'Details', fb_hide: 'Hide', fb_answer: 'Reply and mark done', fb_answer_ph: 'Reply to the member (shown in their app and in the member center, up to 500 characters)',
    fb_resume: 'Resume reply', fb_kept: 'Reply sent. Choose “Resume reply” to see your unsent edits.',
    fb_mark: 'Mark done', fb_reopen: 'Reopen', fb_del: 'Delete', fb_del_q: 'Delete this feedback?', fb_diag: 'Diagnosis', fb_log: 'Log', fb_copy: 'Copy log', fb_replied: 'Replied: ',
    client_found: (v, p) => `Installers found on the server: version ${v} (${p}); only people with a valid subscription link can download them.`, client_none: d => `No installers on the server yet. Put them in ${d}.`, client_unsigned: n => `Signature missing: ${n}. The app only installs signed installers; put the matching .sig file from the GitHub release next to it.`,
    renew: 'Renewal reminder', renew_at: 'Date this VPS must be renewed', renew_note: 'Where to renew (e.g. AWS Lightsail)',
    renew_tip: 'You get a Telegram reminder 7, 3 and 1 days before and on the day, and a note on the overview. Leave empty for no reminder.',
    renew_left: n => n > 0 ? `The server must be renewed in ${n} ${n === 1 ? 'day' : 'days'}` : n === 0 ? 'The server must be renewed today' : `The renewal date passed ${-n} ${n === -1 ? 'day' : 'days'} ago`,
    renew_clear: 'No reminder',
    line_down: (n, name) => `In the last 24 hours the vps2vpn app of ${n} ${n === 1 ? 'account' : 'accounts'} reported that ${name} does not connect (other apps do not report)`,
    line_far: ' (a node of another server: fix it in that server\'s panel)',
    change_port: 'Change port', change_port_q: name => `Move ${name} to a new random port?`,
    change_port_tip: 'For a port that gets blocked or throttled. Everyone then updates the subscription (the vps2vpn app and most others do it by themselves at the subscription refresh interval, 12 hours by default; Shadowrocket and apps without auto-update need a manual update). With a cloud firewall (AWS Lightsail, Alibaba, Tencent...) also open the new port there.',
    port_changed: p => `Moved to port ${p}. Ask everyone to update the subscription and open the port in the cloud firewall.`,
    port_changed_fw: (p, f) => `Moved to port ${p}, but host firewall failed (${f}): open it manually.`,
    managed_by: 'This server is managed by main server: ', remote_user: 'This account comes from the main server "{m}", which manages it: change quota, expiry, pausing or deleting there. Changes made here are overwritten at the next sync.', server_month: 'This server, this month', cap: 'Monthly traffic cap (GB, 0 = none)', cap_day: 'Billing period starts on day', cap_tip: 'Many VPS plans cap monthly traffic. You get a Telegram alert at 80% and 100% (nothing is cut off).',
    monitor: 'Site reachability', monitor_tip: 'Every 5 minutes the server opens these sites itself and records whether and how fast they load. Check here first when someone says a site does not work.', run_now: 'Check now',
    region: 'Region sites see', chatgpt_ok: 'ChatGPT available', chatgpt_bad: 'ChatGPT does not serve this region', speed: 'Server download speed', uptime24: '24 h availability', median: 'median',
    no_data: 'No data yet. Click "Check now".', monitor_enabled: 'Automatic checks (every 5 minutes)',
    abuse: 'Abuse watch', abuse_tip: 'Observation only, never automatic bans: accounts that hit hundreds of targets at once (scanner/relay), are used from many addresses (shared link) or send lots of mail are logged and announced on Telegram; you decide.',
    abuse_guard: 'Abuse watch on', scan_now: 'Scan now', streams: 'Streams', targets: 'Targets', ports_n: 'Ports', addrs: 'IPs', flags: 'Signals', f_fanout: 'wide scan', f_shared: 'shared', f_mail: 'mail',
    e_timeout: 'timed out', e_reset: 'connection reset', e_dns: 'DNS failed', e_tls: 'TLS failed', e_other: 'failed', events: 'Recent events', no_events: 'Nothing recorded yet.', coverage: 'Coverage', abuse_none: 'No open connections right now.', abuse_unavail: 'Could not read online connections.', abuse_never: 'Not scanned yet.', ok_quiet: 'normal',
    f_all: 'All', f_online: 'Online', f_active: 'Active', f_paused: 'Paused', f_soon: 'Expiring in 7 days', f_low: 'Almost used up',
    s_id: 'Order added', s_name: 'Name', s_used: 'Usage', s_exp: 'Expiry', s_seen: 'Last seen',
    selected: 'Selected', sel_all: 'Select all', clear_sel: 'Clear', b_reset: 'Reset usage', b_extend: 'Extend', b_addgb: 'Raise quota', b_rotate: 'New subscription links',
    extend_days: 'Days to add (accounts without an expiry are unchanged)', add_gb_q: 'GB to add to each plan for good (every month; unlimited accounts are unchanged)', bulk_done: 'Done:', still_n: '{n} of them are expired or out of quota and were paused again at once: extend or add quota first.', still_expired: 'Expired, so it was paused again at once: move the expiry date first.', still_quota: 'Out of quota, so it was paused again at once: reset its traffic or raise the quota first.',
    confirm_bulk_del: 'Their links stop working immediately. This cannot be undone.', confirm_bulk_rotate: 'Their old links stop working at once; send them the new ones.',
    batch_add: 'Add many', export_csv: 'Export CSV', batch_prefix: 'Name prefix (makes prefix-01, prefix-02 …)', batch_count: 'How many (1–200)', batch_made: 'Created',
    max_ips: 'Devices online at once (counted by IP address: several on one Wi-Fi count as one; 0 = no limit)', speed_mbps: 'Speed limit, Mbps (0 = none)', throttle_mbps: 'When the quota is used up, slow down to Mbps (0 = stop)',
    srv_pick: 'Servers it may use', srv_all: 'All servers (including ones added later)', srv_none: 'Pick at least one server', limited_now: 'Limited', slowed: 'Slowed down',
    shaper_off: 'This server\'s kernel cannot limit single accounts (common on container VPSes): speed limits do not apply here. An account set to slow down once its quota is used up stops on this server instead; on other servers it may use that can limit speed, it keeps working, slowed down.',
    rate: 'Rate', rate_tip: 'How many times this server\'s traffic counts against quotas (2× means 1 GB counts as 2 GB; 0 = free)', rate_this: 'This server\'s rate', rate_set: 'Set rate',
    inv_limits: 'Speed and servers', exp_mode: 'Expiry', exp_never: 'Never expires', exp_date: 'On a date', exp_first: 'Counted from first use', exp_days: 'Days from today',
    exp_first_days: 'Days after first use', exp_waiting: 'after first use', r_devices: 'too many devices', dev_limit: 'Device limit', reset_on: 'resets on day {d}', srv_pause: 'Pause this server (every account on it is switched off)', srv_resume: 'Resume this server', no_match: 'No users match.',
    sec: 'Sign-in security', totp: 'Two-step verification (2FA)', totp_tip: 'When on, signing in also needs the 6-digit code from an authenticator app (Google Authenticator, Microsoft Authenticator, 1Password …). A leaked password alone is not enough.',
    totp_on: 'on', totp_off: 'off', totp_enable: 'Turn on 2FA', totp_disable: 'Turn off 2FA', totp_scan: '1) Scan with your authenticator app (or type the key below)  2) Enter the 6-digit code it shows',
    totp_code: '6-digit code', totp_need: 'Enter the 6-digit code from your authenticator app', totp_pw: 'Enter the admin password to turn it off', pw_again: 'For safety, enter the admin password again', totp_confirm: 'Turn on',
    logins: 'Recent sign-ins', login_ok: 'signed in', login_fail: 'wrong password', login_fail2fa: 'wrong code', sessions: 'Signed-in devices', logout_others: 'Sign out all other devices', no_logins: 'Nothing recorded yet.',
    routing_custom: 'Custom routing', routing_tip: 'One domain per line; subdomains are included (example.com covers www.example.com). An IP or address block (203.0.113.0/24) also works, for connections made straight to that address, and so does keyword:word (any name containing the word). Block wins over direct, direct over proxy, and all of them come before the built-in rules. Apps pick changes up on their next subscription update.',
    c_direct: 'Direct (no proxy)', c_proxy: 'Through the proxy', c_block: 'Block', ip_limit_pause: 'Pause for 10 minutes when over the device limit (off = warn only)',
    tg_bot: 'Answer bot commands', tg_backup: 'Send the daily backup to Telegram', tg_cmds: 'Send your bot: /status server status · /users usage per person · /user NAME · /doctor health check · /fix repair · /upgrade upgrade · /ai AI availability · /expiring who ends or runs out soon · /backup a backup now. Only your own chat is answered.',
    sys24: 'Server load', sys24_sub: 'CPU, memory · 24 hours', net24: 'Server network', net24_sub: '24 hours · one point a minute', cpu: 'CPU', no_hist: 'Recorded once a minute; check back soon.', dev_events: 'Device limit events',
    q_bulk_reset: n => `Reset usage for ${n} ${n === 1 ? 'user' : 'users'}?`, confirm_bulk_reset: 'This clears usage and removes any top-ups for this period. Users paused for running out of data may be enabled again.',
    selection_changed: 'The list changed. Check the selected users and try again.',
    users_refresh_failed: 'Could not update the user list. Refresh the page to see the result. Do not submit again.',
    q_reset: 'Reset usage?', q_rotate: 'Change the subscription link?', q_del: n => `Delete “${n}”?`, q_bulk_del: n => `Delete ${n} ${n === 1 ? 'user' : 'users'}?`, q_bulk_rotate: n => `Change the links of ${n} ${n === 1 ? 'user' : 'users'}?`,
    q_bulk_extend: n => `Extend ${n} ${n === 1 ? 'user' : 'users'}`, q_bulk_addgb: n => `Raise the quota of ${n} ${n === 1 ? 'user' : 'users'}`, q_bulk_addextra: n => `Add data for this period to ${n} ${n === 1 ? 'user' : 'users'}`,
    b_addextra: 'Add data', add_extra_q: 'GB to add for this period only (it ends at the next reset day; the plan is unchanged; unlimited users are unchanged)', add_extra_one: 'GB to add for this period only (it ends at the next reset day; the plan is unchanged)', add_extra_nr: 'GB to add (this user has no reset day, so it stays until a manual usage reset; the plan is unchanged)',
    q_add_extra: n => `Add data for ${n}`, q_extend: n => `Extend ${n}`, extend_one: 'Days to add (an expired account counts from today)', extended: 'Extended', added: 'Added',
    bulk_result: (changed, skipped) => `Updated ${changed} ${changed === 1 ? 'user' : 'users'}, skipped ${skipped}`,
    skip_unlimited: 'This plan is unlimited. No data was added.', skip_no_expiry: 'There is no expiry date to extend.',
    skip_unavailable: 'This user was deleted or is managed by the main server. Nothing changed.', skip_unchanged: 'Nothing changed. Check the amount entered.',
    req_from: 'Asks for more data: ', req_open: 'Pending',
    local_accts: 'This server is managed by the main server "{m}", but {n} accounts of its own are still here ({names}). They keep working, yet the main server neither sees nor bills them. Add users on the main server.',
    local_del: 'Delete local accounts', q_local_del: n => `Delete ${n} local ${n === 1 ? 'account' : 'accounts'}?`, local_del_tip: 'Only this server\'s own accounts are deleted; the ones synced from the main server are not touched. Devices using their links disconnect at once.',
    q_revoke: 'Revoke this invite code?', revoke_tip: c => `${c} can no longer be used to sign up. Accounts already created stay.`, fb_del_tip: 'This cannot be undone.',
    q_remove: n => `Remove “${n}”?`, q_forget: n => `Stop waiting for “${n}”?`, q_reset_key: 'Change the join code?', q_restore: 'Restore from backup?',
    q_restart: 'Restart proxy services?', restart_tip: 'Connections in use drop for a few seconds, then reconnect by themselves.', restart_ok: 'Restart',
    clear_filter: 'Clear filters', reveal: 'Show', hide_secret: 'Hide',
    quick_tip: 'These switches save automatically.', manual_tip: 'Click "Save" to apply changes to the fields below.',
    kept_edits: 'Saved. New edits are still unsaved.', target_kept: 'Check finished. Your new address was kept.',
    refresh_kept: 'Data refreshed. Your settings edits were kept.',
    gh_repo: 'GitHub repository', gh_server: 'Server', gh_client: 'Client',
    top_now: 'Active now · Top 5', top_now_sub: 'Ranked by live speed', no_active_now: 'No one online right now', dev_n: n => n === 1 ? '1 device' : `${n} devices`,
    brand_sub: 'Self-hosted VPN', console: 'Admin console', live_pill: 'Live'
  }
};
let L = (navigator.language || '').startsWith('zh') ? 'zh' : 'en';
const t = k => (T[L] && T[L][k]) || T.en[k] || k;
// a count's noun: English has a singular (key + '_1'), Chinese does not
const tn = (k, n) => (n === 1 && T[L] && T[L][k + '_1']) || t(k);
// protocol names as the rest of the panel writes them (the server reports its internal ids)
const PROTO = {reality: 'VLESS + REALITY', vless: 'VLESS + REALITY', hy2: 'Hysteria 2', hysteria2: 'Hysteria 2', tuic: 'TUIC v5'};
const protoNames = list => [...new Set((list || []).map(p => PROTO[p] || p))];
const S = {view: 'home', data: null, days: [], daysToday: null, daysAt: 0, timer: null, charts: {}, q: '', f: 'all', sort: 'id', sel: new Set(), sys: [], sysAt: 0, livePts: [], viewSeq: 0, pageSeq: 0, drawerSeq: 0, refreshSeq: 0, loadSeq: 0, daysSeq: 0, sysSeq: 0, sessionSeq: 0, refreshing: false, visBound: false, brand: {name: '', logo: '', seal: ''}};
const GB = 1073741824;

function setLang(l) {
  L = l === 'en' ? 'en' : 'zh'; KT = L === 'en' ? KT_EN : KT_ZH;
  document.documentElement.lang = L === 'zh' ? 'zh-CN' : 'en';
}
async function api(path, body, opts = {}) {
  const session = S.sessionSeq;
  // Retry the same unacknowledged grant with its original key. A confirmed grant
  // must not prevent an intentional second grant of the same amount.
  const grant = path === 'users-bulk' && ['add_extra', 'extend', 'add_gb'].includes(body?.action);
  const batch = path === 'users-batch' || (path === 'users' && body !== undefined) || grant;
  // Rechecking the same accounts can change Set iteration order. Keep both
  // the retry key and the server's request fingerprint stable.
  if (grant && Array.isArray(body.ids)) body = {...body, ids: [...body.ids].sort((a, b) => a - b)};
  const payload = body === undefined ? undefined : JSON.stringify(body);
  let pending, key;
  if (batch) {
    pending = S.batchRetries ??= new Map();
    const now = Date.now();
    for (const [data, item] of pending) if (item.session !== session || item.until <= now) pending.delete(data);
    if (!pending.has(payload)) {
      const id = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join('');
      pending.set(payload, {key: id, session, until: now + 30 * 60000});
    }
    key = pending.get(payload).key;
  }
  let r;
  try {
    r = await fetch('api/' + path, body === undefined ? {credentials: 'same-origin', cache: 'no-store'} : {
      method: 'POST', credentials: 'same-origin', cache: 'no-store',
      headers: Object.assign({'Content-Type': 'application/json', 'X-V2V': '1'}, opts.headers || {}, key ? {'X-V2V-Request': key} : {}), body: payload});
  } catch (e) { throw Error(KT.net); }
  if (opts.blob && r.ok) return r.blob();
  let j = {};
  try { j = await r.json(); } catch (e) { if (batch && r.ok) throw Error(KT.net); }
  if (batch && r.ok && !j?.ok) throw Error(KT.net);
  if (batch && (r.ok || (r.status >= 400 && r.status < 500)) && pending.get(payload)?.key === key) pending.delete(payload);
  if (r.status === 401 && !opts.quiet) { if (session === S.sessionSeq) renderLogin(); throw Error('login'); }
  if (!r.ok) throw Error(j.error || (KT.failed + ' (' + r.status + ')'));
  return j;
}
const err = e => { if (e.message !== 'login') toast(e.message, 'err'); };
// the admin password again, for a backup or a restore (a stolen session alone must not do either)
const askPassword = title => modal({title, text: t('pw_again'), input: true, type: 'password', confirm: title});
function dur(s) {
  if (s == null) return '—';
  const d = Math.floor(s / 86400), hh = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
  return d ? `${d} ${t('days')} ${hh} ${t('hours')}` : hh ? `${hh} ${t('hours')} ${m} ${t('minutes')}` : `${m} ${t('minutes')}`;
}
const pad2 = n => String(n).padStart(2, '0');
const localDate = d => `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
const last30 = today => dayWindow(today, 30);
const dateStr = ts => ts ? localDate(new Date(ts * 1000)) : t('never');
const localDay = ms => localDate(new Date(ms));
const field = (label, input, hint) => h('label', {class: 'field'}, h('span', null, label), input, hint ? h('em', null, hint) : null);
const check = (label, input) => h('label', {class: 'check'}, input, h('span', null, label));
const panel = (title, sub, right, ...body) => h('div', {class: 'panel'},
  h('div', {class: 'panel-h'}, h('h3', null, title), sub ? h('span', {class: 'sub'}, sub) : null, right ? h('div', {class: 'right'}, right) : null),
  h('div', {class: 'panel-b'}, ...body));
const growPanel = p => { p.classList.add('fill'); return p; };   // the panel's chart takes the row's full height
const tip = text => h('p', {class: 'muted m-tip', style: 'margin:0 0 12px'}, text);
const chip = (kind, text) => h('span', {class: 'chip ' + kind}, text);
const legend = () => h('div', {class: 'legend'}, h('span', {style: '--c:var(--down)'}, t('down')), h('span', {style: '--c:var(--up)'}, t('up_')));
// an empty number box is sent as null, not Number('') === 0: the server rejects it or uses its default
// (0 would quietly mean "not counted" for a traffic rate)
const numOrNull = v => (v === '' ? null : Number(v));
// the owner's name and logo (Settings > Basics); the V seal until a logo is uploaded
const brandName = () => (S.data && S.data.settings && S.data.settings.node_name) || S.brand.name || 'vps2vpn';
const seal = () => S.brand.logo ? h('span', {class: 'seal logo'}, h('img', {src: S.brand.logo, alt: ''})) : h('span', {class: 'seal'}, sealText(S.data && S.data.settings && S.data.settings.brand_seal != null ? S.data.settings.brand_seal : S.brand.seal));
const brand = () => { document.title = brandName(); return h('div', {class: 'brand'}, seal(), h('div', null, h('b', null, brandName()), h('small', null, t('brand_sub')))); };
const AVA = ['#e5432a', '#3f5fe6', '#0b9e86', '#d4860f', '#8b5cf6', '#db2777', '#0891b2'];
// the note an invited sign-up gets (members.py); before 0.2.50 it was always English
const noteText = n => (n && L === 'zh' ? n.replace(/^invite ([A-Z0-9-]+)/, '邀请码 $1') : n || '');
const retryBox = (msg, fn) => h('div', {class: 'empty-state'}, h('p', null, errText(msg)), h('button', {class: 'btn sm', onclick: fn}, icon('refresh'), t('retry')));
// a joined server's error, in the panel's language when it is a known one (otherwise a plain "sync failed"),
// two lines at most; a click shows the whole text and the server's own words
// the last certificate request: '' (none yet), 'ok' or 'failed: <reason in English>'
const certStatus = st => !st ? null : st === 'ok' ? h('div', {class: 'muted', style: 'font-size:12.5px'}, t('cert_st_ok'))
  : xdetail(t('cert_st_failed'), st.replace(/^failed: /, ''), 'srv-err warn');
const srvErr = (e, kind) => { const zh = errText(e); return xdetail(L === 'zh' && zh === e ? t('sync_failed_why') : zh, e, 'srv-err' + (kind ? ' ' + kind : '')); };

/* ---------------- start ---------------- */
async function boot() {
  let hello;
  try { hello = await api('hello', undefined, {quiet: true}); } catch (e) { document.body.replaceChildren(retryBox(e.message, boot)); return; }
  setLang(hello.language);
  S.brand = {name: hello.node_name || '', logo: hello.brand_logo || '', seal: hello.brand_seal || ''};
  Theme.apply(Theme.get());
  if (!hello.setup_done) return renderSetup();
  if (!hello.logged_in) return renderLogin();
  try { await renderShell(); } catch (e) { if (e.message !== 'login') document.body.replaceChildren(retryBox(e.message, boot)); }
}

/* the split sign-in layout of the original console, used for setup and login */
function loginFrame(card) {
  const cv = h('canvas', {id: 'lineArt', 'aria-hidden': 'true'});
  const art = h('section', {class: 'login-art'}, brand(),
    h('div', null, h('h2', {style: 'white-space:pre-line'}, t('art_h')), h('p', null, t('art_p')),
      h('div', {class: 'points'}, h('span', null, icon('shield'), t('art_1')), h('span', null, icon('bolt'), t('art_2')), h('span', null, icon('check'), t('art_3')))), cv);
  document.body.replaceChildren(h('div', {class: 'login'}, art, h('section', {class: 'login-form'}, h('div', {class: 'login-card'}, card))));
  Ticker.add({el: cv, tick(tm) {
    return drawAmbientWaves(cv, tm, [['#ff6b4a', .62], ['#7b93ff', .74], ['#3fe0c5', .86]], 5);
  }});
}

/* ---------------- setup wizard ---------------- */
async function renderSetup() {
  const token = new URLSearchParams(location.search).get('setup') || '';
  let info;
  try { info = await api('setup-info?token=' + encodeURIComponent(token), undefined, {quiet: true}); } catch (e) {
    loginFrame(h('div', null, h('div', {class: 'kicker'}, 'SETUP'), h('h1', null, 'vps2vpn'), h('p', {class: 'intro'}, t('setup_bad')))); return;
  }
  const w = {step: 0, username: 'admin', password: '', password2: '', first_user: L === 'zh' ? '我' : 'me', host: info.host,
    reality_target: info.target, hy2_enabled: true, tuic_enabled: true, block_ads: true, brand_seal: ''};
  const draw = () => {
    const steps = h('div', {class: 'steps'}, [0, 1, 2].map(i => h('i', {class: i <= w.step ? 'on' : ''})));
    const kids = [h('div', {class: 'kicker'}, 'SETUP · ' + (w.step + 1) + ' / 3'), steps];
    const next = h('button', {class: 'btn primary', type: 'submit'}, t('next'));
    const back = h('button', {class: 'btn', type: 'button', onclick: () => { keep(); w.step--; draw(); }}, t('back'));
    const f = {};
    if (w.step === 0) {
      f.lang = h('select', null, h('option', {value: 'zh'}, '中文'), h('option', {value: 'en'}, 'English')); f.lang.value = L;
      f.lang.onchange = () => { setLang(f.lang.value); w.first_user = L === 'zh' ? '我' : 'me'; renderSetupAgain(); };
      kids.push(h('h1', null, t('welcome')), h('p', {class: 'intro'}, t('welcome_sub')), field(t('lang'), f.lang), next);
    } else if (w.step === 1) {
      f.user = h('input', {type: 'text', autocomplete: 'username', value: w.username});
      f.pw = h('input', {type: 'password', autocomplete: 'new-password'}); f.pw.value = w.password;
      f.pw2 = h('input', {type: 'password', autocomplete: 'new-password'}); f.pw2.value = w.password2;
      kids.push(h('h1', null, t('admin')), field(t('username'), f.user), field(t('password'), f.pw), field(t('password2'), f.pw2), h('div', {class: 'row'}, back, next));
    } else {
      f.first = h('input', {type: 'text', value: w.first_user, maxlength: '32'});
      f.seal = h('input', {type: 'text', value: w.brand_seal, maxlength: '2', placeholder: 'V'});
      f.host = h('input', {type: 'text', value: w.host}); f.target = h('input', {type: 'text', value: w.reality_target});
      f.hy2 = h('input', {type: 'checkbox', checked: w.hy2_enabled}); f.tuic = h('input', {type: 'checkbox', checked: w.tuic_enabled});
      f.ads = h('input', {type: 'checkbox', checked: w.block_ads});
      next.textContent = t('build');
      kids.push(h('h1', null, t('first_user')), field(t('name'), f.first), field(t('seal_char'), f.seal, t('seal_char_hint')),
        h('details', {class: 'more'}, h('summary', null, t('advanced')), h('div', null, field(t('server_addr'), f.host), field(t('reality_target'), f.target),
          check(t('hy2'), f.hy2), check(t('tuic'), f.tuic), check(t('block_ads'), f.ads))),
        h('div', {class: 'row'}, back, next));
    }
    const keep = () => {
      if (f.user) { w.username = f.user.value.trim(); w.password = f.pw.value; w.password2 = f.pw2.value; }
      if (f.first) { w.first_user = f.first.value.trim(); w.brand_seal = f.seal.value.trim(); w.host = f.host.value.trim(); w.reality_target = f.target.value.trim();
        w.hy2_enabled = f.hy2.checked; w.tuic_enabled = f.tuic.checked; w.block_ads = f.ads.checked; }
    };
    const form = h('form', {class: 'stack'}, ...kids);
    form.onsubmit = async e => {
      e.preventDefault(); keep();
      if (w.step === 1 && w.password.length < 8) return toast(t('pw_short'), 'err');
      if (w.step === 1 && w.password !== w.password2) return toast(t('pw_mismatch'), 'err');
      if (w.step < 2) { w.step++; return draw(); }
      next.disabled = true; next.textContent = t('building');
      try {
        await api('setup', {token, username: w.username, password: w.password, first_user: w.first_user,
          settings: {language: L, public_host: w.host, reality_target: w.reality_target, hy2_enabled: w.hy2_enabled,
            tuic_enabled: w.tuic_enabled, block_ads: w.block_ads, brand_seal: w.brand_seal}});
        history.replaceState(null, '', location.pathname);
        await new Promise(r => setTimeout(r, 2500));
        S.view = 'users';
        await renderShell();
        const u = S.data.users[0];
        if (u) openUser(u.id, true);
      } catch (er) { err(er); next.disabled = false; next.textContent = t('build'); }
    };
    loginFrame(form);
    (form.querySelector('input,select') || next).focus();
  };
  const renderSetupAgain = draw;
  draw();
}

/* ---------------- login ---------------- */
function renderLogin() {
  clearInterval(S.timer);
  S.settingsEdited = null;
  S.refreshFeedback = null;
  S.viewSeq++; S.drawerSeq++; S.refreshSeq++; S.refreshing = false;
  S.loadSeq++; S.daysSeq++; S.sysSeq++; S.sessionSeq++;
  S.sel.clear(); S.q = ''; S.f = 'all';
  document.body.style.overflow = '';
  const u = h('input', {type: 'text', autocomplete: 'username', required: true});
  const p = h('input', {type: 'password', autocomplete: 'current-password', required: true});
  const b = h('button', {class: 'btn primary', type: 'submit'}, t('login'));
  const msg = h('div', {class: 'err', role: 'status'});
  const code = h('input', {type: 'text', inputmode: 'numeric', autocomplete: 'one-time-code', maxlength: '12', class: 'otp'});
  const codeField = field(t('totp_code'), code); codeField.hidden = true;
  const f = h('form', null, h('div', {class: 'kicker'}, t('console')), h('h1', null, t('login')), h('p', {class: 'intro'}, t('login_intro')),
    field(t('username'), u), field(t('password').replace(/（.*|\(.*/, ''), p), codeField, b, msg);
  f.onsubmit = async e => {
    e.preventDefault(); b.disabled = true; msg.textContent = '';
    try { await api('login', {username: u.value, password: p.value, code: code.value.replace(/\s+/g, '')}, {quiet: true}); await renderShell(); }
    catch (er) {
      b.disabled = false;
      if (er.message === 'totp_required') { codeField.hidden = false; msg.textContent = t('totp_need'); code.focus(); return; }
      if (er.message === 'wrong 2FA code') { code.value = ''; msg.textContent = t('login_fail2fa'); code.focus(); return; }
      p.value = ''; code.value = ''; msg.textContent = er.message === 'wrong username or password' ? t('wrong') : errText(er.message); p.focus();
    }
  };
  loginFrame(f); u.focus();
}

/* ---------------- shell: sidebar + pages, same layout as the original console ---------------- */
const VIEWS = [['home', 'home', 'nav_home'], ['users', 'users', 'nav_users'], ['members', 'key', 'nav_members'], ['feedback', 'inbox', 'nav_feedback'],
  ['servers', 'server', 'nav_servers'], ['monitor', 'globe', 'nav_monitor'], ['settings', 'sliders', 'nav_settings'], ['system', 'pulse', 'nav_system']];
// each page counts what waits on it: requests on Members, open feedback on Feedback
const waiting = v => !S.data ? 0 : v === 'members' ? (S.data.pending_requests || 0) : v === 'feedback' ? (S.data.open_feedback || 0) : 0;
const badge = v => waiting(v) ? h('span', {class: 'badge', 'data-req-badge': v}, waiting(v)) : h('span', {'data-req-badge': v, hidden: true});
function updateReqBadges() {
  for (const rb of document.querySelectorAll('[data-req-badge]')) { const n = waiting(rb.dataset.reqBadge); rb.textContent = n || ''; rb.hidden = !n; rb.className = n ? 'badge' : ''; }
}
// A visit can return to the same page; a render can replace another render in that visit.
function pageCurrent(name, rendering = false) {
  const view = $('view'), visit = S.viewSeq, session = S.sessionSeq;
  if (!view || S.view !== name) return () => false;
  if (rendering) S.pageSeq = (S.pageSeq || 0) + 1;
  const generation = S.pageSeq;
  return () => view === $('view') && S.view === name && visit === S.viewSeq &&
    session === S.sessionSeq && generation === S.pageSeq;
}
function drawerCurrent(sequence) {
  const drawer = $('drawer'), session = S.sessionSeq;
  return () => drawer && drawer === $('drawer') && sequence === S.drawerSeq && session === S.sessionSeq;
}
function warnUserRefresh() {
  if (S.userRefreshWarning?.isConnected) return;
  toast(t('users_refresh_failed'), 'err');
  S.userRefreshWarning = $('toasts')?.lastElementChild;
}
// A drawer renders a snapshot. Do not open one with a balance that a pending
// write is changing, or let it act on an unconfirmed balance after a read failure.
function userSnapshotBlocked() {
  if (S.userSaving?.()) toast(t('syncing'));
  else if (S.usersNeedRefresh) warnUserRefresh();
  else return false;
  return true;
}
// The server has already confirmed the write. A superseded load can resolve
// with the old state, so only a full snapshot from this read or later counts.
async function reloadSavedUsers(current) {
  const read = load(), seq = S.loadSeq;
  try { await read; if (seq === S.loadSeq) return true; }
  catch (e) { /* A newer load may already have applied the balance. */ }
  if (S.fullSeq >= seq) return true;
  if (current()) {
    S.usersNeedRefresh = true;
    warnUserRefresh();
  }
  return false;
}
// A confirmed account write belongs to the login, even if Back closed the
// drawer or the admin left Users. Keep the lock through the balance refresh.
async function saveUserChange(send, receipt) {
  if (userSnapshotBlocked()) return;
  const session = S.sessionSeq, view = $('view');
  const active = () => session === S.sessionSeq && view === $('view');
  S.userSaving = active;
  try {
    let r;
    try { r = await send(); } catch (e) { if (active()) err(e); return; }
    if (!active()) return;
    S.userRevision = (S.userRevision || 0) + 1;
    receipt(r);
    const loaded = await reloadSavedUsers(active);
    if (active()) return {r, loaded, active};
  } finally { if (S.userSaving === active) S.userSaving = null; }
}
async function saveDrawerChange(current, button, send, receipt, after) {
  if (!current() || button?.disabled) return;
  if (button) button.disabled = true;
  const result = await saveUserChange(send, receipt);
  if (!result) { if (button && current()) button.disabled = false; return; }
  if (!result.active()) return;
  // Never close a newer drawer, change its selection or open the previous account.
  if (current()) {
    closeDrawer();
    if (result.loaded && after) after(result.r);
  }
  if (result.loaded && S.view === 'users') drawUsers();
}
// Logo: picked, checked and saved on its own (it is not part of the form or the 5 s state poll)
function logoField() {
  const current = pageCurrent('settings'), session = S.sessionSeq;
  const file = h('input', {type: 'file', accept: 'image/png,image/jpeg,image/webp,image/gif', hidden: true});
  const save = async logo => {
    if (!current() || file.disabled) return;
    file.disabled = true;
    try {
      const result = await api('settings', {brand_logo: logo});
      if (session !== S.sessionSeq) return;
      if (result?.ok !== true) throw Error(KT.failed);
      S.brand.logo = logo;
      document.querySelector('.brand .seal')?.replaceWith(seal());
      document.querySelector('.logo-field')?.replaceWith(logoField());
      if (current()) toast(t('saved'));
    } catch (e) { if (current()) err(e); }
    finally { file.disabled = false; }
  };
  file.onchange = () => {
    const f = file.files && file.files[0];
    file.value = '';
    if (!f) return;
    if (f.size > 64 * 1024) return toast(t('logo_big'), 'err');
    const r = new FileReader();
    r.onload = () => save(String(r.result));
    r.readAsDataURL(f);
  };
  return h('div', {class: 'field logo-field'}, h('span', null, t('logo')),
    h('div', {class: 'logo-row'}, seal(), h('button', {class: 'btn sm', type: 'button', onclick: () => file.click()}, t('logo_pick')),
      S.brand.logo ? h('button', {class: 'btn sm ghost', type: 'button', onclick: () => save('')}, t('logo_reset')) : null, file),
    h('em', null, t('logo_hint')));
}
function settingsNotice(text, kind = '') {
  const note = $('settingsNotice');
  if (!note) return;
  note.className = 'setting-note' + (kind ? ' ' + kind : '');
  note.textContent = text;
}
async function saveSettings(body, redraw) {
  const current = pageCurrent(S.view);
  if (!current()) return;
  try { await api('settings', body); if (!current()) return; toast(t('saved')); await load(); if (redraw && current()) redraw(); }
  catch (e) { if (current()) err(e); }
}
function quickSetting(key, enabled, changed, label = key) {
  const current = pageCurrent(S.view);
  const input = h('input', {type: 'checkbox', checked: !!enabled});
  const note = h('span', {class: 'setting-note', role: 'status'});
  let confirmed = !!enabled;
  input.onchange = async () => {
    if (!current() || input.disabled || input.checked === confirmed) return;
    const wanted = input.checked;
    note.textContent = '';
    note.className = 'setting-note';
    input.disabled = true;
    try {
      const result = await api('settings', {[key]: wanted});
      if (result?.ok !== true) throw Error(KT.failed);
      if (!current()) return;
      confirmed = wanted;
    } catch (e) {
      if (!current()) return;
      // The write may have reached the server even when its response was lost.
      const state = await api('state').catch(() => null);
      if (!current()) return;
      const actual = state?.settings?.[key];
      if (typeof actual === 'boolean') confirmed = actual;
      if (confirmed !== wanted && e.message !== 'login') {
        note.className = 'setting-note failed';
        note.textContent = errText(e.message);
      }
    } finally {
      input.checked = confirmed;
      input.disabled = false;
    }
    if (!current()) return;
    S.data.settings[key] = confirmed;
    if (S.loadingSettings) S.loadingSettings.add(key);
    if (confirmed === wanted) {
      note.textContent = t('quick_saved');
      if (changed) changed(confirmed);
    }
  };
  return check([t(label), note], input);
}
async function load() {
  const seq = ++S.loadSeq, writes = S.loadingSettings = new Set();
  let data;
  try { data = await api('state'); }
  finally { if (S.loadingSettings === writes) S.loadingSettings = null; }
  if (seq !== S.loadSeq) return S.data;
  // A poll started before a switch was saved can still carry its old value.
  for (const key of writes) data.settings[key] = S.data.settings[key];
  if (writes.has('member_enabled')) data.member_url = S.data.member_url;
  S.data = data; S.fullAt = Date.now(); setLang(S.data.settings.language);
  S.fullSeq = seq; S.usersNeedRefresh = false;
  // This warning is obsolete now. Leave unrelated errors visible.
  S.userRefreshWarning?.remove(); S.userRefreshWarning = null;
  Clock.seen(S.data.health.time || Date.now() / 1000);
  return S.data;
}
// #442: between whole loads the Overview's 5 s poll asks only for what moves (speeds, who is online, health, log)
// and lays it over the last whole state; accounts the reply leaves out are idle. A new panel version loads it all.
const FULL_EVERY = 30000;
async function loadLive() {
  const seq = ++S.loadSeq, lv = await api('state?part=live');
  if (seq !== S.loadSeq || !S.data) return S.data;
  if (lv.version !== S.data.version) return load();
  const busy = new Map((lv.users || []).map(u => [u.id, u]));
  const users = S.data.users.map(u => busy.has(u.id) ? Object.assign({}, u, busy.get(u.id))
    : (u.online || u.rate_up || u.rate_down) ? Object.assign({}, u, {online: null, rate_up: 0, rate_down: 0}) : u);
  S.data = Object.assign({}, S.data, {health: lv.health, services: lv.services, online: lv.online, log: lv.log,
    pending_requests: lv.pending_requests, open_feedback: lv.open_feedback, users});
  Clock.seen(S.data.health.time || Date.now() / 1000);
  return S.data;
}
async function loadDays(force) {
  if (!force && S.daysAt && Date.now() - S.daysAt < 60000) return;
  const seq = ++S.daysSeq;
  try { const r = await api('traffic?days=30'); if (seq === S.daysSeq) { S.days = r.days || []; S.daysToday = r.today || null; S.daysAt = Date.now(); } }
  catch (e) { if (seq === S.daysSeq) { S.days = []; S.daysToday = null; } }
}

function schedulePoll() {
  clearInterval(S.timer);
  const ms = S.view === 'home' ? 5000 : 30000;
  S.timer = setInterval(() => { if (!document.hidden) refresh(false); }, ms);
}

async function renderShell() {
  const session = ++S.sessionSeq;
  await Promise.all([load(), loadDays(true)]);
  if (session !== S.sessionSeq) return;
  const doLogout = async btn => { btn.disabled = true; try { await api('logout', {}); location.reload(); } catch (e) { err(e); btn.disabled = false; } };
  const nav = v => h('button', {class: 'nav-item', 'data-view': v[0], onclick: () => go(v[0])}, icon(v[1]), t(v[2]), badge(v[0]));
  const themeBtn = (v, ic, k) => h('button', {'data-theme-btn': v, title: t(k)}, icon(ic));
  const sideLogout = h('button', {class: 'btn ghost'}, icon('out'), t('logout'));
  sideLogout.onclick = () => doLogout(sideLogout);
  const side = h('aside', {class: 'side'}, brand(),
    h('nav', {class: 'nav'}, h('div', {class: 'nav-label'}, t('nav_main')), nav(VIEWS[0]), nav(VIEWS[1]), nav(VIEWS[2]), nav(VIEWS[3]),
      h('div', {class: 'nav-label'}, t('nav_infra')), nav(VIEWS[4]), nav(VIEWS[5]), nav(VIEWS[6]), nav(VIEWS[7])),
    h('div', {class: 'side-foot'}, h('div', {class: 'seg', role: 'group'}, themeBtn('auto', 'auto', 'theme_auto'), themeBtn('light', 'sun', 'theme_light'), themeBtn('dark', 'moon', 'theme_dark')),
      h('div', {class: 'gh-links'}, icon('github'),
        h('a', {class: 'gh-link', href: 'https://github.com/xydadada/vps2vpn', target: '_blank', rel: 'noopener noreferrer', title: 'github.com/xydadada/vps2vpn'}, t('gh_server')),
        h('span', {class: 'gh-sep', 'aria-hidden': 'true'}, '·'),
        h('a', {class: 'gh-link', href: 'https://github.com/xydadada/vps2vpn-client', target: '_blank', rel: 'noopener noreferrer', title: 'github.com/xydadada/vps2vpn-client'}, t('gh_client'))),
      sideLogout, h('div', {class: 'ver'}, 'v' + S.data.version)));
  const mobTheme = h('button', {class: 'btn icon mob-only', title: t('theme_' + Theme.get())}, icon(Theme.get() === 'light' ? 'sun' : Theme.get() === 'dark' ? 'moon' : 'auto'));
  mobTheme.onclick = () => {
    const order = ['auto', 'light', 'dark'], next = order[(order.indexOf(Theme.get()) + 1) % 3];
    Theme.set(next); mobTheme.title = t('theme_' + next); mobTheme.replaceChildren(icon(next === 'light' ? 'sun' : next === 'dark' ? 'moon' : 'auto'));
  };
  const mobLogout = h('button', {class: 'btn icon mob-only', title: t('logout')}, icon('out'));
  mobLogout.onclick = () => doLogout(mobLogout);
  const topGh = h('a', {class: 'btn icon top-gh', href: 'https://github.com/xydadada/vps2vpn', target: '_blank', rel: 'noopener noreferrer', title: t('gh_repo') + ' · xydadada/vps2vpn', 'aria-label': 'GitHub'}, icon('github'));
  const top = h('header', {class: 'top'}, h('div', null, h('div', {class: 'kicker', id: 'viewKicker'}), h('h1', {id: 'viewTitle'})),
    h('div', {class: 'top-actions'}, h('span', {id: 'livePill', class: 'live-pill'}, t('live_pill')), h('span', {class: 'sync', id: 'syncInfo'}, t('synced')),
      topGh, mobTheme, mobLogout,
      h('button', {class: 'btn top-refresh', 'aria-label': t('refresh'), title: t('refresh'), onclick: () => refresh(true)}, icon('refresh'), h('span', null, t('refresh'))),
      h('button', {class: 'btn primary', id: 'newBtn', 'aria-label': t('add_user'), title: t('add_user'), onclick: () => editUser(null)}, icon('plus'), h('span', null, t('add_user')))));
  const tabbar = h('nav', {class: 'tabbar'}, VIEWS.map(v => h('button', {'data-view': v[0], onclick: () => go(v[0])}, icon(v[1]), t('tab_' + v[0]), badge(v[0]))));
  const drawer = h('aside', {class: 'drawer', id: 'drawer', inert: true, 'aria-hidden': 'true', role: 'dialog', 'aria-modal': 'true'});
  const scrim = h('div', {class: 'scrim', id: 'scrim', onclick: closeDrawer});
  document.body.replaceChildren(h('div', {class: 'app'}, side, h('main', {class: 'main'}, top, h('div', {id: 'view'}))), tabbar, scrim, drawer);
  Theme.mount();
  if (typeof LiquidPill !== 'undefined') {
    const navEl = side.querySelector('.nav');
    if (navEl) LiquidPill.mount(navEl, '.nav-item[aria-current=page]');
    LiquidPill.mount(tabbar, 'button[aria-current=page]');
  }
  if (!S.escBound) {
    S.escBound = true;
    document.addEventListener('keydown', e => {
      if (e.key === 'Escape' && !document.querySelector('dialog.modal[open]')) { closeDrawer(); return; }
      if (e.key === '/' && !$('drawer')?.classList.contains('on') && S.view === 'users' && !document.querySelector('dialog.modal[open]') &&
          !e.ctrlKey && !e.metaKey && !e.altKey && !/^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || '')) {
        const box = $('uSearch');
        if (box) { e.preventDefault(); box.focus(); box.select(); }
      }
    });
  }
  if (!S.visBound && typeof document.addEventListener === 'function') {
    S.visBound = true;
    let hiddenAt = 0;
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) hiddenAt = Date.now();
      else if (hiddenAt && Date.now() - hiddenAt > 5000 && $('view')) refresh(false);
    });
  }
  // the page in the address (#users): a reload or a shared link opens it, and Back returns to the last page
  const hv = location.hash.slice(1);
  if (VIEWS.some(x => x[0] === hv)) S.view = hv;
  if (!S.popBound) {
    S.popBound = true;
    window.addEventListener('popstate', () => {
      if (S.backPending) {                                     // our own step back after closing the drawer
        S.backPending = false;
        if (S.hashAfterBack) { const hv = S.hashAfterBack; S.hashAfterBack = ''; try { history.pushState(null, '', '#' + hv); } catch (e) { /* no history */ } }
        if (S.pushAfterBack && $('drawer') && $('drawer').classList.contains('on')) { S.pushAfterBack = false; drawerPush(); }
        return;
      }
      if (S.drawerHist) { closeDrawer(true); return; }       // Back with the drawer open: just close it
      const v = location.hash.slice(1) || 'home';
      if ($('view') && v !== S.view && VIEWS.some(x => x[0] === v)) { closeDrawer(); go(v, 'none'); }
    });
  }
  go(S.view, 'replace');
  schedulePoll();
}

function go(v, how) {
  if (S.view !== v) window.scrollTo(0, 0);
  if (how !== 'none' && S.backPending) S.hashAfterBack = v;        // a drawer close is stepping back: set it after
  else if (how !== 'none' && location.hash !== '#' + v) {
    try { history[how === 'replace' || S.view === v ? 'replaceState' : 'pushState'](null, '', '#' + v); } catch (e) { /* sandboxed: no history */ }
  }
  if (v === 'feedback' && S.refreshFeedback?.()) return;
  S.refreshFeedback = null;
  S.view = v;
  S.settingsEdited = null;
  S.viewSeq++;
  for (const ch of Object.values(S.charts)) if (ch && ch.destroy) ch.destroy();
  for (const b of document.querySelectorAll('[data-view]')) b.setAttribute('aria-current', b.dataset.view === v ? 'page' : 'false');
  if (typeof LiquidPill !== 'undefined') LiquidPill.syncAll();
  const vv = VIEWS.find(x => x[0] === v);
  $('viewTitle').textContent = t(vv[2]); $('viewKicker').textContent = t('k_' + v);
  const nb = $('newBtn'); if (nb) nb.hidden = v !== 'home' && v !== 'users';     // other pages have their own main button
  S.charts = {};
  S.fresh = true; setTimeout(() => { S.fresh = false; }, 400);     // only a page change fades in, not a refresh
  if (S.data) schedulePoll();
  ({home: drawHome, users: drawUsers, members: drawMembers, feedback: drawFeedback, servers: drawServers, monitor: drawMonitor, settings: drawSettings, system: drawSystem})[v]();
}

async function refresh(manual) {
  // A live poll cannot supply new accounts, and must not supersede a
  // full state request that is loading them after a save.
  if (!$('view') || (!manual && (S.refreshing || S.loadingSettings))) return;
  if (manual && S.userSaving?.()) return toast(t('syncing'));
  S.refreshing = true;
  const seq = ++S.refreshSeq, startView = S.view, current = pageCurrent(S.view);
  try {
    const si = $('syncInfo'); if (si) si.textContent = t('syncing');
    if (!manual && !S.usersNeedRefresh && S.view === 'home' && S.data && S.fullAt && Date.now() - S.fullAt < FULL_EVERY) await loadLive();
    else await load();
    if (seq !== S.refreshSeq) return;
    if (manual || S.view === 'home') await loadDays(manual);
    if (seq !== S.refreshSeq) return;
    const lp = $('livePill'), si2 = $('syncInfo');
    if (lp) lp.classList.remove('stale');
    if (si2) si2.textContent = t('synced') + ' · ' + new Date().toLocaleTimeString(KT.locale, {hour12: false});
  } catch (e) {
    if (seq !== S.refreshSeq) return;
    const lp = $('livePill'), si = $('syncInfo');
    if (lp) lp.classList.add('stale');
    if (si) si.textContent = e.message;
    return;
  } finally {
    if (seq === S.refreshSeq) S.refreshing = false;
  }
  updateReqBadges();
  if (S.view === 'home') updateHome();
  else if (S.view === 'users' && (manual || !document.querySelector('#view select:focus, dialog.modal[open]'))) drawUsers();
  else if (manual && current() && S.view === startView) {
    if (S.settingsEdited?.()) toast(t('refresh_kept'));
    else go(S.view);
  }
}

/* ---------------- overview ---------------- */
function drawHome() {
  const kpi = (cls, ic, label, id, unit, sub) => h('div', {class: 'panel kpi ' + cls}, h('div', {class: 'kpi-l'}, icon(ic), label),
    h('div', {class: 'kpi-v'}, h('span', {class: 'num', id}, '—'), h('small', {id: id + 'U'}, unit)), h('div', {class: 'kpi-s', id: id + 'S'}, sub || ''));
  const live = h('div', {class: 'chart h200'}), days = h('div', {class: 'chart h160'}), sysBox = h('div', {class: 'chart h160'}), netBox = h('div', {class: 'chart h160'});
  $('view').replaceChildren(h('section', {class: 'page'},
    h('div', {class: 'alerts', id: 'alerts'}),
    h('div', {class: 'kpis'},
      kpi('hero', 'bolt', t('live'), 'kDown', 'Mbps ' + t('down')),
      kpi('', 'users', t('online'), 'kOnline', ''),
      kpi('', 'gauge', t('month'), 'kMonth', 'GB'),
      kpi('', 'server', t('server'), 'kMem', '% ' + t('mem'))),
    h('div', {class: 'grid g-2-1'},
      growPanel(panel(t('live_chart'), t('live_sub'), legend(), live)),
      panel(t('services'), null, null, h('div', {id: 'svcList'}))),
    h('div', {class: 'grid g-2-1'},
      growPanel(panel(t('days_chart'), t('days_sub'), legend(), days)),
      panel(t('top_now'), t('top_now_sub'), null, h('div', {id: 'topNow', class: 'top-list'}))),
    h('div', {class: 'grid g-2'},
      panel(t('sys24'), t('sys24_sub'), h('div', {class: 'legend'}, h('span', {style: '--c:var(--accent)'}, t('cpu')), h('span', {style: '--c:var(--us)'}, t('mem'))), sysBox),
      panel(t('net24'), t('net24_sub'), legend(), netBox))));
  S.charts.live = new LiveChart(live, {span: 180, delay: 7.5});
  if (S.livePts && S.livePts.length) {
    const cut = Clock.now() - 240;
    S.livePts = S.livePts.filter(p => p.t >= cut);
    if (S.livePts.length) S.charts.live.push(S.livePts);
  }
  S.charts.days = new DayBars(days);
  S.charts.sys = new HistChart(sysBox, {max: 100, unit: v => Math.round(v) + '%',
    series: [{key: 'cpu', color: 'accent', label: t('cpu'), fill: true, alpha: .26}, {key: 'mem', color: 'us', label: t('mem'), fill: true, alpha: .12}]});
  S.charts.net = new HistChart(netBox, {min: 0.2, unit: v => fmt.mbps(v) + ' Mbps',
    series: [{key: 'down', color: 'down', label: t('down'), fill: true, alpha: .26}, {key: 'up', color: 'up', label: t('up_'), fill: true, alpha: .12}]});
  if (S.sys && S.sys.length) { S.charts.sys.set(S.sys); S.charts.net.set(S.sys); }
  loadSys(true);
  S.charts.tw = {down: new Tween($('kDown'), v => fmt.mbps(v)), online: new Tween($('kOnline'), v => v == null ? '—' : String(Math.round(v))),
    month: new Tween($('kMonth'), v => v == null ? '—' : (v / GB).toFixed(v >= 100 * GB ? 0 : 1)), mem: new Tween($('kMem'), v => v == null ? '—' : String(Math.round(v)))};
  updateHome();
}
/* 24-hour history: lines over a fixed time axis, gaps where the panel was not running */
class HistChart {
  constructor(el, o) {
    this.el = el; this.o = Object.assign({pad: [12, 10, 20, 8]}, o); this.cv = h('canvas'); this.tip = h('div', {class: 'tip hide'}); el.append(this.cv, this.tip);
    this.pts = []; this.hover = null; this.dirty = true;
    const onMove = e => { this.hover = pointerX(this.cv, e); this.dirty = true; Ticker.start(); };
    const onLeave = () => { this.hover = null; this.tip.classList.add('hide'); this.dirty = true; Ticker.start(); };
    el.addEventListener('pointermove', onMove);
    el.addEventListener('pointerleave', onLeave);
    el.addEventListener('pointercancel', onLeave);
    this.ro = new ResizeObserver(es => { if (es && es[0]) measureCanvas(this.cv, es[0].contentRect); else this.cv._sz = null; this.dirty = true; Ticker.start(); }); this.ro.observe(el); Ticker.add(this);
  }
  destroy() { if (this.ro) { this.ro.disconnect(); this.ro = null; } Ticker.remove(this); }
  set(pts) { this.pts = pts; this.dirty = true; Ticker.start(); }
  tick() { if (!this.dirty) return false; this.dirty = false; this.draw(); return false; }
  draw() {
    const P = Palette.v, {ctx, w, h: H} = setupCanvas(this.cv), [pt, pr, pb, pl] = this.o.pad, pts = this.pts;
    const plotW = Math.max(1, w - pl - pr), plotH = Math.max(1, H - pt - pb);
    ctx.clearRect(0, 0, w, H);
    if (pts.length < 2) { ctx.fillStyle = P.muted; ctx.font = '12px sans-serif'; ctx.textAlign = 'center'; ctx.fillText(t('no_hist'), w / 2, H / 2); ctx.textAlign = 'left'; return; }
    const t1 = pts[pts.length - 1].t, t0 = Math.max(pts[0].t, t1 - 86400);
    let max = this.o.max;
    if (!max) { max = this.o.min || 1; for (const p of pts) for (const s of this.o.series) max = Math.max(max, p[s.key] || 0); max *= 1.15; }
    const X = tt => pl + plotW * (tt - t0) / Math.max(1, t1 - t0);
    const Y = v => pt + plotH * (1 - Math.min(max, Math.max(0, v)) / max);
    const VofY = y => Math.max(0, Math.min(max, (1 - (y - pt) / plotH) * max));
    ctx.font = '10.5px ' + Palette.mono; ctx.textBaseline = 'bottom';
    const step = niceStep(max, 3), yl = [];
    for (let v = step; v < max * .999; v += step) {
      const y = Math.round(Y(v)) + .5; ctx.strokeStyle = alpha(P.line || '#888', .75); ctx.setLineDash([3, 5]); ctx.beginPath(); ctx.moveTo(pl, y); ctx.lineTo(w - pr, y); ctx.stroke(); ctx.setLineDash([]);
      yl.push([trimZeros(this.o.unit(v)), pl + 2, y - 3]);
    }
    ctx.strokeStyle = alpha(P.line || '#888', .95); ctx.beginPath(); ctx.moveTo(pl, H - pb + .5); ctx.lineTo(w - pr, H - pb + .5); ctx.stroke();
    ctx.fillStyle = P.muted; ctx.textBaseline = 'top'; ctx.textAlign = 'center';
    const span = t1 - t0, every = span > 43200 ? 4 : span > 14400 ? 2 : span > 3600 ? 1 : 0;
    if (every) {
      const first = new Date(t0 * 1000); first.setMinutes(0, 0, 0);
      if (first.getTime() / 1000 < t0) first.setHours(first.getHours() + 1);
      for (let x = first.getTime() / 1000; x <= t1; x += 3600) {
        const d = new Date(x * 1000); if (d.getHours() % every) continue;
        const px = X(x); if (px < pl + 16 || px > w - pr - 16) continue; ctx.fillText(String(d.getHours()).padStart(2, '0') + ':00', px, H - pb + 5);
      }
    } else { ctx.textAlign = 'right'; ctx.fillText(new Date(t1 * 1000).toLocaleTimeString(KT.locale, {hour12: false, hour: '2-digit', minute: '2-digit'}), w - pr, H - pb + 5); }
    ctx.textAlign = 'left';
    const vis = pts.filter(p => p.t >= t0);
    const curves = new Map();
    ctx.save(); ctx.beginPath(); ctx.rect(pl, pt - 4, plotW, plotH + 6); ctx.clip(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
    for (const s of [...this.o.series].reverse()) {
      const col = P[s.color] || s.color, segs = [[]], list = [];
      vis.forEach((p, i) => { if (i && p.t - vis[i - 1].t > 900) segs.push([]); if (p[s.key] != null) segs[segs.length - 1].push([X(p.t), Y(p[s.key])]); });
      for (const seg of segs) {
        if (seg.length < 2) continue;
        const m = monotoneSlopes(seg);
        list.push({pts: seg, m});
        if (s.fill) {
          const a0 = s.alpha != null ? s.alpha : .26, g = ctx.createLinearGradient(0, pt, 0, H - pb);
          g.addColorStop(0, alpha(col, a0)); g.addColorStop(.7, alpha(col, a0 * .22)); g.addColorStop(1, alpha(col, 0));
          ctx.beginPath(); traceMonotone(ctx, seg, true, m); ctx.lineTo(seg[seg.length - 1][0], H - pb); ctx.lineTo(seg[0][0], H - pb); ctx.closePath(); ctx.fillStyle = g; ctx.fill();
        }
        ctx.beginPath(); traceMonotone(ctx, seg, true, m); ctx.strokeStyle = col; ctx.lineWidth = s === this.o.series[0] ? 2 : 1.65; ctx.stroke();
      }
      curves.set(s.key, list);
    }
    ctx.restore();
    ctx.font = '10.5px ' + Palette.mono; axisLabels(ctx, P, yl);
    if (this.hover != null && vis.length) {
      const rawX = Math.max(pl, Math.min(w - pr, this.hover));
      const allSegs = curves.get(this.o.series[0].key) || [];
      let hx = rawX, hit = false;
      if (allSegs.length) {
        for (const sg of allSegs) if (rawX >= sg.pts[0][0] && rawX <= sg.pts[sg.pts.length - 1][0]) { hit = true; break; }
        if (!hit) {
          let bestD = 1e9;
          for (const sg of allSegs) {
            const x0 = sg.pts[0][0], x1 = sg.pts[sg.pts.length - 1][0], cx = rawX < x0 ? x0 : x1, dd = Math.abs(rawX - cx);
            if (dd < bestD) { bestD = dd; hx = cx; hit = true; }
          }
        }
      }
      if (hit) {
        const tt = t0 + (hx - pl) / plotW * (t1 - t0);
        const cg = ctx.createLinearGradient(0, pt, 0, H - pb);
        cg.addColorStop(0, alpha(P.text, .08)); cg.addColorStop(.5, alpha(P.text, .35)); cg.addColorStop(1, alpha(P.text, .12));
        ctx.strokeStyle = cg; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(hx + .5, pt); ctx.lineTo(hx + .5, H - pb); ctx.stroke();
        const rows = []; let topY = H - pb;
        for (const s of this.o.series) {
          const list = curves.get(s.key) || [], sg = list.find(q => hx >= q.pts[0][0] - .5 && hx <= q.pts[q.pts.length - 1][0] + .5);
          const py = sg ? evalMonotoneX(sg.pts, sg.m, hx) : null;
          const col = P[s.color] || s.color;
          if (py != null) {
            topY = Math.min(topY, py);
            ctx.fillStyle = alpha(col, .24); ctx.beginPath(); ctx.arc(hx, py, 6.5, 0, 7); ctx.fill();
            ctx.fillStyle = P.panel || P.bg || '#10161e'; ctx.beginPath(); ctx.arc(hx, py, 4.3, 0, 7); ctx.fill();
            ctx.fillStyle = col; ctx.beginPath(); ctx.arc(hx, py, 2.8, 0, 7); ctx.fill();
            rows.push({c: col, l: s.label, v: this.o.unit(VofY(py))});
          } else {
            rows.push({c: col, l: s.label, v: '—'});
          }
        }
        const timeStr = new Date(tt * 1000).toLocaleTimeString(KT.locale, {hour12: false, hour: '2-digit', minute: '2-digit'});
        if (typeof setTipRows === 'function' && this.tip.replaceChildren) setTipRows(this.tip, timeStr, rows);
        else this.tip.textContent = timeStr + (KT === KT_ZH ? '　' : '  ') + rows.map(r => r.l + ' ' + r.v).join('  ');
        placeTip(this.tip, hx, Math.max(pt + 24, topY), w, H);
      } else {
        this.tip.classList.add('hide');
      }
    } else {
      this.tip.classList.add('hide');
    }
  }
}
function mergeLivePts(points) {
  if (!Array.isArray(S.livePts)) S.livePts = [];
  let needSort = false;
  for (const p of points || []) {
    const t = +p.t;
    if (!isFinite(t)) continue;
    const n = S.livePts.length, tail = n ? S.livePts[n - 1] : null;
    if (tail && t >= tail.t + 1) { S.livePts.push(p); continue; }
    if (tail && Math.abs(tail.t - t) < 1) { S.livePts[n - 1] = p; continue; }
    const i = S.livePts.findIndex(q => Math.abs(q.t - t) < 1);
    if (i >= 0) S.livePts[i] = p;
    else { S.livePts.push(p); needSort = true; }
  }
  if (needSort) S.livePts.sort((a, b) => a.t - b.t);
  const cut = Clock.now() - 240;
  while (S.livePts.length > 2 && S.livePts[1].t < cut) S.livePts.shift();
}
// Seed the live chart immediately from the server's continuous 5-second background ring buffer
// (falling back to 1-minute sys-history samples only when the server just started).
function seedLive() {
  const c = S.charts.live, now = Clock.now();
  const pts = (S.liveRecent && S.liveRecent.length ? S.liveRecent : S.sysRecent || []).filter(p => p.t > now - 240);
  if (pts.length) {
    mergeLivePts(pts);
    if (c) c.push(S.livePts);
  }
}
async function loadSys(force) {
  if (!force && Date.now() - S.sysAt < 60000) return;
  const viewSeq = S.viewSeq, seq = ++S.sysSeq;
  try {
    const r = await api('sys-history');
    if (seq !== S.sysSeq) return;
    // 5-minute averages: one point a minute is too jagged to read at a glance
    const B = new Map();
    for (const [tt, cpu, mem, rx, tx] of r.points || []) {
      const k = Math.floor(tt / 300) * 300, b = B.get(k) || {t: k + 150, n: {}, s: {}};
      for (const [key, v] of [['cpu', cpu], ['mem', mem], ['down', tx == null ? null : tx * 8 / 1e6], ['up', rx == null ? null : rx * 8 / 1e6]])
        if (v != null) { b.s[key] = (b.s[key] || 0) + v; b.n[key] = (b.n[key] || 0) + 1; }
      B.set(k, b);
    }
    S.sys = [...B.values()].sort((a, b) => a.t - b.t).map(b => {
      const p = {t: b.t}; for (const k of ['cpu', 'mem', 'down', 'up']) p[k] = b.n[k] ? b.s[k] / b.n[k] : null; return p;
    });
    S.liveRecent = Array.isArray(r.live) ? r.live.filter(q => q && q.length >= 3 && q[2] != null).map(([tt, rx, tx]) => ({t: tt, down: tx * 8 / 1e6, up: rx * 8 / 1e6})) : [];
    S.sysRecent = (r.points || []).slice(-4).filter(q => q[4] != null).map(([tt, , , rx, tx]) => ({t: tt, down: tx * 8 / 1e6, up: rx * 8 / 1e6}));
    S.sysAt = Date.now();
  } catch (e) { return; }
  if (viewSeq === S.viewSeq && S.view === 'home' && S.charts.sys) { S.charts.sys.set(S.sys); S.charts.net.set(S.sys); seedLive(); }
}

function updateHome() {
  const d = S.data, hl = d.health || {}, s = d.settings, c = S.charts;
  if (!c.live) return;
  const lang = typeof L === 'string' ? L : '';
  const setIfChanged = (el, sig, build) => {
    if (!el) return false;
    const ds = el.dataset || (el.dataset = {});
    if (ds.sig === sig && (el.childElementCount == null || el.childElementCount > 0)) return false;
    ds.sig = sig;
    el.replaceChildren(...build());
    return true;
  };
  const now = hl.time || Clock.now();
  if (hl.tx_rate != null) {
    const pt = {t: now, down: hl.tx_rate * 8 / 1e6, up: hl.rx_rate * 8 / 1e6};
    if (Array.isArray(S.livePts)) {
      const n = S.livePts.length, tail = n ? S.livePts[n - 1] : null;
      if (tail && Math.abs(tail.t - pt.t) < 1) S.livePts[n - 1] = pt;
      else S.livePts.push(pt);
      const cut = now - 240;
      while (S.livePts.length > 2 && S.livePts[1].t < cut) S.livePts.shift();
    }
    c.live.push([pt]);
  }
  c.tw.down.set(hl.tx_rate != null ? hl.tx_rate * 8 / 1e6 : null);
  const upMbps = fmt.mbps(hl.rx_rate != null ? hl.rx_rate * 8 / 1e6 : null);
  setIfChanged($('kDownS'), lang + '|' + upMbps, () => [h('span', null, t('up_') + ' ', h('b', {class: 'num'}, upMbps), ' Mbps')]);
  let active = 0, quotaPaused = 0;
  for (const u of d.users) {
    if (u.enabled) active++;
    else if (u.disabled_reason === 'quota') quotaPaused++;
  }
  c.tw.online.set(d.online);
  const onlineUnit = '/ ' + d.users.length + ' ' + tn('users_n', d.users.length);
  const onlineUEl = $('kOnlineU');
  if (onlineUEl && onlineUEl.textContent !== onlineUnit) onlineUEl.textContent = onlineUnit;
  setIfChanged($('kOnlineS'), lang + '|' + active + '|' + d.users.length, () => [
    h('span', null, t('active_n') + ' ', h('b', null, active)),
    h('span', null, t('paused_n') + ' ', h('b', null, d.users.length - active))]);
  const rows = S.days.map(x => ({day: x.day, upload: x.up, download: x.down}));
  const days30 = last30(S.daysToday), d30 = new Set(days30), d7 = new Set(days30.slice(-7));
  const total = rows.filter(r => d30.has(r.day)).reduce((a, r) => a + r.upload + r.download, 0);   // the same 30 days as the chart
  const today = days30[days30.length - 1], tr = rows.find(r => r.day === today);
  const last7 = rows.filter(r => d7.has(r.day)).reduce((a, r) => a + r.upload + r.download, 0) / 7;
  c.tw.month.set(total);
  const monthUEl = $('kMonthU');
  if (monthUEl && monthUEl.textContent !== 'GB') monthUEl.textContent = 'GB';
  const todayB = fmt.bytes(tr ? tr.upload + tr.download : 0), avg7B = fmt.bytes(last7);
  setIfChanged($('kMonthS'), lang + '|' + todayB + '|' + avg7B, () => [
    h('span', null, t('today') + ' ', h('b', null, todayB)),
    h('span', null, t('avg7') + ' ', h('b', null, avg7B))]);
  c.tw.mem.set(hl.mem_total ? hl.mem_used * 100 / hl.mem_total : null);
  const loadTxt = hl.load == null ? '—' : hl.load.toFixed(2), upTxt = dur(hl.uptime);
  setIfChanged($('kMemS'), lang + '|' + loadTxt + '|' + (hl.cpus || '—') + '|' + upTxt, () => [
    h('span', null, t('load') + ' ', h('b', null, loadTxt)),
    h('span', null, (hl.cpus || '—') + ' CPU'),
    h('span', null, t('uptime') + ' ', h('b', null, upTxt))]);
  const daysKey = JSON.stringify([rows, days30]);
  if (daysKey !== c.daysKey) { c.daysKey = daysKey; c.days.set(rows, days30); }
  // Top 5 active users right now (live speed + online devices)
  const devCount = u => {
    const o = u.online;
    if (!o) return 0;
    return o.devices != null ? o.devices : (Array.isArray(o.ips) ? o.ips.length : (o ? 1 : 0));
  };
  const liveUsers = (d.users || []).filter(u => devCount(u) > 0 || (u.rate_down || 0) + (u.rate_up || 0) > 0)
    .sort((a, b) => ((b.rate_down || 0) + (b.rate_up || 0)) - ((a.rate_down || 0) + (a.rate_up || 0))
      || devCount(b) - devCount(a)
      || ((b.used_down || 0) + (b.used_up || 0)) - ((a.used_down || 0) + (a.used_up || 0)))
    .slice(0, 5);
  const topSig = JSON.stringify([lang, liveUsers.map(u => [u.id, u.name, devCount(u), Math.round((u.rate_down || 0) / 1024), Math.round((u.rate_up || 0) / 1024), fmt.bytes((u.used_down || 0) + (u.used_up || 0))])]);
  setIfChanged($('topNow'), topSig, () => {
    if (!liveUsers.length) return [h('div', {class: 'empty', style: 'padding:28px 12px'}, t('no_active_now'))];
    const maxSpd = Math.max(1, ...liveUsers.map(u => (u.rate_down || 0) + (u.rate_up || 0)));
    return liveUsers.map((u, i) => {
      const rd = (u.rate_down || 0) * 8 / 1e6, ru = (u.rate_up || 0) * 8 / 1e6, spd = (u.rate_down || 0) + (u.rate_up || 0);
      const devs = devCount(u), pct = spd > 0 ? Math.max(6, Math.round(spd / maxSpd * 100)) : 8;
      const usedStr = fmt.bytes((u.used_down || 0) + (u.used_up || 0));
      const open = () => openUser(u.id);
      const row = h('div', {class: 'top-row', tabindex: '0', role: 'button', onclick: open, onkeydown: e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } }},
        h('span', {class: 'rank' + (i === 0 ? ' r1' : '')}, '#' + (i + 1)),
        h('div', {style: 'min-width:0'},
          h('div', {class: 'nm'}, devs > 0 ? h('span', {class: 'on-dot'}) : null, u.name || ('#' + u.id)),
          h('div', {class: 'muted', style: 'font-size:11px;margin-top:1px'}, [devs > 0 ? t('dev_n')(devs) : '', usedStr].filter(Boolean).join(' · ')),
          h('div', {class: 'bar'}, h('i', {style: 'width:' + pct + '%'}))),
        h('div', {class: 'v'},
          spd > 0 ? ('↓ ' + fmt.mbps(rd) + ' Mbps') : t('online'),
          h('small', null, spd > 0 ? ('↑ ' + fmt.mbps(ru) + ' Mbps') : usedStr)));
      return row;
    });
  });
  // services: rebuild DOM only when service status, ports, BBR, or cert summary actually changed
  const svcSig = JSON.stringify([lang, s.reality_enabled, d.services.xray, s.reality_port, s.reality_target,
    s.hy2_enabled, d.services.hysteria, s.hy2_port, s.hy2_hop, s.hy2_hop_range,
    s.tuic_enabled, d.services.tuic, s.tuic_port, !!hl.bbr, hl.kernel || '',
    !!d.cert.trusted, d.cert.names, s.public_host]);
  setIfChanged($('svcList'), svcSig, () => {
    const svc = (name, on, act, detail) => h('div', {class: 'svc'}, h('b', null, name),
      !on ? chip('off', t('off')) : act === true ? chip('ok', t('running')) : act === false ? chip('bad', t('stopped')) : chip('off', t('unknown')), h('small', null, detail));
    return [
      svc('VLESS + REALITY', s.reality_enabled, d.services.xray, 'TCP ' + s.reality_port + ' · ' + s.reality_target),
      svc('Hysteria 2', s.hy2_enabled, d.services.hysteria, 'UDP ' + s.hy2_port + (s.hy2_hop ? ' + ' + s.hy2_hop_range : '')),
      svc('TUIC v5', s.tuic_enabled, d.services.tuic, 'UDP ' + s.tuic_port),
      h('div', {class: 'svc'}, h('b', null, t('bbr')), hl.bbr ? chip('ok', t('yes')) : chip('warn', t('no')), h('small', null, hl.kernel || '')),
      h('div', {class: 'svc'}, h('b', null, t('cert_mode')), d.cert.trusted ? chip('ok', t('cert_ok')) : chip('warn', t('cert_self_s')), h('small', null, d.cert.names.join(', ') || s.public_host))];
  });
  // alerts: rebuild DOM only when alert inputs change so hover/focus on alert action buttons stays stable
  const sm = d.server_month || {}, cap = d.settings.server_cap_gb * GB, smu = (sm.rx || 0) + (sm.tx || 0);
  const up = d.upgrade || {};
  const upgFailed = !!(up.last && !up.last.ok && !up.running && up.last.at > Date.now() / 1000 - 7 * 86400 && (!up.newer || up.last.to === up.latest));
  const upAll = up.all || {}, upAllRun = !!(upAll.run && !upAll.run.ended), upBehind = upAll.nodes_can || 0;
  const upHasNodes = !!upAll.nodes;
  const alertSig = JSON.stringify([lang, s.reality_enabled && d.services.xray === false,
    s.hy2_enabled && d.services.hysteria === false, s.tuic_enabled && d.services.tuic === false,
    quotaPaused, d.pending_requests || 0, d.open_feedback || 0,
    cap && smu >= cap * .8 ? [fmt.bytes(smu), fmt.bytes(cap), smu >= cap] : 0,
    d.line_trouble || [], d.renew_days != null && d.renew_days <= 7 ? [d.renew_days, s.vps_renew_note || ''] : 0,
    (up.newer || upBehind) && !up.running && !upAllRun && !s.auto_upgrade ? [up.latest, upBehind, upHasNodes] : 0, upgFailed ? up.last.to : 0,
    d.moved ? [d.moved.to, d.moved.still] : 0]);
  const alertsEl = $('alerts');
  const alertsDs = alertsEl && (alertsEl.dataset || (alertsEl.dataset = {}));
  if (alertsEl && alertsDs.sig !== alertSig) {
    alertsDs.sig = alertSig;
    const al = [];
    for (const [k, on, a] of [['VLESS + REALITY', s.reality_enabled, d.services.xray], ['Hysteria 2', s.hy2_enabled, d.services.hysteria], ['TUIC v5', s.tuic_enabled, d.services.tuic]])
      if (on && a === false) al.push(h('div', {class: 'alert bad'}, icon('pulse'), k + ' · ' + t('stopped'), h('button', {class: 'btn sm', onclick: () => go('system')}, t('doctor'))));
    if (quotaPaused) al.push(h('div', {class: 'alert'}, icon('gauge'), t('al_quota')(quotaPaused), h('button', {class: 'btn sm', onclick: () => { S.f = 'paused'; S.q = ''; go('users'); }}, t('al_go'))));
    if (d.pending_requests) al.push(h('div', {class: 'alert'}, icon('inbox'), t('al_req')(d.pending_requests), h('button', {class: 'btn sm', onclick: () => go('members')}, t('al_go'))));
    if (d.open_feedback) al.push(h('div', {class: 'alert'}, icon('inbox'), t('al_fb')(d.open_feedback), h('button', {class: 'btn sm', onclick: () => go('feedback')}, t('al_go'))));
    if (cap && smu >= cap * .8) al.push(h('div', {class: 'alert' + (smu >= cap ? ' bad' : '')}, icon('gauge'), t('server_month') + ' ' + fmt.bytes(smu) + ' / ' + fmt.bytes(cap), h('button', {class: 'btn sm', onclick: () => go('servers')}, t('nav_servers'))));
    for (const r of d.line_trouble || [])
      al.push(h('div', {class: 'alert bad'}, icon('alert'), t('line_down')(r.users, r.name) + (r.here ? '' : t('line_far')),
        r.here ? h('button', {class: 'btn sm', onclick: () => changePort(r.line, r.name, () => { if (S.view === 'home') updateHome(); })}, t('change_port')) : null));
    if (d.renew_days != null && d.renew_days <= 7)
      al.push(h('div', {class: 'alert' + (d.renew_days <= 1 ? ' bad' : '')}, icon('clock'), t('renew_left')(d.renew_days) + (s.vps_renew_note ? ' · ' + s.vps_renew_note : ''),
        h('button', {class: 'btn sm', onclick: () => go('servers')}, t('nav_servers'))));
    if ((up.newer || upBehind) && !up.running && !upAllRun && !s.auto_upgrade)
      al.push(h('div', {class: 'alert'}, icon('arrowUp'), up.newer ? t('upg_new')(up.latest) : t('upg_nodes_behind')(upBehind),
        h('button', {class: 'btn sm', onclick: () => go('system')}, upHasNodes ? t('upg_all_go')(up.latest) : t('upg_go')(up.latest))));
    if (d.moved)
      al.push(h('div', {class: 'alert warn'}, icon('server'), t('mv_done')(d.moved.to, d.moved.still || 0), h('button', {class: 'btn sm', onclick: () => go('system')}, t('mv'))));
    if (upgFailed)
      al.push(h('div', {class: 'alert bad'}, icon('alert'), t('upg_failed')(up.last.to), h('button', {class: 'btn sm', onclick: () => go('system')}, t('upg'))));
    alertsEl.replaceChildren(...al);
  }
  loadSys(false);
}

async function changePort(line, name, redraw, applied) {
  const current = pageCurrent(S.view);
  if (!current()) return;
  if (!await confirmBox(t('change_port_q')(name), t('change_port_tip'), {confirm: t('change_port')})) return;
  if (!current()) return;
  try {
    const r = await api('change-port', {line});
    if (!current()) return;
    if (r?.ok !== true || !Number.isInteger(r.port)) throw Error(KT.failed);
    if (applied) applied(r.port);
    const ff = r.firewall_failed && r.firewall_failed.length;
    toast(ff ? t('port_changed_fw')(r.port, r.firewall_failed.join(', ')) : t('port_changed')(r.port), ff ? 'err' : undefined);
    await load();
    if (redraw && current()) redraw();
  } catch (e) { if (current()) err(e); }
}

/* ---------------- users ---------------- */
function userState(u) {
  if (u.enabled) return chip('ok', t('enabled'));
  if (u.disabled_reason === 'devices') return chip('warn', t('r_devices'));
  return chip(u.disabled_reason === 'manual' || !u.disabled_reason ? 'off' : 'bad', t({quota: 'r_quota', expired: 'r_expired', remote: 'r_remote'}[u.disabled_reason] || 'r_manual'));
}
// "12月5日" / "Dec 5" (the year only when it is not this one), like the member center
const dayLabel = iso => {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(iso || '');
  if (!m) return iso || '—';
  const y = +m[1], mo = +m[2], d = +m[3], same = y === new Date().getFullYear();
  return L === 'zh' ? (same ? '' : y + '年') + mo + '月' + d + '日'
    : ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][mo - 1] + ' ' + d + (same ? '' : ', ' + y);
};
const expText = u => u.expire_at ? dayLabel(u.expire_day || dateStr(u.expire_at)) : u.expire_after_days ? u.expire_after_days + ' ' + t('days') + ' · ' + t('exp_waiting') : t('never');
// Bytes an account may use now. A capped plan whose share went to invitees is 'used up', never 'unlimited'.
const quotaBytes = u => u.quota_gb ? Math.max(0, (u.quota_eff ?? u.quota_gb) * GB) : null;
const quotaFraction = (u, q = quotaBytes(u)) => q == null ? 0 : q > 0 ? (u.used_up + u.used_down) / q : 1;
const FILTERS = {
  all: () => true, online: u => !!u.online, active: u => !!u.enabled, paused: u => !u.enabled,
  soon: u => u.enabled && u.expire_at && u.expire_at - Date.now() / 1000 < 7 * 86400,
  low: u => u.enabled && quotaFraction(u) >= .8
};
const SORTS = {
  id: (a, b) => a.id - b.id, name: (a, b) => a.name.localeCompare(b.name, L === 'zh' ? 'zh-CN' : 'en'),
  used: (a, b) => (b.used_up + b.used_down) - (a.used_up + a.used_down),
  exp: (a, b) => (a.expire_at || 9e12) - (b.expire_at || 9e12) || a.id - b.id,
  seen: (a, b) => (b.online ? 1 : 0) - (a.online ? 1 : 0) || b.last_seen - a.last_seen
};
function matchesUserSearch(u, q) {
  return !q || u.name.toLowerCase().includes(q) || (u.note || '').toLowerCase().includes(q);
}
async function bulk(action) {
  const current = pageCurrent('users');
  if (!current()) return;
  if (userSnapshotBlocked()) return;
  const ids = [...S.sel]; if (!ids.length) return;
  // Search input can be ahead of its debounced results. Never use the old selection then.
  const selectionChanged = () => ($('uSearch')?.value ?? S.q) !== S.q ||
    ids.length !== S.sel.size || ids.some(id => !S.sel.has(id));
  if (selectionChanged()) return toast(t('selection_changed'), 'err');
  let value = 0;
  if (action === 'extend' || action === 'add_gb' || action === 'add_extra') {
    const k = {extend: ['q_bulk_extend', 'extend_days', '30', 'b_extend'], add_gb: ['q_bulk_addgb', 'add_gb_q', '50', 'b_addgb'],
      add_extra: ['q_bulk_addextra', 'add_extra_q', '20', 'b_addextra']}[action];
    const v = await modal({title: t(k[0])(ids.length), text: t(k[1]), input: true, type: 'number', value: k[2], confirm: t(k[3])});
    if (v == null) return; value = Number(v);
  }
  if (action === 'reset' && !await confirmBox(t('q_bulk_reset')(ids.length), t('confirm_bulk_reset'), {danger: true, confirm: t('b_reset')})) return;
  if (action === 'delete' && !await confirmBox(t('q_bulk_del')(ids.length), t('confirm_bulk_del'), {danger: true, confirm: t('del')})) return;
  if (action === 'rotate' && !await confirmBox(t('q_bulk_rotate')(ids.length), t('confirm_bulk_rotate'), {confirm: t('b_rotate')})) return;
  if (!current()) return;
  if (selectionChanged()) return toast(t('selection_changed'), 'err');
  // Polling updates the data even while a dialog defers the list redraw.
  const q = S.q.toLowerCase(), activeFilter = FILTERS[S.f] || FILTERS.all;
  const missing = new Set(ids);
  for (const u of S.data.users) {
    if (missing.has(u.id) && matchesUserSearch(u, q) && activeFilter(u)) missing.delete(u.id);
  }
  if (missing.size) {
    drawUsers();
    return toast(t('selection_changed'), 'err');
  }
  const selection = S.sel;
  const result = await saveUserChange(() => api('users-bulk', {ids, action, value}), r => {
    if (r.skip_reason) toast(t('skip_' + r.skip_reason), 'err');
    else if (r.skipped) toast(t('bulk_result')(r.applied, r.skipped), r.applied ? undefined : 'err');
    else toast(t('bulk_done') + ' ' + r.done);
    if (r.still_paused) toast(t('still_n').replace('{n}', r.still_paused), 'err');
  });
  if (!result?.active()) return;
  if (S.sel === selection && (action === 'delete' || !result.loaded || !current())) {
    for (const id of ids) S.sel.delete(id);
  }
  if (S.view === 'users') drawUsers();
}
function usageBar(u) {
  const used = u.used_up + u.used_down, q = quotaBytes(u), p = quotaFraction(u, q);
  return h('div', null, h('div', {class: 'use-top'}, h('b', null, fmt.bytes(used)), h('span', null, q != null ? fmt.bytes(q) : t('unlimited'))),
    h('div', {class: 'bar' + (p > .95 ? ' bad' : p > .8 ? ' warn' : '')}, h('i', {style: 'width:' + Math.min(100, p * 100) + '%'})));
}
function renderUsersList() {
  const body = $('uBody'); if (!body || !S.data) return;
  const us = S.data.users, q = S.q.toLowerCase();
  const filterKeys = Object.keys(FILTERS), chipCounts = new Array(filterKeys.length).fill(0);
  const activeFilter = FILTERS[S.f] || FILTERS.all;
  const list = [];
  let localCount = 0;
  for (const u of us) {
    if (S.data.node_master && !u.remote_id) localCount++;
    if (!matchesUserSearch(u, q)) continue;
    for (let i = 0; i < filterKeys.length; i++) if (FILTERS[filterKeys[i]](u)) chipCounts[i]++;
    if (activeFilter(u)) list.push(u);
  }
  // A search, filter or poll can remove rows. Only visible matches may remain selected.
  if (S.sel.size) {
    const visible = new Set(list.map(u => u.id));
    for (const id of S.sel) if (!visible.has(id)) S.sel.delete(id);
  }
  list.sort(SORTS[S.sort] || SORTS.id);
  const sig = JSON.stringify([L, S.data.node_master || '', S.q, S.f, S.sort, us.length, localCount,
    Math.floor(Date.now() / 60000), chipCounts, [...S.sel].sort((a, b) => a - b),
    list.map(u => [u.id, u.name, u.note || '', u.enabled ? 1 : 0, u.disabled_reason || '', u.used_up, u.used_down,
      u.quota_gb, u.quota_eff, u.expire_at, u.expire_day || '', u.expire_after_days || 0, u.reset_day || 0,
      u.max_ips || 0, u.limit_mbps || 0, u.throttled ? 1 : 0, u.remote_id || '', u.last_seen || 0,
      u.online ? (u.online.devices != null ? u.online.devices : u.online.ips.length) + ':' + (u.online.protocols || []).join(',') : ''])]);
  if (body.dataset.sig === sig && body.childElementCount) return;
  body.dataset.sig = sig;
  const chips = h('div', {class: 'chips'}, filterKeys.map((k, i) => {
    const n = chipCounts[i];
    return k !== 'all' && !n && S.f !== k ? null : h('button', {class: 'filter-chip', 'aria-pressed': String(S.f === k), onclick: () => { S.f = k; renderUsersList(); }}, t('f_' + k), h('span', {class: 'n'}, n));
  }));
  const allSel = list.length > 0 && list.every(u => S.sel.has(u.id));
  const selAll = h('input', {type: 'checkbox', 'aria-label': t('sel_all') + ' (' + list.length + ')', checked: allSel, disabled: !list.length});
  selAll.indeterminate = !allSel && S.sel.size > 0;
  selAll.onchange = () => { for (const u of list) selAll.checked ? S.sel.add(u.id) : S.sel.delete(u.id); renderUsersList(); };
  const head = h('div', {class: 'acct-grid u-grid acct-head'},
    h('label', {class: 'c-sel'}, selAll, h('span', {class: 'mob-only'}, t('sel_all') + ' (' + list.length + ')')),
    h('div', {class: 'c-name'}, t('name')), h('div', {class: 'c-use'}, t('usage_quota')),
    h('div', {class: 'c-exp'}, t('expires')), h('div', {class: 'c-state'}, t('status')), h('div', {class: 'c-acts'}));
  const rows = list.map(u => {
    const box = h('input', {type: 'checkbox', checked: S.sel.has(u.id), 'aria-label': u.name});
    box.onchange = () => { box.checked ? S.sel.add(u.id) : S.sel.delete(u.id); renderUsersList(); };
    const dev = u.online ? (u.online.devices != null ? u.online.devices : u.online.ips.length) : 0;
    return h('div', {class: 'acct-grid u-grid acct-row' + (S.sel.has(u.id) ? ' sel' : ''), tabindex: '0',
        onclick: e => { if (!e.target.closest('button,input,label')) openUser(u.id); }, onkeydown: e => { if (e.key === 'Enter' && e.target === e.currentTarget) openUser(u.id); }},
      h('label', {class: 'c-sel'}, box),
      h('div', {class: 'who'}, h('span', {class: 'ava', style: 'background:' + AVA[u.id % AVA.length]}, sealText(u.name || '?')),
        h('div', {style: 'min-width:0'}, h('b', {title: u.name}, u.online ? h('span', {class: 'on-dot', title: t('online_now')}) : null, u.name),
          h('small', null, u.online ? t('online_now') + (dev ? ' · ' + dev + (u.max_ips ? '/' + u.max_ips : '') + ' ' + tn('devices', dev) : '') + ' · ' + protoNames(u.online.protocols).join(' / ')
            : noteText(u.note) || (u.last_seen ? t('last_seen') + ' ' + fmt.ago(u.last_seen) : '—')),
          h('div', {class: 'mob-exp' + (FILTERS.soon(u) ? ' warn' : '')}, t('expires') + (L === 'zh' ? '：' : ': ') + expText(u)))),
      h('div', {class: 'c-use'}, usageBar(u)),
      h('div', {class: 'c-exp'}, h('span', {class: u.expire_at || u.expire_after_days ? 'num' : null, style: FILTERS.soon(u) ? 'color:var(--warn);font-weight:600' : null}, expText(u)), u.reset_day || u.max_ips ? h('div', {class: 'cell-sub'},
        [u.reset_day ? t('reset_on').replace('{d}', u.reset_day) : '', u.max_ips ? t('dev_limit') + ' ' + u.max_ips : ''].filter(Boolean).join(' · ')) : null,
        u.limit_mbps ? h('div', {class: 'cell-sub'}, (u.throttled ? t('slowed') : t('limited_now')) + ' ' + u.limit_mbps + ' Mbps') : null),
      h('div', {class: 'c-state'}, userState(u)),
      h('div', {class: 'row-acts c-acts'}, h('button', {class: 'btn sm soft', title: t('share'), 'aria-label': t('share') + ' · ' + u.name, onclick: () => openUser(u.id)}, icon('link'), h('span', null, t('share'))),
        h('button', {class: 'btn sm icon', title: t('edit'), onclick: () => {
          // A row may be reused when only non-visible settings such as server access changed.
          const latest = S.data.users.find(row => row.id === u.id);
          if (latest) editUser(latest);
        }}, icon('edit'))));
  });
  const bb = (a, ic, k, cls) => h('button', {class: 'btn sm' + (cls ? ' ' + cls : ''), onclick: () => bulk(a)}, icon(ic), t(k));
  const bulkBar = S.sel.size ? h('div', {class: 'bulk-bar'}, h('b', null, t('selected') + ' ' + S.sel.size),
    h('div', {class: 'bulk-acts'}, bb('enable', 'play', 'enable'), bb('disable', 'pause', 'disable'), bb('extend', 'clock', 'b_extend'), bb('add_extra', 'plus', 'b_addextra'), bb('add_gb', 'plus', 'b_addgb'),
      bb('reset', 'refresh', 'b_reset'), bb('rotate', 'key', 'b_rotate'), bb('delete', 'x', 'del', 'danger')),
    h('button', {class: 'btn sm ghost', onclick: () => { S.sel.clear(); renderUsersList(); }}, t('clear_sel'))) : null;
  const clearBtn = (S.q || S.f !== 'all') ? h('button', {class: 'btn sm', style: 'margin-top:8px', onclick: () => {
    S.q = ''; S.f = 'all'; const sEl = $('uSearch'); if (sEl) sEl.value = ''; renderUsersList();
  }}, t('clear_filter')) : null;
  const emptyBox = us.length ? h('div', {class: 'empty-state', style: 'padding:28px 16px'}, h('p', null, t('no_match')), clearBtn)
    : h('div', {class: 'empty'}, t('no_users'));
  body.replaceChildren(...[localNotice(us)].filter(Boolean), chips, ...[bulkBar].filter(Boolean),
    h('div', {class: 'panel'}, head, ...(rows.length ? rows : [emptyBox])));
}
// A server managed by a main server still has the accounts made on it before (the setup wizard's first user) and
// any added here since. They work, but the main server neither sees nor bills them: say so, and offer to remove them.
function localNotice(us) {
  if (!S.data.node_master) return null;
  const local = us.filter(u => !u.remote_id);
  if (!local.length) return null;
  const b = h('button', {class: 'btn sm danger'}, icon('x'), t('local_del'));
  b.onclick = async () => {
    if (!await confirmBox(t('q_local_del')(local.length), t('local_del_tip'), {danger: true, confirm: t('local_del')})) return;
    b.disabled = true;
    try { await api('users-bulk', {ids: local.map(u => u.id), action: 'delete', value: 0}); toast(t('saved')); await load(); drawUsers(); }
    catch (e) { err(e); b.disabled = false; }
  };
  return h('div', {class: 'alert warn'}, icon('server'), h('div', {style: 'flex:1'},
    t('local_accts').replace('{m}', S.data.node_master).replace('{n}', local.length).replace('{names}', local.slice(0, 5).map(u => u.name).join('、') + (local.length > 5 ? '…' : ''))), b);
}
function drawUsers() {
  if (S.view !== 'users' || !$('view')) return;
  if ($('uBody')) { renderUsersList(); return; }
  const search = h('input', {id: 'uSearch', type: 'search', 'aria-label': t('search'), placeholder: t('search'), value: S.q});
  let composing = false, searchTimer = 0;
  const applySearch = () => {
    clearTimeout(searchTimer); searchTimer = 0;
    if ($('uSearch') !== search) return;
    S.q = search.value; renderUsersList();
  };
  search.addEventListener('compositionstart', () => { composing = true; });
  search.addEventListener('compositionend', () => { composing = false; applySearch(); });
  search.oninput = e => {
    if (composing || e.isComposing) return;
    clearTimeout(searchTimer);
    if (!search.value) { applySearch(); return; }
    searchTimer = setTimeout(applySearch, 80);
  };
  const sort = h('select', {'aria-label': t('sort_users')}, Object.keys(SORTS).map(k => h('option', {value: k}, t('s_' + k)))); sort.value = S.sort;
  sort.onchange = () => { S.sort = sort.value; renderUsersList(); };
  const body = h('div', {id: 'uBody', class: 'stack'});
  $('view').replaceChildren(h('section', {class: 'page' + (S.fresh ? '' : ' still')},
    h('div', {class: 'toolbar'}, h('div', {class: 'search'}, icon('search'), search), sort,
      h('div', {class: 'tool-r'}, h('button', {class: 'btn', onclick: batchAdd}, icon('users'), t('batch_add')),
        h('a', {class: 'btn', href: 'api/users-export', download: ''}, icon('arrowDown'), t('export_csv')))),
    body));
  renderUsersList();
}

function batchAdd() {
  const current = drawerCurrent(++S.drawerSeq), visit = S.viewSeq;
  if (!current()) return;
  const f = {prefix: h('input', {type: 'text', maxlength: '24', required: true, value: L === 'zh' ? '用户' : 'user'}), count: h('input', {type: 'number', min: '1', max: '200', required: true, value: '10'}),
    quota: h('input', {type: 'number', min: '0', max: '1000000', step: 'any', required: true, value: '100'}), reset: h('input', {type: 'number', min: '0', max: '31', value: '0'}),
    mode: h('select', null, h('option', {value: 'never'}, t('exp_never')), h('option', {value: 'days'}, t('exp_days')), h('option', {value: 'first'}, t('exp_first'))),
    days: h('input', {type: 'number', min: '1', max: '3650', required: true, value: '30'}), ips: h('input', {type: 'number', min: '0', max: '100', value: '0'}),
    note: h('input', {type: 'text', maxlength: '200'})};
  f.mode.value = 'first';
  const daysF = field(t('exp_first_days'), f.days);
  const sync = () => { daysF.hidden = f.mode.value === 'never'; f.days.disabled = daysF.hidden; daysF.firstChild.textContent = t(f.mode.value === 'first' ? 'exp_first_days' : 'exp_days'); };
  f.mode.onchange = sync; sync();
  const save = h('button', {class: 'btn primary', type: 'submit'}, icon('check'), t('batch_add'));
  const form = h('form', {class: 'stack'}, h('div', {class: 'form-grid'}, field(t('batch_prefix'), f.prefix), field(t('batch_count'), f.count),
      field(t('quota'), f.quota), field(t('reset_day'), f.reset), field(t('exp_mode'), f.mode), daysF, field(t('max_ips'), f.ips)), field(t('note'), f.note),
    h('div', {style: 'display:flex;gap:8px;justify-content:flex-end'}, h('button', {class: 'btn ghost', type: 'button', onclick: closeDrawer}, t('cancel')), save));
  form.onsubmit = async e => {
    e.preventDefault(); if (!current() || save.disabled || !form.reportValidity()) return;
    const days = Number(f.days.value);
    await saveDrawerChange(current, save, () => api('users-batch', {
      prefix: f.prefix.value.trim(), count: Number(f.count.value), quota_gb: Number(f.quota.value), reset_day: Number(f.reset.value || 0),
      max_ips: Number(f.ips.value || 0), note: f.note.value, expire_days: f.mode.value === 'days' ? days : 0, expire_after_days: f.mode.value === 'first' ? days : 0
    }), r => toast(Array.isArray(r.ids) ? t('batch_made') + ' ' + r.ids.length : t('saved')), r => {
      if (visit !== S.viewSeq) return;
      S.sel = new Set(r.ids); S.f = 'all'; S.q = '';
      const search = $('uSearch'); if (search) search.value = '';
      if (S.view !== 'users') go('users');
    });
  };
  $('drawer').replaceChildren(h('div', {class: 'dr-h'}, h('span', {class: 'ava', style: 'background:var(--accent)'}, icon('users')),
      h('div', null, h('b', null, t('batch_add'))), h('button', {class: 'btn ghost icon', onclick: closeDrawer, title: KT.cancel}, icon('x'))),
    h('div', {class: 'dr-b'}, h('div', {class: 'dr-sec'}, form)));
  openDrawer(); setTimeout(() => f.prefix.focus(), 250);
}

// The drawer is one step in the history, so a phone's Back button closes it instead of leaving the page.
function drawerPush() {
  if (S.drawerHist) return;
  if (S.backPending) { S.pushAfterBack = true; return; }      // a close is still being undone: push after it
  try { history.pushState({drawer: 1}, '', location.hash); S.drawerHist = true; } catch (e) { /* no history */ }
}
function openDrawer() {
  const d = $('drawer');
  // Old save receipts can cover the next form's controls on a phone.
  if (d.querySelector('form')) document.querySelectorAll('#toasts .toast:not(.err)').forEach(el => el.remove());
  if (!d.classList.contains('on')) S.drawerOpener = document.activeElement;
  drawerPush();
  d.inert = false;
  d.classList.add('on');
  d.setAttribute('aria-hidden', 'false');
  d.setAttribute('aria-label', d.querySelector('.dr-h b')?.textContent || t('users'));
  $('scrim').classList.add('on');
  document.body.style.overflow = 'hidden';
  d.querySelector('.dr-h button')?.focus({preventScroll: true});
  for (const el of document.querySelectorAll('.app,.tabbar')) el.inert = true;
}
function closeDrawer(fromBack) {
  S.pushAfterBack = false;
  if (S.drawerHist) {
    // Click listeners receive an Event. Only popstate has already gone back.
    S.drawerHist = false;
    if (fromBack !== true) { S.backPending = true; try { history.back(); } catch (e) { S.backPending = false; } }
  }
  S.drawerSeq++;
  const d = $('drawer');
  if (!d || !d.classList.contains('on')) return;
  d.classList.remove('on');
  $('scrim').classList.remove('on');
  document.body.style.overflow = '';
  for (const el of document.querySelectorAll('.app,.tabbar')) el.inert = false;
  d.inert = true;
  S.drawerOpener?.focus({preventScroll: true});
  S.drawerOpener = null;
  d.setAttribute('aria-hidden', 'true');
}

async function openUser(id, first) {
  if (userSnapshotBlocked() || !S.data.users.some(x => x.id === id)) return;
  const revision = S.userRevision, visit = S.viewSeq;
  const seq = ++S.drawerSeq, current = drawerCurrent(seq);
  let links;
  try { links = await api('user-links?id=' + id); } catch (e) { if (current()) err(e); return; }
  if (!current() || visit !== S.viewSeq || !$('drawer') || userSnapshotBlocked()) return;
  // Even the link can have changed during a write (e.g. a rotation).
  if (revision !== S.userRevision) return openUser(id, first);
  const u = S.data.users.find(x => x.id === id); if (!u) return;
  const used = u.used_up + u.used_down, q = quotaBytes(u), fraction = quotaFraction(u, q);
  const histBox = h('div', {class: 'chart h160'});
  const devBox = h('div'), reqBox = h('div');
  const pwIn = h('input', {type: 'password', autocomplete: 'new-password', placeholder: t('pw_ph'), 'aria-label': t('pw_ph')});
  const ringBox = h('div', {class: 'ring-box'}, h('div', {class: 'chart'}), h('div', {class: 'lbl'}, h('b', null, q == null ? '∞' : fraction >= 10 ? '999%+' : fmt.pct(fraction)), h('small', null, q == null ? t('unlimited') : t('used'))));
  const act = async (btn, fn, ok) => saveDrawerChange(current, btn, fn, r => {
    if (r?.skip_reason) toast(t('skip_' + r.skip_reason), 'err');
    else if (r?.still_paused) toast(t('still_' + r.still_paused), 'err');
    else toast(ok || t('saved'));
  });
  const actBtn = (cls, ic, label, onClick) => { const b = h('button', {class: cls}, ...(ic ? [icon(ic)] : []), label); b.onclick = () => onClick(b); return b; };
  const imp = links.import;
  const sep = L === 'zh' ? '：' : ': ';
  $('drawer').replaceChildren(
    h('div', {class: 'dr-h'}, h('span', {class: 'ava', style: 'background:' + AVA[u.id % AVA.length]}, sealText(u.name || '?')),
      h('div', null, h('b', null, first ? t('done_title') : u.name), h('small', null, first ? t('done_sub') : (noteText(u.note) || ('#' + u.id)))),
      h('button', {class: 'btn ghost icon', onclick: closeDrawer, title: KT.cancel}, icon('x'))),
    h('div', {class: 'dr-b'},
      h('div', {class: 'dr-sec', onclick: appLinks(() => copyText(links.sub, t('share')))}, h('h4', null, t('share')), h('div', {class: 'share-top'}, h('img', {class: 'qr', alt: 'QR', src: 'api/qr?text=' + encodeURIComponent(links.sub)}),
          h('div', null, h('p', {class: 'muted', style: 'font-size:12.5px;margin:0 0 10px'}, t('share_tip')),
            h('div', {class: 'creds'}, links.sub))),
        h('div', {class: 'act-grid'}, h('button', {class: 'btn primary', onclick: () => copyText(links.sub, t('share'))}, icon('copy'), t('copy')),
          h('a', {class: 'btn', href: links.sub, target: '_blank', rel: 'noopener'}, icon('globe'), t('open_page'))),
        // on Windows our own app takes the subscription in one click (vps2vpn://install-config), like the member page
        imp.vps2vpn && /Windows/i.test(navigator.userAgent || '') ?
          h('a', {class: 'btn', href: imp.vps2vpn, style: 'margin-top:8px;width:100%'}, icon('bolt'), t('open_app')) : null,
        h('div', {class: 'import-grid', style: 'margin-top:8px'}, [['Clash', imp.clash], [L === 'zh' ? '小火箭' : 'Shadowrocket', imp.shadowrocket], ['Hiddify', imp.hiddify], ['sing-box', imp.singbox]].map(([n, href]) =>
          h('a', {class: 'btn', href}, t('import_to') + ' ' + n))),
        h('p', {class: 'muted', style: 'font-size:12px;margin:10px 0 0'}, t('apps_hint'))),
      reqBox,
      h('div', {class: 'dr-sec'}, h('h4', null, t('usage'), h('span', {class: 'right'}, userState(u))),
        h('div', {class: 'usage-hero'}, ringBox, h('div', {class: 'mini-stats'},
          h('div', null, h('small', null, t('used')), h('b', null, fmt.bytes(used))), h('div', null, h('small', null, q != null && u.quota_eff != null && u.quota_eff !== u.quota_gb ? t('eff_quota') : t('quota').split(/[（(]/)[0]), h('b', null, q != null ? fmt.bytes(q) : t('unlimited'), q != null && u.quota_eff != null && u.quota_eff !== u.quota_gb ? h('small', {class: 'muted'}, ' (' + t('plan') + ' ' + u.quota_gb + ' GB)') : null)),
          h('div', null, h('small', null, '↓ ' + t('down')), h('b', null, fmt.bytes(u.used_down))), h('div', null, h('small', null, '↑ ' + t('up_')), h('b', null, fmt.bytes(u.used_up))),
          h('div', null, h('small', null, t('expires')), h('b', null, expText(u))), h('div', null, h('small', null, t('last_seen')), h('b', null, u.online ? t('online_now') : fmt.ago(u.last_seen))),
          h('div', null, h('small', null, t('sub_fetched')), h('b', null, u.sub_fetched_at ? fmt.ago(u.sub_fetched_at) : t('sub_never'))),
          u.sub_ua ? h('div', {style: 'grid-column:1/-1'}, h('small', null, t('sub_app')), h('b', {style: 'font-size:12px;word-break:break-all'}, u.sub_ua)) : null,
          u.max_ips ? h('div', null, h('small', null, t('dev_limit')), h('b', null, (u.online ? (u.online.devices ?? u.online.ips.length) + ' / ' : '') + u.max_ips)) : null,
          u.shared_gb ? h('div', null, h('small', null, t('shared_out')), h('b', null, u.shared_gb + ' GB')) : null,
          u.extra_gb ? h('div', null, h('small', null, t('extra_now')), h('b', null, '+' + u.extra_gb + ' GB')) : null,
          u.invited_by_name ? h('div', null, h('small', null, t('invited_by')), h('b', null, u.invited_by_name)) : null,
          u.own_routing ? h('div', null, h('small', null, t('own_routing')), h('b', null, t('own_routing_on'))) : null,
          u.online && u.online.ips.length ? h('div', {style: 'grid-column:1/-1'}, h('small', null, t('online_now') + ' · ' + u.online.ips.length + ' ' + tn('devices', u.online.ips.length)), h('b', {style: 'font-size:12px'}, u.online.ips.join('  '))) : null))),
      h('div', {class: 'dr-sec'}, h('h4', null, t('history'), h('span', {class: 'right muted', style: 'font-weight:500'}, t('history_sub'))), histBox),
      devBox,
      u.remote_id ? null : h('div', {class: 'dr-sec'}, h('h4', null, t('member_login'), h('span', {class: 'right'}, u.has_login ? chip('ok', t('login_on')) : chip('off', t('login_off')))),
        h('p', {class: 'muted', style: 'font-size:12.5px;margin:0 0 10px;line-height:1.7'}, t('member_login_tip')),
        h('div', {style: 'display:flex;gap:8px;flex-wrap:wrap'}, pwIn,
          // An empty box would send password '' - which removes the sign-in - while the page said "saved".
          actBtn('btn', 'lock', t('set_pw'), b => { if (!pwIn.value) { toast(t('pw_first'), 'err'); pwIn.focus(); return; }
            act(b, () => api(`users/${u.id}/login`, {password: pwIn.value})); }),
          u.has_login ? actBtn('btn ghost', null, t('clear_pw'), b => act(b, () => api(`users/${u.id}/login`, {password: ''}), t('pw_cleared'))) : null),
        S.data.member_url ? h('div', {class: 'muted', style: 'font-size:12px;margin-top:8px;word-break:break-all'}, t('member_centre') + sep + S.data.member_url) : null),
      u.remote_id && S.data.node_master ? h('div', {class: 'dr-sec'}, h('div', {class: 'alert'}, icon('server'), t('remote_user').replace('{m}', S.data.node_master))) :
      h('div', {class: 'dr-sec'}, h('h4', null, t('actions')), h('div', {class: 'act-grid'},
        // the two things an owner does most for one person: more data this month, a later end date
        u.quota_gb ? actBtn('btn', 'plus', t('b_addextra'), async b => {
          const v = await modal({title: t('q_add_extra')(u.name), text: t(u.reset_day ? 'add_extra_one' : 'add_extra_nr'), input: true, type: 'number', value: '20', confirm: t('b_addextra')});
          if (v != null) await act(b, () => api('users-bulk', {ids: [u.id], action: 'add_extra', value: Number(v)}), t('added')); }) : null,
        u.expire_at ? actBtn('btn', 'clock', t('b_extend'), async b => {
          const v = await modal({title: t('q_extend')(u.name), text: t('extend_one'), input: true, type: 'number', value: '30', confirm: t('b_extend')});
          if (v != null) await act(b, () => api('users-bulk', {ids: [u.id], action: 'extend', value: Number(v)}), t('extended')); }) : null,
        h('button', {class: 'btn', onclick: () => { closeDrawer(); editUser(u); }}, icon('edit'), t('edit')),
        actBtn('btn', u.enabled ? 'pause' : 'play', u.enabled ? t('disable') : t('enable'), b => act(b, () => api(`users/${u.id}/save`, {enabled: !u.enabled}))),
        actBtn('btn', 'refresh', t('reset'), async b => { if (await confirmBox(t('q_reset'), t('confirm_reset') + (u.extra_gb ? ' ' + t('extra_gone') : ''), {confirm: t('reset')})) await act(b, () => api(`users/${u.id}/reset`, {})); }),
        actBtn('btn', 'key', t('rotate'), async b => { if (await confirmBox(t('q_rotate'), t('confirm_rotate'), {confirm: t('rotate')})) await act(b, () => api(`users/${u.id}/rotate`, {})); }),
        actBtn('btn danger', 'x', t('del'), async b => { if (await confirmBox(t('q_del')(u.name), t('confirm_del'), {danger: true, confirm: t('del')})) await act(b, () => api(`users/${u.id}/delete`, {})); })))));
  openDrawer();
  new Ring(ringBox.firstChild).set(fraction, fraction > .9 ? 'danger' : 'down');
  const drawDevices = () => api('users/' + u.id + '/devices').then(r => {
    if (seq !== S.drawerSeq || !devBox.isConnected || !r.on) return;
    const flip = async (x, b) => { b.disabled = true; try { await api(`users/${u.id}/devices/${x.device_id}/${x.revoked ? 'unrevoke' : 'revoke'}`, {}); toast(t('saved')); drawDevices(); } catch (e) { err(e); b.disabled = false; } };
    devBox.replaceChildren(h('div', {class: 'dr-sec'}, h('h4', null, t('dv'), h('span', {class: 'right muted', style: 'font-weight:500'}, String(r.devices.length))),
      h('p', {class: 'muted', style: 'font-size:12.5px;margin:0 0 10px;line-height:1.7'}, t('dv_tip')),
      h('div', {class: 'tl'}, ...(r.devices.length ? r.devices.map(x => { const b = h('button', {class: 'btn sm' + (x.revoked ? '' : ' danger')}, t(x.revoked ? 'dv_unrevoke' : 'dv_revoke')); b.onclick = () => flip(x, b);
        return deviceRow(x, t('dv_seen'), [x.revoked ? chip('bad', t('dv_revoked')) : null, b]); }) : [h('div', {class: 'empty', style: 'padding:12px'}, t('dv_none'))]))));
  }).catch(() => {});
  if (!u.remote_id) drawDevices();
  // A request waiting for this person is decided here too: the owner looking at them should not have to know
  // it sits on another page.
  if (!u.remote_id && S.data.pending_requests) api('requests').then(r => {
    const mine = r.requests.filter(x => x.user_id === u.id && x.status === 'pending');
    if (seq !== S.drawerSeq || !reqBox.isConnected || !mine.length) return;
    reqBox.replaceChildren(h('div', {class: 'dr-sec'}, ...mine.map(x => h('div', {class: 'alert warn'}, icon('inbox'),
      h('div', {style: 'flex:1'}, t('req_from'), h('b', {class: 'num'}, '+' + x.add_gb + ' GB'), x.reason ? h('div', {class: 'muted', style: 'font-size:12.5px'}, x.reason) : null),
      requestActions({...x, name: u.name}, current, (path, body) => act(null, () => api(path, body)))))));
  }).catch(() => {});
  api('users/' + u.id + '/history?days=30').then(r => {
    if (seq === S.drawerSeq && histBox.isConnected) new DayBars(histBox).set(r.days.map(x => ({day: x.day, upload: x.up, download: x.down})), last30(r.today));
  }).catch(() => {});
}

function serverChoices() {
  return [{id: 'main', name: (S.data.settings.node_name || 'vps2vpn') + (S.data.settings.traffic_rate !== 1 ? ' ×' + S.data.settings.traffic_rate : '')}]
    .concat((S.data.servers || []).map(x => ({id: x.id, name: x.name + (x.rate !== 1 ? ' ×' + x.rate : '')})));
}

function serverPicker(selected) {
  const all = h('input', {type: 'checkbox', checked: !selected || !selected.length});
  const boxes = serverChoices().map(x => ({id: x.id, el: h('input', {type: 'checkbox', checked: !selected || !selected.length || selected.includes(x.id)}), name: x.name}));
  const each = h('div', {style: 'display:flex;flex-wrap:wrap;gap:4px 14px'}, ...boxes.map(b => check(b.name, b.el)));
  const sync = () => { each.hidden = all.checked; boxes.forEach(b => { b.el.disabled = all.checked; if (all.checked) b.el.checked = true; }); };
  all.onchange = sync; sync();
  const el = h('div', {class: 'full stack', style: 'gap:6px'}, h('small', {class: 'muted'}, t('srv_pick')), check(t('srv_all'), all), each);
  // one server and no others: nothing to choose
  if (boxes.length < 2) el.hidden = true;
  // An unchanged picker must not widen a restricted account when only the main server remains.
  const initialAll = all.checked, initial = boxes.map(b => b.el.checked);
  const changed = () => !el.hidden && (all.checked !== initialAll || boxes.some((b, i) => b.el.checked !== initial[i]));
  return {el, changed, value() {
    if (el.hidden) return selected || '';
    if (all.checked) return '';
    const ids = boxes.filter(b => b.el.checked).map(b => b.id);
    if (!ids.length) throw new Error(t('srv_none'));
    return ids;
  }};
}

function shaperNote() {
  const sh = S.data.shaper;
  return sh && !sh.active ? h('div', {class: 'full muted', style: 'font-size:12px'}, t('shaper_off')) : null;
}

function editUser(u) {
  if (u && userSnapshotBlocked()) return;
  const current = drawerCurrent(++S.drawerSeq);
  if (!current()) return;
  const isNew = !u; u = u || {name: '', quota_gb: 0, expire_at: 0, reset_day: 0, note: '', max_ips: 0, expire_after_days: 0, speed_mbps: 0, throttle_mbps: 0, servers: null};
  const f = {name: h('input', {type: 'text', value: u.name, required: true, maxlength: '32'}), quota: h('input', {type: 'number', min: '0', max: '1000000', step: 'any', required: true, value: u.quota_gb || 0}),
    exp: h('input', {type: 'date', required: true, value: u.expire_at ? (u.expire_day || dateStr(u.expire_at)) : ''}), reset: h('input', {type: 'number', min: '0', max: '31', value: u.reset_day || 0}),
    note: h('input', {type: 'text', value: u.note || '', maxlength: '200'}), ips: h('input', {type: 'number', min: '0', max: '100', value: u.max_ips || 0}),
    mode: h('select', null, h('option', {value: 'never'}, t('exp_never')), h('option', {value: 'date'}, t('exp_date')), h('option', {value: 'first'}, t('exp_first'))),
    first: h('input', {type: 'number', min: '1', max: '3650', required: true, value: u.expire_after_days || 30}),
    speed: h('input', {type: 'number', min: '0', step: 'any', value: u.speed_mbps || 0}), slow: h('input', {type: 'number', min: '0', step: 'any', value: u.throttle_mbps || 0})};
  const pick = serverPicker(u.servers);
  f.mode.value = u.expire_at ? 'date' : u.expire_after_days ? 'first' : 'never';
  const expF = field(t('expire').split(/[（(]/)[0], f.exp), firstF = field(t('exp_first_days'), f.first);
  const sync = () => { expF.hidden = f.mode.value !== 'date'; firstF.hidden = f.mode.value !== 'first'; f.exp.disabled = expF.hidden; f.first.disabled = firstF.hidden; };
  f.mode.onchange = () => { sync(); if (f.mode.value === 'date' && !f.exp.value) f.exp.value = localDay(Date.now() + 30 * 864e5); };
  sync();
  const save = h('button', {class: 'btn primary', type: 'submit'}, icon('check'), t('save'));
  const form = h('form', {class: 'stack'}, field(t('name'), f.name), h('div', {class: 'form-grid'}, field(t('quota'), f.quota), field(t('reset_day'), f.reset),
      field(t('exp_mode'), f.mode), h('div', null, expF, firstF), h('div', {class: 'full'}, field(t('max_ips'), f.ips)),
      field(t('speed_mbps'), f.speed), field(t('throttle_mbps'), f.slow), shaperNote(), pick.el),
    field(t('note'), f.note), h('div', {class: 'acts', style: 'display:flex;gap:8px;justify-content:flex-end'},
      h('button', {class: 'btn ghost', type: 'button', onclick: closeDrawer}, t('cancel')), save));
  form.onsubmit = async e => {
    e.preventDefault(); if (!current() || save.disabled || !form.reportValidity()) return;
    // A drawer can outlive an approval, a first connection or an edit in another tab.
    // Send only the fields the admin changed, preserving zero as an explicit unlimited plan.
    const body = {name: f.name.value.trim(), quota_gb: Number(f.quota.value), reset_day: Number(f.reset.value),
      note: f.note.value, max_ips: Number(f.ips.value), speed_mbps: Number(f.speed.value), throttle_mbps: Number(f.slow.value)};
    if (!isNew) for (const key of Object.keys(body)) if (body[key] === u[key]) delete body[key];
    if (isNew || pick.changed()) {
      try { body.servers = pick.value(); } catch (er) { return err(er); }
    }
    // Mode and lifetime are one change. Preserve a precise expiry if the displayed day didn't change.
    const mode = f.mode.value, originalMode = u.expire_at ? 'date' : u.expire_after_days ? 'first' : 'never';
    const days = mode === 'first' ? Number(f.first.value) : 0;
    if (isNew || mode !== originalMode || (mode === 'first' && days !== u.expire_after_days) ||
        (mode === 'date' && f.exp.value !== (u.expire_day || dateStr(u.expire_at)))) {
      if (mode === 'date') body.expire_date = f.exp.value;
      else body.expire_at = 0;
      body.expire_after_days = days;
    }
    if (!Object.keys(body).length) return closeDrawer();
    await saveDrawerChange(current, save, () => isNew ? api('users', body) : api(`users/${u.id}/save`, body),
      r => toast((r && r.period_ends ? t('period_ends').replace('{d}', r.period_ends) : t('saved')) +
        (r && r.limits_passed_on ? ' ' + t('passed_on').replace('{n}', r.limits_passed_on) : '')),
      r => { if (isNew && r.id) openUser(r.id); });
  };
  $('drawer').replaceChildren(h('div', {class: 'dr-h'}, h('span', {class: 'ava', style: 'background:var(--accent)'}, icon(isNew ? 'plus' : 'edit')),
      h('div', null, h('b', null, isNew ? t('add_user') : u.name), h('small', null, isNew ? '' : '#' + u.id)),
      h('button', {class: 'btn ghost icon', onclick: closeDrawer, title: KT.cancel}, icon('x'))),
    h('div', {class: 'dr-b'}, h('div', {class: 'dr-sec'}, form)));
  openDrawer(); setTimeout(() => f.name.focus(), 250);
}


/* ---------------- members: requests, invite codes, member center ---------------- */
// Use the same confirmation and limits in the user drawer and the request list.
function requestActions(r, current, submit) {
  const approve = h('button', {class: 'btn sm primary'}, icon('check'), t('approve'));
  const reject = h('button', {class: 'btn sm'}, t('reject'));
  const decide = async ok => {
    if (!current() || approve.disabled) return;
    const action = ok ? 'approve' : 'reject';
    const title = t(action) + ' · ' + r.name + t('asked').replace('{n}', r.add_gb);
    const text = r.reason ? t('request_reason') + (L === 'zh' ? '：' : ': ') + r.reason : '';
    const value = await modal({title, text, input: true, confirm: t(action), ...(ok
      ? {type: 'number', label: t('approve_gb'), hint: t('approve_tip'), min: 0.1, max: 100000, required: false, placeholder: String(r.add_gb), value: String(r.add_gb)}
      : {label: t('answer'), maxlength: 200, danger: true})});
    if (value == null || !current() || approve.disabled) return;
    approve.disabled = reject.disabled = true;
    let body;
    if (ok) {
      const gb = value;
      body = {add_gb: numOrNull(gb.trim())};
    } else body = {answer: value};
    try { await submit(`requests/${r.id}/${action}`, body); }
    catch (e) { if (current()) err(e); }
    finally { approve.disabled = reject.disabled = false; }
  };
  approve.onclick = () => decide(true);
  reject.onclick = () => decide(false);
  return h('span', {class: 'tl-acts request-actions'}, approve, reject);
}

async function drawMembers() {
  const current = pageCurrent('members', true);
  if (!current()) return;
  const redraw = () => { if (current()) return drawMembers(); };
  const s = S.data.settings, view = $('view');
  view.replaceChildren(h('div', {class: 'skeleton', style: 'height:200px'}));
  let inv, req;
  try { [inv, req] = await Promise.all([api('invites'), api('requests')]); }
  catch (e) { if (current()) { view.replaceChildren(retryBox(e.message, redraw)); err(e); } return; }
  if (!current()) return;
  const pend = req.requests.filter(r => r.status === 'pending'), done = req.requests.filter(r => r.status !== 'pending').slice(0, 10);
  const decide = async (path, body) => {
    await api(path, body);
    if (!current()) return;
    toast(t('saved'));
    await load();
    if (!current()) return;
    updateReqBadges();
    await redraw();
  };
  const reqRows = pend.map(r => h('div', {class: 'tl-row'}, h('b', null, r.name), h('b', {class: 'num'}, '+' + r.add_gb + ' GB'),
    h('span', {class: 'muted'}, fmt.time(r.created_at) + (r.reason ? ' · ' + r.reason : '')),
    requestActions(r, current, decide)));
  const histRows = done.map(r => h('div', {class: 'tl-row'}, h('b', null, r.name), h('span', {class: 'num'}, '+' + r.add_gb + ' GB' + (r.asked_gb ? t('asked').replace('{n}', r.asked_gb) : '')),
    h('span', {class: 'muted'}, fmt.time(r.decided_at) + (r.answer ? ' · ' + r.answer : '')), h('span', {class: 'tl-acts'}, chip(r.status === 'approved' ? 'ok' : 'off', t(r.status)))));
  const f = {quota: h('input', {type: 'number', min: '0', step: 'any', value: '100'}), life: h('input', {type: 'number', min: '0', value: '30'}),
    uses: h('input', {type: 'number', min: '1', max: '1000', value: '1'}), valid: h('input', {type: 'number', min: '1', max: '90', value: '7'}),
    reset: h('input', {type: 'number', min: '0', max: '31', value: '0'}), note: h('input', {type: 'text', maxlength: '100'}),
    speed: h('input', {type: 'number', min: '0', step: 'any', value: '0'}), slow: h('input', {type: 'number', min: '0', step: 'any', value: '0'})};
  const pick = serverPicker(null);
  const mk = h('button', {class: 'btn primary'}, icon('key'), t('inv_make'));
  mk.onclick = async () => {
    if (!current()) return;
    let servers;
    try { servers = pick.value(); } catch (er) { return err(er); }
    mk.disabled = true;
    try {
      // a cleared box is not 0 (that means unlimited / forever here): the server asks for a number instead
      const r = await api('invites', {kind: 'admin', quota_gb: numOrNull(f.quota.value), expire_days: numOrNull(f.life.value), max_uses: numOrNull(f.uses.value),
        valid_days: numOrNull(f.valid.value), reset_day: numOrNull(f.reset.value), note: f.note.value,
        speed_mbps: Number(f.speed.value || 0), throttle_mbps: Number(f.slow.value || 0), servers});
      if (!current()) return;
      await copyText(r.invite.code + (r.invite.register_url ? '\n' + r.invite.register_url : ''), t('copy_code')); redraw();
    } catch (e) { if (current()) err(e); mk.disabled = false; }
  };
  const invRows = inv.invites.map(i => h('div', {class: 'tl-row'}, h('code', {class: 'code-chip'}, i.code),
    h('span', {class: 'muted'}, (i.kind === 'admin' ? t('inv_admin') : i.inviter_name) + ' · ' + (i.quota_gb ? i.quota_gb + ' GB' : t('unlimited')) +
      (i.kind === 'admin' && i.expire_days ? ' · ' + i.expire_days + ' ' + t('days') : '') + ' · ' + i.uses + '/' + i.max_uses +
      (i.used_by.length ? ' · ' + t('used_by') + ' ' + i.used_by.join(', ') : '') + (i.note ? ' · ' + i.note : '') +
      (i.speed_mbps ? ' · ⏬ ' + i.speed_mbps + ' Mbps' : '') + (i.throttle_mbps ? ' · ' + t('slowed') + ' ' + i.throttle_mbps + ' Mbps' : '') +
      (i.servers && i.servers.length ? ' · ' + i.servers.map(id => (serverChoices().find(x => x.id === id) || {name: id}).name).join('/') : '') +
      ' · ' + fmt.time(i.valid_until)),
    h('span', {class: 'tl-acts'}, i.void ? chip('bad', t('st_void')) : chip(i.status === 'unused' ? 'ok' : 'off', t('st_' + i.status)),
      i.status === 'unused' && !i.void ? h('button', {class: 'btn sm', title: t('copy_link'), onclick: () => copyText(i.register_url || i.code, t('copy_link'))}, icon('link')) : null,
      i.status === 'unused' ? h('button', {class: 'btn sm', onclick: async e => { const b = e.currentTarget; if (await confirmBox(t('q_revoke'), t('revoke_tip')(i.code), {danger: true, confirm: t('revoke')})) { if (!current()) return; b.disabled = true; try { await api(`invites/${i.id}/revoke`, {}); redraw(); } catch (er) { if (current()) err(er); b.disabled = false; } } }}, t('revoke')) : null)));
  const cb = k => quickSetting(k, s[k], k === 'member_enabled' ? showAddress : null);
  const address = h('div');
  function showAddress(enabled) {
    const url = enabled ? S.data.base_url + '/' + S.data.settings.member_path + '/' : '';
    S.data.member_url = url;
    address.hidden = !url;
    address.replaceChildren(h('div', {class: 'muted', style: 'font-size:12px;margin-bottom:6px'}, t('member_url')),
      h('div', {class: 'creds'}, url),
      h('button', {class: 'btn sm', style: 'margin-top:8px', onclick: () => copyText(url, t('member_centre'))}, icon('copy'), t('copy_btn')));
  }
  showAddress(s.member_enabled);
  const invitePanel = panel(t('invites'), null, null, tip(t('inv_tip')), h('div', {class: 'stack'},
    h('div', {class: 'form-grid'}, field(t('inv_quota'), f.quota), field(t('inv_life'), f.life), field(t('inv_uses'), f.uses), field(t('inv_valid'), f.valid),
      field(t('speed_mbps'), f.speed), field(t('throttle_mbps'), f.slow), field(t('inv_reset'), f.reset), field(t('note'), f.note), shaperNote(), pick.el),
    h('div', null, mk),
    h('div', {class: 'tl'}, ...(invRows.length ? invRows : [h('div', {class: 'empty', style: 'padding:18px'}, t('inv_none'))]))));
  view.replaceChildren(h('section', {class: 'page'},
    h('div', {class: 'grid g-2-1 cols'}, h('div', {class: 'col'},
      panel(t('requests'), null, pend.length ? chip('warn', pend.length + ' ' + t('pending')) : null,
        h('div', {class: 'tl'}, ...(reqRows.length ? reqRows : [h('div', {class: 'empty', style: 'padding:18px'}, t('req_none'))])),
        histRows.length ? h('div', {class: 'tl', style: 'margin-top:14px;opacity:.8'}, ...histRows) : null),
      invitePanel),
      panel(t('member_centre'), null, null, h('div', {class: 'stack'}, h('small', {class: 'dim'}, t('quick_tip')), cb('member_enabled'), cb('member_invites'), cb('member_requests'), cb('member_routing'),
        (() => { const ta = h('textarea', {rows: '3', maxlength: '500', style: 'width:100%;resize:vertical'}, s.member_notice || '');
          return h('div', null, field(t('member_notice'), ta), h('button', {class: 'btn sm', style: 'margin-top:8px', onclick: () => saveSettings({member_notice: ta.value})}, t('save_notice'))); })(),
        address)))));
}

/* ---------------- feedback: what members send from the app or the member center ---------------- */
// Only redraws within this visit keep drafts. A new visit or login starts empty.
async function drawFeedback(drafts = new Map()) {
  const current = pageCurrent('feedback', true);
  if (!current()) return;
  const redraw = () => { if (current()) return drawFeedback(drafts); };
  let writes = 0, changed = false;
  S.refreshFeedback = () => {
    if (!current()) return false;
    // Leave the editor and its request together until all replies have settled.
    if (writes) changed = true;
    else redraw();
    return true;
  };
  const s = S.data.settings, view = $('view');
  view.replaceChildren(h('div', {class: 'skeleton', style: 'height:200px'}));
  let fb;
  try { fb = await api('feedback'); }
  catch (e) { if (current()) { view.replaceChildren(retryBox(e.message, redraw)); err(e); } return; }
  if (!current()) return;
  const cb = k => { const e = h('input', {type: 'checkbox', checked: !!s[k]}); e.onchange = () => saveSettings({[k]: e.checked}); return check(t(k), e); };
  const fbAct = async (x, a, body) => {
    if (!current() || x.saving) return;
    x.saving = true;
    writes++;
    try {
      await api(`feedback/${x.id}/${a}`, body || {});
      if (!current()) return;
      changed = true;
      if (a === 'delete' || (a === 'answer' && drafts.get(x.id) === body.answer)) drafts.delete(x.id);
      toast(t(a === 'answer' && drafts.has(x.id) ? 'fb_kept' : 'saved'));
      await load();
      if (current()) updateReqBadges();
    } catch (e) { if (current()) err(e); }
    finally {
      x.saving = false;
      // Do not replace another row's editor while its request is still in flight.
      writes--;
      if (!writes && changed && current()) redraw();
    }
  };
  const detailLabel = x => t(drafts.has(x.id) ? 'fb_resume' : 'fb_view');
  const fbDetail = async (x, box, btn) => {
    if (!current() || btn.disabled) return;
    if (box.firstChild) { box.replaceChildren(); btn.textContent = detailLabel(x); btn.setAttribute('aria-expanded', 'false'); return; }
    btn.disabled = true;
    let d; try { d = await api('feedback/' + x.id); } catch (e) { if (current()) err(e); return; }
    finally { btn.disabled = false; }
    if (!current()) return;
    btn.textContent = t('fb_hide');
    btn.setAttribute('aria-expanded', 'true');
    const steps = (d.diagnosis && Array.isArray(d.diagnosis.steps)) ? d.diagnosis.steps : [];
    const ans = h('textarea', {rows: '2', style: 'width:100%;resize:vertical', placeholder: t('fb_answer_ph'), 'aria-label': t('fb_answer_ph')});
    ans.value = drafts.get(x.id) || '';
    const send = h('button', {class: 'btn sm primary'}, icon('check'), t('fb_answer'));
    const mark = h('button', {class: 'btn sm'}, t(x.status === 'open' ? 'fb_mark' : 'fb_reopen'));
    const del = h('button', {class: 'btn sm danger'}, icon('x'), t('fb_del'));
    const limit = feedbackLimit(ans, send, 500, value => {
      if (!current()) return;
      if (value) drafts.set(x.id, value);
      else drafts.delete(x.id);
    });
    const act = async (action, body) => {
      if (!current() || x.saving) return;
      limit.setBusy(true);
      btn.disabled = mark.disabled = del.disabled = true;
      await fbAct(x, action, body);
      if (!current() || changed) return;
      limit.setBusy(false);
      btn.disabled = mark.disabled = del.disabled = false;
    };
    send.onclick = () => { if (limit.update()) return act('answer', {answer: ans.value}); };
    mark.onclick = () => act(x.status === 'open' ? 'done' : 'reopen');
    del.onclick = async () => {
      if (await confirmBox(t('fb_del_q'), t('fb_del_tip'), {danger: true, confirm: t('fb_del')})) return act('delete');
    };
    box.replaceChildren(h('div', {class: 'stack', style: 'gap:8px;padding:8px 0 4px'},
      d.text ? h('div', {style: 'white-space:pre-wrap;overflow-wrap:anywhere'}, d.text) : null,
      h('small', {class: 'muted', style: 'overflow-wrap:anywhere'}, Object.entries(d.client || {}).map(([k, v]) => k + ': ' + v).join(' · ')),
      steps.length ? h('div', null, h('b', null, t('fb_diag')), h('div', {style: 'display:flex;flex-wrap:wrap;gap:6px;margin-top:6px'},
        ...steps.map(st => chip(st.ok ? 'ok' : 'bad', String(st.id || '?') + (st.detail ? ' · ' + String(st.detail).slice(0, 80) : ''))))) :
        (d.diagnosis && Object.keys(d.diagnosis).length ? h('pre', {class: 'mono', style: 'white-space:pre-wrap;overflow-wrap:anywhere;max-height:200px;overflow:auto;font-size:12px'}, JSON.stringify(d.diagnosis, null, 1)) : null),
      d.log ? h('details', null, h('summary', null, t('fb_log') + ' (' + Math.max(1, Math.ceil(d.log.length / 1024)) + ' KB)'),
        h('pre', {class: 'mono', style: 'white-space:pre-wrap;overflow-wrap:anywhere;max-height:320px;overflow:auto;font-size:12px'}, d.log),
        h('button', {class: 'btn sm', onclick: () => copyText(d.log, t('fb_log'))}, icon('copy'), t('fb_copy'))) : null,
      d.answer ? h('div', {class: 'muted', style: 'white-space:pre-wrap;overflow-wrap:anywhere'}, t('fb_replied') + d.answer) : null,
      h('div', null, ans, limit.count), h('div', {class: 'act-grid'}, send, mark, del)));
  };
  // open ones first (newest first within each), so what still needs an answer is on top
  const items = fb.items.slice().sort((a, b) => (a.status === 'open' ? 0 : 1) - (b.status === 'open' ? 0 : 1) || b.created_at - a.created_at);
  const fbRows = items.map(x => {
    const box = h('div'), btn = h('button', {class: 'btn sm', 'aria-expanded': 'false'}, detailLabel(x));
    btn.onclick = () => fbDetail(x, box, btn);
    const c = x.client || {};
    return h('div', null, h('div', {class: 'tl-row'}, h('b', null, x.name),
      h('span', {class: 'muted', style: 'overflow-wrap:anywhere'}, fmt.time(x.created_at) + ' · ' + [PLATFORM_NAMES[c.platform] || c.platform, c.version].filter(Boolean).join(' ') + (x.text ? ' · ' + x.text : '')),
      h('span', {class: 'tl-acts'}, chip(x.status === 'open' ? 'warn' : 'ok', t(x.status === 'open' ? 'fb_open' : 'fb_done')), btn)), box);
  });
  const fbOpen = fb.items.filter(x => x.status === 'open').length;
  const fbPanel = panel(t('fb'), null, fbOpen ? chip('warn', fbOpen + ' ' + t('fb_open')) : null, tip(t('fb_tip')), h('div', {class: 'stack'},
    cb('client_feedback'),
    h('div', {class: 'tl'}, ...(fbRows.length ? fbRows : [h('div', {class: 'empty', style: 'padding:18px'}, t('fb_none'))]))));
  view.replaceChildren(h('section', {class: 'page'}, fbPanel));
}

/* ---------------- servers: join code, joined servers, monthly traffic ---------------- */
// a joined server older than the newest release this server knows of
const vnum = v => String(v || '').split('.').map(n => parseInt(n, 10) || 0);
const vnewer = (a, b) => { const x = vnum(a), y = vnum(b); for (let i = 0; i < Math.max(x.length, y.length); i++) { if ((x[i] || 0) !== (y[i] || 0)) return (x[i] || 0) > (y[i] || 0); } return false; };
const srvOld = x => { const latest = (S.data.upgrade || {}).latest; return !!(latest && x.version && vnewer(latest, x.version)); };
function srvUpgrade(x, act) {
  if (x.upgrade_to || (x.upgrade && x.upgrade.running)) return chip('info', t('srv_upg_run'));
  if (!srvOld(x) || !(x.upgrade && x.upgrade.can)) return null;
  const latest = S.data.upgrade.latest;
  return h('button', {class: 'btn sm', onclick: async e => { const b = e.currentTarget;
    if (await confirmBox(t('q_srv_upgrade')(x.name), t('srv_upg_tip'), {confirm: t('srv_upg')(latest)})) act(b, x.id, 'upgrade'); }}, icon('arrowUp'), t('srv_upg')(latest));
}
async function drawServers() {
  const current = pageCurrent('servers', true);
  if (!current()) return;
  const redraw = () => { if (current()) return drawServers(); };
  const s = S.data.settings, view = $('view');
  view.replaceChildren(h('div', {class: 'skeleton', style: 'height:200px'}));
  let sv;
  try { sv = await api('servers'); }
  catch (e) { if (current()) { view.replaceChildren(retryBox(e.message, redraw)); err(e); } return; }
  if (!current()) return;
  // a panel too old to have it, or a joined server (its own status is set on the main server): no status panel
  const ns = sv.node_master ? null : await api('node-status').catch(() => null);
  if (!current()) return;
  const code = h('input', {type: 'text', placeholder: 'v2v1.…', autocomplete: 'off'}), name = h('input', {type: 'text', maxlength: '24'});
  const add = h('button', {class: 'btn primary'}, icon('plus'), t('add_server'));
  add.onclick = async () => { if (!current()) return; add.disabled = true; try { await api('servers', {code: code.value.trim(), name: name.value.trim()}); if (!current()) return; toast(t('saved')); await load(); if (!current()) return; redraw(); } catch (e) { if (current()) err(e); add.disabled = false; } };
  const act = async (btn, id, a, body) => { if (!current()) return; if (btn) btn.disabled = true; try { const r = await api(`servers/${id}/${a}`, body || {}); if (!current()) return; if (r && r.released === false) toast(t('remove_unreached')); await load(); if (!current()) return; redraw(); } catch (e) { if (current()) err(e); if (btn) btn.disabled = false; } };
  const rows = sv.servers.map(x => h('div', {class: 'tl-row srv-row'},
    h('b', null, x.name), h('span', {class: 'muted'}, x.host + ' · ' + protoNames(x.protocols).join(' / ') + ' · ' + x.users + ' ' + tn('users_n', x.users) +
      (x.health && x.health.mem_total ? ' · ' + t('mem') + ' ' + Math.round(x.health.mem_used * 100 / x.health.mem_total) + '%' : '') +
      (x.last_ok ? ' · ' + t('last_sync') + ' ' + fmt.ago(x.last_ok) : '') + (x.version ? ' · v' + x.version : '')),
    h('span', {class: 'tl-acts'}, x.error ? chip('bad', t('sync_failed')) : x.enabled ? chip('ok', t('running')) : chip('off', t('off')),
      srvUpgrade(x, act),
      h('button', {class: 'btn sm', title: t('rate_set'), onclick: async e => { const b = e.currentTarget;
        const v = await modal({title: t('rate_set') + ' · ' + x.name, text: t('rate_tip'), input: true, type: 'number', min: 0, max: 100, value: String(x.rate), confirm: t('save')});
        if (v != null) act(b, x.id, 'save', {rate: Number(v)}); }}, t('rate') + ' ×' + x.rate),
      h('button', {class: 'btn sm', title: t('sync_now'), 'aria-label': t('sync_now'), onclick: e => act(e.currentTarget, x.id, 'sync')}, icon('refresh')),
      h('button', {class: 'btn sm', title: t(x.enabled ? 'srv_pause' : 'srv_resume'), 'aria-label': t(x.enabled ? 'srv_pause' : 'srv_resume'), onclick: e => act(e.currentTarget, x.id, 'save', {enabled: !x.enabled})}, icon(x.enabled ? 'pause' : 'play')),
      h('button', {class: 'btn sm danger', title: t('remove'), 'aria-label': t('remove'), onclick: async e => { const b = e.currentTarget; if (await confirmBox(t('q_remove')(x.name), t('remove_tip'), {danger: true, confirm: t('remove')})) act(b, x.id, 'remove'); }}, icon('x'))),
    x.error ? srvErr(x.error) : null,
    x.upgrade && x.upgrade.error && !x.upgrade_to ? xdetail(t('srv_upg_failed'), x.upgrade.error, 'srv-err warn') : null,
    srvOld(x) && !(x.upgrade && x.upgrade.can) ? h('div', {class: 'muted', style: 'font-size:12px'}, t('srv_upg_old')(x.version)) : null));
  rows.push(...(sv.leaving || []).map(x => h('div', {class: 'tl-row srv-row'},
    h('b', null, x.name), h('span', {class: 'muted'}, x.host + ' · ' + t('leaving_wait').replace('{d}', x.days_left)),
    h('span', {class: 'tl-acts'}, chip('warn', t('leaving')),
      h('button', {class: 'btn sm danger', onclick: async e => { const b = e.currentTarget; if (await confirmBox(t('q_forget')(x.name), t('leaving_forget_tip'), {danger: true, confirm: t('leaving_forget')})) act(b, x.id, 'forget'); }}, t('leaving_forget'))),
    x.error ? srvErr(x.error, 'warn') : null)));
  const stRow = x => {
    const st = h('select', null, ...[['ok', t('st_ok')], ['maintenance', t('st_maint')], ['congested', t('st_cong')]].map(([v, l]) => h('option', {value: v}, l)));
    const note = h('input', {type: 'text', maxlength: '100', value: x.note || ''}), until = h('input', {type: 'datetime-local', value: x.until_local || ''});
    st.value = x.state;
    const sync = () => { note.disabled = until.disabled = st.value === 'ok'; }; st.onchange = sync; sync();
    const b = h('button', {class: 'btn sm'}, icon('check'), t('save'));
    b.onclick = async () => { if (!current()) return; b.disabled = true;
      // an end time left as shown goes back as the stored timestamp: re-reading the minute-only text would drop its
      // seconds and, in an hour that happens twice (daylight saving), could pick the other one (#340)
      const kept = st.value !== 'ok' && x.until && until.value === (x.until_local || '');
      try { await api('node-status', {id: x.id, state: st.value, note: note.value, until_local: kept || st.value === 'ok' ? '' : until.value, until: kept ? x.until : 0}); if (!current()) return; toast(t('saved')); redraw(); }
      catch (e) { if (current()) err(e); b.disabled = false; } };
    return h('div', {class: 'stack', style: 'gap:6px'}, h('b', null, x.name + (x.id === 'main' ? t('st_this') : '')),
      h('div', {class: 'form-grid g3'}, field(t('st_state'), st), field(t('st_note'), note), field(t('st_until'), until)), h('div', null, b));
  };
  const statusRows = ns && h('div', {hidden: !ns.on}, h('div', {class: 'stack'}, ...ns.servers.map(stRow)));
  const statusPanel = ns ? panel(t('node_status'), null, null, tip(t('node_status_tip')), h('div', {class: 'stack'},
    quickSetting('client_node_status', ns.on, on => { statusRows.hidden = !on; }), statusRows)) : null;
  const sm = S.data.server_month || {}, used = (sm.rx || 0) + (sm.tx || 0), cap = s.server_cap_gb * GB;
  const capIn = h('input', {type: 'number', min: '0', value: s.server_cap_gb || 0}), dayIn = h('input', {type: 'number', min: '1', max: '31', value: s.server_reset_day || 1});
  const ring = h('div', {class: 'ring-box'}, h('div', {class: 'chart'}), h('div', {class: 'lbl'}, h('b', null, cap ? fmt.pct(used / cap) : '∞'), h('small', null, sm.period ? t('cap_since')(dayLabel(sm.period)) : '')));
  const resetKeyBtn = h('button', {class: 'btn'}, icon('key'), t('reset_key'));
  resetKeyBtn.onclick = async () => {
    if (!await confirmBox(t('q_reset_key'), t('reset_key_tip'), {danger: true, confirm: t('reset_key')})) return;
    if (!current()) return;
    resetKeyBtn.disabled = true;
    try { await api('node-key', {}); if (!current()) return; await load(); if (!current()) return; redraw(); } catch (e) { if (current()) err(e); resetKeyBtn.disabled = false; }
  };
  // one command on the new server installs it and adds it here (joining.py)
  const inviteBox = () => {
    if (sv.node_master) return null;
    const nm = h('input', {type: 'text', maxlength: '24'}), out = h('div', {class: 'stack'});
    const make = h('button', {class: 'btn primary'}, icon('plus'), t('srv_invite_make'));
    make.onclick = async () => {
      if (!current()) return;
      make.disabled = true;
      try {
        const r = await api('server-invite', {name: nm.value.trim()});
        if (!current()) return;
        out.replaceChildren(h('code', {style: 'display:block;padding:12px;overflow-wrap:anywhere;user-select:all'}, r.command),
          h('div', null, h('button', {class: 'btn sm', onclick: () => copyText(r.command, t('srv_invite'))}, icon('copy'), t('copy_btn'))));
      } catch (e) { if (current()) err(e); }
      make.disabled = false;
    };
    return h('div', {class: 'stack'}, h('b', null, t('srv_invite')),
      h('p', {class: 'muted', style: 'margin:0;font-size:12.5px;line-height:1.8'}, t('srv_invite_tip')),
      h('div', {class: 'form-grid'}, field(t('srv_invite_name'), nm), h('div', {style: 'display:flex;align-items:flex-end'}, make)), out);
  };
  const joinPanel = (() => {
    const codeBox = h('div', {class: 'creds masked', style: 'max-height:90px;overflow:auto'}, sv.join_code);
    const toggleBtn = h('button', {class: 'btn sm ghost', 'aria-pressed': 'false'}, t('reveal'));
    toggleBtn.onclick = () => {
      const masked = codeBox.classList.toggle('masked');
      toggleBtn.textContent = t(masked ? 'reveal' : 'hide_secret');
      toggleBtn.setAttribute('aria-pressed', String(!masked));
    };
    return panel(t('join_code'), null, toggleBtn, tip(t('join_tip')), h('div', {class: 'stack'}, codeBox,
      h('div', {class: 'act-grid'}, h('button', {class: 'btn primary', onclick: () => copyText(sv.join_code, t('join_code'))}, icon('copy'), t('copy_btn')), resetKeyBtn)));
  })();
  const renewIn = h('input', {type: 'date', value: s.vps_renew_at || ''}), noteIn = h('input', {type: 'text', maxlength: '40', value: s.vps_renew_note || ''});
  const left = S.data.renew_days;
  const renewPanel = panel(t('renew'), left != null ? t('renew_left')(left) : null, null, tip(t('renew_tip')), h('div', {class: 'stack'},
    h('div', {class: 'form-grid'}, field(t('renew_at'), renewIn), field(t('renew_note'), noteIn)),
    h('div', {style: 'display:flex;gap:8px;flex-wrap:wrap'},
      h('button', {class: 'btn', onclick: () => saveSettings({vps_renew_at: renewIn.value, vps_renew_note: noteIn.value}, redraw)}, icon('check'), t('save')),
      s.vps_renew_at ? h('button', {class: 'btn', onclick: () => saveSettings({vps_renew_at: '', vps_renew_note: ''}, redraw)}, t('renew_clear')) : null)));
  const upA = (S.data.upgrade || {}).all || {}, upRun = upA.run && !upA.run.ended;
  view.replaceChildren(h('section', {class: 'page'},
    sv.node_master ? h('div', {class: 'alert'}, icon('server'), t('managed_by') + sv.node_master) : null,
    !sv.node_master && (upA.nodes_can || upRun) ? h('div', {class: 'alert'}, icon('arrowUp'),
      upRun ? t('upg_all_run') : t('upg_nodes_behind')(upA.nodes_can),
      h('button', {class: 'btn sm', onclick: () => go('system')}, upRun ? t('upg') : t('upg_all_go')(S.data.upgrade.latest))) : null,
    panel(t('servers'), null, rows.length ? chip('info plain', rows.length) : null, rows.length ? null : tip(t('servers_tip')),
      h('div', {class: 'tl'}, ...(rows.length ? rows : [h('div', {class: 'empty', style: 'padding:18px'}, t('no_servers'))]))),
    h('div', {class: 'grid g-2 cols'}, h('div', {class: 'col'},
      // the one-line command is the easy way; the join code is for a server that already runs vps2vpn
      panel(t('srv_add'), null, null, h('div', {class: 'stack'}, inviteBox(), (() => {
        const byCode = h('div', {class: 'stack'}, tip(t('code_tip')),
          h('div', {class: 'form-grid'}, field(t('paste_code'), code), field(t('server_name'), name)), h('div', null, add));
        return sv.node_master ? byCode : h('details', {class: 'more by-code'}, h('summary', null, t('srv_code_alt')), byCode);
      })())),
      joinPanel), h('div', {class: 'col'},
      panel(t('server_month'), null, null, tip(t('cap_tip')), h('div', {class: 'usage-hero'}, ring, h('div', {class: 'stack'},
        h('div', {class: 'mini-stats'}, h('div', null, h('small', null, '↓ ' + t('down')), h('b', null, fmt.bytes(sm.tx || 0))), h('div', null, h('small', null, '↑ ' + t('up_')), h('b', null, fmt.bytes(sm.rx || 0)))),
        h('div', {class: 'form-grid'}, field(t('cap'), capIn), field(t('cap_day'), dayIn)),
        h('div', null, h('button', {class: 'btn', onclick: () => saveSettings({server_cap_gb: numOrNull(capIn.value), server_reset_day: numOrNull(dayIn.value)}, redraw)}, icon('check'), t('save')))))),
      panel(t('rate_this'), null, null, tip(t('rate_tip')), (() => { const r = h('input', {type: 'number', min: '0', max: '100', step: '0.1', value: s.traffic_rate ?? 1, 'aria-label': t('rate_this')});
        return h('div', {class: 'inline-form'}, r, h('button', {class: 'btn', onclick: () => saveSettings({traffic_rate: numOrNull(r.value)}, redraw)}, icon('check'), t('save'))); })()),
      renewPanel)), statusPanel));
  new Ring(ring.firstChild).set(cap ? used / cap : 0, cap && used / cap > .9 ? 'danger' : 'down');
}

/* ---------------- monitor: site reachability + abuse watch ---------------- */
function spark(cv, vals) {
  Ticker.add({el: cv, tick() {
    const {ctx, w, h: hh} = setupCanvas(cv), P = Palette.v; ctx.clearRect(0, 0, w, hh);
    const ok = vals.filter(v => v != null), max = Math.max(200, ...ok) * 1.15, n = Math.max(1, vals.length - 1);
    vals.forEach((v, i) => { if (v == null) { ctx.fillStyle = alpha(P.danger || '#e5432a', .7); ctx.fillRect(i / n * w - 1, 0, 2, hh); } });
    const pts = vals.map((v, i) => v == null ? null : [i / n * w, hh - 2 - v / max * (hh - 4)]).filter(Boolean);
    if (pts.length > 1) {
      const m = monotoneSlopes(pts), g = ctx.createLinearGradient(0, 0, 0, hh);
      g.addColorStop(0, alpha(P.down, .24)); g.addColorStop(1, alpha(P.down, 0));
      ctx.beginPath(); traceMonotone(ctx, pts, true, m); ctx.lineTo(pts[pts.length - 1][0], hh); ctx.lineTo(pts[0][0], hh); ctx.closePath(); ctx.fillStyle = g; ctx.fill();
      ctx.strokeStyle = P.down; ctx.lineWidth = 1.65; ctx.lineCap = 'round'; ctx.beginPath(); traceMonotone(ctx, pts, true, m); ctx.stroke();
    }
    return false;
  }});
  Ticker.start();
}
function probeErr(r) {
  if (r.status) return 'HTTP ' + r.status;
  const e = r.error || '';
  return t(/Timeout|timed out/i.test(e) ? 'e_timeout' : /Refused|Reset|Aborted/i.test(e) ? 'e_reset' : /gaierror|getaddrinfo|Name or service/i.test(e) ? 'e_dns'
    : /SSL|certificate/i.test(e) ? 'e_tls' : 'e_other');
}
async function drawMonitor() {
  const current = pageCurrent('monitor', true);
  if (!current()) return;
  const redraw = () => { if (current()) return drawMonitor(); };
  const s = S.data.settings, view = $('view');
  view.replaceChildren(h('div', {class: 'skeleton', style: 'height:200px'}));
  let mo, ab;
  try { [mo, ab] = await Promise.all([api('monitor'), api('abuse')]); }
  catch (e) { if (current()) { view.replaceChildren(retryBox(e.message, redraw)); err(e); } return; }
  if (!current()) return;
  const run = h('button', {class: 'btn primary'}, icon('refresh'), t('run_now'));
  run.onclick = async () => {
    if (!current()) return;
    run.disabled = true;
    try { await api('monitor', {}); if (!current()) return; toast('…'); setTimeout(() => { if (current()) redraw(); }, 9000); }
    catch (e) { if (current()) err(e); run.disabled = false; }
  };
  const lt = mo.latest;
  const sites = (mo.sites || []).map(x => {
    const cvs = [], fam = ['v4', 'v6'].filter(k => x[k]);
    const box = h('div', {class: 'site'}, h('div', {class: 'site-h'}, h('b', null, x.label),
        x.v4 && x.v4.now ? (x.v4.now.ok ? chip('ok', Math.round(x.v4.now.total) + ' ms') : chip('bad', probeErr(x.v4.now))) : chip('off', '—')),
      ...fam.map(k => { const cv = h('canvas', {class: 'spark'}); cvs.push([cv, x[k].spark]);
        return h('div', null, h('small', null, (k === 'v4' ? 'IPv4' : 'IPv6') + ' · ' + t('uptime24') + ' ' + fmt.pct(x[k].uptime) + ' · ' + t('median') + ' ' + (x[k].median_ms == null ? '—' : Math.round(x[k].median_ms) + ' ms')), cv); }));
    box._cvs = cvs; return box;
  });
  const flag = f => chip(f === 'shared' ? 'warn' : 'bad', t('f_' + f));
  const accs = ab.accounts.filter(a => a.streams || a.ips || a.flags.length);
  const acb = k => quickSetting(k, s[k]);
  const scan = h('button', {class: 'btn'}, icon('shield'), t('scan_now'));
  scan.onclick = async () => { if (!current()) return; scan.disabled = true; try { await api('abuse', {}); redraw(); } catch (e) { if (current()) err(e); scan.disabled = false; } };
  const sep = L === 'zh' ? '：' : ': ';
  view.replaceChildren(h('section', {class: 'page'},
    panel(t('monitor'), null, run, tip(t('monitor_tip')), !lt ? h('div', {class: 'empty'}, t('no_data')) : h('div', {class: 'stack'},
      h('div', {class: 'port-list'}, chip('info plain', fmt.time(lt.at)), lt.region ? chip('info plain', t('region') + ' ' + lt.region) : null,
        lt.chatgpt_region_ok === true ? chip('ok', t('chatgpt_ok')) : lt.chatgpt_region_ok === false ? chip('bad', t('chatgpt_bad')) : null,
        lt.speed && lt.speed.ok ? chip('ok', t('speed') + ' ' + lt.speed.mbps + ' Mbps') : null, chip(lt.v6 ? 'ok' : 'off', 'IPv6 ' + (lt.v6 ? t('yes') : t('no')))),
      h('div', {class: 'site-grid'}, ...sites), acb('monitor_enabled'))),
    panel(t('abuse'), null, scan, tip(t('abuse_tip')), h('div', {class: 'stack'}, acb('abuse_guard'),
      h('div', {class: 'muted', style: 'font-size:12px'}, t('coverage') + sep + (ab.coverage.join(', ') || '—') + (ab.at ? ' · ' + fmt.time(ab.at) : '')),
      accs.length ? h('div', {class: 'tl'}, accs.map(a => h('div', {class: 'tl-row'}, h('b', null, a.name),
        h('span', {class: 'muted num'}, `${t('streams')} ${a.streams} · ${t('targets')} ${a.targets} · ${t('ports_n')} ${a.ports} · ${t('addrs')} ${a.ips}`),
        h('span', {class: 'tl-acts'}, ...(a.flags.length ? a.flags.map(flag) : [chip('ok', t('ok_quiet'))]))))) : h('div', {class: 'muted', style: 'font-size:12.5px'}, t(ab.coverage.length ? 'abuse_none' : ab.at ? 'abuse_unavail' : 'abuse_never')),
      h('h4', {style: 'margin:8px 0 0'}, t('events')),
      ab.events.length ? h('div', {class: 'tl'}, ab.events.map(e => h('div', {class: 'tl-row'}, h('span', {class: 'num muted'}, fmt.time(e.at)), h('span', null, e.text)))) : h('div', {class: 'muted', style: 'font-size:12.5px'}, t('no_events'))))));
  for (const b of sites) for (const [cv, vals] of b._cvs) spark(cv, vals);
}

/* ---------------- settings ---------------- */
function drawSettings() {
  const current = pageCurrent('settings', true);
  if (!current()) return;
  const redraw = () => { if (current()) return drawSettings(); };
  const renderedLang = L;
  const s = S.data.settings, inputs = [];
  const bind = (k, el) => { el.dataset.k = k; inputs.push(el); return el; };
  const cb = k => bind(k, h('input', {type: 'checkbox', checked: !!s[k]}));
  const inp = (k, type) => bind(k, h('input', {type: type || 'text', value: s[k] == null ? '' : s[k]}));
  const sel = (k, opts) => { const e = bind(k, h('select', null, opts.map(([v, n]) => h('option', {value: v}, n)))); e.value = s[k]; return e; };
  const timeZones = [['', t('tz_server')], ['UTC+8', 'UTC+8 · 北京 / 新加坡 / 台北'], ['UTC+9', 'UTC+9 · 东京 / 首尔'],
    ['UTC+7', 'UTC+7 · 曼谷'], ['UTC', 'UTC'], ['UTC-5', 'UTC-5'], ['UTC-8', 'UTC-8']];
  if (s.time_zone && !timeZones.some(([value]) => value === s.time_zone)) timeZones.push([s.time_zone, s.time_zone]);
  const pickRes = h('div', {class: 'muted', style: 'font-size:12px'});
  const target = inp('reality_target');
  const pick = h('button', {class: 'btn sm', type: 'button'}, icon('bolt'), t('test_targets'));
  pick.onclick = async () => {
    if (!current() || pick.disabled) return;
    const before = target.value;
    pick.disabled = true; pickRes.textContent = '…';
    try {
      const r = await api('check-targets');
      if (!current()) return;
      if (target.value === before) {
        target.value = r.best;
        target.oninput();
      }
      else toast(t('target_kept'));
      pickRes.textContent = r.results.map(x => `${x.host}: ${x.ok ? x.ms + ' ms ✓' : '✗'}`).join(' · ');
    }
    catch (e) { if (current()) err(e); pickRes.textContent = ''; }
    pick.disabled = false;
  };
  const proto = (k, title, desc, ...grid) => h('div', {class: 'proto'}, check(title, cb(k)), h('em', null, desc), h('div', {class: 'form-grid'}, ...grid));
  const rotatePort = async (line, name) => {
    if (!current() || saveBtn.disabled) return;
    const key = line + '_port', i = inputs.findIndex(el => el.dataset.k === key);
    const input = inputs[i], before = input.value;
    saveBtn.disabled = true;
    try {
      await changePort(line, name, null, port => {
        // Only this port was saved. Keep other drafts and edits made during the request.
        S.data.settings[key] = port;
        savedValues[i] = String(port);
        if (input.value === before) input.value = String(port);
        input.oninput?.();
      });
    } finally { saveBtn.disabled = false; }
  };
  const portBtn = (line, name) => s[line + '_enabled'] ?
    h('div', {class: 'full port-btn'}, h('button', {class: 'btn sm', type: 'button', title: t('change_port_tip'), onclick: () => rotatePort(line, name)}, icon('refresh'), t('change_port'))) : null;
  const certBtn = h('button', {class: 'btn sm', type: 'button'}, icon('lock'), t('cert_now'));
  certBtn.onclick = async () => { if (!current()) return; certBtn.disabled = true; try { await api('cert', {}); if (current()) toast('…'); } catch (e) { if (current()) err(e); } finally { certBtn.disabled = false; } };
  const saveBtn = h('button', {class: 'btn primary'}, icon('check'), t('save'));
  const formValue = el => el.type === 'checkbox' ? el.checked : el.value;
  let savedValues;
  const dirty = () => inputs.some((el, i) => formValue(el) !== savedValues[i]);
  saveBtn.onclick = async () => {
    if (!current() || saveBtn.disabled) return;
    settingsNotice('');
    const submitted = inputs.map(formValue), body = {};
    inputs.forEach((el, i) => { body[el.dataset.k] = el.type === 'number' ? numOrNull(submitted[i]) : submitted[i]; });
    if (!body.reality_enabled && !body.hy2_enabled && !body.tuic_enabled) return settingsNotice(t('proto_one'), 'failed');
    saveBtn.disabled = true;
    try {
      const result = await api('settings', body);
      if (!current()) return;
      if (result?.ok !== true) throw Error(KT.failed);
      // A confirmed write changes the baseline even if reloading the state fails.
      savedValues = submitted;
      await load();
      if (!current()) return;
      if (dirty()) return settingsNotice(t('kept_edits'), 'pending');
      if ($('view').querySelector('.quick-settings input:disabled')) return settingsNotice(t('saved'));
      if (L !== renderedLang) await renderShell(); else redraw();
      settingsNotice(t('saved'));
    } catch (e) { if (current() && e.message !== 'login') settingsNotice(errText(e.message), 'failed'); }
    finally { saveBtn.disabled = false; }
  };
  const jump = h('nav', {class: 'chips jump', 'aria-label': t('jump')});
  $('view').replaceChildren(h('section', {class: 'page'}, jump,
    panel(t('s_proto'), null, null, h('div', null,
      proto('reality_enabled', t('reality'), t('reality_d'), field(t('reality_target'), target), field(t('reality_port'), inp('reality_port', 'number')),
        h('div', {class: 'full btn-row'}, pick, portBtn('reality', 'VLESS + REALITY')), h('div', {class: 'full'}, pickRes)),
      proto('hy2_enabled', t('hy2'), t('hy2_d'), field(t('hy2_port'), inp('hy2_port', 'number')), field(t('hy2_hop_range'), inp('hy2_hop_range')),
        h('div', {class: 'full'}, check(t('hy2_hop'), cb('hy2_hop'))), h('div', {class: 'full'}, field(t('hy2_obfs'), inp('hy2_obfs'))), portBtn('hy2', 'Hysteria 2')),
      proto('tuic_enabled', t('tuic'), t('tuic_d'), field(t('tuic_port'), inp('tuic_port', 'number')), portBtn('tuic', 'TUIC v5')))),
    h('div', {class: 'grid g-2 cols'},
      panel(t('s_basic'), null, null, h('div', {class: 'stack'},
        field(t('lang'), sel('language', [['zh', '中文'], ['en', 'English']])),
        field(t('time_zone'), sel('time_zone', timeZones)), field(t('node_name'), inp('node_name')), field(t('seal_char'), inp('brand_seal'), t('seal_char_hint')), logoField(), field(t('server_addr'), inp('public_host')),
        field(t('support_url'), inp('support_url', 'url')), field(t('sub_update_hours'), inp('sub_update_hours', 'number')),
        check(t('tune'), cb('tune_network')), s.public_ipv6 ? check(t('ipv6_nodes') + ' · ' + s.public_ipv6, cb('ipv6_nodes')) : null,
        check(t('ip_limit_pause'), cb('ip_limit_pause')))),
      h('div', {class: 'col'}, panel(t('s_route'), null, null, h('div', {class: 'stack'}, check(t('tcp_first'), cb('tcp_first')), check(t('sub_flags'), cb('sub_flags')), check(t('sub_compact'), cb('sub_compact')), check(t('auto_all_rates'), cb('auto_all_rates')), check(t('block_ads'), cb('block_ads')), check(t('ai_group'), cb('ai_group')), check(t('block_quic'), cb('block_quic')), check(t('block_bt'), cb('block_bt')))),
      panel(t('s_cert'), null, S.data.cert.trusted ? chip('ok', t('cert_ok')) : chip('warn', t('cert_self_s')), h('div', {class: 'stack'},
        h('div', {class: 'form-grid'}, field(t('cert_mode'), sel('cert_mode', [['auto', t('cert_auto')], ['self', t('cert_self')]])), field(t('domain'), inp('domain')),
          field(t('email'), inp('acme_email', 'email'))),
        S.data.cert.trusted ? null : h('div', {class: 'muted', style: 'font-size:12.5px'}, t('cert_self_tip')),
        certStatus(S.data.cert.status), h('div', null, certBtn))))),
    panel(t('routing_custom'), null, null, tip(t('routing_tip')), h('div', {class: 'grid g-3'},
      ...[['custom_direct', 'c_direct', 'ok'], ['custom_proxy', 'c_proxy', 'info'], ['custom_block', 'c_block', 'bad']].map(([k, lk, c]) => {
        const ta = bind(k, h('textarea', {rows: '6', spellcheck: 'false', class: 'mono', placeholder: k === 'custom_direct' ? 'example.cn\nmy-nas.com' : k === 'custom_proxy' ? 'example.com' : 'ads.example.com'}));
        ta.value = (s[k] || []).join('\n');
        return h('label', {class: 'field'}, h('span', null, chip(c, t(lk)), h('small', {class: 'muted', style: 'margin-left:6px'}, (s[k] || []).length || '')), ta);
      }))),
    clientPanel(s, inp),
    h('div', {class: 'save-bar'}, h('span', {id: 'settingsNotice', class: 'setting-note', role: 'status'}), saveBtn)));
  // the page is long: one button per section, always in reach
  jump.append(...[...$('view').querySelectorAll('.panel')].map(p => h('button', {class: 'filter-chip', type: 'button',
    onclick: () => p.scrollIntoView({behavior: isReducedMotion() ? 'auto' : 'smooth', block: 'start'})}, p.querySelector('h3').textContent.split(/[（(]/)[0].trim())));
  savedValues = inputs.map(formValue);
  for (const el of inputs) el.oninput = () => settingsNotice(dirty() ? t('unsaved') : '', 'pending');
  S.settingsEdited = () => saveBtn.disabled || pick.disabled || document.querySelector('.quick-settings input:disabled') || dirty();
}
function clientPanel(s, inp) {
  const c = S.data.client || {}, f = c.found;
  const found = f ? t('client_found')(f.version, Object.keys(f.files).join(' / ')) : t('client_none')(c.dir || '/var/lib/vps2vpn/client');
  return panel(t('client_upd'), null, f || s.client_version ? chip('ok', 'v' + (s.client_version || f.version)) : chip('off', t('off')),
    tip(t('client_tip')), h('div', {class: 'stack'},
      // a folder path or long installer names must wrap, or they widen the whole page on a phone
      h('div', {class: 'muted', style: 'font-size:12.5px;overflow-wrap:anywhere'}, found),
      f && f.unsigned && f.unsigned.length ? h('div', {class: 'alert warn', style: 'overflow-wrap:anywhere'}, icon('alert'), t('client_unsigned')(f.unsigned.join(', '))) : null,
      h('div', {class: 'stack quick-settings'}, h('small', {class: 'dim'}, t('quick_tip')),
        quickSetting('client_auto_update', s.client_auto_update !== false),
        quickSetting('client_traffic_rank', s.client_traffic_rank),
        quickSetting('client_node_status', s.client_node_status),
        quickSetting('client_feedback', s.client_feedback),
        quickSetting('client_devices', s.client_devices)),
      h('small', {class: 'dim'}, t('manual_tip')),
      h('div', {class: 'form-grid'}, field(t('client_ver'), inp('client_version')), field(t('client_url'), inp('client_url'))),
      field(t('client_notes'), inp('client_notes'))));
}

/* ---------------- health check + maintenance ---------------- */
const DOCTOR_SKIP_KEYS = new Set(['skip_xray', 'skip_hy2', 'self_chosen', 'limits_unsupported']);
const isDoctorUnknown = x => x.state ? x.state === 'unknown' : (x.ok !== true && x.ok !== false && !DOCTOR_SKIP_KEYS.has(x.key || ''));
const HEAVY_FIX = ['camouflage', 'reinstall'];
async function runDoctor(btn, box) {
  btn.disabled = true; box.replaceChildren(h('div', {class: 'skeleton', style: 'height:120px'}));
  try {
    const r = (await api('doctor', {})).results || [], bad = r.filter(x => x.ok === false).length, unk = r.filter(isDoctorUnknown).length;
    const sep = L === 'zh' ? '：' : ': ';
    const chips = !r.length ? [chip('warn', t('doctor_none'))]
      : (!bad && !unk) ? [chip('ok', t('doctor_ok'))]
      : [bad ? chip('bad', bad + ' ' + tn('doctor_bad', bad)) : null,
         unk ? chip('warn', unk + ' ' + tn('doctor_unknown', unk)) : null].filter(Boolean);
    const fixable = [...new Set(r.map(x => x.repair).filter(Boolean))];
    const fixBtn = (acts, label, primary) => {
      const b = h('button', {class: 'btn sm' + (primary ? ' primary' : '')}, icon('bolt'), label);
      b.onclick = () => runFix(acts, btn, box, b);
      return b;
    };
    box.replaceChildren(h('div', {class: 'chips', style: 'margin-bottom:6px;align-items:center'}, ...chips,
        fixable.length ? fixBtn(fixable, t('fix_all') + (fixable.length > 1 ? ' (' + fixable.length + ')' : ''), true) : null),
      // name, detail and fix come in the panel's language; `orig` is the server's English detail (hover / click)
      ...r.map(x => h('div', {class: 'doc-row' + (x.repair ? ' has-fix' : '')}, h('span', {class: 'dot ' + (x.ok === true ? 'ok' : x.ok === false ? 'bad' : isDoctorUnknown(x) ? 'warn' : '')}),
        h('div', null, h('b', null, x.name || x.id), x.detail ? xdetail(x.detail, x.orig, 'doc-detail') : null,
          x.fix ? h('div', {class: 'fix'}, h('b', null, t('fix') + sep), x.fix) : null),
        x.repair ? fixBtn([x.repair], t('fix_one')) : null)));
  } catch (e) { box.replaceChildren(retryBox(e.message, () => runDoctor(btn, box))); }
  btn.disabled = false;
}
async function runFix(acts, btn, box, b) {
  const heavy = acts.filter(a => HEAVY_FIX.includes(a));
  const text = [...heavy.map(a => t('fix_heavy_' + a)), heavy.length ? '' : t('fix_plain')].filter(Boolean).join(' ');
  if (!await confirmBox(t('q_fix'), text, {confirm: t('fix_one'), danger: heavy.length > 0})) return;
  b.disabled = true;
  let res;
  try { res = await api('doctor-fix', {actions: acts}); } catch (e) { err(e); b.disabled = false; return; }
  if (acts.includes('reinstall') && (res.done || []).includes('reinstall')) { toast(t('upg_running')(S.data.version)); return watchUpgrade(); }
  toast(res.ok ? t('fix_running') : t('fix_partly'), res.ok ? undefined : 'err');
  // restarts, the clock and certificates finish in the background: look again once they had time
  setTimeout(() => { if (box.isConnected) runDoctor(btn, box); }, acts.includes('clock') || acts.includes('cert') ? 15000 : 5000);
}
const AI_KIND = {hosting: ['机房 IP（数据中心）', 'Data-center IP'], residential: ['家庭宽带 IP', 'Home broadband IP'], mobile: ['手机网络 IP', 'Mobile IP']};
const AI_SITES = [['claude', 'Claude'], ['claude_api', 'Claude API'], ['chatgpt', 'ChatGPT'], ['gemini', 'Gemini']];
function aiPanel() {
  const current = pageCurrent('system'), box = h('div', {class: 'skeleton', style: 'height:120px'}), btn = h('button', {class: 'btn sm'}, icon('pulse'), t('ai_run'));
  let request = 0;
  const draw = r => {
    if (!current() || !box.isConnected) return;
    box.className = ''; box.style.height = '';
    const res = r.result;
    if (!res) return box.replaceChildren(h('p', {class: 'muted', style: 'margin:0;font-size:12.5px'}, t('ai_never')));
    const ip = res.ip || {}, kind = AI_KIND[ip.kind], zh = L === 'zh';
    const tone = st => st === 'ok' ? 'ok' : st === 'blocked' ? 'bad' : st === 'unreachable' ? 'warn' : 'off';
    const row = (k, v) => v ? h('div', {style: 'display:flex;gap:12px;font-size:13px;padding:3px 0'}, h('span', {class: 'muted', style: 'flex:none;width:64px'}, k), h('span', null, v)) : null;
    box.replaceChildren(...[
      h('div', {style: 'display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px'},
        AI_SITES.map(([k, n]) => { const x = res.sites[k] || {}; return h('span', {title: x.note || ''}, chip(tone(x.status), n + ' · ' + t('ai_' + (x.status || 'unknown')))); })),
      row(t('ai_where'), [ip.city, ip.region, res.country].filter(Boolean).join(', ')),
      row(t('ai_net'), ip.org || ip.isp),
      row(t('ai_kind'), kind ? kind[zh ? 0 : 1] : ''),
      ...AI_SITES.filter(([k]) => (res.sites[k] || {}).note && zh).map(([k, n]) => h('p', {class: 'muted', style: 'margin:4px 0 0;font-size:12px'}, n + '：' + res.sites[k].note)),
      ...(zh ? res.advice || [] : []).map(a => h('div', {class: 'fix', style: 'margin-top:8px;font-size:12.5px'}, a)),
      r.servers && r.servers.length ? h('div', {style: 'margin-top:12px'}, h('h4', {style: 'margin:0 0 6px'}, t('ai_others')),
        r.servers.map(x => h('div', {class: 'muted', style: 'font-size:12.5px'}, h('b', null, x.name), '  ', x.summary || '—'))) : null,
      h('p', {class: 'muted num', style: 'margin:10px 0 0;font-size:11.5px'}, t('ai_at') + ' ' + fmt.time(res.at))].filter(Boolean));
  };
  const get = async body => {
    if (!current()) return;
    const sequence = ++request;
    try { const result = await api('aicheck', body); if (sequence === request) draw(result); }
    catch (e) { if (sequence === request && current() && box.isConnected) { box.className = ''; box.style.height = ''; box.replaceChildren(retryBox(e.message, () => get(body))); } }
  };
  btn.onclick = async () => { btn.disabled = true; box.replaceChildren(); box.className = 'skeleton'; box.style.height = '120px'; await get({}); btn.disabled = false; };
  get();
  return panel(t('ai'), t('ai_tip'), btn, box);
}
function securityPanel() {
  const page = pageCurrent('system'), totpBox = h('div', {class: 'stack'}), histBox = h('div', {class: 'skeleton', style: 'height:120px'}), sessBox = h('div');
  let request = 0;
  const fill = async () => {
    if (!page()) return;
    const sequence = ++request, current = () => page() && sequence === request && histBox.isConnected;
    let r;
    try { r = await api('security'); }
    catch (e) { if (current()) { histBox.className = ''; histBox.style.height = ''; histBox.replaceChildren(retryBox(e.message, fill)); } return; }
    if (!current()) return;
    // two-step verification
    const on = r.totp;
    const enable = async btn => {
      if (!current()) return;
      btn.disabled = true;
      let g; try { g = await api('totp'); } catch (e) { if (current()) { btn.disabled = false; err(e); } return; }
      if (!current() || !totpBox.isConnected) return;
      const code = h('input', {type: 'text', inputmode: 'numeric', autocomplete: 'one-time-code', maxlength: '12', class: 'otp', placeholder: '000000'});
      const ok = h('button', {class: 'btn primary'}, icon('check'), t('totp_confirm'));
      ok.onclick = async () => { if (!current()) return; ok.disabled = true; try { await api('totp', {secret: g.secret, code: code.value.replace(/\s+/g, '')}); if (!current()) return; toast(t('totp_on')); await load(); if (current()) fill(); } catch (e) { if (current()) { err(e); ok.disabled = false; code.select(); } } };
      code.onkeydown = e => { if (e.key === 'Enter') ok.click(); };
      totpBox.replaceChildren(h('p', {class: 'muted', style: 'margin:0;font-size:12.5px;line-height:1.8'}, t('totp_scan')),
        h('div', {class: 'totp-setup'}, h('img', {class: 'qr', alt: 'QR', src: 'api/qr?text=' + encodeURIComponent(g.uri)}),
          h('div', {class: 'stack'}, h('div', {class: 'creds', style: 'letter-spacing:.12em'}, g.secret.replace(/(.{4})/g, '$1 ').trim()),
            field(t('totp_code'), code), h('div', {style: 'display:flex;gap:8px'}, ok, h('button', {class: 'btn ghost', onclick: () => { if (current()) fill(); }}, t('cancel'))))));
      code.focus();
    };
    const tb = h('button', {class: 'btn' + (on ? '' : ' primary')}, icon('shield'), t(on ? 'totp_disable' : 'totp_enable'));
    tb.onclick = async () => {
      if (!current()) return;
      if (!on) return enable(tb);
      const pw = await modal({title: t('totp_disable'), text: t('totp_pw'), input: true, type: 'password', confirm: t('totp_disable'), danger: true});
      if (pw == null || !current()) return;
      tb.disabled = true;
      try { await api('totp', {off: true, password: pw}); if (!current()) return; toast(t('saved')); await load(); if (current()) fill(); } catch (e) { if (current()) { err(e); tb.disabled = false; } }
    };
    totpBox.replaceChildren(h('div', {class: 'sec-row'}, h('div', {class: 'sec-ic' + (on ? ' on' : '')}, icon('shield')),
      h('div', {style: 'flex:1;min-width:0'}, h('b', null, t('totp'), ' ', chip(on ? 'ok' : 'off', t(on ? 'totp_on' : 'totp_off'))), h('p', {class: 'muted'}, t('totp_tip'))), tb));
    // sessions
    const lo = h('button', {class: 'btn sm'}, icon('out'), t('logout_others'));
    lo.onclick = async () => { if (!current()) return; lo.disabled = true; try { await api('security', {logout_others: true}); if (!current()) return; toast(t('saved')); fill(); } catch (e) { if (current()) { err(e); lo.disabled = false; } } };
    sessBox.replaceChildren(h('div', {class: 'sec-row'}, h('div', {class: 'sec-ic'}, icon('users')),
      h('div', {style: 'flex:1'}, h('b', null, t('sessions')), h('p', {class: 'muted'}, h('b', {class: 'num'}, r.sessions))), r.sessions > 1 ? lo : null));
    // sign-in history
    const ua = s => /iPhone|iPad/.test(s) ? 'iOS' : /Android/.test(s) ? 'Android' : /Mac OS/.test(s) ? 'macOS' : /Windows/.test(s) ? 'Windows' : /Linux/.test(s) ? 'Linux' : (s || '').slice(0, 24);
    const br = s => /Edg\//.test(s) ? 'Edge' : /Chrome\//.test(s) ? 'Chrome' : /Firefox\//.test(s) ? 'Firefox' : /Safari\//.test(s) ? 'Safari' : '';
    histBox.className = ''; histBox.style.height = '';
    histBox.replaceChildren(...[r.logins.length ? h('div', {class: 'tl'}, r.logins.slice(0, 12).map(x => h('div', {class: 'tl-row'},
      h('span', {class: 'num muted', style: 'min-width:92px;flex:none'}, fmt.time(x.at)), h('code', {class: 'code-chip'}, x.ip || '—'),
      h('span', {class: 'muted'}, [ua(x.ua), br(x.ua)].filter(Boolean).join(' · ')),
      h('span', {class: 'tl-acts'}, chip(x.ok ? 'ok' : 'bad', t(x.ok ? 'login_ok' : x.kind === 'fail2fa' ? 'login_fail2fa' : 'login_fail')))))) :
      h('div', {class: 'muted', style: 'font-size:12.5px'}, t('no_logins')),
      r.devices.length ? h('h4', {style: 'margin:16px 0 6px'}, t('dev_events')) : null,
      r.devices.length ? h('div', {class: 'tl'}, r.devices.slice(0, 8).map(e => h('div', {class: 'tl-row'}, h('span', {class: 'num muted', style: 'flex:none'}, fmt.time(e.at)), h('span', null, e.detail)))) : null].filter(Boolean));
  };
  fill();
  return h('div', {class: 'grid g-2 cols'}, panel(t('sec'), null, null, h('div', {class: 'stack'}, totpBox, sessBox)), panel(t('logins'), null, null, histBox));
}

/* ---------------- version + upgrades ---------------- */
let upgradeWatch = 0;
async function watchUpgrade() {
  // The panel restarts during an upgrade: requests fail for a while. Ask every 3 s for up to 5 minutes, then
  // load the new page (its scripts are the new version's).
  const me = ++upgradeWatch, until = Date.now() + 5 * 60000;
  while (me === upgradeWatch && Date.now() < until) {
    await new Promise(r => setTimeout(r, 3000));
    let st;
    try { st = await api('upgrade', undefined, {quiet: true}); } catch (e) { continue; }
    if (!st.running) { location.reload(); return; }
  }
  if (me === upgradeWatch) location.reload();
}
function upgradePanel() {
  const d = S.data, page = pageCurrent('system'), box = h('div', {class: 'stack'});
  const draw = u => {
    if (!page() || !u) return;
    const zh = L === 'zh', last = u.last;
    const checkBtn = h('button', {class: 'btn sm'}, icon('refresh'), t('upg_check'));
    checkBtn.onclick = async () => {
      checkBtn.disabled = true;
      try { draw(await api('upgrade', {action: 'check'})); }
      catch (e) { if (page()) toast(t('upg_check_failed'), 'err'); checkBtn.disabled = false; }
    };
    // one button for everything: this server, then its joined servers one by one (upgradeall.py)
    const all = u.all || {}, run = all.run, runOn = !!(run && !run.ended), nodes = all.nodes || 0, behind = all.nodes_can || 0;
    const goLabel = nodes ? t('upg_all_go')(u.latest) : t('upg_go')(u.latest);
    const goBtn = (u.newer || behind) && !u.running && !runOn ? h('button', {class: 'btn primary'}, icon('arrowUp'), goLabel) : null;
    if (goBtn) goBtn.onclick = async () => {
      if (!await confirmBox(t('q_upgrade')(u.latest, nodes), nodes ? t('upg_all_tip')(behind) : t('upg_tip'), {confirm: goLabel})) return;
      goBtn.disabled = true;
      try {
        const r = await api('upgrade', {action: 'all'});
        if (u.newer) { toast(t('upg_running')(u.latest)); draw(Object.assign({}, r, {running: r.running || {to: u.latest}})); watchUpgrade(); }
        else draw(r);
      }
      catch (e) { if (page()) toast(e.message === 'busy' ? t('upg_busy') : t('upg_err') + e.message, 'err'); goBtn.disabled = false; }
    };
    const state = u.running ? chip('info', t('upg_running')(u.running.to || ''))
      : u.newer ? chip('warn', t('upg_new')(u.latest)) : u.latest ? chip('ok', t('upg_uptodate')) : chip('off', t('upg_unknown'));
    box.replaceChildren(...[
      h('div', {style: 'display:flex;flex-wrap:wrap;gap:8px;align-items:center'}, state,
        h('span', {class: 'muted num', style: 'font-size:12.5px'}, t('upg_current') + ' ' + u.current
          + (u.latest ? ' · ' + t('upg_latest') + ' ' + u.latest : '') + (u.checked_at ? ' · ' + t('upg_checked') + ' ' + fmt.time(u.checked_at) : ''))),
      u.check_error && !u.latest ? h('div', {class: 'muted', style: 'font-size:12.5px'}, t('upg_check_failed')) : null,
      last && !last.ok && !u.running && (!u.newer || last.to === u.latest) ? h('div', {class: 'alert warn', style: 'overflow-wrap:anywhere'}, icon('alert'), t('upg_failed')(last.to),
        last.log ? xdetail(t('upg_log'), last.log, 'srv-err warn') : null) : null,
      h('div', {style: 'display:flex;flex-wrap:wrap;gap:8px'}, goBtn, checkBtn,
        u.newer && u.notes_url ? h('a', {class: 'btn sm ghost', href: u.notes_url, target: '_blank', rel: 'noopener noreferrer'}, t('upg_notes')) : null),
      run ? allBox(run, u) : null,
      quickSetting('auto_upgrade', S.data.settings.auto_upgrade, null, 'upg_auto')].filter(Boolean));
    if (u.running) watchUpgrade();
    else if (runOn) setTimeout(async () => { if (!page()) return; try { draw(await api('upgrade', undefined, {quiet: true})); } catch (e) { draw(u); } }, 5000);
  };
  // the "upgrade every server" run: each server's result, the one upgrading now, how many wait; the last run
  // stays for a week
  const allBox = (run, u) => {
    if (run.ended && run.ended < Date.now() / 1000 - 7 * 86400) return null;
    const rows = run.results.map(r => h('div', {class: 'svc'}, h('b', null, r.main ? t('upg_all_main') : r.name),
      r.ok ? chip('ok', run.to) : r.skipped ? chip('off', (t('upg_all_skip') || {})[r.skipped] || r.skipped)
        : chip('bad', t('srv_upg_failed').replace(/[:：]$/, '')), h('small', {style: 'overflow-wrap:anywhere'}, r.ok || r.skipped ? '' : (r.error || '') + (r.rolled_back ? t('upg_all_rb') : ''))));
    if (!run.ended && run.phase === 'main' && !run.results.length) rows.push(h('div', {class: 'svc'}, h('b', null, t('upg_all_main')), chip('info', t('upg_all_wait'))));
    if (run.current) rows.push(h('div', {class: 'svc'}, h('b', null, run.current.name), chip('info', t('upg_all_wait'))));
    if (!run.ended && run.queue && run.queue.length) rows.push(h('div', {class: 'muted', style: 'font-size:12.5px'}, t('upg_all_left')(run.queue.length)));
    const head = !run.ended ? chip('info', t('upg_all_run') + ' → ' + run.to) : run.ok ? chip('ok', t('upg_all_ok')(run.to)) : chip('warn', t('upg_all_stop')(run.to));
    const failedRow = run.results.some(r => !r.ok && !r.skipped);
    if (run.ended && !run.ok && run.error && !failedRow)
      rows.push(h('div', {class: 'muted', style: 'font-size:12.5px;overflow-wrap:anywhere'}, run.error.replace(/^main:/, t('upg_all_main') + ': ')));
    return h('div', {class: 'stack', style: 'gap:6px'}, head, ...rows);
  };
  draw(d.upgrade || {current: d.version});
  return panel(t('upg'), null, null, box);
}

// the cloud provider's firewall by API (cloudfw.py): a details box under the ports, loaded when opened
function cloudFwBox(current) {
  const body = h('div', {class: 'stack', style: 'margin-top:10px'});
  const box = h('details', {style: 'margin-top:12px'}, h('summary', {style: 'cursor:pointer;font-size:12.5px'}, t('cfw')), body);
  const draw = v => {
    if (!current()) return;
    const last = v.last || {};
    const res = v.error || last.ok === false ? h('div', {class: 'muted', style: 'font-size:12.5px;overflow-wrap:anywhere'}, t('cfw_failed') + (v.error || last.error))
      : last.ok ? h('div', {class: 'muted', style: 'font-size:12.5px'}, t('cfw_opened') + (last.opened || []).join('、')) : null;
    const act = (a, extra) => async e => {
      const b = e.currentTarget; b.disabled = true;
      try { draw(await api('cloud-firewall', Object.assign({action: a}, extra ? extra() : {}))); }
      catch (er) { if (current()) err(er); b.disabled = false; }
    };
    if (v.on) {
      body.replaceChildren(h('p', {class: 'muted', style: 'margin:0;font-size:12.5px;line-height:1.8'}, t('cfw_tip')),
        h('div', null, chip('ok', t('cfw_on') + ' · Lightsail · ' + v.key_id + (v.region ? ' · ' + v.region : ''))), res,
        h('div', {style: 'display:flex;flex-wrap:wrap;gap:8px'}, h('button', {class: 'btn sm', onclick: act('sync')}, t('cfw_sync')),
          h('button', {class: 'btn sm danger', onclick: act('off')}, t('cfw_off'))));
      return;
    }
    const k = h('input', {type: 'text', autocomplete: 'off'}), sct = h('input', {type: 'password', autocomplete: 'off'}), rg = h('input', {type: 'text', autocomplete: 'off'});
    body.replaceChildren(h('p', {class: 'muted', style: 'margin:0;font-size:12.5px;line-height:1.8'}, t('cfw_tip')),
      field(t('cfw_key'), k), field(t('cfw_secret'), sct), field(t('cfw_region'), rg), res,
      h('div', null, h('button', {class: 'btn', onclick: act('save', () => ({provider: 'lightsail', key_id: k.value.trim(), secret: sct.value.trim(), region: rg.value.trim()}))}, t('cfw_save'))));
  };
  box.addEventListener('toggle', () => { if (box.open && !body.childElementCount) api('cloud-firewall').then(draw).catch(e => { if (current()) err(e); }); });
  return box;
}

// moving the main server to a new machine in one step (moving.py)
function movePanel(current, redraw) {
  const mv = S.data.moved, out = h('div', {class: 'stack'});
  if (mv) {
    const undo = h('button', {class: 'btn sm'}, t('mv_undo'));
    undo.onclick = async () => {
      if (!await confirmBox(t('q_mv_undo'), t('mv_undo_tip'), {confirm: t('mv_undo')}) || !current()) return;
      undo.disabled = true;
      try { await api('move', {action: 'undo'}); await load(); if (current()) redraw(); } catch (e) { if (current()) err(e); undo.disabled = false; }
    };
    return panel(t('mv'), null, null, h('div', {class: 'stack'}, h('div', {class: 'alert warn'}, icon('server'), t('mv_done')(mv.to, mv.still || 0)), h('div', null, undo)));
  }
  const make = h('button', {class: 'btn'}, icon('server'), t('mv_make'));
  make.onclick = async () => {
    const pw = await askPassword(t('mv_make'));
    if (pw == null || !current()) return;
    make.disabled = true;
    try {
      const r = await api('move', {action: 'ticket', password: pw});
      if (!current()) return;
      out.replaceChildren(h('code', {style: 'display:block;padding:12px;overflow-wrap:anywhere;user-select:all'}, r.command),
        h('div', null, h('button', {class: 'btn sm', onclick: () => copyText(r.command, t('mv'))}, icon('copy'), t('copy_btn'))));
    } catch (e) { if (current()) err(e); }
    make.disabled = false;
  };
  return panel(t('mv'), null, null, h('div', {class: 'stack'},
    h('p', {class: 'muted', style: 'margin:0;font-size:12.5px;line-height:1.8'}, t('mv_tip')), h('div', null, make), out));
}

function drawSystem() {
  const current = pageCurrent('system', true);
  if (!current()) return;
  const redraw = () => { if (current()) return drawSystem(); };
  const d = S.data, tg = d.settings.tg_ready;
  const docBox = h('div', {class: 'doc-box'}, h('div', {class: 'empty-state'}, h('span', {class: 'es-ic'}, icon('pulse')), h('p', null, t('doctor_tip')))),
    docBtn = h('button', {class: 'btn primary'}, icon('pulse'), t('doctor_run'));
  docBtn.onclick = () => runDoctor(docBtn, docBox);
  const tgTok = h('input', {type: 'password', placeholder: '123456789:AA…', autocomplete: 'off'});
  // One code per visit: a refresh or a redraw must not change the command the owner already sent to the bot.
  const tgPairCode = S.tgPairCode || (S.tgPairCode = Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, '0')).join(''));
  const tgPairCommand = '/bind ' + tgPairCode;
  const tgIntro = d.settings.tg_repair_needed ? t('tg_repair') : t('tg_tip');
  const tgCb = k => quickSetting(k, d.settings[k]);
  const tgOffBtn = h('button', {class: 'btn sm'}, t('tg_off'));
  tgOffBtn.onclick = async () => { if (!current()) return; tgOffBtn.disabled = true; try { await api('telegram', {off: true}); if (!current()) return; await load(); if (!current()) return; redraw(); } catch (e) { if (current()) err(e); tgOffBtn.disabled = false; } };
  const tgConnBtn = h('button', {class: 'btn'}, t('tg_connect'));
  tgConnBtn.onclick = async () => {
    if (!current()) return;
    tgConnBtn.disabled = true;
    try { await api('telegram', {token: tgTok.value.trim(), challenge: tgPairCode}); if (!current()) return; S.tgPairCode = null; toast(t('tg_on')); await load(); if (!current()) return; redraw(); }
    catch (e) { if (current()) toast(e.message === 'no_chat' ? t('tg_no_chat') : e.message === 'bad_token' ? t('tg_bad') : e.message, 'err'); tgConnBtn.disabled = false; }
  };
  // one tap: the bot's t.me link carries the pairing code (Telegram sends "/start <code>" on Start), then this
  // page asks every 3 s for 2 minutes whether it arrived
  const tgOpenBtn = h('button', {class: 'btn primary'}, icon('link'), t('tg_open'));
  tgOpenBtn.onclick = async () => {
    if (!current()) return;
    const tok = tgTok.value.trim() || undefined;
    const win = window.open('about:blank', '_blank');            // opened now: a popup after an await is blocked
    tgOpenBtn.disabled = true;
    let r;
    try { r = await api('telegram', {token: tok, link: true}); }
    catch (e) { if (win) win.close(); if (current()) toast(e.message === 'bad_token' ? t('tg_bad') : e.message, 'err'); tgOpenBtn.disabled = false; return; }
    if (!r.bot) { if (win) win.close(); tgOpenBtn.disabled = false; toast(t('tg_bad'), 'err'); return; }
    const url = 'https://t.me/' + r.bot + '?start=' + tgPairCode;
    if (win) { try { win.opener = null; } catch (e) { /* ignore */ } win.location = url; } else location.href = url;
    tgOpenBtn.textContent = t('tg_waiting');
    for (let i = 0; i < 40 && current(); i++) {
      await new Promise(res => setTimeout(res, 3000));
      if (!current()) return;
      try { await api('telegram', {token: tok, challenge: tgPairCode}, {quiet: true}); S.tgPairCode = null; toast(t('tg_on')); await load(); if (current()) redraw(); return; }
      catch (e) { if (e.message !== 'no_chat') { toast(e.message === 'bad_token' ? t('tg_bad') : e.message, 'err'); break; } }
    }
    if (current()) { tgOpenBtn.disabled = false; tgOpenBtn.replaceChildren(icon('link'), t('tg_open')); }
  };
  const tgBody = tg ? h('div', {class: 'stack'}, h('div', null, chip('ok', t('tg_on'))), h('p', {class: 'muted', style: 'margin:0;font-size:12.5px;line-height:1.8'}, t('tg_cmds')),
      tgCb('tg_bot'), tgCb('tg_backup'), h('div', null, tgOffBtn))
    : h('div', {class: 'stack'}, h('p', {class: 'muted', style: 'margin:0;font-size:12.5px;line-height:1.8'}, tgIntro), field(t('tg_token'), tgTok),
      h('p', {class: 'muted', style: 'margin:0;font-size:12.5px;line-height:1.8'}, t('tg_open_tip')), h('div', null, tgOpenBtn),
      h('p', {class: 'muted', style: 'margin:0;font-size:12.5px;line-height:1.8'}, t('tg_pair')),
      h('code', {style: 'display:block;padding:12px;overflow-wrap:anywhere;user-select:all'}, tgPairCommand),
      h('div', null, tgConnBtn));
  const pw = {user: h('input', {type: 'text', value: d.settings.admin_user}), old: h('input', {type: 'password', autocomplete: 'current-password'}), nw: h('input', {type: 'password', autocomplete: 'new-password'})};
  const pwBtn = h('button', {class: 'btn'}, icon('lock'), t('save'));
  pwBtn.onclick = async () => {
    if (!current()) return;
    pwBtn.disabled = true;
    try { await api('password', {username: pw.user.value, old: pw.old.value, new: pw.nw.value}); if (!current()) return; toast(t('saved')); pw.old.value = pw.nw.value = ''; }
    catch (e) { if (current()) err(e); } finally { pwBtn.disabled = false; }
  };
  const restore = h('input', {type: 'file', accept: '.json', hidden: true});
  restore.onchange = async () => {
    const f = restore.files[0]; if (!f) return;
    try {
      if (!await confirmBox(t('q_restore'), t('confirm_restore'), {danger: true, confirm: t('restore')})) return;
      const body = JSON.parse(await f.text());
      const pw = await askPassword(t('restore'));
      if (pw == null || !current()) return;
      await api('restore', body, {headers: {'X-V2V-Password': encodeURIComponent(pw)}}); if (!current()) return; toast(t('restore_ok')); await renderShell();
    } catch (er) { if (current()) err(er); }
    finally { restore.value = ''; }
  };
  const backupBtn = h('button', {class: 'btn'}, icon('arrowDown'), t('download_backup'));
  backupBtn.onclick = async () => {
    const pw = await askPassword(t('download_backup'));
    if (pw == null || !current()) return;
    backupBtn.disabled = true;
    try {
      const blob = await api('backup', {password: pw}, {blob: true});
      if (!current()) return;
      const n = new Date(), a = h('a', {href: URL.createObjectURL(blob),
        download: 'vps2vpn-backup-' + localDate(n).replace(/-/g, '') + '-' + pad2(n.getHours()) + pad2(n.getMinutes()) + '.json'});
      document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 60000);
    } catch (e) { if (current()) err(e); } finally { backupBtn.disabled = false; }
  };
  const rulesBtn = h('button', {class: 'btn sm'}, icon('refresh'), t('rules_refresh'));
  rulesBtn.onclick = async () => { if (!current()) return; rulesBtn.disabled = true; try { await api('rules-refresh', {}); if (current()) toast('…'); } catch (e) { if (current()) err(e); } finally { rulesBtn.disabled = false; } };
  const restartBtn = h('button', {class: 'btn sm'}, icon('bolt'), t('restart'));
  restartBtn.onclick = async () => {
    if (!await confirmBox(t('q_restart'), t('restart_tip'), {confirm: t('restart_ok')})) return;
    if (!current()) return;
    restartBtn.disabled = true;
    try { await api('restart', {}); if (current()) toast(t('saved')); } catch (e) { if (current()) err(e); } finally { restartBtn.disabled = false; }
  };
  $('view').replaceChildren(h('section', {class: 'page'},
    h('div', {class: 'grid g-2-1 cols'},
      h('div', {class: 'col'}, panel(t('doctor'), null, docBtn, docBox), upgradePanel(), aiPanel()),
      h('div', {class: 'col'},
        panel(t('ports'), null, null, h('p', {class: 'muted', style: 'margin:0 0 10px;font-size:12.5px'}, t('ports_tip')),
          h('div', {class: 'port-list'}, d.ports.map(([p, n]) => chip('info plain', p.toUpperCase() + ' ' + n))), cloudFwBox(current)),
        panel(t('tg'), null, null, tgBody))),
    securityPanel(),
    h('div', {class: 'grid g-2 cols'},
      panel(t('change_pw'), null, null, h('div', {class: 'stack'}, field(t('username'), pw.user), field(t('old_pw'), pw.old), field(t('new_pw'), pw.nw),
        h('div', null, pwBtn))),
      h('div', {class: 'col'}, panel(t('backup'), null, null, h('p', {class: 'muted', style: 'margin:0 0 12px;font-size:12.5px;line-height:1.8'}, t('backup_tip')),
        h('div', {class: 'act-grid'}, backupBtn,
          h('label', {class: 'btn'}, icon('arrowUp'), t('restore'), restore))),
        d.settings.node_master ? null : movePanel(current, redraw))),
    panel(t('logs'), [t('rules_age') + ' ' + (d.rules_age == null ? '—' : dur(d.rules_age) + (L === 'zh' ? '' : ' ') + t('ago')), t('version') + ' ' + d.version, d.os].filter(Boolean).join(' · '),
      h('div', {style: 'display:flex;flex-wrap:wrap;gap:8px'}, rulesBtn, restartBtn),   // the English labels need two rows on a phone
      h('div', {class: 'log'}, d.log.join('\n') || '—'))));
}

boot();
