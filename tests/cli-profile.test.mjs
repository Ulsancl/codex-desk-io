import test from 'node:test';
import assert from 'node:assert/strict';
import {spawnSync} from 'node:child_process';
import {cpSync,existsSync,mkdtempSync,readFileSync,realpathSync,rmSync,writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join,dirname} from 'node:path';
import {fileURLToPath} from 'node:url';

const root=fileURLToPath(new URL('../',import.meta.url));
function fixture(t){
  const parent=realpathSync(tmpdir());
  const home=mkdtempSync(join(parent,'jarvis-io cli 한글 '));
  t.after(()=>{
    assert.equal(dirname(realpathSync(home)),parent);
    rmSync(home,{recursive:true});
  });
  const scripts=join(home,'skills/jarvis-io/windows/scripts');
  cpSync(join(root,'skills/jarvis-io/windows/scripts'),scripts,{recursive:true});
  const profile=join(home,'jarvis-io.config.toml'),base=join(home,'config.toml');
  const sentinel='# existing user settings\n';
  writeFileSync(base,sentinel);
  const run=(args=[],py=process.execPath)=>{
    const result=spawnSync(process.execPath,[join(root,'cli-profile.mjs'),'--python',py,...args],
      {encoding:'utf8',cwd:home,windowsHide:true,timeout:15000,
       env:{...process.env,CODEX_HOME:home,NODE_OPTIONS:''}});
    assert.ifError(result.error);
    assert.equal(readFileSync(base,'utf8'),sentinel);
    return result;
  };
  return {run,profile,scripts};
}
test('profile preview and check have no side effects',t=>{
  const {run,profile}=fixture(t);
  const preview=run(['--default-preview']);
  assert.equal(preview.status,0);
  assert.match(preview.stdout,/default_tools_approval_mode = "prompt"/);
  assert.match(preview.stdout,/tool_timeout_sec = 360/);
  assert.doesNotMatch(preview.stdout,/auto|tools\.health|profile jarvis-io/);
  assert.notEqual(run(['--default-preview','--install']).status,0);
  const {status,stdout}=run();
  assert.equal(status,0);
  assert.match(stdout,/^\[mcp_servers\.jarvis_io\]$/m);
  assert.match(stdout,/default_tools_approval_mode = "prompt"/);
  assert.match(stdout,/tool_timeout_sec = 360/);
  assert.match(stdout,/\[mcp_servers\.jarvis_io\.tools\.health\]\r?\napproval_mode = "auto"/);
  assert.equal(stdout.match(/"auto"/g)?.length,1);
  assert.doesNotMatch(stdout,/sandbox_mode|approval_policy|trust_level|web_search|model\s*=/);
  assert.equal(run(['--check']).status,1);
  assert.equal(existsSync(profile),false);
});
test('named profile is idempotent and refuses to overwrite existing settings',t=>{
  const {run,profile,scripts}=fixture(t);
  assert.equal(run(['--install']).status,0);
  const content=readFileSync(profile,'utf8');
  assert.ok(content.includes(JSON.stringify(join(scripts,'jarvis_mcp.py'))));
  assert.equal(run(['--check']).status,0);
  assert.equal(run(['--install']).status,0);
  assert.equal(readFileSync(profile,'utf8'),content);
  writeFileSync(profile,'# hand-edited\n');
  for(const flag of ['--check','--install']){
    const result=run([flag]);
    assert.notEqual(result.status,0);
    assert.match(result.stderr,/Left untouched/);
    assert.equal(readFileSync(profile,'utf8'),'# hand-edited\n');
  }
});
test('long jobs get a wider window only on new profiles, leaving prior limits and approvals intact',t=>{
  const {run,profile}=fixture(t);
  assert.equal(run(['--install']).status,0);
  const now=readFileSync(profile,'utf8');
  assert.match(now,/tool_timeout_sec = 360/);
  const legacy=now.replace('tool_timeout_sec = 360','tool_timeout_sec = 20');
  writeFileSync(profile,legacy);
  for(const command of ['--install','--check']){
    const result=run([command]);
    assert.equal(result.status,0);
    assert.match(result.stdout,/20 second timeout/);
    assert.equal(readFileSync(profile,'utf8'),legacy);
  }
  for(const altered of [legacy.replace('20\n','21\n'),legacy.replace('"prompt"','"auto"')]){
    writeFileSync(profile,altered);
    assert.notEqual(run(['--check']).status,0);
    assert.equal(readFileSync(profile,'utf8'),altered);
  }
});
test('different installed dependency, invalid switches and nonlocal executable fail before writing',t=>{
  const {run,profile,scripts}=fixture(t);
  for(const flags of [['--install','--check'],['--install','--force']])
    assert.notEqual(run(flags).status,0);
  for(const py of ['python','//example.invalid/py/python.exe',scripts])
    assert.notEqual(run(['--install'],py).status,0);
  writeFileSync(join(scripts,'native.py'),'# different release\n');
  const result=run(['--install']);
  assert.notEqual(result.status,0);
  assert.match(result.stderr,/install or upgrade/);
  assert.equal(existsSync(profile),false);
});

test('a project entry added by Codex is preserved without accepting changes to MCP permissions',t=>{
  const {run,profile}=fixture(t);
  assert.equal(run(['--install']).status,0);
  const server=readFileSync(profile,'utf8');
  const project="\n[projects.'local test']\ntrust_level = \"untrusted\"\n";
  writeFileSync(profile,server+project);
  for(const flag of ['--check','--install'])assert.equal(run([flag]).status,0);
  assert.equal(readFileSync(profile,'utf8'),server+project);
  for(const changed of [server.replace('"prompt"','"auto"')+project,
    server+project+'[mcp_servers.jarvis_io.tools.act]\napproval_mode = "auto"\n',
    server+'[projects.anything]\nunknown = true\n']){
    writeFileSync(profile,changed);
    assert.notEqual(run(['--check']).status,0);
    assert.equal(readFileSync(profile,'utf8'),changed);
  }
});
