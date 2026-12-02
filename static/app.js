/* 评价洞察助手 · 前端逻辑
   核心只有一件事：把后端 SSE 事件流（start / tool_call / tool_result / final / error）
   翻译成"人看得懂的决策路径"。 */
(() => {
  'use strict';

  const $ = (id) => document.getElementById(id);
  const thread = $('thread');
  const scroll = $('scroll');
  const input = $('q');
  const sendBtn = $('send');
  const HERO_HTML = $('hero').outerHTML;

  let sessionId = 'web-' + Math.random().toString(36).slice(2, 9);
  let busy = false;
  let showTrace = true;

  /* ---------------- 基础工具 ---------------- */

  function el(tag, cls, text) {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  }

  function atBottom() {
    return scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 120;
  }

  function toBottom(force) {
    if (force || atBottom()) scroll.scrollTop = scroll.scrollHeight;
  }

  const ESC = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  const escapeHtml = (s) => s.replace(/[&<>"']/g, (c) => ESC[c]);

  /* 极简 markdown：粗体、行内代码、无序/有序列表、引用来源标记。
     够用就行——真正的 markdown 解析交给模型侧控制格式。 */
  function mdToHtml(text) {
    const lines = escapeHtml(text).split('\n');
    const out = [];
    let list = null;

    const inline = (s) => s
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
      .replace(/【([^】]+)】/g, '<span class="cite">[$1]</span>');

    for (const raw of lines) {
      const line = raw.replace(/\s+$/, '');
      const bullet = line.match(/^\s*[·•\-*]\s+(.*)$/);
      const ordered = line.match(/^\s*(\d+)\.\s+(.*)$/);

      if (bullet || ordered) {
        const type = ordered ? 'ol' : 'ul';
        if (!list || list.tag !== type) {
          if (list) out.push(`</${list.tag}>`);
          list = { tag: type };
          out.push(`<${type}>`);
        }
        const value = ordered ? ` value="${Number(ordered[1])}"` : '';
        out.push(`<li${value}>${inline(bullet ? bullet[1] : ordered[2])}</li>`);
        continue;
      }
      if (list) { out.push(`</${list.tag}>`); list = null; }
      if (!line.trim()) continue;
      out.push(`<p>${inline(line)}</p>`);
    }
    if (list) out.push(`</${list.tag}>`);
    return out.join('');
  }

  /* ---------------- 消息渲染 ---------------- */

  function addUser(text) {
    const msg = el('div', 'msg user');
    msg.appendChild(el('div', 'avatar', '我'));
    const body = el('div', 'body');
    const bubble = el('div', 'bubble');
    bubble.textContent = text;
    body.appendChild(bubble);
    msg.appendChild(body);
    thread.appendChild(msg);
    toBottom(true);
  }

  function addBot() {
    const msg = el('div', 'msg bot');
    msg.appendChild(el('div', 'avatar', '✦'));
    const body = el('div', 'body');
    msg.appendChild(body);
    thread.appendChild(msg);
    toBottom(true);

    const api = {
      msg, body,
      bubble: null,
      trace: null,
      steps: [],
      stepNodes: [],
      t0: performance.now(),
      gotAnswer: false,
    };
    return api;
  }

  function ensureBubble(ctx) {
    if (ctx.bubble) return ctx.bubble;
    const b = el('div', 'bubble');
    b.innerHTML = '<span class="thinking"><i></i><i></i><i></i></span>';
    ctx.body.appendChild(b);
    ctx.bubble = b;
    return b;
  }

  function ensureTrace(ctx) {
    if (ctx.trace) return ctx.trace;
    const wrap = el('div', 'trace');
    wrap.style.display = showTrace ? '' : 'none';

    const head = el('div', 'trace-head');
    head.innerHTML = '<span class="chev">▾</span><span class="trace-title">决策路径</span><span class="trace-meta"></span>';
    head.onclick = () => wrap.classList.toggle('collapsed');

    const list = el('ol', 'steps');
    wrap.appendChild(head);
    wrap.appendChild(list);

    // trace 放在气泡上方，视觉上"先有过程，后有结论"
    ctx.body.insertBefore(wrap, ctx.body.firstChild);
    ctx.trace = wrap;
    ctx.traceList = list;
    ctx.traceMeta = head.querySelector('.trace-meta');
    return wrap;
  }

  function argsBrief(args) {
    if (!args || typeof args !== 'object') return '';
    return Object.entries(args).map(([k, v]) => {
      const val = typeof v === 'string' ? `"${v}"` : JSON.stringify(v);
      return `${k}=${val}`;
    }).join(' ');
  }

  function pushStep(ctx, ev) {
    ensureTrace(ctx);
    const li = el('li', 'step');
    const line = el('div', 'step-line');
    line.appendChild(el('span', 'tool-name-pill', ev.name));
    const args = argsBrief(ev.args);
    if (args) line.appendChild(el('span', 'step-args', args));
    li.appendChild(line);
    ctx.traceList.appendChild(li);
    ctx.pending = { li, ev };

    // 有调用就说明不是"空转"，把 loading 气泡的动画换成等待态
    toBottom();
  }

  function resolveStep(ctx, ev) {
    const pending = ctx.pending;
    ctx.pending = null;
    if (!pending) return;
    pending.li.classList.add('done');
    const res = el('div', 'step-res');
    const arrow = el('span', null, '↳');
    arrow.style.color = 'var(--muted)';
    res.appendChild(arrow);
    const txt = el('div', 'step-txt', (ev.preview || '').replace(/\s+/g, ' ').slice(0, 90));
    txt.classList.add('txt');
    res.appendChild(txt);
    const meta = [];
    if (ev.chars != null) meta.push(ev.chars + ' 字');
    if (ev.ms != null) meta.push(ev.ms + 'ms');
    if (meta.length) res.appendChild(el('span', 'ms', meta.join(' · ')));
    pending.li.appendChild(res);
    toBottom();
  }

  function updateTraceMeta(ctx) {
    if (!ctx.traceMeta) return;
    const n = ctx.traceList.children.length;
    const ms = Math.round(performance.now() - ctx.t0);
    ctx.traceMeta.textContent = `${n} 次工具调用 · ${ms}ms`;
  }

  /* 打字机：让"回答"也有流式感。文本越长节奏越快，避免等待。 */
  function typewrite(node, text, done) {
    node.innerHTML = '';
    const total = text.length;
    const dur = Math.min(1100, Math.max(260, total * 9));
    const start = performance.now();

    const tick = () => {
      const p = Math.min(1, (performance.now() - start) / dur);
      const cut = Math.ceil(total * p);
      node.innerHTML = mdToHtml(text.slice(0, cut)) + (p < 1 ? '<span class="caret"></span>' : '');
      toBottom();
      if (p < 1) requestAnimationFrame(tick);
      else { node.innerHTML = mdToHtml(text); done && done(); }
    };
    requestAnimationFrame(tick);
  }

  /* ---------------- 会话请求 ---------------- */

  function setBusy(v) {
    busy = v;
    sendBtn.disabled = v;
    input.disabled = v;
    if (!v) input.focus();
  }

  async function ask(question) {
    if (busy) return;
    const heroNode = document.getElementById('hero');
    if (heroNode) heroNode.remove();

    addUser(question);
    const ctx = addBot();
    setBusy(true);

    try {
      const resp = await fetch('/api/chat', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question, session_id: sessionId }),
      });
      if (!resp.ok) throw new Error('HTTP ' + resp.status);

      const reader = resp.body.getReader();
      const dec = new TextDecoder();
      let buf = '';

      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const parts = buf.split('\n\n');
        buf = parts.pop();

        for (const part of parts) {
          const line = part.trim();
          if (!line.startsWith('data:')) continue;
          let ev;
          try { ev = JSON.parse(line.slice(5).trim()); } catch { continue; }

          if (ev.type === 'start') {
            if (ev.rewritten) {
              ensureBubble(ctx).innerHTML =
                '<span style="color:var(--muted);font-size:12px">↺ 已根据上一轮对话补全了指代</span>';
            }
          } else if (ev.type === 'tool_call') {
            pushStep(ctx, ev);
          } else if (ev.type === 'tool_result') {
            resolveStep(ctx, ev);
          } else if (ev.type === 'final') {
            ctx.gotAnswer = true;
            updateTraceMeta(ctx);
            const bubble = ensureBubble(ctx);
            typewrite(bubble, ev.content || '(没有生成内容)', () => {
              if (ctx.traceMeta) {
                ctx.traceMeta.textContent =
                  `${ctx.traceList.children.length} 次工具调用 · ${Math.round(ev.ms || 0)}ms · ${ev.steps} 步`;
              }
            });
          } else if (ev.type === 'error') {
            ctx.gotAnswer = true;
            const b = ensureBubble(ctx);
            b.classList.add('error');
            b.textContent = '⚠ ' + ev.message;
          }
        }
      }

      if (!ctx.gotAnswer) {
        const b = ensureBubble(ctx);
        b.classList.add('error');
        b.textContent = '⚠ 连接中断，未收到回答。';
      }
    } catch (err) {
      const b = ensureBubble(ctx);
      b.classList.add('error');
      b.textContent = '⚠ 请求失败：' + err.message;
    } finally {
      setBusy(false);
      refreshMemory();
    }
  }

  /* ---------------- 侧栏 / 状态 ---------------- */

  const TOOL_ICONS = { search_reviews: '⌕', analyze_aspects: '≣', compare_versions: '∑' };

  function renderTools(tools) {
    const box = $('toolList');
    box.innerHTML = '';
    tools.forEach((t) => {
      const row = el('div', 'tool');
      row.appendChild(el('div', 'tool-icon', TOOL_ICONS[t.name] || 'ƒ'));
      const body = el('div', 'tool-body');
      body.appendChild(el('div', 'tool-name', t.name + '()'));
      body.appendChild(el('div', 'tool-desc', t.description));
      row.appendChild(body);
      box.appendChild(row);
    });
    $('toolCount').textContent = tools.length + ' 个';
  }

  async function refreshMemory() {
    try {
      const r = await fetch('/api/memory/' + encodeURIComponent(sessionId));
      const d = await r.json();
      $('mTurns').textContent = d.turns;
      $('mTrunc').textContent = d.truncated;
      $('mTrunc').className = d.truncated > 0 ? 'warn' : '';
    } catch { /* 忽略 */ }
  }

  /* ---------------- 语料导入 ---------------- */

  let importFile = null;
  let importPreview = null;
  let importBusy = false;

  function importParams() {
    const mapping = {};
    for (const [field, id] of Object.entries({text:'mapText', score:'mapScore', date:'mapDate', game:'mapGame', version:'mapVersion', likes:'mapLikes'})) {
      if ($(id).value.trim()) mapping[field] = $(id).value.trim();
    }
    return new URLSearchParams({name:importFile.name, score_scale:$('importScale').value,
      game:$('importGame').value.trim(), split_date:$('importSplit').value,
      mapping:JSON.stringify(mapping)});
  }

  function invalidateImport() {
    importPreview = null;
    $('confirmImport').hidden = true;
    $('uploadResult').textContent = '请预览，核对分制、样例和替换范围后再写入。';
  }

  async function uploadDataset(commit = false) {
    if (!importFile || importBusy || (commit && !importPreview)) return;
    const box = $('uploadResult');
    const params = importParams();
    if (commit) params.set('dataset_digest', importPreview.dataset_digest);
    else params.set('preview', '1');
    importBusy = true;
    const controls = [...$('importOptions').querySelectorAll('input, select, button'), $('uploadBtn')];
    controls.forEach((n) => n.disabled = true);
    box.className = 'corpus-result busy';
    box.textContent = commit ? '正在写入…' : '正在解析预览…';
    try {
      const buf = await importFile.arrayBuffer();
      const r = await fetch('/api/import?' + params.toString(), {
        method: 'POST',
        body: buf,
      });
      const d = await r.json();
      if (!r.ok || !d.ok) {
        importPreview = null;
        $('confirmImport').hidden = true;
        box.className = 'corpus-result bad';
        box.textContent = d.error || '导入失败';
        return;
      }
      if (!commit) {
        importPreview = d;
        $('confirmImport').hidden = false;
        box.className = 'corpus-result good';
        const sample = (d.sample || []).map((x) => `${x.game} / ${x.version} / ${x.score}分 / ${x.date || '日期未知'}\n${x.text}`).join('\n\n');
        box.textContent = `预览：${d.written} 条，原始分制 ${d.scale}。尚未写入。\n` +
          `将替换：${(d.replaced_games || []).join('、') || '无已有游戏'}\n` +
          `丢弃：${JSON.stringify(d.dropped || {})}\n` +
          (d.warnings || []).join('\n') + '\n\n标准化样例：\n' + sample;
        return;
      }
      const games = Object.keys(d.games || {});
      const detail = games
        .map((g) => `${g}（${(d.games[g] || []).join(' / ')}）`)
        .join('、');
      const dropped = Object.values(d.dropped || {}).reduce((a, b) => a + b, 0);
      box.className = 'corpus-result good';
      box.textContent =
        `已写入 ${d.written} 条：${detail}` +
        (dropped ? `，丢弃 ${dropped} 条无效记录` : '') +
        `。当前共 ${d.reviews} 条。`;
      $('mChunks').textContent = d.reviews;
      $('corpusCount').textContent = games.length + ' 款';
      importPreview = null;
      importFile = null;
      $('importOptions').hidden = true;
      if (games.length) {
        const q = `${games[0]} 最近一个版本为什么差评这么多？`;
        if (!SUGGESTIONS.some((x) => x.q === q)) {
          SUGGESTIONS.unshift({ tag: '新语料', q });
        }
        renderSuggest();
      }
    } catch (e) {
      importPreview = null;
      $('confirmImport').hidden = true;
      box.className = 'corpus-result bad';
      box.textContent = '上传失败：' + (e && e.message ? e.message : '网络异常');
    } finally {
      importBusy = false;
      controls.forEach((n) => n.disabled = false);
    }
  }

  async function boot() {
    $('sidCrumb').textContent = sessionId;
    try {
      const r = await fetch('/api/health');
      const d = await r.json();
      $('dot').classList.add('live');
      $('statusText').textContent = d.provider === 'mock' ? 'mock 模式（未接模型）' : '已连接';
      $('statusSub').textContent = `模型 ${d.model} · 最多 ${d.max_steps} 步推理`;
      $('mChunks').textContent = d.reviews;
      $('corpusCount').textContent = (d.games || 0) + ' 款';
      $('mSteps').textContent = d.max_steps + ' 步';
      renderTools(d.tools || []);
      if (d.provider === 'mock') {
        $('footNote').textContent = '当前为 mock 模式：回答由规则拼装，接入 API Key 后即为真实模型';
      }
    } catch {
      $('dot').classList.add('dead');
      $('statusText').textContent = '后端未连接';
      $('statusSub').textContent = '请先运行 python -m app.server';
    }
    refreshMemory();
  }

  /* ---------------- 交互绑定 ---------------- */

  const SUGGESTIONS = [
    { tag: '差评归因', q: '归墟 1.3 为什么差评这么多？' },
    { tag: '版本对比', q: '星海清扫队 2.1 和 2.0 对比，差评涨了多少？' },
    { tag: '玩家原话', q: '归墟 1.3 里提到掉帧发烫的评论，举几个例子' },
    { tag: '能力自述', q: '你能做什么？' },
  ];

  function renderSuggest() {
    const box = document.getElementById('suggest');
    if (!box) return;
    box.innerHTML = '';
    SUGGESTIONS.forEach((s) => {
      const card = el('div', 'suggest-card');
      card.appendChild(el('div', 'tag', s.tag));
      card.appendChild(el('div', 'q', s.q));
      card.onclick = () => ask(s.q);
      box.appendChild(card);
    });
  }

  function autoGrow() {
    input.style.height = 'auto';
    input.style.height = Math.min(input.scrollHeight, 168) + 'px';
  }

  sendBtn.onclick = () => {
    const q = input.value.trim();
    if (!q || busy) return;
    input.value = '';
    autoGrow();
    ask(q);
  };

  const uploadBtn = $('uploadBtn');
  const fileInput = $('fileInput');
  if (uploadBtn && fileInput) {
    uploadBtn.addEventListener('click', () => fileInput.click());
    fileInput.addEventListener('change', () => {
      const f = fileInput.files && fileInput.files[0];
      if (f) {
        importFile = null;
        invalidateImport();
        $('importOptions').hidden = true;
        if (f.size > 30 * 1024 * 1024) {
          $('uploadResult').textContent = '文件超过 30MB，请先拆分。';
        } else {
          importFile = f;
          $('importOptions').hidden = false;
          $('importFileName').textContent = f.name;
          $('importGame').value = f.name.replace(/\.[^.]+$/, '').split(/[_\-\s.]+/)[0];
          invalidateImport();
        }
      }
      fileInput.value = '';
    });
  }
  $('previewImport').onclick = () => uploadDataset(false);
  $('confirmImport').onclick = () => uploadDataset(true);
  $('cancelImport').onclick = () => {
    importFile = null;
    invalidateImport();
    $('importOptions').hidden = true;
    $('uploadResult').textContent = '已取消，语料未改变。';
  };
  $('importOptions').querySelectorAll('input, select').forEach((n) => n.addEventListener('input', invalidateImport));

  input.addEventListener('input', autoGrow);
  input.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      sendBtn.click();
    }
  });

  $('traceToggle').onchange = (e) => {
    showTrace = e.target.checked;
    thread.querySelectorAll('.trace').forEach((t) => {
      t.style.display = showTrace ? '' : 'none';
    });
  };

  $('clearBtn').onclick = () => {
    if (busy) return;
    sessionId = 'web-' + Math.random().toString(36).slice(2, 9);
    $('sidCrumb').textContent = sessionId;
    thread.innerHTML = HERO_HTML;
    renderSuggest();
    refreshMemory();
    input.focus();
    toBottom(true);
  };

  const sidebar = $('sidebar');
  const scrim = $('scrim');
  $('menuBtn').onclick = () => {
    sidebar.classList.add('open');
    scrim.classList.add('show');
  };
  scrim.onclick = () => {
    sidebar.classList.remove('open');
    scrim.classList.remove('show');
  };

  renderSuggest();
  boot();
  autoGrow();
  input.focus();

  // 支持用 ?q=xxx 直接提问，方便把某个用例做成链接分享 / 截图
  const preset = new URLSearchParams(location.search).get('q');
  if (preset) setTimeout(() => ask(preset), 260);
})();
