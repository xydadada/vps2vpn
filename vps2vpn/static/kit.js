
'use strict';
/* UI kit shared with the original admin console (legend ui_kit): design tokens live in style.css;
   this file holds the DOM helper, icons, formatting, theme, toast/modal and canvas charts. */
const KT_ZH={copied:'已复制 · ',manual:'请手动复制',manual_tip:'浏览器没有允许直接复制。请点击「复制」，或长按下方内容再选择复制。',manual_no:'还是没有复制成功，请长按下方内容，全选后复制。',copy:'复制',
 miss:'如果客户端没有打开，可能是这台设备上没有安装。可以先安装，或复制订阅链接，在客户端里手动添加。',miss_sr:'小火箭只有苹果设备能用（iPhone、iPad 等）。请在苹果设备上打开这个页面，或复制订阅链接发过去；这台设备请选择其他客户端。',miss_copy:'复制订阅链接',ok:'确定',cancel:'取消',confirm:'确认',
 now:'现在',min_ago:' 分钟前',min:' 分钟',no_usage:'暂无用量记录',total:'合计',net:'网络连接失败，请稍后重试',relogin:'登录已失效，正在返回登录页…',failed:'请求失败',
 s_ago:' 秒前',h_ago:' 小时前',d_ago:' 天前',locale:'zh-CN'};
const KT_EN={copied:'Copied · ',manual:'Copy it manually',manual_tip:'The browser did not allow a direct copy. Press Copy, or select the text below and copy it.',manual_no:'That did not work either: select all of the text below and copy it.',copy:'Copy',
 miss:'If the app did not open, it is probably not installed on this device. Install it first, or copy the subscription link and add it inside the app.',miss_sr:'Shadowrocket only runs on Apple devices (iPhone, iPad and so on). Open this page there, or copy the subscription link and send it over; on this device, pick another app.',miss_copy:'Copy subscription link',ok:'OK',cancel:'Cancel',confirm:'Confirm',
 now:'now',min_ago:' min ago',min:' min',no_usage:'No usage yet',total:'Total',net:'Network error, try again',relogin:'Session expired, reloading…',failed:'Request failed',
 s_ago:' s ago',h_ago:' h ago',d_ago:' d ago',locale:'en-US'};
let KT=KT_ZH;
const $=id=>document.getElementById(id);
function h(tag,attrs,...kids){const e=document.createElement(tag);if(attrs)for(const[k,v]of Object.entries(attrs)){if(v==null||v===false)continue;if(k==='class')e.className=v;else if(k==='text')e.textContent=v;else if(k.startsWith('on'))e.addEventListener(k.slice(2),v);else e.setAttribute(k,v===true?'':v);}for(const c of kids.flat())if(c!=null&&c!==false)e.append(c instanceof Node?c:document.createTextNode(String(c)));return e;}
const ICONS={
 home:'<path d="M3 11.5 12 4l9 7.5"/><path d="M5 10v10h14V10"/>',users:'<circle cx="9" cy="8" r="3.2"/><path d="M3 20c.6-3.4 3-5.4 6-5.4s5.4 2 6 5.4"/><path d="M16 4.6a3.2 3.2 0 0 1 0 6.3M18 14.8c1.7.7 2.8 2.4 3 5.2"/>',
 pulse:'<path d="M3 12h4l2.5-6 4 12 2.5-6H21"/>',inbox:'<path d="M3 13l2.5-8h13L21 13v6H3z"/><path d="M3 13h5l1.5 2.5h5L16 13h5"/>',
 server:'<rect x="3.5" y="4" width="17" height="7" rx="2"/><rect x="3.5" y="13" width="17" height="7" rx="2"/><path d="M7.5 7.5h.01M7.5 16.5h.01"/>',
 sliders:'<path d="M4 6h10M18 6h2M4 12h4M12 12h8M4 18h12M20 18h0"/><circle cx="16" cy="6" r="2"/><circle cx="10" cy="12" r="2"/><circle cx="18" cy="18" r="2"/>',
 refresh:'<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/>',out:'<path d="M15 4h4v16h-4"/><path d="M10 8l-4 4 4 4M6 12h10"/>',
 plus:'<path d="M12 5v14M5 12h14"/>',copy:'<rect x="8" y="8" width="12" height="12" rx="2.5"/><path d="M16 8V5.5A1.5 1.5 0 0 0 14.5 4h-9A1.5 1.5 0 0 0 4 5.5v9A1.5 1.5 0 0 0 5.5 16H8"/>',
 dots:'<circle cx="5" cy="12" r="1.3"/><circle cx="12" cy="12" r="1.3"/><circle cx="19" cy="12" r="1.3"/>',x:'<path d="M6 6l12 12M18 6 6 18"/>',
 search:'<circle cx="11" cy="11" r="6.5"/><path d="m20 20-4.2-4.2"/>',sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
 moon:'<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',auto:'<circle cx="12" cy="12" r="8"/><path d="M12 4v16" /><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/>',
 bolt:'<path d="M13 3 5 13h6l-1 8 8-10h-6z"/>',shield:'<path d="M12 3 4.5 6v6c0 4.4 3.2 7.8 7.5 9 4.3-1.2 7.5-4.6 7.5-9V6z"/>',key:'<circle cx="8" cy="15" r="4"/><path d="m11 12 9-9M17 6l3 3M15 8l2 2"/>',
 link:'<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1.2 1.2"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1.2-1.2"/>',
 pause:'<path d="M9 5v14M15 5v14"/>',play:'<path d="M7 5v14l12-7z"/>',edit:'<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="m13.5 6.5 4 4"/>',gauge:'<path d="M4 17a8 8 0 1 1 16 0"/><path d="m12 17 4-5"/>',
 globe:'<circle cx="12" cy="12" r="8.5"/><path d="M3.5 12h17M12 3.5c2.5 2.6 3.6 5.4 3.6 8.5S14.5 17.9 12 20.5C9.5 17.9 8.4 15.1 8.4 12S9.5 6.1 12 3.5z"/>',
 check:'<path d="m5 12.5 4.5 4.5L19 7.5"/>',lock:'<rect x="5" y="10.5" width="14" height="10" rx="2.5"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
 chevron:'<path d="m9 6 6 6-6 6"/>',arrowUp:'<path d="M12 19V5M6 11l6-6 6 6"/>',arrowDown:'<path d="M12 5v14M6 13l6 6 6-6"/>',
 bell:'<path d="M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 2h-15z"/><path d="M10 20.5a2 2 0 0 0 4 0"/>',
 alert:'<path d="M12 4 21 19.5H3z"/><path d="M12 10v4.5M12 17.2v.3"/>',
 clock:'<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
 github:'<path fill="currentColor" stroke="none" d="M12 2.2A9.8 9.8 0 0 0 8.9 21.3c.5.1.7-.2.7-.5v-1.8c-2.8.6-3.4-1.2-3.4-1.2-.5-1.1-1.1-1.4-1.1-1.4-.9-.6.1-.6.1-.6 1 .1 1.5 1 1.5 1 .9 1.5 2.3 1.1 2.9.8.1-.6.3-1.1.6-1.3-2.2-.3-4.6-1.1-4.6-5 0-1.1.4-2 1-2.7-.1-.3-.4-1.3.1-2.6 0 0 .8-.3 2.7 1a9.4 9.4 0 0 1 5 0c1.9-1.3 2.7-1 2.7-1 .5 1.3.2 2.3.1 2.6.6.7 1 1.6 1 2.7 0 3.9-2.4 4.7-4.6 5 .4.3.7.9.7 1.9v2.8c0 .3.2.6.7.5A9.8 9.8 0 0 0 12 2.2z"/>'};
function icon(name,cls){const s=document.createElementNS('http://www.w3.org/2000/svg','svg');s.setAttribute('viewBox','0 0 24 24');s.setAttribute('class','i'+(cls?' '+cls:''));s.setAttribute('aria-hidden','true');s.innerHTML=ICONS[name]||'';return s;}
function hydrateIcons(root){for(const e of (root||document).querySelectorAll('[data-icon]')){e.prepend(icon(e.dataset.icon));e.removeAttribute('data-icon');}}

/* ---------- formatting ---------- */
const fmt={
 /* vps2vpn: binary units throughout, so shown sizes match the GB typed into quota fields (1 GB = 1024^3 B) */
 bytes(n,d){if(n==null||!isFinite(n))return '—';const a=Math.abs(n),G=1073741824;if(a>=G*1024)return (n/G/1024).toFixed(d??2)+' TB';if(a>=G)return (n/G).toFixed(d??(a>=100*G?0:a>=10*G?1:2))+' GB';if(a>=1048576)return (n/1048576).toFixed(d??0)+' MB';if(a>=1024)return (n/1024).toFixed(0)+' KB';return Math.round(n)+' B';},
 gb(n){return n==null?'—':(n/1073741824).toLocaleString(KT.locale,{maximumFractionDigits:n>=107374182400?0:n>=10737418240?1:2})+' GB';},
 mbps(v){if(v==null||!isFinite(v))return '—';return v>=100?v.toFixed(0):v>=10?v.toFixed(1):v.toFixed(2);},
 rate(bps){return fmt.mbps(bps*8/1e6);},
 pct(x){return x==null?'—':(x>=.1||x===0?Math.round(x*100):(x*100).toFixed(1))+'%';},
 date(s){return s||'—';},
 time(t){if(!t)return'—';const d=new Date(t*1000),y=d.getFullYear(),same=y===new Date().getFullYear(),hm=String(d.getHours()).padStart(2,'0')+':'+String(d.getMinutes()).padStart(2,'0');return KT===KT_ZH?(same?'':y+'年')+(d.getMonth()+1)+'月'+d.getDate()+'日 '+hm:['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'][d.getMonth()]+' '+d.getDate()+(same?'':', '+y)+', '+hm;},  // 11月26日 15:00 / Nov 26, 15:00; the year only when it is not this year
 ago(t){if(!t)return '—';const s=Math.max(0,Date.now()/1000-t);if(s<60)return Math.round(s)+KT.s_ago;if(s<3600)return Math.round(s/60)+KT.min_ago;if(s<86400)return Math.round(s/3600)+KT.h_ago;return Math.round(s/86400)+KT.d_ago;},
 daysUntil(iso){if(!iso)return null;const d=new Date(iso+'T23:59:59+08:00');return Math.ceil((d-Date.now())/864e5);},
};

/* ---------- theme ---------- */
const Theme={key:'v2v-theme',_mqlBound:false,get(){try{return localStorage.getItem(this.key)||'auto'}catch{return 'auto'}},
 set(v){try{localStorage.setItem(this.key,v)}catch{}this.apply(v);},
 apply(v){if(v==='auto')document.documentElement.removeAttribute('data-theme');else document.documentElement.setAttribute('data-theme',v);Palette.refresh();for(const b of document.querySelectorAll('[data-theme-btn]'))b.setAttribute('aria-pressed',String(b.dataset.themeBtn===v));if(typeof LiquidPill!=='undefined')LiquidPill.syncAll();},
 mount(){for(const b of document.querySelectorAll('[data-theme-btn]')){if(!b.dataset.themeBound){b.dataset.themeBound='1';b.addEventListener('click',()=>this.set(b.dataset.themeBtn));}}this.apply(this.get());if(typeof LiquidPill!=='undefined')for(const s of document.querySelectorAll('.seg'))LiquidPill.mount(s,'button[aria-pressed=true]');if(!this._mqlBound){this._mqlBound=true;matchMedia('(prefers-color-scheme: dark)').addEventListener('change',()=>Palette.refresh());}}};
const Palette={v:{},mono:'monospace',refresh(){const cs=getComputedStyle(document.documentElement);this.mono=cs.getPropertyValue('--mono').trim()||'monospace';for(const k of ['bg','text','text-2','muted','line','line-2','panel','panel-2','panel-3','down','up','sg','us','accent','ok','warn','danger'])this.v[k]=cs.getPropertyValue('--'+k).trim();Ticker.dirtyAll();}};
function alpha(color,a){const c=color.trim();if(c.startsWith('#')){let x=c.slice(1);if(x.length===3)x=[...x].map(ch=>ch+ch).join('');const n=parseInt(x,16);return `rgba(${n>>16&255},${n>>8&255},${n&255},${a})`;}return c;}
function setTipRows(tip,head,rows){const sig=head+'|'+rows.map(r=>r.c+':'+r.l+':'+r.v).join('|');if(tip._sig===sig)return;tip._sig=sig;tip._tw=0;
 tip.replaceChildren(h('div',{class:'tip-t',text:head}),...rows.map(r=>h('div',{class:'tip-r'},h('i',{class:'tip-d',style:'background:'+r.c}),h('span',{class:'tip-l',text:r.l}),h('b',{class:'tip-v',text:r.v}))));}
function placeTip(tip,x,y,w,H){const wasHidden=tip.classList.contains('hide');if(wasHidden){tip.classList.remove('hide');tip._tw=0;}
 const tw=tip._tw||(tip._tw=tip.offsetWidth||156),th=tip._th||(tip._th=tip.offsetHeight||52);
 const gap=14,preferRight=x+gap+tw<=w-6;
 const tx=Math.max(6,Math.min(w-tw-6,preferRight?x+gap:x-tw-gap));
 const maxY=Math.max(6,(H||200)-th-18),ty=Math.max(6,Math.min(maxY,y-th/2));
 if(tip.style)tip.style.transform=`translate3d(${Math.round(tx)}px,${Math.round(ty)}px,0)`;}

/* ---------- toast + modal ---------- */
/* Server messages are English; show them in Chinese when the page is. Unknown ones pass through unchanged. */
const ERR_LBL={'quota (GB)':'额度（GB）','uses':'可用次数','code valid for (days)':'邀请码有效天数','account lifetime (days)':'账号有效天数','reset day':'重置日','extra quota (GB)':'增加的流量（GB）'};
const lbl=a=>ERR_LBL[a]||a;
const ERR_ZH=[
 [/^(.+) must be a number$/,(m,a)=>lbl(a)+'必须是数字'],[/^(.+) must be a whole number$/,(m,a)=>lbl(a)+'必须是整数'],
 [/^(.+) must be between (\S+) and (\S+)$/,(m,a,b,c)=>lbl(a)+'必须在 '+b+' 到 '+c+' 之间'],
 [/^note: at most/,'备注最多 100 个字'],[/^inviter not found/,'找不到邀请人'],[/^a paused or expired account cannot invite/,'已停用或已到期的账号不能邀请他人'],
 [/^unlimited accounts cannot share/,'不限量账号不能分出额度；如需邀请码，请联系管理员'],
 [/^not enough quota: (\d+) x (\S+) GB is more than the (\S+) GB/,(m,a,b,c)=>'额度不足：'+a+' × '+b+' GB 超过了你可分出的 '+c+' GB（自己至少保留 1 GB）'],
 [/^at most (\d+) unused codes/,(m,a)=>'最多同时保留 '+a+' 个未用完的邀请码，请先撤销一个'],
 [/^no such invite code/,'没有这个邀请码'],[/^this code is already used up or revoked/,'这个邀请码已用完或已撤销'],
 [/^name: 2-32/,'用户名 2–32 位，只能用字母、数字、汉字和 . _ -'],[/^that name is taken/,'这个名字已经有人用了，换一个吧'],[/^name already used/,'这个名字已经有人用了'],
 [/^name required/,'请填写名字'],[/^password: (\d+) to 128/,(m,a)=>'密码 '+a+'–128 位'],[/^password must be at least 8/,'密码至少 8 位'],
 [/^invite code is wrong, used up or expired/,'邀请码不对、已用完或已过期'],[/^the person who invited you can no longer invite/,'邀请你的人现在不能再邀请了，这个邀请码作废'],
 [/^the inviter's quota has run short/,'邀请人的额度不够了，这个邀请码作废'],[/^member invite codes are switched off/,'管理员已关闭会员邀请，这个邀请码作废'],[/^no such account/,'账号不存在'],[/^no such user/,'没有这个用户'],
 [/^no such server/,'没有这台服务器'],[/^unknown line/,'不支持的协议'],[/^already set up/,'已经完成初始化'],[/^bad setup link/,'设置链接无效或已过期'],
 [/^date must look like/,'日期格式不对，请填类似 2026-12-31'],[/^version must look like/,'版本号格式不对，请填类似 1.2.3'],
 [/^download link must start with/,'下载链接必须以 http:// 或 https:// 开头'],[/^masquerade must be/,'伪装地址必须是公开的 https:// 链接'],
 [/^cannot reach api\.telegram\.org/,'无法连接 api.telegram.org，请检查服务器网络'],
 [/^you already have a request waiting/,'你已经有一个申请在等批准了，请等管理员处理'],[/^no pending request/,'这条申请已经处理过了'],
 [/^This account now has unlimited data/,'这个账号已改为不限量。可拒绝申请，或设置流量上限后重试。'],
 [/^the account no longer exists/,'这个账号已经不存在'],[/^current password is wrong/,'当前密码不对'],
 [/^wrong (user)?name or password/,'用户名或密码错误'],[/^too many attempts/,'尝试太多次了，请 10 分钟后再试'],
 [/^not a vps2vpn join code/,'这不是 vps2vpn 的加入码'],[/^the join code is damaged/,'加入码不完整，请重新复制'],
 [/^that server is already added/,'这台服务器已经添加过了'],[/^that server was removed meanwhile/,'那台服务器刚被移除了，请再试一次'],[/^cannot reach that server: (.*)$/,(m,a)=>'无法连接那台服务器：'+a],
 [/^this server already belongs to main server "(.*)"/,(m,a)=>'那台服务器已经归主服务器「'+a+'」管理；要换主服务器，先在那台的面板上点「换新加入码」'],
 [/^invalid number/,'数字不对'],[/^invalid port|^port must be/,'端口必须是 1–65535'],[/^reset day must be 1-31/,'重置日必须是 1–31（0 = 不重置）'],[/^server reset day must be/,'服务器流量重置日必须是 1–31（小月没有这一天时按月底算）'],[/^unknown time zone/,'时区不认识（例如 UTC+8）'],
 [/^turn on at least one protocol/,'至少要开一种协议'],[/^Hysteria 2 and TUIC need different/,'Hysteria 2 和 TUIC 不能用同一个 UDP 端口'],
 [/^TCP (\d+) is used inside the server/,(m,a)=>'TCP '+a+' 端口是服务器内部用的（代理程序的本机接口），Reality 请换一个端口'],
 [/^TCP 80 is needed for free Let's Encrypt/,'TCP 80 端口要留给 Let\'s Encrypt 申请免费证书；Reality 请换一个端口，或把证书改成自签名'],
 [/must be outside the hopping range/,'这个端口不能落在端口跳跃范围里'],[/^the panel already uses that TCP port/,'面板已经占用了这个 TCP 端口'],
 [/^server address must be/,'服务器地址必须是 IP 或域名'],[/^invalid domain name/,'域名格式不对'],[/^invalid e-mail/,'邮箱格式不对'],
 [/^camouflage site must be/,'伪装网站必须是域名，比如 www.microsoft.com'],[/^restore failed: (.*)$/,(m,a)=>'恢复失败：'+a],
 [/^wrong 2FA code/,'验证码不对（看看手机时间准不准）'],[/^bad secret/,'密钥不对，请重新开启'],[/^device limit must be/,'设备上限必须是 0–100'],
 [/^a domain is set, so the server address is the domain/,'已经填了域名，服务器地址就是这个域名；想改用 IP，先把域名清空'],
 [/^the domain was cleared/,'域名已清空，请在「服务器地址」里填这台服务器的 IP'],
 [/^too long for a QR code/,'内容过长，无法生成二维码，请直接复制链接'],[/^this account has no traffic limit/,'你的账号不限流量，无需申请'],
 [/^managed by the main server/,'这个账号由主服务器管理，请到主服务器的面板上改'],
 [/^(speed limit|slow-down speed) must be 0-(\d+) Mbps/,(m,a,b)=>(a==='speed limit'?'限速':'降速后的速度')+'必须是 0–'+b+' Mbps'],
 [/^traffic rate must be/,'流量倍率必须是 0–100'],[/^update interval must be a whole number/,'更新间隔必须是整数小时'],
 [/^update interval must be 1-168/,'更新间隔必须是 1–168 小时'],[/^support link must start with/,'联系方式链接必须以 http://、https:// 或 tg:// 开头，一行，不能有空格'],
 [/^certificate renewal already in progress/,'证书正在续期，请稍等再试'],[/^disable existing 2FA before enrolling again/,'已经开着两步验证；要重新绑定，先关掉它'],
 [/^(login|sign-in) settings changed|^account credentials changed/,'设置刚被改过，请刷新页面再试一次'],
 [/^cannot resolve server address(?:: (.*))?$/,(m,a)=>'找不到这个服务器地址'+(a?'：'+a:'')+'（检查域名是否写对、是否已解析）'],
 [/^too many IDs/,'一次最多选 2000 个'],[/^expire_at is out of supported range/,'到期日期超出范围'],[/^text required/,'请填写内容'],
 [/^days must be/,'天数必须是 0–3650'],[/^prefix and a count/,'请填写名字前缀，数量 1–200'],[/^not a domain: (.*)$/,(m,a)=>'不是域名：'+a],
 [/^at most (\d+) domains/,(m,a)=>'每个列表最多 '+a+' 个域名'],[/^unknown action/,'不支持的操作'],
 [/^state must be ok, maintenance or congested/,'状态只能是正常、维护中或拥堵'],
 [/^until: expected/,'恢复时间的格式不对'],[/^until: that local time does not exist/,'这个时间因为夏令时调整并不存在，请换一个时间'],[/^until must be in the future/,'恢复时间要在现在之后、一年以内'],[/^note must be text/,'说明要填文字'],
 [/^too many reports, wait a moment/,'发送过于频繁，请 2 分钟后再试'],[/^too many reports today/,'今天已发送 5 条，请明天再试'],
 [/^feedback is turned off/,'管理员未开启反馈功能'],[/^devices are turned off/,'管理员未开启设备管理'],[/^no such device/,'没有这台设备'],
 [/^too many new links, wait an hour/,'1 小时内更换链接次数过多，请稍后再试'],[/^no such feedback/,'这条反馈已不存在'],[/^answer: at most/,'回复最多 500 字'],[/^text: at most/,'最多 1000 个字'],
 // a joined server's sync error (cluster.py), shown on its row
 [/^certificate changed and is not publicly trusted/,'这台服务器的证书变了，而且不是公开信任的证书。为安全起见已停止同步：请移除它，再用新的加入码重新添加。'],
 [/^certificate does not match/,'这台服务器的证书和添加时不一致。请移除它，再用新的加入码重新添加。'],
 [/^cannot resolve node|^node has no DNS answers/,'解析不了这台服务器的域名，请检查域名解析'],
 [/^node DNS (returned an invalid|resolved to a non-public) address/,'这台服务器的域名解析到了无效地址或内网地址'],
 [/^node has no reachable public address/,'无法连接这台服务器的公网地址'],
 [/^node sync refused: (.*)$/,(m,a)=>'这台服务器拒绝了同步：'+errText(a)],
 [/^node sync response is too large/,'这台服务器返回的数据太大（超过 8 MiB），已停止同步。请把两台都升级到最新版；仍然这样请检查那台服务器'],
 [/^node sync response (is not an object|is not valid JSON|has (invalid|unsafe) )/,'这台服务器返回的数据格式不对，可能两边版本不一致：请把两台都升级到最新版'],
 [/^node answered (\d+): (.*)$/,(m,a,b)=>'这台服务器返回错误 '+a+'：'+errText(b)],
 [/^invalid node port|^node URL has no host/,'这台服务器的地址不对，请移除后重新添加'],
 [/^(TimeoutError|timeout|socket\.timeout|ReadTimeout)\b|timed out/,'连接这台服务器超时'],
 [/^ConnectionRefusedError/,'这台服务器拒绝连接：面板可能没在运行，或端口被防火墙挡住'],
 [/^(ConnectionResetError|ConnectionAbortedError|RemoteDisconnected|IncompleteRead)/,'连接中途断开了'],
 [/^(SSLError|SSLCertVerificationError|SSLEOFError)/,'和这台服务器的加密连接没有建立起来'],
 [/^(URLError|OSError|gaierror|HTTPException)/,'无法连接这台服务器'],
 [/^cannot reach that server: (.*)$/,(m,a)=>'无法连接这台服务器：'+errText(a)],
 [/^that server is already added/,'这台服务器已经添加过了'],[/^that server was removed meanwhile/,'那台服务器刚被移除了，请再试一次'],
 [/^not a vps2vpn join code/,'这不是 vps2vpn 的加入码'],[/^the join code is damaged/,'加入码不完整，请重新复制'],
 [/^server address must be a public IP or domain/,'服务器地址必须是公网 IP 或域名'],
 [/^remote UUID conflicts with a local account/,'子服务器上有账号和主服务器的账号冲突'],
 [/^(node sync requires a complete user list|node sync has too many users|invalid main-server identity|malformed node sync user|duplicate or invalid remote|invalid remote )/,'主服务器发来的数据格式不对，可能两边版本不一致：请把两台都升级到最新版'],
 [/^certificate for the new address could not be written/,'新地址的证书写入失败，设置没有保存，请看日志'],
 [/^internal error/,'服务器内部出错，请看日志'],[/^unknown endpoint/,'这个功能不可用（可能被管理员关掉了）'],[/^login required/,'请先登录']];
function errText(m){if(typeof KT==='undefined'||KT!==KT_ZH||!m)return m;for(const [re,f] of ERR_ZH){const x=String(m).match(re);if(x)return typeof f==='string'?f:f(...x);}return m;}
// a long server message: two lines with an ellipsis; a click (or Enter) shows all of it and, when it was
// translated, the server's own words under it. Hovering shows the original too.
function xdetail(text,orig,cls){orig=orig&&orig!==text?String(orig):'';const el=h('div',{class:'xdetail'+(cls?' '+cls:''),tabindex:'0',role:'button','aria-expanded':'false',title:orig||String(text)},h('span',null,text),orig?h('span',{class:'orig'},orig):null);
 const flip=()=>{el.classList.toggle('open');el.setAttribute('aria-expanded',String(el.classList.contains('open')));};el.onclick=flip;el.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();flip();}};return el;}
function toast(text,kind){if(kind==='err')text=errText(text);let box=$('toasts');if(!box){box=h('div',{id:'toasts','aria-live':'polite'});document.body.append(box);}const t=h('div',{class:'toast'+(kind==='err'?' err':''),role:'status'},text);let tm=0,closed=false;const ms=kind==='err'?8000:4500;const close=()=>{if(closed)return;closed=true;clearTimeout(tm);t.classList.add('out');setTimeout(()=>t.remove(),200);};const arm=d=>{clearTimeout(tm);tm=setTimeout(close,d);};t.onclick=close;t.addEventListener('pointerenter',()=>clearTimeout(tm));t.addEventListener('pointerleave',()=>{if(!closed)arm(1800);});box.append(t);arm(ms);while(box.children.length>4)box.firstChild.remove();}
function modal({title,text,input,value,type,confirm,danger,cancel,placeholder,multiline,maxlength,label,hint,min,max,required=true,readonly,onok}){return new Promise(res=>{
 const d=h('dialog',{class:'modal'}),f=h('form',{method:'dialog'});
 let field=null;
 if(input){
  const a={placeholder:placeholder||''};
  if(!label)a['aria-label']=placeholder||title||KT.confirm;
  if(maxlength>0)a.maxlength=String(maxlength);
  if(readonly)a.readonly=true;
  if(type==='number')Object.assign(a,{step:'any',min:min??0.001,max,required});
  field=multiline?h('textarea',a):h('input',Object.assign({type:type||'text',autocomplete:'off'},a));
  field.value=value??'';
 }
 const ok=h('button',{class:'btn '+(danger?'danger':'primary'),type:'submit'},confirm||KT.ok);const no=h('button',{class:'btn ghost',type:'button'},cancel||KT.cancel);
 const tip=text?h('p',{text}):null;
 const control=field&&label?h('label',{class:'field'},h('span',null,label),field,hint?h('em',null,hint):null):field;
 f.append(...[h('h3',{text:title||KT.confirm}),tip,control,h('div',{class:'acts'},no,ok)].filter(Boolean));d.append(f);document.body.append(d);
 let done=false;const finish=v=>{if(done)return;done=true;d.close();d.remove();res(v);};
 no.onclick=()=>finish(null);d.addEventListener('cancel',e=>{e.preventDefault();finish(null)});// onok runs inside the click itself and may keep the dialog open by returning what went wrong
 f.onsubmit=e=>{e.preventDefault();const bad=onok&&onok(field);if(bad){tip.textContent=bad;return;}finish(field?field.value:true)};d.showModal();(field||ok).focus();if(field&&field.select)field.select();});}
const confirmBox=(title,text,o)=>modal(Object.assign({title,text},o||{})).then(v=>v===true);
async function copyText(text,label,still=()=>true){
 if(!still())return;
 const s=String(text??''),done=()=>toast(KT.copied.replace(/ · $/,'')+(label?' · '+label:''));
 let ok=false;try{await navigator.clipboard.writeText(s);ok=true;}catch{/* missing on plain HTTP, refused by some in-app browsers */}
 if(!still())return;      // signed out while the browser was deciding: never bring the old text back
 if(ok||copySelected(s))return done();
 const v=await modal({title:KT.manual,text:KT.manual_tip,input:true,readonly:true,value:s,multiline:s.includes('\n'),confirm:KT.copy,onok:f=>copyField(f)?'':KT.manual_no});
 if(v!=null&&still())done();}
function copyField(f){f.focus({preventScroll:true});f.select();f.setSelectionRange(0,f.value.length);try{return document.execCommand('copy');}catch{return false;}}
// The old copy command needs no HTTPS. Its field goes into the open dialog, if any: the rest of the page is inert then.
function copySelected(s){const had=document.activeElement,box=[...document.querySelectorAll('dialog[open]')].pop()||document.body;
 const f=h('textarea',{class:'copy-src',readonly:true,tabindex:'-1'});f.value=s;box.append(f);const ok=copyField(f);f.remove();if(had&&had.focus)had.focus({preventScroll:true});return ok;}

/* Links that open an app (clash://, shadowrocket://) do nothing visible when it is not installed, and the page
   cannot ask. So: click handler for the block that holds them; if the page is still in front two seconds later,
   it says so under the buttons and offers the subscription link. It goes away if the app did open after all. */
function appLinks(copy){let note=null,timer=0;
 const clear=()=>{clearTimeout(timer);if(note)note.remove();note=null;removeEventListener('blur',clear);document.removeEventListener('visibilitychange',gone);};
 const gone=()=>{if(document.hidden)clear();};
 return e=>{const a=e.target.closest&&e.target.closest('a[href]');if(!a||/^(https?|blob|data):/.test(a.protocol))return;clear();
  const ua=navigator.userAgent||'',wrong=a.protocol==='shadowrocket:'&&!/iPhone|iPad|iPod|Macintosh/i.test(ua);
  document.addEventListener('visibilitychange',gone);if(!/Mobile|Android|iPhone|iPad/i.test(ua))addEventListener('blur',clear);
  timer=setTimeout(()=>{note=h('div',{class:'alert info app-miss',role:'status'},h('div',null,h('p',null,wrong?KT.miss_sr:KT.miss),h('button',{class:'btn sm',type:'button',onclick:copy},icon('copy'),KT.miss_copy)));
   (a.closest('.import-grid,.act-grid')||a).after(note);if(note.scrollIntoView)note.scrollIntoView({block:'nearest'});},wrong?300:2000);};}

// The feedback API counts Unicode code points. Native maxlength silently cuts pasted
// text at a UTF-16 boundary, so keep the full draft and gate the action instead.
function feedbackLimit(area, send, max, edited) {
  const count = h('small', {class: 'muted', style: 'display:block;text-align:end;font-variant-numeric:tabular-nums'});
  let busy = false;
  const update = () => {
    const len = Array.from(area.value.trim()).length, extra = len - max;
    const hint = extra > 0 ? (L === 'zh' ? '请删减 ' + extra + ' 个字' : 'Remove ' + extra + (extra === 1 ? ' character' : ' characters')) : '';
    count.textContent = (hint ? hint + ' · ' : '') + len + ' / ' + max;
    count.className = extra > 0 ? 'alert bad' : 'muted';
    area.ariaInvalid = String(extra > 0);
    area.ariaDescription = count.textContent;
    send.disabled = busy || !len || extra > 0;
    return !send.disabled;
  };
  area.oninput = () => { update(); if (edited) edited(area.value); };
  update();
  return {count, update, setBusy(value) { busy = value; update(); }};
}

/* ---------- animation loop ---------- */
const Ticker={items:new Set(),running:false,
 add(o){this.items.add(o);this.start();return o;},remove(o){this.items.delete(o);},
 dirtyAll(){for(const o of this.items)o.dirty=true;this.start();},
 start(){if(this.running)return;this.running=true;requestAnimationFrame(t=>this.frame(t));},
 frame(t){if(document.hidden){this.running=false;return;}let again=false;for(const o of this.items){if(o.el&&!o.el.isConnected){if(o.destroy)o.destroy();this.items.delete(o);continue;}if(o.el&&o.el.offsetParent===null&&o.el.getClientRects().length===0)continue;if(o.tick(t))again=true;}
  if(again)requestAnimationFrame(x=>this.frame(x));else this.running=false;}};
document.addEventListener('visibilitychange',()=>{if(!document.hidden)Ticker.dirtyAll();});

/* Number that glides to its new value instead of jumping. */
class Tween{constructor(el,format){this.el=el;this.format=format||(v=>String(Math.round(v)));this.from=0;this.to=null;this.v=null;this.t0=0;this.dur=700;Ticker.add(this);}
 set(v){if(v==null||!isFinite(v)){this.to=null;this.v=null;this.el.textContent=this.format(null);return;}if(this.v==null){this.v=this.to=v;this.el.textContent=this.format(v);return;}this.from=this.v;this.to=v;this.t0=performance.now();Ticker.start();}
 tick(t){if(this.to==null||this.v===this.to)return false;const k=Math.min(1,(t-this.t0)/this.dur),e=1-Math.pow(1-k,3);this.v=k>=1?this.to:this.from+(this.to-this.from)*e;this.el.textContent=this.format(this.v);return k<1;}}

/* The brand seal without an uploaded logo: the one character the owner chose (Settings, or setup), else V. */
function sealText(c){const x=Array.from(String(c||'').trim())[0];return x?x.toUpperCase():'V';}
function measureCanvas(cv,rect){const r=rect||cv.getBoundingClientRect(),sz={w:r.width,h:r.height};if(sz.w>0&&sz.h>0)cv._sz=sz;return sz;}
function setupCanvas(cv){const r=(cv._sz&&cv._sz.w>0&&cv._sz.h>0)?cv._sz:measureCanvas(cv),dpr=Math.min(2,window.devicePixelRatio||1);const w=Math.max(1,Math.round(r.w*dpr)),hh=Math.max(1,Math.round(r.h*dpr));if(cv.width!==w||cv.height!==hh){cv.width=w;cv.height=hh;}const ctx=cv.getContext('2d');ctx.setTransform(dpr,0,0,dpr,0,0);return {ctx,w:r.w,h:r.h};}
if(typeof window!=='undefined')window.addEventListener('resize',()=>{for(const c of document.querySelectorAll('canvas'))c._sz=null;Ticker.dirtyAll();});
function niceStep(max,count){const raw=max/count,mag=Math.pow(10,Math.floor(Math.log10(raw||1))),n=raw/mag;return (n<=1?1:n<=2?2:n<=2.5?2.5:n<=5?5:10)*mag;}
/* Sizes are binary (1 GB = 1024^3 B): a step that is round in bytes reads "9.31 GB". Round it in the unit shown. */
function niceBytesStep(max,count){let u=1;while(max/u>=1024&&u<1099511627776)u*=1024;return Math.max(1,niceStep(max/u,count)*u);}
const trimZeros=s=>s.replace(/(\.\d*?)0+(?=\D|$)/,'$1').replace(/\.(?=\D|$)/,'');
function pointerX(cv,e){if(e&&e.clientX!=null&&cv&&cv.getBoundingClientRect){const r=cv.getBoundingClientRect();if(r&&r.left!=null)return e.clientX-r.left;}return e&&e.offsetX!=null?e.offsetX:0;}
/* Monotone cubic through points in screen space: smooth, never overshoots. */
function monotoneSlopes(p){const n=p.length,m=new Array(n).fill(0);if(n<2)return m;
 const d=[];for(let i=0;i<n-1;i++)d.push((p[i+1][1]-p[i][1])/((p[i+1][0]-p[i][0])||1e-6));
 if(n===2){m[0]=m[1]=d[0];return m;}
 m[0]=d[0];m[n-1]=d[n-2];for(let i=1;i<n-1;i++)m[i]=d[i-1]*d[i]<=0?0:(d[i-1]+d[i])/2;
 for(let i=0;i<n-1;i++){if(d[i]===0){m[i]=m[i+1]=0;continue;}const a=m[i]/d[i],b=m[i+1]/d[i],s=a*a+b*b;if(s>9){const k=3/Math.sqrt(s);m[i]=k*a*d[i];m[i+1]=k*b*d[i];}}
 return m;}
function traceMonotone(ctx,p,move,preM){const n=p.length;if(!n)return;if(move)ctx.moveTo(p[0][0],p[0][1]);else ctx.lineTo(p[0][0],p[0][1]);if(n<3){for(let i=1;i<n;i++)ctx.lineTo(p[i][0],p[i][1]);return;}
 const m=preM||monotoneSlopes(p);
 for(let i=0;i<n-1;i++){const hx=(p[i+1][0]-p[i][0])/3;ctx.bezierCurveTo(p[i][0]+hx,p[i][1]+hx*m[i],p[i+1][0]-hx,p[i+1][1]-hx*m[i+1],p[i+1][0],p[i+1][1]);}}
function evalMonotoneX(p,m,x){const n=p.length;if(!n)return null;if(n===1)return p[0][1];
 if(x<=p[0][0])return p[0][1];if(x>=p[n-1][0])return p[n-1][1];
 let lo=0,hi=n-2;while(lo<hi){const mid=(lo+hi+1)>>1;if(p[mid][0]<=x)lo=mid;else hi=mid-1;}
 const x0=p[lo][0],x1=p[lo+1][0],y0=p[lo][1],y1=p[lo+1][1],dx=x1-x0;
 if(dx<=1e-6)return y0;const u=(x-x0)/dx;if(n===2||!m)return y0+(y1-y0)*u;
 const u2=u*u,u3=u2*u;return (2*u3-3*u2+1)*y0+(u3-2*u2+u)*dx*m[lo]+(-2*u3+3*u2)*y1+(u3-u2)*dx*m[lo+1];}

/* Server clock estimate so the live window lines up with sample timestamps. */
const Clock={offset:null,seen(serverT){const o=serverT-Date.now()/1000;if(this.offset==null||Math.abs(o-this.offset)>5)this.offset=o;else this.offset+=0.25*(o-this.offset);},now(){return Date.now()/1000+(this.offset||0);}};
const _rmQ=typeof window!=='undefined'&&window.matchMedia?window.matchMedia('(prefers-reduced-motion: reduce)'):null;
const isReducedMotion=()=>!!(_rmQ&&_rmQ.matches);
function drawAmbientWaves(cv,tm,lanes,dots){if(!cv._wave){cv._wave={pts:Array.from({length:41},()=>[0,0]),last:-1e9};}const st=cv._wave,rm=isReducedMotion();if(!rm&&tm-st.last<42)return true;st.last=tm;
 const {ctx,w,h:hh}=setupCanvas(cv);ctx.clearRect(0,0,w,hh);const pts=st.pts;
 for(let k=0;k<lanes.length;k++){const [c,y0]=lanes[k];for(let i=0;i<=40;i++){pts[i][0]=i/40*w;pts[i][1]=hh*y0+Math.sin(i/6+k*2)*hh*.05;}
  ctx.strokeStyle=alpha(c,.34);ctx.lineWidth=2;ctx.beginPath();traceMonotone(ctx,pts,true);ctx.stroke();
  for(let j=0;j<dots;j++){const p=((tm/9000+j/dots+k*(dots>1?.13:.3))%1),i=Math.floor(p*40),f=p*40-i,a=pts[i],b=pts[Math.min(40,i+1)];
   const x=a[0]+(b[0]-a[0])*f,y=a[1]+(b[1]-a[1])*f,g=ctx.createRadialGradient(x,y,0,x,y,14);
   g.addColorStop(0,alpha(c,.88));g.addColorStop(1,alpha(c,0));ctx.fillStyle=g;ctx.beginPath();ctx.arc(x,y,14,0,7);ctx.fill();}}
 return !rm;}

/* Streaming chart: the time axis glides continuously; rendering trails real time by
   ~1.5 sample intervals so the newest segment is always already known (no jumps). */
class LiveChart{
 constructor(el,o){this.el=el;this.o=Object.assign({span:180,delay:7.5,gap:75,axis:true,series:[{key:'down',color:'down',fill:true,alpha:.28},{key:'up',color:'up',fill:true,alpha:.13}],min:0.05,pad:[12,10,20,8],head:true},o||{});
  this.cv=h('canvas');el.append(this.cv);this.pts=[];this.ymax=null;this.last=0;this._lastDraw=0;this.dirty=true;
  if(this.o.tooltip!==false&&this.o.axis){this.tip=h('div',{class:'tip hide'});el.append(this.tip);
   const onMove=e=>{this.hover=pointerX(this.cv,e);this.dirty=true;Ticker.start();};
   const onLeave=()=>{this.hover=null;this.tip.classList.add('hide');this.dirty=true;Ticker.start();};
   el.addEventListener('pointermove',onMove);el.addEventListener('pointerleave',onLeave);el.addEventListener('pointercancel',onLeave);}
  this.ro=new ResizeObserver(es=>{if(es&&es[0])measureCanvas(this.cv,es[0].contentRect);else this.cv._sz=null;this.dirty=true;Ticker.start();});this.ro.observe(el);Ticker.add(this);}
 destroy(){if(this.ro){this.ro.disconnect();this.ro=null;}Ticker.remove(this);}
 push(points){let needSort=false;for(const p of points){const t=+p.t;if(!isFinite(t))continue;const n=this.pts.length,tail=n?this.pts[n-1]:null;if(tail&&t>=tail.t+1){this.pts.push(p);continue;}if(tail&&Math.abs(tail.t-t)<1){this.pts[n-1]=p;continue;}const i=this.pts.findIndex(q=>Math.abs(q.t-t)<1);if(i>=0){this.pts[i]=p;}else{this.pts.push(p);needSort=true;}}if(needSort)this.pts.sort((a,b)=>a.t-b.t);const cut=Clock.now()-this.o.span-this.o.delay-60;while(this.pts.length>2&&this.pts[1].t<cut)this.pts.shift();this.dirty=true;Ticker.start();}
 reset(){this.pts=[];this.ymax=null;this.dirty=true;}
 tick(t){const rm=isReducedMotion();const live=!rm&&this.pts.length>1;if(!this.dirty){if(!live)return false;if(this.hover==null&&t-this._lastDraw<48)return true;}this.dirty=false;this._lastDraw=t;this.draw(t);return live;}
 draw(t){const P=Palette.v,{ctx,w,h}=setupCanvas(this.cv),[pt,pr,pb,pl]=this.o.pad,plotW=Math.max(1,w-pl-pr),plotH=Math.max(1,h-pt-pb);ctx.clearRect(0,0,w,h);
  const right=Clock.now()-this.o.delay,left=right-this.o.span;const X=tt=>pl+plotW*(tt-left)/(right-left);
  const vis=this.pts.filter((p,i,a)=>(p.t>=left&&p.t<=right)||(a[i+1]&&a[i+1].t>=left&&p.t<left)||(a[i-1]&&a[i-1].t<=right&&p.t>right));
  let target=this.o.min;for(const p of vis)for(const s of this.o.series)target=Math.max(target,p[s.key]||0);target*=1.18;
  const dt=this.lastT?Math.min(.1,(t-this.lastT)/1000):0;this.lastT=t;/* Y axis follows the traffic in view: up fast when it jumps, back down gently once the peak scrolls out. */
  this.ymax=this.ymax==null?target:this.ymax+(target-this.ymax)*Math.min(1,dt*(target>this.ymax?8:2.5));
  const Y=v=>pt+plotH*(1-Math.max(0,v)/this.ymax),VofY=y=>Math.max(0,(1-(y-pt)/plotH)*this.ymax);
  const yl=[];if(this.o.axis){const step=niceStep(this.ymax,3);ctx.font='10.5px '+Palette.mono;ctx.textBaseline='bottom';
   for(let v=step;v<this.ymax*.98;v+=step){const y=Math.round(Y(v))+.5;ctx.strokeStyle=alpha(P.line||'#888',.75);ctx.setLineDash([3,5]);ctx.beginPath();ctx.moveTo(pl,y);ctx.lineTo(w-pr,y);ctx.stroke();ctx.setLineDash([]);yl.push([trimZeros(fmt.mbps(v))+' Mbps',pl+2,y-3]);}
   ctx.strokeStyle=alpha(P.line||'#888',.95);ctx.beginPath();ctx.moveTo(pl,h-pb+.5);ctx.lineTo(w-pr,h-pb+.5);ctx.stroke();
   ctx.fillStyle=P.muted;ctx.textBaseline='top';const mins=Math.round(this.o.span/60),ticks=mins>=3&&mins%3===0?3:2;
   for(let i=0;i<=ticks;i++){const px=pl+plotW*i/ticks,ago=Math.round(this.o.span*(1-i/ticks)/60*10)/10;
    ctx.textAlign=i===0?'left':i===ticks?'right':'center';ctx.fillText(i===ticks?KT.now:ago+KT.min_ago,px,h-pb+5);}
   ctx.textAlign='left';}
  const segs=[];for(const p of vis){const cur=segs[segs.length-1];if(!cur||p.t-cur[cur.length-1].t>this.o.gap)segs.push([p]);else cur.push(p);}
  const curves=new Map();
  ctx.save();ctx.beginPath();ctx.rect(pl,pt-4,plotW,plotH+6);ctx.clip();ctx.lineCap='round';ctx.lineJoin='round';
  for(const s of [...this.o.series].reverse()){const col=P[s.color]||s.color,list=[];
   for(const seg of segs){if(seg.length<2)continue;const pts=seg.map(p=>[X(p.t),Y(p[s.key]||0)]),m=monotoneSlopes(pts);list.push({pts,m,t0:seg[0].t,t1:seg[seg.length-1].t});
    if(s.fill){const a0=s.alpha!=null?s.alpha:.28,g=ctx.createLinearGradient(0,pt,0,h-pb);g.addColorStop(0,alpha(col,a0));g.addColorStop(.7,alpha(col,a0*.22));g.addColorStop(1,alpha(col,0));
     ctx.beginPath();traceMonotone(ctx,pts,true,m);ctx.lineTo(pts[pts.length-1][0],h-pb);ctx.lineTo(pts[0][0],h-pb);ctx.closePath();ctx.fillStyle=g;ctx.fill();}
    ctx.beginPath();traceMonotone(ctx,pts,true,m);ctx.strokeStyle=col;ctx.lineWidth=s===this.o.series[0]?2.2:1.75;ctx.stroke();}
   curves.set(s.key,list);}
  ctx.restore();ctx.font='10.5px '+Palette.mono;axisLabels(ctx,P,yl);
  const primary=this.o.series[0],pList=curves.get(primary.key)||[];
  if(this.o.head&&pList.length){const col=P[primary.color]||primary.color,lastSeg=pList[pList.length-1],pLast=lastSeg.pts[lastSeg.pts.length-1];
   const hx=Math.min(X(right),pLast[0]);if(hx>=pl&&hx<=w-pr){const hy=evalMonotoneX(lastSeg.pts,lastSeg.m,hx);
    if(hy!=null){const pulse=(Math.sin(t/320)+1)/2;ctx.fillStyle=alpha(col,.18+.14*pulse);ctx.beginPath();ctx.arc(hx,hy,6.5+3*pulse,0,7);ctx.fill();
     ctx.fillStyle=P.panel||P.bg||'#10161e';ctx.beginPath();ctx.arc(hx,hy,4.4,0,7);ctx.fill();
     ctx.fillStyle=col;ctx.beginPath();ctx.arc(hx,hy,2.9,0,7);ctx.fill();}}}
  if(this.tip){if(this.hover!=null&&vis.length){const rawX=Math.max(pl,Math.min(w-pr,this.hover));
    let hx=rawX,hitSeg=null;
    if(pList.length){for(const sg of pList){const x0=Math.max(pl,sg.pts[0][0]),x1=Math.min(w-pr,sg.pts[sg.pts.length-1][0]);if(rawX>=x0&&rawX<=x1){hitSeg=sg;break;}}
     if(!hitSeg){let bestD=1e9;for(const sg of pList){const x0=Math.max(pl,sg.pts[0][0]),x1=Math.min(w-pr,sg.pts[sg.pts.length-1][0]);if(x1<pl||x0>w-pr)continue;const cx=rawX<x0?x0:x1,dd=Math.abs(rawX-cx);if(dd<bestD){bestD=dd;hx=cx;hitSeg=sg;}}}}
    if(hitSeg){const tt=left+(hx-pl)/plotW*(right-left);
     const cg=ctx.createLinearGradient(0,pt,0,h-pb);cg.addColorStop(0,alpha(P.text,.08));cg.addColorStop(.5,alpha(P.text,.35));cg.addColorStop(1,alpha(P.text,.12));
     ctx.strokeStyle=cg;ctx.lineWidth=1;ctx.beginPath();ctx.moveTo(hx+.5,pt);ctx.lineTo(hx+.5,h-pb);ctx.stroke();
     const vals={};let topY=h-pb;
     for(const s of this.o.series){const list=curves.get(s.key)||[],sg=list.find(q=>q.t0===hitSeg.t0&&q.t1===hitSeg.t1)||hitSeg;
      const py=evalMonotoneX(sg.pts,sg.m,hx);if(py!=null){vals[s.key]=VofY(py);topY=Math.min(topY,py);const col=P[s.color]||s.color;
       ctx.fillStyle=alpha(col,.24);ctx.beginPath();ctx.arc(hx,py,7,0,7);ctx.fill();
       ctx.fillStyle=P.panel||P.bg||'#10161e';ctx.beginPath();ctx.arc(hx,py,4.6,0,7);ctx.fill();
       ctx.fillStyle=col;ctx.beginPath();ctx.arc(hx,py,3,0,7);ctx.fill();}}
     const timeStr=new Date((tt-(Clock.offset||0))*1000).toLocaleTimeString(KT.locale,{hour12:false});
     if(typeof setTipRows==='function'&&this.tip.replaceChildren){setTipRows(this.tip,timeStr,[
       {c:P.down||'#0b9e86',l:KT===KT_ZH?'下行':'Down',v:fmt.mbps(vals.down||0)+' Mbps'},
       {c:P.up||'#d4860f',l:KT===KT_ZH?'上行':'Up',v:fmt.mbps(vals.up||0)+' Mbps'}]);
     }else{this.tip.textContent=timeStr+(KT===KT_ZH?'　':'  ')+'↓ '+fmt.mbps(vals.down||0)+'  ↑ '+fmt.mbps(vals.up||0)+' Mbps';}
     placeTip(this.tip,hx,Math.max(pt+24,topY),w,h);
    }else this.tip.classList.add('hide');}else this.tip.classList.add('hide');}}}

/* One device row, the same in the member center and the admin panel: the name (cut with an ellipsis, the full
   name on hover), then two fixed lines - platform · version · IP, and "last seen" with the date (never split; the
   relative time is its hover text) - with status and buttons on the right. A device without a name is called by
   its platform, so the platform is not repeated below it. */
const PLATFORM_NAMES={windows:'Windows',macos:'macOS',android:'Android',ios:'iOS',linux:'Linux'};
function deviceRow(x,seenLabel,acts){const pf=PLATFORM_NAMES[x.platform]||x.platform,name=x.name||pf;
 const info=[x.name?pf:'',x.version,x.ip].filter(Boolean).join(' · ');
 return h('div',{class:'tl-row dv-row'},h('div',{class:'dv-main'},h('b',{class:'dv-name',title:name},name),
  info?h('span',{class:'muted dv-meta'},info):null,
  x.last_seen?h('span',{class:'muted dv-meta nw',title:fmt.ago(x.last_seen)},seenLabel+' '+fmt.time(x.last_seen)):null),
  h('span',{class:'tl-acts'},...acts));}
/* history entries from the API -> chart points in Mbps */
const toPoints=hist=>(hist||[]).map(x=>({t:x.at,down:x.download_bps*8/1e6,up:x.upload_bps*8/1e6}));

/* N consecutive YYYY-MM-DD days ending at `today` (server host-local day, falling back to browser day);
   uses UTC calendar math so browser DST transitions never skip or repeat a day. */
function dayWindow(today,n=30){
 const m=/^(\d{4})-(\d{2})-(\d{2})$/.exec(today||'');
 let base=null;
 if(m){const d=new Date(Date.UTC(+m[1],+m[2]-1,+m[3]));if(d.getUTCFullYear()===+m[1]&&d.getUTCMonth()===+m[2]-1&&d.getUTCDate()===+m[3])base=d;}
 if(!base){const d=new Date();base=new Date(Date.UTC(d.getFullYear(),d.getMonth(),d.getDate()));}
 const out=[];for(let i=n-1;i>=0;i--)out.push(new Date(base.getTime()-i*864e5).toISOString().slice(0,10));return out;
}

/* Day-by-day stacked bars (download + upload), with hover tooltip. */
class DayBars{
 constructor(el,o){this.el=el;this.o=Object.assign({pad:[12,6,22,6],days:null},o||{});this.cv=h('canvas');this.tip=h('div',{class:'tip hide'});el.append(this.cv,this.tip);this.data=[];this.hover=null;this.grow=0;this.dirty=true;this._sig='';
  const onMove=e=>{this.hover=pointerX(this.cv,e);this.dirty=true;Ticker.start();};
  const onLeave=()=>{this.hover=null;this.tip.classList.add('hide');this.dirty=true;Ticker.start();};
  el.addEventListener('pointermove',onMove);el.addEventListener('pointerleave',onLeave);el.addEventListener('pointercancel',onLeave);
  this.ro=new ResizeObserver(es=>{if(es&&es[0])measureCanvas(this.cv,es[0].contentRect);else this.cv._sz=null;this.dirty=true;Ticker.start();});this.ro.observe(el);Ticker.add(this);}
 destroy(){if(this.ro){this.ro.disconnect();this.ro=null;}Ticker.remove(this);}
 set(rows,days){const r=rows||[],d=days||null,sig=JSON.stringify([r,d]);if(sig===this._sig)return;this._sig=sig;this.data=r;this.days=d;this.t0=performance.now();this.dirty=true;Ticker.start();}
 tick(t){const k=this.t0?Math.min(1,(t-this.t0)/700):1;if(!this.dirty&&k>=1)return false;this.dirty=false;this.draw(1-Math.pow(1-k,3));return k<1;}
 draw(k){const P=Palette.v,{ctx,w,h}=setupCanvas(this.cv),[pt,pr,pb,pad]=this.o.pad;ctx.clearRect(0,0,w,h);let rows=this.data;if(this.days){const byDay=new Map();for(const r of this.data)byDay.set(r.day,r);rows=this.days.map(d=>byDay.get(d)||{day:d,upload:0,download:0});}
  if(!rows.length){ctx.fillStyle=P.muted;ctx.font='12px sans-serif';ctx.textAlign='center';ctx.fillText(KT.no_usage,w/2,h/2);ctx.textAlign='left';return;}
  const max=Math.max(1,...rows.map(r=>r.upload+r.download))*1.1,n=rows.length,step=niceBytesStep(max,3),marks=[];
  for(let v=step;v<max*.96;v+=step)marks.push([v,trimZeros(fmt.bytes(v))]);
  // the values stand in their own column, left of the first bar
  ctx.font='10px '+Palette.mono;const pl=pad+(marks.length?Math.ceil(Math.max(...marks.map(m=>ctx.measureText(m[1]).width)))+8:0);
  const slot=(w-pl-pr)/n,bw=Math.max(2,Math.min(26,slot*.62));ctx.textBaseline='middle';ctx.textAlign='left';
  for(const [v,label] of marks){const gy=Math.round(h-pb-(h-pt-pb)*v/max)+.5;ctx.strokeStyle=alpha(P.line||'#888',.8);ctx.setLineDash([3,5]);ctx.beginPath();ctx.moveTo(pl,gy);ctx.lineTo(w-pr,gy);ctx.stroke();ctx.setLineDash([]);ctx.fillStyle=P.muted;ctx.fillText(label,pad,gy);}
  ctx.strokeStyle=P.line;ctx.beginPath();ctx.moveTo(pl,h-pb+.5);ctx.lineTo(w-pr,h-pb+.5);ctx.stroke();
  let hi=-1;if(this.hover!=null)hi=Math.max(0,Math.min(n-1,Math.floor((this.hover-pl)/slot)));
  if(hi>=0){ctx.fillStyle=alpha(P.text||'#888',.055);rr(ctx,pl+slot*hi+1,pt,Math.max(2,slot-2),h-pt-pb,6);}
  const gd=ctx.createLinearGradient(0,pt,0,h-pb);gd.addColorStop(0,P.down);gd.addColorStop(1,alpha(P.down,.72));
  const gu=ctx.createLinearGradient(0,pt,0,h-pb);gu.addColorStop(0,P.up);gu.addColorStop(1,alpha(P.up,.76));
  rows.forEach((r,i)=>{const x=pl+slot*i+(slot-bw)/2,H=h-pt-pb,dh=H*r.download/max*k,uh=H*r.upload/max*k,y0=h-pb;const dim=hi>=0&&hi!==i;
   ctx.globalAlpha=dim?.35:1;ctx.fillStyle=gd;rr(ctx,x,y0-dh,bw,dh,uh>1?0:3);ctx.fillStyle=gu;rr(ctx,x,y0-dh-uh,bw,uh,3);ctx.globalAlpha=1;});
  ctx.fillStyle=P.muted;ctx.font='10.5px '+Palette.mono;ctx.textBaseline='top';const every=Math.ceil(n/((w-pl)/52));rows.forEach((r,i)=>{if(i!==n-1&&(i%every||n-1-i<every))return;ctx.textAlign='center';const lb=r.day.slice(5).replace('-','/'),tw=ctx.measureText(lb).width/2;ctx.fillText(lb,Math.min(w-tw,Math.max(tw,pl+slot*(i+.5))),h-pb+5);});ctx.textAlign='left';
  if(hi>=0){const r=rows[hi],cx=pl+slot*(hi+.5),topY=Math.max(pt+24,h-pb-(h-pt-pb)*(r.upload+r.download)/max);
   if(typeof setTipRows==='function'&&this.tip.replaceChildren){setTipRows(this.tip,r.day+' · '+KT.total+' '+fmt.bytes(r.upload+r.download),[
     {c:P.down||'#0b9e86',l:KT===KT_ZH?'下行':'Down',v:fmt.bytes(r.download)},
     {c:P.up||'#d4860f',l:KT===KT_ZH?'上行':'Up',v:fmt.bytes(r.upload)}]);
   }else{this.tip.textContent=r.day+(KT===KT_ZH?'　':' · ')+KT.total+' '+fmt.bytes(r.upload+r.download)+'\n↓ '+fmt.bytes(r.download)+'  ↑ '+fmt.bytes(r.upload);}
   placeTip(this.tip,cx,topY,w,h);}}}
/* Y-axis values drawn last, with a halo in the card colour, so bars and lines never cover them. */
function axisLabels(ctx,P,list){if(!list.length)return;ctx.save();ctx.textAlign='left';ctx.textBaseline='bottom';ctx.lineJoin='round';ctx.lineWidth=4;ctx.strokeStyle=alpha(P.panel||P.bg||'#ffffff',.9);for(const [s,x,y] of list)ctx.strokeText(s,x,y);ctx.fillStyle=P.muted;for(const [s,x,y] of list)ctx.fillText(s,x,y);ctx.restore();}
function rr(ctx,x,y,w,h,r){if(h<=0)return;r=Math.min(r,h,w/2);ctx.beginPath();ctx.moveTo(x,y+h);ctx.lineTo(x,y+r);ctx.quadraticCurveTo(x,y,x+r,y);ctx.lineTo(x+w-r,y);ctx.quadraticCurveTo(x+w,y,x+w,y+r);ctx.lineTo(x+w,y+h);ctx.closePath();ctx.fill();}

/* Progress ring (canvas), animates between values. */
class Ring{constructor(el,o){this.el=el;this.o=Object.assign({width:12},o||{});this.cv=h('canvas');el.append(this.cv);this.v=0;this.to=0;this.from=0;this.t0=0;this.color='down';this.dirty=true;this.ro=new ResizeObserver(es=>{if(es&&es[0])measureCanvas(this.cv,es[0].contentRect);else this.cv._sz=null;this.dirty=true;Ticker.start();});this.ro.observe(el);Ticker.add(this);}
 destroy(){if(this.ro){this.ro.disconnect();this.ro=null;}Ticker.remove(this);}
 set(v,color){this.from=this.v;this.to=Math.max(0,Math.min(1,v));this.color=color||'down';this.t0=performance.now();this.dirty=true;Ticker.start();}
 tick(t){const k=Math.min(1,(t-this.t0)/900);if(!this.dirty&&k>=1)return false;this.dirty=false;this.v=this.from+(this.to-this.from)*(1-Math.pow(1-k,3));const P=Palette.v,{ctx,w,h}=setupCanvas(this.cv),r=Math.min(w,h)/2-this.o.width/2-2,cx=w/2,cy=h/2;ctx.clearRect(0,0,w,h);ctx.lineCap='round';ctx.lineWidth=this.o.width;ctx.strokeStyle=alpha(P['panel-3']||'#888',.85);ctx.beginPath();ctx.arc(cx,cy,r,0,7);ctx.stroke();
  if(this.v>0.001){const col=P[this.color]||this.color;const g=ctx.createConicGradient?ctx.createConicGradient(-Math.PI/2,cx,cy):null;if(g){g.addColorStop(0,alpha(col,.55));g.addColorStop(Math.max(.01,this.v),col);g.addColorStop(Math.min(1,this.v+.001),col);ctx.strokeStyle=g;}else ctx.strokeStyle=col;ctx.save();ctx.shadowColor=alpha(col,.36);ctx.shadowBlur=10;ctx.beginPath();ctx.arc(cx,cy,r,-Math.PI/2,-Math.PI/2+Math.PI*2*this.v);ctx.stroke();ctx.restore();}return k<1;}}

/* API helper */
function makeApi(base,csrf){return async function api(path,method,data){const opt={method:method||'GET',credentials:'same-origin',cache:'no-store',headers:{'X-CSRF-Token':csrf}};if(data!==undefined){opt.headers['Content-Type']='application/json';opt.body=JSON.stringify(data);}
 let r;try{r=await fetch(base+path,opt);}catch{throw Error(KT.net);}let j={};try{j=await r.json();}catch{}if(!r.ok){if(r.status===401){toast(KT.relogin,'err');setTimeout(()=>location.reload(),1200);}throw Error(j.error||(KT.failed+' ('+r.status+')'));}return j;};}

/* Real damped harmonic spring (iOS 26 k=380, zeta=0.76) sliding Liquid Glass pill for nav, segmented controls & mobile dock. */
const LiquidPill=(()=>{
 const K=380,C=2*0.76*Math.sqrt(K),list=new Set();
 function stepSpring(st,dt){
  const h=Math.min(.032,Math.max(.001,dt))/2;
  for(let n=0;n<2;n++){
   for(const k of ['x','y','w','h']){
    const vk='v'+k,tk='t'+k,a=K*(st[tk]-st[k])-C*st[vk];
    st[vk]+=a*h;st[k]+=st[vk]*h;
   }
  }
  const done=Math.abs(st.tx-st.x)<.25&&Math.abs(st.ty-st.y)<.25&&Math.abs(st.tw-st.w)<.25&&Math.abs(st.th-st.h)<.25
   &&(Math.abs(st.vx)+Math.abs(st.vy)+Math.abs(st.vw)+Math.abs(st.vh))<1;
  if(done){st.x=st.tx;st.y=st.ty;st.w=st.tw;st.h=st.th;st.vx=st.vy=st.vw=st.vh=0;}
  return !done;
 }
 function mount(el,sel){
  if(!el||el._lgPill)return el&&el._lgPill;
  const pill=h('span',{class:'lg-pill','aria-hidden':'true'});
  el.classList.add('has-lg-pill');el.prepend(pill);
  const st={x:0,y:0,w:0,h:0,vx:0,vy:0,vw:0,vh:0,tx:0,ty:0,tw:0,th:0,snapped:false,vis:false,lastT:0};
  const paint=(sx,sy)=>{
   pill.style.opacity=st.vis?'1':'0';
   pill.style.width=st.w.toFixed(1)+'px';pill.style.height=st.h.toFixed(1)+'px';
   pill.style.transform=`translate3d(${st.x.toFixed(2)}px,${st.y.toFixed(2)}px,0)`+(sx!==1||sy!==1?` scale(${sx.toFixed(4)},${sy.toFixed(4)})`:'');
  };
  const sync=(instant)=>{
   const a=el.querySelector(sel);
   if(!a||el.offsetWidth===0||el.offsetHeight===0||a.offsetWidth===0||a.offsetHeight===0){
    st.vis=false;st.snapped=false;pill.style.opacity='0';return false;
   }
   st.tx=a.offsetLeft;st.ty=a.offsetTop;st.tw=a.offsetWidth;st.th=a.offsetHeight;st.vis=true;
   if(instant||!st.snapped||isReducedMotion()){
    st.x=st.tx;st.y=st.ty;st.w=st.tw;st.h=st.th;st.vx=st.vy=st.vw=st.vh=0;st.snapped=true;st.lastT=0;paint(1,1);return false;
   }
   obj.dirty=true;Ticker.start();return true;
  };
  const obj={el,pill,st,dirty:false,sync,
   tick(t){
    if(!st.vis){st.lastT=0;return false;}
    if(!st.lastT)st.lastT=t-16;
    const dt=(t-st.lastT)/1000;st.lastT=t;
    const more=stepSpring(st,dt);
    const sx=more?1+Math.min(.09,Math.abs(st.vx)*.00014):1;
    const sy=more?1+Math.min(.07,Math.abs(st.vy)*.00014):1;
    paint(sx,sy);
    if(!more){st.lastT=0;this.dirty=false;}
    return more;
   },
   destroy(){if(mo)mo.disconnect();if(ro)ro.disconnect();list.delete(obj);Ticker.remove(obj);if(el._lgPill===obj)el._lgPill=null;}};
  const mo=typeof MutationObserver!=='undefined'?new MutationObserver(()=>sync(false)):null;
  if(mo)mo.observe(el,{subtree:true,attributes:true,attributeFilter:['aria-current','aria-pressed']});
  const ro=typeof ResizeObserver!=='undefined'?new ResizeObserver(()=>sync(true)):null;
  if(ro)ro.observe(el);
  el._lgPill=obj;list.add(obj);Ticker.add(obj);sync(true);return obj;
 }
 function syncAll(instant){for(const o of list){if(!o.el.isConnected){o.destroy();continue;}o.sync(!!instant);}}
 return {mount,syncAll,stepSpring};
})();

/* Liquid Glass specular sheen: one passive delegated pointermove listener, rAF-coalesced, skipped on touch / reduced motion. */
if(typeof document!=='undefined'&&typeof window!=='undefined'){let sheenEl=null,sheenX=0,sheenY=0,sheenRaf=0;
 document.addEventListener('pointermove',e=>{if(e.pointerType==='touch'||isReducedMotion())return;
  const el=e.target&&e.target.closest?e.target.closest('.kpi,.node-card,.site,.btn.primary,.m-hero'):null;
  if(!el){if(sheenEl){sheenEl.style.removeProperty('--mx');sheenEl.style.removeProperty('--my');sheenEl=null;}return;}
  if(sheenEl&&sheenEl!==el){sheenEl.style.removeProperty('--mx');sheenEl.style.removeProperty('--my');}
  sheenEl=el;sheenX=e.clientX;sheenY=e.clientY;
  if(!sheenRaf)sheenRaf=requestAnimationFrame(()=>{sheenRaf=0;if(!sheenEl||!sheenEl.isConnected)return;
   const r=sheenEl.getBoundingClientRect();sheenEl.style.setProperty('--mx',(sheenX-r.left)+'px');sheenEl.style.setProperty('--my',(sheenY-r.top)+'px');});
 },{passive:true});}
