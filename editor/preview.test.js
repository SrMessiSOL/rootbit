// The editor API is a double. The extension process and installed stdio compiler are real.
const { test } = require('node:test');
const assert = require('node:assert/strict');
const { readFileSync } = require('node:fs');
const { join } = require('node:path');
const { activate } = require('./extension.js');

test('an untrusted workspace does not start the compiler or register providers', () => {
  const subscriptions = [];
  activate({ subscriptions }, { workspace: { isTrusted: false } });
  assert.deepEqual(subscriptions, []);
});

test('live Developer Preview diagnostics and completion on unsaved buffers', { timeout: 60000 }, async t => {
  let open, change, close, provider, triggers, diagnostics;
  const warnings = [];
  const subscriptions = [];
  const doc = {
    languageId: 'rootbit', uri: 'untitled:preview.root', isDirty: true,
    version: 0, getText() { return this.text; }, validateRange: range => range,
  };
  activate({ subscriptions }, {
    workspace: {
      isTrusted: true, textDocuments: [], getConfiguration: () => ({ get: (_, value) => value }),
      onDidOpenTextDocument: callback => { open = callback; },
      onDidChangeTextDocument: callback => { change = callback; },
      onDidCloseTextDocument: callback => { close = callback; },
    },
    window: { showWarningMessage: message => warnings.push(message) },
    languages: {
      createDiagnosticCollection: () => ({
        set: (_, issues) => { diagnostics = issues; },
        delete: () => { diagnostics = undefined; },
        clear: () => { diagnostics = undefined; },
      }),
      registerDefinitionProvider() {},
      registerDocumentSymbolProvider() {},
      registerCompletionItemProvider: (_, instance, ...chars) => {
        provider = instance;
        triggers = chars;
      },
    },
    Range: class { constructor(...coords) { this.coords = coords; } },
    Diagnostic: class { constructor(range, message) { Object.assign(this, { range, message }); } },
    DiagnosticSeverity: { Error: 0 },
    CompletionItem: class { constructor(label) { this.label = label; } },
  });
  t.after(() => subscriptions.forEach(s => s?.dispose?.()));
  assert.deepEqual(triggers, ['.', ':']);

  // The response follows publishDiagnostics on the same stream and flushes the editor debounce.
  function edit(text, prefix = '') {
    doc.text = text;
    doc.version++;
    if (doc.version === 1) open(doc);
    else change({ document: doc });
    const line = text.split('\n').findIndex(s => s.startsWith(prefix));
    assert.ok(line >= 0, prefix);
    return provider.provideCompletionItems(doc, { line, character: prefix.length });
  }
  const labels = items => items.map(i => i.label);
  const source = path => readFileSync(join(__dirname, '..', path), 'utf8').replaceAll('\r\n', '\n');
  const counter = source('rb/templates/counter.root');
  const vault = source('examples/custody/vault/0_open.root');
  const fields = await edit(counter, 'state.v');
  assert.deepEqual(warnings, []);
  assert.deepEqual(diagnostics, []);
  assert.deepEqual(labels(fields), ['value']);
  assert.match(fields[0].detail, /state\.value.*u64/);
  assert.deepEqual(labels(await edit(counter, 'input amount:')), ['pubkey', 'u64', 'u8']);

  await edit(counter.replace('state.value =', 'state.vlaue ='));
  assert.equal(diagnostics[0].source, 'rootbit');
  assert.match(diagnostics[0].message, /unknown field 'state\.vlaue'/);
  assert.match(diagnostics[0].message, /Did you mean state\.value/);
  assert.deepEqual(diagnostics[0].range.coords, [4, 0, 4, 'state.vlaue'.length]);
  await edit(counter.replace(' mut owned', ' owned'));
  assert.match(diagnostics[0].message, /Check the target field and its account permissions/);
  await edit(counter.replace('accept', ''));
  assert.match(diagnostics[0].message, /End the program with accept/);
  assert.equal(diagnostics[0].range.coords[0], 4);
  const obsolete = edit(counter, 'state.');
  const token = await edit(vault, 'require custody.');
  assert.deepEqual(await obsolete, []);
  assert.deepEqual(diagnostics, []);
  assert.ok(token.some(i => i.label === 'authority' && i.detail.includes('pubkey')));
  assert.ok(!labels(token).includes('remaining'));
  assert.ok(labels(await edit(vault, 'input tag:')).includes('i128'));
  assert.deepEqual(labels(await edit(vault, 'account state fresh ')), ['mut']);
  assert.deepEqual(labels(await edit(vault, 'account custody mut to')), ['token', 'token2022']);

  const named = counter.replace('require amount > 0',
    'error InvalidAmount = 7002\nrequire amount > 0 else InvalidAmount');
  const errors = await edit(named, 'require amount > 0 else ');
  assert.deepEqual(labels(errors), ['InvalidAmount']);
  assert.equal(errors[0].detail, 'Error 7002');
  await edit(named.replace('else InvalidAmount', 'else InvalidInput'));
  assert.match(diagnostics[0].message, /unknown error InvalidInput/);
  assert.deepEqual(diagnostics[0].range.coords, [4, 24, 4, 36]);
  assert.deepEqual(await edit(counter + '\n# state.', '# state.'), []);
  assert.deepEqual(await edit(vault, 'pda state = ["vault'), []);
  assert.deepEqual(diagnostics, []);
  close(doc);
  assert.equal(diagnostics, undefined);
  assert.deepEqual(warnings, []);
});
