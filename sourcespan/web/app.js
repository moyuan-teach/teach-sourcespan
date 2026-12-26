'use strict';

const $ = id => document.getElementById(id);
const all = selector => Array.from(document.querySelectorAll(selector));
const label = (id, value) => { $(id).textContent = value; };
const elt = (tag, style, ...children) => {
  const node = document.createElement(tag);
  node.className = style;
  node.append(...children);
  return node;
};
const stats = fields => elt('div', 'stats', ...Object.entries(fields).map(
  ([title, value]) => elt('div', '', title, elt('b', '', String(value ?? '—')))
));
const entry = (title, sub, action) => elt('div', 'entry',
  elt('div', '', elt('strong', '', title), elt('small', '', sub)), action);
const stamp = value => new Date(value).toLocaleString('zh-CN', {hour12: false});
const badge = ok => elt('span', ok ? 'pill' : 'pill warn', ok ? '有证据' : '已拒答');
const modes = {hybrid: '混合检索', keyword: '关键词', vector: '向量'};
const changes = {publish: '发布', delete: '删除', restore: '恢复', unchanged: '内容未变'};

let token = '', me, docs = [], demo = false, controller = new AbortController();
let timer, editing, batch;
function notice(message) {
  label('notice', message);
  $('notice').showPopover();
  clearTimeout(timer);
  timer = setTimeout(() => $('notice').hidePopover(), 4200);
}

async function pending(button, action) {
  if (button?.disabled) return;
  if (button) button.disabled = true;
  try { await action(); }
  catch (error) {
    if (error.name !== 'AbortError') notice(error.message);
  } finally {
    if (button) button.disabled = false;
  }
}

function submit(id, action) {
  $(id).onsubmit = event => {
    event.preventDefault();
    pending($(id).querySelector('button.primary'), action);
  };
}

function button(title, action, style = '') {
  const node = elt('button', style, title);
  node.type = 'button';
  node.onclick = () => pending(node, action);
  return node;
}

async function api(path, data, method = data ? 'POST' : 'GET') {
  const {signal} = controller;
  const headers = token ? {Authorization: 'Bearer ' + token} : {};
  if (data) headers['Content-Type'] = 'application/json';
  const response = await fetch('/api/' + path, {
    method, headers, body: JSON.stringify(data), signal, credentials: 'omit'
  });
  const result = await response.json().catch(() => ({}));
  signal.throwIfAborted();
  if (response.status === 401) reset();
  if (!response.ok) throw new Error(result.error || '请求失败，请稍后再试。');
  return result;
}

function reset() {
  controller.abort();
  controller = new AbortController();
  $('notice').hidePopover();
  all('dialog').forEach(dialog => dialog.close());
  token = '';
  docs = [];
  me = editing = batch = null;
  $('revise').onclick = null;
  all('form').forEach(form => form.reset());
  for (const id of ['results', 'documents', 'metrics', 'versions', 'requests', 'original',
    'drilled', 'summary', 'tenant', 'user', 'viewerTitle', 'viewerMeta', 'overview',
    'collection', 'cases']) $(id).replaceChildren();
  $('filter').value = '';
  $('shell').hidden = true;
  $('welcome').hidden = false;
}

async function login() {
  const input = $('token').value.trim(), persona = $('persona').value;
  reset();
  token = demo ? (await api('demo/session', {persona})).token : input;
  me = await api('me');
  label('tenant', me.tenant);
  label('user', me.name + (me.role === 'admin' ? ' · 管理员' : ' · 读者'));
  label('environment', demo ? '临时演示' : '本机数据库');
  $('logout').hidden = demo;
  $('persona').hidden = $('samples').hidden = !demo;
  all('.admin').forEach(node => { node.hidden = me.role !== 'admin'; });
  await loadDocs();
  $('welcome').hidden = true;
  $('shell').hidden = false;
  await navigate('ask');
  $('cases').value = JSON.stringify([
    {question: '退款申请多久到账', expected: ['returns']},
    {question: '电子发票', expected: ['invoice']},
    {question: '快递单号', expected: ['shipping']},
    {question: '数据快照', expected: ['backup']},
    {question: '火星着陆点坐标', refuse: true}
  ], null, 2);
  if (demo) {
    $('question').value = '退款申请多久到账';
    $('search').requestSubmit();
  }
}

submit('login', login);
$('logout').onclick = reset;
$('persona').onchange = () => pending($('persona'), login);
all('[data-close]').forEach(b => { b.onclick = () => b.closest('dialog').close(); });
all('[data-page]').forEach(b => { b.onclick = () => pending(b, () => navigate(b.dataset.page)); });

async function navigate(page) {
  all('section').forEach(section => { section.hidden = section.id !== page; });
  all('[data-page]').forEach(b => b.setAttribute('aria-current', String(b.dataset.page === page)));
  label('page', $(page).querySelector('h1').textContent);
  if (page === 'docs') await loadDocs();
  if (page === 'history') await historyList();
  if (page === 'traces') {
    const {items} = await api('traces');
    $('requests').replaceChildren(...items.map(t => entry(t.id,
      [stamp(t.created), modes[t.mode], t.ms + ' ms', t.hits + ' 条引用'].join(' · '),
      badge(t.status === 'answered'))));
    if (!items.length) $('requests').append(elt('div', 'entry', '发起一次提问后可在此查看。'));
  }
}

// The answer and the highlighted source are built from verified literal slices.
function renderAnswer(result) {
  const {trace, status, citations, answer} = result;
  const ok = status === 'answered';
  const panel = elt('div', 'card');
  const left = elt('div', 'card', elt('div', 'row between',
    elt('h2', '', '检索结果'), badge(ok)));
  const refs = elt('div', 'references');
  function select(i) {
    [...refs.children].forEach((node, index) => node.classList.toggle('active', index === i));
    const c = citations[i];
    panel.replaceChildren(
      elt('div', 'row between', elt('h2', '', '证据详情'), elt('span', 'tag', '引用 ' + (i + 1))),
      elt('div', 'divider'), elt('h3', '', c.title),
      elt('small', 'muted mono', c.key + ' / v' + c.version + ' · ' + c.start + '–' + c.end),
      elt('div', 'quote', c.quote), button('定位原文 ↗', () => view(c.key, c)),
      elt('div', 'divider'), elt('h3', '', '排序依据'),
      stats({'BM25': c.bm25.toFixed(2), '余弦相似度': c.cosine.toFixed(3),
        'RRF': c.rrf.toFixed(4)}),
      elt('p', 'small', '词项覆盖率 ' + (c.coverage * 100).toFixed(1) +
        '% · 关键词排名 ' + (c.bm25_rank ?? '—') + ' · 向量排名 ' + (c.cosine_rank ?? '—')));
  }
  if (ok) {
    citations.forEach((c, i) => {
      const marker = button('[' + (i + 1) + ']', () => {
        select(i);
        panel.scrollIntoView({block: 'nearest'});
      });
      marker.setAttribute('aria-label', '检查引用 ' + (i + 1));
      left.append(elt('div', 'answer', marker, c.quote));
      const ref = button('', () => select(i), 'reference');
      ref.append(elt('div', 'row', elt('strong', '', (i + 1) + '. ' + c.title),
        elt('span', 'tag', 'v' + c.version)), elt('span', 'mono muted',
        c.collection + ' / ' + c.key + ' · 分块 ' + (c.ordinal + 1)));
      refs.append(ref);
    });
    left.append(elt('h3', '', '引用来源 · ' + citations.length), refs);
    select(0);
  } else {
    left.append(elt('div', 'answer', answer));
    panel.append(elt('h2', '', '排查建议'), elt('p', '',
      '尝试缩短问题，在文档库核对可搜索的关键词，或选择其他检索模式。'),
      button('查看文档库 →', () => navigate('docs')));
  }
  left.append(elt('div', 'divider'), elt('strong', 'small', modes[trace.mode] + ' · ' +
    (trace.selection === 'model' ? '模型选段' : '原文摘录') + ' · ' + trace.ms + ' ms'),
    elt('p', 'small', '可见 ' + trace.visible_chunks + ' 块 · ' +
      (trace.candidate_strategy === 'postings' ? '倒排召回 ' : '扫描 ') +
      trace.candidate_chunks + ' 块 · 跳过风险文本 ' +
      trace.excluded_unsafe + ' 块 · 达到阈值 ' + (trace.qualified_chunks || 0) + ' 块'),
    elt('small', 'mono muted', 'ID ' + trace.id));
  const warnings = {selector_unavailable: '模型选段不可用，已返回原文摘录。',
    embedding_unavailable: '向量服务不可用，已降级到关键词检索。',
    embedding_model_mismatch: '向量空间不匹配，部分分块未参与向量排序。'};
  trace.warnings.forEach(w => left.append(elt('p', 'danger', warnings[w] || w)));
  $('results').replaceChildren(left, panel);
}

submit('search', async () => {
  $('results').replaceChildren();
  renderAnswer(await api('query', {question: $('question').value, k: Number($('top').value),
    mode: $('mode').value, collection: $('collection').value || null}));
});
all('#samples button').forEach(b => {
  b.onclick = () => { $('question').value = b.textContent; $('search').requestSubmit(); };
});

async function loadDocs() {
  docs = (await api('documents')).items;
  const collections = [...new Set(docs.map(d => d.collection))].sort();
  const prior = $('collection').value;
  $('collection').replaceChildren(new Option('全部集合', ''),
    ...collections.map(name => new Option(name, name)));
  if (collections.includes(prior)) $('collection').value = prior;
  label('summary', docs.length + ' 篇可读文档 · ' + collections.length + ' 个集合 · 向量 ' + me.embedding);
  listDocs();
}

function listDocs() {
  const q = $('filter').value.toLowerCase().trim();
  const filtered = docs.filter(d => [d.title, d.key, d.collection].join(' ').toLowerCase().includes(q));
  $('documents').replaceChildren(...filtered.map(d => {
    const row = button('', () => view(d.key), 'entry');
    row.append(elt('div', '', elt('strong', '', d.title), elt('small', '',
      [d.collection + ' / ' + d.key, d.characters + ' 字', d.chunks + ' 块', stamp(d.created)].join(' · '))),
      elt('span', 'tag', 'v' + d.version));
    return row;
  }));
  if (!filtered.length) $('documents').append(elt('div', 'entry', '没有匹配的可读文档。'));
}
$('filter').oninput = listDocs;

async function view(key, citation, version) {
  const doc = await api('documents/' + key + (version ? '/versions/' + version : ''));
  if (citation && doc.version !== citation.version) throw new Error('引用版本已更新，请重新检索。');
  label('viewerTitle', doc.title);
  label('viewerMeta', [key, 'v' + doc.version, doc.collection, doc.chunks + ' 块',
    stamp(doc.created), doc.readers && '读者 ' + doc.readers.join(', ')].filter(Boolean).join(' · '));
  const source = $('original');
  if (citation) {
    const chars = Array.from(doc.text);
    const {start, end} = citation;
    source.replaceChildren(chars.slice(0, start).join(''), elt('mark', '', chars.slice(start, end).join('')),
      chars.slice(end).join(''));
  } else {
    source.textContent = doc.text;
  }
  $('revise').hidden = me.role !== 'admin' || !!version;
  $('revise').onclick = () => { $('viewer').close(); edit(doc); };
  $('viewer').showModal();
  source.scrollTop = 0;
  source.querySelector('mark')?.scrollIntoView({block: 'nearest'});
}

function setBatch(value) {
  batch = value;
  $('fields').hidden = !!batch;
  all('#fields input,#fields textarea').forEach(input => { input.disabled = !!batch; });
  label('overview', batch ? '批量导入 ' + batch.length + ' 篇文档，全部成功才会写入。' : '');
}

function edit(doc) {
  $('edit').reset();
  setBatch(null);
  editing = doc;
  label('editorTitle', doc ? '编辑文档 · v' + doc.version : '导入文档');
  $('upload').hidden = $('key').readOnly = !!doc;
  $('delete').hidden = !doc;
  $('group').value = doc?.collection || 'general';
  $('readers').value = doc?.readers.join(', ') || me.name;
  for (const id of ['key', 'title', 'text']) $(id).value = doc?.[id] || '';
  $('editor').showModal();
}
$('create').onclick = () => edit(null);
$('file').onchange = () => pending($('edit').querySelector('.primary'), async () => {
  setBatch(null);
  const file = $('file').files[0];
  if (!file) return;
  if (file.size > 1_000_000) throw new Error('请拆分为小于 1 MB 的文件。');
  const {signal} = controller;
  const content = new TextDecoder('utf-8', {fatal: true}).decode(await file.arrayBuffer());
  signal.throwIfAborted();
  if ($('file').files[0] !== file || !$('editor').open) return;
  if (/\.json$/i.test(file.name)) {
    const entries = JSON.parse(content);
    if (!Array.isArray(entries) || !entries.length) throw new Error('请提供 JSON 文档数组。');
    setBatch(entries);
  } else {
    $('title').value = file.name.replace(/\.[^.]+$/, '');
    $('key').value = 'doc-' + Date.now();
    $('text').value = content;
  }
});

async function changed(message) {
  $('editor').close();
  $('results').replaceChildren();
  $('metrics').replaceChildren();
  $('filter').value = '';
  notice(message);
  await navigate('docs');
}

submit('edit', async () => {
  if (batch) {
    if (!confirm('确认提交 ' + batch.length + ' 篇文档及文件内指定的读者权限？')) return;
    await api('ingest', {documents: batch});
    return changed('批量导入成功。');
  }
  const result = await api('documents', {
    key: $('key').value, title: $('title').value, text: $('text').value, collection: $('group').value,
    readers: $('readers').value.split(',').map(s => s.trim()), expected_version: editing?.version || 0
  });
  await changed(changes[result.operation] + ' · ' + result.key + ' v' + result.version);
});
$('delete').onclick = () => pending($('delete'), async () => {
  if (!confirm('确认删除当前文档？可在版本记录中恢复。')) return;
  await api('documents/' + editing.key, {expected_version: editing.version}, 'DELETE');
  await changed('文档已删除。');
});

async function historyList() {
  const {items} = await api('history');
  const heads = new Map(items.filter(v => v.current).map(v => [v.key, v.version]));
  $('versions').replaceChildren(...items.map(v => {
    const actions = elt('div', 'actions');
    if (v.operation !== 'delete') {
      actions.append(button('原文', () => view(v.key, null, v.version)));
      if (!v.current) actions.append(button('恢复', async () => {
        if (!confirm('将 ' + v.key + ' 的 v' + v.version + ' 正文恢复为新版本？')) return;
        await api('documents/' + v.key + '/restore',
          {expected_version: heads.get(v.key), version: v.version});
        await changed('已恢复正文，保留最新权限。');
      }));
    }
    if (v.current) actions.append(elt('span', 'tag', '当前'));
    return entry(v.title + ' · v' + v.version, [v.key, changes[v.operation], v.author, stamp(v.created)].join(' · '), actions);
  }));
}
$('drill').onclick = () => pending($('drill'), async () => {
  const r = await api('drill', {});
  label('drilled', '回滚成功 · 文档标识数 ' + r.before + ' → ' + r.staged + ' → ' + r.after);
});

submit('evaluate', async () => {
  $('metrics').replaceChildren();
  const r = await api('evaluate', {cases: JSON.parse($('cases').value), mode: $('evalmode').value, k: 3});
  $('metrics').replaceChildren(stats({'通过': r.passed + '/' + r.total,
    '召回率@3': r.recall, MRR: r.mrr, 'nDCG@3': r.ndcg, '拒答准确率': r.refusal_accuracy,
    'P95 ms': r.p95_ms}),
    elt('div', 'card list', ...r.cases.map(c => entry(c.question,
      (c.ranked.join(' → ') || '无候选') + ' · ' + c.ms + ' ms',
      elt('div', 'row', badge(c.status === 'answered'), c.passed ? '✓ 通过' : '✕ 未通过')))));
});

pending(null, async () => {
  demo = (await api('health')).demo;
  if (demo) await login();
});
