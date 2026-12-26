// Render the Markdown subset used in AI answers. Code, formulas and tool output
// are opaque to later passes, so text inside them never creates LAB actions.
window.labAnswerMarkup = (() => {
  'use strict';

  function formula(source, block) {
    if (source.length > 4096 || !source.trim() || !window.katex) return null;
    try {
      // A bare percent in a performance metric must not comment out the rest
      // of the equation. Preserve existing TeX escapes, including \%.
      const tex = source.trim().replace(/\\.|%/g, token => token === '%' ? '\\%' : token);
      const math = window.katex.renderToString(tex, {
        output: 'mathml', displayMode: block, throwOnError: true, trust: false,
        maxSize: 10, maxExpand: 300, strict: 'ignore'
      });
      return '<span class="ai-math'+(block?' ai-equation':'')+'">'+math+'</span>';
    } catch {
      // Do not interpolate a parser error, which can itself contain raw input.
      return null;
    }
  }

  function render(source, {escape, reference, table, plot, live = false}) {
    const output = [], slots = [], figures = new Set();
    // Reserve a separator that cannot be supplied by the answer.
    const lines = source.replace(/\u0000/g, '\uFFFD').replace(/\r\n?/g, '\n').split('\n');
    const hold = html => '\0' + (slots.push(html) - 1) + '\0';
    const expand = text => text.replace(/\0(\d+)\0/g, (_, i) => slots[i]);
    const inline = text => expand(escape(text)
      .replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>')
      .replace(/\b[RPG]\d{2,}\b/g, reference));

    function protect(text) {
      const tokens = /`+|\\[\\$]|\$\$|\\\[|\\\(|\$|\[\[chart:(\d+)\]\]/g;
      let out = '', start = 0, match;
      while ((match = tokens.exec(text))) {
        const [open, chart] = match;
        const from = tokens.lastIndex;
        out += text.slice(start, match.index);
        start = from;
        if (chart) {
          const html = plot(Number(chart) - 1);
          if (html == null) out += live ? '' : open;
          else if (html) {
            const token = hold(html);
            figures.add(token);
            out += '\n' + token + '\n';
          }
          continue;
        }
        if (open === '\\$' || open === '\\\\') {
          out += open === '\\$' ? '$' : open;
          continue;
        }
        if (open[0] === '`') {
          let end = text.indexOf(open, from);
          while (end >= 0 && (text[end-1] === '`' || text[end+open.length] === '`')) {
            end = text.indexOf(open, end + open.length);
          }
          if (end < 0) { out += open; continue; }
          out += hold('<code>'+escape(text.slice(from, end))+'</code>');
          start = tokens.lastIndex = end + open.length;
          continue;
        }
        const block = open === '\\[' || open === '$$';
        const close = open === '\\[' ? '\\]' : open === '\\(' ? '\\)' : open;
        // Keep currency amounts and escaped delimiters as ordinary text.
        if (open === '$' && (!text[from] || /\s/.test(text[from]) || /\d/.test(text[match.index-1]))) {
          out += open;
          continue;
        }
        let end = from;
        for (; end < text.length && end - from <= 4096; end++) {
          if (text[end] === '\n' && (!block || text[end+1] === '\n')) break;
          if (text.startsWith(close, end)) break;
          if (block && text.startsWith('\\[', end)) break;
          if (text[end] === '\\') end++;
        }
        if (!text.startsWith(close, end)) {
          if (block) {
            // A damaged block should not swallow a later paragraph or formula.
            const cut = text.indexOf('\n', from);
            start = tokens.lastIndex = cut < 0 ? text.length : cut;
            const raw = text.slice(live ? from : match.index, start);
            if (raw) out += hold('<code>'+escape(raw)+'</code>');
            continue;
          }
          out += open;
          continue;
        }
        if (open === '$' && (/\s/.test(text[end-1]) || /\d/.test(text[end+1]) || text[end+1] === '$')) {
          out += open;
          continue;
        }
        start = tokens.lastIndex = end + close.length;
        const html = formula(text.slice(from, end), block);
        out += hold(html || '<code>'+escape(text.slice(match.index, start))+'</code>');
      }
      return out + text.slice(start);
    }

    function prose(raw) {
      const rows = protect(raw).split('\n');
      const cells = line => line.trim().replace(/^\||\|$/g, '').split('|').map(x => x.trim());
      for (let i = 0; i < rows.length; i++) {
        const line = rows[i].trim();
        if (!line) continue;
        if (figures.has(line)) {
          output.push(expand(line));
          continue;
        }
        if (line.includes('|') && rows[i+1]?.includes('|') &&
            cells(rows[i+1]).every(cell => /^:?-{2,}:?$/.test(cell))) {
          const body = [];
          i++;
          while (rows[i+1]?.includes('|')) body.push(cells(rows[++i]).map(inline));
          output.push(table(cells(line).map(inline), body));
          continue;
        }
        output.push(/^#{1,6}\s/.test(line)
          ? '<h3>'+inline(line.replace(/^#+\s*/, ''))+'</h3>'
          : '<p>'+inline(line.replace(/^[-*] /, '• '))+'</p>');
      }
    }

    let first = 0;
    for (let i = 0; i < lines.length; i++) {
      const fence = lines[i].match(/^\s*(`{3,}|~{3,})(.*)$/);
      if (!fence || (fence[1][0] === '`' && fence[2].includes('`'))) continue;
      if (first < i) prose(lines.slice(first, i).join('\n'));
      const marker = fence[1], begin = ++i;
      const close = new RegExp('^\\s*'+marker[0]+'{'+marker.length+',}\\s*$');
      while (i < lines.length && !close.test(lines[i])) i++;
      output.push('<pre tabindex="0"><code>'+escape(lines.slice(begin, i).join('\n'))+'</code></pre>');
      first = i + 1;
    }
    if (first < lines.length) prose(lines.slice(first).join('\n'));
    return output.join('');
  }
  return render;
})();
