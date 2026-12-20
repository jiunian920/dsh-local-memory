// Replay DSH hooks with the temporary archive created by verify.py --desktop.
import assert from 'node:assert/strict';
import path from 'node:path';
import { apply } from './desktop-recall.mjs';

const [python, db] = process.argv.slice(2);
const cwd = path.dirname(db);
const config = {python, db, cwd, actor: 'demo', source: 'desktop', agentPreset: 'demo-private', enabled: true};
const handlers = new Map();
const ctx = {on(key, fn) { handlers.set(key, fn); }, effect(fn) { return fn(); }};
apply(ctx, {...config, enabled: false});
assert.equal(handlers.size, 0);
apply(ctx, config);
const id = 'session-demo';
const session = {id, header: {id, cwd, agentPreset: config.agentPreset}};
let turn = 0;
const cue = '还记得青色风筝那次约定吗？';
async function run(text, mixed = false) {
  ++turn;
  const input = {id: String(turn), role: 'user', source: {kind: 'user', rpcId: 'rpc', clientTimeZone: 'UTC'},
    content: [{type: 'text', text}]};
  const messages = mixed ? [input, {id: 'other', source: {kind: 'qq-direct'}, role: 'user'}] : [input];
  const args = {agent: {session}, turn, step: 1, messages};
  const step = () => handlers.get('agent/pre-step')(args, async () => ({kind: 'enter', messages}));
  handlers.get('session/event')(session, {type: 'turn/start', data: {turn}});
  const result = await step();
  assert.equal((await step()).messages.length, messages.length);
  handlers.get('session/event')(session, {type: 'turn/end', data: {turn}});
  return result.messages[messages.length];
}

assert.equal(await run('晚安'), undefined);
assert.equal(await run(cue, true), undefined);
session.header.agentPreset = 'another';
assert.equal(await run(cue), undefined);
session.header.agentPreset = config.agentPreset;
const notice = await run(cue);
assert.equal(notice?.source.kind, 'desktop-recall-auto');
assert.match(notice.content[0].text, /青色风筝/);
assert.equal(await run(cue), undefined);
apply(ctx, config);
assert.equal(await run(cue), undefined);
console.log('PASS private desktop recall, disabled switch, scope, per-turn guard and repeated quote suppression');
