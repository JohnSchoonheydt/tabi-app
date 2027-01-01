// Chat page. Without a name, history lives only in this browser (localStorage) and the server keeps nothing.
// With a name (Chats → Name), each chat is also saved on the server under that name, so a phone or computer
// that uses the same name opens the same chats and can carry on. Photos never leave the device they were added on, and
// a video clip stays on the device that asked for it.
const $ = id => document.getElementById(id);
const log = $('log'), q = $('q'), go = $('go');
const uuid = () => crypto.randomUUID ? crypto.randomUUID() : '10000000-1000-4000-8000-100000000000'.replace(/[018]/g, c => (c ^ crypto.getRandomValues(new Uint8Array(1))[0] & 15 >> c / 4).toString(16));
let chat = JSON.parse(localStorage.getItem('chat') || '[]');   // [{id, role, content, places?, photo?}]
let job = JSON.parse(localStorage.getItem('job') || 'null');   // {id, next} while an answer is in flight
let name = localStorage.getItem('name') || '';                 // chats are saved on the server under this name; '' = not saved
let meta = JSON.parse(localStorage.getItem('meta') || 'null') || {id: uuid(), title: '', updated: chat.length ? Date.now() : 0};   // the open chat
chat.forEach(m => { if (!m.id) m.id = uuid(); });
const known = m => m === 'gemma' ? 'muse' : m;     // Muse took Gemma's place; older chats and settings still say gemma
// `model` is the open chat's, `pick` the one last chosen in the menu: a new chat starts with that, or with Muse.
const useModel = m => { $('model').value = m; localStorage.setItem('model', m); };
const newModel = () => localStorage.getItem('pick') || 'muse';
useModel(chat.length ? known(localStorage.getItem('model')) || 'qwen' : newModel());      // qwen: the default until Jan 2027
$('model').onchange = () => { useModel($('model').value); localStorage.setItem('pick', $('model').value); };

const STATUS = {
  waiting: 'Thinking… / 考え中…（混んでいると少し時間がかかります）',
  searching: 'Searching the web / 検索中: ',
  reading: 'Opening / ページを開いています: ',
  places: 'Finding photos / 写真を探しています…',
  locating: 'Asking for your location… / 現在地を確認中…',
  overlay: 'Translating the picture… / 画像を翻訳中…',
};
const BUSY = {      // other work is ahead of this answer
  video: 'A video is being made. Your answer comes right after it, in one to three minutes… / 動画を作成中です。終わりしだいお答えします（1〜3分）…',
  other: 'The AI is busy with another task. Your answer starts when that is done… / AIは別の作業中です。終わりしだいお答えします…',
};
const LANG = (navigator.language || 'en').toLowerCase().startsWith('ja') ? 'ja' : 'en';

// Photos live in IndexedDB on this device (localStorage is too small), under the id of the message they came with.
const db = new Promise((ok, no) => { const r = indexedDB.open('notes', 1); r.onupgradeneeded = () => r.result.createObjectStore('img'); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
const idb = (mode, fn) => db.then(d => new Promise((ok, no) => { const r = fn(d.transaction('img', mode).objectStore('img')); r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); }));
const urls = {};
const picURL = id => !id ? Promise.resolve('') : urls[id] || (urls[id] = idb('readonly', s => s.get(id)).then(b => b ? URL.createObjectURL(b) : ''));
const keep = (id, blob) => { urls[id] = Promise.resolve(URL.createObjectURL(blob)); return idb('readwrite', s => s.put(blob, id)).catch(() => {}); };
// Where a message's photo is kept (`img`: messages from before chats had ids). '' = no photo.
const picKey = m => m.img || (m.photo ? m.id : '');
// The photo an answer is about: the one sent in the message just before it.
const photoFor = m => { if (m.img) return m.img; for (let i = chat.indexOf(m) - 1; i >= 0; i--) if (chat[i].role === 'user') return picKey(chat[i]); return ''; };
const b64 = blob => new Promise(ok => { const r = new FileReader(); r.onload = () => ok(r.result.split(',')[1]); r.readAsDataURL(blob); });
// Shrink to 1600 px JPEG before sending: fast on a slow connection and plenty for reading text.
async function shrink(file) {
  const bmp = await createImageBitmap(file, {imageOrientation: 'from-image'});
  const k = Math.min(1, 1600 / Math.max(bmp.width, bmp.height)), c = document.createElement('canvas');
  c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
  const g = c.getContext('2d'); g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height);   // JPEG has no transparency: without this a see-through PNG turns black
  g.drawImage(bmp, 0, 0, c.width, c.height);
  return new Promise(ok => c.toBlob(ok, 'image/jpeg', 0.8));
}
let pending = null;   // {blob} chosen but not sent yet
function setPending(p) {
  pending = p; $('chip').style.display = p ? 'flex' : 'none';
  if (p) $('chip').querySelector('img').src = URL.createObjectURL(p.blob);
}
$('photo').onclick = () => $('file').click();
$('chip').querySelector('button').onclick = () => setPending(null);
async function attach(f) {
  try { setPending({blob: await shrink(f)}); }
  catch (e) { alert('This photo could not be read. / この写真は読み込めませんでした。'); }
}
$('file').onchange = () => { const f = $('file').files[0]; $('file').value = ''; if (f) attach(f); };
// A picture on the clipboard (a screenshot, "Copy image") is attached like a chosen file. When the clipboard also
// holds text (cells copied from a spreadsheet come as both), the text is pasted as usual.
document.addEventListener('paste', e => {
  const d = e.clipboardData; if (!d || $('panel').open || d.getData('text/plain')) return;
  const f = [...d.files].find(f => f.type.startsWith('image/')); if (!f) return;
  e.preventDefault(); attach(f); q.focus();
});
function addPic(d, id, cls) {
  const i = document.createElement('img'); i.className = cls; i.alt = '';
  picURL(id).then(u => {
    if (u) { i.src = u; return; }
    const n = document.createElement('div'); n.className = 'nopic'; n.textContent = '📷 Photo on another device / 写真は別の端末にあります'; i.replaceWith(n);
  });
  d.prepend(i); return i;
}
// The photo again, with each translation drawn over the text it translates. Tap to switch to the original.
function addOverlay(d, id, blocks) {
  const w = document.createElement('div'); w.className = 'ov'; const img = document.createElement('img'); img.alt = ''; w.appendChild(img);
  for (const b of blocks) {
    const [x1, y1, x2, y2] = b.box, i = document.createElement('i');
    const t = document.createElement('span'); t.textContent = b.translation; i.appendChild(t); i.title = b.text;
    i.style.cssText = `left:${x1 / 10}%;top:${y1 / 10}%;width:${(x2 - x1) / 10}%;height:${(y2 - y1) / 10}%`;
    i.dataset.w = x2 - x1; i.dataset.h = y2 - y1; w.appendChild(i);
  }
  const fit = () => {      // as tall as the original text allows, smaller if the translation is longer than its place
    const W = w.clientWidth, H = img.clientHeight; if (!W || !H) return;
    for (const i of w.querySelectorAll('i')) {
      let size = Math.max(7, i.dataset.h / 1000 * H * 0.8); i.style.fontSize = size + 'px';
      const room = i.dataset.w / 1000 * W;
      const need = i.firstChild.offsetWidth; if (need > room) i.style.fontSize = Math.max(7, size * room / need * 0.97) + 'px';
    }
  };
  img.onload = fit; new ResizeObserver(fit).observe(w);
  w.onclick = () => w.classList.toggle('off');
  picURL(id).then(u => { if (u) img.src = u; else w.remove(); });
  const note = document.createElement('div'); note.className = 'ovnote'; note.textContent = 'Tap the picture for the original / タップで原文';
  const host = d.querySelector('.places'); host.before(w); host.before(note);
}
// Video clips: made by the server after the answer. Until a clip is here, `videos` holds the server's id for it under the
// id of the answer it belongs to ({id, state, why}); then the clip itself is kept in IndexedDB like a photo.
let videos = JSON.parse(localStorage.getItem('videos') || '{}');
const saveVideos = () => localStorage.setItem('videos', JSON.stringify(videos));
const VIDEO = {
  waiting: 'The video starts as soon as the AI is free… / AIが空きしだい動画を作成します…',
  making: 'Making the video, one to three minutes… / 動画を作成中（1〜3分）…',
  stopped: 'Video stopped. / 動画を停止しました。',
  busy: 'The AI was busy for too long to make the video. Please ask again later. / AIが混み合っていて動画を作成できませんでした。',
  failed: 'The video could not be made. Please ask again. / 動画を作成できませんでした。',
};
function addVideo(d, mid) {
  const w = document.createElement('div'); w.className = 'video'; w.dataset.m = mid;
  d.querySelector('.places').before(w); drawVideo(w);
}
async function drawVideo(w) {
  const mid = w.dataset.m, turn = w.turn = (w.turn || 0) + 1, url = await picURL(mid).catch(() => ''), v = videos[mid];
  if (w.turn !== turn) return;      // drawn again meanwhile
  w.textContent = '';
  const note = document.createElement('div'); note.className = 'ovnote'; w.append(note);
  const act = (tag, text, to) => { const a = document.createElement(tag); a.textContent = text; note.append(' · ', a); return Object.assign(a, to); };
  if (url) {
    const p = document.createElement('video'); p.controls = p.playsInline = true; p.preload = 'metadata'; p.src = url + '#t=0.01';   // Safari shows the first picture only with a start time
    w.prepend(p); note.textContent = 'AI video / AI動画';
    act('a', 'Save / 保存', {href: url, download: 'ai-video.mp4'});
  } else if (!v) note.textContent = '🎬 Video on another device / 動画は別の端末にあります';
  else if (v.why) note.textContent = VIDEO[v.why] || VIDEO.failed;
  else { note.textContent = '🎬 ' + (VIDEO[v.state] || VIDEO.waiting); act('button', 'Stop / 停止', {type: 'button', onclick: () => stopVideo(mid)}); }
}
function redraw(mid) {
  const stick = nearBottom();
  for (const w of document.querySelectorAll('.video')) if (w.dataset.m === mid) drawVideo(w).then(() => { if (stick) log.scrollTop = log.scrollHeight; });
}
const tellStop = id => fetch('/api/video/stop', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({id})}).catch(() => {});
function stopVideo(mid) { const v = videos[mid]; if (!v) return; tellStop(v.id); v.why = 'stopped'; saveVideos(); redraw(mid); }
// Follow a clip until it is here. Goes on across lost connections, page reloads and while another chat is open.
const followed = new Set();
async function followVideo(mid) {
  if (followed.has(mid)) return;
  followed.add(mid);
  for (let v, fails = 0; (v = videos[mid]) && !v.why; await sleep(Math.min(15000, 2000 * (1 + fails)))) {
    try {
      const r = await fetch('/api/video/' + v.id);
      if (r.status === 401) break;
      if (!r.ok && r.status !== 404) throw 0;
      const s = r.ok ? await r.json() : {state: 'failed', reason: 'failed'};
      if (videos[mid] !== v || v.why) break;      // stopped here meanwhile
      if (s.state === 'done') {
        const f = await fetch('/api/video/' + v.id + '.mp4'); if (!f.ok) throw 0;
        const blob = new Blob([await f.arrayBuffer()], {type: 'video/mp4'});
        if (videos[mid] !== v || v.why) break;
        await keep(mid, blob); delete videos[mid]; saveVideos(); redraw(mid);
      } else if (s.state === 'failed') { v.why = s.reason || 'failed'; saveVideos(); redraw(mid); }
      else if (s.state !== v.state) { v.state = s.state; saveVideos(); redraw(mid); }
      fails = 0;
    } catch (e) { fails++; }
  }
  followed.delete(mid);
}
// The photos and clips of these messages are no longer needed on this device.
function forget(messages) {
  for (const m of messages) {
    if (videos[m.id]) { if (!videos[m.id].why) tellStop(videos[m.id].id); delete videos[m.id]; saveVideos(); }
    for (const id of [picKey(m), m.video && m.id]) if (id) { delete urls[id]; idb('readwrite', s => s.delete(id)).catch(() => {}); }
  }
}
const esc = s => s.replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));

function inline(s) {
  return esc(s)
    .replace(/`([^`]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
    .replace(/(^|[^*])\*([^*\s][^*]*)\*/g, '$1<i>$2</i>')
    .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');
}
// Small markdown renderer: headings, lists, tables, paragraphs. Everything is escaped first.
function md(src) {
  const out = []; let list = null, table = false;
  const close = () => { if (list) { out.push('</' + list + '>'); list = null; } if (table) { out.push('</table>'); table = false; } };
  for (const raw of src.split('\n')) {
    const line = raw.trimEnd(); let m;
    if ((m = line.match(/^#{1,6}\s+(.*)/))) { close(); out.push('<h3>' + inline(m[1]) + '</h3>'); }
    else if ((m = line.match(/^\s*[-*•]\s+(.*)/))) { if (list !== 'ul') { close(); out.push('<ul>'); list = 'ul'; } out.push('<li>' + inline(m[1]) + '</li>'); }
    else if ((m = line.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== 'ol') { close(); out.push('<ol>'); list = 'ol'; } out.push('<li>' + inline(m[1]) + '</li>'); }
    else if (/^\s*\|.*\|\s*$/.test(line)) {
      if (/^\s*\|[\s:|-]+\|\s*$/.test(line)) continue;
      if (!table) { close(); out.push('<table>'); table = true; }
      out.push('<tr>' + line.trim().slice(1, -1).split('|').map(c => '<td>' + inline(c.trim()) + '</td>').join('') + '</tr>');
    }
    else if (/^\s*(---+|\*\*\*+)\s*$/.test(line)) { close(); }
    else if (!line.trim()) { close(); }
    else { close(); out.push('<p>' + inline(line) + '</p>'); }
  }
  close(); return out.join('');
}

function bubble(msg) {
  const d = document.createElement('div'); d.className = 'm ' + msg.role;
  if (msg.role === 'user') { d.textContent = msg.content; if (picKey(msg)) addPic(d, picKey(msg), 'pic'); }
  else {
    d.innerHTML = '<div class="t"></div><div class="places"></div><div class="status"></div><details class="stats" hidden><summary>Details</summary><div></div></details>';
    d.querySelector('.t').innerHTML = md(msg.content || '');
    if (msg.overlay) addOverlay(d, photoFor(msg), msg.overlay);
    if (msg.video) addVideo(d, msg.id);
    (msg.places || []).forEach(p => addPlace(d, p));
    if (msg.stats) showStats(d, msg.stats);
    if (msg.error) { d.querySelector('.status').textContent = msg.error; d.querySelector('.status').classList.add('err'); }
  }
  log.appendChild(d); return d;
}
function showStats(d, s) {
  const el = d.querySelector('.stats'); el.hidden = false;
  el.querySelector('div').textContent = [
    'model ' + s.model,
    'first word after ' + s.first + ' s',
    'answer ' + s.answer + ' s, with photos ' + s.total + ' s',
    s.tok_out + ' tokens out at ' + s.tps + ' tokens/s',
    s.tok_in + ' tokens in',
    'model load ' + s.load + ' s',
    s.searches + ' web search' + (s.searches === 1 ? '' : 'es'),
  ].join(' · ');
}
// The model asked where the user is: the browser shows its own permission prompt, then we report back.
function sendLocation(id) {
  const post = body => fetch('/api/location', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(Object.assign({job: id}, body))}).catch(() => {});
  if (!navigator.geolocation) return post({error: 'unsupported'});
  navigator.geolocation.getCurrentPosition(
    p => post({lat: p.coords.latitude, lon: p.coords.longitude, acc: p.coords.accuracy}),
    e => post({error: e.code === 1 ? 'denied' : 'unavailable'}),
    {enableHighAccuracy: true, timeout: 30000, maximumAge: 120000});
}
function addPlace(d, p) {
  const c = document.createElement('div'); c.className = 'place';
  if (p.img) { const i = document.createElement('img'); i.loading = 'lazy'; i.src = p.img; i.alt = ''; i.onerror = () => i.remove(); c.appendChild(i); }
  const b = document.createElement('b'); b.textContent = p.name; c.appendChild(b);
  const a = document.createElement('a'); a.href = p.maps; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.textContent = 'Open in Maps / 地図'; c.appendChild(a);
  d.querySelector('.places').appendChild(c);
}
function render() {
  log.innerHTML = '';
  if (!chat.length) log.innerHTML = '<div id="empty">Ask about a trip, a place, or anything else.<br>旅行のこと、何でもどうぞ。</div>';
  chat.forEach(bubble); log.scrollTop = log.scrollHeight;
}
const save = () => { localStorage.setItem('chat', JSON.stringify(chat.slice(-200))); localStorage.setItem('job', JSON.stringify(job)); localStorage.setItem('meta', JSON.stringify(meta)); };
const nearBottom = () => log.scrollHeight - log.scrollTop - log.clientHeight < 120;
const sleep = ms => new Promise(r => setTimeout(r, ms));

// Follow a job to its end. Survives dropped connections and page reloads: it just asks again from `next`.
// Stop ends it here at once (the server may need minutes to notice, e.g. while the model is still reading the chat).
async function follow() {
  const me = job, msg = chat[chat.length - 1], el = log.lastElementChild, st = el.querySelector('.status');
  me.ctl = new AbortController();
  go.textContent = 'Stop'; let fails = 0;
  while (job === me) {
    let r, d;
    try { r = await fetch('/api/job/' + me.id + '?from=' + me.next, {signal: me.ctl.signal}); }
    catch (e) { if (job !== me) break; st.textContent = 'Reconnecting… / 再接続中…'; await sleep(Math.min(8000, 1000 * ++fails)); continue; }
    if (r.status === 401) { location.reload(); return; }
    if (r.status === 404) { if (!msg.content) msg.error = 'The answer was lost. Please send again. / もう一度送信してください。'; job = null; break; }
    if (!r.ok) { await sleep(Math.min(8000, 1000 * ++fails)); continue; }
    try { d = await r.json(); } catch (e) { if (job !== me) break; continue; }
    if (job !== me) break;
    fails = 0; const stick = nearBottom();
    for (const e of d.events) {
      if (e.type === 'text') { msg.content += e.t; el.querySelector('.t').innerHTML = md(msg.content); st.textContent = ''; }
      else if (e.type === 'status') st.textContent = e.busy ? BUSY[e.busy] || BUSY.other : e.s === 'searching' || e.s === 'reading' ? STATUS[e.s] + e.q : (STATUS[e.s] || '');
      else if (e.type === 'overlay') { msg.overlay = e.blocks; addOverlay(el, photoFor(msg), e.blocks); }
      else if (e.type === 'place') { (msg.places = msg.places || []).push(e); addPlace(el, e); }
      else if (e.type === 'video') { msg.video = true; videos[msg.id] = {id: e.id}; saveVideos(); addVideo(el, msg.id); followVideo(msg.id); }
      else if (e.type === 'need_location') sendLocation(job.id);
      else if (e.type === 'stats') { msg.stats = e; showStats(el, e); }
      else if (e.type === 'error') { msg.error = e.m; }
    }
    me.next = d.next; if (d.done) job = null; save();
    if (stick) log.scrollTop = log.scrollHeight;
  }
  if (me.stopped) msg.error = 'Stopped. / 停止しました。';
  st.textContent = msg.error || ''; st.classList.toggle('err', !!msg.error);
  if (job) return;             // a newer question is already being answered
  go.textContent = 'Send'; meta.updated = Date.now(); save(); push();
}
function stop() {
  const me = job; if (!me) return;
  me.stopped = true; job = null; save();
  fetch('/api/stop', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({job: me.id})}).catch(() => {});
  if (me.ctl) me.ctl.abort();  // ends the waiting request, so follow() finishes now
}

// ---------- chats saved under a name ----------
async function api(path, body, ms) {
  const o = body ? {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)} : {};
  if (ms && AbortSignal.timeout) o.signal = AbortSignal.timeout(ms);
  const r = await fetch(path, o);
  if (r.status === 401) { location.reload(); throw new Error('login'); }
  if (r.status === 404) return null;
  if (!r.ok) { const why = (await r.json().catch(() => ({}))).error; throw Object.assign(new Error(why || 'Error ' + r.status), {refused: r.status === 400 && !!why}); }
  return r.json();
}
const qn = () => '?name=' + encodeURIComponent(name);
const wire = m => ({id: m.id, role: m.role, content: m.content, places: m.places, overlay: m.overlay, video: m.video, stats: m.stats, error: m.error, photo: !!picKey(m) && m.role === 'user' || undefined, img: m.img});
// Send the open chat to the server (whole: the newest copy wins).
async function push() {
  if (!name || !chat.length) return;
  if (!meta.title) meta.title = ((chat.find(m => m.role === 'user' && m.content) || {}).content || 'Photo / 写真').slice(0, 60);
  if (!meta.updated) meta.updated = Date.now();
  save();
  // A save the server refuses with a reason (saved chats are full, too many chats) is said under the chat:
  // unseen, the chat would just be missing on the other devices. A lost connection is not: the next save sends it.
  try {
    await api('/api/chats/save', {name, chat: {id: meta.id, title: meta.title, updated: meta.updated, model: $('model').value, messages: chat.slice(-400).map(wire)}});
    $('note').hidden = true;
  } catch (e) {
    if (e.refused) { $('note').textContent = 'Not saved for your other devices: ' + e.message; $('note').hidden = false; }
  }
}
function show(doc) {
  chat = doc.messages; meta = {id: doc.id, title: doc.title, updated: doc.updated};
  if (doc.model) useModel(known(doc.model));
  save(); render();
}
function fresh() { chat = []; useModel(newModel()); meta = {id: uuid(), title: '', updated: 0}; save(); render(); }
// Bring the open chat in line with the server: take its copy if another device added to it, send ours if ours is newer.
let syncing = null;
function refresh() {
  if (!name || job) return Promise.resolve();
  return syncing = syncing || (async () => {
    try {
      const r = await api('/api/chats/' + meta.id + qn(), null, 4000);
      if (job) return;
      if (!r || r.updated < meta.updated) await push();
      else if (r.updated > meta.updated) r.deleted ? fresh() : show(r);
    } catch (e) {} finally { syncing = null; }
  })();
}
const panel = $('panel');
async function list() {
  const box = $('list');
  $('hint').textContent = name
    ? 'Chats are saved under this name. Use the same name on your phone or computer to open them there. Anyone with the password can open any name. Photos and videos stay on the device they were added or made on. / この名前で保存されます。他の端末でも同じ名前を入力すると続きが開けます（写真と動画は保存されません）。'
    : 'Type a name to save your chats and open them on your other devices. Without a name they stay on this device only. / 名前を入力するとチャットが保存され、他の端末でも開けます。';
  box.textContent = '';
  if (!name) return;
  let d; try { d = await api('/api/chats' + qn()); } catch (e) { box.textContent = 'Could not load the list. / 読み込めませんでした。'; return; }
  const live = d.chats.filter(c => !c.deleted);
  box.textContent = live.length ? '' : 'No saved chats yet. / 保存されたチャットはまだありません。';
  for (const c of live) {
    const row = document.createElement('div'); row.className = 'c' + (c.id === meta.id ? ' cur' : '');
    const o = document.createElement('button'); o.className = 'o'; o.textContent = c.title || 'Chat';
    const when = document.createElement('small'); when.textContent = new Date(c.updated).toLocaleString([], {dateStyle: 'medium', timeStyle: 'short'}); o.appendChild(when);
    o.onclick = async () => {
      if (job) return alert('Wait for the answer first. / 回答が終わるまでお待ちください。');
      const r = await api('/api/chats/' + c.id + qn()).catch(() => null);
      if (!r || r.deleted) return list();
      show(r); panel.close();
    };
    const x = document.createElement('button'); x.className = 'x'; x.textContent = '×'; x.setAttribute('aria-label', 'Delete / 削除');
    x.onclick = async () => {
      if ((job && c.id === meta.id) || !confirm('Delete this chat on every device? / すべての端末から削除しますか？\n\n' + c.title)) return;
      const gone = c.id === meta.id ? {messages: chat} : await api('/api/chats/' + c.id + qn()).catch(() => null);
      if (!await api('/api/chats/delete', {name, id: c.id}).catch(() => null)) return list();
      if (gone && gone.messages) forget(gone.messages);
      if (c.id === meta.id) fresh();
      list();
    };
    row.append(o, x); box.appendChild(row);
  }
}
$('chats').onclick = () => { $('name').value = name; $('name').disabled = !!job; panel.showModal(); list(); };
$('close').onclick = () => panel.close();
// Signing out also takes the chats out of this browser (it may be someone else's computer): those saved under a
// name are still on the server, a chat without a name is gone. The server refuses this login from then on.
$('out').onclick = async () => {
  if (job) return alert('Wait for the answer first. / 回答が終わるまでお待ちください。');
  const only = !name && chat.length ? '\n\nThis chat is kept only in this browser and will be removed. / このチャットはこのブラウザにしかなく、削除されます。' : '';
  if (!confirm('Sign out on this browser? / このブラウザからログアウトしますか？' + only)) return;
  try { const r = await fetch('/logout', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}); if (!r.ok && r.status !== 401) throw 0; }
  catch (e) { return alert('Could not sign out. Check the connection and try again. / ログアウトできませんでした。'); }
  Object.values(videos).forEach(v => v.why || tellStop(v.id)); videos = {};
  ['chat', 'job', 'meta', 'name', 'model', 'pick', 'videos'].forEach(k => localStorage.removeItem(k));
  try { (await db).close(); indexedDB.deleteDatabase('notes'); } catch (e) {}
  location.reload();
};
$('name').onchange = async () => {
  const n = $('name').value.trim(); if (n === name) return;
  const had = name; name = n; localStorage.setItem('name', n);
  if (had) fresh();            // the open chat belongs to the old name; it is already saved there
  else await refresh();        // the first name on this device: the open chat is saved under it
  list();
};

let sending = false;
async function send() {
  const text = q.value.trim(), pic = pending; if ((!text && !pic) || job || sending) return;
  sending = true; q.value = ''; q.style.height = 'auto'; setPending(null);
  await refresh();      // another device may have added to this chat since this page last looked
  if (!chat.length) log.innerHTML = '';
  const mine = {id: uuid(), role: 'user', content: text};
  if (pic) { mine.photo = true; await keep(mine.id, pic.blob); }
  chat.push(mine); bubble(mine); meta.updated = Date.now();
  // The model gets only the latest photo; earlier ones stay on this device.
  const lastPic = chat.map(m => m.role === 'user' && picKey(m)).filter(Boolean).pop();
  const messages = [];
  for (const m of chat) {
    if (m.role === 'user' && lastPic && picKey(m) === lastPic) {
      const blob = m === mine ? pic.blob : await idb('readonly', s => s.get(lastPic)).catch(() => null);
      messages.push(blob ? {role: m.role, content: m.content, image: await b64(blob)} : {role: m.role, content: m.content || '(photo)'});
    } else if (m.content || picKey(m)) messages.push({role: m.role, content: m.content || '(photo)'});
  }
  chat.push({id: uuid(), role: 'assistant', content: ''}); const el = bubble(chat[chat.length - 1]);
  log.scrollTop = log.scrollHeight;
  try {
    const r = await fetch('/api/chat', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({model: $('model').value, lang: LANG, tz: Intl.DateTimeFormat().resolvedOptions().timeZone, video: true, messages})});
    if (r.status === 401) { location.reload(); return; }
    if (!r.ok) throw Object.assign(new Error(), {shown: r.status === 400 ? (await r.json()).error : ''});
    job = {id: (await r.json()).job, next: 0}; save(); follow();
  } catch (e) {
    chat.pop(); chat.pop(); el.previousElementSibling.remove(); el.remove(); q.value = text; setPending(pic); save();
    if (!chat.length) render();
    alert(e.shown && e.shown !== 'no message' ? e.shown : 'Could not send. Check the connection and try again. / 送信できませんでした。');
  } finally { sending = false; }
}
$('f').onsubmit = e => {
  e.preventDefault();
  if (job) return stop();
  send();
};
q.oninput = () => { q.style.height = 'auto'; q.style.height = q.scrollHeight + 'px'; };
// With a real keyboard (mouse or trackpad as the pointer) Enter sends, and Cmd+Enter, Ctrl+Enter or Shift+Enter starts a
// new line. On a phone Enter stays a new line. Enter that confirms Japanese or Chinese input (isComposing) is left alone.
const desk = matchMedia('(hover: hover) and (pointer: fine)');
q.onkeydown = e => {
  if (e.key !== 'Enter' || e.isComposing || e.keyCode === 229 || !desk.matches || e.shiftKey || e.altKey) return;
  e.preventDefault();
  if (e.metaKey || e.ctrlKey) {
    if (!document.execCommand('insertText', false, '\n')) q.setRangeText('\n', q.selectionStart, q.selectionEnd, 'end');   // insertText keeps undo working
    q.oninput();
  } else if (!job) $('f').requestSubmit();   // while an answer is coming in, a submit means Stop: Enter must not do that
};
// Without a name a new chat replaces the old one (and its photos); with a name the old one stays in the list.
$('new').onclick = () => {
  if (job || (chat.length && !name && !confirm('Start a new chat? / 新しいチャットを始めますか？'))) return;
  push(); if (!name) { forget(chat); idb('readwrite', s => s.clear()).catch(() => {}); } fresh();
};
render();
Object.keys(videos).forEach(followVideo);
if (job && chat.length && chat[chat.length - 1].role === 'assistant') follow(); else { job = null; save(); refresh(); }
// Coming back to this page (or clicking into the message box): pick up what another device added meanwhile.
document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
window.addEventListener('focus', () => refresh());
q.addEventListener('focus', () => refresh());
