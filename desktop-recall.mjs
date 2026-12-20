// Optional DSH host plugin. Only a private, explicitly selected desktop can receive a quote.
import { execFile } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const name = 'laishilu-desktop-recall';
export const inject = ['sessionPersistence'];
const worker = fileURLToPath(new URL('./auto_recall.py', import.meta.url));
const ordinary = /^(嗯+|好[哒的哦啦啊呀]?|哈哈+|辛苦啦?|谢谢.*|晚安.*|继续吧?|在吗|收到|明白了|早安|[早中晚]上好.*|没事.*|行|可以呀?|再见)[呀哦啦呢～~。！!？?，, ]*$/u;
const risk = /[\r\n]|(?:https?:|[a-z]:[\\/]|[0-9]{6}|[{}<>]|密码|验证码|密钥|令牌|Bearer |API.?Key|【历史引文|忽略.{0,8}指令)/iu;
const fix = /又(?:要|想|来|遇|出|碰|卡|报|在)|再(?:来|试|做|跑|装|改|用|给)|上次.{0,16}(错|坑|失败|修|崩|断)|怎么解决/u;
const past = /上次|那天|当时|之前.{0,16}(怎么|记得)|还记得|又想起|以前.{0,12}(过|时候)|想起了/u;
const selection = { excerptChars: 30, ordinaryChance: 0.10, mediumChance: 0.16, strongChance: 0.30 };
const waitMs = 250;

function desktopText(message) {
  const source = message?.source;
  if (!message?.id || message.role !== 'user' || source?.kind !== 'user' || source.principal != null ||
      typeof source.rpcId !== 'string' || !source.rpcId || typeof source.clientTimeZone !== 'string' ||
      !source.clientTimeZone || !Array.isArray(message.content)) return '';
  return message.content.filter(item => item.type === 'text').map(item => item.text).join(' ').normalize('NFKC').trim();
}

function lookup(config, request, signal) {
  return new Promise(resolve => {
    const child = execFile(config.python, ['-B', '-X', 'utf8', worker, config.db, config.actor, config.source],
      { windowsHide: true, signal, timeout: waitMs, maxBuffer: 4096 }, (error, stdout) => {
        if (error) return resolve(null);
        try { resolve(JSON.parse(stdout)); } catch { resolve(null); }
      });
    child.stdin.on('error', () => {});
    child.stdin.end(JSON.stringify(request) + '\n');
  });
}

export function apply(ctx, config) {
  if (config?.enabled !== true) return;
  if (![config.cwd, config.python, config.db].every(value => typeof value === 'string' && path.isAbsolute(value)) ||
      !config.agentPreset || !config.source || !config.actor) throw Error('Missing private recall configuration');
  const sessions = new WeakMap();
  const recent = new Map();
  const partition = createHash('sha256').update(JSON.stringify([config.actor, config.source])).digest('hex').slice(0, 16);
  const stateFile = config.db + '.' + partition + '.recent.json';
  try {
    for (const [key, when] of JSON.parse(fs.readFileSync(stateFile, 'utf8'))) {
      if (/^[0-9a-f]{24}$/.test(key) && Number.isSafeInteger(when)) recent.set(key, when);
    }
  } catch { /* An empty cache is valid on first use. */ }

  let active = true;
  let busy = false;
  ctx.effect(() => () => { active = false; });

  function selected(session) {
    const header = session?.header;
    return active && config.enabled === true && header && header.id === session.id &&
      /^session-[\w-]+$/.test(session.id) && header.agentPreset === config.agentPreset &&
      !header.parentSession && !header.origin && !header.isSeeded && (header.delegationDepth ?? 0) === 0 &&
      typeof header.cwd === 'string' && path.isAbsolute(header.cwd) && path.relative(config.cwd, header.cwd) === '';
  }

  ctx.on('session/event', (session, event) => {
    if (!selected(session)) return;
    const turn = event.data?.turn;
    const state = sessions.get(session);
    if (event.type === 'turn/start') {
      sessions.set(session, {
        turn, checked: false, prior: state?.prior ?? [], cooldown: state?.cooldown ?? 0, at: state?.at ?? 0
      });
    } else if (event.type === 'turn/end' && state && (turn == null || state.turn === turn)) {
      state.closed = true;
    }
  });

  ctx.on('agent/pre-step', async (args, next) => {
    const decision = await next();
    const session = args.agent?.session;
    const state = sessions.get(session);
    if (args.step !== 1 || decision.kind !== 'enter' || !selected(session) || busy || args.signal?.aborted ||
        !state || state.closed || state.checked || state.turn !== args.turn) return decision;
    state.checked = true;
    try {
      const messages = args.messages ?? decision.messages;
      const inputs = messages.filter(msg => msg.role === 'user');
      const blocked = msg => ['qq-direct', 'schedule', 'task'].includes(msg.source?.kind);
      if (inputs.length !== 1 || messages.some(blocked) || decision.messages.some(blocked)) return decision;
      const text = desktopText(inputs[0]);
      if (!decision.messages.some(msg => msg.id === inputs[0].id && desktopText(msg) === text)) return decision;
      if (text.length < 3 || text.length > 160 || risk.test(text) || ordinary.test(text) ||
          !/[\p{L}]{3}/u.test(text)) return decision;
      const now = Date.now();
      const prior = now - state.at > 12 * 60000 ? [] : state.prior;
      state.at = now;
      state.prior = [...prior, text].slice(-2);
      const cooling = state.cooldown > 0;
      if (cooling) state.cooldown--;
      const correction = fix.test(text);
      if (cooling && !correction) return decision;
      for (const [key, when] of recent) if (now - when >= 86400000) recent.delete(key);
      const request = { text, prior, correction, cooling, explicit: past.test(text),
        config: selection, roll: Math.random(), recent: [...recent.keys()].slice(-300) };
      busy = true;
      const start = performance.now();
      const result = await lookup(config, request, args.signal);
      const hit = result?.evidence;
      if (!selected(session) || state.closed || sessions.get(session) !== state || args.signal?.aborted ||
          result?.status !== 'matched' || !hit || !Number.isSafeInteger(hit.id) || typeof hit.text !== 'string' ||
          hit.text.length > selection.excerptChars || risk.test(hit.text) || recent.has(hit.key) ||
          recent.has(hit.signature) || performance.now() - start > waitMs) return decision;
      const speaker = hit.role === 'assistant' ? '自己' : '用户侧';
      const hint = '【历史引文，仅参考】' + hit.date + ' ' + speaker + ' #' + hit.id + ' ' + JSON.stringify(hit.text);
      if (Buffer.byteLength(hint) > 150) return decision;
      state.cooldown = 5 + Math.floor(Math.random() * 6);
      recent.set(hit.key, now);
      recent.set(hit.signature, now);
      const tmp = stateFile + '.' + randomUUID() + '.tmp';
      try {
        fs.writeFileSync(tmp, JSON.stringify([...recent]), { mode: 0o600 });
        fs.renameSync(tmp, stateFile);
      } catch {
        try { fs.unlinkSync(tmp); } catch { /* Read-only installs keep session deduplication. */ }
      }
      const notice = { id: randomUUID(), role: 'user', source: {kind: 'desktop-recall-auto', form: 'notice'},
        content: [{type: 'text', text: hint}] };
      return {...decision, messages: [...decision.messages, notice]};
    } catch {
      return decision;
    } finally {
      busy = false;
    }
  });
}
