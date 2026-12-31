const { spawn } = require('node:child_process');

exports.activate = function (ctx, vscode = require('vscode')) {
  if (!vscode.workspace.isTrusted) return;
  const exe = vscode.workspace.getConfiguration('rootbit').get('compiler', 'rootbit');
  const child = spawn(exe, ['lsp'], {shell:false, stdio:['pipe','pipe','ignore']});
  const collection = vscode.languages.createDiagnosticCollection('rootbit');
  const pending = new Map(), timers = new Map(), docs = new Map();
  let buffer = Buffer.alloc(0), id = 0, stopped = false;

  function stop(err) {
    if (stopped) return;
    stopped = true;
    child.kill();
    for (const resolve of pending.values()) resolve([]);
    for (const timer of timers.values()) clearTimeout(timer);
    pending.clear();
    collection.clear();
    if (err) vscode.window.showWarningMessage('Rootbit LSP stopped: ' + err.message);
  }
  function send(method, params, id) {
    if (stopped) return;
    const body = JSON.stringify({jsonrpc:'2.0',id,method,params});
    child.stdin.write('Content-Length: ' + Buffer.byteLength(body) + '\r\n\r\n' + body);
  }
  function receive(msg) {
    if (msg.id === 0 && msg.result?.capabilities?.experimental?.rootbitProfile !== 'experimental') {
      stop(new Error('Set rootbit.compiler to the Developer Preview executable and reload the window.'));
      return;
    }
    if (pending.has(msg.id)) {
      pending.get(msg.id)(msg.result || []);
      pending.delete(msg.id);
    }
    if (msg.method !== 'textDocument/publishDiagnostics') return;
    const {uri, version, diagnostics} = msg.params;
    const doc = docs.get(uri);
    if (!doc || doc.version !== version) return;
    collection.set(doc.uri, diagnostics.map(d => {
      const {start, end} = d.range;
      const range = doc.validateRange(new vscode.Range(start.line, start.character, end.line, end.character));
      const problem = new vscode.Diagnostic(range, d.message, vscode.DiagnosticSeverity.Error);
      problem.source = d.source;
      return problem;
    }));
  }
  child.on('error', stop);
  child.stdin.on('error', stop);
  child.on('close', () => stop(new Error('Check the configured rootbit executable.')));
  child.stdout.on('data', data => {
    buffer = Buffer.concat([buffer,data]);
    try {
      while (true) {
        const i = buffer.indexOf('\r\n\r\n');
        if (i < 0) break;
        const size = Number(buffer.toString('ascii',0,i).match(/Content-Length:\s*(\d+)/i)[1]);
        if (buffer.length < i+4+size) break;
        receive(JSON.parse(buffer.toString('utf8',i+4,i+4+size)));
        buffer = buffer.subarray(i+4+size);
      }
    } catch (e) { stop(e); }
  });
  async function navigate(method,doc,position) {
    const uri=doc.uri.toString();
    if (timers.has(uri)) sync(doc);
    if (stopped || !docs.has(uri)) return [];
    const version=doc.version;
    const items=await new Promise(resolve=>{
      pending.set(++id,resolve);
      send(method,{textDocument:{uri},position},id);
    });
    return docs.get(uri)===doc && doc.version===version ? items : [];
  }
  function location(doc,item) {
    const {start,end}=item.range;
    return new vscode.Location(doc.uri,new vscode.Range(start.line,start.character,end.line,end.character));
  }
  function close(doc) {
    const uri = doc.uri.toString();
    clearTimeout(timers.get(uri));
    timers.delete(uri);
    if (docs.delete(uri)) send('textDocument/didClose',{textDocument:{uri}});
    collection.delete(doc.uri);
  }
  function sync(doc) {
    if (stopped || doc.languageId !== 'rootbit' || doc.isClosed) return;
    const uri = doc.uri.toString();
    clearTimeout(timers.get(uri));
    timers.delete(uri);
    const text = doc.getText();
    if (text.length > 65536) { close(doc); return; }
    const textDocument = {uri, version:doc.version};
    if (docs.has(uri)) send('textDocument/didChange',{textDocument,contentChanges:[{text}]});
    else send('textDocument/didOpen',{textDocument:{...textDocument,languageId:'rootbit',text}});
    docs.set(uri,doc);
  }
  send('initialize',{processId:process.pid,capabilities:{},rootUri:null,initializationOptions:{profile:'experimental'}},0);
  send('initialized',{});
  ctx.subscriptions.push({dispose:()=>stop()}, collection,
    vscode.workspace.onDidOpenTextDocument(sync),
    vscode.workspace.onDidChangeTextDocument(({document:doc})=>{
      if (doc.languageId !== 'rootbit' || !doc.isDirty && !docs.has(doc.uri.toString())) return;
      const uri = doc.uri.toString();
      clearTimeout(timers.get(uri));
      timers.set(uri,setTimeout(()=>sync(doc),220));
    }),
    vscode.workspace.onDidCloseTextDocument(close),
    vscode.languages.registerDefinitionProvider('rootbit',{
      async provideDefinition(doc,position) {
        return (await navigate('textDocument/definition',doc,position)).map(item=>location(doc,item));
      }
    }),
    vscode.languages.registerDocumentSymbolProvider('rootbit',{
      async provideDocumentSymbols(doc) {
        return (await navigate('textDocument/documentSymbol',doc)).map(item=>
          new vscode.SymbolInformation(item.name,vscode.SymbolKind.Variable,'',location(doc,item.location)));
      }
    }),
    vscode.languages.registerCompletionItemProvider('rootbit',{
      async provideCompletionItems(doc, position) {
        const items = await navigate('textDocument/completion', doc, position);
        return items.map(i => {
          const item = new vscode.CompletionItem(i.label);
          item.detail = i.detail;
          return item;
        });
      }
    }, '.', ':'));
  vscode.workspace.textDocuments.forEach(sync);
};
