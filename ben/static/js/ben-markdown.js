/**
 * BEN AI Safe Markdown & Lightweight Code Syntax Highlighter
 * Produces sanitized HTML with copyable code blocks without external dependencies.
 */

export function escapeHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function highlightCode(escapedCode, lang) {
  const tokens = [];
  const stash = (cls, text) => {
    const idx = tokens.length;
    tokens.push(`<span class="${cls}">${text}</span>`);
    return `\u0000TOK${idx}\u0000`;
  };

  let s = escapedCode;

  // 1. Stash comments (# for python/bash, // for js/ts/c-like)
  s = s.replace(/(^|\s)(#[^\n]*)/gm, (_, pre, c) => pre + stash('tok-com', c));
  s = s.replace(/(\/\/[^\n]*)/g, (m) => stash('tok-com', m));
  s = s.replace(/(\/\*[\s\S]*?\*\/)/g, (m) => stash('tok-com', m));

  // 2. Stash strings (&quot;...&quot; or &#39;...&#39;)
  s = s.replace(/(&quot;(?:\\.|(?!&quot;)[^\\\n])*?&quot;|&#39;(?:\\.|(?!&#39;)[^\\\n])*?&#39;)/g, (m) =>
    stash('tok-str', m)
  );

  // 3. Highlight numbers
  s = s.replace(/\b(\d+(?:\.\d+)?)\b/g, '<span class="tok-num">$1</span>');

  // 4. Highlight common keywords across Python / JS / TS / SQL / Bash
  const kwPattern =
    /\b(def|async|await|class|return|import|from|as|if|elif|else|for|while|try|except|finally|with|yield|raise|pass|break|continue|const|let|var|function|export|default|switch|case|new|typeof|true|false|null|undefined|True|False|None|SELECT|FROM|WHERE|INSERT|UPDATE|DELETE|CREATE|TABLE|AND|OR|NOT)\b/g;
  s = s.replace(kwPattern, '<span class="tok-kw">$1</span>');

  // 5. Restore stashed comments and strings cleanly
  s = s.replace(/\u0000TOK(\d+)\u0000/g, (_, idx) => tokens[Number(idx)] || '');
  return s;
}

export function renderMarkdown(rawText) {
  const input = String(rawText ?? '');
  const blocks = [];

  // Extract fenced code blocks before escaping text
  const withPlaceholders = input.replace(/```([a-zA-Z0-9_+-]*)\n?([\s\S]*?)```/g, (_, lang, code) => {
    const cleanLang = escapeHtml((lang || 'code').trim());
    const escapedCode = escapeHtml(code.replace(/\n$/, ''));
    const highlighted = highlightCode(escapedCode, cleanLang);
    const id = blocks.length;
    blocks.push(
      `<div class="code-block-wrap">` +
        `<div class="code-block-head">` +
          `<span>${cleanLang}</span>` +
          `<button type="button" class="code-copy-btn" data-copy-code>Copy</button>` +
        `</div>` +
        `<pre><code data-raw-code>${highlighted}</code></pre>` +
      `</div>`
    );
    return `\n\u0000BLOCK${id}\u0000\n`;
  });

  // Escape remaining text & transform inline markdown
  let html = escapeHtml(withPlaceholders);

  // Inline code
  html = html.replace(/`([^`\n]+)`/g, '<code class="inline-code">$1</code>');
  // Headings
  html = html.replace(/^### (.+)$/gm, '<h3>$1</h3>');
  html = html.replace(/^## (.+)$/gm, '<h2>$1</h2>');
  html = html.replace(/^# (.+)$/gm, '<h1>$1</h1>');
  // Bold & italic
  html = html.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*([^*\n]+)\*/g, '<em>$1</em>');
  // Markdown links [label](https://...)
  html = html.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>');

  // Bullet lists
  html = html.replace(/(?:^[-*•] .+(?:\n|$))+/gm, (listBlock) => {
    const items = listBlock
      .trim()
      .split('\n')
      .map((line) => `<li>${line.replace(/^[-*•]\s+/, '')}</li>`)
      .join('');
    return `<ul>${items}</ul>`;
  });

  // Paragraphs (preserve block placeholders)
  html = html
    .split(/\n{2,}/)
    .map((chunk) => {
      const trimmed = chunk.trim();
      if (!trimmed) return '';
      if (/^<(?:h1|h2|h3|ul|ol|div)/.test(trimmed) || /^\u0000BLOCK\d+\u0000$/.test(trimmed)) {
        return trimmed;
      }
      return `<p>${trimmed.replace(/\n/g, '<br>')}</p>`;
    })
    .join('');

  // Restore fenced code blocks
  html = html.replace(/\u0000BLOCK(\d+)\u0000/g, (_, idx) => blocks[Number(idx)] || '');
  return html;
}
