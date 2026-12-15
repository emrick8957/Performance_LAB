const BASELINE_KEY = (() => {
  const VERSION = 'baseline_key_v1', NA = 'NA', NO_TARGET = 'NO_TARGET', UNKNOWN = 'LEGACY_UNREGISTERED';
  const axes = {concurrency: 'request_rate', request_rate: 'concurrency'};
  const absent = new Set(['', '未知', '未配置', '待确认', '其他（待确认）', '—', '-']);

  function decimal(value, integer = false, min = 0, max = Infinity) {
    if (typeof value !== 'string' && typeof value !== 'number') return null;
    const text = String(value).trim();
    const match = /^([+-]?)(?:(\d+)(?:\.(\d*))?|\.(\d+))(?:e([+-]?\d+))?$/i.exec(text);
    if (!match || text.length > 96) return null;
    const whole = match[2] || '', fraction = match[3] ?? match[4] ?? '';
    const raw = whole + fraction, digits = raw.replace(/^0+/, '');
    if (!digits) return min === 0 ? '0' : null;
    const point = whole.length + Number(match[5] || 0) - (raw.length - digits.length);
    if (match[1] === '-' || !Number.isSafeInteger(point) || Math.abs(point - 1) > 324) return null;
    let result = point <= 0 ? '0.' + '0'.repeat(-point) + digits :
      point >= digits.length ? digits + '0'.repeat(point - digits.length) : digits.slice(0, point) + '.' + digits.slice(point);
    if (result.includes('.')) result = result.replace(/0+$/, '').replace(/\.$/, '');
    if ((min === 1 && result.startsWith('0.')) ||
        (max === 1 && result !== '1' && !result.startsWith('0.'))) return null;
    if (integer && (result.includes('.') || !Number.isSafeInteger(Number(result)))) return null;
    return result;
  }

  function make(profile, row, route, prefix, existing = false, strategy = {}) {
    const missing = [];
    function required(name, value) {
      if (value == null) missing.push(name);
      return value;
    }
    const choose = (name, value, choices) => required(name, choices.includes(value) ? value : null);
    const number = (name, value, integer = false, min = 0, max = Infinity) =>
      required(name, decimal(value, integer, min, max));
    const word = name => {
      const value = typeof profile[name] === 'string' ? profile[name].trim() : '';
      return required(name, absent.has(value) ? null : value);
    };
    const mode = choose('mode', profile.mode, ['fixed', 'slo']);
    const phase = choose('phase', row.phase, ['完整PD', '纯P', '纯D']);
    const work = [mode, phase, number('input_len', row.input_len, true, 1),
      number('output_len', row.output_len, true, 1), phase === '纯D' ? NA : number('prefix_ratio', prefix, false, 0, 1)];
    let fixed = [NA, NA, NA], limits = [NA, NA], search = [NA, NA, NA, NA];
    if (mode === 'fixed') {
      fixed = [number('data_num', row.data_num, true, 1), number('concurrency', row.concurrency, true, 1),
        number('request_rate', row.request_rate)];
      if (fixed[0] !== null && fixed[1] !== null && Number(fixed[1]) > Number(fixed[0])) missing.push('concurrency/data_num');
    }
    if (mode === 'slo') {
      limits = [['ttft', '纯D'], ['tpot', '纯P']].map(([name, excluded]) => {
        if (phase === excluded) return NA;
        const ref = 'ref_' + name, value = row.sloSource ? row[name] : row[name] ?? row[ref];
        if (value == null && existing && Object.hasOwn(row, name) && Object.hasOwn(row, ref)) return NO_TARGET;
        const result = number(name, value);
        if (result === '0') missing.push(name);
        return result;
      });
      if (limits.every(value => [NA, NO_TARGET, null].includes(value))) missing.push('SLO目标');
      const policy = phase === '纯D' ? 'decode_isolation' :
        (profile.prefixContract === 'prefix_ratio_v1' ? 'prefix_ratio_v1' : 'legacy_target_cache');
      if (existing) {
        const axis = strategy.axis, declared = strategy.nonAxis, value = strategy.value;
        let other = Object.hasOwn(axes, axis) ? axes[axis] : null;
        if (Object.hasOwn(axes, declared)) {
          if (other && other !== declared) missing.push('nonAxis');
          other = declared;
        }
        if (axis != null && !Object.hasOwn(axes, axis)) missing.push('scanAxis');
        if (value != null && !other) missing.push('nonAxis');
        search = [axis || UNKNOWN, other || UNKNOWN, value == null || !other ? UNKNOWN :
          number(other, value, other === 'concurrency', other === 'concurrency' ? 1 : 0), policy];
      } else {
        const axis = choose('scanAxis', row.scanAxis, Object.keys(axes));
        if (axis) {
          const other = axes[axis];
          search = [axis, other, number(other, row[other], other === 'concurrency', other === 'concurrency' ? 1 : 0), policy];
        }
      }
    }
    const deploy = choose('deploy', profile.deploy, ['PD分离', 'PD混部']);
    const cards = number('cards', profile.cards, true, 1);
    const topology = deploy === 'PD分离' ? ['pcards', 'dcards', 'p', 'd'].map((name, i) =>
      number(name, profile[name], true, i < 2 ? 0 : 1)) : [NA, NA, NA, NA];
    if (deploy === 'PD分离' && cards !== null && topology[0] !== null && topology[1] !== null &&
        Number(topology[0]) + Number(topology[1]) !== Number(cards)) missing.push('pcards+dcards/cards');
    const env = [word('model'), word('quant'), word('device'), cards, word('version'), deploy, ...topology,
      number('context', profile.context, true, 1)];
    const path = choose('route', route, ['ASCEND_NATIVE', 'MA_SERVICE']);
    return {key: missing.length ? null : JSON.stringify([VERSION, [...work, ...fixed, ...limits, ...search], env, path]),
      fields: [...new Set(missing)]};
  }
  return {VERSION, make, decimal};
})();
