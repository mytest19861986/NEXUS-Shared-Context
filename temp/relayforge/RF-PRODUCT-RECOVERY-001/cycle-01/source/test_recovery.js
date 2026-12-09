const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const script = fs.readFileSync(path.join(__dirname, 'index.html'), 'utf8')
  .split('<script>')[1].split('</script>')[0].replace(/\bcheckAuth\(\);\s*$/, '');

function deferred() {
  let resolve;
  let reject;
  const promise = new Promise((ok, fail) => { resolve = ok; reject = fail; });
  return { promise, resolve, reject };
}

function harness() {
  const elements = {};
  const get = id => elements[id] ??= { value: '', textContent: '', files: [] };
  const requests = [];
  const context = vm.createContext({
    document: { getElementById: get },
    fetch(url, options) {
      const request = deferred();
      requests.push({ ...request, url, body: JSON.parse(options.body) });
      return request.promise;
    },
    btoa: text => Buffer.from(text, 'binary').toString('base64'),
    location: { reload() {} },
    setTimeout() {},
  });
  const run = code => vm.runInContext(code, context);
  run(script);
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

(async () => {
  for (const test of [restrictedManualAi, guardedMediaSave, staleMediaAndPreview, logoutAndStaleApproval]) {
    await test();
    console.log(`PASS ${test.name}`);
  }
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
