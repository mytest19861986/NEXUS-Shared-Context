const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, 'index.html'), 'utf8');
const script = html.split('<script>')[1].split('</script>')[0].replace(/\bcheckAuth\(\);\s*$/, '');

function parseHtmlAttr(tag, name) {
  const re = new RegExp(`\\b${name}\\s*=\\s*(?:"([^"]*)"|'([^']*)')`, 'i');
  const match = tag.match(re);
  return match ? (match[1] ?? match[2] ?? '') : null;
}

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((ok, fail) => { resolve = ok; reject = fail; });
  return { promise, resolve, reject };
}

function harness() {
  const elements = {};
  const docListeners = Object.create(null);
  let context;
  const makeElement = id => {
    const attrs = Object.create(null);
    const listeners = Object.create(null);
    const el = {
      value: '',
      textContent: '',
      files: [],
      disabled: false,
      hidden: false,
      get className() {
        return attrs.class ?? '';
      },
      set className(val) {
        attrs.class = String(val);
      },
      classList: {
        contains(cls) {
          return String(attrs.class || '').trim().split(/\s+/).filter(Boolean).includes(cls);
        },
        add(...names) {
          const set = new Set(String(attrs.class || '').trim().split(/\s+/).filter(Boolean));
          for (const name of names) if (name) set.add(name);
          attrs.class = [...set].join(' ');
        },
        remove(...names) {
          const drop = new Set(names);
          const next = String(attrs.class || '').trim().split(/\s+/).filter(c => c && !drop.has(c));
          attrs.class = next.join(' ');
        },
        toggle(name, force) {
          const has = el.classList.contains(name);
          const enable = force === undefined ? !has : Boolean(force);
          if (enable) el.classList.add(name);
          else el.classList.remove(name);
          return enable;
        },
      },
      get src() {
        if (!('src' in attrs)) return '';
        return attrs.src === '' ? 'http://127.0.0.1:8126/' : attrs.src;
      },
      set src(val) {
        attrs.src = String(val);
      },
      setAttribute(name, val) {
        attrs[String(name)] = String(val);
      },
      getAttribute(name) {
        const key = String(name);
        return key in attrs ? attrs[key] : null;
      },
      hasAttribute(name) {
        return String(name) in attrs;
      },
      removeAttribute(name) {
        delete attrs[String(name)];
      },
      addEventListener(type, fn) {
        if (typeof fn !== 'function') return;
        const list = listeners[type] ??= [];
        if (!list.includes(fn)) list.push(fn);
      },
      removeEventListener(type, fn) {
        if (!listeners[type]) return;
        listeners[type] = listeners[type].filter(item => item !== fn);
      },
      dispatchEvent(evt) {
        const event = typeof evt === 'string' ? { type: evt } : evt;
        event.target ??= el;
        event.currentTarget = el;
        const handler = el[`on${event.type}`];
        if (typeof handler === 'function') handler.call(el, event);
        for (const fn of [...(listeners[event.type] || [])]) {
          fn.call(el, event);
        }
        return true;
      },
      _listeners: listeners,
    };
    if (id === 'mediaPreview') {
      const imgMatch = html.match(/<img\b[^>]*\bid\s*=\s*["']mediaPreview["'][^>]*>/i);
      if (imgMatch) {
        const cls = parseHtmlAttr(imgMatch[0], 'class');
        if (cls !== null) attrs.class = cls;
        const src = parseHtmlAttr(imgMatch[0], 'src');
        if (src !== null) attrs.src = src;
        const onerr = parseHtmlAttr(imgMatch[0], 'onerror');
        if (onerr !== null) {
          el.onerror = vm.runInContext(`(function(event){ ${onerr} })`, context);
        }
      }
    }
    return el;
  };
  const get = id => elements[id] ??= makeElement(id);
  const requests = [];
  context = vm.createContext({
    document: {
      getElementById: get,
      addEventListener(type, fn) {
        if (typeof fn !== 'function') return;
        (docListeners[type] ??= []).push(fn);
      },
    },
    fetch(url, options) {
      const request = deferred();
      requests.push({ ...request, url, body: options?.body ? JSON.parse(options.body) : null });
      return request.promise;
    },
    btoa: text => Buffer.from(text, 'binary').toString('base64'),
    location: { reload() {} },
    setTimeout() {},
  });
  const run = code => vm.runInContext(code, context);
  run(script);
  for (const fn of docListeners.DOMContentLoaded || []) {
    fn.call(context.document, { type: 'DOMContentLoaded' });
  }
  run('loadState = async () => {}; newBlankDraft()');
  get('origin').value = 'CEO_ORIGINAL';
  get('rights').value = 'CEO_OWNED';
  get('origText').value = 'SYNTHETIC_TEXT';
  function choose(name, read = Promise.resolve(Uint8Array.of(1, 2, 3).buffer), size = 3) {
    get('mediaFile').files = [{ name, size, arrayBuffer: () => read }];
    return run('uploadMedia()');
  }
  return { get, run, choose, requests };
}

const reply = (request, data, status = 200) =>
  request.resolve({ status, ok: status === 200, json: async () => data });
const advance = () => new Promise(resolve => setImmediate(resolve));
const media = id => ({ ok: true, media_asset_id: id, media_digest: String(id), width: 2, height: 2 });

async function restrictedManualAi() {
  const { get, run, requests } = harness();
  run('buildAiPrompt()');
  assert.match(get('aiPromptOut').value, /SYNTHETIC_TEXT/);
  get('aiText').value = 'stale candidate';
  get('origin').value = 'TELEGRAM_DERIVED';
  run('invalidateAiInputs()');
  for (const mode of ['COPY', 'RULES', 'AI_REWRITE', 'HYBRID']) {
    get('mode').value = mode;
    run('buildAiPrompt()');
    assert.equal(get('aiPromptOut').value, '');
    assert.equal(get('aiText').value, '');
    assert.equal(get('aiPromptBtn').disabled, true);
    assert.match(get('actionMsg').textContent, /مجاز نیست/);
  }
  for (const [origin, rights] of [['', ''], ['CEO_ORIGINAL', 'LICENSED'], ['unknown', 'CEO_OWNED']]) {
    get('origin').value = origin;
    get('rights').value = rights;
    run('buildAiPrompt()');
    assert.equal(get('aiPromptOut').value, '');
  }
  const draft = { id: 1, current_revision: 1, content_origin: 'TELEGRAM_DERIVED', content_rights: 'LICENSED' };
  const revision = { draft_id: 1, revision: 1, legacy_unverified: 1, ai_prompt: 'old', ai_manual_text: 'old' };
  get('draftSelect').value = '1';
  run(`stateCache = {drafts: [${JSON.stringify(draft)}], revisions: [${JSON.stringify(revision)}]}; reopenDraft()`);
  assert.equal(get('aiPromptOut').value, '');
  assert.equal(get('aiCompareOut').textContent, '');
  assert.equal(get('previewBtn').disabled, true);
  get('origin').value = 'LICENSED_PARTNER';
  get('rights').value = 'LICENSED';
  get('origText').value = 'SYNTHETIC_LICENSED';
  run('buildAiPrompt()');
  assert.match(get('aiPromptOut').value, /SYNTHETIC_LICENSED/);
  assert.equal(requests.length, 0);
}

async function guardedMediaSave() {
  const { get, run, choose, requests } = harness();
  run("currentDraftId = 1; currentSavedRevision = 1; currentMediaId = 42; isDirty = false;");
  const file = deferred();
  const upload = choose('replacement.png', file.promise);
  assert.equal(get('saveBtn').disabled, true);
  await run('Promise.all([saveDraft(), genPreview(), approvePreview(), publishSnapshot()])');
  assert.equal(requests.length, 0);
  file.resolve(Uint8Array.of(4, 5, 6).buffer);
  await advance();
  assert.equal(requests[0].body.content_b64, 'BAUG');
  run('onDestinationChange()');
  await run('saveDraft()');
  assert.equal(requests.length, 1);
  reply(requests[0], media(99));
  await upload;
  const save = run('saveDraft()');
  assert.equal(requests[1].body.media_asset_id, 99);
  assert.equal(requests[1].body.expected_revision, 1);
  run('onDestinationChange()');
  reply(requests[1], { ok: true, draft_id: 1, revision: 2 });
  await save;
  assert.equal(run('isDirty'), false);
  assert.equal(run('currentMediaDigest'), '99');

  const failed = choose('invalid.png');
  await advance();
  reply(requests[2], { ok: false, error: 'invalid PNG' }, 400);
  await failed;
  await run('saveDraft()');
  assert.equal(requests.length, 3);
  assert.equal(run('currentMediaId'), 0);
  assert.equal(run('isDirty'), true);

  run('removeMedia()');
  const removed = run('saveDraft()');
  assert.equal(requests[3].body.media_asset_id, 0);
  requests[3].reject(new Error('offline'));
  await removed;
  assert.equal(run('isDirty'), true);
  assert.equal(get('saveBtn').disabled, false);
}

async function staleMediaAndPreview() {
  const { get, run, choose, requests } = harness();
  run('currentDraftId = 1; isDirty = false');
  const preview = run('genPreview()');
  const first = choose('first.png');
  await advance();
  const second = choose('second.png');
  await advance();
  reply(requests[2], media(2));
  await second;
  reply(requests[1], media(1));
  reply(requests[0], { ok: true, preview_id: 1 });
  await Promise.all([first, preview]);
  assert.equal(run('currentMediaId'), 2);
  assert.equal(run('currentPreview'), null);

  const removed = choose('removed.png');
  await advance();
  run('removeMedia()');
  reply(requests[3], media(3));
  await removed;
  assert.equal(run('currentMediaId'), 0);

  const switched = choose('switch.png');
  await advance();
  run('newBlankDraft()');
  reply(requests[4], media(4));
  await switched;
  assert.equal(run('currentMediaId'), 0);

  const network = choose('network.png');
  await advance();
  requests[5].reject(new Error('offline'));
  await network;
  assert.equal(get('saveBtn').disabled, true);
  assert.equal(run('mediaState'), 'error');

  const expired = choose('expired.png');
  await advance();
  reply(requests[6], {}, 401);
  await expired;
  assert.equal(run('currentMediaId'), 0);
  assert.equal(run('mediaState'), 'idle');
  assert.equal(get('studio').className, 'hidden');

  await choose('oversize.png', undefined, 2 * 1024 * 1024 + 1);
  assert.equal(requests.length, 7);
  assert.equal(run('mediaState'), 'error');
}

async function logoutAndStaleApproval() {
  const { get, run, choose, requests } = harness();
  run("currentDraftId = 1; currentPreview = {preview_id: 3, preview_digest: 'preview'}; isDirty = false");
  const approval = run('approvePreview()');
  const upload = choose('pending.png');
  await advance();
  reply(requests[0], { ok: true, approval_id: 7 });
  await approval;
  assert.equal(run('currentApprovalId'), null);
  const logout = run('doLogout()');
  reply(requests[1], media(5));
  reply(requests[2], { ok: true });
  await Promise.all([upload, logout]);
  assert.equal(run('currentMediaId'), 0);
  assert.equal(run('currentDraftId'), null);
  assert.equal(get('studio').className, 'hidden');
}

function splitTopLevel(text, delimiter) {
  const parts = [];
  let start = 0;
  let paren = 0;
  let bracket = 0;
  let quote = '';
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quote) {
      if (ch === quote && text[i - 1] !== '\\') quote = '';
      continue;
    }
    if (ch === '"' || ch === "'") quote = ch;
    else if (ch === '(') paren++;
    else if (ch === ')') paren = Math.max(0, paren - 1);
    else if (ch === '[') bracket++;
    else if (ch === ']') bracket = Math.max(0, bracket - 1);
    else if (ch === delimiter && paren === 0 && bracket === 0) {
      parts.push(text.slice(start, i));
      start = i + 1;
    }
  }
  parts.push(text.slice(start));
  return parts;
}

function parseTopLevelCssRules(cssText) {
  const clean = cssText.replace(/\/\*[\s\S]*?\*\//g, '');
  const rules = [];
  let i = 0;
  while (i < clean.length) {
    while (i < clean.length && /\s/.test(clean[i])) i++;
    if (i >= clean.length) break;
    let headerStart = i;
    let quote = '';
    while (i < clean.length) {
      const ch = clean[i];
      if (quote) {
        if (ch === quote && clean[i - 1] !== '\\') quote = '';
        i++;
        continue;
      }
      if (ch === '"' || ch === "'") { quote = ch; i++; continue; }
      if (ch === '{') break;
      i++;
    }
    if (i >= clean.length) break;
    const header = clean.slice(headerStart, i).trim();
    i++; // skip '{'
    const bodyStart = i;
    let depth = 1;
    quote = '';
    while (i < clean.length && depth > 0) {
      const ch = clean[i];
      if (quote) {
        if (ch === quote && clean[i - 1] !== '\\') quote = '';
        i++;
        continue;
      }
      if (ch === '"' || ch === "'") { quote = ch; i++; continue; }
      if (ch === '{') depth++;
      else if (ch === '}') depth--;
      i++;
    }
    const body = clean.slice(bodyStart, i - 1);
    if (!header || header.startsWith('@')) continue;
    const selectors = splitTopLevel(header, ',').map(s => s.trim()).filter(Boolean);
    const declarations = [];
    for (const decl of splitTopLevel(body, ';')) {
      const colon = decl.indexOf(':');
      if (colon < 0) continue;
      const prop = decl.slice(0, colon).trim().toLowerCase();
      let val = decl.slice(colon + 1).trim();
      const impMatch = val.match(/!\s*important\s*$/i);
      const important = Boolean(impMatch);
      if (impMatch) val = val.slice(0, impMatch.index).trim();
      declarations.push({ prop, value: val.toLowerCase(), important });
    }
    rules.push({ selectors, declarations });
  }
  return rules;
}

function tokenizeSelectorParts(selector) {
  const parts = [];
  let i = 0;
  const len = selector.length;
  while (i < len) {
    while (i < len && /\s/.test(selector[i])) i++;
    if (i >= len) break;
    if (selector[i] === '>' || selector[i] === '+' || selector[i] === '~') {
      parts.push({ type: 'comb', value: selector[i] });
      i++;
      continue;
    }
    const start = i;
    let paren = 0;
    let bracket = 0;
    let quote = '';
    while (i < len) {
      const ch = selector[i];
      if (quote) {
        if (ch === quote && selector[i - 1] !== '\\') quote = '';
        i++;
        continue;
      }
      if (ch === '"' || ch === "'") quote = ch;
      else if (ch === '(') paren++;
      else if (ch === ')') paren = Math.max(0, paren - 1);
      else if (ch === '[') bracket++;
      else if (ch === ']') bracket = Math.max(0, bracket - 1);
      else if (paren === 0 && bracket === 0 && (/\s/.test(ch) || ch === '>' || ch === '+' || ch === '~')) break;
      i++;
    }
    const compound = selector.slice(start, i);
    if (parts.length > 0 && parts[parts.length - 1].type === 'compound') {
      parts.push({ type: 'comb', value: ' ' });
    }
    parts.push({ type: 'compound', value: compound });
  }
  return parts;
}

function matchCompound(compound, el) {
  let i = 0;
  let matched = true;
  const spec = [0, 0, 0];
  if (compound[i] === '*') {
    i++;
  } else if (i < compound.length && /[a-zA-Z]/.test(compound[i])) {
    const start = i;
    while (i < compound.length && /[a-zA-Z0-9_-]/.test(compound[i])) i++;
    const tag = compound.slice(start, i).toLowerCase();
    spec[2] += 1;
    if (el.tag !== tag) matched = false;
  }
  while (i < compound.length) {
    const ch = compound[i];
    if (ch === '#') {
      i++;
      const start = i;
      while (i < compound.length && /[a-zA-Z0-9_-]/.test(compound[i])) i++;
      const id = compound.slice(start, i);
      spec[0] += 1;
      if (el.id !== id) matched = false;
    } else if (ch === '.') {
      i++;
      const start = i;
      while (i < compound.length && /[a-zA-Z0-9_-]/.test(compound[i])) i++;
      const cls = compound.slice(start, i);
      spec[1] += 1;
      if (!el.classes.includes(cls)) matched = false;
    } else if (ch === '[') {
      const end = compound.indexOf(']', i);
      if (end < 0) return { matched: false, spec };
      const expr = compound.slice(i + 1, end).trim();
      i = end + 1;
      spec[1] += 1;
      const eq = expr.indexOf('=');
      if (eq < 0) {
        if (!(expr.toLowerCase() in el.attrs)) matched = false;
      } else {
        const attrName = expr.slice(0, eq).trim().toLowerCase();
        const attrVal = expr.slice(eq + 1).trim().replace(/^["']|["']$/g, '');
        if (!(attrName in el.attrs) || el.attrs[attrName] !== attrVal) matched = false;
      }
    } else if (ch === ':') {
      if (compound.startsWith(':not(', i)) {
        i += 5;
        let depth = 1;
        const start = i;
        while (i < compound.length && depth > 0) {
          if (compound[i] === '(') depth++;
          else if (compound[i] === ')') depth--;
          i++;
        }
        const inner = compound.slice(start, i - 1);
        const options = splitTopLevel(inner, ',').map(s => s.trim()).filter(Boolean);
        let bestSpec = [0, 0, 0];
        let anyInnerMatched = false;
        for (const opt of options) {
          const res = matchCompound(opt, el);
          if (compareSpec(res.spec, bestSpec) > 0) bestSpec = res.spec;
          if (res.matched) anyInnerMatched = true;
        }
        spec[0] += bestSpec[0];
        spec[1] += bestSpec[1];
        spec[2] += bestSpec[2];
        if (anyInnerMatched) matched = false;
      } else {
        i++;
        while (i < compound.length && /[a-zA-Z0-9_-]/.test(compound[i])) i++;
        if (compound[i] === '(') {
          let depth = 1;
          i++;
          while (i < compound.length && depth > 0) {
            if (compound[i] === '(') depth++;
            else if (compound[i] === ')') depth--;
            i++;
          }
        }
        spec[1] += 1;
        matched = false;
      }
    } else {
      return { matched: false, spec };
    }
  }
  return { matched, spec };
}

function compareSpec(a, b) {
  for (let i = 0; i < 3; i++) {
    if (a[i] !== b[i]) return a[i] - b[i];
  }
  return 0;
}

function matchSelectorChain(selector, chain) {
  const parts = tokenizeSelectorParts(selector);
  if (parts.length === 0) return { matched: false, spec: [0, 0, 0] };
  const last = parts[parts.length - 1];
  if (last.type !== 'compound') return { matched: false, spec: [0, 0, 0] };
  const totalSpec = [0, 0, 0];
  let idx = chain.length - 1;
  const tailRes = matchCompound(last.value, chain[idx]);
  if (!tailRes.matched) return { matched: false, spec: totalSpec };
  totalSpec[0] += tailRes.spec[0];
  totalSpec[1] += tailRes.spec[1];
  totalSpec[2] += tailRes.spec[2];
  for (let p = parts.length - 2; p >= 0; p -= 2) {
    const comb = parts[p];
    const ancPart = parts[p - 1];
    if (!comb || comb.type !== 'comb' || !ancPart || ancPart.type !== 'compound') {
      return { matched: false, spec: totalSpec };
    }
    if (comb.value === '>') {
      idx--;
      if (idx < 0) return { matched: false, spec: totalSpec };
      const r = matchCompound(ancPart.value, chain[idx]);
      if (!r.matched) return { matched: false, spec: totalSpec };
      totalSpec[0] += r.spec[0];
      totalSpec[1] += r.spec[1];
      totalSpec[2] += r.spec[2];
    } else if (comb.value === ' ') {
      let found = false;
      while (--idx >= 0) {
        const r = matchCompound(ancPart.value, chain[idx]);
        if (r.matched) {
          totalSpec[0] += r.spec[0];
          totalSpec[1] += r.spec[1];
          totalSpec[2] += r.spec[2];
          found = true;
          break;
        }
      }
      if (!found) return { matched: false, spec: totalSpec };
    } else {
      return { matched: false, spec: totalSpec };
    }
  }
  return { matched: true, spec: totalSpec };
}

function resolveCssDisplay(cssText, chain) {
  const rules = parseTopLevelCssRules(cssText);
  let winner = null;
  let order = 0;
  for (const rule of rules) {
    for (const sel of rule.selectors) {
      const m = matchSelectorChain(sel, chain);
      if (!m.matched) continue;
      for (const decl of rule.declarations) {
        order++;
        if (decl.prop !== 'display') continue;
        const candidate = { important: decl.important, spec: m.spec, order, value: decl.value };
        if (!winner) {
          winner = candidate;
          continue;
        }
        if (candidate.important !== winner.important) {
          if (candidate.important) winner = candidate;
          continue;
        }
        const cmp = compareSpec(candidate.spec, winner.spec);
        if (cmp > 0 || (cmp === 0 && candidate.order > winner.order)) {
          winner = candidate;
        }
      }
    }
  }
  return winner ? winner.value : null;
}

async function cssThumbHiddenDisplay() {
  const styleText = html.split('<style>')[1].split('</style>')[0];
  const imgTag = html.match(/<img\b[^>]*\bid\s*=\s*["']mediaPreview["'][^>]*>/i);
  assert.ok(imgTag, 'mediaPreview img tag must exist in index.html');
  const initialClasses = (parseHtmlAttr(imgTag[0], 'class') || '').trim().split(/\s+/).filter(Boolean);
  assert.ok(initialClasses.includes('thumb'), 'mediaPreview must initially carry thumb class');
  assert.ok(initialClasses.includes('hidden'), 'mediaPreview must initially carry hidden class');
  assert.equal(parseHtmlAttr(imgTag[0], 'src'), null, 'mediaPreview must not have initial src attribute');

  const studio = { tag: 'div', id: 'studio', classes: [], attrs: { id: 'studio' } };
  const card = { tag: 'div', id: '', classes: ['card'], attrs: { class: 'card' } };
  const hiddenImg = {
    tag: 'img',
    id: 'mediaPreview',
    classes: ['thumb', 'hidden'],
    attrs: { id: 'mediaPreview', class: 'thumb hidden' },
  };
  const visibleImg = {
    tag: 'img',
    id: 'mediaPreview',
    classes: ['thumb'],
    attrs: { id: 'mediaPreview', class: 'thumb', src: `/api/media/${'a'.repeat(64)}` },
  };
  const hiddenDiv = { tag: 'div', id: '', classes: ['hidden'], attrs: { class: 'hidden' } };

  assert.equal(
    resolveCssDisplay(styleText, [studio, card, hiddenImg]),
    'none',
    'img.thumb.hidden must resolve to display: none rather than being overridden by img.thumb'
  );
  assert.equal(
    resolveCssDisplay(styleText, [hiddenDiv]),
    'none',
    '.hidden must resolve to display: none'
  );
  assert.notEqual(
    resolveCssDisplay(styleText, [studio, card, visibleImg]),
    'none',
    'img.thumb without hidden must remain visible'
  );
}

function assertPreviewHidden(img, phase) {
  assert.equal(
    img.classList.contains('hidden'),
    true,
    `${phase}: mediaPreview must retain hidden class`
  );
  assert.equal(
    img.hasAttribute('src'),
    false,
    `${phase}: mediaPreview must remove src attribute rather than leaving empty src=""`
  );
  assert.equal(img.getAttribute('src'), null, `${phase}: mediaPreview getAttribute('src') must be null`);
  assert.equal(img.src, '', `${phase}: mediaPreview.src must be empty`);
}

function assertPreviewVisible(img, digest, phase) {
  assert.equal(
    img.classList.contains('hidden'),
    false,
    `${phase}: mediaPreview must remove hidden class on valid media`
  );
  assert.equal(
    img.classList.contains('thumb'),
    true,
    `${phase}: mediaPreview must preserve thumb class`
  );
  assert.equal(
    img.getAttribute('src'),
    `/api/media/${digest}`,
    `${phase}: mediaPreview src must point to /api/media/<digest>`
  );
  assert.equal(img.src, `/api/media/${digest}`, `${phase}: mediaPreview.src property must match digest URL`);
}

async function mediaPreviewStateTransitions() {
  const { get, run, choose, requests } = harness();
  const img = get('mediaPreview');
  assertPreviewHidden(img, 'initial empty draft');

  const d1 = '1'.repeat(64);
  const file1 = deferred();
  const up1 = choose('first.png', file1.promise);
  assert.equal(run('mediaState'), 'pending');
  assertPreviewHidden(img, 'uploadMedia pending file read');
  file1.resolve(Uint8Array.of(137, 80, 78, 71).buffer);
  await advance();
  assert.equal(run('mediaState'), 'pending');
  assertPreviewHidden(img, 'uploadMedia pending HTTP upload');
  reply(requests[0], { ok: true, media_asset_id: 11, media_digest: d1, width: 2, height: 2 });
  await up1;
  assert.equal(run('mediaState'), 'ready');
  assertPreviewVisible(img, d1, 'uploadMedia valid success');

  const upErr = choose('bad.png');
  assertPreviewHidden(img, 'replacement upload pending clears prior visible preview');
  await advance();
  reply(requests[1], { ok: false, error: 'invalid PNG' }, 400);
  await upErr;
  assert.equal(run('mediaState'), 'error');
  assertPreviewHidden(img, 'uploadMedia HTTP 400 error');

  const d2 = '2'.repeat(64);
  const up2 = choose('second.png');
  await advance();
  reply(requests[2], { ok: true, media_asset_id: 12, media_digest: d2, width: 2, height: 2 });
  await up2;
  assertPreviewVisible(img, d2, 'uploadMedia recovery success');

  await choose('oversize.png', undefined, 2 * 1024 * 1024 + 1);
  assert.equal(run('mediaState'), 'error');
  assertPreviewHidden(img, 'uploadMedia oversize error');

  const d3 = '3'.repeat(64);
  const up3 = choose('third.png');
  await advance();
  reply(requests[3], { ok: true, media_asset_id: 13, media_digest: d3, width: 2, height: 2 });
  await up3;
  assertPreviewVisible(img, d3, 'before network error');

  const upNetErr = choose('network.png');
  await advance();
  requests[4].reject(new Error('offline'));
  await upNetErr;
  assert.equal(run('mediaState'), 'error');
  assertPreviewHidden(img, 'uploadMedia network error');

  const d4 = '4'.repeat(64);
  const up4 = choose('fourth.png');
  await advance();
  reply(requests[5], { ok: true, media_asset_id: 14, media_digest: d4, width: 2, height: 2 });
  await up4;
  assertPreviewVisible(img, d4, 'before onerror');

  const hasErrorHandler =
    typeof img.onerror === 'function' ||
    (Array.isArray(img._listeners.error) && img._listeners.error.length > 0);
  assert.equal(hasErrorHandler, true, 'mediaPreview must register an onerror/error handler');
  img.dispatchEvent({ type: 'error' });
  assertPreviewHidden(img, 'after mediaPreview onerror decode failure');

  const d5 = '5'.repeat(64);
  const up5 = choose('fifth.png');
  await advance();
  reply(requests[6], { ok: true, media_asset_id: 15, media_digest: d5, width: 2, height: 2 });
  await up5;
  assertPreviewVisible(img, d5, 'before removeMedia');
  run('removeMedia()');
  assertPreviewHidden(img, 'after removeMedia');

  const d6 = '6'.repeat(64);
  const up6 = choose('sixth.png');
  await advance();
  reply(requests[7], { ok: true, media_asset_id: 16, media_digest: d6, width: 2, height: 2 });
  await up6;
  assertPreviewVisible(img, d6, 'before newDraft/newBlankDraft');
  run('typeof newDraft === "function" ? newDraft() : newBlankDraft()');
  assertPreviewHidden(img, 'after newDraft/newBlankDraft');

  const d7 = '7'.repeat(64);
  const draftWithMedia = {
    id: 21,
    current_revision: 1,
    title: 'with media',
    original_text: 'SYNTHETIC',
    content_origin: 'CEO_ORIGINAL',
    content_rights: 'CEO_OWNED',
  };
  const revWithMedia = {
    draft_id: 21,
    revision: 1,
    mode: 'COPY',
    media_asset_id: 17,
    media_digest: d7,
    revision_digest: 'rev21',
  };
  const draftNoMedia = {
    id: 22,
    current_revision: 1,
    title: 'empty media',
    original_text: 'SYNTHETIC',
    content_origin: 'CEO_ORIGINAL',
    content_rights: 'CEO_OWNED',
  };
  const revNoMedia = {
    draft_id: 22,
    revision: 1,
    mode: 'COPY',
    media_asset_id: 0,
    media_digest: '',
    revision_digest: 'rev22',
  };
  run(`stateCache = { drafts: ${JSON.stringify([draftWithMedia, draftNoMedia])}, revisions: ${JSON.stringify([revWithMedia, revNoMedia])} };`);
  get('draftSelect').value = '21';
  run('reopenDraft()');
  assertPreviewVisible(img, d7, 'reopenDraft with valid media');
  get('draftSelect').value = '22';
  run('reopenDraft()');
  assertPreviewHidden(img, 'reopenDraft with empty media');
}

(async () => {
  let failures = 0;
  for (const test of [
    restrictedManualAi,
    guardedMediaSave,
    staleMediaAndPreview,
    logoutAndStaleApproval,
    cssThumbHiddenDisplay,
    mediaPreviewStateTransitions,
  ]) {
    try {
      await test();
      console.log(`PASS ${test.name}`);
    } catch (error) {
      failures++;
      console.error(`FAIL ${test.name}:`, error);
    }
  }
  if (failures > 0) process.exitCode = 1;
})();
